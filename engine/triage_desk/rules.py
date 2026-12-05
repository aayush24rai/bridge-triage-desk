"""Engineering rules for the Bridge Triage Desk. Every rule cites its source.
Sources: data doc B1-B8 (Jack's answers as of 2026-12-05 11:37 ET), SIMULATED_crews_calendar.csv, M.G.L. c.30 s.39M.
PROVISIONAL = an assumption made where Jack left a blank; listed in ASSUMPTIONS and shown in reasons."""
import re
from datetime import date

TODAY = date(2026, 12, 5)

# ---- CONFIG SWITCH ----------------------------------------------------------------------------------------------
# What to do when the newest inspection report moves a bridge from Good/Fair to Poor (the database is behind):
#   "act_now"                      -> group "Act now". DEFAULT: Jack's written B5 in the data doc
#                                     (A-13-024 Fair in the database, Poor in the 2025 report -> Act now).
#                                     Anne asked the team to follow that written answer.
#   "records_disagree_db_pending"  -> group "Records disagree, please check", sub-label "Records disagree: database
#                                     pending update" (a later answer relayed by Anne; flip the switch to restore it).
FAIR_TO_POOR_WITH_NEWER_REPORT = "act_now"
SUB_LABEL_DB_PENDING = "Records disagree: database pending update"
SEVERE_SEVERITIES = ("Severe", "Critical")   # "Severe findings" for the 12-month interval recommendation

# Bid-price unit conversion (placeholder: engineer (Jack) to confirm).
# Concrete: finding quantity in SF -> CY for RAPID HARDENING CEMENTITIOUS PRODUCTS FOR CONCRETE REPAIRS.
#   CY = SF × depth_in / 12 / 27. Mid depth 3 in; range 2–4 in.
CONCRETE_PATCH_DEPTH_IN = 3
CONCRETE_PATCH_DEPTH_IN_LOW = 2
CONCRETE_PATCH_DEPTH_IN_HIGH = 4
# Steel: finding quantity in EA or LF -> LB for STRUCTURAL STEEL REPAIRS.
#   EA: mid 100 lb per location, range 50–150. LF: mid 20 lb per foot, range 10–30.
STEEL_LB_PER_LOCATION = 100
STEEL_LB_PER_LOCATION_LOW = 50
STEEL_LB_PER_LOCATION_HIGH = 150
STEEL_LB_PER_FT = 20
STEEL_LB_PER_FT_LOW = 10
STEEL_LB_PER_FT_HIGH = 30
RAPID_HARDENING_ITEM = "RAPID HARDENING CEMENTITIOUS PRODUCTS FOR CONCRETE REPAIRS"
STEEL_REPAIRS_ITEM = "STRUCTURAL STEEL REPAIRS"

# Wording that suggests a beam or girder has lost its support (narrative text or photo captions).
# The engine only adds a flag for an engineer; it never changes the inspector's deficiency code.
NARRATIVE_PHRASES = re.compile(
    r"(loss\s+of\s+bearing(\s+area)?|lost\s+(its\s+|their\s+)?(bearing|support)|loss\s+of\s+support|"
    r"undermined\s+bearings?|bearings?\s+(is|are|was|were)\s+undermined|"
    r"section\s+loss\s+(at|adjacent\s+to|over)\s+(the\s+)?bearings?|"
    r"beam\s+ends?\s+(is|are|was|were)?\s*(not|no\s+longer)\s+(adequately\s+)?supported|unsupported\s+beam\s+ends?)", re.I)
