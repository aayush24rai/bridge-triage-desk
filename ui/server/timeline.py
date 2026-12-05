"""Expected-timeline dates for the Review panel and the contractor email.

Durations that are not on the bridge record live in ASSUMPTIONS only. Callers must
label those dates as assumed and must not present them as data from the engine.
"""
from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

# One constants block. ui/static/timeline.js mirrors these values exactly.
ASSUMPTIONS = {
    # Reply windows by hiring path (M.G.L. c.30 §39M bands).
    "reply_under_10k_business_days": 3,
    "reply_quotes_calendar_days": 14,  # two-week notice, typ. for written quotes
    "reply_sealed_calendar_days": 90,  # advertise and bid: est. ~3 months
    # Hiring path not yet known: weeks to months, not a 7-day quote window.
    "reply_unknown_calendar_days": 60,
    "award_business_days": 5,  # small purchases
    "award_sealed_calendar_days": 30,  # est. about a month to award a sealed bid
    # Work duration bands, calendar days, as an inclusive [min, max] range.
    # Permanent construction is months, not weeks, except for very small jobs.
    "work_days_under_10k": (5, 10),
    "work_days_quotes": (30, 90),
    "work_days_sealed": (90, 180),
    "work_days_unknown": (90, 180),
    "work_days_crew": (5, 15),
    "work_days_emergency": (3, 10),
    "work_days_deck": (10, 21),
    "work_days_structural": (28, 56),
    # After the work-done window.
    "reinspect_calendar_days": 30,
    # Monitor / no-work groups.
    "routine_inspect_months": 24,
    "noreport_inspect_calendar_days": 90,
}

BAND_UNDER = "under_10k"
BAND_QUOTES = "quotes"
BAND_SEALED = "sealed"
BAND_CREW = "crew"
BAND_UNKNOWN = "unknown"

_PATH_ALIASES = {
    "under_10k_sound_business_practices": BAND_UNDER,
    "10k_50k_three_written_quotes": BAND_QUOTES,
    "over_50k_advertised_sealed_bid": BAND_SEALED,
    "unknown": BAND_UNKNOWN,
    "crew work (no procurement)": BAND_CREW,
}


def _today() -> date:
    from datetime import datetime
    return datetime.now(ET).date()


def hire_band(bridge: dict | None = None, path: str | None = None, cost=None) -> str:
    """Map a buying_path code or the engine's prose string to a hiring band."""
    if bridge is not None:
        path = bridge.get("buying_path") if path is None else path
        if cost is None:
            cost = bridge.get("est_cost")
    raw = (path or "unknown").strip()
    if raw in _PATH_ALIASES:
        band = _PATH_ALIASES[raw]
        if band != BAND_UNKNOWN:
            return band
    low = raw.lower()
    if "crew work" in low:
        return BAND_CREW
    if raw.startswith("< $10,000") or "under $10,000" in low or "under $10k" in low:
        return BAND_UNDER
    if raw.startswith("$10,000-$50,000") or raw.startswith("$10,000–$50,000") or "written scope" in low or "three written" in low or "3 written" in low:
        return BAND_QUOTES
    if raw.startswith("> $50,000") or "sealed bid" in low:
        return BAND_SEALED
    if cost not in (None, ""):
        try:
            v = float(cost)
        except (TypeError, ValueError):
            v = None
        if v is not None:
            if v < 10_000:
                return BAND_UNDER
            if v <= 50_000:
                return BAND_QUOTES
            return BAND_SEALED
    return BAND_UNKNOWN


def add_business_days(start: date, n: int) -> date:
    """Skip Saturdays and Sundays only. Holidays are not excluded."""
    if n < 0:
        raise ValueError("n must be >= 0")
    d = start
    added = 0
    while added < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d


def add_calendar_days(start: date, n: int) -> date:
    return start + timedelta(days=n)


def add_months(start: date, months: int) -> date:
    y = start.year + (start.month - 1 + months) // 12
    m = (start.month - 1 + months) % 12 + 1
    if m == 12:
        last = date(y + 1, 1, 1) - timedelta(days=1)
    else:
        last = date(y, m + 1, 1) - timedelta(days=1)
    return date(y, m, min(start.day, last.day))


