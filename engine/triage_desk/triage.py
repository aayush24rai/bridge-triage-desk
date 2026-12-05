#!/usr/bin/env python3
"""Bridge Triage Desk engine (Person B). Deterministic: inputs + decision_log.csv -> outputs.
Usage: python3 triage.py [--out DIR] [--bridges A-13-024,C-20-004,...]
Outputs in DIR: bridge_groups.csv, actions.csv, proposed_work_orders.csv, triage_workbook.xlsx"""
import argparse, csv, re, sys
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
from rules import TODAY, ASSUMPTIONS, JACK, classify_work, price_rule, UNIT_EQ, procurement_path, MAIN_RATINGS, FLOOD_EVENTS
from paths import raw_dir, parsed_dir, out_dir, decision_log_path

GROUPS = ["Act now", "Records disagree, please check", "Needs a contractor", "Plan", "No action"]
RANK = {g: i for i, g in enumerate(GROUPS)}
S = lambda x: "" if pd.isna(x) else str(x).strip()

def load():
    raw, parsed = raw_dir(), parsed_dir()
    db = pd.read_csv(raw / "DERIVED_bridges.csv", dtype=str).fillna("")
    db["BDEPT"] = db.STRUCTURE_NUMBER_008.str[0] + "-" + db.STRUCTURE_NUMBER_008.str[1:3] + "-" + db.STRUCTURE_NUMBER_008.str[3:6]
    rep = pd.read_csv(parsed / "reports_full.csv", dtype=str).fillna("")
    dfs = pd.read_csv(parsed / "defs_full.csv", dtype=str).fillna("")
    cf = pd.read_csv(parsed / "conflicts_full.csv", dtype=str).fillna("")
    uc = pd.read_csv(raw / "DERIVED_unit_costs.csv", dtype=str).fillna("")
    crews = pd.read_csv(raw / "SIMULATED_crews_calendar.csv", dtype=str).fillna("")
    wo = pd.read_csv(raw / "SIMULATED_work_orders.csv", dtype=str).fillna("")
    logp = decision_log_path()
    log = pd.read_csv(logp, dtype=str).fillna("") if logp.exists() else pd.DataFrame()
    return db, rep, dfs, cf, uc, crews, wo, log

def price(uc, comp, element, desc, qty, surface=""):
    items, basis = price_rule(comp, element, desc, surface)
    none = dict(price_item="no price match", price_unit="", low_bid_unit_price=None, price_contract="", est_cost=None)
    if not items: return {**none, "price_note": basis}
    cand = uc[uc.item_description.isin(items)].copy()
    if cand.empty: return {**none, "price_note": basis + "; item not in DERIVED_unit_costs.csv"}
    cand["lb"] = cand.low_bid_unit.astype(float)
    best = cand.sort_values(["lb", "project_id", "item_no"]).iloc[0]
    m = re.match(r"([\d,.]+)\s*([A-Z]+)", qty or "")
    q, qu = (float(m.group(1).replace(",", "")), UNIT_EQ.get(m.group(2), m.group(2))) if m else (None, "")
    total = round(q * best.lb, 2) if (q is not None and qu == best.unit) else None
    return dict(price_item=f"{best.item_no} {best.item_description}", price_unit=best.unit, low_bid_unit_price=best.lb,
                price_contract=f"{best.project_id} ({best.source_pdf}, bid {best.bid_open_date})", est_cost=total,
                price_note=basis + ("" if total is not None else f"; total not computed: finding qty '{qty or 'none'}' vs bid unit {best.unit}"))

def nbi_deg(v):
    """NBI lat/long string DDMMSSss / DDDMMSSss -> decimal degrees (unsigned)."""
    v = (v or "").strip()
    if not v.isdigit(): return 0.0
    v = v.rjust(8 if len(v) <= 8 else 9, "0"); d = int(v[:-6]); return d + int(v[-6:-4]) / 60 + int(v[-4:]) / 360000

def owner_action(code):
    if code == "01": return "MassDOT-owned: work order"
    if code in ("03", "04"): return "Town-owned: letter to the town + track its written reply"
    return f"Other owner (code {code}): notify owner (P18)"

