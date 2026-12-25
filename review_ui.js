/* Input File Review: the files of a subnominal and month are ticked, and comparisons of two formulas are worked out over their lines. A
   comparison can be changed and new ones added; what it is made of is in input_review.py and review_formula.py. appearance.py adds this file
   after entry_ui.js, whose helpers it uses (window.kit). */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work, saved, tabs, pager, ask, doc360 } = window.kit;
  const ROLES = [['OF', 'of', 'OF'], ['SLP', 'slp', 'SLP3209'], ['CCD', 'ccd', 'CCD4009'], ['Exchange IT', 'exchange', 'Exchange IT']];  // role of a file, its name in a request, heading
  const TONE = { good: 'good', bad: 'bad', error: 'bad', wait: 'wait', only: '' };
  let set = null;        // input-review-setup: comparisons, items, functions, files with their columns
  let files = [], ticked = new Set(), run = null;  // the registered files, those ticked, and the last review
  const changes = () => window.rights?.level !== 'viewer' && window.may('inputs.checks');
  const shift = (period, by) => { const [y, m] = period.split('-').map(Number), n = y * 12 + m - 1 + by; return `${Math.floor(n / 12)}-${String(n % 12 + 1).padStart(2, '0')}`; };

  /* ---- 1. the files ---- */
  const sub = input('sub', { list: 'sub-codes', required: true, placeholder: 'M164', maxlength: '7' }), period = input('period', { type: 'month', required: true }), said = line(), lists = node('div', { class: 'review-files' });
  const go = node('button', { class: 'primary', text: 'Compare' }), sheet = button('Save to Excel', e => work(e.currentTarget, said, 'input-review-export', { review: run.review }, saved(said)), { 'data-part': 'files.save', disabled: true });
  const scope = () => ({ sub: sub.value.trim().toUpperCase(), period: period.value });
  const fits = f => { const s = scope(); return f.role === 'CCD' || f.months.includes(s.period) && (f.mode === 'all' || f.subs.includes(s.sub) === (f.mode === 'include')); };
  const near = f => f.months.some(m => m >= shift(period.value, -1) && m <= shift(period.value, 1));
  const chosen = () => { const q = scope(); for (const [role, name] of ROLES) q[name] = files.filter(f => f.role === role && ticked.has(f.id) && fits(f)).map(f => f.id).join(','); return q; };
  /* What is ticked at first: the files in use of the month, and of CCD also those of the month before and after it. An interim file only
     where its month has no official one. */
  function propose() {
    ticked = new Set();
    for (const [role] of ROLES) {
      const mine = files.filter(f => f.role === role && fits(f) && f.status !== 'Replaced' && (role !== 'CCD' || near(f))), use = mine.filter(f => f.kind !== 'interim' || !mine.some(o => o.kind !== 'interim' && o.months.some(m => f.months.includes(m))));
      for (const f of role === 'OF' ? use.slice(-1) : use) ticked.add(f.id);
    }
  }
  const stale = () => { run = null; sheet.disabled = true; drawChecks(); details.hidden = true; };
  function fileRow(f) {
    const x = node('input', { type: f.role === 'OF' ? 'radio' : 'checkbox', name: 'file-' + f.role, onchange: () => {
      if (f.role === 'OF') for (const o of files) if (o.role === 'OF') ticked.delete(o.id);
      x.checked ? ticked.add(f.id) : ticked.delete(f.id); tally(); stale();
    } });
    x.checked = ticked.has(f.id);
    return node('label', { class: 'inline-switch file-row' }, x, node('span', {}, f.name, node('small', { text: [f.months.map(month).join(', '), f.kind === 'interim' ? 'interim' : '', f.status === 'Processed' ? '' : f.status.toLowerCase(), some(f.lines, 'line'), '#' + f.id].filter(Boolean).join(' · ') }), node('small', { text: `Loaded ${when(f.at)}${f.by ? ' by ' + window.person(f.by) : ''}` })));
  }
  const tallies = {};
  const tally = () => { for (const [role] of ROLES) if (tallies[role]) { const n = files.filter(f => f.role === role && fits(f) && ticked.has(f.id)).length; tallies[role].textContent = n ? `${count(n)} ticked` : 'none ticked'; } };
  function drawFiles() {
    const s = scope(); lists.replaceChildren(); if (!/^M\d{1,6}$/.test(s.sub) || !s.period) { lists.append(node('p', { class: 'sub', text: 'Enter a subnominal and a month to see their files.' })); return; }
    for (const [role, , name] of ROLES) {
      const mine = files.filter(f => f.role === role && fits(f)).sort((a, b) => a.role === 'CCD' ? (a.months[0] < b.months[0] ? 1 : a.months[0] > b.months[0] ? -1 : a.id - b.id) : a.id - b.id), info = set?.files.find(f => f.role === role);
      const close = role === 'CCD' ? mine.filter(f => near(f) || ticked.has(f.id)) : mine, rest = mine.filter(f => !close.includes(f));
      const all = on => () => { for (const f of mine) on ? ticked.add(f.id) : ticked.delete(f.id); drawFiles(); stale(); };
      tallies[role] = node('span', { class: 'tally' });
      lists.append(node('section', { class: 'file-card' }, node('div', { class: 'file-head' }, node('h3', { text: name, title: info?.scope || null }), tallies[role]),
        ...(mine.length ? close.map(fileRow) : [node('p', { class: 'sub', text: role === 'CCD' ? 'No CCD file is loaded.' : `No file for ${s.sub} in ${month(s.period)}.` })]),
        ...(rest.length ? [node('details', {}, node('summary', { text: `Other months (${count(rest.length)})` }), ...rest.map(fileRow))] : []),
        ...(role !== 'OF' && mine.length > 1 ? [node('div', { class: 'chip-row' }, button('Tick all', all(true)), button('Tick none', all(false)))] : [])));
    }
    tally();
  }
  /* again: the ticks stay as they are. Files that came since are ticked like at first, also in place of one they replaced. */
  async function loadFiles(again) {
    try {
      const had = new Map(files.map(f => [f.id, f.status])), before = [...ticked].sort().join(); files = await route('input-review-files', {});
      const kept = files.filter(f => ticked.has(f.id) && (f.status !== 'Replaced' || had.get(f.id) === 'Replaced')); propose();
      if (again) {
        const fresh = files.filter(f => ticked.has(f.id) && !had.has(f.id)), all = [...kept, ...fresh], of = all.filter(f => f.role === 'OF').at(-1);
        ticked = new Set(all.filter(f => f.role !== 'OF' || f === of).map(f => f.id)); if ([...ticked].sort().join() !== before) stale();
      }
      drawFiles();
    } catch (e) { said.textContent = e.message; }
  }
  let known = '';
  const other = () => { const s = scope(), now = s.sub + s.period; if (now === known) return; known = now; if (/^M\d{1,6}$/.test(s.sub) && s.period) propose(); drawFiles(); stale(); said.textContent = ''; };
  sub.oninput = period.oninput = other;
  const form = node('form', { class: 'panel', onsubmit: e => { e.preventDefault(); void compare(); } }, node('div', { class: 'forms' }, field('Subnominal', sub), field('Accounting month', period), button('Refresh the list', () => loadFiles(true))), lists,
    node('p', { class: 'sub', text: 'Tick as many files as the items are spread over, also several CCD files of one month. A line that is in more than one of them counts once.' }), node('div', { class: 'pager' }, go, sheet), said);
  function outcome(results) {
    const n = results.filter(x => x.state === 'bad' || x.state === 'error').length, wait = results.filter(x => x.state === 'wait').length, tied = results.filter(x => x.state === 'good').length;
    return [n ? `${some(n, 'comparison needs', 'comparisons need')} a look` : '', tied ? `${count(tied)} tied` : '', wait ? `${count(wait)} without files or lines to compare` : ''].filter(Boolean).join(', ') || 'nothing to compare';
  }
  async function compare() {
    await work([go], said, 'input-review-run', chosen(), r => { run = r; void values(); sheet.disabled = false; said.textContent = ''; drawChecks(); details.hidden = true; said.textContent = `${r.sub}, ${month(r.period)}: ${outcome(r.results)}.`; });
  }

  /* ---- 2. the comparisons ---- */
  const checksBox = node('section', { class: 'panel' }), grid = node('div'), checksSaid = line(), more = node('div'), manifest = node('div');
  const itemOf = f => set.items.find(i => plain(i.formula) === plain(f)), plain = t => String(t || '').replace(/\s+/g, '').replace(/^=/, '').toLowerCase();
  const inWords = f => f ? itemOf(f)?.name || f : '';
  /* The result in a word, and below it what else there is to say. */
  function result(x) {
    const none = /^No lines (.+)$/.exec(x.result), [short, rest] = x.state === 'error' ? ['Not worked out', x.result] : none ? ['No lines', none[1]] : x.state === 'wait' ? ['No file', x.result] : x.result.includes(': ') ? x.result.split(/: (.*)/s) : [x.result, ''];
    const s = node('span', { class: 'chip', text: short }); s.dataset.tone = TONE[x.state]; return node('span', {}, s, rest ? node('small', { class: 'block', text: rest }) : null);
  }
  const less = x => Number(x) < 0 ? 'neg' : null;
  function drawChecks() {
    if (!set) return;
    const mine = set.checks.filter(c => c.active), hidden = set.checks.filter(c => !c.active), of = new Map();
    const rows = mine.map(c => { const x = run?.results.find(r => r.key === c.key), row = [c.name, inWords(c.left), inWords(c.right) || 'Nothing', x?.amounts[2] ?? '', x?.result ?? '']; of.set(row, [c, x, run?.results.indexOf(x)]); return row; });
    const act = row => {
      const [c, x, i] = of.get(row);
      return [x && x.lines[0] !== null ? button('Lines', () => open(i)) : null, button(changes() ? 'Change' : 'Formulas', () => edit(c))];
    };
    const name = (x, row) => { const [c] = of.get(row); return node('span', {}, node('strong', { text: x }), c.note ? node('small', { class: 'block', text: c.note }) : null); };
    /* A side: its amount, and below it what it is and how many lines. */
    const side = k => (x, row) => {
      const [c, r] = of.get(row), text = k ? c.right : c.left, what = node('span', { class: text && !itemOf(text) ? 'formula' : null, title: text || null, text: x }), sum = r?.amounts[k];
      return sum == null ? what : node('span', {}, node('b', { class: ['sum', less(sum)].filter(Boolean).join(' '), text: amount(sum) }), node('small', { class: 'block' }, what, ` · ${some(r.lines[k], 'line')}`));
    };
    grid.replaceChildren(table(['Comparison', 'Left', 'Right', 'Difference', 'Result'], rows, { cells: { Comparison: name, Left: side(0), Right: side(1), Result: (x, row) => { const r = of.get(row)[1]; return r ? result(r) : ''; } }, actions: act, actionsWidth: 146, widths: { Difference: 128, Result: 164 } }));
    more.replaceChildren(...(changes() ? [button('New comparison', () => edit(null), { class: 'primary' })] : []), ...(hidden.length ? [node('details', { class: 'hidden-checks' }, node('summary', { text: `Hidden comparisons (${count(hidden.length)})` }), ...hidden.map(c => node('div', { class: 'pager' }, node('span', { text: c.name }), changes() ? button('Show again', e => alter(e.currentTarget, c, 'show')) : null)))] : []),
      button('What was changed', async e => { const at = history; if (at.childElementCount) return at.replaceChildren(); await work(e.currentTarget, checksSaid, 'input-review-changes', {}, r => at.replaceChildren(r.rows.length ? table(r.headers, r.rows, { widths: { Changed: 130, What: 100 } }) : node('p', { class: 'sub', text: 'Nothing was changed: these are the comparisons the app comes with.' }))); }));
    const about = r => { const f = k => r[run.file_headers.indexOf(k)]; return [f('File'), f('Month'), f('Lines used'), f('Also in another file'), `${f('File type')}, ${f('Kind')}, ${f('Status').toLowerCase()}, #${f('File ID')}`]; };
    manifest.replaceChildren(...(run ? [node('details', {}, node('summary', { text: 'Files that were compared' }), table(['File', 'Month', 'Lines used', 'Also in another file'], run.files.map(about), { cells: { File: (x, r) => node('span', {}, x, node('small', { class: 'block', text: r[4] })) }, widths: { Month: 110, 'Lines used': 104, 'Also in another file': 150 } }), node('p', { class: 'sub', text: run.basis }))] : []));
  }
  const history = node('div');
  checksBox.append(node('h2', { text: 'Comparisons' }), node('p', { class: 'sub', text: 'Each one compares two amounts. Both are formulas as in Excel over the lines of the files, and can be changed. They are the same for everybody.' }), grid, checksSaid, node('div', { class: 'pager' }, more), history, manifest);
  more.className = 'pager';
  const shut = () => { editor.hidden = true; checksBox.scrollIntoView({ block: 'nearest' }); };
  async function again(text) { set = await route('input-review-setup', {}); history.replaceChildren(); shut(); drawChecks(); if (run) await compare(); checksSaid.textContent = text; }
  const alter = (b, c, what) => work(b, checksSaid, 'input-review-change', { key: c.key, what }, () => again({ show: `${c.name} is shown again.`, remove: c.app ? `${c.name} is hidden.` : `${c.name} is removed.`, restore: `${c.name} is as the app came with it.` }[what] || ''));

  /* ---- 3. changing one ---- */
  const editor = node('section', { class: 'panel', hidden: true }), byFile = (list, value, text) => set.files.map(f => node('optgroup', { label: f.role }, ...list(f).map(x => new Option(text(x), value(x, f)))));
  let held = {};  // what the columns of the ticked files hold: {file: {column: [values]}}
  function put(area, text, inner) {
    const a = area.selectionStart ?? area.value.length, b = area.selectionEnd ?? a; area.setRangeText(text, a, b, 'end');
    if (inner) { const at = a + text.indexOf(inner); area.setSelectionRange(at, at + inner.length); }
    area.focus(); area.dispatchEvent(new Event('input'));
  }
  /* One formula: a ready item to start from, the text, columns and functions to insert, the values of a column, and what is wrong with it. */
  function formula(name, label, value, { items = true, rows = 3, hint } = {}) {
    const area = node('textarea', { name, rows: String(rows), spellcheck: 'false', autocomplete: 'off', class: 'formula', 'aria-label': `Formula, ${label}`, placeholder: hint || '=SUM(…)' }), wrong = node('p', { class: 'wrong', 'aria-live': 'polite' }), picks = node('div', { class: 'chip-row', hidden: true });
    area.value = value || '';
    const start = node('select', { 'aria-label': `What to compare, ${label}` }, new Option('Own formula', ''), ...byFile(f => set.items.filter(i => i.table === f.table), i => i.key, i => i.name));
    const show = () => { start.value = itemOf(area.value)?.key || ''; };
    start.onchange = () => { const i = set.items.find(x => x.key === start.value); if (i) { area.value = i.formula; area.dispatchEvent(new Event('input')); } };
    const column = node('select', { 'aria-label': 'Insert a column' }, new Option('Insert a column', ''), ...byFile(f => [...f.more.map(m => m[0]), ...f.columns].map(c => [c, f.more.find(m => m[0] === c)?.[1]]), (x, f) => JSON.stringify([f.table, f.name, x[0]]), x => x[1] ? `${x[0]} (worked out)` : x[0]));
    column.onchange = () => {
      const [t, table_, c] = JSON.parse(column.value), worked = set.files.find(f => f.table === t).more.find(m => m[0] === c)?.[1], some_ = held[t]?.[c] || []; column.value = ''; put(area, `${table_}[${c}]`);
      const about = worked ? `${c}: ${worked}.` : !held[t] ? `Once the ticked files are compared, the values of ${c} are offered here.` : some_.length ? `${c} holds` : '';
      picks.hidden = !about; picks.replaceChildren(node('span', { text: about }), ...some_.map(v => button(v, () => put(area, `"${v.replaceAll('"', '""')}"`), { title: 'Insert this text' })));
    };
    const fn = node('select', { 'aria-label': 'Insert a function' }, new Option('Insert a function', ''), ...['SUM', 'SUMIFS', 'SUMIF', 'SUMPRODUCT', 'COUNTIFS', 'COUNTA', 'IF', 'AND', 'OR', 'NOT', 'LEFT', 'RIGHT', 'MID', 'LEN', 'TRIM', 'UPPER', 'SUBSTITUTE', 'ISNUMBER', 'SEARCH', 'ABS', 'ROUND'].map(f => new Option(f, f)));
    fn.onchange = () => { const f = fn.value; fn.value = ''; put(area, f === 'SUMIFS' ? 'SUMIFS(…, …, "")' : f + '(…)', '…'); };
    area.addEventListener('input', () => { show(); check(); }); show();
    return { name, area, wrong, box: node('div', { class: 'formula-box' }, items ? field(label, start) : node('span', { class: 'small-title', text: label }), area, node('div', { class: 'formula-tools' }, column, items ? fn : null), picks, wrong),
      say(p) { wrong.textContent = p ? p[1] : ''; area.toggleAttribute('aria-invalid', !!p); wrong.onclick = p ? () => { area.focus(); area.setSelectionRange(p[2], Math.min(area.value.length, p[2] + 1)); } : null; } };
  }
  let fields = [], asked = 0, waiting = 0;
  const typed = () => Object.fromEntries(fields.map(f => [f.name, f.area.value]));
  function check() {
    clearTimeout(waiting); waiting = setTimeout(async () => {
      const mine = ++asked; try { const r = await route('input-review-check', typed()); if (mine === asked) for (const f of fields) f.say(r.problems.find(p => p[0] === f.name)); } catch { /* shown when it is saved */ }
    }, 350);
  }
  function edit(c) {
    const may = changes(), d = c || { name: '', left: '', right: '', by_left: '', by_right: '', left2: '', right2: '', tolerance: '', note: '' }, status = line(), tried = node('div');
    const name = input('name', { maxlength: '80', placeholder: 'e.g. SLP vs OF RAPID' }), tolerance = input('tolerance', { inputmode: 'decimal', placeholder: '0.00', title: 'A difference up to this amount counts as tied' }), note = input('note', { maxlength: '500', placeholder: 'Shown below the name' });
    name.value = d.name; tolerance.value = d.tolerance; note.value = d.note;
    const left = formula('left', 'Left', d.left), right = formula('right', 'Right', d.right, { hint: 'Empty: only the left side is shown' });
    const byLeft = formula('by_left', 'Match the left side by', d.by_left, { items: false, rows: 1, hint: 'e.g. OF[Invoice key], OF[Currency]' }), byRight = formula('by_right', 'Match the right side by', d.by_right, { items: false, rows: 1, hint: 'e.g. CCD[Invoice key], CCD[Billing Currency]' });
    const left2 = formula('left2', 'Second amount, left', d.left2, { rows: 2 }), right2 = formula('right2', 'Second amount, right', d.right2, { rows: 2 });
    fields = [left, right, byLeft, byRight, left2, right2];
    const whole = () => ({ ...typed(), name: name.value, tolerance: tolerance.value, note: note.value });
    const tryIt = button('Try it with the ticked files', () => work([tryIt, save], status, 'input-review-run', { ...chosen(), only: JSON.stringify(whole()) }, r => {
      void values(); const x = r.results[0]; if (x.state === 'error') { tried.replaceChildren(); status.textContent = x.result; return; }
      tried.replaceChildren(table(['Left amount', 'Left lines', 'Right amount', 'Right lines', 'Difference', 'Result'], [[x.amounts[0] ?? '', count(x.lines[0] ?? 0), x.amounts[1] ?? '', count(x.lines[1] ?? 0), x.amounts[2] ?? '', x.result]], { cells: { Result: () => result(x) } }));
    }));
    const save = button(c ? 'Save' : 'Add the comparison', () => work([tryIt, save], status, 'input-review-save', { ...whole(), key: c?.key || '' }, () => again(`${name.value.trim()} is saved.`)), { class: 'primary' });
    const matched = node('details', {}, node('summary', { text: 'Match line by line' }), node('div', { class: 'review-sides' }, byLeft.box, byRight.box), node('p', { class: 'sub', text: 'Name the columns that belong together on both sides, with commas between them. The lines are then added up for each value and compared one by one.' }), node('div', { class: 'review-sides' }, left2.box, right2.box), node('p', { class: 'sub', text: 'A second amount is compared for each of them too, for example the amount in the currency of the invoice.' }));
    matched.open = !!(d.by_left || d.by_right);
    editor.replaceChildren(node('h2', { text: c ? c.name : 'New comparison' }), c && (c.changed || !c.app) ? node('p', { class: 'sub', text: `${c.app ? 'Changed' : 'Saved'} by ${window.person(c.actor)}, ${c.at}.` }) : '',
      node('div', { class: 'forms' }, field('Name', name), field('Tolerance (AED)', tolerance), field('Note', note)), node('div', { class: 'review-sides' }, left.box, right.box), matched,
      ...(may ? [node('div', { class: 'pager' }, save, tryIt, button('Cancel', shut), c ? button('Copy as a new one', () => copy(c)) : null,
        c ? button('Up', e => alter(e.currentTarget, c, 'up')) : null, c ? button('Down', e => alter(e.currentTarget, c, 'down')) : null, c?.changed ? button('Restore the original', e => alter(e.currentTarget, c, 'restore')) : null, c ? button(c.app ? 'Hide' : 'Remove', e => alter(e.currentTarget, c, 'remove')) : null)] : [node('div', { class: 'pager' }, tryIt, button('Close', shut))]), status, tried, help());
    for (const x of [name, tolerance, note, ...fields.map(f => f.area)]) x.readOnly = !may;
    editor.hidden = false; editor.scrollIntoView({ block: 'start' }); check(); void values();
  }
  function copy(c) { edit(null); editor.querySelector('[name=name]').value = `${c.name} (copy)`; editor.querySelector('[name=tolerance]').value = c.tolerance; editor.querySelector('[name=note]').value = c.note; for (const f of fields) { f.area.value = c[f.name]; f.area.dispatchEvent(new Event('input')); } if (c.by_left) editor.querySelector('details').open = true; }
  /* The values the columns of the ticked files hold, so that a condition can be picked. Known once these files were compared. */
  let asOf = '';
  async function values() {
    const q = chosen(), now = JSON.stringify(q); if (now === asOf || editor.hidden) return;
    held = {}; asOf = ''; if (!q.period || !ROLES.some(([, k]) => q[k])) return;
    try { const r = await route('input-review-values', q); held = r.values; if (Object.keys(held).length) asOf = now; } catch { /* the comparison itself says what is wrong */ }
  }
  function help() {
    return node('details', {}, node('summary', { text: 'Files, columns and functions' }),
      table(['File', 'Written as', 'Lines that count', 'Worked out for each line'], set.files.map(f => [f.role, f.name + '[column]', f.scope, f.name]), { widths: { File: 100, 'Written as': 150 }, cells: { 'Worked out for each line': x => node('span', { class: 'worked' }, ...set.files.find(f => f.name === x).more.map(m => node('span', {}, node('b', { text: m[0] }), ': ' + m[1]))) } }),
      table(['Function', 'Example', 'What it does'], [...set.functions, ...set.constants.map(([k, t]) => [k, `SLP[Account Code] = ${k}`, 'Stands for ' + t])], { widths: { Function: 170 } }),
      node('p', { class: 'sub', text: 'Texts stand in double quotes, and capital letters make no difference. The name of the file can be left out where only one file has the column.' }));
  }

  /* ---- 4. the lines behind a comparison ---- */
  const details = node('section', { class: 'panel', hidden: true }), title = node('h2'), bar = node('div'), lineSaid = line(), lineGrid = node('div'), only = node('input', { type: 'checkbox', onchange: () => load(0) }), onlyBox = node('label', { class: 'inline-switch' }, only, 'Only what differs'), turn = pager(p => load(p)), mark = node('div', { class: 'pager', hidden: true });
  details.append(title, bar, node('div', { class: 'pager' }, onlyBox, mark), lineSaid, lineGrid, turn.box);
  let at = 0, view = '', keys = null, bars = null;
  function open(i) { at = i; view = ''; keys = null; only.checked = true; bars = null; title.textContent = run.results[i].name; bar.replaceChildren(); details.hidden = false; void load(0).then(() => details.scrollIntoView({ block: 'start' })); }
  function load(page) {
    return work([], lineSaid, 'input-review-detail', { review: run.review, check: at, view, keys: keys ? JSON.stringify(keys) : '', issues: only.checked ? '1' : '', page, size: pageSize }, r => {
      if (!bars) { bars = tabs(r.views, k => { view = k; return load(0); }); bar.replaceChildren(bars.bar); }
      for (const [k, b] of Object.entries(bars.buttons)) b.setAttribute('aria-pressed', String(k === r.view));
      view = r.view; onlyBox.hidden = view !== 'by'; mark.hidden = !keys || view === 'by';
      if (keys) mark.replaceChildren(node('span', { text: `Only ${keys.map(k => k || '(empty)').join(', ')}` }), button('All lines', () => { keys = null; load(0); }));
      const sides = r.views.filter(v => v[0] !== 'by').map(v => v[0]);
      /* What was matched: how many lines each side has is on the button that shows them. */
      const n = r.headers.indexOf('Left lines'), short = x => [...x.slice(0, n), ...x.slice(n + 2)], lines = new Map(), rows = view === 'by' ? r.rows.map(x => { const y = short(x); lines.set(y, x); return y; }) : r.rows;
      const act = row => ['left', 'right'].map((side, i) => { const x = lines.get(row); return x[n + i] ? button(`${i ? 'Right' : 'Left'} (${count(x[n + i])})`, () => { keys = x.slice(0, r.keys); view = sides.find(s => s.startsWith(side)); load(0); }, { title: 'Show these lines' }) : null; });
      const cells = { Result: x => { const s = node('span', { class: 'chip', text: x }); s.dataset.tone = x === 'Tied' ? 'good' : 'bad'; return s; } };
      lineGrid.replaceChildren(!rows.length ? node('p', { text: view === 'by' && only.checked ? 'Everything that was matched is tied.' : 'No line.' }) : view === 'by' ? table(short(r.headers), rows, { cells, actions: act, actionsWidth: 168, widths: { Result: 128 } }) : table(r.headers, rows, { ...doc360, wide: { hold: 0, heads: {} } }));
      turn.show(r); lineSaid.textContent = r.total ? `${some(r.total, view === 'by' ? 'result' : 'line')}` : '';
    });
  }

  el('review-box').append(form, checksBox, editor, details);
  const shell = window.shellOpen;
  window.shellOpen = id => { shell(id); if (id === 'input-review') void start(); };
  async function start() {
    try { set = await route('input-review-setup', {}); drawChecks(); await loadFiles(files.length > 0); } catch (e) { said.textContent = e.message; }
  }
})();
