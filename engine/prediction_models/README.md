# Prediction models -> triage inputs (deterioration, pricing, priority)

Deterministic Python + pandas, no LLM or network calls. **Inputs to consider for triage, not decisions**:
the triage engine's groups (`engine/triage_desk`) are unchanged; this adds a ranked list and per-bridge numbers beside them.

## Run (one command, from repo root)

```bash
python3 engine/prediction_models/run.py          # needs pandas, numpy
python3 engine/prediction_models/build_dashboard.py   # writes out/dashboard.html (offline SME page)
# data: data/raw/Grokathon-main/data/bridges/ (event zip) or TRIAGE_RAW=/path/to/data/bridges
# optional: uses engine/triage_desk/out/bridge_groups.csv (newest-report ratings) and data/parsed/defs_full.csv
```
`engine/triage_desk/run_all.sh` also calls it after the triage engine. Outputs go to `engine/prediction_models/out/`.

| File | What |
|---|---|
| `priority_inputs.csv` | all 200 bridges ranked by risk x consequence, with card label, window/reminder dates, cost now vs if wait (ranges), rationale |
| `deterioration.csv` | time at rating, method (own trend vs network), predicted next-drop year + 80% band, P(drop in 2 / 5 yrs) |
| `risk_now.csv` | condition risk independent of the last NBI rating: newest report, findings, element CS3/CS4, age, storm exposure, work orders |
| `pricing.csv` | repair / rehab / replace cost ranges per bridge (ASSUMPTIONS) |
| `rank_comparison.csv`, `criteria_legend.md` | side-by-side engine rank vs model rank for all 200 bridges, with every scoring criterion as a column |
| `dashboard.html` | self-contained SME dashboard (inline CSS/JS, embedded data, no CDN); rebuild with `build_dashboard.py` |
| `time_at_rating.csv`, `backtest_detail.csv`, `backtest_summary.md`, `pricing_metrics.md`, `metrics.json`, `demo_bridges.md` | model evidence |

## Method (short)
1. **Time at rating.** Governing rating = min(deck 58, super 59, sub 60, culvert 62) per NBI year (1992-2025). One-year blips (6,5,6) are smoothed. Spells of constant rating end in a drop (event), an improvement (censored: work reset the clock) or the last record (censored). Spells starting at the first record are excluded from the duration fit (entry unknown). Kaplan-Meier median / P10 / P90 per rating.
2. **Next drop.** Own trend if the bridge has >=15 yrs since its last improvement, >=2 points of decline and a linear fit with R^2 >= 0.6 (year it crosses current-0.5; band from slope +/-1.28 SE). Otherwise network KM conditional on years already at the rating. Predictions are never earlier than 2026.
3. **Drop probability.** Yearly hazard per rating (drops / bridge-years, all exposure). Chosen over the KM version because it beat the base rate in the backtest (see `backtest_summary.md`).
4. **Risk now** (0-100, percentile-weighted): newest report rating 30%, findings severity x urgency 20%, element CS3+2xCS4 share 15%, drops in last 10 yrs 10%, age 10%, flood-type storm events within 15 km 2015-2025 for water crossings (x2 if scour critical) 10%, repair/emergency work orders in 3 yrs 5%. **Heuristic weights, not fitted or validated.** Flag `risky now` if rating <=4, >=2 severe/critical findings, or >=25% element quantity poor.
5. **Action ladder.** 5-6 preserve / targeted repair; 4 rehabilitate; <=3 replace / emergency. Preservation window = expected year of reaching 4 (from 5: next drop; from 6: next drop + median years at 5). Reminder = window close - 90 days.
6. **Pricing (ASSUMPTIONS).** Repair = bid unit prices (partial-depth deck excavation + rapid-hardening repair, 4 in deep) x 5-20% of deck area; excludes mobilization, traffic control, design. Rehab / replace = deck area x network P10-P90 $/m2 of NBI item 94 (bridge improvement cost) by item 75A work type. Mixing item prices with whole-project estimates makes the "cost of waiting" ratio rough.
7. **Priority** = 100 x risk_index x (0.5 + consequence_index); risk_index = 0.6 risk-now + 0.4 P(drop 5y) x concern (1 at <=6, 0.5 at 7, 0.1 at 8-9); consequence = ADT 60%, detour 30%, posted/closed 10% (percentile ranks).

All thresholds and weights are constants at the top of `run.py`.
If the backtest fails the trust rule (within-2-yr >= 50% and band coverage >= 70%) the text says **"early warning to inspect"**, not a cost forecast. It currently fails.

`survival.py` also runs standalone (`python3 engine/prediction_models/survival.py <data/bridges> <outdir>`) to write the original preservation-window `predictions.csv`.

Data: repo/event data only, no new public data added. Simulated findings and work orders are synthetic; NBI ratings and bridge identities are real.
