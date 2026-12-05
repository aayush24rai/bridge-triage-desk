# Prediction models → triage inputs

Deterministic Python + pandas package (no LLM, no network calls) that turns NBI rating history, inspection reports, bid prices, and related tables into **inputs to consider for triage, not decisions**. The existing rules engine in `engine/triage_desk` is unchanged. This package adds drop-risk and cost ranges, a risk-now score independent of the last NBI rating, a ranked list, a comparison to the engine’s group order, and an offline SME dashboard.

## How to run

From the **repository root**, after unzipping the event data into `data/raw/` (so that `data/raw/Grokathon-main/data/bridges/DERIVED_bridges.csv` exists) and installing dependencies:

```bash
python3 -m pip install -r engine/prediction_models/requirements.txt   # pandas==3.1.2, numpy==2.5.5
python -m engine.prediction_models
python -m engine.prediction_models --db data/raw/Grokathon-main/data/bridges/bridges.sqlite
# equivalent:
python engine/prediction_models/run.py
```

`engine/triage_desk/run_all.sh` also calls `run.py` after the triage engine (and continues if this package is missing).

Configurable paths (environment variables):

| Variable | Default | Meaning |
|---|---|---|
| `TRIAGE_RAW` | `data/raw/Grokathon-main/data/bridges/` (or `engine/triage_desk/paths.raw_dir()`) | Folder with `DERIVED_bridges.csv`, `DERIVED_rating_history.csv`, `DERIVED_unit_costs.csv`, `DERIVED_elements.csv`, `PUBLIC_storm_events.csv`, `SIMULATED_work_orders.csv` |
| `TRIAGE_PARSED` | `data/parsed/` | `defs_full.csv` (findings) |
| `TRIAGE_REPO` | auto | Repository root |
| `PRED_OUT` | `engine/prediction_models/out/` | Output folder |

The run also reads `engine/triage_desk/out/bridge_groups.csv` when present, so newest-report ratings can override stale NBI ratings.


## Bridges database (source of truth)

All tabular model **inputs** are read from the Grokathon `bridges.sqlite` (default `--db` / `$TRIAGE_DB` / `data/raw/Grokathon-main/data/bridges/bridges.sqlite`). Pass a path with:

```bash
python -m engine.prediction_models --db /path/to/bridges.sqlite
```

| Logical input | Expected sqlite table (aliases tried) | CSV used only if the table is absent |
|---|---|---|
| Rating history | `DERIVED_rating_history` | `DERIVED_rating_history.csv` |
| Bridges (NBI 2025, Item 94) | `DERIVED_bridges` | `DERIVED_bridges.csv` |
| Elements | `DERIVED_elements` | `DERIVED_elements.csv` |
| Projects | `DERIVED_projects` | `DERIVED_projects.csv` |
| Unit / bid costs | `DERIVED_unit_costs` | `DERIVED_unit_costs.csv` |
| Storm events | `PUBLIC_storm_events` | `PUBLIC_storm_events.csv` |
| Work orders | `SIMULATED_work_orders` | `SIMULATED_work_orders.csv` |

**CSV fallbacks** are printed at the end of each run and recorded in `pred_run_log`. If `--db` is missing or is not a readable sqlite (a GitHub-contents fetch of the official `bridges.sqlite` binary was malformed / not page-aligned), the pipeline **builds a local** `bridges.sqlite` (or `bridges.local.sqlite` if a bad file is in the way) from those same-repo CSVs. That file lives under `data/raw/` and is **not committed**.

**Not in the bridges database** (still read from the triage engine / parsed reports):

- `data/parsed/defs_full.csv` — inspection findings
- `engine/triage_desk/out/bridge_groups.csv` — newest-report ratings and engine groups

### Outputs written back to the database

Each run **replaces** only `pred_*` tables (never alters `DERIVED_*`, `PUBLIC_*`, or `SIMULATED_*`). Every row gets `run_at` and `model_version`.