def format_date(d: date | None) -> str:
    if d is None:
        return ""
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def format_range(a: date, b: date) -> str:
    if a == b:
        return format_date(a)
    if a.year == b.year and a.month == b.month:
        return f"{a.strftime('%b')} {a.day}–{b.day}, {a.year}"
    if a.year == b.year:
        return f"{a.strftime('%b')} {a.day}–{b.strftime('%b')} {b.day}, {a.year}"
    return f"{format_date(a)}–{format_date(b)}"


def reply_window(band: str) -> dict:
    a = ASSUMPTIONS
    if band == BAND_UNDER:
        return {
            "days": a["reply_under_10k_business_days"],
            "unit": "business",
            "label": f"{a['reply_under_10k_business_days']} business days",
            "tip": (
                "Assumed reply window for a direct purchase under $10k: "
                f"{a['reply_under_10k_business_days']} weekdays (Saturdays and Sundays skipped; "
                "holidays are not excluded). This is a planning assumption, not a date from the bridge record."
            ),
        }
    if band == BAND_SEALED:
        return {
            "days": a["reply_sealed_calendar_days"],
            "unit": "calendar",
            "label": f"est. {a['reply_sealed_calendar_days']} calendar days (~3 months)",
            "tip": (
                "Estimated window to advertise and bid a public sealed bid: about 3 months "
                f"({a['reply_sealed_calendar_days']} calendar days) after the invitation is treated as going out today. "
                "The official Invitation for Bids may set a later due date. This is an estimate, not a date from the bridge record."
            ),
        }
    days = a["reply_quotes_calendar_days"] if band == BAND_QUOTES else a["reply_unknown_calendar_days"]
    why = (
        "Estimated reply window for three written quotes ($10k–$50k), including the typical two-week notice: "
        if band == BAND_QUOTES
        else "Hiring path is not priced yet, so the timeline uses an estimated weeks-to-months window: "
    )
    return {
        "days": days,
        "unit": "calendar",
        "label": f"est. {days} calendar days",
        "tip": why + f"{days} calendar days after the request goes out today. This is a planning assumption, not a date from the bridge record.",
    }


def replies_due_date(bridge: dict, today: date | None = None) -> date:
    today = today or _today()
    band = hire_band(bridge)
    win = reply_window(band if band != BAND_CREW else BAND_UNKNOWN)
    if win["unit"] == "business":
        return add_business_days(today, win["days"])
    return add_calendar_days(today, win["days"])


def award_date_on(replies_due: date) -> date:
    return add_business_days(replies_due, ASSUMPTIONS["award_business_days"])


def award_date_for(bridge: dict, replies_due: date) -> date:
    """Estimated award date. Sealed bids and unpriced work take about a month after replies, not 5 days."""
    band = hire_band(bridge)
    if band in (BAND_SEALED, BAND_UNKNOWN):
        return add_calendar_days(replies_due, ASSUMPTIONS["award_sealed_calendar_days"])
    return award_date_on(replies_due)


def work_type(bridge: dict) -> str | None:
    """Classify the main repair from findings, or None if we should use the cost band."""
    findings = bridge.get("findings") or []
    if not findings:
        return None
    text = " ".join(
        f"{f.get('part') or ''} {f.get('desc') or ''} {f.get('urg') or ''} {f.get('sev') or ''}"
        for f in findings
    ).lower()
    urgent = any(
        (f.get("urg") == "Immediate") or str(f.get("sev") or "").lower() == "critical"
        for f in findings
    )
    if urgent and any(k in text for k in ("scour", "undermin", "emergency", "washout", "make safe")):
        return "emergency"
    structural = (
        "girder", "beam", "abutment", "pier", "pedestal", "bearing", "substructure",
        "superstructure", "culvert", "diaphragm", "breastwall", "wingwall", "steel",
    )
    deck = ("wearing", "joint", "deck", "railing", "curb", "overlay")
    if any(k in text for k in structural):
        return "structural"
    if any(k in text for k in deck):
        return "deck"
    return None


def planning_cost(bridge: dict) -> tuple[float | None, str | None]:
    """Dollars used only to scale a planning duration. Never a bid price."""
    if bridge.get("est_cost") not in (None, ""):
        try:
            return float(bridge["est_cost"]), "the engine cost estimate"
        except (TypeError, ValueError):
            pass
    if bridge.get("nbi_imp_cost") not in (None, ""):
        try:
            return float(bridge["nbi_imp_cost"]), "the NBI total improvement cost (Item 96), a planning figure, not a bid price"
        except (TypeError, ValueError):
            pass
    return None, None


