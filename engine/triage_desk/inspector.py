#!/usr/bin/env python3
"""Load Inspector bot rows (parse_method = grok-inspector) and treat them as real inspection reports.

Sources, all repo-relative under data/parsed/ (or TRIAGE_PARSED):
  - data/parsed/inspector/*.json  (Inspector bot output; also written here by bots/ingest_inspector.py)
  - grok-inspector rows already in reports_full.csv / defs_full.csv
  - reports.csv / defs.csv, if they later grow a parse_method column (narrow team schema)

Inspector reports have the same trust as public MassDOT reports: they take part in newest-report-first
logic, conflict checks, the Fair-to-Poor sub-label, flags, and evidence (source field = "Inspector").
When both an Inspector row and our own parse describe the same report (same structure number + date),
the Inspector row is kept and ours is dropped, except that a digital parse still beats an OCR twin.
"""
from __future__ import annotations
import json, re, sys
from pathlib import Path
import pandas as pd

S = lambda x: "" if pd.isna(x) else str(x).strip()
TRUST = {"grok-inspector": 3, "pdftotext-layout": 2, "pdftotext-bbox": 2, "tesseract-ocr": 0}
INSPECTOR_METHOD = "grok-inspector"

# Prefer the team's ingest mapping when bots/ is on the path, so the two stay in sync.
def _to_rows():
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root
        from bots.ingest_inspector import to_rows
        return to_rows
    except Exception:
        return None


def val(x):
    if isinstance(x, dict):
        x = x.get("value")
    if x is None:
        return ""
    s = str(x).strip()
    return "" if s.lower() in ("not in document", "none", "null") else s


def rating(x):
    s = val(x)
    return s if re.fullmatch(r"[0-9N]", s) else ""


COMPONENT_BY_ITEM = {"58": "DECK", "59": "SUPER", "60": "SUB", "61": "CHANNEL", "62": "CULVERT", "36": "TRAFFIC SAFETY"}
SEVERITY = {"M": "Minor", "S": "Severe", "C-S": "Critical", "C-H": "Critical"}
URGENCY = {"I": "Immediate", "A": "ASAP", "P": "Prioritize"}


def split_code(code):
    code = (code or "").strip().upper()
    if code in ("C-S", "C-H"):
        return SEVERITY[code], "Immediate"
    parts = code.split("-")
    sev = SEVERITY.get(parts[0], "")
    urg = URGENCY.get(parts[1], "Schedule") if len(parts) > 1 and parts[1] else ("Schedule" if sev else "")
    return sev, urg


def structure_number(rep):
    s = val(rep.get("structure_no")) or val(rep.get("structure_number"))
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def json_to_rows(rep, source_name):
    fn = _to_rows()
    if fn is not None:
        return fn(rep, source_name)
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
        "is_newest_for_bridge": "", "in_200_bridge_set": "", "parse_method": INSPECTOR_METHOD, "parse_status": "ok",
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


def _load_inspector_json(parsed: Path):
    rows, defs = [], []
    folder = parsed / "inspector"
    if not folder.is_dir():
        return rows, defs
    for p in sorted(folder.glob("*.json")):
        data = json.loads(p.read_text())
        objs = data if isinstance(data, list) else [data]
        source = f"data/parsed/inspector/{p.name}"
        for rep in objs:
            row, drows = json_to_rows(rep, source)
            if not row["structure_number_008"] or not row["report_date"]:
                continue
            rows.append(row)
            defs.extend(drows)
    return rows, defs


def _map_team_reports(parsed: Path):
    """Map reports.csv / defs.csv rows tagged parse_method=grok-inspector (narrow team schema) to our columns."""
    rp, dp = parsed / "reports.csv", parsed / "defs.csv"
    if not rp.exists():
        return [], []
    raw = pd.read_csv(rp, dtype=str).fillna("")
    if "parse_method" not in raw.columns:
        return [], []
    ins = raw[raw.parse_method == INSPECTOR_METHOD]
    if ins.empty:
        return [], []
    defs_raw = pd.read_csv(dp, dtype=str).fillna("") if dp.exists() else pd.DataFrame()
    rows, drows = [], []
    for _, r in ins.iterrows():
        bdept, date, sn = S(r.get("bdept")), S(r.get("date")), S(r.get("sn"))
        report_id = S(r.get("report_id")) or f"{Path(S(r.get('file'))).stem}_inspector"
        row = {
            "report_id": report_id, "structure_number_008": sn, "br_dept_no": bdept, "bin": S(r.get("bin")),
            "report_date": date, "report_type": S(r.get("type")) or "INSPECTION", "source_folder": "INSPECTOR_BOT",
            "report_file": S(r.get("file")), "pages": "", "ratings_page": "1",
            "deck_058": S(r.get("r58")), "super_059": S(r.get("r59")), "sub_060": S(r.get("r60")),
            "channel_061": S(r.get("r61")), "culvert_062": S(r.get("r62")) or "N",
            "status_041": S(r.get("status"))[:1], "scour_113": S(r.get("scour")),
            "inspect_freq_months": S(r.get("freq")), "adt_029": S(r.get("adt")),
            "fracture_critical_flag": "", "posting_text": "", "n_deficiencies": "",
            "is_newest_for_bridge": "", "in_200_bridge_set": "", "parse_method": INSPECTOR_METHOD, "parse_status": "ok",
        }
        rows.append(row)
        if defs_raw.empty:
            continue
        key = S(r.get("file"))
        sub = defs_raw[defs_raw.file == key] if "file" in defs_raw.columns else defs_raw.iloc[0:0]
        if "parse_method" in defs_raw.columns:
            sub = defs_raw[(defs_raw.parse_method == INSPECTOR_METHOD) & (defs_raw.bdept == bdept)]
        for i, (_, d) in enumerate(sub.iterrows(), 1):
            drows.append({
                "def_id": f"G-{report_id}-{i:02d}", "report_id": report_id, "structure_number_008": sn,
                "br_dept_no": bdept, "bin": S(r.get("bin")), "report_date": date, "source_folder": "INSPECTOR_BOT",
                "def_no": str(i), "component": S(d.get("comp")), "element": S(d.get("elem")),
                "description": S(d.get("desc")), "qty": S(d.get("qty")),
                "severity": S(d.get("sev")), "urgency": S(d.get("urg")), "page": S(d.get("page")) or "1",
                "report_file": key,
            })
        row["n_deficiencies"] = str(len(sub))
    return rows, drows


