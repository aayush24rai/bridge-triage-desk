# UI: Bridge Triage Desk page

Review page for the engineer: a filtered list of bridges, the map, and a detail panel with
**Approve / Edit / Reject**. Every decision is appended to `engine/output/decision_log.csv`
through `engine/decision_log.py`, the same writer the Excel import uses.

Design rationale (why the layout, the grouping rules, and where each field comes from): [DESIGN_NOTES.md](DESIGN_NOTES.md).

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

Fields the page reads that are not in section 6: optional `suggested_action` (else the server derives one), and optional `facility`, `feature`, `district`, and finding `qty` / `unit` (used in the contractor email draft; omitted if absent).

## Layout: panel to bot

| Panel | What it shows | Bot behind it |
|---|---|---|
| Left: **list** (group chips with counts, search). Drop a PDF (or **Add inspection report**) to send it to the Inspector | Bridges filtered by group; `≠` marks `records_disagree`; badge shows the latest decision | **Inspector** reads the uploaded PDF and posts extraction to the bot inbox |
| Center: **map** (`static/map.js`, Leaflet) | Pins colored by `group`; click a pin to select | **Risk Engineer** assigns the group |
| Right: **detail + decision** | reasons, evidence (source + page), NBI vs report ratings (differences in red), `records_disagree`, findings, est_cost (null shows "no price yet" + reason), buying_path, earliest_start, crew, contractor email draft (when contractor work is needed); Approve / Edit / Reject + note | **Clerk** drafts the paperwork; a human approves |
| Bottom-right: **Grok Bot bubble** | Chat that sends the current screen as context (selected bridge, filters, visible IDs, counts, map view, latest decision, data source) | Grok Bot via webhook (**mock only now**) |

## Add an inspection report

Drop a PDF onto the list panel, or use **Add inspection report** in the header (Menu on a phone). The page sends the raw PDF to `POST /api/intake` (`Content-Type: application/pdf`, header `X-Filename: <file name>`). The server saves it under `data/incoming/` and triggers the Inspector routine (see `ui/server/intake.py`).

The page shows the response `note`, then polls `GET /api/inbox/status` every 5 seconds until a new Inspector entry (`kind: inspector`) is `done` or `failed`, and refreshes the list. If the Inspector trigger is not configured, the file is still saved and the `note` tells you to send the Inspector the link. Nothing is sent outward from this page.

## Decisions and the shared log

`engine/output/decision_log.csv`, append-only, columns:
`who, when, bridge, bdept, decision, original, edited, note, source, email_draft`

- `who`: engineer name (the page asks once, keeps it in localStorage; click the name in the header to change it)
- `when`: ISO time with the ET offset, e.g. `2026-12-05T11:11:13-05:00`
- `bridge`: structure_number; `bdept`: report ID
- `decision`: `Approve` | `Edit` | `Reject`
- `original`: JSON of `group`, `suggested_action`, `est_cost` as shown
- `edited`: JSON of only the fields changed in Edit (group, suggested_action, est_cost, buying_path, earliest_start, crew), else empty
- `note`: engineer's note (required for Reject); `source`: `ui` or `excel`
- `email_draft`: JSON of `to`, `subject`, `body` as shown when the engineer Approved or Edited (empty on Reject and on Excel imports). Older logs without this column are upgraded in place by `ensure_log()`.

The latest row per bridge is the current decision. Edit needs at least one changed field. Test rows are never committed:
the file is not part of this PR, and the page only creates it on the first decision. For tests set `DECISION_LOG_PATH=/tmp/x.csv`.

**B2:** call `engine/decision_log.py` from `outputs.py`: `ensure_log()` and `import_review_xlsx("engine/output/review.xlsx", who="...")`
(usage in the module docstring). Don't write a second CSV writer.



## Panel order (one screen, no wizard)

1. **Summary card:** bridge ID/town, group badge (with the CONTEXT rule number), one-line why, est cost, buying path, earliest start, `records disagree` chip, Copy link, Open in Excel sheet.
2. **Contractor email draft** (only when contractor work is needed).
3. **Contractor replies** (same condition).
4. **Decision** and history.
5. Collapsed `<details>` with counts: Reasons and rules, Evidence, NBI vs report ratings, Findings, Plan details. Bridges with no contractor work go straight from the summary to the decision and the collapsed details.

