"""Build ui/sample/bridges.sample.json: SAMPLE data in the exact engine/CONTEXT.md section 6 shape.

NOT the real engine output (that is engine/output/bridges.json, owned by B1/B2).
Inputs: the event data (RAW dir, not committed), data/parsed/*.csv, engine/reference.py.
Findings come from the synthetic simulated reports; the cost numbers here are PLACEHOLDER
rates so the UI can show every buying tier. They are not bid prices.

    python ui/sample/make_sample.py /path/to/Grokathon/data/bridges
"""
import json, sys
from pathlib import Path
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "engine"))
import reference as R  # noqa: E402

RAW = Path(sys.argv[1] if len(sys.argv) > 1 else "/workspace/Grokathon/data/bridges")
OUT = Path(__file__).with_name("bridges.sample.json")

# 6 real Ashfield town reports (CONTEXT.md section 3): deck/super/sub, date, source pdf
ASHFIELD = {
    "A130240EFMUNNBI": ((6, 4, 6), "2025-07-08", "ashfield_A-13-024_williamsburg_rd_2025.pdf"),
    "A130200FMMUNNBI": ((7, 4, 4), "2025-07-07", None),
    "A130150FKMUNNBI": ((5, 5, 6), "2025-07", "ashfield_A-13-015_beldingville_rd_2025.pdf"),
    "A130230FLMUNNBI": ((5, 5, 6), "2025-07", "ashfield_A-13-023_bullitt_rd_2025.pdf"),
    "A130250FJMUNNBI": ((7, 6, 7), "2025-07", "ashfield_A-13-025_burton_hill_rd_2025.pdf"),
    "A13028C6VMUNNBI": ((8, 8, 8), "2025-07-08", "ashfield_A-13-028_watson_rd_2025.pdf"),
}
# PLACEHOLDER $ per unit by element (SAMPLE ONLY). No rate -> est_cost stays null, as in CONTEXT section 5.
SAMPLE_RATES = {"Deck": 6, "Wearing": 2, "Abutments": 10, "Piers": 11, "Wingwalls": 14,
                "Beams/girders": 300, "Diaphragms": 80, "Railing": 25}
NO_RATE = {"Bearings", "Scour", "Joints", "Channel", "Culvert", "Signs"}
COMP = {"DECK": "Deck", "SUPER": "Super", "SUB": "Sub", "CHANNEL": "Channel", "CULVERT": "Culvert"}
STATUS_NOTE = {"E": "NBI status E: temporary structure in place", "K": "NBI status K: bridge is closed"}
RANK = {"Immediate": 0, "ASAP": 1, "Prioritize": 2, "Schedule": 3}


def nbi_text(s):
    t = " ".join(str(s or "").split())
    return t or None


def rating(x):
    return R.to_rating(x)


def suggested_action_for(b):
    """Vary the next step by trigger, so a graffiti/coding issue is not worded like a closure."""
    status = b.get("nbi_status")
    ratings = [src[k] for src in (b.get("report_ratings"), b.get("nbi_ratings")) if src
               for k in ("deck", "super", "sub") if isinstance(src.get(k), int)]
    low = min(ratings) if ratings else None
    findings = b.get("findings") or []
    imm = [f for f in findings if f.get("urg") == "Immediate"]
    minor_only = imm and all((f.get("sev") or "") == "Minor" for f in imm)
    if b["group"] == "act" and status == "K":
        return "Closed: confirm the closure is secure and move the repair forward; not an emergency dispatch"
    if b["group"] == "act" and status == "E":
        return "Temporary structure in place: site check first; do not treat the old rating alone as a closure order"
    if b["group"] == "act" and low is not None and low <= 2 and not minor_only:
        return "Safety: consider load posting or closure now — a district bridge engineer safety call, not a contract question"
    if b["group"] == "act" and minor_only:
        return "Check coding: Immediate label on a Minor finding (e.g. graffiti). Confirm before treating as a safety emergency"
    if b["group"] == "act" and b.get("est_cost") is None:
        return "Today: site visit / emergency temp repair scope; price pending pay-item match"
    if b["group"] == "act":
        return "Urgent: engineer review now; temporary repair scope only, permanent fix goes to bid"
    if b["group"] == "contract":
        return {"over_50k_advertised_sealed_bid": "Draft invitation for bids (advertised sealed bid)",
                "10k_50k_three_written_quotes": "Draft quote request (written scope, 3 written quotes)",
                "under_10k_sound_business_practices": "Draft contractor work order (sound business practices)"
                }.get(b.get("buying_path"), "Draft contractor request; price the work first")
    if b["group"] == "verify":
        return "Confirm the newest report ratings and update the NBI record"
    if b["group"] == "plan":
        return "Draft in-house work order and schedule with the district crew"
    if b["group"] == "none":
        return "No action; keep the inspection cycle"
    return "No report on file; schedule an inspection"


