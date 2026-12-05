"""Smoke tests for fallback review.xlsx, source routes, and Withdrawn decisions."""
from __future__ import annotations

import csv
import io
import json
import os
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "engine"))
sys.path.insert(0, str(Path(__file__).parent))

import decision_log as dl  # noqa: E402
import review_xlsx as xlsx  # noqa: E402
import sources  # noqa: E402

SAMPLE = REPO / "ui" / "sample" / "bridges.sample.json"


@pytest.fixture
def log_path(tmp_path, monkeypatch):
    p = tmp_path / "decision_log.csv"
    monkeypatch.setenv("DECISION_LOG_PATH", str(p))
    return p


def _bridges():
    raw = json.loads(SAMPLE.read_text())
    for b in raw:
        b.pop("_sample", None)
        b.setdefault("suggested_action", dl.suggested_action(b))
    return raw


def test_fallback_xlsx_columns_and_sample_mark():
    data = xlsx.build_review_xlsx(_bridges(), data_source="sample")
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames[0] == "review (SAMPLE)"
    assert "ABOUT" in wb.sheetnames
    ws = wb.worksheets[0]
    headers = [c.value for c in ws[1]]
    assert headers == xlsx.HEADERS
    # Decision dropdown lives on column J; cells start blank
    assert ws["J2"].value is None
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    assert rows, "expected actionable bridges"
    groups = {r[2] for r in rows}
    assert "none" not in groups and "noreport" not in groups
    # a known contract bridge is present, a noreport one is not
    bdepts = {r[0] for r in rows}
    assert "B-16-044" in bdepts
    about = wb["ABOUT"]["A1"].value
    assert "SAMPLE" in about
    # row lookup
    assert xlsx.find_row_in_bytes(data, "B-16-044") >= 2


def test_fallback_xlsx_import_compatible(log_path, tmp_path):
    bridges = _bridges()
    data = xlsx.build_review_xlsx(bridges, data_source="sample")
    path = tmp_path / "review.xlsx"
    path.write_bytes(data)
    # Fill one Decision so the import has something to do
    from openpyxl import load_workbook as lw
    wb = lw(path)
    ws = wb.worksheets[0]
    headers = [c.value for c in ws[1]]
    j = headers.index("Decision") + 1
    i = headers.index("Bridge ID") + 1
    target = None
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, i).value == "B-16-044":
            ws.cell(r, j).value = "Approve"
            target = r
            break
    assert target
    wb.save(path)
    res = dl.import_review_xlsx(path, who="Test Engineer", path=log_path, bridges=bridges)
    assert res["imported"] == 1
    latest = dl.latest_decisions(log_path)
    sn = next(b["structure_number"] for b in bridges if b["bdept"] == "B-16-044")
    assert latest[sn]["decision"] == "Approve"
    assert latest[sn]["source"] == "excel"
    # second import is a no-op
    res2 = dl.import_review_xlsx(path, who="Test Engineer", path=log_path, bridges=bridges)
    assert res2["imported"] == 0 and res2["skipped_duplicate"] == 1


def test_withdrawn_clears_latest_and_allows_reimport(log_path, tmp_path):
    bridges = _bridges()
    b = next(x for x in bridges if x["bdept"] == "B-16-044")
    row = dl.append_decision("Priya", b["structure_number"], "Approve",
                             original=dl.shown_original(b), source="ui", bdept=b["bdept"], path=log_path)
    assert dl.latest_decisions(log_path)[b["structure_number"]]["decision"] == "Approve"
    dl.append_decision("Priya", b["structure_number"], "Withdrawn",
                       original=dl.shown_original(b), source="ui", bdept=b["bdept"], path=log_path,
                       note=f"Withdraws the decision logged at {row['when']}")
    assert b["structure_number"] not in dl.latest_decisions(log_path)
    all_rows = dl.read_log(log_path)
    assert all_rows[-1]["decision"] == "Withdrawn"
    assert row["when"] in all_rows[-1]["note"]
    # Excel Approve after a withdraw is imported (not treated as a duplicate of a cleared decision)
    data = xlsx.build_review_xlsx(bridges, data_source="sample")
    path = tmp_path / "review.xlsx"
    path.write_bytes(data)
    from openpyxl import load_workbook as lw
    wb = lw(path)
    ws = wb.worksheets[0]
    headers = [c.value for c in ws[1]]
    j, i = headers.index("Decision") + 1, headers.index("Bridge ID") + 1
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, i).value == "B-16-044":
            ws.cell(r, j).value = "Approve"
            break
    wb.save(path)
    res = dl.import_review_xlsx(path, who="Priya", path=log_path, bridges=bridges)
    assert res["imported"] == 1
    assert dl.latest_decisions(log_path)[b["structure_number"]]["decision"] == "Approve"


