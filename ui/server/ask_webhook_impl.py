"""Real Grok Bot answer for the page's chat bubble (used by bot_hook._ask_webhook).

Triggers the Inspector's "Answer a question from the page" routine with the question, the screen
context and a random answer_id, then waits for the answer to arrive at /api/inbox/answer/<answer_id>
(see chat_inbox.py). Runs in FastAPI's worker thread (api_ask is a plain def), so waiting doesn't
block the rest of the site.
"""
from __future__ import annotations

import json
import time
import urllib.request
import uuid
from pathlib import Path

ANSWERS = Path(__file__).resolve().parents[2] / "engine" / "output" / "answers"


def ask_via_routine(question: str, context: dict, cfg: dict, not_connected_exc) -> dict:
    url, key = cfg.get("webhook_url", ""), cfg.get("webhook_key", "")
    if not url or not key:
        raise not_connected_exc("webhook_url / webhook_key missing in ui/config.json")
    answer_id = uuid.uuid4().hex[:16]
    body = json.dumps({"question": question, "context": context or {}, "answer_id": answer_id},
                      default=str).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:
        raise not_connected_exc(f"could not reach Grok Bot: {e!r}")
    path = ANSWERS / f"{answer_id}.json"
    deadline = time.time() + float(cfg.get("webhook_wait_seconds", 150))
    while time.time() < deadline:
        if path.exists():
            try:
                return {"answer": json.loads(path.read_text())["answer"], "mock": False,
                        "bot": "Inspector (Grok Bot)", "answer_id": answer_id}
            except Exception:
                pass
        time.sleep(2)
    return {"answer": "Grok Bot is still working on this question. Ask again in a minute, "
                      "or check the Inspector's chat.", "mock": False, "pending": True, "answer_id": answer_id}