| Table | Contents |
|---|---|
| `pred_bridge_risk` | `priority_inputs.csv` (ranks, risk, costs, cards) |
| `pred_deterioration` | drop years, 80% bands, P(drop) |
| `pred_pricing` | repair/rehab/replace ranges |
| `pred_rank_comparison` | engine vs model ranks and criteria |
| `pred_backtest_summary` | key validation metrics (key/value) |
| `pred_run_log` | append-only log of each run and which input source was used |

CSV files and `dashboard.html` in `out/` are still written as well.

## Inputs

- `DERIVED_rating_history.csv` — ~4,814 NBI submission rows, ~200 bridges (1992–2025)
- `DERIVED_bridges.csv` — 2025 NBI record (ratings, Item 94 costs, ADT, detour, status, size)
- `DERIVED_elements.csv` — element condition states (CS1–CS4)
- `DERIVED_unit_costs.csv` — MassDOT bid unit prices (3 contracts)
- `PUBLIC_storm_events.csv` — NOAA storm events (flood-type exposure)
- `SIMULATED_work_orders.csv` — synthetic work orders
- `data/parsed/defs_full.csv` — parsed inspection findings (simulated + real reports)
- `engine/triage_desk/out/bridge_groups.csv` — engine group, newest-report ratings

Simulated findings and work orders are synthetic; NBI ratings and bridge identities are real.

## Outputs (`engine/prediction_models/out/`)

| File | What |
|---|---|
| `priority_inputs.csv` | All 200 bridges ranked by risk × consequence, with card label, window/reminder dates, cost now vs if-wait (ranges), rationale |
| `deterioration.csv` | Time at rating, method, predicted next-drop year + 80% band, P(drop in 2 / 5 yrs) |
| `risk_now.csv` | Condition risk independent of the last NBI rating |
| `pricing.csv` | Repair / rehab / replace cost ranges (ASSUMPTIONS) |
| `rank_comparison.csv` | Engine rank vs model rank, recommended order (engine group, then cost of waiting), every scoring criterion as a column |
| `criteria_legend.md` | Criterion, source field, weight or rule, and the two-step recommended order |
| `dashboard.html` | Self-contained SME dashboard (inline CSS/JS, embedded data, no CDN) |
| `time_at_rating.csv`, `backtest_detail.csv`, `backtest_summary.md`, `pricing_metrics.md`, `metrics.json`, `demo_bridges.md` | Model evidence |

Rebuild only the comparison or dashboard with `python engine/prediction_models/compare_ranks.py` or `python engine/prediction_models/build_dashboard.py`.

## Methods (short)

1. **Time at rating.** Governing rating = min(deck 58, super 59, sub 60, culvert 62) per NBI year. One-year blips are smoothed. Spells end in a drop (event), an improvement (censored: work reset the clock), or the last record (censored). Spells that start at the first record are excluded from the duration fit (entry unknown). Kaplan–Meier median / P10 / P90 per rating.
2. **Next drop.** Own linear trend if ≥15 years since the last improvement, ≥2 points of decline, and R² ≥ 0.6; otherwise the network KM estimate conditional on years already at the rating. When the **newest inspection report rates the bridge worse than NBI**, the card and the drop forecast use the report rating (elapsed at that rating is unknown, so the bridge is treated as just arriving there). The NBI-only year is kept as `nbi_predicted_drop_year` for audit.
3. **Drop probability.** Yearly hazard per rating (drops / bridge-years). Chosen over the KM version because it beat the base rate in the 2015 backtest.
4. **Risk-now** (0–100, percentile-weighted, **heuristic weights, not fitted**): newest report rating 30%, findings 20%, element CS3+2×CS4 share 15%, drops in last 10 years 10%, age 10%, flood-type storms within 15 km (water crossings; ×2 if scour critical) 10%, repair/emergency work orders in 3 years 5%. Flag `risky now` if rating ≤ 4, ≥ 2 severe/critical findings, or ≥ 25% of element quantity is poor.
5. **Action ladder.** 5–6 preserve / targeted repair; 4 rehabilitate; ≤ 3 replace / emergency. Preservation window = expected year of reaching 4. Reminder = window close minus 90 days.
6. **Pricing (ASSUMPTIONS).** Repair = bid unit prices (partial-depth deck excavation + rapid-hardening repair, 4 in deep) × 5–20% of deck; excludes mobilization and traffic control. Rehab / replace = deck area × network P10–P90 of NBI Item 94 ($/m²) by Item 75A work type. Mixing item prices with whole-project estimates makes the “cost of waiting” ratio rough.
7. **Priority** = 100 × risk_index × (0.5 + consequence_index); risk_index = 0.6 risk-now + 0.4 P(drop 5y) × concern; consequence = ADT 60%, detour 30%, posted/closed 10%. `model_rank` is this score (ties broken by bridge id). It is not replaced by the recommended order.
8. **Recommended order** (`rank_overall` in `rank_comparison.csv`). First key is the rules-engine group, unchanged: Act now, Records disagree, Needs a contractor, Plan, No action. Inside a group, sort by cost of waiting descending: midpoint of the cost-if-wait range minus midpoint of the cost-now range. Ties: cost-if-wait midpoint, then `priority_score`, then bridge id. Bridges missing `cost_now` (Monitor) or `cost_if_wait` are not imputed; they sort at the end of the group by `priority_score`. Repair prices and rehab/replace prices use different bases, so cost of waiting is a rough within-group signal, not a bid or a reason to change the group.

