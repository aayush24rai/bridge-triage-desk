#!/usr/bin/env python3
"""Run the engine twice on the 4 test bridges into separate folders and assert identical outputs (SHA-256 of CSVs + workbook cell values)."""
import hashlib, sys, shutil
from pathlib import Path
from openpyxl import load_workbook
sys.path.insert(0, str(Path(__file__).parent))
from triage import run

TEST = ["A-13-024", "C-20-004", "N-14-007", "B-16-586"]
EXPECT = {"A-13-024": "Act now", "C-20-004": "Act now", "N-14-007": "Records disagree, please check", "B-16-586": "No action"}  # Jack B5 (data doc, read 2026-12-05 11:37 ET); B-16-586 is "provisional" in the doc
def digest(d):
    h = hashlib.sha256()
    for f in ["bridge_groups.csv", "actions.csv", "proposed_work_orders.csv"]: h.update((d / f).read_bytes())
    for ws in load_workbook(d / "triage_workbook.xlsx").worksheets:
        for row in ws.iter_rows(values_only=True): h.update(repr(row).encode())
    return h.hexdigest()
base = Path("/tmp/triage_det"); shutil.rmtree(base, ignore_errors=True)
hs = []
for i in (1, 2):
    bg, _ = run(base / f"run{i}", TEST); hs.append(digest(base / f"run{i}"))
ok = hs[0] == hs[1]
lines = [f"run1 sha256={hs[0]}", f"run2 sha256={hs[1]}", f"IDENTICAL={ok}"]
for _, b in bg.iterrows():
    t = b.bridge.split("/")[0]; exp = EXPECT.get(t, "(no expected group: Jack B5 blank)")
    lines.append(f"{b.bridge}: {b.group} | expected {exp} | {'PASS' if exp == b.group else ('n/a' if t not in EXPECT else 'FAIL')} | {b.reason}")
out = Path(__file__).parent / "determinism_test.txt"; out.write_text("\n".join(lines) + "\n"); print("\n".join(lines))
assert ok, "outputs differ between runs"
assert all(bg.set_index(bg.bridge.str.split('/').str[0]).loc[k, "group"] == v for k, v in EXPECT.items()), "test bridge group mismatch vs Jack B5"
