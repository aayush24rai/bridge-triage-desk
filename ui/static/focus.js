/* Focus mode: one "act" bridge at a time, shown on page load over the full desk.
   Data: GET /api/bridges. Decisions: POST /api/decision (same body as app.js decide()). */
(() => {
  const VIEW_KEY = 'triage.view';
  const root = document.getElementById('focus');
  if (!root) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const money = v => '$' + Number(v).toLocaleString('en-US', { maximumFractionDigits: 0 });
  const PATHS = {
    under_10k_sound_business_practices: 'Under $10k: direct purchase',
    '10k_50k_three_written_quotes': '$10k–$50k: get 3 written quotes',
    over_50k_advertised_sealed_bid: 'Over $50k: public sealed bid',
  };
  const PARTS = [['deck', 'Deck'], ['super', 'Superstructure'], ['sub', 'Substructure']];
  const GROUP_LABEL = { act: 'Act now', contract: 'Needs a contractor', verify: 'Records disagree', plan: 'Plan', none: 'No action', noreport: 'No report on file' };

  let queue = [], decisions = {}, idx = 0, changing = false, error = '', loaded = false;

  const who = () => (typeof engineer === 'function' ? engineer() : 'Demo engineer');
  const isClosed = b => b.nbi_status === 'K' || /Item 41=K|status K|bridge is closed/i.test((b.reasons || []).join(' '));
  const isSafety = b => !!(window.isSafetyAlert && window.isSafetyAlert(b));
  const tier = b => (isClosed(b) ? 2 : isSafety(b) ? 0 : 1);
  const decided = b => { const d = decisions[b.structure_number]; return d && d.decision !== 'Withdrawn' ? d : null; };

  async function api(url, opts) {
    const r = await fetch(url, opts);
    const t = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(t.detail || t.error || r.status);
    return t;
  }

  function status(b) {
    const d = decided(b);
    if (d) return { text: { Approve: 'Approved', Edit: 'Changed', Reject: 'Dismissed' }[d.decision] + ' by ' + d.who, cls: 'done' };
    if (isClosed(b)) return { text: 'Closed to traffic', cls: '' };
    if (isSafety(b)) return { text: 'Safety call today', cls: 'safety' };
    return { text: 'Engineer review today', cls: '' };
  }

  function bars(b) {
    const rep = b.report_ratings || {}, nbi = b.nbi_ratings || {};
    return PARTS.map(([k, label]) => {
      const r = typeof rep[k] === 'number' ? rep[k] : null, n = typeof nbi[k] === 'number' ? nbi[k] : null;
      const val = r != null ? `${r}${n != null && n !== r ? ` <span class="f-mute">(database ${n})</span>` : ''}` : `<span class="f-mute">no report${n != null ? `, database ${n}` : ''}</span>`;
      return `<div class="f-bar-row"><span>${label}</span>
        <span class="f-track">${r != null ? `<i class="f-fill" style="width:${(r / 9) * 100}%"></i>` : ''}${n != null ? `<i class="f-mark" style="left:${(n / 9) * 100}%" title="Database: ${n}"></i>` : ''}</span>
        <span class="f-val">${val}</span></div>`;
    }).join('');
  }

  function evidence(b) {
    const links = (b.evidence || []).map(e => {
      const m = String(e.source || '').match(/([A-Za-z0-9][A-Za-z0-9._-]*\.pdf)/i);
      const page = e.page != null && e.page !== '' ? e.page : null;
      const label = esc(e.source) + (page != null ? ` · p.${esc(page)}` : '');
      if (!m) return `<li>${label}</li>`;
      const href = '/files/source/' + encodeURIComponent(m[1]) + (page != null ? '#page=' + encodeURIComponent(page) : '');
      return `<li><a href="${href}" target="_blank" rel="noopener">${label}</a></li>`;
    });
    return links.length ? `<ul class="f-ev">${links.join('')}</ul>` : '<span class="f-mute">None on file</span>';
  }

  function details(b) {
    return `<details class="f-details"><summary>Show details</summary>
      <div class="f-key"><span><i class="f-fill-key"></i>Newest report</span><span><i class="f-mark-key"></i>Database</span><span>0–9 scale</span></div>
      ${bars(b)}
      <dl class="f-kv">
        <dt>Cost</dt><dd>${b.est_cost != null ? money(b.est_cost) : 'No price yet'}</dd>
        <dt>How we hire</dt><dd>${esc(PATHS[b.buying_path] || b.buying_path || 'Unknown until priced')}</dd>
        <dt>Earliest start</dt><dd>${esc(b.earliest_start || 'Not scheduled')}</dd>
        <dt>Evidence</dt><dd>${evidence(b)}</dd>
      </dl></details>`;
  }

  function changeForm(b) {
    const opts = Object.entries(GROUP_LABEL).map(([g, l]) => `<option value="${g}"${g === b.group ? ' selected' : ''}>${l}</option>`).join('');
    return `<form class="f-change" id="fChange">
      <label>Group<select name="group">${opts}</select></label>
      <label>Suggested action<textarea name="suggested_action" rows="3">${esc(b.suggested_action)}</textarea></label>
      <label>Est. cost ($)<input name="est_cost" type="number" min="0" value="${b.est_cost ?? ''}" placeholder="No price yet"></label>
      <label>Note (optional)<input name="note" autocomplete="off"></label>
      <div class="f-btns"><button type="submit" class="f-primary">Save change</button><button type="button" id="fCancel">Cancel</button></div>
    </form>`;
  }

  function render() {
    const total = queue.length;
    const top = n => `<div class="f-top"><span>Review today</span><span>${n}</span></div>
      <div class="f-progress"><i style="width:${total ? (Math.min(idx, total) / total) * 100 : 0}%"></i></div>`;
    const browse = '<button type="button" class="f-link" id="fBrowse">Browse all bridges</button>';
    if (idx >= total) {
      root.innerHTML = `<div class="f-wrap">${top(`${total} of ${total}`)}
        <div class="f-card"><div class="f-status done">All done for today</div>
        <p class="f-why">${total ? 'You have been through every bridge that needs action.' : 'No bridges need action right now.'}</p>
        <div class="f-btns"><button type="button" class="f-primary" id="fRestart">Start over</button></div></div>
        <div class="f-below">${browse}</div></div>`;
      document.getElementById('fRestart').onclick = () => { idx = 0; render(); };
      document.getElementById('fBrowse').onclick = () => setView('browse');
      return;
    }
    const b = queue[idx], st = status(b);
    const place = [b.facility, b.feature].filter(Boolean).map(esc).join(' over ');
    root.innerHTML = `<div class="f-wrap">${top(`${idx + 1} of ${total}`)}
      <article class="f-card">
        <div class="f-status ${st.cls}">${esc(st.text)}</div>
        <h1 class="f-id">${esc(b.bdept)} · ${esc(b.town)}</h1>
        ${place ? `<div class="f-place">${place}</div>` : ''}
        <p class="f-why">${esc((b.reasons || [])[0] || '')}</p>
        <div class="f-rec"><div class="f-label">Recommended</div><div>${esc(b.suggested_action || '')}</div></div>
        ${changing ? changeForm(b) : `<div class="f-btns">
          <button type="button" class="f-primary" id="fApprove">Approve</button>
          <button type="button" id="fEdit">Change</button>
          <button type="button" id="fSkip">Skip</button></div>`}
        <div class="f-msg" id="fMsg" role="status">${esc(error)}</div>
      </article>
      <div class="f-below">${details(b)}${browse}</div></div>`;
    document.getElementById('fBrowse').onclick = () => setView('browse');
    if (changing) {
      document.getElementById('fCancel').onclick = () => { changing = false; error = ''; render(); };
      document.getElementById('fChange').onsubmit = ev => { ev.preventDefault(); submitChange(b, new FormData(ev.target)); };
    } else {
      document.getElementById('fApprove').onclick = () => decide(b, 'Approve', null, '');
      document.getElementById('fEdit').onclick = () => { changing = true; error = ''; render(); };
      document.getElementById('fSkip').onclick = next;
    }
  }

  function next() { changing = false; error = ''; idx += 1; render(); root.scrollTop = 0; }

  function submitChange(b, fd) {
    const v = { group: fd.get('group'), suggested_action: String(fd.get('suggested_action') || '').trim(), est_cost: fd.get('est_cost') === '' ? null : Number(fd.get('est_cost')) };
    const edited = {};
    for (const k in v) if (String(v[k] ?? '') !== String(b[k] ?? '')) edited[k] = v[k];
    if (!Object.keys(edited).length) { document.getElementById('fMsg').textContent = 'Change at least one field, then save.'; return; }
    decide(b, 'Edit', edited, String(fd.get('note') || '').trim());
  }

  async function decide(b, decision, edited, note) {
    const msg = document.getElementById('fMsg');
    root.querySelectorAll('.f-btns button').forEach(x => { x.disabled = true; });
    try {
      const row = await api('/api/decision', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ who: who(), bridge: b.structure_number, decision, edited, note, email_draft: null }) });
      decisions[b.structure_number] = row;
      if (window.reloadBridges) window.reloadBridges().catch(() => {});
      next();
    } catch (e) {
      error = 'Could not save: ' + e.message;
      if (msg) msg.textContent = error;
      root.querySelectorAll('.f-btns button').forEach(x => { x.disabled = false; });
    }
  }

  function setView(view) {
    try { sessionStorage.setItem(VIEW_KEY, view); } catch { /* storage blocked */ }
    root.hidden = view !== 'focus';
    if (view === 'focus' && loaded) render();
  }

  function addHeaderLink() {
    const nav = document.querySelector('header nav.refs');
    if (!nav) return;
    const a = document.createElement('a');
    a.href = '#focus'; a.id = 'focusLink'; a.textContent = 'Focus mode';
    a.onclick = ev => { ev.preventDefault(); setView('focus'); };
    nav.insertBefore(a, nav.firstChild);
  }

  async function boot() {
    addHeaderLink();
    let view = 'focus';
    try { view = sessionStorage.getItem(VIEW_KEY) || 'focus'; } catch { /* storage blocked */ }
    root.innerHTML = '<div class="f-wrap"><p class="f-mute">Loading bridges…</p></div>';
    setView(view);
    try {
      const d = await api('/api/bridges');
      decisions = d.latest_decisions || {};
      queue = d.bridges.filter(b => b.group === 'act').map((b, i) => ({ b, i }))
        .sort((x, y) => tier(x.b) - tier(y.b) || x.i - y.i).map(x => x.b);
      idx = queue.findIndex(b => !decided(b));
      if (idx < 0) idx = queue.length;
      loaded = true;
    } catch (e) {
      root.innerHTML = `<div class="f-wrap"><p class="f-msg">Could not load bridges: ${esc(e.message)}</p><button type="button" class="f-link" id="fBrowse">Browse all bridges</button></div>`;
      document.getElementById('fBrowse').onclick = () => setView('browse');
      return;
    }
    if (!root.hidden) render();
  }

  boot();
})();
