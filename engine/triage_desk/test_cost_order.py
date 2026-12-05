#!/usr/bin/env python3
"""Within-group cost-of-waiting order. Does not need the event data or the prediction package.

Run: python3 engine/triage_desk/test_cost_order.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from cost_order import order_frames  # noqa: E402

GROUPS = ["Act now", "Records disagree, please check", "Needs a contractor", "Plan", "No action"]


def bridges(rows):
    return pd.DataFrame(rows)


def costs(rows):
    df = pd.DataFrame(rows)
    path = Path("/tmp/triage_cost_order_fixture.csv")
    df.to_csv(path, index=False)
    return path


def order(bg, path, ac=None):
    bg2, ac2, source, used = order_frames(bg, ac, cost_path=path)
    return bg2, ac2, source, used


def ids(bg):
    return list(bg.bridge)


def test_midpoint_and_group_precedence():
    # cost of waiting = mid(wait) - mid(now). Higher waiting cost first.
    # Groups stay in precedence even when a later group has a larger cost.
    bg = bridges([
        {"bridge": "B-1", "structure_number_008": "B1", "group": "Plan"},
        {"bridge": "A-2", "structure_number_008": "A2", "group": "Act now"},
        {"bridge": "A-1", "structure_number_008": "A1", "group": "Act now"},
        {"bridge": "P-9", "structure_number_008": "P9", "group": "No action"},
    ])
    path = costs([
        # A-1: now (0+100)/2=50, wait (200+400)/2=300, waiting=250
        {"structure_number_008": "A1", "bridge_key": "A-1", "cost_now_lo": 0, "cost_now_hi": 100,
         "cost_if_wait_lo": 200, "cost_if_wait_hi": 400, "priority_score": 1},
        # A-2: now 10, wait 20, waiting=10, but higher priority — still after A-1
        {"structure_number_008": "A2", "bridge_key": "A-2", "cost_now_lo": 10, "cost_now_hi": 10,
         "cost_if_wait_lo": 20, "cost_if_wait_hi": 20, "priority_score": 99},
        {"structure_number_008": "B1", "bridge_key": "B-1", "cost_now_lo": 0, "cost_now_hi": 0,
         "cost_if_wait_lo": 5000, "cost_if_wait_hi": 5000, "priority_score": 50},
        {"structure_number_008": "P9", "bridge_key": "P-9", "cost_now_lo": 1, "cost_now_hi": 1,
         "cost_if_wait_lo": 1, "cost_if_wait_hi": 1, "priority_score": 1},
    ])
    out, _, _, used = order(bg, path)
    assert used
    assert ids(out) == ["A-1", "A-2", "B-1", "P-9"]
    assert list(out.group) == ["Act now", "Act now", "Plan", "No action"]
    a1 = out.set_index("bridge").loc["A-1"]
    assert a1.cost_now == 50
    assert a1.cost_if_wait == 300
    assert a1.cost_of_waiting == 250
    # group value for each bridge is unchanged
    before = dict(zip(bg.bridge, bg.group))
    after = dict(zip(out.bridge, out.group))
    assert before == after


def test_tie_breaks():
    bg = bridges([
        {"bridge": "C-3", "structure_number_008": "C3", "group": "Needs a contractor"},
        {"bridge": "C-1", "structure_number_008": "C1", "group": "Needs a contractor"},
        {"bridge": "C-2", "structure_number_008": "C2", "group": "Needs a contractor"},
        {"bridge": "C-4", "structure_number_008": "C4", "group": "Needs a contractor"},
    ])
    # C-1 and C-2 share cost of waiting 100. C-2 has the higher cost if wait.
    # C-3 and C-4 share both costs. C-4 has the higher priority score.
    # Equal everything would fall through to bridge ID; C-3 before C-4 on score, so C-4 first.
    path = costs([
        {"structure_number_008": "C1", "bridge_key": "C-1", "cost_now_lo": 0, "cost_now_hi": 0,
         "cost_if_wait_lo": 100, "cost_if_wait_hi": 100, "priority_score": 80},
        {"structure_number_008": "C2", "bridge_key": "C-2", "cost_now_lo": 50, "cost_now_hi": 50,
         "cost_if_wait_lo": 150, "cost_if_wait_hi": 150, "priority_score": 1},
        {"structure_number_008": "C3", "bridge_key": "C-3", "cost_now_lo": 10, "cost_now_hi": 10,
         "cost_if_wait_lo": 10, "cost_if_wait_hi": 10, "priority_score": 5},
        {"structure_number_008": "C4", "bridge_key": "C-4", "cost_now_lo": 10, "cost_now_hi": 10,
         "cost_if_wait_lo": 10, "cost_if_wait_hi": 10, "priority_score": 40},
    ])
    out, _, _, _ = order(bg, path)
    assert ids(out) == ["C-2", "C-1", "C-4", "C-3"]


def test_missing_costs_last_by_priority():
    bg = bridges([
        {"bridge": "M-LOW", "structure_number_008": "ML", "group": "Act now"},
        {"bridge": "M-HIGH", "structure_number_008": "MH", "group": "Act now"},
        {"bridge": "HAS", "structure_number_008": "H", "group": "Act now"},
        {"bridge": "M-TIEB", "structure_number_008": "MB", "group": "Act now"},
        {"bridge": "M-TIEA", "structure_number_008": "MA", "group": "Act now"},
    ])
    path = costs([
        # HAS has a tiny waiting cost but still ranks ahead of every missing-cost bridge,
        # including M-HIGH whose priority score is much larger.
        {"structure_number_008": "H", "bridge_key": "HAS", "cost_now_lo": 10, "cost_now_hi": 10,
         "cost_if_wait_lo": 11, "cost_if_wait_hi": 11, "priority_score": 1},
        {"structure_number_008": "MH", "bridge_key": "M-HIGH", "cost_now_lo": None, "cost_now_hi": None,
         "cost_if_wait_lo": 100, "cost_if_wait_hi": 100, "priority_score": 90},
        {"structure_number_008": "ML", "bridge_key": "M-LOW", "cost_now_lo": 5, "cost_now_hi": None,
         "cost_if_wait_lo": 9, "cost_if_wait_hi": 9, "priority_score": 10},
        # same missing priority: bridge ID ascending
        {"structure_number_008": "MA", "bridge_key": "M-TIEA", "cost_now_lo": None, "cost_now_hi": 1,
         "cost_if_wait_lo": 1, "cost_if_wait_hi": 1, "priority_score": 3},
        {"structure_number_008": "MB", "bridge_key": "M-TIEB", "cost_now_lo": "", "cost_now_hi": "",
         "cost_if_wait_lo": 1, "cost_if_wait_hi": 1, "priority_score": 3},
    ])
    out, _, _, used = order(bg, path)
    assert used
    assert ids(out) == ["HAS", "M-HIGH", "M-LOW", "M-TIEA", "M-TIEB"]
    assert pd.isna(out.set_index("bridge").loc["M-HIGH"].cost_of_waiting)


def test_no_cost_file_is_alphabetical():
    bg = bridges([
        {"bridge": "B-2", "structure_number_008": "B2", "group": "Plan"},
        {"bridge": "A-9", "structure_number_008": "A9", "group": "Act now"},
        {"bridge": "B-1", "structure_number_008": "B1", "group": "Plan"},
        {"bridge": "A-1", "structure_number_008": "A1", "group": "Act now"},
    ])
    out, _, source, used = order(bg, Path("/tmp/does_not_exist_triage_costs.csv"))
    assert source is None and not used
    assert ids(out) == ["A-1", "A-9", "B-1", "B-2"]
    assert out.cost_now.isna().all()
    # priority scores in a file that does not overlap still do not reorder
    path = costs([
        {"structure_number_008": "OTHER", "bridge_key": "Z-9", "cost_now_lo": 1, "cost_now_hi": 3,
         "cost_if_wait_lo": 10, "cost_if_wait_hi": 30, "priority_score": 100},
    ])
    out2, _, _, used2 = order(bg, path)
    assert not used2
    assert ids(out2) == ["A-1", "A-9", "B-1", "B-2"]


def test_blank_costs_do_not_sort_by_priority_alone():
    # A file that has priority scores but no usable costs for anyone falls back to bridge ID.
    bg = bridges([
        {"bridge": "B", "structure_number_008": "B", "group": "No action"},
        {"bridge": "A", "structure_number_008": "A", "group": "No action"},
    ])
    path = costs([
        {"structure_number_008": "B", "bridge_key": "B", "cost_now_lo": None, "cost_now_hi": None,
         "cost_if_wait_lo": None, "cost_if_wait_hi": None, "priority_score": 100},
        {"structure_number_008": "A", "bridge_key": "A", "cost_now_lo": None, "cost_now_hi": None,
         "cost_if_wait_lo": None, "cost_if_wait_hi": None, "priority_score": 1},
    ])
    out, _, source, used = order(bg, path)
    assert source is not None and not used
    assert ids(out) == ["A", "B"]


def test_priority_inputs_bridge_id_column():
    # priority_inputs.csv names the bridge id `bdept` (value is the full bridge key, not the BDEPT stem).
    bg = bridges([
        {"bridge": "Q-1", "structure_number_008": "", "group": "Records disagree, please check"},
        {"bridge": "Q-2", "structure_number_008": "", "group": "Records disagree, please check"},
    ])
    path = costs([
        {"bdept": "Q-1", "cost_now_lo": 0, "cost_now_hi": 0, "cost_if_wait_lo": 5, "cost_if_wait_hi": 5, "priority_score": 1},
        {"bdept": "Q-2", "cost_now_lo": 0, "cost_now_hi": 0, "cost_if_wait_lo": 50, "cost_if_wait_hi": 50, "priority_score": 1},
    ])
    out, _, _, used = order(bg, path)
    assert used
    assert ids(out) == ["Q-2", "Q-1"]


def test_actions_follow_bridge_order_then_action_id():
    bg = bridges([
        {"bridge": "A", "structure_number_008": "A", "group": "Act now"},
        {"bridge": "B", "structure_number_008": "B", "group": "Act now"},
    ])
    ac = bridges([
        {"bridge": "A", "structure_number_008": "A", "group": "Act now", "action_id": "A-2"},
        {"bridge": "B", "structure_number_008": "B", "group": "Act now", "action_id": "B-2"},
        {"bridge": "A", "structure_number_008": "A", "group": "Act now", "action_id": "A-1"},
        {"bridge": "B", "structure_number_008": "B", "group": "Act now", "action_id": "B-1"},
    ])
    path = costs([
        {"structure_number_008": "A", "bridge_key": "A", "cost_now_lo": 0, "cost_now_hi": 0,
         "cost_if_wait_lo": 1, "cost_if_wait_hi": 1, "priority_score": 1},
        {"structure_number_008": "B", "bridge_key": "B", "cost_now_lo": 0, "cost_now_hi": 0,
         "cost_if_wait_lo": 9, "cost_if_wait_hi": 9, "priority_score": 1},
    ])
    _, ac2, _, _ = order(bg, path, ac)
    assert list(ac2.action_id) == ["B-1", "B-2", "A-1", "A-2"]
    assert "cost_now" not in ac2.columns
    assert list(ac2.group) == ["Act now"] * 4


def test_group_counts_unchanged_on_committed_output():
    """The 200-bridge snapshot keeps its groups when reordered with the prediction-model file."""
    root = Path(__file__).resolve().parents[2]
    bg_path = root / "engine" / "triage_desk" / "out" / "bridge_groups.csv"
    if not bg_path.is_file():
        return
    bg = pd.read_csv(bg_path, dtype=str)
    before = bg.group.value_counts().to_dict()
    # Prefer a checkout of the prediction output; skip the live join if this branch does not have it.
    rank = root / "engine" / "prediction_models" / "out" / "rank_comparison.csv"
    if not rank.is_file():
        rank = Path("/tmp/rank_comparison.csv")
    if not rank.is_file():
        out, _, _, used = order(bg, Path("/tmp/does_not_exist_triage_costs.csv"))
        assert not used
        assert out.group.value_counts().to_dict() == before
        assert dict(zip(bg.bridge, bg.group)) == dict(zip(out.bridge, out.group))
        return
    out, _, _, used = order(bg, rank)
    assert used
    assert out.group.value_counts().to_dict() == before
    assert dict(zip(bg.bridge, bg.group)) == dict(zip(out.bridge, out.group))
    # alphabetical is not the Act-now order once costs exist
    act = out[out.group == "Act now"]
    assert list(act.bridge) != sorted(act.bridge)


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"{len(tests)} passed")


if __name__ == "__main__":
    main()
