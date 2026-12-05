# Triage engine (Person B)

Deterministic Python + pandas engine for the MassDOT Bridge Triage Desk. No LLM calls.
It reads the newest inspection report (PDF-parsed tables in `data/parsed/*_full.csv`) plus the NBI database, crews calendar, work orders and MassDOT bid prices, and for each of the 200 bridges writes:

- a group, a reason, and evidence (file + page, or a database field)
- cost (lowest matching bid; never invented) and the c.30 s.39M buying path
- a schedule check (winter ban, crew and contractor bookings; today is 2026-12-05)
- an engineer review workbook (Approve / Edit / Reject)
- an append-only decision log
- proposed work orders in the same columns as `SIMULATED_work_orders.csv`

This folder is new. It does **not** replace `engine/rules.py`, `engine/reference.py` or `engine/decision_log.py`.

## How to run

From the repository root, after unzipping the event data into `data/raw/` (so that `data/raw/Grokathon-main/data/bridges/DERIVED_bridges.csv` exists):

```bash
python3 -m pip install pandas openpyxl   # if needed
./engine/triage_desk/run_all.sh
```

Or, one piece at a time:

```bash
python3 engine/triage_desk/triage.py
python3 engine/triage_desk/test_determinism.py
python3 engine/triage_desk/apply_decisions.py engine/triage_desk/out/triage_workbook.xlsx --who "Your Name"
```

If the event zip lives somewhere else, point at it:

```bash
export TRIAGE_RAW=/path/to/data/bridges    # folder that contains DERIVED_bridges.csv
export TRIAGE_PARSED=$PWD/data/parsed      # optional; this is the default
export TRIAGE_OUT=$PWD/engine/triage_desk/out
python3 engine/triage_desk/triage.py
```

`run_all.sh` writes:

| Path | Contents |
|---|---|
| `engine/triage_desk/out/bridge_groups.csv` | one row per bridge, five named groups, cost-of-waiting columns, ordered within each group |
| `engine/triage_desk/out/actions.csv` | one row per finding (plus a bridge-level row when there is no finding) |
| `engine/triage_desk/out/proposed_work_orders.csv` | MassDOT-owned crew jobs, same columns as the simulated work orders |
| `engine/triage_desk/out/triage_workbook.xlsx` | Summary, Actions (dropdown), Bridges |
| `engine/output/bridges.json` | CONTEXT.md schema, group keys `act` / `contract` / `verify` / `plan` / `none` / `noreport` |
| `engine/output/review.xlsx` | CONTEXT.md review sheet (bridges that are not `none` / `noreport`) |
| `engine/output/work_orders_draft.csv` | same rows as proposed WOs, `STATUS = Draft - awaiting approval` |

Re-parsing the PDFs is optional (the `*_full.csv` files are committed). If you have the PDFs:

```bash
python3 engine/triage_desk/analysis/parse_reports.py
python3 engine/triage_desk/analysis/analyze.py
python3 engine/triage_desk/analysis/alerts.py
```

## Five groups (precedence, Jack B7)

Act now > Records disagree, please check > Needs a contractor > Plan > No action.

Group assignment is unchanged by the within-group sort below. A bridge stays in the group the rules give it.

## Within-group order (cost of waiting)

Inside a group, the review workbook (`triage_workbook.xlsx` Bridges sheet and Actions sheet, and `engine/output/review.xlsx`) and the triage outputs (`bridge_groups.csv`, `actions.csv`, `bridges.json`) list bridges by the cost of waiting, not by bridge ID.

Cost of waiting = midpoint of `cost_if_wait_lo` / `cost_if_wait_hi` minus midpoint of `cost_now_lo` / `cost_now_hi`. Those ranges and `priority_score` are read from the prediction-model output. The engine does not recompute the model. The dependency is optional: with no cost file, or no usable cost for any bridge in the run, the order stays alphabetical by bridge ID.

First file that exists and has the four cost columns wins:

1. `TRIAGE_RANK_CSV` or `TRIAGE_COST_CSV`, if set
2. `$PRED_OUT/rank_comparison.csv`, then `$PRED_OUT/priority_inputs.csv`
3. `engine/prediction_models/out/rank_comparison.csv`, then `priority_inputs.csv`

Within the group:

1. Cost of waiting, descending
2. Cost if wait (the same midpoint), descending
3. `priority_score`, descending
4. Bridge ID, ascending, when the keys above tie

