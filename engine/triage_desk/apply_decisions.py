#!/usr/bin/env python3
"""Read a filled triage_workbook.xlsx and APPEND engineer decisions to outputs/decision_log.csv (append-only; never rewrites rows).
Usage: python3 apply_decisions.py path/to/filled.xlsx [--who NAME]
A row is logged only if (action_id, decision, overrides, notes) differs from the last logged entry for that action."""
import argparse, csv, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from openpyxl import load_workbook
from paths import decision_log_path

DEFAULT_LOG = decision_log_path()
COLS = ["timestamp", "who", "bridge", "action_id", "decision", "field_changed", "old_value", "new_value", "note"]
ET = timezone(timedelta(hours=-5))

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("xlsx"); ap.add_argument("--who", default=""); ap.add_argument("--log", default=str(DEFAULT_LOG))
    a = ap.parse_args()
    log = Path(a.log)
    ws = load_workbook(a.xlsx, data_only=True)["Actions"]
    hdr = [c.value for c in ws[1]]; ix = {h: i for i, h in enumerate(hdr)}
    seen = {}
    if log.exists():
        with log.open(newline="") as f:
            for r in csv.DictReader(f): seen[(r["action_id"], r["field_changed"])] = (r["decision"], r["new_value"], r["note"])
    new = []
    now = datetime.now(ET).isoformat(timespec="seconds")
    for row in ws.iter_rows(min_row=2, values_only=True):
        dec = (row[ix["Decision (Approve/Edit/Reject)"]] or "").strip()
        if dec not in ("Approve", "Edit", "Reject"): continue
        who = (row[ix["Engineer name"]] or a.who or "").strip()
        note = (row[ix["Engineer notes"]] or "").strip()
        aid, br = row[ix["action_id"]], row[ix["bridge"]]
        changes = [("decision", "", dec)]
        if dec == "Edit":
            go, so = row[ix["Group override (if Edit)"]], row[ix["Start date override (if Edit)"]]
            if go: changes.append(("group", row[ix["group"]], str(go)))
            if so: changes.append(("earliest_start", row[ix["earliest_start"]] or "", str(so)[:10]))
        for field, old, val in changes:
            if seen.get((aid, field)) == (dec, val, note): continue
            new.append(dict(timestamp=now, who=who, bridge=br, action_id=aid, decision=dec, field_changed=field, old_value=old, new_value=val, note=note))
    write_hdr = not log.exists()
    with log.open("a", newline="") as f:
        w = csv.DictWriter(f, COLS)
        if write_hdr: w.writeheader()
        w.writerows(new)
    print(f"appended {len(new)} decision rows to {log}")

if __name__ == "__main__":
    main()
