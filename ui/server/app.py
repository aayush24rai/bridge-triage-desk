"""Bridge Triage Desk UI server. Run from the repo root or anywhere:

    python ui/server/app.py            # http://localhost:8787

Reads engine/output/bridges.json (B1/B2's file) if it exists, else ui/sample/bridges.sample.json
(the page then shows a SAMPLE DATA banner). Approve / Edit / Reject go through engine/decision_log.py,
the same writer the Excel import uses, into engine/output/decision_log.csv.
"""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

UI = Path(__file__).resolve().parents[1]
REPO = UI.parent
sys.path.insert(0, str(REPO / "engine"))
sys.path.insert(0, str(Path(__file__).parent))
import bot_hook  # noqa: E402
import decision_log as dl  # noqa: E402
import email_draft as drafts  # noqa: E402
import review_xlsx as xlsx  # noqa: E402
import sources  # noqa: E402
import nbi_enrich  # noqa: E402

SAMPLE = UI / "sample" / "bridges.sample.json"
GROUPS = ["act", "contract", "verify", "plan", "none", "noreport"]
app = FastAPI(title="Bridge Triage Desk")
_cache = {"key": None, "data": None}
_xlsx_cache = {"key": None, "data": None, "source": None}
ET = ZoneInfo("America/New_York")
SAMPLE_REPLIES = UI / "sample" / "replies"


def asset_version() -> str:
    """Short git sha for cache-busting static URLs; file mtime if git is unavailable."""
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO, text=True, stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        pth = UI / "static" / "map.js"
        return str(int(pth.stat().st_mtime)) if pth.exists() else "1"


