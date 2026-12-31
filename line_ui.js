/* The screen New lines (new_lines.py): open lines that total zero, entered on the screen or pasted from Excel. appearance.py adds this file after
   limit_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work, ask, doc360, cents, plain } = window.kit;
  const COLS = [['doc', 'Document'], ['inv', 'Invoice'], ['ccy', 'Currency'], ['fc', 'Entered value'], ['aed', 'AED'], ['tag', 'Sale / Refund'], ['comment', 'Comment'], ['remarks', 'Final remark'], ['notes', 'Notes'], ['order', 'Order code']], TAGS = [['', 'Blank'], ['Sale', 'Sale'], ['Refund', 'Refund'], ['Others', 'Others']];
  const form = node('form', { class: 'panel' }), sub = input('sub', { list: 'sub-codes', required: true, placeholder: 'M164' }), period = input('period', { type: 'month' }), branch = node('select', { name: 'branch' }), reason = input('reason', { required: true, maxlength: '500', placeholder: 'e.g. moved to the right ticket' });
  const rows = node('tbody'), left = node('strong'), said = line(), go = node('button', { class: 'primary', text: 'Add the lines' }), list = node('div'), listSaid = line();
  function add(v = {}) {
    const cells = COLS.map(([k, label]) => {
      const x = k === 'tag' ? options(node('select', {}), TAGS, v[k] ? v[k][0].toUpperCase() + v[k].slice(1).toLowerCase() : '') : input(k, { value: v[k] || '', spellcheck: 'false', maxlength: ['comment', 'notes'].includes(k) ? '2000' : '200', inputmode: k === 'fc' || k === 'aed' ? 'decimal' : null, placeholder: k === 'ccy' ? 'AED' : null, list: k === 'remarks' ? 'mi-remarks' : null });
      x.dataset.k = k; x.setAttribute('aria-label', label); x.addEventListener('input', tally); return node('td', { class: k === 'fc' || k === 'aed' ? 'amount' : null }, x);
    });
    const tr = node('tr', {}, ...cells, node('td', {}, button('×', () => { tr.remove(); tally(); }, { class: 'close-x', 'aria-label': 'Remove this line' }))); rows.append(tr); return tr;
  }
  const get = () => [...rows.rows].map(tr => Object.fromEntries([...tr.querySelectorAll('[data-k]')].map(x => [x.dataset.k, x.value.trim()]))), filled = r => COLS.some(([k]) => k !== 'tag' && r[k]);
  function tally() {
    const list = get().filter(filled), bad = list.some(r => cents(r.aed) === null || (!r.doc && !r.inv)), net = list.reduce((n, r) => n + (cents(r.aed) ?? 0n), 0n), plus = list.reduce((n, r) => { const v = cents(r.aed) ?? 0n; return v > 0n ? n + v : n; }, 0n);
    left.textContent = net === 0n && plus ? `The lines total 0.00: AED ${amount(plain(plus))} is moved.` : `Net AED ${amount(plain(net))}. The lines have to total 0.00.`; left.dataset.tone = net === 0n && plus ? 'good' : 'wait'; go.disabled = net !== 0n || !plus || bad || list.length < 2;
  }
  const balance = button('Add the opposite line', () => { const net = get().reduce((n, r) => n + (cents(r.aed) ?? 0n), 0n), last = get().filter(filled).pop() || {}; if (!net) return; const empty = [...rows.rows].find((tr, i) => !filled(get()[i])); empty?.remove(); add({ ccy: 'AED', aed: plain(-net), tag: last.tag }).querySelector('input').focus(); tally(); }, { title: 'A line with the amount that brings the total to 0.00' });
  const area = node('textarea', { rows: '4', spellcheck: 'false', 'aria-label': 'Cells copied from Excel', placeholder: 'Document\tAED\nor the columns above in their order' });
  function paste() {
    const lines = area.value.split(/\r?\n/).filter(t => t.trim()).map(t => t.split('\t').map(x => x.trim())); let order = null;
    if (lines.length && !lines[0].some(x => cents(x) !== null && /\d/.test(x))) { const heads = lines.shift().map(h => h.toLowerCase()); order = heads.map(h => COLS.find(([k, l]) => l.toLowerCase() === h || k === h)?.[0] || (/aed|amount/.test(h) ? 'aed' : /ticket|document/.test(h) ? 'doc' : /remark/.test(h) ? 'remarks' : null)); }
    if (!lines.length) return; order ||= lines[0].length === 2 ? ['doc', 'aed'] : lines[0].length === 3 ? ['doc', 'inv', 'aed'] : COLS.map(c => c[0]);
    for (const tr of [...rows.rows]) if (!filled(Object.fromEntries([...tr.querySelectorAll('[data-k]')].map(x => [x.dataset.k, x.value.trim()])))) tr.remove();
    for (const cells of lines.slice(0, 2000)) add(Object.fromEntries(order.map((k, i) => [k, cells[i] || '']).filter(([k]) => k))); area.value = ''; tally(); said.textContent = `${some(Math.min(lines.length, 2000), 'line')} pasted.`;
  }
  function fresh() { rows.replaceChildren(); add(); add(); reason.value = ''; tally(); }
  form.onsubmit = e => {
    e.preventDefault(); work(go, said, 'new-lines-add', { sub: sub.value, period: period.value, branch: branch.value, reason: reason.value, rows: JSON.stringify(get().filter(filled)) }, async r => {
      fresh(); await draw(); said.replaceChildren(`${some(r.count, 'line is', 'lines are')} in the Exception Pool of ${r.sub}, ${month(r.period)}: AED ${amount(r.moved)} moved, total 0.00. `, button('Match them in Manual Reco', () => window.manualShow(r.sub, {})));
    });
  };
  async function draw() {
    try {
      const r = await route('new-lines', {}); if (!branch.options.length) options(branch, r.branches.map(b => [b, b])); listSaid.textContent = '';
      list.replaceChildren(r.rows.length ? table(r.headers, r.rows.map(x => x.map((v, i) => i === 6 ? window.person(v) : i === 0 ? when(v) : i === 2 ? month(v) : v)), { primary: r.headers, actionsWidth: 190, actions: row => {
        const i = r.rows.findIndex((x, n) => when(x[0]) === row[0] && x[1] === row[1] && x[5] === row[5] && x[4] === row[4]); return i < 0 ? [] : [button('See the lines', () => window.manualShow(r.rows[i][1], { uid: r.lines[i][0] })), r.live[i] && may() ? button('Take back', () => ask('Take the lines back', `${some(r.rows[i][3], 'line')} of ${r.rows[i][1]} ${r.rows[i][3] === 1 ? 'leaves' : 'leave'} the Exception Pool. The total does not change.`, [field('Reason', input('reason', { required: true, maxlength: '500' }))], 'Take them back', q => ['new-lines-undo', { set: r.ids[i], reason: q.reason }, async x => { await draw(); listSaid.textContent = `${some(x.count, 'line')} taken back.`; }], true)) : null].filter(Boolean);
      } }) : node('p', { class: 'sub', text: 'No lines were added this way yet.' }));
    } catch (e) { listSaid.textContent = e.message; }
  }
  const may = () => window.rights?.level !== 'viewer' && window.may('pool.new') && !document.documentElement.dataset.year;
  form.append(node('div', { class: 'forms' }, field('Subnominal', sub), field('Month (blank: the last released)', period), field('Source', branch), field('Reason', reason)),
    node('div', { class: 'table-wrap' }, node('table', { class: 'keep split-table new-table' }, node('thead', {}, node('tr', {}, ...COLS.map(([k, l]) => node('th', { scope: 'col', class: k === 'fc' || k === 'aed' ? 'amount' : null, text: l })), node('th', { 'aria-label': 'Remove' }))), rows)),
    node('div', { class: 'pager' }, button('Add a line', () => { add().querySelector('input').focus(); tally(); }), balance, left), node('details', {}, node('summary', { text: 'Paste the lines from Excel' }), area, node('div', { class: 'pager' }, button('Use the pasted cells', paste))), node('div', { class: 'pager' }, go), said);
  el('new-lines-box').append(form, node('h2', { text: 'Added before' }), list, listSaid); fresh();
  const before = window.toolOpen; window.toolOpen = id => { before?.(id); if (id === 'pool-new') { form.hidden = !may(); if (!sub.value) sub.value = el('pool-filter').elements.sub.value.trim(); void draw(); route('accounts-lists', {}).then(r => el('mi-remarks').replaceChildren(...r.remarks.map(t => new Option(t))), () => { }); } };
})();