def cost_work_days(cost: float | None) -> tuple[int, int]:
    if cost is None:
        return 90, 180
    if cost < 10_000:
        return 5, 15
    if cost <= 50_000:
        return 30, 90
    if cost < 1_000_000:
        return 90, 180
    if cost < 5_000_000:
        return 180, 365
    return 365, 730


def work_duration(bridge: dict) -> dict:
    band = hire_band(bridge)
    kind = work_type(bridge)
    a = ASSUMPTIONS
    source = "cost"
    # Today's make-safe step already covers the emergency action; the later
    # work-done window is for the lasting repair, not the same-day make-safe.
    if kind == "emergency" and is_safety_or_act(bridge):
        kind = work_type({**bridge, "findings": [
            f for f in (bridge.get("findings") or [])
            if not (
                ((f.get("urg") == "Immediate") or str(f.get("sev") or "").lower() == "critical")
                and any(k in f"{f.get('part') or ''} {f.get('desc') or ''}".lower()
                        for k in ("scour", "undermin", "emergency", "washout", "make safe"))
            )
        ]}) or "structural"
    if kind == "emergency":
        lo, hi = a["work_days_emergency"]
        source = "work"
        label = "emergency / make-safe work"
    elif kind == "structural":
        lo, hi = a["work_days_structural"]
        source = "work"
        label = "structural repair"
    elif kind == "deck":
        lo, hi = a["work_days_deck"]
        source = "work"
        label = "deck, joint, or wearing-surface work"
    elif band == BAND_UNDER:
        lo, hi = a["work_days_under_10k"]
        label = "direct-purchase cost band (under $10k)"
    elif band == BAND_QUOTES:
        lo, hi = a["work_days_quotes"]
        label = "$10k–$50k cost band"
    elif band == BAND_SEALED:
        lo, hi = a["work_days_sealed"]
        label = "sealed-bid cost band (over $50k)"
    elif band == BAND_CREW:
        lo, hi = a["work_days_crew"]
        label = "in-house or crew work"
    else:
        lo, hi = a["work_days_unknown"]
        label = "unpriced work (planning range: months, not weeks)"
    if kind != "emergency":
        cost, cost_src = planning_cost(bridge)
        s_lo, s_hi = cost_work_days(cost)
        if cost is not None:
            if s_lo > lo or s_hi > hi:
                lo, hi = max(lo, s_lo), max(hi, s_hi)
                label = f"{label}, scaled from {cost_src}"
        elif band in (BAND_SEALED, BAND_UNKNOWN):
            lo, hi = max(lo, 90), max(hi, 180)
    tip = (
        f"Estimated work duration for {label}: {lo}–{hi} calendar days after work starts. "
        "This is a planning range (weeks to months, scaled roughly by cost when one is known), "
        "not a scheduled date from the bridge record. The RFP also asks the contractor to confirm a duration estimate."
    )
    return {"lo": lo, "hi": hi, "source": source, "kind": kind, "tip": tip, "label": label}


def _parse_iso(s) -> date | None:
    if not s:
        return None
    if isinstance(s, date) and not isinstance(s, __import__("datetime").datetime):
        return s
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def last_inspection_date(bridge: dict) -> date | None:
    for src in (bridge.get("report_ratings"), bridge.get("nbi_ratings")):
        if src and src.get("date"):
            d = _parse_iso(src.get("date"))
            if d:
                return d
    return None


def winter_applies(bridge: dict) -> bool:
    crew = str(bridge.get("crew") or "")
    in_house = bool(crew) and "CONTRACTOR" not in crew.upper()
    start = bridge.get("earliest_start") or ""
    if in_house and str(start) >= "2027-04-01":
        return True
    if not in_house:
        return False
    for f in bridge.get("findings") or []:
        part = f.get("part") or ""
        if "Deck" in part or "Wearing" in part or "Joints" in part or "Joint" in part:
            return True
    return False


def is_safety_or_act(bridge: dict) -> bool:
    if (bridge.get("group") or "") == "act":
        return True
    if bridge.get("_safety"):
        return True
    findings = bridge.get("findings") or []
    if any((f.get("urg") == "Immediate" and (f.get("sev") or "") != "Minor") for f in findings):
        return True
    for src in (bridge.get("report_ratings"), bridge.get("nbi_ratings")):
        if not src:
            continue
        for k in ("deck", "super", "sub"):
            v = src.get(k)
            if isinstance(v, (int, float)) and v <= 2:
                return True
    reasons = " ".join(bridge.get("reasons") or [])
    if "Item 41=K" in reasons or "Item 41=E" in reasons or "bridge is closed" in reasons.lower():
        return True
    return False


