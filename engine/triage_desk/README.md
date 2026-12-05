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
| `engine/triage_desk/out/bridge_groups.csv` | one row per bridge, five named groups |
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

Latest run on the 200 bridges (2026-12-05): Act now 7, Records disagree 5, Needs a contractor 15, Plan 36, No action 137.

## Test bridges vs Jack's B5 (data doc, re-read 2026-12-05 11:37 ET)

| Bridge | Expected (Jack B5) | Engine |
|---|---|---|
| A-13-024 | Act now | Act now (PASS) |
| C-20-004 | Act now | Act now (PASS) |
| N-14-007 | Records disagree, please check | Records disagree (PASS) |
| B-16-586 | No action (Jack marked this provisional) | No action (PASS) |

`test_determinism.py` runs those four bridges twice and asserts the SHA-256 of the CSVs plus workbook cell values is identical.

## Conflicts with `engine/CONTEXT.md`

Please read these before merging. This engine follows Jack's later answers in the data doc (Section B, 11:37 ET); several of those differ from the draft in CONTEXT.md.

1. **Test-table expectations (CONTEXT section 7 vs Jack B5).** CONTEXT still says A-13-024 = `verify`, N-14-007 = `act`, B-16-586 = `act` (and C-20-004 = `act`). Jack's B5, which this engine implements, is A-13-024 = Act now, N-14-007 = Records disagree, B-16-586 = No action, C-20-004 = Act now. The adapter maps our labels onto CONTEXT's keys (`act`, `contract`, `verify`, `plan`, `none`, `noreport`), so A-13-024 becomes `act` (not `verify`) and N-14-007 becomes `verify` (not `act`).
2. **Group keys and `noreport`.** CONTEXT's draft order is `act`, `contract`, `verify`, `plan`, `none`, `noreport`. We use the five named groups above, with Jack's precedence (Records disagree ranks above Needs a contractor). `noreport` is only used in the adapter, and only when there is no report and the engine group is No action. A no-report bridge that is Poor or worse still comes out as `plan` or `act` (P10 / B3).
3. **File names and existing parsed tables.** CONTEXT tells the engine to read `data/parsed/reports.csv` and `defs.csv`. Those files already exist on `main` with a different, narrower schema (`file`, `cycle`, `bdept`, `sn`, `r58`–`r62`, …) covering the simulated reports. This PR **does not overwrite them**. The engine reads `reports_full.csv`, `defs_full.csv` and `conflicts_full.csv` instead (see `data/parsed/README.md`).
4. **Output paths.** CONTEXT asks B1/B2 for `engine/output/bridges.json`, `review.xlsx` and `work_orders_draft.csv`. A thin adapter writes those from our native outputs, which still live under `engine/triage_desk/out/` (including a more detailed workbook and per-finding actions). Proposed work-order STATUS in the native file is `Open` / `Deferred - winter` / `Scheduled`; the adapter file uses `Draft - awaiting approval` as CONTEXT specifies.
5. **Ownership / branches.** CONTEXT assigns `engine/rules.py` to B1 and the branches `b1-rules` / `b2-outputs`. This work is on `rules-triage-engine` and lives in `engine/triage_desk/` so the existing engine files stay untouched.

## Still provisional (Jack left blanks, or an implementation detail)

B1 and B8 are still blank. Remaining engine assumptions (P1, P3–P11, P13–P18) are listed on the workbook Summary sheet and in `JACK_B_ANSWERS.md`. P12 (spot paint is crew work) is confirmed by Jack's B2 and was removed from the provisional list.
