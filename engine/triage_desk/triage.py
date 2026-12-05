#!/usr/bin/env python3
"""Bridge Triage Desk engine (Person B). Deterministic: inputs + decision_log.csv -> outputs.
Usage: python3 triage.py [--out DIR] [--bridges A-13-024,C-20-004,...]
Outputs in DIR: bridge_groups.csv, actions.csv, proposed_work_orders.csv, triage_workbook.xlsx"""
import argparse, csv, json, re, sys
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # engine/ (shared decision_log.py)
from rules import (TODAY, ASSUMPTIONS, JACK, classify_work, price_rule, UNIT_EQ, procurement_path, MAIN_RATINGS, FLOOD_EVENTS,
                   FAIR_TO_POOR_WITH_NEWER_REPORT, SUB_LABEL_DB_PENDING, SEVERE_SEVERITIES, NARRATIVE_PHRASES,
                   qty_factors, estimate_sentence, money, pick_unpriced_path, NO_BID_ITEM, UNITS_DIFFER, NO_QUANTITY,
                   CONCRETE_PATCH_DEPTH_IN, STEEL_LB_PER_LOCATION, STEEL_LB_PER_FT)
from paths import raw_dir, parsed_dir, out_dir, decision_log_path
from inspector import merge_inspector_rows, merge_core_conflicts, core_conflicts, inspector_narrative_hits

GROUPS = ["Act now", "Records disagree, please check", "Needs a contractor", "Plan", "No action"]
RANK = {g: i for i, g in enumerate(GROUPS)}
S = lambda x: "" if pd.isna(x) else str(x).strip()
RNAME = {"deck_058": "deck", "super_059": "superstructure", "sub_060": "substructure", "channel_061": "channel", "culvert_062": "culvert",
         "DECK_COND_058": "deck", "SUPERSTRUCTURE_COND_059": "superstructure", "SUBSTRUCTURE_COND_060": "substructure",
         "CHANNEL_COND_061": "channel", "CULVERT_COND_062": "culvert"}
COND_WORD = {"G": "Good", "F": "Fair", "P": "Poor"}

def load():
    raw, parsed = raw_dir(), parsed_dir()
    db = pd.read_csv(raw / "DERIVED_bridges.csv", dtype=str).fillna("")
    db["BDEPT"] = db.STRUCTURE_NUMBER_008.str[0] + "-" + db.STRUCTURE_NUMBER_008.str[1:3] + "-" + db.STRUCTURE_NUMBER_008.str[3:6]
    rep = pd.read_csv(parsed / "reports_full.csv", dtype=str).fillna("")
    dfs = pd.read_csv(parsed / "defs_full.csv", dtype=str).fillna("")
    cf = pd.read_csv(parsed / "conflicts_full.csv", dtype=str).fillna("")
    # Inspector bot rows (parse_method=grok-inspector) are real reports: load them every run from the repo path.
    rep, dfs = merge_inspector_rows(rep, dfs, parsed)
    uc = pd.read_csv(raw / "DERIVED_unit_costs.csv", dtype=str).fillna("")
    crews = pd.read_csv(raw / "SIMULATED_crews_calendar.csv", dtype=str).fillna("")
    wo = pd.read_csv(raw / "SIMULATED_work_orders.csv", dtype=str).fillna("")
    try:
        import decision_log as dl   # the one shared log: engine/output/decision_log.csv (UI + Excel import)
        log = dl.read_log(decision_log_path())
    except ImportError:
        log = []
    return db, rep, dfs, cf, uc, crews, wo, log

