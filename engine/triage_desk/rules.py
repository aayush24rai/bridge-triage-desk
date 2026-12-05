"""Engineering rules for the Bridge Triage Desk. Every rule cites its source.
Sources: data doc B1-B8 (Jack's answers as of 2026-12-05 11:37 ET), SIMULATED_crews_calendar.csv, M.G.L. c.30 s.39M.
PROVISIONAL = an assumption made where Jack left a blank; listed in ASSUMPTIONS and shown in reasons."""
import re
from datetime import date

TODAY = date(2026, 12, 5)
# --- Jack's answers (data doc Section B, re-read 2026-12-05 11:37 ET), applied by the engine -----------------
JACK = {
    "B1": "BLANK (no box ticked) -> still provisional P1",
    "B2": "All 'Yes': contractor = steel section loss, diaphragms, frozen/tipped bearings, scour/undermining, abutment/pier/wingwall concrete; crew = paint (spot paint), joints, deck/wearing surface, railing/signs/drains/debris",
    "B3": "'Changes' blank: draft rules stand (Act now = rating <=3 or Immediate; Records disagree = report vs DB differ >=1 or report contradicts itself; etc.)",
    "B4": "All 4 ratings readings 'Correct' (A-13-024 6/4/6, A-13-020 7/4/4, A-13-015 5/5/6, A-13-023 5/5/6)",
    "B5": "A-13-024 = Act now; C-20-004 = Act now; N-14-007 = Records disagree; B-16-586 = No action (provisional, Jack)",
    "B6": "Steel $50/lb = Yes; rapid hardening concrete $5,000/CY = Yes for deck and spall patches, No for formed substructure; asphalt patching = only if deck has asphalt wearing surface; bearing anchor bolts $2,500 ea = Yes; bearing replacement, scour protection, joints = no match",
    "B7": "Precedence Act now > Records disagree > Needs a contractor > Plan > No action; Prioritize contractor items -> Plan flagged 'contractor'; only deck/super/sub/culvert ratings count; closed (K) = confirm closure secure, not emergency; temporary (E) bridges get own label so old ratings do not drive group; storm+scour trigger -> Act now; posted bridges 30-day sign check; re-rating flag after rating drop (2-point trend); open work order = in progress; owner 01 = work order, owner 03/04 = letter to town + track reply",
    "B8": "BLANK (qualified-contractor criteria, suspicious-price threshold, engineer wish-list) - not used by the engine yet",
}
# Still provisional = the engine had to assume something Jack did not (or could not) specify.
ASSUMPTIONS = {
    "P1": "B1 still blank: trust the newest digital report over the DB and flag differences (team plan default).",
    "P3": "B7 says Act now for a closed bridge (Item 41=K) means 'confirm the closure is secure and move the repair forward', not an emergency. Jack's B5 puts N-14-007 (closed, Immediate bearings) in Records disagree, so a closed bridge never takes the Act now group: rating/Immediate triggers go to Needs a contractor (or lower) and the reason carries the closure-check note.",
    "P4": "Temporary structure (Item 41=E, Item 103=T): labelled 'Temporary structure'; old/bypassed-structure ratings (<=3, Poor downgrade) do not drive the group (B7). Immediate findings still drive Act now (B3; Jack B5 C-20-004 = Act now).",
    "P5": "Jack B5 B-16-586 = No action (provisional): an 'Immediate' label on a Minor, crew-type item (graffiti/sign) is treated as Schedule and does not trigger Act now.",
    "P6": "Bank erosion, slope paving/rip-rap, culvert barrel, load rating, bridge seats, stringers/floorbeams count as contractor work (closest B2 category: scour / steel / substructure concrete).",
    "P7": "B6 fits applied as Jack answered. Still assumed: (a) bearing findings are 'bearing replacement' (no match) unless the text mentions anchor bolts; (b) 'deck and spall patches' = findings with spall/exposed rebar/delamination; formed abutment/pier/wingwall/pedestal repairs get no price; (c) guardrail price is a nearest-item match (railing not in B6); (d) totals only when the finding quantity unit equals the bid unit; (e) lowest bid per item across contracts (HMA for patching = $200/ton in 612159; Jack's table shows $339 from 612184).",
    "P8": "Winter ban 'No deck concrete or joint work Dec 1-Mar 31' applied to crew jobs of type Patch potholes / Seal deck cracks / Reseal deck joint (asphalt patching included, per plan 'no deck or joint work until April'); signs, graffiti, railing, drains, paint are not banned.",
    "P9": "District 4 bridges (10, Greater Boston) have no D4 crews in the calendar -> assigned to District 6 crews.",
    "P10": "Bridges with no digital report fall back to the DB (deck/super/sub/culvert only, never LOWEST_RATING): rating <=3 -> Act now (K -> Needs a contractor; E ignores old ratings); rating 4 -> Plan (get newest report); else No action.",
    "P11": "Immediate contractor work cannot wait for the on-call contractor (booked to 2027-02-28): earliest start shown per calendar, flagged 'needs emergency procurement / engineer override'.",
    "P13": "Report contradicts itself (B3 Records disagree): a structural, contractor-category finding rated Minor/Schedule in a report on a Poor bridge (a main rating <=4). Inferred from Jack's N-14-007 = Records disagree (its only inconsistency is the Minor pier-spall finding). Restricted to Poor bridges because Jack marked B-16-586 (which also has a Minor bearing finding but ratings 7/7/7) No action.",
    "P14": "New Act now trigger from Jack's B5 for A-13-024 ('Fair in database, poor in 2025 report'): newest report moves the overall condition from Good/Fair to Poor (min of deck/super/sub/culvert <=4) on a bridge that is not closed/temporary.",
    "P15": "Storm + scour trigger (B7): scour-critical code (Item 113 <=3) AND a flood-type storm event (Flood, Flash Flood, Heavy Rain, Tropical Storm, Coastal Flood) within 25 km, dated after the bridge's last inspection -> Act now. Distance/event types are my assumption; no bridge currently has Item 113 <=3, so it fires on 0 bridges.",
    "P16": "Posting / load rating (B7): status P -> flag '30-day sign check'; main rating drop >=2 vs DB, or a 2-point drop between NBI years in DERIVED_rating_history -> flag 're-rating'. Flags only; they do not change the group.",
    "P17": "Work in hand (B7): an open (not Closed) work order on the same bridge with the same work type marks the action 'in progress' and no new work order is proposed; the group is unchanged.",
    "P18": "Who acts (B7): owner 01 -> work order (proposed WO file); owner 03/04 -> letter to the town + track its written reply (no WO proposed); other owner codes -> notify owner (my assumption).",
}

