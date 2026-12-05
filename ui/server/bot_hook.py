"""Grok Bot chat hook. MOCK ONLY for now.

config.json "mode":
  "mock"    (default) canned answer built from the screen context sent by the page.
  "webhook" NOT BUILT YET. `ask()` raises BotNotConnected and the API answers 501.

TODO(next step): implement `_ask_webhook` here. The server (never the browser) will POST
  {"action": "ask", "question": ..., "context": <screen context>} to config.webhook_url with headers
  `Authorization: Bearer <webhook_key>` and `X-Automation-Key: <webhook_key>`, then the bot writes its
  answer to a file the server polls. The key goes in ui/config.json (git-ignored), never in the repo.
"""


class BotNotConnected(Exception):
    pass


def ask(question: str, context: dict, cfg: dict) -> dict:
    if cfg.get("mode") == "webhook":
        return _ask_webhook(question, context, cfg)
    return {"answer": _mock_answer(context or {}), "mock": True}


def _ask_webhook(question, context, cfg):
    import importlib.util as _u, pathlib as _p
    sp = _u.spec_from_file_location("ask_webhook_impl", _p.Path(__file__).with_name("ask_webhook_impl.py"))
    m = _u.module_from_spec(sp); sp.loader.exec_module(m)
    return m.ask_via_routine(question, context, cfg, BotNotConnected)



def _mock_answer(ctx: dict) -> str:
    b = ctx.get("selected_bridge")
    if not b:
        return (f"[MOCK] No bridge is selected. {ctx.get('visible_count', 0)} bridges are in the list "
                f"(filter: {', '.join(ctx.get('active_groups', [])) or 'none'}). Click a pin or a row and ask again.")
    nb, rp = b.get("nbi_ratings") or {}, b.get("report_ratings")
    t = f"[MOCK] {b['bdept']} ({b['town']}) is in group '{b['group']}'. "
    if b.get("reasons"):
        t += "Why: " + "; ".join(b["reasons"][:3]) + ". "
    t += f"NBI deck/super/sub {nb.get('deck')}/{nb.get('super')}/{nb.get('sub')}"
    if rp:
        t += f"; newest report {rp.get('deck')}/{rp.get('super')}/{rp.get('sub')} ({rp.get('date')})"
    t += ". "
    t += ("No price yet. " if b.get("est_cost") is None else f"Estimated cost ${b['est_cost']:,.0f} ({b.get('buying_path')}). ")
    if ctx.get("data_source") == "sample":
        t += "Data is SAMPLE data. "
    return t + "This is a canned answer: the real Grok Bot is not connected yet."
