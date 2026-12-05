#!/usr/bin/env python3
"""Compare triage-engine rank vs prediction-model rank. One row per bridge.

    python3 engine/prediction_models/compare_ranks.py   # from repo root

Reads existing outputs (does not re-fit models):
  engine/triage_desk/out/bridge_groups.csv
  engine/prediction_models/out/priority_inputs.csv, risk_now.csv, deterioration.csv
  DERIVED_bridges.csv via TRIAGE_RAW / paths.raw_dir()

Writes:
  engine/prediction_models/out/rank_comparison.csv
  engine/prediction_models/out/criteria_legend.md

Engine order (workbook.py): group precedence
  Act now > Records disagree, please check > Needs a contractor > Plan > No action,
  then alphabetical by bridge ID (e.g. A-13-024/0EF) within a group.
Model order: risk x consequence priority_score (already in priority_inputs.csv), ties broken by bdept.
"""
from __future__ import annotations
import os, sys, re, math
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "triage_desk"))
try:
    from paths import raw_dir, repo_root
    RAW, ROOT = Path(os.environ.get("TRIAGE_RAW") or raw_dir()), repo_root()
except Exception:
    ROOT = HERE.parents[1]
    RAW = Path(os.environ.get("TRIAGE_RAW", ROOT / "data/raw/Grokathon-main/data/bridges"))

OUT = Path(os.environ.get("PRED_OUT", HERE / "out"))

# Must match run.py
RISK_WEIGHTS = dict(report_rating=0.30, findings=0.20, elements=0.15, trend=0.10,
                    age=0.10, storm=0.10, work_orders=0.05)
RISK_NOW_SHARE = 0.6
ENGINE_GROUPS = ["Act now", "Records disagree, please check", "Needs a contractor", "Plan", "No action"]
ENGINE_ORDER = {g: i for i, g in enumerate(ENGINE_GROUPS)}


def ddmmss(v, neg=False):
    try:
        s = str(int(float(v))).zfill(8 if not neg else 9)
    except Exception:
        return np.nan
    d, m, sec = int(s[:-6]), int(s[-6:-4]), int(s[-4:]) / 100
    x = d + m / 60 + sec / 3600
    return -x if neg else x


def pct_rank(s):
    s = pd.to_numeric(s, errors="coerce")
    return s.rank(pct=True).fillna(0.0)


def split_ratings(s, keys=("deck", "super", "sub", "channel", "culvert")):
    parts = [p.strip() for p in str(s or "").split("/")]
    out = {}
    for i, k in enumerate(keys):
        out[k] = parts[i] if i < len(parts) else ""
    return out


def classify_text(t):
    """Map a reason / other_flag sentence to a rule id (first match)."""
    t = (t or "").strip()
    if not t or t.lower() == "nan":
        return None
    low = t.lower()
    if "labels this 'immediate' but rates it minor" in low or "treated as routine" in low:
        return "immediate_minor_downgraded"
    if "scour-critical" in low and "storm" in low:
        return "storm_scour"
    if "posted weight limit" in low:
        return "posting_missing"
    if "rates this bridge poor, but the database still says" in low:
        return "fair_to_poor"
    if "disagree on a main rating" in low:
        return "rating_disagree"
    if "contradicts itself" in low:
        return "self_contradict"
    if "no inspection report on file and the database shows a main rating of 4" in low:
        return "no_report_rating4"
    if "main rating is 3 or lower" in low and "closed" in low:
        return "rating_le3_closed"
    if "main rating is 3 or lower" in low:
        return "rating_le3"
    if "marked this finding immediate" in low:
        return "immediate"
    if "asap and it is contractor work" in low:
        return "asap_contractor"
    if "marked this finding asap; in-house crews" in low:
        return "asap_crew"
    if "contractor work" in low and "prioritize" in low:
        return "prioritize_contractor"
    if "marked this finding prioritize; in-house crews" in low:
        return "prioritize_crew"
    if "only minor or routine" in low:
        return "no_action"
    return "other"