def needs_work_timeline(bridge: dict) -> bool:
    g = bridge.get("group") or ""
    if g in ("none", "noreport"):
        return False
    if g in ("act", "contract"):
        return True
    if bridge.get("contract_needed"):
        return True
    if any(f.get("contract") for f in (bridge.get("findings") or [])):
        return True
    band = hire_band(bridge)
    if band in (BAND_UNDER, BAND_QUOTES, BAND_SEALED, BAND_CREW):
        return True
    if bridge.get("earliest_start") or bridge.get("est_cost") not in (None, ""):
        return True
    return False


def rfp_request_paragraph(bridge: dict, today: date | None = None, due: date | None = None) -> str:
    today = today or _today()
    due = due or replies_due_date(bridge, today)
    # Longer form used in formal date-in-prose emails.
    due_long = f"{due.strftime('%B')} {due.day}, {due.year}"
    lanes = (
        "In your reply, confirm whether you can do the work with travel lanes kept open. "
        "If not, tell us what closure you would need: a single lane with flagging, "
        "nights or weekends only, or a full closure. Also confirm your earliest start "
        "date and an estimated duration for the work."
    )
    if hire_band(bridge) == BAND_SEALED:
        return (
            f"This is not a request for a bid. If you are able to, please still let this office know "
            f"quickly, by {due_long}, whether the work can be done with travel lanes kept open, and "
            f"if not, what closure you would need (a single lane with flagging, nights or weekends "
            f"only, or a full closure), plus your earliest start and a duration estimate. Official "
            f"bids must still be submitted only through the public Invitation for Bids."
        )
    return (
        f"Please reply quickly, by {due_long}. {lanes}"
    )