@app.middleware("http")
async def no_cache_ui(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static"):
        response.headers["Cache-Control"] = "no-cache"
    return response



def config() -> dict:
    p = UI / "config.json"
    c = json.loads(p.read_text()) if p.exists() else {}
    return {"mode": c.get("mode", "mock"), "webhook_url": c.get("webhook_url", ""), "webhook_key": c.get("webhook_key", ""), "to_email": (c.get("to_email") or c.get("engineer_email") or c.get("district_email") or "").strip()}


def load_bridges() -> dict:
    """Real file wins; sample is the fallback. Re-read whenever the file changes (B1 re-runs rules.py)."""
    real = dl.bridges_path()
    path, source = (real, "engine") if real.exists() else (SAMPLE, "sample")
    key = (str(path), path.stat().st_mtime_ns)
    if _cache["key"] != key:
        raw = json.loads(path.read_text())
        by_sn = {}
        bridges = []
        for b in raw:
            b = {k: v for k, v in b.items() if k != "_sample"}
            b.setdefault("suggested_action", dl.suggested_action(b))
            bridges.append(b)
        nbi_enrich.enrich_bridges(bridges)
        for b in bridges:
            by_sn[b["structure_number"]] = b
        _cache.update(key=key, data={"source": source, "path": str(path.relative_to(REPO)), "by_sn": by_sn})
    return _cache["data"]


@app.get("/api/bridges")
def api_bridges():
    d = load_bridges()
    bridges = list(d["by_sn"].values())
    bridges.sort(key=lambda b: (GROUPS.index(b["group"]) if b["group"] in GROUPS else 99, b["bdept"]))
    return {"source": d["source"], "path": d["path"], "count": len(bridges), "bridges": bridges,
            "latest_decisions": dl.latest_decisions()}


REVIEW_XLSX = dl.OUTPUT_DIR / "review.xlsx"
REPLIES_DIR = dl.OUTPUT_DIR / "replies"
PROFILES = UI / "data" / "contractor_profiles.json"


def fallback_review() -> dict:
    """Generate (and cache) a review.xlsx from the current bridges file. Never writes B2's path."""
    d = load_bridges()
    key = _cache["key"]
    if _xlsx_cache["key"] != key:
        bridges = list(d["by_sn"].values())
        bridges.sort(key=lambda b: (GROUPS.index(b["group"]) if b["group"] in GROUPS else 99, b["bdept"]))
        _xlsx_cache.update(key=key, source=d["source"],
                           data=xlsx.build_review_xlsx(bridges, data_source=d["source"]))
    return _xlsx_cache


@app.get("/files/review.xlsx")
def file_review_xlsx():
    if REVIEW_XLSX.exists():
        return FileResponse(
            REVIEW_XLSX, filename="review.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    bundle = fallback_review()
    fname = "review-SAMPLE.xlsx" if bundle["source"] == "sample" else "review.xlsx"
    return Response(
        content=bundle["data"],
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/files/decision_log.csv")
def file_decision_log():
    return FileResponse(dl.ensure_log(), filename="decision_log.csv", media_type="text/csv; charset=utf-8")


def _markdown(path: Path, name: str):
    if not path.is_file():
        raise HTTPException(404, f"{name} not found")
    return FileResponse(path, filename=name, media_type="text/plain; charset=utf-8")


@app.get("/files/CONTEXT.md")
def file_context_md():
    return _markdown(REPO / "engine" / "CONTEXT.md", "CONTEXT.md")


@app.get("/files/DESIGN_NOTES.md")
def file_design_notes():
    return _markdown(UI / "DESIGN_NOTES.md", "DESIGN_NOTES.md")


@app.get("/files/SOURCES.md")
def file_sources_md():
    return _markdown(UI / "data" / "SOURCES.md", "SOURCES.md")


@app.get("/files/parsed/{filename}")
def file_parsed(filename: str):
    name = sources.safe_filename(filename)
    if not name or name not in sources.PARSED_ALLOW:
        raise HTTPException(404, "unknown parsed file")
    path = sources.PARSED / name
    if not path.is_file():
        raise HTTPException(404, "file not found")
    mt = "application/json" if name.endswith(".json") else "text/csv; charset=utf-8"
    return FileResponse(path, filename=name, media_type=mt)


@app.get("/files/source/{filename}")
def file_source(filename: str, page: str | None = None):
    name = sources.safe_filename(filename)
    if not name:
        raise HTTPException(404, "bad filename")
    pdf = sources.find_pdf(name)
    if pdf:
        return FileResponse(
            pdf, filename=name, media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{name}"'},
        )
    extra = sources.evidence_names(load_bridges()["by_sn"].values())
    if not sources.known_source(name, extra):
        raise HTTPException(404, f"no source on file for {name}")
    return HTMLResponse(sources.extract_html(name, page=page))


@app.get("/api/review-row/{bdept}")
def api_review_row(bdept: str):
    """Row number of this Bridge ID in the served review.xlsx (1 = header), or null when absent."""
    if REVIEW_XLSX.exists():
        try:
            row = xlsx.find_row(REVIEW_XLSX, bdept)
        except Exception:
            row = None
        return {"exists": True, "source": "b2", "row": row}
    try:
        row = xlsx.find_row_in_bytes(fallback_review()["data"], bdept)
    except Exception:
        row = None
    return {"exists": True, "source": "fallback", "row": row}


@app.get("/api/review_sheet")
def api_review_sheet():
    """JSON preview of the same workbook /files/review.xlsx serves (B2 file, else generated fallback)."""
    if REVIEW_XLSX.exists():
        preview = xlsx.preview_workbook(REVIEW_XLSX)
        preview.update(source="b2", filename="review.xlsx")
        return preview
    bundle = fallback_review()
    preview = xlsx.preview_workbook(bundle["data"])
    fname = "review-SAMPLE.xlsx" if bundle["source"] == "sample" else "review.xlsx"
    preview.update(source="fallback", filename=fname, data_source=bundle["source"])
    return preview


def _replies_path(bdept: str) -> Path:
    safe = "".join(ch for ch in bdept if ch.isalnum() or ch in "-_.")
    if not safe or safe != bdept:
        raise HTTPException(400, "bad bridge id")
    return REPLIES_DIR / f"{safe}.json"


def _load_replies_file(bdept: str) -> tuple[list, str | None, bool]:
    """Prefer engine/output/replies/<bdept>.json; else the marked sample file."""
    real = _replies_path(bdept)
    sample = SAMPLE_REPLIES / f"{bdept}.json"
    def _rel(path: Path) -> str:
        try:
            return str(path.resolve().relative_to(REPO))
        except ValueError:
            return str(path)
    if real.exists():
        raw = json.loads(real.read_text(encoding="utf-8"))
        src = _rel(real)
    elif sample.exists():
        raw = json.loads(sample.read_text(encoding="utf-8"))
        src = _rel(sample)
    else:
        return [], None, False
    sample_flag = bool(raw.get("sample")) if isinstance(raw, dict) else False
    rows = raw.get("replies", []) if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        rows = []
    if any(isinstance(r, dict) and (r.get("sample") or r.get("source") == "sample") for r in rows):
        sample_flag = True
    return rows, src, sample_flag


def _annotate_replies(rows: list, est_cost=None) -> list:
    ok = [r for r in rows if isinstance(r.get("amount"), (int, float)) and r.get("responsible", True) is not False]
    low = min((r["amount"] for r in ok), default=None)
    out = []
    for r in rows:
        item = dict(r)
        item["lowest"] = low is not None and r in ok and r["amount"] == low
        if isinstance(item.get("amount"), (int, float)) and est_cost is not None:
            item["vs_estimate"] = item["amount"] - float(est_cost)
        else:
            item["vs_estimate"] = None
        out.append(item)
    out.sort(key=lambda r: (0, r["amount"]) if isinstance(r.get("amount"), (int, float)) else (1, 0))
    return out



def _bridge_by_bdept(bdept: str) -> dict | None:
    """A Bridge ID can appear more than once (different structure numbers). Prefer the
    actionable record with a cost, not a noreport sibling."""
    hits = [x for x in load_bridges()["by_sn"].values() if x.get("bdept") == bdept]
    if not hits:
        return None
    def score(b):
        g = b.get("group")
        return (
            0 if b.get("contract_needed") or g in ("act", "contract", "plan", "verify") else 1,
            0 if b.get("est_cost") is not None else 1,
        )
    hits.sort(key=score)
    return hits[0]


def _invited_for(b: dict) -> list[str]:
    try:
        d = drafts.draft_for(b)
        return list(d.get("selected") or [])
    except Exception:
        return []


@app.get("/api/replies/{bdept}")
def api_replies(bdept: str):
    """Contractor replies from engine/output/replies/<bdept>.json, else ui/sample/replies.
    Each item: {firm, received, amount, note, source}. Lowest responsible quote is flagged.
    invited is the draft shortlist (or suggested contractors)."""
    rows, src, sample_flag = _load_replies_file(bdept)
    b = _bridge_by_bdept(bdept)
    invited = _invited_for(b) if b else []
    for r in rows:
        if r.get("firm") and r["firm"] not in invited:
            invited.append(r["firm"])
    est = b.get("est_cost") if b else None
    return {
        "replies": _annotate_replies(rows, est),
        "source": src,
        "sample": sample_flag,
        "invited": invited,
        "est_cost": est,
        "replied": sum(1 for r in rows if isinstance(r.get("amount"), (int, float))),
        "invited_count": len(invited),
    }


class ReplyIn(BaseModel):
    firm: str
    amount: float
    note: str = ""


@app.post("/api/replies/{bdept}")
def api_add_reply(bdept: str, body: ReplyIn):
    """Append a manual reply to engine/output/replies/<bdept>.json (seeds from the sample file if needed)."""
    firm = (body.firm or "").strip()
    if not firm:
        raise HTTPException(400, "firm is required")
    if body.amount is None or body.amount < 0:
        raise HTTPException(400, "amount must be a number 0 or greater")
    b = _bridge_by_bdept(bdept)
    if not b:
        raise HTTPException(404, f"unknown bridge {bdept}")
    rows, src, sample_flag = _load_replies_file(bdept)
    entry = {
        "firm": firm,
        "received": datetime.now(ET).isoformat(timespec="seconds"),
        "amount": body.amount,
        "note": (body.note or "").strip(),
        "source": "manual",
    }
    rows = list(rows) + [entry]
    payload = {"replies": rows}
    if sample_flag:
        payload["sample"] = True
    path = _replies_path(bdept)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return api_replies(bdept)


@app.get("/api/config")
def api_config():
    c = config()
    src = load_bridges()["source"]
    xsrc = "b2" if REVIEW_XLSX.exists() else ("fallback-sample" if src == "sample" else "fallback-engine")
    return {"review_xlsx": True, "review_xlsx_source": xsrc, "mode": c["mode"],
            "webhook_configured": bool(c["webhook_url"]), "source": src,
            "to_email": drafts.default_to() or c.get("to_email") or "",
            "to_placeholder": drafts.TO_PLACEHOLDER,
            "decision_log": str(dl.log_path().relative_to(REPO)) if dl.log_path().is_relative_to(REPO) else str(dl.log_path())}


class DecisionIn(BaseModel):
    who: str
    bridge: str  # structure_number
    decision: str
    edited: dict | None = None
    note: str = ""
    email_draft: dict | None = None  # {to, cc, bcc, subject, body} from the panel; saved on Approve/Edit


@app.post("/api/decision")
def api_decision(d: DecisionIn):
    b = load_bridges()["by_sn"].get(d.bridge)
    if not b:
        raise HTTPException(404, f"unknown bridge {d.bridge}")
    dec = d.decision.strip().capitalize()
    if dec == "Withdrawn":
        last = dl.latest_row(d.bridge)
        if not last or last["decision"] == "Withdrawn":
            raise HTTPException(400, "nothing to undo (no current decision)")
        note = d.note.strip() or f"Withdraws the decision logged at {last['when']}"
        try:
            return dl.append_decision(d.who, d.bridge, "Withdrawn", original=dl.shown_original(b),
                                      note=note, source="ui", bdept=b["bdept"])
        except ValueError as e:
            raise HTTPException(400, str(e))
    edited = {k: v for k, v in (d.edited or {}).items() if v not in (None, "")}
    original = dl.shown_original(b)
    if dec == "Edit":
        # keep only fields that really differ from what was shown
        shown = {**original, "buying_path": b.get("buying_path"), "earliest_start": b.get("earliest_start"), "crew": b.get("crew")}
        edited = {k: v for k, v in edited.items() if str(v) != str(shown.get(k))}
        if not edited:
            raise HTTPException(400, "Edit needs at least one changed field")
    else:
        edited = {}
    if dec == "Reject" and not d.note.strip():
        raise HTTPException(400, "Reject needs a note (reason)")
    email_draft = None
    if dec in ("Approve", "Edit") and d.email_draft:
        email_draft = {k: (d.email_draft.get(k) or "") for k in ("to", "cc", "bcc", "subject", "body")}
        if not any(email_draft.values()):
            email_draft = None
    try:
        row = dl.append_decision(d.who, d.bridge, dec, original=original, edited=edited or None, note=d.note,
                                 source="ui", bdept=b["bdept"], email_draft=email_draft)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if dec == "Approve" and email_draft and drafts.needs_draft(b):
        drafts.write_approved_draft(b["bdept"], email_draft)
    return row


@app.get("/api/decisions")
def api_decisions(bridge: str | None = None):
    rows = dl.read_log()
    if bridge:
        rows = [r for r in rows if r["bridge"] == bridge]
    return {"columns": dl.COLUMNS, "rows": rows}


class AskIn(BaseModel):
    question: str
    context: dict = {}


@app.post("/api/ask")
def api_ask(a: AskIn):
    try:
        return bot_hook.ask(a.question, a.context, config())
    except bot_hook.BotNotConnected as e:
        return JSONResponse({"error": str(e)}, status_code=501)



@app.get("/api/contractors")
def api_contractors():
    """Public shortlist (names and addresses only; emails only if the CSV has real ones)."""
    prof = json.loads(PROFILES.read_text(encoding="utf-8")) if PROFILES.exists() else {}
    cons = drafts.load_contractors()
    for c in cons:
        c["profile"] = prof.get(c["name"])
    return {"contractors": cons, "to_placeholder": drafts.TO_PLACEHOLDER,
            "source": "ui/data/contractors.csv"}


class DraftPick(BaseModel):
    selected: list[str] = []



class ContractorEmailIn(BaseModel):
    name: str
    email: str


@app.post("/api/contractors/email")
def api_save_contractor_email(body: ContractorEmailIn):
    """Save a typed firm address to ui/data/contractor_emails.local.json (gitignored). Never invent one."""
    try:
        drafts.save_local_email(body.name, body.email)
    except ValueError as e:
        raise HTTPException(400, str(e))
    cons = drafts.load_contractors()
    firm = next((c for c in cons if c["name"] == body.name.strip()), None)
    return {"ok": True, "name": body.name.strip(), "email": firm["email"] if firm else body.email.strip(),
            "contractors": cons}


@app.post("/api/draft/email/{structure_number}")
def api_email_draft_custom(structure_number: str, pick: DraftPick):
    """Rebuild the template using the engineer's shortlist (still no LLM)."""
    b = load_bridges()["by_sn"].get(structure_number)
    if not b:
        raise HTTPException(404, f"unknown bridge {structure_number}")
    if not drafts.needs_draft(b):
        return {"show": False, "structure_number": structure_number}
    by = {c["name"]: c for c in drafts.load_contractors()}
    selected = [by[n] for n in pick.selected if n in by]
    return drafts.draft_for(b, selected=selected or None)


@app.get("/api/draft/email/{structure_number}")
def api_email_draft(structure_number: str, reset: bool = False):
    b = load_bridges()["by_sn"].get(structure_number)
    if not b:
        raise HTTPException(404, f"unknown bridge {structure_number}")
    if not drafts.needs_draft(b):
        return {"show": False, "structure_number": structure_number}
    # Prefer a previously approved/edited draft unless the engineer asks to reset the template.
    if not reset:
        last = dl.latest_decisions().get(structure_number) or {}
        raw = last.get("email_draft") or ""
        if raw:
            try:
                saved = json.loads(raw) if isinstance(raw, str) else raw
            except json.JSONDecodeError:
                saved = None
            if isinstance(saved, dict) and (saved.get("subject") or saved.get("body")):
                base = drafts.draft_for(b)
                base.update(to=saved.get("to") or "", cc=saved.get("cc") or "",
                            bcc=saved.get("bcc") or "", subject=saved.get("subject") or "",
                            body=saved.get("body") or "", source="decision_log")
                return base
    return drafts.draft_for(b)


app.mount("/design", StaticFiles(directory=UI / "design"), name="design")
app.mount("/static", StaticFiles(directory=UI / "static"), name="static")


@app.get("/")
def index():
    html = (UI / "static" / "index.html").read_text(encoding="utf-8")
    v = asset_version()
    for name in ("style.css", "map.js", "app.js", "upload.js", "timeline.js", "today.js"):
        html = html.replace(f"/static/{name}", f"/static/{name}?v={v}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


import importlib.util as _ilu, pathlib as _pl
_spec = _ilu.spec_from_file_location("bot_inbox", _pl.Path(__file__).with_name("bot_inbox.py"))
bot_inbox = _ilu.module_from_spec(_spec); _spec.loader.exec_module(bot_inbox)
app.include_router(bot_inbox.router)  # Grok Bot inbox

_spec2 = _ilu.spec_from_file_location("intake", _pl.Path(__file__).with_name("intake.py"))
intake = _ilu.module_from_spec(_spec2); _spec2.loader.exec_module(intake)
app.include_router(intake.router)  # page upload -> Inspector routine

_spec3 = _ilu.spec_from_file_location("chat_inbox", _pl.Path(__file__).with_name("chat_inbox.py"))
chat_inbox = _ilu.module_from_spec(_spec3); _spec3.loader.exec_module(chat_inbox)
app.include_router(chat_inbox.router)  # Grok Bot chat answers

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8787")))
