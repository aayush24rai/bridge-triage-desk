#!/usr/bin/env python3
"""Thin adapter: map this engine's outputs onto CONTEXT.md's file names and group keys.

Writes (does not touch existing clerk_drafts/):
  engine/output/bridges.json
  engine/output/review.xlsx
  engine/output/work_orders_draft.csv   (STATUS = "Draft - awaiting approval")

Group map (our label -> CONTEXT key):
  Act now -> act
  Needs a contractor -> contract
  Records disagree, please check -> verify
  Plan -> plan
  No action -> none
  no report on file and No action -> noreport

Group sub-label: "Records disagree: database pending update" maps to `verify` (see `sub_label` / `group_label`).
Reasons are plain sentences; the evidence (report file + page, database field) is kept in the separate `evidence` field.
This engine follows the newer answers in the data doc, not CONTEXT.md section 7. See README.md.
"""
from __future__ import annotations
import csv, json, re
from datetime import datetime
from pathlib import Path
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter
from paths import context_out_dir
from rules import procurement_path, pick_unpriced_path, NO_BID_ITEM, NO_QUANTITY, UNITS_DIFFER
from triage import nbi_deg, S
from cost_order import as_number, order_frames

GROUP_MAP = {
    "Act now": "act",
    "Needs a contractor": "contract",
    "Records disagree, please check": "verify",
    "Plan": "plan",
    "No action": "none",
}
COLORS = {"act": "F8696B", "contract": "F4B183", "verify": "FFC000", "plan": "9DC3E6", "none": "C6E0B4", "noreport": "D9D9D9"}

def _ev_items(text, report_date=""):
    """Turn the native evidence string into evidence items (report file + page; database field) with a plain description."""
    text = text or ""
    items = []
    d = f" dated {report_date}" if report_date else ""
    insp = bool(re.search(r"\binspector\b|grok-inspector|INSPECTOR_BOT", text, re.I))
    m = re.search(r"([^/\s]+\.(?:pdf|json))\s+p\.(\d+)", text, re.I)
    page = int(m.group(2)) if m else (int(p.group(1)) if (p := re.search(r"p\.(\d+)", text, re.I)) else None)
    if insp:
        items.append({"source": "Inspector", "page": page, "text": f"Inspector report{d}" + (f", page {page}" if page else "")})
    elif m:
        items.append({"source": m.group(1), "page": int(m.group(2)), "text": f"Inspection report{d}, page {m.group(2)}"})
    if "DERIVED" in text or (not m and not insp):
        fields = re.findall(r"[A-Z][A-Z0-9_]+_\d{3}[A-Z]?(?:=\w+)?", text)
        what = ("database field " + ", ".join(dict.fromkeys(fields))) if fields else "database record"
        if "PUBLIC_storm" in text: items.append({"source": "PUBLIC_storm_events.csv", "page": None, "text": "NOAA storm events record"})
        else: items.append({"source": "DERIVED_bridges.csv", "page": None, "text": f"NBI {what}"})
    return items

def _num(v):
    v = S(v)
    if v.isdigit():
        return int(v)
    return v or None

def context_group(row):
    g = GROUP_MAP.get(row.group, "none")
    if S(row.source).startswith("DB fallback") and g == "none":
        return "noreport"
    return g

