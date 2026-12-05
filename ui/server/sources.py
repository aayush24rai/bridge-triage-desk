"""Resolve evidence / citation source files for the UI.

PDFs are looked up on disk (bundled copies under data/parsed/reports/, and the
raw event folders when present). Public URLs are taken only from the event
SOURCES.csv (copied into PUBLIC_URLS below). No URL is invented: if a file has
no local PDF and no recorded public URL, the route still returns 200 with a
parsed extract (from data/parsed) so the citation is not a dead link.
"""
from __future__ import annotations

import csv
import html
import json
import re
from functools import lru_cache
from pathlib import Path

UI = Path(__file__).resolve().parents[1]
REPO = UI.parent
PARSED = REPO / "data" / "parsed"

# Only URLs recorded in the event dataset SOURCES.csv (and attributable to a
# specific file). The ashfield_*.pdf row points at the Burton Hill Road 2025
# posting, so it is attached only to A-13-025.
PUBLIC_URLS = {
    "ashfield_A-13-025_burton_hill_rd_2025.pdf":
        "https://ashfield.org/DocumentCenter/View/11869/Burton-Hill-Road---South-River-2025",
    "revere_R-05-015_2026-10-21.pdf":
        "https://www.mass.gov/doc/staff-summary-for-the-revere-beach-parkway-over-broadway-bridge-replacement-presented-to-the-massdot-board-on-october-21-2026/download",
    "bernardston_B-10-001_2026-10-21.pdf":
        "https://www.mass.gov/doc/staff-summary-for-the-bernardston-bridge-and-bridge-deck-replacements-presented-to-the-massdot-board-on-october-21-2026/download",
    "deerfield_D-06-001_2026-07-15.pdf":
        "https://www.mass.gov/doc/staff-summary-for-bridge-replacement-upper-road-over-deerfield-river-in-deerfield-presented-to-the-cpc-on-july-15-2026/download",
}

# Map public Ashfield filenames to a bdept for the parsed Inspector JSON.
ASHFIELD_BDEPT = {
    "ashfield_A-13-015_beldingville_rd_2025.pdf": "A-13-015",
    "ashfield_A-13-020.pdf": "A-13-020",
    "ashfield_A-13-023_bullitt_rd_2025.pdf": "A-13-023",
    "ashfield_A-13-024_williamsburg_rd_2025.pdf": "A-13-024",
    "ashfield_A-13-025_burton_hill_rd_2025.pdf": "A-13-025",
    "ashfield_A-13-028_watson_rd_2025.pdf": "A-13-028",
}

PDF_DIRS = [
    PARSED / "reports",
    REPO / "data" / "raw" / "Grokathon-main" / "data" / "bridges" / "docs" / "SIMULATED_inspection_reports",
    REPO / "data" / "raw" / "Grokathon-main" / "data" / "bridges" / "docs" / "SIMULATED_inspection_reports_prior",
    REPO / "data" / "raw" / "Grokathon-main" / "data" / "bridges" / "docs" / "PUBLIC_inspection_reports",
    REPO / "data" / "raw" / "Grokathon-main" / "data" / "bridges" / "docs" / "PUBLIC_bid_tabulations",
]

PARSED_ALLOW = {"reports.csv", "defs.csv", "ashfield-4-reports-2025.json"}

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def safe_filename(name: str) -> str | None:
    name = Path(name or "").name
    if not name or not SAFE_NAME.match(name) or ".." in name:
        return None
    return name


def find_pdf(name: str) -> Path | None:
    name = safe_filename(name)
    if not name or not name.lower().endswith(".pdf"):
        return None
    for d in PDF_DIRS:
        p = d / name
        if p.is_file():
            return p
    return None


def public_url(name: str) -> str | None:
    name = safe_filename(name) or name
    return PUBLIC_URLS.get(name)


def _val(field):
    if isinstance(field, dict):
        return field.get("value")
    return field


@lru_cache(maxsize=1)
def _reports_rows():
    p = PARSED / "reports.csv"
    if not p.exists():
        return []
    with p.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def _defs_rows():
    p = PARSED / "defs.csv"
    if not p.exists():
        return []
    with p.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def _ashfield():
    p = PARSED / "ashfield-4-reports-2025.json"
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def known_source(name: str, extra_names: set[str] | None = None) -> bool:
    name = safe_filename(name)
    if not name:
        return False
    if find_pdf(name) or public_url(name) or name in (extra_names or ()):
        return True
    if name in ASHFIELD_BDEPT or name in PARSED_ALLOW:
        return True
    if any(r.get("file") == name for r in _reports_rows()):
        return True
    return False


