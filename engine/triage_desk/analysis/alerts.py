#!/usr/bin/env python3
"""Build expert alerts (alerts.csv, alerts.md) from conflicts.csv, bridge_status.csv, reports/defs, data_issues.csv.
Drafts only: nothing is sent to anyone."""
import re
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
from paths import raw_dir, parsed_dir
import pandas as pd

PARSED = parsed_dir()
OUT = _Path(__file__).resolve().parent / "out"
REPO = raw_dir()
TEST = ["A-13-024", "C-20-004", "N-14-007", "B-16-586"]
cf = pd.read_csv(PARSED / "conflicts_full.csv", dtype=str).fillna("")
st = pd.read_csv(OUT / "bridge_status.csv", dtype=str).fillna("")
rep = pd.read_csv(PARSED / "reports_full.csv", dtype=str).fillna("")
dfs = pd.read_csv(PARSED / "defs_full.csv", dtype=str).fillna("")
db = pd.read_csv(REPO / "DERIVED_bridges.csv", dtype=str).fillna("")
di = pd.read_csv(OUT / "data_issues.csv", dtype=str).fillna("")
db["BDEPT"] = db.STRUCTURE_NUMBER_008.str[0] + "-" + db.STRUCTURE_NUMBER_008.str[1:3] + "-" + db.STRUCTURE_NUMBER_008.str[3:6]
dbi = db.set_index("STRUCTURE_NUMBER_008")
A = []
def add(sev, sn, issue, wrong, ev_r, ev_d, ask, group=""):
    town = dbi.loc[sn, "TOWN"] if sn in dbi.index else ""
    bd = dbi.loc[sn, "BDEPT"] + "/" + sn[6:9] if sn in dbi.index else ",".join((dbi.loc[x, "BDEPT"] + "/" + x[6:9]) if x in dbi.index else x for x in sn.split(","))
    A.append(dict(severity=sev, br_dept_no=bd, structure_number_008=sn if sn in dbi.index else "", town=town, test_bridge="Y" if bd.split("/")[0] in TEST else "N", issue_type=issue, whats_wrong=wrong,
                  evidence_report=ev_r, evidence_dataset=ev_d, question_for_expert=ask, suggested_group=group, assigned_to="Jack (engineering check) / District Bridge Engineer", status="DRAFT - not sent"))
newest = rep[rep.is_newest_for_bridge == "Y"].set_index("structure_number_008")
def rf(bd, page="1"):
    if bd in newest.index: return f"{newest.loc[bd, 'report_file']} p.{page}"
    return "no digital report"

# 1. ratings <= 3 (critical/serious) from newest report or dataset
for _, s in st.iterrows():
    bd = s.structure_number_008; b = dbi.loc[bd]
    vals = {"58": b.DECK_COND_058, "59": b.SUPERSTRUCTURE_COND_059, "60": b.SUBSTRUCTURE_COND_060, "61": b.CHANNEL_COND_061, "62": b.CULVERT_COND_062}
    rvals = {}
    if bd in newest.index:
        r = newest.loc[bd]; rvals = {"58": r.deck_058, "59": r.super_059, "60": r.sub_060, "61": r.channel_061, "62": r.culvert_062}
    low = {k: (vals[k], rvals.get(k, "")) for k in vals if (vals[k].isdigit() and int(vals[k]) <= 3) or (rvals.get(k, "").isdigit() and int(rvals[k]) <= 3)}
    if not low: continue
    status = b.OPEN_CLOSED_POSTED_041; temp = b.TEMP_STRUCTURE_103
    ctx = {"K": "bridge CLOSED (Item 41=K)", "E": "temporary structure in place (Item 41=E)", "D": "open with temporary shoring (Item 41=D)"}.get(status, f"Item 41={status} (open/posted)")
    desc = "; ".join(f"Item {k}: dataset {v[0]} / report {v[1] or 'n/a'}" for k, v in low.items())
    imm = dfs[(dfs.structure_number_008 == bd) & (dfs.urgency == "Immediate") & (dfs.report_id == (newest.loc[bd, "report_id"] if bd in newest.index else ""))]
    sev = "HIGH" if status in ("K", "E") else "CRITICAL"
    ask = ("Confirm the closure/temporary structure is still in place and the public is protected; confirm no further action beyond the planned replacement, so the agent does not raise 'Act now' every run."
           if status in ("K", "E") else "Rating of 3 or lower on an open bridge: confirm current condition, whether load posting/closure or emergency shoring is needed, and who acts this week.")
    add(sev, bd, "rating_3_or_lower", f"{desc}; {ctx}" + (f"; {len(imm)} 'Immediate' deficiencies in report" if len(imm) else ""),
        rf(bd), f"DERIVED_bridges: 058/059/060/061/062={b.DECK_COND_058}/{b.SUPERSTRUCTURE_COND_059}/{b.SUBSTRUCTURE_COND_060}/{b.CHANNEL_COND_061}/{b.CULVERT_COND_062}; 041={status}; 103={temp or 'blank'}; 090={b.DATE_OF_INSPECT_090}",
        ask, "Act now" if status not in ("K", "E") else "Act now (verify) - mitigated by closure/temporary structure")

