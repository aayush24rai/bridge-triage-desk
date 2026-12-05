"""Order bridges inside a triage group by the cost of waiting.

Group assignment is not decided here. Costs and priority_score are read from the
prediction-model output (rank_comparison.csv, or priority_inputs.csv) when that
file is present. The engine does not recompute the model. If no bridge in the
frame has a usable cost, the order stays alphabetical by bridge ID.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

# Same precedence as triage.GROUPS / the review workbook: Act now first.
GROUP_ORDER = [
    "Act now",
    "Records disagree, please check",
    "Needs a contractor",
    "Plan",
    "No action",
]
COST_FIELDS = ("cost_now_lo", "cost_now_hi", "cost_if_wait_lo", "cost_if_wait_hi")
OUT_COLS = ("cost_now", "cost_if_wait", "cost_of_waiting")


def _repo_root() -> Path:
    from paths import repo_root
    return repo_root()


def candidate_paths():
    """Where to look for prediction-model costs. First existing usable file wins."""
    paths = []
    env = os.environ.get("TRIAGE_RANK_CSV") or os.environ.get("TRIAGE_COST_CSV")
    if env:
        paths.append(Path(env))
    pred = os.environ.get("PRED_OUT")
    if pred:
        paths.append(Path(pred) / "rank_comparison.csv")
        paths.append(Path(pred) / "priority_inputs.csv")
    out = _repo_root() / "engine" / "prediction_models" / "out"
    paths.append(out / "rank_comparison.csv")
    paths.append(out / "priority_inputs.csv")
    seen = set()
    uniq = []
    for p in paths:
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq


def _usable(df) -> bool:
    return df is not None and all(c in df.columns for c in COST_FIELDS)


def load_cost_frame(explicit=None):
    """Return (dataframe or None, source path or None).

    An explicit path is the only file consulted (tests and overrides).
    Otherwise the first candidate that exists and has lo/hi cost columns is used.
    """
    if explicit is not None:
        paths = [Path(explicit)]
    else:
        paths = candidate_paths()
    for p in paths:
        if not p.is_file():
            continue
        try:
            df = pd.read_csv(p)
        except Exception:
            continue
        if _usable(df):
            return df, p
    return None, None


def _mid(lo, hi):
    lo = pd.to_numeric(lo, errors="coerce")
    hi = pd.to_numeric(hi, errors="coerce")
    return ((lo + hi) / 2.0).round(2)


def _bridge_id_column(df):
    for c in ("bridge_key", "bridge", "bdept"):
        if c in df.columns:
            return c
    return None


def _lookup_tables(cost_df):
    """Map structure number and bridge id to (cost_now, cost_if_wait, cost_of_waiting, priority)."""
    by_sn, by_br = {}, {}
    if cost_df is None or len(cost_df) == 0:
        return by_sn, by_br
    cn = _mid(cost_df["cost_now_lo"], cost_df["cost_now_hi"])
    cw = _mid(cost_df["cost_if_wait_lo"], cost_df["cost_if_wait_hi"])
    cow = (cw - cn).round(2)
    if "priority_score" in cost_df.columns:
        ps = pd.to_numeric(cost_df["priority_score"], errors="coerce")
    else:
        ps = pd.Series([float("nan")] * len(cost_df), index=cost_df.index)
    br_col = _bridge_id_column(cost_df)
    sn_col = "structure_number_008" if "structure_number_008" in cost_df.columns else None
    for i in cost_df.index:
        cost_now = cn.loc[i]
        cost_wait = cw.loc[i]
        waiting = cow.loc[i]
        score = ps.loc[i]
        has = pd.notna(cost_now) and pd.notna(cost_wait)
        payload = (
            float(cost_now) if has else float("nan"),
            float(cost_wait) if has else float("nan"),
            float(waiting) if has else float("nan"),
            float(score) if pd.notna(score) else float("nan"),
        )
        if sn_col is not None:
            sn = str(cost_df.at[i, sn_col]).strip()
            if sn and sn.lower() != "nan":
                by_sn.setdefault(sn, payload)
        if br_col is not None:
            br = str(cost_df.at[i, br_col]).strip()
            if br and br.lower() != "nan":
                by_br.setdefault(br, payload)
    return by_sn, by_br


def _cell_id(value) -> str:
    if value is None or (isinstance(value, float) and value != value):
        return ""
    try:
        if pd.isna(value):
            return ""
    except TypeError:
        pass
    return str(value).strip()


def attach_costs(frame, cost_df, id_col="structure_number_008", bridge_col="bridge"):
    """Add cost_now, cost_if_wait, cost_of_waiting. Does not change group or row order."""
    frame = frame.copy()
    for c in list(OUT_COLS) + ["_priority_score", "_has_cost", "priority_score"]:
        if c in frame.columns:
            frame = frame.drop(columns=[c])
    by_sn, by_br = _lookup_tables(cost_df)
    cost_now, cost_wait, waiting, scores, has = [], [], [], [], []
    for _, row in frame.iterrows():
        sn = _cell_id(row[id_col]) if id_col in frame.columns else ""
        br = _cell_id(row[bridge_col]) if bridge_col in frame.columns else ""
        payload = by_sn.get(sn) if sn else None
        if payload is None and br:
            payload = by_br.get(br)
        if payload is None or payload[0] != payload[0] or payload[1] != payload[1]:
            cost_now.append(float("nan"))
            cost_wait.append(float("nan"))
            waiting.append(float("nan"))
            scores.append(payload[3] if payload is not None else float("nan"))
            has.append(False)
            continue
        cost_now.append(payload[0])
        cost_wait.append(payload[1])
        waiting.append(payload[2])
        scores.append(payload[3])
        has.append(True)
    frame["cost_now"] = cost_now
    frame["cost_if_wait"] = cost_wait
    frame["cost_of_waiting"] = waiting
    frame["priority_score"] = scores
    frame["_priority_score"] = scores
    frame["_has_cost"] = has
    return frame


def _group_key(series):
    order = {g: i for i, g in enumerate(GROUP_ORDER)}
    return series.map(lambda g: order.get(g, len(order)))


def sort_within_groups(frame, bridge_col="bridge", extra_cols=()):
    """Group precedence, then cost of waiting. Drops helper columns; keeps OUT_COLS."""
    frame = frame.copy()
    if "_has_cost" not in frame.columns:
        frame["_has_cost"] = False
    frame["_g"] = _group_key(frame["group"]) if "group" in frame.columns else 0
    frame["_bridge"] = frame[bridge_col].map(_cell_id) if bridge_col in frame.columns else ""
    extras = [c for c in extra_cols if c in frame.columns]
    any_cost = bool(pd.Series(frame["_has_cost"]).astype(bool).any())
    if not any_cost:
        keys = ["_g", "_bridge", *extras]
        ascending = [True] * len(keys)
        out = frame.sort_values(keys, ascending=ascending, kind="mergesort")
    else:
        frame["_miss"] = ~pd.Series(frame["_has_cost"]).astype(bool).to_numpy()
        keys = ["_g", "_miss", "cost_of_waiting", "cost_if_wait", "_priority_score", "_bridge", *extras]
        ascending = [True, True, False, False, False, True] + [True] * len(extras)
        out = frame.sort_values(keys, ascending=ascending, kind="mergesort", na_position="last")
    drop = [c for c in ("_g", "_miss", "_has_cost", "_priority_score", "_bridge") if c in out.columns]
    return out.drop(columns=drop).reset_index(drop=True)


def display_source(path) -> str:
    if path is None:
        return ""
    try:
        return str(Path(path).resolve().relative_to(_repo_root()))
    except Exception:
        return str(path)


def sort_note(source, used_costs: bool) -> str:
    """One sentence for the workbook Summary sheet and the docs."""
    if not used_costs:
        if source is None:
            return ("Within each group, bridges are alphabetical by bridge ID. "
                    "No prediction-model cost file was found "
                    "(engine/prediction_models/out/rank_comparison.csv or priority_inputs.csv), "
                    "so cost of waiting is blank.")
        return (f"Within each group, bridges are alphabetical by bridge ID. "
                f"Cost file {display_source(source)} had no usable cost for these bridges.")
    return (f"Within each group, bridges are ordered by cost of waiting "
            f"(cost if wait minus cost now, midpoints of the prediction model's low/high estimates) descending, "
            f"then cost if wait descending, then priority score descending, then bridge ID. "
            f"Bridges with no cost go last in the group, by priority score. "
            f"Source: {display_source(source)}. These figures are planning assumptions, separate from bid prices.")


def order_frames(bg, ac=None, cost_path=None):
    """Attach costs, sort bridges (and actions, if given). Returns bg, ac, source, used_costs.

    ac row order follows the same bridge order, then action_id. Cost columns stay on
    bridges only; actions keep their existing columns.
    """
    raw, source = load_cost_frame(cost_path)
    bg_ann = attach_costs(bg, raw)
    used = bool(pd.Series(bg_ann["_has_cost"]).astype(bool).any()) if len(bg_ann) else False
    bg_sorted = sort_within_groups(bg_ann, "bridge")
    ac_sorted = None
    if ac is not None:
        ac_ann = attach_costs(ac, raw)
        # Alphabetical fallback is about the bridges in this run, not a stray action row.
        if not used:
            ac_ann = ac_ann.copy()
            ac_ann["_has_cost"] = False
        ac_sorted = sort_within_groups(ac_ann, "bridge", extra_cols=("action_id",))
        ac_sorted = ac_sorted.drop(columns=[c for c in list(OUT_COLS) + ["priority_score"] if c in ac_sorted.columns])
    return bg_sorted, ac_sorted, source, used


def as_number(value):
    """Excel/JSON number, or None when the cost is missing."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        return value
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    if x != x:
        return None
    if abs(x - round(x)) < 1e-6:
        return int(round(x))
    return x
