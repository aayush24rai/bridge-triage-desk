/* Bridge Triage Desk page. Data: GET /api/bridges (engine/output/bridges.json, or the sample). */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const GROUPS = ['act', 'contract', 'verify', 'plan', 'none', 'noreport'];
const PATHS = {
  unknown: 'Unknown (no price yet)',
  under_10k_sound_business_practices: 'Under $10k: sound business practices',
  '10k_50k_three_written_quotes': '$10k to $50k: written scope + 3 written quotes',
  over_50k_advertised_sealed_bid: 'Over $50k: advertised sealed bid (lowest responsible and eligible bidder)',
};
let bridges = [], byKey = {}, decisions = {}, source = '', sel = null, active = new Set(GROUPS.filter(g => g !== 'noreport' && g !== 'none')), q = '', cfg = {}, contractors = [];

const j = async (u, o) => { const r = await fetch(u, o); const t = await r.json().catch(() => ({})); if (!r.ok) throw new Error(t.detail || t.error || r.status); return t; };
const money = v => v == null ? null : '$' + Number(v).toLocaleString('en-US', { maximumFractionDigits: 0 });
const rat = v => v == null ? '–' : v;
const engineer = () => localStorage.getItem('triage.engineer') || '';
function askEngineer(force) {
  let n = engineer();
  if (!n || force) { n = (prompt('Engineer name (goes in the decision log "who" column):', n) || '').trim(); if (n) localStorage.setItem('triage.engineer', n); }
  $('who').textContent = 'Engineer: ' + (engineer() || '(not set)');
  return engineer();
}

function filtered() {
  const s = q.toLowerCase();
  return bridges.filter(b => active.has(b.group) && (!s || `${b.bdept} ${b.town} ${b.bin} ${b.structure_number}`.toLowerCase().includes(s)));
}
function renderFilters() {
  const cnt = {}; bridges.forEach(b => cnt[b.group] = (cnt[b.group] || 0) + 1);
  $('filters').innerHTML = GROUPS.map(g => `<span class="chip ${active.has(g) ? '' : 'off'}" data-g="${g}"><i class="dot" style="background:${GROUP_META[g].color}"></i>${GROUP_META[g].label} <b>${cnt[g] || 0}</b></span>`).join('');
  $('legend').innerHTML = GROUPS.map(g => `<div><i class="dot" style="background:${GROUP_META[g].color}"></i>${GROUP_META[g].label}</div>`).join('');
  $('filters').querySelectorAll('.chip').forEach(c => c.onclick = () => { const g = c.dataset.g; active.has(g) ? active.delete(g) : active.add(g); renderAll(); BridgeMap.fitVisible(); });
}
function decBadge(sn) {
  const d = decisions[sn]; if (!d) return '';
  return `<span class="badge ${d.decision === 'Approve' ? 'good' : d.decision === 'Reject' ? 'bad' : 'warn'}">${d.decision}</span>`;
}
function renderList() {
  const items = filtered();
  $('shown').textContent = `${items.length} shown`;
  $('list').innerHTML = items.map(b => `<div class="row ${b.structure_number === sel ? 'sel' : ''}" data-k="${b.structure_number}">
    <i class="dot" style="background:${GROUP_META[b.group].color}"></i>
    <div class="t"><b>${esc(b.bdept)}</b> · ${esc(b.town)}<div>${esc((b.reasons || [])[0] || '')}</div></div>
    ${b.records_disagree ? '<span class="badge rec" title="records disagree">≠</span>' : ''}${decBadge(b.structure_number)}</div>`).join('') || '<div class="empty">No bridges match.</div>';
  $('list').querySelectorAll('.row').forEach(r => r.onclick = () => select(r.dataset.k));
  BridgeMap.setVisible(new Set(items.map(b => b.structure_number)));
}
function renderAll() { renderFilters(); renderList(); $('count').textContent = `${bridges.length} bridges`; updateCtx(); }

function select(sn, fromMap) {
  sel = sn; BridgeMap.select(sn); renderList(); renderDetail(); updateCtx();
  const r = document.querySelector('.row.sel'); if (r) r.scrollIntoView({ block: 'nearest' });
}