def price(uc, comp, element, desc, qty, surface=""):
    items, basis = price_rule(comp, element, desc, surface)
    none = dict(price_item="no price match", price_unit="", low_bid_unit_price=None, price_contract="",
                est_cost=None, est_cost_low=None, est_cost_high=None, unpriced_reason=NO_BID_ITEM)
    if not items:
        return {**none, "price_note": basis}
    cand = uc[uc.item_description.isin(items)].copy()
    if cand.empty:
        return {**none, "price_note": basis + "; item not in DERIVED_unit_costs.csv"}
    cand["lb"] = cand.low_bid_unit.astype(float)
    best = cand.sort_values(["lb", "project_id", "item_no"]).iloc[0]
    head = dict(price_item=f"{best.item_no} {best.item_description}", price_unit=best.unit,
                low_bid_unit_price=best.lb, price_contract=f"{best.project_id} ({best.source_pdf}, bid {best.bid_open_date})")
    m = re.match(r"([\d,.]+)\s*([A-Z]+)", qty or "")
    if not m:
        return {**head, "est_cost": None, "est_cost_low": None, "est_cost_high": None,
                "unpriced_reason": NO_QUANTITY, "price_note": basis + " " + NO_QUANTITY + "."}
    q, fu = float(m.group(1).replace(",", "")), m.group(2)
    fac = qty_factors(fu, best.unit, best.item_description)
    if fac is None:
        return {**head, "est_cost": None, "est_cost_low": None, "est_cost_high": None,
                "unpriced_reason": UNITS_DIFFER,
                "price_note": basis + f" {UNITS_DIFFER} (finding unit {fu}, bid unit {best.unit})."}
    mid_f, low_f, high_f, mode, assumption = fac
    mid = round(q * mid_f * best.lb, 2)
    low = round(q * low_f * best.lb, 2)
    high = round(q * high_f * best.lb, 2)
    return {**head, "est_cost": mid, "est_cost_low": low, "est_cost_high": high, "unpriced_reason": "",
            "price_note": (basis + " " + estimate_sentence(mid, low, high, mode, assumption)).strip()}


def _bridge_cost_reason(findings):
    """One plain sentence for the Why panel: combined cheapest-fix total and any conversion assumptions."""
    priced = [a for a in findings if a.get("est_cost") is not None]
    if not priced:
        return ""
    mid = sum(a["est_cost"] for a in priced)
    low = sum(a.get("est_cost_low") if a.get("est_cost_low") is not None else a["est_cost"] for a in priced)
    high = sum(a.get("est_cost_high") if a.get("est_cost_high") is not None else a["est_cost"] for a in priced)
    notes = " ".join(str(a.get("price_note") or "") for a in priced)
    bits = []
    if "inch-deep patches" in notes:
        bits.append(f"{CONCRETE_PATCH_DEPTH_IN}-inch-deep patches")
    if "pounds of steel per location" in notes:
        bits.append(f"{STEEL_LB_PER_LOCATION} pounds of steel per location")
    if "pounds of steel per foot" in notes:
        bits.append(f"{STEEL_LB_PER_FT} pounds of steel per foot")
    if bits:
        assumption = " and ".join(bits) if len(bits) <= 2 else ("; ".join(bits[:-1]) + "; and " + bits[-1])
        return f"Estimated about {money(mid, approx=True)} (range {money(low, approx=True)}–{money(high, approx=True)}), assuming {assumption}; engineer to confirm."
    return f"Priced from bid: {money(mid)}."

def nbi_deg(v):
    """NBI lat/long string DDMMSSss / DDDMMSSss -> decimal degrees (unsigned)."""
    v = (v or "").strip()
    if not v.isdigit(): return 0.0
    v = v.rjust(8 if len(v) <= 8 else 9, "0"); d = int(v[:-6]); return d + int(v[-6:-4]) / 60 + int(v[-4:]) / 360000

def owner_action(code):
    if code == "01": return "MassDOT-owned: work order"
    if code in ("03", "04"): return "Town-owned: letter to the town + track its written reply"
    return f"Other owner (code {code}): notify the owner"