# Jack B2 (all 'Yes'): contractor categories
CONTRACTOR_PATTERNS = [
    (r"section loss|beam|girder|stringer|floorbeam|cover plate|truss", "steel beam/girder section loss (B2)"),
    (r"diaphragm|cross frame|rivet|bolt", "diaphragm connections (B2)"),
    (r"bearing", "frozen/tipped bearings (B2)"),
    (r"scour|undermin|bank erosion|rip-?rap|slope paving", "scour or undermining (B2; P6)"),
    (r"abutment|pier|wingwall|pedestal|breastwall|bridge seat|backwall|footing|pile|culvert barrel|invert", "abutment/pier/wingwall concrete (B2; P6)"),
    (r"load rating|posting", "load rating / posting (P6)"),
]
CREW_PATTERNS = [  # checked first: crew work per B2 even when the element is steel
    (r"paint|coating", "paint failure on steel -> crew spot paint (B2; P12)", "Spot-paint corroded steel"),
    (r"joint", "deck joints -> crew (B2)", "Reseal deck joint"),
    (r"pothole|wearing surface|deck condition|delaminat", "deck / wearing surface -> crew (B2)", "Patch potholes on bridge deck"),
    (r"crack", "deck cracks -> crew (B2)", "Seal deck cracks"),
    (r"graffiti", "graffiti -> crew (B2)", "Remove graffiti"),
    (r"sign|object marker", "signs -> crew (B2)", "Install / replace signs (clearance, posting, object markers)"),
    (r"rail|guardrail|curb|parapet|collision", "railing -> crew (B2)", "Repair guardrail / bridge railing after collision"),
    (r"drain|scupper", "drains -> crew (B2)", "Clean deck drains and scuppers"),
    (r"debris", "debris -> crew (B2)", "Remove debris at piers / upstream face"),
    (r"vegetation", "vegetation -> crew", "Clear vegetation from abutments and wingwalls"),
    (r"appr|pavement|settlement|sidewalk|median", "approach pavement -> crew (B2 deck/wearing surface)", "Patch potholes on bridge deck"),
    (r"deck|spall", "deck -> crew (B2)", "Patch potholes on bridge deck"),
]