def _ashfield_extract(name: str) -> str:
    bdept = ASHFIELD_BDEPT.get(name)
    if not bdept:
        return ""
    rec = next((r for r in _ashfield() if _val(r.get("bdept")) == bdept), None)
    if not rec:
        return f"<p>No parsed Inspector extract is on file for {html.escape(bdept)} (the Inspector JSON covers four of the six 2025 Ashfield reports).</p>"
    ratings = rec.get("ratings_current") or {}
    def rv(k):
        block = ratings.get(k) or {}
        return html.escape(str(_val(block) if not isinstance(block, dict) else (_val(block) if "value" in block else block.get("value", ""))))
    # ratings_current values are often {value, page, quote}
    def rk(k):
        block = ratings.get(k) or {}
        if isinstance(block, dict) and "value" in block:
            page = block.get("page")
            v = html.escape(str(block.get("value")))
            return f"{v}" + (f" <span class='cite'>(p.{html.escape(str(page))})</span>" if page else "")
        return html.escape(str(_val(block) or ""))
    defs = rec.get("deficiencies") or []
    items = []
    for d in defs[:20]:
        if not isinstance(d, dict):
            items.append(f"<li>{html.escape(str(d))}</li>")
            continue
        part = _val(d.get("elem") or d.get("component") or d.get("part") or "")
        desc = _val(d.get("desc") or d.get("description") or d.get("text") or d)
        page = d.get("page")
        items.append(
            "<li>"
            + (f"<b>{html.escape(str(part))}:</b> " if part else "")
            + html.escape(str(desc))
            + (f" <span class='cite'>p.{html.escape(str(page))}</span>" if page else "")
            + "</li>"
        )
    date = html.escape(str(_val(rec.get("inspection_date")) or ""))
    return f"""
      <h2>Parsed extract from the 2025 Ashfield town report ({html.escape(bdept)})</h2>
      <p>Inspection date: {date}. Ratings (current): deck {rk('deck') or rk('r58')},
         super {rk('super') or rk('r59')}, sub {rk('sub') or rk('r60')}.</p>
      <p class="cite">This is a structured extract from data/parsed/ashfield-4-reports-2025.json
         (Inspector output), not a substitute for the original PDF.</p>
      {"<ul>" + "".join(items) + "</ul>" if items else "<p>No deficiency list in the extract.</p>"}
    """


def _csv_extract(name: str) -> str:
    reps = [r for r in _reports_rows() if r.get("file") == name]
    defs = [r for r in _defs_rows() if r.get("file") == name]
    if not reps and not defs:
        return ""
    blocks = []
    for r in reps:
        blocks.append(
            "<h2>Parsed report row (data/parsed/reports.csv)</h2>"
            f"<p><b>{html.escape(r.get('bdept') or '')}</b> · {html.escape(r.get('town') or '')} · "
            f"{html.escape(r.get('date') or '')} · {html.escape(r.get('cycle') or '')} cycle · "
            f"{html.escape(r.get('type') or '')}</p>"
            f"<p>Ratings: deck {html.escape(r.get('r58') or '–')}, "
            f"super {html.escape(r.get('r59') or '–')}, sub {html.escape(r.get('r60') or '–')}, "
            f"channel {html.escape(r.get('r61') or '–')}, culvert {html.escape(r.get('r62') or '–')}. "
            f"Status {html.escape(r.get('status') or '–')}. Scour {html.escape(r.get('scour') or '–')}.</p>"
            f"<p>Recommendations: {html.escape(r.get('recs') or '')}</p>"
        )
    if defs:
        lis = []
        for d in defs:
            lis.append(
                f"<li><b>{html.escape(d.get('comp') or '')} / {html.escape(d.get('elem') or '')}:</b> "
                f"{html.escape(d.get('desc') or '')} "
                f"<span class='cite'>{html.escape(d.get('sev') or '')} · {html.escape(d.get('urg') or '')}"
                f"{(' · ' + html.escape(d.get('qty') or '') + ' ' + html.escape(d.get('unit') or '')) if d.get('qty') else ''}"
                f"</span></li>"
            )
        blocks.append("<h2>Findings (data/parsed/defs.csv)</h2><ul>" + "".join(lis) + "</ul>")
    blocks.append(
        "<p class='cite'>Simulated reports are synthetic stand-ins watermarked "
        "“SYNTHETIC - NOT A REAL INSPECTION”. This extract is shown when the PDF "
        "itself is not being displayed.</p>"
    )
    return "\n".join(blocks)


def extract_html(name: str, page=None) -> str:
    """A small HTML page for a citation when we are not serving the raw PDF."""
    name = safe_filename(name) or (name or "source")
    url = public_url(name)
    page_s = html.escape(str(page)) if page not in (None, "") else None
    pub = (
        f"<p><b>Public source:</b> <a href='{html.escape(url)}' target='_blank' rel='noopener'>{html.escape(url)}</a></p>"
        if url else
        "<p>No public URL is recorded for this file in the event SOURCES.csv. "
        "The filename is shown as plain text in citations when nothing local can be served; "
        "this page is the parsed extract so the in-app link is not dead.</p>"
    )
    body = _csv_extract(name) or _ashfield_extract(name) or (
        "<p>No parsed extract is on file for this name (it was not in reports.csv, "
        "defs.csv, or the Ashfield Inspector JSON).</p>"
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{html.escape(name)}</title>
<style>
  body{{font:15px/1.45 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#17212b;
       max-width:820px;margin:24px auto;padding:0 16px}}
  h1{{font-size:20px}} h2{{font-size:15px;margin-top:1.4em}}
  .cite{{color:#6b7785;font-size:13px}} a{{color:#0b3d6e}}
  ul{{padding-left:1.2em}}
</style></head><body>
  <p class="cite">MassDOT Bridge Triage Desk · source citation</p>
  <h1>{html.escape(name)}</h1>
  {"<p>Cited page: " + page_s + "</p>" if page_s else ""}
  {pub}
  {body}
  <p class="cite"><a href="/files/parsed/reports.csv">reports.csv</a> ·
     <a href="/files/parsed/defs.csv">defs.csv</a> ·
     <a href="/files/SOURCES.md">UI sources</a> ·
     <a href="/files/CONTEXT.md">CONTEXT.md</a></p>
</body></html>
"""


def evidence_names(bridges) -> set[str]:
    """Filenames cited in evidence / report_ratings.source across a bridges list."""
    out: set[str] = set()
    pat = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*\.pdf)")
    for b in bridges or []:
        for e in b.get("evidence") or []:
            fn = safe_filename(str(e.get("source") or ""))
            if fn:
                out.add(fn)
        m = pat.search(str((b.get("report_ratings") or {}).get("source") or ""))
        if m:
            fn = safe_filename(m.group(1))
            if fn:
                out.add(fn)
    return out