def test_simulated_pdfs_are_bundled():
    name = "B-16-044_4TE_Boston_routine_2021-11-06.pdf"
    p = sources.find_pdf(name)
    assert p is not None and p.is_file()
    assert p.stat().st_size > 100


def test_ashfield_extract_has_no_invented_url():
    # Only Burton Hill has a recorded public URL
    assert sources.public_url("ashfield_A-13-025_burton_hill_rd_2025.pdf")
    assert sources.public_url("ashfield_A-13-024_williamsburg_rd_2025.pdf") is None
    html = sources.extract_html("ashfield_A-13-024_williamsburg_rd_2025.pdf")
    assert "A-13-024" in html
    assert "ashfield.org" not in html  # do not reuse the Burton Hill URL
    html25 = sources.extract_html("ashfield_A-13-025_burton_hill_rd_2025.pdf")
    assert "ashfield.org/DocumentCenter/View/11869" in html25


@pytest.fixture
def client(log_path, monkeypatch):
    # Import the app only after the log path is redirected.
    monkeypatch.setenv("DECISION_LOG_PATH", str(log_path))
    # Fresh import of app would be ideal; the module reads dl.log_path() at request time, so ok.
    from fastapi.testclient import TestClient
    import app as ui_app
    # reset caches
    ui_app._cache["key"] = None
    ui_app._xlsx_cache["key"] = None
    return TestClient(ui_app.app)


def test_internal_routes_200(client):
    for url in [
        "/",
        "/static/app.js",
        "/static/style.css",
        "/static/map.js",
        "/static/today.js",
        "/api/bridges",
        "/api/config",
        "/api/contractors",
        "/api/decisions",
        "/files/review.xlsx",
        "/files/decision_log.csv",
        "/files/CONTEXT.md",
        "/files/DESIGN_NOTES.md",
        "/files/SOURCES.md",
        "/files/parsed/reports.csv",
        "/files/parsed/defs.csv",
        "/files/source/B-16-044_4TE_Boston_routine_2021-11-06.pdf",
        "/files/source/ashfield_A-13-024_williamsburg_rd_2025.pdf",
        "/files/source/ashfield_A-13-025_burton_hill_rd_2025.pdf",
        "/files/source/ashfield_A-13-028_watson_rd_2025.pdf",
        "/api/review-row/B-16-044",
        "/api/review_sheet",
    ]:
        r = client.get(url)
        assert r.status_code == 200, f"{url} -> {r.status_code} {r.text[:200]}"
    # served workbook is a real xlsx (B2's file if present, otherwise the SAMPLE fallback)
    wb = load_workbook(io.BytesIO(client.get("/files/review.xlsx").content))
    assert wb.sheetnames
    # simulated PDF is served as a PDF. Ashfield is an HTML extract when the raw
    # file is not bundled, or application/pdf when the real event data is in data/raw/.
    assert client.get("/files/source/B-16-044_4TE_Boston_routine_2021-11-06.pdf").headers["content-type"].startswith("application/pdf")
    ash = client.get("/files/source/ashfield_A-13-024_williamsburg_rd_2025.pdf")
    ctype = ash.headers["content-type"]
    if "application/pdf" in ctype:
        assert ash.content[:4] == b"%PDF"
    else:
        assert "text/html" in ctype
        assert "A-13-024" in ash.text
    # unknown source is 404, not a made-up URL
    assert client.get("/files/source/not-a-real-file.pdf").status_code == 404
    cfg = client.get("/api/config").json()
    assert cfg["review_xlsx"] is True
    assert cfg["review_xlsx_source"] in ("b2", "fallback-sample", "fallback")
    sheet = client.get("/api/review_sheet").json()
    assert sheet["source"] in ("b2", "fallback")
    assert sheet["sheets"]
    review = next((s for s in sheet["sheets"] if "review" in s["name"].lower()), sheet["sheets"][0])
    assert review["headers"]
    # Prefer a Bridge ID that is actually in the served sheet (B2's file or the fallback).
    ids = []
    if "Bridge ID" in review["headers"]:
        i = review["headers"].index("Bridge ID")
        ids = [str(r["cells"][i]) for r in review["rows"] if i < len(r["cells"]) and r["cells"][i]]
    bdept = "B-16-044" if "B-16-044" in ids else (ids[0] if ids else None)
    if bdept:
        row = client.get("/api/review-row/" + bdept).json()
        assert row["exists"] is True and row["row"]
        hit = next(r for r in review["rows"] if bdept in [str(c) for c in r["cells"] if c is not None])
        assert hit["n"] == row["row"]


