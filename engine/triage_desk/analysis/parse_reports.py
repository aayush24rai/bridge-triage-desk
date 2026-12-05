#!/usr/bin/env python3
"""Parse every bridge inspection report PDF into reports.csv + defs.csv.

Sources (repo Enlaye/Grokathon @ a317261, data/bridges/docs):
  SIMULATED_inspection_reports (61), SIMULATED_inspection_reports_prior (29),
  PUBLIC_inspection_reports (9, real MassDOT forms), SIMULATED_scanned (10, OCR via tesseract).
Simulated PDFs are parsed with word bounding boxes (pdftotext -bbox) so table rows stay aligned;
watermark glyphs (tall, rotated) are filtered out. Deterministic: same inputs -> same outputs.
"""
import csv, re, subprocess, html, os, glob
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
from paths import raw_dir, parsed_dir
from collections import defaultdict

REPO = raw_dir()
DOCS = REPO / "docs"
OUT = parsed_dir()  # reports/defs/conflicts live here; analysis extras also written here unless ANALYSIS_OUT is used
OCR = _Path(__file__).resolve().parent / "ocr"
SEV = {"Minor", "Moderate", "Severe", "Critical"}
URG = {"Immediate", "ASAP", "Prioritize", "Schedule"}
MONTHS = {m: i for i, m in enumerate(["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"], 1)}

def iso(datestr):
    m = re.match(r"([A-Za-z]{3})[a-z]*\.? (\d{1,2}), (\d{4})", datestr.strip())
    if not m: return ""
    return f"{m.group(3)}-{MONTHS[m.group(1).upper()]:02d}-{int(m.group(2)):02d}"

def bbox_pages(pdf):
    raw = subprocess.run(["pdftotext", "-bbox", str(pdf), "-"], capture_output=True, text=True).stdout
    pages = []
    for pg in raw.split("<page ")[1:]:
        words = []
        for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', pg):
            x0, y0, x1, y1 = map(float, m.groups()[:4])
            if (y1 - y0) > 12:  # watermark glyphs are tall/rotated
                continue
            words.append((round(y0, 1), x0, x1, html.unescape(m.group(5))))
        pages.append(sorted(words))
    return pages

def lines_of(words):
    d = defaultdict(list)
    for y, x0, x1, t in words:
        d[y].append((x0, x1, t))
    return [(y, sorted(v)) for y, v in sorted(d.items())]

def find(words, text, after_y=-1):
    for y, x0, x1, t in words:
        if t == text and y > after_y:
            return (y, x0, x1)
    return None

