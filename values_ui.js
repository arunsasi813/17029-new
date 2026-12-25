/* What LG, RAF, Short / Over, Paid Seat and EMD hold for the open documents and for their original and reissued tickets, for information:
   the columns beside the lines of the pool list, and the screen Compute registers. appearance.py adds this file after entry_ui.js, whose
   helpers it uses (window.kit). */
(function () {
  'use strict';
  const { node, count, some } = window.ui;
  const { button, line, field, input, work, saved, doc360, check, pager, tabs } = window.kit;
  const poolForm = el('pool-filter').elements, changes = () => window.rights?.level !== 'viewer';

  /* ---- the columns, as register_values.columns() names them: [[name above, [[key, heading, short heading], …]], …] ---- */
  const titles = groups => groups.flatMap(([, some]) => some.map(x => x[1]));
  const heads = groups => Object.fromEntries(groups.flatMap(([name, some]) => some.map(x => [x[1], [name, x[2]]])));
  /* Conjunction tickets, each of them with its Document 360. */
  const ticketsOf = x => x ? node('span', {}, ...x.split(', ').flatMap((t, i) => { const [, n, rest] = /^(\d+)(.*)$/.exec(t); return [i ? ', ' : '', button(n, () => doc360.onDoc(n), { class: 'line-link', title: 'Open Document 360' }), rest]; })) : '';
  const cells = { 'Conjunction ticket': ticketsOf };

  /* ---- beside the lines of the pool ---- */
  const LEAD = ['Subnominal', 'Document number', 'Currency', 'Entered value', 'Accounted AED'], ALWAYS = ['Original ticket', 'Account', 'Period', 'Line ID', 'Remarks'];
  const TAIL = ['Original ticket', 'Account', 'Entry', 'From other subnominals', 'Period', 'Line ID', 'Remarks', 'Comment', 'Notes', 'Sale / Refund', 'Branch', 'Invoice number', 'OF DOC', 'Status', 'OF GL Date', 'Next month', 'Next month coverage', 'Next month source'];
  let asked = 0;
  /* The pool list with these columns in it. Their values come a moment after the lines. */
  window.valuesTable = (headers, rows, groups, options) => {
    const at = n => headers.indexOf(n), names = titles(groups), tail = TAIL.filter(n => at(n) >= 0 && (ALWAYS.includes(n) || rows.some(r => r[at(n)]))), whole = new Map();
    const lines = rows.map(r => { const x = [...LEAD.map(n => r[at(n)]), ...names.map(() => ''), ...tail.map(n => r[at(n)])]; whole.set(x, r); return x; });
    const host = table([...LEAD, ...names, ...tail], lines, { ...options, pick: x => options.pick(whole.get(x)), wide: { hold: 2, heads: heads(groups) }, cells });
    if (rows.length) void fill(host, lines, groups);
    return host;
  };
  async function fill(host, lines, groups) {
    const mine = ++asked, keys = groups.flatMap(([, some]) => some.map(x => x[0]));
    host.dataset.wait = '';
    try {
      const got = await route('values-page', { lines: JSON.stringify(lines.map(x => [x[0], x[1], x[2]])) });
      if (mine !== asked) return;
      const shown = [...host.querySelectorAll('tbody tr')];
      got.rows.forEach((values, i) => keys.forEach((k, j) => { const x = lines[i][LEAD.length + j] = values[k] ?? '', td = shown[i]?.cells[LEAD.length + j]; if (x && td) k === 'next' ? td.replaceChildren(ticketsOf(x)) : asMoney(td, x); }));
      window.archiveNote(el('pool-info').closest('.pager'), got.note); host.fit();  // the note above it takes some room
    } catch (e) { host.append(node('p', { role: 'alert', text: `The registers could not be read. ${e.message}` })); }
    delete host.dataset.wait;
  }
  /* What the registers hold for one line, in words, for the screens that work on a single line. The paragraph fills itself. */
  const REGISTERS = [['lg', 'LG', 'AED'], ['raf', 'RAF', 'AED'], ['short', 'Short / Over', 'AED'], ['paid', 'Paid Seat', 'FC'], ['emd', 'EMD', 'FC']], COUPONS = ['c1', 'c2', 'c3', 'c4'];
  window.valuesOf = ({ sub, doc, ccy }) => {
    const p = node('p', { class: 'sub line-values', hidden: true });
    const side = (v, key, end) => { const by = key === 'emd' ? COUPONS.flatMap((c, i) => v[c + end] ? [`coupon ${i + 1} ${moneyText(v[c + end])}`] : []) : []; return v[key + end] ? [...by, (by.length ? 'total ' : '') + moneyText(v[key + end])].join(', ') : ''; };
    if (doc && window.may('pool.registers')) route('values-page', { lines: JSON.stringify([[sub, doc, ccy || '']]) }).then(r => {
      const v = r.rows[0], said = REGISTERS.flatMap(([key, name, c]) => { const a = side(v, key, ''), b = side(v, key, '_r'); return a || b ? [`${name} ${c}: ${[a && 'document ' + a, b && 'related ' + b].filter(Boolean).join('; ')}`] : []; });
      if (v.next) said.push(`Conjunction ticket ${v.next}: AED ${moneyText(v.next_aed)}${v.next_fc ? `, FC ${moneyText(v.next_fc)}` : ''}`);
      p.replaceChildren(node('strong', { text: 'In the registers: ' }), said.join(' · ')); p.hidden = !said.length;
    }, () => {});
    return p;
  };
  let own = false;  // whether the tick was set here
  const start = d => { if (!own && d) poolForm.registers.checked = !!d.registers; };
  document.addEventListener('rights', e => start(e.detail)); start(window.rights);
  poolForm.registers.onchange = () => { own = true; route('save-appearance', { registers: poolForm.registers.checked ? '1' : '0' }).catch(() => {}); loadLocal('pool', localPages.pool); };

  /* ---- the screen Compute registers: every open document ---- */
  let set = { subs: [], unread: 0 }, state = null, found = '', sought = '';  // the last computation, which of its documents are listed, and the ticket looked for
  const sub = input('sub', { list: 'sub-codes', placeholder: 'All subnominals' }), period = input('period', { type: 'month' }), first = check('first', 'Recalculate reissues first', true, 'Saves the original ticket of the open lines, as the screen Recalculate reissues does');
  const go = node('button', { class: 'primary', text: 'Compute' }), said = line(), results = node('div');
  const recalculates = () => changes() && window.may('pool.reissue');
  const shape = () => { first.hidden = !recalculates(); };
  async function compute() {
    const lack = [], step = text => ({ set textContent(t) { said.textContent = `${text}: ${t}`; } });
    go.disabled = true;
    try {
      if (set.unread && changes()) {
        const r = await poll((await route('emd-coupons', {})).id, said); set.unread = 0;
        if (r.lost.length) lack.push(`The coupons of ${r.lost.join(', ')} are not known, because the stored file could not be read.`);
      }
      const mine = sub.value.trim().toUpperCase(), subs = !recalculates() || !first.querySelector('input').checked ? [] : mine ? [mine] : set.subs;
      for (const [i, s] of subs.entries()) {
        const text = `Recalculating the reissues of ${s}${subs.length > 1 ? ` (${i + 1} of ${subs.length})` : ''}`; said.textContent = text;
        try { await poll((await route('ticket-recalculate', { sub: s, period: period.value })).id, step(text)); } catch (e) { lack.push(`The reissues of ${s} were not recalculated. ${e.message}`); }
      }
      state = await poll((await route('values-run', { sub: sub.value, period: period.value })).id, said);
      said.textContent = ''; doc.value = sought = ''; draw(lack);
    } catch (e) { said.textContent = e.message; } finally { go.disabled = false; }
  }
  const form = node('form', { class: 'panel', onsubmit: e => { e.preventDefault(); void compute(); } }, node('div', { class: 'forms' }, field('Subnominal', sub), field('Period', period), go), first, said);

  const doc = input('doc', { type: 'search', maxlength: '20', placeholder: 'Whole ticket number', 'aria-label': 'Ticket' }), listSaid = line(), grid = node('div'), turn = pager(p => listed(p)), info = line();
  const find = node('form', { class: 'tools', onsubmit: e => { e.preventDefault(); sought = doc.value.trim(); listed(0); } }, doc, node('button', { text: 'Find' }), button('All', () => { doc.value = sought = ''; listed(0); }, { 'aria-label': 'Show all documents again' }),
    button('Save to Excel', e => work(e.currentTarget, listSaid, 'values-export', { found, doc: sought }, saved(listSaid)), { 'data-part': 'files.save' }));
  function draw(lack) {
    const r = state, choice = [['', `All documents ${count(r.documents)}`], ...(r.held.length > 1 ? [['any', `In a register ${count(r.any)}`]] : []), ...r.held.map(x => [x.key, `${x.name} ${count(x.either)}`]), ...(r.pairs === null ? [] : [['next', `Conjunction ticket ${count(r.pairs)}`]]), ...(r.held.length ? [['none', `In none ${count(r.documents - r.any)}`]] : [])];
    const bar = tabs(choice, key => { found = key; return listed(0); });
    for (const x of r.held) bar.buttons[x.key].title = `${some(x.doc, 'document')} in ${x.name}` + (r.chains ? `, ${count(x.related)} by an original or reissued ticket` : '');
    info.textContent = `${some(r.documents, 'document')}, ${some(r.lines, 'open line')}, AED ${amount(r.aed)} at ${r.at}.` + (r.others ? ` ${some(r.others, 'open line has', 'open lines have')} no ticket number and ${r.others === 1 ? 'is' : 'are'} not here.` : '') + (r.empty.length ? ` Nothing is loaded for ${r.empty.join(', ')}.` : '');
    results.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: 'What the registers hold' }), info, ...lack.map(text => node('p', { class: 'sub', role: 'alert', text })), ...(r.documents ? [bar.bar, find, listSaid, grid, turn.box] : [])));
    window.archiveNote(info, r.note);
    if (r.documents) void bar.open(r.held.length > 1 ? 'any' : '');
  }
  function listed(page) {
    return work([], listSaid, 'values-list', { found, doc: sought, page, size: pageSize }, r => {
      const names = titles(r.groups);
      grid.replaceChildren(r.rows.length ? table([...r.headers, ...names], r.rows, { ...doc360, wide: { hold: 2, heads: heads(r.groups) }, cells }) : node('p', { text: sought ? `${sought} is not among these documents.` : 'No document.' }));
      turn.show(r); listSaid.textContent = r.total && r.total !== state.documents ? `${some(r.total, 'document')} with ${some(r.lines, 'line')}, AED ${amount(r.aed)}.` : '';
    });
  }
  el('registers-box').append(form, results, node('p', { class: 'sub', text: 'Document: the amounts of the ticket itself. Related: those of its original and reissued tickets together, without the ticket itself. LG, RAF and Short / Over are in AED, Paid Seat and EMD in FC as in their files, EMD by coupon. An EMD in another currency than the exception shows its currency. An empty cell: the register does not have the ticket. The same columns are in the Exception Pool with Show registers ticked, and in its download.' }));

  const others = window.toolOpen;
  window.toolOpen = id => {
    others(id); if (id !== 'pool-registers') return;
    if (!state) { sub.value = poolForm.sub.value.trim().toUpperCase(); if (/^\d{4}-\d{2}$/.test(poolForm.period.value.trim())) period.value = poolForm.period.value.trim(); }
    shape(); route('values-options', {}).then(r => { set = r; }, e => { said.textContent = e.message; });
  };
  /* After the reissues of a subnominal: this is the next step. */
  window.reissuesDone = (of, month) => {
    const next = el('reissue-next'); next.hidden = !window.may('pool.registers');
    next.onclick = () => { navigate('pool-registers'); sub.value = of; period.value = month || ''; first.querySelector('input').checked = false; void compute(); };
  };
})();