def rating_history_drops(path):
    """2-point drop between consecutive NBI years on deck/super/sub/culvert (B7). Returns {structure_number_008: text}."""
    h = pd.read_csv(path, dtype=str, usecols=["NBI_YEAR", "CURRENT_STRUCTURE_NUMBER_008", "DECK_COND_058", "SUPERSTRUCTURE_COND_059", "SUBSTRUCTURE_COND_060", "CULVERT_COND_062"]).fillna("")
    out = {}
    for sn, g in h.groupby("CURRENT_STRUCTURE_NUMBER_008"):
        g = g.sort_values("NBI_YEAR"); prev = None
        for _, row in g.iterrows():
            if prev is not None:
                for c, nm in [("DECK_COND_058", "deck"), ("SUPERSTRUCTURE_COND_059", "superstructure"), ("SUBSTRUCTURE_COND_060", "substructure"), ("CULVERT_COND_062", "culvert")]:
                    if int(row.NBI_YEAR) >= 2021 and row[c].isdigit() and prev[c].isdigit() and int(prev[c]) - int(row[c]) >= 2:
                        out[sn] = f"{nm} rating fell from {prev[c]} to {row[c]} between {prev.NBI_YEAR} and {row.NBI_YEAR}"
            prev = row
    return out

def district(b):
    return "D1" if b.HIGHWAY_DISTRICT_002 == "01" else "D6"  # P9: district 04 -> D6

def schedule(crews, dist, contractor, component, element, desc, urgency, work_type=""):
    winter = (not contractor) and work_type in ("Patch potholes on bridge deck", "Seal deck cracks", "Reseal deck joint")
    pool = crews[crews.CREW.str.startswith(dist)]
    pool = pool[pool.CREW.str.contains("CONTRACTOR")] if contractor else pool[~pool.CREW.str.contains("CONTRACTOR")]
    best = None
    for _, c in pool.sort_values("CREW").iterrows():
        start = max(TODAY, date.fromisoformat(c.BOOKED_THROUGH) + timedelta(days=1))
        reason = [f"{c.CREW} is booked through {c.BOOKED_THROUGH}"]
        if winter and date(start.year, 12, 1) <= start or (winter and start <= date(start.year, 3, 31)):
            apr = date(start.year + (1 if start.month >= 12 else 0), 4, 1)
            if start < apr: start = apr; reason.append("crews cannot do deck concrete or joint work from December 1 to March 31, so this waits until April 1")
        if contractor and re.search(r"spall|concrete|pedestal|abutment|pier", f"{element} {desc}", re.I):
            reason.append("concrete work in winter needs cold-weather protection")
        if best is None or start < best[1]: best = (c.CREW, start, "; ".join(reason))
    if best is None: return "", "", "no crew for this district in the crew calendar"
    crew, start, reason = best
    if contractor and urgency == "Immediate":
        reason += "; this is Immediate work and cannot wait for the on-call contractor, so it needs emergency procurement or an engineer's decision"
    return crew, start.isoformat(), reason

