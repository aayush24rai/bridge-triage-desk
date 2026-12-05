# Task: Focus mode as the default view of the bridge triage page

**Date:** 2026-12-05
**Status:** approved
**Risk:** low. Front-end only, in new files plus three lines in index.html, and easy to revert. Decisions go through the existing `/api/decision` endpoint, which this task does not change.

## Goal
When the page loads, the engineer sees one bridge at a time instead of the three-column desk. The queue is the "act" bridges. They approve, change or skip each one and move to the next. "Show details" adds condition bars, cost, hiring path, earliest start and evidence links. "Browse all bridges" hides focus mode and shows the existing page unchanged. The choice is remembered for the browser session.

Done means:
- A fresh tab opens on focus mode.
- Approve writes a row through the existing decision API.
- Browse shows the original page, and it still shows the original page after a reload in the same tab.

## Context
- `ui/server/app.py`: the server. `GET /api/bridges` returns `{source, path, count, bridges[], latest_decisions{sn: row}}`, sorted by group then bdept. `POST /api/decision` takes `{who, bridge: structure_number, decision: Approve|Edit|Reject|Withdrawn, edited, note, email_draft}`. Edit is rejected with 400 unless at least one field really changed. `/files/source/<pdf>#page=N` serves evidence. Do not modify it.
- `ui/static/app.js`: the existing page. Focus mode reuses its request shapes:
  - `decide()` (line 1037) sends the decision body. `email_draft` is null unless the email form is open.
  - `openEdit()`/`collectEdits()` (lines 1013–1036) handle the edit fields: group, suggested action and est. cost, sending only changed fields.
  - `isSafetyAlert` (line 39) is exported on `window`.
  - `nbiStatus` (line 32) detects closed bridges (K) from `nbi_status` or reason text. The live engine file has no `nbi_status`.
  - `engineer()` (line 221) is a global and returns the "who" name.
  - `window.reloadBridges` (line 1382) refreshes the page's state after a decision.
  - The `PATHS`/`pathShort` labels (lines 5, 492) give hiring-path text.
  - `sourceLinkBase` (line 510) builds evidence links.

  Do not modify it.
- `ui/static/map.js`: holds `GROUP_META`. Do not modify it.
- `ui/static/style.css`: the existing styles. Do not modify it. Everything in focus.css is scoped under `#focus`.
- `ui/static/index.html`: gets exactly one `<link rel="stylesheet" href="/static/focus.css">`, one `<div id="focus" hidden></div>` and one `<script src="/static/focus.js"></script>`, placed after today.js. Public Sans 400/600 is already loaded there, so focus mode uses that one typeface at those two weights.
- `engine/decision_log.py:87`: `DECISION_LOG_PATH` redirects the log, which keeps verification off the real log.
- `engine/output/bridges.json`: the live data, with 8 "act" bridges. It has no `facility`/`feature` fields. `ui/sample/bridges.sample.json` does have them. Read-only.
- `ui/server/test_links_and_log.py`: the existing pytest suite, which includes a static asset route check.
- Server cache-busting (`app.py:510`) does not cover focus.js/css. `/static` is already sent with `Cache-Control: no-cache`, so this is acceptable without a server change.

### Design decisions
- **Container:** `#focus` is a fixed, full-viewport layer with its own scroll, above the page and the chat bubble. The existing page keeps rendering underneath, so the Leaflet map never initialises while hidden. Browse just sets `hidden` on `#focus`.
- **Queue order:** "act" bridges in three tiers, keeping the server order within each tier:
  1. safety alert (`window.isSafetyAlert`) and not closed
  2. the rest
  3. closed (K, using the same regex as `nbiStatus`)
- **N of M:** M is all "act" bridges. On load the queue opens at the first bridge with no current decision (a missing or Withdrawn latest row). A thin bar shows N/M.
- **Card:**
  - Status in words, coloured only for status:
    - "Safety call today" in red
    - "Closed to traffic"
    - "Engineer review today"
    - When already decided: "Approved by X", "Changed by X" or "Dismissed by X".
  - "ID · Town" large.
  - Facility and crossing small. This line is shown only when the fields exist, see Q1.
  - `reasons[0]`.
  - "Recommended", followed by `suggested_action`.
  - Buttons: Approve (primary, dark ink), Change, Skip.