def classify_work(component, element, description):
    """Return (needs_contractor: bool, basis: str, crew_work_type or '')."""
    text = f"{element} {description}".lower()
    comp = (component or "").upper()
    # explicit paint-on-steel and debris are crew even on SUPER/CHANNEL
    for pat, basis, wt in CREW_PATTERNS[:1]:
        if re.search(pat, text): return False, basis, wt
    if re.search(r"debris", text): return False, "debris -> crew (B2)", "Remove debris at piers / upstream face"
    for pat, basis in CONTRACTOR_PATTERNS:
        if re.search(pat, text): return True, basis, ""
    for pat, basis, wt in CREW_PATTERNS[1:]:
        if re.search(pat, text): return False, basis, wt
    if comp in ("SUPER", "SUB", "CHANNEL", "CULVERT"): return True, f"{comp} structural element (B2 nearest category; P6)", ""
    return False, "unclassified -> crew (provisional)", "Patch potholes on bridge deck"

# B6 (Jack, 2026-12-05 11:37 ET). price_rule returns (item_descriptions, basis); empty list = no price match.
STEEL_EL = r"beam|girder|diaphragm|stringer|floorbeam|truss|cross frame"
def price_rule(component, element, desc, surface_108a=""):
    el, d = element.lower(), desc.lower(); t = f"{el} {d}"
    if re.search(r"paint|coating|graffiti|debris|vegetation|sign|drain|scupper", t): return [], "no bid item for paint/graffiti/debris/signs/drains"
    if re.search(r"scour|undermin|erosion|rip-?rap|slope|channel", t): return [], "B6: scour protection has no clear price match"
    if re.search(r"joint", t): return [], "B6: joints have no clear price match"
    if re.search(r"anchor bolt", t): return ["ANCHOR BOLT CORRECTIVE ACTION AT BEARINGS NOT SCHEDULED FOR REPLACEMENT"], "B6: bearing anchor bolts = Yes"
    if re.search(STEEL_EL, el) or re.search(r"section loss", d): return ["STRUCTURAL STEEL REPAIRS"], "B6: structural steel repairs = Yes"
    if "bearing" in el: return [], "B6: bearing replacement has no clear price match (anchor-bolt item only if the finding is about anchor bolts)"
    if re.search(r"spall|exposed rebar|delaminat", d) and not re.search(r"wingwall|abutment|pedestal|bridge seat|backwall|footing", el):
        return ["RAPID HARDENING CEMENTITIOUS PRODUCTS FOR CONCRETE REPAIRS"], "B6: rapid hardening concrete = Yes for deck and spall patches"
    if re.search(r"pothole|wearing surface|deck condition|appr|pavement", t):
        if surface_108a == "6": return ["HMA FOR PATCHING"], "B6: asphalt patching only if deck has asphalt wearing surface (Item 108A=6 bituminous: yes)"
        return [], f"B6: asphalt patching only if deck has an asphalt wearing surface (Item 108A={surface_108a or '?'}: no)"
    if re.search(r"abutment|pier|wingwall|pedestal|breastwall|bridge seat|backwall|footing|pile|culvert", t): return [], "B6: formed substructure concrete repair = No"
    if re.search(r"rail|guardrail", t): return ["GUARDRAIL, TL-2 (SINGLE FACED)", "GUARDRAIL, TL-3 (SINGLE FACED)"], "nearest item: guardrail (railing not covered by B6; P7)"
    return [], "no bid item fits this repair"
MAIN_RATINGS = ("deck_058", "super_059", "sub_060", "culvert_062")  # B7: channel and LOWEST_RATING are not used
FLOOD_EVENTS = ("Flood", "Flash Flood", "Heavy Rain", "Tropical Storm", "Coastal Flood")
UNIT_EQ = {"LF": "FT", "FT": "FT", "EA": "EA", "SF": "SF", "SY": "SY", "CY": "CY", "LB": "LB", "TON": "TON"}

def procurement_path(total):
    """M.G.L. c.30 s.39M as summarized in the plan doc."""
    if total is None: return "TBD - cost not computed (quantity unit differs from bid unit)"
    if total < 10000: return "< $10,000: sound business practices; prevailing wage applies"
    if total <= 50000: return "$10,000-$50,000: written scope + quotes from >=3 contractors; prevailing wage applies"
    return "> $50,000: advertised sealed bid (c.30 s.39M); MassDOT prequalification required; prevailing wage applies"