**Decision buttons.** Prompt: "Do you agree with this recommendation?" Buttons: **Approve and prepare email** (or **Approve plan** when there is no email draft) = `Approve`; **Change something first** opens the editable fields = `Edit`; **Not right, dismiss** starts a confirm step that needs a short reason = `Reject`. **Cancel** (grey outline) appears in the edit and dismiss steps and backs out without writing to the log, restoring the original values. After a click the panel shows a plain line, e.g. "Approved by Priya at 11:40 AM ET, email ready to send", plus **Undo this decision**. Undo appends a `Withdrawn` row (the log stays append-only; the note cites the original row's `when`) and returns the bridge to undecided. The current decision is the latest non-Withdrawn row.

**Map.** Selecting a bridge (list, pin, search or link) flies the map to zoom 15 (0.8 s), opens the pin popup and enlarges the pin. Clear selection (x or Esc) or changing the group filter zooms back out to fit the visible pins. This is part of the `map.js` interface (`select(sn)`, `select(null)`, `fitVisible()`), so keep it when swapping in `map/bridge-map.html`.

## Links

- Deep link: `#bridge=<structure_number>` (the page opens to it and keeps the hash in sync; `?select=<bdept>` still works).
- **Open in Excel sheet:** `/files/review.xlsx` serves `engine/output/review.xlsx` when B2 has built it. If that file is missing, the server generates a fallback workbook from the current bridges data with the same columns (including a Decision dropdown). The fallback is marked SAMPLE when it comes from sample data and is never written over B2's path. The label includes the Bridge ID and the row when found. The header also links to this file, the decision log, CONTEXT.md, DESIGN_NOTES.md, and SOURCES.md.
- **Evidence citations:** source PDF names link to `/files/source/<filename>` (bundled simulated PDFs, or a parsed extract plus a known public URL). Rule tags link to CONTEXT.md. A source with no file and no recorded public URL is shown as plain text, except that a cited filename still opens a 200 extract page so the in-app link is not dead.
- Each reason shows the CONTEXT.md rule that fired (e.g. "Rule 3: verify"; cost and schedule notes point to section 5).

## Contractor replies (placeholder list)

If `engine/output/replies/<bdept>.json` exists the panel lists it, otherwise "No replies yet". Format: a list (or `{"replies": [...]}`) of

```json
{"firm": "MIG Corporation", "received": "2026-12-07", "amount": 31200, "note": "free text", "responsible": true}
```

`firm`, `received`, `amount` (number, dollars) and `note` are shown; `responsible: false` (optional) drops a quote from the highlight. The lowest remaining `amount` gets a "lowest quote" highlight. The engineer still confirms the firm is responsible and eligible before award.


## Bot inbox: contractor replies

The email / Clerk bot can push a quote as soon as the email arrives:

```
POST /api/inbox/replies/<bdept>
Header: X-Bot-Key: <bot_inbox_key from ui/config.json or BOT_INBOX_KEY>
Content-Type: application/json

{"firm": "MIG Corporation", "amount": 18400, "note": "optional"}
```

A list of those objects is also accepted. The server appends to `engine/output/replies/<bdept>.json` (the same file the Review panel reads). Auth is the same `X-Bot-Key` as `POST /api/inbox/inspector` and `POST /api/inbox/clerk/{structure}`. See `ui/server/bot_inbox.py`. Nothing is sent outward; an engineer still reviews the quote on the page.

The Review panel reloads replies every 60 seconds while a bridge is open, shows a “last checked” time, and highlights new rows.


## Contractor profiles (partial: first round)

Each shortlist firm has a **Profile** expander (`ui/data/contractor_profiles.json`, built by `ui/data/build_profiles.py`): website (checked with curl), MassDOT history from the 3 real bid tabs (contract, rank, amount, low bidder / recommended award, source URL), bridge experience quoted from the firm's own site with the URL, a link to MassDOT prequalification info, and a tag. **Established** = bid on 2+ of the 3 bid tabs; otherwise **Limited history in our data**. Anything no public source states is `not found`. Not done yet: repair-type experience (bearings, diaphragms, scour) and a fuller history beyond these 3 bid tabs.

## Contractor email draft

Shown in the detail panel, between Plan and Decision history, for any bridge with `contract_needed`
or any finding marked `contract: true`. A-13-024 (verify, no contractor findings) has no draft.
The text is a **deterministic template** in `ui/server/email_draft.py` (no LLM). That is the Clerk
bot's output; to replace it later, drop a JSON file `{to, subject, body}` at
`engine/output/clerk_drafts/<structure_number>.json` (or `<bdept>.json`).

Editable fields: **To** (shortlist checkboxes + address field), **Subject**, **Body**.

Wording follows the buying path (M.G.L. c.30 §39M / c.149 §44J):

| Path | What the draft is |
|---|---|
| Under $10k | A simple quote request to one contractor |
| $10k to $50k | An RFQ for a written quote against the written scope. Three firms are pre-selected. The same request is posted on COMMBUYS, the Central Register and the website for 2 weeks. 50% payment bond if over $25k |
| Over $50k | Not a direct solicitation. An Invitation for Bids notice (Central Register, local newspaper, COMMBUYS, 2 weeks) plus a courtesy email to the shortlist pointing at the notice. 5% bid deposit, 100% performance and payment bonds, award to the lowest responsible and eligible bidder |
| `est_cost` null | Asks for a site visit and a quote; says the cost tier is unknown |

Every draft includes the bridge ID, BIN, town, facility/feature when present, lat/lon, contractor-only
findings (part, description, severity, urgency, quantity and unit when present), the requested scope,
the earliest start, a reply deadline 2 weeks out, a prevailing-wage line, a note that ratings are real
and findings are simulated, and the sign-off "MassDOT District N Bridge Maintenance".

The shortlist is `ui/data/contractors.csv` (the 8 real bidders on the event bid tabs; sources in
`ui/data/SOURCES.md`). **No email addresses are in the file.** To stays blank with the placeholder
`contractor email (from MassDOT prequal list)`. Do not invent addresses.

Buttons: **Copy email** and **Open in mail app** (`mailto:`; subject and body only when To has no
real address). There is **no server-side send**. The draft goes out only after a human approves,
by copying it or opening it in a mail app.

Approve / Edit save the final To / Subject / Body in `email_draft`. Approve also writes
`engine/output/drafts/<bdept>_contractor_email.txt` (git-ignored).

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
ui/server/app.py          FastAPI: /api/bridges, /api/decision, /api/draft/email, /api/contractors, /api/ask
ui/server/intake.py       POST /api/intake (raw PDF) and GET /files/incoming; triggers the Inspector routine
ui/server/bot_hook.py     mock bot + the webhook stub
ui/server/email_draft.py  deterministic Clerk email / IFB template + Clerk-file hook
ui/data/contractors.csv   shortlist (public names only; see SOURCES.md)
ui/data/contractor_profiles.json  per-firm profile with a source URL per field
ui/static/                index.html, app.js, upload.js, style.css, map.js
ui/sample/                bridges.sample.json (SAMPLE), make_sample.py
ui/design/                wireframe.png, screenshots
engine/decision_log.py    shared decision-log writer + Excel import
```
