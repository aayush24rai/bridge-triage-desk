#!/usr/bin/env python3
"""Preservation window: triage INPUTS (not decisions).

Usage:  python preservation_window.py <path/to/data/bridges> [out_dir]

Reads DERIVED_rating_history.csv, DERIVED_bridges.csv, DERIVED_unit_costs.csv.
Writes predictions.csv, time_at_rating.csv, backtest_detail.csv,
backtest_summary.md, demo_bridges.md into out_dir (default: current dir).

Method (kept deliberately simple; see README.md):
 * Governing rating = min(deck 58, superstructure 59, substructure 60, culvert 62) per NBI year.
 * One-year blips (6,5,6) are smoothed out as inspection noise.
 * Spells = consecutive years at the same governing rating. A spell ends in a DROP (event),
   in an IMPROVEMENT (treated as censored: work reset the clock), or at the last record (censored).
   Spells that start in the first record are left-censored (entry unknown) and excluded from
   the duration fit. Gaps in submissions are skipped (rating compared to the previous record).
 * Time at rating r = Kaplan-Meier on spell durations (event or censored) -> median, P10, P90.
 * Own trend: a bridge with >=15 yrs since its last improvement, >=2 rating points of decline,
   negative linear slope with R^2>=0.6 uses its own line (year it crosses current-0.5),
   otherwise the network median conditional on years already spent at the rating.
"""
import sys, os, math, datetime as dt
from pathlib import Path
import numpy as np, pandas as pd

TODAY = dt.date(2026, 12, 5)
LAST_OBS_YEAR_DEFAULT = 2025
COMP = ['DECK_COND_058', 'SUPERSTRUCTURE_COND_059', 'SUBSTRUCTURE_COND_060', 'CULVERT_COND_062']
SQM_TO_SY = 1.19599

def bdept(s):
    s = str(s)
    return f"{s[0]}-{s[1:3]}-{s[3:6]}" if len(s) >= 6 else s

# ---------------- ratings ----------------
def load_history(path, df=None):
    if df is None:
        try:
            from dbio import load_source
            rh = load_source("rating_history", raw=Path(path) if path else None)
        except Exception:
            rh = pd.read_csv(os.path.join(path, 'DERIVED_rating_history.csv'), dtype=str)
    else:
        rh = df.copy()
    rh = rh.copy()
    for c in rh.columns:
        rh[c] = rh[c].astype(str)
    rh['year'] = pd.to_numeric(rh['NBI_YEAR'], errors='coerce')
    for c in COMP:
        rh[c + '_n'] = pd.to_numeric(rh[c], errors='coerce')
    rh['gov'] = rh[[c + '_n' for c in COMP]].min(axis=1)
    rh = rh.dropna(subset=['gov', 'year'])
    rh['id'] = rh['CURRENT_STRUCTURE_NUMBER_008']
    return rh.sort_values(['id', 'year'])

def series(rh, max_year=None):
    out = {}
    for bid, g in rh.groupby('id'):
        if max_year is not None:
            g = g[g.year <= max_year]
        if len(g) == 0:
            continue
        y = g.year.astype(int).tolist(); r = g.gov.astype(int).tolist()
        for i in range(1, len(r) - 1):            # smooth single-year blips
            if r[i - 1] == r[i + 1] != r[i]:
                r[i] = r[i - 1]
        out[bid] = (y, r)
    return out

def spells(y, r):
    """list of dicts: rating, entry, end, dur, event('drop'|'improve'|'censored'), left_censored"""
    res = []; i = 0
    while i < len(r):
        j = i
        while j + 1 < len(r) and r[j + 1] == r[i]:
            j += 1
        left = (i == 0)
        if j + 1 < len(r):
            ev = 'drop' if r[j + 1] < r[i] else 'improve'
            end = y[j + 1]                       # year the change was first seen
        else:
            ev = 'censored'; end = y[j]
        res.append(dict(rating=r[i], entry=y[i], end=end, dur=end - y[i], event=ev, left_censored=left))
        i = j + 1
    return res

