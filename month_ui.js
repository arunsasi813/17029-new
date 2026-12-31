/* What goes by the month: which subnominals have to be reconciled first (reco_month.py), from which day the CCD and SLP files of a month are
   final (closing_day.py), and all lines of a range of months (month_lines.py). appearance.py adds this file after reco_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month } = window.ui;
  const { button, line, field, input, options, work } = window.kit;
  const root = document.documentElement, names = list => list.length > 4 ? `${list.slice(0, 3).join(', ')} and ${list.length - 3} more` : list.length > 1 ? `${list.slice(0, -1).join(', ')} and ${list.at(-1)}` : list[0];
  const dayText = d => new Date(d + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

  /* ---- 1. reconcile first ---- */
  const note = node('div', { id: 'reco-note', class: 'year-note', role: 'status', hidden: true }); el('year-note').after(note);
  /* It stays on the Overview's list of what waits, also after Later. */
  function toDo() {
    const box = el('home-todo'); if (!box) return; box.querySelector('#todo-reco')?.remove(); if (!rows.length) return window.todoCount();
    if (!box.querySelector('ul.todo')) box.replaceChildren(node('ul', { class: 'todo' }));
    box.querySelector('ul.todo').prepend(node('li', { id: 'todo-reco', 'data-tone': 'bad' }, node('span', { text: `New exceptions wait for the reconciliation by document: ${told(rows)}.` }), button('Reconcile', () => toReco(rows[0])))); window.todoCount();
  }
  const others = window.homeTodo; window.homeTodo = r => { others(r); toDo(); };
  let rows = [], looked = 0; const all = (how = '?') => root.dataset.tab === 'dash' ? how + 'whole=1' : '';  // the Dashboard is about both sides
  const told = some_ => { const by = {}; for (const r of some_) (by[r.month] ||= []).push(r.sub); return Object.entries(by).map(([m, subs]) => `${month(m)} for ${names(subs)}`).join(', '); };
  const documents = some_ => some(some_.reduce((n, r) => n + r.ready, 0), 'document');
  /* To the Reconciliation screen, with the subnominal and by document. */
  function toReco(r) { if (r.side !== root.dataset.side || root.dataset.tab === 'dash') return window.openTab(r.side, { page: 'reco', sub: r.sub }); navigate('reco'); choose(r.sub); }
  function choose(sub) {
    const f = el('reco-form'); if (!sub || !f) return;
    f.elements.sub.value = sub; f.elements.sub.dispatchEvent(new Event('change', { bubbles: true })); f.elements.basis.value = 'document'; f.elements.basis.dispatchEvent(new Event('change', { bubbles: true }));
  }
  function draw(later) {
    note.hidden = !rows.length || later || !el('page-reco').hidden; if (note.hidden) return;
    note.replaceChildren(node('span', {}, node('strong', { text: 'Reconcile first. ' }), `New exceptions were added to the Exception Pool: ${told(rows)}. ${documents(rows)} already net to 0.00. Run the reconciliation by document before anything else.`),
      node('span', { class: 'pager' }, button(`Reconcile ${rows[0].sub}`, () => toReco(rows[0]), { class: 'primary' }), button('Later', async () => { note.hidden = true; await call('reco-due?later=1' + all('&')).catch(() => {}); })));
  }
  async function look(now) {
    if (!now && Date.now() - looked < 4000) return; looked = Date.now();
    try { const r = await call('reco-due' + all()); rows = r.rows; draw(r.later); toDo(); } catch (e) { rows = []; note.hidden = true; }
  }
  /* Runs that work on the open lines ask first, once for each subnominal and month. */
  const RUNS = { 'compute-start': 'the computations', 'values-run': 'the computation of the registers', 'next-tag': 'the next month tagging', 'ticket-recalculate': 'the reissues', generate: 'the generation', 'entry-generate': 'the entry', 'manual-commit': 'the manual reconciliation', 'manual-suggest': 'the suggestions', 'auto-remarks-save': 'the final remarks', 'tag-apply': 'the accounts', 'reco-check': 'this reconciliation', 'reco-generate': 'this reconciliation' };
  window.beforeRun = async (op, q) => {
    if (!(op in RUNS) || op.startsWith('reco-') && (q.basis || 'document') === 'document') return;
    let found; try { found = await call('reco-due' + all()); } catch (e) { return; }
    const asked = String(q.subs || q.sub || q.about || '').split(/[\s,;]+/).map(s => s.toUpperCase()).filter(Boolean), exclude = q.mode === 'exclude' || q.scope_mode === 'exclude';
    const first = found.rows.filter(r => !r.passed && (!asked.length || exclude || asked.includes(r.sub) || asked.includes(r.sub.slice(1)))); if (!first.length) return;
    const how = await question(first, RUNS[op]);
    if (how === 'on') { await call('reco-due?' + new URLSearchParams({ pass: first.map(r => `${r.sub} ${r.month}`).join(',') })); return; }
    if (how === 'reco') setTimeout(() => toReco(first[0]), 0);
    throw Error(how === 'reco' ? 'Not started: the reconciliation by document comes first.' : 'Not started.');
  };
  const question = (first, what) => new Promise(done => {
    let how = ''; const pick = x => () => { how = x; d.close(); };
    const d = node('dialog', { class: 'form-dialog', 'aria-label': 'Reconcile first?', onclose: () => { d.remove(); done(how); } }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: 'Reconcile first?' }))),
      node('div', { class: 'dialog-body' }, node('p', { text: `New exceptions were added: ${told(first)}. No reconciliation by document has run since, and ${documents(first)} already net to 0.00.` }), node('p', { text: `If you go on without it, ${what} will still include lines that clear each other.` })),
      node('div', { class: 'dialog-foot' }, button('Cancel', pick('')), button('Go on without', pick('on')), button('Go to Reconciliation', pick('reco'), { class: 'primary' })));
    document.body.append(d); d.showModal(); d.querySelector('.primary').focus();
  });
  const ended = window.jobEnded; window.jobEnded = id => { ended?.(id); setTimeout(() => look(true), 300); };

  /* ---- 2. the closing day of a month ---- */
  let closing = null;
  const finalDay = m => { if (closing.months[m]) return closing.months[m]; const [y, n] = m.split('-').map(Number); return `${n === 12 ? y + 1 : y}-${String(n % 12 + 1).padStart(2, '0')}-${String(closing.day).padStart(2, '0')}`; };
  window.closingLook = async () => { try { closing = await route('closing-day', {}); } catch (e) { closing = null; } return closing; };
  /* What to say on a CCD or SLP file of a month that is not closed yet, '' otherwise. */
  window.closingSays = (role, months) => {
    if (!closing || !['CCD', 'SLP'].includes(role)) return '';
    const open = String(months || '').split(',').map(s => s.trim()).filter(m => /^20\d\d-(0[1-9]|1[0-2])$/.test(m) && closing.today < finalDay(m)); if (!open.length) return '';
    return `${month(open[0])} is final from ${dayText(finalDay(open[0]))}. Before that the file counts as interim only.`;
  };
  const upload = el('upload'), early = node('p', { class: 'confirm', id: 'upload-early', role: 'status', hidden: true }); upload.querySelector('button:not([type=button])').before(early);
  const warn = () => { const f = upload.elements, text = f.kind.value === 'official' ? window.closingSays(f.role.value, f.period.value) : ''; early.hidden = !text; early.textContent = text; };
  window.uploadShown = async () => { await window.closingLook(); warn(); };
  upload.addEventListener('input', warn); upload.addEventListener('change', warn); el('upload-one').addEventListener('toggle', async () => { await window.closingLook(); warn(); });

  const said = line(), monthSaid = line(), history = node('div'), dates = node('div');
  const dayForm = node('form', { 'data-write': '' }, node('div', { class: 'forms' }, field('Final from day of the next month', input('value', { type: 'number', min: '1', max: '28', required: true })), field('Reason', input('reason', { required: true, maxlength: '500' })), node('button', { text: 'Save day' })));
  const oneForm = node('form', { 'data-write': '' }, node('div', { class: 'forms' }, field('Month', input('month', { type: 'month', required: true })), field('Final from', input('value', { type: 'date' })), field('Reason', input('reason', { required: true, maxlength: '500' })), node('button', { text: 'Save date' })));
  el('gap-limit-panel').after(node('div', { class: 'close-panel', id: 'closing-panel' }, node('h2', { text: 'Closing day of a month' }), node('p', { text: 'From this day of the next month the CCD and SLP files of a month are final. A file loaded earlier is registered as interim, with a warning: it is used for the next month tagging, and for a generation only when that is allowed there.' }), dayForm, said,
    node('h3', { text: 'Another date for one month' }), node('p', { class: 'sub', text: 'For a month that closes earlier or later. Leave the date empty to go back to the day above.' }), oneForm, monthSaid, dates, node('details', {}, node('summary', { text: 'Change history' }), history)));
  function drawClosing(r) {
    closing = r; dayForm.elements.value.value = r.day; const own = Object.entries(r.months);
    dates.replaceChildren(own.length ? table(['Month', 'Final from'], own.map(([m, d]) => [month(m), dayText(d)])) : '');
    history.replaceChildren(r.history.length ? table(['For', 'Final from', 'By', 'When (UTC)', 'Reason'], r.history.map(([m, v, who, at, why]) => [m ? month(m) : 'Every month', !v ? 'The usual day' : m ? dayText(v) : `Day ${v}`, window.person(who), at, why])) : node('p', { class: 'sub', text: `Not changed yet: day ${r.default}.` }));
  }
  for (const [f, s] of [[dayForm, said], [oneForm, monthSaid]]) f.onsubmit = e => { e.preventDefault(); if (f.reportValidity()) work(f.querySelector('button'), s, 'closing-day-save', Object.fromEntries(new FormData(f)), r => { f.reset(); drawClosing(r); s.textContent = 'Saved. It counts for every file that is loaded from now on.'; }); };

  /* ---- 3. all lines of a range of months ---- */
  const menu = el('report-menu'), card = node('button', { type: 'button', 'data-part': 'reports.period', onclick: () => { openReport('lines'); el('report-back').focus(); void subsOf(); } }, node('strong', { text: 'Lines by upload month' }), node('small', { text: 'All exceptions and offsets of a range of months' }));
  menu.querySelector('[data-report-open=period]').before(card);
  const first = input('first', { type: 'month', required: true }), last = input('last', { type: 'month', required: true }), basis = options(node('select', { name: 'basis' }), [['period', 'Accounting month of the lines'], ['added', 'Month they were added to the pool']]);
  const state = options(node('select', { name: 'state' }), [['all', 'Exceptions and offsets'], ['open', 'Exceptions only'], ['offset', 'Offsets only']]), picks = node('div', { class: 'dash-subs', role: 'group', 'aria-label': 'Subnominals' }), lineSaid = line(), out = node('div');
  const see = node('button', { class: 'primary', text: 'Show the lines' }), save = button('Download to Excel (.xlsx)', () => form.reportValidity() && work([see, save], lineSaid, 'month-lines-export', asks(), x => { lineSaid.textContent = `Saved ${x}.`; }), { 'data-part': 'reports.export files.save' });
  const form = node('form', { onsubmit: e => { e.preventDefault(); void show(0); } }, node('div', { class: 'forms' }, field('From month', first), field('To month', last), field('The month is', basis), field('Lines', state)), node('p', { class: 'sub', text: 'Subnominals: tick one or more. None ticked means all.' }), picks, node('div', { class: 'pager' }, see, save), lineSaid);
  el('report-back-bar').after(node('section', { class: 'panel', 'data-report-panel': 'lines', hidden: true }, node('h2', { text: 'Lines by upload month' }), node('p', { class: 'sub', text: 'Every line of these months, whether it is still open in the Exception Pool or offset. The Excel file has all lines, and what they add up to by subnominal and by month.' }), form, out));
  const chosen = new Set(), asks = () => ({ first: first.value, last: last.value, basis: basis.value, state: state.value, subs: [...chosen].join(',') });
  first.onchange = () => { if (!last.value || last.value < first.value) last.value = first.value; };
  async function subsOf() {
    if (picks.childElementCount) return;
    try {
      const r = await route('side-list', {}), side = root.dataset.side;
      picks.replaceChildren(...r.rows.filter(x => x.side === side).map(x => button(x.sub, e => { chosen.has(x.sub) ? chosen.delete(x.sub) : chosen.add(x.sub); e.currentTarget.setAttribute('aria-pressed', String(chosen.has(x.sub))); }, { 'aria-pressed': 'false' })));
    } catch (e) { lineSaid.textContent = e.message; }
  }
  const summed = s => { const t = table(s.headers, s.total ? [...s.rows, s.total] : s.rows); t.classList.add('sums'); t.classList.toggle('whole', !!s.total); return t; };
  let turn = 0;
  async function show(page) {
    if (!form.reportValidity()) return; const mine = ++turn, q = { ...asks(), page, size: pageSize }; lineSaid.textContent = 'Looking for the lines…'; see.disabled = true;
    try {
      const r = await route('month-lines', q); if (mine !== turn) return;
      lineSaid.textContent = r.total ? `${some(r.total, 'line')}, ${count(r.page * pageSize + 1)} to ${count(Math.min(r.total, (r.page + 1) * pageSize))} are shown.` : 'There is no line of these months.'; window.archiveNote(lineSaid, r.note);
      const bar = node('div', { class: 'pager' }, button('Previous', () => show(r.page - 1), { disabled: !r.page }), button('Next', () => show(r.page + 1), { disabled: (r.page + 1) * pageSize >= r.total }));
      out.replaceChildren(...(r.total ? [node('h3', { text: 'What they add up to' }), summed(r.sums), node('h3', { text: 'The lines' }), bar, table(r.headers, r.rows, { onDoc: x => window.open360(x) })] : []));
    } catch (e) { if (mine === turn) { lineSaid.textContent = e.message; out.replaceChildren(); } } finally { see.disabled = false; }
  }

  /* ---- opening the screens ---- */
  let wanted = null; try { const go = JSON.parse(root.dataset.go || 'null'); if (go?.page === 'reco') wanted = go.sub; } catch (e) { /* the start of the tab */ }
  const shell = window.shellOpen;
  window.shellOpen = id => {
    shell(id);
    if (id === 'reco' && wanted) { choose(wanted); wanted = null; }
    if (id === 'limits') window.closingLook().then(r => r && drawClosing(r));
    void look(id === 'reco' || !note.hidden);
  };
})();
