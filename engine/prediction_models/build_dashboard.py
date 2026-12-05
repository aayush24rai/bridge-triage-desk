#!/usr/bin/env python3
"""Build a self-contained SME dashboard from prediction-model and triage outputs.

    python3 engine/prediction_models/build_dashboard.py   # from repo root

Reads (does not re-fit models):
  engine/prediction_models/out/rank_comparison.csv
  engine/prediction_models/out/metrics.json
  engine/prediction_models/out/demo_bridges.md
  engine/prediction_models/out/criteria_legend.md
  engine/prediction_models/out/backtest_summary.md
  engine/prediction_models/out/pricing_metrics.md

Writes:
  engine/prediction_models/out/dashboard.html
"""
from __future__ import annotations
import json, math, os, re, sys
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ.get("PRED_OUT", HERE / "out"))

WEIGHTS = dict(report_rating=0.30, findings=0.20, elements=0.15, trend=0.10,
               age=0.10, storm=0.10, work_orders=0.05)


def clean(v):
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return None
    if isinstance(v, (np.floating,)):
        if np.isnan(v) or np.isinf(v):
            return None
        return float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if pd.isna(v):
        return None
    if isinstance(v, str) and v.lower() in ("nan", "nat", "none"):
        return None
    return v


def records(df):
    rows = []
    for rec in df.to_dict(orient="records"):
        rows.append({k: clean(v) for k, v in rec.items()})
    return rows


def spearman(a, b):
    a, b = a.astype(float), b.astype(float)
    return float(((a - a.mean()) * (b - b.mean())).sum() /
                 ((a - a.mean()).pow(2).sum() ** 0.5 * (b - b.mean()).pow(2).sum() ** 0.5))


def money(x):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return "n/a"
    ax = abs(x)
    if ax >= 1e6:
        return f"${x/1e6:.1f}M"
    if ax >= 1e3:
        return f"${x/1e3:.0f}k"
    return f"${x:.0f}"


def rng(lo, hi):
    if clean(lo) is None and clean(hi) is None:
        return "n/a"
    return f"{money(lo)}–{money(hi)}"


def reason_model_higher(r):
    parts = [
        f"Model #{int(r.model_rank)} vs engine #{int(r.engine_rank)} ({r.engine_group}, diff {int(r.rank_diff):+d}).",
        f"Engine winning rule: {r.engine_winning_rule}.",
        f"Model: risk-now {r.risk_now_flag} ({r.risk_now_score}), best rating {clean(r.best_current_rating)}, ADT {int(r.adt):,}.",
    ]
    src = str(r.engine_source or "")
    if r.engine_group == "No action" and "no report" in src.lower():
        parts.append("No inspection report and no Immediate/ASAP finding, so the rules leave it in No action.")
    el = clean(r.element_poor_share)
    if el is not None and el >= 0.15:
        parts.append(f"Element quantity poor/severe {el:.0%}.")
    return " ".join(parts)


def reason_engine_higher(r):
    parts = [
        f"Engine #{int(r.engine_rank)} vs model #{int(r.model_rank)} ({r.engine_group}, diff {int(r.rank_diff):+d}).",
    ]
    if r.engine_group == "No action" and r.model_rank >= 150:
        parts.append("Both ranks say No action; the engine only places it earlier because No action (ranks 64–200) is sorted alphabetically by bridge ID.")
    wr = str(r.engine_winning_reason or "")
    if len(wr) > 220:
        wr = wr[:217] + "…"
    parts.append(f"Winning rule: {r.engine_winning_rule}. {wr}")
    parts.append(f"Model: risk-now {r.risk_now_flag} ({r.risk_now_score}), best rating {clean(r.best_current_rating)}, ADT {int(r.adt):,}.")
    return " ".join(parts)


def disagreement_list(df, higher="model", n=5):
    sub = df.nlargest(n, "rank_diff") if higher == "model" else df.nsmallest(n, "rank_diff")
    fn = reason_model_higher if higher == "model" else reason_engine_higher
    out = []
    for _, r in sub.iterrows():
        out.append(dict(
            bridge_key=r.bridge_key, town=r.town, facility_carried=r.facility_carried,
            model_rank=int(r.model_rank), engine_rank=int(r.engine_rank),
            rank_diff=int(r.rank_diff), engine_group=r.engine_group,
            risk_now_flag=r.risk_now_flag, reason=fn(r),
        ))
    return out


def md_lite(text: str) -> str:
    """Very small markdown subset → HTML (headings, lists, tables, bold, code, hr)."""
    text = text.replace("\r\n", "\n")
    blocks, lines, i = [], text.split("\n"), 0

    def esc(s):
        return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    def inline(s):
        s = esc(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        return s

    while i < len(lines):
        line = lines[i]
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-+:?\s*\|", lines[i + 1]):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            header, body = rows[0], rows[2:]
            th = "".join(f"<th>{inline(c)}</th>" for c in header)
            trs = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>" for row in body)
            blocks.append(f"<div class='md-table'><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>")
            continue
        if line.startswith("# "):
            blocks.append(f"<h3>{inline(line[2:])}</h3>"); i += 1; continue
        if line.startswith("## "):
            blocks.append(f"<h4>{inline(line[3:])}</h4>"); i += 1; continue
        if line.startswith("### "):
            blocks.append(f"<h5>{inline(line[4:])}</h5>"); i += 1; continue
        if line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(f"<li>{inline(lines[i][2:])}</li>"); i += 1
            blocks.append("<ul>" + "".join(items) + "</ul>"); continue
        if line.strip() == "":
            i += 1; continue
        para = [line]; i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].startswith(("# ", "## ", "### ", "- ", "|")):
            para.append(lines[i]); i += 1
        blocks.append("<p>" + inline(" ".join(para)) + "</p>")
    return "\n".join(blocks)