def parse_simulated(pdf, source):
    pages = bbox_pages(pdf)
    plain = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout
    rec = {"source_folder": source, "report_file": f"docs/{source}/{pdf.name}", "pages": len(pages), "parse_method": "pdftotext-bbox", "parse_status": "ok", "ratings_page": 1}
    p1 = pages[0]
    L = lines_of(p1)
    alltext = " ".join(t for _, _, _, t in p1)
    m = re.search(r"\b([A-Z]-\d{2}-\d{3})\b", alltext); rec["br_dept_no"] = m.group(1) if m else ""
    m = re.search(r"\b([A-Z]\d{5}[0-9A-Z]{3}[A-Z]{3}[0-9A-Z]{3})\b", alltext); rec["structure_number_008"] = m.group(1) if m else ""
    rec["bin"] = rec["structure_number_008"][6:9]
    m = re.search(r"\b([A-Z]{3} \d{2}, \d{4})\b", alltext); rec["report_date"] = iso(m.group(1)) if m else ""
    # report type: first line containing INSPECTION near top
    for y, ws in L:
        s = " ".join(t for _, _, t in ws)
        if s.endswith("INSPECTION") and "FIELD REPORT" not in s:
            rec["report_type"] = s; break
    # value under a header label: nearest word below label with overlapping x
    def under(label_word, label_y_hint=None):
        cand = [w for w in p1 if w[3] == label_word]
        if not cand: return ""
        ly, lx0, lx1 = cand[0][0], cand[0][1], cand[0][2]
        below = [w for w in p1 if ly < w[0] < ly + 25 and abs(w[1] - lx0) < 30]
        below.sort()
        return below[0][3] if below else ""
    # 41 - STATUS and 113 - SCOUR CRIT. labels: values sit under the "41"/"113" label start
    def under_label(prefix):
        for y, ws in L:
            for i, (x0, x1, t) in enumerate(ws):
                if t == prefix and i + 2 < len(ws) and ws[i+1][2] == "-":
                    below = sorted([w for w in p1 if y < w[0] < y + 25 and abs(w[1] - x0) < 25])
                    return below[0][3] if below else ""
        return ""
    rec["status_041"] = under_label("41")
    rec["scour_113"] = under_label("113")
    rec["adt_029"] = under_label("29")
    # condition ratings: RATING column, between CONDITION RATINGS and DEFICIENCY SUMMARY
    r_hdr = find(p1, "RATING"); d_hdr = find(p1, "DEFICIENCY")
    ratings = []
    if r_hdr and d_hdr:
        ratings = [t for y, x0, x1, t in p1 if r_hdr[0] < y < d_hdr[0] and abs(x0 - r_hdr[1]) < 8 and re.fullmatch(r"[0-9N]", t)]
    for k, v in zip(["deck_058", "super_059", "sub_060", "channel_061", "culvert_062"], ratings + [""] * 5):
        rec[k] = v
    if len(ratings) != 5: rec["parse_status"] = f"ratings_found={len(ratings)}"
    m = re.search(r"current frequency of (\d+) months", plain); rec["inspect_freq_months"] = m.group(1) if m else ""
    rec["fracture_critical_flag"] = "Y" if re.search(r"fracture critical member:?\s*\(?Y", plain, re.I) else ("" )
    rec["posting_text"] = "; ".join(sorted(set(re.findall(r"posting required: [^.]+", plain.replace("\n", " ")))))
    # deficiencies: table on whichever page has DEFICIENCY SUMMARY
    defs = []
    for pi, words in enumerate(pages, 1):
        hdr = find(words, "SEVERITY"); foot = find(words, "Severity:")
        top = find(words, "DEFICIENCY")
        if not (hdr and top): continue
        ybot = foot[0] if foot else 1e9
        cols = {n: find(words, n, top[0]) for n in ["COMPONENT", "DESCRIPTION", "QTY", "SEVERITY", "URGENCY"]}
        rows = defaultdict(dict)
        for y, x0, x1, t in words:
            if not (hdr[0] < y < ybot): continue
            if x0 < cols["COMPONENT"][1] - 2: key = "num"
            elif x0 < cols["DESCRIPTION"][1] - 2: key = "component"
            elif x0 < cols["QTY"][1] - 2: key = "description"
            elif x0 < cols["SEVERITY"][1] - 2: key = "qty"
            elif x0 < cols["URGENCY"][1] - 2: key = "severity"
            else: key = "urgency"
            rows[y].setdefault(key, []).append(t)
        # merge wrapped lines (rows without severity) into previous row
        merged = []
        for y in sorted(rows):
            r = {k: " ".join(v) for k, v in rows[y].items()}
            if "severity" in r or not merged:
                r["page"] = pi; merged.append(r)
            else:
                for k, v in r.items():
                    merged[-1][k] = (merged[-1].get(k, "") + " " + v).strip()
        for r in merged:
            comp = r.get("component", "")
            cat, _, elem = comp.partition(" / ")
            defs.append({"def_no": r.get("num", ""), "component": cat.strip(), "element": elem.strip(),
                         "description": r.get("description", ""), "qty": r.get("qty", ""),
                         "severity": r.get("severity", ""), "urgency": r.get("urgency", ""), "page": pi})
        break
    return rec, defs

