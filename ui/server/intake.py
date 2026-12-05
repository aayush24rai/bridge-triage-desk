"""Report intake: the page's upload button -> public PDF link -> Grok Bot Inspector routine.

  POST /api/intake                 body = the PDF bytes (Content-Type: application/pdf)
                                   -> saved to data/incoming/<id>.pdf, then the Inspector routine's
                                      webhook is called with {"report_url": "<public link>"}.
  GET  /files/incoming/{name}      serves the uploaded PDF so the Inspector can download it.

The Inspector then posts its extraction to /api/inbox/inspector (see bot_inbox.py); the page can poll
GET /api/inbox/status to show progress.

Settings in ui/config.json (git-ignored), never in the repo:
  "inspector_trigger_url": the routine's trigger URL
  "inspector_trigger_key": the routine's key (sent as Authorization: Bearer and X-Automation-Key)
  "public_base_url":       e.g. "https://bridges.sunandbean.com" (default)
Raw-body upload on purpose: no python-multipart dependency.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

import importlib.util as _ilu
_bs = _ilu.spec_from_file_location("bot_budget", Path(__file__).with_name("bot_budget.py"))
bot_budget = _ilu.module_from_spec(_bs); _bs.loader.exec_module(bot_budget)

REPO = Path(__file__).resolve().parents[2]
INCOMING = REPO / "data" / "incoming"
CONFIG = REPO / "ui" / "config.json"
STATUS = REPO / "engine" / "output" / "bot_inbox_status.json"
MAX_BYTES = 25 * 1024 * 1024

router = APIRouter()
_lock = threading.Lock()


def _cfg() -> dict:
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return {}


def _status(entry: dict) -> None:
    with _lock:
        try:
            data = json.loads(STATUS.read_text())
        except Exception:
            data = []
        data = [e for e in data if e.get("id") != entry["id"]] + [entry]
        STATUS.parent.mkdir(parents=True, exist_ok=True)
        STATUS.write_text(json.dumps(data[-50:], indent=1))


def _trigger(url: str, key: str, report_url: str) -> tuple[bool, str]:
    body = json.dumps({"report_url": report_url, "source": "triage-desk-upload"}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
        "X-Automation-Key": key,
    })
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return 200 <= r.status < 300, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read()[:200]!r}"
    except Exception as e:
        return False, repr(e)


@router.post("/api/intake")
async def intake(request: Request):
    data = await request.body()
    if not data:
        raise HTTPException(400, "send the PDF as the request body (Content-Type: application/pdf)")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "PDF too large (25 MB max)")
    if not data.startswith(b"%PDF"):
        raise HTTPException(415, "that file is not a PDF")
    name_hint = re.sub(r"[^A-Za-z0-9._-]", "_", request.headers.get("X-Filename", "report.pdf"))[:80]
    rid = f"{int(time.time())}_{name_hint.removesuffix('.pdf')}"
    INCOMING.mkdir(parents=True, exist_ok=True)
    (INCOMING / f"{rid}.pdf").write_bytes(data)
    cfg = _cfg()
    base = (cfg.get("public_base_url") or "https://bridges.sunandbean.com").rstrip("/")
    report_url = f"{base}/files/incoming/{rid}.pdf"
    url, key = cfg.get("inspector_trigger_url", ""), cfg.get("inspector_trigger_key", "")
    entry = {"id": f"intake_{rid}", "kind": "intake", "file": name_hint, "report_url": report_url,
             "received": time.strftime("%Y-%m-%dT%H:%M:%S")}
    if not url:
        _status({**entry, "state": "saved_no_trigger", "note": "inspector_trigger_url not set in ui/config.json"})
        return {"status": "saved", "report_url": report_url,
                "note": "Saved, but the Inspector trigger isn't configured; send the Inspector this link instead."}
    allowed, _left = bot_budget.try_spend("intake")
    if not allowed:
        _status({**entry, "state": "saved_demo_limit", "note": "hourly Grok Bot limit reached"})
        return {"status": "saved", "report_url": report_url,
                "note": "Saved. The demo's hourly Grok Bot limit is reached, so the Inspector wasn't started; try again later."}
    ok, detail = _trigger(url, key, report_url)
    _status({**entry, "state": "sent_to_inspector" if ok else "trigger_failed", "trigger": detail})
    if not ok:
        raise HTTPException(502, f"saved at {report_url}, but the Inspector trigger failed: {detail}")
    return {"status": "sent_to_inspector", "report_url": report_url,
            "note": "The Inspector is reading the report; watch /api/inbox/status."}


@router.get("/files/incoming/{name}")
def incoming_file(name: str):
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.pdf", name):
        raise HTTPException(404)
    p = INCOMING / name
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, media_type="application/pdf")
