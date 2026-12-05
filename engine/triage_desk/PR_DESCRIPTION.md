## What this PR does

Adds a deterministic Person B triage engine (plain Python + pandas, no LLM) in a **new** folder, `engine/triage_desk/`. Existing `engine/rules.py`, `engine/reference.py` and `engine/decision_log.py` are not touched.

The engine reads the newest inspection report plus the NBI database, crews calendar, work orders and MassDOT bid prices, and for each of the 200 bridges produces a group with reason and evidence (file + page, or a database field), a cost and c.30 s.39M buying path, a schedule check, an engineer review workbook (Approve / Edit / Reject), an append-only decision log, and proposed work orders in the same columns as `SIMULATED_work_orders.csv`.

Paths are repo-relative (or overridable with `TRIAGE_RAW` / `TRIAGE_PARSED` / `TRIAGE_OUT`). After unzipping the event zip into `data/raw/`, run:

```bash
./engine/triage_desk/run_all.sh
```

See `engine/triage_desk/README.md` for the full how-to.

## Five groups (precedence per Jack B7)

Act now > Records disagree, please check > Needs a contractor > Plan > No action.

Latest run (200 bridges): **Act now 7**, **Records disagree 5**, **Needs a contractor 15**, **Plan 36**, **No action 137**.

## Test bridges vs Jack B5 (data doc, re-read 2026-12-05 11:37 ET)

| Bridge | Jack B5 | Engine |
|---|---|---|
| A-13-024 | Act now | Act now (PASS) |
| C-20-004 | Act now | Act now (PASS) |
| N-14-007 | Records disagree, please check | Records disagree (PASS) |
| B-16-586 | No action (provisional) | No action (PASS) |

## Determinism

`engine/triage_desk/test_determinism.py` runs the four test bridges twice and hashes the CSVs plus workbook cell values. Both runs: `sha256 feff78ecead9e73123e4d78a5ecafa8269ccc0976c98f320053ce59a007315f3`. `IDENTICAL=True`.

## CONTEXT.md adapter

A thin adapter (run automatically from `triage.py` on a full 200-bridge run) writes the files CONTEXT.md asks for, without replacing our native outputs:

- `engine/output/bridges.json` — CONTEXT schema; our groups mapped to `act` / `contract` / `verify` / `plan` / `none` / `noreport`
- `engine/output/review.xlsx` — one row per bridge that is not `none`/`noreport`, with an Approve / Edit / Reject dropdown
- `engine/output/work_orders_draft.csv` — same columns as the simulated work orders, `STATUS = Draft - awaiting approval`

Native outputs stay in `engine/triage_desk/out/`.

## Conflicts with `engine/CONTEXT.md` (please read before merging)

This engine follows Jack's later answers in the data doc (Section B, 11:37 ET). Several of those differ from the draft in CONTEXT.md, which was not edited in this PR.

1. **Test-table expectations (CONTEXT section 7 vs Jack B5).** CONTEXT still says A-13-024 = `verify`, N-14-007 = `act`, B-16-586 = `act`. Jack's B5, which this engine implements, is A-13-024 = Act now, N-14-007 = Records disagree, B-16-586 = No action (C-20-004 = Act now in both). After the adapter maps labels to CONTEXT keys, A-13-024 is `act` (not `verify`) and N-14-007 is `verify` (not `act`).
2. **Group keys.** CONTEXT's draft order is `act`, `contract`, `verify`, `plan`, `none`, `noreport`. We use the five named groups, with Jack's precedence (Records disagree ranks above Needs a contractor). In the adapter, `noreport` is used only when there is no report and the engine group is No action. A no-report bridge that is Poor or worse is still `plan` or `act`.
3. **Existing `data/parsed/reports.csv` and `defs.csv` are not overwritten.** Those files already exist on `main` with a different, narrower schema (`file`, `cycle`, `bdept`, `sn`, `r58`–`r62`, …). This PR adds `reports_full.csv`, `defs_full.csv` and `conflicts_full.csv` (wider columns, parsed from the PDFs including the public MassDOT forms). The engine reads only the `*_full` files. See `data/parsed/README.md`.
4. **Output paths.** CONTEXT asks for `engine/output/bridges.json`, `review.xlsx` and `work_orders_draft.csv`. The adapter writes those. The more detailed per-finding workbook and CSVs live under `engine/triage_desk/out/`.
5. **Ownership / branches.** CONTEXT assigns `engine/rules.py` to B1 and the branches `b1-rules` / `b2-outputs`. This work is on `rules-triage-engine` and lives in `engine/triage_desk/` so the existing engine files stay untouched.

## Remaining provisional assumptions

B1 and B8 are still blank. Remaining engine assumptions (P1, P3–P11, P13–P18) are listed on the workbook Summary sheet and in `engine/triage_desk/JACK_B_ANSWERS.md`. P12 (spot paint is crew work) is confirmed by Jack's B2.

## Files added (nothing on `main` is overwritten)

- `engine/triage_desk/` — `paths.py`, `rules.py`, `triage.py`, `workbook.py`, `adapter.py`, `apply_decisions.py`, `test_determinism.py`, `run_all.sh`, `README.md`, `JACK_B_ANSWERS.md`, `decision_log.csv` (header only), `out/` (native CSVs + workbook), `analysis/` (parse / analyze / alerts scripts and their outputs)
- `data/parsed/reports_full.csv`, `defs_full.csv`, `conflicts_full.csv`, `README.md`
- `engine/output/bridges.json`, `review.xlsx`, `work_orders_draft.csv` (new files; existing `engine/output/clerk_drafts/` is not touched)
