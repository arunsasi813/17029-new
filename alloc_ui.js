/* Entries: an entry followed line by line (entries.py), Allocation, the lines a subnominal keeps for the transfer an entry of another one brings
   (allocations.py), and the options of the entries. appearance.py adds this file after entry_ui.js, which has the screen and its tabs. */
(function () {
  'use strict';
  const { node, count, some, month } = window.ui;
  const { button, line, field, input, options, work, cents, plain, doc360, check, pager } = window.kit;
  const screen = window.entryScreen, ticket = x => /^(\d{3}-?)?\d{10}$/.test(x || '');
  /* A reconciliation code is a document, or for what is posted by currency its currency, day and subnominal. */
  const codeCell = x => ticket(x) ? button(x, () => window.open360(x), { class: 'line-link', title: 'Open Document 360' }) : node('span', { class: /^[A-Z]{3}\d{8,}$/.test(x || '') ? 'chip code' : null, title: /^[A-Z]{3}\d{8,}$/.test(x || '') ? 'Posted by currency: currency, day and subnominal' : null, text: x || '–' });
  window.codeCell = codeCell;
  const tile = (label, value, note, tone) => node('div', { class: 'tile', 'data-tone': tone || null }, node('span', { text: label }), node('b', { text: value }), note ? node('small', { text: note }) : null);

  /* ---- 1. the exception lines of an entry, as they stand now ---- */
  window.entryTrack = r => {
    const t = r.track, at = r.headers.indexOf('State'), tone = { 'Not posted': 'wait', 'Posted, agrees': 'good', Differs: 'bad', Nets: null };
    const words = x => { const key = Object.keys(tone).find(k => (x || '').startsWith(k)); return x ? node('span', { class: 'chip', 'data-tone': key ? tone[key] : null, text: x }) : ''; };
    return [node('div', { class: 'tiles small' }, tile('Exception lines', count(t.lines), `${count(t.cleared)} cleared`, t.cleared === t.lines ? 'good' : null), tile('Posted in OF', `${count(t.posted)} of ${count(t.codes)}`, 'reconciliation codes', t.posted === t.codes ? 'good' : null), tile('Open now for them', `AED ${amount(t.open)}`, 'all open lines of these documents')),
      ...(t.others.length ? [node('p', { class: 'confirm', text: `OF has more under this entry: ${t.others.map(([x, v]) => `${x || 'no code'} AED ${amount(v)}`).join(', ')}.` })] : []),
      table(r.headers, r.rows, { ...doc360, primary: ['Reconciliation code', ...(r.rows.some(x => x[0] !== x[1]) ? ['Document'] : ['Period']), 'Line ID', 'Account', 'Entry AED', 'Line now', 'Posted in OF AED', 'Open now AED', 'State'], widths: { 'Reconciliation code': 124, Document: 106, 'Line ID': 106, Period: 76, Account: 122, 'Entry AED': 94, 'Line now': 80, 'Posted in OF AED': 100, 'Open now AED': 94, State: 150 }, give: ['Line now', 'Document', 'Period', 'Account'],
        cells: { 'Reconciliation code': (x, row) => row[at] ? codeCell(x) : node('span', { class: 'again', text: x || '' }), State: words, 'Line now': x => node('span', { class: x === 'Open' ? null : 'done-line', text: x }) }, rowData: row => row[at] ? { first: '1' } : null, onID: uid => { navigate('pool-notes'); loadAnnotation(uid); } })];
  };

  /* ---- 2. one transfer: which lines are for it ---- */
  /* t: { entry, sub, doc }. after: what to do when something was saved. */
  async function openAllocation(t, after = () => {}) {
    const said = line(), body = node('div', { class: 'dialog-body' }), foot = node('div', { class: 'dialog-foot' }), title = node('h2'), note = node('p'), q = { id: t.entry, sub: t.sub, doc: t.doc };
    const box = node('dialog', { class: 'form-dialog alloc-dialog', 'aria-label': 'Lines for an entry', onclose: () => box.remove() }, node('div', { class: 'dialog-head' }, node('div', {}, title, note)), body, foot);
    document.body.append(box); box.showModal();
    const ticked = new Map(), more = new Map();
    const shut = () => button('Close', () => box.close()), done = async text => { box.close(); window.toast?.(text); await after(); };
    async function draw(find = '') {
      let r;
      try { r = await route('entry-allocation', { ...q, find }); } catch (e) { said.textContent = e.message; foot.replaceChildren(said, shut()); return; }
      const rights = screen.may(r.sub) && window.may('entries.allocate') && r.state !== 'cancelled', kept = ['kept', 'found', 'differs', 'cleared'].includes(r.state), need = cents(r.need), near = cents(r.near);
      title.textContent = `${r.source} takes AED ${amount(r.aed)} of ${r.doc || 'no document'} to ${r.sub}`;
      note.textContent = `Entry ${r.id}, ${r.month}, by ${window.person(r.actor)}. Its posting of AED ${amount(r.aed)} clears lines of AED ${amount(r.need)} here.${r.ref ? ` Posted in OF as ${r.ref}.` : ''}`;
      const heads = ['Line ID', 'Period', 'Document', 'Sale / Refund', 'Invoice', 'AED', 'Final remarks', 'Account'], at = heads.map(h => r.headers.indexOf(h)), money = r.headers.indexOf('AED');
      const row = (x, pick) => { const tick = pick ? node('input', { type: 'checkbox', 'aria-label': 'Take line ' + x[0], onchange: () => { tick.checked ? ticked.set(x[0], x) : ticked.delete(x[0]); tally(); } }) : null; if (tick) tick.checked = ticked.has(x[0]);
        return node('tr', {}, node('td', {}, tick), ...at.map(i => node('td', { class: i === money ? 'num' + (Number(x[i]) < 0 ? ' neg' : '') : null, text: i === money ? amount(x[i]) : heads[at.indexOf(i)] === 'Period' ? month(x[i]) : x[i] || '–' }))); };
      const grid = (rows, pick) => node('div', { class: 'table-wrap lookup-wrap' }, node('table', { class: 'keep suggest-table alloc-table' }, node('thead', {}, node('tr', {}, node('th', { 'aria-label': 'Take' }), ...heads.map(h => node('th', { scope: 'col', class: h === 'AED' ? 'num' : null, text: h })))), node('tbody', {}, ...rows.map(x => row(x, pick)))));
      if (kept || !rights) {
        const free = button('Take them out', () => work(free, said, 'entry-allocation-free', q, () => done(`The lines are free again. Choose others under Entries > Allocation.`)), { class: 'danger' });
        const clear = button('Clear with the posting', () => work(clear, said, 'entry-allocation-clear', { id: r.id, sub: r.sub }, d => done(`${some(d.docs, 'document')} of ${r.id} moved to the Offset Pool under ${d.codes}.`)), { class: 'primary' });
        body.replaceChildren(node('p', {}, node('span', { class: 'chip', 'data-tone': TONE[r.state], text: r.words }), r.how ? ` ${r.how}${r.by && r.by !== 'app' ? ` by ${window.person(r.by)}` : ''}.` : ''), r.rows.length ? grid(r.rows, false) : node('p', { text: 'No open line of this document.' }), ...(rights ? [] : [node('p', { class: 'sub', text: screen.may(r.sub) ? 'Choosing lines is not possible for you here.' : `${r.sub} is not assigned to you.` })]));
        foot.replaceChildren(said, shut(), ...(rights && kept && r.state !== 'cleared' ? [free] : []), ...(rights && r.state === 'found' ? [clear] : [])); return;
      }
      for (const x of r.more) more.set(x[0], x);
      if (!ticked.size && !find) for (const x of r.rows) if (r.take.includes(x[0])) ticked.set(x[0], x);
      const sums = node('div', { class: 'alloc-sums', 'aria-live': 'polite' }), rest = node('div', { class: 'alloc-rest' }), go = button('Keep the ticked lines', save, { class: 'primary' });
      const none = button('Nothing here is for it', () => work(none, said, 'entry-allocation-none', q, () => done(`${r.sub} keeps no line for ${r.id}. This can be changed under Entries > Allocation.`)));
      const seek = input('find', { placeholder: 'Document or invoice', maxlength: '60', 'aria-label': 'Look for other lines', value: find }), look = button('Look for other lines', () => seek.value.trim() ? draw(seek.value.trim()) : seek.focus());
      seek.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); look.click(); } };
      let how = '', off = null;
      function tally() {
        const total = [...ticked.values()].reduce((n, x) => n + cents(x[money]), 0n), over = total - need, abs = n => n < 0n ? -n : n, fits = ticked.size && abs(over) <= near, same = total * need > 0n; how = ''; off = null; rest.replaceChildren();
        sums.replaceChildren(...[['Needed', need], ['Ticked', total], ['Difference', over]].map(([k, v]) => node('span', {}, node('small', { text: k }), node('b', { class: k === 'Difference' && ticked.size ? fits ? 'fits' : 'differs' : null, text: 'AED ' + amount(plain(v)) }))));
        go.disabled = !fits; go.textContent = ticked.size ? `Keep ${some(ticked.size, 'line')} for ${r.id}` : 'Tick the lines';
        if (!ticked.size || fits) return;
        if (!same) { rest.append(node('p', { class: 'sub', text: `The lines need the opposite sign of the entry: AED ${amount(r.need)} in total.` })); return; }
        const larger = abs(total) > abs(need), big = [...ticked.values()].filter(x => cents(x[money]) * over > 0n && abs(cents(x[money])) > abs(over)).sort((a, b) => Number(abs(cents(b[money])) - abs(cents(a[money]))));
        if (larger && !big.length) { rest.append(node('p', { class: 'sub', text: `The ticked lines are AED ${amount(plain(abs(over)))} too much, and none of them is large enough to take it off. Untick a line.` })); return; }
        const yes = check('rest', larger ? 'Split the difference off as a new open line' : 'Keep them all the same', false, larger ? null : `AED ${amount(plain(abs(over)))} of the posting stays open then`), x = yes.querySelector('input'), which = larger ? options(node('select', { 'aria-label': 'Line the difference comes off' }), big.map(l => [l[0], `${l[0]}, AED ${amount(l[money])}`])) : null, told = node('p', { class: 'sub' });
        const say = () => { how = x.checked ? larger ? 'split' : 'part' : ''; off = larger ? which.value : null; go.disabled = !how; if (larger) { const l = cents(ticked.get(which.value)[money]); told.textContent = `${which.value} of AED ${amount(plain(l))} becomes AED ${amount(plain(l - over))}, kept for the entry, and AED ${amount(plain(over))}, a new open line.`; } };
        x.onchange = say; if (which) which.onchange = say; rest.append(yes, ...(larger ? [field('Taken off line', which), told] : [])); say();
      }
      function save() { return work([go, none], said, 'entry-allocate', { ...q, ids: JSON.stringify([...ticked.keys()]), how, line: off || '' }, d => done(`${some(d.lines, 'line')} of AED ${amount(d.aed)} ${d.lines === 1 ? 'is' : 'are'} kept for ${d.id}.${d.rest ? ` AED ${amount(d.rest[1])} is a new open line, ${d.rest[0]}.` : ''}`)); }
      body.replaceChildren(node('p', { class: 'sub', text: r.rows.length ? 'Tick the lines this entry is for. They stay in the Exception Pool, and the reconciliation leaves them alone until the posting clears them.' : 'There is no open line of this document. Look for the lines it is for, or say that nothing here is for it.' }),
        ...(r.rows.length ? [grid(r.rows, true)] : []), ...(more.size ? [node('h3', { text: 'Other lines' }), grid([...more.values()], true)] : find ? [node('p', { class: 'sub', text: `No open line of ${r.sub} for ${find}.` })] : []), node('div', { class: 'pager alloc-find' }, seek, look), sums, rest);
      foot.replaceChildren(said, button('Cancel', () => box.close()), none, go); tally();
    }
    await draw();
  }
  window.openAllocation = openAllocation;

  /* ---- 3. the tab Allocation ---- */
  const TONE = { choose: 'wait', exact: 'wait', kept: 'good', found: 'busy', differs: 'bad', cleared: 'good', cancelled: null, left: null, none: null, arrived: null, away: null };
  const GROUPS = [['todo', 'To allocate'], ['kept', 'Kept for an entry'], ['none', 'No open line here'], ['done', 'Done'], ['all', 'All']];
  let show = 'todo';
  const filter = node('form', { onsubmit: e => { e.preventDefault(); void list(0); } }), chips = node('div', { class: 'chip-row seg', role: 'group', 'aria-label': 'Which transfers' }), grid = node('div'), arrived = node('div', { class: 'pager alloc-arrived', hidden: true }), turn = pager(at => list(at)), said = line();
  filter.append(node('div', { class: 'filters' }, field('Subnominal that receives them', input('sub', { list: 'sub-codes', placeholder: 'All subnominals' })), field('Document', input('doc', { placeholder: 'Part of a number', maxlength: '60' })), node('button', { text: 'Refresh' })));
  async function list(at) {
    said.textContent = '';
    try {
      const r = await route('entry-allocations', { ...formValues(filter), show, page: at, size: pageSize }); if (!r.on) return false;
      const all = Object.values(r.groups).reduce((n, g) => n + g[0], 0);
      chips.replaceChildren(...GROUPS.map(([k, name]) => { const n = k === 'all' ? all : r.groups[k][0], b = button('', () => { show = k; void list(0); }, { 'aria-pressed': String(k === show), title: k === 'all' ? null : `AED ${amount(r.groups[k][1])}` }); b.append(name + ' ', node('b', { text: count(n) })); return b; }));
      arrived.replaceChildren(...r.clear.map(sub => { const go = button(`Clear what arrived for ${sub}`, () => work(go, said, 'entry-allocation-clear', { sub }, async d => { await list(0); screen.counts(); said.textContent = `${some(d.docs, 'document')} with ${some(d.lines, 'line')} of ${sub} moved to the Offset Pool under ${d.codes}.` + (Number(d.difference) ? ` Exchange Impact AED ${amount(d.difference)}.` : ''); }), { class: 'primary', 'data-part': 'entries.allocate', 'data-write': '' }); return screen.may(sub) ? go : ''; }));
      arrived.hidden = !r.clear.length; turn.show(r);
      const heads = ['Entry', 'From', 'To', 'Document', 'Entry AED', 'Open AED here', 'Kept AED', 'State'], places = heads.map(h => r.headers.indexOf(h)), by = new Map(), rows = r.rows.map((x, i) => { const y = places.map(j => x[j]); by.set(y, r.states[i]); return y; }), again = () => { screen.counts(); return list(at); };
      grid.replaceChildren(r.total ? table(heads, rows, { ...doc360, links: { Entry: id => window.showEntry(id) }, widths: { Entry: 84, From: 72, To: 72, Document: 128, 'Entry AED': 112, 'Open AED here': 112, 'Kept AED': 108 }, cells: { State: (x, row) => node('span', { class: 'chip', 'data-tone': TONE[by.get(row).state], text: x }) },
        actions: row => { const s = by.get(row), act = ['choose', 'exact'].includes(s.state) && screen.may(s.sub); return [button(act ? 'Choose the lines' : 'Open', () => openAllocation(s, again), act ? { class: 'primary', 'data-part': 'entries.allocate' } : null)]; }, actionsWidth: 150 })
        : node('p', { text: { todo: 'No transfer waits for lines. Lines with exactly the amount were kept without asking.', kept: 'No line is kept for an entry of another subnominal.', none: 'Every transfer has an open line here.', done: 'Nothing is cleared yet.', all: 'No other subnominal has taken an entry against one of yours.' }[show] }));
      return true;
    } catch (e) { said.textContent = e.message; return true; }
  }
  /* Gives the parts of the tab, or null while allocation is switched off: the tab then only lists the transfers. */
  window.allocationTab = async (which, sub) => {
    if (which) show = which; if (sub !== undefined) filter.elements.sub.value = sub;
    if (!await list(0)) return null;
    return [node('p', { class: 'sub', text: 'What entries of other subnominals bring to yours. The lines they are for are kept: the reconciliation does not touch them until the posting arrives from OF and clears them. A line with exactly the amount is kept without asking; for the others somebody chooses.' }), filter, chips, arrived, said, turn.box, grid];
  };

  /* ---- 4. the tab Options ---- */
  const TEXT = {
    'entry-keep': ['Keep the lines of an entry for its posting', 'The reconciliation, its proposals and the suggested matches leave the lines of an entry alone until its posting clears them. Manual Reco lists them only when you tick it.', 'The lines of an entry can be matched like any other line. Its posting then finds nothing to clear.'],
    'entry-currency': ['Post Exchange by currency', 'An account that has one line for the whole entry, such as Exchange, gets one line for each currency on both sides. Its reconciliation code is currency, day (MMDDYY) and subnominal, for example USD122926692, and the posting is found by it.', 'The 17029 side has a line for each document, and Exchange one line for all of them.'],
    'entry-allocate': ['Allocation', 'A subnominal that receives a transfer keeps its own lines for it. Its Exception Pool marks the document, and the tab Allocation shows what is still to be chosen.', 'Transfers are only listed. No line of the other subnominal is kept.'],
    'entry-allocate-auto': ['Keep an exact line without asking', 'When one open line of the document has the amount of the entry, or all of them together have it, up to AED 0.10, they are kept at once. Lines that already have an account are asked about.', 'Somebody chooses the lines of every transfer.'],
  };
  window.entryOptions = async () => {
    const told = line(), host = node('div', { class: 'entry-options' });
    const draw = r => {
      const can = window.may('entries.options') && screen.writes();
      host.replaceChildren(...r.options.map(o => {
        const [name, on, off] = TEXT[o.name], x = node('input', { type: 'checkbox', role: 'switch', 'aria-label': name, disabled: !can || o.name === 'entry-allocate-auto' && !r.options.find(y => y.name === 'entry-allocate').on }); x.checked = o.on;
        x.onchange = () => work(x, told, 'entry-option-save', { name: o.name, active: x.checked ? '1' : '0' }, d => { draw(d); screen.counts(); told.textContent = `${name}: ${x.checked ? 'on' : 'off'}.${d.kept ? ` ${some(d.kept, 'transfer')} got ${d.kept === 1 ? 'its' : 'their'} lines.` : ''}`; }).then(() => { if (x.isConnected) x.checked = o.on; });
        return node('label', { class: 'option-card', 'data-on': o.on ? '1' : null }, x, node('span', {}, node('strong', { text: name }), node('small', { text: o.on ? on : off })));
      }), ...(can ? [] : [node('p', { class: 'sub', text: 'You can see the options, not change them.' })]),
        ...(r.history.length ? [node('details', {}, node('summary', { text: 'Who changed them' }), table(['Option', 'Set to', 'By', 'When (UTC)'], r.history.map(h => [h[0], h[1], window.person(h[2]), h[3]])))] : []));
    };
    try { draw(await route('entry-options', {})); } catch (e) { told.textContent = e.message; }
    return [node('p', { class: 'sub', text: 'They count for everyone who works in this workspace.' }), host, told];
  };
})();