def km(durs, events):
    """Kaplan-Meier: returns (times, survival) step function."""
    d = np.asarray(durs, float); e = np.asarray(events, bool)
    times = np.unique(d[e]); S = []; s = 1.0
    for t in times:
        at_risk = (d >= t).sum(); deaths = ((d == t) & e).sum()
        s *= 1 - deaths / at_risk if at_risk else 1
        S.append(s)
    return times, np.array(S)

def km_quantile(times, S, q, given=0.0):
    """smallest t>=given with S(t)/S(given) <= 1-q ; None if not reached (open-ended)."""
    s0 = 1.0
    if given > 0:
        m = times < given                       # survival just before 'given' (still at rating then)
        s0 = S[m][-1] if m.any() else 1.0
    for t, s in zip(times, S):
        if t >= given and s / s0 <= 1 - q:
            return float(t)
    return None

def fit_time_at_rating(ser):
    rows = []
    for bid, (y, r) in ser.items():
        for sp in spells(y, r):
            sp['id'] = bid; rows.append(sp)
    sp = pd.DataFrame(rows)
    usable = sp[~sp.left_censored]
    model = {}; table = []
    for rating in range(9, 0, -1):
        u = usable[usable.rating == rating]
        if len(u) == 0:
            continue
        t, S = km(u.dur, u.event == 'drop')
        q = {p: km_quantile(t, S, p) for p in (0.1, 0.5, 0.9)}
        model[rating] = (t, S, u.dur.max())
        comp = u[u.event == 'drop'].dur
        table.append(dict(rating=rating, n_spells=len(u), n_drops=int((u.event == 'drop').sum()),
                          n_censored=int((u.event != 'drop').sum()),
                          km_median_years=q[0.5], km_p10=q[0.1], km_p90=q[0.9],
                          median_completed_spells=float(comp.median()) if len(comp) else None))
    return model, pd.DataFrame(table), sp

def own_trend(y, r):
    """fit since last improvement; return (slope, intercept, se, r2, n) or None."""
    y = np.array(y); r = np.array(r)
    start = 0
    for i in range(1, len(r)):
        if r[i] > r[i - 1]:
            start = i
    y, r = y[start:], r[start:]
    if len(y) < 8 or y[-1] - y[0] < 15 or r[0] - r[-1] < 2:
        return None
    A = np.vstack([y, np.ones_like(y)]).T
    coef, *_ = np.linalg.lstsq(A, r, rcond=None)
    pred = A @ coef; ss_res = ((r - pred) ** 2).sum(); ss_tot = ((r - r.mean()) ** 2).sum()
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0
    if coef[0] >= 0 or r2 < 0.6:
        return None
    se = math.sqrt(ss_res / (len(y) - 2) / ((y - y.mean()) ** 2).sum())
    return coef[0], coef[1], se, r2, len(y)

def predict_next_drop(y, r, model, last_year):
    """return dict with predicted year (+P10/P90), method, years at rating."""
    sp = spells(y, r)[-1]
    cur = r[-1]; entry = sp['entry']; elapsed = last_year - entry
    out = dict(current_rating=cur, at_rating_since=entry, years_at_rating=elapsed,
               entry_known=not sp['left_censored'])
    tr = own_trend(y, r)
    floor = last_year + 1
    if tr:
        b, a, se, r2, n = tr
        target = cur - 0.5
        def cross(slope):
            return (target - a - (b - slope) * np.mean(y) ) if False else None
        yr = (target - a) / b
        # band from slope +/- 1.28 se, pivoting at mean of fitted years
        ym = np.mean(y[-n:]); rm = a + b * ym
        lo_s, hi_s = b - 1.28 * se, min(b + 1.28 * se, -1e-3)
        yrs = sorted([ym + (target - rm) / lo_s, ym + (target - rm) / hi_s])
        out.update(method='own_trend', trend_r2=round(r2, 2), trend_years_per_point=round(-1 / b, 1),
                   pred=max(floor, round(yr)), p10=max(floor, math.floor(yrs[0])), p90=max(floor, math.ceil(yrs[1])))
        return out
    if cur not in model:
        out.update(method='no_model', pred=None, p10=None, p90=None); return out
    t, S, mx = model[cur]
    q50 = km_quantile(t, S, 0.5, elapsed); q10 = km_quantile(t, S, 0.1, elapsed); q90 = km_quantile(t, S, 0.9, elapsed)
    def yr(q):
        return None if q is None else max(floor, int(entry + q))
    out.update(method='network_median', pred=yr(q50), p10=yr(q10), p90=yr(q90),
               p90_open=q90 is None, pred_open=q50 is None)
    if out['pred'] is None:     # survived longer than the network ever drops: open ended
        out['pred'] = None
    return out

