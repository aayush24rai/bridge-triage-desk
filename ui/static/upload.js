/* Drop-zone upload for inspection reports. POSTs raw PDF bytes to /api/intake, then
   polls GET /api/inbox/status until the Inspector entry is done or failed. */
(function () {
  const POLL_MS = 5000;
  const TIMEOUT_MS = 10 * 60 * 1000;
  const MAX_BYTES = 25 * 1024 * 1024;
  const $ = id => document.getElementById(id);

  function closeMenu() {
    const hdr = document.querySelector('header');
    if (hdr) hdr.classList.remove('menu-open');
    const btn = $('mMenu');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  function statusBox() {
    const box = $('upload-status');
    if (box) box.hidden = false;
    return box;
  }

  function addRow(name) {
    const box = statusBox();
    if (!box) return { set() {}, file: name };
    const el = document.createElement('div');
    el.className = 'u-row';
    el.innerHTML = `<div class="u-name"></div><div class="u-note"></div>`;
    el.querySelector('.u-name').textContent = name;
    box.prepend(el);
    const note = el.querySelector('.u-note');
    return {
      file: name,
      set(text, cls) {
        note.className = cls || 'u-note';
        note.textContent = text || '';
      },
    };
  }

  function errText(payload, fallback) {
    const d = payload && payload.detail;
    if (typeof d === 'string' && d) return d;
    if (Array.isArray(d) && d.length) return d.map(x => x.msg || JSON.stringify(x)).join('; ');
    return fallback || 'Upload failed';
  }

  async function readStatus() {
    const r = await fetch('/api/inbox/status');
    const t = await r.json().catch(() => []);
    return Array.isArray(t) ? t : [];
  }

  function inspectorIds(rows) {
    return new Set(rows.filter(e => e && e.kind === 'inspector').map(e => e.id));
  }

  function describeInspector(e) {
    const who = [e.bdept, e.date].filter(Boolean).join(', ');
    if (e.state === 'done') return who ? `Processed ${who}` : 'Inspector finished';
    if (e.state === 'failed') {
      const log = (e.log || e.note || e.trigger || '').toString().trim();
      return (who ? `Inspector failed on ${who}` : 'Inspector failed') + (log ? ': ' + log.slice(0, 400) : '');
    }
    return who ? `Inspector is reading ${who}…` : 'Inspector is reading…';
  }

  async function uploadFile(file, row) {
    if (file.size > MAX_BYTES) {
      row.set('That file is larger than 25 MB.', 'u-err');
      return null;
    }
    row.set('Uploading…', 'u-wait');
    const r = await fetch('/api/intake', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/pdf',
        'X-Filename': file.name || 'report.pdf',
      },
      body: file,
    });
    const payload = await r.json().catch(() => ({}));
    if (!r.ok) {
      row.set(errText(payload, 'Upload failed (' + r.status + ')'), 'u-err');
      return null;
    }
    const note = payload.note || 'Uploaded.';
    row.set(note, 'u-note');
    return payload;
  }

  async function pollInspectors(beforeIds, rows, expected) {
    rows.forEach(row => {
      if (!row._terminal) row.set('Inspector is reading…', 'u-wait');
    });
    const started = Date.now();
    const seen = new Map();
    let assigned = 0;

    function apply(entry) {
      const prev = seen.get(entry.id);
      if (prev && prev.state === entry.state && prev.log === entry.log) return;
      seen.set(entry.id, entry);
      let target = rows.find(x => x._entryId === entry.id);
      if (!target) {
        target = rows.find(x => !x._entryId) || rows[Math.min(assigned, rows.length - 1)];
        if (target && !target._entryId) {
          target._entryId = entry.id;
          assigned += 1;
        }
      }
      if (!target) return;
      const terminal = entry.state === 'done' || entry.state === 'failed';
      target.set(describeInspector(entry), entry.state === 'done' ? 'u-ok' : entry.state === 'failed' ? 'u-err' : 'u-wait');
      if (terminal) target._terminal = true;
    }

    while (Date.now() - started < TIMEOUT_MS) {
      await new Promise(r => setTimeout(r, POLL_MS));
      let list = [];
      try { list = await readStatus(); } catch { continue; }
      const fresh = list.filter(e => e && e.kind === 'inspector' && e.id && !beforeIds.has(e.id));
      fresh.forEach(apply);
      const terminals = [...seen.values()].filter(e => e.state === 'done' || e.state === 'failed');
      if (terminals.length >= expected && expected > 0) return terminals;
    }
    rows.forEach(row => {
      if (!row._terminal) {
        row.set('Still waiting for the Inspector. The report was saved; the list will update when it finishes. You can keep this page open or check again in a few minutes.', 'u-note');
      }
    });
    return [...seen.values()];
  }

  async function handleFiles(fileList) {
    const picked = [...(fileList || [])];
    if (!picked.length) return;
    const files = [];
    for (const f of picked) {
      const pdf = f.type === 'application/pdf' || f.type === 'application/x-pdf' || /\.pdf$/i.test(f.name || '');
      if (!pdf) addRow(f.name || 'file').set('That file is not a PDF.', 'u-err');
      else files.push(f);
    }
    if (!files.length) return;

    let snapshot = [];
    try { snapshot = await readStatus(); } catch { snapshot = []; }
    const beforeIds = inspectorIds(snapshot);

    const waiting = [];
    for (const file of files) {
      const row = addRow(file.name);
      try {
        const res = await uploadFile(file, row);
        if (res && res.status === 'sent_to_inspector') waiting.push(row);
      } catch (e) {
        row.set(e.message || 'Upload failed', 'u-err');
      }
    }
    if (!waiting.length) return;
    await pollInspectors(beforeIds, waiting, waiting.length);
    if (typeof window.reloadBridges === 'function') {
      try { await window.reloadBridges(); } catch { /* list refresh is best-effort */ }
    }
  }

  function bind() {
    const drop = $('drop');
    const link = $('addReportLink');
    if (!drop && !link) return;
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'application/pdf,.pdf';
    input.multiple = true;
    input.hidden = true;
    input.setAttribute('aria-hidden', 'true');
    document.body.appendChild(input);

    const pick = ev => {
      if (ev) ev.preventDefault();
      closeMenu();
      input.value = '';
      input.click();
    };
    input.addEventListener('change', () => handleFiles(input.files));
    if (drop) {
      drop.addEventListener('click', pick);
      drop.addEventListener('keydown', ev => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(ev); }
      });
      drop.addEventListener('dragenter', ev => { ev.preventDefault(); drop.classList.add('drag'); });
      drop.addEventListener('dragover', ev => { ev.preventDefault(); ev.dataTransfer.dropEffect = 'copy'; drop.classList.add('drag'); });
      drop.addEventListener('dragleave', ev => {
        if (!drop.contains(ev.relatedTarget)) drop.classList.remove('drag');
      });
      drop.addEventListener('drop', ev => {
        ev.preventDefault();
        drop.classList.remove('drag');
        handleFiles(ev.dataTransfer && ev.dataTransfer.files);
      });
    }
    if (link) link.addEventListener('click', pick);
    if (location.hash === '#upload') {
      history.replaceState(null, '', location.pathname + location.search);
      setTimeout(pick, 0);
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
})();
