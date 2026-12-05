/* Bridge Triage Desk page. Data: GET /api/bridges (engine/output/bridges.json, or the sample). */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const GROUPS = ['act', 'contract', 'verify', 'plan', 'none', 'noreport'];
const PATHS = {
  unknown: 'Unknown until priced',
  under_10k_sound_business_practices: 'Under $10k: direct purchase',
  '10k_50k_three_written_quotes': '$10k–$50k: get 3 written quotes',
  over_50k_advertised_sealed_bid: 'Over $50k: public sealed bid',
};
let bridges = [], byKey = {}, decisions = {}, source = '', sel = null, active = new Set(GROUPS), q = '', cfg = {}, contractors = [];

let safetyOnly = false;

const GROUP_EXPLAIN = {
  act: 'Prioritize: send the contract or crew work now; not a closure order.',
  contract: 'Needs a contractor: get quotes or bid this work. Not a closure order.',
  verify: 'Records disagree: confirm the newest ratings and update the NBI record before acting on a number.',
  plan: 'Plan the work with the district crew or a future contract; not urgent today.',
  none: 'No action needed now; stay on the inspection cycle.',
  noreport: 'No report on file; the NBI record is all we have. Schedule an inspection.',
};

function lowestRating(b) {
  const vals = [];
  for (const src of [b.report_ratings, b.nbi_ratings]) {
    if (!src) continue;
    for (const k of ['deck', 'super', 'sub']) if (typeof src[k] === 'number') vals.push(src[k]);
  }
  return vals.length ? Math.min(...vals) : null;
}
function nbiStatus(b) {
  if (b.nbi_status === 'K' || b.nbi_status === 'E') return b.nbi_status;
  const r = (b.reasons || []).join(' ');
  if (/Item 41=K|status K|Closed \(Item 41=K\)|bridge is closed/i.test(r)) return 'K';
  if (/Item 41=E|status E|Temporary structure \(Item 41=E|temporary structure/i.test(r)) return 'E';
  return b.nbi_status || null;
}
function isSafetyAlert(b) {
  // Immediate + Minor (e.g. graffiti on B-16-586) is a coding check, not a safety emergency.
  const imm = (b.findings || []).filter(f => f.urg === 'Immediate');
  const minorOnly = imm.length && imm.every(f => (f.sev || '') === 'Minor');
  if (minorOnly) return false;
  const low = lowestRating(b);
  if (low != null && low <= 2) return true;
  if (imm.length) return true;
  return (b.findings || []).some(f => /critical|immediate safety/i.test((f.sev || '') + ' ' + (f.desc || '')));
}
function isSafetyHazard(b) {
  // Public-safety view: rating ≤2, closed, temporary structure, or a critical Immediate finding.
  if (isSafetyAlert(b)) return true;
  const st = nbiStatus(b);
  return st === 'K' || st === 'E';
}
function safetyText(b) {
  const low = lowestRating(b);
  const ratingBit = low != null && low <= 2 ? `rating ${low} (critical)` : 'critical finding';
  return `Safety alert: ${ratingBit}. Consider load posting or closure now; this is a safety call for the district bridge engineer, not a contract question.`;
}

const RULE_NAME = {
  act: 'Rule 1: Act now',
  contract: 'Rule 2: Needs a contractor',
  verify: 'Rule 3: Records disagree',
  plan: 'Rule 4: Plan',
  none: 'Rule 5: No action',
  noreport: 'Rule 6: No report on file',
};
const ELEM_LABEL = { deck: 'Deck', super: 'Superstructure', sub: 'Substructure', culvert: 'Culvert', channel: 'Channel' };
const ELEM_KEYS = ['deck', 'super', 'sub', 'culvert', 'channel'];

function sentences(bits) {
  return bits.map(s => {
    s = String(s || '').trim();
    if (!s) return '';
    if (!/[.!?]$/.test(s)) s += '.';
    return s.charAt(0).toUpperCase() + s.slice(1);
  }).filter(Boolean).join(' ');
}
function whyThisGroup(b) {
  const label = (window.GROUP_META && GROUP_META[b.group] && GROUP_META[b.group].label) || b.group || '';
  const rule = RULE_NAME[b.group] || ('Rule: ' + (b.group || ''));
  const num = (/^Rule\s+(\d+)/i.exec(rule) || [])[1];
  const kicker = (num ? ('Rule ' + num + ' · ' + label) : (rule || label)).toUpperCase();
  const rated = [];
  for (const [srcName, src] of [['newest report', b.report_ratings], ['NBI', b.nbi_ratings]]) {
    if (!src) continue;
    for (const k of ELEM_KEYS) {
      if (typeof src[k] === 'number') rated.push({ part: k, label: ELEM_LABEL[k] || k, value: src[k], src: srcName, date: src.date });
    }
  }
  const low = rated.length ? rated.reduce((a, c) => (c.value < a.value ? c : a)) : null;
  const imm = (b.findings || []).filter(f => f.urg === 'Immediate');
  const urgentContract = (b.findings || []).filter(f => f.contract && (f.urg === 'Immediate' || f.urg === 'ASAP'));
  const diffs = [];
  if (b.report_ratings && b.nbi_ratings) {
    for (const k of ELEM_KEYS) {
      const a = b.report_ratings[k], c = b.nbi_ratings[k];
      if (typeof a === 'number' && typeof c === 'number' && a !== c) {
        diffs.push({ label: ELEM_LABEL[k] || k, report: a, nbi: c, date: b.report_ratings.date });
      }
    }
  }
  const when = r => r && r.date ? ` (${String(r.date).replace(/-/g, '\u2011')})` : '';
  const bits = [];
  if (b.group === 'act') {
    // Rating ≤3 (including culvert/channel — W-09-009 is culvert 3, not deck/super/sub).
    if (low && low.value <= 3) {
      if (low.src === 'NBI') bits.push(`The NBI record rates the ${low.label.toLowerCase()} ${low.value}${when(low)}, which is 3 or below`);
      else bits.push(`The latest report rates the ${low.label.toLowerCase()} ${low.value}${when(low)}, which is 3 or below`);
    }
    // Fair-to-Poor / newer report worse than NBI (A-13-024 is super 4 vs NBI 6 — not ≤3, so the
    // generic fallback used to fire even though the triggering values are on the record).
    const worse = diffs.filter(d => d.report < d.nbi);
    const notable = worse.filter(d => d.report <= 4 || (d.nbi - d.report) >= 2);
    const drops = notable.length ? notable : worse.slice(0, 1);
    if (drops.length && !(low && low.value <= 3)) {
      bits.push(drops.map((d, i) => {
        const dt = d.date ? ` (${String(d.date).replace(/-/g, '\u2011')})` : '';
        if (i === 0) return `The latest report rates the ${d.label.toLowerCase()} ${d.report}${dt}, but the NBI record still says ${d.nbi}`;
        return `the ${d.label.toLowerCase()} is ${d.report} in the report and ${d.nbi} in the NBI`;
      }).join('; '));
    }
    if (imm.length) bits.push(`Immediate finding: ${imm[0].part}: ${imm[0].desc}`);
    else {
      const asap = (b.findings || []).find(f => f.urg === 'ASAP');
      if (asap) bits.push(`ASAP finding: ${asap.part}: ${asap.desc}`);
    }
    if (!bits.length) {
      const prose = (b.reasons || []).find(r => /\d/.test(r) || /post|poor|fair|rating|report dated/i.test(r));
      bits.push(prose || 'This bridge has an urgent condition that needs action now');
    } else {
      const extra = (b.reasons || []).find(r => /posting required|posted weight limit|not show it as posted/i.test(r) && !bits.some(s => /posting required|weight limit|not show it as posted/i.test(s)));
      if (extra) bits.push(extra);
    }
  } else if (b.group === 'contract') {
    if (urgentContract.length) bits.push(`Urgent contractor work: ${urgentContract[0].part}: ${urgentContract[0].desc}`);
    else if (low && low.value <= 3) {
      const src = low.src === 'NBI' ? 'The NBI record rates' : 'The latest report rates';
      bits.push(`${src} the ${low.label.toLowerCase()} ${low.value}${when(low)}, which is 3 or below, and this work needs a contractor`);
    } else bits.push((b.reasons || []).find(r => /contractor/i.test(r)) || 'This work needs a contractor; in-house crews cannot do it');
  } else if (b.group === 'verify') {
    if (diffs.length) {
      bits.push(diffs.map((d, i) => {
        const dt = d.date ? ` (${String(d.date).replace(/-/g, '\u2011')})` : '';
        if (i === 0) return `Latest report rates the ${d.label.toLowerCase()} ${d.report}${dt}, but the NBI record still says ${d.nbi}`;
        return `the ${d.label.toLowerCase()} is ${d.report} in the report and ${d.nbi} in the NBI`;
      }).join('; '));
    } else bits.push('The newest report differs from the NBI record');
  } else if (b.group === 'plan') {
    const f = (b.findings || []).find(x => x.urg === 'Prioritize' || x.urg === 'Schedule') || (b.findings || [])[0];
    bits.push(f ? `${f.urg || 'Planned'} work: ${f.part}` : 'Work to schedule with the district crew');
  } else if (b.group === 'none') {
    bits.push(low ? `No urgent findings; the lowest rating is ${low.value}${when(low)}` : 'No urgent findings; stay on the inspection cycle');
  } else {
    bits.push('No report on file; the NBI record is all we have' + (low ? `. The lowest NBI rating is ${low.value} on the ${low.label.toLowerCase()}` : ''));
  }
  let next = GROUP_EXPLAIN[b.group] || '';
  if (label && next.toLowerCase().startsWith(label.toLowerCase() + ':')) {
    next = next.slice(label.length + 1).trim();
    next = next.charAt(0).toUpperCase() + next.slice(1);
  }
  const line = sentences(bits);
  // Don't repeat a sentence already in the reason (e.g. "No report on file…").
  const first = (next.match(/^.+?[.]/) || [''])[0].trim();
  if (first && line.toLowerCase().includes(first.replace(/[.]$/, '').toLowerCase())) {
    next = next.slice(next.indexOf(first) + first.length).trim();
    if (next) next = next.charAt(0).toUpperCase() + next.slice(1);
  }
  return { kicker, line, next, rule, tip: [line, rule].filter(Boolean).join(' ') };
}

function statusBadges(b) {
  const bits = [];
  if (nbiStatus(b) === 'K') bits.push('<span class="badge closed" title="NBI Item 41 = K">Closed</span>');
  if (nbiStatus(b) === 'E') bits.push('<span class="badge temp" title="NBI Item 41 = E">Temporary structure</span>');
  const low = lowestRating(b);
  if (low != null && low <= 2) bits.push(`<span class="badge rate" title="Lowest report or NBI rating">Rating ${low}</span>`);
  return bits.join('');
}
function topFinding(b) {
  const rank = { Immediate: 0, ASAP: 1, Prioritize: 2, Schedule: 3 };
  const fs = [...(b.findings || [])].sort((a, c) => (rank[a.urg] ?? 9) - (rank[c.urg] ?? 9));
  if (!fs.length) return '';
  const f = fs[0];
  const part = (f.part || '').replace(/^[^/]+\/\s*/, '');
  return [f.urg, part, f.desc].filter(Boolean).join(' · ');
}
function listSubtitle(b) {
  const bits = [];
  const low = lowestRating(b);
  if (low != null) bits.push(`Rating ${low}`);
  if (nbiStatus(b) === 'K') bits.push('Closed');
  if (nbiStatus(b) === 'E') bits.push('Temporary structure');
  const find = topFinding(b);
  if (find) bits.push(find);
  return bits.join(' · ') || (b.reasons || [])[0] || '';
}
function enrichBridge(b) {
  b._low = lowestRating(b);
  b._status = nbiStatus(b);
  b._safety = isSafetyAlert(b);
  return b;
}
window.isSafetyAlert = isSafetyAlert;

const j = async (u, o) => { const r = await fetch(u, o); const t = await r.json().catch(() => ({})); if (!r.ok) throw new Error(t.detail || t.error || r.status); return t; };
const money = v => v == null ? null : '$' + Number(v).toLocaleString('en-US', { maximumFractionDigits: 0 });
const rat = v => v == null ? '–' : v;
const ENGINEER_KEY = 'triage.engineer';
const ENGINEER_DEFAULT = 'Demo engineer';
function readStore(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}
function writeStore(key, val) {
  try {
    if (val == null) localStorage.removeItem(key);
    else localStorage.setItem(key, val);
  } catch { /* private mode or blocked storage */ }
}
function engineer() {
  const n = (readStore(ENGINEER_KEY) || '').trim();
  return (n && !/^test$/i.test(n)) ? n : ENGINEER_DEFAULT;
}
function paintEngineer() {
  const el = $('who');
  if (el) el.textContent = 'Engineer: ' + engineer();
}
function askEngineer(force) {
  // Never prompt on boot. The name is "Demo engineer" until someone clicks to change it.
  // Never leave the button or the log unset.
  if (force) {
    const typed = prompt('Engineer name (goes in the decision log "who" column):', engineer());
    if (typed !== null && typed.trim()) writeStore(ENGINEER_KEY, typed.trim());
  } else if (!(readStore(ENGINEER_KEY) || '').trim() || /^test$/i.test((readStore(ENGINEER_KEY) || '').trim())) {
    writeStore(ENGINEER_KEY, ENGINEER_DEFAULT);
  }
  paintEngineer();
  return engineer();
}

const HOWTO_KEY = 'triage.howto.dismissed';
function howtoDismissed() {
  try { return localStorage.getItem(HOWTO_KEY) === '1'; } catch { return false; }
}
function setHowtoDismissed(on) {
  writeStore(HOWTO_KEY, on ? '1' : null);
}
function syncHowto() {
  const hidden = howtoDismissed();
  const strip = $('howto');
  const link = $('howto-link');
  if (strip) strip.hidden = hidden;
  if (link) link.hidden = !hidden;
}
function bindHowto() {
  const x = $('howto-dismiss');
  if (x) x.onclick = () => { setHowtoDismissed(true); syncHowto(); };
  const link = $('howto-link');
  if (link) link.onclick = ev => {
    ev.preventDefault();
    setHowtoDismissed(false);
    syncHowto();
    if (typeof isMobile === 'function' && isMobile() && typeof closeHeaderMenu === 'function') closeHeaderMenu();
    const strip = $('howto');
    if (strip && strip.scrollIntoView) strip.scrollIntoView({ block: 'nearest' });
  };
  syncHowto();
}

function loadingText(count) {
  return (typeof count === 'number' && count > 0) ? `Loading ${count} bridges…` : 'Loading bridges…';
}
function setBridgesLoading(on, count) {
  const text = loadingText(count);
  if (on) {
    if ($('list') && !bridges.length) $('list').innerHTML = `<div class="empty">${text}</div>`;
    const shown = $('shown'); if (shown && !bridges.length) shown.textContent = '';
    const ml = $('map-loading');
    if (ml) { ml.hidden = false; ml.textContent = text; }
  } else {
    const ml = $('map-loading');
    if (ml) ml.hidden = true;
  }
}

function filtered() {
  const s = q.toLowerCase();
  return bridges.filter(b => (safetyOnly ? isSafetyHazard(b) : active.has(b.group))
    && (!s || `${b.bdept} ${b.town} ${b.bin} ${b.structure_number}`.toLowerCase().includes(s)));
}
function renderFilters() {
  const cnt = {}; bridges.forEach(b => cnt[b.group] = (cnt[b.group] || 0) + 1);
  const nHaz = bridges.filter(isSafetyHazard).length;
  $('filters').innerHTML = GROUPS.map(g => `<span class="chip ${active.has(g) ? '' : 'off'}" data-g="${g}"><i class="dot" style="background:${GROUP_META[g].color}"></i>${GROUP_META[g].label} <b>${cnt[g] || 0}</b></span>`).join('')
    + `<span class="chip safety ${safetyOnly ? '' : 'off'}" data-g="safety" title="Rating ≤2, closed, temporary structure, or a critical Immediate finding"><i class="dot" style="background:#d92d20"></i>Safety hazards <b>${nHaz}</b></span>`;
  const hc = $('hazCount');
  if (hc) {
    hc.hidden = false;
    hc.textContent = nHaz + ' safety hazard' + (nHaz === 1 ? '' : 's');
    hc.classList.toggle('on', safetyOnly);
    hc.title = 'Show bridges that are a public safety hazard (rating ≤2, closed, temporary structure, or a critical Immediate finding)';
  }
  $('legend').innerHTML = GROUPS.map(g => `<div><i class="dot" style="background:${GROUP_META[g].color}"></i>${GROUP_META[g].label}</div>`).join('');
  $('filters').querySelectorAll('.chip').forEach(c => c.onclick = () => {
    const g = c.dataset.g;
    if (g === 'safety') safetyOnly = !safetyOnly;
    else active.has(g) ? active.delete(g) : active.add(g);
    renderAll(); BridgeMap.fitVisible();
  });
}
function decBadge(sn) {
  const d = decisions[sn]; if (!d) return '';
  return `<span class="badge ${d.decision === 'Approve' ? 'good' : d.decision === 'Reject' ? 'bad' : 'warn'}">${d.decision}</span>`;
}
function renderList() {
  const items = filtered();
  $('shown').textContent = `${items.length} shown`;
  $('list').innerHTML = items.map(b => `<div class="row ${b.structure_number === sel ? 'sel' : ''} ${isSafetyAlert(b) ? 'safety' : ''}" data-k="${b.structure_number}">
    <i class="dot" style="background:${GROUP_META[b.group].color}"></i>
    <div class="t"><b>${esc(b.bdept)}</b> · ${esc(b.town)}<div class="sub" title="${esc((b.reasons || []).join(' · '))}">${esc(listSubtitle(b))}</div></div>
    <div class="row-badges">${statusBadges(b)}${b.records_disagree ? '<span class="badge rec" title="records disagree">≠</span>' : ''}${decBadge(b.structure_number)}</div></div>`).join('') || '<div class="empty">No bridges match.</div>';
  $('list').querySelectorAll('.row').forEach(r => r.onclick = () => select(r.dataset.k));
  BridgeMap.setVisible(new Set(items.map(b => b.structure_number)));
}
function renderAll() { renderFilters(); renderList(); $('count').textContent = `${bridges.length} bridges`; updateCtx(); refreshToday(); }

const MOBILE_MQ = window.matchMedia('(max-width: 800px)');
let mobileTab = 'left', mobilePrev = 'left';
function isMobile() { return MOBILE_MQ.matches; }
function setMobileTab(tab) {
  mobileTab = tab || 'left';
  document.body.classList.remove('mobile-tab-left', 'mobile-tab-mid', 'mobile-tab-right');
  document.body.classList.add('mobile-tab-' + mobileTab);
  document.querySelectorAll('#mobile-tabs button').forEach(b => {
    if (b.dataset.tab === mobileTab) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  });
  const back = $('mBack');
  if (back) back.hidden = !(isMobile() && mobileTab === 'right' && sel);
  syncLegendMode();
  if (isMobile() && mobileTab === 'mid' && sel && byKey[sel]) showMapSheet(byKey[sel]);
  else hideMapSheet();
  closeHeaderMenu();
  const menuBtn = $('mMenu'); if (menuBtn) menuBtn.setAttribute('aria-expanded', 'false');
  if (mobileTab === 'mid' && window.BridgeMap) {
    requestAnimationFrame(() => BridgeMap.invalidate());
    setTimeout(() => BridgeMap.invalidate(), 80);
  }
}
function setHeaderMenu(open) {
  const hdr = document.querySelector('header');
  const menuBtn = $('mMenu');
  const back = $('menu-backdrop');
  if (hdr) hdr.classList.toggle('menu-open', !!open);
  if (menuBtn) menuBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  if (back) back.hidden = !open;
}
function closeHeaderMenu() {
  const hdr = document.querySelector('header');
  if (!hdr || !hdr.classList.contains('menu-open')) return false;
  setHeaderMenu(false);
  return true;
}
function bindMobile() {
  const tabs = $('mobile-tabs');
  if (tabs && !tabs.dataset.bound) {
    tabs.dataset.bound = '1';
    tabs.querySelectorAll('button').forEach(b => b.onclick = () => {
      if (b.dataset.tab !== 'right') mobilePrev = b.dataset.tab;
      setMobileTab(b.dataset.tab);
    });
  }
  const back = $('mBack');
  if (back && !back.dataset.bound) {
    back.dataset.bound = '1';
    back.onclick = () => setMobileTab(mobilePrev || 'left');
  }
  const menuBtn = $('mMenu');
  if (menuBtn && !menuBtn.dataset.bound) {
    menuBtn.dataset.bound = '1';
    menuBtn.onclick = ev => {
      ev.stopPropagation();
      const hdr = menuBtn.closest('header');
      setHeaderMenu(!hdr.classList.contains('menu-open'));
    };
    document.addEventListener('click', ev => {
      const hdr = document.querySelector('header');
      const menu = $('header-menu');
      const back = $('menu-backdrop');
      if (!hdr || !hdr.classList.contains('menu-open')) return;
      if (menu && menu.contains(ev.target)) return;
      if (menuBtn.contains(ev.target)) return;
      closeHeaderMenu();
    });
    const back = $('menu-backdrop');
    if (back && !back.dataset.bound) {
      back.dataset.bound = '1';
      back.onclick = ev => { ev.preventDefault(); closeHeaderMenu(); };
    }
  }
  if (isMobile()) setMobileTab(mobileTab);
  else syncLegendMode();
}
function syncLegendMode() {
  const el = $('legend-wrap');
  if (!el) return;
  el.open = !isMobile();
}
function showMapSheet(b) {
  const box = $('map-sheet'); if (!box || !b) return;
  const gm = GROUP_META[b.group] || {};
  const safety = isSafetyAlert(b) ? '<span class="badge rate">Safety alert</span>' : '';
  box.hidden = false;
  box.innerHTML = `<div class="map-sheet-card">
    <div class="ms-id">${esc(b.bdept)} · ${esc(b.town)}</div>
    <div class="ms-badges">${statusBadges(b)}${safety}<span class="badge" style="background:${gm.color};color:#fff">${esc(gm.label || b.group)}</span></div>
    <div class="ms-status" title="${esc((b.reasons || []).join(' · '))}">${esc(listSubtitle(b))}</div>
    <div class="ms-actions">
      <button type="button" class="ms-review" id="msReview">Review this bridge →</button>
      <button type="button" id="msBackList">Back to list</button>
    </div>
  </div>`;
  const review = $('msReview'); if (review) review.onclick = () => { mobilePrev = 'mid'; hideMapSheet(); setMobileTab('right'); };
  const back = $('msBackList'); if (back) back.onclick = () => { hideMapSheet(); setMobileTab('left'); };
  box.hidden = false;
  requestAnimationFrame(() => {
    const card = box.querySelector('.map-sheet-card');
    const h = card ? Math.ceil(card.getBoundingClientRect().height) : 170;
    $('mapwrap') && $('mapwrap').style.setProperty('--sheet-h', h + 'px');
    $('mapwrap') && $('mapwrap').classList.add('sheet-open');
    if (window.BridgeMap) BridgeMap.invalidate();
  });
}
function hideMapSheet() {
  const box = $('map-sheet');
  if (box) { box.hidden = true; box.innerHTML = ''; }
  const wrap = $('mapwrap');
  if (wrap) { wrap.classList.remove('sheet-open'); wrap.style.removeProperty('--sheet-h'); }
}
function select(sn, fromMap) {
  const b = byKey[sn];
  if (b && !active.has(b.group)) { active.add(b.group); renderFilters(); }
  sel = sn || null;
  renderList(); renderDetail(); updateCtx();
  if (isMobile() && sel) {
    if (mobileTab === 'right' && !fromMap) {
      // already on Review (e.g. switching bridges from a deep link while reading)
      setMobileTab('right');
    } else {
      mobilePrev = fromMap ? (mobileTab === 'mid' ? 'left' : mobileTab) : 'left';
      setMobileTab('mid');
    }
  } else {
    hideMapSheet();
  }
  BridgeMap.select(sel);           // after renderList so the redraw doesn't close the popup; after the tab switch on mobile
  if (sel) { if (location.hash !== '#bridge=' + sel) history.replaceState(null, '', '#bridge=' + encodeURIComponent(sel)); }
  else history.replaceState(null, '', location.pathname + location.search);
  const r = document.querySelector('.row.sel'); if (r) r.scrollIntoView({ block: 'nearest' });
}
function bridgeFromHash() {
  const m = location.hash.match(/bridge=([^&]+)/); if (!m) return null;
  const k = decodeURIComponent(m[1]);
  return byKey[k] ? k : (bridges.find(x => x.bdept === k && (x.contract_needed || (x.findings || []).length)) || bridges.find(x => x.bdept === k) || {}).structure_number || null;
}
window.addEventListener('hashchange', () => { const k = bridgeFromHash(); if (k && k !== sel) select(k); });
document.addEventListener('keydown', e => { if (e.key !== 'Escape') return; if (closeHeaderMenu()) { e.preventDefault(); return; } if (closeSheetModal()) { e.preventDefault(); return; } if (sel && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) select(null); });

/* Which CONTEXT.md section 4 rule fired for a reason text. Group rule numbers: act 1, contract 2, verify 3, plan 4, none 5, noreport 6. */
const RULE_NO = { act: 1, contract: 2, verify: 3, plan: 4, none: 5, noreport: 6 };
const ruleTag = (g) => `Rule ${RULE_NO[g]}: ${g}`;
function ruleFor(reason, group) {
  const r = reason.toLowerCase();
  if (/^lowest rating|^immediate finding/.test(r)) return { tag: ruleTag('act'), sec: 'CONTEXT section 4' };
  if (/status [ek]:|urgency\/severity/.test(r)) return { tag: ruleTag('act') + ' (note)', sec: 'CONTEXT section 8, B1 task 4' };
  if (/needs contractor/.test(r)) return { tag: ruleTag('contract'), sec: 'CONTEXT section 4' };
  if (/differs from nbi|report .*nbi/.test(r)) return { tag: ruleTag('verify'), sec: 'CONTEXT section 4' };
  if (/no report on file/.test(r)) return { tag: ruleTag('noreport'), sec: 'CONTEXT section 4' };
  if (/price|cost|pay item|crew data/.test(r)) return { tag: 'Cost / schedule', sec: 'CONTEXT section 5' };
  return { tag: ruleTag(group), sec: 'CONTEXT section 4' };
}
const hasContractor = b => !!(b.contract_needed || (b.findings || []).some(f => f.contract));
const etTime = iso => { try { return new Date(iso).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' }) + ' ET'; } catch { return iso; } };
function statusLine(row, b) {
  if (!row || row.decision === 'Withdrawn') return '';
  const t = etTime(row.when);
  if (row.decision === 'Approve') return `Approved by ${row.who} at ${t}, ` + (row.email_draft && hasContractor(b) ? 'email ready to send' : 'plan approved');
  if (row.decision === 'Edit') return `Changes saved by ${row.who} at ${t}` + (row.note ? `: ${row.note}` : '');
  return `Dismissed by ${row.who} at ${t}` + (row.note ? `: ${row.note}` : '');
}
const pathShort = p => {
  if (!p) return PATHS.unknown;
  if (PATHS[p]) return PATHS[p];
  const s = String(p);
  if (Object.values(PATHS).includes(s)) return s;
  if (/50,?000|over\s*\$?50/i.test(s) && /sealed|advertis|bid/i.test(s)) return PATHS.over_50k_advertised_sealed_bid;
  if (/10k|10,?000/i.test(s) && /50/i.test(s) && /quote/i.test(s)) return PATHS['10k_50k_three_written_quotes'];
  if (/under\s*\$?10|10,?000/i.test(s) && /direct|sound business/i.test(s)) return PATHS.under_10k_sound_business_practices;
  if (/unknown|not computed|not yet/i.test(s)) return PATHS.unknown;
  return s;
};
function costReason(b) { return (b.reasons || []).filter(r => /price|cost|pay item/i.test(r)); }
const det = (title, count, inner) => `<details class="sec"><summary>${title} <span class="cnt">${count}</span></summary><div class="secbody">${inner}</div></details>`;
const isInspectorSource = src => /(^inspector$|_inspector$|INSPECTOR_BOT|parsed\/inspector|grok-inspector)/i.test(String(src || '').trim());
const inspectorTag = src => isInspectorSource(src) ? ' <span class="by-inspector" title="This evidence was read from the uploaded report by the Inspector bot">Read by Inspector (Grok Bot)</span>' : '';
function sourceLink(source, page) {
  return sourceLinkBase(source, page) + inspectorTag(source);
}
function sourceLinkBase(source, page) {
  const m = String(source || '').match(/([A-Za-z0-9][A-Za-z0-9._-]*\.pdf)/i);
  const pageBit = page != null && page !== '' ? ' · p.' + page : (m ? '' : '');
  if (!m) return esc(source || '') + (page != null && page !== '' ? ' · p.' + esc(page) : '');
  const href = '/files/source/' + encodeURIComponent(m[1]) + (page != null && page !== '' ? '#page=' + encodeURIComponent(page) : '');
  return `<a href="${href}" target="_blank" rel="noopener">${esc(source)}</a>` + (page != null && page !== '' ? ` · p.${esc(page)}` : '');
}
function ratingsTable(b) {
  const n = b.nbi_ratings || {}, r = b.report_ratings;
  const rc = k => { const d = r && r[k] != null && n[k] != null && r[k] !== n[k]; return `<td class="${d ? 'diff' : ''}">${r ? rat(r[k]) : '–'}${d ? ' ⚠' : ''}</td>`; };
  return `<table class="rt"><tr><th></th><th>Deck</th><th>Super</th><th>Sub</th><th>Date</th></tr>
    <tr><td>NBI</td><td>${rat(n.deck)}</td><td>${rat(n.super)}</td><td>${rat(n.sub)}</td><td>${esc(n.date || '–')}</td></tr>
    <tr><td>Newest report</td>${rc('deck')}${rc('super')}${rc('sub')}<td>${r ? esc(r.date) : '–'}</td></tr></table>
    <div class="cite">${r ? sourceLink(r.source || '') : 'No report on file: NBI record only'}</div>`;
}

const WINTER_ELEMS = new Set(['Deck', 'Joints', 'Wearing']);
function infoTip(text, tight) {
  if (!text) return '';
  return `<button type="button" class="info-tip${tight ? ' tight' : ''}" aria-label="Why this value"><span class="info-q">?</span><span class="info-pop">${esc(text)}</span></button>`;
}
function labelWithTip(text, tip) {
  const parts = String(text).split(' ');
  const last = parts.pop();
  const head = parts.length ? parts.join(' ') + ' ' : '';
  return `${esc(head)}<span class="tip-tail">${esc(last)}${infoTip(tip)}</span>`;
}
function bindInfoTips(root) {
  (root || document).querySelectorAll('.info-tip').forEach(btn => {
    btn.onclick = ev => {
      ev.preventDefault(); ev.stopPropagation();
      const willOpen = !btn.classList.contains('open');
      document.querySelectorAll('.info-tip.open').forEach(o => o.classList.remove('open'));
      if (willOpen) btn.classList.add('open');
    };
  });
}
// Tooltips use position:fixed and are placed next to their (?) inside the viewport,
// so a panel edge or overflow never clips them.
function placeInfoPop(btn) {
  const pop = btn && btn.querySelector('.info-pop');
  if (!pop) return;
  const r = btn.getBoundingClientRect();
  const vw = window.innerWidth, vh = window.innerHeight, m = 8;
  pop.style.visibility = 'hidden'; pop.style.display = 'block';
  const pw = pop.offsetWidth, ph = pop.offsetHeight;
  pop.style.display = ''; pop.style.visibility = '';
  let left = r.left + r.width / 2 - pw / 2;
  left = Math.max(m, Math.min(left, vw - pw - m));
  let top = r.top - ph - 6;
  if (top < m) top = Math.min(r.bottom + 6, vh - ph - m);
  pop.style.left = Math.round(left) + 'px';
  pop.style.top = Math.round(Math.max(m, top)) + 'px';
}
['mouseover', 'focusin', 'click'].forEach(t => document.addEventListener(t, ev => {
  const btn = ev.target.closest && ev.target.closest('.info-tip');
  if (btn) placeInfoPop(btn);
}, true));
window.addEventListener('scroll', () => document.querySelectorAll('.info-tip.open').forEach(o => o.classList.remove('open')), true);

function costTip(b) {
  const rs = (b.reasons || []).filter(r => /price|cost|pay item|placeholder rate/i.test(r));
  if (b.est_cost == null) {
    return rs.join(' ') || 'No bid pay item matched this work, so there is no price yet. The engine never invents a number.';
  }
  const items = (b.findings || []).filter(f => f.qty != null).map(f => `${f.part}${f.qty != null ? ' (' + f.qty + (f.unit ? ' ' + f.unit : '') + ')' : ''}`);
  const bits = [];
  if (rs.length) bits.push(rs.join(' '));
  if (items.length) bits.push('Quantities on the findings: ' + items.slice(0, 6).join('; ') + (items.length > 6 ? '…' : ''));
  bits.push('This is an estimate from matched bid pay items, not a bid price.');
  return bits.join(' ');
}
function startTip(b) {
  const bits = [];
  const crew = b.crew || '';
  const inHouse = crew && !/CONTRACTOR/i.test(crew);
  const winter = (b.findings || []).some(f => {
    const part = f.part || '';
    return inHouse && (part.includes('Deck') && (part.includes('Wearing') || part.includes('Joints') || /\/\s*Deck$/.test(part) || part.includes('/ Deck')));
  });
  if (b.district == 4 || /no crew data for district 4/i.test((b.reasons || []).join(' '))) {
    bits.push('No crew data for District 4, so a start date cannot be scheduled from the calendar.');
  }
  if (winter || (inHouse && b.earliest_start && b.earliest_start >= '2027-04-01')) {
    bits.push('In-house deck concrete, joint, or wearing-surface work cannot start in winter (1 Dec 2026–31 Mar 2027), so the first allowed start is 1 Apr 2027 if the crew is free.');
  }
  if (crew) {
    bits.push(inHouse
      ? `Assigned in-house crew ${crew}. The date is the first day that crew is free after it is booked through, not a safety clearance.`
      : `Assigned contractor crew ${crew}. The date is contractor availability after BOOKED_THROUGH, not a safety clearance.`);
  } else if (b.earliest_start) {
    bits.push('The date is when a crew or contractor is first available (BOOKED_THROUGH), not a safety clearance.');
  } else if (!bits.length) {
    bits.push('No start date is scheduled yet (no crew assigned, or no calendar data). This is not a safety clearance.');
  }
  if (b.earliest_start) bits.push('Shown date: ' + b.earliest_start + '.');
  return bits.join(' ');
}
function hireTip(b) {
  const path = b.buying_path || 'unknown';
  const law = 'M.G.L. c.30 §39M (public works). Sealed bids over $50k also follow c.149 §44J.';
  if (path === 'under_10k_sound_business_practices')
    return 'Under $10k: direct purchase under sound business practices. ' + law;
  if (path === '10k_50k_three_written_quotes')
    return 'Estimate is $10k–$50k, so the law requires a written scope and 3 written quotes. ' + law;
  if (path === 'over_50k_advertised_sealed_bid')
    return 'Estimate is over $50k, so this must be an advertised public sealed bid, awarded to the lowest responsible and eligible bidder. ' + law;
  return 'There is no price yet, so the hiring path is unknown until a pay item matches. Thresholds: under $10k direct purchase; $10k–$50k three written quotes; over $50k public sealed bid. ' + law;
}
function crewTip(b) {
  if (b.district == 4 || /no crew data for district 4/i.test((b.reasons || []).join(' ')))
    return 'District 4 has no crew calendar in the dataset, so no in-house crew can be assigned from this file.';
  if (!b.crew) return 'No crew is assigned yet. Contractor work uses a district contractor crew when one is on the calendar; in-house work uses a district bridge crew.';
  if (/CONTRACTOR/i.test(b.crew))
    return `Contractor crew ${b.crew} (the work needs a contractor). BOOKED_THROUGH on that crew sets the earliest start.`;
  return `In-house district crew ${b.crew}. BOOKED_THROUGH on that crew, plus the winter restriction for deck/joint/wearing work, sets the earliest start.`;
}


function refreshToday() {
  if (window.Today) Today.refresh(todayCtx());
  const back = $('mBack');
  if (back && isMobile()) back.hidden = !(mobileTab === 'right' && sel);
}
function todayCtx() {
  return {
    bridges, decisions, get sel() { return sel; }, hist: window._hist || [], isMobile: isMobile(),
    showReview() {
      if (isMobile()) setMobileTab('right');
      const d = $('detail'); if (d) d.scrollTop = 0;
    },
    open(sn, opts) {
      const toReview = !opts || opts.tab !== 'map';
      if (isMobile() && toReview) { mobilePrev = 'left'; mobileTab = 'right'; }
      select(sn);
      if (opts && opts.section === 'rfp') {
        let n = 0;
        const t = setInterval(() => {
          const el = document.getElementById('rfp') || document.querySelector('#detail h3.rfp-h');
          if (el) { const fd = el.closest('details'); if (fd) fd.open = true; el.scrollIntoView({ block: 'start' }); clearInterval(t); }
          else if (++n > 25) clearInterval(t);
        }, 80);
      }
    },
    filter(kind) {
      if (kind === 'safety') safetyOnly = true;
      else if (kind === 'act') { safetyOnly = false; active = new Set(['act']); }
      else if (kind === 'verify') { safetyOnly = false; active = new Set(['verify']); }
      else if (kind === 'replies') { safetyOnly = false; active = new Set(['act', 'contract']); }
      else return;
      q = '';
      const box = $('search'); if (box) box.value = '';
      renderAll();
      if (window.BridgeMap) BridgeMap.fitVisible();
      if (isMobile()) setMobileTab('left');
    },
  };
}

function featureLine(b) {
  const feat = String((b && b.feature) || '').trim();
  const fac = String((b && b.facility) || '').trim();
  if (fac && feat) return fac + ' over ' + feat;
  if (feat) return 'over ' + feat;
  if (fac) return fac;
  return '';
}
function isActOrSafety(b) {
  if (!b) return false;
  if (typeof Timeline !== 'undefined' && Timeline.isSafetyOrAct) return Timeline.isSafetyOrAct(b);
  return b.group === 'act';
}
function ratingTracks(b) {
  // Signature element: NBI database value vs newest report value on the 0-9 scale, per component.
  const nbi = b.nbi_ratings || {}, rep = b.report_ratings || {};
  const parts = [['deck', 'Deck'], ['super', 'Superstructure'], ['sub', 'Substructure']];
  if (!parts.some(([k]) => typeof nbi[k] === 'number' || typeof rep[k] === 'number')) return '';
  const pos = v => `left:${(v / 9) * 100}%`;
  const rows = parts.map(([k, label]) => {
    const n = typeof nbi[k] === 'number' ? nbi[k] : null, r = typeof rep[k] === 'number' ? rep[k] : null;
    const diff = n != null && r != null && n !== r;
    const low = Math.min(n ?? 9, r ?? 9);
    const cls = low <= 2 ? 'crit' : low <= 4 ? 'poor' : '';
    const val = r != null ? (diff ? `${r} <span class="muted">(NBI ${n ?? '–'})</span>` : `${r}`) : (n != null ? `${n} <span class="muted">(NBI only)</span>` : '–');
    return `<div class="rt-row ${diff ? 'diff' : ''} ${cls}"><span class="rt-label">${label}</span>
      <span class="rt-track" aria-hidden="true">${diff ? `<i class="rt-gap" style="left:${(Math.min(n, r) / 9) * 100}%;width:${(Math.abs(n - r) / 9) * 100}%"></i>` : ''}${n != null ? `<i class="rt-nbi" style="${pos(n)}" title="NBI database: ${n}"></i>` : ''}${r != null ? `<i class="rt-rep" style="${pos(r)}" title="Newest report: ${r}"></i>` : ''}</span>
      <span class="rt-val">${val}</span></div>`;
  }).join('');
  return `<div class="rt" aria-label="Condition ratings, 0 to 9"><div class="rt-key"><span><i class="rt-rep"></i>Newest report</span><span><i class="rt-nbi"></i>NBI database</span><span class="muted">0–9 scale</span></div>${rows}</div>`;
}
function renderDetail() {
  const b = byKey[sel];
  if (!b) {
    if (window.Today) refreshToday();
    else $('detail').innerHTML = '<div class="empty">Select a bridge from the list or the map.</div>';
    return;
  }
  const gm = GROUP_META[b.group], contr = hasContractor(b);
  const hist = (window._hist || []).filter(h => h.bridge === sel).reverse();
  const costTxt = b.est_cost != null ? `<b>${money(b.est_cost)}</b>` : '<b>No price yet</b>';
  const nDiff = ['deck', 'super', 'sub'].filter(k => b.report_ratings && b.report_ratings[k] != null && b.nbi_ratings[k] != null && b.report_ratings[k] !== b.nbi_ratings[k]).length;
  const last = decisions[sel];
  const link = location.origin + location.pathname + '#bridge=' + encodeURIComponent(b.structure_number);
  const INTERIM_LINE = 'Interim action: within days';
  const OLD_TODAY_LINE = 'Today: site visit / emergency temp repair scope; price pending pay-item match';
  const actLike = isActOrSafety(b);
  const todayLine = actLike ? `<div class="today">${INTERIM_LINE}</div>` : '';
  const safetyBanner = isSafetyAlert(b) ? `<div class="safety-banner">${esc(safetyText(b))}</div>` : '';

  const tlHtml = typeof Timeline !== 'undefined' ? Timeline.html(b) : '';
  const summary = `<div class="card">
    <div class="ctop"><div><span class="bt">${esc(b.bdept)}</span> <span class="muted">BIN ${esc(b.bin)}</span><div class="bs">${esc(b.town)}${featureLine(b) ? ' · ' + esc(featureLine(b)) : ''} · ${esc(b.structure_number)}</div></div>
      <button class="x" id="clearSel" title="Clear selection and zoom out (Esc)">×</button></div>
    ${(() => { const w = whyThisGroup(b); return `<div class="why-block"><div class="why-kicker"><a href="/files/CONTEXT.md" target="_blank" rel="noopener">${esc(w.kicker)}</a></div><div class="why-line">${esc(w.line)}</div>${w.next ? `<div class="why-next">${esc(w.next)}</div>` : ''}</div>`; })()}
    ${ratingTracks(b)}
    ${safetyBanner}
    <div class="flags">${statusBadges(b)}<span class="badge group" style="background:${gm.color};color:#fff">${esc(gm.label)}${infoTip(whyThisGroup(b).tip, true)}</span>${b.records_disagree && b.group !== 'verify' ? '<span class="badge rec" title="newest report differs from the NBI record">records disagree</span>' : ''}${contr ? '<span class="badge warn">contractor work</span>' : ''}</div>
    ${todayLine}
    ${(() => { const sug = (b.suggested_action || '').trim(); if (!sug) return ''; const w = whyThisGroup(b); const norm = s => s.toLowerCase().replace(/\breport\b/g, '').replace(/[^a-z0-9 ]/g, ' ').replace(/\s+/g, ' ').trim(); const n = norm(w.next || ''), s = norm(sug); const todayLines = [INTERIM_LINE, OLD_TODAY_LINE].map(norm); if (todayLines.some(today => today && (s === today || s.includes(today) || today.includes(s)))) return ''; if (n && (n.includes(s) || s.includes(n))) return ''; return `<div class="sug">${esc(sug)}</div>`; })()}
    <div class="kv sm"><span>${labelWithTip('Est. cost', costTip(b))}</span><span>${costTxt}</span><span>${labelWithTip('How we can hire', hireTip(b))}</span><span>${esc(pathShort(b.buying_path))}</span>
      ${actLike
        ? `<span>${labelWithTip('Permanent repair', 'The lasting repair, separate from the interim make-safe. The date is an estimate (crew or contractor availability, or a planning date).')}</span><span>${b.earliest_start ? ('est. ' + esc(b.earliest_start)) : 'est. weeks to months'}<div class="cite">Permanent work, not the interim action</div></span>`
        : `<span>${labelWithTip('Earliest start', startTip(b))}</span><span>${b.earliest_start ? ('est. ' + esc(b.earliest_start)) : 'Not scheduled'}<div class="cite">Contractor availability, not a safety clearance</div></span>`}</div>
    <div class="links"><a href="#bridge=${encodeURIComponent(b.structure_number)}" id="copyLink" title="Copy a link to this bridge">Copy link</a>
      <a id="xlsxLink" class="off" title="review.xlsx not built yet (B2)">Open in Excel sheet: Bridge ID ${esc(b.bdept)}</a></div></div>`;

  const fold = (title, body, extra) => `<details class="sec-fold"${extra || ''}><summary>${title}</summary>${body}</details>`;
  const draftBlock = contr ? fold('Bid notice / email draft', '<div id="email-draft">Loading draft…</div>') : '';
  const repliesBlock = contr ? fold('<span class="rfp-h">RFP replies</span>', '<div id="rfp"><div class="muted">Loading…</div></div>', ' id="rfp-fold"') : '';

  const prompt = `<h3>Decision</h3><div class="ask">Do you agree with this recommendation?</div>
    <div id="editbox" hidden></div>
    <textarea id="note" placeholder="Short note (required if you dismiss)"></textarea>
    <div class="btns">
      <button class="ok" id="bApprove" title="${contr ? 'Agree with the plan and keep the contractor email as the final draft' : 'Agree with this plan'}">${contr ? 'Approve and prepare email' : 'Approve plan'}</button>
      <button id="bEdit" title="Change the group, action, cost, how we can hire, start date or crew (or the email) before approving">Change something first</button>
      <button class="no" id="bReject" title="Dismiss this recommendation; a short reason is required">Not right, dismiss</button>
    </div>
    <div id="msg" class="${last ? 'good' : ''}">${esc(statusLine(last, b))}</div>`;
  const history = `<details class="sec-fold"><summary>History <span class="muted">${hist.length}</span></summary>${hist.map(h => `<div class="hist"><b>${esc(h.decision)}</b> by ${esc(h.who)} · ${esc(h.when)} · ${esc(h.source)}${h.edited ? `<div class="cite">edited: ${esc(h.edited)}</div>` : ''}${h.note ? `<div class="cite">note: ${esc(h.note)}</div>` : ''}</div>`).join('') || '<div class="muted">No decisions yet.</div>'}</details>`;

  const reasons = (b.reasons || []).length ? `<ul class="rs">${b.reasons.map(r => { const f = ruleFor(r, b.group); return `<li>${esc(r)} <a class="rule" href="/files/CONTEXT.md" target="_blank" rel="noopener" title="${esc(f.sec)}">${esc(f.tag)}</a></li>`; }).join('')}</ul>` : '<div class="muted">No reasons recorded.</div>';
  const evidence = (b.evidence || []).map(e => `<div class="ev">${esc(e.text)}<div class="cite">${sourceLink(e.source, e.page)}${e.page == null ? ' · page n/a' : ''}</div></div>`).join('') || '<div class="muted">None.</div>';
  const findings = (b.findings || []).map(f => `<div class="find ${esc(f.sev)}">${esc(f.part)}: ${esc(f.desc)}${f.qty != null && f.unit ? ` <span class="muted">(${esc(f.qty)} ${esc(f.unit)})</span>` : ''}<div class="tags"><span class="badge">${esc(f.sev)}</span><span class="badge">${esc(f.urg)}</span>${f.contract ? '<span class="badge warn">contractor</span>' : ''}</div></div>`).join('') || '<div class="muted">No findings.</div>';
  const plan = `<div class="kv"><span>Suggested action</span><span>${esc(b.suggested_action)}</span>
      <span>${labelWithTip('Estimated cost', costTip(b))}</span><span>${b.est_cost != null ? `<b>${money(b.est_cost)}</b>` : `<b>No price yet</b><div class="cite">${esc(costReason(b).join('; ') || 'No matching bid pay item; the engine never guesses a price.')}</div>`}</span>
      <span>${labelWithTip('How we can hire', hireTip(b))}</span><span>${esc(pathShort(b.buying_path))}</span>
      <span>${labelWithTip(actLike ? 'Permanent repair' : 'Earliest start', startTip(b))}</span><span>${b.earliest_start ? ('est. ' + esc(b.earliest_start)) : (actLike ? 'est. weeks to months' : 'Not scheduled')}</span>
      <span>${labelWithTip('Crew', crewTip(b))}</span><span>${esc(b.crew || 'no crew assigned / no crew data')}</span></div>`;
  const details = det('Reasons and rules', (b.reasons || []).length, reasons) + det('Evidence', (b.evidence || []).length, evidence) +
    det('NBI vs report ratings', nDiff ? `${nDiff} differ` : (b.report_ratings ? 'match' : 'no report'), ratingsTable(b)) +
    det('Findings', (b.findings || []).length, findings) + det('Plan details', 5, plan);

  $('detail').innerHTML = summary + prompt + (tlHtml ? fold('Expected timeline', tlHtml) : '') + draftBlock + repliesBlock + history + fold('Evidence, findings and rules', details);
  $('clearSel').onclick = () => select(null);
  $('copyLink').onclick = e => { e.preventDefault(); navigator.clipboard?.writeText(link); $('copyLink').textContent = 'Link copied'; };
  dismissing = false;
  $('bApprove').onclick = () => decide('Approve'); $('bEdit').onclick = () => decide('Edit'); $('bReject').onclick = onReject;
  fillMsg(statusLine(last, b), last && canUndo(last) ? 'good' : '', canUndo(last));
  fillXlsx(b);
  if (contr) { fillDraft(b); fillReplies(b); startRepliesPoll(b); } else { stopRepliesPoll(); }
  bindInfoTips($('detail'));
  closeEdit();
}
async function fillXlsx(b) {
  const a = $('xlsxLink'); if (!a) return;
  a.className = ''; a.href = '/files/review.xlsx'; a.removeAttribute('target');
  a.title = 'Open the review spreadsheet in this page (download is still available in the preview)';
  a.textContent = 'Open in Excel sheet: Bridge ID ' + b.bdept;
  let row = null;
  try {
    const r = await j('/api/review-row/' + encodeURIComponent(b.bdept));
    if (a !== $('xlsxLink')) return; // selection changed
    row = r.row || null;
    a.textContent = 'Open in Excel sheet: Bridge ID ' + b.bdept + (row ? `, row ${row}` : ' (not in the sheet: group ' + b.group + ')');
    if (r.source === 'fallback') a.title = (source === 'sample' ? 'Fallback spreadsheet from sample data (marked SAMPLE). ' : 'Fallback spreadsheet generated because B2 has not built review.xlsx yet. ') + 'Opens a preview; use Download .xlsx in the dialog if you need the file.';
  } catch { /* preview still works; row number omitted */ }
  a.onclick = ev => { ev.preventDefault(); openSheetModal(b.bdept, row); };
}
let _sheetData = null, _sheetName = null, _sheetHL = null, _sheetBdept = null, _sheetAll = false;
function closeSheetModal() {
  const m = $('sheet-modal'); if (!m || m.hidden) return false;
  m.hidden = true;
  document.body.classList.remove('sheet-open');
  return true;
}
function sheetRowsForBridge(sh, highlightRow, bdept) {
  const headers = sh.headers || [];
  const i = headers.findIndex(h => String(h).toLowerCase() === 'bridge id');
  return (sh.rows || []).filter(r => {
    if (highlightRow && r.n === highlightRow) return true;
    if (bdept && i >= 0 && String((r.cells || [])[i] ?? '') === bdept) return true;
    return false;
  });
}
function renderSheet(name, highlightRow) {
  const data = _sheetData; if (!data) return;
  const sheets = data.sheets || [];
  const sh = sheets.find(s => s.name === name) || sheets[0];
  if (!sh) { $('sheet-table-wrap').innerHTML = '<div class="muted empty">This workbook has no sheets.</div>'; return; }
  _sheetName = sh.name;
  const tabs = $('sheet-tabs');
  if (sheets.length > 1) {
    tabs.hidden = false;
    tabs.innerHTML = sheets.map(s => `<button type="button" class="${s.name === sh.name ? 'on' : ''}" data-name="${esc(s.name)}">${esc(s.name)}</button>`).join('');
    tabs.querySelectorAll('button').forEach(b => b.onclick = () => renderSheet(b.dataset.name, highlightRow));
  } else { tabs.hidden = true; tabs.innerHTML = ''; }
  const fillsFor = (fills, i) => (fills && fills[i]) ? ` style="background:${fills[i]}"` : '';
  const oneMode = !_sheetAll && ((_sheetBdept || highlightRow) && /review/i.test(sh.name));
  const matches = oneMode ? sheetRowsForBridge(sh, highlightRow, _sheetBdept) : null;
  const toggle = ( /review/i.test(sh.name) && (_sheetBdept || highlightRow) )
    ? `<label class="sheet-toggle"><input type="checkbox" id="sheet-all" ${_sheetAll ? 'checked' : ''}> Show all bridges</label>`
    : '';
  if (oneMode && matches && matches.length) {
    const blocks = matches.map(r => {
      const kv = (sh.headers || []).map((h, i) => {
        const v = (r.cells || [])[i];
        return `<div class="sheet-kv"><dt>${esc(h)}</dt><dd>${v == null || v === '' ? '—' : esc(String(v))}</dd></div>`;
      }).join('');
      return `<article class="sheet-one" id="${r.n === highlightRow ? 'sheet-hl' : ''}"><h3>Row ${r.n}${_sheetBdept ? ' · ' + esc(_sheetBdept) : ''}</h3><dl>${kv}</dl></article>`;
    }).join('');
    $('sheet-table-wrap').innerHTML = toggle + blocks;
  } else {
    const head = `<tr><th class="rn"></th>${(sh.headers || []).map((h,i) => `<th${fillsFor(sh.header_fills, i)}>${esc(h)}</th>`).join('')}</tr>`;
    const body = (sh.rows || []).map(r => {
      const hl = highlightRow && r.n === highlightRow ? ' class="hl"' : '';
      const id = highlightRow && r.n === highlightRow ? ' id="sheet-hl"' : '';
      const cells = (r.cells || []).map((c,i) => `<td${fillsFor(r.fills, i)}>${c == null ? '' : esc(String(c))}</td>`).join('');
      return `<tr${hl}${id}><td class="rn">${r.n}</td>${cells}</tr>`;
    }).join('');
    $('sheet-table-wrap').innerHTML = toggle + `<table class="sheet-table">${head}${body}</table>`;
    const hl = $('sheet-hl'); if (hl) hl.scrollIntoView({ block: 'center' });
  }
  const box = $('sheet-all');
  if (box) box.onchange = () => { _sheetAll = box.checked; renderSheet(_sheetName, _sheetHL); };
}
async function openSheetModal(bdept, row) {
  const m = $('sheet-modal'); if (!m) { location.href = '/files/review.xlsx'; return; }
  m.hidden = false;
  document.body.classList.add('sheet-open');
  $('sheet-table-wrap').innerHTML = '<div class="muted empty">Loading…</div>';
  $('sheet-title').textContent = 'review.xlsx';
  $('sheet-meta').textContent = bdept ? ('Finding Bridge ID ' + bdept + (row ? ', row ' + row : '')) : '';
  try {
    const data = await j('/api/review_sheet');
    _sheetData = data; _sheetHL = row || null; _sheetBdept = bdept || null; _sheetAll = false;
    $('sheet-title').textContent = data.filename || 'review.xlsx';
    const bits = [];
    if (data.source === 'fallback') bits.push(data.data_source === 'sample' ? 'SAMPLE fallback spreadsheet' : 'Fallback spreadsheet (B2 has not built review.xlsx yet)');
    else bits.push('B2 review.xlsx');
    if (bdept) bits.push('Bridge ID ' + bdept + (row ? ', row ' + row : ' (not in the first sheet)'));
    $('sheet-meta').textContent = bits.join(' · ');
    const first = (data.sheets || [])[0];
    renderSheet(first ? first.name : null, row);
  } catch (e) {
    $('sheet-table-wrap').innerHTML = '<div class="muted empty">Could not load the sheet: ' + esc(e.message) + '. Use Download .xlsx instead.</div>';
  }
}
function bindSheetModal() {
  const m = $('sheet-modal'); if (!m || m.dataset.bound) return;
  m.dataset.bound = '1';
  $('sheet-close').onclick = () => closeSheetModal();
  m.querySelector('.sheet-backdrop').onclick = () => closeSheetModal();
}
function fmtReceived(iso) {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleString('en-US', { timeZone: 'America/New_York', month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' }) + ' ET';
  } catch { return iso; }
}
function gapTxt(v) {
  if (v == null || typeof v !== 'number') return '';
  const abs = money(Math.abs(v));
  if (v < 0) return `<span class="rfp-gap under">${abs} under estimate</span>`;
  if (v > 0) return `<span class="rfp-gap over">${abs} over estimate</span>`;
  return `<span class="rfp-gap">matches estimate</span>`;
}
function contractorByName(name) { return (contractors || []).find(c => c.name === name); }
let _repliesTimer = null, _repliesFor = null, _repliesSeen = new Set(), _repliesChecked = null;
function replyKey(r) { return [r.firm, r.received, r.amount].join('|'); }
function stopRepliesPoll() {
  if (_repliesTimer) { clearInterval(_repliesTimer); _repliesTimer = null; }
  _repliesFor = null;
}
function startRepliesPoll(b) {
  if (!b) { stopRepliesPoll(); return; }
  if (_repliesFor === b.structure_number && _repliesTimer) return;
  stopRepliesPoll();
  _repliesFor = b.structure_number;
  _repliesTimer = setInterval(() => {
    if (!sel || sel !== _repliesFor) { stopRepliesPoll(); return; }
    fillReplies(byKey[sel], { poll: true });
  }, 60000);
}
function fmtChecked(d) {
  try {
    return d.toLocaleString('en-US', { timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit' }) + ' ET';
  } catch { return d.toISOString(); }
}

async function fillReplies(b, opts) {
  const box = $('rfp'); if (!box) return;
  const isPoll = !!(opts && opts.poll);
  try {
    const d = await j('/api/replies/' + encodeURIComponent(b.bdept));
    const byFirm = Object.fromEntries((d.replies || []).map(r => [r.firm, r]));
    const invited = d.invited && d.invited.length ? d.invited.slice() : Object.keys(byFirm);
    for (const r of d.replies || []) if (r.firm && !invited.includes(r.firm)) invited.push(r.firm);
    const n = d.replied || (d.replies || []).filter(r => typeof r.amount === 'number').length;
    const m = invited.length;
    const sample = d.sample ? '<span class="rfp-sample">SAMPLE</span>' : '';
    const keys = (d.replies || []).map(replyKey);
    const isFirst = !_repliesSeen.size || _repliesFor !== b.structure_number;
    const fresh = isPoll && !isFirst ? keys.filter(k => !_repliesSeen.has(k)) : [];
    keys.forEach(k => _repliesSeen.add(k));
    _repliesChecked = new Date();
    const checked = `<div class="rfp-checked">Last checked ${esc(fmtChecked(_repliesChecked))} · updates every 60s, and when the Clerk bot posts a reply</div>`;
    const title = `<div class="rfp-h">RFP replies (${n} of ${m} invited)${sample}</div>${checked}`;
    let rows = '';
    if (!invited.length) {
      rows = '<div class="muted">Replies show up here when contractors answer the RFP or quote request. Nothing has been invited yet — shortlist firms in the email draft above.</div>';
    } else {
      const ordered = invited.map(name => {
        const r = byFirm[name];
        return { name, r, amount: r && typeof r.amount === 'number' ? r.amount : Infinity };
      }).sort((a, b) => a.amount - b.amount);
      rows = ordered.map(({ name, r }) => {
        const c = contractorByName(name) || { name };
        const replied = r && typeof r.amount === 'number';
        const status = replied ? '<span class="badge good">Replied</span>' : '<span class="badge">Waiting</span>';
        const lowest = r && r.lowest ? '<span class="badge good">Lowest</span>' : '';
        const amt = replied ? money(r.amount) : '—';
        const when = r && r.received ? fmtReceived(r.received) : '';
        const note = r && r.note ? `<div class="cite">${esc(r.note)}</div>` : '';
        const samp = r && (r.sample || r.source === 'sample') ? '<span class="rfp-sample">SAMPLE</span>' : '';
        const prof = c.profile ? profileHtml(c, { includeName: false }) : '';
        const isNew = fresh.includes(replyKey(r || { firm: name }));
        return `<div class="rfp-row ${r && r.lowest ? 'low' : (replied ? '' : 'wait')}${isNew ? ' rfp-new' : ''}">
          <div class="rfp-top"><div class="rfp-firm">${esc(name)}${samp}</div><div class="rfp-amt">${amt}</div></div>
          <div class="rfp-status">${status}${lowest}${replied ? gapTxt(r.vs_estimate) : ''}</div>
          <div class="rfp-meta">${esc(when)}${note}</div>
          ${prof}
        </div>`;
      }).join('');
    }
    const firmOpts = (invited.length ? invited : (contractors||[]).map(c=>c.name)).map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join('')
      + (contractors||[]).filter(c => !invited.includes(c.name)).map(c => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join('');
    const emptyHint = (!n && invited.length) ? '<div class="muted">Replies show up here when contractors answer the RFP or quote request. Waiting on the invited firms.</div>' : '';
    const form = `<form class="rfp-add" id="rfpAdd">
      <label>Firm <select name="firm" required>${firmOpts}</select></label>
      <label>Amount <input name="amount" type="number" min="0" step="0.01" required placeholder="0"></label>
      <label>Note <input name="note" placeholder="optional"></label>
      <button type="submit">Add reply</button>
      <div class="cite" id="rfpMsg"></div>
    </form>`;
    box.innerHTML = title + (d.sample ? '<div class="cite">Placeholder SAMPLE quotes for the demo — not real bids.</div>' : '') + emptyHint + rows + form;
    const formEl = $('rfpAdd');
    formEl.onsubmit = async ev => {
      ev.preventDefault();
      const fd = new FormData(formEl);
      const body = { firm: fd.get('firm'), amount: Number(fd.get('amount')), note: fd.get('note') || '' };
      $('rfpMsg').textContent = 'Saving…';
      try {
        await j('/api/replies/' + encodeURIComponent(b.bdept), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        fillReplies(b);
      } catch (e) { $('rfpMsg').textContent = e.message; }
    };
  } catch (e) { box.innerHTML = '<div class="muted">Could not load replies: ' + esc(e.message) + '</div>'; }
}

/* ----- decisions (written by the server through engine/decision_log.py; values stay Approve / Edit / Reject / Withdrawn) ----- */
function canUndo(row) { return !!(row && row.decision && row.decision !== 'Withdrawn'); }
function fillMsg(text, cls, undo) {
  const m = $('msg'); if (!m) return;
  m.className = cls || '';
  m.innerHTML = '';
  if (text) m.appendChild(document.createTextNode(text));
  if (undo) {
    const b = document.createElement('button');
    b.type = 'button'; b.id = 'bUndo'; b.className = 'sec';
    b.textContent = 'Undo this decision';
    b.title = 'Writes a Withdrawn row (the log stays append-only) and returns this bridge to undecided';
    b.onclick = () => decide('Withdrawn');
    m.appendChild(document.createTextNode(' '));
    m.appendChild(b);
  }
}
const setMsg = (t, c) => fillMsg(t, c, canUndo(decisions[sel]));
let editing = false, dismissing = false;
function ensureCancelBtn() {
  if ($('bCancel')) { $('bCancel').hidden = false; return; }
  const btn = document.createElement('button');
  btn.type = 'button'; btn.id = 'bCancel'; btn.className = 'sec';
  btn.textContent = 'Cancel';
  btn.title = 'Back out without writing anything to the decision log, and restore the original values';
  btn.onclick = cancelPending;
  const row = document.querySelector('#detail .btns');
  if (row) row.appendChild(btn);
}
function cancelPending() {
  dismissing = false;
  closeEdit();
  renderDetail();
}
function onReject() {
  if (!dismissing) {
    closeEdit();
    dismissing = true;
    if ($('bApprove')) $('bApprove').hidden = true;
    if ($('bEdit')) $('bEdit').hidden = true;
    $('bReject').textContent = 'Confirm dismiss';
    $('note').classList.add('need');
    $('note').placeholder = 'Short reason (required to dismiss)';
    $('note').focus();
    ensureCancelBtn();
    fillMsg('Add a short reason, then confirm. Cancel backs out without writing to the log.', '');
    return;
  }
  decide('Reject');
}
function openEdit() {
  const b = byKey[sel]; editing = true; dismissing = false; $('editbox').hidden = false; $('bEdit').textContent = 'Save changes';
  if ($('bApprove')) $('bApprove').hidden = true;
  if ($('bReject')) $('bReject').hidden = true;
  $('editbox').innerHTML = `<label for="e_group">Group</label>
    <select id="e_group">${GROUPS.map(g => `<option value="${g}" ${g === b.group ? 'selected' : ''}>${GROUP_META[g].label}</option>`).join('')}</select>
    <label for="e_suggested_action">Suggested action</label>
    <textarea id="e_suggested_action" rows="3">${esc(b.suggested_action)}</textarea>
    <label for="e_est_cost">Est. cost ($)</label>
    <input id="e_est_cost" type="number" min="0" value="${b.est_cost ?? ''}" placeholder="No price yet">
    <button type="button" class="cancel sec" id="eCancel">Cancel</button>
    <div class="cite">The contractor email, if shown above, stays editable in its own box. Cancel restores the original values and writes nothing to the log.</div>`;
  $('eCancel').onclick = cancelPending;
  ensureCancelBtn();
  $('editbox').scrollIntoView({ block: 'nearest' });
}
function closeEdit() { editing = false; const e = $('editbox'); if (e) { e.hidden = true; e.innerHTML = ''; } const be = $('bEdit'); if (be) be.textContent = 'Change something first'; }
function collectEdits() {
  const b = byKey[sel], o = {};
  const v = { group: $('e_group').value, suggested_action: $('e_suggested_action').value.trim(), est_cost: $('e_est_cost').value === '' ? null : Number($('e_est_cost').value) };
  for (const k in v) if (String(v[k] ?? '') !== String(b[k] ?? '')) o[k] = v[k];
  const d = collectEmailDraft(); if (d && window._draft0 && (d.subject !== window._draft0.subject || d.body !== window._draft0.body || d.to !== window._draft0.to || d.cc !== window._draft0.cc || d.bcc !== window._draft0.bcc)) o.email_draft = 'text changed';
  return o;
}
async function decide(kind) {
  if (!sel) return;
  const who = askEngineer(false); if (!who) { fillMsg('Enter your name first (top right).', 'err', canUndo(decisions[sel])); return; }
  const note = $('note') ? $('note').value.trim() : '';
  if (kind === 'Reject' && !note) { fillMsg('Please give a short reason to dismiss.', 'err'); $('note').classList.add('need'); $('note').focus(); return; }
  let edited = null;
  if (kind === 'Edit') {
    if (!editing) { openEdit(); return; }
    edited = collectEdits(); if (!Object.keys(edited).length) { fillMsg('Change at least one field (or the email text), then save.', 'err'); return; }
  }
  try {
    const row = await j('/api/decision', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ who, bridge: sel, decision: kind, edited, note, email_draft: collectEmailDraft() }) });
    if (kind === 'Withdrawn') delete decisions[sel];
    else decisions[sel] = row;
    dismissing = false; editing = false;
    await loadHist(); renderList(); renderDetail();
    if (kind === 'Withdrawn') fillMsg('Last decision withdrawn. This bridge is undecided again.', 'good');
  } catch (e) { fillMsg('Error: ' + e.message, 'err', canUndo(decisions[sel])); }
}
async function loadHist() { window._hist = (await j('/api/decisions')).rows; }

/* ----- Grok Bot bubble: sends the current screen as context (mock only; hook in ui/server/bot_hook.py) ----- */
function context() {
  const vis = filtered();
  return { data_source: source, engineer: engineer(), selected_bridge: byKey[sel] || null,
    latest_decision: decisions[sel] || null, active_groups: [...active], visible_count: vis.length,
    visible_bridge_ids: vis.slice(0, 50).map(b => b.bdept), group_counts: Object.fromEntries(GROUPS.map(g => [g, bridges.filter(b => b.group === g).length])),
    map: BridgeMap.view(), editing_open: editing, email_draft: collectEmailDraft() };
}
function updateCtx() { const b = byKey[sel]; $('ctxline').textContent = `Context: ${b ? b.bdept + ' selected' : 'no bridge selected'} · ${filtered().length} in list · ${source} data`; }
$('bubble').onclick = () => { $('chat').classList.toggle('open'); updateCtx(); $('cq').focus(); };
const addMsg = (t, c) => {
  const hints = $('chat-hints'); if (hints) hints.hidden = true;
  const d = document.createElement('div'); d.className = 'm ' + c; d.textContent = t; $('msgs').appendChild(d); $('msgs').scrollTop = 1e9; return d;
};
const sendChat = async (t) => {
  addMsg(t, 'u');
  const th = addMsg('Grok Bot is thinking (up to 2 minutes)…', 'b');
  th.classList.add('thinking');
  const dots = document.createElement('span'); dots.className = 'chat-dots'; dots.setAttribute('aria-hidden', 'true');
  dots.innerHTML = '<i></i><i></i><i></i>'; th.insertBefore(dots, th.firstChild);
  try { th.textContent = (await j('/api/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: t, context: context() }) })).answer; }
  catch (e) { th.textContent = 'Bot unavailable: ' + e.message; }
};
$('cform').onsubmit = async ev => {
  ev.preventDefault(); const t = $('cq').value.trim(); if (!t) return; $('cq').value = '';
  await sendChat(t);
};
document.querySelectorAll('#chat-hints .chat-chip').forEach(btn => {
  btn.onclick = () => { $('cq').value = btn.getAttribute('data-q') || btn.textContent; $('cform').requestSubmit(); };
});


/* ----- Contractor email draft (deterministic Clerk template; hook in ui/server/email_draft.py) ----- */
function splitAddrs(s) {
  return (s || '').split(/[,;]+/).map(x => x.trim()).filter(x => x.includes('@'));
}
function firmEmail(name) {
  const c = (contractors || []).find(x => x.name === name);
  return (c && c.email) || '';
}
function collectEmailDraft() {
  if (!$('em_subject')) return null;
  // Never auto-add shortlisted firm emails; only what the engineer typed or filled.
  return {
    to: $('em_to').value.trim(),
    cc: ($('em_cc') && $('em_cc').value.trim()) || '',
    bcc: ($('em_bcc') && $('em_bcc').value.trim()) || '',
    subject: $('em_subject').value.trim(),
    body: $('em_body').value,
  };
}
const NF = 'not found';
const link = (u, t) => u && u !== NF ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t || u)}</a>` : NF;
function shortTag(p) {
  const t = (p && p.tag) || '';
  if (/^established/i.test(t)) return 'Established';
  if (/^limited/i.test(t)) return 'Limited';
  return t;
}
function bidLabel(p) {
  const n = ((p && p.massdot_history) || []).length;
  return n === 1 ? '1 MassDOT bid' : `${n} MassDOT bids`;
}
function profileHtml(c, opts) {
  const p = c.profile;
  const includeName = !opts || opts.includeName !== false;
  if (!p) return includeName ? `<span class="firm-name">${esc(c.name)}</span>` : '';
  const tag = shortTag(p);
  const tagHtml = tag ? `<span class="tag ${tag === 'Established' ? 'est' : ''}" title="${esc(p.tag || '')}${p.tag_basis ? ': ' + p.tag_basis : ''}">${esc(tag)}</span>` : '';
  const summary = `${includeName ? `<span class="firm-name">${esc(c.name)}</span>` : '<span class="firm-name">Profile</span>'}${tagHtml}<span class="firm-bids">${esc(bidLabel(p))}</span>`;
  const place = opts && opts.place;
  return `<details class="prof"><summary>${summary}</summary><div class="pbody">
    ${place ? `<div class="cite">${esc(place)}</div>` : ''}
    <div><b>Website:</b> ${link(p.website)} <span class="cite">(${esc(p.website_check)})</span></div>
    <div><b>MassDOT history</b> <span class="cite">(${esc(p.tag_basis)})</span><ul>${(p.massdot_history || []).map(h => `<li>${esc(h.contract)}: rank ${h.rank} of ${h.bidders}, ${money(h.amount)}${h.low_bidder_recommended_award ? ' <b>(low bidder, recommended award)</b>' : ''} <a href="${esc(h.source)}" target="_blank" rel="noopener">source</a></li>`).join('') || `<li>${NF}: no bids in the 3 real bid tabs we have</li>`}</ul><div class="cite">${esc(p.massdot_history_note)} On the 2023 CMS004 Bridge-Construction list: ${esc(p.on_2023_cms004_bridge_construction_list)} ${link(p.on_2023_cms004_source, 'source')}</div></div>
    <div><b>Bridge experience:</b> ${esc(p.bridge_experience)} ${p.bridge_experience_source !== NF ? link(p.bridge_experience_source, 'source') : ''}</div>
    <div><b>Repair types (bearings, diaphragms, scour):</b> ${esc(p.repair_type_experience)}</div>
    <div><b>MassDOT prequalification:</b> ${link(p.prequalification_url, 'program info')} <span class="cite">(no public per-firm status; request the unofficial list)</span></div></div></details>`;
}
const KIND_LABEL = {
  quote_under_10k: 'Under $10k: direct purchase — courtesy notice to a prequalified firm',
  rfq_10k_50k: '$10k–$50k: get 3 written quotes from prequalified firms',
  ifb_over_50k: 'Over $50k: public sealed bid (courtesy notice to prequalified firms; not a direct solicitation)',
  quote_unknown_cost: 'Unknown until priced: request a site visit and a quote (courtesy notice to prequalified firms)',
};
async function fillDraft(b) {
  const box = $('email-draft'); if (!box) return;
  try {
    const d = await j('/api/draft/email/' + encodeURIComponent(b.structure_number));
    if (!d.show) { box.innerHTML = '<div class="muted">No contractor draft for this bridge.</div>'; return; }
    renderEmailForm(d);
  } catch (e) { box.innerHTML = '<div class="muted">Could not load the draft: ' + esc(e.message) + '</div>'; }
}
function renderEmailForm(d, opts) {
  const box = $('email-draft'); if (!box) return;
  // Leave To/Bcc blank on a fresh template so a demo cannot accidentally mail a real firm.
  const saved = d.source === 'decision_log';
  const toDefault = saved ? (d.to || '') : '';
  const ccDefault = saved ? (d.cc || '') : (d.cc || '');
  const bccDefault = saved ? (d.bcc || '') : '';
  window._draft0 = { to: toDefault, cc: ccDefault, bcc: bccDefault, subject: d.subject || '', body: d.body || '' };
  const selected = new Set((opts && opts.keepSelected) ? selectedFirmNames() : []);
  const firms = (contractors || []).map(c => {
    const place = [c.city, c.state].filter(Boolean).join(', ');
    return `<div class="firmrow"><label class="firm" title="${esc(c.name)}"><input type="checkbox" data-name="${esc(c.name)}" ${selected.has(c.name) ? 'checked' : ''}></label>${profileHtml(c, { includeName: true, place })}</div>`;
  }).join('');
  const note = d.source === 'clerk'
    ? 'Drafted by Clerk (Grok Bot) from this bridge\'s findings. Edit anything before approving. Nothing is emailed from this page.'
    : d.source === 'decision_log'
      ? 'Showing the last saved draft. Use “Reset to template” to regenerate from the current shortlist.'
      : 'Standard RFP template, filled in from this bridge\'s findings. Edit anything before approving. Nothing is emailed from this page.';
  const toPh = d.to_placeholder || (cfg && cfg.to_placeholder) || 'MassDOT district inbox (sender)';
  box.innerHTML = `<div class="cite">${esc(KIND_LABEL[d.kind] || d.kind)}</div>
    <div class="cite">${esc(note)}</div>
    <div class="sim-note">Simulated data, do not send to real firms</div>
    <div class="hh">Prequalified firms (for the bid notice)</div>
    <div class="cite">MassDOT public work goes out for advertised bids to prequalified contractors. This list is for the bid notice, not a selection of firms to email. Nothing is pre-checked. The To field stays blank until you click Fill from profile.</div>
    <div class="firms">${firms}</div>
    <div class="cite">Established / Limited reflects the three MassDOT bid tabs in this dataset, not firm size. Open a firm for experience and sources.</div>
    <label class="f2">To</label>
    <div class="to-row"><input id="em_to" value="${esc(toDefault)}" placeholder="${esc(toPh)}" autocomplete="off">
      <button type="button" id="em_fill" title="Add published (or locally typed) addresses of the checked firms to To">Fill from profile</button></div>
    <div class="cite" id="em_sources"></div>
    <label class="f2">Cc</label>
    <input id="em_cc" value="${esc(ccDefault)}" placeholder="optional" autocomplete="off">
    <label class="f2">Bcc</label>
    <div id="em_bcc_chips" class="bcc-chips"></div>
    <input id="em_bcc" value="${esc(bccDefault)}" placeholder="additional Bcc addresses (optional)" autocomplete="off">
    <div class="cite">Checked firms are not added to To, Cc, or Bcc until you click Fill from profile. Use Bcc if you want firms not to see each other.</div>
    <label class="f2">Subject</label>
    <input id="em_subject" value="${esc(d.subject || '')}">
    <label class="f2">Body</label>
    <textarea id="em_body" rows="12">${esc(d.body || '')}</textarea>
    <div class="ebtns">
      <button type="button" id="em_copy">Copy email</button>
      <a id="em_mail" class="btnlink">Open in mail app</a>
      <button type="button" id="em_reset">Reset to template</button>
    </div>
    <div class="cite" id="em_msg"></div>`;
  box.querySelectorAll('.firm input').forEach(cb => { cb.onchange = onFirmChange; });
  $('em_copy').onclick = copyEmail;
  $('em_reset').onclick = resetDraft;
  $('em_fill').onclick = fillFromProfile;
  ['em_to', 'em_cc', 'em_bcc', 'em_subject', 'em_body'].forEach(id => $(id).addEventListener('input', updateMailto));
  renderBccChips();
  updateMailto();
}
function sourceLinkHtml(url) {
  if (!url || url === 'typed on this server') return url ? 'typed on this server' : '';
  if (/^https?:\/\//i.test(url)) return `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(url.replace(/^https?:\/\//i, ''))}</a>`;
  return esc(url);
}
function renderBccChips() {
  const box = $('em_bcc_chips'); if (!box) return;
  const names = selectedFirmNames();
  if (!names.length) {
    box.innerHTML = '<span class="muted">Check firms above, then Fill from profile to add published addresses.</span>';
    return;
  }
  box.innerHTML = names.map(name => {
    const c = (contractors || []).find(x => x.name === name) || {};
    const em = firmEmail(name);
    if (em) {
      const src = c.email_source ? ` · ${sourceLinkHtml(c.email_source)}` : '';
      return `<span class="bcc-chip" data-name="${esc(name)}">${esc(name)} <span class="muted">${esc(em)}${src}</span></span>`;
    }
    return `<button type="button" class="bcc-chip need" data-name="${esc(name)}">${esc(name)}: No published email</button>`;
  }).join('');
  box.querySelectorAll('.bcc-chip.need').forEach(b => b.onclick = () => addFirmEmail(b.dataset.name));
}
function fillFromProfile() {
  const names = selectedFirmNames();
  const srcBox = $('em_sources');
  if (!names.length) {
    if (srcBox) srcBox.innerHTML = '';
    $('em_msg').textContent = 'Check at least one firm first.';
    return;
  }
  const added = [], skipped = [], bits = [];
  names.forEach(name => {
    const c = (contractors || []).find(x => x.name === name) || {};
    const em = firmEmail(name);
    if (!em) { skipped.push(name); return; }
    added.push(em);
    const src = c.email_source ? sourceLinkHtml(c.email_source) : '';
    bits.push(`${esc(name)}: ${esc(em)}${src ? ' · ' + src : ''}`);
  });
  const merged = [...new Set([...splitAddrs($('em_to').value), ...added])];
  $('em_to').value = merged.join(', ');
  if (srcBox) srcBox.innerHTML = bits.length ? ('From profile: ' + bits.join('; ')) : '';
  updateMailto();
  let msg = added.length ? ('Filled To with ' + added.length + ' published address' + (added.length === 1 ? '' : 'es') + '.') : 'No published email for the selected firms.';
  if (skipped.length) msg += ' Skipped (no published email): ' + skipped.join(', ') + '.';
  $('em_msg').textContent = msg;
}
async function addFirmEmail(name) {
  const email = (prompt('Email for ' + name + ' (saved only on this server, not committed to the repo):', '') || '').trim();
  if (!email) return;
  try {
    const r = await j('/api/contractors/email', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, email }) });
    if (r.contractors) contractors = r.contractors.map(c => {
      const prev = (contractors || []).find(x => x.name === c.name) || {};
      return Object.assign({}, prev, c);
    });
    else {
      const c = (contractors || []).find(x => x.name === name);
      if (c) { c.email = r.email; c.email_source = 'typed on this server'; }
    }
    renderBccChips(); updateMailto();
    $('em_msg').textContent = 'Saved ' + name + ' email on this server only.';
  } catch (e) { $('em_msg').textContent = e.message; }
}
function selectedFirmNames() { return [...document.querySelectorAll('#email-draft .firm input:checked')].map(i => i.dataset.name); }
async function onFirmChange() {
  if (!sel) return;
  try {
    const d = await j('/api/draft/email/' + encodeURIComponent(sel), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ selected: selectedFirmNames() }) });
    if (d.show) { $('em_subject').value = d.subject; $('em_body').value = d.body; renderBccChips(); updateMailto(); $('em_msg').textContent = 'Template updated for the new shortlist. Re-apply any body edits you still need. Addresses stay blank until you click Fill from profile.'; }
  } catch (e) { $('em_msg').textContent = e.message; }
}
async function resetDraft() {
  if (!sel) return;
  const names = selectedFirmNames();
  const d = names.length
    ? await j('/api/draft/email/' + encodeURIComponent(sel), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ selected: names }) })
    : await j('/api/draft/email/' + encodeURIComponent(sel) + '?reset=1');
  if (d.show) renderEmailForm(d, { keepSelected: names.length > 0 });
}
function updateMailto() {
  const a = $('em_mail'); if (!a) return;
  const d = collectEmailDraft() || {};
  const to = splitAddrs(d.to), cc = splitAddrs(d.cc), bcc = splitAddrs(d.bcc);
  const q = [];
  if (cc.length) q.push('cc=' + cc.map(encodeURIComponent).join(','));
  if (bcc.length) q.push('bcc=' + bcc.map(encodeURIComponent).join(','));
  q.push('subject=' + encodeURIComponent(d.subject || ''));
  q.push('body=' + encodeURIComponent(d.body || ''));
  a.href = 'mailto:' + to.map(encodeURIComponent).join(',') + '?' + q.join('&');
  const missing = selectedFirmNames().filter(n => !firmEmail(n));
  a.title = (to.length || cc.length || bcc.length)
    ? 'Opens your mail app with To, Cc and Bcc filled in'
    : (missing.length ? 'Some shortlisted firms have no published email. To stays blank until you type an address or click Fill from profile.' : 'Add a To address, or use Fill from profile for published firm emails. The subject and body will still be included.');
}
async function copyEmail() {
  const d = collectEmailDraft() || {};
  const text = `To: ${d.to || 'MassDOT district inbox (sender)'}\nCc: ${d.cc || ''}\nBcc: ${d.bcc || ''}\nSubject: ${d.subject || ''}\n\n${d.body || ''}`;
  try { await navigator.clipboard.writeText(text); $('em_msg').textContent = 'Copied to clipboard (includes Cc and Bcc).'; }
  catch { $('em_msg').textContent = 'Could not copy automatically; select the body and copy it manually.'; }
}