# ---------- public MassDOT forms ----------
PUB_CODE = {"M": "Minor", "S": "Severe", "C": "Critical"}
PUB_URG = {"I": "Immediate", "A": "ASAP", "P": "Prioritize", "S": "Schedule"}
def parse_public(pdf):
    rec = {"source_folder": "PUBLIC_inspection_reports", "report_file": f"docs/PUBLIC_inspection_reports/{pdf.name}", "parse_method": "pdftotext-layout", "parse_status": "ok"}
    npages = int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout).group(1))
    rec["pages"] = npages
    allt = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
    pg = allt.split("\f")
    form_page = next((i for i, t in enumerate(pg) if "STRUCTURES INSPECTION FIELD REPORT" in t and "8.-STRUCTURE NO." in t), 0)
    p1 = pg[form_page]
    rec["ratings_page"] = form_page + 1
    m = re.search(r"\b([A-Z])(\d{2})(\d{3})-([0-9A-Z]{3})-([A-Z]{3})-([A-Z]{3})\b", p1)
    if m:
        rec["structure_number_008"] = f"{m.group(1)}{m.group(2)}{m.group(3)}{m.group(4)}{m.group(5)}{m.group(6)}"
        rec["br_dept_no"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"; rec["bin"] = m.group(4)
    else:
        rec.update(structure_number_008="", br_dept_no="", bin="")
    tm = re.search(r"^\s*(ROUTINE INSPECTION|OTHER INSPECTION|SPECIAL[A-Z ]*INSPECTION)", p1, re.M)
    rec["report_type"] = tm.group(1) if tm else ""
    dates = re.findall(r"\b([A-Z][A-Za-z]{2} \d{1,2}, \d{4})\b", p1)
    # 'OTHER INSPECTION' forms list routine date then this inspection's date; take the latest
    isod = sorted(iso(d) for d in dates if iso(d))
    rec["report_date"] = isod[-1] if isod else ""
    sm = re.search(r"\b([A-Z]):(OPEN|POSTED|CLOSED|[A-Z ]+?)\s{2,}", p1); rec["status_041"] = sm.group(1) if sm else ""
    lines = p1.splitlines()
    ratings = ["", "", ""]
    for i, l in enumerate(lines):
        if re.search(r"ITEM 58\s+ITEM 59\s+ITEM 60", l) and i + 1 < len(lines):
            v = re.findall(r"\b([0-9N])\b", lines[i + 1])
            if len(v) >= 3: ratings = v[:3]
            else:
                blk = "\n".join(lines[i + 1:i + 4])
                got = dict(re.findall(r"(DECK|SUPERSTRUCTURE|SUBSTRUCTURE)\s+D\s+([0-9N])", blk))
                if len(got) == 3: ratings = [got["DECK"], got["SUPERSTRUCTURE"], got["SUBSTRUCTURE"]]
            break
    else:
        om = re.search(r"\(Overall Current Condition\)\s+([0-9N])\s+([0-9N])\s+([0-9N])\s+([0-9N])", allt)
        if om: ratings = list(om.groups()[:3]); rec["channel_061"] = om.group(4)
    rec["deck_058"], rec["super_059"], rec["sub_060"] = ratings
    rec.setdefault("channel_061", "")
    cm = re.search(r"I-61[^\n]*\n?[^\n]*?\b", "")  # channel from page-1 grid not reliably placed; left blank unless OTHER form
    rec["culvert_062"] = ""
    fm = re.search(r"Any Fracture Critical Member:\s*\(Y/N\)\s+([YN])", p1); rec["fracture_critical_flag"] = fm.group(1) if fm else ""
    rec["scour_113"] = ""; rec["inspect_freq_months"] = ""; rec["adt_029"] = ""
    rec["posting_text"] = ""
    pm = re.search(r"Actual Posting\s+(\d+)\s+(\d+)\s+(\d+)", allt)
    if pm: rec["posting_text"] = f"Actual posting H/3/3S2 = {pm.group(1)}/{pm.group(2)}/{pm.group(3)} tons"
    if not rec["structure_number_008"] or not any(ratings): rec["parse_status"] = "partial: non-standard form, ratings/ID not on page 1"
    # page-1 element DEF codes (e.g. 'S-P' = Severe, Prioritize)
    defs = []
    pat = re.compile(r"((?:\d{1,2}\.\s?|[a-z]\.\s)[A-Za-z][A-Za-z'&/,.-]*(?: [A-Za-z'&/,.-]+)*)\s{2,}(?:(?:N|Dive|[0-9])\s+)?([0-9NXH])\s+([MSC](?:-[SH])?-[IAPS])\b")
    for l in lines:
        for m in pat.finditer(l):
            code = m.group(3); sev = PUB_CODE[code[0]]; urg = PUB_URG[code[-1]]
            if code.startswith("C-S"): sev = "Critical (structural)"
            if code.startswith("C-H"): sev = "Critical (hazard)"
            defs.append({"def_no": "", "component": "", "element": m.group(1).strip(), "description": f"element rating {m.group(2)}; code {code}",
                         "qty": "", "severity": sev, "urgency": urg, "page": form_page + 1})
    # OTHER/special member tables: 'Item 60.1.a - Pedestals ... 4 2 Not Rated S-A'
    for m in re.finditer(r"(Item \d+\.[\w.]+) -[^\n]*\n\s*([A-Za-z ]+?)\s{2,}[YN]\s+[YN0-9]\s+(\d)\s+(\d)[^\n]*?([MSC]-[IAPS])", allt):
        code = m.group(5)
        defs.append({"def_no": "", "component": m.group(1), "element": m.group(2).strip(), "description": f"member condition previous {m.group(3)} -> present {m.group(4)}; code {code}",
                     "qty": "", "severity": PUB_CODE[code[0]], "urgency": PUB_URG[code[-1]], "page": 1})
    return rec, defs

# ---------- scanned (OCR text) ----------
def parse_scanned(pdf):
    rec = {"source_folder": "SIMULATED_scanned", "report_file": f"docs/SIMULATED_scanned/{pdf.name}", "parse_method": "tesseract-ocr", "parse_status": "ok"}
    pages = sorted(glob.glob(str(OCR / f"{pdf.stem}-*.txt")), key=lambda p: int(re.search(r"-(\d+)\.txt$", p).group(1)))
    rec["pages"] = len(pages); rec["ratings_page"] = 1
    fm0 = re.match(r"([A-Z]-\d{2}-\d{3})_([0-9A-Z]{3})_.*_(\d{4}-\d{2}-\d{2})_SCANNED", pdf.stem)
    rec["br_dept_no"], rec["bin"] = fm0.group(1), fm0.group(2); rec["report_date"] = fm0.group(3)
    if not pages:
        rec["parse_status"] = "not parsed: no OCR text"; return rec, []
    texts = [Path(p).read_text(errors="replace") for p in pages]
    t = "\n".join(texts)
    fm = re.match(r"([A-Z]-\d{2}-\d{3})_([0-9A-Z]{3})_.*_(\d{4}-\d{2}-\d{2})_SCANNED", pdf.stem)
    rec["br_dept_no"], rec["bin"], fname_date = fm.groups()
    m = re.search(r"\b([A-Z]\d{5}[0-9A-Z]{3}[A-Z]{3}[0-9A-Z]{3})\b", t.replace("O", "0").replace(" ", "")) 
    rec["structure_number_008"] = ""
    m = re.search(r"\b([A-Z]{3} \d{2}, \d{4})\b", t); rec["report_date"] = iso(m.group(1)) if m else fname_date
    rec["report_type"] = "ROUTINE INSPECTION" if "ROUTINE" in t else ""
    def rating(label):  # OCR is noisy: accept only a clean single digit/N token on the same line, else blank
        m = re.search(r"^[^\n]*?" + label + r"[ |:_\-—=]*\|?\s*([0-9N])\s*[|_ ][^\n]*$", t, re.M)
        return m.group(1) if m else ""
    rec["deck_058"] = rating(r"\bDECK"); rec["super_059"] = rating(r"SUPERSTRUCTURE"); rec["sub_060"] = rating(r"SUBSTRUCTURE")
    rec["channel_061"] = rating(r"CHANNEL PROTECTION"); rec["culvert_062"] = rating(r"CULVERT")
    m = re.search(r"current frequency of (\d+) months", t); rec["inspect_freq_months"] = m.group(1) if m else ""
    rec["status_041"] = ""; rec["scour_113"] = ""; rec["adt_029"] = ""; rec["fracture_critical_flag"] = ""; rec["posting_text"] = ""
    defs = []
    for pi, pt in enumerate(texts, 1):
        for m in re.finditer(r"(DECK|SUPER|SUB|CHANNEL|CULVERT)\s*/\s*([A-Za-z]+)[^\n]*?\|?\s*(\S[^|\n]*?)\s*\|[^\n]*?(Minor|Moderate|Severe|Critical)\W+(Immediate|ASAP|Prioritize|Schedule)", pt):
            defs.append({"def_no": "", "component": m.group(1), "element": m.group(2).strip(), "description": "OCR: " + m.group(3).strip(), "qty": "",
                         "severity": m.group(4), "urgency": m.group(5), "page": pi})
    if not any(rec[k] for k in ["deck_058", "super_059", "sub_060"]): rec["parse_status"] = "partial: OCR ratings not found"
    return rec, defs

def _keep_inspector():
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1]))
    import pandas as pd
    from inspector import merge_inspector_rows
    from paths import parsed_dir
    parsed = parsed_dir()
    if not (parsed / "reports_full.csv").exists():
        return
    rep = pd.read_csv(parsed / "reports_full.csv", dtype=str).fillna("")
    dfs = pd.read_csv(parsed / "defs_full.csv", dtype=str).fillna("")
    rep, dfs = merge_inspector_rows(rep, dfs, parsed)
    rep.to_csv(parsed / "reports_full.csv", index=False)
    dfs.to_csv(parsed / "defs_full.csv", index=False)

