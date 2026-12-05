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
from pathlib import Path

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

SAMPLE = UI / "sample" / "bridges.sample.json"
GROUPS = ["act", "contract", "verify", "plan", "none", "noreport"]
app = FastAPI(title="Bridge Triage Desk")
_cache = {"key": None, "data": None}
_xlsx_cache = {"key": None, "data": None, "source": None}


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
    return {"mode": c.get("mode", "mock"), "webhook_url": c.get("webhook_url", ""), "webhook_key": c.get("webhook_key", "")}


def load_bridges() -> dict:
    """Real file wins; sample is the fallback. Re-read whenever the file changes (B1 re-runs rules.py)."""
    real = dl.bridges_path()
    path, source = (real, "engine") if real.exists() else (SAMPLE, "sample")
    key = (str(path), path.stat().st_mtime_ns)
    if _cache["key"] != key:
        raw = json.loads(path.read_text())
        by_sn = {}
        for b in raw:
            b = {k: v for k, v in b.items() if k != "_sample"}
            b.setdefault("suggested_action", dl.suggested_action(b))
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


@app.get("/api/replies/{bdept}")
def api_replies(bdept: str):
    """Contractor replies from engine/output/replies/<bdept>.json: [{firm, received, amount, note}]
    (a {"replies": [...]} wrapper is accepted). Optional "responsible": false drops a quote from the
    lowest-quote highlight. Missing file = no replies yet."""
    p = REPLIES_DIR / f"{bdept}.json"
    if not p.exists():
        return {"replies": [], "source": None}
    data = json.loads(p.read_text(encoding="utf-8"))
    data = data.get("replies", []) if isinstance(data, dict) else data
    ok = [r for r in data if isinstance(r.get("amount"), (int, float)) and r.get("responsible", True) is not False]
    low = min((r["amount"] for r in ok), default=None)
    for r in data:
        r["lowest"] = low is not None and r in ok and r["amount"] == low
    return {"replies": data, "source": str(p.relative_to(REPO))}


@app.get("/api/config")
def api_config():
    c = config()
    src = load_bridges()["source"]
    xsrc = "b2" if REVIEW_XLSX.exists() else ("fallback-sample" if src == "sample" else "fallback-engine")
    return {"review_xlsx": True, "review_xlsx_source": xsrc, "mode": c["mode"],
            "webhook_configured": bool(c["webhook_url"]), "source": src,
            "decision_log": str(dl.log_path().relative_to(REPO)) if dl.log_path().is_relative_to(REPO) else str(dl.log_path())}


class DecisionIn(BaseModel):
    who: str
    bridge: str  # structure_number
    decision: str
    edited: dict | None = None
    note: str = ""
    email_draft: dict | None = None  # {to, subject, body} from the panel; saved on Approve/Edit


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
        email_draft = {k: (d.email_draft.get(k) or "") for k in ("to", "subject", "body")}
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
                base.update(to=saved.get("to") or "", subject=saved.get("subject") or "",
                            body=saved.get("body") or "", source="decision_log")
                return base
    return drafts.draft_for(b)


app.mount("/design", StaticFiles(directory=UI / "design"), name="design")
app.mount("/static", StaticFiles(directory=UI / "static"), name="static")


@app.get("/")
def index():
    html = (UI / "static" / "index.html").read_text(encoding="utf-8")
    v = asset_version()
    for name in ("style.css", "map.js", "app.js"):
        html = html.replace(f"/static/{name}", f"/static/{name}?v={v}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8787")))