def build_payload():
    df = pd.read_csv(OUT / "rank_comparison.csv")
    metrics = json.loads((OUT / "metrics.json").read_text())
    n = len(df)
    flags = df.risk_now_flag.fillna("").value_counts().to_dict()
    sp = spearman(df.engine_rank, df.model_rank)

    def overlap(k):
        a = set(df.nsmallest(k, "engine_rank").bridge_key)
        b = set(df.nsmallest(k, "model_rank").bridge_key)
        return {"k": k, "n": len(a & b), "bridges": sorted(a & b)}

    o10, o20 = overlap(10), overlap(20)
    pr = metrics.get("pricing") or {}
    payload = {
        "generated": "2026-12-05",
        "title": "Bridge triage inputs — preservation window and rank comparison",
        "banner": (
            "Not a cost forecast. The 2015 backtest predicted the next "
            "governing-rating drop within two years for 27% of the bridges that actually dropped "
            "in 2016–2025 (n=59; open-ended predictions count as misses), which is worse than a "
            "naive “entry year + network median” baseline (44%). The 80% band contained the outcome "
            "for 86% of 176 bridges. All costs are planning assumptions that mix bid-item prices "
            "with whole-project NBI estimates. The recommended order keeps the rules-engine group, "
            "then sorts by cost of waiting inside the group. That dollar gap mixes the two cost "
            "bases, so it is a rough signal — do not headline it as savings."
        ),
        "accuracy_line": metrics.get("accuracy_line"),
        "output_mode": metrics.get("output_mode"),
        "kpis": {
            "n_bridges": n,
            "risky_now": int(flags.get("risky now", 0)),
            "watch": int(flags.get("watch", 0)),
            "ok": int(flags.get("ok", 0)),
            "spearman": round(sp, 3),
            "top10_overlap": o10["n"],
            "top10_bridges": o10["bridges"],
            "top20_overlap": o20["n"],
            "top20_bridges": o20["bridges"],
            "backtest_within2": metrics.get("within2"),
            "backtest_n": metrics.get("n_dropped"),
            "backtest_naive": metrics.get("naive_within2"),
            "band_coverage": metrics.get("band_coverage"),
            "band_n": metrics.get("n_eval"),
            "pricing_mdape": pr.get("loo_mdape"),
            "pricing_n": pr.get("loo_n"),
            "pricing_within25": pr.get("loo_within25"),
        },
        "bridges": records(df),
        "disagreements": {
            "model_higher": disagreement_list(df, "model", 5),
            "engine_higher": disagreement_list(df, "engine", 5),
            "note": (
                "Four of the five largest “engine more urgent” gaps are No action vs No action: "
                "the engine sorts that group alphabetically, so Ashfield IDs land in the 60s while "
                "the model puts low-traffic, high-rating bridges at the bottom. W-09-009 is the "
                "substantive cross-group case (Act now on culvert 3 vs model rank 145)."
            ),
        },
        "demo_markdown_html": md_lite((OUT / "demo_bridges.md").read_text()),
        "legend_html": md_lite((OUT / "criteria_legend.md").read_text()),
        "backtest_html": md_lite((OUT / "backtest_summary.md").read_text()),
        "pricing_html": md_lite((OUT / "pricing_metrics.md").read_text()),
        "weights": WEIGHTS,
        "engine_order": "Group precedence Act now > Records disagree, please check > Needs a contractor > Plan > No action, then alphabetical by bridge ID within a group (workbook.py). The engine has no numeric score; this is the only documented ordering.",
    }
    # preformatted cost strings for the table
    for b in payload["bridges"]:
        b["cost_now_txt"] = rng(b.get("cost_now_lo"), b.get("cost_now_hi"))
        b["cost_wait_txt"] = rng(b.get("cost_if_wait_lo"), b.get("cost_if_wait_hi"))
        b["cost_waiting_txt"] = money(b.get("cost_of_waiting_usd"))
        b["item94_txt"] = money(b.get("nbi_item94_bridge_imp_usd"))
        b["db_dss"] = "/".join(str(b.get(k) or "–") for k in ("db_deck", "db_super", "db_sub"))
        b["rpt_dss"] = "/".join(str(b.get(k) or "–") for k in ("report_deck", "report_super", "report_sub"))
        yr, lo, hi = b.get("predicted_drop_year"), b.get("drop_p10"), b.get("drop_p90")
        def yi(x):
            return "open" if x is None else str(int(x))
        b["drop_txt"] = "n/a" if yr is None else f"{int(yr)} ({yi(lo)}–{yi(hi)})"
        p2, p5 = b.get("p_drop_2y"), b.get("p_drop_5y")
        b["p2_txt"] = "n/a" if p2 is None else f"{p2:.0%}"
        b["p5_txt"] = "n/a" if p5 is None else f"{p5:.0%}"
    return payload