# --- Jack's answers (data doc Section B, re-read 2026-12-05 11:37 ET), applied by the engine -----------------
JACK = {
    "B1": "BLANK (no box ticked) -> still provisional P1",
    "B2": "All 'Yes': contractor = steel section loss, diaphragms, frozen/tipped bearings, scour/undermining, abutment/pier/wingwall concrete; crew = paint (spot paint), joints, deck/wearing surface, railing/signs/drains/debris",
    "B3": "'Changes' blank: draft rules stand (Act now = rating <=3 or Immediate; Records disagree = report vs DB differ >=1 or report contradicts itself; etc.)",
    "B4": "All 4 ratings readings 'Correct' (A-13-024 6/4/6, A-13-020 7/4/4, A-13-015 5/5/6, A-13-023 5/5/6)",
    "B5": "Data doc: A-13-024 = Act now; C-20-004 = Act now; N-14-007 = Records disagree; B-16-586 = No action (provisional). Default follows the written B5 answer (FAIR_TO_POOR_WITH_NEWER_REPORT = act_now). The later relayed answer (Records disagree: database pending update) is still available by flipping the switch.",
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
    "P7": "B6 fits applied as Jack answered. Still assumed: (a) bearing findings are 'bearing replacement' (no match) unless the text mentions anchor bolts; (b) 'deck and spall patches' = findings with spall/exposed rebar/delamination; formed abutment/pier/wingwall/pedestal repairs get no price; (c) guardrail price is a nearest-item match (railing not in B6); (d) same-unit quantities are priced from bid; concrete SF->CY and steel EA/LF->LB use placeholder conversion factors (engineer to confirm) and are labeled estimates; no quantity stays unpriced; (e) lowest bid per item across contracts (HMA for patching = $200/ton in 612159; Jack's table shows $339 from 612184).",
    "P8": "Winter ban 'No deck concrete or joint work Dec 1-Mar 31' applied to crew jobs of type Patch potholes / Seal deck cracks / Reseal deck joint (asphalt patching included, per plan 'no deck or joint work until April'); signs, graffiti, railing, drains, paint are not banned.",
    "P9": "District 4 bridges (10, Greater Boston) have no D4 crews in the calendar -> assigned to District 6 crews.",
    "P10": "Bridges with no digital report fall back to the DB (deck/super/sub/culvert only, never LOWEST_RATING): rating <=3 -> Act now (K -> Needs a contractor; E ignores old ratings); rating 4 -> Plan (get newest report); else No action.",
    "P11": "Immediate contractor work cannot wait for the on-call contractor (booked to 2027-02-28): earliest start shown per calendar, flagged 'needs emergency procurement / engineer override'.",
    "P13": "Report contradicts itself (B3 Records disagree): a structural, contractor-category finding rated Minor/Schedule in a report on a Poor bridge (a main rating <=4). Inferred from Jack's N-14-007 = Records disagree (its only inconsistency is the Minor pier-spall finding). Restricted to Poor bridges because Jack marked B-16-586 (which also has a Minor bearing finding but ratings 7/7/7) No action.",
    "P14": "Fair/Good in the database -> Poor in the newest report. One config switch in rules.py, FAIR_TO_POOR_WITH_NEWER_REPORT. DEFAULT 'act_now' = Jack's written B5 in the data doc (Anne: follow that written answer). The newest report is Poor, the database still says Fair and should be updated; the records-disagree flag and the other flags stay on. 'records_disagree_db_pending' restores the later relayed answer (group Records disagree, sub-label database pending update).",
    "P15": "Storm + scour trigger (B7): scour-critical code (Item 113 <=3) AND a flood-type storm event (Flood, Flash Flood, Heavy Rain, Tropical Storm, Coastal Flood) within 25 km, dated after the bridge's last inspection -> Act now. Distance/event types are my assumption; no bridge currently has Item 113 <=3, so it fires on 0 bridges.",
    "P16": "Posting / load rating (B7): status P -> flag '30-day sign check'; main rating drop >=2 vs DB, or a 2-point drop between NBI years in DERIVED_rating_history -> flag 're-rating'. Flags only; they do not change the group.",
    "P17": "Work in hand (B7): an open (not Closed) work order on the same bridge with the same work type marks the action 'in progress' and no new work order is proposed; the group is unchanged.",
    "P19": "Possible-critical flag (Jack, rules added 12:0x): narrative text or photo captions with wording such as 'loss of bearing', 'lost support', 'undermined bearing', 'section loss at bearing', 'beam end not supported' add the flag 'Engineer review: possible critical'. Wording list is mine (NARRATIVE_PHRASES in rules.py). The inspector's deficiency code is never changed.",
    "P20": "12-month interval (Jack): required only when deck, superstructure, substructure, culvert or scour (Item 113) is 3 or lower. Otherwise, Poor + posted (Item 41 = P) + a Severe or Critical finding shows 'Recommend 12-month interval: District Bridge Engineer to decide'. Treating Critical as Severe is my assumption.",
    "P21": "Posted bridges (Jack): 30-day sign check always; re-rating flag when any main rating is lower in the newest report than in the database (the database stands in for the last load rating, whose date is not in the data), or a 2-point drop shows in the rating history since 2021.",
    "P18": "Who acts (B7): owner 01 -> work order (proposed WO file); owner 03/04 -> letter to the town + track its written reply (no WO proposed); other owner codes -> notify owner (my assumption).",
    "P22": "Bid-price unit conversion (placeholder: engineer (Jack) to confirm): concrete patches 3 in deep (range 2–4 in), CY = SF × depth / 12 / 27 against rapid-hardening concrete; steel 100 lb per location (50–150) for EA findings and 20 lb per foot (10–30) for LF findings against structural steel repairs. Converted totals are estimates; same-unit matches (guardrail LF=FT, anchor bolt EA) stay 'priced from bid'. The procurement path uses the high end of the range. Findings with no quantity stay unpriced.",
}

