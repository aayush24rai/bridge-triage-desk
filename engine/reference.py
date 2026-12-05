"""Reference helpers for the Bridge Triage Desk engine.

Tested against the event data on Dec 5, 2026. Plain Python + pandas, no LLM calls.
Import what you need; the rules here are DRAFTS until Person C (civil engineer) confirms them.
"""
from __future__ import annotations
import pandas as pd

TODAY = pd.Timestamp("2026-12-05")

# ---------- identifiers and coordinates ----------

def bdept_from_sn(sn: str) -> str:
    """'A130240EFMUNNBI' -> 'A-13-024' (chars 1-6 of NBI Item 8)."""
    return f"{sn[0]}-{sn[1:3]}-{sn[3:6]}"

def bin_from_sn(sn: str) -> str:
    """'A130240EFMUNNBI' -> '0EF' (chars 7-9)."""
    return sn[6:9]

def nbi_lat(v) -> float:
    """NBI Item 16, DDMMSSss -> decimal degrees. 42232420 -> 42.3901..."""
    s = str(int(v)).zfill(8)
    return int(s[:2]) + int(s[2:4]) / 60 + int(s[4:]) / 100 / 3600

def nbi_lon(v) -> float:
    """NBI Item 17, DDDMMSSss -> negative decimal degrees (west)."""
    s = str(int(v)).zfill(9)
    return -(int(s[:3]) + int(s[3:5]) / 60 + int(s[5:]) / 100 / 3600)

def nbi_inspection_date(v) -> pd.Timestamp:
    """NBI Item 90 is MMYY as an integer: 723 -> 2023-07-01, 1123 -> 2023-11-01."""
    s = str(int(v)).zfill(4)
    return pd.Timestamp(f"20{s[2:]}-{s[:2]}-01")

def to_rating(x):
    """'6' -> 6, 'N'/blank -> None."""
    r = pd.to_numeric(x, errors="coerce")
    return None if pd.isna(r) else int(r)

# ---------- contractor-needed check (DRAFT, Person C to confirm) ----------

CONTRACT_KEYWORDS_SUB = ["rebar", "crack", "spall", "section", "settle", "tilt", "lean"]

def needs_contractor(elem: str, desc: str) -> bool:
    """True when the finding is work in-house crews can't do (crew calendar: 'contract required')."""
    d = str(desc).lower()
    if elem in ("Beams/girders", "Diaphragms") and "paint" not in d:
        return True                                   # structural steel repair
    if elem == "Bearings" and ("frozen" in d or "tipped" in d):
        return True                                   # bearing replacement
    if elem == "Scour" or "undermin" in d:
        return True                                   # scour countermeasures
    if elem in ("Abutments", "Piers", "Wingwalls") and any(k in d for k in CONTRACT_KEYWORDS_SUB):
        return True                                   # substructure concrete
    return False

# ---------- grouping (DRAFT rules, Person C to edit) ----------

GROUP_ORDER = ["act", "contract", "verify", "plan", "none", "noreport"]

def assign_group(report_ratings, nbi_ratings, findings) -> str:
    """findings: list of dicts with keys elem, desc, urg ('Immediate'|'ASAP'|'Prioritize'|'Schedule').
    report_ratings / nbi_ratings: [deck, super, sub], values int or None."""
    if not findings and report_ratings is None:
        return "noreport"
    all_r = [r for r in (report_ratings or []) + (nbi_ratings or []) if r is not None]
    lowest = min(all_r) if all_r else 9
    urgent = [f for f in findings if f["urg"] in ("Immediate", "ASAP")]
    if lowest <= 3 or any(f["urg"] == "Immediate" for f in findings):
        return "act"
    if any(needs_contractor(f["elem"], f["desc"]) for f in urgent):
        return "contract"
    if records_disagree(report_ratings, nbi_ratings):
        return "verify"
    if urgent or any(f["urg"] == "Prioritize" for f in findings):
        return "plan"
    return "none"

def records_disagree(report_ratings, nbi_ratings) -> bool:
    if report_ratings is None:
        return False
    return any(a is not None and b is not None and a != b for a, b in zip(report_ratings, nbi_ratings))

# ---------- buying path (M.G.L. c. 30, s. 39M, public works) ----------

def buying_path(est_cost: float | None) -> str:
    if est_cost is None:
        return "unknown"
    if est_cost < 10_000:
        return "under_10k_sound_business_practices"
    if est_cost <= 50_000:
        return "10k_50k_three_written_quotes"
    return "over_50k_advertised_sealed_bid"

# ---------- scheduling constraints ----------

WINTER_BAN = (pd.Timestamp("2026-12-01"), pd.Timestamp("2027-03-31"))   # no deck concrete / joint work for in-house crews
WINTER_ELEMS = {"Deck", "Joints", "Wearing"}

def earliest_start(crew_booked_through: pd.Timestamp, elem: str, in_house: bool) -> pd.Timestamp:
    start = max(TODAY, crew_booked_through + pd.Timedelta(days=1))
    if in_house and elem in WINTER_ELEMS and WINTER_BAN[0] <= start <= WINTER_BAN[1]:
        start = WINTER_BAN[1] + pd.Timedelta(days=1)
    return start