def _as_frame(rows, like: pd.DataFrame):
    if not rows:
        return like.iloc[0:0].copy()
    df = pd.DataFrame(rows).fillna("")
    for c in like.columns:
        if c not in df.columns:
            df[c] = ""
    return df.reindex(columns=list(like.columns) + [c for c in df.columns if c not in like.columns])


def mark_newest(rep: pd.DataFrame) -> pd.DataFrame:
    """Newest report date wins; ties go to the higher-trust parse (Inspector beats our digital parse; both beat OCR)."""
    if rep.empty:
        return rep
    out = rep.copy()
    out["_trust"] = out.parse_method.map(lambda x: TRUST.get(S(x), 1)).astype(int)
    out["_ndef"] = pd.to_numeric(out.get("n_deficiencies"), errors="coerce").fillna(0)
    out = out.sort_values(["structure_number_008", "report_date", "_trust", "_ndef"])
    # When an Inspector row and our own parse describe the same report, keep the Inspector row (one row).
    # OCR twins of *our* digital parses are left in the table (analyze.py compares scanned vs digital).
    def drop_dupes(g):
        if (g.parse_method == INSPECTOR_METHOD).any():
            return g[g.parse_method == INSPECTOR_METHOD].iloc[[-1]]
        return g
    same = []
    for (sn, dt), g in out.groupby(["structure_number_008", "report_date"], sort=False):
        if not S(sn) or not S(dt):
            same.append(g)
            continue
        same.append(drop_dupes(g))
    out = pd.concat(same, ignore_index=True) if same else out
    out["_trust"] = out.parse_method.map(lambda x: TRUST.get(S(x), 1)).astype(int)
    out["_ndef"] = pd.to_numeric(out.get("n_deficiencies"), errors="coerce").fillna(0)
    out = out.sort_values(["structure_number_008", "report_date", "_trust", "_ndef"])
    best = {}
    for _, r in out.iterrows():
        k = S(r.structure_number_008)
        if not k:
            continue
        best[k] = r.report_id
    out["is_newest_for_bridge"] = out.apply(lambda r: "Y" if r.report_id == best.get(S(r.structure_number_008)) else "N", axis=1)
    return out.drop(columns=["_trust", "_ndef"], errors="ignore")


def merge_inspector_rows(rep: pd.DataFrame, defs: pd.DataFrame, parsed: Path):
    """Return (rep, defs) with Inspector rows merged in, same-report dupes dropped, is_newest recomputed."""
    parsed = Path(parsed)
    extra_r, extra_d = _load_inspector_json(parsed)
    tr, td = _map_team_reports(parsed)
    extra_r, extra_d = extra_r + tr, extra_d + td
    # rows already in reports_full with parse_method=grok-inspector are kept, then deduped
    if extra_r:
        add_r = _as_frame(extra_r, rep)
        # prefer a freshly mapped JSON/team row over a stale CSV copy of the same report_id
        existing = rep[rep.parse_method != INSPECTOR_METHOD] if "parse_method" in rep.columns else rep
        ins_csv = rep[rep.parse_method == INSPECTOR_METHOD] if "parse_method" in rep.columns else rep.iloc[0:0]
        new_ids = set(add_r.report_id)
        ins_csv = ins_csv[~ins_csv.report_id.isin(new_ids)]
        rep = pd.concat([existing, ins_csv, add_r], ignore_index=True)
        add_d = _as_frame(extra_d, defs)
        defs_keep = defs if "report_id" not in defs.columns else defs[~defs.report_id.isin(new_ids)]
        defs = pd.concat([defs_keep, add_d], ignore_index=True)
    elif "parse_method" in rep.columns and (rep.parse_method == INSPECTOR_METHOD).any():
        pass  # already in the CSV; still re-mark newest and dedupe
    # Fill the 200-bridge flag from other rows of the same structure (Inspector JSON leaves it blank).
    known = set(rep.loc[rep.get("in_200_bridge_set", "") == "Y", "structure_number_008"]) if "in_200_bridge_set" in rep.columns else set()
    if known:
        blank = (rep.parse_method == INSPECTOR_METHOD) & (rep.in_200_bridge_set.fillna("") == "")
        rep.loc[blank, "in_200_bridge_set"] = rep.loc[blank, "structure_number_008"].map(lambda s: "Y" if s in known else "N")
    rep = mark_newest(rep)
    # drop defs that belonged to a discarded same-date twin
    keep_ids = set(rep.report_id)
    if "report_id" in defs.columns:
        defs = defs[defs.report_id.isin(keep_ids)].copy()
    return rep.reset_index(drop=True), defs.reset_index(drop=True)