def run(out, only=None):
    db, rep, dfs, cf, uc, crews, wo, log = load()
    out.mkdir(parents=True, exist_ok=True)
    if only: db = db[db.BDEPT.isin(only)]
    raw = raw_dir()
    hist = rating_history_drops(raw / "DERIVED_rating_history.csv")
    st = pd.read_csv(raw / "PUBLIC_storm_events.csv", dtype=str, usecols=["EVENT_TYPE", "BEGIN_DATE_TIME", "BEGIN_LAT", "BEGIN_LON", "CZ_NAME"]).fillna("")
    st = st[st.EVENT_TYPE.isin(FLOOD_EVENTS) & (st.BEGIN_LAT != "")].copy()
    st["dt"] = pd.to_datetime(st.BEGIN_DATE_TIME, format="%d-%b-%y %H:%M:%S", errors="coerce"); st = st.dropna(subset=["dt"])
    st["lat"] = st.BEGIN_LAT.astype(float); st["lon"] = st.BEGIN_LON.astype(float)
    open_wo = wo[wo.STATUS != "Closed"]
    newest = rep[(rep.is_newest_for_bridge == "Y") & (rep.parse_method != "tesseract-ocr")].set_index("structure_number_008")
    # Rebuild rating / overall conflicts from the merged newest reports (so a new Inspector row is not ignored).
    if newest.index.has_duplicates:
        newest = newest[~newest.index.duplicated(keep="last")]
    cf = merge_core_conflicts(cf, core_conflicts(db, newest))
    hours = wo.assign(h=pd.to_numeric(wo.EST_HOURS)).groupby("WORK_TYPE").h.median()
    approved = {}   # action_id -> latest decision (Excel rows carry the action id inside the "original" JSON)
    for row in log:
        try: aid = json.loads(row.get("original") or "{}").get("action_id")
        except ValueError: aid = None
        if aid:
            if (row.get("decision") or "") == "Withdrawn": approved.pop(aid, None)
            else: approved[aid] = row["decision"]
    nfp = parsed_dir() / "narrative_flags_full.csv"
    narr = pd.read_csv(nfp, dtype=str).fillna("") if nfp.exists() else pd.DataFrame(columns=["report_id", "page", "phrase"])
    extra_n = inspector_narrative_hits(dfs, NARRATIVE_PHRASES)
    if len(extra_n):
        narr = pd.concat([narr, extra_n], ignore_index=True)
    bridges, actions = [], []
    for _, b in db.sort_values("STRUCTURE_NUMBER_008").iterrows():
        sn = b.STRUCTURE_NUMBER_008; bid = f"{b.BDEPT}/{sn[6:9]}"
        r = newest.loc[sn] if sn in newest.index else None
        status = b.OPEN_CLOSED_POSTED_041
        src = "newest report" if r is not None else "DB fallback (no report in repo)"
        if r is not None and S(r.parse_method) == "grok-inspector":
            ev_r = f"Inspector {r.report_file} p.{r.ratings_page or 1}"
        else:
            ev_r = f"{r.report_file} p.{r.ratings_page or 1}" if r is not None else ""
        rat = {k: (S(r[k]) if r is not None and S(r[k]) else S(b[d])) for k, d in
               [("deck_058", "DECK_COND_058"), ("super_059", "SUPERSTRUCTURE_COND_059"), ("sub_060", "SUBSTRUCTURE_COND_060"), ("channel_061", "CHANNEL_COND_061"), ("culvert_062", "CULVERT_COND_062")]}
        nums = {k: int(v) for k, v in rat.items() if v.isdigit() and k in MAIN_RATINGS}  # B7: deck/super/sub/culvert only
        low3 = {k: v for k, v in nums.items() if v <= 3}
        rdefs = dfs[dfs.report_id == r.report_id] if r is not None else dfs.iloc[0:0]
        bc = cf[(cf.structure_number_008 == sn)]
        rating_diffs = bc[(bc.conflict_type == "rating_differs") & (bc.field != "CHANNEL_COND_061")]
        poor_down = bc[(bc.conflict_type == "overall_condition_differs") & (bc.dataset_value.isin(["G", "F"])) & (bc.report_value == "P")]
        understated = bc[(bc.conflict_type == "report_internal_severity_understated") & (bc.report_file == (r.report_file if r is not None else ""))]
        labels = []
        if (len(poor_down) or len(rating_diffs)) and r is not None:
            labels.append("Records disagree: the newest report and the database do not match; the database should be updated.")
        if status == "K": labels.append("The bridge is closed: confirm the closure is secure and move the repair forward.")
        if status == "E": labels.append("A temporary structure is in place, so ratings from the structure it replaced do not decide the group.")
        main_drops = bc[(bc.conflict_type == "rating_differs") & (bc.field != "CHANNEL_COND_061")].assign(m=lambda d: pd.to_numeric(d.magnitude, errors="coerce"))
        if status == "P": labels.append("Posted bridge: the 30-day check of the posting signs is due.")
        rerate = main_drops[main_drops.m < 0] if status == "P" else main_drops[main_drops.m <= -2]
        if len(rerate):
            labels.append("Re-rating flag: the condition dropped after the last load rating (" + "; ".join(f"{RNAME[x.field]} from {x.dataset_value} to {x.report_value}" for _, x in rerate.iterrows()) + "), so check whether the load rating needs to be redone.")
        if sn in hist: labels.append(f"Re-rating flag: the {hist[sn]} in the rating history, so check whether the load rating needs to be redone.")
        who = owner_action(b.OWNER_022)
        # Possible critical: narrative / caption wording that suggests a beam lost support. Flag only; the inspector's code is never changed.
        hits = []
        if r is not None:
            for _, n_ in narr[narr.report_id == r.report_id].iterrows(): hits.append(f"page {n_.page} says \"{n_.phrase}\"")
            for _, d_ in rdefs.iterrows():
                m_ = NARRATIVE_PHRASES.search(f"{d_.element} {d_.description}")
                if m_: hits.append(f"the findings table on page {d_.page} says \"{m_.group(0)}\"")
        if hits:
            labels.append("Engineer review: possible critical. The report suggests a beam may have lost support (" + "; ".join(hits) + "). The inspector's deficiency code is unchanged; an engineer should decide whether it is critical.")
        # 12-month inspection interval
        scr_v = S(r.scour_113) if (r is not None and S(r.scour_113)) else S(b.SCOUR_CRITICAL_113)
        low_main = min(nums.values()) if nums else 9
        scour_low = scr_v.isdigit() and int(scr_v) <= 3
        if low_main <= 3 or scour_low:
            why_ = [f"{RNAME[k]} {v}" for k, v in low3.items()] + ([f"scour {scr_v}"] if scour_low else [])
            labels.append(f"A 12-month inspection interval is required because a rating is 3 or lower ({', '.join(why_)}).")
        elif low_main <= 4 and status == "P" and rdefs.severity.isin(SEVERE_SEVERITIES).any():
            labels.append("Recommend 12-month interval: District Bridge Engineer to decide.")
        contradictions = []
        flags = []  # (group, reason, evidence)
        # --- per finding actions ---
        n = 0
        for _, d in rdefs.sort_values(["page", "def_id"]).iterrows():
            if d.urgency not in ("Immediate", "ASAP", "Prioritize"): continue
            n += 1
            contr, basis, wt = classify_work(d.component, d.element, d.description)
            minor_imm = d.urgency == "Immediate" and d.severity == "Minor" and not contr
            note_bridge = " The bridge is closed, so the aim is to confirm the closure is secure and move the repair forward." if status == "K" else (" The bridge is a temporary structure." if status == "E" else "")
            if minor_imm:
                g = "No action"; why = f"The report labels this '{d.urgency}' but rates it {d.severity}, and it is routine crew work ({basis}). Treated as routine; no action needed, though an engineer may want to check how the report coded it."
            elif d.urgency == "Immediate" and status != "K":
                g = "Act now"; why = f"The inspector marked this finding Immediate ({basis}). " + ("It needs a contractor." if contr else "In-house crews can do this work.") + note_bridge
            elif contr and d.urgency in ("Immediate", "ASAP"):
                g = "Needs a contractor"; why = f"The inspector marked this finding {d.urgency} and it is contractor work ({basis})." + note_bridge
            elif not contr:
                g = "Plan"; why = f"The inspector marked this finding {d.urgency}; in-house crews can do it ({basis}). Plan the work."
            else:
                g = "Plan"; why = f"Contractor work ({basis}) marked Prioritize. Plan a contract for it."
            p = price(uc, d.component, d.element, d.description, d.qty, b.SURFACE_TYPE_108A)
            crew, start, sreason = schedule(crews, district(b), contr, d.component, d.element, d.description, d.urgency, wt)
            aid = f"ACT-{b.BDEPT}-{sn[6:9]}-{n:02d}"
            inh = ",".join(open_wo[(open_wo.STRUCTURE_NUMBER_008 == sn) & (open_wo.WORK_TYPE == wt)].WORK_ORDER_ID.tolist()) if (wt and not contr) else ""
            if inh:
                why = f"Work is already in progress ({inh}); this is not a new action. " + why
                lab = f"Work is already in progress ({inh}); this is not a new action."
                if lab not in labels:
                    labels.append(lab)
            actions.append(dict(action_id=aid, bridge=bid, structure_number_008=sn, town=b.TOWN, level="finding", group=g, reason=why,
                                finding=f"{d.component} / {d.element}: {d.description}", qty=d.qty, severity=d.severity, urgency=d.urgency,
                                needs_contractor="Y" if contr else "N", contractor_basis=basis, evidence=("Inspector " if S(getattr(d, "source_folder", "")) == "INSPECTOR_BOT" or S(r.parse_method) == "grok-inspector" else "") + f"{d.report_file} p.{d.page} (def {d.def_id})",
                                **{k: v for k, v in p.items() if k != "unpriced_reason"}, procurement_path=(procurement_path(p["est_cost_high"], p.get("unpriced_reason") or "") if contr else "crew work (no procurement)"),
                                assigned_crew=crew, earliest_start=start, schedule_reason=sreason, crew_work_type=wt,
                                est_hours=float(hours.get(wt, 8.0)) if wt else "", who_acts=who, in_hand_wo=inh, decision=approved.get(aid, "")))
            if not inh:
                flags.append((g, why, f"{d.report_file} p.{d.page}"))
        # --- bridge-level rules ---
        temp = status == "E"   # temporary structure: ratings of the replaced structure do not drive the group
        sub_label = ""
        rn = lambda d: ", ".join(f"{RNAME[k]} {v}" for k, v in d.items())
        where = "the newest inspection report" if r is not None else "the database record (no report on file)"
        if low3 and not temp:
            ev = ev_r or "DERIVED_bridges main ratings"
            if status == "K":
                flags.append(("Needs a contractor", f"A main rating is 3 or lower ({rn(low3)}, from {where}), but the bridge is closed. Confirm the closure is secure and move the repair forward; this is not an emergency.", f"DERIVED_bridges OPEN_CLOSED_POSTED_041=K; {ev}"))
            else:
                flags.append(("Act now", f"A main rating is 3 or lower ({rn(low3)}, from {where}) on an open bridge.", ev))
        if len(poor_down) and not temp and r is not None:
            x = poor_down.iloc[0]; was = COND_WORD.get(x.dataset_value, x.dataset_value)
            evp = f"{x.report_file} p.{x.page or 1} vs DERIVED_bridges BRIDGE_CONDITION={x.dataset_value}"
            base = f"The newest inspection report (dated {S(r.report_date)}) rates this bridge Poor, but the database still says {was} and should be updated."
            if status == "K":
                flags.append(("Needs a contractor", base + " The bridge is closed, so confirm the closure is secure and move the repair forward.", evp))
            elif FAIR_TO_POOR_WITH_NEWER_REPORT == "act_now":
                flags.append(("Act now", base + " Treated as urgent until an engineer confirms the new condition.", evp))
            else:
                flags.append(("Records disagree, please check", base + " The database looks out of date rather than wrong: confirm the new ratings and update the database record.", evp))
                sub_label = SUB_LABEL_DB_PENDING
        if len(rating_diffs):
            txt = "; ".join(f"{RNAME[x.field]} is {x.dataset_value} in the database but {x.report_value} in the newest report" for _, x in rating_diffs.iterrows())
            flags.append(("Records disagree, please check", f"The newest report and the database disagree on a main rating: {txt}.", f"{rating_diffs.iloc[0].report_file} p.{rating_diffs.iloc[0].page or 1} vs DERIVED_bridges"))
        if len(understated) and nums and min(nums.values()) <= 4:
            x = understated.iloc[0]; m_ = re.match(r"(\w+)/(\w+):\s*(.*)", S(x.report_value))
            what = f"{m_.group(3)} is rated only {m_.group(1)} / {m_.group(2)}" if m_ else S(x.report_value)
            flags.append(("Records disagree, please check", f"The report contradicts itself: a structural problem ({what}) on a bridge in Poor condition.", f"{x.report_file} p.{x.page or 1}"))
        post = bc[bc.conflict_type == "posting_required_not_in_dataset"]
        if len(post):
            flags.append(("Act now", f"The report says the bridge needs a posted weight limit ({post.iloc[0].report_value}), but the database does not show it as posted.", f"{post.iloc[0].report_file} vs DERIVED_bridges OPEN_CLOSED_POSTED_041={status}"))
        # storm + scour trigger
        scr = scr_v
        if scr.isdigit() and int(scr) <= 3 and len(st):
            try: last_insp = pd.Timestamp(S(r.report_date)) if (r is not None and S(r.report_date)) else pd.Timestamp(f"20{b.DATE_OF_INSPECT_090[2:4]}-{b.DATE_OF_INSPECT_090[:2]}-01")
            except Exception: last_insp = pd.Timestamp("2000-01-01")
            blat, blon = nbi_deg(b.LAT_016), -nbi_deg(b.LONG_017)
            near = st[(st.dt > last_insp) & ((((st.lat - blat) * 111) ** 2 + ((st.lon - blon) * 82) ** 2) < 25 ** 2)].sort_values("dt")
            if len(near): flags.append(("Act now", f"The bridge is scour-critical (scour rating {scr}) and a flood-type storm hit within 25 km after its last inspection ({near.iloc[-1].BEGIN_DATE_TIME}). It moves to Act now until it has been checked.", "PUBLIC_storm_events.csv"))
        if r is None:
            low = min(nums.values()) if nums else 9
            if low == 4: flags.append(("Plan", "There is no inspection report on file and the database shows a main rating of 4 (Poor). Request the newest report and plan the work.", f"DERIVED_bridges ratings {rat['deck_058']}/{rat['super_059']}/{rat['sub_060']}/{rat['culvert_062']}, 090={b.DATE_OF_INSPECT_090}"))
        if not flags:
            flags.append(("No action", "Only minor or routine problems, or none." + ("" if r is not None else " There is no inspection report on file, so this is based on the database record."), ev_r or f"DERIVED_bridges ratings {rat['deck_058']}/{rat['super_059']}/{rat['sub_060']}"))
        # precedence: Act now > Records disagree > Needs a contractor > Plan > No action; closed bridges never Act now
        if status == "K": flags = [(("Needs a contractor" if g == "Act now" else g), w, e) for g, w, e in flags]
        flags.sort(key=lambda f: (RANK[f[0]], f[1]))
        g0 = flags[0][0]
        cost_reason = _bridge_cost_reason([a for a in actions if a["structure_number_008"] == sn and a.get("level") == "finding"])
        other = [w for g, w, _ in flags[1:]]
        if cost_reason:
            other.append(cost_reason)
        bridges.append(dict(bridge=bid, structure_number_008=sn, town=b.TOWN, cluster=b.CLUSTER, district=b.HIGHWAY_DISTRICT_002, group=g0,
                            reason=flags[0][1], evidence=flags[0][2], other_flags=" | ".join(other), sub_label=(sub_label if g0 == "Records disagree, please check" else ""),
                            source=src, newest_report=S(r.report_id) if r is not None else "", report_date=S(r.report_date) if r is not None else "",
                            ratings_used=f"{rat['deck_058']}/{rat['super_059']}/{rat['sub_060']}/{rat['channel_061']}/{rat['culvert_062']}",
                            db_ratings=f"{b.DECK_COND_058}/{b.SUPERSTRUCTURE_COND_059}/{b.SUBSTRUCTURE_COND_060}/{b.CHANNEL_COND_061}/{b.CULVERT_COND_062}",
                            db_condition=b.BRIDGE_CONDITION, status_041=status, n_actions=n, n_urgent_contractor=sum(1 for a in actions if a["structure_number_008"] == sn and a["needs_contractor"] == "Y" and a["urgency"] in ("Immediate", "ASAP")),
                            n_conflicts=len(bc), labels=" | ".join(labels), owner=b.OWNER_022, who_acts=who, lat=b.LAT_016, lon=b.LONG_017))
        if not any(a["structure_number_008"] == sn for a in actions):
            actions.append(dict(action_id=f"ACT-{b.BDEPT}-{sn[6:9]}-00", bridge=bid, structure_number_008=sn, town=b.TOWN, level="bridge", group=g0, reason=flags[0][1],
                                finding="(bridge-level)", qty="", severity="", urgency="", needs_contractor="", contractor_basis="", evidence=flags[0][2],
                                price_item="", price_unit="", low_bid_unit_price=None, price_contract="", est_cost=None, est_cost_low=None, est_cost_high=None, price_note="", procurement_path="",
                                assigned_crew="", earliest_start="", schedule_reason="", crew_work_type="", est_hours="", who_acts=who, in_hand_wo="", decision=approved.get(f"ACT-{b.BDEPT}-{sn[6:9]}-00", "")))
    bg = pd.DataFrame(bridges); ac = pd.DataFrame(actions)
    from cost_order import order_frames
    bg, ac, _cost_src, _cost_used = order_frames(bg, ac)
    bg.to_csv(out / "bridge_groups.csv", index=False); ac.to_csv(out / "actions.csv", index=False)
    # --- proposed work orders, same columns/format as SIMULATED_work_orders.csv ---
    cols = list(wo.columns)
    nxt = wo.WORK_ORDER_ID.str[5:].astype(int).max() + 1
    rows = []
    crew_ac = ac[(ac.needs_contractor == "N") & (ac.crew_work_type != "") & (ac.decision != "Reject") & (ac.group != "No action")
                 & (ac.in_hand_wo == "") & ac.who_acts.str.startswith("MassDOT")].sort_values("action_id")  # B7: in-hand WO = in progress; only owner 01 gets a WO
    for _, a in crew_ac.iterrows():
        bd = a.bridge.split("/")[0]
        st = "Scheduled" if a.decision in ("Approve", "Edit") else ("Deferred - winter" if "winter" in a.schedule_reason else "Open")
        cat = "Emergency" if a.urgency == "Immediate" else ("Repair" if a.urgency == "ASAP" else "Preventive")
        rows.append({"WORK_ORDER_ID": f"WO-B-{nxt:06d}", "STRUCTURE_NUMBER_008": a.structure_number_008, "BDEPT": bd, "TOWN": a.town,
                     "DATE_OPENED": a.earliest_start, "WORK_TYPE": a.crew_work_type, "CATEGORY": cat, "CREW": a.assigned_crew,
                     "EST_HOURS": str(int(a.est_hours)), "STATUS": st, "DATE_CLOSED": "", "ACTUAL_HOURS": "", "SOURCE": "TRIAGE-ENGINE " + a.action_id})
        nxt += 1
    pd.DataFrame(rows, columns=cols).to_csv(out / "proposed_work_orders.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    from workbook import build
    build(bg, ac, out / "triage_workbook.xlsx", ASSUMPTIONS, JACK)
    if only is None:  # never let the 4-bridge determinism run overwrite the 200-bridge CONTEXT outputs
        try:
            from adapter import write_context_outputs
            write_context_outputs(bg, ac, wo)
        except Exception as e:
            print("adapter skipped:", e)
    return bg, ac

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=str(out_dir())); ap.add_argument("--bridges", default="")
    a = ap.parse_args()
    bg, ac = run(Path(a.out), [x.strip() for x in a.bridges.split(",") if x.strip()] or None)
    print(bg.group.value_counts().to_string())