def label_flags(labels):
    t = str(labels or "")
    return dict(
        flag_posted_30day="30-day check of the posting signs" in t,
        flag_rerating="Re-rating flag" in t or "re-rating flag" in t.lower(),
        flag_12mo_interval="12-month" in t,
        flag_temporary="temporary structure" in t.lower(),
        flag_closed_secure="closed: confirm the closure" in t.lower() or "bridge is closed" in t.lower(),
    )


def money(x):
    if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
        return "n/a"
    if abs(x) >= 1e6:
        return f"${x/1e6:.1f}M"
    if abs(x) >= 1e3:
        return f"${x/1e3:.0f}k"
    return f"${x:.0f}"


def build():
    bg = pd.read_csv(OUT.parent.parent / "triage_desk" / "out" / "bridge_groups.csv", dtype=str)
    # workbook.py: sort by group order, then bridge id
    bg["_o"] = bg.group.map(ENGINE_ORDER).fillna(9).astype(int)
    bg = bg.sort_values(["_o", "bridge"], kind="mergesort").reset_index(drop=True)
    bg["engine_rank"] = np.arange(1, len(bg) + 1)

    pri = pd.read_csv(OUT / "priority_inputs.csv")
    rk = pd.read_csv(OUT / "risk_now.csv")
    det = pd.read_csv(OUT / "deterioration.csv")
    try:
        from dbio import load_source
        bridges = load_source("bridges", raw=RAW).astype(str)
    except Exception:
        bridges = pd.read_csv(RAW / "DERIVED_bridges.csv", dtype=str)

    # recompute contributions on the same 200-bridge set (must match run.py)
    r = rk.set_index("structure_number_008")
    report_pct_inv = 1 - pct_rank(r.best_current_rating)
    findings_pct = pct_rank(r.findings_score)
    elements_pct = pct_rank(r.element_poor_share.fillna(0))
    trend_pct = pct_rank(r.drops_last10y)
    age_pct = pct_rank(r.age_years)
    storm_pct = pct_rank(r.storm_exposure)
    wo_pct = pct_rank(r.wo_repair_emergency_3y)
    contrib = pd.DataFrame({
        "structure_number_008": r.index,
        "rn_report_rating_pct": report_pct_inv.values,
        "rn_report_rating_contrib": (RISK_WEIGHTS["report_rating"] * report_pct_inv * 100).round(2),
        "rn_findings_pct": findings_pct.values,
        "rn_findings_contrib": (RISK_WEIGHTS["findings"] * findings_pct * 100).round(2),
        "rn_elements_pct": elements_pct.values,
        "rn_elements_contrib": (RISK_WEIGHTS["elements"] * elements_pct * 100).round(2),
        "rn_trend_pct": trend_pct.values,
        "rn_trend_contrib": (RISK_WEIGHTS["trend"] * trend_pct * 100).round(2),
        "rn_age_pct": age_pct.values,
        "rn_age_contrib": (RISK_WEIGHTS["age"] * age_pct * 100).round(2),
        "rn_storm_pct": storm_pct.values,
        "rn_storm_contrib": (RISK_WEIGHTS["storm"] * storm_pct * 100).round(2),
        "rn_wo_pct": wo_pct.values,
        "rn_wo_contrib": (RISK_WEIGHTS["work_orders"] * wo_pct * 100).round(2),
    })
    # consequence contributions (same formulas as run.py)
    p = pri.set_index("structure_number_008")
    adt_pct = pct_rank(np.log1p(pd.to_numeric(p.adt, errors="coerce").fillna(0)))
    det_pct = pct_rank(pd.to_numeric(p.detour_km, errors="coerce").fillna(0))
    posted = p.status_041.isin(["P", "R", "D", "E", "K"]).astype(float)
    cons = pd.DataFrame({
        "structure_number_008": p.index,
        "cons_adt_pct": adt_pct.values,
        "cons_adt_contrib": (0.6 * adt_pct).round(3),
        "cons_detour_pct": det_pct.values,
        "cons_detour_contrib": (0.3 * det_pct).round(3),
        "cons_status_posted_or_closed": posted.astype(int).values,
        "cons_status_contrib": (0.1 * posted).round(3),
    })

    loc = bridges.set_index("STRUCTURE_NUMBER_008")
    rows = []
    for _, e in bg.iterrows():
        sn = e.structure_number_008
        if sn not in p.index:
            continue
        m = p.loc[sn]
        risk = r.loc[sn] if sn in r.index else None
        ctb = contrib.set_index("structure_number_008").loc[sn]
        cn = cons.set_index("structure_number_008").loc[sn]
        db_r = split_ratings(e.db_ratings)
        rp_r = split_ratings(e.ratings_used)
        brow = loc.loc[sn] if sn in loc.index else None
        texts = [str(e.reason)] + ([x for x in str(e.other_flags or "").split(" | ") if x and x != "nan"])
        fired = {classify_text(t) for t in texts}
        fired.discard(None)
        win = classify_text(e.reason)
        lf = label_flags(e.labels)
        concern = 1.0 if m.best_current_rating <= 6 else (0.5 if m.best_current_rating == 7 else 0.1)
        if pd.isna(m.best_current_rating):
            concern = 0.5
        p5 = m.p_drop_5y if pd.notna(m.p_drop_5y) else np.nan
        ri_now = RISK_NOW_SHARE * m.risk_now_score / 100
        ri_p = (1 - RISK_NOW_SHARE) * p5 * concern if pd.notna(p5) else np.nan
        lat = ddmmss(e.lat) if pd.notna(e.lat) and str(e.lat) else (ddmmss(brow.LAT_016) if brow is not None else np.nan)
        lon = -ddmmss(e.lon) if pd.notna(e.lon) and str(e.lon) else (ddmmss(brow.LONG_017, True) if brow is not None else np.nan)
        rows.append(dict(
            # identity / location
            bridge_key=e.bridge,
            structure_number_008=sn,
            town=e.town,
            cluster=e.cluster,
            district=e.district,
            facility_carried=(str(brow.FACILITY_CARRIED_007).strip() if brow is not None else ""),
            features_desc=(str(brow.FEATURES_DESC_006A).strip() if brow is not None else ""),
            lat=None if lat != lat else round(float(lat), 5),
            lon=None if lon != lon else round(float(lon), 5),
            # ranks
            engine_rank=int(e.engine_rank),
            engine_group=e.group,
            model_rank=int(m["rank"]),
            rank_diff=int(e.engine_rank) - int(m["rank"]),  # >0: model ranks more urgent
            priority_score=m.priority_score,
            risk_index=m.risk_index,
            consequence_index=m.consequence_index,
            risk_now_score=m.risk_now_score,
            risk_now_flag=m.risk_now_flag,
            # condition
            db_deck=db_r["deck"], db_super=db_r["super"], db_sub=db_r["sub"],
            db_channel=db_r["channel"], db_culvert=db_r["culvert"],
            db_condition=e.db_condition,
            report_deck=rp_r["deck"], report_super=rp_r["super"], report_sub=rp_r["sub"],
            report_channel=rp_r["channel"], report_culvert=rp_r["culvert"],
            nbi_min_rating=m.nbi_min_rating, report_min_rating=m.report_min_rating,
            best_current_rating=m.best_current_rating, nbi_lags_report=m.nbi_lags_report,
            # costs (ASSUMPTIONS)
            action_now=m.action_now, cost_now_lo=m.cost_now_lo, cost_now_hi=m.cost_now_hi,
            action_if_wait=m.action_if_wait, cost_if_wait_lo=m.cost_if_wait_lo, cost_if_wait_hi=m.cost_if_wait_hi,
            cost_of_waiting_range=m.cost_of_waiting_range,
            nbi_item94_bridge_imp_usd=m.nbi_item94_bridge_imp_usd,
            cost_label="ASSUMPTION: repair = bid unit prices x assumed share of deck; rehab/replace = NBI item 94 $/m2 network P10-P90. Different cost bases.",
            # drop forecast
            p_drop_2y=m.p_drop_2y, p_drop_5y=m.p_drop_5y,
            drop_method=m.method, years_at_rating=m.years_at_rating,
            typical_years_at_rating=m.typical_years_at_rating,
            predicted_drop_year=m.predicted_drop_year, drop_p10=m.drop_p10, drop_p90=m.drop_p90,
            window_close_date=m.window_close_date, reminder_date=m.reminder_date,
            concern_weight=concern,
            risk_index_from_risk_now=None if pd.isna(ri_now) else round(ri_now, 3),
            risk_index_from_pdrop5y=None if pd.isna(ri_p) else round(ri_p, 3),
            # risk-now raw + contributions (weights in criteria_legend.md)
            findings_score=None if risk is None else risk.findings_score,
            n_severe_critical=m.n_severe_critical, n_section_loss_scour=m.n_section_loss_scour,
            element_poor_share=m.element_poor_share, element_cs4_qty=None if risk is None else risk.element_cs4_qty,
            drops_last10y=None if risk is None else risk.drops_last10y,
            age_years=m.age_years,
            flood_events_15km_2015_2025=m.flood_events_15km_2015_2025,
            over_water=m.over_water, scour_critical=m.scour_critical,
            storm_exposure=None if risk is None else risk.storm_exposure,
            wo_repair_emergency_3y=m.wo_repair_emergency_3y,
            wo_open_or_deferred=None if risk is None else risk.wo_open_or_deferred,
            rn_report_rating_pct=round(ctb.rn_report_rating_pct, 3),
            rn_report_rating_contrib=ctb.rn_report_rating_contrib,
            rn_findings_pct=round(ctb.rn_findings_pct, 3), rn_findings_contrib=ctb.rn_findings_contrib,
            rn_elements_pct=round(ctb.rn_elements_pct, 3), rn_elements_contrib=ctb.rn_elements_contrib,
            rn_trend_pct=round(ctb.rn_trend_pct, 3), rn_trend_contrib=ctb.rn_trend_contrib,
            rn_age_pct=round(ctb.rn_age_pct, 3), rn_age_contrib=ctb.rn_age_contrib,
            rn_storm_pct=round(ctb.rn_storm_pct, 3), rn_storm_contrib=ctb.rn_storm_contrib,
            rn_wo_pct=round(ctb.rn_wo_pct, 3), rn_wo_contrib=ctb.rn_wo_contrib,
            # consequence raw + contributions
            adt=m.adt, detour_km=m.detour_km, status_041=e.status_041,
            cons_adt_pct=round(cn.cons_adt_pct, 3), cons_adt_contrib=cn.cons_adt_contrib,
            cons_detour_pct=round(cn.cons_detour_pct, 3), cons_detour_contrib=cn.cons_detour_contrib,
            cons_status_posted_or_closed=int(cn.cons_status_posted_or_closed),
            cons_status_contrib=cn.cons_status_contrib,
            # engine rules / fields it keys on
            engine_winning_rule=win,
            engine_winning_reason=e.reason,
            engine_other_flags="" if str(e.other_flags) == "nan" else e.other_flags,
            engine_sub_label="" if str(e.sub_label) == "nan" else e.sub_label,
            engine_source=e.source, engine_evidence=e.evidence,
            newest_report="" if str(e.newest_report) == "nan" else e.newest_report,
            report_date="" if str(e.report_date) == "nan" else e.report_date,
            rule_immediate="immediate" in fired,
            rule_rating_le3="rating_le3" in fired,
            rule_rating_le3_closed="rating_le3_closed" in fired,
            rule_fair_to_poor="fair_to_poor" in fired,
            rule_rating_disagree="rating_disagree" in fired,
            rule_self_contradict="self_contradict" in fired,
            rule_posting_missing="posting_missing" in fired,
            rule_storm_scour="storm_scour" in fired,
            rule_asap_contractor="asap_contractor" in fired,
            rule_asap_crew="asap_crew" in fired,
            rule_prioritize_contractor="prioritize_contractor" in fired,
            rule_prioritize_crew="prioritize_crew" in fired,
            rule_no_report_rating4="no_report_rating4" in fired,
            rule_immediate_minor_downgraded="immediate_minor_downgraded" in fired,
            rule_no_action="no_action" in fired,
            **lf,
            n_actions=pd.to_numeric(e.n_actions, errors="coerce"),
            n_urgent_contractor=pd.to_numeric(e.n_urgent_contractor, errors="coerce"),
            n_conflicts=pd.to_numeric(e.n_conflicts, errors="coerce"),
            owner=e.owner, who_acts=e.who_acts,
            engine_labels="" if str(e.labels) == "nan" else e.labels,
            card_label=m.card_label, rationale=m.rationale,
        ))
    df = pd.DataFrame(rows).sort_values("model_rank")
    # sanity: reconstructed risk_now should match within 0.2 (rounding)
    recon = (df.rn_report_rating_contrib + df.rn_findings_contrib + df.rn_elements_contrib
             + df.rn_trend_contrib + df.rn_age_contrib + df.rn_storm_contrib + df.rn_wo_contrib)
    drift = (recon - df.risk_now_score).abs().max()
    return df, drift