# 2. downgrade to Poor in a report not reflected in dataset
for _, c in cf[cf.conflict_type == "overall_condition_differs"].iterrows():
    rows = cf[(cf.structure_number_008 == c.structure_number_008) & (cf.conflict_type == "rating_differs")]
    detail = "; ".join(f"{r.field} {r.dataset_value}->{r.report_value}" for _, r in rows.iterrows())
    same = c.newer_source == "same_month"
    add("CRITICAL" if not same else "HIGH", c.structure_number_008, "report_downgrade_to_poor_not_in_dataset",
        f"Dataset says {c.dataset_value}, report ({c.report_date}) implies Poor: {detail}" + (" - SAME inspection month in both, so one source is wrong" if same else f" - report is newer than dataset ({c.dataset_inspect_date})"),
        f"{c.report_file} p.{c.page or 1}", f"DERIVED_bridges BRIDGE_CONDITION={c.dataset_value}, DATE_OF_INSPECT_090={c.dataset_inspect_date}",
        "Confirm the report ratings from the report page; if correct, the NBI record must be updated and the bridge treated as Poor. Which value is authoritative?", "Records disagree, please check (+ Act now/Needs contractor per deficiencies)")

# 3. other rating downgrades (newer report) not already covered
covered = set(a["structure_number_008"] for a in A if a["issue_type"] == "report_downgrade_to_poor_not_in_dataset")
for bd, g in cf[(cf.conflict_type == "rating_differs")].groupby("structure_number_008"):
    if bd in covered: continue
    detail = "; ".join(f"{r.field} {r.dataset_value}->{r.report_value} ({r.magnitude})" for _, r in g.iterrows())
    add("HIGH", bd, "rating_differs_report_vs_dataset", f"Newer report ({g.iloc[0].report_date}) differs from dataset ({g.iloc[0].dataset_inspect_date}): {detail}",
        f"{g.iloc[0].report_file} p.{g.iloc[0].page or 1}", "DERIVED_bridges " + "; ".join(f"{r.field}={r.dataset_value}" for _, r in g.iterrows()),
        "Confirm report ratings (B4); approve using the newest report over the database (B1) for this bridge.", "Records disagree, please check")