- **Approve:** `POST /api/decision` with `{who: engineer(), bridge, decision: "Approve", edited: null, note: "", email_draft: null}`. On success, call `window.reloadBridges()` without waiting and go to the next bridge. On error, show the message and stay on the card.
- **Change:** see Q2.
- **Skip:** writes nothing and goes to the next bridge.
- **End of queue:** "All done for today", with "Start over" and "Browse all bridges".
- **Show details:** a `<details>` element containing:
  - Bars for deck, superstructure and substructure on the 0–9 scale. The report value is the bar fill and the database value is a thin marker. When a bridge has no report, the bar is empty and "no report" is shown.
  - Est. cost (or "No price yet").
  - How we hire (the PATHS label, or the raw text).
  - Earliest start (or "Not scheduled").
  - Evidence links in the same format as `sourceLinkBase`.
- **Remember the choice:** `sessionStorage['triage.view'] = 'browse' | 'focus'`. Focus is the default.
- **Style:**
  - Light background, a card with max-width around 560px, and generous spacing.
  - Sentence case.
  - No gradients, shadows-as-glow, emoji or badge rows.
  - Neutral grey bars.
  - At 390px wide, buttons go full width and there is no horizontal scroll.

## Out of scope
- Any change to app.js, style.css, map.js, timeline.js, today.js, upload.js, ui/server/*.py (except a new test file if Q3 is approved), engine/ or bridges.json.
- New dependencies. No JS test framework.
- Reject/dismiss from focus mode, the email draft and RFP replies. These stay on the full page.
- Groups other than "act".

## Verification
Run the server on a spare port with the log redirected: `DECISION_LOG_PATH=/tmp/focus_test.csv PORT=8799 ui/venv/bin/python ui/server/app.py`. Save screenshots to the scratchpad and show them before committing.

- [ ] Baseline: before any edits, a desktop screenshot of the current page at `http://localhost:8799/` (`baseline-desktop.png`).
- [ ] `git diff --stat main` lists only `ui/static/index.html` (exactly 3 added lines), `ui/static/focus.js`, `ui/static/focus.css`, this spec, and the test file if Q3 is approved. `git diff main -- ui/static/app.js ui/static/style.css ui/static/map.js ui/server/app.py engine/` is empty.
- [ ] `cd ui/server && ../venv/bin/pytest -q` passes, including the new focus test if Q3 is approved.
- [ ] Focus mode, desktop at 1280×800:
  - It shows on a fresh load. The screenshot (`focus-desktop.png`) shows "Review today", "1 of 8", the progress bar, the status line, "ID · Town", the reason, "Recommended" and the three buttons.
  - The browser console has no errors.
- [ ] Focus mode, phone at 390×844: screenshot `focus-phone.png`, and `document.documentElement.scrollWidth <= innerWidth`.
- [ ] Queue order: the order read from the DOM or `/api/bridges` has every non-closed safety-alert bridge before the others, and closed bridges last.
- [ ] "Show details" expands and shows three bars, each with a marker, plus cost, how we hire, earliest start and at least one evidence link that opens `/files/source/...pdf` (`focus-details.png`). An evidence link returns 200.
- [ ] Approve on the first test bridge:
  - `/tmp/focus_test.csv` gains a row with `decision=Approve`, the matching bridge and `who`.
  - The card advances to "2 of 8" (`focus-after-approve.png`).
- [ ] Skip advances to the next bridge, and the log row count is unchanged.
- [ ] Change: following the Q2 flow with one changed field adds an `Edit` row to `/tmp/focus_test.csv` and advances. Saving with no change shows an inline message and writes nothing.
- [ ] Edge case: a forced API error (for example, POSTing for an unknown bridge through the same code path, or with the server stopped) shows an inline error and does not advance.
- [ ] Edge case: after deciding or skipping past the last bridge, "All done for today" shows.
- [ ] Edge case: reloading after an Approve opens on the first undecided bridge, with N reflecting its position.
- [ ] Must not change: "Browse all bridges" hides focus mode, and the page matches the baseline (`browse-desktop.png` compared with `baseline-desktop.png`). The list, map and Review panel all work: clicking a bridge row opens its detail.
- [ ] Must not change: browse persists. After a reload in the same tab it is still the browse view. A new browser context opens on focus mode.
- [ ] Must not change: the `engine/output/decision_log.csv` checksum is identical before and after verification (`shasum`).

## Open questions
None. Resolved 2026-12-05:
1. Facility and crossing are shown only when present.
2. Change is an inline form with group, suggested action and est. cost plus an optional note.
3. A "Focus mode" header link and `ui/server/test_focus_assets.py` are added.