def write_context_outputs(bg, ac, wo):
    out = context_out_dir()
    out.mkdir(parents=True, exist_ok=True)
    bg, _, _, _ = order_frames(bg, None)
    bridges = []
    for _, b in bg.iterrows():
        sn = b.structure_number_008
        fa = ac[(ac.structure_number_008 == sn) & (ac.level == "finding")]
        costs = pd.to_numeric(fa.est_cost, errors="coerce").dropna()
        lows = pd.to_numeric(fa.est_cost_low, errors="coerce").dropna() if "est_cost_low" in fa.columns else costs
        highs = pd.to_numeric(fa.est_cost_high, errors="coerce").dropna() if "est_cost_high" in fa.columns else costs
        est = float(costs.sum()) if len(costs) else None
        est_low = float(lows.sum()) if len(lows) else None
        est_high = float(highs.sum()) if len(highs) else None
        buy, start, crew = "unknown", None, None
        contr = fa[fa.needs_contractor == "Y"]
        if len(contr):
            row = contr.sort_values("action_id").iloc[0]
            ch = pd.to_numeric(contr.est_cost_high, errors="coerce").dropna() if "est_cost_high" in contr.columns else pd.to_numeric(contr.est_cost, errors="coerce").dropna()
            if len(ch):
                buy = procurement_path(float(ch.sum()))
            else:
                buy = pick_unpriced_path([S(x) for x in contr.procurement_path])
            start = S(row.earliest_start) or None
            crew = S(row.assigned_crew) or None
        elif len(fa):
            row = fa.sort_values("earliest_start").iloc[0] if fa.earliest_start.fillna("").ne("").any() else fa.iloc[0]
            buy = S(row.procurement_path) or "unknown"
            start = S(row.earliest_start) or None
            crew = S(row.assigned_crew) or None
        ev = _ev_items(S(b.evidence), S(b.report_date))
        findings = []
        for _, a in fa.sort_values("action_id").iterrows():
            part, _, desc = (a.finding or "").partition(": ")
            findings.append({"part": part.strip(), "desc": desc.strip(), "sev": S(a.severity), "urg": S(a.urgency), "contract": a.needs_contractor == "Y"})
        used = S(b.ratings_used).split("/")
        db = S(b.db_ratings).split("/")
        def pack(vals):
            keys = ("deck", "super", "sub", "channel", "culvert")
            return {k: _num(vals[i]) if i < len(vals) else None for i, k in enumerate(keys)}
        g = context_group(b)
        flags = [x.strip() for x in S(b.labels).split(" | ") if x.strip()] if "labels" in b.index else []
        reasons = [S(b.reason)]
        if S(b.other_flags):
            reasons += [x.strip() for x in S(b.other_flags).split(" | ") if x.strip()]
        reasons += [f for f in flags if f not in reasons]
        sub = S(b.sub_label) if "sub_label" in b.index else ""
        bridges.append({
            "structure_number": sn,
            "bdept": b.bridge.split("/")[0],
            "bin": sn[6:9],
            "town": S(b.town),
            "lat": nbi_deg(S(b.lat)),
            "lon": -nbi_deg(S(b.lon)),
            "group": g,
            "group_label": sub or S(b.group),
            "sub_label": sub or None,
            "reasons": reasons,
            "flags": flags,
            "evidence": ev,
            "nbi_ratings": {**pack(db), "date": None},
            "report_ratings": ({**pack(used), "date": S(b.report_date) or None, "source": S(b.newest_report) or None} if not S(b.source).startswith("DB fallback") else None),
            "records_disagree": S(b.group) == "Records disagree, please check" or "disagree" in S(b.other_flags) or "disagree" in S(b.labels if "labels" in b.index else "") or bool(sub),
            "contract_needed": int(b.n_urgent_contractor or 0) > 0 or S(b.group) == "Needs a contractor",
            "findings": findings,
            "est_cost": est,
            "est_cost_low": est_low,
            "est_cost_high": est_high,
            "cost_now": as_number(b["cost_now"]) if "cost_now" in b.index else None,
            "cost_if_wait": as_number(b["cost_if_wait"]) if "cost_if_wait" in b.index else None,
            "cost_of_waiting": as_number(b["cost_of_waiting"]) if "cost_of_waiting" in b.index else None,
            "priority_score": as_number(b["priority_score"]) if "priority_score" in b.index else None,
            "buying_path": buy,
            "earliest_start": start,
            "crew": crew,
            "who_acts": S(b.who_acts) if "who_acts" in b.index else "",
            "has_report": not S(b.source).startswith("DB fallback"),
        })
    (out / "bridges.json").write_text(json.dumps(bridges, indent=2, default=str) + "\n")

    # review.xlsx — one row per bridge that isn't none/noreport
    wb = Workbook()
    wb.properties.created = datetime(2026, 12, 5)
    wb.properties.modified = datetime(2026, 12, 5)
    wb.properties.creator = "triage-engine-adapter"
    ws = wb.active
    ws.title = "Review"
    cols = ["Bridge ID", "Town", "Group", "Cost now", "Cost if wait", "Cost of waiting", "Why", "Evidence", "Suggested action", "Estimated cost", "Estimated cost (low)", "Estimated cost (high)", "Buying path", "Earliest start", "Decision", "Engineer's note", "Flags", "Sub-label"]
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True); c.alignment = Alignment(wrap_text=True)
    # bg is already in group order, then cost of waiting (alphabetical if no costs).
    shown = [x for x in bridges if x["group"] not in ("none", "noreport")]
    for x in shown:
        ws.append([
            x["bdept"], x["town"], x["group"],
            x.get("cost_now"), x.get("cost_if_wait"), x.get("cost_of_waiting"),
            x["reasons"][0] if x["reasons"] else "",
            "; ".join(e["text"] for e in x["evidence"]),
            x.get("who_acts") or ("contractor request" if x["contract_needed"] else "crew work order"),
            x["est_cost"], x.get("est_cost_low"), x.get("est_cost_high"), x["buying_path"], x["earliest_start"], "", "", " | ".join(x["flags"]), x["sub_label"] or ""
        ])
        ws.cell(ws.max_row, 3).fill = PatternFill("solid", fgColor=COLORS.get(x["group"], "FFFFFF"))
    dv = DataValidation(type="list", formula1='"Approve,Edit,Reject"', allow_blank=True)
    ws.add_data_validation(dv)
    if ws.max_row >= 2:
        dec = get_column_letter(cols.index("Decision") + 1)
        dv.add(f"{dec}2:{dec}{ws.max_row}")
    for i, w in enumerate([14, 16, 12, 16, 16, 18, 70, 40, 28, 14, 14, 14, 36, 14, 14, 30, 70, 34], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "C2"
    wb.save(out / "review.xlsx")

    # work_orders_draft.csv — same columns as SIMULATED_work_orders.csv
    # Prefer the engine's proposed_work_orders (MassDOT-owned crew jobs not already in hand).
    # STATUS is "Draft - awaiting approval" as specified in CONTEXT.md section 8.
    from paths import out_dir
    src = out_dir() / "proposed_work_orders.csv"
    cols = list(wo.columns)
    rows = []
    if src.exists():
        prop = pd.read_csv(src, dtype=str).fillna("")
        for _, r in prop.iterrows():
            rec = {c: S(r[c]) if c in r.index else "" for c in cols}
            rec["STATUS"] = "Draft - awaiting approval"
            rows.append(rec)
    pd.DataFrame(rows, columns=cols).to_csv(out / "work_orders_draft.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    print(f"adapter: {len(bridges)} bridges -> {out / 'bridges.json'}; review.xlsx {len(shown)} rows; {len(rows)} draft work orders")
