"""Recommended order: engine group, then cost of waiting. No imputation.

Run from the repo root:

    python -m unittest engine.prediction_models.test_recommended_rank

or from engine/:

    python -m unittest prediction_models.test_recommended_rank
"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from prediction_models.compare_ranks import (  # noqa: E402
    ENGINE_GROUPS,
    NEW_RANK_COLUMNS,
    RANK_METHOD,
    assign_recommended_ranks,
)


def row(**kw):
    base = dict(
        bridge_key="X",
        engine_group="Plan",
        model_rank=1,
        priority_score=10.0,
        cost_now_lo=100.0,
        cost_now_hi=300.0,
        cost_if_wait_lo=400.0,
        cost_if_wait_hi=600.0,
    )
    base.update(kw)
    return base


class RecommendedRankTests(unittest.TestCase):
    def test_bucket_order_beats_cost(self):
        df = pd.DataFrame([
            row(bridge_key="late", engine_group="No action",
                cost_now_lo=0, cost_now_hi=0, cost_if_wait_lo=5_000_000, cost_if_wait_hi=5_000_000,
                priority_score=99, model_rank=1),
            row(bridge_key="now", engine_group="Act now",
                cost_now_lo=10, cost_now_hi=10, cost_if_wait_lo=11, cost_if_wait_hi=11,
                priority_score=1, model_rank=50),
        ])
        out = assign_recommended_ranks(df).set_index("bridge_key")
        self.assertLess(out.loc["now", "rank_overall"], out.loc["late", "rank_overall"])
        self.assertEqual(out.loc["now", "rank_bucket"], "Act now")
        self.assertEqual(list(out.sort_values("rank_overall").rank_bucket), ["Act now", "No action"])

    def test_within_bucket_cost_of_waiting_then_ties(self):
        # A cow 400. C and D both cow 200; C has the higher cost-if-wait midpoint.
        # F and E both cow 100 and the same wait midpoint; F has the higher priority_score.
        # G and H tie on all three keys; bridge id A to Z. B has a high score but a smaller gap.
        df = pd.DataFrame([
            row(bridge_key="B", engine_group="Plan", cost_now_lo=0, cost_now_hi=0,
                cost_if_wait_lo=50, cost_if_wait_hi=50, priority_score=90, model_rank=2),
            row(bridge_key="A", engine_group="Plan", cost_now_lo=0, cost_now_hi=0,
                cost_if_wait_lo=400, cost_if_wait_hi=400, priority_score=5, model_rank=9),
            row(bridge_key="D", engine_group="Plan", cost_now_lo=0, cost_now_hi=0,
                cost_if_wait_lo=200, cost_if_wait_hi=200, priority_score=80, model_rank=3),
            row(bridge_key="C", engine_group="Plan", cost_now_lo=200, cost_now_hi=200,
                cost_if_wait_lo=400, cost_if_wait_hi=400, priority_score=1, model_rank=8),
            row(bridge_key="F", engine_group="Plan", cost_now_lo=50, cost_now_hi=50,
                cost_if_wait_lo=150, cost_if_wait_hi=150, priority_score=40, model_rank=4),
            row(bridge_key="E", engine_group="Plan", cost_now_lo=50, cost_now_hi=50,
                cost_if_wait_lo=150, cost_if_wait_hi=150, priority_score=10, model_rank=5),
            row(bridge_key="H", engine_group="Plan", cost_now_lo=10, cost_now_hi=10,
                cost_if_wait_lo=30, cost_if_wait_hi=30, priority_score=7, model_rank=6),
            row(bridge_key="G", engine_group="Plan", cost_now_lo=10, cost_now_hi=10,
                cost_if_wait_lo=30, cost_if_wait_hi=30, priority_score=7, model_rank=7),
        ])
        out = assign_recommended_ranks(df)
        self.assertEqual(list(out.bridge_key), ["A", "C", "D", "F", "E", "B", "G", "H"])
        self.assertEqual(list(out.rank_within_bucket), list(range(1, 9)))
        self.assertEqual(out.loc[out.bridge_key == "A", "cost_of_waiting_usd"].iloc[0], 400)
        self.assertEqual(out.loc[out.bridge_key == "C", "cost_now_mid_usd"].iloc[0], 200)
        self.assertEqual(out.loc[out.bridge_key == "C", "cost_if_wait_mid_usd"].iloc[0], 400)
        self.assertEqual(out.loc[out.bridge_key == "C", "cost_of_waiting_usd"].iloc[0], 200)
        # same cow 200: C wait mid 400 before D wait mid 200
        self.assertLess(
            out.loc[out.bridge_key == "C", "rank_within_bucket"].iloc[0],
            out.loc[out.bridge_key == "D", "rank_within_bucket"].iloc[0],
        )

    def test_midpoint_uses_lo_hi_average(self):
        df = pd.DataFrame([
            row(bridge_key="M", cost_now_lo=10, cost_now_hi=30, cost_if_wait_lo=100, cost_if_wait_hi=200),
        ])
        out = assign_recommended_ranks(df).iloc[0]
        self.assertEqual(out.cost_now_mid_usd, 20)
        self.assertEqual(out.cost_if_wait_mid_usd, 150)
        self.assertEqual(out.cost_of_waiting_usd, 130)

    def test_missing_cost_not_imputed_and_sorts_last(self):
        df = pd.DataFrame([
            row(bridge_key="scored-low", engine_group="Act now",
                cost_now_lo=1, cost_now_hi=1, cost_if_wait_lo=2, cost_if_wait_hi=2,
                priority_score=1, model_rank=3),
            # Monitor: cost_now missing, cost_if_wait present and huge. Must not jump the queue.
            row(bridge_key="monitor", engine_group="Act now",
                cost_now_lo=None, cost_now_hi=None, cost_if_wait_lo=9_000_000, cost_if_wait_hi=9_000_000,
                priority_score=50, model_rank=2),
            row(bridge_key="no-wait", engine_group="Act now",
                cost_now_lo=5, cost_now_hi=15, cost_if_wait_lo=None, cost_if_wait_hi=None,
                priority_score=80, model_rank=1),
            row(bridge_key="both-missing", engine_group="Act now",
                cost_now_lo=None, cost_now_hi=None, cost_if_wait_lo=None, cost_if_wait_hi=None,
                priority_score=40, model_rank=4),
            # one bound missing → midpoint missing, do not copy the other bound
            row(bridge_key="half", engine_group="Act now",
                cost_now_lo=100, cost_now_hi=None, cost_if_wait_lo=500, cost_if_wait_hi=700,
                priority_score=10, model_rank=5),
        ])
        out = assign_recommended_ranks(df).set_index("bridge_key")
        self.assertEqual(out.loc["scored-low", "rank_within_bucket"], 1)
        # missing group: priority 80, 50, 40, 10
        self.assertEqual(
            list(out.sort_values("rank_within_bucket").index),
            ["scored-low", "no-wait", "monitor", "both-missing", "half"],
        )
        for key in ("monitor", "no-wait", "both-missing", "half"):
            self.assertTrue(pd.isna(out.loc[key, "cost_of_waiting_usd"]))
        self.assertTrue(pd.isna(out.loc["monitor", "cost_now_mid_usd"]))
        self.assertEqual(out.loc["monitor", "cost_if_wait_mid_usd"], 9_000_000)
        self.assertTrue(pd.isna(out.loc["half", "cost_now_mid_usd"]))
        self.assertEqual(out.loc["half", "cost_if_wait_mid_usd"], 600)
        # zero cost of waiting is still a real cost, not the missing tail
        zero = assign_recommended_ranks(pd.DataFrame([
            row(bridge_key="zero", cost_now_lo=10, cost_now_hi=10, cost_if_wait_lo=10, cost_if_wait_hi=10,
                priority_score=1),
            row(bridge_key="missing", cost_now_lo=None, cost_now_hi=None,
                cost_if_wait_lo=10, cost_if_wait_hi=10, priority_score=100),
        ]))
        self.assertEqual(list(zero.bridge_key), ["zero", "missing"])
        self.assertEqual(zero.iloc[0].cost_of_waiting_usd, 0)

    def test_negative_cost_of_waiting_ranks_below_positive(self):
        df = pd.DataFrame([
            row(bridge_key="neg", cost_now_lo=500, cost_now_hi=500, cost_if_wait_lo=100, cost_if_wait_hi=100),
            row(bridge_key="pos", cost_now_lo=100, cost_now_hi=100, cost_if_wait_lo=150, cost_if_wait_hi=150),
        ])
        out = assign_recommended_ranks(df)
        self.assertEqual(list(out.bridge_key), ["pos", "neg"])
        self.assertEqual(out.iloc[1].cost_of_waiting_usd, -400)

    def test_known_group_order_and_unknown_last(self):
        rows = []
        for i, g in enumerate(ENGINE_GROUPS):
            rows.append(row(bridge_key=f"g{i}", engine_group=g, priority_score=i, model_rank=i + 1))
        rows.append(row(bridge_key="zz", engine_group="Later", priority_score=100, model_rank=99,
                        cost_now_lo=1, cost_now_hi=1, cost_if_wait_lo=10_000, cost_if_wait_hi=10_000))
        out = assign_recommended_ranks(pd.DataFrame(rows))
        self.assertEqual(list(out.rank_bucket), ENGINE_GROUPS + ["Later"])
        self.assertEqual(list(out.rank_overall), list(range(1, 7)))
        self.assertTrue((out.rank_within_bucket == 1).all())

    def test_keeps_model_rank_and_writes_method(self):
        df = pd.DataFrame([
            row(bridge_key="b", model_rank=2, priority_score=3),
            row(bridge_key="a", model_rank=7, priority_score=9, engine_group="Act now"),
        ])
        out = assign_recommended_ranks(df)
        indexed = out.set_index("bridge_key")
        self.assertEqual(indexed.loc["b", "model_rank"], 2)
        self.assertEqual(indexed.loc["a", "model_rank"], 7)
        self.assertEqual(indexed.loc["b", "priority_score"], 3)
        self.assertTrue((out.rank_method == RANK_METHOD).all())
        self.assertEqual(list(out.columns[:len(df.columns)]), list(df.columns))
        self.assertEqual(list(out.columns[-len(NEW_RANK_COLUMNS):]), NEW_RANK_COLUMNS)


class CommittedOutputTests(unittest.TestCase):
    def test_rank_comparison_matches_ranker(self):
        path = HERE / "out" / "rank_comparison.csv"
        if not path.exists():
            self.skipTest("rank_comparison.csv not generated")
        df = pd.read_csv(path)
        for col in NEW_RANK_COLUMNS:
            self.assertIn(col, df.columns)
        self.assertEqual(list(df.rank_overall), list(range(1, len(df) + 1)))
        # model rank is still the priority sort, not the recommended order
        by_model = df.sort_values(["priority_score", "model_rank"], ascending=[False, True])
        self.assertEqual(list(by_model.model_rank), list(range(1, len(df) + 1)))
        fresh = assign_recommended_ranks(df)
        self.assertEqual(list(fresh.bridge_key), list(df.bridge_key))
        self.assertTrue(
            (fresh.cost_of_waiting_usd.fillna(-1) - df.cost_of_waiting_usd.fillna(-1)).abs().max() < 1e-6
        )
        # Act now occupies the first ranks, and missing costs are the tail of each group
        groups = list(df.rank_bucket.drop_duplicates())
        self.assertEqual(groups[:len(ENGINE_GROUPS)], [g for g in ENGINE_GROUPS if g in set(groups)])
        for g, sub in df.groupby("rank_bucket", sort=False):
            self.assertEqual(list(sub.rank_within_bucket), list(range(1, len(sub) + 1)))
            missing = sub.cost_of_waiting_usd.isna()
            if missing.any() and (~missing).any():
                self.assertLess(sub.loc[~missing, "rank_within_bucket"].max(),
                                sub.loc[missing, "rank_within_bucket"].min())
            scored = sub.loc[~missing]
            cows = list(scored.cost_of_waiting_usd)
            self.assertEqual(cows, sorted(cows, reverse=True))
        # a bridge the previous model rank put first is still model rank 1
        top_model = df.loc[df.model_rank == 1, "bridge_key"].iloc[0]
        self.assertEqual(top_model, "C-01-031/4DR")
        self.assertTrue(df.loc[df.bridge_key == top_model, "rank_method"].iloc[0] == RANK_METHOD)


if __name__ == "__main__":
    unittest.main()
