#!/usr/bin/env python3
"""Prediction models -> triage INPUTS (deterministic, pandas, no LLM / network).

    python3 engine/prediction_models/run.py            # from repo root

Inputs : RAW (engine/triage_desk/paths.raw_dir(): data/raw/Grokathon-main/data/bridges or $TRIAGE_RAW)
         data/parsed/defs_full.csv, engine/triage_desk/out/bridge_groups.csv (newest-report ratings)
Outputs: engine/prediction_models/out/
         deterioration.csv  pricing.csv  priority_inputs.csv  time_at_rating.csv
         backtest_detail.csv  metrics.json  backtest_summary.md  pricing_metrics.md  demo_bridges.md
All costs are PLANNING ASSUMPTIONS. Simulated findings / work orders are synthetic; NBI ratings and
bridge identities are real.
"""
from __future__ import annotations
import sys, os, json, math, datetime as dt
from pathlib import Path
import numpy as np, pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'triage_desk'))
import survival as sv
import dbio
try:
    from paths import raw_dir, repo_root
    RAW = Path(os.environ.get('TRIAGE_RAW') or raw_dir()); ROOT = repo_root()
except Exception:
    RAW = Path(os.environ.get('TRIAGE_RAW', 'data/raw/Grokathon-main/data/bridges')); ROOT = HERE.parents[1]
OUT = Path(os.environ.get('PRED_OUT', HERE / 'out'))

# ---------------- constants (one-line edits) ----------------
TODAY = dt.date(2026, 12, 5)
CUTOFF, HORIZONS = 2015, (2, 5)
TRUST_ACC2, TRUST_COVER = 0.50, 0.70          # cost wording only if backtest beats both
STORM_RADIUS_KM, STORM_YEARS = 15, (2015, 2025)
STORM_TYPES = ('Flood', 'Flash Flood', 'Heavy Rain', 'Coastal Flood', 'Storm Surge/Tide', 'Ice Storm')
RISK_WEIGHTS = dict(report_rating=0.30, findings=0.20, elements=0.15, trend=0.10, age=0.10, storm=0.10, work_orders=0.05)
REPAIR_SHARE = {'lo': 0.05, 'mid': 0.10, 'hi': 0.20}  # ASSUMED share of deck area needing targeted repair
REPAIR_DEPTH_IN = 4                                   # ASSUMED repair depth
SQM_TO_SY = 1.19599
RISK_NOW_SHARE = 0.6                                  # risk_index = 0.6 risk-now + 0.4 P(drop 5y) x concern
REPLACE_CODES, REHAB_CODES = {'31', '32', '33'}, {'34', '35', '36', '37', '38'}

def ddmmss(v, neg=False):
    try:
        s = str(int(float(v))).zfill(8 if not neg else 9)
    except Exception:
        return np.nan
    d, m, sec = int(s[:-6]), int(s[-6:-4]), int(s[-4:]) / 100
    x = d + m / 60 + sec / 3600
    return -x if neg else x

def hav(lat1, lon1, lat2, lon2):
    R = 6371; p = np.pi / 180
    a = np.sin((lat2 - lat1) * p / 2) ** 2 + np.cos(lat1 * p) * np.cos(lat2 * p) * np.sin((lon2 - lon1) * p / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(a))

def pct_rank(s):
    s = pd.to_numeric(s, errors='coerce')
    return s.rank(pct=True).fillna(0.0)

def money(x):
    if x is None or (isinstance(x, float) and np.isnan(x)): return 'n/a'
    return f"${x/1e6:.1f}M" if x >= 1e6 else (f"${x/1e3:.0f}k" if x >= 1e3 else f"${x:.0f}")

# ---------------- 1. deterioration ----------------
def p_drop(model, rating, elapsed, h):
    """P(next drop within h years | elapsed years already at rating), Kaplan-Meier, network level."""
    if rating not in model: return np.nan
    t, S, _ = model[rating]
    def surv(x):
        m = t <= x
        return S[m][-1] if m.any() else 1.0
    s0 = surv(elapsed - 1e-9) if elapsed > 0 else 1.0
    if s0 <= 0: return 1.0
    return float(1 - surv(elapsed + h) / s0)

def p_drop_trend(pred, p10, p90, last, h):
    if pred is None or (isinstance(pred, float) and np.isnan(pred)): return np.nan
    sd = max((p90 - p10) / 2.56, 0.75) if (p10 is not None and p90 is not None) else 2.0
    z = (last + h + 0.5 - pred) / sd
    return float(0.5 * (1 + math.erf(z / math.sqrt(2))))

def deterioration(rh):
    last = int(rh.year.max()); ser = sv.series(rh)
    model, table, _ = sv.fit_time_at_rating(ser)
    global HZ, MODEL, MED
    HZ = yearly_hazard(ser)
    MODEL, MED = model, {int(r.rating): r.km_median_years for r in table.itertuples()}
    med = MED
    rows = []
    for bid, (y, r) in ser.items():
        p = sv.predict_next_drop(y, r, model, last)
        row = dict(structure_number_008=bid, nbi_governing=p['current_rating'], at_rating_since=p['at_rating_since'],
                   years_at_rating=p['years_at_rating'], entry_known=p['entry_known'],
                   typical_years_at_rating=med.get(p['current_rating']), method=p['method'],
                   trend_r2=p.get('trend_r2'), trend_years_per_point=p.get('trend_years_per_point'),
                   predicted_drop_year=p['pred'], drop_p10=p['p10'], drop_p90=p['p90'])
        for h in HORIZONS:
            row[f'p_drop_{h}y'] = (p_drop_trend(p['pred'], p['p10'], p['p90'], last, h) if p['method'] == 'own_trend'
                                   else p_drop(model, p['current_rating'], p['years_at_rating'], h))
        for h in HORIZONS:
            row[f'p_drop_{h}y_hazard'] = p_hazard(HZ, p['current_rating'], h)
        # recent trend features
        yy, rr = np.array(y), np.array(r)
        m10 = yy >= last - 10
        row['drops_last10y'] = int(sum(1 for i in range(1, len(rr)) if rr[i] < rr[i-1] and yy[i] >= last - 10))
        row['rating_change_10y'] = int(rr[m10][-1] - rr[m10][0]) if m10.sum() >= 2 else 0
        rows.append(row)
    return pd.DataFrame(rows), model, table, last

