# MassDOT Bridge Triage Desk

**Grok Bot Hackathon: Massachusetts Infrastructure, Bridges track (Dec 5, 2026)**

Live: **https://bridges.sunandbean.com**

<img width="3024" height="1790" alt="CleanShot 2026-12-05 at 2 37 03 PM@2x" src="https://github.com/user-attachments/assets/1274a4ac-9e77-4d68-afca-b5652f54cd68" />

Inspection reports pile up faster than MassDOT engineers can act on them. The Triage Desk reads every
report, sorts every bridge by what it needs next, drafts the paperwork, and puts it in front of an
engineer, who approves, edits or rejects. Nothing is sent or changed without a person signing off.


**Grok reads. Rules sort. Engineers decide.**

**Try it in 3 minutes** at https://bridges.sunandbean.com
1. Open **A-13-024** (Ashfield): the database says fair, its 2025 inspection says poor. Click the report link to see the page.
2. Read the Clerk bot's draft letter to the town, then click **Approve** and open the **Decision log**.
3. Ask the Grok Bot chat "How much will it cost?" (instant), or a question the record can't answer (Grok Bot, up to 2 minutes).
4. Upload a report with **Add inspection report**: the Inspector Grok Bot reads it and the desk re-sorts on its own.


## The pitch

MassDOT's inspection reports pile up faster than engineers can act on them, and the state database lags
the field. Real 2025 Ashfield inspections rate bridges poor that the database still lists as fair. Urgent
structural findings often need contractor work that the maintenance system has no way to log, so they sit
in PDFs.

The Triage Desk closes that gap. Upload a report and a Grok Bot reads it, citing every value to its page.
Our rules engine, written with a civil engineer, re-sorts all 200 bridges: Act now, Needs a contractor,
Records disagree, Plan. It estimates cost from MassDOT's own bid prices and picks the legal buying path
under Massachusetts procurement law. A second bot explains each result, a third drafts the letter or
contractor request, and nothing goes out until an engineer approves. Every decision is logged.

**On Monday:** it reads the reports MassDOT already gets and produces the spreadsheet, work orders and
letters they already use. Start one district in shadow mode for 30 days.

## By the numbers

Computed from the repo's own files (`engine/output/bridges.json`, `data/parsed/`, and the event data in `data/raw/`).

| | |
|---|---|
| Bridges triaged | **200** |
| Public safety hazards (rating ≤2, closed, temporary structure, or a critical Immediate finding) | **10** |
| Closed bridges | **6** |
| Bridges with a cost estimate from real bid prices | **32**, totaling **$3.81 million** (range $2.00M–$5.63M) |
| Inspection reports parsed | **110** |
| Findings parsed | **450**, of which **107** are urgent (Immediate or ASAP) |
| Urgent findings on the newest reports that need a contractor | **61 of 103** |
| Maintenance job types in the work-order system | **13**, none a permanent structural repair (the closest is "Emergency shoring / temporary repair") |
| Bid pay items behind our cost estimates | **553**, from **3** MassDOT contracts (Bernardston, Revere, Deerfield) |
| Inspector vs. our civil engineer, 4 real Ashfield reports | **12 of 12** condition ratings match |
| Real 2025 Ashfield reports rating bridges worse than the database | **4 of 6** |
| Engine output on repeated runs | **identical** |
| Automated tests | **35** (pytest), all passing |

```mermaid
pie showData title Bridges by group (200)
    "Act now" : 8
    "Needs a contractor" : 15
    "Records disagree" : 5
    "Plan" : 35
    "No action" : 22
    "No report on file" : 115
```

Most bridges have no inspection report on file, so the 63 with a report and an action (Act now, contractor, records disagree, plan) are where an engineer's time goes.

```mermaid
xychart-beta
    title "Urgent findings on the newest reports (103)"
    x-axis ["Crews can do", "Needs a contractor"]
    y-axis "Findings" 0 --> 70
    bar [42, 61]
```

Most urgent findings (61 of 103) are contractor work that the maintenance work-order system has no job type for.

```mermaid
xychart-beta
    title "A-13-014 superstructure rating"
    x-axis [2021, 2023, 2025]
    y-axis "Rating (0-9)" 0 --> 9
    line [6, 5, 4]
```

A-13-014's superstructure dropped one point every two years, and the 2025 drop is in a report only our Inspector bot read.

