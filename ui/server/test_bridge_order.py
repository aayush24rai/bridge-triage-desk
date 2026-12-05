"""Within-group cost-of-waiting order for the desk list. No event data required.

Run: python3 ui/server/test_bridge_order.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bridge_order import sort_bridges, waiting_parts  # noqa: E402

GROUPS = ["act", "contract", "verify", "plan", "none", "noreport"]


def ids(rows):
    return [r["bdept"] for r in rows]


def test_higher_waiting_cost_first_and_groups_stay():
    rows = [
        {"bdept": "P", "structure_number": "P", "group": "plan", "cost_now": 0, "cost_if_wait": 5000, "cost_of_waiting": 5000, "priority_score": 1},
        {"bdept": "A2", "structure_number": "A2", "group": "act", "cost_now": 10, "cost_if_wait": 20, "cost_of_waiting": 10, "priority_score": 99},
        {"bdept": "A1", "structure_number": "A1", "group": "act", "cost_now": 50, "cost_if_wait": 300, "cost_of_waiting": 250, "priority_score": 1},
    ]
    out = sort_bridges(rows, GROUPS)
    assert ids(out) == ["A1", "A2", "P"]
    assert [r["group"] for r in out] == ["act", "act", "plan"]
    assert {r["bdept"]: r["group"] for r in rows} == {r["bdept"]: r["group"] for r in out}


def test_tie_breaks_then_bridge_id():
    rows = [
        {"bdept": "C1", "structure_number": "1", "group": "contract", "cost_now": 0, "cost_if_wait": 100, "cost_of_waiting": 100, "priority_score": 80},
        {"bdept": "C2", "structure_number": "2", "group": "contract", "cost_now": 50, "cost_if_wait": 150, "cost_of_waiting": 100, "priority_score": 1},
        {"bdept": "C3", "structure_number": "3", "group": "contract", "cost_now": 10, "cost_if_wait": 10, "cost_of_waiting": 0, "priority_score": 5},
        {"bdept": "C4", "structure_number": "4", "group": "contract", "cost_now": 10, "cost_if_wait": 10, "cost_of_waiting": 0, "priority_score": 40},
    ]
    assert ids(sort_bridges(rows, GROUPS)) == ["C2", "C1", "C4", "C3"]


def test_missing_cost_after_zero_and_by_priority():
    rows = [
        {"bdept": "M-LOW", "structure_number": "1", "group": "act", "priority_score": 10},
        {"bdept": "M-HIGH", "structure_number": "2", "group": "act", "cost_if_wait": 100, "priority_score": 90},
        {"bdept": "HAS", "structure_number": "3", "group": "act", "cost_now": 10, "cost_if_wait": 10, "cost_of_waiting": 0, "priority_score": 1},
        {"bdept": "M-TIEB", "structure_number": "5", "group": "act", "priority_score": 3},
        {"bdept": "M-TIEA", "structure_number": "4", "group": "act", "priority_score": 3},
    ]
    assert ids(sort_bridges(rows, GROUPS)) == ["HAS", "M-HIGH", "M-LOW", "M-TIEA", "M-TIEB"]
    assert waiting_parts(rows[1])[0] is False


def test_no_costs_anywhere_is_alphabetical_not_priority():
    rows = [
        {"bdept": "B", "structure_number": "2", "group": "none", "priority_score": 100},
        {"bdept": "A", "structure_number": "1", "group": "none", "priority_score": 1},
    ]
    assert ids(sort_bridges(rows, GROUPS)) == ["A", "B"]


def test_lo_hi_midpoints_when_mid_fields_absent():
    rows = [
        {"bdept": "Q1", "structure_number": "1", "group": "verify", "cost_now_lo": 0, "cost_now_hi": 0, "cost_if_wait_lo": 5, "cost_if_wait_hi": 5, "priority_score": 1},
        {"bdept": "Q2", "structure_number": "2", "group": "verify", "cost_now_lo": 0, "cost_now_hi": 0, "cost_if_wait_lo": 50, "cost_if_wait_hi": 50, "priority_score": 1},
    ]
    assert ids(sort_bridges(rows, GROUPS)) == ["Q2", "Q1"]
    has, now, wait, cow, _ps = waiting_parts(rows[1])
    assert has and now == 0 and wait == 50 and cow == 50


def test_filtered_universe_still_uses_full_set():
    """A view with no costs of its own still uses priority when some other bridge has a cost."""
    universe = [
        {"bdept": "Z", "structure_number": "9", "group": "act", "cost_now": 1, "cost_if_wait": 3, "cost_of_waiting": 2, "priority_score": 1},
        {"bdept": "A", "structure_number": "1", "group": "plan", "priority_score": 1},
        {"bdept": "B", "structure_number": "2", "group": "plan", "priority_score": 50},
    ]
    view = [b for b in universe if b["group"] == "plan"]
    full = sort_bridges(universe, GROUPS)
    assert [b["bdept"] for b in full if b["group"] == "plan"] == ["B", "A"]
    assert ids(sort_bridges(view, GROUPS, universe)) == ["B", "A"]
    assert ids(sort_bridges(view, GROUPS)) == ["A", "B"]


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"{len(tests)} passed")


if __name__ == "__main__":
    main()