def prob_backtest(rh, h=5):
    """fit <=CUTOFF, predict P(drop within h yrs), compare with what happened; Brier + AUC vs base rate."""
    ser_fit, ser_all = sv.series(rh, CUTOFF), sv.series(rh)
    model, _, _ = sv.fit_time_at_rating(ser_fit)
    ps, ys = [], []
    for bid, (y, r) in ser_fit.items():
        if y[-1] < CUTOFF - 1 or r[-1] < 4: continue
        p = sv.predict_next_drop(y, r, model, CUTOFF)
        pr = (p_drop_trend(p['pred'], p['p10'], p['p90'], CUTOFF, h) if p['method'] == 'own_trend'
              else p_drop(model, r[-1], p['years_at_rating'], h))
        ya, ra = ser_all[bid]; out = 0; skip = False
        for yy, rr in zip(ya, ra):
            if yy <= CUTOFF: continue
            if yy > CUTOFF + h: break
            if rr > r[-1]: skip = True; break
            if rr < r[-1]: out = 1; break
        if skip or ya[-1] < CUTOFF + h or np.isnan(pr): continue
        ps.append(pr); ys.append(out)
    ps, ys = np.array(ps), np.array(ys)
    brier = float(np.mean((ps - ys) ** 2)); base = ys.mean(); brier0 = float(np.mean((base - ys) ** 2))
    pos, neg = ps[ys == 1], ps[ys == 0]
    auc = float(np.mean([(a > b) + 0.5 * (a == b) for a in pos for b in neg])) if len(pos) and len(neg) else np.nan
    return dict(h=h, n=len(ys), base_rate=float(base), brier=brier, brier_base=brier0, auc=auc,
                mean_pred=float(ps.mean()))

def yearly_hazard(ser):
    """P(drop in a given year | rating r) = drops / bridge-years at r (uses ALL exposure, incl. left-censored spells)."""
    exp, ev = {}, {}
    for bid, (y, r) in ser.items():
        for i in range(1, len(r)):
            gap = y[i] - y[i-1]; rr = r[i-1]
            if r[i] > rr: continue                      # improvement: skip that interval
            exp[rr] = exp.get(rr, 0) + gap
            if r[i] < rr: ev[rr] = ev.get(rr, 0) + 1
    return {k: (ev.get(k, 0) + 0.5) / (exp[k] + 1) for k in exp}   # light smoothing

def p_hazard(hz, rating, h):
    q = hz.get(rating, np.mean(list(hz.values())))
    return float(1 - (1 - q) ** h)

def hazard_backtest(rh, h):
    ser_fit, ser_all = sv.series(rh, CUTOFF), sv.series(rh)
    hz = yearly_hazard(ser_fit); ps, ys = [], []
    for bid, (y, r) in ser_fit.items():
        if y[-1] < CUTOFF - 1 or r[-1] < 4: continue
        ya, ra = ser_all[bid]; out = 0; skip = False
        for yy, rr in zip(ya, ra):
            if yy <= CUTOFF: continue
            if yy > CUTOFF + h: break
            if rr > r[-1]: skip = True; break
            if rr < r[-1]: out = 1; break
        if skip or ya[-1] < CUTOFF + h: continue
        ps.append(p_hazard(hz, r[-1], h)); ys.append(out)
    ps, ys = np.array(ps), np.array(ys)
    base = ys.mean(); pos, neg = ps[ys == 1], ps[ys == 0]
    auc = float(np.mean([(a > b) + 0.5 * (a == b) for a in pos for b in neg])) if len(pos) and len(neg) else np.nan
    return dict(h=h, n=len(ys), base_rate=float(base), brier=float(np.mean((ps - ys) ** 2)),
                brier_base=float(np.mean((base - ys) ** 2)), auc=auc, mean_pred=float(ps.mean()))

