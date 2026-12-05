"""Deterministic contractor email / Invitation-for-Bids drafts (Clerk output).

No LLM. `draft_for(bridge, ...)` builds To, Subject and Body from a fixed template
keyed on buying_path (M.G.L. c.30 §39M / c.149 §44J).

This is the Clerk bot's output. Hook so the real Clerk / Grok Bot can replace the text later:
if `engine/output/clerk_drafts/<structure_number>.json` (or `<bdept>.json`) exists, that file
wins. JSON shape: {"to": "...", "subject": "...", "body": "..."}. The page still lets the
engineer edit the result before Approve. Do not invent email addresses; the shortlist CSV
has public company names only.

The UI never sends mail. Approve records the final text in decision_log.csv (`email_draft`)
and writes `engine/output/drafts/<bdept>_contractor_email.txt`.
"""
from __future__ import annotations

import csv
import json
import re
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import timeline as _timeline

ET = ZoneInfo("America/New_York")

UI = Path(__file__).resolve().parents[1]
REPO = UI.parent
CONTRACTORS_CSV = UI / "data" / "contractors.csv"
CLERK_DIR = REPO / "engine" / "output" / "clerk_drafts"
DRAFTS_DIR = REPO / "engine" / "output" / "drafts"
TO_PLACEHOLDER = "MassDOT district inbox (sender)"
LOCAL_EMAILS = UI / "data" / "contractor_emails.local.json"
NOTICE_DAYS = 14

def load_local_emails(path=None) -> dict[str, str]:
    """Typed addresses saved on this server only. Never invent an address."""
    p = Path(path or LOCAL_EMAILS)
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out = {}
    if not isinstance(raw, dict):
        return {}
    for name, email in raw.items():
        email = (email or "").strip() if isinstance(email, str) else ""
        if name and email and "@" in email and "placeholder" not in email.lower() and "prequal" not in email.lower():
            out[str(name)] = email
    return out


def valid_email(email: str) -> bool:
    email = (email or "").strip()
    return bool(email and "@" in email and "." in email.split("@")[-1]
                and "placeholder" not in email.lower() and "prequal" not in email.lower()
                and " " not in email)


def save_local_email(name: str, email: str, path=None) -> dict[str, str]:
    name = (name or "").strip()
    email = (email or "").strip()
    if not name:
        raise ValueError("firm name is required")
    if not valid_email(email):
        raise ValueError("enter a real email address; do not use a placeholder")
    dest = Path(path or LOCAL_EMAILS)
    data = load_local_emails(dest)
    data[name] = email
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def default_to() -> str:
    """Engineer / district inbox from ui/config.json if someone filled it in; otherwise empty."""
    cfg = UI / "config.json"
    if not cfg.exists():
        return ""
    try:
        c = json.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    for key in ("to_email", "engineer_email", "from_email", "district_email"):
        v = (c.get(key) or "").strip()
        if valid_email(v):
            return v
    return ""


# Prefer firms that bid work near the district (from the 2026 bid tabs / firm locations).
# Eastern MA (Districts 4 and 6, Greater Boston): Revere bidders and Boston-area offices first.
# Western MA (Districts 1 and 2): Deerfield / Bernardston / Palmer first.
EAST_ORDER = [
    "MIG Corporation",
    "P. Gioioso & Sons Inc",
    "Barletta Heavy Division Inc",
    "J.F. White Contracting Co",
    "S&R Corporation",
    "New England Infrastructure Inc",
    "E.T. & L. Corp",
    "Northern Construction Service LLC",
]
WEST_ORDER = [
    "Northern Construction Service LLC",
    "E.T. & L. Corp",
    "S&R Corporation",
    "New England Infrastructure Inc",
    "MIG Corporation",
    "P. Gioioso & Sons Inc",
    "Barletta Heavy Division Inc",
    "J.F. White Contracting Co",
]


def needs_draft(bridge: dict) -> bool:
    if bridge.get("contract_needed"):
        return True
    return any(f.get("contract") for f in (bridge.get("findings") or []))