CSS = r"""
:root {
  --ink: #1c2330;
  --muted: #5c6570;
  --line: #d9d4c8;
  --paper: #f4f1ea;
  --card: #fffcf7;
  --navy: #1e3a5f;
  --navy-2: #16304d;
  --warn: #8a3b12;
  --warn-bg: #f8e6d4;
  --act: #c44b4e;
  --disagree: #c4841a;
  --contract: #c06b3a;
  --plan: #3d6f99;
  --none: #5a7a4e;
  --risky: #9b2c2c;
  --watch: #9a6700;
  --ok: #276749;
}
* { box-sizing: border-box; }
html { font-size: 15px; }
body {
  margin: 0; color: var(--ink); background: var(--paper);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
  line-height: 1.45;
  font-variant-numeric: tabular-nums;
}
header.app {
  background: var(--navy); color: #f4f1ea; padding: 1.25rem 1.5rem 1rem;
}
header.app h1 {
  font-family: Palatino, "Palatino Linotype", "Iowan Old Style", Georgia, serif;
  font-weight: 600; font-size: 1.55rem; margin: 0 0 .25rem; letter-spacing: -0.01em;
}
header.app .sub { color: #d4cbb8; font-size: .9rem; }
.wrap { max-width: 1400px; margin: 0 auto; padding: 1rem 1.25rem 3rem; }
.banner {
  background: var(--warn-bg); color: var(--warn); border: 1px solid #e2c4a4;
  border-left: 5px solid var(--warn); padding: .85rem 1rem; margin: 1rem 0 1.1rem;
  font-size: .95rem;
}
.banner strong { color: var(--warn); }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: .7rem; margin-bottom: 1.2rem; }
.kpi {
  background: var(--card); border: 1px solid var(--line); padding: .7rem .85rem;
}
.kpi .label { font-size: .72rem; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
.kpi .val { font-size: 1.15rem; font-weight: 650; color: var(--navy); margin-top: .15rem; }
.kpi .note { font-size: .78rem; color: var(--muted); margin-top: .15rem; }
nav.toc {
  display: flex; flex-wrap: wrap; gap: .4rem .7rem; margin: 0 0 1.2rem;
  position: sticky; top: 0; z-index: 5; background: var(--paper); padding: .45rem 0;
  border-bottom: 1px solid var(--line);
}
nav.toc a {
  color: var(--navy); text-decoration: none; font-size: .88rem; font-weight: 600;
  padding: .2rem .45rem; border: 1px solid transparent;
}
nav.toc a:hover { border-color: var(--line); background: var(--card); }
h2 {
  font-family: Palatino, "Palatino Linotype", Georgia, serif;
  font-size: 1.3rem; color: var(--navy); margin: 1.6rem 0 .6rem;
  border-bottom: 2px solid var(--navy); padding-bottom: .2rem;
}
h3 { color: var(--navy-2); font-size: 1.05rem; margin: 1.1rem 0 .4rem; }
.filters { display: flex; flex-wrap: wrap; gap: .5rem .7rem; align-items: end; margin: .4rem 0 .7rem; }
.filters label { display: flex; flex-direction: column; font-size: .72rem; color: var(--muted); text-transform: uppercase; letter-spacing: .03em; }
.filters input, .filters select {
  font: inherit; padding: .35rem .5rem; border: 1px solid var(--line); background: #fff; min-width: 9rem; color: var(--ink);
}
.count { font-size: .85rem; color: var(--muted); margin-left: auto; padding-bottom: .35rem; }
.table-wrap { overflow: auto; border: 1px solid var(--line); background: var(--card); max-height: 70vh; }
table.grid { border-collapse: collapse; width: 100%; font-size: .8rem; }
table.grid th, table.grid td { padding: .32rem .45rem; text-align: left; border-bottom: 1px solid var(--line); vertical-align: top; white-space: nowrap; }
table.grid th { position: sticky; top: 0; background: var(--navy); color: #f4f1ea; font-weight: 600; cursor: pointer; user-select: none; z-index: 2; }
table.grid th:hover { background: var(--navy-2); }
table.grid th.sorted { text-decoration: underline; }
table.grid tbody tr { cursor: pointer; }
table.grid tbody tr:hover { background: #efe8d8; }
table.grid tbody tr.selected { background: #e4eef7; }
table.grid tbody tr.detail-row { cursor: default; background: #faf8f3; }
table.grid tbody tr.detail-row:hover { background: #faf8f3; }
table.grid tbody tr.detail-row td { white-space: normal; padding: 0; }
.tag { display: inline-block; padding: .05rem .35rem; font-size: .72rem; font-weight: 650; border-radius: 2px; }
.g-act { background: #f6d0d0; color: var(--act); }
.g-dis { background: #f7e3b8; color: var(--disagree); }
.g-con { background: #f3d5c4; color: var(--contract); }
.g-plan { background: #d4e4f2; color: var(--plan); }
.g-none { background: #dce8d6; color: var(--none); }
.f-risky { color: var(--risky); font-weight: 700; }
.f-watch { color: var(--watch); font-weight: 700; }
.f-ok { color: var(--ok); }
.diff-pos { color: var(--navy); }
.diff-neg { color: var(--muted); }
.detail {
  padding: 1rem 1.1rem 1.2rem; display: grid; grid-template-columns: 1fr 1fr; gap: .8rem 1.4rem;
  font-size: .85rem;
}
.detail h4 { margin: 0 0 .35rem; color: var(--navy); font-size: .95rem; grid-column: 1 / -1; }
.detail .full { grid-column: 1 / -1; }
.detail table { width: 100%; border-collapse: collapse; font-size: .8rem; }
.detail table th, .detail table td { border-bottom: 1px solid var(--line); padding: .22rem .3rem; text-align: left; white-space: normal; }
.detail table th { background: transparent; color: var(--muted); font-weight: 600; cursor: default; position: static; }
.kv { margin: 0; }
.kv div { margin: 0 0 .2rem; }
.kv span.k { color: var(--muted); display: inline-block; min-width: 9.5rem; }
.quote { background: #fff; border-left: 3px solid var(--navy); padding: .4rem .7rem; margin: .3rem 0; }
.scatter-wrap { display: grid; grid-template-columns: minmax(320px, 520px) 1fr; gap: 1.2rem; align-items: start; }
svg.scatter { width: 100%; height: auto; background: var(--card); border: 1px solid var(--line); }
svg.scatter circle { cursor: pointer; }
svg.scatter circle:hover { stroke: var(--ink); stroke-width: 1.5; }
.legend-dots { font-size: .8rem; color: var(--muted); margin: .3rem 0 .8rem; }
.legend-dots span { margin-right: .8rem; }
.disc { margin: 0 0 1rem; padding: 0; list-style: none; }
.disc li { background: var(--card); border: 1px solid var(--line); padding: .6rem .75rem; margin: 0 0 .45rem; }
.disc li .who { font-weight: 700; color: var(--navy); }
.demo { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; }
.demo article { background: var(--card); border: 1px solid var(--line); padding: .9rem 1rem; }
.methods { background: var(--card); border: 1px solid var(--line); padding: 1rem 1.2rem; }
.methods .md-table { overflow: auto; margin: .4rem 0 .8rem; }
.methods table { border-collapse: collapse; width: 100%; font-size: .8rem; }
.methods th, .methods td { border: 1px solid var(--line); padding: .3rem .4rem; text-align: left; vertical-align: top; }
.methods th { background: #ece6d8; }
.methods code { font-size: .85em; background: #ece6d8; padding: 0 .2rem; }
.note { font-size: .85rem; color: var(--muted); }
footer { margin-top: 2rem; font-size: .8rem; color: var(--muted); }
@media (max-width: 980px) {
  .kpis { grid-template-columns: 1fr 1fr; }
  .scatter-wrap, .demo, .detail { grid-template-columns: 1fr; }
}
@media print {
  body { background: #fff; font-size: 11pt; }
  header.app { background: #fff; color: #000; border-bottom: 3px solid #000; padding: .4rem 0; }
  header.app .sub { color: #333; }
  nav.toc, .filters, .no-print { display: none !important; }
  .wrap { max-width: none; padding: 0; }
  .table-wrap { max-height: none; overflow: visible; border: none; }
  table.grid th { position: static; background: #eee; color: #000; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .banner, .kpi, .disc li, .demo article, .methods { break-inside: avoid; }
  a { color: inherit; text-decoration: none; }
  .scatter-wrap { grid-template-columns: 1fr; }
}
"""

