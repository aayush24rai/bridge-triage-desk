"""Shared decision-log writer for the Bridge Triage Desk.

ONE file, ONE writer. Both the web UI (ui/server) and the Excel import (engine/outputs.py, B2)
append to `engine/output/decision_log.csv` through this module, so the audit trail is a single
append-only CSV. Plain Python, no LLM calls, no third-party deps (openpyxl only for the xlsx import).

Columns (in this order):
    who       engineer name (UI: typed once, kept in the browser; Excel: passed to the import)
    when      ISO 8601 time with the America/New_York offset, e.g. 2026-12-05T11:42:07-05:00
    bridge    structure_number, e.g. A130240EFMUNNBI
    bdept     report ID, e.g. A-13-024
    decision  Approve | Edit | Reject | Withdrawn
    original  JSON of {"group", "suggested_action", "est_cost"} exactly as shown to the engineer
    edited    JSON of only the fields the engineer changed (empty string when nothing changed)
    note         engineer's note / reason
    source       "ui" or "excel"
    email_draft  JSON of {"to", "subject", "body"} as approved or edited in the UI
                 (empty for Excel imports and for Reject, or when the bridge has no contractor draft).
                 Added after the original 9 columns; ensure_log() upgrades an older file in place
                 by appending this column so existing rows stay valid.

Rows are only ever appended. The latest non-Withdrawn row per bridge is the current
decision. A Withdrawn row (written by the UI Undo button) clears the current decision
without deleting earlier rows; its note should cite the withdrawn row's `when`.

----- For B2 (engine/outputs.py): how to use this -----

1) Create the file with just the header (so an empty log exists next to review.xlsx):

       from decision_log import ensure_log
       ensure_log()

2) Import the Decision column from a filled-in review.xlsx into the SAME log:

       from decision_log import import_review_xlsx
       result = import_review_xlsx("engine/output/review.xlsx", who="Priya Shah")
       # -> {"imported": 7, "skipped_blank": 120, "skipped_duplicate": 0, "skipped_unknown_bridge": 0}

   * Reads sheet columns by header name: "Bridge ID" (the report ID, e.g. A-13-024),
     "Group", "Suggested action", "Estimated cost", "Buying path", "Earliest start",
     "Decision" (Approve / Edit / Reject) and "Engineer's note". Rows with a blank Decision are skipped.
   * Decision values are Approve, Edit, or Reject (the Excel dropdown). Withdrawn is a UI
     undo and is accepted if it appears, but is not part of the sheet dropdown.
   * `who` has no column in review.xlsx, so pass the engineer's name (default "excel import").
   * `when` defaults to now (ET). Pass when=<ISO string> to use the file's save time instead.
   * Bridge IDs are mapped to structure_number through engine/output/bridges.json.
   * `original` is built from bridges.json (group / suggested_action / est_cost as the engine
     produced them). For an Edit row, `edited` holds the sheet values that differ from that.
   * Safe to run twice: a row identical to the latest "excel" row for that bridge is skipped.

3) Or log one decision directly:

       from decision_log import append_decision
       append_decision(who="Priya Shah", bridge="A130240EFMUNNBI", decision="Approve",
                       original={"group": "verify", "suggested_action": "...", "est_cost": None},
                       source="excel")  # email_draft= is optional; leave it off for Excel rows

4) Read back (e.g. to colour a map pin or fill a sheet): `latest_decisions()` -> {structure_number: row}.

Paths: default engine/output/decision_log.csv; override with env DECISION_LOG_PATH (tests)
or the `path=` argument. engine/output/bridges.json can be overridden with env BRIDGES_JSON.
"""
from __future__ import annotations

import csv
import json
import os
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:  # POSIX file lock so the UI process and an outputs.py run can't interleave rows
    import fcntl
except ImportError:  # pragma: no cover (Windows)
    fcntl = None

ET = ZoneInfo("America/New_York")
ENGINE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = ENGINE_DIR / "output"
COLUMNS = ["who", "when", "bridge", "bdept", "decision", "original", "edited", "note", "source", "email_draft"]
DECISIONS = ("Approve", "Edit", "Reject", "Withdrawn")
SOURCES = ("ui", "excel")
_LOCK = threading.Lock()


def log_path(path=None) -> Path:
    return Path(path or os.environ.get("DECISION_LOG_PATH") or OUTPUT_DIR / "decision_log.csv")


def bridges_path() -> Path:
    return Path(os.environ.get("BRIDGES_JSON") or OUTPUT_DIR / "bridges.json")