function costReason(b) { return (b.reasons || []).filter(r => /price|cost|pay item/i.test(r)); }
function ratingsTable(b) {
  const n = b.nbi_ratings || {}, r = b.report_ratings;
  const rc = k => { const d = r && r[k] != null && n[k] != null && r[k] !== n[k]; return `<td class="${d ? 'diff' : ''}">${r ? rat(r[k]) : '–'}${d ? ' ⚠' : ''}</td>`; };
  return `<table class="rt"><tr><th></th><th>Deck</th><th>Super</th><th>Sub</th><th>Date</th></tr>
    <tr><td>NBI</td><td>${rat(n.deck)}</td><td>${rat(n.super)}</td><td>${rat(n.sub)}</td><td>${esc(n.date || '–')}</td></tr>
    <tr><td>Newest report</td>${rc('deck')}${rc('super')}${rc('sub')}<td>${r ? esc(r.date) : '–'}</td></tr></table>
    <div class="cite">${r ? esc(r.source || '') : 'No report on file: NBI record only'}</div>`;
}
function renderDetail() {
  const b = byKey[sel];
  if (!b) { $('detail').innerHTML = '<div class="empty">Select a bridge from the list or the map.</div>'; $('bar').hidden = true; return; }
  const gm = GROUP_META[b.group];
  const cost = b.est_cost != null ? `<b>${money(b.est_cost)}</b>` : `<b>no price yet</b><div class="cite">${esc(costReason(b).join('; ') || 'No matching bid pay item; the engine never guesses a price.')}</div>`;
  const hist = (window._hist || []).filter(h => h.bridge === sel).reverse();
  $('detail').innerHTML = `
    <div class="bt">${esc(b.bdept)} <span class="muted">BIN ${esc(b.bin)}</span></div>
    <div class="bs">${esc(b.town)} · ${esc(b.structure_number)}</div>
    <div class="flags"><span class="badge" style="background:${gm.color};color:#fff">${gm.label}</span>
      ${b.records_disagree ? '<span class="badge rec">records_disagree: report ≠ NBI</span>' : ''}
      ${b.contract_needed ? '<span class="badge warn">contract_needed</span>' : ''}</div>
    <h3>Why</h3>${(b.reasons || []).length ? `<ul class="rs">${b.reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul>` : '<div class="muted">No reasons recorded.</div>'}
    <h3>Ratings: NBI vs report</h3>${ratingsTable(b)}
    <h3>Evidence</h3>${(b.evidence || []).map(e => `<div class="ev">${esc(e.text)}<div class="cite">${esc(e.source)} · ${e.page != null ? 'p.' + esc(e.page) : 'page n/a'}</div></div>`).join('') || '<div class="muted">None.</div>'}
    <h3>Findings (${(b.findings || []).length})</h3>${(b.findings || []).map(f => `<div class="find ${esc(f.sev)}">${esc(f.part)}: ${esc(f.desc)}${f.qty != null && f.unit ? ` <span class="muted">(${esc(f.qty)} ${esc(f.unit)})</span>` : ''}<div class="tags"><span class="badge">${esc(f.sev)}</span><span class="badge">${esc(f.urg)}</span>${f.contract ? '<span class="badge warn">contractor</span>' : ''}</div></div>`).join('') || '<div class="muted">No findings.</div>'}
    <h3>Plan</h3><div class="kv">
      <span>Suggested action</span><span>${esc(b.suggested_action)}</span>
      <span>Estimated cost</span><span>${cost}</span>
      <span>Buying path</span><span>${esc(PATHS[b.buying_path] || b.buying_path)}</span>
      <span>Earliest start</span><span>${esc(b.earliest_start || 'not scheduled')}</span>
      <span>Crew</span><span>${esc(b.crew || 'no crew assigned / no crew data')}</span></div>
    ${(b.contract_needed || (b.findings || []).some(f => f.contract)) ? '<h3>Contractor email draft</h3><div id="email-draft">Loading draft…</div>' : ''}
    <h3>Decision history</h3>${hist.map(h => `<div class="hist"><b>${esc(h.decision)}</b> by ${esc(h.who)} · ${esc(h.when)} · ${esc(h.source)}${h.edited ? `<div class="cite">edited: ${esc(h.edited)}</div>` : ''}${h.note ? `<div class="cite">note: ${esc(h.note)}</div>` : ''}</div>`).join('') || '<div class="muted">No decisions yet.</div>'}`;
  $('bar').hidden = false; closeEdit(); $('note').value = ''; setMsg('');
  if ($('email-draft')) fillDraft(b);
}

/* ----- decisions (written by the server through engine/decision_log.py) ----- */
const setMsg = (t, c) => { $('msg').textContent = t; $('msg').className = c || ''; };
let editing = false;
function openEdit() {
  const b = byKey[sel]; editing = true; $('editbox').hidden = false; $('bEdit').textContent = 'Save edit';
  $('editbox').innerHTML = `<label>Group</label><select id="e_group">${GROUPS.map(g => `<option value="${g}" ${g === b.group ? 'selected' : ''}>${GROUP_META[g].label}</option>`).join('')}</select>
    <label>Suggested action</label><input id="e_suggested_action" value="${esc(b.suggested_action)}">
    <label>Est. cost ($)</label><input id="e_est_cost" type="number" min="0" value="${b.est_cost ?? ''}" placeholder="no price yet">
    <label>Buying path</label><select id="e_buying_path">${Object.keys(PATHS).map(p => `<option value="${p}" ${p === b.buying_path ? 'selected' : ''}>${esc(PATHS[p])}</option>`).join('')}</select>
    <label>Earliest start</label><input id="e_earliest_start" type="date" value="${esc(b.earliest_start || '')}">
    <label>Crew</label><input id="e_crew" value="${esc(b.crew || '')}"><span></span><button type="button" id="eCancel">Cancel edit</button>`;
  $('eCancel').onclick = closeEdit;
}
function closeEdit() { editing = false; $('editbox').hidden = true; $('editbox').innerHTML = ''; $('bEdit').textContent = 'Edit'; }
function collectEdits() {
  const b = byKey[sel], o = {};
  const v = { group: $('e_group').value, suggested_action: $('e_suggested_action').value.trim(), est_cost: $('e_est_cost').value === '' ? null : Number($('e_est_cost').value),
    buying_path: $('e_buying_path').value, earliest_start: $('e_earliest_start').value || null, crew: $('e_crew').value.trim() || null };
  for (const k in v) if (String(v[k] ?? '') !== String(b[k] ?? '')) o[k] = v[k];
  return o;
}
async function decide(kind) {
  if (!sel) return;
  const who = askEngineer(false); if (!who) { setMsg('Enter your name first.', 'err'); return; }
  const note = $('note').value.trim();
  if (kind === 'Reject' && !note) { setMsg('Add a note: why reject?', 'err'); return; }
  let edited = null;
  if (kind === 'Edit') {
    if (!editing) { openEdit(); return; }
    edited = collectEdits(); if (!Object.keys(edited).length) { setMsg('Change at least one field to save an edit.', 'err'); return; }
  }
  try {
    const row = await j('/api/decision', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ who, bridge: sel, decision: kind, edited, note, email_draft: collectEmailDraft() }) });
    decisions[sel] = row; await loadHist(); renderList(); renderDetail(); setMsg(`${kind} recorded by ${row.who} at ${row.when}`, 'good');
  } catch (e) { setMsg('Error: ' + e.message, 'err'); }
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
const addMsg = (t, c) => { const d = document.createElement('div'); d.className = 'm ' + c; d.textContent = t; $('msgs').appendChild(d); $('msgs').scrollTop = 1e9; return d; };
$('cform').onsubmit = async ev => {
  ev.preventDefault(); const t = $('cq').value.trim(); if (!t) return; $('cq').value = ''; addMsg(t, 'u');
  const th = addMsg('thinking…', 'b');
  try { th.textContent = (await j('/api/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: t, context: context() }) })).answer; }
  catch (e) { th.textContent = 'Bot unavailable: ' + e.message; }
};


/* ----- Contractor email draft (deterministic Clerk template; hook in ui/server/email_draft.py) ----- */
function collectEmailDraft() {
  if (!$('em_subject')) return null;
  return { to: $('em_to').value.trim(), subject: $('em_subject').value.trim(), body: $('em_body').value };
}
const KIND_LABEL = {
  quote_under_10k: 'Under $10k: quote request to one contractor',
  rfq_10k_50k: '$10k to $50k: RFQ for a written quote against the written scope (3 firms)',
  ifb_over_50k: 'Over $50k: Invitation for Bids notice + courtesy email (not a direct solicitation)',
  quote_unknown_cost: 'Cost tier unknown: request a site visit and a quote',
};
async function fillDraft(b) {
  const box = $('email-draft'); if (!box) return;
  try {
    const d = await j('/api/draft/email/' + encodeURIComponent(b.structure_number));
    if (!d.show) { box.innerHTML = '<div class="muted">No contractor draft for this bridge.</div>'; return; }
    renderEmailForm(d);
  } catch (e) { box.innerHTML = '<div class="muted">Could not load the draft: ' + esc(e.message) + '</div>'; }
}
function renderEmailForm(d) {
  const box = $('email-draft'); if (!box) return;
  const selected = new Set(d.selected || []);
  const firms = (contractors || []).map(c => {
    const place = [c.city, c.state].filter(Boolean).join(', ');
    return `<label class="firm"><input type="checkbox" data-name="${esc(c.name)}" ${selected.has(c.name) ? 'checked' : ''}> ${esc(c.name)}${place ? ` <span class="muted">(${esc(place)})</span>` : ''}</label>`;
  }).join('');
  const note = d.source === 'clerk'
    ? 'Text supplied by the Clerk bot. You can still edit it before approving.'
    : d.source === 'decision_log'
      ? 'Showing the last saved draft. Use “Reset to template” to regenerate from the current shortlist.'
      : 'Deterministic Clerk template (no LLM). The real Clerk / Grok Bot can replace this text later. Nothing is sent until you approve; this page does not send email.';
  box.innerHTML = `<div class="cite">${esc(KIND_LABEL[d.kind] || d.kind)}</div>
    <div class="cite">${esc(note)}</div>
    <div class="firms">${firms}</div>
    <label class="f2">To</label>
    <input id="em_to" value="${esc(d.to || '')}" placeholder="${esc(d.to_placeholder || 'contractor email (from MassDOT prequal list)')}" autocomplete="off">
    <label class="f2">Subject</label>
    <input id="em_subject" value="${esc(d.subject || '')}">
    <label class="f2">Body</label>
    <textarea id="em_body" rows="18">${esc(d.body || '')}</textarea>
    <div class="ebtns">
      <button type="button" id="em_copy">Copy email</button>
      <a id="em_mail" class="btnlink">Open in mail app</a>
      <button type="button" id="em_reset">Reset to template</button>
    </div>
    <div class="cite" id="em_msg"></div>`;
  box.querySelectorAll('.firm input').forEach(cb => { cb.onchange = onFirmChange; });
  $('em_copy').onclick = copyEmail;
  $('em_reset').onclick = resetDraft;
  ['em_to', 'em_subject', 'em_body'].forEach(id => $(id).addEventListener('input', updateMailto));
  updateMailto();
}
function selectedFirmNames() { return [...document.querySelectorAll('#email-draft .firm input:checked')].map(i => i.dataset.name); }
async function onFirmChange() {
  if (!sel) return;
  try {
    const d = await j('/api/draft/email/' + encodeURIComponent(sel), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ selected: selectedFirmNames() }) });
    if (d.show) { $('em_subject').value = d.subject; $('em_body').value = d.body; if (!$('em_to').value) $('em_to').value = d.to || ''; updateMailto(); $('em_msg').textContent = 'Template updated for the new shortlist. Re-apply any body edits you still need.'; }
  } catch (e) { $('em_msg').textContent = e.message; }
}
async function resetDraft() {
  if (!sel) return;
  const names = selectedFirmNames();
  const d = names.length
    ? await j('/api/draft/email/' + encodeURIComponent(sel), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ selected: names }) })
    : await j('/api/draft/email/' + encodeURIComponent(sel) + '?reset=1');
  if (d.show) renderEmailForm(d);
}
function updateMailto() {
  const a = $('em_mail'); if (!a) return;
  const addrs = ($('em_to').value || '').split(/[,;]+/).map(s => s.trim()).filter(s => s.includes('@'));
  a.href = 'mailto:' + addrs.map(encodeURIComponent).join(',') + '?subject=' + encodeURIComponent($('em_subject').value || '') + '&body=' + encodeURIComponent($('em_body').value || '');
  a.title = addrs.length ? 'Opens your mail app with this draft' : 'No email addresses on file (To is a placeholder). Your mail app will open with the subject and body only.';
}
async function copyEmail() {
  const d = collectEmailDraft() || {};
  const text = `To: ${d.to || 'contractor email (from MassDOT prequal list)'}\nSubject: ${d.subject || ''}\n\n${d.body || ''}`;
  try { await navigator.clipboard.writeText(text); $('em_msg').textContent = 'Copied to clipboard.'; }
  catch { $('em_msg').textContent = 'Could not copy automatically; select the body and copy it manually.'; }
}