JS = r"""
(function () {
  const DATA = window.DASHBOARD;
  const rows = DATA.bridges;
  const state = { sort: "rank_overall", dir: 1, q: "", group: "", flag: "", town: "", selected: null };

  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));

  function groupClass(g) {
    if (g === "Act now") return "g-act";
    if (g && g.indexOf("Records disagree") === 0) return "g-dis";
    if (g === "Needs a contractor") return "g-con";
    if (g === "Plan") return "g-plan";
    return "g-none";
  }
  function flagClass(f) {
    if (f === "risky now") return "f-risky";
    if (f === "watch") return "f-watch";
    return "f-ok";
  }
  function shortGroup(g) {
    if (g && g.indexOf("Records disagree") === 0) return "Records disagree";
    return g || "";
  }
  function fmt(v, digits) {
    if (v === null || v === undefined || v === "") return "–";
    if (typeof v === "number") return (digits === 0 ? String(Math.round(v)) : (digits ? v.toFixed(digits) : String(v)));
    if (typeof v === "boolean") return v ? "yes" : "no";
    return String(v);
  }
  function pct(v) {
    if (v === null || v === undefined) return "–";
    return (v * 100).toFixed(0) + "%";
  }
  function money(x) {
    if (x === null || x === undefined) return "n/a";
    const a = Math.abs(x);
    if (a >= 1e6) return "$" + (x / 1e6).toFixed(1) + "M";
    if (a >= 1e3) return "$" + Math.round(x / 1e3) + "k";
    return "$" + Math.round(x);
  }

  function filtered() {
    const q = state.q.trim().toLowerCase();
    return rows.filter(function (r) {
      if (state.group && r.engine_group !== state.group) return false;
      if (state.flag && r.risk_now_flag !== state.flag) return false;
      if (state.town && r.town !== state.town) return false;
      if (!q) return true;
      const blob = [r.bridge_key, r.town, r.facility_carried, r.features_desc, r.engine_group,
        r.engine_winning_rule, r.engine_winning_reason, r.card_label, r.rationale,
        r.structure_number_008].join(" ").toLowerCase();
      return blob.indexOf(q) !== -1;
    });
  }

  function sorted(list) {
    const k = state.sort, dir = state.dir;
    const num = list.every(function (r) { return r[k] === null || r[k] === undefined || typeof r[k] === "number"; });
    return list.slice().sort(function (a, b) {
      let va = a[k], vb = b[k];
      if (va === null || va === undefined) va = num ? Infinity : "";
      if (vb === null || vb === undefined) vb = num ? Infinity : "";
      if (typeof va === "string") va = va.toLowerCase();
      if (typeof vb === "string") vb = vb.toLowerCase();
      if (va < vb) return -1 * dir;
      if (va > vb) return 1 * dir;
      return (a.model_rank - b.model_rank);
    });
  }

  function contribRow(label, weight, raw, pctile, contrib) {
    return "<tr><td>" + label + "</td><td>" + weight + "</td><td>" + raw + "</td><td>" + pctile + "</td><td>" + contrib + "</td></tr>";
  }

  function detailHTML(r) {
    const rules = [
      ["immediate", r.rule_immediate],
      ["rating ≤3 (open)", r.rule_rating_le3],
      ["rating ≤3 (closed)", r.rule_rating_le3_closed],
      ["fair-to-poor", r.rule_fair_to_poor],
      ["rating disagree", r.rule_rating_disagree],
      ["self-contradict", r.rule_self_contradict],
      ["posting missing", r.rule_posting_missing],
      ["storm + scour", r.rule_storm_scour],
      ["ASAP contractor", r.rule_asap_contractor],
      ["ASAP crew", r.rule_asap_crew],
      ["Prioritize contractor", r.rule_prioritize_contractor],
      ["Prioritize crew", r.rule_prioritize_crew],
      ["no report, rating 4", r.rule_no_report_rating4],
      ["Immediate/Minor downgraded", r.rule_immediate_minor_downgraded],
      ["no action", r.rule_no_action]
    ].filter(function (x) { return x[1]; }).map(function (x) { return x[0]; }).join(", ") || "none flagged";

    const side = [
      r.flag_posted_30day ? "posted 30-day sign check" : null,
      r.flag_rerating ? "re-rating after a drop" : null,
      r.flag_12mo_interval ? "12-month inspection interval" : null,
      r.flag_temporary ? "temporary structure" : null,
      r.flag_closed_secure ? "closed: confirm closure" : null
    ].filter(Boolean).join("; ") || "none";

    const el = r.element_poor_share == null ? "–" : (r.element_poor_share * 100).toFixed(0) + "%";
    return (
      "<div class='detail'>" +
      "<h4>" + r.bridge_key + " — " + (r.town || "") + (r.facility_carried ? " · " + r.facility_carried : "") + "</h4>" +
      "<div class='kv'>" +
        "<div><span class='k'>Structure no.</span> " + fmt(r.structure_number_008) + "</div>" +
        "<div><span class='k'>Location</span> " + [r.town, r.cluster, r.district ? "District " + r.district : "", r.features_desc].filter(Boolean).join(" · ") + "</div>" +
        "<div><span class='k'>Lat / lon</span> " + fmt(r.lat, 5) + ", " + fmt(r.lon, 5) + "</div>" +
        "<div><span class='k'>ADT / detour / status</span> " + fmt(r.adt, 0) + " / " + fmt(r.detour_km) + " km / Item 41=" + fmt(r.status_041) + "</div>" +
        "<div><span class='k'>Recommended</span> #" + r.rank_overall + " · " + shortGroup(r.rank_bucket || r.engine_group) + " #" + r.rank_within_bucket + " · cost of waiting " + (r.cost_waiting_txt || "n/a") + "</div>" +
        "<div><span class='k'>Model rank</span> " + r.model_rank + " (score " + fmt(r.priority_score, 1) + "; risk index " + fmt(r.risk_index, 3) + "; consequence " + fmt(r.consequence_index, 3) + ")</div>" +
        "<div><span class='k'>Engine rank</span> " + r.engine_rank + " · " + shortGroup(r.engine_group) + " · diff " + (r.rank_diff > 0 ? "+" : "") + r.rank_diff + "</div>" +
      "</div>" +
      "<div class='kv'>" +
        "<div><span class='k'>DB ratings d/s/s</span> " + r.db_dss + " (ch " + fmt(r.db_channel) + ", culv " + fmt(r.db_culvert) + ", " + fmt(r.db_condition) + ")</div>" +
        "<div><span class='k'>Newest report d/s/s</span> " + r.rpt_dss + " (ch " + fmt(r.report_channel) + ", culv " + fmt(r.report_culvert) + ")" + (r.report_date ? " · " + r.report_date : "") + "</div>" +
        "<div><span class='k'>Risk-now</span> " + fmt(r.risk_now_flag) + " · " + fmt(r.risk_now_score, 1) + (r.nbi_lags_report ? " · NBI lags report" : "") + "</div>" +
        "<div><span class='k'>Drop P(2y) / P(5y)</span> " + r.p2_txt + " / " + r.p5_txt + " · method " + fmt(r.drop_method) + "</div>" +
        "<div><span class='k'>Next drop (80% band)</span> " + r.drop_txt + " · years at rating " + fmt(r.years_at_rating) + " (typical " + fmt(r.typical_years_at_rating) + ")</div>" +
        "<div><span class='k'>Window / reminder</span> " + fmt(r.window_close_date) + " / " + fmt(r.reminder_date) + "</div>" +
      "</div>" +
      "<div class='full'><strong>Costs (planning assumptions).</strong> Now: " + fmt(r.action_now) + " " + r.cost_now_txt +
        ". If wait: " + fmt(r.action_if_wait) + " " + r.cost_wait_txt +
        ". Cost of waiting (midpoint gap): " + (r.cost_waiting_txt || "n/a") +
        ". NBI item 94: " + r.item94_txt + ". Repair and rehab/replace use different cost bases, so the gap is a rough signal. " + (r.cost_label || "") + "</div>" +
      "<div class='full quote'><strong>Card.</strong> " + (r.card_label || "–") + "<br><strong>Feed.</strong> " + (r.rationale || "–") + "</div>" +
      "<div><h4 style='grid-column:auto'>Model — risk-now contributions</h4>" +
        "<table><thead><tr><th>Criterion</th><th>Weight</th><th>Raw</th><th>Percentile used</th><th>Contribution to score</th></tr></thead><tbody>" +
        contribRow("Newest / best rating (inverted)", "0.30", fmt(r.best_current_rating), pct(r.rn_report_rating_pct), fmt(r.rn_report_rating_contrib, 2)) +
        contribRow("Findings severity × urgency", "0.20", "score " + fmt(r.findings_score, 2) + " · severe/crit " + fmt(r.n_severe_critical, 0) + " · section-loss/scour mentions " + fmt(r.n_section_loss_scour, 0), pct(r.rn_findings_pct), fmt(r.rn_findings_contrib, 2)) +
        contribRow("Element CS3+2×CS4 share", "0.15", el + (r.element_cs4_qty != null ? " · CS4 qty " + fmt(r.element_cs4_qty, 0) : ""), pct(r.rn_elements_pct), fmt(r.rn_elements_contrib, 2)) +
        contribRow("Drops in last 10 years", "0.10", fmt(r.drops_last10y, 0), pct(r.rn_trend_pct), fmt(r.rn_trend_contrib, 2)) +
        contribRow("Age (years)", "0.10", fmt(r.age_years, 0), pct(r.rn_age_pct), fmt(r.rn_age_contrib, 2)) +
        contribRow("Storm exposure (water crossings)", "0.10", "events " + fmt(r.flood_events_15km_2015_2025, 0) + " · exposure " + fmt(r.storm_exposure) + (r.over_water ? " · over water" : "") + (r.scour_critical ? " · scour critical" : ""), pct(r.rn_storm_pct), fmt(r.rn_storm_contrib, 2)) +
        contribRow("Repair/emergency work orders, 3 yrs (simulated)", "0.05", fmt(r.wo_repair_emergency_3y, 0) + (r.wo_open_or_deferred ? " · open/deferred " + fmt(r.wo_open_or_deferred, 0) : ""), pct(r.rn_wo_pct), fmt(r.rn_wo_contrib, 2)) +
        "<tr><td colspan='4'><strong>Risk-now score (sum of contributions)</strong></td><td><strong>" + fmt(r.risk_now_score, 1) + "</strong></td></tr>" +
        "</tbody></table>" +
        "<p class='note' style='margin:.35rem 0 0'>Risk index = 0.6 × risk-now/100 (" + fmt(r.risk_index_from_risk_now, 3) + ") + 0.4 × P(drop 5y) × concern " + fmt(r.concern_weight) + " (" + fmt(r.risk_index_from_pdrop5y, 3) + ").</p>" +
      "</div>" +
      "<div><h4 style='grid-column:auto'>Model — consequence contributions</h4>" +
        "<table><thead><tr><th>Criterion</th><th>Weight</th><th>Raw</th><th>Percentile</th><th>Contribution</th></tr></thead><tbody>" +
        contribRow("ADT (log1p)", "0.60", fmt(r.adt, 0), pct(r.cons_adt_pct), fmt(r.cons_adt_contrib, 3)) +
        contribRow("Detour (km)", "0.30", fmt(r.detour_km), pct(r.cons_detour_pct), fmt(r.cons_detour_contrib, 3)) +
        contribRow("Posted / shored / temporary / closed", "0.10", "Item 41=" + fmt(r.status_041) + (r.cons_status_posted_or_closed ? " (yes)" : " (no)"), "—", fmt(r.cons_status_contrib, 3)) +
        "<tr><td colspan='4'><strong>Consequence index</strong></td><td><strong>" + fmt(r.consequence_index, 3) + "</strong></td></tr>" +
        "</tbody></table>" +
        "<p class='note' style='margin:.35rem 0 0'>Priority score = 100 × risk index × (0.5 + consequence index) = " + fmt(r.priority_score, 1) + ".</p>" +
      "</div>" +
      "<div class='full'><h4>Engine rules that fired</h4>" +
        "<div class='kv'>" +
        "<div><span class='k'>Winning rule</span> " + fmt(r.engine_winning_rule) + (r.engine_sub_label ? " · " + r.engine_sub_label : "") + "</div>" +
        "<div><span class='k'>Winning reason</span> " + fmt(r.engine_winning_reason) + "</div>" +
        "<div><span class='k'>Other flags</span> " + (r.engine_other_flags || "–") + "</div>" +
        "<div><span class='k'>Rules present</span> " + rules + "</div>" +
        "<div><span class='k'>Side flags</span> " + side + "</div>" +
        "<div><span class='k'>Labels</span> " + (r.engine_labels || "–") + "</div>" +
        "<div><span class='k'>Source / evidence</span> " + fmt(r.engine_source) + (r.newest_report ? " · " + r.newest_report : "") + (r.engine_evidence ? " · " + r.engine_evidence : "") + "</div>" +
        "<div><span class='k'>Actions / urgent contractor / conflicts</span> " + fmt(r.n_actions, 0) + " / " + fmt(r.n_urgent_contractor, 0) + " / " + fmt(r.n_conflicts, 0) + "</div>" +
        "<div><span class='k'>Owner / who acts</span> " + fmt(r.owner) + " · " + fmt(r.who_acts) + "</div>" +
        "</div></div>" +
      "</div>"
    );
  }

  function renderTable() {
    const list = sorted(filtered());
    $("#count").textContent = "Showing " + list.length + " of " + rows.length;
    const ths = $$("#grid thead th");
    ths.forEach(function (th) {
      th.classList.toggle("sorted", th.getAttribute("data-k") === state.sort);
      const arrow = state.sort === th.getAttribute("data-k") ? (state.dir === 1 ? " ▲" : " ▼") : "";
      const base = th.getAttribute("data-label");
      if (base) th.textContent = base + arrow;
    });
    const tb = $("#grid tbody");
    tb.innerHTML = "";
    const frag = document.createDocumentFragment();
    list.forEach(function (r) {
      const tr = document.createElement("tr");
      tr.dataset.key = r.bridge_key;
      if (state.selected === r.bridge_key) tr.className = "selected";
      tr.innerHTML =
        "<td>" + r.bridge_key + "</td>" +
        "<td>" + (r.town || "") + "</td>" +
        "<td>" + r.rank_overall + "</td>" +
        "<td>" + r.model_rank + "</td>" +
        "<td>" + r.engine_rank + " <span class='tag " + groupClass(r.engine_group) + "'>" + shortGroup(r.engine_group) + "</span></td>" +
        "<td class='" + (r.rank_diff > 0 ? "diff-pos" : (r.rank_diff < 0 ? "diff-neg" : "")) + "'>" + (r.rank_diff > 0 ? "+" : "") + r.rank_diff + "</td>" +
        "<td>" + r.db_dss + "</td>" +
        "<td>" + r.rpt_dss + "</td>" +
        "<td class='" + flagClass(r.risk_now_flag) + "'>" + (r.risk_now_flag || "") + " " + (r.risk_now_score != null ? r.risk_now_score : "") + "</td>" +
        "<td>" + r.p2_txt + " / " + r.p5_txt + "</td>" +
        "<td>" + r.drop_txt + "</td>" +
        "<td>" + (r.action_now || "") + "</td>" +
        "<td>" + r.cost_now_txt + "</td>" +
        "<td>" + r.cost_wait_txt + "</td>" +
        "<td>" + (r.cost_waiting_txt || "n/a") + "</td>" +
        "<td>" + r.item94_txt + "</td>";
      tr.addEventListener("click", function () { select(r.bridge_key, true); });
      frag.appendChild(tr);
      if (state.selected === r.bridge_key) {
        const dr = document.createElement("tr");
        dr.className = "detail-row";
        const td = document.createElement("td");
        td.colSpan = 16;
        td.innerHTML = detailHTML(r);
        dr.appendChild(td);
        frag.appendChild(dr);
      }
    });
    tb.appendChild(frag);
  }

  function select(key, scroll) {
    state.selected = (state.selected === key) ? null : key;
    renderTable();
    markScatter();
    if (scroll && state.selected) {
      const el = document.querySelector("tr.detail-row");
      if (el) el.scrollIntoView({ block: "nearest" });
    }
  }

  function populateFilters() {
    const towns = Array.from(new Set(rows.map(function (r) { return r.town; }).filter(Boolean))).sort();
    const groups = Array.from(new Set(rows.map(function (r) { return r.engine_group; }))).sort();
    const flags = ["risky now", "watch", "ok"];
    const tg = $("#f-town"), gg = $("#f-group"), fg = $("#f-flag");
    towns.forEach(function (t) { const o = document.createElement("option"); o.value = t; o.textContent = t; tg.appendChild(o); });
    groups.forEach(function (t) { const o = document.createElement("option"); o.value = t; o.textContent = shortGroup(t); gg.appendChild(o); });
    flags.forEach(function (t) { const o = document.createElement("option"); o.value = t; o.textContent = t; fg.appendChild(o); });
  }

  function bind() {
    $("#f-q").addEventListener("input", function (e) { state.q = e.target.value; renderTable(); });
    $("#f-group").addEventListener("change", function (e) { state.group = e.target.value; renderTable(); });
    $("#f-flag").addEventListener("change", function (e) { state.flag = e.target.value; renderTable(); });
    $("#f-town").addEventListener("change", function (e) { state.town = e.target.value; renderTable(); });
    $$("#grid thead th").forEach(function (th) {
      th.addEventListener("click", function () {
        const k = th.getAttribute("data-k");
        if (!k) return;
        if (state.sort === k) state.dir = -state.dir;
        else { state.sort = k; state.dir = 1; }
        renderTable();
      });
    });
  }

  function drawScatter() {
    const svg = $("#scatter");
    const W = 520, H = 520, p = 48;
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    const x = function (er) { return p + (er - 1) / 199 * (W - 2 * p); };
    const y = function (mr) { return p + (mr - 1) / 199 * (H - 2 * p); };
    const colors = {
      "Act now": "#c44b4e",
      "Records disagree, please check": "#c4841a",
      "Needs a contractor": "#c06b3a",
      "Plan": "#3d6f99",
      "No action": "#8aa37c"
    };
    let html = "";
    html += "<line x1='" + p + "' y1='" + p + "' x2='" + (W - p) + "' y2='" + (H - p) + "' stroke='#c9c3b5' stroke-dasharray='4 3'/>";
    html += "<line x1='" + p + "' y1='" + p + "' x2='" + p + "' y2='" + (H - p) + "' stroke='#1c2330'/>";
    html += "<line x1='" + p + "' y1='" + (H - p) + "' x2='" + (W - p) + "' y2='" + (H - p) + "' stroke='#1c2330'/>";
    html += "<text x='" + (W / 2) + "' y='" + (H - 12) + "' text-anchor='middle' font-size='12' fill='#5c6570'>Engine rank (1 = most urgent)</text>";
    html += "<text x='16' y='" + (H / 2) + "' text-anchor='middle' font-size='12' fill='#5c6570' transform='rotate(-90 16 " + (H / 2) + ")'>Model rank (1 = most urgent)</text>";
    html += "<text x='" + p + "' y='" + (p - 8) + "' font-size='10' fill='#5c6570'>1</text>";
    html += "<text x='" + p + "' y='" + (H - p + 14) + "' font-size='10' fill='#5c6570'>1</text>";
    html += "<text x='" + (W - p - 8) + "' y='" + (H - p + 14) + "' font-size='10' fill='#5c6570'>200</text>";
    rows.forEach(function (r) {
      html += "<circle data-key='" + r.bridge_key + "' cx='" + x(r.engine_rank) + "' cy='" + y(r.model_rank) +
        "' r='4' fill='" + (colors[r.engine_group] || "#555") + "' fill-opacity='0.85'>" +
        "<title>" + r.bridge_key + " · " + (r.town || "") + " · model " + r.model_rank + " · engine " + r.engine_rank + " " + shortGroup(r.engine_group) + "</title></circle>";
    });
    svg.innerHTML = html;
    $$("circle", svg).forEach(function (c) {
      c.addEventListener("click", function () {
        const key = c.getAttribute("data-key");
        state.q = ""; state.group = ""; state.flag = ""; state.town = "";
        $("#f-q").value = ""; $("#f-group").value = ""; $("#f-flag").value = ""; $("#f-town").value = "";
        state.selected = key;
        state.sort = "model_rank"; state.dir = 1;
        renderTable();
        markScatter();
        const row = document.querySelector("tr.selected");
        if (row) row.scrollIntoView({ block: "center" });
        document.getElementById("table").scrollIntoView({ block: "start" });
      });
    });
    markScatter();
  }

  function markScatter() {
    $$("#scatter circle").forEach(function (c) {
      const on = c.getAttribute("data-key") === state.selected;
      c.setAttribute("r", on ? 7 : 4);
      c.setAttribute("stroke", on ? "#1c2330" : "none");
      c.setAttribute("stroke-width", on ? "1.5" : "0");
    });
  }

  populateFilters();
  bind();
  renderTable();
  drawScatter();
})();
"""

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bridge triage inputs — preservation window and rank comparison</title>
<style>__CSS__</style>
</head>
<body>
<header class="app">
  <h1>Bridge triage inputs</h1>
  <div class="sub">Preservation window, deterioration and pricing assumptions, and a comparison of the rules engine vs the prediction model. For SME review — 5 December 2026 (America/New_York). 200 MassDOT bridges. Deterministic Python + pandas; no LLM in the engine.</div>