# Jack B2 (all 'Yes'): contractor categories
CONTRACTOR_PATTERNS = [
    (r"section loss|beam|girder|stringer|floorbeam|cover plate|truss", "steel beam or girder section loss"),
    (r"diaphragm|cross frame|rivet|bolt", "diaphragm connections"),
    (r"bearing", "frozen or tipped bearings"),
    (r"scour|undermin|bank erosion|rip-?rap|slope paving", "scour or undermining"),
    (r"abutment|pier|wingwall|pedestal|breastwall|bridge seat|backwall|footing|pile|culvert barrel|invert", "abutment, pier or wingwall concrete"),
    (r"load rating|posting", "load rating or posting"),
]
CREW_PATTERNS = [  # checked first: crew work per B2 even when the element is steel
    (r"paint|coating", "paint failure on steel (crews can spot-paint)", "Spot-paint corroded steel"),
    (r"joint", "deck joint", "Reseal deck joint"),
    (r"pothole|wearing surface|deck condition|delaminat", "deck or wearing surface", "Patch potholes on bridge deck"),
    (r"crack", "deck cracks", "Seal deck cracks"),
    (r"graffiti", "graffiti", "Remove graffiti"),
    (r"sign|object marker", "signs", "Install / replace signs (clearance, posting, object markers)"),
    (r"rail|guardrail|curb|parapet|collision", "railing", "Repair guardrail / bridge railing after collision"),
    (r"drain|scupper", "drains", "Clean deck drains and scuppers"),
    (r"debris", "debris", "Remove debris at piers / upstream face"),
    (r"vegetation", "vegetation", "Clear vegetation from abutments and wingwalls"),
    (r"appr|pavement|settlement|sidewalk|median", "approach pavement", "Patch potholes on bridge deck"),
    (r"deck|spall", "deck", "Patch potholes on bridge deck"),
]