/* ----- Review panel resize (desktop only) ----- */
const RIGHT_MIN = 340, RIGHT_DEFAULT = 420, RIGHT_MAX_FRAC = 0.7, RIGHT_KEY = 'triage.rightWidth';
function rightMax() {
  // Never exceed 70vw, and leave room for the list + a usable map.
  const vw = window.innerWidth;
  const cap70 = Math.floor(vw * RIGHT_MAX_FRAC);
  const fit = vw - 20 - 20 - 340 - 180; // padding + gaps + left column + mid floor
  return Math.max(RIGHT_MIN, Math.min(cap70, fit));
}
function applyRightWidth(w, persist) {
  if (isMobile()) {
    document.documentElement.style.removeProperty('--right-w');
    return;
  }
  const clamped = Math.min(rightMax(), Math.max(RIGHT_MIN, Math.round(Number(w) || RIGHT_DEFAULT)));
  document.documentElement.style.setProperty('--right-w', clamped + 'px');
  if (persist) localStorage.setItem(RIGHT_KEY, String(clamped));
  if (window.BridgeMap) BridgeMap.invalidate();
}
function resetRightWidth() {
  localStorage.removeItem(RIGHT_KEY);
  applyRightWidth(RIGHT_DEFAULT, false);
}
function bindRightResize() {
  const h = $('right-resizer');
  if (!h || h.dataset.bound) return;
  h.dataset.bound = '1';
  const saved = Number(localStorage.getItem(RIGHT_KEY));
  if (!isMobile()) applyRightWidth(saved || RIGHT_DEFAULT, false);
  h.addEventListener('dblclick', e => { e.preventDefault(); if (!isMobile()) resetRightWidth(); });
  h.addEventListener('pointerdown', e => {
    if (isMobile() || e.button !== 0) return;
    e.preventDefault();
    document.body.classList.add('col-resizing');
    const startX = e.clientX;
    const startW = $('right').getBoundingClientRect().width;
    const move = ev => applyRightWidth(startW + (startX - ev.clientX), false);
    const up = () => {
      document.body.classList.remove('col-resizing');
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
      if (!isMobile()) applyRightWidth($('right').getBoundingClientRect().width, true);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
  });
  window.addEventListener('resize', () => {
    if (isMobile()) { document.documentElement.style.removeProperty('--right-w'); return; }
    const saved = Number(localStorage.getItem(RIGHT_KEY));
    applyRightWidth(saved || ($('right') && $('right').getBoundingClientRect().width) || RIGHT_DEFAULT, false);
  });
}

async function reloadBridges() {
  setBridgesLoading(true, bridges.length || undefined);
  const d = await j('/api/bridges');
  bridges = d.bridges.map(enrichBridge);
  source = d.source;
  decisions = d.latest_decisions || {};
  byKey = Object.fromEntries(bridges.map(b => [b.structure_number, b]));
  const banner = $('sample-banner');
  if (banner) banner.hidden = source !== 'sample';
  const note = $('mapnote');
  if (note) note.textContent = d.path;
  if ($('data-source')) $('data-source').hidden = !d.path;
  if (window.BridgeMap) {
    BridgeMap.setBridges(bridges);
    BridgeMap.fitVisible();
  }
  await loadHist();
  setBridgesLoading(false);
  renderAll();
  if (sel && byKey[sel]) renderDetail();
}
window.reloadBridges = reloadBridges;

/* ----- boot ----- */
bindSheetModal(); bindMobile(); bindRightResize(); bindHowto();
bindInfoTips(document);
paintEngineer();
document.addEventListener('click', ev => {
  if (ev.target.closest && ev.target.closest('.info-tip')) return;
  document.querySelectorAll('.info-tip.open').forEach(o => o.classList.remove('open'));
});
MOBILE_MQ.addEventListener('change', () => {
  if (!isMobile()) {
    document.body.classList.remove('mobile-tab-left','mobile-tab-mid','mobile-tab-right');
    const back = $('mBack'); if (back) back.hidden = true;
    const saved = Number(localStorage.getItem(RIGHT_KEY));
    applyRightWidth(saved || RIGHT_DEFAULT, false);
    syncLegendMode();
    hideMapSheet();
  } else {
    document.documentElement.style.removeProperty('--right-w');
    setMobileTab(mobileTab || 'left');
  }
});
$('who').onclick = () => askEngineer(true);
if ($('hazCount')) $('hazCount').onclick = ev => { ev.preventDefault(); safetyOnly = !safetyOnly; renderAll(); if (window.BridgeMap) BridgeMap.fitVisible(); if (isMobile()) closeHeaderMenu(); };
$('search').oninput = e => { q = e.target.value; renderList(); updateCtx(); };
(async () => {
  BridgeMap.init('map', { onSelect: sn => select(sn, true) });
  cfg = await j('/api/config');
  const chatLive = cfg.mode === 'webhook';
  $('modepill').textContent = chatLive ? 'Grok Bot: live' : 'chat: preview';
  $('modepill').title = chatLive ? 'Questions in the chat bubble are answered by Grok Bot.' : 'The chat bubble is a demo preview. The Inspector, Clerk and Contractor bots are live.';
  contractors = (await j('/api/contractors').catch(() => ({ contractors: [] }))).contractors || [];
  await reloadBridges();
  askEngineer(false);
  const p = new URLSearchParams(location.search).get('select'); const k = bridgeFromHash() || (p && (byKey[p] ? p : (bridges.find(x => x.bdept === p && hasContractor(x)) || bridges.find(x => x.bdept === p) || {}).structure_number)); if (k) select(k);
})().catch(e => {
  document.body.insertAdjacentHTML('afterbegin', `<pre style="color:red;padding:10px">${esc(e.message)}</pre>`);
  if ($('list')) $('list').innerHTML = `<div class="empty">Could not load bridges: ${esc(e.message)}</div>`;
  const ml = $('map-loading');
  if (ml) { ml.hidden = false; ml.textContent = 'Could not load bridges.'; }
});
