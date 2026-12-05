#!/usr/bin/env python3
"""Problem A (missing risk components) + Problem B (report vs dataset conflicts) + expert alerts.
Inputs: outputs/reports.csv, outputs/defs.csv (from parse_reports.py) and repo data/bridges CSVs.
Outputs: missing_components.csv, missing_summary.csv, conflicts.csv, conflict_summary.csv,
         bridge_status.csv, alerts.csv, alerts.md, headline.json. Deterministic (AS_OF fixed)."""
import csv, json, re
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
from paths import raw_dir, parsed_dir
from datetime import date
import pandas as pd

AS_OF = date(2026, 12, 5)
REPO = raw_dir()
PARSED = parsed_dir()
OUT = _Path(__file__).resolve().parent / "out"
S = lambda x: "" if pd.isna(x) else str(x).strip()

db = pd.read_csv(REPO / "DERIVED_bridges.csv", dtype=str).fillna("")
el = pd.read_csv(REPO / "DERIVED_elements.csv", dtype=str).fillna("")
wo = pd.read_csv(REPO / "SIMULATED_work_orders.csv", dtype=str).fillna("")
crews = pd.read_csv(REPO / "SIMULATED_crews_calendar.csv", dtype=str).fillna("")
from inspector import merge_inspector_rows
rep = pd.read_csv(PARSED / "reports_full.csv", dtype=str).fillna("")
dfs = pd.read_csv(PARSED / "defs_full.csv", dtype=str).fillna("")
rep, dfs = merge_inspector_rows(rep, dfs, PARSED)
db["BDEPT"] = db.STRUCTURE_NUMBER_008.str[0] + "-" + db.STRUCTURE_NUMBER_008.str[1:3] + "-" + db.STRUCTURE_NUMBER_008.str[3:6]

def db_date(mmyy):
    s = mmyy.strip().zfill(4)
    if not s.isdigit(): return None
    mm, yy = int(s[:2]), int(s[2:])
    return date(2000 + yy if yy < 50 else 1900 + yy, mm, 1) if 1 <= mm <= 12 else None
def overall(vals):
    nums = [int(v) for v in vals if v.isdigit()]
    if not nums: return ""
    m = min(nums); return "G" if m >= 7 else ("F" if m >= 5 else "P")
def ym(d): return d.strftime("%Y-%m") if d else ""

# digital (non-OCR) reports are trusted for comparisons; OCR rows only count as "report exists but not machine-readable"
rep["digital"] = rep.parse_method != "tesseract-ocr"
dig = rep[rep.digital & (rep.in_200_bridge_set == "Y") & (rep.report_date != "")].copy()
dig = dig.copy()
dig["_trust"] = dig.parse_method.map(lambda x: {"grok-inspector": 3, "pdftotext-layout": 2, "pdftotext-bbox": 2, "tesseract-ocr": 0}.get(str(x), 1))
dig = dig.sort_values(["structure_number_008", "report_date", "_trust"])
newest = dig.groupby("structure_number_008").tail(1).drop(columns=["_trust"], errors="ignore").set_index("structure_number_008")
prior = dig.groupby("structure_number_008").apply(lambda g: g.iloc[-2] if len(g) > 1 else None, include_groups=False).dropna()
ocr_only = set(rep[(~rep.digital)].br_dept_no) - set(dig.br_dept_no)

CONTRACTOR = re.compile(r"beam|girder|diaphragm|bearing|scour|undermin|abutment|pier|wingwall|pedestal|load rating|section loss|culvert barrel|stringer|floorbeam|breastwall", re.I)
WO_MATCH = [  # report element keyword -> work-order work types that would address it
    (r"joint", r"joint"), (r"wearing|deck|pothole|crack", r"deck|pothole"), (r"drain|scupper", r"drain"),
    (r"railing|guardrail|curb|parapet", r"railing"), (r"sign|graffiti", r"sign|graffiti"), (r"paint|coating|corro", r"paint"),
    (r"bearing", r"bearing|shoring"), (r"channel|debris|scour|undermin", r"debris|shoring"), (r"beam|girder|diaphragm|pedestal|abutment|pier|wingwall|stringer", r"shoring|vegetation|paint")]

