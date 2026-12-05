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


def _money(v):
    try:
        return f"${float(v):,.0f}"
    except Exception:
        return None


PATH_TEXT = {
    "under_10k_sound_business_practices": "under $10,000: sound business practices (periodic quotes, keep a record)",
    "10k_50k_three_written_quotes": "$10,000 to $50,000: a written scope of work and at least three written quotes",
    "over_50k_advertised_sealed_bid": "over $50,000: an advertised public sealed bid",
}


def quick_answer(question: str, context: dict):
    """Instant answers for common questions, built only from the selected bridge's record. None = ask Grok Bot."""
    b = (context or {}).get("selected_bridge") or {}
    if not b:
        return None
    q = (question or "").lower()
    name = f"{b.get('bdept', 'This bridge')} ({b.get('town', '')})".strip()
    reasons = [r for r in (b.get("reasons") or []) if r]
    if any(w in q for w in ("why", "reason", "group", "category", "priority", "act now", "flag")):
        if reasons:
            return f"{name} is in this group because: " + " ".join(reasons[:3])
    if any(w in q for w in ("cost", "price", "how much", "estimate", "$")):
        m = _money(b.get("est_cost"))
        if m:
            return f"Estimated cost for {name}: about {m}, from MassDOT bid prices. This is an estimate for planning, not a quote."
        return f"There's no price yet for {name}: no MassDOT bid pay item matches this repair, and the system never invents prices."
    if any(w in q for w in ("hire", "bid", "procure", "buying", "contract", "quote")):
        bp = PATH_TEXT.get(b.get("buying_path") or "")
        if bp:
            return f"How we can hire for {name}: {bp}. Prevailing wage applies to all public construction."
    if any(w in q for w in ("when", "start", "timeline", "schedule", "how long")):
        if b.get("earliest_start"):
            return (f"Earliest start for {name}: {b['earliest_start']}, based on crew and contractor availability "
                    "and the winter limits on deck and joint work. It's an availability date, not a safety clearance.")
    if any(w in q for w in ("next", "what should", "what do", "action", "recommend")):
        sa = b.get("suggested_action")
        if sa:
            return f"Suggested next step for {name}: {sa}. An engineer approves or changes it in the review panel."
    return None


def _slim(context: dict) -> dict:
    """Send the bot only what it needs: the selected bridge and where the data came from."""
    c = context or {}
    return {"selected_bridge": c.get("selected_bridge"), "data_source": c.get("data_source")}


def ask_via_routine(question: str, context: dict, cfg: dict, not_connected_exc) -> dict:
    fast = quick_answer(question, context)
    if fast:
        return {"answer": fast + "\n\n(Answered instantly from the bridge record. Ask anything else for Grok Bot.)",
                "mock": False, "bot": "bridge record"}
    context = _slim(context)
    import importlib.util as _u
    _s = _u.spec_from_file_location("bot_budget", Path(__file__).with_name("bot_budget.py"))
    _bb = _u.module_from_spec(_s); _s.loader.exec_module(_bb)
    allowed, _left = _bb.try_spend("chat")
    if not allowed:
        return {"answer": "The demo's hourly Grok Bot limit is reached. Common questions (why this group, cost, "
                          "how we hire, when work starts, what's next) are still answered instantly.",
                "mock": False, "bot": "limit"}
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
