/* Receivables Pending, two more views (manual_invoices.py): the manual invoice file, matched with the invoices that wait, and the lines that are kept for
   cleaning. Both open an invoice in the same editor. appearance.py adds this file after issue_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work, ask, check, pager, doc360, cents, plain } = window.kit;
  const edits = () => window.rights?.level !== 'viewer' && !document.documentElement.dataset.year && window.may('ar.invoices');
  const abs = n => n < 0n ? -n : n, money = n => amount(plain(n)), ROWS = 50;
  const div = (n, d) => { const half = abs(d) / 2n, q = (abs(n) + half) / abs(d); return (n < 0n) === (d < 0n) ? q : -q; };  // rounded half up, as split.py

  /* ---- one invoice ---- */
  /* x: what manual_invoices.invoice() or kept_lines() says. kept: whether it is the cleaning area. done(text): after lines were loaded or kept. */
  function editor(x, { kept, done, shut }) {
    let at = 0, gone = []; const box = node('section', { class: 'panel mi-editor' }), said = line(), body = node('tbody'), info = node('span', { 'aria-live': 'polite' }), figures = node('div', { class: 'mi-figures' });
    const old = kept ? [] : x.rows.filter(r => r.state), rows = (kept ? x.rows : x.rows.filter(r => !r.state)).map(r => ({ comment: '', remarks: '', notes: '', aed: '', ...r, on: kept ? !!(r.doc && r.fc) : true }));
    if (!x.targets.length) return node('section', { class: 'panel mi-editor' }, node('p', { text: 'This invoice waits no more: it was cleared in another way. Take its lines out of cleaning in the list above.' }), button('Close', shut));
    let to = x.targets[0]; const several = x.targets.length > 1, limit = cents(x.limit) ?? 0n;
    const pick = several ? options(node('select', { 'aria-label': 'Subnominal the lines go to' }), x.targets.map(t => [t.uid, `${t.sub} · ${month(t.period)} · ${t.ccy} ${amount(t.fc)}`])) : null;
    const other = r => !kept && r.ccy && r.ccy !== to.ccy;
    function mine() { if (several) for (const r of rows) r.on = r.to ? r.to === to.root : !rows.some(y => y.to); for (const r of rows) if (other(r)) r.on = false; }
    if (pick) pick.onchange = () => { to = x.targets.find(t => t.uid === pick.value); mine(); draw(); };
    mine();
    const whole = () => cents(to.fc) ?? 0n, aed = () => cents(to.aed) ?? 0n, ticked = () => rows.filter(r => r.on), total = () => ticked().reduce((n, r) => n + (cents(r.fc) ?? 0n), 0n), gap = () => whole() - total();
    const rate = fc => whole() ? div(fc * aed(), whole()) : fc;

    /* what is ticked against what waits */
    const part = node('input', { type: 'checkbox', onchange: () => figure() }), partial = node('label', { class: 'inline-switch' }, part, node('span', {}, 'Load the invoice in part', node('small', { text: 'What is left waits on, and the next file brings only what is new' })));
    const fresh = button('New line for the difference', () => { const g = gap(); rows.push({ doc: '', fc: plain(g), aed: '', tag: 'Others', order: '', comment: 'Difference to the manual invoice file', remarks: '', notes: '', on: true, word: '' }); at = Math.floor((rows.length - 1) / ROWS); draw(); body.lastElementChild?.querySelector('[data-k=doc]')?.focus(); said.textContent = 'Enter a document for the new line, for example the invoice number.'; });
    const spread = button('Spread it over the ticked lines', () => {
      const g = gap(), list = ticked().filter(r => cents(r.fc)), sum = list.reduce((n, r) => n + abs(cents(r.fc)), 0n); if (!list.length || !sum) return; let left = g;
      const shares = list.map(r => { const s = (g * abs(cents(r.fc))) / sum; left -= s; return s; }), order = list.map((r, i) => i).sort((a, b) => (abs(cents(list[b].fc)) > abs(cents(list[a].fc)) ? 1 : -1)), step = left < 0n ? -1n : 1n;
      for (let i = 0; left !== 0n; i = (i + 1) % order.length) { shares[order[i]] += step; left -= step; }  // what rounding leaves goes to the largest
      list.forEach((r, i) => { r.fc = plain(cents(r.fc) + shares[i]); r.aed = ''; }); draw(); said.textContent = `${to.ccy} ${money(g)} is spread over ${some(list.length, 'line')}.`;
    });
    const gapTools = node('div', { class: 'pager mi-gap' }, node('span', { text: 'The difference is small:' }), fresh, spread);
    function figure() {
      const g = gap(), small = g !== 0n && whole() && abs(rate(g)) <= limit, over = g !== 0n && (g > 0n) !== (whole() > 0n), n = ticked().length, state = g === 0n && n ? 'good' : small ? 'wait' : 'open';
      figures.replaceChildren(...[['Waits', `${to.ccy} ${amount(to.fc)}`, `AED ${amount(to.aed)}`], ['Ticked', `${to.ccy} ${money(total())}`, some(n, 'line')], ['Difference', `${to.ccy} ${money(g)}`, g === 0n && n ? 'Complete' : !n ? 'Nothing ticked' : over ? 'More than the invoice' : small ? 'Small difference' : 'Still missing', state]].map(([a, b, c, s]) => node('div', { class: 'stat', 'data-state': s || null }, node('small', { text: a }), node('b', { text: b }), node('small', { text: c }))));
      gapTools.hidden = !small; partial.hidden = g === 0n || !n; load.disabled = !n || g !== 0n && !part.checked; twice.hidden = true; accept.value = ''; load.textContent = `Load ${some(n, 'line')} to the Exception Pool`;
      if (!kept) keep.disabled = !n; all.checked = rows.length > 0 && rows.every(r => r.on); all.indeterminate = !all.checked && rows.some(r => r.on);
    }

    /* the lines, a page at a time */
    const prev = button('Previous', () => { at--; draw(); }), next = button('Next', () => { at++; draw(); }), all = node('input', { type: 'checkbox', 'aria-label': 'Tick all lines', onchange: () => { for (const r of rows) r.on = all.checked && !other(r); draw(); } });
    const cell = (r, k, props = {}) => { const e = input(k, { value: r[k] || '', spellcheck: 'false', maxlength: '200', 'aria-label': NAMES[k], ...props }); e.dataset.k = k; e.oninput = () => { r[k] = e.value.trim(); if (k === 'fc') r.aed = ''; if (k === 'fc' || k === 'aed') { money_(e.closest('tr'), r); figure(); } }; return node('td', { class: k === 'fc' || k === 'aed' ? 'amount' : null }, e); };
    const NAMES = { doc: 'Document', fc: 'Amount', aed: 'AED', order: 'Order code', comment: 'Comment', remarks: 'Final remark', notes: 'Notes' };
    function money_(tr, r) { const fc = cents(r.fc), e = tr.querySelector('[data-k=aed]'); e.placeholder = fc === null ? '' : money(rate(fc)); if (!r.aed) e.value = ''; }
    function draw() {
      at = Math.max(0, Math.min(at, Math.floor((rows.length - 1) / ROWS)));
      body.replaceChildren(...rows.slice(at * ROWS, (at + 1) * ROWS).map(r => {
        const tick = node('input', { type: 'checkbox', 'aria-label': 'Take this line', onchange: () => { r.on = tick.checked; tr.dataset.off = r.on ? '' : '1'; figure(); } }); tick.checked = r.on;
        const tag = options(node('select', { 'aria-label': 'Sale / Refund', onchange: () => { r.tag = tag.value; } }), [['', 'Blank'], ...x.tags.map(t => [t, t])], r.tag || '');
        const said_ = [r.word && `File: ${r.word}`, r.sub && `Subnominal ${r.sub}`, other(r) && `Billed in ${r.ccy} ${amount(r.billed)}`, r.file && `${r.file}, row ${r.row}`, !r.file && r.sheet && `${r.sheet}, row ${r.row}`].filter(Boolean).join(' · ');
        const tr = node('tr', { 'data-off': r.on ? '' : '1' }, node('td', {}, tick), cell(r, 'doc', { placeholder: 'Enter the document' }), cell(r, 'fc', { inputmode: 'decimal' }), cell(r, 'aed', { inputmode: 'decimal' }), node('td', {}, tag), node('td', { class: 'mi-sub', text: kept ? '' : r.sub || '' }), cell(r, 'order', { maxlength: '60' }), cell(r, 'comment', { maxlength: '2000' }), cell(r, 'remarks', { list: 'mi-remarks' }), cell(r, 'notes', { maxlength: '2000' }),
          node('td', { class: 'mi-said', title: Object.entries(r.more || {}).map(([k, v]) => `${k}: ${v}`).join('\n') || null }, r.said || '', node('small', { text: said_ })), node('td', {}, node('div', { class: 'mi-do' }, button('Divide', () => { const i = rows.indexOf(r); rows.splice(i + 1, 0, { doc: '', fc: '', aed: '', tag: r.tag, order: r.order, comment: r.comment, remarks: r.remarks, notes: r.notes, said: r.said, on: r.on, word: '' }); draw(); said.textContent = 'Give the new line its document and amount, and take the amount off the line above.'; }), button('×', () => { if (r.id) gone.push(r.id); rows.splice(rows.indexOf(r), 1); draw(); }, { class: 'close-x', 'aria-label': 'Remove this line', title: kept ? 'Remove it. The next file offers it again.' : 'Leave it out for now' }))));
        money_(tr, r); if (r.aed) tr.querySelector('[data-k=aed]').value = r.aed; return tr;
      }));
      if (!rows.length) body.replaceChildren(node('tr', {}, node('td', { colspan: '12', text: 'No new line. Everything the file has for this invoice was taken before.' })));
      info.textContent = rows.length ? `${count(at * ROWS + 1)} to ${count(Math.min((at + 1) * ROWS, rows.length))} of ${count(rows.length)}` : ''; prev.disabled = !at; next.disabled = (at + 1) * ROWS >= rows.length; prev.hidden = next.hidden = rows.length <= ROWS; figure();
    }

    /* the ticks by what the file says, and one text for all ticked lines */
    const by = new Map(); for (const r of kept ? [] : rows) by.set(r.sub || 'Blank', (by.get(r.sub || 'Blank') || 0) + 1);
    const chips = by.size > 1 ? node('div', { class: 'chip-row' }, node('span', { text: 'Tick only the lines of' }), ...[...by].sort().map(([k, n]) => button(`${k} (${count(n)})`, () => { for (const r of rows) r.on = (r.sub || 'Blank') === k && !other(r); draw(); })), button('All', () => { for (const r of rows) r.on = !other(r); draw(); })) : null;
    const which = options(node('select', { 'aria-label': 'Text' }), [['comment', 'Comment'], ['remarks', 'Final remark'], ['notes', 'Notes']]), text = input('text', { maxlength: '2000', placeholder: 'Text for all ticked lines', 'aria-label': 'Text for all ticked lines' });
    which.onchange = () => { if (which.value === 'remarks') text.setAttribute('list', 'mi-remarks'); else text.removeAttribute('list'); };
    const give = button('Give it to the ticked lines', () => { const list = ticked(); for (const r of list) r[which.value] = text.value.trim(); draw(); said.textContent = `${some(list.length, 'line')} changed.`; });
    const take = button('Remarks of the file as comment', () => { const list = ticked().filter(r => r.said); for (const r of list) r.comment = r.said; draw(); said.textContent = `${some(list.length, 'line')} changed.`; });

    /* saving */
    const accept = input('accept', { maxlength: '500' }), twice = node('div', { class: 'confirm', hidden: true });
    const send = r => ({ id: r.id ?? '', n: r.n ?? '', doc: r.doc, fc: r.fc, aed: r.aed, tag: r.tag || '', order: r.order || '', comment: r.comment, remarks: r.remarks, notes: r.notes, on: r.on });
    const save = mode => work([load, keep], said, 'mi-take', { uid: to.uid, mode, file: kept ? '' : '1', partial: part.checked ? '1' : '', accept: accept.value, gone: JSON.stringify(gone), rows: JSON.stringify((kept ? rows : ticked()).map(send)) }, r => {
      if (r.duplicates) { twice.replaceChildren(node('p', {}, node('strong', { text: `${some(r.twice, 'document is a receivable', 'documents are receivables')} already` }), ', or there twice. Correct them above, or load them all the same and say why.'), table(r.headers, r.duplicates, doc360), field('Reason to accept the duplicates', accept)); twice.hidden = false; load.textContent = 'Load with these duplicates'; accept.focus(); return; }
      return done(mode === 'keep' ? `${some(r.kept, 'line')} of invoice ${r.inv} ${r.kept === 1 ? 'is' : 'are'} in cleaning.` : `${some(r.count, 'line')} of invoice ${r.inv} ${r.count === 1 ? 'is' : 'are'} open lines of ${r.sub} now.` + (r.left ? ` ${r.left_fc ? `${r.ccy} ${amount(r.left_fc)}, ` : ''}AED ${amount(r.left)} waits on.` : ' The invoice is complete.'));
    });
    const load = button('Load to the Exception Pool', () => save('load'), { class: 'primary' }), keep = button(kept ? 'Save the changes' : 'Keep for cleaning', () => save('keep'));
    box.append(node('div', { class: 'split-head' }, node('h2', { text: 'Invoice ' + to.inv }), node('p', { text: several ? 'It waits in several subnominals. Choose one, tick its lines and load them; then do the next.' : `${to.sub} · ${month(to.period)} · OF DOC ${to.ofdoc || 'blank'}` })), pick ? field('The ticked lines go to', pick) : '', figures, gapTools, chips || '',
      node('div', { class: 'table-wrap' }, node('table', { class: 'keep split-table mi-table' }, node('thead', {}, node('tr', {}, node('th', {}, all), ...['Document', `Amount ${to.ccy}`, 'AED', 'Sale / Refund', kept ? '' : 'Subnominal in the file', 'Order code', 'Comment', 'Final remark', 'Notes', 'Remarks of the file', ''].map((h, i) => node('th', { scope: 'col', class: i === 1 || i === 2 ? 'amount' : null, text: h })))), body)),
      node('div', { class: 'pager' }, prev, info, next, button('Add a line', () => { rows.push({ doc: '', fc: '', aed: '', tag: '', order: '', comment: '', remarks: '', notes: '', on: true, word: '' }); at = 1e6; draw(); body.lastElementChild.querySelector('[data-k=doc]').focus(); })),
      node('div', { class: 'mi-text' }, which, text, give, rows.some(r => r.said) ? take : ''),
      old.length ? node('details', {}, node('summary', { text: `${some(old.length, 'line')} taken before` }), table(['Document', 'Billed amount', 'Sale / Refund', 'Where', 'Line ID'], old.map(r => [r.doc, r.billed, r.word, { loaded: 'Loaded from this file', kept: 'In cleaning', pool: 'Split off in another way' }[r.state], r.was]), doc360)) : '',
      partial, twice, edits() ? node('div', { class: 'pager split-foot' }, load, keep, button('Close', shut), said) : button('Close', shut));
    draw(); return box;
  }
  const remarks = node('datalist', { id: 'mi-remarks' }); document.body.append(remarks);
  const names = () => route('accounts-lists', {}).then(r => remarks.replaceChildren(...r.remarks.map(t => new Option(t))), () => { });

  /* ---- the file ---- */
  const page = { box: node('div', { class: 'mi-file' }), said: line(), sheets: node('div'), out: node('div'), open: node('div') }; let state = '', book = null;
  const choose = button('Choose the manual invoice file', () => work(choose, page.said, 'mi-file', {}, r => { book = r; page.out.replaceChildren(); page.open.replaceChildren(); sheets(r); if (r.sheets.filter(s => s.chosen).length === 1 && r.sheets.filter(s => s.ready).length === 1) read_.click(); }), { class: 'primary' });
  let read_ = button('', () => { });
  function sheets(r) {
    const form = node('form', { class: 'mi-sheets', onsubmit: e => { e.preventDefault(); read(); } }, node('strong', { text: r.name }), node('span', { class: 'sub', text: 'Sheet to read' }), ...r.sheets.map(s => { const x = check('sheet', s.name, s.chosen, s.ready ? '' : `lacks ${s.lost.join(', ')}`); x.firstChild.value = s.name; x.firstChild.disabled = !s.ready; return x; }), read_ = node('button', { class: 'primary', text: 'Read the sheet' }));
    const read = () => { const list = [...form.querySelectorAll('[name=sheet]:checked')].map(x => x.value); state = ''; return work([read_, choose], page.said, 'mi-read', { sheets: JSON.stringify(list), size: pageSize }, show); };
    page.sheets.replaceChildren(form);
  }
  const turn = pager(n => list(n)), filter = node('form', { onsubmit: e => { e.preventDefault(); list(0); } }, node('div', { class: 'filters' }, field('Subnominal', input('sub', { list: 'sub-codes', placeholder: 'All' })), field('Invoice', input('inv', { placeholder: 'Number or part' })), node('button', { text: 'Show' })));
  const list = (n = 0) => work([], page.said, 'mi-list', { ...formValues(filter), state, page: n, size: pageSize }, show);
  function show(r) {
    void names(); const n = Object.values(r.counts).reduce((a, b) => a + b, 0);
    const chips = node('div', { class: 'chip-row', role: 'group', 'aria-label': 'Result' }, ...[['', `All (${count(n)})`], ...Object.entries(r.counts).map(([k, v]) => [k, `${r.states[k]} (${count(v)})`])].map(([k, text]) => button(text, () => { state = k; void list(0); }, { 'aria-pressed': String(state === k) })));
    const every = button(`Load all complete invoices (${count(r.counts.complete || 0)})`, () => ask('Load all complete invoices', `${some(r.counts.complete, 'invoice agrees', 'invoices agree')} with OF to the cent. The documents become open lines of the Exception Pool. An invoice with a document that is there already is left out and named.`, [], 'Load them', () => ['mi-take-all', { mode: 'load' }, told]), { class: 'primary', disabled: !r.counts.complete });
    const keepAll = button('Keep everything new for cleaning', () => ask('Keep everything new for cleaning', 'All new lines of the invoices that wait go to the cleaning area. Nothing changes in the Exception Pool.', [], 'Keep them', () => ['mi-take-all', { mode: 'keep' }, told]), { disabled: !(n - (r.counts.known || 0)) });
    turn.show(r); const grid = r.total ? table(r.headers, r.rows, { primary: r.headers, actionsWidth: 80, actions: row => [button('Open', e => open(e.currentTarget, r.keys[r.rows.indexOf(row)]))] }) : node('p', { text: n ? 'No invoice with these filters.' : 'No line of the file belongs to an invoice that waits.' });
    page.out.replaceChildren(node('p', { class: 'sub', text: `${some(r.lines, 'line')} read from ${r.sheets.join(' and ')} of ${r.name}. ${some(n, 'invoice waits', 'invoices wait')} for the documents in them.` + (r.lacks.length ? ` The sheet has no column ${r.lacks.join(' and ')}.` : '') }), r.words.length ? ask_(r) : '', chips, edits() ? node('div', { class: 'pager' }, every, keepAll, words_) : '', filter, grid, turn.box,
      r.other_count ? node('details', {}, node('summary', { text: `${some(r.other_count, 'invoice')} of the file ${r.other_count === 1 ? 'does' : 'do'} not wait` }), table(r.other_head, r.others), r.other_count > r.others.length ? node('p', { class: 'sub', text: `The first ${count(r.others.length)} are shown.` }) : '') : '',
      r.bad ? node('details', {}, node('summary', { text: `${some(r.bad, 'line was', 'lines were')} not read` }), table(['Sheet', 'Row', 'Why'], r.notes)) : '');
  }
  async function told(r) {
    page.open.replaceChildren(); await list(0); fresh(); page.said.textContent = `${some(r.invoices, 'invoice')} with ${some(r.lines, 'line')} ${r.mode === 'keep' ? 'kept for cleaning' : 'loaded to the Exception Pool'}${r.subs.length ? ': ' + r.subs.join(', ') : ''}.` + (r.left_count ? ` ${some(r.left_count, 'invoice was', 'invoices were')} left, see below.` : '');
    if (r.left.length) page.open.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: 'Left to look at' }), table(r.left_head, r.left)));
  }
  async function open(b, key) {
    b.disabled = true; page.said.textContent = '';
    try { const x = await route('mi-invoice', { key }); page.open.replaceChildren(editor(x, { kept: false, shut: () => page.open.replaceChildren(), done: async text => { page.open.replaceChildren(); await list(0); fresh(); page.said.textContent = text; page.said.scrollIntoView({ block: 'center' }); } })); page.open.scrollIntoView({ block: 'start', behavior: 'smooth' }); }
    catch (e) { page.said.textContent = e.message; } finally { b.disabled = false; }
  }
  /* The words of Sale/Refund: those nobody has said the meaning of, and the whole list. */
  function ask_(r) {
    const said = line(), picks = r.words.map(([w, n]) => [w, options(node('select', { 'aria-label': `What ${w} means` }), [['', 'Choose'], ...r.meanings.map(m => [m, m])]), n]);
    const go = button('Add to the list', () => { const words = Object.fromEntries(picks.filter(p => p[1].value).map(p => [p[0], p[1].value])); if (!Object.keys(words).length) { said.textContent = 'Choose what a word means.'; return; } work(go, said, 'mi-word-save', { words: JSON.stringify(words) }, () => list(0)); }, { class: 'primary' });
    return node('section', { class: 'panel mi-words' }, node('h2', { text: 'What do these words under Sale/Refund mean?' }), node('p', { class: 'sub', text: 'The answer is remembered for every file. A refund is taken off the invoice, also when the file writes it without a minus.' }), node('div', { class: 'forms' }, ...picks.map(([w, s, n]) => field(`${w} (${some(n, 'line')})`, s)), edits() ? go : ''), said);
  }
  const words_ = button('Words for Sale and Refund', async () => {
    const r = await route('mi-words', {}).catch(e => { page.said.textContent = e.message; }); if (!r) return;
    const word = input('word', { required: true, maxlength: '60', placeholder: 'As the file has it' }), means = options(node('select', { name: 'means' }), r.meanings.map(m => [m, m]));
    ask('Words for Sale and Refund', 'What the file writes under Sale/Refund, and what it means. Capitals, dots and spaces make no difference. A word that is there already is changed.', [node('div', { class: 'forms' }, field('Word', word), field('Means', means)), table(['Word', 'Means', 'Changed by', 'Changed'], r.rows.map(x => [x[0], x[1], x[2] ? window.person(x[2]) : 'Built in', x[3] ? when(x[3]) : '']))], 'Save the word', q => ['mi-word-save', { words: JSON.stringify({ [q.word]: q.means }) }, () => list(0)]);
  });
  page.box.append(node('p', { class: 'sub', text: 'The workbook with the documents of the invoices, usually on the sheet 17029 or 17029-WP R. Its lines are found for the invoices that wait by the column Invoice/Credit Note; the Billed Amount is the amount in the currency of the invoice. A line that was loaded or kept once is not taken again from a newer file.' }), node('div', { class: 'actions' }, choose), page.sheets, page.said, page.out, page.open);

  /* ---- cleaning ---- */
  const clean = { box: node('div', { class: 'mi-clean' }), said: line(), out: node('div'), open: node('div') }, cleanTurn = pager(n => keptList(n));
  const cleanFilter = node('form', { onsubmit: e => { e.preventDefault(); void keptList(0); } }, node('div', { class: 'filters' }, field('Subnominal', input('sub', { list: 'sub-codes', placeholder: 'All' })), field('Invoice', input('inv', { placeholder: 'Number or part' })), node('button', { text: 'Show' })));
  const keptList = (n = 0) => work([], clean.said, 'mi-kept', { ...formValues(cleanFilter), page: n, size: pageSize }, r => {
    void names(); cleanTurn.show(r); label(r.total);
    clean.out.replaceChildren(r.total ? table(r.headers, r.rows, { primary: r.headers, actionsWidth: 170, actions: row => { const root = r.roots[r.rows.indexOf(row)]; return [button('Open', e => openKept(e.currentTarget, root)), edits() ? button('Take out', () => ask('Take the lines out of cleaning', `The ${some(row[7], 'line')} of invoice ${row[0]} ${row[7] === 1 ? 'is' : 'are'} forgotten here. The next file offers them again.`, [], 'Take them out', () => ['mi-forget', { roots: JSON.stringify([root]) }, async () => { clean.open.replaceChildren(); await keptList(0); }], true)) : ''].filter(Boolean); } }) : node('p', { text: 'Nothing is in cleaning. Lines come here from the manual invoice file, with "Keep for cleaning".' }), cleanTurn.box);
  });
  async function openKept(b, root) {
    b.disabled = true; clean.said.textContent = '';
    try { const x = await route('mi-kept-lines', { root }); clean.open.replaceChildren(editor(x, { kept: true, shut: () => clean.open.replaceChildren(), done: async text => { clean.open.replaceChildren(); await keptList(0); clean.said.textContent = text; clean.said.scrollIntoView({ block: 'center' }); } })); clean.open.scrollIntoView({ block: 'start', behavior: 'smooth' }); }
    catch (e) { clean.said.textContent = e.message; } finally { b.disabled = false; }
  }
  clean.box.append(node('p', { class: 'sub', text: 'Lines of invoices that are not in the Exception Pool yet. Correct them, divide them, add what is missing, and load them when they are right. Until then the invoice waits as before.' }), cleanFilter, clean.said, clean.out, clean.open);

  const fileTab = window.arMore('file', 'Manual invoice file', page.box, () => { if (book) void list(0); }), cleanTab = window.arMore('clean', 'In cleaning', clean.box, () => keptList(0));
  const label = n => { cleanTab.textContent = 'In cleaning' + (n ? ` (${count(n)})` : ''); }, fresh = () => route('mi-kept', { size: 1 }).then(r => label(r.total), () => { });
  function allowed() { fileTab.hidden = !edits(); cleanTab.hidden = !window.may('ar.invoices'); if (!cleanTab.hidden) void fresh(); }
  const before = window.shellOpen; window.shellOpen = (id, ...more) => { before?.(id, ...more); if (id === 'ar') allowed(); };
  window.showCleaning = () => { navigate('ar'); cleanTab.click(); };
})();