# ---------------- costs ----------------
def action_for(rating):
    if rating >= 7: return 'Monitor / routine maintenance'
    if rating >= 5: return 'Preserve / targeted repair'
    if rating == 4: return 'Rehabilitate'
    return 'Replace / emergency work'

def cost_model(path, bridges):
    u = pd.read_csv(os.path.join(path, 'DERIVED_unit_costs.csv'))
    d = u.item_description.str.upper()
    exc = u[d.str.contains(r'DECK EXCAVATION \(PARTIAL DEPTH\)')].low_bid_unit
    mat = u[d.str.contains('CONCRETE REPAIRS') | d.str.contains('RAPID SETTING CONCRETE')].low_bid_unit
    steel = u[d.str.contains('STEEL REPAIRS')].low_bid_unit
    # per SY of repaired surface, assumed 4 inch (0.111 yd) depth: (excavation + repair material) $/CY
    depth_yd = 4 / 36
    per_sy = {k: depth_yd * (f(exc) + f(mat)) for k, f in (('lo', np.min), ('mid', np.median), ('hi', np.max))}
    share = {'lo': 0.05, 'mid': 0.10, 'hi': 0.20}     # ASSUMED share of deck area needing targeted repair
    # NBI item 94 (bridge improvement cost, $ thousands) per m2 deck area, by proposed work (item 75A)
    b = bridges.copy()
    b['area_m2'] = pd.to_numeric(b.STRUCTURE_LEN_MT_049, errors='coerce') * pd.to_numeric(b.DECK_WIDTH_MT_052, errors='coerce')
    b['imp_usd'] = pd.to_numeric(b.BRIDGE_IMP_COST_094, errors='coerce') * 1000
    b['wp'] = b.WORK_PROPOSED_075A.fillna('').astype(str).str.strip()
    b['per_m2'] = b.imp_usd / b.area_m2
    ok = b[(b.imp_usd > 0) & (b.area_m2 > 0)]
    rep = ok[ok.wp.isin(['31', '32', '33'])].per_m2           # replacement codes
    reh = ok[ok.wp.isin(['34', '35', '36', '37', '38'])].per_m2  # rehab / deck work codes
    q = lambda s: {'lo': s.quantile(.25), 'mid': s.median(), 'hi': s.quantile(.75), 'n': len(s)}
    cm = dict(per_sy=per_sy, share=share, rehab_m2=q(reh), replace_m2=q(rep),
              n_exc=len(exc), n_mat=len(mat), steel_lb=(steel.min(), steel.max()))
    return cm, b.set_index('STRUCTURE_NUMBER_008')

def price(action, area_m2, cm):
    if not area_m2 or np.isnan(area_m2):
        return None
    if action.startswith('Preserve'):
        sy = area_m2 * SQM_TO_SY
        return {k: sy * cm['share'][k] * cm['per_sy'][k] for k in ('lo', 'mid', 'hi')}
    if action == 'Rehabilitate':
        return {k: area_m2 * cm['rehab_m2'][k] for k in ('lo', 'mid', 'hi')}
    if action.startswith('Replace'):
        return {k: area_m2 * cm['replace_m2'][k] for k in ('lo', 'mid', 'hi')}
    return None

def money(x):
    if x is None or (isinstance(x, float) and np.isnan(x)): return 'n/a'
    if x >= 1e6: return f"${x/1e6:.1f}M"
    if x >= 1e3: return f"${x/1e3:.0f}k"
    return f"${x:.0f}"

def rng(c):
    return 'n/a' if c is None else f"{money(c['lo'])}-{money(c['hi'])}"

