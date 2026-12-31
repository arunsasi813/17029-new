/* Screens for single cases: names of the users, the result of a generation and what can be done about it,
   a month uploaded from Excel, the difference of a newer CCD file, splitting a line, notes for many lines, checks on the open pool,
   reopening offset cases, and Document 360. appearance.py adds this file after ui.js. */
(function () {
  'use strict';
  const { node, count, size, some, month } = window.ui;
  const button = (text, onclick, props = {}) => node('button', { type: 'button', text, onclick, ...props });
  const line = (props = {}) => node('p', { role: 'status', 'aria-live': 'polite', ...props });
  const doc360 = { onDoc: x => open360(x) };

  /* Runs one operation: its buttons wait, the steps and a failure show in the status line. */
  async function work(buttons, status, op, q, after) {
    const list = [].concat(buttons).filter(Boolean);
    list.forEach(b => { b.disabled = true; });
    try {
      const got = await route(op, q);
      if (got === null) return;
      const r = got && got.id && Object.keys(got).length === 1 ? await poll(got.id, status) : got;
      status.textContent = '';
      await after?.(r);
    } catch (e) { status.textContent = e.message; } finally { list.forEach(b => { b.disabled = false; }); }
  }
  const saved = status => name => { status.textContent = 'Saved ' + (name.file || name) + '.'; };
  function options(select, pairs, value) { select.replaceChildren(...pairs.map(([v, t]) => new Option(t, v))); if (value !== undefined) select.value = value; return select; }
  function field(label, input) { return node('label', {}, label, input); }
  const input = (name, props = {}) => node('input', { name, autocomplete: 'off', ...props });

  /* A list that changes many lines, in three steps: get the template, with the lines of a choice or empty, fill it in, and load it or paste
     its cells. from() starts with the filters of the Exception Pool. */
  function listSteps({ op, fill, said, more = [], file, paste, placeholder, fixed = {} }) {
    const form = node('form', { class: 'forms' }, field('Subnominal', input('sub', { list: 'sub-codes', placeholder: 'All subnominals' })), field('Period', input('period', { type: 'month' })), field('Document or invoice', input('doc', { maxlength: '150', placeholder: 'Whole number, or part with %' })), ...more);
    const get = empty => () => work([withLines, without, choose, use], said, op, { ...formValues(form), ...fixed, ...(empty ? { empty: '1' } : {}) }, r => { said.textContent = `Saved ${r.file || r}` + (r.lines ? ` with ${some(r.lines, 'line')}.` : '.'); });
    const withLines = button('Download the template with these lines', get(false), { class: 'primary' }), without = button('Download an empty template', get(true));
    const text = node('textarea', { rows: '6', spellcheck: 'false', 'aria-label': 'Cells copied from Excel', placeholder });
    const choose = button('Load the filled file', () => file([withLines, without, choose, use])), use = button('Use the pasted cells', () => paste([withLines, without, choose, use], text.value));
    form.onsubmit = e => { e.preventDefault(); withLines.click(); };
    const step = (title, ...body) => node('li', {}, node('h3', { text: title }), ...body);
    return {
      text, buttons: [withLines, without, choose, use],
      box: node('ol', { class: 'list-steps' }, step('Download the template', form, node('div', { class: 'pager', 'data-part': 'files.save' }, withLines, without)), step('Fill it in', node('p', { class: 'sub', text: fill })),
        step('Load it', node('div', { class: 'pager' }, choose), node('details', {}, node('summary', { text: 'Or paste cells from Excel' }), text, node('div', { class: 'pager' }, use)), said)),
      from(sub, period, doc) { const f = form.elements; f.sub.value = sub; f.period.value = /^\d{4}-\d{2}$/.test(period) ? period : ''; f.doc.value = doc; }
    };
  }

  /* ---- names ---- */
  let known = {}, me = '';
  const key = account => String(account || '').trim().replaceAll('/', '\\').split('\\').pop().toLowerCase();
  window.person = account => known[key(account)] ? `${known[key(account)]} (${key(account)})` : account;
  function names(r) { known = r.names || {}; if (r.account) me = r.account; }
  window.setNames = map => { known = map || known; };
  const nameForm = el('name-form'), nameStatus = el('name-status');
  function showName(r) { names(r); nameForm.elements.name.value = r.name || ''; }
  nameForm.onsubmit = e => {
    e.preventDefault();
    work(nameForm.querySelector('[type=submit]'), nameStatus, 'name-save', { name: nameForm.elements.name.value }, r => { showName(r); nameStatus.textContent = `Saved. Others see ${window.person(r.account)}.`; });
  };
  const welcomeName = input('name', { required: true, maxlength: '60', autocomplete: 'name', placeholder: 'First and last name' }), welcomeSaid = line();
  const welcomeNote = node('p');
  const welcomeGo = node('button', { class: 'primary', text: 'Save and continue' }), later = button('Ask me next time', () => welcome.close(), { hidden: true });
  const welcome = node('dialog', { id: 'welcome-dialog', 'aria-labelledby': 'welcome-title' }, node('form', { onsubmit: e => {
    e.preventDefault(); welcomeGo.disabled = true; welcomeSaid.textContent = '';
    route('name-save', { name: welcomeName.value }).then(r => { showName(r); welcome.close(); }, error => {
      welcomeSaid.textContent = error.message;
      later.hidden = /^Enter your name/.test(error.message);  // a shared folder that cannot be reached must not lock the user out
    }).finally(() => { welcomeGo.disabled = false; });
  } }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { id: 'welcome-title', text: 'What is your name?' }), welcomeNote)),
    node('div', { class: 'dialog-body' }, field('Name', welcomeName)), node('div', { class: 'dialog-foot' }, welcomeSaid, later, welcomeGo)));
  welcome.addEventListener('cancel', e => { if (later.hidden) e.preventDefault(); });
  document.body.append(welcome);
  async function askName() {
    try {
      const r = await route('names', {}); showName(r);
      if (r.name) return;
      welcomeNote.textContent = `Everyone in this workspace sees it beside your changes, locks and uploads. You are signed in as ${r.account}. You can change it in Settings.`;
      welcome.showModal(); welcomeName.focus();
    } catch (e) { /* an account that is not enabled has no name to give */ }
  }

  /* ---- generation: the result, and what can be done about it ---- */
  const form = el('append'), out = el('append-out'), said = form.querySelector('.status'), go = form.querySelector('[type=submit]'), toExcel = el('export-xlsx');
  let asked = null;
  const RUN = ['Subnominal', 'Period', 'Status', 'OF rows', 'Detail rows', 'Net OF AED', 'Generated AED', 'Difference AED', 'Blocking checks'];
  const DETAIL = ['Subnominal', 'Period', 'Type', 'Branch', 'Document', 'OF DOC', 'Invoice', 'Sale/Refund', 'Currency', 'Charged', 'Billed', 'AED', 'Source file', 'Source month', 'Source line(s)', 'OF GL Date', 'CCD Billing Currency', 'OF Currency Conv Rate'];
  const DETAIL_MAIN = ['Subnominal', 'Period', 'Branch', 'Document', 'OF DOC', 'Invoice', 'Sale/Refund', 'Currency', 'AED', 'Source file'];
  function source(g) {
    if (g.page === 'ccd-diff') { ccdWanted = g.month; return navigate(g.page); }
    navigate(g.page);
    document.querySelector(`#page-${g.page} [data-files="${g.page === 'rates' ? 'Exchange rates' : 'Any'}"]`)?.click();
  }
  function advice(r) {
    if (!r.advice.length && !r.treat.length) return null;
    const ticked = new Set();
    const again = button('Generate again with the ticked solutions', () => generate({ ...asked, treat: [...r.treat, ...ticked].join(',') }), { class: 'primary', disabled: true });
    const tick = (f, x) => node('label', { class: 'inline-switch solution' }, node('input', { type: 'checkbox', value: f, onchange: e => {
      e.target.checked ? ticked.add(f) : ticked.delete(f);
      for (const other of box.querySelectorAll(`input[value="${f}"]`)) other.checked = e.target.checked;  // one choice for the whole run
      again.disabled = !ticked.size;
    } }), node('span', {}, node('strong', { text: x.label }), node('small', { text: x.effect })));
    const card = a => node('article', { class: 'advice' },
      node('h3', {}, a.title, node('span', { class: 'chip', text: `${a.sub} ${month(a.period)}` })),
      node('p', { class: 'advice-size', text: [some(a.count, 'case'), a.aed == null ? '' : `AED ${amount(a.aed)}`, a.refs.length && a.refs[0] !== a.sub ? 'e.g. ' + a.refs.join(', ') : ''].filter(Boolean).join(' · ') }),
      node('p', { class: 'sub', text: a.text }), node('ul', {}, ...a.steps.map(t => node('li', { text: t }))),
      a.go.length ? node('div', { class: 'pager' }, ...a.go.map(g => button(g.label, () => source(g)))) : null,
      ...(asked ? a.fixes.map(f => tick(f, r.fixes[f])) : []));
    const box = node('section', { class: 'advice-list', 'aria-label': 'What can be done' }, node('h2', { text: r.advice.length ? 'What can be done' : 'Solutions used' }),
      r.treat.length ? node('p', { class: 'sub', text: 'Used in this draft: ' + r.treat.map(f => TREATED[f] || f).join('; ') + '.' }) : null,
      ...r.advice.map(card), asked && r.advice.some(a => a.fixes.length) ? node('div', { class: 'pager' }, again) : null);
    return box;
  }
  const TREATED = { interim: 'the interim CCD of a month without its official file', placeholder: 'lines without a document shown as 123456789', part: 'the CCD lines that are there, the difference waiting as one line', ccd: 'invoices taken as OF booked them', 'of-lines': 'the difference taken from OF by SLP reference', repeats: 'repeated SLP lines left out', zero: 'a month without postings taken as no movement' };
  function block(title, headers, rows, note, open) {
    if (!rows.length) return null;
    return node('details', { class: 'run-part', open }, node('summary', { text: `${title} (${rows.length >= 200 ? 'first 200' : count(rows.length)})` }), note ? node('p', { class: 'sub', text: note }) : null, table(headers, rows, doc360));
  }
  /* Which exchange rate converts the invoices in foreign currency (rates.WAYS): two ticks, of which one at most is set. */
  const every = el('rate-file'), where = el('rate-differ'), RATES = {
    differ: 'The OF rate is used. Where it does not give the AED booked in OF, the uploaded rate is taken if it comes nearer.',
    file: 'The uploaded rate of the month of the invoice is used, or else that of the accounting month. The OF rate is used only where no rate is uploaded.',
    of: 'Nothing ticked: the OF rate is used for every invoice, also where a difference is left.' };
  const way = () => every.checked ? 'file' : where.checked ? 'differ' : 'of';
  function setWay(to, keep) { every.checked = to === 'file'; where.checked = to === 'differ'; el('rate-said').textContent = RATES[to]; if (keep) route('save-appearance', { gen_rates: to }).catch(() => {}); }
  every.onchange = () => setWay(every.checked ? 'file' : 'of', true); where.onchange = () => setWay(where.checked ? 'differ' : 'of', true);
  /* These two stay as they are until somebody changes them, also after the app was closed. */
  const STAY = { interim_ccd: 'gen_interim', ccd_part: 'gen_part' };
  for (const [name, key] of Object.entries(STAY)) form.elements[name].onchange = () => route('save-appearance', { [key]: form.elements[name].checked ? '1' : '0' }).catch(() => {});
  window.generatePrefs = p => { for (const [name, key] of Object.entries(STAY)) form.elements[name].checked = p[key] === '1'; };
  window.ratesWay = to => setWay(RATES[to] ? to : 'differ'); setWay('differ');
  /* The exchange difference of the draft, and what it would be the other ways. */
  function exchange(r) {
    const x = r.exchange; if (!x) return null;
    const size = w => Math.abs(Number(w.aed)), full = x.ways.filter(w => !w.without), least = full.length && full.some(w => size(w) !== size(full[0])) ? Math.min(...full.map(size)) : null;
    const periods = r.summary.map(s => s[1]).sort(), scope = asked || { subs: [...new Set(r.summary.map(s => s[0]))].join(', '), from_period: periods[0], to_period: periods.at(-1) };
    const card = w => node('article', { class: 'way', 'data-used': w.way === x.way ? '' : null }, node('h3', { text: w.name }),
      node('p', { class: 'way-aed' }, node('strong', { text: amount(w.aed) }), ' AED', least !== null && size(w) === least && !w.without ? node('span', { class: 'chip', 'data-tone': 'good', text: 'Lowest' }) : null),
      node('p', { class: 'sub', text: `${count(w.differ)} of ${some(x.invoices, 'invoice')} differ${w.without ? `; ${count(w.without)} without a usable rate` : ''}` }),
      w.way === x.way ? node('span', { class: 'chip', text: 'Used in this draft' }) : button('Generate again with this', () => { setWay(w.way, true); generate({ ...scope, treat: r.treat.join(','), rates: w.way }); }));
    const lacks = x.lacking.length ? node('p', { class: 'sub' }, `No uploaded rate for ${x.lacking.slice(0, 6).map(([ccy, m, n]) => `${ccy} ${month(m)} (${some(n, 'invoice')})`).join(', ')}${x.lacking.length > 6 ? ` and ${x.lacking.length - 6} more` : ''}. The OF rate counts for these in every column. `,
      button('Load exchange rates', () => source({ page: 'rates' }), { 'data-part': 'rates.load' })) : null;
    return node('section', { class: 'exchange', 'aria-label': 'Exchange difference' }, node('h2', { text: 'Exchange difference' }),
      node('p', { class: 'sub', text: 'What the draft gives for the invoices in foreign currency minus the AED booked in OF, with each choice of exchange rate.' }), node('div', { class: 'ways' }, ...x.ways.map(card)), lacks,
      node('details', { class: 'run-part' }, node('summary', { text: `By currency (${count(x.by.length)})` }), table(x.by_headers, x.by.map(b => b.map((v, i) => i === 3 ? count(v) : v)))),
      x.rows.length ? node('details', { class: 'run-part' }, node('summary', { text: `Invoices with a difference (${x.count > x.rows.length ? `the largest ${count(x.rows.length)} of ${count(x.count)}` : count(x.count)})` }), table(x.headers, x.rows, { ...doc360, primary: ['Subnominal', 'Period', 'Invoice Number', 'Currency', 'Billed amount', 'OF AED', 'Exchange difference (AED)', 'Rate used', 'Rate source'] })) : null);
  }
  /* The invoices that do not agree with CCD, with what OF and CCD have, and the CCD lines behind them. */
  const SHORT = ['Subnominal', 'Period', 'Invoice Number', 'Currency', 'OF entered', 'CCD entered', 'OF minus CCD, entered', 'OF AED', 'CCD AED', 'OF minus CCD, AED', 'Result', 'In this draft'];
  const CARD = ['Invoice Number', 'Document Number', 'Sale/Refund', 'Currency', 'Billed amount (signed)', 'Billed AED', 'CCD month', 'OF entered of the invoice', 'OF AED of the invoice', 'CCD entered of the invoice', 'OF minus CCD, entered'];
  function unmatchedCCD(r) {
    if (!r.invoices) return block('Unmatched CCD', r.unmatched_headers, r.unmatched, 'Amounts under Invoice expected, CCD billed found and Still required are invoice totals, repeated for each contributing OF line.');  // a month from Excel
    const all = r.totals.filter(t => t[6]), told = line(), save = button('Download the issues and CCD details (.xlsx)', () => work(save, told, 'run-issues', { run: r.run }, x => { told.textContent = `Saved ${x.name}.`; }), { class: 'primary', 'data-part': 'files.save' });
    if (!all.length) return r.issues.length ? node('div', { class: 'pager' }, save, told) : null;
    const part = (title, headers, rows, primary, of) => node('details', { class: 'run-part', open: title.startsWith('Invoices') }, node('summary', { text: `${title} (${of === Infinity ? `first ${count(rows.length)}` : of > rows.length ? `first ${count(rows.length)} of ${count(of)}` : count(rows.length)})` }), table(headers, rows, { ...doc360, primary }));
    return node('section', { class: 'exchange', 'aria-label': 'Invoices not matched with CCD' }, node('h2', { text: 'Invoices not matched with CCD' }),
      ...all.map(t => node('p', {}, node('strong', { text: `${t[0]} ${month(t[1])}: ` }), `${count(t[6])} of ${some(t[2], 'invoice')} ${t[6] === 1 ? 'does' : 'do'} not agree. OF has AED ${amount(t[7])} for ${t[6] === 1 ? 'it' : 'them'}, the CCD files AED ${amount(t[8])}: the difference is `, node('strong', { text: `AED ${amount(t[9])}` }), '.')),
      node('p', { class: 'sub', text: 'This difference is what the Input File Review shows for the same files, apart from cents of rounding. An invoice that does not agree is left out of the draft as a whole, so the draft can miss much more than this. Tick "Take the CCD lines of an invoice that does not agree" above to have only the difference waiting.' }),
      node('div', { class: 'pager' }, save, told),
      part('Invoices, OF beside CCD', r.invoice_headers, r.invoices, SHORT, all.reduce((n, t) => n + t[6], 0)), r.cards.length ? part('CCD lines of these invoices, with the OF value', r.card_headers, r.cards, CARD, r.cards.length < 200 ? r.cards.length : Infinity) : null);
  }
  function showRun(r) {
    latestRun = r.run; void syncRelease(r.run);
    const edit = r.summary.map(([sub, period]) => [sub + '|' + period, `${sub} ${month(period)}`]), pick = options(node('select', { 'aria-label': 'Month to edit in Excel' }), edit), note = line();
    pick.hidden = edit.length < 2;
    const save = button(edit.length < 2 ? 'Edit this draft in Excel' : 'Edit in Excel', () => { const [sub, period] = pick.value.split('|'); work(save, note, 'manual-template', { sub, period, run: r.run }, name => { note.textContent = `Saved ${name}. Correct it, then upload it above under "Upload the exceptions of a month from Excel".`; el('month-panel').open = true; }); }, { 'data-part': 'generate.manual files.save' });
    out.replaceChildren(node('h2', { text: r.manual ? 'Uploaded month' : 'Run summary' }), table(RUN, r.summary), node('div', { class: 'pager' }, pick, save, note),
      ...[exchange(r), advice(r),
        block('Differences by reference', r.difference_headers, r.differences, 'Where the draft and OF do not agree, reference by reference.', r.differences.length <= 25),
        unmatchedCCD(r),
        block('Issues', ['Subnominal', 'Period', 'Issue', 'Reference', 'Description'], r.issues)].filter(Boolean),
      ...(r.detail.length ? [node('h2', { text: 'Exception detail' + (r.detail.length >= 200 ? ' (first 200)' : '') }), table(DETAIL, r.detail, { ...doc360, primary: DETAIL_MAIN })] : []));
    toExcel.disabled = false;
  }
  /* A generation whose screen was left. */
  window.runDrawn = r => { showRun(r); said.textContent = r.advice.length ? 'Generation finished. See what can be done below, or release a month that ties.' : 'Generation finished. Review it, then release it below.'; };
  async function generate(q) {
    let started = false; asked = q; latestRun = null; toExcel.disabled = go.disabled = true; el('release-box').hidden = true; out.replaceChildren();
    try {
      const j = await route('generate', q); started = true;
      const r = await poll(j.id, said); showRun(r);
      said.textContent = r.advice.length ? 'Generation finished. See what can be done below, or release a month that ties.' : 'Generation finished. Review it, then release it below.';
      said.scrollIntoView({ block: 'nearest' });
    } catch (e) {
      said.textContent = e.message;
      if (started) {  // the generation itself failed: the month can still be loaded from Excel
        said.textContent += ' If this cannot be corrected, upload the month from Excel below.';
        if (!/[\s,;]/.test(q.subs.trim()) && q.from_period === q.to_period) { monthForm.elements.sub.value = q.subs.trim(); monthForm.elements.period.value = q.from_period; }
        el('month-panel').open = true;
      }
    } finally { go.disabled = false; }
  }
  form.onsubmit = e => { e.preventDefault(); generate({ ...formValues(form), rates: way() }); };
  toExcel.onclick = () => work([toExcel, go], said, 'export', { run: latestRun }, r => { said.textContent = `Saved ${r.name}. The workbook identifies any blocked scopes.`; });

  /* ---- a month uploaded from Excel ---- */
  const monthSaid = line(), monthConfirm = node('div', { class: 'confirm', hidden: true });
  const monthForm = node('form', {}, node('div', { class: 'forms' }, field('Subnominal', input('sub', { list: 'sub-codes', placeholder: 'M164' })), field('Month', input('period', { type: 'month' })),
    field('Reason for the upload', input('reason', { maxlength: '500', placeholder: 'e.g. SLP file of the month is not available' }))));
  const monthTemplate = button('Download the template', () => work(monthTemplate, monthSaid, 'manual-template', { sub: monthForm.elements.sub.value, period: monthForm.elements.period.value }, name => { monthSaid.textContent = `Saved ${name}. Fill the Setup and Exceptions sheets, then upload it.`; }), { 'data-part': 'files.save' });
  const monthLoad = node('button', { text: 'Upload the filled template' });
  monthForm.append(node('div', { class: 'pager' }, monthTemplate, monthLoad), monthSaid);
  monthForm.onsubmit = e => {
    e.preventDefault(); monthConfirm.hidden = true;
    work([monthLoad, monthTemplate], monthSaid, 'manual-load', { reason: monthForm.elements.reason.value }, r => {
      if (!r.extra) { asked = null; showRun(r); monthSaid.textContent = `${r.manual} is loaded as a draft. Check it against OF below, then release it like a generated month.`; said.textContent = ''; return; }
      const add = button(`Add ${some(r.rows, 'line')}`, () => work(add, monthSaid, 'manual-add', { sha: r.sha, confirm: '1' }, x => { monthConfirm.hidden = true; monthSaid.textContent = `${some(x.added, 'line')} added to ${x.sub} ${month(x.period)}.`; }), { class: 'primary' });
      monthConfirm.replaceChildren(node('p', { text: `${r.sub} ${month(r.period)} is already released. The ${some(r.rows, 'line')} of ${r.name} total 0.00, so they can be added to the Exception Pool without changing its balance.${r.unread || ''}` }), node('div', { class: 'pager' }, add, button('Cancel', () => { monthConfirm.hidden = true; })));
      monthConfirm.hidden = false;
    });
  };
  el('month-box').append(node('p', { class: 'sub', text: 'Use this when a month cannot be generated, when its files are missing or wrong, or when lines must be entered by hand. The upload is checked against OF and becomes a draft; nothing reaches the pool until you release it. For a month already released, lines that total 0.00 can be added.' }), monthForm, monthConfirm);

  /* ---- split one line ---- */
  const cents = t => { const m = /^([+-]?)(\d*)(?:\.(\d{0,2}))?$/.exec(String(t ?? '').replace(/[,\s]/g, '').replace(/^\((.*)\)$/, '-$1')); return m && (m[2] || m[3]) ? BigInt(m[1] + (m[2] || '0') + (m[3] || '').padEnd(2, '0')) : null; };
  const plain = n => { const s = String(n < 0n ? -n : n).padStart(3, '0'); return (n < 0n ? '-' : '') + s.slice(0, -2) + '.' + s.slice(-2); };
  const splitBody = node('div', { class: 'split-body' }), splitFoot = node('div', { class: 'pager split-foot' }), splitTitle = node('h2', { id: 'split-title' }), splitNote = node('p');
  const splitBox = el('split-panel'), splitAsk = el('split-lookup'), splitAsked = el('split-status');
  splitBox.append(node('div', { class: 'split-head' }, splitTitle, splitNote), splitBody, splitFoot);
  function closeSplit() { splitBox.hidden = true; splitAsk.elements.sub.value = ''; }
  async function afterSplit(text, more = null) {
    closeSplit(); lineEdit = null; annEdit.hidden = true; annLookup.elements.uid.value = splitAsk.elements.uid.value = '';
    await splits(); splitAsked.replaceChildren(text, ...(more ? [' ', more] : []));
  }
  /* at: where the editor stands. at.rest: what the parts leave over stays pending (receivables). */
  const inPool = { box: splitBox, title: splitTitle, note: splitNote, body: splitBody, foot: splitFoot, close: closeSplit, done: afterSplit };
  function parts(r, at = inPool) {
    const total = cents(r.aed), entered = cents(r.fc), foreign = entered !== null && !(r.ccy === 'AED' && entered === total);  // an AED line has one amount
    const rate = foreign && entered ? (Number(total) / Number(entered)).toFixed(6).replace(/0+$/, '').replace(/\.$/, '') : '';
    const rows = node('tbody'), status = line(), left = node('strong');
    const reason = input('reason', { maxlength: '500', 'aria-label': 'Reason for the split' }), go = button('Split line', save, { class: 'primary' }), last = button(at.rest ? 'Give the rest to the last document' : 'Put the rest in the last part', rest);
    const COLS = [['doc', 'Document', r.doc], ['inv', 'Invoice', r.inv], ['fc', 'Entered value ' + (r.ccy || ''), ''], ['aed', 'AED', ''], ['tag', 'Sale / Refund', r.tag], ['comment', 'Comment', ''], ['order', 'Order code', '']].filter(c => c[0] === 'fc' ? foreign : c[0] !== 'inv' || !at.rest);
    const twice = node('div', { class: 'confirm', hidden: true }), accept = input('accept', { maxlength: '500' });  // documents that are there already
    function add(v = {}) {
      const cells = COLS.map(([k, label, hint]) => {
        const x = k === 'tag' ? options(node('select', {}), [['', r.tag ? `As the line (${r.tag})` : 'Blank'], ['Sale', 'Sale'], ['Refund', 'Refund'], ['Others', 'Others']]) : input(k, { placeholder: hint || null, inputmode: k === 'fc' || k === 'aed' ? 'decimal' : null, spellcheck: 'false', maxlength: k === 'comment' ? '2000' : '200' });
        x.dataset.part = k; x.setAttribute('aria-label', label); if (v[k]) x.value = k === 'tag' ? v[k][0].toUpperCase() + v[k].slice(1).toLowerCase() : v[k];
        x.oninput = () => { if (k === 'aed' && foreign) { if (x.value.trim()) delete tr.dataset.auto; else tr.dataset.auto = '1'; } price(); tally(); };
        return node('td', { class: k === 'fc' || k === 'aed' ? 'amount' : null }, x);
      });
      const tr = node('tr', { 'data-auto': foreign && !v.aed ? '1' : null }, ...cells, node('td', {}, button('×', () => { tr.remove(); price(); tally(); }, { class: 'close-x', 'aria-label': 'Remove this part' })));
      rows.append(tr); price(); return tr;
    }
    /* The AED of a part follows its entered value at the rate of the line, until somebody types it. When the entered values are complete the
       largest part takes what rounding leaves, as split.py does it. */
    const abs = n => n < 0n ? -n : n, share = fc => { const n = fc * total, d = entered, half = abs(d) / 2n, q = (abs(n) + half) / abs(d); return (n < 0n) === (d < 0n) ? q : -q; };
    function price() {
      if (!foreign || !entered) return; const all = [...rows.rows].map(tr => ({ tr, fc: tr.querySelector('[data-part=fc]'), aed: tr.querySelector('[data-part=aed]') })), own = all.filter(x => x.tr.dataset.auto === '1');
      for (const x of own) { const fc = cents(x.fc.value); x.is = fc === null ? null : share(fc); }
      const some = own.filter(x => x.is !== null), whole = all.length && all.every(x => cents(x.fc.value) !== null) && all.reduce((n, x) => n + cents(x.fc.value), 0n) === entered;
      if (whole && some.length) { const big = some.reduce((a, b) => abs(b.is) > abs(a.is) ? b : a); big.is += total - all.reduce((n, x) => n + (x.is ?? cents(x.aed.value) ?? 0n), 0n); }
      for (const x of own) x.aed.value = x.is === null ? '' : plain(x.is);
    }
    const get = () => [...rows.rows].map(tr => Object.fromEntries([...tr.querySelectorAll('[data-part]')].map(x => [x.dataset.part, x.value.trim()])));
    const sent = () => [...rows.rows].map((tr, i) => { const p = get()[i]; return tr.dataset.auto === '1' && p.fc ? { ...p, aed: '' } : p; });  // the app works these out again
    const sum = k => get().reduce((n, p) => n + (cents(p[k]) ?? 0n), 0n);
    function tally() {
      if (!twice.hidden) { twice.hidden = true; accept.value = ''; go.textContent = 'Split line'; }
      const gap = total - sum('aed'), typed = get().some(p => p.fc), fc = typed && entered !== null ? entered - sum('fc') : 0n;
      if (at.rest) {
        const any = get().some(p => p.aed), open = gap === 0n && fc !== 0n;
        left.textContent = open ? `Still to allot: ${r.ccy} ${amount(plain(fc))}` : gap === 0n ? 'Complete: the whole line goes to documents.' : `${typed ? `${r.ccy} ${amount(plain(fc))}, AED ` : 'AED '}${amount(plain(gap))} stays pending.`;
        left.dataset.tone = open ? 'wait' : 'good'; go.disabled = open || !any; return;
      }
      left.textContent = gap === 0n && fc === 0n ? 'The parts agree with the line.' : 'Still to allot: ' + [gap !== 0n ? `AED ${amount(plain(gap))}` : '', fc !== 0n ? `${r.ccy} ${amount(plain(fc))}` : ''].filter(Boolean).join(' and ');
      left.dataset.tone = gap === 0n && fc === 0n ? 'good' : 'wait'; go.disabled = gap !== 0n || fc !== 0n || rows.rows.length < 2;
    }
    function rest() {
      const cell = (k, of) => { const x = rows.lastElementChild?.querySelector(`[data-part=${k}]`); if (x) x.value = plain(of - sum(k) + (cents(x.value) ?? 0n)); };
      if (!rows.rows.length) add(); const tr = rows.lastElementChild;
      if (foreign && (get().some(p => p.fc) || !get().some(p => p.aed))) { tr.dataset.auto = '1'; cell('fc', entered); price(); } else cell('aed', total);
      tally();
    }
    function paste(text) {
      const lines = text.split(/\r?\n/).filter(t => t.trim()).map(t => t.split('\t').map(x => x.trim()));
      if (lines.length && !lines[0].some(x => cents(x) !== null && /\d/.test(x))) lines.shift();  // the headings
      if (!lines.length) return;
      for (const tr of [...rows.rows]) if (![...tr.querySelectorAll('input')].some(x => x.value.trim())) tr.remove();
      // two columns are document and AED, three have the entered value or the invoice between them, more follow the columns above
      const order = lines[0].length <= 2 ? ['doc', foreign ? 'fc' : 'aed'] : lines[0].length === 3 ? foreign ? ['doc', 'fc', 'aed'] : at.rest ? ['doc', 'aed', 'comment'] : ['doc', 'inv', 'aed'] : COLS.map(c => c[0]);
      for (const cells of lines.slice(0, 2000)) add(Object.fromEntries(order.map((k, i) => [k, cells[i] || ''])));
      area.value = ''; tally(); status.textContent = `${some(Math.min(lines.length, 2000), 'part')} pasted.`;
    }
    const area = node('textarea', { rows: '4', spellcheck: 'false', 'aria-label': 'Cells copied from Excel', placeholder: `Document, ${foreign ? 'Entered value' : 'AED'}\nor ${foreign ? 'Document, Entered value, AED' : at.rest ? 'Document, AED, Comment' : 'Document, Invoice, AED'}\nor all the columns above` });
    function save() {
      if (!reason.value.trim()) { status.textContent = 'Enter a reason.'; return reason.focus(); }
      const send = { uid: r.line_uid, parts: JSON.stringify(at.rest ? sent().filter(p => p.doc || p.aed || p.fc) : sent()), reason: reason.value };
      if (at.rest) return work([go, last], status, 'ar-split', { ...send, accept: accept.value }, x => {
        if (!x.duplicates) return at.done(`${some(x.count, 'document')} split off` + (x.left ? `; AED ${amount(x.left)} stays pending as the rest of the line.` : '; nothing of the line is left.') + ' A split can be undone while its lines are open.');
        twice.replaceChildren(node('p', {}, node('strong', { text: r.branch === 'SLP' ? `${some(x.count, 'document is', 'documents are')} in the SLP lines already, with the same amount` : `${some(x.count, 'document is a receivable', 'documents are receivables')} already` }), ', or typed twice. Correct the parts above, or take them all the same and say why.'),
          table(x.headers, x.duplicates, doc360), field('Reason to accept the duplicates', accept));
        twice.hidden = false; go.textContent = 'Split with these duplicates'; accept.focus();
      });
      work([go, last], status, 'line-split', { uid: r.line_uid, parts: JSON.stringify(sent()), reason: reason.value }, x => at.done(`Line ${r.line_uid} is split into ${x.count} parts.`, window.may('manual.match') ? button('Match them in Manual Reco', () => window.manualShow(x.sub, { uid: r.line_uid })) : null));
    }
    at.title.textContent = 'Line ' + r.line_uid; at.note.textContent = `${r.sub} · ${month(r.period)} · ${r.doc || r.inv || r.ofdoc || r.line_uid} · AED ${amount(r.aed)}` + (r.fc && r.ccy !== 'AED' ? ` · ${r.ccy} ${amount(r.fc)}` : '') + (r.gl_date ? ` · GL date ${r.gl_date}` : '');
    add(); if (!at.rest) add();
    const fill = at.rest && r.branch !== 'SLP' && window.may('ar.ccd') ? button('Fill in from the CCD files', () => work([fill, go], status, 'ar-suggest', { uid: r.line_uid }, x => {
      if (!x.parts.length) { status.textContent = 'The loaded CCD files have no document for this invoice.'; return; }
      rows.replaceChildren(); for (const [doc, fc, aed, tag] of x.parts.slice(0, 2000)) add({ doc, ...(foreign ? { fc } : {}), aed, tag }); tally();
      status.textContent = x.complete ? `The CCD files have the whole of it: ${some(x.parts.length, 'document')}.` : `The CCD files have ${some(x.parts.length, 'document')}, but not for the whole amount. Take out what does not belong.`;
    })) : null;
    at.body.replaceChildren(window.valuesOf(r), at.rest ? node('p', { class: 'sub', text: `Give the documents their amounts, all of them or only those you know. What is left stays pending as the rest of the ${r.branch === 'SLP' ? 'manual item' : 'invoice'}.${foreign ? ` Enter the amount in ${r.ccy}: the AED follows at the rate of the line (${rate}), and you can still change it.` : ''}${r.done ? ` ${some(r.done, 'document was', 'documents were')} split off before, from AED ${amount(r.whole)}.` : ''}` }) : node('p', { class: 'sub', text: `The parts must total the line. The document of a part can be a new number that is not in the pool. A blank document, invoice or Sale / Refund is taken from the line.${foreign ? ` Enter the amount in ${r.ccy}: the AED follows at the rate of the line (${rate}), and you can still change it.` : ''}` }),
      node('div', { class: 'table-wrap' }, node('table', { class: 'keep split-table' }, node('thead', {}, node('tr', {}, ...COLS.map(([k, label]) => node('th', { scope: 'col', class: k === 'fc' || k === 'aed' ? 'amount' : null, text: label })), node('th', { 'aria-label': 'Remove' }))), rows)),
      node('div', { class: 'pager' }, button(at.rest ? 'Add a document' : 'Add a part', () => { add().querySelector('input').focus(); tally(); }), last, fill || '', left),
      node('details', {}, node('summary', { text: 'Paste the parts from Excel' }), area, node('div', { class: 'pager' }, button('Use the pasted cells', () => paste(area.value)))), field('Reason', reason), twice);
    at.foot.replaceChildren(go, at.rest && r.split ? button('Undo the split before', () => undo(r, at)) : '', button('Cancel', at.close), status); tally();
  }
  function undo(r, at = inPool) {
    const s = r.split, status = line(), reason = input('reason', { maxlength: '500' });
    const go = button('Undo the split', () => { if (!reason.value.trim()) { status.textContent = 'Enter a reason.'; return reason.focus(); } work(go, status, 'line-join', { uid: s.parts[0][0], reason: reason.value }, x => at.done(`The ${x.parts} parts are one line again: ${x.line_uid}.`)); }, { class: 'primary' });
    at.title.textContent = r.line_uid === s.line_uid ? 'A split line' : 'A part of a split line'; at.note.textContent = `Line ${s.line_uid}, ${s.doc || 'no document'}, AED ${amount(s.aed)}: split by ${window.person(s.actor)}. ${s.reason}`;
    at.body.replaceChildren(table(['Line ID', 'Document', 'Entered value', 'AED', 'State'], s.parts.map(x => [...x.slice(0, 4), { open: 'Open', pending: 'Pending', offset: 'Offset', superseded: 'Split again' }[x[4]] || x[4]])), node('p', { class: 'sub', text: 'The split can be undone while every part is open.' }), field('Reason', reason));
    at.foot.replaceChildren(go, r.line_uid === s.line_uid ? '' : button('Split this part further', () => parts(r, at)), button('Cancel', at.close), status);
  }
  async function openSplit(uid) {
    splitAsk.elements.uid.value = uid; closeSplit(); splitAsked.textContent = '';
    try {
      const r = await route('split-read', { uid }); r.split ? undo(r) : parts(r);
      splitAsk.elements.sub.value = r.sub; splitAsk.elements.sub.dispatchEvent(new Event('change', { bubbles: true }));  // the banner of a locked subnominal
      splitBox.hidden = false; splitBody.querySelector('input:not([type=hidden])')?.focus({ preventScroll: true });
    } catch (e) { splitAsked.textContent = e.message; }
  }
  splitAsk.onsubmit = e => { e.preventDefault(); openSplit(splitAsk.elements.uid.value.trim()); };
  el('line-split-open').onclick = () => { if (!lineEdit) return; const uid = lineEdit.line_uid; navigate('pool-split'); openSplit(uid); };
  const splitSaid = line(), splitList = node('div');
  async function splits() {
    await work(null, splitSaid, 'split-list', {}, r => {
      const lists = new Map(r.rows.map((row, i) => [row, r.lists[i]]));
      const open = (x, row) => lists.get(row) ? button(x, () => openList(row, lists.get(row)), { class: 'line-link' }) : button(shortID(x), () => { openSplit(x); window.scrollTo(0, 0); }, { class: 'line-link', title: x });
      splitList.replaceChildren(...(r.rows.length ? [table(r.headers, r.rows, { ...doc360, cells: { 'Line ID': open } })] : []));
      splitSaid.textContent = r.rows.length ? 'Click a Line ID or a list to see the parts and undo the split.' : 'No line has been split yet.';
    });
  }
  el('splits-box').append(splitSaid, splitList);
  /* The splits that one Excel list made: they can be undone together. */
  async function openList([at, sub, name, , aed, , reason, actor], list) {
    closeSplit(); splitAsked.textContent = '';
    try {
      const r = await route('split-list', { of: list.id }), status = line(), why = input('reason', { maxlength: '500' });
      const go = button('Undo the splits of this list', () => { if (!why.value.trim()) { status.textContent = 'Enter a reason.'; return why.focus(); }
        work(go, status, 'split-back', { id: list.id, reason: why.value }, x => afterSplit(`${some(x.done, 'line is', 'lines are')} whole again.` + (x.left_count ? ` ${some(x.left_count, 'line stays', 'lines stay')} split: ${x.left.slice(0, 3).map(l => l.join(': ')).join('; ')}` : ''))); }, { class: 'primary' });
      splitTitle.textContent = name; splitNote.textContent = `${sub} · AED ${amount(aed)} · split ${at} by ${window.person(actor)}. ${reason}`;
      splitBody.replaceChildren(table(r.headers.slice(1, 6), r.rows.map(x => x.slice(1, 6)), { ...doc360, onID: uid => openSplit(uid) }), ...(list.live && window.may('pool.splits') ? [node('p', { class: 'sub', text: 'A line can be put back together while every one of its parts is open.' }), field('Reason', why)] : []));
      splitFoot.replaceChildren(list.live && window.may('pool.splits') ? go : '', button('Close', closeSplit), status);
      splitBox.hidden = false; splitBox.scrollIntoView({ block: 'nearest' });
    } catch (e) { splitAsked.textContent = e.message; }
  }

  /* ---- many lines split from an Excel list ---- */
  /* fixed: added to what the template asks for. told: what is said when it is done. */
  function manySplits({ placeholder, fill, fixed = {}, rest: restText, done }) {
  const manySaid = line(), manyPlan = node('div'), manyTimes = options(node('select', { name: 'times' }), [2, 3, 4, 5, 10].map(n => [String(n), `${n} rows`]), '2');
  const loaded = (op, q) => buttons => { manyPlan.replaceChildren(); return work(buttons, manySaid, op, q, () => work(buttons, manySaid, 'split-check', {}, r => drawMany(r, false))); };
  const many = listSteps({
    op: 'split-template', said: manySaid, more: [field('Rows for each line', manyTimes)], placeholder, fill, fixed,
    file: loaded('split-file', {}), paste: (buttons, text) => loaded('split-paste', { text })(buttons)
  });
  function drawMany(r, keep) {
    const status = line(), reason = input('reason', { maxlength: '500', placeholder: 'Kept with each split' }), rest = node('input', { type: 'checkbox' }); rest.checked = keep;
    rest.onchange = () => work([go, rest, ...many.buttons], status, 'split-check', { keep: rest.checked ? '1' : '0' }, x => { const typed = reason.value; drawMany(x, rest.checked); manyPlan.querySelector('[name=reason]').value = typed; });
    const go = button(r.lines ? `Split ${some(r.lines, 'line')}` : 'Nothing to split', () => {
      if (!reason.value.trim()) { status.textContent = 'Enter a reason.'; return reason.focus(); }
      work([go, rest, ...many.buttons], status, 'split-apply', { proof: r.proof, reason: reason.value }, async d => { manyPlan.replaceChildren(); many.text.value = ''; await done(); manySaid.textContent = `${some(d.lines, 'line is', 'lines are')} split into ${some(d.parts, 'part')}. The list can be undone under Exception Pool > Split lines > Latest splits.`; });
    }, { class: 'primary' });
    go.disabled = !r.lines;
    const say = [r.lines ? `${some(r.lines, 'line')} of AED ${amount(r.aed)} would be split into ${count(r.parts)} parts.` : 'No line would be split.', r.rest ? `On ${some(r.rest, 'line')} what the parts leave over stays a line of its own.` : '', r.flipped ? `On ${some(r.flipped, 'negative line')} the amounts were typed without the minus and are taken as negative.` : '',
      r.empty ? `${some(r.empty, 'row')} without a part ${r.empty === 1 ? 'was' : 'were'} not read.` : '', r.problems ? `${some(r.problems, 'problem')}: these lines stay as they are.` : ''].filter(Boolean);
    manyPlan.replaceChildren(node('h3', { text: r.name }), node('ul', { class: 'd360-facts' }, ...say.map(t => node('li', { text: t }))),
      node('label', { class: 'inline-switch' }, rest, node('span', {}, restText, node('small', { text: 'Without this, a line whose parts do not total it is not split' }))),
      ...(r.lines ? [node('div', { class: 'forms' }, field('Reason', reason), go)] : []), status,
      ...(r.shown.length ? [node('h3', { text: `Lines (${r.lines > r.shown.length ? 'first ' : ''}${count(r.shown.length)})` }), table(r.headers, r.shown, { ...doc360, widths: { Row: 54, 'Line ID': 108, Subnominal: 98, Month: 82, Document: 122, AED: 112 } })] : []),
      ...(r.not_used.length ? [node('details', { open: true }, node('summary', { text: 'Not split' }), table(['Row', 'Line', 'Why'], r.not_used, { widths: { Row: 54, Line: 150 } }))] : []));
  }
  return { box: node('div', {}, many.box, manyPlan), from: many.from };
  }
  const poolSplits = manySplits({ rest: 'Keep what the parts leave over as an open line', done: () => splits(), placeholder: 'Line ID\tPart document\tPart AED\nL000000012\t2858212345\t60.00\nL000000012\t2858212346\t40.00',
    fill: 'Each row is one part, and the rows with the same Line ID are the parts of that line. Enter the AED of each part, and its document where it differs. The amount of one part may stay empty: it takes what the others leave over. The template counts what is left to allot.' });
  el('split-box').append(poolSplits.box);

  /* ---- comments, final remarks and notes for many lines ---- */
  const noteSaid = line(), notePlan = node('div');
  const noteEach = options(node('select', { name: 'each' }), [['', 'Line'], ['common', 'Common Line ID']]);
  const noteList = listSteps({
    op: 'notes-template', said: noteSaid, more: [field('One row for each', noteEach)], placeholder: 'Common Line ID\tComment\nS2858212345\tRefund claimed on 12 Oct',
    fill: 'Write in the yellow columns Comment, Final remarks, Notes, Additional comments and Additional notes. An empty cell leaves the text as it is, and [CLEAR] removes it. With one row for each Common Line ID, a text goes to every open line with that ID. A list of your own is found by Line ID, Common Line ID, document, invoice or OF DOC.',
    file: buttons => { notePlan.replaceChildren(); return work(buttons, noteSaid, 'notes-file', {}, notes); }, paste: (buttons, text) => { notePlan.replaceChildren(); return work(buttons, noteSaid, 'notes-paste', { text }, notes); }
  });
  /* host, done: for a list that was typed on the screen, whose columns are known. */
  function notes(r, host = notePlan, done) {
    const spot = Object.fromEntries(Object.entries(r.columns).map(([k, i]) => [i, k])), result = node('div'), status = line();
    const picks = r.headers.map((h, i) => options(node('select', { 'aria-label': 'What the column ' + h + ' holds', onchange: () => result.replaceChildren() }), [['', 'Not used'], ...r.fields], spot[i] || ''));
    const mode = options(node('select', { onchange: () => result.replaceChildren() }), r.modes), by = options(node('select', { onchange: () => result.replaceChildren() }), r.by), byField = field('Each row is for', by), check = button('Check the list', examine, { class: 'primary' });
    /* Only a list with both IDs can be meant either way. */
    const both = () => { const own = picks.map(s => s.value); byField.hidden = !own.includes('uid') || !own.includes('common'); };
    for (const s of picks) s.addEventListener('change', both);
    both();
    function examine() {
      result.replaceChildren(); const columns = {};
      for (const [i, s] of picks.entries()) if (s.value) { if (s.value in columns) { status.textContent = `Two columns are chosen as ${s.selectedOptions[0].text}.`; return s.focus(); } columns[s.value] = i; }
      work(check, status, 'notes-check', { columns: JSON.stringify(columns), mode: mode.value, by: byField.hidden ? '' : by.value }, x => {
        const apply = button(x.lines ? `Save ${some(x.lines, 'line')}` : 'Nothing to save', () => work([apply, check], status, 'notes-apply', { proof: x.proof }, async d => {
          host.replaceChildren(); if (!done) noteList.text.value = ''; (done || noteSaid).textContent = `${some(d.lines, 'line')} saved from ${some(d.rows, 'row')}.` + (d.missing + d.problems ? ` ${some(d.missing + d.problems, 'row')} not used.` : ''); lineEdit = null; annEdit.hidden = true;
        }), { class: 'primary' });
        if (!x.lines) apply.disabled = true;
        result.replaceChildren(...(x.new_remarks.length ? [newRemarks(x.new_remarks, examine)] : []), node('p', { text: [`${some(x.lines, 'line')} would change.`, x.same ? `${some(x.same, 'line already has', 'lines already have')} the text.` : '', x.missing ? `${some(x.missing, 'row was', 'rows were')} not found in the open pool.` : '', x.problems ? `${some(x.problems, 'row has', 'rows have')} a problem.` : '', x.empty ? `${some(x.empty, 'row has', 'rows have')} no text.` : '', 'Nothing is saved yet.'].filter(Boolean).join(' ') }),
          node('div', { class: 'pager' }, apply), ...(x.lines_shown.length ? [table(x.headers, x.lines_shown, doc360)] : []),
          ...(x.not_used.length ? [node('details', { open: true }, node('summary', { text: 'Rows not used' }), table(['Row', 'Given', 'Why'], x.not_used.map(b => [b[0], b[1], b[b.length - 1]])))] : []));
      });
    }
    /* Final remarks that are not in the list yet: they can be added here, each with the review comment it belongs to. */
    function newRemarks(list, again) {
      const kinds = node('div', { class: 'new-remarks' }), said_ = line(), may_ = window.may('pool.remarks');
      const add = button('Add the ticked ones to the list and check again', () => { const rows = [...kinds.querySelectorAll('.new-remark')].filter(x => x.querySelector('input').checked).map(x => [x.dataset.text, x.querySelector('select').value]); if (!rows.length) { said_.textContent = 'Tick at least one final remark.'; return; } return work(add, said_, 'notes-remarks', { remarks: JSON.stringify(rows) }, again); }, { class: 'primary' });
      const box = node('section', { class: 'panel', 'aria-label': 'New final remarks' }, node('h3', { text: some(list.length, 'new final remark') }), node('p', { class: 'sub', text: may_ ? 'These texts are not in the list of final remarks yet, so their rows are not used. Tick the ones to add, and say which review comment each belongs to.' : 'These texts are not in the list of final remarks, so their rows are not used. An administrator can add them under Accounts & final remarks.' }), kinds, ...(may_ ? [node('div', { class: 'pager' }, add), said_] : []));
      route('accounts-lists', {}).then(r_ => kinds.replaceChildren(...list.map(([text, rows]) => { const tick = node('input', { type: 'checkbox', disabled: !may_ }), pick = options(node('select', { 'aria-label': 'Review comment of ' + text, disabled: !may_ }), r_.kinds, 'UNDER'); tick.checked = may_; return node('div', { class: 'new-remark', 'data-text': text }, node('label', { class: 'inline-switch' }, tick, node('span', {}, text, node('small', { text: some(rows, 'row') }))), node('label', {}, node('span', { text: 'Review comment' }), pick)); })), e => { said_.textContent = e.message; });
      return box;
    }
    const ours = done || 'uid' in r.columns && 'version' in r.columns;  // the template of this screen: its columns are known
    const what = [node('p', { class: 'sub', text: 'Say what each column holds. A line is found by its Line ID, Common Line ID, document, invoice or OF DOC; a subnominal and month narrow it down. Write [CLEAR] in a cell to remove a text.' }),
      node('div', { class: 'table-wrap lookup-wrap' }, node('table', { class: 'keep' }, node('thead', {}, node('tr', {}, ...r.headers.map((h, i) => node('th', { scope: 'col' }, h, picks[i])))), node('tbody', {}, ...r.rows.map(row => node('tr', {}, ...r.headers.map((_, i) => node('td', { text: row[i] ?? '' })))))))];
    host.replaceChildren(node('h3', { text: done ? r.name : `${r.name}: ${some(r.count, 'row')}` }), ...(done ? [] : ours ? [node('details', {}, node('summary', { text: 'Columns of the file' }), ...what)] : what),
      node('div', { class: 'forms' }, field('When a line already has a text', mode), byField, check), status, result);
    if (ours) examine();
  }
  el('notes-box').append(noteList.box, notePlan);
  window.notePlan = notes;

  /* ---- checks on the open pool ---- */
  const checkSaid = line(), checkGrid = node('div'), checkInfo = node('span'), kinds = [['inter', 'Open in more than one subnominal'], ['conjunction', 'Conjunction tickets (the next number is open too)']];
  const checkKind = options(node('select', { name: 'kind' }), kinds), checkSub = input('sub', { placeholder: 'All subnominals', list: 'sub-codes' }), checkRun = node('button', { text: 'Run the check' });
  const checkSave = button('Download both checks (.xlsx)', () => work([checkSave, checkRun], checkSaid, 'open-check-export', { sub: checkSub.value }, saved(checkSaid)), { 'data-part': 'files.save' });
  const checkPrev = button('Previous', () => runCheck(checkPage - 1), { disabled: true }), checkNext = button('Next', () => runCheck(checkPage + 1), { disabled: true });
  const toReco = button('Reconcile these pairs', () => { const f = el('reco-form').elements; f.basis.value = 'conjunction'; f.sub.value = checkSub.value; navigate('reco'); f.sub.focus(); }, { 'data-part': 'reco.conjunction' });
  // Of a pair of conjunction tickets the amounts in AED and in FC, each under its own name.
  const PAIR = Object.fromEntries([['AED', 'AED'], ['FC', 'FC']].flatMap(([c, name]) => [...(c === 'FC' ? [['Currency', [name, 'Currency']]] : []), ...[['Ticket', 'Ticket'], ['Next ticket', 'Next ticket'], ['Net', 'Both']].map(([k, short]) => [`${k} ${c}`, [name, short]])]));
  let checkPage = 0;
  function runCheck(page) {
    const kind = checkKind.value;
    return work([checkRun, checkSave], checkSaid, 'open-check', { kind, sub: checkSub.value, page, size: pageSize }, r => {
      checkPage = r.page; checkGrid.replaceChildren(table(r.headers, r.rows, kind === 'inter' ? doc360 : { ...doc360, wide: { hold: 2, heads: PAIR } })); toReco.hidden = kind !== 'conjunction' || !r.ready;
      checkSaid.textContent = !r.total ? (kind === 'inter' ? 'No ticket is open in more than one subnominal.' : 'No open ticket has its next number open too.')
        : `${kind === 'inter' ? some(r.total, 'ticket is', 'tickets are') + ' open in more than one subnominal' : some(r.total, 'pair', 'pairs') + ' of conjunction tickets'}, ${r.nets === r.total ? 'and all' : 'of which ' + count(r.nets)} net to zero.`;
      window.archiveNote(checkSaid, r.note);
      checkInfo.textContent = r.total ? `${count(r.page * pageSize + 1)} to ${count(r.page * pageSize + r.rows.length)} of ${count(r.total)}` : '';
      checkPrev.disabled = !r.page; checkNext.disabled = (r.page + 1) * pageSize >= r.total;
    }).then(() => { if (!checkInfo.textContent) checkPrev.disabled = checkNext.disabled = true; });
  }
  toReco.hidden = true;
  el('checks-box').append(node('p', { class: 'sub', text: 'Only open lines are checked. A reissued ticket counts with its original. Conjunction tickets have consecutive numbers and can share one exception.' }),
    node('form', { onsubmit: e => { e.preventDefault(); runCheck(0); } }, node('div', { class: 'forms' }, field('Check', checkKind), field('Subnominal', checkSub), checkRun, checkSave)), checkSaid, checkGrid, node('div', { class: 'pager' }, checkPrev, checkInfo, checkNext, toReco));
  checkKind.onchange = () => { checkGrid.replaceChildren(); checkSaid.textContent = checkInfo.textContent = ''; checkPrev.disabled = checkNext.disabled = toReco.hidden = true; };

  /* ---- reopen offset cases ---- */
  const picked = new Set(), reopenSaid = line(), reopenPlan = node('div'), codes = input('keys', { placeholder: '000001, 000004/G002', spellcheck: 'false' });
  const written = () => codes.value.split(/[\s,;]+/).filter(Boolean);
  window.reopenPick = row => {
    if (row[11] === 'Reopened') return '';
    const box = node('input', { type: 'checkbox', class: 'pick', 'aria-label': 'Reopen ' + row[0], onchange: () => {
      box.checked ? picked.add(row[0]) : picked.delete(row[0]);
      codes.value = [...new Set([...written().filter(x => x !== row[0]), ...(box.checked ? [row[0]] : [])])].join(', ');
      reopenPlan.replaceChildren(); el('reopen-panel').open = true; reopenSaid.textContent = picked.size ? `${some(picked.size, 'group')} ticked. Check before reopening.` : '';
    } });
    box.checked = picked.has(row[0]); return box;
  };
  codes.oninput = () => { reopenPlan.replaceChildren(); picked.clear(); for (const x of written()) picked.add(x); for (const b of document.querySelectorAll('#offsets-grid .pick')) b.checked = picked.has(b.getAttribute('aria-label').slice(7)); };
  const reopenCheck = node('button', { text: 'Check' });
  const reopenForm = node('form', { onsubmit: e => { e.preventDefault(); reopenPlan.replaceChildren(); work(reopenCheck, reopenSaid, 'reopen-check', { keys: codes.value }, plan); } }, node('div', { class: 'forms' }, field('Reconciliation codes or groups', codes), reopenCheck));
  function plan(r) {
    const groups = r.rows.map(x => x[0]);
    const keep = row => node('input', { type: 'checkbox', class: 'pick', checked: true, 'aria-label': 'Keep ' + row[0], onchange: () => {  // leave one group out and check again
      codes.value = groups.filter(g => g !== row[0]).join(', '); picked.clear(); for (const x of written()) picked.add(x); reopenForm.requestSubmit();
    } });
    const reason = input('reason', { required: true, maxlength: '500' }), apply = node('button', { text: `Reopen ${some(r.groups, 'group')}` });
    reopenPlan.replaceChildren(node('p', { text: `${some(r.lines, 'line')} of ${some(r.groups, 'group')} will be open again in the Exception Pool.` + (Number(r.impact) ? ` Exchange Impact of AED ${amount(r.impact)} is taken back.` : '') }), table(r.headers, r.rows, { ...doc360, pickOn: 'Group', pick: r.groups > 1 ? keep : null }),
      node('details', {}, node('summary', { text: `The lines (${r.lines > r.line_rows.length ? 'first ' + count(r.line_rows.length) : count(r.lines)})` }), table(r.line_headers, r.line_rows, doc360)),
      node('form', { onsubmit: e => {
        e.preventDefault();
        work([apply, reopenCheck], reopenSaid, 'reopen-apply', { keys: codes.value, proof: r.proof, reason: reason.value, confirm: '1' }, async d => {
          picked.clear(); codes.value = ''; reopenPlan.replaceChildren(); reopenSaid.textContent = `${some(d.groups, 'group')} reopened: ${some(d.lines, 'line is', 'lines are')} open again.`; await getReco('offsets', recoPages.offsets);
        });
      } }, node('div', { class: 'forms' }, field('Reason for reopening', reason), apply)));
  }
  const group = button('Add to an issue group', () => { const all = written(); if (!all.length) { reopenSaid.textContent = 'Tick groups in the table below, or enter their codes.'; return; } window.issueCases(all, () => { picked.clear(); codes.value = ''; for (const b of document.querySelectorAll('#offsets-grid .pick')) b.checked = false; reopenSaid.textContent = ''; }); }, { 'data-part': 'issues.edit', 'data-write': '' });
  reopenCheck.after(group);
  el('reopen-box').append(node('p', { class: 'sub', text: 'Tick groups in the table below, or enter their codes. A code without a group, such as 000001, reopens every group of it. The history keeps the offset and the reason.' }), reopenForm, reopenSaid, reopenPlan);

  /* ---- a newer CCD file of a loaded month: compare it, load what differs ---- */
  let ccdWanted = '';
  const ccdMonth = node('select', { name: 'month', onchange: () => { ccdPlan.replaceChildren(); ccdSaid.textContent = ''; differences(ccdMonth.value); } }), ccdSaid = line(), ccdHolds = node('p', { class: 'sub' }), ccdPlan = node('div'), ccdLoaded = node('div');
  const ccdPick = button('Choose the newer CCD file', () => { ccdPlan.replaceChildren(); work([ccdPick, ccdMonth], ccdSaid, 'ccd-diff-pick', { month: ccdMonth.value, run: latestRun || '' }, compared); }, { class: 'primary' });
  async function differences(wanted, said = '') {
    try {
      const r = await route('ccd-diff-list', { month: wanted || '' }), f = r.file;
      options(ccdMonth, r.months.map(m => [m, month(m)]), r.month); ccdPick.disabled = !f;
      ccdHolds.textContent = f ? `${month(r.month)} holds ${f.name} (file ${f.id}${f.kind === 'interim' ? ', interim' : ''}, ${some(f.rows, 'line')})` + (f.differences.length ? ` and ${some(f.differences.length, 'difference')}: ${f.differences.map(d => `${d.name} (file ${d.id}, ${some(d.rows, 'line')})`).join(', ')}.` : '. No difference is loaded.')
        : r.months.length ? 'Choose a month.' : 'No CCD file is loaded yet. Load the CCD4009 file of a month in the Input Centre first.';
      ccdLoaded.replaceChildren(...(r.rows.length ? [node('h2', { text: 'Loaded differences' }), table(r.headers, r.rows, { primary: ['File ID', 'Month', 'File', 'New lines', 'Changed lines', 'Taken out', 'State'], actions: row => [
        button('Excel', () => work(null, ccdSaid, 'ccd-diff-export', { id: row[0] }, saved(ccdSaid)), { 'aria-label': `Excel of file ${row[0]}`, 'data-part': 'files.save' }),
        ['Active', 'Official file counts'].includes(row[row.length - 1]) ? button('Remove', () => takeOff(row), { 'aria-label': `Remove file ${row[0]}`, 'data-part': 'inputs.remove' }) : null] })] : []));
      if (said) ccdSaid.textContent = said;
    } catch (e) { ccdSaid.textContent = e.message; }
  }
  /* Removes a difference that no run has used: the lines it replaced count again. */
  function takeOff(row) {
    const reason = input('reason', { required: true, maxlength: '500' }), go = node('button', { class: 'danger', text: 'Remove the difference' });
    ccdPlan.replaceChildren(node('form', { class: 'confirm', onsubmit: e => {
      e.preventDefault(); work(go, ccdSaid, 'source-remove', { id: row[0], reason: reason.value }, text => { ccdPlan.replaceChildren(); document.dispatchEvent(new CustomEvent('files-loaded', { detail: 'CCD' })); return differences(row[1], text); });
    } }, node('p', { text: `File ${row[0]}, ${row[2]}: its lines leave ${month(row[1])}, and the lines it replaced count again.` }), node('div', { class: 'forms' }, field('Reason', reason), go, button('Cancel', () => ccdPlan.replaceChildren()))));
    reason.focus();
  }
  function compared(r) {
    const reason = input('reason', { required: true, maxlength: '500', placeholder: 'e.g. corrected file received from the CCD team' }), gone = node('input', { type: 'checkbox', onchange: label }), status = line();
    const fresh = r.added + r.changed, go = node('button', { class: 'primary' }), xlsx = button('Save the comparison to Excel', () => work([xlsx, go], status, 'ccd-diff-export', {}, saved(status)), { 'data-part': 'files.save' });
    function label() { const n = fresh + (gone.checked ? r.gone : 0); go.disabled = !n; go.textContent = !n ? 'Nothing to load' : [fresh ? `Load ${some(fresh, 'line')}` : '', gone.checked ? `${fresh ? 'take' : 'Take'} out ${some(r.gone, 'line')}` : ''].filter(Boolean).join(' and '); }
    label();
    const facts = [`${some(r.rows, 'line')} in ${r.name}: ${count(r.same)} loaded already, ${count(r.added)} new, ${count(r.changed)} changed.`,
      r.gone ? `${some(r.gone, 'loaded line is', 'loaded lines are')} not in the new file.` : '',
      r.blocked ? `It touches ${some(r.blocked, 'invoice')} the last generation could not match: ${count(r.matched)} will agree with OF after loading` + (r.matched_without > r.matched ? `, ${count(r.matched_without)} when the missing lines are taken out too.` : '.') : ''].filter(Boolean);
    ccdPlan.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: `Compared with ${month(r.month)}` }), node('ul', { class: 'd360-facts' }, ...facts.map(t => node('li', { text: t }))), r.warning ? node('p', { class: 'confirm', text: r.warning }) : null,
      node('form', { onsubmit: e => {
        e.preventDefault();
        work([go, xlsx, ccdPick, ccdMonth], status, 'ccd-diff-load', { proof: r.proof, reason: reason.value, gone: gone.checked ? '1' : '0' }, async x => {
          document.dispatchEvent(new CustomEvent('files-loaded', { detail: 'CCD' })); ccdPlan.replaceChildren(...(asked ? [node('div', { class: 'pager' }, button('Generate again', () => { navigate('append'); generate({ ...asked }); }, { class: 'primary' }))] : [])); await differences(x.month, x.text);
        });
      } }, r.gone ? node('label', { class: 'inline-switch' }, gone, `Also take out the ${some(r.gone, 'loaded line')} the new file does not have. Tick this only when the new file is the complete file of the month.`) : null,
        node('div', { class: 'forms' }, field('Reason', reason), go, xlsx)), status),
      ...(r.touched ? [node('h2', { text: `Invoices that change (${r.touched > r.invoices.length ? 'first ' + count(r.invoices.length) + ' of ' : ''}${count(r.touched)})` }), table(r.headers, r.invoices)] : []),
      ...(r.lines.length ? [node('h2', { text: `Lines (${r.lines.length < r.added + r.changed + r.gone ? 'first ' + count(r.lines.length) + ' of ' : ''}${count(r.added + r.changed + r.gone)})` }), table(r.line_headers, r.lines, { ...doc360, primary: ['What', 'Invoice', 'Document', 'Currency', 'Billed amount', 'Line in the new file', 'Before'] })] : []));
  }
  el('ccd-box').append(node('div', { class: 'panel' }, node('p', { class: 'sub', text: 'Use this when a CCD file was issued again. The file is compared line by line with what the month holds. New lines are added, and a changed line takes the place of the loaded one, also when a run has used the file already. Everything that is the same is left out.' }),
    node('div', { class: 'forms' }, field('Month of the file', ccdMonth), ccdPick), ccdHolds, ccdSaid), ccdPlan, ccdLoaded);

  /* ---- Pending AR: break up from CCD ---- */
  const arButton = el('ar-ccd'), arSaid = el('ar-clear').querySelector('.status');
  arButton.onclick = () => {
    const sub = el('ar-filter').elements.sub; el('ar-ccd-out').replaceChildren();
    if (!sub.value.trim()) { arSaid.textContent = 'Enter one subnominal in the filter below first.'; return sub.focus(); }
    work(arButton, arSaid, 'ar-ccd', { sub: sub.value }, async r => {
      await loadLocal('ar');
      arSaid.textContent = !r.checked ? 'No invoice taken from OF is waiting in this subnominal.' : `${some(r.done, 'invoice')} of ${count(r.checked)} broken up into ${some(r.tickets, 'ticket')}.` + (r.left_count ? ` ${some(r.left_count, 'invoice stays', 'invoices stay')} pending: see why below.` : '');
      window.archiveNote(arSaid, r.note);
      if (r.left.length) el('ar-ccd-out').replaceChildren(table(r.left_headers, r.left, doc360));
    });
  };

  /* ---- Pending AR: split one on the screen ---- */
  const atAr = { rest: true, box: node('section', { class: 'panel split-panel', hidden: true }), title: node('h2'), note: node('p'), body: node('div', { class: 'split-body' }), foot: node('div', { class: 'pager split-foot' }),
    close: () => { atAr.box.hidden = true; }, done: async text => { atAr.close(); await loadLocal('ar', localPages.ar); saidAt().textContent = text; } }, saidAt = () => arKind.value ? manualSaid : arSaid;
  atAr.box.append(node('div', { class: 'split-head' }, atAr.title, atAr.note), atAr.body, atAr.foot); el('ar-ccd-out').before(atAr.box);
  async function splitAr(b, uid) {
    b.disabled = true; saidAt().textContent = '';
    try { parts(await route('ar-read', { uid }), atAr); atAr.box.hidden = false; atAr.box.scrollIntoView({ block: 'nearest' }); atAr.body.querySelector('input:not([type=hidden])')?.focus({ preventScroll: true }); }
    catch (e) { saidAt().textContent = e.message; } finally { b.disabled = false; }
  }
  /* Two views of what waits: the receivables of OF, and the manual items of SLP (manual_items.py). */
  const arForm = el('ar-clear'), arFilter = el('ar-filter'), arKind = input('kind', { type: 'hidden' }), arAll = node('input', { type: 'checkbox' }), manualSaid = line(); arFilter.append(arKind);
  const arView = { buttons: Object.fromEntries([['', 'Receivables'], ['manual', 'Manual items']].map(([k, text]) => [k, button(text, () => showAr(k), { 'aria-pressed': String(!k) })])) };
  const arSave = button('Download to Excel (.xlsx)', () => work(arSave, saidAt(), 'ar-export', Object.fromEntries(new FormData(arFilter)), x => { saidAt().textContent = `Saved ${x}.`; }), { 'data-part': 'ar.view files.save' }); el('ar-next').after(arSave);
  arView.box = node('div', { class: 'chip-row tabs', role: 'group', 'aria-label': 'What waits' }, ...Object.values(arView.buttons));
  const findManual = button('Look in released months', () => work(findManual, manualSaid, 'manual-take', { sub: arFilter.elements.sub.value }, async r => {
    await loadLocal('ar'); manualSaid.textContent = r.waiting + r.marked ? `${some(r.waiting, 'manual item')} of AED ${amount(r.aed)} found${r.subs.length ? ' in ' + r.subs.join(', ') : ''}: ${r.waiting === 1 ? 'it waits' : 'they wait'} for documents from now on.` + (r.marked ? ` ${some(r.marked, 'line')} of PAX Manual ${r.marked === 1 ? 'has' : 'have'} a ticket already.` : '') : 'No further manual item was found in the released months.';
  }), { 'data-part': 'ar.breakup' });
  const manualBox = node('div', { id: 'ar-manual', hidden: true }, node('p', { class: 'sub', text: 'SLP lines with JV Source PAX Manual that name no ticket. Each one waits here for its documents, with its SLP reference in place of an invoice. The documents become open lines of the Exception Pool, the total stays the same.' }),
    node('details', { class: 'manual-list', 'data-part': 'pool.splits' }, node('summary', { text: 'Clear manual items from an Excel list' }), manySplits({ fixed: { manual: '1' }, rest: 'Keep what the documents leave over: it waits on as a manual item', done: () => loadLocal('ar'),
      placeholder: 'Line ID\tPart document\tPart AED\nL000000012\t2858212345\t60.00\nL000000012\t2858212346\t40.00', fill: 'The template has every manual item with its reference. Enter for each document one row with Part document and Part AED, and keep the Line ID. One document can take the whole line. The amount of one row may stay empty: it takes what the others leave over.' }).box),
    node('div', { class: 'actions' }, findManual, node('label', { class: 'inline-switch' }, arAll, node('span', {}, 'Also show those with a ticket', node('small', { text: 'They are open lines like any other' })))), manualSaid);
  arForm.before(arView.box); arForm.after(manualBox);
  arAll.onchange = () => { arKind.value = arAll.checked ? 'manual-all' : 'manual'; void loadLocal('ar'); };
  function showAr(kind) {
    for (const x of arOwn) x.hidden = false; for (const x of Object.values(arMore)) x.hidden = true;
    const manual = !!kind; arKind.value = manual ? arAll.checked ? 'manual-all' : 'manual' : ''; arForm.hidden = manual; manualBox.hidden = !manual; atAr.close(); el('ar-ccd-out').replaceChildren(); el('ar-grid').replaceChildren(); arSaid.textContent = manualSaid.textContent = '';
    arFilter.elements.doc.parentElement.firstChild.data = manual ? 'Reference' : 'Invoice or OF DOC';
    for (const [k, b] of Object.entries(arView.buttons)) b.setAttribute('aria-pressed', String(k === kind));
    void loadLocal('ar');
  }
  window.showManual = () => showAr('manual');
  /* A further view with a panel of its own (invoice_ui.js): the list and its filter are away while it is open. */
  const arMore = {}, arOwn = [arForm, manualBox, arFilter, el('ar-prev').parentElement, el('ar-ccd-out'), el('ar-grid')];
  window.arMore = (key, text, panel, opened) => {
    arMore[key] = panel; panel.hidden = true; arForm.before(panel);
    const b = button(text, () => { for (const x of arOwn) x.hidden = true; atAr.close(); for (const [k, x] of Object.entries(arMore)) x.hidden = k !== key; for (const [k, x] of Object.entries(arView.buttons)) x.setAttribute('aria-pressed', String(k === key)); opened(); }, { 'aria-pressed': 'false' });
    arView.buttons[key] = b; arView.box.append(b); return b;
  };
  const GL = 'OF GL Date';
  const AR_MAIN = ['Subnominal', 'Period', 'Invoice / Credit Note', 'OF DOC', GL, 'Currency', 'Entered value', 'Accounted AED', 'Pending reason'], SLP_NAME = { 'Invoice / Credit Note': 'Reference', 'OF DOC': 'Other Reference', 'Pending reason': 'Status' };
  window.arTable = (headers, r) => {
    const manual = arKind.value !== '', n = r.manual[0]; arView.buttons.manual.textContent = 'Manual items' + (n ? ` (${count(n)})` : ''); arView.buttons.manual.hidden = document.documentElement.dataset.side === 'credit' && !n && !manual;
    const own = x => manual ? SLP_NAME[x] || x : x, docs = arKind.value === 'manual-all'; headers = headers.map(own);
    let rows = r.rows; const at = headers.indexOf(GL), to = headers.indexOf(own('OF DOC')) + 1;  // the GL date beside the numbers of OF
    if (at >= 0) { const move = list => { const x = [...list], [v] = x.splice(at, 1); x.splice(to, 0, v); return x; }; headers = move(headers); rows = rows.map(move); } const uid = new Map(), waits = new Map();
    if (docs) headers = [...headers, 'Document']; if (r.orders) headers = [...headers, 'Order code'];
    rows = rows.map((x, i) => { const y = [...x, ...(docs ? [r.docs[i]] : []), ...(r.orders ? [r.orders[i]] : [])]; uid.set(y, r.uids[i]); waits.set(y, !r.docs?.[i]); return y; });
    const main = AR_MAIN.map(own); if (docs) main.splice(2, 0, 'Document'); if (r.orders) main.push('Order code');
    const opts = { ...doc360, primary: main, give: [own('Pending reason'), 'Order code'] };
    if (window.may('ar.split') && window.rights?.level !== 'viewer') Object.assign(opts, { actionsWidth: 80, actions: row => waits.get(row) ? [button('Split', e => splitAr(e.currentTarget, uid.get(row)))] : [] });
    return table(headers, rows, opts);
  };

  /* ---- Document 360 ---- */
  const ask = el('d360-form'), view = el('d360-out'), viewSaid = el('d360-status'), files = ask.elements.files, archives = ask.elements.archives;
  let turn = 0, chosen = false, shown = null, fromList = null;
  files.onchange = () => { chosen = true; if (files.checked && shown && !shown.searched_files) look(shown, ++turn); };
  archives.onchange = () => { if (ask.elements.doc.value.trim() && !view.hidden) search(fromList); };
  /* The tick for the archive is there when something is in it. */
  function stored(text) { el('d360-archive').hidden = !text; if (!text) archives.checked = false; el('d360-archive-what').textContent = text ? `(${text})` : ''; }
  const NAMES = { Reissue: 'Reissue Pool', CCD: 'CCD4009' };
  window.archiveLook = async () => { try { stored(Object.entries(await route('archive-months', {})).map(([k, months]) => `${NAMES[k] || k}: ${some(months.length, 'month')}`).join(', ')); } catch (e) { /* the search says what is wrong */ } };
  function open360(doc, list = null) { navigate('doc360'); ask.elements.doc.value = doc; search(list); }
  window.open360 = doc => open360(doc);
  /* The documents that fit a search with *. */
  function matches(r) {
    view.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: `${some(r.total, 'document fits', 'documents fit')} ${r.searched}` }),
      node('p', { class: 'sub', text: (r.total > r.matches.length ? `The first ${count(r.matches.length)} are shown: write more of the number. ` : '') + 'Click one to see everything about it. The pools and registers were searched, not the uploaded files.' + (r.archive ? r.archives ? ' The archive was searched too.' : ` Not searched: the archive (${r.archive}).` : '') }), table(r.headers, r.matches, { onDoc: x => { open360(x, r); window.scrollTo(0, 0); } })));
    view.hidden = false;
  }
  function shade(r) {  // a colour for each subnominal, when the document is open in more than one
    const subs = r.position.map(p => p[0]);
    return subs.length > 1 ? s => { const i = subs.indexOf(s); return i < 0 ? null : `hsl(${[212, 44, 276, 172, 322, 96][i % 6]} 68% ${i < 6 ? 52 : 40}%)`; } : null;
  }
  const MAIN = ['Subnominal', 'Period', 'Document', 'Invoice', 'Branch', 'Sale / Refund', 'Accounted AED', 'Currency', 'Amount', 'Default AED', 'Reference No', 'JV Source', 'Other Reference', 'Coverage', 'Source file', 'Billing currency', 'Billed amount', 'Month', 'Document Number', 'Invoice Number', 'GL Date', 'Entered Value'];
  const COLUMNS = { open: [...MAIN.slice(0, 7), 'State', 'Line ID'], offset: [...MAIN.slice(0, 7), 'Reconciliation ID', 'Actual offset date'], replaced: [...MAIN.slice(0, 7), 'State', 'Line ID'],
    accounts: ['Ticket', 'Line ID', 'Subnominal', 'Accounted AED', 'Account', 'Entry', 'Accounting Month', 'OF Reference', 'State'] };
  const edit = uid => { navigate('pool-notes'); loadAnnotation(uid); };
  /* Its issue groups and files, asked for once for each answer. */
  let besideOf = ['', null]; const beside = doc => { if (besideOf[0] !== doc) besideOf = [doc, window.aboutDoc(doc)]; return besideOf[1]; };
  function draw(r) {
    shown = r;
    const colour = shade(r), note = line(), main = r.members.find(m => m.relationship === 'Entered') || r.members[0];
    const xlsx = button('Excel report', () => work([xlsx, pdf], note, '360-export', { doc: r.searched }, saved(note)), { 'data-part': 'doc360.export files.save' }), pdf = button('PDF report', () => work([xlsx, pdf], note, '360-pdf', { doc: r.searched }, saved(note)), { class: 'primary', 'data-part': 'doc360.export files.save' });
    const lines = s => some(s.count, 'line') + (!s.count ? '' : s.fc ? `, FC ${s.fc}` : s.aed == null ? '' : `, AED ${amount(s.aed)}`) + (!s.apart ? '' : s.fc ? ` (${s.apart} not accepted, not counted)` : ' (not accepted, so not counted)') + (s.others ? ` · ${some(s.others, 'line')} of the previous and next numbers` : '');
    const section = s => node('details', { class: 'd360-part', id: 'd360-' + s.key, open: s.rows.length <= 25 || s.key === 'open' }, node('summary', {}, node('strong', { text: s.title }), node('span', { text: lines(s) })),
      table(s.headers, s.rows, { ...doc360, onID: s.key === 'open' ? edit : null, widths: s.key === 'accounts' ? { State: 150 } : null, primary: COLUMNS[s.key] || MAIN, rowColor: colour && s.headers.includes('Subnominal') ? row => colour(row[s.headers.indexOf('Subnominal')]) : null }),
      s.count + s.others > s.rows.length ? node('p', { class: 'sub', text: `The first ${count(s.rows.length)} lines are shown. The Excel report holds more.` }) : null);
    const f = r.searched_files;
    view.replaceChildren(
      ...(fromList ? [node('div', { class: 'pager' }, button(`Back to the ${count(fromList.total)} documents that fit ${fromList.searched}`, () => { ++turn; const r = fromList; fromList = null; shown = null; viewSaid.textContent = ''; ask.elements.doc.value = r.searched; matches(r); }, { class: 'back' }))] : []),
      node('section', { class: 'panel d360-head' }, node('div', { class: 'd360-title' }, node('div', {}, node('h2', { text: r.searched }), node('p', { class: 'sub', text: r.original && r.original !== main?.ticket ? `Original ticket ${r.original}` : { ticket: 'Ticket', invoice: 'Invoice' }[r.kind] || 'Document' })), node('div', { class: 'pager' }, r.prepared ? node('span', { class: 'chip', title: 'Prepared in advance and compared with the data of this moment', text: '⚡ Prepared' }) : null, pdf, xlsx)), note,
        node('ul', { class: 'd360-facts' }, ...r.facts.map(t => node('li', { text: t }))),
        r.position.length ? table(['Subnominal', 'Open lines', 'Open AED', 'Offset lines', 'Offset AED'], r.position, colour ? { rowColor: row => colour(row[0]) } : {}) : null),
      node('section', { class: 'panel' }, node('h2', { text: `Related documents (${count(r.members.length)})` }), table(r.documents.headers, r.documents.rows, doc360)), beside(main?.ticket || r.searched),
      ...(r.sections.length ? [node('div', { class: 'chip-row' }, node('span', { text: 'Go to' }), ...r.sections.map(s => button(`${s.title} (${count(s.count || s.others)})`, () => { const d = el('d360-' + s.key); d.open = true; d.scrollIntoView({ behavior: 'smooth', block: 'start' }); })))] : []),
      ...r.sections.map(section),
      node('p', { class: 'sub', text: f ? `Looked inside ${some(f.files, 'uploaded file')}.` + (f.trouble.length ? ' Not read: ' + f.trouble.join('; ') : '') : r.files.count ? 'The uploaded files were not searched.' : '' }));
    view.hidden = false;
  }
  async function look(r, mine) {
    try { const got = await route('360-files', { doc: r.searched }), full = await poll(got.id, viewSaid); if (mine === turn) { draw(full); viewSaid.textContent = ''; } } catch (e) { if (mine === turn) viewSaid.textContent = e.message; }
  }
  async function search(list = null) {
    const doc = ask.elements.doc.value.trim(), mine = ++turn; if (!doc) return;
    view.hidden = true; view.replaceChildren(); shown = null; besideOf = ['', null]; fromList = list; viewSaid.textContent = 'Searching…';
    try {
      if (/^L[0-9A-Z]{9}$/i.test(doc)) {  // a Line ID: what stands there for a line without a document, such as Exchange Impact
        const x = await route('line-origin', { uid: doc }); if (mine !== turn) return;
        if (!x.doc) { viewSaid.textContent = ''; view.replaceChildren(...window.lineOrigin(x)); view.hidden = false; return; }
        ask.elements.doc.value = x.doc; return search(list);
      }
      const got = await route('360-search', { doc, ...(archives.checked ? { archives: '1' } : {}), ...(window.years360?.() ? { years: window.years360() } : {}) }), r = got.sections ? got : await poll(got.id, viewSaid); if (mine !== turn) return;  // a prepared answer is there at once
      if (r.matches) { viewSaid.textContent = r.total ? '' : `No document in the pools and registers fits ${r.searched}.` + (r.archive && !r.archives ? ` The archive was not searched (${r.archive}).` : ''); if (r.total) matches(r); return; }
      if (doc.includes('*')) ask.elements.doc.value = r.searched;  // the only one that fits
      if (!chosen) files.checked = !r.files.shared;  // on a shared workspace the files may have to come over the network
      el('d360-files-size').textContent = r.files.count ? `(${some(r.files.count, 'file')}, ${size(r.files.bytes)})` : '(none loaded)';
      viewSaid.textContent = ''; draw(r);
      if (files.checked && r.files.count && window.may('doc360.files')) await look(r, mine);
    } catch (e) { if (mine === turn) viewSaid.textContent = e.message; }
  }
  ask.onsubmit = e => { e.preventDefault(); search(); };
  /* Answers prepared in advance (prepared.py): how it stands, and for an administrator the switch. */
  const aheadSaid = line(), aheadText = node('p', { class: 'sub' }), aheadMore = node('div'), aheadLook = button('How many are ready', () => work(aheadLook, aheadSaid, 'prepared-progress', {}, r => { aheadSaid.textContent = ''; aheadMore.replaceChildren(aheadBar(r)); })),
    aheadSwitch = button('', () => work(aheadSwitch, aheadSaid, 'prepared-switch', { on: aheadSwitch.dataset.on === '1' ? '0' : '1' }, r => { aheadSaid.textContent = r.on ? 'Switched on for everyone. It starts when you do nothing for some seconds.' : 'Switched off for everyone. The files stay; you can remove them under Settings, Storage.'; aheadMore.replaceChildren(); aheadDraw(r); }), { 'data-write': '' });
  const aheadBox = node('details', { class: 'panel', id: 'd360-ahead', hidden: true }, node('summary', {}, node('strong', { text: 'Answers prepared in advance' }), node('span')), aheadText, aheadMore, node('div', { class: 'pager' }, aheadLook, aheadSwitch), aheadSaid);
  el('page-doc360').append(aheadBox);
  const aheadBar = r => node('div', { class: 'ahead-bar' }, node('div', { class: 'meter' }, node('div', {}, node('i', { style: `width:${(r.ready / (r.open || 1) * 100).toFixed(1)}%` }))), node('span', { text: `${count(r.ready)} of ${count(r.open)} open tickets are ready${r.left ? `, ${some(r.left, 'more is', 'more are')} left out as next month` : ''}. ${some(r.files, 'file')}, ${size(r.bytes)}, in ${r.folder}.` + (r.move ? ` The files an earlier version made are being sorted into folders by subnominal: ${count(r.move)} of 256 parts are left. None is made again for it.` : '') }), ...(r.by.length ? [node('details', {}, node('summary', { text: 'By subnominal' }), table(['Folder', 'Files', 'Size'], r.by.map(([s, n, b]) => [s, count(n), size(b)])))] : []));
  function aheadDraw(r) {
    const NOW = { works: 'This app is preparing some now', waits: 'This app waits until you do nothing for some seconds', done: 'Everything is up to date' };
    aheadBox.querySelector('summary span').textContent = r.on ? ' on' : ' off'; aheadLook.hidden = !r.on; aheadSwitch.hidden = window.rights?.level !== 'admin'; aheadSwitch.dataset.on = r.on ? '1' : '0'; aheadSwitch.textContent = r.on ? 'Switch off' : 'Switch on'; aheadBox.hidden = !r.on && aheadSwitch.hidden;
    aheadText.textContent = r.on ? `The answer for every open ticket of the Exception Pool is kept as a file, so that a search shows it at once. A search uses it only when nothing has changed since. ${NOW[r.now] || ''}${r.made ? `; it made ${count(r.made)} since it was opened` : ''}.`
      : 'With this option the answer for every open ticket of the Exception Pool is kept as a file, so that a search shows it at once. Every open app makes a few at a time while its person does nothing, and stops at once when they go on. While it is off nothing of it runs.';
  }
  setInterval(() => { if (aheadBox.open && !aheadBox.hidden && !document.hidden && aheadBox.offsetParent) void window.aheadShown(); }, 5000);
  window.aheadShown = async () => { try { aheadDraw(await route('prepared-state', {})); } catch (e) { aheadBox.hidden = true; } };

  /* ---- the options of the Exception Pool: each screen starts with the filters of the pool ---- */
  window.toolOpen = id => {
    const { sub, period, doc } = el('pool-filter').elements, one = sub.value.trim().toUpperCase();
    if (id === 'pool-checks' && one) checkSub.value = one;
    if (id === 'pool-split') { splits(); poolSplits.from(one, period.value.trim(), doc.value.trim()); }
    if (id === 'ccd-diff') { differences(ccdWanted || ccdMonth.value); ccdWanted = ''; }
    if (id === 'pool-notes') noteList.from(one, period.value.trim(), doc.value.trim());
  };

  /* What entry_ui.js uses too. */
  window.kit = { button, line, field, input, options, work, saved, cents, plain, doc360 };
  waitForBridge().then(askName, () => {});
})();