# ---------------- 2. risk now (independent of last NBI rating) ----------------
def risk_now(bridges, det, last):
    b = bridges.set_index('STRUCTURE_NUMBER_008')
    f = pd.DataFrame(index=b.index)
    # (a) newest report ratings (triage engine output) - min of deck/super/sub
    bg_path = ROOT / 'engine' / 'triage_desk' / 'out' / 'bridge_groups.csv'
    rep_min = pd.Series(np.nan, index=b.index)
    if bg_path.exists():
        bg = pd.read_csv(bg_path, dtype=str).set_index('structure_number_008')
        def mn(s):
            v = [int(x) for x in str(s).split('/')[:3] if x.strip().isdigit()]
            return min(v) if v else np.nan
        rep_min = bg.ratings_used.map(mn).reindex(b.index)
        f['triage_group'] = bg.group.reindex(b.index)
        f['report_source'] = bg.source.reindex(b.index)
    nbi_min = b[['DECK_COND_058', 'SUPERSTRUCTURE_COND_059', 'SUBSTRUCTURE_COND_060', 'CULVERT_COND_062']].apply(pd.to_numeric, errors='coerce').min(axis=1)
    f['nbi_min_rating'] = nbi_min
    f['report_min_rating'] = rep_min
    f['best_current_rating'] = rep_min.fillna(nbi_min)
    # (b) findings (simulated + real reports, parsed)
    dpath = ROOT / 'data' / 'parsed' / 'defs_full.csv'
    if dpath.exists():
        d = pd.read_csv(dpath, dtype=str)
        sevw = d.severity.map({'Critical': 4, 'Severe': 3, 'Moderate': 1, 'Minor': 0.2}).fillna(0)
        urgw = d.urgency.map({'Immediate': 3, 'ASAP': 2, 'Prioritize': 1, 'Schedule': 0.3}).fillna(0)
        struct = d.component.fillna('').str.upper().str.contains('SUPER|SUB|59|60').map({True: 1.5, False: 1.0})
        d['w'] = sevw * urgw * struct
        d['sev_crit'] = d.severity.isin(['Severe', 'Critical']).astype(int)
        d['sec_loss'] = d.description.fillna('').str.lower().str.contains('section loss|loss of bearing|undermin|scour').astype(int)
        g = d.groupby('structure_number_008')
        f['findings_score'] = g.w.sum().reindex(b.index).fillna(0)
        f['n_severe_critical'] = g.sev_crit.sum().reindex(b.index).fillna(0).astype(int)
        f['n_section_loss_scour'] = g.sec_loss.sum().reindex(b.index).fillna(0).astype(int)
    else:
        f['findings_score'] = 0; f['n_severe_critical'] = 0; f['n_section_loss_scour'] = 0
    # (c) element condition states (NBI element data): share of quantity in CS3+CS4, weight CS4 x2
    e = dbio.load_source('elements', raw=RAW)
    e = e[pd.to_numeric(e.ELEMENT_NO, errors='coerce') < 1000]
    e['bad'] = e.CS3_POOR + 2 * e.CS4_SEVERE
    eg = e.groupby('STRUCTURE_NUMBER_008')
    f['element_poor_share'] = (eg.bad.sum() / eg.TOTAL_QTY.sum()).reindex(b.index)
    f['element_cs4_qty'] = eg.CS4_SEVERE.sum().reindex(b.index)
    # (d) age
    yb = pd.to_numeric(b.YEAR_BUILT_027, errors='coerce'); yr = pd.to_numeric(b.YEAR_RECONSTRUCTED_106, errors='coerce')
    f['age_years'] = TODAY.year - np.where(yr > yb, yr, yb)
    # (e) storm exposure: flood-type events within radius, water crossings only, scour critical
    lat = b.LAT_016.map(ddmmss); lon = b.LONG_017.map(lambda v: ddmmss(v, True))
    st = dbio.load_source('storm_events', raw=RAW)
    st = st[st.EVENT_TYPE.isin(STORM_TYPES) & st.YEAR.between(*STORM_YEARS)].dropna(subset=['BEGIN_LAT', 'BEGIN_LON'])
    slat, slon = st.BEGIN_LAT.to_numpy(float), st.BEGIN_LON.to_numpy(float)
    water = b.FEATURES_DESC_006A.fillna('').str.upper().str.startswith('WATER')
    cnt = [int((hav(la, lo, slat, slon) <= STORM_RADIUS_KM).sum()) if la == la else 0 for la, lo in zip(lat, lon)]
    f['flood_events_15km_2015_2025'] = cnt
    f['over_water'] = water.values
    sc = b.SCOUR_CRITICAL_113.astype(str).str.strip()
    f['scour_critical'] = sc.isin(['0', '1', '2', '3']).values
    f['storm_exposure'] = np.where(water, np.array(cnt) * (1 + f.scour_critical.astype(int)), 0)
    # (f) work orders (simulated): repair + emergency in last 3 years, open/deferred
    wo = dbio.load_source('work_orders', raw=RAW)
    wo['DATE_OPENED'] = pd.to_datetime(wo['DATE_OPENED'], errors='coerce')
    rec = wo[(wo.DATE_OPENED >= pd.Timestamp(TODAY) - pd.Timedelta(days=3 * 365)) & wo.CATEGORY.isin(['Repair', 'Emergency'])]
    f['wo_repair_emergency_3y'] = rec.groupby('STRUCTURE_NUMBER_008').size().reindex(b.index).fillna(0).astype(int)
    f['wo_open_or_deferred'] = wo[wo.STATUS.isin(['Open', 'Deferred - winter'])].groupby('STRUCTURE_NUMBER_008').size().reindex(b.index).fillna(0).astype(int)
    # (g) trend from history
    dd = det.set_index('structure_number_008')
    f['drops_last10y'] = dd.drops_last10y.reindex(b.index).fillna(0)
    # composite 0-100 (percentile ranks; report rating inverted so lower rating = higher risk)
    comp = dict(report_rating=1 - pct_rank(f.best_current_rating), findings=pct_rank(f.findings_score),
                elements=pct_rank(f.element_poor_share.fillna(0)), trend=pct_rank(f.drops_last10y),
                age=pct_rank(f.age_years), storm=pct_rank(f.storm_exposure), work_orders=pct_rank(f.wo_repair_emergency_3y))
    f['risk_now_score'] = (sum(RISK_WEIGHTS[k] * v for k, v in comp.items()) * 100).round(1)
    f['risk_now_flag'] = np.where((f.best_current_rating <= 4) | (f.n_severe_critical >= 2) | (f.element_poor_share >= 0.25), 'risky now',
                         np.where(f.risk_now_score >= 60, 'watch', 'ok'))
    f['nbi_lags_report'] = (f.report_min_rating < f.nbi_min_rating)
    return f.reset_index().rename(columns={'STRUCTURE_NUMBER_008': 'structure_number_008'})

