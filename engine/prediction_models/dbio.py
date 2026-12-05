"""Read model inputs from the Grokathon bridges.sqlite; write pred_* output tables back.

The official Enlaye/Grokathon `data/bridges/bridges.sqlite` is the intended source of truth.
If --db / TRIAGE_DB points at a readable sqlite that already has the input tables, that file is
used as-is (existing tables are never altered). If the path is missing or the file is not a
readable sqlite (a GitHub-contents fetch of the official binary arrived malformed), a local
copy is built from the same-repo CSVs next to it (data/raw/.../bridges.sqlite, not committed).

Inspection-report inputs (data/parsed/defs_full.csv, engine/triage_desk/out/bridge_groups.csv)
are not in the bridges database and still come from the triage engine outputs.
"""
from __future__ import annotations
import os, sqlite3, datetime as dt
from pathlib import Path
import pandas as pd

# logical name -> (possible table names in a Grokathon sqlite, CSV filename)
SOURCES = {
    "rating_history": (["DERIVED_rating_history", "derived_rating_history", "rating_history"], "DERIVED_rating_history.csv"),
    "bridges": (["DERIVED_bridges", "derived_bridges", "bridges"], "DERIVED_bridges.csv"),
    "elements": (["DERIVED_elements", "derived_elements", "elements"], "DERIVED_elements.csv"),
    "projects": (["DERIVED_projects", "derived_projects", "projects"], "DERIVED_projects.csv"),
    "unit_costs": (["DERIVED_unit_costs", "derived_unit_costs", "unit_costs"], "DERIVED_unit_costs.csv"),
    "storm_events": (["PUBLIC_storm_events", "public_storm_events", "storm_events"], "PUBLIC_storm_events.csv"),
    "work_orders": (["SIMULATED_work_orders", "simulated_work_orders", "work_orders"], "SIMULATED_work_orders.csv"),
}

CSV_TABLE_NAME = {k: v[0][0] for k, v in SOURCES.items()}  # canonical table name when we build a DB
MODEL_VERSION = "prediction-models-pkg-db-1"
# outputs we own; only these are dropped/replaced
PRED_TABLES = (
    "pred_bridge_risk",
    "pred_deterioration",
    "pred_pricing",
    "pred_rank_comparison",
    "pred_backtest_summary",
    "pred_run_log",
)

_FALLBACKS = []  # list of {logical, table, source} recorded this run
_DB_PATH = None


def fallbacks():
    return list(_FALLBACKS)


def db_path():
    return _DB_PATH


def list_tables(conn):
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1").fetchall()
    return [r[0] for r in rows]