def contractor_findings(bridge: dict) -> list[dict]:
    return [f for f in (bridge.get("findings") or []) if f.get("contract")]


def load_contractors(path=None) -> list[dict]:
    p = Path(path or CONTRACTORS_CSV)
    if not p.exists():
        return []
    out = []
    with p.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            email = (row.get("email") or "").strip()
            # Only keep an address if the CSV actually has one. Never invent.
            if not email or "@" not in email or "placeholder" in email.lower() or "prequal" in email.lower():
                email = None
            name = (row.get("name") or "").strip()
            out.append({
                "name": name,
                "city": (row.get("city") or "").strip(),
                "state": (row.get("state") or "").strip(),
                "address": (row.get("address") or "").strip(),
                "email": email,
            })
    # Public emails researched from each firm's official website live on the profile
    # (email_guess=True means a domain guess, never treat it as confirmed).
    profiles = {}
    prof_path = UI / "data" / "contractor_profiles.json"
    try:
        raw = json.loads(prof_path.read_text(encoding="utf-8"))
        profiles = raw if isinstance(raw, dict) else {}
    except Exception:
        profiles = {}
    for c in out:
        rec = profiles.get(c["name"]) or {}
        if not c.get("email") and rec.get("email") and valid_email(rec.get("email")):
            c["email"] = rec["email"]
            c["email_guess"] = bool(rec.get("email_guess"))
            c["email_source"] = rec.get("email_source") or ""
    local = load_local_emails()
    for c in out:
        if local.get(c["name"]):
            c["email"] = local[c["name"]]
            c["email_guess"] = False
            c["email_source"] = "typed on this server"
    return [c for c in out if c["name"]]


def district_of(bridge: dict) -> int | None:
    d = bridge.get("district")
    if d not in (None, ""):
        try:
            return int(d)
        except (TypeError, ValueError):
            pass
    crew = str(bridge.get("crew") or "")
    m = re.match(r"D(\d+)-", crew)
    return int(m.group(1)) if m else None


def signoff(bridge: dict) -> str:
    d = district_of(bridge)
    return f"MassDOT District {d} Bridge Maintenance" if d else "MassDOT Bridge Maintenance"


def _today() -> date:
    from datetime import datetime
    return datetime.now(ET).date()


def deadline_on(today: date | None = None, bridge: dict | None = None) -> date:
    """Replies-due date. When a bridge is given, this matches the Review timeline."""
    if bridge is not None:
        return _timeline.replies_due_date(bridge, today or _today())
    return (today or _today()) + timedelta(days=NOTICE_DAYS)


def format_date(d: date) -> str:
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def money(v) -> str:
    return f"${int(round(float(v))):,}"


def clerk_path(bridge: dict) -> Path | None:
    for key in (bridge.get("structure_number"), bridge.get("bdept")):
        if key:
            p = CLERK_DIR / f"{key}.json"
            if p.exists():
                return p
    return None


def shortlist_for(bridge: dict, contractors: list[dict] | None = None) -> list[dict]:
    contractors = contractors if contractors is not None else load_contractors()
    d = district_of(bridge)
    order = WEST_ORDER if d in (1, 2) else EAST_ORDER
    rank = {name: i for i, name in enumerate(order)}
    return sorted(contractors, key=lambda c: rank.get(c["name"], 99))


def default_selected(bridge: dict, contractors: list[dict]) -> list[dict]:
    path = _timeline.hire_band(bridge)
    cost = bridge.get("est_cost")
    if path == "quotes" or (cost is not None and 10_000 <= float(cost) <= 50_000):
        n = 3
    elif path == "sealed" or (cost is not None and float(cost) > 50_000):
        n = 3
    else:
        n = 1  # under $10k or unknown cost: one firm, engineer can add more
    return shortlist_for(bridge, contractors)[:n]