def test_withdraw_api(client):
    d = client.get("/api/bridges").json()
    b = next(x for x in d["bridges"] if x["bdept"] == "B-16-044")
    r = client.post("/api/decision", json={
        "who": "Priya Shah", "bridge": b["structure_number"], "decision": "Approve",
    })
    assert r.status_code == 200, r.text
    when = r.json()["when"]
    assert client.get("/api/bridges").json()["latest_decisions"][b["structure_number"]]["decision"] == "Approve"
    w = client.post("/api/decision", json={
        "who": "Priya Shah", "bridge": b["structure_number"], "decision": "Withdrawn",
    })
    assert w.status_code == 200, w.text
    assert w.json()["decision"] == "Withdrawn"
    assert when in w.json()["note"]
    assert b["structure_number"] not in client.get("/api/bridges").json()["latest_decisions"]
    # second undo fails
    again = client.post("/api/decision", json={
        "who": "Priya Shah", "bridge": b["structure_number"], "decision": "Withdrawn",
    })
    assert again.status_code == 400


def test_rfp_replies_sample_and_add(client, tmp_path, monkeypatch):
    import app as ui_app
    monkeypatch.setattr(ui_app, "REPLIES_DIR", tmp_path)
    d = client.get("/api/replies/B-16-129").json()
    assert d["sample"] is True
    assert d["replied"] == 2
    assert d["invited_count"] >= 2
    assert any(r.get("lowest") for r in d["replies"])
    assert all("SAMPLE" in (r.get("note") or "").upper() or r.get("source") == "sample" for r in d["replies"])
    mig = next(r for r in d["replies"] if r["firm"] == "MIG Corporation")
    assert mig["amount"] == 27400
    if d.get("est_cost") is not None:
        assert mig["vs_estimate"] == mig["amount"] - float(d["est_cost"])
    else:
        assert mig["vs_estimate"] is None
    r = client.post("/api/replies/B-16-129", json={"firm": "E.T. & L. Corp", "amount": 29900, "note": "manual test"})
    assert r.status_code == 200, r.text
    data = r.json()
    added = next(x for x in data["replies"] if x["firm"] == "E.T. & L. Corp")
    assert added["source"] == "manual" and added["amount"] == 29900
    assert data["replied"] == 3
    assert (tmp_path / "B-16-129.json").exists()
    # still includes the sample rows
    assert any(x["firm"] == "MIG Corporation" for x in data["replies"])