## At a glance

| The triage desk | One bridge, with evidence | Ask Grok Bot about a bridge |
|---|---|---|
| ![Bridge list, map and review panel](docs/images/overview.png) | ![A-13-024: database says fair, 2025 inspection says poor](docs/images/bridge-a13024.png) | ![Grok Bot answering from the bridge's own data](docs/images/chat.png) |
| The ranked list, map and review panel on load. | A-13-024: Act now because its 2025 report rates the superstructure 4 while the database still says 6. | "How much will it cost?" is answered instantly from the bridge record, without calling a bot. |

## What we found in the data

1. **The database lags the field.** Real 2025 Ashfield inspection reports rate bridges lower than the
   NBI database record. A-13-024 is "fair" in the database (superstructure 6, March 2023), but its 2025
   report rates the superstructure 4 (poor), with a severe pedestal finding (rated 2, S-A, up to 90% loss
   of bearing area). A-13-014's superstructure went 6 (2021), 5 (2023), 4 (2025, a report not in the event
   dataset that our Inspector bot read). Rankings built only on the database are out of date.
2. **Urgent structural findings have nowhere to go.** Many urgent findings need contractor work that
   in-house crews aren't allowed to do (structural steel, bearings, scour, substructure concrete), but the
   work-order system only has maintenance job types. The desk routes them to a contractor request instead
   of a dead end, following Massachusetts public procurement rules.

## Current results (all 200 bridges)

| Group | Bridges |
|---|---|
| Act now (engineer review today) | 8 |
| Needs a contractor | 15 |
| Records disagree, please check | 5 |
| Plan | 35 |
| No action | 22 |
| No report on file (database record only) | 115 |

"Act now" means an engineer reviews it today. Closing a bridge or changing a rating is always an
engineer's decision.

## How it works

```mermaid
flowchart LR
    U["Engineer uploads a report"] --> S["Server saves the PDF"]
    S -->|webhook| I["Inspector bot<br/>reads it, cites every page"]
    I -->|POST to bot inbox| E["Rules engine<br/>200 bridges re-sorted"]
    I -->|handoff| R["Risk Engineer bot<br/>explains the result"]
    R -->|handoff| C["Clerk bot<br/>drafts letter or request"]
    C -->|via Inspector| D["Draft in the review panel"]
    E --> P["Review page<br/>list, map, evidence"]
    D --> P
    P --> A{"Engineer decides"}
    A -->|Approve, Edit, Reject| L["Decision log"]
```

```mermaid
sequenceDiagram
    participant Eng as Engineer
    participant Page as Review page
    participant Srv as Server
    participant Bot as Inspector (Grok Bot)
    participant Eng2 as Rules engine
    Eng->>Page: Upload inspection report
    Page->>Srv: POST /api/intake
    Srv->>Bot: Trigger routine with the PDF link
    Bot->>Bot: Download, check it's a real PDF, extract with citations
    Bot->>Srv: POST /api/inbox/inspector (secret key)
    Srv->>Eng2: Ingest and rebuild (same result every run)
    Eng2-->>Page: Updated groups, reasons, costs
    Eng->>Page: Approve / Edit / Reject
    Page->>Srv: Append to decision log
```

```
Inspection PDFs --> Inspector bot --> Inspector JSON (data/parsed/inspector/)
                                          |  bots/ingest_inspector.py
Event data (NBI, work orders, crews) -----+
                                          v
         Engine (engine/triage_desk/, plain Python, rules from our civil engineer)
                                          v
      engine/output/bridges.json, review.xlsx, work_orders_draft.csv
                                          |
      Clerk bot --> engine/output/clerk_drafts/<structure_number>.json
                                          v
         Backend (FastAPI, ui/server/) --> Frontend (list, map, review panel)
                                          v
         Engineer: Approve / Edit / Reject --> engine/output/decision_log.csv
```

- **Grok Bots** (see `bots/README.md`): **Inspector** reads reports with a page citation for every value;
  **Risk Engineer** explains each bridge's group and sanity-checks it; **Clerk** drafts the letter, work
  order or contractor request. They hand work to each other. Bots never change ratings and only write drafts.
- **Engine:** deterministic (two runs produce identical output), no AI. Newest report first, database as
  fallback, disagreements flagged. Cost from real MassDOT bid prices where a pay item matches; buying path
  under M.G.L. c.30 s.39M; scheduling respects winter limits and crew bookings.
