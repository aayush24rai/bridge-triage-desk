"""Build ui/data/contractor_profiles.json from ui/data/contractors.csv (real bid tabs) plus facts
read from each firm's public website. Every fact carries its own source URL. Unknown = "not found".

    python ui/data/build_profiles.py
"""
import csv, json
from pathlib import Path

HERE = Path(__file__).parent
PREQ = "https://www.mass.gov/prequalification-program"
CMS004 = "https://andoverma.gov/DocumentCenter/View/13183"
CONTRACTS = [  # (csv column prefix, label, bidders, ProjectInfo URL / source)
    ("bid_revere_R-05-015", "Revere R-05-015 bridge replacement (District 4), bids opened 2026-09-29", 6,
     "https://hwy.massdot.state.ma.us/projectinfo/projectinfo.asp?num=612184"),
    ("bid_bernardston_B-10-001", "Bernardston B-10-001 / B-10-018 (District 2), bids opened 2026-10-06", 3,
     "https://www.commbuys.com/bso/external/bidDetail.sda?docId=BD-27-1030-0H100-0H002-132734&external=true&parentUrl=close"),
    ("bid_deerfield_D-06-001", "Deerfield D-06-001 (District 2), bids opened 2026-06-30", 3,
     "https://hwy.massdot.state.ma.us/projectinfo/projectinfo.asp?num=608634"),
]
# Website + bridge-type experience, each read from the cited public page on 2026-12-05.
# website_check: result of curl. "not found" where the source did not say.
WEB = {
 "MIG Corporation": dict(website="https://www.migcorporation.com/", website_check="HTTP 200",
   experience="Bridge construction and reconstruction, demolition, pile driving, steel erection; site says ~164 projects completed, largest client MassDOT.",
   experience_source="https://www.migcorporation.com/"),
 "S&R Corporation": dict(website="https://www.sandrcorp.com/", website_check="HTTP 200",
   experience="Services page says the firm builds roads and bridges and removes complex bridges (demolition); homepage lists a Chelmsford/Lowell bridge replacement bundle. No bridge-type detail found.",
   experience_source="https://www.sandrcorp.com/services-sales-page-3"),
 "P. Gioioso & Sons Inc": dict(website="https://www.pgioioso.com/", website_check="HTTP 200",
   experience="Bridge construction incl. accelerated bridge construction (3 projects), precast, SPMT, lateral slide, concrete work and repairs; e.g. Route 18 bridge, Weymouth (MassDOT, $64M).",
   experience_source="https://www.pgioioso.com/bridge-construction"),
 "Barletta Heavy Division Inc": dict(website="https://barlettaco.com/", website_check="HTTP 202 to curl (bot challenge, not 404); content read via search index",
   experience="Lists MassDOT bridge projects incl. Derek S. Hines Bridge, Gilman Street Bridge Replacement, Revere Bridge Replacement, Route 79/I-195 Braga Bridge.",
   experience_source="https://barlettaco.com/categories/bridges/"),
 "J.F. White Contracting Co": dict(website="https://www.jfwhite.com/", website_check="HTTP 200",
   experience="Accelerated bridges, structural steel rehabilitation (Tobin, Neponset River bridges), railroad and movable bridges for MassDOT, MBTA, RIDOT, CTDOT.",
   experience_source="https://www.jfwhite.com/html/OurE-bridges.html"),
 "New England Infrastructure Inc": dict(website="https://www.neinfrastructure.com/", website_check="HTTP 200",
   experience="Homepage says it delivers bridges, dams and highways. No project list or bridge-type detail found.",
   experience_source="https://www.neinfrastructure.com/"),
 "E.T. & L. Corp": dict(website="https://etlcorp.com/", website_check="HTTP 200",
   experience="Building bridges since the early 1970s for MassDOT Highway Division and municipalities: steel and precast box beam, spans up to 112 ft, over water, roads and active railroads.",
   experience_source="https://etlcorp.com/project_cat/bridges/"),
 "Northern Construction Service LLC": dict(website="https://www.northernconstruction.com/", website_check="HTTP 200",
   experience="30+ years as a bridge contractor for MassDOT and ConnDOT; accelerated bridge construction; e.g. General Pierce Bridge rehabilitation (Greenfield/Montague), Blackstone Viaduct.",
   experience_source="https://www.northernconstruction.com/industries-we-serve/bridge-sector/"),
}


def main():
    rows = list(csv.DictReader((HERE / "contractors.csv").open(newline="", encoding="utf-8")))
    out = {}
    for r in rows:
        name = r["name"]
        hist, bids, wins = [], 0, 0
        for pref, label, n, src in CONTRACTS:
            rank, amt = r.get(pref.replace("bid_", "bid_") + "_rank", ""), r.get(pref + "_amount", "")
            if rank in ("", "did_not_bid"):
                continue
            bids += 1
            low = rank == "1"
            wins += low
            hist.append(dict(contract=label, rank=int(rank), bidders=n, amount=float(amt),
                             low_bidder_recommended_award=low, source=src))
        if bids >= 2:
            tag, why = "Established", f"bid on {bids} of the 3 real MassDOT bid tabs we have"
        elif bids == 1:
            tag, why = "Limited history in our data", "bid on 1 of the 3 real MassDOT bid tabs we have"
        else:
            tag, why = "Limited history in our data", "no bids in the 3 real MassDOT bid tabs we have"
        w = WEB.get(name, {})
        out[name] = dict(
            name=name, city=r["city"], state=r["state"], address=r["address"],
            website=w.get("website") or "not found", website_check=w.get("website_check", "not found"),
            massdot_history=hist,
            massdot_history_note="Real MassDOT bid tabs in the event data (3 contracts). Bid lines are only these 3 contracts, not the firm's full history.",
            on_2023_cms004_bridge_construction_list="Yes (listed expiration dates in 2023-2024; stale)",
            on_2023_cms004_source=CMS004,
            bridge_experience=w.get("experience", "not found"), bridge_experience_source=w.get("experience_source", "not found"),
            repair_type_experience="not found (no public source says bearing, diaphragm, scour or girder repair specifically)",
            prequalification_url=PREQ,
            tag=tag, tag_basis=why, address_source="ui/data/contractors.csv (see ui/data/SOURCES.md)",
        )
    (HERE / "contractor_profiles.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    for n, p in out.items():
        print(n, "|", p["tag"], "|", [(h["contract"].split()[0], h["rank"], h["amount"]) for h in p["massdot_history"]])

main()