def _qty(f: dict) -> str:
    if f.get("qty") in (None, "") or not f.get("unit"):
        return ""
    q = f["qty"]
    q = int(q) if isinstance(q, float) and q == int(q) else q
    return f"{q} {f['unit']}"


def _finding_lines(findings: list[dict]) -> str:
    if not findings:
        return "  (No contractor-coded findings are listed. Please rely on a site visit.)"
    lines = []
    for i, f in enumerate(findings, 1):
        qty = _qty(f)
        qty_bit = f" Quantity: {qty}." if qty else ""
        lines.append(
            f"  {i}. {f.get('part') or 'Work item'} — {f.get('desc') or ''}\n"
            f"     Severity: {f.get('sev') or 'n/a'}. Urgency: {f.get('urg') or 'n/a'}.{qty_bit}"
        )
    return "\n".join(lines)


def _bridge_block(bridge: dict) -> str:
    lines = [
        f"  Bridge ID: {bridge.get('bdept') or ''}",
        f"  BIN: {bridge.get('bin') or ''}",
        f"  Structure number: {bridge.get('structure_number') or ''}",
        f"  Town: {bridge.get('town') or ''}",
    ]
    if bridge.get("facility"):
        lines.append(f"  Facility carried: {bridge['facility']}")
    if bridge.get("feature"):
        lines.append(f"  Feature crossed: {bridge['feature']}")
    if bridge.get("lat") is not None and bridge.get("lon") is not None:
        lines.append(f"  Location: {bridge['lat']}, {bridge['lon']}")
    return "\n".join(lines)


def _firm_list(selected: list[dict]) -> str:
    if not selected:
        return "  (no firms selected)"
    out = []
    for i, c in enumerate(selected, 1):
        place = ", ".join(x for x in (c.get("city"), c.get("state")) if x)
        out.append(f"  {i}. {c['name']}" + (f" ({place})" if place else ""))
    return "\n".join(out)


def _to_value(selected: list[dict]) -> str:
    emails = [c["email"] for c in selected if c.get("email")]
    return ", ".join(emails)  # empty when the CSV has no addresses


def _disclaimer() -> str:
    return (
        "Note: National Bridge Inventory ratings and bridge identities are real. "
        "Inspection findings and quantities in this request come from simulated inspection "
        "reports used for this demonstration; they are not a substitute for a site visit."
    )


def _act_line(bridge: dict) -> str:
    if bridge.get("group") != "act":
        return ""
    extra = []
    for r in bridge.get("reasons") or []:
        if "temporary structure" in r.lower() or "status e" in r.lower():
            extra.append("NBI records a temporary structure in place.")
        if "closed" in r.lower() or "status k" in r.lower():
            extra.append("NBI records this bridge as closed.")
    bits = " ".join(dict.fromkeys(extra))
    line = (
        "This bridge is in the Act-now group. Any emergency procurement covers temporary "
        "repairs only; the permanent fix must still follow the applicable bid process."
    )
    return line + ((" " + bits) if bits else "")


def _start_line(bridge: dict) -> str:
    s = bridge.get("earliest_start")
    return f"Earliest start (based on crew availability): {s}." if s else "Earliest start has not been scheduled."


def _kind(bridge: dict) -> str:
    path = _timeline.hire_band(bridge)
    if path == "under_10k":
        return "quote_under_10k"
    if path == "quotes":
        return "rfq_10k_50k"
    if path == "sealed":
        return "ifb_over_50k"
    return "quote_unknown_cost"


def _subject(bridge: dict, kind: str) -> str:
    label = f"Bridge {bridge.get('bdept')}"
    if bridge.get("bin"):
        label += f" (BIN {bridge['bin']})"
    if bridge.get("town"):
        label += f", {bridge['town']}"
    return {
        "quote_under_10k": f"Request for quote — {label}",
        "rfq_10k_50k": f"Request for written quotation — {label}",
        "ifb_over_50k": f"Courtesy notice — Invitation for Bids, {label}",
        "quote_unknown_cost": f"Request for site visit and quote — {label}",
    }[kind]


