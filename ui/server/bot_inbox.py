"""Bot inbox: endpoints the Grok Bots call to deliver their results.

  POST /api/inbox/inspector            Inspector JSON (one report or a list) -> saved to
                                       data/parsed/inspector/, then bots/ingest_inspector.py --run
                                       rebuilds bridges.json in the background. The page picks it up.
  POST /api/inbox/clerk/{structure}    Clerk draft {"to","subject","body"} -> engine/output/clerk_drafts/
  POST /api/inbox/replies/{bdept}      Contractor quote/reply (one object or a list) appended to
                                       engine/output/replies/<bdept>.json. Same shape as the UI:
                                       {"firm","amount", optional "note","received","source"}.
  GET  /api/inbox/status               last 50 deliveries (processing / done / failed)

Every POST needs header  X-Bot-Key: <key>. The key lives only in ui/config.json ("bot_inbox_key",
git-ignored) or the BOT_INBOX_KEY environment variable. Never commit it.
Nothing here sends anything outward; bots deliver drafts and data, an engineer still approves in the page.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request

REPO = Path(__file__).resolve().parents[2]
INBOX = REPO / "data" / "parsed" / "inspector"
DRAFTS = REPO / "engine" / "output" / "clerk_drafts"
STATUS = REPO / "engine" / "output" / "bot_inbox_status.json"
CONFIG = REPO / "ui" / "config.json"

router = APIRouter()
_status_lock = threading.Lock()
_run_lock = threading.Lock()  # one engine rebuild at a time


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _key() -> str:
    k = os.environ.get("BOT_INBOX_KEY", "")
    if k:
        return k
    try:
        return json.loads(CONFIG.read_text()).get("bot_inbox_key", "") or ""
    except Exception:
        return ""


def _check(x_bot_key: str | None) -> None:
    k = _key()
    if not k:
        raise HTTPException(503, "bot inbox key not configured (ui/config.json: bot_inbox_key)")
    if not x_bot_key or not secrets.compare_digest(x_bot_key, k):
        raise HTTPException(401, "bad or missing X-Bot-Key")


def _status(entry: dict) -> None:
    with _status_lock:
        try:
            data = json.loads(STATUS.read_text())
        except Exception:
            data = []
        data = [e for e in data if e.get("id") != entry["id"]] + [entry]
        STATUS.parent.mkdir(parents=True, exist_ok=True)
        STATUS.write_text(json.dumps(data[-50:], indent=1))


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)[:120]


def _val(x):
    return (x.get("value") if isinstance(x, dict) else x) or ""


def _run_ingest(path: Path, entry: dict) -> None:
    with _run_lock:
        t0 = time.time()
        try:
            r = subprocess.run(
                [sys.executable, str(REPO / "bots" / "ingest_inspector.py"), str(path), "--run"],
                cwd=REPO, capture_output=True, text=True, timeout=900)
            ok, log = r.returncode == 0, (r.stdout + r.stderr)[-2000:]
        except Exception as e:  # timeout or crash: report, don't kill the server
            ok, log = False, repr(e)
        _status({**entry, "state": "done" if ok else "failed", "seconds": round(time.time() - t0, 1),
                 "finished": _now(), "log": log})


@router.post("/api/inbox/inspector")
async def inbox_inspector(request: Request, x_bot_key: str | None = Header(default=None)):
    _check(x_bot_key)
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "body must be JSON")
    objs = data if isinstance(data, list) else [data]
    if not objs or not isinstance(objs[0], dict):
        raise HTTPException(422, "expected an Inspector report object or a list of them")
    bdept, date = _val(objs[0].get("bdept")), _val(objs[0].get("inspection_date"))
    if not bdept or not date:
        raise HTTPException(422, "missing bdept or inspection_date")
    entry_id = _safe(f"{bdept}_{date}_{int(time.time())}")
    INBOX.mkdir(parents=True, exist_ok=True)
    path = INBOX / f"{entry_id}.json"
    path.write_text(json.dumps(data, indent=1))
    entry = {"id": entry_id, "kind": "inspector", "bdept": bdept, "date": date,
             "reports": len(objs), "state": "processing", "received": _now()}
    _status(entry)
    threading.Thread(target=_run_ingest, args=(path, entry), daemon=True).start()
    return {"status": "accepted", "id": entry_id, "bdept": bdept, "date": date,
            "note": "engine rebuild started; check /api/inbox/status"}


@router.post("/api/inbox/clerk/{structure_number}")
async def inbox_clerk(structure_number: str, request: Request, x_bot_key: str | None = Header(default=None)):
    _check(x_bot_key)
    sn = re.sub(r"[^A-Z0-9]", "", structure_number.upper())
    if len(sn) != 15:
        raise HTTPException(422, "structure_number must be the 15-character NBI Item 8, e.g. A130240EFMUNNBI")
    try:
        d = await request.json()
    except Exception:
        raise HTTPException(400, "body must be JSON")
    if not isinstance(d, dict) or not all(isinstance(d.get(k), str) for k in ("subject", "body")):
        raise HTTPException(422, 'expected {"to": "", "subject": "...", "body": "..."}')
    draft = {"to": d.get("to", "") or "", "subject": d["subject"], "body": d["body"]}
    DRAFTS.mkdir(parents=True, exist_ok=True)
    (DRAFTS / f"{sn}.json").write_text(json.dumps(draft, indent=1))
    entry = {"id": _safe(f"clerk_{sn}_{int(time.time())}"), "kind": "clerk", "structure_number": sn,
             "state": "done", "received": _now()}
    _status(entry)
    return {"status": "accepted", "structure_number": sn}


REPLIES = REPO / "engine" / "output" / "replies"


def _bdept_safe(bdept: str) -> str:
    safe = "".join(ch for ch in (bdept or "") if ch.isalnum() or ch in "-_.")
    if not safe or safe != bdept:
        raise HTTPException(400, "bad bridge id")
    return safe


@router.post("/api/inbox/replies/{bdept}")
async def inbox_replies(bdept: str, request: Request, x_bot_key: str | None = Header(default=None)):
    """Append contractor replies from the email/Clerk bot whenever a quote arrives."""
    _check(x_bot_key)
    safe = _bdept_safe(bdept)
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "body must be JSON")
    items = data if isinstance(data, list) else [data]
    if not items or not all(isinstance(x, dict) for x in items):
        raise HTTPException(422, 'expected {"firm","amount"} or a list of those')
    path = REPLIES / f"{safe}.json"
    rows, sample_flag = [], False
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        sample_flag = bool(raw.get("sample")) if isinstance(raw, dict) else False
        rows = raw.get("replies", []) if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            rows = []
    added = []
    for d in items:
        firm = str(d.get("firm") or "").strip()
        if not firm:
            raise HTTPException(422, "firm is required")
        try:
            amount = float(d["amount"])
        except Exception:
            raise HTTPException(422, "amount must be a number")
        if amount < 0:
            raise HTTPException(422, "amount must be 0 or greater")
        entry = {
            "firm": firm,
            "amount": amount,
            "note": str(d.get("note") or "").strip(),
            "received": d.get("received") or _now(),
            "source": d.get("source") or "inbox",
        }
        rows.append(entry)
        added.append(entry)
    payload = {"replies": rows}
    if sample_flag:
        payload["sample"] = True
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + chr(10), encoding="utf-8")
    entry = {"id": _safe(f"replies_{safe}_{int(time.time())}"), "kind": "replies", "bdept": safe,
             "added": len(added), "state": "done", "received": _now()}
    _status(entry)
    return {"status": "accepted", "bdept": safe, "added": len(added), "total": len(rows)}


@router.get("/api/inbox/status")
def inbox_status():
    try:
        return json.loads(STATUS.read_text())
    except Exception:
        return []