# ---------------- backtest ----------------
def backtest(rh, cutoff=2015, end=2025):
    ser_fit = series(rh, cutoff); ser_all = series(rh)
    model, table, _ = fit_time_at_rating(ser_fit)
    # naive baseline: entry year + unconditional network median (ignores time already spent)
    rows = []
    for bid, (y, r) in ser_fit.items():
        if y[-1] < cutoff - 1 or r[-1] < 4:
            continue  # needs a 2014/2015 record; <=3 already in replace territory
        p = predict_next_drop(y, r, model, cutoff)
        ya, ra = ser_all[bid]
        cur = r[-1]; actual = None; status = 'no_drop_by_%d' % end
        for yy, rr in zip(ya, ra):
            if yy <= cutoff: continue
            if rr > cur: status = 'improved_first'; break
            if rr < cur: actual = yy; status = 'dropped'; break
        if ya[-1] < end and status == 'no_drop_by_%d' % end:
            status = 'lost_record'
        t, S, _ = model.get(cur, (None, None, None))
        sp = spells(y, r)[-1]
        naive_med = km_quantile(t, S, 0.5) if t is not None else None
        naive = None if naive_med is None else max(cutoff + 1, int(sp['entry'] + naive_med))
        rows.append(dict(id=bid, bdept=bdept(bid), rating_2015=cur, method=p['method'], pred=p['pred'],
                         p10=p['p10'], p90=p['p90'], naive_pred=naive, actual_drop_year=actual, status=status))
    bt = pd.DataFrame(rows)
    return bt, table

def score(bt, end=2025):
    ev = bt[bt.status.isin(['dropped', f'no_drop_by_{end}'])].copy()
    d = ev[ev.status == 'dropped']
    def within2(col, df):
        # open-ended / missing prediction counts as a miss
        return (abs(df[col].fillna(99999) - df.actual_drop_year) <= 2).mean(), len(df)
    acc, n_d = within2('pred', d)
    acc_naive, n_dn = within2('naive_pred', d)
    # band coverage over all evaluable: dropped -> actual in [p10,p90]; not dropped -> p90 open or > end
    def covered(row):
        hi = row.p90 if pd.notna(row.p90) else 9999
        lo = row.p10 if pd.notna(row.p10) else 0
        if row.status == 'dropped':
            return lo <= row.actual_drop_year <= hi
        return hi > end
    cov = ev.apply(covered, axis=1).mean()
    # yes/no: predicted drop by end vs actual
    pred_yes = ev.pred.fillna(9999) <= end; act_yes = ev.status == 'dropped'
    yn = (pred_yes == act_yes).mean()
    base_rate = act_yes.mean(); majority = max(base_rate, 1 - base_rate)
    return dict(n_eval=len(ev), n_dropped=len(d), acc2=acc, n_acc=n_d, acc2_naive=acc_naive, n_naive=n_dn,
                band_cov=cov, yesno=yn, majority=majority, base_rate=base_rate,
                n_improved=int((bt.status == 'improved_first').sum()), n_lost=int((bt.status == 'lost_record').sum()),
                by_method=d.assign(hit=abs(d.pred - d.actual_drop_year) <= 2).groupby('method').hit.agg(['mean', 'count']))