- **Page:** bridge list, map and review panel with reasons, evidence, ratings, findings, plan, contractor
  email drafts and the decision history. Downloads: Excel review sheet and decision log.

## Why engineers can trust it

- **Every value has a source:** report page and quote, database field, or bid price item. Missing data says
  "not in document" or "no price yet"; nothing is invented.
- **The bots never decide:** they read, explain and draft. Ratings and decisions stay with the engineer.
- **Same answer every time:** the rules engine is plain code with a determinism test.
- **It refuses bad input:** given a link that wasn't a real report, the Inspector stopped instead of guessing.
- **Measured:** the Inspector's condition ratings matched our civil engineer's reading on all 4 real
  Ashfield reports (12 of 12 values).
- **Safe to expose:** bot endpoints need a secret key, and an hourly budget caps how many bot runs the
  public site can trigger.

## Run it

```
# event data unzipped into data/raw/ (not committed)
python3 -m venv ui/venv && source ui/venv/bin/activate
pip install -r ui/requirements.txt pandas openpyxl
bash engine/triage_desk/run_all.sh                        # rebuild bridges.json (deterministic)
python3 bots/ingest_inspector.py <inspector.json> --run   # add a bot-read report, then rebuild
python3 ui/server/app.py                                  # http://localhost:8787
```

## Status

**Working**
- Engine on all 200 bridges; determinism test and 4 test bridges pass (A-13-024, C-20-004, N-14-007, B-16-586)
- Our civil engineer's rules: fair in the database but poor in the newest report = Act now until an engineer
  confirms; coding checks (e.g. graffiti marked Immediate but rated Minor); recommended 12-month interval,
  posting sign and re-rating checks; open work orders shown as in progress
- Plain-language reasons for every bridge; one shared, append-only decision log
- Page live (hosted and local), with approvals written to the decision log; Excel export
- **Bot automation:** give the Inspector a report link and it downloads the PDF, extracts it, and posts the
  JSON to the server's bot inbox (`/api/inbox/inspector`, secret-key protected); the engine rebuilds
  automatically. It hands off to the Risk Engineer and Clerk, and the Clerk's draft comes back through the
  Inspector to `/api/inbox/clerk/<structure_number>`, appearing in the page for approval
- The Inspector refuses to extract when a link isn't a real report (it flagged a placeholder page instead of guessing)
- Inspector read real reports, including a 2025 Ashfield report not in the event dataset (A-13-014)
- Accuracy: the Inspector's condition ratings matched our civil engineer's own reading on all 4 real Ashfield
  reports (12 of 12 deck, superstructure and substructure values). Findings and groups are being checked next.

- **One-click intake:** uploading a report saves it and triggers the Inspector's Grok Bot routine (webhook); the Inspector downloads, extracts and posts to the inbox, and the engine rebuilds on its own (tested with A-13-015)

- **Ask Grok Bot:** the page's chat answers common questions instantly from the bridge record; anything else goes to the Inspector's Grok Bot routine, which answers only from that bridge's data, cites the fields it used, and never changes a rating

**Limits**
- Cost estimates exist only where a repair matches a MassDOT bid pay item; otherwise "no price yet" (prices are never invented)

## Next steps

- Let the engineer ask Grok Bot to revise any draft in place (shorter, more formal, add a question); it
  still waits for approval.
- A data clean-up queue: every place the newest report and the database disagree, ready for MassDOT to fix.
- A deadline tracker for posting sign checks, re-ratings and overdue inspections.
- Run the same pipeline on all 5,311 Massachusetts bridges.

## Data

- `PUBLIC_*`: real published data (NBI, MassDOT bid prices, real town inspection reports)
- `DERIVED_*`: built from public sources by the organizers
- `SIMULATED_*`: synthetic stand-ins. Simulated findings are **not** real conditions of real bridges;
  bridge identities and NBI ratings are real.

## Team

- Aayush Rai (aayush24rai): Grok Bots, integration, repo
- Anne (annejin-art): triage engine
- Jack (rowlandjack32): civil engineering rules and checks
- Sunbin Kim (SunandBean): UI and hosting

Hackathon exercise using public and simulated data. Not an official MassDOT inspection or work order.
