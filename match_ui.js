/* The screen Compute registers: the open lines against LG, RAF, EMD, Paid Seat and Short / Over, and the accounts that clear them.
   And the column Registers of the pool list. appearance.py adds this file after entry_ui.js, whose helpers it uses (window.kit). */
(function () {
  'use strict';
  const { node, count, some } = window.ui;
  const { button, line, field, input, options, work, saved, cents, plain, doc360, check, pager, openLines } = window.kit;
  const poolForm = el('pool-filter').elements, gives = () => window.rights?.level !== 'viewer' && window.may('entries.accounts');
  const PARTS = { lg: 'lg.view', raf: 'raf.view', short: 'short.view', emd: 'emd.view', paid: 'paid.view' };
  let set = { registers: [], accounts: [] };  // the registers with their accounts, and the accounts to choose from
  let state = null, shown = null, sought = ''; // the last comparison, its result that is listed, and the ticket it was searched for
  const picked = new Map();                   // number of a document -> [AED, lines]
  const chips = list => node('span', { class: 'chips' }, ...list);

  /* ---- what is compared ---- */
  const sub = input('sub', { list: 'sub-codes', placeholder: 'All subnominals' }), period = input('period', { type: 'month' }), tolerance = input('tolerance', { inputmode: 'decimal', placeholder: '0.00' });
  const lines = options(node('select', { name: 'lines' }), [['none', 'Without an account'], ['all', 'All, except those in an entry']]), ticks = node('div', { class: 'tick-list' });
  const chains = check('chains', 'Also look under original and reissued tickets', true), go = node('button', { class: 'primary', text: 'Compute' }), said = line(), results = node('div'), list = node('div', { hidden: true }), plan = node('div');
  const wanted = () => [...ticks.querySelectorAll('input:checked')].map(x => x.value);
  function compute(then) {
    const q = { sub: sub.value, period: period.value, lines: lines.value, tolerance: tolerance.value, registers: wanted().join(',') || 'none', chains: chains.querySelector('input').checked ? '1' : '0' };
    return work([go], said, 'match-run', q, r => { state = r; picked.clear(); plan.replaceChildren(); drawResults(); then ? then() : hideList(); });
  }
  const form = node('form', { class: 'panel', onsubmit: e => { e.preventDefault(); compute(); } },
    node('div', { class: 'forms' }, field('Subnominal', sub), field('Period', period), field('Open lines', lines), field('Tolerance AED', tolerance), go),
    node('div', {}, node('strong', { class: 'small-title', text: 'Compare with' }), ticks), chains, said);

  /* ---- the results ---- */
  const WHOLE = ['clears', 'rate', 'value', 'more', 'part'];  // results that can be taken as a whole; the others need a look at each document
  const MEANS = { clears: 'good', rate: 'good', value: 'good', more: 'good', part: 'wait', shared: 'wait', same: 'wait' };
  function drawResults() {
    const r = state, held = r.held.filter(h => h[1]).map(([name, n]) => `${name} ${count(n)}`), by = new Map();
    const rows = r.results.map(x => { const row = [x.name, x.used || '–', x.documents, x.lines, x.aed]; by.set(row, x); return row; });
    results.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: 'Result' }),
      node('p', {}, node('strong', { text: `${some(r.documents, 'document')}, ${some(r.lines, 'open line')}, AED ${amount(r.aed)} at ${r.at}.` }), r.documents ? (held.length ? ` Documents found in ${held.join(', ')}.` : ' None of them is in these registers.') : ' There is nothing to compare.'),
      r.empty.length ? node('p', { class: 'sub', text: `Nothing is loaded for ${r.empty.join(', ')}.` }) : null,
      r.turned.length ? node('p', { class: 'sub', text: `The amounts of ${r.turned.join(', ')} are turned round, as set below.` }) : null,
      ...r.hints.map(([name, same, clears]) => node('p', { class: 'sign-hint' }, node('strong', { text: `Check the sign of ${name}. ` }), `${some(same, 'document has', 'documents have')} the same amount with the same sign there, ${clears ? `and only ${count(clears)} an opposite one` : 'and none an opposite one'}. If its files show the amounts the other way round, an administrator can set it under Account and sign of each register.`)),
      rows.length ? table(['Result', 'Registers', 'Documents', 'Lines', 'Open AED'], rows, { widths: { Documents: 94, Lines: 72, 'Open AED': 128 }, actionsWidth: 190, cells: { Result: (x, row) => node('span', { class: 'chip', 'data-tone': MEANS[by.get(row).kind] || null, text: x }) }, actions: row => { const x = by.get(row); return [
        button('Show', () => { shown = x; doc.value = sought = ''; picked.clear(); plan.replaceChildren(); listed(0, true); }, { 'aria-label': `Show ${x.name}${x.used ? ', ' + x.used : ''}` }),
        WHOLE.includes(x.kind) && gives() ? button('Give accounts', () => { shown = x; doc.value = sought = ''; picked.clear(); listed(0, true).then(() => giving(true)); }, { 'aria-label': `Give accounts: ${x.name}, ${x.used}` }) : null]; } }) : null,
      rows.length ? node('details', {}, node('summary', { text: 'What the results mean' }), node('ul', { class: 'd360-facts' }, ...[...new Map(r.results.map(x => [x.kind, x])).values()].map(x => node('li', {}, node('strong', { text: x.name + ': ' }), x.text)))) : null));
    window.archiveNote(said, r.note);
  }

  /* ---- the documents of one result ---- */
  const doc = input('doc', { type: 'search', maxlength: '20', placeholder: 'Whole ticket number', 'aria-label': 'Ticket' }), listSaid = line(), listHead = node('h2'), grid = node('div'), bar = node('div', { class: 'tick-bar' }), turn = pager(p => listed(p));
  const find = node('form', { class: 'tools', onsubmit: e => { e.preventDefault(); sought = doc.value.trim(); listed(0); } }, doc, node('button', { text: 'Find' }), button('All of this result', () => { doc.value = sought = ''; listed(0); }), button('Save to Excel', e => work(e.currentTarget, listSaid, 'match-export', target(), saved(listSaid)), { 'data-part': 'files.save' }));
  list.append(node('section', { class: 'panel' }, listHead, find, listSaid, grid, turn.box, bar), plan);
  const target = () => ({ kind: shown.kind, used: shown.used, doc: sought });
  function hideList() { list.hidden = true; shown = null; }
  function listed(page, scroll) {
    list.hidden = false; listHead.textContent = shown.name + (shown.used ? ': ' + shown.used : '');
    return work([], listSaid, 'match-list', { ...target(), page, size: pageSize }, r => {
      // One column with what each register holds, in place of an amount column for each of them.
      const ids = new Map(), names = r.headers.slice(4, -1), rows = r.rows.map(x => { const row = [...x.slice(1, 5), x.slice(5, -1), x.at(-1)]; ids.set(row, x[0]); return row; });
      const held = list => chips(names.flatMap((name, i) => list[i] == null ? [] : [node('span', { class: 'chip', text: `${name.replace(/ (AED|FC)$/, '')} ${amount(list[i])}` })]));
      const pick = row => {
        if (!gives() || shown.kind === 'zero') return '';
        const id = ids.get(row), box = node('input', { type: 'checkbox', class: 'pick', 'aria-label': `Tick document ${row[1]} of ${row[0]}`, onchange: () => { box.checked ? picked.set(id, [row[3], row[2]]) : picked.delete(id); drawBar(r); } });
        box.checked = picked.has(id); return box;
      };
      grid.replaceChildren(rows.length ? table(['Subnominal', 'Document', 'Lines', 'Open AED', 'Registers', 'What clears it'], rows, { onDoc: x => doc360.onDoc(x.split(' ')[0]), pick, pickOn: 'Subnominal', cells: { Registers: held }, widths: { Subnominal: 112, Document: 148, Lines: 62, 'Open AED': 118 } }) : node('p', { text: 'No document of this result.' }));
      turn.show(r); drawBar(r); listSaid.textContent = r.total ? `${some(r.total, 'document')} with ${some(r.lines, 'line')}, AED ${amount(r.aed)}.` : '';
      if (scroll) list.scrollIntoView({ block: 'start', behavior: 'smooth' });
    });
  }
  function drawBar(r) {
    const boxes = [...grid.querySelectorAll('.pick')], page = node('input', { type: 'checkbox', onchange: () => { for (const b of boxes) if (b.checked !== page.checked) { b.checked = page.checked; b.dispatchEvent(new Event('change')); } } });
    page.checked = boxes.length > 0 && boxes.every(b => b.checked);
    let sum = 0n; for (const [aed] of picked.values()) sum += cents(aed);
    bar.replaceChildren(...(boxes.length ? [node('label', { class: 'inline-switch' }, page, 'Tick this page')] : []),
      ...(picked.size ? [node('strong', { text: `${some(picked.size, 'document')} ticked, AED ${amount(plain(sum))}` }), button('Give them an account', () => giving(false), { class: 'primary' })] : []),
      ...(boxes.length && WHOLE.includes(shown.kind) ? [button(r.total > 1 ? `Give all ${count(r.total)} an account` : 'Give it an account', () => giving(true), { class: picked.size ? null : 'primary' })] : []),
      ...(shown.kind === 'zero' && window.may('reco.document') ? [button('Reconcile them', () => { el('reco-form').elements.sub.value = sub.value; navigate('reco'); }, { class: 'primary' })] : []));
  }

  /* ---- giving the accounts: what would change, then the save ---- */
  function giving(all) {
    const keys = set.registers.filter(x => shown.used.split(' + ').includes(x.name)), lack = shown.gives ? keys.filter(x => !x.account) : [], status = line(), result = node('div');
    const account = options(node('select', { name: 'account', onchange: () => shape() }), [...(shown.gives ? [['', 'As computed']] : [['', 'Choose an account']]), ...set.accounts]);
    const instead = lack.map(x => [x.key, options(node('select', { required: true }), [['', 'Choose an account'], ...set.accounts])]), rate = options(node('select', { name: 'rate' }), [['exchange', 'Exchange'], ['same', 'The same account']]);
    const note = check('note', 'Write what was found into the comment', false, 'Only on lines without a comment'), go_ = node('button', { class: 'primary', text: 'Check' }), who = all ? null : [...picked.keys()].join(',');
    const only = node('div', { class: 'forms' }, field('Account', account), ...instead.map(([k, s]) => field(`Account for ${set.registers.find(x => x.key === k).name} amounts`, s)), ...(shown.kind === 'rate' ? [field('The exchange difference goes to', rate)] : []), go_);
    function shape() { account.required = !shown.gives; for (const [, s] of instead) { s.disabled = !!account.value; } rate.disabled = !!account.value; }
    shape();
    const ask = node('form', { onsubmit: e => {
      e.preventDefault(); result.replaceChildren();
      const q = { ...(all ? target() : { cids: who }), account: account.value, rate: rate.value, note: note.querySelector('input').checked ? '1' : '0', accounts: JSON.stringify(Object.fromEntries(instead.map(([k, s]) => [k, account.value ? '' : s.value]))) };
      work([go_], status, 'match-check', q, r => drawPlan(r, result, q));
    } }, only, note, status);
    plan.replaceChildren(node('section', { class: 'panel', id: 'registers-plan' }, node('h2', { text: `Give ${all ? (sought ? 'the documents found' : 'all documents of this result') : some(picked.size, 'ticked document')} an account` }),
      node('p', { class: 'sub', text: shown.kind === 'same' ? 'These amounts have the same sign in both places, so an entry would add them up and not clear them. Give the account only when you know that the register shows its amounts the other way round.'
        : shown.kind === 'shared' ? 'The ticket is open in more than one subnominal, and the register has the amount once. Give the account in one of them only.'
          : 'The lines stay in the pool with their account and the remark for the next entry. A line that goes to several accounts is split.' }), ask, result));
    plan.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
  function drawPlan(r, at, q) {
    const status = line(), save = button(r.lines ? `Save ${some(r.lines, 'line')}` : 'Nothing to save', () => { said.replaceChildren(); return work([save], status, 'match-give', {}, d => {
      const text = [`${some(d.lines, 'line')} saved.`, d.split ? `${some(d.split, 'line was', 'lines were')} split into ${count(d.parts)}.` : '', d.stopped ? `Then it stopped: ${d.stopped}` : ''].filter(Boolean).join(' '), kind = shown.kind, used = shown.used;
      plan.replaceChildren();
      return compute(() => { doc.value = sought = ''; shown = state.results.find(x => x.kind === kind && x.used === used); shown ? listed(0) : hideList(); said.prepend(node('strong', { text: text + ' ' }), button('Show lines with an account', () => openLines({ sub: sub.value.trim(), account: 'ANY' })), ' '); });
    }); }, { class: 'primary' });
    save.disabled = !r.lines;
    const list = button('Save as an Excel list', () => work([list, save], status, 'match-accounts-export', q, x => { status.textContent = `Saved ${x.file} with ${some(x.lines, 'line')}. Change it in Excel and load it under Accounts for entries.`; }),
      { 'data-part': 'files.save', title: 'The list of Accounts for entries with these accounts and amounts filled in' });
    const say = [[r.whole, 'line goes', 'lines go', ' to one account as a whole'], [r.split, 'line is', 'lines are', ' split'], [r.changed, 'document has', 'documents have', ' changed since the comparison and is left out. Compute again to see it'.replace('is', r.changed === 1 ? 'is' : 'are').replace('it', r.changed === 1 ? 'it' : 'them')],
      [r.by_hand, 'document has', 'documents have', ' lines in both directions that cannot be shared out here. Give them their accounts by hand'], [r.outside || 0, 'document is', 'documents are', ' in a subnominal that is not assigned to you, and left out'], [r.problems, 'line has', 'lines have', ' a problem']]
      .filter(x => x[0]).map(([n, one, many, text]) => some(n, one, many) + text + '.');
    if (r.rest[0]) say.push(`${some(r.rest[0], 'new open line')} of AED ${amount(r.rest[1])} ${r.rest[0] === 1 ? 'holds' : 'in total hold'} what no register covers.`);
    at.replaceChildren(node('ul', { class: 'd360-facts' }, ...(say.length ? say : ['No line can be given an account.']).map(t => node('li', { text: t }))), ...(r.totals.length ? [table(['Account', 'Lines', 'AED'], r.totals)] : []), node('div', { class: 'pager' }, save, r.lines ? list : null, status),
      ...(r.shown.length ? [node('details', {}, node('summary', { text: `Lines (${r.lines > r.shown.length ? 'first ' : ''}${count(r.shown.length)})` }), table(r.headers.slice(1), r.shown.map(x => x.slice(1)), { ...doc360, widths: { 'Line ID': 108, Subnominal: 98, Month: 82, Document: 122, AED: 112 } }))] : []),
      ...(r.not_used.length ? [node('details', { open: true }, node('summary', { text: 'Lines not used' }), table(['Line', 'Why'], r.not_used.map(x => x.slice(1))))] : []));
    at.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }

  /* ---- the account and the sign of each register ---- */
  const setSaid = line(), setBox = node('div');
  function drawAccounts() {
    const admin = window.rights?.level === 'admin' && window.may('setup.accounts'), pick = (x, what, pairs, value) => { const s = options(node('select', { 'aria-label': `${what} of ${x.name}`, 'data-register': x.key }), pairs, value); s.disabled = !admin; return s; };
    const rows = set.registers.map(x => [x.name, pick(x, 'Account', [['', 'None: ask each time'], ...set.accounts], x.account), x.signed ? pick(x, 'Sign', [['', 'A balance: the opposite amount clears'], ['1', 'Turned round: the same amount clears']], x.turned ? '1' : '') : null]);
    const read = i => JSON.stringify(Object.fromEntries(rows.filter(r => r[i]).map(r => [r[i].dataset.register, i === 1 ? r[i].value : !!r[i].value])));
    const save = button('Save', () => work(save, setSaid, 'match-accounts', { accounts: read(1), turned: read(2) }, r => { set = r; drawAccounts(); setSaid.textContent = 'Saved. The next comparison uses it.'; }));
    setBox.replaceChildren(node('details', { class: 'panel', open: !!setBox.querySelector('details')?.open }, node('summary', { text: 'Account and sign of each register' }), node('p', { class: 'sub', text: 'The account an open line goes to when the register clears it, and how the files of the register show their amounts. EMD and Paid Seat have amounts without a sign.' }),
      table(['Register', 'Account', 'Amounts in its files'], rows, { cells: { Account: x => x, 'Amounts in its files': x => x || 'Without a sign' }, widths: { Register: 130 } }), admin ? node('div', { class: 'pager' }, save) : node('p', { class: 'sub', text: 'An administrator can change them.' }), setSaid));
  }
  function drawTicks() {
    const was = ticks.childElementCount ? wanted() : null;
    ticks.replaceChildren(...set.registers.filter(x => window.may(PARTS[x.key])).map(x => { const c = check('register', x.name, was ? was.includes(x.key) : true); c.querySelector('input').value = x.key; return c; }));
  }
  el('registers-box').append(form, results, list, setBox);

  const others = window.toolOpen;
  window.toolOpen = id => {
    others(id); if (id !== 'pool-registers') return;
    if (!state) { sub.value = poolForm.sub.value.trim().toUpperCase(); if (/^\d{4}-\d{2}$/.test(poolForm.period.value.trim())) period.value = poolForm.period.value.trim(); }
    route('match-options', {}).then(r => { set = r; tolerance.title = `At most AED ${r.maximum}, see Admin panel > Limits`; drawTicks(); drawAccounts(); }, e => { said.textContent = e.message; });
  };

  /* ---- beside the lines of the pool ---- */
  let asked = 0;
  window.registersShown = () => poolForm.registers.checked && window.may('pool.registers');
  /* rows: the lines of the page as the pool gives them. keep: takes the text of a line for its details. */
  window.fillRegisters = async (rows, keep) => {
    const mine = ++asked, cells = [...document.querySelectorAll('#pool-grid td[data-label=Registers]')], docs = rows.map(x => String(x[4] ?? '').trim());
    for (const c of cells) c.textContent = '…';
    let got = { found: {}, open: {} }, why = '';
    try { got = await route('match-page', { docs: JSON.stringify([...new Set(docs.filter(Boolean))]) }); } catch (e) { why = e.message; }
    if (mine !== asked) return;
    cells.forEach((c, i) => {
      // Green with a tick: the amount fits this line, or all open lines of its document together; balances also when they do so with each other.
      const list = got.found[docs[i]] || [], abs = n => n < 0n ? -n : n, open = [rows[i][9], got.open[docs[i]]?.[rows[i][1]]].map(x => cents(String(x ?? ''))).filter(Boolean);
      keep(i, list.map(([name, aed]) => `${name} ${amount(aed)}`).join(', '));
      const together = list.filter(x => x[4]).reduce((a, x) => a + cents(x[1]), 0n);
      c.replaceChildren(chips(list.map(([name, aed, n, last, balance]) => {
        const there = cents(aed), fits = open.some(o => balance ? there === -o || together === -o : abs(there) === abs(o));
        return node('span', { class: 'chip', 'data-tone': fits ? 'good' : null, title: `${some(n, 'line')}${last ? `, latest ${last}` : ''}${fits ? '. It fits what is open.' : ''}`, text: `${name} ${amount(aed)}${fits ? ' ✓' : ''}` });
      })));
      if (why) c.title = why;
    });
    cells[0]?.closest('.table-wrap').fit();
  };
  let own = false;  // whether the tick was set here
  const start = d => { if (!own && d) poolForm.registers.checked = !!d.registers; };
  document.addEventListener('rights', e => { start(e.detail); if (set.registers.length) drawTicks(); }); start(window.rights);
  poolForm.registers.onchange = () => { own = true; route('save-appearance', { registers: poolForm.registers.checked ? '1' : '0' }).catch(() => {}); loadLocal('pool', localPages.pool); };
})();
