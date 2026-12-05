# MassDOT Bridge Triage Desk

**Grok Bot Hackathon: Massachusetts Infrastructure, Bridges track (Dec 5, 2026)**

Live: **https://bridges.sunandbean.com**

Inspection reports pile up faster than MassDOT engineers can act on them. The Triage Desk reads every
report, sorts every bridge by what it needs next, drafts the paperwork, and puts it in front of an
engineer, who approves, edits or rejects. Nothing is sent or changed without a person signing off.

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