If the backtest fails the trust rule (within-2-year accuracy ≥ 50% and band coverage ≥ 70%) the generated text says **“early warning to inspect”**, not a cost forecast. It currently fails that rule.

## Validation results (fit on history through 2015, test 2016–2025)

These figures are from the committed `metrics.json` / `backtest_summary.md` / `pricing_metrics.md`. Do not treat them as marketing claims.

- **Accuracy line:** predicted the next governing-rating drop within two years for **27%** of the bridges that actually dropped in 2016–2025 (**n=59**; open-ended predictions count as misses). A naive “entry year + network median” baseline scored **44%**. The 80% band contained the outcome for **86%** of **176** evaluable bridges.
- Own-trend hits: 57% (n=7). Network-median hits: 23% (n=52). Yes/no “will it drop by 2025” agreement: 51% vs a majority-class baseline of 66%.
- **Drop-probability model used in outputs** (yearly hazard by rating): 5-year Brier **0.139** vs base-rate Brier **0.144**; AUC **0.64**. (The KM-conditional probability model was worse than the base rate and is not used for P(drop).)
- **Pricing:** leave-one-out median absolute percent error predicting each bridge’s NBI Item 94 from area × others’ median $/m²: **32.8%** (**n=190**), with 47% within ±25%. This checks consistency with the NBI’s own (likely formula-based) estimates, **not** real bids. On the three MassDOT bid tabulations, the engineer’s office estimate missed the low bid by a median 29% per item (n=553); project totals were off by 4–9%.

Rank agreement with the rules engine (workbook order: Act now > Records disagree > Needs a contractor > Plan > No action, then alphabetical by bridge ID): Spearman **0.493** (was 0.507 before the newest-report drop forecast was applied to lagging bridges; backtest figures are unchanged); top-10 overlap **2/10**; top-20 overlap **6/20**.

## Caveats

- **Risk-now weights are heuristics**, not fitted or validated.
- **Costs are planning assumptions.** Repair prices come from bid items; rehab and replacement come from whole-project NBI Item 94. Cost of waiting orders bridges inside an engine group only, and that dollar gap is a rough signal. Do not headline it as savings. Output mode is `inspect_early_warning`, not a cost forecast.
- The year-of-drop model did not beat a naive baseline on the 2015 backtest (27% vs 44% within two years). Ranges are more trustworthy than point years.
- **Simulated** findings and work orders are synthetic.
- **A-13-024:** NBI is 6/6/6; the 2025 town report rates the superstructure 4. The phrase “100% section loss at beam ends” is **not verified** in the parsed data on this branch (parsed findings: pedestals 4 → 2, code S-A; report text “loss of bearing area”). Check the PDF before quoting it.
- Drop chances from NBI history and actions from the newest report can disagree; when the report is worse, the card and drop forecast follow the report.
