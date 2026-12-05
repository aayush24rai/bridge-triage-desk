"""Simple hourly budget for actions that spend Grok Bot credits (report uploads, non-instant chat).

The public site can't let anyone drain the team's credits. Each bot trigger is recorded; once the
limit for the last hour is reached, callers get a polite "demo limit" message instead of a bot run.
Limit from ui/config.json "bot_runs_per_hour" (default 10). File-based so it survives restarts.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOG = REPO / "engine" / "output" / "bot_budget.json"
CONFIG = REPO / "ui" / "config.json"
_lock = threading.Lock()


def _limit() -> int:
    try:
        return int(json.loads(CONFIG.read_text()).get("bot_runs_per_hour", 10))
    except Exception:
        return 10


def try_spend(kind: str) -> tuple[bool, int]:
    """Record one bot run if under the hourly limit. Returns (allowed, runs_left_this_hour)."""
    now = time.time()
    with _lock:
        try:
            runs = [r for r in json.loads(LOG.read_text()) if now - r["t"] < 3600]
        except Exception:
            runs = []
        limit = _limit()
        if len(runs) >= limit:
            return False, 0
        runs.append({"t": now, "kind": kind})
        LOG.parent.mkdir(parents=True, exist_ok=True)
        LOG.write_text(json.dumps(runs))
        return True, limit - len(runs)