def main():
    nbi = pd.read_csv(RAW / "DERIVED_bridges.csv", dtype=str)
    rep = pd.read_csv(REPO / "data/parsed/reports.csv", dtype=str)
    defs = pd.read_csv(REPO / "data/parsed/defs.csv", dtype={"qty": float})
    rep = rep[rep.cycle == "current"].sort_values("date").groupby("sn").tail(1).set_index("sn")
    crews = pd.read_csv(RAW / "SIMULATED_crews_calendar.csv")
    booked = {c.CREW: pd.Timestamp(c.BOOKED_THROUGH) for c in crews.itertuples()}
    out = []
    for n in nbi.itertuples():
        sn = n.STRUCTURE_NUMBER_008
        bdept = R.bdept_from_sn(sn)
        nb = [rating(n.DECK_COND_058), rating(n.SUPERSTRUCTURE_COND_059), rating(n.SUBSTRUCTURE_COND_060)]
        d = str(int(n.DATE_OF_INSPECT_090)).zfill(4)
        nbi_r = dict(deck=nb[0], super=nb[1], sub=nb[2], date=f"20{d[2:]}-{d[:2]}")
        findings, evidence, rr, report_ratings = [], [], None, None
        reasons = []
        src = None
        if sn in rep.index:
            r = rep.loc[sn]
            rr = [rating(r.r58), rating(r.r59), rating(r.r60)]
            report_ratings = dict(deck=rr[0], super=rr[1], sub=rr[2], date=r.date, source=f"simulated report {r.file}")
            src = r.file
            for f in defs[(defs.file == r.file) & (defs.cycle == "current")].itertuples():
                qty = None if pd.isna(f.qty) else (int(f.qty) if float(f.qty) == int(f.qty) else float(f.qty))
                elem, desc = f.elem, f.desc or ""
                part = f"{COMP.get(f.comp, f.comp)} / {elem}"
                # Don't leave "Deck / Wearing" + "surface Potholes..." split across part/desc.
                if elem == "Wearing" and desc.lower().startswith("surface "):
                    part = f"{COMP.get(f.comp, f.comp)} / Wearing surface"
                    desc = desc[8:].strip()
                    if desc:
                        desc = desc[0].upper() + desc[1:]
                findings.append(dict(part=part, desc=desc, sev=f.sev, urg=f.urg,
                                     contract=R.needs_contractor(elem, desc),
                                     qty=qty, unit=(f.unit or None),
                                     _elem=elem, _qty=f.qty, _unit=f.unit))
        if sn in ASHFIELD:
            rr, date, pdf = ASHFIELD[sn]
            rr = list(rr)
            report_ratings = dict(deck=rr[0], super=rr[1], sub=rr[2], date=date, source="real town report, to verify")
            src = pdf or src
        group = R.assign_group(rr, nb, [dict(elem=f["_elem"], desc=f["desc"], urg=f["urg"]) for f in findings]) \
            if (rr is not None or findings) else "noreport"
        # CONTEXT §4: act wins first on any report or NBI rating of 3 or lower, even with no
        # report on file. reference.assign_group currently returns noreport before it looks at
        # NBI; B1's rules.py should use the same first-match order.
        if any(x is not None and x <= 3 for x in (rr or []) + nb):
            group = "act"
        disagree = R.records_disagree(rr, nb)
        contract_needed = any(f["contract"] and f["urg"] in ("Immediate", "ASAP") for f in findings)
        # reasons (SAMPLE: B1's rules.py writes the real ones)
        if True:
            low = [x for x in (rr or []) + nb if x is not None]
            if low and min(low) <= 3: reasons.append(f"Lowest rating {min(low)} (poor or worse)")
        for f in findings:
            if f["urg"] == "Immediate":
                reasons.append(f"Immediate finding: {f['part']}: {f['desc']}")
                if f["sev"] == "Minor": reasons.append("urgency/severity mismatch (Immediate but Minor), check coding")
        if contract_needed: reasons.append("Urgent finding needs contractor work (crews can't do it)")
        if disagree:
            names = [k for k, a, b in zip(("deck", "super", "sub"), rr, nb) if a is not None and b is not None and a != b]
            reasons.append("Newest report differs from NBI on " + ", ".join(
                f"{k} {report_ratings[k]} vs NBI {nbi_r[k]}" for k in names))
        if n.OPEN_CLOSED_POSTED_041 in STATUS_NOTE: reasons.append(STATUS_NOTE[n.OPEN_CLOSED_POSTED_041])
        if group == "noreport": reasons.append("No report on file; NBI record only")
        # evidence
        if report_ratings and src:
            evidence.append(dict(source=src, page=1, text=f"Overall current condition {rr[0]} {rr[1]} {rr[2]}"))
        for f in findings:
            if f["urg"] in ("Immediate", "ASAP") and src:
                evidence.append(dict(source=src, page=None, text=f"{f['part']}: {f['desc']} ({f['urg']})"))
        # cost (B2 part, SAMPLE placeholder rates)
        actionable = [f for f in findings if RANK[f["urg"]] <= 2]
        est = None
        if actionable and all(f["_elem"] in SAMPLE_RATES for f in actionable):
            est = int(round(sum(SAMPLE_RATES[f["_elem"]] * f["_qty"] for f in actionable), -2))
            reasons.append("SAMPLE cost from placeholder rates, not a bid price")
        elif actionable:
            miss = sorted({f["_elem"] for f in actionable if f["_elem"] not in SAMPLE_RATES})
            reasons.append(f"No price yet: no bid pay item matched for {', '.join(miss)}")
        bp = R.buying_path(est)
        # schedule
        dist = int(n.HIGHWAY_DISTRICT_002)
        crew = start = None
        if dist in (1, 6) and (actionable or findings):
            crew = f"D{dist}-CONTRACTOR" if contract_needed else f"D{dist}-BRG1"
            in_house = crew != f"D{dist}-CONTRACTOR"
            # Winter ban applies if any in-house deck concrete / joint / wearing work is on the
            # list, not only the first "actionable" finding (A-13-014, S-03-002, deck-spall jobs).
            winter_elem = next((f["_elem"] for f in findings if in_house and f["_elem"] in R.WINTER_ELEMS), None)
            elem = winter_elem or ((actionable[0]["_elem"] if actionable else None) or (findings[0]["_elem"] if findings else "Deck"))
            st = R.earliest_start(booked[crew], elem, in_house)
            start = st.strftime("%Y-%m-%d")
        elif dist == 4 and actionable:
            reasons.append("No crew data for District 4")
        out.append(dict(
            structure_number=sn, bdept=bdept, bin=R.bin_from_sn(sn), town=n.TOWN.title(),
            facility=nbi_text(n.FACILITY_CARRIED_007), feature=nbi_text(n.FEATURES_DESC_006A),
            district=int(n.HIGHWAY_DISTRICT_002),
            lat=round(R.nbi_lat(n.LAT_016), 5), lon=round(R.nbi_lon(n.LONG_017), 5),
            group=group, reasons=reasons, evidence=evidence, nbi_ratings=nbi_r, report_ratings=report_ratings,
            records_disagree=disagree, contract_needed=contract_needed,
            findings=[{k: v for k, v in f.items() if not k.startswith("_")} for f in findings],
            est_cost=est, buying_path=bp, earliest_start=start, crew=crew,
            nbi_status=(n.OPEN_CLOSED_POSTED_041 or None),
            suggested_action=None,
            _sample=True))
    for b in out:
        b["suggested_action"] = suggested_action_for(b)
    json.dump(out, OUT.open("w"), indent=1)
    from collections import Counter
    print(len(out), Counter(b["group"] for b in out))
    for b in out:
        if b["bdept"] in ("A-13-024", "C-20-004", "N-14-007", "B-16-586", "B-16-109", "G-11-008", "A-13-014", "S-03-002"):
            print(b["bdept"], b["group"], b["nbi_status"], b["earliest_start"], b["suggested_action"][:70], "|", b["reasons"][:2])

if __name__ == "__main__":
    main()