missing_rows, conflicts, status_rows = [], [], []
for _, b in db.iterrows():
    sn = b.STRUCTURE_NUMBER_008; bd = b.BDEPT
    r = newest.loc[sn] if sn in newest.index else None
    has_rep = r is not None
    rd = date.fromisoformat(r.report_date) if has_rep else None
    dbd = db_date(b.DATE_OF_INSPECT_090)
    rdefs = dfs[(dfs.report_id == r.report_id)] if has_rep else dfs.iloc[0:0]
    bw = wo[wo.STRUCTURE_NUMBER_008 == sn]
    # ---------- Problem A: component presence ----------
    comps = {
        "deck_rating_058": (S(b.DECK_COND_058), S(r.deck_058) if has_rep else None),
        "super_rating_059": (S(b.SUPERSTRUCTURE_COND_059), S(r.super_059) if has_rep else None),
        "sub_rating_060": (S(b.SUBSTRUCTURE_COND_060), S(r.sub_060) if has_rep else None),
        "channel_rating_061": (S(b.CHANNEL_COND_061), S(r.channel_061) if has_rep else None),
        "culvert_rating_062": (S(b.CULVERT_COND_062), S(r.culvert_062) if has_rep else None),
        "scour_113": (S(b.SCOUR_CRITICAL_113), S(r.scour_113) if has_rep else None),
        "status_posting_041": (S(b.OPEN_CLOSED_POSTED_041), S(r.status_041) if has_rep else None),
        "fracture_critical_092A": (S(b.FRACTURE_092A), S(r.fracture_critical_flag) if has_rep else None),
        "inspection_date_090": (S(b.DATE_OF_INSPECT_090), S(r.report_date) if has_rep else None),
        "inspection_freq_091": (S(b.INSPECT_FREQ_MONTHS_091), S(r.inspect_freq_months) if has_rep else None),
        "load_rating_064_066": (S(b.OPERATING_RATING_064) if S(b.OPERATING_RATING_064) not in ("", "0") else "", (S(r.posting_text) if has_rep else None)),
        "temp_structure_103": (S(b.TEMP_STRUCTURE_103) or "", None if not has_rep else ""),
        "deficiency_urgency": ("", ("Y" if len(rdefs) else ("" if S(r.parse_method) != "pdftotext-bbox" else "none-noted")) if has_rep else None),
        "element_condition": ("Y" if (el.STRUCTURE_NUMBER_008 == sn).any() else "", "" if has_rep else None),
        "work_order_history": ("Y" if len(bw) else "", None),
    }
    for comp, (dv, rv) in comps.items():
        in_db = dv != ""
        if rv is None: rs = "no_report"
        else: rs = "present" if rv != "" else "missing"
        if comp == "temp_structure_103": in_db = True  # blank is a valid NBI code (not temporary); only report side matters
        if comp == "work_order_history": rs = "n/a"
        if comp == "deficiency_urgency": in_db = False
        cls = ("both_present" if in_db and rs == "present" else "missing_in_report" if in_db and rs == "missing" else
               "missing_in_dataset" if (not in_db) and rs == "present" else "missing_both" if (not in_db) and rs == "missing" else
               "no_report_dataset_only" if in_db else "no_report_and_missing_in_dataset")
        missing_rows.append(dict(structure_number_008=sn, br_dept_no=bd, town=b.TOWN, component=comp, dataset_value=dv,
                                 report_value="" if rv is None else rv, report_id=S(r.report_id) if has_rep else "", classification=cls))
    # ---------- Problem B: conflicts ----------
    def add(ctype, field, dbv, rv, mag, safety, note, page=""):
        newer = "report" if (rd and dbd and rd > dbd) else ("dataset" if (rd and dbd and dbd > rd) else "same_month/unknown")
        if rd and dbd and ym(rd) == ym(dbd): newer = "same_month"
        conflicts.append(dict(structure_number_008=sn, br_dept_no=bd, town=b.TOWN, conflict_type=ctype, field=field, dataset_value=dbv, report_value=rv,
                              magnitude=mag, newer_source=newer, report_date=S(r.report_date) if has_rep else "", dataset_inspect_date=ym(dbd),
                              safety_relevant="Y" if safety else "N", report_file=S(r.report_file) if has_rep else "", page=page, note=note))
    if has_rep:
        pg = S(r.ratings_page) or "1"
        for f_db, f_r, nm in [("DECK_COND_058", "deck_058", "Item 58 deck"), ("SUPERSTRUCTURE_COND_059", "super_059", "Item 59 superstructure"),
                              ("SUBSTRUCTURE_COND_060", "sub_060", "Item 60 substructure"), ("CHANNEL_COND_061", "channel_061", "Item 61 channel"),
                              ("CULVERT_COND_062", "culvert_062", "Item 62 culvert")]:
            dv, rv = S(b[f_db]), S(r[f_r])
            if dv and rv and dv != rv:
                if dv.isdigit() and rv.isdigit():
                    mag = int(rv) - int(dv)
                    add("rating_differs", f_db, dv, rv, mag, mag < 0 and int(rv) <= 4, ("downgrade" if mag < 0 else "upgrade") + f" {nm}", pg)
                else:
                    add("rating_differs", f_db, dv, rv, "", True, f"{nm}: N vs numeric", pg)
        od = overall([S(b.DECK_COND_058), S(b.SUPERSTRUCTURE_COND_059), S(b.SUBSTRUCTURE_COND_060), S(b.CULVERT_COND_062)])
        orr = overall([S(r.deck_058), S(r.super_059), S(r.sub_060), S(r.culvert_062)])
        if orr and S(b.BRIDGE_CONDITION) and orr != S(b.BRIDGE_CONDITION):
            add("overall_condition_differs", "BRIDGE_CONDITION", S(b.BRIDGE_CONDITION), orr, f"{S(b.BRIDGE_CONDITION)}->{orr}", orr == "P", "overall G/F/P (min of 58-60,62)", pg)
        if rd and dbd and ym(rd) != ym(dbd):
            months = (rd.year - dbd.year) * 12 + rd.month - dbd.month
            add("inspection_date_differs", "DATE_OF_INSPECT_090", ym(dbd), S(r.report_date), months, False, f"report is {months:+d} months vs dataset", "1")
        for f_db, f_r, nm, saf in [("OPEN_CLOSED_POSTED_041", "status_041", "Item 41 status/posting", True), ("SCOUR_CRITICAL_113", "scour_113", "Item 113 scour", True),
                                   ("INSPECT_FREQ_MONTHS_091", "inspect_freq_months", "Item 91 frequency", False)]:
            dv, rv = S(b[f_db]), S(r[f_r])
            if dv and rv and dv != rv:
                add(f"{f_r}_differs", f_db, dv, rv, "", saf, nm, "1" if f_r != "inspect_freq_months" else "2")
        if S(r.posting_text) and S(b.OPEN_CLOSED_POSTED_041) not in ("P", "R"):
            add("posting_required_not_in_dataset", "OPEN_CLOSED_POSTED_041", S(b.OPEN_CLOSED_POSTED_041), S(r.posting_text), "", True, "report recommends/has posting; dataset not posted", "")
        # deficiencies without a work order opened on/after report date
        after = bw[bw.DATE_OPENED >= S(r.report_date)]
        for _, d in rdefs.iterrows():
            if d.urgency not in ("Immediate", "ASAP"): continue
            text = f"{d.element} {d.description}"
            pats = [wp for rp, wp in WO_MATCH if re.search(rp, text, re.I)]
            hit = after[after.WORK_TYPE.str.contains("|".join(pats) if pats else "^$", case=False, regex=True)] if pats else after.iloc[0:0]
            needs_contr = bool(CONTRACTOR.search(text))
            if hit.empty:
                add("urgent_deficiency_no_work_order", "SIMULATED_work_orders", f"{len(after)} WOs after report", f"{d.urgency}/{d.severity}: {d.element} - {d.description}",
                    "", True, ("contractor-category (crews cannot do)" if needs_contr else "crew-category") + f"; def {d.def_id}", d.page)
        # internal inconsistencies inside the report
        for _, d in rdefs.iterrows():
            if (d.severity == "Minor" and d.urgency == "Immediate") or (d.severity in ("Critical", "Severe") and d.urgency == "Schedule"):
                add("report_internal_severity_urgency_mismatch", "defs.severity/urgency", "", f"{d.severity}/{d.urgency}: {d.element} - {d.description}", "", d.severity != "Minor", f"def {d.def_id}", d.page)
            if re.search(r"frozen|tipped|section loss|undermin|exposed rebar", d.description, re.I) and d.severity == "Minor":
                add("report_internal_severity_understated", "defs.severity", "", f"{d.severity}/{d.urgency}: {d.element} - {d.description}", "", True, f"structural finding rated Minor; def {d.def_id}", d.page)
        for f_r, comp in [("super_059", "SUPER"), ("sub_060", "SUB"), ("deck_058", "DECK")]:
            v = S(r[f_r])
            if v.isdigit() and int(v) <= 4 and S(r.parse_method) == "pdftotext-bbox" and not (rdefs.component == comp).any():
                add("report_internal_poor_rating_no_deficiency", f_r, "", v, "", True, f"{comp} rated {v} but no {comp} deficiency listed", "1")
        if S(r.status_041) in ("K", "E", "D") or S(b.OPEN_CLOSED_POSTED_041) in ("K", "E", "D"):
            pass
    # prior-cycle vs newest change
    if sn in prior.index:
        p = prior.loc[sn]
        for f_r, nm in [("deck_058", "deck"), ("super_059", "super"), ("sub_060", "sub")]:
            a, c = S(p[f_r]), S(r[f_r]) if has_rep else ""
            if a.isdigit() and c.isdigit() and int(c) - int(a) <= -2:
                add("prior_to_current_drop_2plus", f_r, f"prior {a} ({p.report_date})", c, int(c) - int(a), int(c) <= 4, f"{nm} dropped {int(a)-int(c)} points between cycles", "1")
            if a.isdigit() and c.isdigit() and int(c) > int(a) and not bw[(bw.DATE_OPENED >= S(p.report_date)) & (bw.DATE_OPENED <= S(r.report_date))].WORK_TYPE.str.contains("shoring|bearing|paint", case=False).any():
                add("rating_improved_without_repair_record", f_r, f"prior {a} ({p.report_date})", c, int(c) - int(a), False, f"{nm} improved with no matching repair WO between reports", "1")
    # overdue inspection (dataset date + freq, no newer report)
    freq = int(b.INSPECT_FREQ_MONTHS_091) if b.INSPECT_FREQ_MONTHS_091.isdigit() else None
    last = max([d for d in [dbd, rd] if d]) if (dbd or rd) else None
    due = None
    if last and freq:
        mm = last.month - 1 + freq; due = date(last.year + mm // 12, mm % 12 + 1, 1)
    status_rows.append(dict(structure_number_008=sn, br_dept_no=bd, town=b.TOWN, cluster=b.CLUSTER, db_condition=b.BRIDGE_CONDITION,
                            db_ratings=f"{b.DECK_COND_058}/{b.SUPERSTRUCTURE_COND_059}/{b.SUBSTRUCTURE_COND_060}", db_inspect=ym(dbd),
                            has_digital_report="Y" if has_rep else "N", ocr_only_report="Y" if (bd in ocr_only) else "N",
                            newest_report=S(r.report_id) if has_rep else "", report_date=S(r.report_date) if has_rep else "",
                            report_ratings=f"{S(r.deck_058)}/{S(r.super_059)}/{S(r.sub_060)}" if has_rep else "",
                            n_defs=len(rdefs), n_immediate=int((rdefs.urgency == "Immediate").sum()), n_asap=int((rdefs.urgency == "ASAP").sum()),
                            freq_months=b.INSPECT_FREQ_MONTHS_091, next_due=ym(due), overdue="Y" if due and due <= AS_OF else "N",
                            n_work_orders=len(bw), status_041=b.OPEN_CLOSED_POSTED_041, scour_113=b.SCOUR_CRITICAL_113, fracture_092A=b.FRACTURE_092A))

mc = pd.DataFrame(missing_rows); cf = pd.DataFrame(conflicts); st = pd.DataFrame(status_rows)
mc.to_csv(OUT / "missing_components.csv", index=False); cf.to_csv(PARSED / "conflicts_full.csv", index=False); st.to_csv(OUT / "bridge_status.csv", index=False)
ms = mc.pivot_table(index="component", columns="classification", values="structure_number_008", aggfunc="count", fill_value=0)
ms.to_csv(OUT / "missing_summary.csv")
cs = cf.groupby(["conflict_type", "newer_source", "safety_relevant"]).agg(n=("structure_number_008", "size"), bridges=("structure_number_008", "nunique")).reset_index()
cs.to_csv(OUT / "conflict_summary.csv", index=False)

# ---------- dataset-level data issues ----------
data_issues = []
cal = set(crews.CREW); woc = wo.CREW.value_counts()
for c, n in woc.items():
    if c not in cal: data_issues.append(("crew_not_in_calendar", c, f"{n} work orders reference crew {c}, absent from SIMULATED_crews_calendar.csv"))
data_issues.append(("bridge_without_work_orders", ",".join(sorted(set(db.STRUCTURE_NUMBER_008) - set(wo.STRUCTURE_NUMBER_008))), "bridge has zero work orders"))
data_issues.append(("contractor_rows_in_maintenance_wo", "", f"{int(wo.CREW.str.contains('CONTRACTOR').sum())} work orders assigned to *-CONTRACTOR although WO file is described as maintenance only"))
data_issues.append(("element_data_coverage", "", f"element condition for {el.STRUCTURE_NUMBER_008.nunique()} of 200 bridges"))
pd.DataFrame(data_issues, columns=["issue", "key", "detail"]).to_csv(OUT / "data_issues.csv", index=False)

# ---------- headline ----------
cnt = lambda q: int(q.sum())
hl = {
    "as_of": str(AS_OF),
    "bridges": 200,
    "report_pdfs_total": len(rep), "report_pdfs_digital_parsed_ok": cnt(rep.digital & (rep.parse_status == "ok")),
    "report_pdfs_ocr": cnt(~rep.digital), "report_pdfs_not_in_200_set": cnt(rep.in_200_bridge_set != "Y"),
    "bridges_with_digital_report": int(len(newest)), "bridges_with_only_scanned_report": len(ocr_only),
    "bridges_with_no_report": int(200 - len(newest) - len(ocr_only & set(db.BDEPT))),
    "deficiencies_parsed": len(dfs), "immediate": cnt(dfs.urgency == "Immediate"), "asap": cnt(dfs.urgency == "ASAP"),
    "A_component_cells": len(mc), "A_by_class": mc.classification.value_counts().to_dict(),
    "A_bridges_with_any_report_gap": int(mc[mc.classification.isin(["missing_in_report", "missing_both"])].structure_number_008.nunique()),
    "B_conflicts_total": len(cf), "B_bridges_with_conflict": int(cf.structure_number_008.nunique()) if len(cf) else 0,
    "B_by_type": cf.conflict_type.value_counts().to_dict(), "B_safety_relevant": cnt(cf.safety_relevant == "Y"),
    "B_downgrade_to_poor_not_in_dataset": int(cf[(cf.conflict_type == "overall_condition_differs") & (cf.report_value == "P")].structure_number_008.nunique()),
    "B_newer_source": cf.newer_source.value_counts().to_dict(),
    "overdue_inspections": cnt(st.overdue == "Y"),
}
(OUT / "headline.json").write_text(json.dumps(hl, indent=2))
print(json.dumps(hl, indent=2))

# ---------- OCR scanned vs digital twin cross-check ----------
tw = []
for _, s in rep[~rep.digital].iterrows():
    stem = s.report_id.replace("_SCANNED", "")
    twin = rep[rep.report_id == stem]
    t = twin.iloc[0] if len(twin) else None
    nd_s = int((dfs.report_id == s.report_id).sum()); nd_t = int((dfs.report_id == stem).sum()) if t is not None else ""
    tw.append(dict(scanned_report=s.report_id, digital_twin=stem if t is not None else "none", twin_folder=t.source_folder if t is not None else "",
                   ocr_ratings=f"{s.deck_058}/{s.super_059}/{s.sub_060}", twin_ratings=f"{t.deck_058}/{t.super_059}/{t.sub_060}" if t is not None else "",
                   ocr_defs=nd_s, twin_defs=nd_t, ocr_status=s.parse_status))
pd.DataFrame(tw).to_csv(OUT / "scanned_vs_digital.csv", index=False)
