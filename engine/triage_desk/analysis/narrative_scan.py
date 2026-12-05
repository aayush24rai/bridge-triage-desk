#!/usr/bin/env python3
"""Scan the inspection-report text (narratives and photo captions) for wording that suggests a beam or girder has
lost its support, and write data/parsed/narrative_flags_full.csv.

This only FINDS the wording. The engine uses it to add the flag "Engineer review: possible critical". It never
changes the inspector's deficiency code. Needs poppler's pdftotext; the committed CSV is the output of this script.
"""
import csv, re, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import raw_dir, parsed_dir
import pandas as pd

from rules import NARRATIVE_PHRASES as PHRASES

def main():
    raw, parsed = raw_dir(), parsed_dir()
    rep = pd.read_csv(parsed / "reports_full.csv", dtype=str).fillna("")
    rep = rep[(rep.parse_method != "tesseract-ocr") & (rep.is_newest_for_bridge == "Y")]
    rows = []
    for _, r in rep.sort_values("report_id").iterrows():
        pdf = raw / r.report_file
        if not pdf.exists():
            continue
        n = int(r.pages or 0) or 1
        for p in range(1, n + 1):
            txt = subprocess.run(["pdftotext", "-layout", "-f", str(p), "-l", str(p), str(pdf), "-"], capture_output=True, text=True).stdout
            flat = re.sub(r"\s+", " ", txt)
            for m in PHRASES.finditer(flat):
                a, b = max(0, m.start() - 110), min(len(flat), m.end() + 90)
                rows.append({"report_id": r.report_id, "structure_number_008": r.structure_number_008, "report_file": r.report_file,
                             "page": p, "phrase": m.group(0), "snippet": flat[a:b].strip()})
    out = parsed / "narrative_flags_full.csv"
    pd.DataFrame(rows, columns=["report_id", "structure_number_008", "report_file", "page", "phrase", "snippet"]).to_csv(out, index=False)
    print(f"{len(rows)} narrative hits -> {out}")

if __name__ == "__main__":
    main()
