"""Simple hourly budget for actions that spend Grok Bot credits (report uploads, non-instant chat).

The public site can't let anyone drain the team's credits. Each bot trigger is recorded; once the
limit for the last hour is reached, callers get a polite "demo limit" message instead of a bot run.
Limit from ui/config.json "bot_runs_per_hour" (default 10). File-based so it survives restarts;
the file is engine/output/bot_budget.json unless env BOT_BUDGET_PATH names another.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_LOG = REPO / "engine" / "output" / "bot_budget.json"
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
    log = Path(os.environ.get("BOT_BUDGET_PATH") or DEFAULT_LOG)
    with _lock:
        try:
            runs = [r for r in json.loads(log.read_text()) if now - r["t"] < 3600]
        except Exception:
            runs = []
        limit = _limit()
        if len(runs) >= limit:
            return False, 0
        runs.append({"t": now, "kind": kind})
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps(runs))
        return True, limit - len(runs)