def test_contractor_local_email(tmp_path, monkeypatch):
    import email_draft as drafts
    path = tmp_path / "contractor_emails.local.json"
    monkeypatch.setattr(drafts, "LOCAL_EMAILS", path)
    assert drafts.load_local_emails() == {}
    try:
        drafts.save_local_email("MIG Corporation", "placeholder@example.com")
        assert False, "placeholder must be rejected"
    except ValueError:
        pass
    data = drafts.save_local_email("MIG Corporation", "mig.quotes@example.com")
    assert data["MIG Corporation"] == "mig.quotes@example.com"
    assert path.exists()
    cons = drafts.load_contractors()
    mig = next(c for c in cons if c["name"] == "MIG Corporation")
    assert mig["email"] == "mig.quotes@example.com"
    assert not mig.get("email_guess")
    bare = next(c for c in cons if c["name"] == "S&R Corporation")
    # Published on the official contact page — not a guess.
    assert bare.get("email") == "info@sandrcorp.com"
    assert bare.get("email_source") == "https://www.sandrcorp.com/contact"
    assert not bare.get("email_guess")
    gio = next(c for c in cons if "Gioioso" in c["name"])
    assert not gio.get("email")  # no published address, and we never guess one
    # write_approved_draft includes cc/bcc
    out = drafts.write_approved_draft("B-16-129", {
        "to": "district@example.com", "cc": "assistant@example.com",
        "bcc": "mig.quotes@example.com", "subject": "Quote request", "body": "Please quote.",
    })
    text = out.read_text(encoding="utf-8")
    assert "To: district@example.com" in text
    assert "Cc: assistant@example.com" in text
    assert "Bcc: mig.quotes@example.com" in text

    # Fresh templates do not auto-fill To or Bcc with firm or config addresses.
    sample = next((c for c in cons if c.get("email")), None)
    assert sample is not None
    draft = drafts.template_draft({"structure_number": "B16129", "bdept": "B-16-129", "group": "contract", "findings": [{"contract": True}]}, selected=[sample])
    assert draft["to"] == ""
    assert draft["bcc"] == ""

    # cleanup approved draft in the repo output dir
    out.unlink(missing_ok=True)


def _by_id(bid, group=None):
    hits = [b for b in _bridges() if b["bdept"] == bid and (group is None or b["group"] == group)]
    assert hits, bid
    return hits[0]


def test_sample_act_wins_on_nbi_rating_without_a_report():
    """CONTEXT §4: NBI super=2 must be Act now, even with no report on file."""
    for bid in ("B-16-109", "G-11-008"):
        b = _by_id(bid)
        assert b["group"] == "act", bid
        assert (b.get("nbi_ratings") or {}).get("super") == 2
        assert b.get("nbi_status") == "K"


def test_sample_winter_in_house_deck_starts_after_ban():
    for bid in ("A-13-014", "S-03-002"):
        b = _by_id(bid)
        assert b["earliest_start"] == "2027-04-01", (bid, b["earliest_start"])


def test_sample_suggested_action_varies_by_trigger():
    closed = _by_id("B-16-109")["suggested_action"]
    graffiti = _by_id("B-16-586")["suggested_action"]
    temp = _by_id("C-20-004")["suggested_action"]
    assert "Closed" in closed
    assert "Check coding" in graffiti
    assert "Temporary" in temp
    assert closed != graffiti


def test_sample_wearing_surface_not_split():
    found = False
    for b in _bridges():
        for f in b.get("findings") or []:
            if "Wearing" in (f.get("part") or ""):
                found = True
                assert f["part"].endswith("Wearing surface"), f
                assert not (f.get("desc") or "").lower().startswith("surface ")
    assert found


def test_suggested_action_act_null_cost_and_safety():
    b = {"group": "act", "est_cost": None, "nbi_ratings": {"deck": 2, "super": 5, "sub": 6}, "findings": []}
    assert "Safety" in dl.suggested_action(b)
    b2 = {"group": "act", "est_cost": None, "nbi_ratings": {"deck": 5, "super": 5, "sub": 6}, "findings": []}
    assert "Today: site visit" in dl.suggested_action(b2)
    b3 = {"group": "act", "nbi_status": "K", "nbi_ratings": {"deck": 2, "super": 2, "sub": 6}}
    assert "Closed" in dl.suggested_action(b3)