def main():
    reports, defs = [], []
    jobs = [(p, "SIMULATED_inspection_reports", parse_simulated) for p in sorted((DOCS / "SIMULATED_inspection_reports").glob("*.pdf"))]
    jobs += [(p, "SIMULATED_inspection_reports_prior", parse_simulated) for p in sorted((DOCS / "SIMULATED_inspection_reports_prior").glob("*.pdf"))]
    for pdf, src, fn in jobs:
        r, d = fn(pdf, src); reports.append(r); defs += [dict(x, report_file=r["report_file"]) for x in d]; r["n_deficiencies"] = len(d)
    for pdf in sorted((DOCS / "PUBLIC_inspection_reports").glob("*.pdf")):
        r, d = parse_public(pdf); reports.append(r); defs += [dict(x, report_file=r["report_file"]) for x in d]; r["n_deficiencies"] = len(d)
    for pdf in sorted((DOCS / "SIMULATED_scanned").glob("*.pdf")):
        r, d = parse_scanned(pdf); reports.append(r); defs += [dict(x, report_file=r["report_file"]) for x in d]; r["n_deficiencies"] = len(d)
    # fill structure number from DB via BR.DEPT.NO + BIN when missing
    db = {}
    with open(REPO / "DERIVED_bridges.csv", newline="") as f:
        for row in csv.DictReader(f):
            s = row["STRUCTURE_NUMBER_008"]; db[(f"{s[0]}-{s[1:3]}-{s[3:6]}", s[6:9])] = s
    for r in reports:
        if not r.get("structure_number_008"):
            r["structure_number_008"] = db.get((r.get("br_dept_no"), r.get("bin")), "")
        r["in_200_bridge_set"] = "Y" if r["structure_number_008"] in db.values() else "N"
        r["report_id"] = Path(r["report_file"]).stem
    # newest-report flag per bridge (excluding prior-cycle folder never newest if a current exists)
    best = {}
    for r in reports:
        s = r["structure_number_008"]
        if not s or not r.get("report_date"): continue
        if s not in best or r["report_date"] > best[s]["report_date"] or (r["report_date"] == best[s]["report_date"] and r["parse_method"] != "tesseract-ocr" and best[s]["parse_method"] == "tesseract-ocr"):
            best[s] = r
    for r in reports:
        r["is_newest_for_bridge"] = "Y" if best.get(r["structure_number_008"]) is r else "N"
    rid = {r["report_file"]: r for r in reports}
    for i, d in enumerate(defs, 1):
        r = rid[d["report_file"]]
        d.update(def_id=f"D{i:04d}", report_id=r["report_id"], structure_number_008=r["structure_number_008"], br_dept_no=r.get("br_dept_no", ""), bin=r.get("bin", ""), report_date=r.get("report_date", ""), source_folder=r["source_folder"])
    rcols = ["report_id", "structure_number_008", "br_dept_no", "bin", "report_date", "report_type", "source_folder", "report_file", "pages", "ratings_page",
             "deck_058", "super_059", "sub_060", "channel_061", "culvert_062", "status_041", "scour_113", "inspect_freq_months", "adt_029",
             "fracture_critical_flag", "posting_text", "n_deficiencies", "is_newest_for_bridge", "in_200_bridge_set", "parse_method", "parse_status"]
    dcols = ["def_id", "report_id", "structure_number_008", "br_dept_no", "bin", "report_date", "source_folder", "def_no", "component", "element",
             "description", "qty", "severity", "urgency", "page", "report_file"]
    with open(OUT / "reports_full.csv", "w", newline="") as f:
        w = csv.DictWriter(f, rcols, extrasaction="ignore"); w.writeheader(); w.writerows(reports)
    with open(OUT / "defs_full.csv", "w", newline="") as f:
        w = csv.DictWriter(f, dcols, extrasaction="ignore"); w.writeheader(); w.writerows(defs)
    print(f"reports={len(reports)} defs={len(defs)}")
    _keep_inspector()

if __name__ == "__main__":
    main()


# Keep Inspector bot rows when this script is re-run (it only parses PDFs).