def is_readable_sqlite(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 100:
            return False
        if path.read_bytes()[:16] != b"SQLite format 3\x00":
            return False
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            return True
        finally:
            con.close()
    except Exception:
        return False


def _build_from_csvs(db: Path, raw: Path):
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    try:
        for logical, (names, csv_name) in SOURCES.items():
            csv = raw / csv_name
            if not csv.exists():
                continue
            df = pd.read_csv(csv, dtype=str, keep_default_na=False, na_values=[""])
            # unit costs and storm events have numeric columns used as numbers; let pandas infer
            df = pd.read_csv(csv)
            df.to_sql(names[0], con, index=False, if_exists="replace")
        con.execute("CREATE TABLE IF NOT EXISTS _db_build_note (note TEXT, built_at TEXT)")
        con.execute(
            "INSERT INTO _db_build_note VALUES (?, ?)",
            (
                "Built locally from Enlaye/Grokathon data/bridges CSVs because a binary fetch of bridges.sqlite was not a readable sqlite. Existing table names follow the CSV stems. Not committed.",
                dt.datetime.now().isoformat(timespec="seconds"),
            ),
        )
        con.commit()
    finally:
        con.close()


def resolve_db(explicit=None, raw: Path | None = None) -> Path:
    """Return a usable sqlite path, building from CSVs if needed."""
    global _DB_PATH
    raw = Path(raw) if raw else Path(os.environ.get("TRIAGE_RAW", "data/raw/Grokathon-main/data/bridges"))
    cand = Path(explicit or os.environ.get("TRIAGE_DB") or (raw / "bridges.sqlite"))
    if is_readable_sqlite(cand):
        _DB_PATH = cand.resolve()
        return _DB_PATH
    # If a file exists but is unreadable, write alongside it as bridges.local.sqlite
    dest = cand if not cand.exists() else cand.with_name("bridges.local.sqlite")
    _build_from_csvs(dest, raw)
    _DB_PATH = dest.resolve()
    return _DB_PATH


def connect(path: Path | None = None):
    p = Path(path or _DB_PATH)
    return sqlite3.connect(p)


def _match_table(conn, aliases):
    have = {t.lower(): t for t in list_tables(conn)}
    for a in aliases:
        if a.lower() in have:
            return have[a.lower()]
    return None


def load_source(logical: str, raw: Path | None = None, conn=None) -> pd.DataFrame:
    """Load one logical input: sqlite table first, CSV fallback if the table is absent."""
    raw = Path(raw) if raw else Path(os.environ.get("TRIAGE_RAW", "data/raw/Grokathon-main/data/bridges"))
    aliases, csv_name = SOURCES[logical]
    own = conn is None
    if own:
        if _DB_PATH is None:
            resolve_db(raw=raw)
        conn = connect()
    try:
        table = _match_table(conn, aliases)
        if table:
            df = pd.read_sql_query(f'SELECT * FROM "{table}"', conn)
            _FALLBACKS.append({"logical": logical, "table": table, "source": "sqlite"})
            return df
        csv = raw / csv_name
        if not csv.exists():
            raise FileNotFoundError(f"{logical}: no table {aliases} in {_DB_PATH} and no CSV {csv}")
        _FALLBACKS.append({"logical": logical, "table": None, "source": f"csv:{csv_name}"})
        return pd.read_csv(csv)
    finally:
        if own:
            conn.close()


def write_predictions(out_dir: Path, conn=None, model_version=MODEL_VERSION):
    """Replace pred_* tables only. Does not touch any other table."""
    out_dir = Path(out_dir)
    run_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    own = conn is None
    if own:
        conn = connect()
    try:
        def add_meta(df):
            d = df.copy()
            d.insert(0, "model_version", model_version)
            d.insert(0, "run_at", run_at)
            return d

        mapping = {
            "pred_bridge_risk": out_dir / "priority_inputs.csv",
            "pred_deterioration": out_dir / "deterioration.csv",
            "pred_pricing": out_dir / "pricing.csv",
            "pred_rank_comparison": out_dir / "rank_comparison.csv",
        }
        written = []
        for table, path in mapping.items():
            if not path.exists():
                continue
            df = add_meta(pd.read_csv(path))
            df.to_sql(table, conn, index=False, if_exists="replace")
            written.append((table, len(df)))

        # compact backtest / pricing metrics as key-value rows
        rows = []
        metrics = out_dir / "metrics.json"
        if metrics.exists():
            import json
            m = json.loads(metrics.read_text())
            flat = {
                "accuracy_line": m.get("accuracy_line"),
                "within2": m.get("within2"),
                "n_dropped": m.get("n_dropped"),
                "naive_within2": m.get("naive_within2"),
                "band_coverage": m.get("band_coverage"),
                "n_eval": m.get("n_eval"),
                "output_mode": m.get("output_mode"),
                "prob_model_used": m.get("prob_model_used"),
            }
            pr = m.get("pricing") or {}
            flat["pricing_loo_mdape"] = pr.get("loo_mdape")
            flat["pricing_loo_n"] = pr.get("loo_n")
            hb = (m.get("hazard_backtest") or {}).get("5") or {}
            flat["hazard_5y_brier"] = hb.get("brier")
            flat["hazard_5y_brier_base"] = hb.get("brier_base")
            flat["hazard_5y_auc"] = hb.get("auc")
            for k, v in flat.items():
                rows.append({"metric": k, "value": None if v is None else str(v)})
        if rows:
            add_meta(pd.DataFrame(rows)).to_sql("pred_backtest_summary", conn, index=False, if_exists="replace")
            written.append(("pred_backtest_summary", len(rows)))

        log = pd.DataFrame([{
            "run_at": run_at,
            "model_version": model_version,
            "db_path": str(_DB_PATH),
            "input_sources": "; ".join(f"{x['logical']}={x['source']}" + (f":{x['table']}" if x.get("table") else "") for x in _FALLBACKS),
            "tables_written": ", ".join(t for t, _ in written),
        }])
        # append-only run log
        log.to_sql("pred_run_log", conn, index=False, if_exists="append")
        conn.commit()
        return {"run_at": run_at, "model_version": model_version, "written": written, "db": str(_DB_PATH)}
    finally:
        if own:
            conn.close()