def classify_work(component, element, description):
    """Return (needs_contractor: bool, basis: str, crew_work_type or '')."""
    text = f"{element} {description}".lower()
    comp = (component or "").upper()
    # explicit paint-on-steel and debris are crew even on SUPER/CHANNEL
    for pat, basis, wt in CREW_PATTERNS[:1]:
        if re.search(pat, text): return False, basis, wt
    if re.search(r"debris", text): return False, "debris", "Remove debris at piers / upstream face"
    for pat, basis in CONTRACTOR_PATTERNS:
        if re.search(pat, text): return True, basis, ""
    for pat, basis, wt in CREW_PATTERNS[1:]:
        if re.search(pat, text): return False, basis, wt
    if comp in ("SUPER", "SUB", "CHANNEL", "CULVERT"): return True, f"structural element ({ {'SUPER':'superstructure','SUB':'substructure','CHANNEL':'channel','CULVERT':'culvert'}.get(comp, comp.lower()) }) treated as contractor work", ""
    return False, "unclassified item (treated as crew work)", "Patch potholes on bridge deck"

# B6 (Jack, 2026-12-05 11:37 ET). price_rule returns (item_descriptions, basis); empty list = no price match.
STEEL_EL = r"beam|girder|diaphragm|stringer|floorbeam|truss|cross frame"
def price_rule(component, element, desc, surface_108a=""):
    el, d = element.lower(), desc.lower(); t = f"{el} {d}"
    if re.search(r"paint|coating|graffiti|debris|vegetation|sign|drain|scupper", t): return [], "No bid item covers paint, graffiti, debris, signs or drains."
    if re.search(r"scour|undermin|erosion|rip-?rap|slope|channel", t): return [], "No bid item clearly matches scour protection (engineer confirmed)."
    if re.search(r"joint", t): return [], "No bid item clearly matches joint repair (engineer confirmed)."
    if re.search(r"anchor bolt", t): return ["ANCHOR BOLT CORRECTIVE ACTION AT BEARINGS NOT SCHEDULED FOR REPLACEMENT"], "Bearing anchor-bolt corrective action bid item (engineer confirmed this fits)."
    if re.search(STEEL_EL, el) or re.search(r"section loss", d): return ["STRUCTURAL STEEL REPAIRS"], "Structural steel repairs bid item (engineer confirmed this fits)."
    if "bearing" in el: return [], "No bid item clearly matches bearing replacement (the anchor-bolt item is used only when the finding is about anchor bolts)."
    if re.search(r"spall|exposed rebar|delaminat", d) and not re.search(r"wingwall|abutment|pedestal|bridge seat|backwall|footing", el):
        return ["RAPID HARDENING CEMENTITIOUS PRODUCTS FOR CONCRETE REPAIRS"], "Rapid hardening concrete repair bid item (engineer confirmed this fits deck and spall patches)."
    if re.search(r"pothole|wearing surface|deck condition|appr|pavement", t):
        if surface_108a == "6": return ["HMA FOR PATCHING"], "Asphalt patching bid item (the deck has an asphalt wearing surface)."
        return [], "No price: the engineer said asphalt patching prices apply only when the deck has an asphalt wearing surface, and this deck does not."
    if re.search(r"abutment|pier|wingwall|pedestal|breastwall|bridge seat|backwall|footing|pile|culvert", t): return [], "No bid item fits formed substructure concrete repair (engineer confirmed)."
    if re.search(r"rail|guardrail", t): return ["GUARDRAIL, TL-2 (SINGLE FACED)", "GUARDRAIL, TL-3 (SINGLE FACED)"], "Nearest bid item is guardrail; railing repair was not on the engineer's price list, so treat this price as indicative."
    return [], "No bid item fits this repair."
MAIN_RATINGS = ("deck_058", "super_059", "sub_060", "culvert_062")  # B7: channel and LOWEST_RATING are not used
FLOOD_EVENTS = ("Flood", "Flash Flood", "Heavy Rain", "Tropical Storm", "Coastal Flood")
UNIT_EQ = {"LF": "FT", "FT": "FT", "EA": "EA", "SF": "SF", "SY": "SY", "CY": "CY", "LB": "LB", "TON": "TON"}