/* ----- boot ----- */
$('who').onclick = () => askEngineer(true);
$('search').oninput = e => { q = e.target.value; renderList(); updateCtx(); };
$('bApprove').onclick = () => decide('Approve');
$('bEdit').onclick = () => decide('Edit');
$('bReject').onclick = () => decide('Reject');
(async () => {
  BridgeMap.init('map', { onSelect: sn => select(sn, true) });
  cfg = await j('/api/config');
  $('modepill').textContent = 'bot: ' + cfg.mode + (cfg.mode === 'mock' ? ' (demo)' : '');
  contractors = (await j('/api/contractors').catch(() => ({ contractors: [] }))).contractors || [];
  const d = await j('/api/bridges');
  bridges = d.bridges; source = d.source; decisions = d.latest_decisions || {};
  byKey = Object.fromEntries(bridges.map(b => [b.structure_number, b]));
  $('sample-banner').hidden = source !== 'sample';
  $('mapnote').textContent = d.path;
  BridgeMap.setBridges(bridges); await loadHist(); renderAll(); BridgeMap.fitVisible();
  askEngineer(false);
  const p = new URLSearchParams(location.search).get('select'); const matches = bridges.filter(x => x.bdept === p || x.structure_number === p); const b = matches.find(x => x.structure_number === p) || matches.find(x => x.contract_needed || (x.findings || []).length) || matches[0]; if (b) select(b.structure_number);
})().catch(e => { document.body.insertAdjacentHTML('afterbegin', `<pre style="color:red;padding:10px">${esc(e.message)}</pre>`); });