def inspector_narrative_hits(defs: pd.DataFrame, phrase_re):
    """Scan Inspector finding text (and any finding text) for possible-critical wording."""
    rows = []
    if defs is None or defs.empty:
        return pd.DataFrame(columns=["report_id", "page", "phrase", "source"])
    for _, d in defs.iterrows():
        if S(d.get("parse_method", d.get("source_folder"))) not in (INSPECTOR_METHOD, "INSPECTOR_BOT") and S(d.get("source_folder")) != "INSPECTOR_BOT":
            # still useful to scan inspector defs only
            if S(d.get("source_folder")) != "INSPECTOR_BOT":
                continue
        text = S(d.get("description"))
        m = phrase_re.search(text) if text else None
        if m:
            rows.append({"report_id": S(d.report_id), "page": S(d.get("page")) or "", "phrase": m.group(0), "source": "Inspector"})
    return pd.DataFrame(rows)


def overall_letter(vals):
    nums = [int(v) for v in vals if S(v).isdigit()]
    if not nums:
        return ""
    m = min(nums)
    return "G" if m >= 7 else ("F" if m >= 5 else "P")


def core_conflicts(db: pd.DataFrame, newest: pd.DataFrame) -> pd.DataFrame:
    """rating_differs + overall_condition_differs from the current newest report vs the database (Inspector included)."""
    rows = []
    pairs = [("DECK_COND_058", "deck_058"), ("SUPERSTRUCTURE_COND_059", "super_059"),
             ("SUBSTRUCTURE_COND_060", "sub_060"), ("CHANNEL_COND_061", "channel_061"),
             ("CULVERT_COND_062", "culvert_062")]
    for _, b in db.iterrows():
        sn = b.STRUCTURE_NUMBER_008
        if sn not in newest.index:
            continue
        r = newest.loc[sn]
        if isinstance(r, pd.DataFrame):
            r = r.iloc[0]
        pg = S(r.ratings_page) or "1"
        for f_db, f_r in pairs:
            dv, rv = S(b[f_db]), S(r[f_r])
            if dv and rv and dv != rv:
                mag = (int(rv) - int(dv)) if dv.isdigit() and rv.isdigit() else ""
                rows.append(dict(structure_number_008=sn, br_dept_no=S(b.get("BDEPT")), town=S(b.get("TOWN")),
                                 conflict_type="rating_differs", field=f_db, dataset_value=dv, report_value=rv,
                                 magnitude=mag, report_date=S(r.report_date), report_file=S(r.report_file), page=pg, note=""))
        od = overall_letter([S(b.DECK_COND_058), S(b.SUPERSTRUCTURE_COND_059), S(b.SUBSTRUCTURE_COND_060), S(b.CULVERT_COND_062)])
        # BRIDGE_CONDITION in the database is the official overall; fall back to min of main ratings
        db_over = S(b.get("BRIDGE_CONDITION")) or od
        orr = overall_letter([S(r.deck_058), S(r.super_059), S(r.sub_060), S(r.culvert_062)])
        if orr and db_over and orr != db_over:
            rows.append(dict(structure_number_008=sn, br_dept_no=S(b.get("BDEPT")), town=S(b.get("TOWN")),
                             conflict_type="overall_condition_differs", field="BRIDGE_CONDITION",
                             dataset_value=db_over, report_value=orr, magnitude=f"{db_over}->{orr}",
                             report_date=S(r.report_date), report_file=S(r.report_file), page=pg, note=""))
    return pd.DataFrame(rows)


def merge_core_conflicts(cf: pd.DataFrame, live: pd.DataFrame) -> pd.DataFrame:
    """Replace stale rating/overall conflicts with live ones built from the merged newest reports."""
    types = ("rating_differs", "overall_condition_differs")
    if cf is None or cf.empty:
        return live
    kept = cf[~cf.conflict_type.isin(types)]
    return pd.concat([kept, live], ignore_index=True, sort=False).fillna("")