# ---------------- main ----------------
def main(path, out):
    os.makedirs(out, exist_ok=True)
    rh = load_history(path)
    bridges = pd.read_csv(os.path.join(path, 'DERIVED_bridges.csv'), dtype=str)
    last_year = int(rh.year.max())
    ser = series(rh)
    model, table, sp = fit_time_at_rating(ser)
    table.to_csv(os.path.join(out, 'time_at_rating.csv'), index=False)

    bt, bt_table = backtest(rh, 2015, last_year)
    bt.to_csv(os.path.join(out, 'backtest_detail.csv'), index=False)
    s = score(bt, last_year)
    trust = s['acc2'] >= 0.5 and s['band_cov'] >= 0.7
    mode = 'cost_forecast' if trust else 'inspect_early_warning'

    cm, bidx = cost_model(path, bridges)
    med = {int(r.rating): r.km_median_years for r in table.itertuples()}
    rows = []
    for bid, (y, r) in ser.items():
        p = predict_next_drop(y, r, model, last_year)
        cur = p['current_rating']
        brow = bidx.loc[bid] if bid in bidx.index else None
        area = float(brow.area_m2) if brow is not None else np.nan
        # window = year the bridge is expected to reach 4 (preserve -> rehab), only meaningful from 5/6
        close = close_lo = close_hi = None
        if cur in (5, 6) and p['pred'] is not None:
            close, close_lo, close_hi = p['pred'], p['p10'], p['p90']
            if cur == 6 and 5 in model:   # add time at 5 (quantiles added: conservative, wide band)
                t5, S5, _ = model[5]
                m5, l5, h5 = (km_quantile(t5, S5, q) for q in (0.5, 0.1, 0.9))
                close = close + m5 if m5 is not None else None
                close_lo = close_lo + l5 if (close_lo is not None and l5 is not None) else None
                close_hi = close_hi + h5 if (close_hi is not None and h5 is not None) else None
        act_now = action_for(cur)
        act_after = action_for(cur - 1) if cur >= 5 else action_for(max(cur - 1, 1))
        if cur in (5, 6): act_after = 'Rehabilitate'
        c_now = price(act_now, area, cm); c_after = price(act_after, area, cm)
        typical = med.get(cur)
        drop_txt = (f"{p['pred']}" if p['pred'] else f"after {last_year} (open-ended)")
        band_txt = f"{p['p10'] or '?'}-{p['p90'] if p['p90'] else 'open'}"
        card = (f"Typical time at this rating: {typical:.0f} years. " if typical else "Typical time at this rating: n/a. ") + \
               f"Next drop likely around {drop_txt} (80% band {band_txt})."
        close_date = remind = months = None; feed = alert = ''
        if close is not None:
            cd = dt.date(int(close), 7, 1); close_date = cd.isoformat()
            remind = (cd - dt.timedelta(days=90)).isoformat()
            months = max(0, (cd.year - TODAY.year) * 12 + cd.month - TODAY.month)
            cband = f"{int(close_lo) if close_lo else '?'}-{int(close_hi) if close_hi else 'open'}"
            if mode == 'cost_forecast':
                alert = (f"Preservation window closes around {cd:%b %Y} (80% band {cband}). "
                         f"Cost moves from about {rng(c_now)} ({act_now.lower()}) to about {rng(c_after)} (rehabilitate). "
                         f"All costs are planning assumptions.")
            else:
                alert = (f"Early warning to inspect: model suggests this bridge could reach rating 4 around {cd.year} "
                         f"(80% band {cband}, roughly {months} months). Inspect before then; repair now is assumed "
                         f"~{rng(c_now)}, rehab later ~{rng(c_after)} (assumptions, different cost bases - not a forecast).")
            feed = f"{bdept(bid)} ({cur}): {alert}"
        elif cur <= 4:
            alert = f"Past the preservation window: rating {cur}. Typical action now: {act_now.lower()} (~{rng(c_now)}, assumption)."
            feed = f"{bdept(bid)} ({cur}): {alert}"
        rows.append(dict(
            structure_number=bid, bdept=bdept(bid), town=brow.TOWN if brow is not None else '',
            deck=brow.DECK_COND_058 if brow is not None else '', superstructure=brow.SUPERSTRUCTURE_COND_059 if brow is not None else '',
            substructure=brow.SUBSTRUCTURE_COND_060 if brow is not None else '',
            current_rating_governing=cur, at_rating_since=p['at_rating_since'], years_at_rating=p['years_at_rating'],
            entry_known=p['entry_known'], typical_years_at_rating=typical,
            method=p['method'], trend_r2=p.get('trend_r2'), trend_years_per_point=p.get('trend_years_per_point'),
            predicted_drop_year=p['pred'], drop_p10=p['p10'], drop_p90=p['p90'],
            action_now=act_now, action_after=act_after, deck_area_m2=round(area, 1) if area == area else None,
            cost_now_low=c_now and round(c_now['lo']), cost_now_mid=c_now and round(c_now['mid']), cost_now_high=c_now and round(c_now['hi']),
            cost_after_low=c_after and round(c_after['lo']), cost_after_mid=c_after and round(c_after['mid']), cost_after_high=c_after and round(c_after['hi']),
            nbi_item94_bridge_imp_cost_usd=float(brow.imp_usd) if brow is not None else None,
            nbi_work_proposed_75A=brow.wp if brow is not None else '',
            window_close_year=close, window_close_p10=close_lo, window_close_p90=close_hi,
            window_close_date=close_date, months_to_close=months, reminder_date=remind,
            output_mode=mode, card_label=card, alert_text=alert, monday_feed=feed,
            cost_note='ASSUMPTION: repair = bid unit prices x assumed share of deck; rehab/replace = NBI item 94 $/m2 network IQR. Different cost bases; ratio is rough.'))
    pr = pd.DataFrame(rows).sort_values(['window_close_year', 'current_rating_governing'], na_position='last')
    pr.to_csv(os.path.join(out, 'predictions.csv'), index=False)
    write_reports(out, table, bt, s, mode, cm, pr, ser, rh, last_year)
    return pr, s