# ---------------- 3. pricing ----------------
def pricing(bridges):
    b = bridges.copy()
    b['area_m2'] = pd.to_numeric(b.STRUCTURE_LEN_MT_049, errors='coerce') * pd.to_numeric(b.DECK_WIDTH_MT_052, errors='coerce')
    b['imp_usd'] = pd.to_numeric(b.BRIDGE_IMP_COST_094, errors='coerce') * 1000   # NBI item 94 is $ thousands
    b['total_imp_usd'] = pd.to_numeric(b.TOTAL_IMP_COST_096, errors='coerce') * 1000
    b['wp'] = b.WORK_PROPOSED_075A.fillna('').astype(str).str.strip().str.replace(r'\.0$', '', regex=True)
    b['grp'] = np.where(b.wp.isin(REPLACE_CODES), 'replace', np.where(b.wp.isin(REHAB_CODES), 'rehab', 'other'))
    b['per_m2'] = b.imp_usd / b.area_m2
    ok = b[(b.imp_usd > 0) & (b.area_m2 > 0) & (b.grp != 'other')].copy()
    # held-out check: leave-one-out median $/m2 of the same work group, predict item 94
    errs = []
    for i, r in ok.iterrows():
        others = ok[(ok.index != i) & (ok.grp == r.grp)].per_m2
        pred = others.median() * r.area_m2
        errs.append(abs(pred - r.imp_usd) / r.imp_usd)
    ok['loo_ape'] = errs
    # 5-fold-ish check on log-linear size model is overkill; report LOO MdAPE + within 25%
    rates = {g: dict(lo=ok[ok.grp == g].per_m2.quantile(.1), mid=ok[ok.grp == g].per_m2.median(),
                     hi=ok[ok.grp == g].per_m2.quantile(.9), n=int((ok.grp == g).sum())) for g in ('rehab', 'replace')}
    # targeted repair from bid unit prices
    u = dbio.load_source('unit_costs', raw=RAW); d = u.item_description.str.upper()
    exc = u[d.str.contains(r'DECK EXCAVATION \(PARTIAL DEPTH\)')].low_bid_unit
    mat = u[d.str.contains('CONCRETE REPAIRS') | d.str.contains('RAPID SETTING CONCRETE')].low_bid_unit
    depth_yd = REPAIR_DEPTH_IN / 36
    per_sy = {'lo': depth_yd * (exc.min() + mat.min()), 'mid': depth_yd * (exc.median() + mat.median()), 'hi': depth_yd * (exc.max() + mat.max())}
    # bid-tab check: office estimate vs low bid per item (how far engineer estimates miss bids)
    uu = u[(u.office_estimate_unit > 0) & (u.low_bid_unit > 0)]
    item_ape = (abs(uu.office_estimate_unit - uu.low_bid_unit) / uu.low_bid_unit)
    proj = u.assign(ext_est=u.quantity * u.office_estimate_unit, ext_bid=u.quantity * u.low_bid_unit).groupby('project_id')[['ext_est', 'ext_bid']].sum()
    proj['ape'] = abs(proj.ext_est - proj.ext_bid) / proj.ext_bid
    out = pd.DataFrame({'structure_number_008': b.STRUCTURE_NUMBER_008, 'deck_area_m2': b.area_m2.round(1),
                        'nbi_work_proposed_75A': b.wp, 'nbi_item94_bridge_imp_usd': b.imp_usd, 'nbi_item96_total_imp_usd': b.total_imp_usd})
    sy = b.area_m2 * SQM_TO_SY
    for k in ('lo', 'mid', 'hi'):
        out[f'repair_{k}'] = (sy * REPAIR_SHARE[k] * per_sy[k]).round(-2)
        out[f'rehab_{k}'] = (b.area_m2 * rates['rehab'][k]).round(-3)
        out[f'replace_{k}'] = (b.area_m2 * rates['replace'][k]).round(-3)
    out['cost_basis'] = ('ASSUMPTION. repair = bid unit prices (partial-depth deck excavation + rapid-hardening repair, '
                         f'{REPAIR_DEPTH_IN} in deep) x {int(REPAIR_SHARE["lo"]*100)}-{int(REPAIR_SHARE["hi"]*100)}% of deck; '
                         'rehab/replace = NBI item 94 $/m2 (P10-P90 of network, by item 75A work type). Different cost bases: ratio is rough.')
    metrics = dict(loo_mdape=float(ok.loo_ape.median()), loo_within25=float((ok.loo_ape <= .25).mean()), loo_n=len(ok),
                   rehab_per_m2=rates['rehab'], replace_per_m2=rates['replace'], repair_per_sy_repaired=per_sy,
                   bid_item_office_vs_low_mdape=float(item_ape.median()), bid_item_n=len(uu),
                   bid_project_office_vs_low=proj.ape.round(3).to_dict(), n_exc=len(exc), n_mat=len(mat))
    return out, metrics


