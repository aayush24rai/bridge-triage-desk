"""Resolve data and output paths for the triage engine.

Overrides (environment variables):
  TRIAGE_REPO    repository root (directory that contains engine/ and data/)
  TRIAGE_RAW     folder with DERIVED_bridges.csv, SIMULATED_*.csv, etc.
  TRIAGE_PARSED  folder with reports_full.csv, defs_full.csv, conflicts_full.csv
  TRIAGE_OUT     folder for native engine CSVs and the workbook

Default RAW location after unzipping the event zip into data/raw/:
  data/raw/Grokathon-main/data/bridges/
"""
from __future__ import annotations
import os
from pathlib import Path

def repo_root() -> Path:
    env = os.environ.get("TRIAGE_REPO")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve().parent
    for p in (here, *here.parents):
        if (p / "data" / "parsed").is_dir() and (p / "engine").is_dir():
            return p
    return here.parents[1]

def raw_dir() -> Path:
    env = os.environ.get("TRIAGE_RAW")
    if env:
        p = Path(env).resolve()
        if (p / "DERIVED_bridges.csv").exists():
            return p
        raise FileNotFoundError(f"TRIAGE_RAW={p} does not contain DERIVED_bridges.csv")
    root = repo_root()
    seen = []
    preferred = [
        root / "data" / "raw" / "Grokathon-main" / "data" / "bridges",
        root / "data" / "raw" / "Grokathon" / "data" / "bridges",
        root / "data" / "raw" / "data" / "bridges",
    ]
    raw = root / "data" / "raw"
    found = []
    if raw.is_dir():
        found = [p.parent for p in raw.rglob("DERIVED_bridges.csv")]
    for c in preferred + found:
        if c in seen:
            continue
        seen.append(c)
        if (c / "DERIVED_bridges.csv").exists():
            return c
    raise FileNotFoundError(
        "Bridge source data not found. Unzip the event zip into data/raw/ "
        "(expected data/raw/Grokathon-main/data/bridges/DERIVED_bridges.csv) "
        "or set TRIAGE_RAW to that folder."
    )

def parsed_dir() -> Path:
    env = os.environ.get("TRIAGE_PARSED")
    if env:
        return Path(env).resolve()
    return repo_root() / "data" / "parsed"

def out_dir() -> Path:
    env = os.environ.get("TRIAGE_OUT")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parent / "out"

def context_out_dir() -> Path:
    return repo_root() / "engine" / "output"

def decision_log_path() -> Path:
    """The ONE shared decision log (same file engine/decision_log.py and the UI use)."""
    env = os.environ.get("DECISION_LOG_PATH")
    return Path(env).resolve() if env else repo_root() / "engine" / "output" / "decision_log.csv"