LEGEND = """# Criteria legend: engine rank vs prediction-model rank

Source files: `engine/triage_desk/out/bridge_groups.csv` (existing rules engine) and
`engine/prediction_models/out/priority_inputs.csv` / `risk_now.csv` (prediction models).
All costs are planning **assumptions**. Simulated findings and work orders are synthetic;
NBI ratings and bridge identities are real.

## How each rank is ordered

- **Engine rank** follows the review-workbook sort in `engine/triage_desk/workbook.py`:
  group precedence **Act now > Records disagree, please check > Needs a contractor > Plan > No action**,
  then alphabetical by bridge ID (for example `A-13-024/0EF`) within a group. The engine does not
  compute a numeric score; this is the only documented ordering among the 200 bridges.
- **Model rank** is the sort of `priority_score` (risk × consequence) already written to
  `priority_inputs.csv`. `rank_diff` = engine rank − model rank (positive means the model ranks
  the bridge more urgent than the engine).

## Prediction model — risk-now (0–100)

`risk_now_score` = sum of (weight × percentile rank) × 100. Percentiles are over the 200 bridges.
**Weights are heuristics, not fitted or validated.** Flag `risky now` if newest rating ≤ 4,
≥ 2 severe/critical findings, or ≥ 25% of element quantity is poor (CS3 + 2×CS4).

| Criterion | Source field | Weight | Raw column | Contribution column |
|---|---|---:|---|---|
| Newest / best current rating (inverted: lower rating → higher risk) | min(newest report deck/super/sub if present, else NBI 58/59/60/62); report ratings from `bridge_groups.ratings_used` | 0.30 | `best_current_rating` | `rn_report_rating_contrib` |
| Findings severity × urgency (structural components ×1.5) | `data/parsed/defs_full.csv` | 0.20 | `findings_score` (also `n_severe_critical`, `n_section_loss_scour`) | `rn_findings_contrib` |
| Element condition | `DERIVED_elements.csv`: share of quantity in CS3 + 2×CS4 (elements < 1000) | 0.15 | `element_poor_share`, `element_cs4_qty` | `rn_elements_contrib` |
| Recent rating trend | NBI rating history: count of governing-rating drops in last 10 years | 0.10 | `drops_last10y` | `rn_trend_contrib` |
| Age | 2026 − max(year built, year reconstructed) | 0.10 | `age_years` | `rn_age_contrib` |
| Storm exposure | `PUBLIC_storm_events.csv` flood-type events within 15 km, 2015–2025, water crossings only; ×2 if scour critical (Item 113 ≤ 3) | 0.10 | `storm_exposure` (also `flood_events_15km_2015_2025`, `over_water`, `scour_critical`) | `rn_storm_contrib` |
| Work orders | `SIMULATED_work_orders.csv` Repair/Emergency in last 3 years (synthetic) | 0.05 | `wo_repair_emergency_3y` (also `wo_open_or_deferred`) | `rn_wo_contrib` |

`rn_*_pct` is the percentile (0–1) used before multiplying by the weight.

## Prediction model — drop probability and concern

| Criterion | Source / rule | Column |
|---|---|---|
| P(drop within 2 years), P(drop within 5 years) | Yearly hazard by governing rating (drops / bridge-years on NBI history). Used in outputs because it beat the base rate in the 2015 backtest (see `backtest_summary.md`) | `p_drop_2y`, `p_drop_5y` |
| Predicted next-drop year + 80% band | Own linear trend if ≥15 years since last improvement, ≥2 points of decline, R² ≥ 0.6; else Kaplan–Meier median / P10 / P90 conditional on years already at the rating | `predicted_drop_year`, `drop_p10`, `drop_p90`, `drop_method` |
| Time at rating | Years at current governing NBI rating; network KM median | `years_at_rating`, `typical_years_at_rating` |
| Concern weight | 1.0 if best current rating ≤ 6; 0.5 at 7; 0.1 at 8–9 (a drop matters more near the rehab threshold) | `concern_weight` |
| Risk-index parts | `risk_index` = 0.6 × risk-now/100 + 0.4 × P(drop 5y) × concern | `risk_index_from_risk_now`, `risk_index_from_pdrop5y` |

## Prediction model — consequence and priority

`consequence_index` = 0.6 × percentile(log1p(ADT)) + 0.3 × percentile(detour km) + 0.1 if Item 41 is P/R/D/E/K.
`priority_score` = 100 × `risk_index` × (0.5 + `consequence_index`).

| Criterion | Source field | Weight | Raw column | Contribution column |
|---|---|---:|---|---|
| Average daily traffic | NBI Item 29, log1p, percentile | 0.60 | `adt` | `cons_adt_contrib` |
| Detour length | NBI Item 19, km, percentile | 0.30 | `detour_km` | `cons_detour_contrib` |
| Posted / shored / temporary / closed | NBI Item 41 in {P, R, D, E, K} | 0.10 | `status_041`, `cons_status_posted_or_closed` | `cons_status_contrib` |

## Prediction model — cost (assumptions, not a scoring input)

Costs do **not** enter the rank. They are shown for triage context. Repair = bid unit prices
(partial-depth deck excavation + rapid-hardening repair, 4 in deep) × assumed 5–20% of deck.
Rehab / replace = deck area × network P10–P90 of NBI Item 94 ($/m²) by Item 75A work type.
The two bases are different, so the “cost of waiting” ratio is rough.
Columns: `action_now`, `cost_now_lo`/`hi`, `action_if_wait`, `cost_if_wait_lo`/`hi`,
`nbi_item94_bridge_imp_usd`.

## Existing triage engine — group assignment (first matching flag after sort)

Rules live in `engine/triage_desk/triage.py` and `rules.py`. Flags are collected, then sorted by
group precedence (and reason text). The first flag is the winning reason. Closed bridges (Item 41 = K)
never stay in Act now: that flag is rewritten to Needs a contractor. Temporary structures (Item 41 = E)
do not let old/bypassed ratings of 3 or lower drive the group. An Immediate label on a Minor, crew-type
item (graffiti/signs) is treated as Schedule and does not trigger Act now.

| Rule id (`engine_winning_rule` / `rule_*`) | What it keys on | Group it assigns |
|---|---|---|
| `immediate` | A finding with urgency Immediate (and not the Minor/crew exception) | Act now |
| `rating_le3` | Any main rating (deck/super/sub/culvert from newest report, else NBI) ≤ 3, on an open bridge | Act now |
| `rating_le3_closed` | Same, but Item 41 = K | Needs a contractor (closure-check wording) |
| `posting_missing` | Report says a weight limit is required; database Item 41 is not posted | Act now |
| `storm_scour` | Item 113 ≤ 3 and a flood-type storm within 25 km after last inspection | Act now (fires on 0 bridges in this data) |
| `fair_to_poor` | Database Fair/Good, newest report Poor. Default switch `FAIR_TO_POOR_WITH_NEWER_REPORT` = records_disagree_db_pending | Records disagree (sub-label “database pending update”); or Act now if the switch is flipped |
| `rating_disagree` | Newest report vs NBI differ on deck, super, sub, or culvert | Records disagree, please check |
| `self_contradict` | Structural contractor-category finding rated Minor/Schedule on a Poor bridge | Records disagree, please check |
| `asap_contractor` | Finding ASAP (or Immediate that lost Act now) that `needs_contractor` | Needs a contractor |
| `asap_crew` | Finding ASAP that in-house crews can do | Plan (if nothing higher won) |
| `prioritize_contractor` | Finding Prioritize that needs a contractor | Plan |
| `prioritize_crew` | Finding Prioritize that crews can do | Plan |
| `no_report_rating4` | No report on file and NBI main rating = 4 | Plan |
| `immediate_minor_downgraded` | Immediate + Minor + routine crew work (graffiti) | No action (provisional) |
| `no_action` | Nothing above fired | No action |

Boolean columns `rule_*` are true if that rule appears in the winning reason **or** in `engine_other_flags`
(so a lower-precedence rule that also fired is still visible).

## Existing triage engine — side flags (do not set the group, but are recorded)

| Flag | Source | Column |
|---|---|---|
| Posted-bridge 30-day sign check | Item 41 is P or R | `flag_posted_30day` |
| Re-rating after a drop | Rating fell after the last load rating, or a 2-point drop in history | `flag_rerating` |
| 12-month inspection interval | Rating ≤ 3, or District Bridge Engineer recommendation | `flag_12mo_interval` |
| Temporary structure | Item 41 = E | `flag_temporary` |
| Closed: confirm closure secure | Item 41 = K | `flag_closed_secure` |
| Urgent contractor findings, actions, report-vs-DB conflicts | counts from findings / conflicts files | `n_urgent_contractor`, `n_actions`, `n_conflicts` |
| Owner / who acts | NBI Item 22: 01 MassDOT work order; 03/04 letter to the town | `owner`, `who_acts` |

Winning reason text is in `engine_winning_reason`; other fired rules' wording is in `engine_other_flags`;
side-flag text is in `engine_labels`.
"""