def _body(bridge: dict, kind: str, selected: list[dict], deadline: date) -> str:
    who = signoff(bridge)
    by = format_date(deadline)
    findings = _finding_lines(contractor_findings(bridge))
    loc = _bridge_block(bridge)
    start = _start_line(bridge)
    act = _act_line(bridge)
    disc = _disclaimer()
    scope_hdr = "REQUESTED SCOPE (contractor work the in-house crews cannot perform)"
    parts = ["Dear Contractor,", ""]

    if kind == "quote_under_10k":
        cost = money(bridge["est_cost"]) if bridge.get("est_cost") is not None else ""
        cost_bit = f" The engineer's estimate is {cost}." if cost else ""
        parts += [
            f"{who} is requesting a quote for contractor work on the bridge below, "
            f"under M.G.L. c.30 §39M (public works under $10,000, sound business practices).{cost_bit} "
            f"Please reply with a written quote by {by}.",
            "",
            "BRIDGE", loc, "",
        ]
        if act:
            parts += [act, ""]
        parts += [scope_hdr, findings, "", start, ""]
        parts += ["Prevailing wage rates apply to this work under Massachusetts law.", "", disc, ""]

    elif kind == "rfq_10k_50k":
        cost = money(bridge["est_cost"]) if bridge.get("est_cost") is not None else "in the $10,000 to $50,000 range"
        bond = ""
        if bridge.get("est_cost") is not None and float(bridge["est_cost"]) > 25_000:
            bond = (
                "A 50 percent payment bond is required because the estimated cost is over $25,000. "
            )
        parts += [
            f"{who} is requesting a written quotation against the written scope below for the bridge "
            f"described here, under M.G.L. c.30 §39M (public works, $10,000 to $50,000). "
            f"The engineer's estimate is {cost}. Please return a written quote by {by}.",
            "",
            "This same request is being sent to the following firms and will also be posted "
            "on COMMBUYS, in the Central Register, and on the MassDOT website, with a posting at the "
            "district office:",
            _firm_list(selected),
            "",
            "BRIDGE", loc, "",
        ]
        if act:
            parts += [act, ""]
        parts += [scope_hdr, findings, "", start, ""]
        parts += [
            bond + "Award will be made to the lowest-priced responsible firm.",
            "",
            "Prevailing wage rates apply to this work under Massachusetts law.",
            "",
            disc,
            "",
        ]

    elif kind == "ifb_over_50k":
        cost = money(bridge["est_cost"]) if bridge.get("est_cost") is not None else "over $50,000"
        parts += [
            "This is a courtesy notice only. It is not a solicitation, an offer, or a request that you bid, "
            "and it does not invite negotiation. Bids will be received only through the public Invitation "
            "for Bids advertised as required by M.G.L. c.30 §39M and c.149 §44J.",
            "",
            "INVITATION FOR BIDS",
            f"{who} invites sealed bids for contractor work on the bridge below. "
            f"The engineer's estimate is {cost}.",
            "",
            f"The invitation will be advertised for two weeks in the Central Register, a local newspaper, "
            f"and COMMBUYS, plus a one-week office posting. Responses are due by {by} or the date stated "
            f"in the official advertisement, whichever is later.",
            "",
            "A 5 percent bid deposit is required with each bid. The successful bidder must furnish "
            "100 percent performance and payment bonds within three days of the award notice. "
            "Award will be made to the lowest responsible and eligible bidder as defined in "
            "M.G.L. c.30 §39M(c). MassDOT Highway Division prequalification is required "
            "(M.G.L. c.81 §8B and 700 CMR 14.00).",
            "",
            "This courtesy copy is being provided to:",
            _firm_list(selected),
            "",
            "BRIDGE", loc, "",
        ]
        if act:
            parts += [act, ""]
        parts += [scope_hdr, findings, "", start, ""]
        parts += [
            "Prevailing wage rates apply to this work under Massachusetts law.",
            "",
            disc,
            "",
            "The official notice will be posted on COMMBUYS, in the Central Register, and in a local "
            "newspaper. Please do not return a bid in reply to this email.",
            "",
        ]

    else:  # unknown cost
        parts += [
            f"{who} is requesting a site visit and a written quote for contractor work on the bridge below. "
            "The cost tier under M.G.L. c.30 §39M is not yet known (no matching bid pay item; a price is "
            "not invented). Your quote and a site visit will help us confirm the appropriate procurement path. "
            f"Please contact this office to arrange a site visit and return a quote by {by}.",
            "",
            "BRIDGE", loc, "",
        ]
        if act:
            parts += [act, ""]
        parts += [scope_hdr, findings, "", start, ""]
        parts += ["Prevailing wage rates apply to this work under Massachusetts law.", "", disc, ""]

    parts += [_timeline.rfp_request_paragraph(bridge, due=deadline), "", "Please contact this office with questions or to arrange access.", "", "Sincerely,", who]
    return "\n".join(parts).rstrip() + "\n"