def write_reports(out, table, bt, s, mode, cm, pr, ser, rh, last_year):
    line = (f"Fit on NBI history through 2015 only: predicted the next governing-rating drop within two years for "
            f"{s['acc2']:.0%} of the bridges that actually dropped in 2016-{last_year} (n={s['n_acc']}); "
            f"a naive 'entry year + network median' baseline scored {s['acc2_naive']:.0%} (n={s['n_naive']}). "
            f"The 80% band contained the outcome for {s['band_cov']:.0%} of {s['n_eval']} evaluable bridges.")
    with open(os.path.join(out, 'backtest_summary.md'), 'w') as f:
        f.write("# Preservation window - backtest (fit <=2015, test 2016-%d)\n\n" % last_year)
        f.write("**Accuracy line:** " + line + "\n\n")
        f.write(f"- Evaluable bridges (rated >=4 in 2014/2015, record continues): {s['n_eval']}; dropped in test window: {s['n_dropped']} "
                f"({s['base_rate']:.0%}); excluded because rating improved first (work done): {s['n_improved']}; record lost: {s['n_lost']}.\n")
        f.write(f"- Will-it-drop-by-{last_year} yes/no agreement: {s['yesno']:.0%} (always-guess-the-majority baseline: {s['majority']:.0%}).\n")
        f.write("- Within-2-years hit rate by method (bridges that dropped):\n\n")
        for m_, row_ in s['by_method'].iterrows():
            f.write(f"  - {m_}: {row_['mean']:.0%} (n={int(row_['count'])})\n")
        f.write("\n")
        f.write(f"**Output mode chosen:** `{mode}` (rule: cost wording only if within-2-yr accuracy >=50% AND band coverage >=70%).\n\n")
        f.write("Governing rating = min(deck, superstructure, substructure, culvert). One-year blips smoothed. "
                "Bridges whose rating went up before dropping are excluded (maintenance reset the clock).\n")
    with open(os.path.join(out, '_accuracy_line.txt'), 'w') as f:
        f.write(line)
    # demo
    a = pr[pr.bdept == 'A-13-024']
    cand = pr[pr.current_rating_governing.isin([5, 6]) & pr.window_close_year.notna()].copy()
    def falling(bid):
        y, r = ser[bid]
        drops = sum(1 for i in range(1, len(r)) if r[i] < r[i - 1]); ups = sum(1 for i in range(1, len(r)) if r[i] > r[i - 1])
        gaps = sum(1 for i in range(1, len(y)) if y[i] - y[i - 1] > 1)
        recent = any(r[i] < r[i - 1] and y[i] >= last_year - 10 for i in range(1, len(r)))
        return drops, ups, gaps, recent, len(y)
    cand[['n_drops', 'n_ups', 'n_gaps', 'recent_drop', 'n_years']] = cand.structure_number.apply(lambda b: pd.Series(falling(b)))
    cand = cand[(cand.n_drops >= 2) & (cand.n_ups == 0) & (cand.n_gaps == 0) & cand.recent_drop & (cand.n_years >= 15)]
    cand['pref'] = (cand.method == 'own_trend').astype(int)
    cand = cand.sort_values(['pref', 'months_to_close', 'n_years'], ascending=[False, True, False])
    cand.to_csv(os.path.join(out, 'hero_candidates.csv'), index=False)
    with open(os.path.join(out, 'demo_bridges.md'), 'w') as f:
        f.write("# Demo bridges\n\nAll costs are planning assumptions (see README). Mode: `%s`.\n\n" % mode)
        if len(cand):
            h = cand.iloc[0]; y, r = ser[h.structure_number]
            f.write(f"## Hero - 'act now and save': {h.bdept} ({h.town})\n\n")
            f.write(f"- Selection rule: governing rating 5 or 6, >=2 drops, never improved, no missing years, a drop in the last 10 years, >=15 yrs of records; own-trend bridges first, then soonest window. {len(cand)} bridges qualified (hero_candidates.csv).\n")
            f.write(f"- 2025 NBI: deck {h.deck}, superstructure {h.superstructure}, substructure {h.substructure}; governing {h.current_rating_governing} since {h.at_rating_since}.\n")
            f.write(f"- Governing rating history: " + ", ".join(f"{yy}:{rr}" for yy, rr in zip(y, r)) + "\n")
            f.write(f"- Method: {h.method}" + (f" (R^2 {h.trend_r2}, {h.trend_years_per_point} yrs per rating point)" if h.method == 'own_trend' else '') + "\n")
            f.write(f"- Next drop likely {h.predicted_drop_year} (80% band {h.drop_p10}-{h.drop_p90}); window to rating 4 closes ~{h.window_close_date} (band {h.window_close_p10}-{h.window_close_p90}); reminder {h.reminder_date}.\n")
            f.write(f"- Cost now (targeted repair, assumption): {money(h.cost_now_low)}-{money(h.cost_now_high)}; after (rehab, assumption): {money(h.cost_after_low)}-{money(h.cost_after_high)}. NBI item 94 own estimate: {money(h.nbi_item94_bridge_imp_cost_usd)} (work code {h.nbi_work_proposed_75A}).\n")
            f.write(f"- Card: {h.card_label}\n- Feed: {h.monday_feed}\n\n")
        if len(a):
            x = a.iloc[0]; y, r = ser[x.structure_number]
            g = rh[rh.id == x.structure_number]
            f.write(f"## 'Too late' example: A-13-024 ({x.town})\n\n")
            f.write(f"- 2025 NBI record says deck {x.deck}, superstructure {x.superstructure}, substructure {x.substructure} (governing {x.current_rating_governing} since {x.at_rating_since}).\n")
            f.write("- Superstructure history: " + ", ".join(f"{int(a_)}:{b_}" for a_, b_ in zip(g.year, g.SUPERSTRUCTURE_COND_059)) + "\n")
            f.write(f"- NBI item 94 bridge improvement cost: {money(x.nbi_item94_bridge_imp_cost_usd)} (work proposed 75A={x.nbi_work_proposed_75A}, 35 = rehabilitation for deterioration).\n")
            f.write(f"- Model output on NBI data: {x.card_label}\n")
            f.write("- **Data check:** the NBI CSVs do NOT show superstructure 4. The 'superstructure 4 / beam ends up to 100% section loss' description must come from the 2025 public inspection report "
                    "(docs/PUBLIC_inspection_reports/ashfield_A-13-024_williamsburg_rd_2025.pdf), which was not parsed here. If that report rates the superstructure 4, the NBI 2025 submission lags it; "
                    "present A-13-024 as 'too late' using the report, and as the case where the rating-history model alone would have said 'still in window' - an honest limitation.\n")
            f.write(f"- If treated as rating 4 (per report): action = rehabilitate, assumed ~{rng(price('Rehabilitate', x.deck_area_m2, cm))} from network $/m2, vs the bridge's own NBI item 94 figure {money(x.nbi_item94_bridge_imp_cost_usd)}.\n")

if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else 'data/bridges'
    out = sys.argv[2] if len(sys.argv) > 2 else '.'
    pr, s = main(path, out)
    print(open(os.path.join(out, '_accuracy_line.txt')).read())