def build_timeline(bridge: dict, today: date | None = None) -> dict:
    """Return a JSON-serializable timeline for tests and for the email draft."""
    today = today or _today()
    if not needs_work_timeline(bridge):
        last = last_inspection_date(bridge)
        months = ASSUMPTIONS["routine_inspect_months"]
        tip_cycle = (
            f"Assumed routine inspection cycle: {months} months, the standard NBI interval. "
            "This is a planning date, not a scheduled date from the bridge record."
        )
        flags = " ".join(bridge.get("flags") or [])
        if "12-month" in flags or "12 month" in flags.lower():
            months = 12
            tip_cycle = (
                "The record recommends a 12-month inspection interval. The date is still a target "
                "for planning; the district bridge engineer decides the interval."
            )
        nxt = None
        nxt_assumed = True
        nxt_tip = tip_cycle
        if (bridge.get("group") or "") == "noreport" and last is None:
            nxt = add_calendar_days(today, ASSUMPTIONS["noreport_inspect_calendar_days"])
            nxt_tip = (
                f"No inspection report is on file. Assumed target to get an inspection: "
                f"{ASSUMPTIONS['noreport_inspect_calendar_days']} calendar days from today. "
                "This is a planning assumption, not a scheduled date from the record."
            )
        elif last is not None:
            nxt = add_months(last, months)
        else:
            nxt = add_months(today, months)
            nxt_tip = "No last-inspection date is on the record. " + tip_cycle
        return {
            "mode": "monitor",
            "today": today.isoformat(),
            "last_inspection": last.isoformat() if last else None,
            "next_inspection": nxt.isoformat() if nxt else None,
            "next_assumed": nxt_assumed,
            "next_tip": nxt_tip,
        }

    band = hire_band(bridge)
    steps = []
    if is_safety_or_act(bridge):
        steps.append({
            "id": "make_safe",
            "title": "Interim action",
            "when": None,
            "when_label": "within days",
            "assumed": False,
            "note": "Temporary measure, separate from the permanent repair",
            "tip": "For Act-now bridges and safety hazards, the first step is a temporary make-safe or a site visit, expected within days. This is not the permanent repair date.",
        })
    if (bridge.get("group") or "") == "verify":
        steps.append({
            "id": "confirm",
            "title": "Confirm ratings and update the record",
            "when": today.isoformat(),
            "assumed": False,
            "note": "Today",
            "tip": "Records disagree, so confirm the newest ratings and update the NBI record before acting on a number.",
        })

    replies = award = None
    if band != BAND_CREW:
        win = reply_window(band)
        replies = replies_due_date(bridge, today)
        award = award_date_for(bridge, replies)
        rfp_title = "Invitation for Bids advertised" if band == BAND_SEALED else "RFP sent"
        steps.append({
            "id": "rfp",
            "title": rfp_title,
            "when": today.isoformat(),
            "assumed": True,
            "note": "est. today, if the request goes out today",
            "tip": "Planning date: the request or invitation is treated as going out today. The date is an estimate.",
        })
        steps.append({
            "id": "replies",
            "title": "Replies due",
            "when": replies.isoformat(),
            "assumed": True,
            "note": win["label"],
            "tip": win["tip"],
        })
        steps.append({
            "id": "award",
            "title": "Award",
            "when": award.isoformat(),
            "assumed": True,
            "note": (
                f"est. {ASSUMPTIONS['award_sealed_calendar_days']} calendar days after replies are due"
                if band in (BAND_SEALED, BAND_UNKNOWN)
                else f"est. {ASSUMPTIONS['award_business_days']} business days after replies are due"
            ),
            "tip": (
                "Estimated award window after replies or bids are due. Advertised sealed bids typically take about a month to award, "
                "not a few days. This is an estimate, not a date from the bridge record."
            ),
        })

    recorded_start = _parse_iso(bridge.get("earliest_start"))
    start = recorded_start
    start_assumed = False
    start_tip_bits = []
    if recorded_start:
        start_tip_bits.append(
            f"Recorded earliest start is {format_date(recorded_start)} (contractor or crew availability"
            + (", including the winter restriction on in-house deck, joint, or wearing-surface work" if winter_applies(bridge) else "")
            + "). This is availability, not a safety clearance."
        )
    if award and recorded_start and recorded_start < award:
        start = award
        start_assumed = False
        start_tip_bits.append(
            f"Award is later ({format_date(award)}), so work cannot start before the award date. "
            "The date shown is the later of the recorded earliest start and the assumed award date."
        )
    elif award and recorded_start is None:
        start = award
        start_assumed = True
        start_tip_bits.append(
            "No earliest start is on the bridge record, so the timeline uses the assumed award date. "
            "This is a planning assumption, not a scheduled date."
        )
    elif recorded_start is None and award is None:
        start = None
        start_assumed = True
        start_tip_bits.append("No earliest start is on the bridge record and there is no award step, so a start date cannot be scheduled.")
    steps.append({
        "id": "start",
        "title": "Work starts",
        "when": start.isoformat() if start else None,
        "assumed": start_assumed,
        "note": "From the bridge record" if recorded_start and start == recorded_start else ("After award" if start and award and start == award and recorded_start and recorded_start < award else ""),
        "tip": " ".join(start_tip_bits) or "Start date is not scheduled.",
    })

    dur = work_duration(bridge)
    done_lo = done_hi = None
    if start:
        done_lo = add_calendar_days(start, dur["lo"])
        done_hi = add_calendar_days(start, dur["hi"])
    steps.append({
        "id": "done",
        "title": "Work done",
        "when": None,
        "when_range": [done_lo.isoformat(), done_hi.isoformat()] if done_lo else None,
        "assumed": True,
        "note": f"{dur['lo']}–{dur['hi']} calendar days",
        "tip": dur["tip"],
    })
    re_lo = add_calendar_days(done_lo, ASSUMPTIONS["reinspect_calendar_days"]) if done_lo else None
    re_hi = add_calendar_days(done_hi, ASSUMPTIONS["reinspect_calendar_days"]) if done_hi else None
    steps.append({
        "id": "reinspect",
        "title": "Re-inspection",
        "when": None,
        "when_range": [re_lo.isoformat(), re_hi.isoformat()] if re_lo else None,
        "assumed": True,
        "note": f"{ASSUMPTIONS['reinspect_calendar_days']} calendar days after work is done",
        "tip": (
            f"Assumed re-inspection {ASSUMPTIONS['reinspect_calendar_days']} calendar days after the work-done window. "
            "The engine has no re-inspection date, so this is a planning range, not a date from the record."
        ),
    })
    return {
        "mode": "work",
        "today": today.isoformat(),
        "band": band,
        "replies_due": replies.isoformat() if replies else None,
        "award": award.isoformat() if award else None,
        "work_start": start.isoformat() if start else None,
        "steps": steps,
    }
