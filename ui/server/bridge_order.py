"""Within-group order for the desk list. Same rules as engine/triage_desk/cost_order.py.

Group order is the caller's list (the UI chips). This module does not assign groups
and does not read the prediction model. It uses cost_now, cost_if_wait,
cost_of_waiting, and optional priority_score already stored on each bridge.
If those midpoints are missing but lo/hi pairs are present, the midpoint is
(lo + hi) / 2. A cost of 0 is a real value. Missing costs sort last in the group.
If no bridge in the universe has a usable cost, order inside the group is bridge ID.
"""
from __future__ import annotations


def _num(value):
    if value is None or value == "":
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    if x != x:
        return None
    return x


def _mid(bridge, lo_key, hi_key):
    lo, hi = _num(bridge.get(lo_key)), _num(bridge.get(hi_key))
    if lo is None or hi is None:
        return None
    return (lo + hi) / 2.0


def waiting_parts(bridge):
    """Return has_cost, cost_now, cost_if_wait, cost_of_waiting, priority_score."""
    now = _num(bridge.get("cost_now"))
    wait = _num(bridge.get("cost_if_wait"))
    cow = _num(bridge.get("cost_of_waiting"))
    if now is None or wait is None:
        now_m = _mid(bridge, "cost_now_lo", "cost_now_hi")
        wait_m = _mid(bridge, "cost_if_wait_lo", "cost_if_wait_hi")
        if now_m is not None and wait_m is not None:
            now, wait = now_m, wait_m
            cow = wait - now
    if cow is None and now is not None and wait is not None:
        cow = wait - now
    has = now is not None and wait is not None and cow is not None
    return has, now, wait, cow, _num(bridge.get("priority_score"))


def any_waiting_cost(bridges) -> bool:
    return any(waiting_parts(b)[0] for b in bridges)


def _id_key(bridge):
    return (str(bridge.get("bdept") or ""), str(bridge.get("structure_number") or ""))


def sort_bridges(bridges, groups, universe=None):
    """Return a new list. `groups` is the chip order; unknown groups go last.

    `universe` is the full loaded set for the alphabetical fallback. A filtered
    view still uses priority order when some other bridge has a cost.
    """
    use_cost = any_waiting_cost(bridges if universe is None else universe)

    def key(bridge):
        g = bridge.get("group")
        try:
            gi = groups.index(g)
        except ValueError:
            gi = len(groups)
        bdept, sn = _id_key(bridge)
        if not use_cost:
            return (gi, 0, 0, 0, 0, 0, 0, bdept, sn)
        has, _now, wait, cow, ps = waiting_parts(bridge)
        if not has:
            return (gi, 1, 0, 0, 0, 0 if ps is not None else 1, -(ps or 0), bdept, sn)
        return (gi, 0, -cow, -wait, 0 if ps is not None else 1, -(ps or 0), 0, bdept, sn)

    return sorted(bridges, key=key)
