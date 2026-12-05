#!/usr/bin/env python3
"""Import engineer decisions from a filled Excel sheet into the ONE shared decision log
(engine/output/decision_log.csv) through engine/decision_log.py. Append-only; rows use that module's columns:
who, when, bridge, bdept, decision, original, edited, note, source, email_draft.

Usage:
  python3 apply_decisions.py engine/output/review.xlsx --who "Your Name"                  # one row per bridge (review.xlsx)
  python3 apply_decisions.py engine/triage_desk/out/triage_workbook.xlsx --who "Your Name"  # one row per action (detailed workbook)

For the detailed workbook, the action id is stored inside the `original` JSON (key "action_id") so the engine can
read decisions back per action. A row identical to the latest one for the same action is skipped.
"""
import argparse, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # engine/ -> decision_log.py
import pandas as pd
from openpyxl import load_workbook
import decision_log as dl
from paths import decision_log_path, out_dir

GROUP_KEY = {"act now": "act", "needs a contractor": "contract", "records disagree": "verify", "plan": "plan", "no action": "none"}

def key_for(label):
    s = str(label or "").strip().lower()
    for k, v in GROUP_KEY.items():
        if s.startswith(k): return v
    return s

def import_actions(xlsx, who, log):
    bg = pd.read_csv(out_dir() / "bridge_groups.csv", dtype=str).fillna("")
    sn_of = dict(zip(bg.bridge, bg.structure_number_008))
    ws = load_workbook(xlsx, data_only=True)["Actions"]
    hdr = [c.value for c in ws[1]]; ix = {h: i for i, h in enumerate(hdr)}
    last = {}
    for r in dl.read_log(log):
        try: aid = __import__("json").loads(r.get("original") or "{}").get("action_id")
        except ValueError: aid = None
        if aid: last[aid] = r
    res = {"imported": 0, "skipped_blank": 0, "skipped_duplicate": 0, "skipped_no_name": 0}
    for row in ws.iter_rows(min_row=2, values_only=True):
        dec = (row[ix["Decision (Approve/Edit/Reject)"]] or "").strip()
        if dec not in ("Approve", "Edit", "Reject"): res["skipped_blank"] += 1; continue
        name = (row[ix["Engineer name"]] or who or "").strip()
        if not name: res["skipped_no_name"] += 1; continue
        aid, br = row[ix["action_id"]], row[ix["bridge"]]
        gkey = key_for(row[ix["group"]])
        cost = row[ix["est_cost"]]
        original = {"group": gkey, "suggested_action": dl.suggested_action({"group": gkey}), "est_cost": cost if cost not in ("", None) else None, "action_id": aid}
        edited = {}
        if dec == "Edit":
            go, so = row[ix["Group override (if Edit)"]], row[ix["Start date override (if Edit)"]]
            if go: edited["group"] = key_for(go)
            if so: edited["earliest_start"] = str(so)[:10]
        note = (row[ix["Engineer notes"]] or "").strip()
        prev = last.get(aid)
        if prev and prev["decision"] == dec and prev["note"] == note and prev["edited"] == dl._json_cell(edited): res["skipped_duplicate"] += 1; continue
        sn = sn_of.get(br)
        if not sn: res["skipped_blank"] += 1; continue
        new = dl.append_decision(name, sn, dec, original=original, edited=edited or None, note=note, source="excel", bdept=br.split("/")[0], path=log)
        last[aid] = new; res["imported"] += 1
    return res

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("xlsx"); ap.add_argument("--who", default=""); ap.add_argument("--log", default=str(decision_log_path()))
    a = ap.parse_args()
    names = load_workbook(a.xlsx, read_only=True).sheetnames
    if "Actions" in names:
        res = import_actions(a.xlsx, a.who, a.log)
    else:
        res = dl.import_review_xlsx(a.xlsx, who=a.who or "excel import", path=a.log)
    print(f"decision log {a.log}: {res}")

if __name__ == "__main__":
    main()