def apply_newest_report_forecast(df, last):
    """If the newest report rating is worse than NBI, forecast the next drop from the report rating.

    Years already spent at the report rating are unknown (the report is a point observation),
    so the forecast treats the bridge as just arriving at that rating. The NBI-only year is
    kept in nbi_predicted_drop_year for audit. This stops cards like A-13-001 quoting 2037
    from a stale NBI 6 when the report already rates the substructure 4.
    """
    df = df.copy()
    df["drop_basis"] = "nbi_history"
    df["nbi_predicted_drop_year"] = df["predicted_drop_year"]
    lag = df.nbi_lags_report.eq(True) & df.report_min_rating.notna()
    for i in df.index[lag]:
        cur = int(df.at[i, "report_min_rating"])
        df.at[i, "drop_basis"] = "newest_report"
        df.at[i, "typical_years_at_rating"] = MED.get(cur)
        df.at[i, "years_at_rating"] = 0
        df.at[i, "method"] = "network_median_from_report"
        for h in HORIZONS:
            df.at[i, f"p_drop_{h}y"] = p_hazard(HZ, cur, h)
        if cur in MODEL:
            t, S, _ = MODEL[cur]
            floor = last + 1
            def yr(q):
                return None if q is None else max(floor, int(last + q))
            df.at[i, "predicted_drop_year"] = yr(sv.km_quantile(t, S, 0.5, 0))
            df.at[i, "drop_p10"] = yr(sv.km_quantile(t, S, 0.1, 0))
            df.at[i, "drop_p90"] = yr(sv.km_quantile(t, S, 0.9, 0))
        else:
            df.at[i, "predicted_drop_year"] = None
            df.at[i, "drop_p10"] = None
            df.at[i, "drop_p90"] = None
    return df


# ---------------- 4. triage priority ----------------
def action_for(r):
    if r != r: return 'unknown'
    return 'Monitor' if r >= 7 else ('Preserve / targeted repair' if r >= 5 else ('Rehabilitate' if r == 4 else 'Replace / emergency'))

