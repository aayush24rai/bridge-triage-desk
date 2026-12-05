/* Do now worklist: shown in the Review panel (and at the top of the List tab on a phone)
   when no bridge is selected. Uses live /api/bridges, /api/inbox/status and /api/replies data. */
(() => {
  const CAP = 5;
  const SEEN_KEY = 'triage.repliesSeen';
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const hasContractor = b => !!(b && (b.contract_needed || (b.findings || []).some(f => f.contract)));
  const decided = (decisions, sn) => {
    const d = decisions[sn];
    return !!(d && d.decision && d.decision !== 'Withdrawn');
  };

  let ctx = null;
  let repliesBy = {};      // bdept -> { replies, sample }
  let inbox = [];
  let repliesReady = false;
  let inboxReady = false;
  let expanded = { inspector: false };
  let pollTimer = null;
  let fetching = false;

  function etDate(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (!isNaN(d)) return d.toLocaleDateString('en-CA', { timeZone: 'America/New_York' });
    return String(iso).slice(0, 10);
  }
  function todayEt() {
    return new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' });
  }
  function loadSeen() {
    try { return new Set(JSON.parse(localStorage.getItem(SEEN_KEY) || '[]')); }
    catch { return new Set(); }
  }
  function saveSeen(set) {
    try { localStorage.setItem(SEEN_KEY, JSON.stringify([...set])); } catch {}
  }
  function replyKey(bdept, r) {
    return [bdept, r.firm || '', r.received || '', r.amount ?? ''].join('|');
  }
  function markBdeptSeen(bdept) {
    if (!bdept) return;
    const pack = repliesBy[bdept];
    if (!pack || !pack.replies) return;
    const seen = loadSeen();
    pack.replies.forEach(r => seen.add(replyKey(bdept, r)));
    saveSeen(seen);
    refresh(ctx);
  }
  function truncate(s, n) {
    s = String(s || '').replace(/\s+/g, ' ').trim();
    if (s.length <= n) return s;
    const cut = s.slice(0, n - 1);
    const sp = cut.lastIndexOf(' ');
    return (sp > n * 0.55 ? cut.slice(0, sp) : cut).replace(/[·,;:\s]+$/, '') + '…';
  }
  function shortReason(b) {
    const bits = [];
    const low = (typeof lowestRating === 'function') ? lowestRating(b) : b._low;
    if (low != null) bits.push('Rating ' + low);
    const st = (typeof nbiStatus === 'function') ? nbiStatus(b) : b._status;
    if (st === 'K') bits.push('Closed');
    if (st === 'E') bits.push('Temporary structure');
    const rank = { Immediate: 0, ASAP: 1, Prioritize: 2, Schedule: 3 };
    const fs = [...(b.findings || [])].sort((a, c) => (rank[a.urg] ?? 9) - (rank[c.urg] ?? 9));
    if (fs[0]) {
      const f = fs[0];
      const part = (f.part || '').replace(/^.*\/\s*/, '').replace(/^[\/\s]+/, '').replace(/^[0-9a-z]\.\s*/i, '');
      bits.push([f.urg, part].filter(Boolean).join(' · '));
    }
    if (!bits.length) bits.push((b.reasons || [])[0] || '');
    return truncate(bits.join(' · '), 72);
  }
  function money(v) {
    if (v == null || v === '') return '';
    const n = Number(v);
    if (!Number.isFinite(n)) return '';
    return '$' + n.toLocaleString('en-US', { maximumFractionDigits: 0 });
  }
  function joinAnd(parts) {
    if (parts.length <= 1) return parts[0] || '';
    if (parts.length === 2) return parts[0] + ' and ' + parts[1];
    return parts.slice(0, -1).join(', ') + ' and ' + parts[parts.length - 1];
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

  function findBridge(bdept) {
    if (!ctx) return null;
    const hits = (ctx.bridges || []).filter(b => b.bdept === bdept);
    if (!hits.length) return null;
    const score = b => (
      (b.group === 'act' || b.group === 'contract' || b.group === 'verify' || b.group === 'plan') ? 0 : 1
    );
    hits.sort((a, c) => score(a) - score(c));
    return hits[0];
  }

  function worklist(state) {
    const bridges = state.bridges || [];
    const decisions = state.decisions || {};
    const isHaz = typeof isSafetyHazard === 'function' ? isSafetyHazard : (() => false);

    const hazards = bridges.filter(b => isHaz(b) && !decided(decisions, b.structure_number));
    hazards.sort((a, c) => {
      const sa = (a._low != null ? a._low : 99) - (c._low != null ? c._low : 99);
      if (sa) return sa;
      return (a.bdept || '').localeCompare(c.bdept || '');
    });
    const hazIds = new Set(hazards.map(b => b.structure_number));
    const stOf = b => (typeof nbiStatus === 'function') ? nbiStatus(b) : b._status;
    const closed = hazards.filter(b => stOf(b) === 'K');
    const openHaz = hazards.filter(b => stOf(b) !== 'K');
    const hazDecided = bridges.filter(b => isHaz(b) && decided(decisions, b.structure_number)).length;

    const act = bridges.filter(b => b.group === 'act' && !decided(decisions, b.structure_number) && !hazIds.has(b.structure_number));
    const sev = b => {
      if (typeof isSafetyAlert === 'function' && isSafetyAlert(b)) return 0;
      const low = b._low;
      if (low != null && low <= 2) return 1;
      if (low != null && low <= 3) return 2;
      if ((b.findings || []).some(f => f.urg === 'Immediate')) return 3;
      return 4;
    };
    const startKey = b => b.earliest_start || '0000-00-00'; // missing start sorts first (needs attention now)
    act.sort((a, c) => sev(a) - sev(c) || startKey(a).localeCompare(startKey(c)) || (a.bdept || '').localeCompare(c.bdept || ''));

    const listed = new Set([...hazIds, ...act.map(b => b.structure_number)]);
    const verify = bridges.filter(b => (b.group === 'verify' || b.records_disagree) && !decided(decisions, b.structure_number) && !listed.has(b.structure_number));
    verify.sort((a, c) => (a.town || '').localeCompare(c.town || '') || (a.bdept || '').localeCompare(c.bdept || ''));

    const seen = loadSeen();
    const replyItems = [];
    if (repliesReady) {
      const seenBdept = new Set();
      for (const b of bridges) {
        if (!hasContractor(b) || seenBdept.has(b.bdept)) continue;
        if (!['act', 'contract', 'verify', 'plan'].includes(b.group)) continue;
        seenBdept.add(b.bdept);
        const pack = repliesBy[b.bdept];
        const rows = (pack && pack.replies) || [];
        const fresh = rows.filter(r => typeof r.amount === 'number' && !seen.has(replyKey(b.bdept, r)));
        if (!fresh.length) continue;
        replyItems.push({ bridge: b, fresh, sample: !!(pack && pack.sample) });
      }
      replyItems.sort((a, c) => {
        const ta = Math.max(...a.fresh.map(r => Date.parse(r.received) || 0));
        const tc = Math.max(...c.fresh.map(r => Date.parse(r.received) || 0));
        return tc - ta;
      });
    }

    const pending = [];
    if (inboxReady) {
      const rows = Array.isArray(inbox) ? inbox : [];
      const waiting = new Set(['processing', 'sent_to_inspector', 'saved_no_trigger']);
      for (const e of rows) {
        const st = e && e.state;
        if (!e || !waiting.has(st)) continue;
        if (e.kind !== 'inspector' && e.kind !== 'intake') continue;
        pending.push(e);
      }
      pending.sort((a, c) => String(c.received || '').localeCompare(String(a.received || '')));
    }

    const done = [];
    const today = todayEt();
    for (const b of bridges) {
      const d = decisions[b.structure_number];
      if (!d || !d.decision || d.decision === 'Withdrawn') continue;
      if (etDate(d.when) !== today) continue;
      done.push({ bridge: b, decision: d });
    }
    done.sort((a, c) => String(c.decision.when || '').localeCompare(String(a.decision.when || '')));

    return { hazards, openHaz, closed, hazDecided, act, verify, replyItems, pending, done, repliesReady, inboxReady };
  }

  function summaryText(w) {
    // Same sets as the sections below and the header chip (isSafetyHazard), so the numbers add up.
    const nHaz = w.hazards.length, nAct = w.act.length, nVer = w.verify.length;
    const nRep = w.replyItems.length, nPend = w.pending.length;
    const decisionBits = [];
    if (nHaz) {
      let h = plural(nHaz, 'safety hazard', 'safety hazards');
      if (w.closed.length) h += ` (${w.openHaz.length} open, ${w.closed.length} already closed)`;
      decisionBits.push(h);
    }
    if (nAct) decisionBits.push(plural(nAct, nHaz ? 'other Act now bridge' : 'Act now bridge', nHaz ? 'other Act now bridges' : 'Act now bridges'));
    if (nVer) decisionBits.push(plural(nVer, 'record to verify', 'records to verify'));
    if (decisionBits.length) {
      const verb = (nHaz + nAct + nVer) === 1 ? 'needs' : 'need';
      const dec = w.hazDecided ? ` ${plural(w.hazDecided, 'hazard is', 'hazards are')} already decided.` : '';
      return joinAnd(decisionBits) + ' ' + verb + ' a decision today.' + dec;
    }
    const other = [];
    if (nRep) other.push(plural(nRep, 'new contractor reply', 'new contractor replies'));
    if (nPend) other.push(plural(nPend, 'report waiting on the Inspector', 'reports waiting on the Inspector'));
    if (other.length) return joinAnd(other) + '.';
    if (!w.repliesReady || !w.inboxReady) return 'Checking for new replies and reports…';
    return 'Nothing urgent, all caught up';
  }

  function itemBtn(sn, line, action, extra) {
    const attrs = extra || '';
    return `<li><button type="button" class="today-item" data-sn="${esc(sn)}" ${attrs}>
      <span class="today-line">${line}</span>
      ${action ? `<span class="today-act">${esc(action)}</span>` : ''}
    </button></li>`;
  }

  function section(title, cls, items, total, action, lineFn, filter, extraAttrFn) {
    if (!total) return '';
    const shown = items;
    const more = (filter && total > CAP)
      ? `<button type="button" class="today-more" data-filter="${esc(filter)}">Show all ${total}</button>`
      : (filter === 'inspector' && total > CAP && !expanded.inspector)
        ? `<button type="button" class="today-more" data-expand="inspector">Show all ${total}</button>`
        : '';
    return `<section class="today-sec ${cls}">
      <h4>${esc(title)} <span class="cnt">${total}</span></h4>
      <ul>${shown.map(it => itemBtn(it.sn, lineFn(it), action, extraAttrFn ? extraAttrFn(it) : '')).join('')}</ul>
      ${more}
    </section>`;
  }

  function compactHtml(w) {
    const caught = !w.hazards.length && !w.act.length && !w.verify.length && !w.replyItems.length && !w.pending.length && w.repliesReady && w.inboxReady;
    const jumps = [];
    if (w.hazards.length) jumps.push({ filter: 'safety', label: 'Safety hazards', n: w.hazards.length, cls: 'today-jump-haz' });
    if (w.act.length) jumps.push({ filter: 'review', label: 'Act now', n: w.act.length, cls: '' });
    if (w.verify.length) jumps.push({ filter: 'review', label: 'Records disagree', n: w.verify.length, cls: '' });
    if (w.replyItems.length) jumps.push({ filter: 'review', label: 'New contractor replies', n: w.replyItems.length, cls: '' });
    if (w.pending.length) jumps.push({ filter: 'review', label: 'Waiting on the Inspector', n: w.pending.length, cls: '' });
    const top = w.hazards.slice(0, 3).map(b => ({ sn: b.structure_number, b, action: 'View' }));
    const jumpHtml = jumps.length ? `<div class="today-jumps">${jumps.map(j =>
      `<button type="button" class="today-jump ${j.cls}" data-filter="${esc(j.filter)}">${esc(j.label)} <b>${j.n}</b></button>`
    ).join('')}</div>` : '';
    const topHtml = top.length ? `<ul class="today-top">${top.map(it => itemBtn(it.sn,
      `<b>${esc(it.b.bdept)}</b> ${esc(it.b.town)}: ${esc(shortReason(it.b))}`, 'View')).join('')}</ul>` : '';
    const more = caught ? '' : `<button type="button" class="today-more" data-filter="review">See full list</button>`;
    return `<div class="today-box today-compact">
      <h3 class="today-title">Do now</h3>
      <p class="${caught ? 'today-sum today-ok' : 'today-sum'}">${esc(summaryText(w))}</p>
      ${jumpHtml}${topHtml}${more}
    </div>`;
  }

  function html(w, compact) {
    if (compact) return compactHtml(w);
    const caught = !w.hazards.length && !w.act.length && !w.verify.length && !w.replyItems.length && !w.pending.length && w.repliesReady && w.inboxReady;
    const sumCls = caught ? 'today-sum today-ok' : 'today-sum';
    const hazItems = w.openHaz.slice(0, CAP).map(b => ({ sn: b.structure_number, b }));
    const closedItems = w.closed.slice(0, CAP).map(b => ({ sn: b.structure_number, b }));
    const actItems = w.act.slice(0, CAP).map(b => ({ sn: b.structure_number, b }));
    const verItems = w.verify.slice(0, CAP).map(b => ({ sn: b.structure_number, b }));
    const repItems = w.replyItems.slice(0, CAP).map(it => ({ sn: it.bridge.structure_number, ...it }));
    const pendSrc = expanded.inspector ? w.pending : w.pending.slice(0, CAP);
    const pendItems = pendSrc.map(e => {
      const b = findBridge(e.bdept);
      return { sn: b ? b.structure_number : '', entry: e, b };
    });

    const hazHtml = section('Safety hazards', 'today-haz', hazItems, w.openHaz.length, 'View',
      it => `<b>${esc(it.b.bdept)}</b> ${esc(it.b.town)}: ${esc(shortReason(it.b))}`, 'safety')
      + section('Closed: confirm closure', 'today-closed', closedItems, w.closed.length, 'View',
      it => `<b>${esc(it.b.bdept)}</b> ${esc(it.b.town)}: ${esc(shortReason(it.b).replace(/(^| · )Closed(?= · |$)/, '$1').replace(/^ · | · $/g, ''))}`, 'safety');
    const actHtml = section('Act now', 'today-actsec', actItems, w.act.length, 'Review & decide',
      it => `<b>${esc(it.b.bdept)}</b> ${esc(it.b.town)}: ${esc(shortReason(it.b))}`, 'act');
    const verHtml = section('Records disagree', 'today-ver', verItems, w.verify.length, 'Check records',
      it => `<b>${esc(it.b.bdept)}</b> ${esc(it.b.town)}: ${esc(shortReason(it.b) || 'Newest report differs from the NBI record')}`, 'verify');

    let repHtml = '';
    if (w.replyItems.length) {
      repHtml = section('New contractor replies', 'today-rep', repItems, w.replyItems.length, 'Review replies', it => {
        const n = it.fresh.length;
        let bit;
        if (n === 1) {
          const r = it.fresh[0];
          bit = (r.firm || 'Reply') + (money(r.amount) ? ' · ' + money(r.amount) : '');
        } else bit = n + ' new quotes';
        if (it.sample) bit += ' (sample)';
        return `<b>${esc(it.bridge.bdept)}</b> ${esc(it.bridge.town)}: ${esc(bit)}`;
      }, 'replies', () => 'data-section="rfp"');
    }

    let pendHtml = '';
    if (w.pending.length) {
      const shown = pendItems;
      const total = w.pending.length;
      const more = (total > CAP && !expanded.inspector)
        ? `<button type="button" class="today-more" data-expand="inspector">Show all ${total}</button>`
        : '';
      pendHtml = `<section class="today-sec today-pend">
        <h4>Waiting on the Inspector <span class="cnt">${total}</span></h4>
        <ul>${shown.map(it => {
          const e = it.entry;
          const label = e.bdept || e.file || e.id || 'Report';
          const town = it.b ? ' ' + it.b.town : '';
          const st = (e.state === 'processing' || e.state === 'sent_to_inspector')
            ? 'Inspector is reading…'
            : 'Waiting on the Inspector';
          const action = it.sn ? 'View' : '';
          const dis = it.sn ? '' : 'disabled';
          return itemBtn(it.sn, `<b>${esc(label)}</b>${esc(town)}: ${esc(st)}`, action, dis);
        }).join('')}</ul>
        ${more}
      </section>`;
    }

    let doneHtml = '';
    if (w.done.length) {
      doneHtml = `<details class="today-done">
        <summary>Already decided today <span class="cnt">${w.done.length}</span></summary>
        <ul>${w.done.map(it => {
          const who = it.decision.who ? ' · ' + it.decision.who : '';
          return itemBtn(it.bridge.structure_number,
            `<b>${esc(it.bridge.bdept)}</b> ${esc(it.bridge.town)}: ${esc(it.decision.decision)}${esc(who)}`,
            'View');
        }).join('')}</ul>
      </details>`;
    }

    return `<div class="today-box">
      <h3 class="today-title">Do now</h3>
      <p class="${sumCls}">${esc(summaryText(w))}</p>
      ${hazHtml}${actHtml}${verHtml}${repHtml}${pendHtml}${doneHtml}
    </div>`;
  }

  function bindRoot(root) {
    if (!root || root.dataset.todayBound) return;
    root.dataset.todayBound = '1';
    root.addEventListener('click', ev => {
      const jump = ev.target.closest('.today-jump, .today-more');
      const more = jump;
      if (more) {
        ev.preventDefault();
        const exp = more.dataset.expand;
        if (exp) { expanded[exp] = true; refresh(ctx); return; }
        const kind = more.dataset.filter;
        if (kind === 'review') { if (ctx && ctx.showReview) ctx.showReview(); return; }
        if (kind && ctx && ctx.filter) ctx.filter(kind);
        return;
      }
      const btn = ev.target.closest('.today-item');
      if (!btn || btn.disabled || !btn.dataset.sn) return;
      ev.preventDefault();
      const sn = btn.dataset.sn;
      const section = btn.dataset.section;
      if (section === 'rfp') {
        const b = (ctx.bridges || []).find(x => x.structure_number === sn);
        if (b) markBdeptSeen(b.bdept);
      }
      if (ctx && ctx.open) ctx.open(sn, section ? { section } : {});
    });
  }

  function ensureListSlot() {
    let slot = $('today-list-slot');
    if (slot) return slot;
    const left = $('left');
    const list = $('list');
    if (!left || !list) return null;
    slot = document.createElement('div');
    slot.id = 'today-list-slot';
    slot.setAttribute('hidden', '');
    left.insertBefore(slot, list);
    bindRoot(slot);
    return slot;
  }

  function paint(root, w, visible, compact) {
    if (!root) return;
    if (!visible) {
      root.hidden = true;
      root.innerHTML = '';
      return;
    }
    root.hidden = false;
    root.innerHTML = html(w, compact);
  }

  function refresh(state) {
    if (state) ctx = state;
    if (!ctx) return;
    const w = worklist(ctx);
    const empty = !ctx.sel;
    const detail = $('detail');
    if (detail) {
      bindRoot(detail);
      if (empty) paint(detail, w, true, false);
    }
    const slot = ensureListSlot();
    if (slot) {
      const onPhone = !!(ctx.isMobile);
      paint(slot, w, empty && onPhone, true);
    }
    armPoll(empty);
  }

  async function loadInbox() {
    try {
      const r = await fetch('/api/inbox/status');
      inbox = r.ok ? await r.json() : [];
      if (!Array.isArray(inbox)) inbox = [];
    } catch { inbox = []; }
    inboxReady = true;
  }

  async function loadReplies(bridges) {
    const bdepts = [];
    const seen = new Set();
    for (const b of bridges || []) {
      if (!hasContractor(b) || seen.has(b.bdept)) continue;
      if (!['act', 'contract', 'verify', 'plan'].includes(b.group)) continue;
      seen.add(b.bdept);
      bdepts.push(b.bdept);
    }
    const next = {};
    const chunk = 8;
    for (let i = 0; i < bdepts.length; i += chunk) {
      await Promise.all(bdepts.slice(i, i + chunk).map(async id => {
        try {
          const r = await fetch('/api/replies/' + encodeURIComponent(id));
          if (!r.ok) return;
          const d = await r.json();
          next[id] = { replies: d.replies || [], sample: !!d.sample };
        } catch {}
      }));
    }
    repliesBy = next;
    repliesReady = true;
  }

  async function loadExtras() {
    if (fetching || !ctx) return;
    fetching = true;
    try {
      await Promise.all([loadInbox(), loadReplies(ctx.bridges)]);
    } finally { fetching = false; }
    refresh(ctx);
  }

  function armPoll(on) {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    if (!on) return;
    pollTimer = setInterval(() => { loadExtras(); }, 15000);
  }

  // When the engineer opens a bridge's RFP replies, those quotes are no longer "new".
  if (typeof fillReplies === 'function') {
    const orig = fillReplies;
    window.fillReplies = async function (b, opts) {
      const out = await orig(b, opts);
      if (b && b.bdept) {
        // Re-read that one file so keys match, then mark seen without collapsing the detail view.
        fetch('/api/replies/' + encodeURIComponent(b.bdept)).then(r => r.ok ? r.json() : null).then(d => {
          if (!d) return;
          repliesBy[b.bdept] = { replies: d.replies || [], sample: !!d.sample };
          const seen = loadSeen();
          (d.replies || []).forEach(row => seen.add(replyKey(b.bdept, row)));
          saveSeen(seen);
        }).catch(() => {});
      }
      return out;
    };
  }

  window.Today = {
    refresh(state) {
      refresh(state);
      if (state && !repliesReady && !fetching) loadExtras();
      else if (state && !inboxReady && !fetching) loadExtras();
    },
    markSeen: markBdeptSeen,
  };
})();
