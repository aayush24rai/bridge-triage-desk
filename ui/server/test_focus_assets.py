"""Focus mode is wired into the homepage and its assets are served."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))


def test_homepage_loads_focus_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("DECISION_LOG_PATH", str(tmp_path / "decision_log.csv"))
    import app as ui_app
    client = TestClient(ui_app.app)
    html = client.get("/").text
    assert '<div id="focus" hidden></div>' in html
    assert "/static/focus.css" in html
    assert "/static/focus.js" in html
    for url in ("/static/focus.css", "/static/focus.js"):
        assert client.get(url).status_code == 200