def priority(bridges, det, rk, pr, trusted, last):
    b = bridges.set_index('STRUCTURE_NUMBER_008')
    df = det.merge(rk, on='structure_number_008', how='left').merge(pr, on='structure_number_008', how='left')
    df = apply_newest_report_forecast(df, last)
    df['bdept'] = df.structure_number_008.map(lambda x: f"{sv.bdept(x)}/{x[6:9]}")
    df['town'] = df.structure_number_008.map(b.TOWN)
    adt = pd.to_numeric(df.structure_number_008.map(b.ADT_029), errors='coerce').fillna(0)
    det_km = pd.to_numeric(df.structure_number_008.map(b.DETOUR_KILOS_019), errors='coerce').fillna(0)
    status = df.structure_number_008.map(b.OPEN_CLOSED_POSTED_041).fillna('A')
    df['adt'] = adt; df['detour_km'] = det_km; df['status_041'] = status
    df['consequence_index'] = (0.6 * pct_rank(np.log1p(adt)) + 0.3 * pct_rank(det_km) + 0.1 * status.isin(['P', 'R', 'D', 'E', 'K']).astype(float)).round(3)
    p5 = df.p_drop_5y.fillna(df.p_drop_5y.median())
    # a drop matters more the closer it takes the bridge to 4 (rehab) or below
    concern = df.best_current_rating.map(lambda r: 1.0 if r <= 6 else (0.5 if r == 7 else 0.1)).fillna(0.5)
    df['risk_index'] = (RISK_NOW_SHARE * df.risk_now_score / 100 + (1 - RISK_NOW_SHARE) * p5 * concern).round(3)
    df['priority_score'] = (100 * df.risk_index * (0.5 + df.consequence_index)).round(1)
    cur = df.best_current_rating
    df['action_now'] = cur.map(action_for)
    df['action_if_wait'] = cur.map(lambda r: action_for(r - 1) if r == r and r >= 5 else action_for(max(r - 1, 2)) if r == r else 'unknown')
    def c(row, act, k):
        return row[f'repair_{k}'] if act.startswith('Preserve') else row[f'rehab_{k}'] if act == 'Rehabilitate' else row[f'replace_{k}'] if act.startswith('Replace') else np.nan
    for k in ('lo', 'hi'):
        df[f'cost_now_{k}'] = df.apply(lambda r: c(r, r.action_now, k), axis=1)
        df[f'cost_if_wait_{k}'] = df.apply(lambda r: c(r, r.action_if_wait, k), axis=1)
    df['cost_of_waiting_range'] = df.apply(lambda r: f"{money(r.cost_if_wait_lo - r.cost_now_hi if r.cost_if_wait_lo > r.cost_now_hi else 0)}-{money(r.cost_if_wait_hi - r.cost_now_lo)}"
                                           if r.cost_now_lo == r.cost_now_lo and r.cost_if_wait_hi == r.cost_if_wait_hi and r.action_now != 'Monitor' else 'n/a', axis=1)
    # window to rating 4 (preservation window) - only for 5/6
    def window(r):
        if r.best_current_rating not in (5, 6) or pd.isna(r.predicted_drop_year): return (None, None)
        yr = int(r.predicted_drop_year) if r.best_current_rating == 5 else int(r.predicted_drop_year + (r.typical_years_at_rating or 0))
        if r.best_current_rating != r.nbi_governing: yr = last + 1   # report already worse than NBI: window as of now
        cd = dt.date(yr, 7, 1)
        if cd <= TODAY: cd = TODAY
        return cd.isoformat(), (cd - dt.timedelta(days=90)).isoformat() if cd > TODAY + dt.timedelta(days=90) else TODAY.isoformat()
    w = df.apply(window, axis=1)
    df['window_close_date'] = [x[0] for x in w]; df['reminder_date'] = [x[1] for x in w]
    def band(r):
        lo = int(r.drop_p10) if r.drop_p10 == r.drop_p10 and r.drop_p10 is not None else '?'
        hi = int(r.drop_p90) if r.drop_p90 == r.drop_p90 and r.drop_p90 is not None else 'open'
        return f"{lo}-{hi}"
    def card(r):
        prefix = ""
        if bool(r.nbi_lags_report) and r.report_min_rating == r.report_min_rating:
            prefix = f"Newest report rates this {int(r.report_min_rating)} (NBI still {int(r.nbi_min_rating)}). "
            if r.best_current_rating <= 4:
                prefix += "Already at or past the preservation window (rating 4). "
        typ = r.typical_years_at_rating
        t = f"Typical time at this rating: {typ:.0f} years." if typ == typ else "Typical time at this rating: n/a."
        nd = int(r.predicted_drop_year) if r.predicted_drop_year == r.predicted_drop_year else f"after {last} (open-ended)"
        p5 = f"{r.p_drop_5y:.0%}" if r.p_drop_5y == r.p_drop_5y else "n/a"
        return f"{prefix}{t} Next drop likely around {nd} (80% band {band(r)}). Network chance of a drop within 5 yrs at this rating: {p5}."
    df['card_label'] = df.apply(card, axis=1)
    def feed(r):
        bits = []
        if r.nbi_lags_report is True: bits.append(f"newest report rates it {int(r.report_min_rating)}, NBI still {int(r.nbi_min_rating)}")
        if isinstance(r.window_close_date, str):
            if trusted:
                bits.append(f"Preservation window closes around {r.window_close_date[:7]}. Cost moves from about {money(r.cost_now_lo)}-{money(r.cost_now_hi)} to about {money(r.cost_if_wait_lo)}-{money(r.cost_if_wait_hi)} (assumptions)")
            else:
                bits.append(f"Early warning to inspect before ~{r.window_close_date[:7]} (could reach rating 4; backtest says treat as a warning, not a forecast)")
        elif r.best_current_rating == r.best_current_rating and r.best_current_rating <= 4:
            bits.append(f"past the preservation window (rating {int(r.best_current_rating)}): {r.action_now.lower()}, assumed {money(r.cost_now_lo)}-{money(r.cost_now_hi)}")
        if r.n_severe_critical: bits.append(f"{int(r.n_severe_critical)} severe/critical findings")
        if r.element_poor_share == r.element_poor_share and r.element_poor_share >= .15: bits.append(f"{r.element_poor_share:.0%} of element quantity poor/severe (CS3+2xCS4)")
        if r.storm_exposure and r.over_water: bits.append(f"water crossing, {int(r.flood_events_15km_2015_2025)} flood-type storm events within {STORM_RADIUS_KM} km 2015-2025")
        bits.append(f"ADT {int(r.adt):,}")
        return f"{r.bdept}: " + '; '.join(bits) + '.'
    df['rationale'] = df.apply(feed, axis=1)
    df = df.sort_values(['priority_score', 'bdept'], ascending=[False, True]).reset_index(drop=True)
    df.insert(0, 'rank', np.arange(1, len(df) + 1))
    return df

