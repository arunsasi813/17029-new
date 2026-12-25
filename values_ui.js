/* What LG, RAF, Short / Over, Paid Seat and EMD held for the open documents and for their original and reissued tickets when somebody computed
   it, for information: the columns to the right of the lines of the pool list, and the screen Compute registers. appearance.py adds this
   file after entry_ui.js, whose helpers it uses (window.kit). */
(function () {
  'use strict';
  const { node, count, some } = window.ui;
  const { button, line, field, input, options, work, saved, doc360, check, pager, tabs } = window.kit;
  const poolForm = el('pool-filter').elements, NEVER = 'Not computed';
  const when = at => { const [day, time] = at.split(' '); return new Date(day + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) + (time ? ', ' + time : ''); };

  /* ---- the columns, as register_values.columns() names them: [[name above, [[key, heading, short heading], …]], …] ---- */
  const titles = groups => groups.flatMap(([, some]) => some.map(x => x[1])), keysOf = groups => groups.flatMap(([, some]) => some.map(x => x[0]));
  const heads = groups => Object.fromEntries(groups.flatMap(([name, some]) => some.map(x => [x[1], [name, x[2]]])));
  /* The date of the computation comes last on the screen. */
  const ordered = groups => [...groups.slice(1), groups[0]];
  /* Conjunction tickets, each of them with its Document 360. */
  const ticketsOf = x => x ? node('span', {}, ...x.split(', ').flatMap((t, i) => { const [, n, rest] = /^(\d+)(.*)$/.exec(t); return [i ? ', ' : '', button(n, () => doc360.onDoc(n), { class: 'line-link', title: 'Open Document 360' }), rest]; })) : '';
  const dated = x => x === NEVER ? node('span', { class: 'never', text: x.toLowerCase() }) : x ? when(x) : '';
  const cells = { 'Conjunction ticket': ticketsOf, 'Registers computed': dated };
  /* When the values were computed, and what came after it. v: register_values.standing() */
  const standing = (v, by) => {
    if (!v.at) return 'Register values are not computed yet.';
    const news = [v.later && `${some(v.later, 'open line')} came later`, v.without && `${some(v.without, 'document')} not computed`, v.changed.length && `${v.changed.join(', ')} changed since`, v.none.length && `not yet for ${v.none.slice(0, 6).join(', ')}${v.none.length > 6 ? ` and ${v.none.length - 6} more` : ''}`].filter(Boolean);
    return `Registers computed ${v.since === v.at ? '' : when(v.since) + ' to '}${when(v.at)}` + (by ? ` by ${window.person(v.actor)}` : '') + (news.length ? `: ${news.join('; ')}.` : '.');
  };

  /* ---- to the right of the lines of the pool ---- */
  const OWN = [['Entered value', [['ccy', 'Line currency', 'Currency'], ['fc', 'Line FC', 'FC']]]], bar = el('pool-values');
  let asked = 0, moved = 0;  // the request that counts, and how far the list was scrolled
  /* What poolTable() adds for them: the headings, the start of their cells, and follow(), which fills the cells once they come into view. */
  window.registersBeside = (r, at) => {
    const groups = ordered(r.groups), all = [...OWN, ...groups], keys = keysOf(groups);
    return {
      headers: titles(all), start: x => [x[at.ccy], x[at.fc], ...keys.map(() => '')], cells, beside: { heads: heads(all), hold: ['Subnominal', 'Document number', 'Accounted AED'] },
      follow(host) {
        const lines = r.rows.map(x => [x[at.sub], x[at.doc], x[at.ccy]]), mine = ++asked, left = moved;
        const to = button('Registers', () => host.scrollTo({ left: host.scrollLeft > 0 ? 0 : first(), behavior: 'smooth' }), { class: 'to-values', title: 'Shows the register values, to the right of the lines' });
        const first = () => host.querySelector('thead tr:nth-child(2)>th').getBoundingClientRect().left - host.firstElementChild.getBoundingClientRect().left - (parseInt(host.style.getPropertyValue('--held')) || 0);
        bar.replaceChildren(...(r.rows.length ? [to] : []), node('span', { text: standing(r.values), title: r.values.at ? 'By ' + window.person(r.values.actor) : null }));
        if (!r.rows.length) return;
        let begun = false;
        const look = () => {
          moved = host.scrollLeft; to.textContent = moved > 0 ? 'Back to the lines' : 'Registers';
          if (moved > 0 && !begun) { begun = true; void fill(host, lines, keys, () => mine === asked); }
        };
        host.addEventListener('scroll', look, { passive: true });
        requestAnimationFrame(() => { host.sized(); if (left) { host.scrollLeft = left; look(); } });  // the next page is seen where this one was
      }
    };
  };
  async function fill(host, lines, keys, current) {
    host.dataset.wait = '';
    try {
      const got = await route('values-page', { lines: JSON.stringify(lines) }); if (!current()) return;
      [...host.querySelectorAll('tbody tr:not(.detail-expansion)')].forEach((tr, i) => {
        const tds = [...tr.querySelectorAll('td.more')].slice(OWN[0][1].length), values = got.rows[i];
        keys.forEach((k, j) => { const x = values[k] ?? ''; if (x) k === 'next' || k === 'at' ? tds[j].replaceChildren((k === 'at' ? dated : ticketsOf)(x)) : asMoney(tds[j], x); });
        if (values.at === NEVER) tds[0].replaceChildren(dated(NEVER));
      });
      host.sized();
    } catch (e) { if (current()) bar.lastChild.textContent = `The register values could not be read. ${e.message}`; }
    delete host.dataset.wait;
  }
  /* What the registers held for one line, in words, for the screens that work on a single line. The paragraph fills itself. */
  const REGISTERS = [['lg', 'LG', 'AED'], ['raf', 'RAF', 'AED'], ['short', 'Short / Over', 'AED'], ['paid', 'Paid Seat', 'FC'], ['emd', 'EMD', 'FC']], COUPONS = ['c1', 'c2', 'c3', 'c4'];
  window.valuesOf = ({ sub, doc, ccy }) => {
    const p = node('p', { class: 'sub line-values', hidden: true });
    const side = (v, key, end) => { const by = key === 'emd' ? COUPONS.flatMap((c, i) => v[c + end] ? [`coupon ${i + 1} ${moneyText(v[c + end])}`] : []) : []; return v[key + end] ? [...by, (by.length ? 'total ' : '') + moneyText(v[key + end])].join(', ') : ''; };
    if (doc && window.may('pool.registers')) route('values-page', { lines: JSON.stringify([[sub, doc, ccy || '']]) }).then(r => {
      const v = r.rows[0], said = REGISTERS.flatMap(([key, name, c]) => { const a = side(v, key, ''), b = side(v, key, '_r'); return a || b ? [`${name} ${c}: ${[a && 'document ' + a, b && 'related ' + b].filter(Boolean).join('; ')}`] : []; });
      if (v.next) said.push(`Conjunction ticket ${v.next}: AED ${moneyText(v.next_aed)}${v.next_fc ? `, FC ${moneyText(v.next_fc)}` : ''}`);
      p.replaceChildren(node('strong', { text: 'In the registers: ' }), said.join(' · '), said.length ? node('small', { text: ` (computed ${when(v.at)})` }) : ''); p.hidden = !said.length;
    }, () => {});
    return p;
  };

  /* ---- the screen Compute registers: every open document ---- */
  let set = { subs: [], unread: 0 }, found = null, sought = '', shown = null;  // which of the documents are listed, the ticket looked for, and the figures above them
  const sub = input('sub', { list: 'sub-codes', placeholder: 'All subnominals', onchange: () => show() }), period = input('period', { type: 'month', onchange: () => show() });
  const which = options(node('select', { name: 'new' }), [['', 'All open documents'], ['1', 'Only documents without values']]), first = check('first', 'Recalculate reissues first', true, 'Saves the original ticket of the open lines, as the screen Recalculate reissues does');
  const go = node('button', { class: 'primary', text: 'Compute' }), said = line(), results = node('div'), whichField = field('Compute', which);
  const computes = () => window.rights?.level !== 'viewer' && window.may('pool.compute'), recalculates = () => computes() && window.may('pool.reissue');
  const shape = () => { for (const x of [go, whichField]) x.hidden = !computes(); first.hidden = !recalculates(); };
  async function compute() {
    const reissues = () => { const all = JSON.parse(window.yearsFor?.('registers') || '{}'); return all.Reissue ? JSON.stringify({ Reissue: all.Reissue }) : ''; };
    const lack = [], step = text => ({ set textContent(t) { said.textContent = `${text}: ${t}`; } });
    go.disabled = true;
    try {
      if (set.unread) {
        const r = await poll((await route('emd-coupons', {})).id, said); set.unread = 0;
        if (r.lost.length) lack.push(`The coupons of ${r.lost.join(', ')} are not known, because the stored file could not be read.`);
      }
      const mine = sub.value.trim().toUpperCase(), subs = !recalculates() || !first.querySelector('input').checked ? [] : mine ? [mine] : set.subs;
      for (const [i, s] of subs.entries()) {
        const text = `Recalculating the reissues of ${s}${subs.length > 1 ? ` (${i + 1} of ${subs.length})` : ''}`; said.textContent = text;
        try { await poll((await route('ticket-recalculate', { sub: s, period: period.value, years: reissues() })).id, step(text)); } catch (e) { lack.push(`The reissues of ${s} were not recalculated. ${e.message}`); }
      }
      const r = await poll((await route('values-run', { sub: sub.value, period: period.value, new: which.value, years: window.yearsFor?.('registers') || '' })).id, said);
      said.textContent = (r.documents || !which.value ? `The values of ${some(r.documents, 'document')} are computed and kept.` : 'Every open document has values already.')
        + (r.others ? ` ${some(r.others, 'open line has', 'open lines have')} no ticket number and ${r.others === 1 ? 'is' : 'are'} not here.` : '') + (r.empty.length ? ` Nothing is loaded for ${r.empty.join(', ')}.` : '');
      doc.value = sought = ''; await show(lack);
    } catch (e) { said.textContent = e.message; } finally { go.disabled = false; }
  }
  const form = node('form', { class: 'panel', onsubmit: e => { e.preventDefault(); if (computes()) void compute(); } }, node('div', { class: 'forms' }, field('Subnominal', sub), field('Period', period), whichField, go), first, said);

  const doc = input('doc', { type: 'search', maxlength: '20', placeholder: 'Whole ticket number', 'aria-label': 'Ticket' }), listSaid = line(), grid = node('div'), turn = pager(p => listed(p)), info = line(), state = node('p', { class: 'sub' });
  const asks = () => ({ sub: sub.value, period: period.value, found: found || '', doc: sought });
  const find = node('form', { class: 'tools', onsubmit: e => { e.preventDefault(); sought = doc.value.trim(); listed(0); } }, doc, node('button', { text: 'Find' }), button('All', () => { doc.value = sought = ''; listed(0); }, { 'aria-label': 'Show all documents again' }),
    button('Save to Excel', e => work(e.currentTarget, listSaid, 'values-export', asks(), saved(listSaid)), { 'data-part': 'files.save' }));
  /* What is kept for the subnominal and month of the form. */
  let looked = 0;
  async function show(lack = []) {
    const mine = ++looked;
    try { const r = await route('values-summary', { sub: sub.value, period: period.value }); if (mine === looked) draw(r, lack); } catch (e) { if (mine === looked) { results.replaceChildren(); said.textContent = e.message; } }
  }
  function draw(r, lack) {
    shown = r;
    const choice = [['', `All documents ${count(r.documents)}`], ...(r.held.length > 1 ? [['any', `In a register ${count(r.any)}`]] : []), ...r.held.map(x => [x.key, `${x.name} ${count(x.either)}`]), ...(r.pairs === null ? [] : [['next', `Conjunction ticket ${count(r.pairs)}`]]), ...(r.held.length ? [['none', `In none ${count(r.documents - r.any)}`]] : [])];
    const bar = tabs(choice, key => { found = key; return listed(0); });
    for (const x of r.held) bar.buttons[x.key].title = `${some(x.doc, 'document')} in ${x.name}` + (r.chains ? `, ${count(x.related)} by an original or reissued ticket` : '');
    state.textContent = standing(r, true) + (r.at ? ' The values stay as they are until they are computed again.' : '');
    info.textContent = r.documents ? `${some(r.documents, 'document')} with ${some(r.lines, 'open line')}, AED ${amount(r.aed)} when they were computed.` : r.at ? 'No document of this choice has values.' : '';
    results.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: 'What the registers held' }), state, info, ...lack.map(text => node('p', { class: 'sub', role: 'alert', text })), ...(r.documents ? [bar.bar, find, listSaid, grid, turn.box] : [])));
    window.archiveNote(info, r.note);
    if (r.documents) void bar.open(found !== null && found in bar.buttons ? found : r.held.length > 1 ? 'any' : '');
  }
  function listed(page) {
    return work([], listSaid, 'values-list', { ...asks(), page, size: pageSize }, r => {
      const groups = ordered(r.groups), at = r.headers.length;
      grid.replaceChildren(r.rows.length ? table([...r.headers, ...titles(groups)], r.rows.map(x => [...x.slice(0, at), ...x.slice(at + 1), x[at]]), { ...doc360, wide: { hold: 2, heads: heads(groups) }, cells }) : node('p', { text: sought ? `${sought} is not among these documents.` : 'No document.' }));
      turn.show(r); listSaid.textContent = r.total && r.total !== shown.documents ? `${some(r.total, 'document')} with ${some(r.lines, 'line')}, AED ${amount(r.aed)}.` : '';
    });
  }
  el('registers-box').append(form, results, node('p', { class: 'sub', text: 'Document: the amounts of the ticket itself. Related: those of its original and reissued tickets together, without the ticket itself. LG, RAF and Short / Over are in AED, Paid Seat and EMD in FC as in their files, EMD by coupon. An EMD in another currency than the exception shows its currency. An empty cell: the register did not have the ticket. Everybody sees the same values, here, in the Exception Pool and in its download.' }));

  const others = window.toolOpen;
  window.toolOpen = id => {
    others(id); if (id !== 'pool-registers') return;
    if (!shown) { sub.value = poolForm.sub.value.trim().toUpperCase(); if (/^\d{4}-\d{2}$/.test(poolForm.period.value.trim())) period.value = poolForm.period.value.trim(); }
    shape(); route('values-options', {}).then(r => { set = r; }, e => { said.textContent = e.message; });
    if (!go.disabled) void show();
  };
  /* After the reissues of a subnominal: this is the next step. */
  window.reissuesDone = (of, month) => {
    const next = el('reissue-next'); next.hidden = !computes();
    next.onclick = () => { navigate('pool-registers'); sub.value = of; period.value = month || ''; which.value = ''; first.querySelector('input').checked = false; void compute(); };
  };
})();