# 4. Immediate deficiencies (newest reports)
for bd, g in dfs[(dfs.urgency == "Immediate") & dfs.report_id.isin(newest.report_id)].groupby("structure_number_008"):
    items = "; ".join(f"{r.element}: {r.description} ({r.severity}, p.{r.page})" for _, r in g.iterrows())
    minor_only = (g.severity == "Minor").all()
    mitig = dbi.loc[bd, "OPEN_CLOSED_POSTED_041"] in ("K", "E")
    add("MEDIUM" if minor_only else ("HIGH" if mitig else "CRITICAL"), bd, "immediate_deficiency" + ("_minor_severity" if minor_only else ""),
        f"{len(g)} 'Immediate' finding(s): {items}" + (" - urgency looks mis-coded (Minor severity marked Immediate)" if minor_only else "") + (f" - mitigated: dataset Item 41={dbi.loc[bd, 'OPEN_CLOSED_POSTED_041']} ({'closed' if dbi.loc[bd, 'OPEN_CLOSED_POSTED_041']=='K' else 'temporary structure'})" if mitig and not minor_only else ""),
        f"{g.iloc[0].report_file} p.{g.iloc[0].page}", f"DERIVED_bridges has no deficiency field (NBI does not carry findings); 041={dbi.loc[bd,'OPEN_CLOSED_POSTED_041']}",
        ("Is 'Immediate' correct for a Minor graffiti/sign finding, or should it be re-coded to Schedule? The agent will not override; please confirm." if minor_only else
         "Was the District Bridge Engineer notified and is a contractor engaged (crews cannot do structural steel/bearing/scour work)? Confirm action and date."),
        "No action / Plan (if re-coded)" if minor_only else "Act now + Needs a contractor")

# 5. urgent deficiency with no work order (contractor category)
for bd, g in cf[cf.conflict_type == "urgent_deficiency_no_work_order"].groupby("structure_number_008"):
    items = "; ".join(r.report_value for _, r in g.iterrows())
    contr = g.note.str.contains("contractor").sum()
    add("HIGH", bd, "urgent_deficiency_without_work_order", f"{len(g)} Immediate/ASAP finding(s) with no matching work order since the report ({contr} contractor-category): {items}",
        f"{g.iloc[0].report_file} p.{g.iloc[0].page or 1}", f"SIMULATED_work_orders: {g.iloc[0].dataset_value}, none matching",
        "Is this repair already tracked somewhere else (contract, design-build list)? If not, approve drafting a contractor request / work order.", "Needs a contractor" if contr else "Plan")

# 6. posting required but dataset not posted
for _, c in cf[cf.conflict_type == "posting_required_not_in_dataset"].iterrows():
    add("CRITICAL", c.structure_number_008, "posting_required_not_in_dataset", f"Report says {c.report_value}; dataset Item 41={c.dataset_value} (open, not posted)",
        f"{c.report_file}", f"DERIVED_bridges OPEN_CLOSED_POSTED_041={c.dataset_value}, OPERATING_RATING_064={dbi.loc[c.structure_number_008,'OPERATING_RATING_064']}",
        "Have posting signs been installed? If not, this is a public-safety action today; confirm and update Item 41.", "Act now")

# 7. structural findings rated Minor (internal inconsistency) - one alert per bridge
for bd, g in cf[cf.conflict_type == "report_internal_severity_understated"].groupby("structure_number_008"):
    if not g.report_file.isin(newest.report_file).any(): continue
    items = "; ".join(r.report_value for _, r in g.iterrows())
    add("MEDIUM", bd, "report_severity_understated", f"Structural finding(s) coded Minor: {items}", f"{g.iloc[0].report_file} p.{g.iloc[0].page or 1}", "n/a (report internal)",
        "Should these be re-coded Moderate/Severe? Agent keeps the inspector's code but flags it.", "Records disagree, please check")

# 8. big drop between prior and current cycle
for _, c in cf[cf.conflict_type == "prior_to_current_drop_2plus"].iterrows():
    add("HIGH", c.structure_number_008, "rating_drop_between_cycles", f"{c.note}: {c.dataset_value} -> {c.report_value}", f"{c.report_file} p.1 (vs prior-cycle report)", "n/a",
        "Rapid deterioration: confirm cause and whether inspection frequency should be shortened.", "Plan / Act now if <=4 structural")

# 9. fracture-critical bridges whose reports carry no FC information
fc = db[db.FRACTURE_092A.str.startswith("Y")]
miss_fc = [bd for bd in fc.STRUCTURE_NUMBER_008 if bd in newest.index and newest.loc[bd, "fracture_critical_flag"] == ""]
if miss_fc:
    add("MEDIUM", ",".join(miss_fc), "fracture_critical_missing_in_report", f"{len(miss_fc)} bridges are fracture-critical in the dataset (FRACTURE_092A=Y24) but their inspection report has no fracture-critical field or FC inspection section",
        "SIMULATED_inspection_reports (all; form has no FC field)", "DERIVED_bridges FRACTURE_092A=Y24, FRACTURE_LAST_DATE_093A", "Is a separate fracture-critical inspection report on file? Its date and findings are needed for scoring.", "Records disagree, please check")

