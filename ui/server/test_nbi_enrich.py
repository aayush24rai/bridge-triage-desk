"""NBI feature/facility enrichment prefers the database features-intersected field."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import nbi_enrich as nbi  # noqa: E402


def test_pretty_nbi_name_strips_type_prefix():
    assert nbi.pretty_nbi_name("WATER HOUSATONIC RIVER") == "Housatonic River"
    assert nbi.pretty_nbi_name("HWY   BROOKSIDE RD") == "Brookside Rd"
    assert nbi.pretty_nbi_name("WATER CREAMERY BROOK") == "Creamery Brook"
    assert nbi.pretty_nbi_name("") is None


def test_nbi_imp_cost_is_thousands_of_dollars():
    assert nbi.nbi_imp_cost_dollars("10327") == 10_327_000
    assert nbi.nbi_imp_cost_dollars("1067") == 1_067_000
    assert nbi.nbi_imp_cost_dollars("") is None


def test_enrich_prefers_features_desc_006a_over_report_field():
    b = {
        "structure_number": "G1100804KMUNNBI",
        "bdept": "G-11-008",
        "feature": "Roaring Brook",  # would have come from a parsed report
        "facility": "Some Road",
    }
    row = {
        "FEATURES_DESC_006A": "WATER HOUSATONIC RIVER",
        "FACILITY_CARRIED_007": "HWY   BROOKSIDE RD",
        "TOTAL_IMP_COST_096": "10327",
    }
    nbi.enrich_bridge(b, row)
    assert b["feature"] == "Housatonic River"
    assert b["facility"] == "Brookside Rd"
    assert b["nbi_imp_cost"] == 10_327_000
    # Must not be written as the engine bid price.
    assert "est_cost" not in b