def rating_history_drops(path):
    """2-point drop between consecutive NBI years on deck/super/sub/culvert (B7). Returns {structure_number_008: text}."""
    h = pd.read_csv(path, dtype=str, usecols=["NBI_YEAR", "CURRENT_STRUCTURE_NUMBER_008", "DECK_COND_058", "SUPERSTRUCTURE_COND_059", "SUBSTRUCTURE_COND_060", "CULVERT_COND_062"]).fillna("")
    out = {}
    for sn, g in h.groupby("CURRENT_STRUCTURE_NUMBER_008"):
        g = g.sort_values("NBI_YEAR"); prev = None
        for _, row in g.iterrows():
            if prev is not None:
                for c, nm in [("DECK_COND_058", "deck"), ("SUPERSTRUCTURE_COND_059", "super"), ("SUBSTRUCTURE_COND_060", "sub"), ("CULVERT_COND_062", "culvert")]:
                    if int(row.NBI_YEAR) >= 2021 and row[c].isdigit() and prev[c].isdigit() and int(prev[c]) - int(row[c]) >= 2:
                        out[sn] = f"{nm} {prev[c]}->{row[c]} ({prev.NBI_YEAR}->{row.NBI_YEAR})"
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
        reason = [f"{c.CREW} booked through {c.BOOKED_THROUGH}"]
        if winter and date(start.year, 12, 1) <= start or (winter and start <= date(start.year, 3, 31)):
            apr = date(start.year + (1 if start.month >= 12 else 0), 4, 1)
            if start < apr: start = apr; reason.append("winter ban on deck concrete/joint work Dec 1-Mar 31 (P8)")
        if contractor and re.search(r"spall|concrete|pedestal|abutment|pier", f"{element} {desc}", re.I):
            reason.append("contractor winter rule: concrete only with cold-weather protection")
        if best is None or start < best[1]: best = (c.CREW, start, "; ".join(reason))
    if best is None: return "", "", "no crew in calendar"
    crew, start, reason = best
    if contractor and urgency == "Immediate":
        reason += "; IMMEDIATE work cannot wait for on-call contractor: needs emergency procurement / engineer override (P11)"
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
    hours = wo.assign(h=pd.to_numeric(wo.EST_HOURS)).groupby("WORK_TYPE").h.median()
    approved = {}
    if len(log):
        last = log.sort_values(["timestamp", "action_id"]).groupby("action_id").tail(1)
        approved = dict(zip(last.action_id, last.decision))
    bridges, actions = [], []
    for _, b in db.sort_values("STRUCTURE_NUMBER_008").iterrows():
        sn = b.STRUCTURE_NUMBER_008; bid = f"{b.BDEPT}/{sn[6:9]}"
        r = newest.loc[sn] if sn in newest.index else None
        status = b.OPEN_CLOSED_POSTED_041
        src = "newest report" if r is not None else "DB fallback (no report in repo)"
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
        if status == "K": labels.append("Closed (Item 41=K): confirm closure is secure and move repair forward")
        if status == "E": labels.append(f"Temporary structure (Item 41=E, Item 103={b.TEMP_STRUCTURE_103 or '-'}): old ratings do not drive group")
        if status == "P": labels.append("Posted (Item 41=P): 30-day sign check due")
        drop2 = bc[(bc.conflict_type == "rating_differs") & (pd.to_numeric(bc.magnitude, errors="coerce") <= -2) & (bc.field != "CHANNEL_COND_061")]
        if len(drop2): labels.append("Re-rating flag: " + "; ".join(f"{x.field} DB {x.dataset_value} -> report {x.report_value}" for _, x in drop2.iterrows()))
        if sn in hist: labels.append(f"Re-rating flag: 2-point drop in rating history ({hist[sn]})")
        who = owner_action(b.OWNER_022)
        contradictions = []
        flags = []  # (group, reason, evidence)
        # --- per finding actions ---
        n = 0
        for _, d in rdefs.sort_values(["page", "def_id"]).iterrows():
            if d.urgency not in ("Immediate", "ASAP", "Prioritize"): continue
            n += 1
            contr, basis, wt = classify_work(d.component, d.element, d.description)
            minor_imm = d.urgency == "Immediate" and d.severity == "Minor" and not contr
            if minor_imm:
                g = "No action"; why = f"'Immediate' label but severity Minor on crew work ({basis}): treated as Schedule, no action (Jack B5 B-16-586, provisional; P5)"
            elif d.urgency == "Immediate" and status != "K":
                g = "Act now"; why = f"'Immediate' finding (B3 Act now); {'contractor: ' + basis if contr else 'crew: ' + basis}" + ("; temporary structure (P4)" if status == "E" else "")
            elif contr and d.urgency in ("Immediate", "ASAP"):
                g = "Needs a contractor"; why = f"urgent ({d.urgency}) contractor-category finding: {basis} (B2/B3)" + (f"; bridge Item 41={status} (P3/P4)" if status in ("K", "E") else "")
            elif not contr:
                g = "Plan"; why = f"{d.urgency} finding crews can do: {basis} (B3 Plan)"
            else:
                g = "Plan"; why = f"[contractor] Prioritize contractor-category finding: {basis} - plan a contract (B7: Plan, flagged contractor)"
            p = price(uc, d.component, d.element, d.description, d.qty, b.SURFACE_TYPE_108A)
            crew, start, sreason = schedule(crews, district(b), contr, d.component, d.element, d.description, d.urgency, wt)
            aid = f"ACT-{b.BDEPT}-{sn[6:9]}-{n:02d}"
            inh = ",".join(open_wo[(open_wo.STRUCTURE_NUMBER_008 == sn) & (open_wo.WORK_TYPE == wt)].WORK_ORDER_ID.tolist()) if (wt and not contr) else ""
            actions.append(dict(action_id=aid, bridge=bid, structure_number_008=sn, town=b.TOWN, level="finding", group=g, reason=why,
                                finding=f"{d.component} / {d.element}: {d.description}", qty=d.qty, severity=d.severity, urgency=d.urgency,
                                needs_contractor="Y" if contr else "N", contractor_basis=basis, evidence=f"{d.report_file} p.{d.page} (def {d.def_id})",
                                **p, procurement_path=procurement_path(p["est_cost"]) if contr else "crew work (no procurement)",
                                assigned_crew=crew, earliest_start=start, schedule_reason=sreason, crew_work_type=wt,
                                est_hours=float(hours.get(wt, 8.0)) if wt else "", who_acts=who, in_hand_wo=inh, decision=approved.get(aid, "")))
            flags.append((g, f"{aid}: {why}", f"{d.report_file} p.{d.page}"))
        # --- bridge-level rules ---
        temp = status == "E"   # P4: temporary structure: old/bypassed ratings do not drive the group
        if low3 and not temp:
            txt = ", ".join(f"{k}={v}" for k, v in low3.items())
            ev = ev_r or f"DERIVED_bridges {', '.join(k for k in low3)}"
            if status == "K":
                flags.append(("Needs a contractor",
                              f"rating <=3 ({txt}) but bridge CLOSED (Item 41=K): confirm the closure is secure and move the repair forward, not an emergency (B7; P3)", f"DERIVED_bridges OPEN_CLOSED_POSTED_041=K; {ev}"))
            else:
                flags.append(("Act now", f"rating 3 or lower ({txt}) on an open bridge (B3 Act now); source: {src}", ev))
        if len(poor_down) and status not in ("E",) and r is not None:
            x = poor_down.iloc[0]
            g_, w_ = ("Needs a contractor", "newest report moves bridge condition to Poor (min of deck/super/sub/culvert <=4) but bridge CLOSED (P3)") if status == "K" else ("Act now", f"newest report moves bridge condition {x.dataset_value} -> Poor (min of deck/super/sub/culvert); Jack B5: Fair in database, poor in report = Act now (P14)")
            flags.append((g_, w_, f"{x.report_file} p.{x.page or 1} vs DERIVED_bridges BRIDGE_CONDITION={x.dataset_value}"))
        if len(rating_diffs):
            txt = "; ".join(f"{x.field} DB {x.dataset_value} vs report {x.report_value}" for _, x in rating_diffs.iterrows())
            flags.append(("Records disagree, please check", f"newest report and DB differ by >=1 on main ratings (deck/super/sub/culvert): {txt} (B3/B7; B1/P1 report used)", f"{rating_diffs.iloc[0].report_file} p.{rating_diffs.iloc[0].page or 1} vs DERIVED_bridges"))
        if len(understated) and nums and min(nums.values()) <= 4:
            x = understated.iloc[0]
            flags.append(("Records disagree, please check", f"report contradicts itself: {x.report_value} on a Poor bridge (ratings {'/'.join(rat[k] for k in MAIN_RATINGS)}) (B3; P13)", f"{x.report_file} p.{x.page or 1}"))
        post = bc[bc.conflict_type == "posting_required_not_in_dataset"]
        if len(post):
            flags.append(("Act now", f"report says posting required ({post.iloc[0].report_value}) but DB shows not posted", f"{post.iloc[0].report_file} vs DERIVED_bridges OPEN_CLOSED_POSTED_041={status}"))
        # B7 storm + scour trigger (P15)
        scr = S(r.scour_113) if (r is not None and S(r.scour_113)) else S(b.SCOUR_CRITICAL_113)
        if scr.isdigit() and int(scr) <= 3 and len(st):
            try: last_insp = pd.Timestamp(S(r.report_date)) if (r is not None and S(r.report_date)) else pd.Timestamp(f"20{b.DATE_OF_INSPECT_090[2:4]}-{b.DATE_OF_INSPECT_090[:2]}-01")
            except Exception: last_insp = pd.Timestamp("2000-01-01")
            blat, blon = nbi_deg(b.LAT_016), -nbi_deg(b.LONG_017)
            near = st[(st.dt > last_insp) & ((((st.lat - blat) * 111) ** 2 + ((st.lon - blon) * 82) ** 2) < 25 ** 2)].sort_values("dt")
            if len(near): flags.append(("Act now", f"scour-critical (Item 113={scr}) and a flood-type storm within 25 km after the last inspection ({near.iloc[-1].BEGIN_DATE_TIME}): Act now until checked (B7; P15)", "PUBLIC_storm_events.csv"))
        if r is None:
            low = min(nums.values()) if nums else 9
            if low == 4: flags.append(("Plan", f"no report in repo; DB lowest main rating 4 (Poor): request newest report and plan (P10)", f"DERIVED_bridges ratings {rat['deck_058']}/{rat['super_059']}/{rat['sub_060']}/{rat['culvert_062']}, 090={b.DATE_OF_INSPECT_090}"))
        if not flags:
            flags.append(("No action", "only Schedule/minor findings or none (B3 No action)" + ("" if r is not None else "; DB fallback, no report in repo (P10)"), ev_r or f"DERIVED_bridges ratings {rat['deck_058']}/{rat['super_059']}/{rat['sub_060']}"))
        # precedence (B7): Act now > Records disagree > Needs a contractor > Plan > No action; closed bridges never Act now (P3)
        if status == "K": flags = [(("Needs a contractor" if g == "Act now" else g), w, e) for g, w, e in flags]
        flags.sort(key=lambda f: (RANK[f[0]], f[1]))
        g0 = flags[0][0]
        bridges.append(dict(bridge=bid, structure_number_008=sn, town=b.TOWN, cluster=b.CLUSTER, district=b.HIGHWAY_DISTRICT_002, group=g0,
                            reason=flags[0][1], evidence=flags[0][2], other_flags=" | ".join(f"[{g}] {w}" for g, w, _ in flags[1:]),
                            source=src, newest_report=S(r.report_id) if r is not None else "", report_date=S(r.report_date) if r is not None else "",
                            ratings_used=f"{rat['deck_058']}/{rat['super_059']}/{rat['sub_060']}/{rat['channel_061']}/{rat['culvert_062']}",
                            db_ratings=f"{b.DECK_COND_058}/{b.SUPERSTRUCTURE_COND_059}/{b.SUBSTRUCTURE_COND_060}/{b.CHANNEL_COND_061}/{b.CULVERT_COND_062}",
                            db_condition=b.BRIDGE_CONDITION, status_041=status, n_actions=n, n_urgent_contractor=sum(1 for a in actions if a["structure_number_008"] == sn and a["needs_contractor"] == "Y" and a["urgency"] in ("Immediate", "ASAP")),
                            n_conflicts=len(bc), labels=" | ".join(labels), owner=b.OWNER_022, who_acts=who, lat=b.LAT_016, lon=b.LONG_017))
        if not any(a["structure_number_008"] == sn for a in actions):
            actions.append(dict(action_id=f"ACT-{b.BDEPT}-{sn[6:9]}-00", bridge=bid, structure_number_008=sn, town=b.TOWN, level="bridge", group=g0, reason=flags[0][1],
                                finding="(bridge-level)", qty="", severity="", urgency="", needs_contractor="", contractor_basis="", evidence=flags[0][2],
                                price_item="", price_unit="", low_bid_unit_price=None, price_contract="", est_cost=None, price_note="", procurement_path="",
                                assigned_crew="", earliest_start="", schedule_reason="", crew_work_type="", est_hours="", who_acts=who, in_hand_wo="", decision=approved.get(f"ACT-{b.BDEPT}-{sn[6:9]}-00", "")))
    bg = pd.DataFrame(bridges); ac = pd.DataFrame(actions)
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
