"""Chat inbox: where the Inspector posts answers to questions asked in the page's Grok Bot bubble.

  POST /api/inbox/answer/{answer_id}   body {"answer": "..."}, header X-Bot-Key (same key as bot_inbox)
                                       -> engine/output/answers/<answer_id>.json

bot_hook._ask_webhook triggers the "Answer a question from the page" routine with an answer_id,
then waits for that file to appear and returns the answer to the page.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request

REPO = Path(__file__).resolve().parents[2]
ANSWERS = REPO / "engine" / "output" / "answers"
CONFIG = REPO / "ui" / "config.json"

router = APIRouter()


def _key() -> str:
    k = os.environ.get("BOT_INBOX_KEY", "")
    if k:
        return k
    try:
        return json.loads(CONFIG.read_text()).get("bot_inbox_key", "") or ""
    except Exception:
        return ""


@router.post("/api/inbox/answer/{answer_id}")
async def inbox_answer(answer_id: str, request: Request, x_bot_key: str | None = Header(default=None)):
    k = _key()
    if not k:
        raise HTTPException(503, "bot inbox key not configured")
    if not x_bot_key or not secrets.compare_digest(x_bot_key, k):
        raise HTTPException(401, "bad or missing X-Bot-Key")
    if not re.fullmatch(r"[a-f0-9]{8,32}", answer_id):
        raise HTTPException(422, "bad answer_id")
    try:
        d = await request.json()
    except Exception:
        raise HTTPException(400, "body must be JSON")
    if not isinstance(d, dict) or not isinstance(d.get("answer"), str) or not d["answer"].strip():
        raise HTTPException(422, 'expected {"answer": "..."}')
    ANSWERS.mkdir(parents=True, exist_ok=True)
    (ANSWERS / f"{answer_id}.json").write_text(json.dumps(
        {"answer": d["answer"].strip()[:4000], "received": time.strftime("%Y-%m-%dT%H:%M:%S")}))
    return {"status": "accepted", "answer_id": answer_id}
