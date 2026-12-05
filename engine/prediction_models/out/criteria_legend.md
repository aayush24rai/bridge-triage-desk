# Criteria legend: engine rank vs prediction-model rank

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
  the bridge more urgent than the engine). `model_rank` and `priority_score` are unchanged by
  the recommended order below.
- **Recommended order** (`rank_overall`) uses the engine group first, then cost of waiting
  inside the group. See the next section. The CSV is written in this order.

## Recommended order (two-step)

`rank_overall` is the order to review. The rules engine's action group stays the first sort key.
Inside a group, bridges with a larger predicted cost of waiting come first. This does not move a
bridge into a different group, and it does not replace `model_rank`.

1. **Bucket** (`rank_bucket`) is the engine group, unchanged, in this order: **Act now**, then
   **Records disagree, please check**, then **Needs a contractor**, then **Plan**, then **No action**.
2. **Inside the bucket** (`rank_within_bucket`), rank by cost of waiting descending.
   `cost_of_waiting_usd` = `cost_if_wait_mid_usd` − `cost_now_mid_usd`. Each midpoint is
   (`lo` + `hi`) / 2 of the estimate already on the row (`cost_now_lo` / `cost_now_hi`, and
   `cost_if_wait_lo` / `cost_if_wait_hi`).
3. Ties break by `cost_if_wait_mid_usd` descending, then `priority_score` descending, then
   bridge id (`bridge_key`) A to Z. The bridge-id step only applies when the earlier keys are
   equal, so every bridge has one rank.
4. If `cost_now` is missing (action **Monitor** has no repair, rehab, or replace range) or
   `cost_if_wait` is missing, do **not** fill in a dollar value. `cost_of_waiting_usd` is blank.
   Those bridges go at the end of their bucket, ordered by `priority_score` descending (bridge id
   A to Z when the score ties). A midpoint that can still be computed is stored, and it is not
   used to place that bridge ahead of bridges that have both costs.

`rank_method` repeats this rule in one line on every row.

**Caveat.** Targeted repair uses bid unit prices times an assumed share of the deck. Rehab and
replace use deck area times the network P10–P90 of NBI Item 94 ($/m²). Those are different cost
bases, and the deterioration backtest does not support a cost forecast, so cost of waiting is a
**rough signal** for ordering inside a group. It is not a bid, a savings estimate, or a reason to
change the engine group. `cost_of_waiting_range` is the older text range (gap between the lo/hi
bounds). `cost_of_waiting_usd` is the midpoint gap used for this sort.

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

## Prediction model — cost (assumptions)

Costs do **not** enter `model_rank` or `priority_score`. They do set `rank_overall` inside each
engine group, as a rough signal (see above). Repair = bid unit prices (partial-depth deck
excavation + rapid-hardening repair, 4 in deep) × assumed 5–20% of deck. Rehab / replace = deck
area × network P10–P90 of NBI Item 94 ($/m²) by Item 75A work type. The two bases are different,
so cost of waiting is not a ratio to headline.
Columns: `action_now`, `cost_now_lo`/`hi`, `cost_now_mid_usd`, `action_if_wait`,
`cost_if_wait_lo`/`hi`, `cost_if_wait_mid_usd`, `cost_of_waiting_usd`, `cost_of_waiting_range`,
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
