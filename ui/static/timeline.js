/* Expected timeline for the selected bridge. Assumptions live in ASSUMPTIONS only
   and must be labeled "assumed" in the UI. Mirrors ui/server/timeline.py. */
(function (global) {
  const ASSUMPTIONS = {
    reply_under_10k_business_days: 3,
    reply_quotes_calendar_days: 14,
    reply_sealed_calendar_days: 90,
    reply_unknown_calendar_days: 60,
    award_business_days: 5,
    award_sealed_calendar_days: 30,
    work_days_under_10k: [5, 10],
    work_days_quotes: [30, 90],
    work_days_sealed: [90, 180],
    work_days_unknown: [90, 180],
    work_days_crew: [5, 15],
    work_days_emergency: [3, 10],
    work_days_deck: [10, 21],
    work_days_structural: [28, 56],
    reinspect_calendar_days: 30,
    routine_inspect_months: 24,
    noreport_inspect_calendar_days: 90,
  };

  const BAND_UNDER = 'under_10k';
  const BAND_QUOTES = 'quotes';
  const BAND_SEALED = 'sealed';
  const BAND_CREW = 'crew';
  const BAND_UNKNOWN = 'unknown';

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function parseISO(s) {
    if (!s) return null;
    const m = String(s).slice(0, 10).match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!m) return null;
    return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  }
  function iso(d) {
    if (!d) return null;
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }
  function todayDate() {
    // America/New_York calendar date, even if the machine clock is in another zone.
    const parts = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date());
    const g = k => Number(parts.find(p => p.type === k).value);
    return new Date(g('year'), g('month') - 1, g('day'));
  }
  function addBusinessDays(start, n) {
    const d = new Date(start.getTime());
    let added = 0;
    while (added < n) {
      d.setDate(d.getDate() + 1);
      const dow = d.getDay();
      if (dow !== 0 && dow !== 6) added++;
    }
    return d;
  }
  function addCalendarDays(start, n) {
    const d = new Date(start.getTime());
    d.setDate(d.getDate() + n);
    return d;
  }
  function addMonths(start, months) {
    const y = start.getFullYear() + Math.floor((start.getMonth() + months) / 12);
    const m = (start.getMonth() + months) % 12;
    const last = new Date(y, m + 1, 0).getDate();
    return new Date(y, m, Math.min(start.getDate(), last));
  }
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function formatDate(d) {
    if (!d) return '';
    return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${d.getFullYear()}`;
  }
  function formatRange(a, b) {
    if (!a || !b) return '';
    if (iso(a) === iso(b)) return formatDate(a);
    if (a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth())
      return `${MONTHS[a.getMonth()]} ${a.getDate()}–${b.getDate()}, ${a.getFullYear()}`;
    if (a.getFullYear() === b.getFullYear())
      return `${MONTHS[a.getMonth()]} ${a.getDate()}–${MONTHS[b.getMonth()]} ${b.getDate()}, ${b.getFullYear()}`;
    return `${formatDate(a)}–${formatDate(b)}`;
  }
  function formatLong(d) {
    if (!d) return '';
    const long = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
    return `${long[d.getMonth()]} ${d.getDate()}, ${d.getFullYear()}`;
  }

  function hireBand(b) {
    const raw = String((b && b.buying_path) || 'unknown').trim();
    const cost = b && b.est_cost;
    const codes = {
      under_10k_sound_business_practices: BAND_UNDER,
      '10k_50k_three_written_quotes': BAND_QUOTES,
      over_50k_advertised_sealed_bid: BAND_SEALED,
      unknown: BAND_UNKNOWN,
      'crew work (no procurement)': BAND_CREW,
    };
    if (codes[raw] && codes[raw] !== BAND_UNKNOWN) return codes[raw];
    const low = raw.toLowerCase();
    if (/crew work/i.test(low)) return BAND_CREW;
    if (raw.startsWith('< $10,000') || /under \$10,000|under \$10k/i.test(low)) return BAND_UNDER;
    if (raw.startsWith('$10,000-$50,000') || raw.startsWith('$10,000–$50,000') || /written scope|three written|3 written/i.test(low)) return BAND_QUOTES;
    if (raw.startsWith('> $50,000') || /sealed bid/i.test(low)) return BAND_SEALED;
    if (cost != null && cost !== '') {
      const v = Number(cost);
      if (!Number.isNaN(v)) {
        if (v < 10000) return BAND_UNDER;
        if (v <= 50000) return BAND_QUOTES;
        return BAND_SEALED;
      }
    }
    return BAND_UNKNOWN;
  }

  function replyWindow(band) {
    const a = ASSUMPTIONS;
    if (band === BAND_UNDER) {
      return {
        days: a.reply_under_10k_business_days, unit: 'business',
        label: a.reply_under_10k_business_days + ' business days',
        tip: 'Assumed reply window for a direct purchase under $10k: ' + a.reply_under_10k_business_days +
          ' weekdays (Saturdays and Sundays skipped; holidays are not excluded). This is a planning assumption, not a date from the bridge record.',
      };
    }
    if (band === BAND_SEALED) {
      return {
        days: a.reply_sealed_calendar_days, unit: 'calendar',
        label: 'est. ' + a.reply_sealed_calendar_days + ' calendar days (~3 months)',
        tip: 'Estimated window to advertise and bid a public sealed bid: about 3 months (' + a.reply_sealed_calendar_days +
          ' calendar days) after the invitation is treated as going out today. The official Invitation for Bids may set a later due date. This is an estimate, not a date from the bridge record.',
      };
    }
    const days = band === BAND_QUOTES ? a.reply_quotes_calendar_days : a.reply_unknown_calendar_days;
    const why = band === BAND_QUOTES
      ? 'Estimated reply window for three written quotes ($10k–$50k), including the typical two-week notice: '
      : 'Hiring path is not priced yet, so the timeline uses an estimated weeks-to-months window: ';
    return {
      days, unit: 'calendar', label: 'est. ' + days + ' calendar days',
      tip: why + days + ' calendar days after the request goes out today. This is an estimate, not a date from the bridge record.',
    };
  }

  function repliesDue(b, today) {
    const band = hireBand(b);
    const win = replyWindow(band === BAND_CREW ? BAND_UNKNOWN : band);
    return win.unit === 'business' ? addBusinessDays(today, win.days) : addCalendarDays(today, win.days);
  }
  function awardDate(b, replies) {
    const band = hireBand(b);
    if (band === BAND_SEALED || band === BAND_UNKNOWN) return addCalendarDays(replies, ASSUMPTIONS.award_sealed_calendar_days);
    return addBusinessDays(replies, ASSUMPTIONS.award_business_days);
  }
  function planningCost(b) {
    if (b && b.est_cost != null && b.est_cost !== '') {
      const v = Number(b.est_cost);
      if (!Number.isNaN(v)) return { cost: v, src: 'the engine cost estimate' };
    }
    if (b && b.nbi_imp_cost != null && b.nbi_imp_cost !== '') {
      const v = Number(b.nbi_imp_cost);
      if (!Number.isNaN(v)) return { cost: v, src: 'the NBI total improvement cost (Item 96), a planning figure, not a bid price' };
    }
    return { cost: null, src: null };
  }
  function costWorkDays(cost) {
    if (cost == null) return [90, 180];
    if (cost < 10000) return [5, 15];
    if (cost <= 50000) return [30, 90];
    if (cost < 1000000) return [90, 180];
    if (cost < 5000000) return [180, 365];
    return [365, 730];
  }

  function workType(b) {
    const findings = (b && b.findings) || [];
    if (!findings.length) return null;
    const text = findings.map(f => [f.part, f.desc, f.urg, f.sev].join(' ')).join(' ').toLowerCase();
    const urgent = findings.some(f => f.urg === 'Immediate' || String(f.sev || '').toLowerCase() === 'critical');
    if (urgent && /scour|undermin|emergency|washout|make safe/.test(text)) return 'emergency';
    if (/girder|beam|abutment|pier|pedestal|bearing|substructure|superstructure|culvert|diaphragm|breastwall|wingwall|steel/.test(text)) return 'structural';
    if (/wearing|joint|deck|railing|curb|overlay/.test(text)) return 'deck';
    return null;
  }

  function workDuration(b) {
    const band = hireBand(b);
    let kind = workType(b);
    const a = ASSUMPTIONS;
    let lo, hi, label;
    // Today's make-safe step already covers the emergency action; the later
    // work-done window is for the lasting repair, not the same-day make-safe.
    if (kind === 'emergency' && isSafetyOrAct(b)) {
      const rest = (b.findings || []).filter(f => {
        const urgent = f.urg === 'Immediate' || String(f.sev || '').toLowerCase() === 'critical';
        const text = ((f.part || '') + ' ' + (f.desc || '')).toLowerCase();
        return !(urgent && /scour|undermin|emergency|washout|make safe/.test(text));
      });
      kind = workType({ findings: rest }) || 'structural';
    }
    if (kind === 'emergency') { [lo, hi] = a.work_days_emergency; label = 'emergency / make-safe work'; }
    else if (kind === 'structural') { [lo, hi] = a.work_days_structural; label = 'structural repair'; }
    else if (kind === 'deck') { [lo, hi] = a.work_days_deck; label = 'deck, joint, or wearing-surface work'; }
    else if (band === BAND_UNDER) { [lo, hi] = a.work_days_under_10k; label = 'direct-purchase cost band (under $10k)'; }
    else if (band === BAND_QUOTES) { [lo, hi] = a.work_days_quotes; label = '$10k–$50k cost band'; }
    else if (band === BAND_SEALED) { [lo, hi] = a.work_days_sealed; label = 'sealed-bid cost band (over $50k)'; }
    else if (band === BAND_CREW) { [lo, hi] = a.work_days_crew; label = 'in-house or crew work'; }
    else { [lo, hi] = a.work_days_unknown; label = 'unpriced work (planning range: months, not weeks)'; }
    if (kind !== 'emergency') {
      const { cost, src } = planningCost(b);
      const [sLo, sHi] = costWorkDays(cost);
      if (cost != null) {
        if (sLo > lo || sHi > hi) {
          lo = Math.max(lo, sLo); hi = Math.max(hi, sHi);
          label = label + ', scaled from ' + src;
        }
      } else if (band === BAND_SEALED || band === BAND_UNKNOWN) {
        lo = Math.max(lo, 90); hi = Math.max(hi, 180);
      }
    }
    return {
      lo, hi, kind, label,
      tip: 'Estimated work duration for ' + label + ': ' + lo + '–' + hi + ' calendar days after work starts. This is a planning range (weeks to months, scaled roughly by cost when one is known), not a scheduled date from the bridge record. The RFP also asks the contractor to confirm a duration estimate.',
    };
  }

  function lastInspection(b) {
    for (const src of [(b && b.report_ratings), (b && b.nbi_ratings)]) {
      if (src && src.date) {
        const d = parseISO(src.date);
        if (d) return d;
      }
    }
    return null;
  }

  function winterApplies(b) {
    const crew = String((b && b.crew) || '');
    const inHouse = crew && !/CONTRACTOR/i.test(crew);
    const start = (b && b.earliest_start) || '';
    if (inHouse && start >= '2027-04-01') return true;
    if (!inHouse) return false;
    return ((b && b.findings) || []).some(f => {
      const part = f.part || '';
      return /Deck|Wearing|Joints|Joint/.test(part);
    });
  }

  function isSafetyOrAct(b) {
    if ((b && b.group) === 'act') return true;
    if (b && b._safety) return true;
    const findings = (b && b.findings) || [];
    if (findings.some(f => f.urg === 'Immediate' && (f.sev || '') !== 'Minor')) return true;
    for (const src of [(b && b.report_ratings), (b && b.nbi_ratings)]) {
      if (!src) continue;
      for (const k of ['deck', 'super', 'sub']) if (typeof src[k] === 'number' && src[k] <= 2) return true;
    }
    const reasons = ((b && b.reasons) || []).join(' ');
    if (/Item 41=K|Item 41=E|bridge is closed/i.test(reasons)) return true;
    return false;
  }

  function needsWorkTimeline(b) {
    const g = (b && b.group) || '';
    if (g === 'none' || g === 'noreport') return false;
    if (g === 'act' || g === 'contract') return true;
    if (b && b.contract_needed) return true;
    if (((b && b.findings) || []).some(f => f.contract)) return true;
    const band = hireBand(b);
    if (band === BAND_UNDER || band === BAND_QUOTES || band === BAND_SEALED || band === BAND_CREW) return true;
    if ((b && b.earliest_start) || (b && b.est_cost != null && b.est_cost !== '')) return true;
    return false;
  }

  function tipBtn(text) {
    if (!text) return '';
    return `<button type="button" class="info-tip" aria-label="Why this date"><span class="info-q">?</span><span class="info-pop">${esc(text)}</span></button>`;
  }

  function stepDateValue(step) {
    if (step.when) return step.when;
    if (step.when_range && step.when_range[0]) return step.when_range[0];
    return null;
  }

  function build(b, today) {
    today = today || todayDate();
    if (!needsWorkTimeline(b)) {
      const last = lastInspection(b);
      let months = ASSUMPTIONS.routine_inspect_months;
      let tip = 'Assumed routine inspection cycle: ' + months + ' months, the standard NBI interval. This is a planning date, not a scheduled date from the bridge record.';
      const flags = ((b && b.flags) || []).join(' ');
      if (/12-month|12 month/i.test(flags)) {
        months = 12;
        tip = 'The record recommends a 12-month inspection interval. The date is still a target for planning; the district bridge engineer decides the interval.';
      }
      let nxt, nxtTip = tip;
      if ((b && b.group) === 'noreport' && !last) {
        nxt = addCalendarDays(today, ASSUMPTIONS.noreport_inspect_calendar_days);
        nxtTip = 'No inspection report is on file. Assumed target to get an inspection: ' + ASSUMPTIONS.noreport_inspect_calendar_days + ' calendar days from today. This is a planning assumption, not a scheduled date from the record.';
      } else if (last) {
        nxt = addMonths(last, months);
      } else {
        nxt = addMonths(today, months);
        nxtTip = 'No last-inspection date is on the record. ' + tip;
      }
      return { mode: 'monitor', today, last, next: nxt, nextTip: nxtTip, nextAssumed: true };
    }

    const band = hireBand(b);
    const steps = [];
    if (isSafetyOrAct(b)) {
      steps.push({
        id: 'make_safe', title: 'Interim action', when: null, when_label: 'within days', assumed: false,
        note: 'Temporary measure, separate from the permanent repair',
        tip: 'For Act-now bridges and safety hazards, the first step is a temporary make-safe or a site visit, expected within days. This is not the permanent repair date.',
      });
    }
    if ((b && b.group) === 'verify') {
      steps.push({
        id: 'confirm', title: 'Confirm ratings and update the record', when: iso(today), assumed: false,
        note: 'Today',
        tip: 'Records disagree, so confirm the newest ratings and update the NBI record before acting on a number.',
      });
    }

    let replies = null, award = null;
    if (band !== BAND_CREW) {
      const win = replyWindow(band);
      replies = repliesDue(b, today);
      award = awardDate(b, replies);
      steps.push({
        id: 'rfp',
        title: band === BAND_SEALED ? 'Invitation for Bids advertised' : 'RFP sent',
        when: iso(today), assumed: true,
        note: 'est. today, if the request goes out today',
        tip: 'Planning date: the request or invitation is treated as going out today. The date is an estimate.',
      });
      steps.push({
        id: 'replies', title: 'Replies due', when: iso(replies), assumed: true,
        note: win.label, tip: win.tip,
      });
      steps.push({
        id: 'award', title: 'Award', when: iso(award), assumed: true,
        note: (band === BAND_SEALED || band === BAND_UNKNOWN)
          ? ('est. ' + ASSUMPTIONS.award_sealed_calendar_days + ' calendar days after replies are due')
          : ('est. ' + ASSUMPTIONS.award_business_days + ' business days after replies are due'),
        tip: 'Estimated award window after replies or bids are due. Advertised sealed bids typically take about a month to award, not a few days. This is an estimate, not a date from the bridge record.',
      });
    }

    const recordedStart = parseISO(b && b.earliest_start);
    let start = recordedStart;
    let startAssumed = false;
    const startTips = [];
    if (recordedStart) {
      startTips.push('Recorded earliest start is ' + formatDate(recordedStart) + ' (contractor or crew availability' +
        (winterApplies(b) ? ', including the winter restriction on in-house deck, joint, or wearing-surface work' : '') +
        '). This is availability, not a safety clearance.');
    }
    if (award && recordedStart && recordedStart < award) {
      start = award;
      startTips.push('Award is later (' + formatDate(award) + '), so work cannot start before the award date. The date shown is the later of the recorded earliest start and the assumed award date.');
    } else if (award && !recordedStart) {
      start = award;
      startAssumed = true;
      startTips.push('No earliest start is on the bridge record, so the timeline uses the assumed award date. This is a planning assumption, not a scheduled date.');
    } else if (!recordedStart && !award) {
      start = null;
      startAssumed = true;
      startTips.push('No earliest start is on the bridge record and there is no award step, so a start date cannot be scheduled.');
    }
    let startNote = '';
    if (recordedStart && start && iso(start) === iso(recordedStart)) startNote = 'From the bridge record';
    else if (start && award && iso(start) === iso(award) && recordedStart && recordedStart < award) startNote = 'After award';
    steps.push({
      id: 'start', title: 'Work starts', when: iso(start), assumed: startAssumed,
      note: startNote, tip: startTips.join(' ') || 'Start date is not scheduled.',
    });

    const dur = workDuration(b);
    const doneLo = start ? addCalendarDays(start, dur.lo) : null;
    const doneHi = start ? addCalendarDays(start, dur.hi) : null;
    steps.push({
      id: 'done', title: 'Work done', when: null,
      when_range: doneLo ? [iso(doneLo), iso(doneHi)] : null,
      assumed: true, note: dur.lo + '–' + dur.hi + ' calendar days', tip: dur.tip,
    });
    const reLo = doneLo ? addCalendarDays(doneLo, ASSUMPTIONS.reinspect_calendar_days) : null;
    const reHi = doneHi ? addCalendarDays(doneHi, ASSUMPTIONS.reinspect_calendar_days) : null;
    steps.push({
      id: 'reinspect', title: 'Re-inspection', when: null,
      when_range: reLo ? [iso(reLo), iso(reHi)] : null,
      assumed: true,
      note: ASSUMPTIONS.reinspect_calendar_days + ' calendar days after work is done',
      tip: 'Assumed re-inspection ' + ASSUMPTIONS.reinspect_calendar_days + ' calendar days after the work-done window. The engine has no re-inspection date, so this is a planning range, not a date from the record.',
    });
    return { mode: 'work', today, band, replies, award, start, steps };
  }

  function rfpRequestParagraph(b, today) {
    today = today || todayDate();
    const due = repliesDue(b, today);
    const dueLong = formatLong(due);
    const lanes = 'In your reply, confirm whether you can do the work with travel lanes kept open. If not, tell us what closure you would need: a single lane with flagging, nights or weekends only, or a full closure. Also confirm your earliest start date and an estimated duration for the work.';
    if (hireBand(b) === BAND_SEALED) {
      return 'This is not a request for a bid. If you are able to, please still let this office know quickly, by ' + dueLong +
        ', whether the work can be done with travel lanes kept open, and if not, what closure you would need (a single lane with flagging, nights or weekends only, or a full closure), plus your earliest start and a duration estimate. Official bids must still be submitted only through the public Invitation for Bids.';
    }
    return 'Please reply quickly, by ' + dueLong + '. ' + lanes;
  }

  function stateFor(step, today) {
    const v = stepDateValue(step);
    if (!v) return 'upcoming';
    const t = iso(today);
    if (v < t) return 'done';
    if (v === t) return 'now';
    return 'upcoming';
  }

  function stepHtml(step, today) {
    const st = stateFor(step, today);
    let whenTxt = step.when_label || '—';
    if (step.when_range && step.when_range[0]) {
      whenTxt = formatRange(parseISO(step.when_range[0]), parseISO(step.when_range[1]));
    } else if (step.when) {
      whenTxt = formatDate(parseISO(step.when));
    }
    if (step.assumed && whenTxt && whenTxt !== '—' && !/^est\.?\s/i.test(whenTxt)) whenTxt = 'est. ' + whenTxt;
    const assumed = step.assumed
      ? `<span class="tl-assumed">est.</span>${tipBtn(step.tip)}`
      : (step.tip ? tipBtn(step.tip) : '');
    const note = step.note ? `<div class="tl-note">${esc(step.note)}</div>` : '';
    return `<li class="tl-step is-${st}">
      <div class="tl-rail" aria-hidden="true"><span class="tl-dot"></span></div>
      <div class="tl-main">
        <div class="tl-top"><span class="tl-title">${esc(step.title)}</span><span class="tl-when">${esc(whenTxt)}${assumed}</span></div>
        ${note}
      </div>
    </li>`;
  }

  function html(b) {
    if (!b) return '';
    const tl = build(b);
    if (tl.mode === 'monitor') {
      const lastTxt = tl.last ? formatDate(tl.last) : ((b.group === 'noreport') ? 'No report on file' : 'Not on the record');
      const nextTxt = tl.next ? formatDate(tl.next) : '—';
      const lastAssumed = tl.last ? '' : '';
      return `<section class="timeline" aria-label="Expected timeline">
        <h3>Expected timeline</h3>
        <ol class="tl-steps">
          <li class="tl-step is-done">
            <div class="tl-rail" aria-hidden="true"><span class="tl-dot"></span></div>
            <div class="tl-main">
              <div class="tl-top"><span class="tl-title">Last inspection</span><span class="tl-when">${esc(lastTxt)}${lastAssumed}</span></div>
            </div>
          </li>
          <li class="tl-step is-upcoming">
            <div class="tl-rail" aria-hidden="true"><span class="tl-dot"></span></div>
            <div class="tl-main">
              <div class="tl-top"><span class="tl-title">Next inspection</span><span class="tl-when">${esc(nextTxt)}<span class="tl-assumed">assumed</span>${tipBtn(tl.nextTip)}</span></div>
            </div>
          </li>
        </ol>
        <p class="tl-foot">Procurement and construction dates are estimates (advertise and bid take weeks to months; permanent work is months, scaled roughly by cost). Dates labeled est. use the rules behind each (?).</p>
      </section>`;
    }
    const items = tl.steps.map(s => stepHtml(s, tl.today)).join('');
    return `<section class="timeline" aria-label="Expected timeline">
      <h3>Expected timeline</h3>
      <ol class="tl-steps">${items}</ol>
      <p class="tl-foot">Procurement and construction dates are estimates (advertise and bid take weeks to months; permanent work is months, scaled roughly by cost). Dates labeled est. use the rules behind each (?).</p>
    </section>`;
  }

  global.Timeline = {
    ASSUMPTIONS, hireBand, build, html, repliesDue, rfpRequestParagraph, formatDate, formatLong, todayDate, isSafetyOrAct,
  };
})(window);