# ---------------- main ----------------
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bridges = dbio.load_source('bridges', raw=RAW).astype(str)
    rh = sv.load_history(str(RAW), df=dbio.load_source('rating_history', raw=RAW))
    det, model, table, last = deterioration(rh)
    table.to_csv(OUT / 'time_at_rating.csv', index=False)
    bt, _ = sv.backtest(rh, CUTOFF, last); bt.to_csv(OUT / 'backtest_detail.csv', index=False)
    s = sv.score(bt, last); pb = {h: prob_backtest(rh, h) for h in HORIZONS}
    hb = {h: hazard_backtest(rh, h) for h in HORIZONS}
    use_hazard = hb[5]['brier'] < pb[5]['brier']
    if use_hazard:
        for h in HORIZONS:
            det[f'p_drop_{h}y_km'] = det[f'p_drop_{h}y']; det[f'p_drop_{h}y'] = det[f'p_drop_{h}y_hazard']
    trusted = bool(s['acc2'] >= TRUST_ACC2 and s['band_cov'] >= TRUST_COVER)
    rk = risk_now(bridges, det, last)
    pr, pm = pricing(bridges)
    pri = priority(bridges, det, rk, pr, trusted, last)
    det.to_csv(OUT / 'deterioration.csv', index=False); pr.to_csv(OUT / 'pricing.csv', index=False)
    rk.to_csv(OUT / 'risk_now.csv', index=False)
    cols = ['rank', 'bdept', 'structure_number_008', 'town', 'priority_score', 'risk_index', 'consequence_index', 'risk_now_score', 'risk_now_flag',
            'triage_group', 'nbi_min_rating', 'report_min_rating', 'best_current_rating', 'nbi_lags_report', 'p_drop_2y', 'p_drop_5y',
            'method', 'drop_basis', 'nbi_predicted_drop_year', 'years_at_rating', 'typical_years_at_rating', 'predicted_drop_year', 'drop_p10', 'drop_p90',
            'window_close_date', 'reminder_date', 'action_now', 'action_if_wait', 'cost_now_lo', 'cost_now_hi', 'cost_if_wait_lo', 'cost_if_wait_hi',
            'cost_of_waiting_range', 'nbi_item94_bridge_imp_usd', 'n_severe_critical', 'n_section_loss_scour', 'element_poor_share', 'age_years',
            'flood_events_15km_2015_2025', 'over_water', 'scour_critical', 'wo_repair_emergency_3y', 'adt', 'detour_km', 'status_041',
            'card_label', 'rationale']
    pri[cols].to_csv(OUT / 'priority_inputs.csv', index=False)
    acc_line = (f"Fit on NBI history through {CUTOFF} only: predicted the next governing-rating drop within two years for "
                f"{s['acc2']:.0%} of the bridges that actually dropped in {CUTOFF+1}-{last} (n={s['n_acc']}; open-ended predictions count as misses); "
                f"naive 'entry year + network median' baseline {s['acc2_naive']:.0%}. 80% band contained the outcome for {s['band_cov']:.0%} of {s['n_eval']} bridges.")
    metrics = dict(accuracy_line=acc_line, within2=s['acc2'], n_dropped=s['n_acc'], naive_within2=s['acc2_naive'], band_coverage=s['band_cov'],
                   n_eval=s['n_eval'], yesno=s['yesno'], majority=s['majority'], by_method={k: dict(hit=float(v['mean']), n=int(v['count'])) for k, v in s['by_method'].iterrows()},
                   prob_backtest=pb, hazard_backtest=hb, prob_model_used='yearly_hazard_by_rating' if use_hazard else 'km_conditional', yearly_hazard=HZ, output_mode='cost_forecast' if trusted else 'inspect_early_warning', pricing=pm,
                   time_at_rating=table.to_dict(orient='records'))
    (OUT / 'metrics.json').write_text(json.dumps(metrics, indent=1, default=lambda o: None if (isinstance(o, float) and np.isnan(o)) else str(o)))
    with open(OUT / 'backtest_summary.md', 'w') as f:
        f.write(f"# Deterioration backtest (fit <= {CUTOFF}, test {CUTOFF+1}-{last})\n\n**Accuracy line:** {acc_line}\n\n")
        f.write(f"- Within-2-yr hit rate by method: " + ', '.join(f"{k} {v['mean']:.0%} (n={int(v['count'])})" for k, v in s['by_method'].iterrows()) + "\n")
        f.write(f"- Will-it-drop-by-{last} yes/no agreement {s['yesno']:.0%} vs always-guess-majority {s['majority']:.0%}.\n")
        for h, v in pb.items():
            f.write(f"- P(drop within {h} yrs) from {CUTOFF}: n={v['n']}, observed rate {v['base_rate']:.0%}, mean predicted {v['mean_pred']:.0%}, "
                    f"Brier {v['brier']:.3f} vs base-rate Brier {v['brier_base']:.3f}, AUC {v['auc']:.2f}.\n")
        for h, v in hb.items():
            f.write(f"- Simpler yearly-hazard-by-rating model, P(drop within {h} yrs): n={v['n']}, observed {v['base_rate']:.0%}, mean predicted {v['mean_pred']:.0%}, "
                    f"Brier {v['brier']:.3f} vs base-rate {v['brier_base']:.3f}, AUC {v['auc']:.2f}.\n")
        f.write(f"- Probability model used in outputs: {metrics['prob_model_used']} (lower 5-yr Brier).\n")
        f.write(f"\n**Output mode:** `{metrics['output_mode']}` (cost wording only if within-2-yr >= {TRUST_ACC2:.0%} and band coverage >= {TRUST_COVER:.0%}).\n")
    with open(OUT / 'pricing_metrics.md', 'w') as f:
        f.write("# Pricing model (ASSUMPTIONS)\n\n")
        f.write(f"- Rehab $/m2 deck (NBI item 94, work codes 34-38): P10 {money(pm['rehab_per_m2']['lo'])}, median {money(pm['rehab_per_m2']['mid'])}, P90 {money(pm['rehab_per_m2']['hi'])} (n={pm['rehab_per_m2']['n']}).\n")
        f.write(f"- Replace $/m2 deck (work codes 31-33): P10 {money(pm['replace_per_m2']['lo'])}, median {money(pm['replace_per_m2']['mid'])}, P90 {money(pm['replace_per_m2']['hi'])} (n={pm['replace_per_m2']['n']}).\n")
        f.write(f"- Held-out (leave-one-out) error predicting each bridge's NBI item 94 from area x others' median $/m2: median APE {pm['loo_mdape']:.1%}, within 25% for {pm['loo_within25']:.0%} (n={pm['loo_n']}). "
                "This checks consistency with the NBI's own (likely formula-based) estimates, NOT real bids.\n")
        f.write(f"- Real-bid check (3 MassDOT bid tabulations): engineer's office estimate vs low bid, median per-item APE {pm['bid_item_office_vs_low_mdape']:.0%} (n={pm['bid_item_n']} items); "
                f"project totals APE {pm['bid_project_office_vs_low']}.\n")
        f.write(f"- Targeted repair $ per SY repaired (bid items, {REPAIR_DEPTH_IN} in deep): lo {money(pm['repair_per_sy_repaired']['lo'])}, mid {money(pm['repair_per_sy_repaired']['mid'])}, hi {money(pm['repair_per_sy_repaired']['hi'])}; "
                f"times assumed {REPAIR_SHARE['lo']:.0%}-{REPAIR_SHARE['hi']:.0%} of deck area. Excludes mobilization, traffic control, design.\n")
    demo(pri, rh, OUT)
    print(acc_line); print(json.dumps({k: metrics[k] for k in ('output_mode', 'prob_backtest')}, default=str))
    print(pri[['rank', 'bdept', 'town', 'priority_score', 'risk_now_flag', 'best_current_rating', 'p_drop_5y', 'triage_group']].head(12).to_string(index=False))