def now_et() -> str:
    return datetime.now(ET).isoformat(timespec="seconds")


def _json_cell(v) -> str:
    if v in (None, "", {}, []):
        return ""
    return v if isinstance(v, str) else json.dumps(v, sort_keys=True, ensure_ascii=False)


def ensure_log(path=None) -> Path:
    p = log_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists() or p.stat().st_size == 0:
        with p.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(COLUMNS)
        return p
    with p.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        have = list(reader.fieldnames or [])
        rows = list(reader)
    if have == COLUMNS:
        return p
    # Upgrade an older log (missing email_draft, or any other new column) without dropping rows.
    fields = list(dict.fromkeys(have + [c for c in COLUMNS if c not in have]))
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})
    tmp.replace(p)
    return p


def bdept_from_sn(sn: str) -> str:
    return f"{sn[0]}-{sn[1:3]}-{sn[3:6]}"


def append_decision(who, bridge, decision, original=None, edited=None, note="", source="ui",
                    bdept=None, when=None, path=None, email_draft=None) -> dict:
    """Append one row and return it as a dict. Raises ValueError on bad input (nothing is written)."""
    who = (who or "").strip()
    decision = (decision or "").strip().capitalize()
    if not who:
        raise ValueError("who is required (engineer name)")
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}, got {decision!r}")
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, got {source!r}")
    if not bridge:
        raise ValueError("bridge (structure_number) is required")
    row = {
        "who": who, "when": when or now_et(), "bridge": bridge,
        "bdept": bdept or bdept_from_sn(bridge), "decision": decision,
        "original": _json_cell(original), "edited": _json_cell(edited),
        "note": (note or "").strip(), "source": source,
        "email_draft": _json_cell(email_draft),
    }
    p = ensure_log(path)
    with _LOCK, p.open("a", newline="", encoding="utf-8") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            csv.DictWriter(f, fieldnames=COLUMNS).writerow(row)
            f.flush()
        finally:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_UN)
    return row


def read_log(path=None) -> list[dict]:
    p = log_path(path)
    if not p.exists():
        return []
    with p.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for c in COLUMNS:
            r.setdefault(c, "")
    return rows


def latest_decisions(path=None) -> dict[str, dict]:
    """{structure_number: newest non-Withdrawn row}.

    The log is append-only, so a Withdrawn row does not delete earlier rows; it
    clears the current decision so the bridge is undecided again.
    """
    out = {}
    for r in read_log(path):
        if (r.get("decision") or "").strip() == "Withdrawn":
            out.pop(r.get("bridge"), None)
        elif r.get("bridge"):
            out[r["bridge"]] = r
    return out


def latest_row(bridge, path=None, include_withdrawn=True) -> dict | None:
    """Most recent log row for a structure number, or None."""
    rows = [r for r in read_log(path) if r.get("bridge") == bridge]
    if not include_withdrawn:
        rows = [r for r in rows if (r.get("decision") or "").strip() != "Withdrawn"]
    return rows[-1] if rows else None


def shown_original(b: dict) -> dict:
    """The 'as shown' snapshot stored in `original`: group, suggested_action, est_cost."""
    return {"group": b.get("group"), "suggested_action": b.get("suggested_action") or suggested_action(b),
            "est_cost": b.get("est_cost")}


def nbi_status(b: dict):
    """K = closed, E = temporary structure. Sample exports nbi_status; engine reasons mention Item 41."""
    s = b.get("nbi_status")
    if s in ("K", "E"):
        return s
    reasons = " ".join(b.get("reasons") or [])
    if "Item 41=K" in reasons or "status K" in reasons or "bridge is closed" in reasons.lower() or "Closed (Item 41=K)" in reasons:
        return "K"
    if "Item 41=E" in reasons or "status E" in reasons or "temporary structure" in reasons.lower() or "Temporary structure (Item 41=E" in reasons:
        return "E"
    return s


def lowest_rating(b: dict):
    vals = []
    for src in (b.get("report_ratings"), b.get("nbi_ratings")):
        if not src:
            continue
        for k in ("deck", "super", "sub"):
            v = src.get(k)
            if isinstance(v, int):
                vals.append(v)
    return min(vals) if vals else None