Bridges with either midpoint missing go last in the group, ordered by `priority_score` descending, then bridge ID. `cost_now`, `cost_if_wait`, and `cost_of_waiting` are written on the bridge row (blank when missing). They are planning assumptions from the prediction model, separate from the bid-based `est_cost` on each finding. Finding rows for one bridge stay together, ordered by action id.

`python3 engine/triage_desk/test_cost_order.py` checks the order, the tie-breaks, the missing-cost rule, and the alphabetical fallback. It also checks that reordering the committed `bridge_groups.csv` does not change any bridge's group.

Latest run on the 200 bridges (2026-12-05): Act now 8, Records disagree 5, Needs a contractor 15, Plan 35, No action 137. Default `FAIR_TO_POOR_WITH_NEWER_REPORT = "act_now"` (Jack's written B5). A-13-014, A-13-024 and B-16-117 sit in Act now; flipping the switch to `records_disagree_db_pending` moves those three back to Records disagree (counts 5 / 8 / 15 / 35 / 137).

## A-13-024: one config switch, two answers from Jack

The default follows Jack's written B5 in the data doc: A-13-024 (Fair in the database, Poor in the 2025 report) is **Act now**. Anne asked the team to follow that written answer. A later relayed answer put the same case in the sub-label **"Records disagree: database pending update"**; that is still one named switch in `rules.py`:

```python
FAIR_TO_POOR_WITH_NEWER_REPORT = "act_now"                       # default (Jack's written B5)
# or "records_disagree_db_pending"                               # later relayed answer
```

Switching it moves three bridges: A-13-024, A-13-014 (Inspector 2025 report) and B-16-117 (all Fair in the database, Poor in the newest report). On Act now the reason still says the newest report is Poor and the database still says Fair and should be updated, and the records-disagree flag, 30-day sign check, re-rating, possible-critical and 12-month recommendation stay on. The adapter maps the pending-update sub-label to `verify` when that switch value is used.

## Test bridges

| Bridge | Expected | Engine |
|---|---|---|
| A-13-024 | Act now (or Records disagree: database pending update with the `records_disagree_db_pending` switch) | Act now (PASS) |
| C-20-004 | Act now | Act now (PASS) |
| N-14-007 | Records disagree, please check | Records disagree (PASS) |
| B-16-586 | No action (Jack marked this provisional) | No action (PASS) |

## Flags (Jack's later rules)

- **Possible critical.** The inspector's deficiency code is never changed. If narrative text suggests a beam lost support ("loss of bearing", "lost support", "undermined bearing", "section loss at bearing", "beam end not supported"), the bridge gets "Engineer review: possible critical". `analysis/narrative_scan.py` scans the newest report PDFs and writes `data/parsed/narrative_flags_full.csv` (photo captions are included only where they are text in the PDF). Today one bridge hits: A-13-024.
- **12-month interval.** Required only when the deck, superstructure, substructure, culvert or scour (Item 113) rating is 3 or lower. Otherwise Poor, posted bridges with Severe findings get "Recommend 12-month interval: District Bridge Engineer to decide."
- **Posted bridges** get a 30-day sign check, plus a re-rating flag when the condition dropped after the last load rating (the data has no load-rating date, so the database ratings stand in for it).

## Inspector bot reports

The engine treats `parse_method=grok-inspector` rows as real inspection reports, with the same trust as public MassDOT reports (newest-report-first, conflict checks, Fair-to-Poor sub-label, flags, evidence). It loads them on every run from the repo path, so a new Inspector file is picked up without a separate ingest step:

- `data/parsed/inspector/*.json`
- existing `grok-inspector` rows in `data/parsed/reports_full.csv` and `defs_full.csv`
- `data/parsed/reports.csv` / `defs.csv` only if those files later carry a `parse_method` column

`bots/ingest_inspector.py` (on main) can also upsert into the `*_full` files; the engine does not depend on that step. When both an Inspector row and our own parse cover the same report (same structure number and date), the Inspector row is kept. Evidence uses the source field `Inspector`.

A-13-014's 2025 Inspector report (superstructure 4 vs database 5; overall Poor vs Fair) is the first of these: with the default config switch it is **Act now**, the same Fair-to-Poor treatment as A-13-024 (reason: newest report is Poor, the database still says Fair and should be updated; records-disagree flag stays on).

## Bid-price unit conversion (placeholder: engineer (Jack) to confirm)

Same-unit matches (guardrail LF=FT, anchor bolt EA) stay "priced from bid". These conversions, in `rules.py` next to `FAIR_TO_POOR_WITH_NEWER_REPORT`, produce labeled estimates:

- Concrete findings in SF vs rapid-hardening concrete (CY, $5,000/CY): `CY = SF × depth_in / 12 / 27`. Mid depth `CONCRETE_PATCH_DEPTH_IN = 3`, range 2–4 in.
- Steel findings in EA vs structural steel repairs (LB, $50/LB): `STEEL_LB_PER_LOCATION = 100` (range 50–150). LF steel: `STEEL_LB_PER_FT = 20` (range 10–30).

The procurement path ($10k / $50k) uses the high end of the range. Findings with no quantity stay unpriced. `bridges.json` and the review workbook carry `est_cost_low` / `est_cost_high` (or "Estimated cost (low)/(high)") in addition to the existing estimated cost. Work-order CSV columns are unchanged.

## One decision log

`apply_decisions.py` now goes through `engine/decision_log.py` and writes to `engine/output/decision_log.csv` (the file the UI uses); `engine/triage_desk/decision_log.csv` is removed. It accepts `review.xlsx` (one decision per bridge) or the detailed workbook (one decision per action, with the action id kept in the `original` JSON). `triage.py` reads the same log.

## Plain-language reasons

Every reason in `bridges.json`, `review.xlsx` and the native outputs is a plain sentence. Evidence (report file + page, database field) is in separate fields. Assumption IDs appear only on the workbook Summary sheet and in `JACK_B_ANSWERS.md`.

`test_determinism.py` runs those four bridges twice and asserts the SHA-256 of the CSVs plus workbook cell values is identical.

## Conflicts with `engine/CONTEXT.md`

Please read these before merging. This engine follows Jack's later answers in the data doc (Section B, 11:37 ET); several of those differ from the draft in CONTEXT.md.

1. **Test-table expectations (CONTEXT section 7 vs Jack B5).** CONTEXT still says A-13-024 = `verify`, N-14-007 = `act`, B-16-586 = `act` (and C-20-004 = `act`). Jack's written B5 (the default here) is A-13-024 = Act now, N-14-007 = Records disagree, B-16-586 = No action, C-20-004 = Act now. The adapter maps our labels onto CONTEXT's keys (`act`, `contract`, `verify`, `plan`, `none`, `noreport`), so A-13-024 becomes `act` by default (it is `verify` with the `records_disagree_db_pending` switch) and N-14-007 becomes `verify` (not `act`).
2. **Group keys and `noreport`.** CONTEXT's draft order is `act`, `contract`, `verify`, `plan`, `none`, `noreport`. We use the five named groups above, with Jack's precedence (Records disagree ranks above Needs a contractor). `noreport` is only used in the adapter, and only when there is no report and the engine group is No action. A no-report bridge that is Poor or worse still comes out as `plan` or `act` (P10 / B3).
3. **File names and existing parsed tables.** CONTEXT tells the engine to read `data/parsed/reports.csv` and `defs.csv`. Those files already exist on `main` with a different, narrower schema (`file`, `cycle`, `bdept`, `sn`, `r58`–`r62`, …) covering the simulated reports. This PR **does not overwrite them**. The engine reads `reports_full.csv`, `defs_full.csv` and `conflicts_full.csv` instead (see `data/parsed/README.md`).
4. **Output paths.** CONTEXT asks B1/B2 for `engine/output/bridges.json`, `review.xlsx` and `work_orders_draft.csv`. A thin adapter writes those from our native outputs, which still live under `engine/triage_desk/out/` (including a more detailed workbook and per-finding actions). Proposed work-order STATUS in the native file is `Open` / `Deferred - winter` / `Scheduled`; the adapter file uses `Draft - awaiting approval` as CONTEXT specifies.
5. **Ownership / branches.** CONTEXT assigns `engine/rules.py` to B1 and the branches `b1-rules` / `b2-outputs`. This work is on `rules-triage-engine` and lives in `engine/triage_desk/` so the existing engine files stay untouched.

## Still provisional (Jack left blanks, or an implementation detail)

B1 and B8 are still blank. Remaining engine assumptions (P1, P3–P11, P13–P21) are listed on the workbook Summary sheet and in `JACK_B_ANSWERS.md`. P12 (spot paint is crew work) is confirmed by Jack's B2 and was removed from the provisional list.
