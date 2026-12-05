## Follow-up: treat Inspector bot reports as real inspection reports

PR #4 is still open (not merged) with the earlier engine follow-up. This change sits on top of that work.

The Inspector bot writes JSON under `data/parsed/inspector/` and `bots/ingest_inspector.py` upserts those rows into `data/parsed/reports_full.csv` and `defs_full.csv` with `parse_method=grok-inspector`. The engine previously ignored a newer Inspector report when our `*_full` snapshot or `conflicts_full.csv` was stale (A-13-014's 2025 report: superstructure 4 vs database 5).

`engine/triage_desk/inspector.py` now loads those rows on every run from the repo path (`data/parsed/inspector/*.json`, existing grok-inspector rows in the `*_full` tables, and `reports.csv`/`defs.csv` if they later gain a `parse_method` column), maps them to our schema, and treats them with the same trust as public MassDOT reports: newest-report-first, conflict checks, the Fair-to-Poor sub-label, flags, and evidence. The evidence `source` field for these rows is `Inspector`. When both an Inspector row and our own parse describe the same report (same structure number and date), the Inspector row is kept.

A-13-014 moves from Plan to **Records disagree: database pending update** (default switch). It is the only bridge whose group changed. Flags match the same logic as A-13-024: 30-day posting-sign check, re-rating (superstructure 5→4 and substructure 7→6), and "Recommend 12-month interval: District Bridge Engineer to decide." Evidence `source` is `Inspector`.

Group counts, 200 bridges: Act now 5, Records disagree 8, Needs a contractor 15, Plan 35, No action 137 (immediately before this change: 5 / 7 / 15 / 36 / 137).

Inspector rows used: 1 report and 17 findings from `data/parsed/inspector/upper-clesson-brook-2025.json` (also present as a `grok-inspector` row in `reports_full.csv` after ingest on main). `reports_full.csv` is 110 rows (was 109); `defs_full.csv` is 450 (was 433).

The four test bridges are unchanged and still PASS. Determinism sha256 `1a5b5e34b6465f9b1dd189fde4f638c9de5b0e4a0f83bb6fe4c4b18f0a6c5d32`, IDENTICAL=True.


## Follow-up to PR #3 (Jack's latest rules, one decision log, plain-language reasons)

PR #3 is merged. This follow-up changes `engine/triage_desk/` and the adapter outputs only.

### 1. A-13-024 sub-label (one config switch)
`FAIR_TO_POOR_WITH_NEWER_REPORT` in `engine/triage_desk/rules.py`:
`"records_disagree_db_pending"` (default, Jack's latest answer: database is outdated, not wrong) or `"act_now"` (Jack's earlier B5 answer, still what the data doc shows).
**Jack's two answers conflict and he has not confirmed which wins.** Switching moves exactly two bridges: A-13-024 and B-16-117. The adapter maps the sub-label to `verify`; `bridges.json` carries `sub_label` and `group_label` = "Records disagree: database pending update".

Group counts, 200 bridges: Act now 5, Records disagree 7, Needs a contractor 15, Plan 36, No action 137 (before: 7 / 5 / 15 / 36 / 137).

### 2. Jack's new rules
- Possible critical: flag only; the deficiency code is never changed. New `analysis/narrative_scan.py` and `data/parsed/narrative_flags_full.csv` (one hit: A-13-024, "loss of bearing area").
- 12-month interval: required only when deck, superstructure, substructure, culvert or scour (Item 113) is 3 or lower; otherwise "Recommend 12-month interval: District Bridge Engineer to decide" for Poor, posted bridges with Severe findings.
- Posted bridges: 30-day sign check, plus a re-rating flag when the condition dropped after the last load rating (database ratings stand in for the load rating, which the data does not date).
All appear in `bridges.json` (`flags` and `reasons`) and the workbooks; A-13-024 has all four.

### 3. One decision log
`apply_decisions.py` writes through `engine/decision_log.py` to `engine/output/decision_log.csv`. `engine/triage_desk/decision_log.csv` is deleted.

### 4. Plain-language reasons
No internal references in any reason string; evidence stays in separate fields.

### Test bridges
A-13-024 Records disagree (sub-label), C-20-004 Act now, N-14-007 Records disagree, B-16-586 No action: all PASS. Determinism: two runs, sha256 `1a5b5e34b6465f9b1dd189fde4f638c9de5b0e4a0f83bb6fe4c4b18f0a6c5d32`, IDENTICAL=True.

### Files
Changed: `paths.py`, `rules.py`, `triage.py`, `adapter.py`, `apply_decisions.py`, `workbook.py` (unchanged logic, one extra column), `test_determinism.py`, `analysis/narrative_scan.py` (new), `README.md`, `JACK_B_ANSWERS.md`, `determinism_test.txt`, `out/*`, `data/parsed/README.md`, `data/parsed/narrative_flags_full.csv` (new), `engine/output/bridges.json`, `review.xlsx`, `work_orders_draft.csv`. Deleted: `engine/triage_desk/decision_log.csv`.