</header>
<div class="wrap">
  <div class="banner" role="status"><strong>Early warning to inspect. Costs are planning assumptions.</strong> __BANNER__</div>

  <div class="kpis">
    <div class="kpi"><div class="label">Bridges</div><div class="val">__N__</div><div class="note">__RISKY__ risky now · __WATCH__ watch · __OK__ ok</div></div>
    <div class="kpi"><div class="label">Rank agreement</div><div class="val">Spearman __SP__</div><div class="note">Top-10 overlap __O10__/10 · top-20 __O20__/20</div></div>
    <div class="kpi"><div class="label">2015 backtest</div><div class="val">__BT__ within 2 years</div><div class="note">n=__BTN__ droppers · naive baseline __NAIVE__ · 80% band coverage __BAND__ (n=__BANDN__)</div></div>
    <div class="kpi"><div class="label">Pricing error</div><div class="val">median __PE__</div><div class="note">Leave-one-out vs NBI item 94, n=__PEN__. Consistency with the database’s own estimates, not real bids. __P25__ within 25%.</div></div>
  </div>

  <nav class="toc">
    <a href="#table">All bridges</a>
    <a href="#compare">Rules vs model</a>
    <a href="#demo">Demo bridges</a>
    <a href="#methods">Methods and caveats</a>
  </nav>

  <section id="table">
    <h2>All 200 bridges</h2>
    <p class="note">The table opens in the recommended order: rules-engine group, then cost of waiting inside the group. Click a column header to sort. Click a row for every scoring criterion, the engine rule that fired, and the card / Monday-feed text. Model rank is still risk × consequence. Rank diff = engine rank − model rank (positive means the model ranks the bridge more urgent). Cost of waiting is a rough signal because repair and rehab/replace use different cost bases. Missing costs are not filled in.</p>
    <div class="filters no-print">
      <label>Search <input id="f-q" type="search" placeholder="Bridge, town, facility, reason…"></label>
      <label>Engine group <select id="f-group"><option value="">All groups</option></select></label>
      <label>Risk-now flag <select id="f-flag"><option value="">All flags</option></select></label>
      <label>Town <select id="f-town"><option value="">All towns</option></select></label>
      <div class="count" id="count"></div>
    </div>
    <div class="table-wrap">
      <table class="grid" id="grid">
        <thead>
          <tr>
            <th data-k="bridge_key" data-label="Bridge">Bridge</th>
            <th data-k="town" data-label="Town">Town</th>
            <th data-k="rank_overall" data-label="Recommended">Recommended</th>
            <th data-k="model_rank" data-label="Model rank">Model rank</th>
            <th data-k="engine_rank" data-label="Engine rank">Engine rank / group</th>
            <th data-k="rank_diff" data-label="Diff">Diff</th>
            <th data-k="db_dss" data-label="DB d/s/s">DB d/s/s</th>
            <th data-k="rpt_dss" data-label="Report d/s/s">Report d/s/s</th>
            <th data-k="risk_now_score" data-label="Risk-now">Risk-now</th>
            <th data-k="p_drop_5y" data-label="P(drop) 2y/5y">P(drop) 2y/5y</th>
            <th data-k="predicted_drop_year" data-label="Drop year (80%)">Drop year (80%)</th>
            <th data-k="action_now" data-label="Action now">Action now</th>
            <th data-k="cost_now_lo" data-label="Cost now*">Cost now*</th>
            <th data-k="cost_if_wait_lo" data-label="Cost if wait*">Cost if wait*</th>
            <th data-k="cost_of_waiting_usd" data-label="Cost of waiting*">Cost of waiting*</th>
            <th data-k="nbi_item94_bridge_imp_usd" data-label="Item 94">Item 94</th>
          </tr>
        </thead>
        <tbody></tbody>
      </table>
    </div>
  </section>

  <section id="compare">
    <h2>Rules vs model</h2>
    <p class="note">__ENGINE_ORDER__ The diagonal is perfect agreement. Points below the line are ranked more urgent by the model than by the engine. Click a point to open that bridge in the table.</p>
    <div class="scatter-wrap">
      <div>
        <svg class="scatter" id="scatter" viewBox="0 0 520 520" role="img" aria-label="Scatter plot of engine rank versus model rank"></svg>
        <div class="legend-dots">
          <span style="color:#c44b4e">● Act now</span>
          <span style="color:#c4841a">● Records disagree</span>
          <span style="color:#c06b3a">● Needs a contractor</span>
          <span style="color:#3d6f99">● Plan</span>
          <span style="color:#8aa37c">● No action</span>
        </div>
      </div>
      <div>
        <h3>Model ranks more urgent (largest +diff)</h3>
        <ul class="disc" id="disc-model"></ul>
        <h3>Engine ranks more urgent (largest −diff)</h3>
        <ul class="disc" id="disc-engine"></ul>
        <p class="note">__DISC_NOTE__</p>
      </div>
    </div>
  </section>

  <section id="demo">
    <h2>Demo bridges</h2>
    <div class="demo">
      <article>
        <h3>Hero — “act now and save”: S-17-029 (Somerville)</h3>
        __DEMO_HTML__
      </article>
    </div>
    <p class="note" style="margin-top:.6rem">The “100% section loss at beam ends” claim for A-13-024 is <strong>not verified</strong> in the parsed data on this branch (parsed findings: pedestals 4 → 2, code S-A; report text “loss of bearing area”). Check the 2025 PDF before quoting it.</p>
  </section>

  <section id="methods">
    <h2>Methods and caveats</h2>
    <div class="methods">
      <h3>Backtest</h3>
      __BACKTEST__
      <h3>Pricing assumptions</h3>
      __PRICING__
      __LEGEND__
    </div>
  </section>

  <footer>
    Generated from <code>engine/prediction_models/out/</code> on 5 December 2026. Simulated findings and work orders are synthetic; NBI ratings and bridge identities are real. This page is self-contained (no network, no CDN) and can be opened offline or printed.
  </footer>