# Distinct unpriced messages (replaces the old catch-all "TBD - cost not computed (quantity unit differs from bid unit)").
NO_BID_ITEM = "No bid item fits this repair"
UNITS_DIFFER = "Units differ and no conversion is set"
NO_QUANTITY = "No quantity in report"

def money(n, approx=False):
    """Plain-language dollar amount. Converted estimates (approx=True) round to the nearest $100 when $500 or more; bid prices stay exact."""
    if n is None:
        return ""
    n = float(n)
    if approx and abs(n) >= 500:
        n = round(n / 100.0) * 100.0
        return f"${n:,.0f}"
    n = round(n, 2)
    return f"${n:,.0f}" if n == int(n) else f"${n:,.2f}"

def qty_factors(find_unit, bid_unit, item_desc):
    """How to turn a finding quantity into the bid unit.

    Returns (mid, low, high, mode, assumption) where mode is 'bid' (same unit) or 'estimate' (converted),
    or None if no conversion is set. find_unit/bid_unit are already stripped codes (LF, SF, EA, CY, ...).
    """
    fu, bu = (find_unit or "").upper(), (bid_unit or "").upper()
    if not fu or not bu:
        return None
    equiv = UNIT_EQ.get(fu, fu)
    if equiv == bu:
        return 1.0, 1.0, 1.0, "bid", ""
    item = (item_desc or "").upper()
    if RAPID_HARDENING_ITEM in item and fu == "SF" and bu == "CY":
        # CY = SF × depth_in / 12 / 27
        def fac(d): return d / 12.0 / 27.0
        return (fac(CONCRETE_PATCH_DEPTH_IN), fac(CONCRETE_PATCH_DEPTH_IN_LOW), fac(CONCRETE_PATCH_DEPTH_IN_HIGH),
                "estimate", f"assuming {CONCRETE_PATCH_DEPTH_IN}-inch-deep patches")
    if STEEL_REPAIRS_ITEM in item and fu == "EA" and bu == "LB":
        return (float(STEEL_LB_PER_LOCATION), float(STEEL_LB_PER_LOCATION_LOW), float(STEEL_LB_PER_LOCATION_HIGH),
                "estimate", f"assuming {STEEL_LB_PER_LOCATION} pounds of steel per location")
    if STEEL_REPAIRS_ITEM in item and fu in ("LF", "FT") and bu == "LB":
        return (float(STEEL_LB_PER_FT), float(STEEL_LB_PER_FT_LOW), float(STEEL_LB_PER_FT_HIGH),
                "estimate", f"assuming {STEEL_LB_PER_FT} pounds of steel per foot")
    return None

def estimate_sentence(mid, low, high, mode, assumption):
    """Plain-language cost sentence for a price_note or Why reason."""
    if mid is None:
        return ""
    if mode == "bid" or (low is not None and high is not None and low == high == mid):
        return f"Priced from bid: {money(mid)}."
    return f"Estimated about {money(mid, approx=True)} (range {money(low, approx=True)}–{money(high, approx=True)}), {assumption}; engineer to confirm."

def procurement_path(total, unpriced=""):
    """M.G.L. c.30 s.39M as summarized in the plan doc. Thresholds use the HIGH end of a cost range."""
    if total is None:
        return unpriced or UNITS_DIFFER
    if total < 10000:
        return "< $10,000: sound business practices; prevailing wage applies"
    if total <= 50000:
        return "$10,000-$50,000: written scope + quotes from >=3 contractors; prevailing wage applies"
    return "> $50,000: advertised sealed bid (c.30 s.39M); MassDOT prequalification required; prevailing wage applies"

def pick_unpriced_path(messages):
    """Prefer a clear unpriced reason when a contractor finding has no total."""
    msgs = [m for m in messages if m]
    for prefer in (NO_BID_ITEM, NO_QUANTITY, UNITS_DIFFER):
        if any(prefer == m or m.startswith(prefer) for m in msgs):
            return prefer
    return msgs[0] if msgs else UNITS_DIFFER
