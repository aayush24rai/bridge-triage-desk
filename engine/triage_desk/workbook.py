"""Excel workbook for engineers: one row per action, Approve/Edit/Reject dropdown, notes, summary. Deterministic content.

Bridge order inside a group is cost of waiting (see cost_order.py): cost if wait minus cost now,
using midpoints from the prediction-model file when it is present, else alphabetical by bridge ID.
"""
from datetime import datetime
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import PatternFill, Font, Alignment
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter
from cost_order import as_number, order_frames, sort_note

COLORS = {"Act now": "F8696B", "Records disagree, please check": "FFC000", "Needs a contractor": "F4B183", "Plan": "9DC3E6", "No action": "C6E0B4"}
ACOLS = ["action_id", "bridge", "town", "group", "reason", "finding", "urgency", "severity", "needs_contractor", "contractor_basis", "evidence",
         "price_item", "low_bid_unit_price", "price_unit", "price_contract", "est_cost", "est_cost_low", "est_cost_high", "price_note", "procurement_path",
         "assigned_crew", "earliest_start", "schedule_reason", "who_acts", "in_hand_wo"]
EDIT = ["Decision (Approve/Edit/Reject)", "Engineer name", "Engineer notes", "Group override (if Edit)", "Start date override (if Edit)"]

def _xl(v):
    n = as_number(v)
    if n is None and not isinstance(v, (int, float)):
        if v is None:
            return ""
        try:
            if pd.isna(v):
                return ""
        except TypeError:
            pass
        return v
    if isinstance(v, float) and v != v:
        return ""
    try:
        if pd.isna(v):
            return ""
    except TypeError:
        pass
    return v

def build(bg, ac, path, assumptions, jack=None, cost_path=None):
    bg, ac, source, used = order_frames(bg, ac, cost_path=cost_path)
    wb = Workbook()
    wb.properties.created = datetime(2026, 12, 5); wb.properties.modified = datetime(2026, 12, 5); wb.properties.creator = "triage-engine"
    ws = wb.active; ws.title = "Actions"
    ws.append(ACOLS + EDIT)
    for c in ws[1]: c.font = Font(bold=True); c.alignment = Alignment(wrap_text=True)
    for _, a in ac.iterrows():
        ws.append([("" if (a[k] is None or (isinstance(a[k], float) and a[k] != a[k])) else a[k]) for k in ACOLS] + [a.decision or "", "", "", "", ""])
        ws.cell(ws.max_row, 4).fill = PatternFill("solid", fgColor=COLORS[a.group])
    n = ws.max_row
    dv = DataValidation(type="list", formula1='"Approve,Edit,Reject"', allow_blank=True); ws.add_data_validation(dv)
    dcol = get_column_letter(len(ACOLS) + 1); dv.add(f"{dcol}2:{dcol}{n}")
    gv = DataValidation(type="list", formula1='"Act now,Records disagree,Needs a contractor,Plan,No action"', allow_blank=True); ws.add_data_validation(gv)
    gcol = get_column_letter(len(ACOLS) + 4); gv.add(f"{gcol}2:{gcol}{n}")
    for i, w in enumerate([22, 14, 14, 22, 60, 50, 10, 10, 8, 30, 50, 40, 10, 6, 30, 12, 40, 40, 14, 12, 50, 30, 14, 16, 16, 40, 18, 16], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "C2"; ws.auto_filter.ref = f"A1:{get_column_letter(len(ACOLS)+len(EDIT))}{n}"
    # Bridges sheet
    wb2 = wb.create_sheet("Bridges")
    bcols = ["bridge", "town", "group", "cost_now", "cost_if_wait", "cost_of_waiting", "reason", "evidence", "other_flags", "source", "newest_report", "report_date", "ratings_used", "db_ratings", "db_condition", "status_041", "n_actions", "n_urgent_contractor", "n_conflicts", "sub_label", "labels", "who_acts"]
    wb2.append(bcols)
    for c in wb2[1]: c.font = Font(bold=True)
    for _, b in bg.iterrows():
        wb2.append([_xl(b[k]) if k in b.index else "" for k in bcols])
        wb2.cell(wb2.max_row, 3).fill = PatternFill("solid", fgColor=COLORS[b.group])
    for col, width in (("A", 16), ("B", 16), ("C", 28), ("D", 16), ("E", 16), ("F", 18), ("G", 60)):
        wb2.column_dimensions[col].width = width
    wb2.freeze_panes = "B2"
    # Summary
    sm = wb.create_sheet("Summary", 0)
    sm.append(["MassDOT Bridge Triage Desk - engineer review (DRAFT; nothing is sent until approved)"]); sm["A1"].font = Font(bold=True, size=14)
    sm.append(["As of 2026-12-05. Fill the Decision column on 'Actions'; then run engine/apply_decisions.py to log decisions."])
    sm.append([]); sm.append(["Group", "Bridges", "Actions"])
    for g in COLORS:
        sm.append([g, int((bg.group == g).sum()), int((ac.group == g).sum())]); sm.cell(sm.max_row, 1).fill = PatternFill("solid", fgColor=COLORS[g])
    sm.append(["Total", len(bg), len(ac)])
    urg = ac[ac.urgency.isin(["Immediate", "ASAP"])]
    sm.append([]); sm.append(["Urgent findings (Immediate/ASAP)", len(urg)]); sm.append(["...needing a contractor", int((urg.needs_contractor == "Y").sum())])
    f = ac[ac.level == "finding"]
    sm.append(["Findings with a bid price item", int((f.price_item.fillna("") != "no price match").sum())]); sm.append(["...with a computed total", int(f.est_cost.notna().sum())]); sm.append(["...of which are converted estimates (low < high)", int((pd.to_numeric(f.est_cost_low, errors="coerce") < pd.to_numeric(f.est_cost_high, errors="coerce")).sum()) if "est_cost_low" in f.columns else 0])
    sm.append(["Findings with no price match", int((f.price_item == "no price match").sum())])
    sm.append([]); sm.append(["Within-group order", sort_note(source, used)]); sm.cell(sm.max_row, 1).font = Font(bold=True)
    sm.append([]); sm.append(["Jack's answers (data doc Section B, read 2026-12-05 11:37 ET)"]); sm.cell(sm.max_row, 1).font = Font(bold=True)
    for k, v in (jack or {}).items(): sm.append([k, v])
    sm.append([]); sm.append(["Still provisional (engine assumption where Jack was silent, blank or provisional)"]); sm.cell(sm.max_row, 1).font = Font(bold=True)
    for k, v in assumptions.items(): sm.append([k, v])
    sm.column_dimensions["A"].width = 40; sm.column_dimensions["B"].width = 120
    wb.save(path)