def write_legend(path):
    path.write_text(LEGEND)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    df, drift = build()
    out_csv = OUT / "rank_comparison.csv"
    df.to_csv(out_csv, index=False)
    write_legend(OUT / "criteria_legend.md")
    # agreement stats for stdout
    # Spearman without scipy: Pearson of ranks (already ranks 1..n, no ties in either)
    er, mr = df.engine_rank.astype(float), df.model_rank.astype(float)
    sp = float(((er-er.mean())*(mr-mr.mean())).sum() / ((er-er.mean()).pow(2).sum()**0.5 * (mr-mr.mean()).pow(2).sum()**0.5))
    def overlap(k):
        a, b = set(df.nsmallest(k, "engine_rank").structure_number_008), set(df.nsmallest(k, "model_rank").structure_number_008)
        return len(a & b), sorted(df[df.structure_number_008.isin(a & b)].bridge_key)
    o10, n10 = overlap(10)
    o20, n20 = overlap(20)
    print(f"wrote {out_csv} ({len(df)} rows); risk_now recon drift={drift:.3f}")
    print(f"Spearman engine_rank vs model_rank: {sp:.3f}")
    print(f"Top-10 overlap: {o10}/10 {n10}")
    print(f"Top-20 overlap: {o20}/20 {n20}")


if __name__ == "__main__":
    main()
