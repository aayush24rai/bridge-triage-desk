# Parsed inspection reports

This folder already had `reports.csv` and `defs.csv` (simulated-report extract, columns such as `file`, `cycle`, `bdept`, `sn`, `r58`–`r62`, `comp`, `elem`, `sev`, `urg`). **Those files are not changed in this PR.**

Person B adds three new files, parsed from the inspection-report PDFs themselves (simulated + public MassDOT forms + scanned OCR), with a different and wider column set. The triage engine in `engine/triage_desk/` reads only these:

| New file | What it is |
|---|---|
| `reports_full.csv` | One row per PDF (109 reports). Key columns: `report_id`, `structure_number_008`, `br_dept_no`, `bin`, `report_date`, `deck_058`…`culvert_062`, `status_041`, `scour_113`, `is_newest_for_bridge`, `parse_method`. |
| `defs_full.csv` | One row per finding (433). Key columns: `def_id`, `report_id`, `structure_number_008`, `component`, `element`, `description`, `qty`, `severity`, `urgency`, `page`, `report_file`. |
| `conflicts_full.csv` | Newest-report vs NBI differences, used by the engine for the Records-disagree group. Produced by `engine/triage_desk/analysis/analyze.py`. |

Do not overwrite `reports.csv` / `defs.csv`. Rebuild the `*_full` files with `python3 engine/triage_desk/analysis/parse_reports.py` (needs the PDFs under `data/raw/.../docs/`).

- `narrative_flags_full.csv`: report pages whose narrative text suggests a beam lost support (written by `engine/triage_desk/analysis/narrative_scan.py`; used for the "Engineer review: possible critical" flag).

The engine also reads Inspector bot reports on every run (same trust as public MassDOT reports):

- `inspector/*.json`: Inspector bot output (schema in `bots/prompts.md`). `engine/triage_desk/inspector.py` maps these to the `*_full` columns and tags them `parse_method=grok-inspector`.
- Rows already in `reports_full.csv` / `defs_full.csv` with `parse_method=grok-inspector` (written by `bots/ingest_inspector.py`).
- `reports.csv` / `defs.csv` only if they later include a `parse_method=grok-inspector` column (they do not today).

When an Inspector row and our own parse describe the same report (same structure number and date), the Inspector row is kept. Evidence for those rows uses the source field `Inspector`.