def suggested_action(b: dict) -> str:
    """Plain-English next step derived from bridges.json fields (used until the engine adds its own
    `suggested_action` field). The UI gets it from the server (bridge["suggested_action"]).
    Wording varies by trigger so a closed bridge, a temp structure, a rating-2 safety call,
    and an Immediate-but-Minor coding issue are not written the same way."""
    g, path = b.get("group"), b.get("buying_path")
    status = nbi_status(b)
    low = lowest_rating(b)
    findings = b.get("findings") or []
    imm = [f for f in findings if f.get("urg") == "Immediate"]
    minor_only = bool(imm) and all((f.get("sev") or "") == "Minor" for f in imm)
    if g == "act" and status == "K":
        return "Closed: confirm the closure is secure and move the repair forward; not an emergency dispatch"
    if g == "act" and status == "E":
        return "Temporary structure in place: site check first; do not treat the old rating alone as a closure order"
    if g == "act" and low is not None and low <= 2 and not minor_only:
        return "Safety: consider load posting or closure now — a district bridge engineer safety call, not a contract question"
    if g == "act" and minor_only:
        return "Check coding: Immediate label on a Minor finding (e.g. graffiti). Confirm before treating as a safety emergency"
    if g == "act" and b.get("est_cost") is None:
        return "Today: site visit / emergency temp repair scope; price pending pay-item match"
    if g == "act":
        return "Urgent: engineer review now; temporary repair scope only, permanent fix goes to bid"
    if g == "contract":
        return {"over_50k_advertised_sealed_bid": "Draft invitation for bids (advertised sealed bid)",
                "10k_50k_three_written_quotes": "Draft quote request (written scope, 3 written quotes)",
                "under_10k_sound_business_practices": "Draft contractor work order (sound business practices)"
                }.get(path, "Draft contractor request; price the work first")
    if g == "verify":
        return "Confirm the newest report ratings and update the NBI record"
    if g == "plan":
        return "Draft in-house work order and schedule with the district crew"
    if g == "none":
        return "No action; keep the inspection cycle"
    return "No report on file; schedule an inspection"


def import_review_xlsx(xlsx_path, who="excel import", when=None, path=None, bridges=None) -> dict:
    """Import the Decision column of review.xlsx into the shared log (source="excel").

    See the module docstring. Returns counts. Needs openpyxl (already required for review.xlsx).
    """
    from openpyxl import load_workbook  # local import: the UI never needs it

    if bridges is None:
        bp = bridges_path()
        bridges = json.loads(bp.read_text()) if bp.exists() else []
    by_dept = {b["bdept"]: b for b in bridges}
    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    col = {h.lower().replace("\u2019", "'"): i for i, h in enumerate(header)}

    def cell(r, name):
        i = col.get(name.lower())
        v = r[i] if i is not None and i < len(r) else None
        return None if v is None or str(v).strip() == "" else v

    latest = {k: v for k, v in latest_decisions(path).items() if v["source"] == "excel"}
    res = {"imported": 0, "skipped_blank": 0, "skipped_duplicate": 0, "skipped_unknown_bridge": 0}
    for r in rows:
        dec = cell(r, "Decision")
        if dec is None:
            res["skipped_blank"] += 1
            continue
        dept = str(cell(r, "Bridge ID") or "").strip()
        b = by_dept.get(dept)
        if not b:
            res["skipped_unknown_bridge"] += 1
            continue
        original = shown_original(b)
        edited = {}
        sheet = {"suggested_action": cell(r, "Suggested action"), "est_cost": cell(r, "Estimated cost"),
                 "buying_path": cell(r, "How we can hire") or cell(r, "Buying path"), "earliest_start": cell(r, "Earliest start")}
        shown = {"suggested_action": original["suggested_action"], "est_cost": b.get("est_cost"),
                 "buying_path": b.get("buying_path"), "earliest_start": b.get("earliest_start")}
        if str(dec).strip().capitalize() == "Edit":
            for k, v in sheet.items():
                if v is not None and str(v) != str(shown[k]):
                    edited[k] = v
        note = str(cell(r, "Engineer's note") or "")
        cand = {"decision": str(dec).strip().capitalize(), "note": note,
                "edited": _json_cell(edited), "original": _json_cell(original)}
        last = latest.get(b["structure_number"])
        if last and all(last[k] == v for k, v in cand.items()):
            res["skipped_duplicate"] += 1
            continue
        row = append_decision(who, b["structure_number"], dec, original=original, edited=edited or None,
                              note=note, source="excel", bdept=dept, when=when, path=path)
        latest[b["structure_number"]] = row
        res["imported"] += 1
    return res
