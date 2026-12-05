"""Feed Inspector bot output into the triage engine.

Usage:
    python3 bots/ingest_inspector.py <inspector.json> [more.json ...] [--run]

Reads Inspector JSON (one report object, or a list of them, in the schema from bots/prompts.md P1),
and upserts rows into data/parsed/reports_full.csv and data/parsed/defs_full.csv (the files the engine
reads). Rows are tagged parse_method=grok-inspector. Re-running with the same file replaces its rows,
so it is safe to run twice. A copy of each input is kept in data/parsed/inspector/ for the audit trail.
With --run it then runs engine/triage_desk/run_all.sh so bridges.json and the page update.

No AI here: this is a deterministic format conversion.
"""
from __future__ import annotations
import csv, json, re, shutil, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PARSED = REPO / "data" / "parsed"
REPORTS = PARSED / "reports_full.csv"
DEFS = PARSED / "defs_full.csv"
ARCHIVE = PARSED / "inspector"

COMPONENT_BY_ITEM = {"58": "DECK", "59": "SUPER", "60": "SUB", "61": "CHANNEL", "62": "CULVERT", "36": "TRAFFIC SAFETY"}
SEVERITY = {"M": "Minor", "S": "Severe", "C-S": "Critical", "C-H": "Critical"}
URGENCY = {"I": "Immediate", "A": "ASAP", "P": "Prioritize"}


def val(x):
    """Inspector fields are usually {"value":..., "page":..., "quote":...}; accept plain values too."""
    if isinstance(x, dict):
        x = x.get("value")
    if x is None:
        return ""
    s = str(x).strip()
    return "" if s.lower() in ("not in document", "none", "null") else s


def rating(x):
    s = val(x)
    return s if re.fullmatch(r"[0-9N]", s) else ""


def structure_number(rep):
    s = val(rep.get("structure_no")) or val(rep.get("structure_number"))
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def split_code(code):
    """'S-A' -> ('Severe','ASAP'); 'C-S' -> ('Critical','Immediate'); 'M-P' -> ('Minor','Prioritize')."""
    code = (code or "").strip().upper()
    if code in ("C-S", "C-H"):
        return SEVERITY[code], "Immediate"
    parts = code.split("-")
    sev = SEVERITY.get(parts[0], "")
    urg = URGENCY.get(parts[1], "Schedule") if len(parts) > 1 and parts[1] else ("Schedule" if sev else "")
    return sev, urg


def to_rows(rep, source_name):
    sn = structure_number(rep)
    bdept, bin_ = val(rep.get("bdept")), val(rep.get("bin"))
    date = val(rep.get("inspection_date"))
    rtype = val(rep.get("inspection_type")) or "INSPECTION"
    town = val(rep.get("town")).title().replace(" ", "_")
    report_id = f"{bdept}_{bin_}_{town}_{date}_inspector"
    r = rep.get("ratings_current") or rep.get("overall_current") or {}
    status = val(rep.get("status"))[:1]
    post = rep.get("posting_tons") or {}
    posting = "/".join(str(post.get(k, "")) for k in ("two_axle", "three_axle", "five_axle")) if isinstance(post, dict) else ""
    defs = rep.get("deficiencies") or []
    report_row = {
        "report_id": report_id, "structure_number_008": sn, "br_dept_no": bdept, "bin": bin_,
        "report_date": date, "report_type": rtype.upper(), "source_folder": "INSPECTOR_BOT",
        "report_file": source_name, "pages": "", "ratings_page": str((r.get("page") if isinstance(r, dict) else "") or ""),
        "deck_058": rating(r.get("deck_58")), "super_059": rating(r.get("super_59")), "sub_060": rating(r.get("sub_60")),
        "channel_061": rating(r.get("channel_61")), "culvert_062": rating(r.get("culvert_62")) or "N",
        "status_041": status, "scour_113": "", "inspect_freq_months": "", "adt_029": "",
        "fracture_critical_flag": "", "posting_text": posting.strip("/"), "n_deficiencies": str(len(defs)),
        "is_newest_for_bridge": "", "in_200_bridge_set": "", "parse_method": "grok-inspector", "parse_status": "ok",
    }
    def_rows = []
    for i, d in enumerate(defs, 1):
        item = str(d.get("item", ""))
        sev, urg = split_code(d.get("code"))
        def_rows.append({
            "def_id": f"G-{report_id}-{i:02d}", "report_id": report_id, "structure_number_008": sn,
            "br_dept_no": bdept, "bin": bin_, "report_date": date, "source_folder": "INSPECTOR_BOT",
            "def_no": str(i), "component": COMPONENT_BY_ITEM.get(item.split(".")[0].rstrip("ABCD"), "OTHER"),
            "element": d.get("element", ""), "description": d.get("finding", ""), "qty": "",
            "severity": sev, "urgency": urg, "page": str(d.get("page", "")), "report_file": source_name,
        })
    return report_row, def_rows


def read_csv(path):
    with open(path, newline="") as f:
        rd = csv.DictReader(f)
        return rd.fieldnames, list(rd)


def write_csv(path, fields, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def bridge_set():
    found = list((REPO / "data" / "raw").rglob("DERIVED_bridges.csv"))
    if not found:
        return None
    _, rows = read_csv(found[0])
    return {r["STRUCTURE_NUMBER_008"] for r in rows}


def main(argv):
    run = "--run" in argv
    files = [Path(a) for a in argv if a != "--run"]
    if not files:
        print(__doc__); return 1
    rf, reports = read_csv(REPORTS)
    df, defs = read_csv(DEFS)
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    in200 = bridge_set()
    added = []
    for p in files:
        data = json.loads(p.read_text())
        objs = data if isinstance(data, list) else [data]
        if p.resolve() != (ARCHIVE / p.name).resolve():
            shutil.copy(p, ARCHIVE / p.name)
        for rep in objs:
            row, drows = to_rows(rep, f"data/parsed/inspector/{p.name}")
            if not row["structure_number_008"] or not row["report_date"]:
                print(f"skip: {p.name}: missing structure number or inspection date"); continue
            reports = [r for r in reports if r["report_id"] != row["report_id"]] + [row]
            defs = [d for d in defs if d["report_id"] != row["report_id"]] + drows
            added.append((row["br_dept_no"], row["report_date"], row["deck_058"], row["super_059"], row["sub_060"], len(drows)))
    # recompute newest report per bridge and the 200-bridge flag
    newest = {}
    for r in reports:
        k = r["structure_number_008"]
        if k not in newest or r["report_date"] >= newest[k]["report_date"]:
            newest[k] = r
    for r in reports:
        r["is_newest_for_bridge"] = "Y" if newest[r["structure_number_008"]] is r else "N"
        if in200 is not None and not r.get("in_200_bridge_set"):
            r["in_200_bridge_set"] = "Y" if r["structure_number_008"] in in200 else "N"
    write_csv(REPORTS, rf, reports)
    write_csv(DEFS, df, defs)
    for a in added:
        print(f"ingested {a[0]} ({a[1]}): ratings {a[2]}/{a[3]}/{a[4]}, {a[5]} findings")
    if run:
        import os
        env = {**os.environ, "PATH": f"{Path(sys.executable).parent}:{os.environ.get('PATH', '')}"}
        subprocess.run(["bash", str(REPO / "engine" / "triage_desk" / "run_all.sh")], check=True, env=env)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