MIN_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture
def intake_env(client, tmp_path, monkeypatch):
    """Point intake and the bot budget at a temp folder and never read ui/config.json."""
    import app as ui_app
    monkeypatch.setenv("BOT_BUDGET_PATH", str(tmp_path / "bot_budget.json"))
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    status = tmp_path / "bot_inbox_status.json"
    monkeypatch.setattr(ui_app.intake, "INCOMING", incoming)
    monkeypatch.setattr(ui_app.intake, "STATUS", status)
    monkeypatch.setattr(ui_app.intake, "_cfg", lambda: {"public_base_url": "http://test.example"})
    return ui_app, incoming, status


def _post_intake(client, body, name="report.pdf", **headers):
    hdrs = {"Content-Type": "application/pdf", "X-Filename": name}
    hdrs.update(headers)
    try:
        return client.post("/api/intake", content=body, headers=hdrs)
    except TypeError:
        return client.post("/api/intake", data=body, headers=hdrs)


def test_intake_rejects_non_pdf(intake_env, client):
    r = _post_intake(client, b"this is not a pdf", name="notes.txt")
    assert r.status_code == 415


def test_intake_saves_pdf_when_trigger_is_missing(intake_env, client):
    ui_app, incoming, status = intake_env
    r = _post_intake(client, MIN_PDF, name="A-13-014_routine.pdf")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "saved"
    assert "note" in data and data["note"]
    assert data["report_url"].startswith("http://test.example/files/incoming/")
    name = data["report_url"].rsplit("/", 1)[-1]
    assert name.endswith(".pdf")
    stored = incoming / name
    assert stored.is_file() and stored.read_bytes().startswith(b"%PDF")
    got = client.get("/files/incoming/" + name)
    assert got.status_code == 200
    assert got.headers["content-type"].startswith("application/pdf")
    rows = json.loads(status.read_text())
    assert rows and rows[-1]["kind"] == "intake"
    assert rows[-1]["state"] == "saved_no_trigger"
    assert rows[-1]["file"] == "A-13-014_routine.pdf"


def test_intake_triggers_inspector_and_returns_note(intake_env, client, monkeypatch):
    ui_app, incoming, status = intake_env
    monkeypatch.setattr(ui_app.intake, "_cfg", lambda: {
        "public_base_url": "http://test.example",
        "inspector_trigger_url": "http://example.invalid/hook",
        "inspector_trigger_key": "test-key",
    })
    called = {}

    def fake_trigger(url, key, report_url):
        called["url"] = url
        called["key"] = key
        called["report_url"] = report_url
        return True, "HTTP 200"

    monkeypatch.setattr(ui_app.intake, "_trigger", fake_trigger)
    r = _post_intake(client, MIN_PDF, name="B-16-044.pdf")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "sent_to_inspector"
    assert "Inspector" in data["note"]
    assert called["url"] == "http://example.invalid/hook"
    assert called["key"] == "test-key"
    assert called["report_url"] == data["report_url"]
    rows = json.loads(status.read_text())
    assert rows[-1]["state"] == "sent_to_inspector"
    assert rows[-1]["kind"] == "intake"


def test_intake_trigger_failure_is_502(intake_env, client, monkeypatch):
    ui_app, incoming, _status = intake_env
    monkeypatch.setattr(ui_app.intake, "_cfg", lambda: {
        "public_base_url": "http://test.example",
        "inspector_trigger_url": "http://example.invalid/hook",
        "inspector_trigger_key": "test-key",
    })
    monkeypatch.setattr(ui_app.intake, "_trigger", lambda *a, **k: (False, "HTTP 500: boom"))
    r = _post_intake(client, MIN_PDF, name="nope.pdf")
    assert r.status_code == 502
    assert "Inspector trigger failed" in r.json()["detail"]
    assert list(incoming.glob("*.pdf")), "PDF should still be saved"


def test_incoming_file_rejects_bad_names(intake_env, client):
    assert client.get("/files/incoming/../secrets.pdf").status_code == 404
    assert client.get("/files/incoming/missing.pdf").status_code == 404


def test_homepage_has_upload_dropzone(client):
    html = client.get("/").text
    assert 'id="addReportLink"' in html
    assert "Add inspection report" in html
    assert 'id="drop"' in html
    assert "/static/upload.js" in html
