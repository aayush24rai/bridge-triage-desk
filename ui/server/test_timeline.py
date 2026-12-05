"""Timeline assumptions, hiring-path mapping, and lanes-open language in the RFP."""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))

import email_draft as drafts  # noqa: E402
import timeline as tl  # noqa: E402

TODAY = date(2026, 12, 5)  # Saturday, hackathon day


def _engine(bdept: str) -> dict:
    items = json.loads((REPO / "engine" / "output" / "bridges.json").read_text())
    for b in items:
        if b.get("bdept") == bdept:
            return b
    raise AssertionError(bdept)


def test_hire_band_accepts_codes_and_prose():
    assert tl.hire_band(path="under_10k_sound_business_practices") == "under_10k"
    assert tl.hire_band(path="< $10,000: sound business practices; prevailing wage applies") == "under_10k"
    assert tl.hire_band(path="10k_50k_three_written_quotes") == "quotes"
    assert tl.hire_band(path="$10,000-$50,000: written scope + quotes from >=3 contractors; prevailing wage applies") == "quotes"
    assert tl.hire_band(path="over_50k_advertised_sealed_bid") == "sealed"
    assert tl.hire_band(path="> $50,000: advertised sealed bid (c.30 s.39M); MassDOT prequalification required; prevailing wage applies") == "sealed"
    assert tl.hire_band(path="crew work (no procurement)") == "crew"
    assert tl.hire_band(path="unknown") == "unknown"
    assert tl.hire_band(path="No bid item fits this repair") == "unknown"
    assert tl.hire_band(path="unknown", cost=76250) == "sealed"
    assert tl.hire_band(path="unknown", cost=2083) == "under_10k"


def test_reply_windows_from_constants():
    # Saturday 2026-12-05 + 3 weekdays = Wed 2026-12-09
    under = {"buying_path": "under_10k_sound_business_practices"}
    assert tl.replies_due_date(under, TODAY) == date(2026, 12, 9)
    quotes = {"buying_path": "10k_50k_three_written_quotes"}
    assert tl.replies_due_date(quotes, TODAY) == date(2026, 12, 12)
    sealed = {"buying_path": "over_50k_advertised_sealed_bid"}
    assert tl.replies_due_date(sealed, TODAY) == date(2026, 12, 26)
    # Award is 5 weekdays after replies due. Dec 26 is Saturday -> Fri Jan 1, 2027
    assert tl.award_date_on(date(2026, 12, 26)) == date(2027, 1, 1)
    assert tl.award_date_on(date(2026, 12, 9)) == date(2026, 12, 16)


def test_act_now_timeline_uses_recorded_start_and_marks_assumptions():
    b = _engine("A-13-001")  # Act now, unpriced, contractor
    out = tl.build_timeline(b, TODAY)
    assert out["mode"] == "work"
    ids = [s["id"] for s in out["steps"]]
    assert ids[0] == "make_safe"
    assert "rfp" in ids and "replies" in ids and "award" in ids
    assert "start" in ids and "done" in ids and "reinspect" in ids
    start = next(s for s in out["steps"] if s["id"] == "start")
    assert start["when"] == "2027-03-01"
    assert start["assumed"] is False
    replies = next(s for s in out["steps"] if s["id"] == "replies")
    assert replies["assumed"] is True
    done = next(s for s in out["steps"] if s["id"] == "done")
    assert done["assumed"] is True
    assert done["when_range"]
    # Make-safe is today; the later window is the lasting structural repair (28–56 days), not 3–10.
    assert done["when_range"] == ["2027-03-29", "2027-04-26"]


def test_sealed_bid_contract_timeline_and_winter_start():
    b = _engine("B-16-043")  # Needs a contractor, sealed bid, start 2027-03-01, not a safety hazard
    out = tl.build_timeline(b, TODAY)
    assert out["band"] == "sealed"
    assert out["replies_due"] == "2026-12-26"
    assert out["award"] == "2027-01-01"
    assert out["work_start"] == "2027-03-01"  # later than award; recorded start wins
    assert "make_safe" not in [s["id"] for s in out["steps"]]


def test_closed_sealed_bid_includes_make_safe():
    b = _engine("B-16-129")  # closed; the make-safe step is from the safety flag, not from group=act
    out = tl.build_timeline(b, TODAY)
    assert out["band"] == "sealed"
    assert "make_safe" in [s["id"] for s in out["steps"]]
    assert out["work_start"] == "2027-03-01"


def test_monitor_groups_use_next_inspection():
    none = next(b for b in json.loads((REPO / "engine" / "output" / "bridges.json").read_text()) if b["group"] == "none" and (b.get("report_ratings") or {}).get("date"))
    out = tl.build_timeline(none, TODAY)
    assert out["mode"] == "monitor"
    assert out["last_inspection"]
    assert out["next_assumed"] is True
    last = date.fromisoformat(out["last_inspection"])
    nxt = date.fromisoformat(out["next_inspection"])
    assert (nxt.year, nxt.month) == (last.year + 2, last.month)

    noreport = _engine("A-04-033")
    out2 = tl.build_timeline(noreport, TODAY)
    assert out2["mode"] == "monitor"
    assert out2["last_inspection"] is None
    assert out2["next_inspection"] == "2027-03-05"  # +90 days


def test_email_uses_timeline_due_date_and_asks_lanes():
    b = _engine("B-16-129")
    d = drafts.template_draft(b, selected=[], today=TODAY, contractors=[])
    assert d["kind"] == "ifb_over_50k"
    assert d["deadline"] == "2026-12-26"
    body = d["body"]
    assert "travel lanes kept open" in body
    assert "single lane with flagging" in body
    assert "nights or weekends only" in body
    assert "full closure" in body
    assert "December 26, 2026" in body
    assert "This is not a request for a bid" in body
    assert "earliest start" in body.lower()
    assert "duration" in body.lower()
    # Simulated-findings disclaimer stays
    assert "demonstration" in body.lower() or "simulated" in body.lower()


def test_email_under_10k_prose_path_and_quick_reply():
    b = _engine("B-16-117")  # Act now, under $10k prose path
    d = drafts.template_draft(b, selected=[], today=TODAY, contractors=[])
    assert d["kind"] == "quote_under_10k"
    assert d["deadline"] == "2026-12-09"
    assert "Please reply quickly, by December 9, 2026" in d["body"]
    assert "travel lanes kept open" in d["body"]


def test_assumptions_are_the_only_duration_constants():
    assert tl.ASSUMPTIONS["reply_under_10k_business_days"] == 3
    assert tl.ASSUMPTIONS["reply_quotes_calendar_days"] == 7
    assert tl.ASSUMPTIONS["reply_sealed_calendar_days"] == 21
    assert tl.ASSUMPTIONS["award_business_days"] == 5
    assert tl.ASSUMPTIONS["reinspect_calendar_days"] == 30