def demo(pri, rh, out):
    ser = sv.series(rh); last = int(rh.year.max())
    def hist(bid): y, r = ser[bid]; return ', '.join(f"{a}:{b}" for a, b in zip(y, r))
    c = pri[(pri.nbi_governing.isin([5, 6])) & (pri.best_current_rating == pri.nbi_governing) & pri.window_close_date.notna()].copy()
    def ok(bid):
        y, r = ser[bid]
        return (sum(r[i] < r[i-1] for i in range(1, len(r))) >= 2 and not any(r[i] > r[i-1] for i in range(1, len(r)))
                and all(y[i] - y[i-1] == 1 for i in range(1, len(y))) and len(y) >= 15 and any(r[i] < r[i-1] and y[i] >= last - 10 for i in range(1, len(r))))
    c = c[c.structure_number_008.map(ok)]
    c = c[c.window_close_date > (TODAY + dt.timedelta(days=365)).isoformat()]   # still time to act
    c['own'] = (c.method == 'own_trend').astype(int)
    c = c.sort_values(['own', 'priority_score'], ascending=[False, False])
    with open(out / 'demo_bridges.md', 'w') as f:
        f.write("# Demo bridges (all costs are planning assumptions)\n\n")
        if len(c):
            h = c.iloc[0]
            f.write(f"## Hero 'act now and save': {h.bdept} ({h.town})\n\nRule: NBI 5/6 and newest report agrees, >=2 drops, never improved, no missing years, a drop in last 10 yrs, >=15 yrs history, window closes >12 months from today; own-trend first, then priority. Qualified: {len(c)} ({', '.join(c.bdept.head(6))}).\n\n")
            f.write(f"- Governing history: {hist(h.structure_number_008)}\n- Method {h.method}; at {int(h.nbi_governing)} since {int(h.at_rating_since)}; next drop ~{h.predicted_drop_year:.0f} (band {h.drop_p10:.0f}-{h.drop_p90:.0f}); P(drop 2y) {h.p_drop_2y:.0%}, 5y {h.p_drop_5y:.0%}.\n")
            f.write(f"- Window close {h.window_close_date}; reminder {h.reminder_date}. Now: {h.action_now} {money(h.cost_now_lo)}-{money(h.cost_now_hi)}; if wait: {h.action_if_wait} {money(h.cost_if_wait_lo)}-{money(h.cost_if_wait_hi)}; NBI item 94 own figure {money(h.nbi_item94_bridge_imp_usd)}.\n")
            f.write(f"- Card: {h.card_label}\n- Rationale: {h.rationale}\n\n")
        a = pri[pri.bdept.str.startswith('A-13-024')]
        if len(a):
            x = a.iloc[0]
            f.write(f"## 'Too late': A-13-024 ({x.town})\n\n- NBI min rating {x.nbi_min_rating:.0f} (deck/super/sub 6/6/6); newest report (2025-07-08, real town report per triage engine) min {x.report_min_rating:.0f} (super 4).\n")
            f.write(f"- NBI-only history: {hist(x.structure_number_008)} - the rating-history model alone would say 'still at 6' ({x.card_label}). This is the database-lag problem the alert is meant to catch.\n")
            f.write(f"- Action now: {x.action_now} {money(x.cost_now_lo)}-{money(x.cost_now_hi)} (assumption; NBI item 94 = {money(x.nbi_item94_bridge_imp_usd)}); findings severe/critical {x.n_severe_critical}; risk-now {x.risk_now_score} ({x.risk_now_flag}); rank {x['rank']} of 200.\n")
            f.write("- '100% section loss at beam ends' is NOT in the parsed data on this branch (parsed findings: pedestals 4 -> 2, code S-A; report text 'loss of bearing area'). Verify against the PDF before quoting it.\n")

def pipeline(argv=None):
    """Models → rank comparison → dashboard. Called by run.py and python -m engine.prediction_models."""
    import argparse
    ap = argparse.ArgumentParser(description="Prediction models using the Grokathon bridges.sqlite")
    ap.add_argument("--db", default=os.environ.get("TRIAGE_DB"),
                    help="Path to bridges.sqlite (default: $TRIAGE_DB or <RAW>/bridges.sqlite)")
    args, _ = ap.parse_known_args(argv)
    path = dbio.resolve_db(args.db, raw=RAW)
    os.environ["TRIAGE_DB"] = str(path)
    print(f"Using bridges database: {path}")
    main()
    # Imports after main() so RAW / OUT from this package are already on sys.path.
    from compare_ranks import main as compare_main
    from build_dashboard import main as dash_main
    compare_main()
    dash_main()
    info = dbio.write_predictions(OUT)
    print("Wrote pred_* tables to", info["db"], info["written"])
    print("Input sources:")
    for row in dbio.fallbacks():
        print(" -", row)


if __name__ == '__main__':
    pipeline()