# 10. overdue per dataset with no newer report
od = st[(st.overdue == "Y") & (st.has_digital_report == "N")]
od_poor = od[od.db_condition == "P"]
add("MEDIUM", ",".join(od_poor.br_dept_no + "/" + od_poor.structure_number_008.str[6:9]), "inspection_overdue_per_dataset", f"{len(od)} of 200 bridges are past due (Item 90 date + Item 91 frequency <= 2026-12-05) with no newer report in the repo; {len(od_poor)} of them are Poor",
    "no report in repo", "DERIVED_bridges DATE_OF_INSPECT_090 + INSPECT_FREQ_MONTHS_091", "Are newer inspection reports on file (the NBI extract lags)? Please provide them or confirm inspections are overdue.", "Records disagree, please check")

# 11. dataset-level issues
for _, d in di.iterrows():
    add("LOW", d.key if d.issue == "bridge_without_work_orders" else "", f"data_{d.issue}", d.detail, "n/a", "SIMULATED_work_orders / SIMULATED_crews_calendar / DERIVED_elements",
        {"crew_not_in_calendar": "Does crew D1-BRG3 exist? Give its capacity, skills, winter rules and booking so scheduling can use it.",
         "bridge_without_work_orders": "Is the missing maintenance history expected for this bridge?",
         "contractor_rows_in_maintenance_wo": "Should contractor-crew work orders count as contractor work already in progress?",
         "element_data_coverage": "Element data exists only for NHS bridges; OK to score the others on NBI items only?"}.get(d.issue, ""), "")
# 12. scanned reports: OCR low confidence
sc = rep[rep.parse_method == "tesseract-ocr"]
add("LOW", ",".join(sc.br_dept_no), "scanned_reports_low_confidence", f"{len(sc)} scanned reports OCR'd with tesseract; ratings/deficiencies are low-confidence and NOT used for conflicts; {int((sc.parse_status!='ok').sum())} had no readable ratings",
    "docs/SIMULATED_scanned/*.pdf", "n/a", "Spot-check one scanned report (e.g. B-16-586) against the digital copy before using OCR values.", "")

order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
al = pd.DataFrame(A)
al["_o"] = al.severity.map(order); al["_t"] = (al.test_bridge != "Y").astype(int)
al = al.sort_values(["_o", "_t", "br_dept_no", "issue_type"]).drop(columns=["_o", "_t"]).reset_index(drop=True)
al.insert(0, "alert_id", [f"AL-{i:03d}" for i in range(1, len(al) + 1)])
al.to_csv(OUT / "alerts.csv", index=False)
md = ["# Expert alerts - MassDOT Bridge Triage Desk (DRAFT, not sent)", "",
      "Generated by `outputs/alerts.py` from the Grokathon repo @ a317261 (as of 2026-12-05). Every item needs a human engineer's decision; the agent only flags.", "",
      "Counts: " + ", ".join(f"{k} {v}" for k, v in al.severity.value_counts().reindex(order.keys()).fillna(0).astype(int).items()), ""]
for _, a in al.iterrows():
    md += [f"## {a.alert_id} [{a.severity}] {a.br_dept_no} {a.town}{' (TEST BRIDGE)' if a.test_bridge=='Y' else ''} - {a.issue_type}",
           f"- **What's wrong:** {a.whats_wrong}", f"- **Evidence (report):** {a.evidence_report}", f"- **Evidence (dataset):** {a.evidence_dataset}",
           f"- **Question for the engineer:** {a.question_for_expert}"] + ([f"- **Suggested group (pending approval):** {a.suggested_group}"] if a.suggested_group else []) + [""]
(OUT / "alerts.md").write_text("\n".join(md))
print(al.severity.value_counts().to_string()); print(al[["alert_id", "severity", "br_dept_no", "issue_type"]].head(30).to_string())
