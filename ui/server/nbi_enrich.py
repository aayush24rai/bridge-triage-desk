"""Attach NBI facility / feature / improvement-cost fields to a bridge dict.

engine/output/bridges.json does not currently carry these. The UI and email
draft should read the database features-intersected field (NBI Item 6A,
FEATURES_DESC_006A), not a parsed inspection-report field such as
feature_intersected. Item 96 is used only to scale planning durations; it is
not a bid price and must not be written into est_cost.
"""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

UI = Path(__file__).resolve().parents[1]
REPO = UI.parent

# NBI feature / facility strings often start with a type prefix.
_NBI_PREFIXES = (
    "WATER ",
    "HWY ",
    "RR ",
    "ST ",
    "I ",
    "COMB ",
    "TR ",
    "OTHER ",
)


def pretty_nbi_name(raw: str | None) -> str | None:
    t = " ".join(str(raw or "").split())
    if not t:
        return None
    up = t.upper()
    for p in _NBI_PREFIXES:
        if up.startswith(p):
            t = t[len(p):].strip()
            break
    if t and t == t.upper():
        t = t.title()
    return t or None


def nbi_imp_cost_dollars(raw) -> int | None:
    """Item 94/95/96 are stored in thousands of dollars."""
    if raw in (None, ""):
        return None
    try:
        v = int(float(str(raw).replace(",", "").strip()))
    except ValueError:
        return None
    if v <= 0:
        return None
    return v * 1000


def derived_bridges_csv() -> Path | None:
    direct = REPO / "data" / "raw" / "Grokathon-main" / "data" / "bridges" / "DERIVED_bridges.csv"
    if direct.is_file():
        return direct
    raw = REPO / "data" / "raw"
    if raw.is_dir():
        found = sorted(raw.rglob("DERIVED_bridges.csv"))
        if found:
            return found[0]
    return None


@lru_cache(maxsize=1)
def _nbi_rows(mtime_ns: int, path_str: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    with open(path_str, newline="", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            sn = (row.get("STRUCTURE_NUMBER_008") or "").strip()
            if sn:
                out[sn] = row
    return out


def nbi_lookup() -> dict[str, dict]:
    p = derived_bridges_csv()
    if not p:
        return {}
    return _nbi_rows(p.stat().st_mtime_ns, str(p))


def enrich_bridge(bridge: dict, row: dict | None = None) -> dict:
    """Fill facility, feature, and nbi_imp_cost from the NBI row when missing.

    Always prefers FEATURES_DESC_006A / FACILITY_CARRIED_007 over any value
    already on the object that might have come from a parsed report, so the
    review panel stays consistent with the database.
    """
    if row:
        feat = pretty_nbi_name(row.get("FEATURES_DESC_006A"))
        fac = pretty_nbi_name(row.get("FACILITY_CARRIED_007"))
        if feat:
            bridge["feature"] = feat
        if fac:
            bridge["facility"] = fac
        cost = nbi_imp_cost_dollars(row.get("TOTAL_IMP_COST_096"))
        if cost:
            bridge["nbi_imp_cost"] = cost
    return bridge


def enrich_bridges(bridges: list[dict]) -> None:
    table = nbi_lookup()
    if not table:
        return
    for b in bridges:
        sn = b.get("structure_number")
        row = table.get(sn) if sn else None
        if row:
            enrich_bridge(b, row)