def firm_bcc(selected: list[dict]) -> str:
    """Addresses for Bcc only — never invent, and never put these in To."""
    return ", ".join(c["email"] for c in selected if c.get("email"))


def template_draft(bridge: dict, selected: list[dict] | None = None, today: date | None = None,
                   contractors: list[dict] | None = None) -> dict:
    contractors = contractors if contractors is not None else load_contractors()
    if selected is None:
        selected = default_selected(bridge, contractors)
    kind = _kind(bridge)
    due = deadline_on(today, bridge)
    return {
        "show": True,
        "source": "template",
        "kind": kind,
        "to": default_to(),
        "cc": "",
        "bcc": firm_bcc(selected),
        "to_placeholder": TO_PLACEHOLDER,
        "subject": _subject(bridge, kind),
        "body": _body(bridge, kind, selected, due),
        "selected": [c["name"] for c in selected],
        "deadline": due.isoformat(),
        "signoff": signoff(bridge),
    }


def draft_for(bridge: dict, selected: list[dict] | None = None, today: date | None = None,
              contractors: list[dict] | None = None) -> dict:
    """Return the draft to show. Clerk file wins when present; otherwise the template."""
    if not needs_draft(bridge):
        return {"show": False}
    contractors = contractors if contractors is not None else load_contractors()
    hook = clerk_path(bridge)
    if hook and selected is None:
        data = json.loads(hook.read_text(encoding="utf-8"))
        chosen = default_selected(bridge, contractors)
        return {
            "show": True,
            "source": "clerk",
            "kind": _kind(bridge),
            "to": data.get("to") or default_to(),
            "cc": data.get("cc") or "",
            "bcc": data.get("bcc") or firm_bcc(chosen),
            "to_placeholder": TO_PLACEHOLDER,
            "subject": data.get("subject") or "",
            "body": data.get("body") or "",
            "selected": data.get("selected") or [c["name"] for c in chosen],
            "deadline": deadline_on(today, bridge).isoformat(),
            "signoff": signoff(bridge),
            "clerk_path": str(hook.relative_to(REPO)) if hook.is_relative_to(REPO) else str(hook),
        }
    return template_draft(bridge, selected=selected, today=today, contractors=contractors)


def write_approved_draft(bdept: str, email_draft: dict) -> Path:
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    p = DRAFTS_DIR / f"{bdept}_contractor_email.txt"
    d = email_draft or {}
    to = d.get("to") or ""
    cc = d.get("cc") or ""
    bcc = d.get("bcc") or ""
    subject = d.get("subject") or ""
    body = d.get("body") or ""
    lines = [f"To: {to}"]
    if cc: lines.append(f"Cc: {cc}")
    if bcc: lines.append(f"Bcc: {bcc}")
    lines += [f"Subject: {subject}", "", body]
    p.write_text(chr(10).join(lines).rstrip() + chr(10), encoding="utf-8")
    return p
