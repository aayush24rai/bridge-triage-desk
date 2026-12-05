# UI: Bridge Triage Desk page

Review page for the engineer: a filtered list of bridges, the map, and a detail panel with
**Approve / Edit / Reject**. Every decision is appended to `engine/output/decision_log.csv`
through `engine/decision_log.py`, the same writer the Excel import uses.

Wireframe: `design/wireframe.png`. Prototype looks: `design/screenshot.png`, `design/screenshot-chat.png`.
This page, running on sample data: `design/page-sample-data.png`.

## Run

```
python3 -m venv ui/venv && ui/venv/bin/pip install -r ui/requirements.txt
ui/venv/bin/python ui/server/app.py          # http://localhost:8787  (PORT=... HOST=... to change)
```

Optional `ui/config.example.json` -> `ui/config.json` (git-ignored). `mode` is `mock` by default.

## Data: real file first, sample fallback

| Source | When | Banner |
|---|---|---|
| `engine/output/bridges.json` | exists (B1's `rules.py` / B2's `outputs.py`) | none |
| `ui/sample/bridges.sample.json` | the real file is missing | yellow **SAMPLE DATA** banner |

The server re-reads the file whenever it changes, so re-running `python engine/rules.py` shows up on refresh.
Schema: `engine/CONTEXT.md` section 6, read exactly (all 200 bridges, groups `act contract verify plan none noreport`).

**What the sample is:** all 200 bridges built from the real NBI record (ratings, towns, coordinates), `data/parsed/*.csv`
and `engine/reference.py` (`assign_group`, `records_disagree`, `buying_path`, `earliest_start`). Findings come from the
simulated reports. The 6 real Ashfield ratings are applied (A-13-024 is `verify`). Cost numbers are **placeholder rates** so
every buying tier shows up, not bid prices; `est_cost` is null where no pay item matches (bearings, scour, joints), as in CONTEXT section 5.
The 4 test bridges are in it: A-13-024, C-20-004, N-14-007, B-16-586. Regenerate with `python ui/sample/make_sample.py <RAW dir>`.
The sample never goes to `engine/output/bridges.json`.

Fields the page reads that are not in section 6: it accepts an optional `suggested_action` string per bridge;
if absent the server derives one from `group` / `buying_path` (`decision_log.suggested_action`).

## Layout: panel to bot

| Panel | What it shows | Bot behind it |
|---|---|---|
| Left: **list** (group chips with counts, search). PDF intake is a stub | Bridges filtered by group; `≠` marks `records_disagree`; badge shows the latest decision | **Inspector** (PDF intake trigger comes later) |
| Center: **map** (`static/map.js`, Leaflet) | Pins colored by `group`; click a pin to select | **Risk Engineer** assigns the group |
| Right: **detail + decision** | reasons, evidence (source + page), NBI vs report ratings (differences in red), `records_disagree`, findings, est_cost (null shows "no price yet" + reason), buying_path, earliest_start, crew; Approve / Edit / Reject + note | **Clerk** drafts the paperwork; a human approves |
| Bottom-right: **Grok Bot bubble** | Chat that sends the current screen as context (selected bridge, filters, visible IDs, counts, map view, latest decision, data source) | Grok Bot via webhook (**mock only now**) |

## Decisions and the shared log

`engine/output/decision_log.csv`, append-only, columns:
`who, when, bridge, bdept, decision, original, edited, note, source`

- `who`: engineer name (the page asks once, keeps it in localStorage; click the name in the header to change it)
- `when`: ISO time with the ET offset, e.g. `2026-12-05T11:11:13-05:00`
- `bridge`: structure_number; `bdept`: report ID
- `decision`: `Approve` | `Edit` | `Reject`
- `original`: JSON of `group`, `suggested_action`, `est_cost` as shown
- `edited`: JSON of only the fields changed in Edit (group, suggested_action, est_cost, buying_path, earliest_start, crew), else empty
- `note`: engineer's note (required for Reject); `source`: `ui` or `excel`

The latest row per bridge is the current decision. Edit needs at least one changed field. Test rows are never committed:
the file is not part of this PR, and the page only creates it on the first decision. For tests set `DECISION_LOG_PATH=/tmp/x.csv`.

**B2:** call `engine/decision_log.py` from `outputs.py`: `ensure_log()` and `import_review_xlsx("engine/output/review.xlsx", who="...")`
(usage in the module docstring). Don't write a second CSV writer.

## Map: swap for `map/bridge-map.html` when B2 pushes it

`map/bridge-map.html` did not exist when this was written, so the page uses its own small Leaflet map in `static/map.js`.
**When B2 pushes `map/bridge-map.html`, swap it in.** `app.js` only touches the map through six calls
(`init`, `setBridges`, `setVisible`, `select`, `fitVisible`, `view`; listed at the top of `map.js`) and one callback `onSelect(structure_number)`.
Embed the HTML in an iframe and implement the same calls with `postMessage` (or lift its map code into `map.js`). Nothing else changes.

## Grok Bot trigger (next step, not built)

The bubble works in **mock mode** only: `POST /api/ask` -> `server/bot_hook.py` returns a canned answer built from the screen context.
`mode: "webhook"` currently answers 501. The real trigger goes in `bot_hook._ask_webhook` (server-side POST with the key from the git-ignored
`ui/config.json`; never put the key in the browser or the repo). Decisions and the page do not depend on it.

## Procurement tiers the plan section follows (Massachusetts, M.G.L. c.30 section 39M)

| Estimated cost | `buying_path` | Rules |
|---|---|---|
| Under $10k | `under_10k_sound_business_practices` | Sound business practices (periodic quotes, keep a record) |
| $10k to $50k | `10k_50k_three_written_quotes` | Written scope of work; seek at least 3 written quotes; 2-week notice on website, COMMBUYS, Central Register, office posting; award to lowest-priced responsible firm; 50% payment bond if over $25k |
| Over $50k | `over_50k_advertised_sealed_bid` | Sealed public bids; advertise 2 weeks (Central Register, local newspaper, COMMBUYS) plus a 1-week posting; MassDOT prequalification (c.81 section 8B, 700 CMR 14.00); 5% bid deposit; award to the lowest responsible and eligible bidder |
| "Act now" emergency | n/a | Emergency exception covers temporary repair only; the permanent fix still goes to bid |

Contractor shortlist for the demo: the 8 real bidders in the dataset's three 2026 bid tabs (MIG, S&R, P. Gioioso & Sons, Barletta Heavy,
J.F. White, New England Infrastructure, E.T.&L., Northern Construction). There is no public official prequalified list; a live system would
request the per-project eligible list from MassDOT.

## Files

```
ui/server/app.py        FastAPI: /api/bridges, /api/decision, /api/decisions, /api/ask, /api/config
ui/server/bot_hook.py   mock bot + the webhook stub
ui/static/              index.html, app.js, style.css, map.js
ui/sample/              bridges.sample.json (SAMPLE), make_sample.py
ui/design/              wireframe.png, screenshots
engine/decision_log.py  shared decision-log writer + Excel import
```