</div>
<script>window.DASHBOARD = __DATA__;</script>
<script>__JS__</script>
<script>
(function(){
  const d = window.DASHBOARD.disagreements;
  function fill(id, arr) {
    document.getElementById(id).innerHTML = arr.map(function (x) {
      return "<li><div class='who'>" + x.bridge_key + " · " + x.town + "</div><div>Model " + x.model_rank + " · engine " + x.engine_rank + " (" + (x.engine_group.indexOf("Records")===0 ? "Records disagree" : x.engine_group) + ", diff " + (x.rank_diff>0?"+":"") + x.rank_diff + ")</div><div>" + x.reason + "</div></li>";
    }).join("");
  }
  fill("disc-model", d.model_higher);
  fill("disc-engine", d.engine_higher);
})();
</script>
</body>
</html>
"""


def pct_label(x, digits=0):
    if x is None:
        return "n/a"
    return f"{x*100:.{digits}f}%"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    payload = build_payload()
    k = payload["kpis"]
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    demo = payload["demo_markdown_html"]
    # The demo markdown has two sections; show both in the two-column grid
    if "<h3>" in demo:
        parts = re.split(r"(?=<h3>)", demo)
        parts = [p for p in parts if p.strip()]
        if len(parts) >= 2:
            demo = parts[0] + "</article><article>" + "".join(parts[1:])
    html = (HTML
            .replace("__CSS__", CSS)
            .replace("__JS__", JS)
            .replace("__DATA__", data)
            .replace("__BANNER__", payload["banner"])
            .replace("__N__", str(k["n_bridges"]))
            .replace("__RISKY__", str(k["risky_now"]))
            .replace("__WATCH__", str(k["watch"]))
            .replace("__OK__", str(k["ok"]))
            .replace("__SP__", f"{k['spearman']:.3f}")
            .replace("__O10__", str(k["top10_overlap"]))
            .replace("__O20__", str(k["top20_overlap"]))
            .replace("__BT__", pct_label(k["backtest_within2"]))
            .replace("__BTN__", str(k["backtest_n"]))
            .replace("__NAIVE__", pct_label(k["backtest_naive"]))
            .replace("__BAND__", pct_label(k["band_coverage"]))
            .replace("__BANDN__", str(k["band_n"]))
            .replace("__PE__", pct_label(k["pricing_mdape"], 1))
            .replace("__PEN__", str(k["pricing_n"]))
            .replace("__P25__", pct_label(k["pricing_within25"]))
            .replace("__ENGINE_ORDER__", payload["engine_order"])
            .replace("__DISC_NOTE__", payload["disagreements"]["note"])
            .replace("__DEMO_HTML__", demo)
            .replace("__BACKTEST__", payload["backtest_html"])
            .replace("__PRICING__", payload["pricing_html"])
            .replace("__LEGEND__", payload["legend_html"]))
    dest = OUT / "dashboard.html"
    dest.write_text(html, encoding="utf-8")
    # validate embedded JSON
    m = re.search(r"window\.DASHBOARD = (\{.*?\});</script>", html, re.S)
    if not m:
        raise SystemExit("embedded JSON not found")
    json.loads(m.group(1).replace("\\u003c", "<").replace("\\u003e", ">").replace("\\u0026", "&"))
    print(f"wrote {dest} ({dest.stat().st_size} bytes); {k['n_bridges']} bridges; Spearman {k['spearman']:.3f}")


if __name__ == "__main__":
    main()
