/* Opening & Subnominals: the subnominals in a list, and everything about the one that is chosen beside it: how its balance in OF moved, its
   opening, whether it is a debit or a credit one, where it takes part (sides.py), and deleting it (erase.py). The forms for the opening are in
   index.html and run_ui.js; they are put in their place here. appearance.py adds this file after month_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work } = window.kit;
  const { moveChart, spark, countUp } = window.charts;
  const root = document.documentElement, NAME = { debit: 'Debit', credit: 'Credit' }, piece = k => document.querySelector(`[data-piece=${k}]`);
  const admin = () => window.rights?.level === 'admin', viewer = () => window.rights?.level === 'viewer', closed = () => !!root.dataset.year, size = n => n == null ? '' : n < 1e4 ? `${count(n)} bytes` : n < 1e6 ? `${(n / 1e3).toFixed(0)} KB` : `${(n / 1e6).toFixed(1)} MB`;
  const dayOf = d => /^\d{4}-\d{2}-\d{2}$/.test(d) ? new Date(d + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : d;
  const arrow = v => Number(v) > 0 ? '▲' : Number(v) < 0 ? '▼' : '';

  /* ---- 1. the list ---- */
  let data = null, chosen = '', tab = 'moved', turn = 0;  // chosen: a subnominal, '' for all of them, '+' for a new one
  const box = el('subs-box'), said = line(), find = input('find', { type: 'search', placeholder: 'Find a subnominal', 'aria-label': 'Find a subnominal', autocomplete: 'off' }), rows = node('div', { class: 'subs-rows' }), detail = node('section', { class: 'subs-detail', 'aria-live': 'off' });
  const sideOf = options(node('select', { 'aria-label': 'Which subnominals' }), [['all', 'Debit and credit'], ['debit', 'Debit only'], ['credit', 'Credit only'], ['off', 'Inactive']]);
  const fresh = button('Register a subnominal', () => show('+'), { class: 'primary', 'data-write': '' });
  box.append(node('div', { class: 'subs' }, node('div', { class: 'subs-list' }, fresh, find, sideOf, rows, said), detail));
  find.oninput = sideOf.onchange = () => list();
  const seen = () => data.rows.filter(x => (sideOf.value === 'all' || (sideOf.value === 'off' ? !x.active : x.side === sideOf.value)) && x.sub.toLowerCase().includes(find.value.trim().toLowerCase()));
  function list() {
    const held = rows.contains(document.activeElement) ? document.activeElement.dataset.sub : null, one = (key, ...kids) => node('button', { type: 'button', class: 'sub-row', 'data-sub': key, 'aria-current': key === chosen ? 'true' : null, onclick: () => show(key) }, ...kids);
    rows.replaceChildren(one('', node('strong', { text: 'All subnominals' }), node('small', { text: some(data.rows.length, 'subnominal') })), ...seen().map(x => one(x.sub, node('i', { 'data-side': x.side, title: NAME[x.side] }), node('strong', { text: x.sub }),
      node('b', { text: x.balance == null ? '' : amount(x.balance) }), node('small', { text: !x.pool ? 'No opening yet' : !x.active ? 'Inactive' : `Released to ${month(x.last)}` }))));
    if (held != null) rows.querySelector(`[data-sub="${held}"]`)?.focus();
  }
  async function load(then) {
    const mine = ++turn;
    try { const r = await route('sub-overview', {}); if (mine !== turn) return; data = r; said.textContent = ''; if (chosen && chosen !== '+' && !data.rows.some(x => x.sub === chosen)) chosen = ''; list(); if (then !== 'list') draw(); else head(); } catch (e) { if (mine === turn) said.textContent = e.message; }
  }
  function show(sub) { chosen = sub; if (sub && sub !== '+' && !tabsOf(row()).some(([k]) => k === tab)) tab = 'moved'; list(); draw(); if (detail.getBoundingClientRect().top < 0 || innerWidth < 900) detail.scrollIntoView({ block: 'start', behavior: 'smooth' }); }
  const row = () => data?.rows.find(x => x.sub === chosen);

  /* ---- 2. what is beside it ---- */
  const tabs = (all, now, pick) => node('div', { class: 'sub-tabs', role: 'tablist' }, ...all.map(([k, text]) => button(text, () => pick(k), { role: 'tab', 'aria-selected': String(k === now) })));
  const top = node('div', { class: 'sub-top' }), body = node('div', { class: 'sub-body' }), store = el('page-admin').querySelector(':scope>div[hidden]');
  const put = (...kids) => { for (const x of [...body.querySelectorAll('[data-piece],#parts-box,#switch-box,#erase-box')]) store.append(x); body.replaceChildren(...kids.filter(Boolean)); };  // the forms are kept, whatever is shown
  const tabsOf = x => [['moved', 'Balance movement'], ['opening', 'Opening'], ['settings', 'Settings'], ...(admin() && !closed() ? [['erase', 'Delete or start again']] : [])];
  let every = 'balances';
  function draw() {
    if (!data) return; detail.classList.toggle('one', !!chosen && chosen !== '+'); detail.replaceChildren(top, body); head();
    if (chosen === '+') { newOne(); return; }
    const x = row(); if (!x) { ({ balances, parts: takePart, checks, changes })[every](); return; }
    preset(x); ({ moved, opening, settings, erase })[tab](x);
  }
  function head() {
    const x = row(), stat = (name, text, note) => node('div', { class: 'stat', title: note || null }, node('small', { text: name }), node('b', { text }));
    if (chosen === '+') top.replaceChildren(node('div', { class: 'sub-title' }, node('h2', { text: 'Register a subnominal' })), node('p', { class: 'sub', text: 'Each subnominal is registered once, with the items that are open at the last closed month. After that its months are generated and released.' }));
    else if (!x) top.replaceChildren(node('div', { class: 'sub-title' }, node('h2', { text: 'All subnominals' })), tabs([['balances', 'Balances'], ['parts', 'Where they take part'], ['checks', 'Openings'], ['changes', 'Changes']], every, k => { every = k; draw(); }));
    else top.replaceChildren(node('div', { class: 'sub-title' }, node('h2', { text: x.sub }), node('span', { class: 'chip side-chip', 'data-side': x.side, text: NAME[x.side] }), node('span', { class: 'chip', 'data-tone': x.active ? 'good' : 'bad', text: x.active ? 'Active' : 'Inactive' }), x.other.length ? node('span', { class: 'sub-with' }, 'Goes with ', ...x.other.flatMap((s, i) => [i ? ', ' : '', button(s, () => show(s), { class: 'link-cell' })])) : null),
      x.pool ? node('div', { class: 'deck-stats' }, stat(`Opening, ${month(x.start)}`, amount(x.opening)), stat(`Balance in OF, ${month(x.last)}`, amount(x.balance)), x.moved == null ? null : stat(`Moved in ${month(x.last)}`, `${arrow(x.moved)} ${amount(Math.abs(Number(x.moved)))}`.trim(), amount(x.moved)), stat('Next month', month(x.next), x.loaded ? 'Its OF balance is loaded' : 'Its OF balance is not loaded yet')) : null,
      tabs(tabsOf(x), tab, k => { tab = k; draw(); }));
    countUp(top);
  }

  /* all of them */
  function balances() {
    const heads = ['Subnominal', 'Goes with', 'Opening AED', 'Released to', 'Moved AED', 'Balance in OF AED', 'From month to month'], money = (v, title) => node('td', { class: 'amount', title }, v == null ? '–' : amount(v));
    put(data.rows.length ? node('div', { class: 'table-wrap' }, node('table', { class: 'keep subs-table' }, node('thead', {}, node('tr', {}, ...heads.map((h, i) => node('th', { scope: 'col', class: [2, 4, 5].includes(i) ? 'amount' : null, text: h })))),
      node('tbody', {}, ...data.rows.map(x => node('tr', { onclick: e => { if (!e.target.closest('button')) show(x.sub); } }, node('th', { scope: 'row' }, node('i', { 'data-side': x.side, title: NAME[x.side] }), button(x.sub, () => show(x.sub), { class: 'link-cell' }), x.active ? null : node('small', { text: ' inactive' })), node('td', { text: x.other.join(', ') || '–' }),
        money(x.opening, x.pool ? 'Opening of ' + month(x.start) : null), node('td', { text: x.pool ? month(x.last) : 'No opening yet' }), money(x.moved), money(x.balance), node('td', { class: 'its-way' }, spark(x.line, 110, 24)))))))
      : node('p', { class: 'sub', text: 'No subnominal is registered yet. Register the first one with the button at the left.' }));
  }
  function checks() { const title = node('h3', { text: 'Openings that were entered as one amount', hidden: true }); put(piece('check'), title, el('parts-box')); window.partList('').then(() => { title.hidden = el('parts-box').hidden; }); }
  function changes() { put(node('p', { class: 'sub', text: 'Who declared a subnominal as debit or credit, and linked it.' }), data.log.length ? table(data.log_headers, data.log.map(x => [when(x[0]), x[1], x[2], x[3], window.person(x[4])])) : node('p', { text: 'Nothing was changed yet.' })); }

  /* how its balance moved */
  function moved(x) {
    if (!x.pool) return put(node('p', { text: `${x.sub} has no opening yet, so there is no balance to show.` }), button('Register its opening', () => { tab = 'opening'; draw(); }));
    const holder = node('div', { class: 'sub-chart fresh' }), list_ = node('div'); put(holder, list_);
    route('sub-movement', { sub: x.sub }).then(r => {
      if (!holder.isConnected) return;
      if (!r.total.length) { holder.remove(); list_.replaceChildren(node('p', { text: `The opening of ${month(x.start)} is AED ${amount(x.opening)}. No month was released yet.` })); return; }
      holder.append(moveChart(r.total));
      const keep = [2, 3, 4, 5, 6, 7, 8].filter(i => i !== 8 || r.lines.some(l => l[8])); list_.replaceChildren(table(keep.map(i => r.headers[i]), r.lines.map(l => keep.map(i => i === 2 ? month(l[i]) : i === 7 ? dayOf(l[i]) : l[i]))));
    }).catch(e => { list_.replaceChildren(node('p', { text: e.message })); });
  }

  /* ---- 3. its opening ---- */
  const form = el('pool-opening'), manage = el('opening-manage');
  const way = (name, note, open_, ...kids) => { const d = node('details', { class: 'do', ontoggle: () => { if (d.open) open_?.(); } }, node('summary', {}, node('span', {}, node('strong', { text: name }), node('small', { text: note }))), node('div', { class: 'do-body' }, ...kids)); return d; };
  function opening(x) {
    if (x.side !== root.dataset.side) return put(node('p', { text: `${x.sub} is a ${x.side} subnominal. Its opening is worked on in the ${NAME[x.side]} tab.` }), button(`Open it in the ${NAME[x.side]} tab`, () => window.openTab(x.side, { page: 'admin', sub: x.sub })));
    if (!x.pool) return put(viewer() ? node('p', { text: `${x.sub} has no opening yet.` }) : node('h3', { text: `Register the opening of ${x.sub}` }), viewer() ? null : piece('register'));
    const o = x.opened, by = o ? `${{ register: 'Registered', 'replace-result': 'Replaced', amend: 'Corrected', carried: 'Carried over from the year before' }[o.action] || 'Registered'} on ${when(o.at)}${o.by ? ' by ' + window.person(o.by) : ''}.` : '';
    const said_ = node('p', {}, `The opening of ${month(x.start)} is AED ${amount(x.opening)}. ${by}`); if (viewer()) return put(said_);
    put(said_,
      x.parts ? way('Upload its documents', 'The opening was entered as one amount. Its documents can come later, all at once or in parts.', () => void window.partList(x.sub), el('parts-box')) : null,
      way('Correct its lines', 'Change, add or take out lines. The total stays the same.', null, piece('amend')),
      way('Replace or delete it', 'Load a whole new opening, or delete it. Only while nothing was built on it.', () => manage.requestSubmit(), piece('manage'), piece('register')));
    piece('register').hidden = true;
  }
  window.showOpeningForm = () => { piece('register').hidden = false; };
  el('opening-edit-cancel').addEventListener('click', () => { if (chosen && chosen !== '+') { piece('register').hidden = !!row()?.pool; preset(row()); } });
  let set = '';
  function newOne() { piece('register').hidden = false; put(piece('register')); if (!el('opening-edit-mode').hidden) el('opening-edit-cancel').click(); set = ''; form.reset(); form.querySelector('.status').textContent = ''; form.dispatchEvent(new Event('input')); form.elements.sub.focus({ preventScroll: true }); }
  /* The forms know which subnominal it is about. */
  function preset(x) {
    if (set === x.sub) return; set = x.sub;
    if (!el('opening-edit-mode').hidden) el('opening-edit-cancel').click(); piece('register').hidden = false;
    form.elements.sub.value = x.sub; form.dispatchEvent(new Event('input')); manage.elements.sub.value = x.sub; manage.elements.sub.dispatchEvent(new Event('input')); manage.querySelector('.status').textContent = '';
    el('oc-sub').value = x.sub; el('oc-status').textContent = ''; el('oc-apply').disabled = true;
    const state = el('sub-state'); state.elements.sub.value = x.sub; state.elements.active.value = x.active ? '1' : '0'; el('sub-state-msg').textContent = '';
    to.value = x.side; other.value = x.side === 'credit' ? x.other[0] || '' : ''; other.disabled = x.side === 'debit'; why.value = ''; sideSaid.textContent = ''; gone.value = x.sub; found.replaceChildren(); told.textContent = '';
  }

  /* ---- 4. its settings ---- */
  const other = input('debit', { list: 'debit-subs', placeholder: 'Link later' }), to = options(node('select', { name: 'to' }), [['debit', 'Debit'], ['credit', 'Credit']]), why = input('reason', { required: true, maxlength: '500' }), sideSaid = line(), saveSide = node('button', { class: 'primary', text: 'Save' }), known = node('datalist', { id: 'debit-subs' });
  to.onchange = () => { other.disabled = to.value === 'debit'; if (other.disabled) other.value = ''; };
  const sideForm = node('form', { 'data-write': '', onsubmit: e => { e.preventDefault(); if (sideForm.reportValidity()) work(saveSide, sideSaid, 'side-save', { sub: chosen, to: to.value, debit: other.value, reason: why.value }, async text => { why.value = ''; await load('list'); sideSaid.textContent = text; void loadSubCodes(); }); } },
    node('div', { class: 'forms' }, field('It is a', to), field('Goes with debit subnominal', other), field('Reason', why), saveSide), sideSaid, known);
  const block = (title, note, ...kids) => node('section', { class: 'sub-block' }, node('h3', { text: title }), node('p', { class: 'sub', text: note }), ...kids);
  function settings(x) {
    known.replaceChildren(...data.rows.filter(y => y.side === 'debit' && y.sub !== x.sub).map(y => new Option(y.sub)));
    put(block('Debit or credit', 'Every subnominal of nominal 17029 is a debit one until it is declared as credit here, with or without the debit one it goes with.', viewer() ? node('p', { text: `${NAME[x.side]}${x.other.length ? ', goes with ' + x.other.join(', ') : ''}.` }) : sideForm),
      block('Where it takes part', 'Take a tick away to leave the subnominal out there. Nothing is deleted.' + (admin() ? '' : ' Only an administrator can change it.'), switchBox), admin() ? block('Active or inactive', 'An inactive subnominal can only be looked at.', piece('state')) : null);
    void switches();
  }
  const switchBox = el('switch-box'), switchSaid = line(); let asked = 0;
  function takePart() { put(node('p', { class: 'sub', text: 'Take a tick away to leave a subnominal out there. Nothing is deleted: its files, lines and months go on as before, and it is back as soon as the tick is.' + (admin() ? '' : ' Only an administrator can change it.') }), switchBox); void switches(); }
  async function switches() {
    const mine = ++asked; let r; try { r = await route('sub-parts', {}); } catch (e) { switchBox.replaceChildren(node('p', { text: e.message })); return; } if (mine !== asked) return;
    const can = admin() && !closed(), set_ = (subs, part, on, box_) => work(null, switchSaid, 'sub-parts-save', { subs: subs.join(','), part, on: on ? '1' : '0' }, async text => { switchSaid.textContent = text; await switches(); }).then(() => { if (box_ && box_.checked !== on) void switches(); });
    const tick = (label, on, act, half) => { const x = node('input', { type: 'checkbox', autocomplete: 'off', 'aria-label': label, disabled: !can, onchange: () => { const now = x.checked; x.disabled = true; void act(now, x); } }); x.checked = on; x.indeterminate = !!half; return x; };
    const one = r.rows.find(x => x.sub === chosen); switchBox.hidden = false;
    if (chosen) { switchBox.replaceChildren(one ? node('div', { class: 'one-switches' }, ...r.parts.map(([k, name]) => node('label', { class: 'inline-switch', title: one.off[k] ? `Switched off by ${one.off[k]}` : null }, tick(`${name} for ${chosen}`, !one.off[k], (now, box_) => set_([chosen], k, now, box_)), node('span', { text: name })))) : node('p', { text: 'After its opening is registered.' }), switchSaid); return; }
    switchBox.replaceChildren(node('div', { class: 'table-wrap lookup-wrap form-wrap', tabindex: '0', role: 'region', 'aria-label': 'Where each subnominal takes part' }, node('table', { class: 'keep part-ticks' },
      node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'Subnominal' }), ...r.parts.map(([k, name]) => { const out = r.rows.filter(x => x.off[k]).length; return node('th', { scope: 'col', class: 'tick' }, node('span', { text: name + ' ' }), r.rows.length > 1 ? tick(`${name} for every subnominal`, !out, now => set_(r.rows.map(x => x.sub), k, now), out && out < r.rows.length) : null); }))),
      node('tbody', {}, ...r.rows.map(x => node('tr', {}, node('th', { scope: 'row' }, x.sub, x.side === 'credit' ? node('small', { text: ' credit' }) : null), ...r.parts.map(([k, name]) => node('td', { class: 'tick', title: x.off[k] ? `Switched off by ${x.off[k]}` : null }, tick(`${name} for ${x.sub}`, !x.off[k], (now, box_) => set_([x.sub], k, now, box_))))))))), switchSaid);
  }

  /* ---- 5. deleting ---- */
  const eraseBox = el('erase-box');
  const WAYS = [['restart', 'Start it again', 'Its opening, both pools, months, entries and drafts go. Its uploaded files and OF balances stay, so the months can be generated again after a new opening.', 'pools'],
    ['all', 'Delete it completely', 'All that goes with Start it again, and its OF balances, saved reports, name and link, and the uploaded files that are for it alone.', 'pools,balances,files,reports,self'],
    ['offsets', 'Only the Offset Pool', 'Completed reconciliations with their lines. The open lines and the months stay.', 'offsets'],
    ['files', 'Only its uploaded files', 'Files with lines of this subnominal only, with the copies kept for downloading.', 'files'],
    ['some', 'Choose the parts', 'Tick one by one what goes.', '']];
  const PARTS = [['pools', 'Exception Pool, Offset Pool, opening and months'], ['offsets', 'Only the Offset Pool'], ['drafts', 'Drafts of Generate Exceptions'], ['values', 'Computed values'], ['balances', 'OF balances'], ['files', 'Uploaded files for it alone'], ['reports', 'Saved reports for it alone'], ['self', 'Its name, link and switches']];
  const gone = input('sub', { required: true, list: 'sub-codes', placeholder: 'e.g. M164', autocomplete: 'off' }), told = line(), found = node('div'), old = node('div');
  const ways = node('div', { class: 'erase-ways', role: 'radiogroup', 'aria-label': 'What is deleted' }, ...WAYS.map(([k, name, text], i) => { const x = node('input', { type: 'radio', name: 'way', value: k, onchange: () => { ticks.hidden = k !== 'some'; found.replaceChildren(); } }); x.checked = !i; return node('label', {}, x, node('span', {}, node('strong', { text: name }), node('small', { text }))); }));
  const ticks = node('div', { class: 'card-ticks', hidden: true }, node('div', {}, ...PARTS.map(([k, name]) => node('label', { class: 'inline-switch' }, node('input', { type: 'checkbox', name: 'part', value: k, autocomplete: 'off', onchange: () => found.replaceChildren() }), node('span', { text: name })))));
  const look = button('Check what would be deleted', () => check());
  const eraseForm = node('form', { onsubmit: ev => { ev.preventDefault(); void check(); } }, node('div', { class: 'forms' }, field('Subnominal', gone)), ways, ticks, node('div', { class: 'pager' }, look));
  gone.oninput = () => found.replaceChildren();
  const what = () => { const k = eraseForm.querySelector('[name=way]:checked').value; return k === 'some' ? [...ticks.querySelectorAll(':checked')].map(x => x.value).join(',') : WAYS.find(w => w[0] === k)[3]; };
  async function check() {
    if (!eraseForm.reportValidity()) return; found.replaceChildren();
    await work(look, told, 'erase-look', { sub: gone.value, what: what() }, r => {
      const why = input('reason', { required: true, maxlength: '500' }), typed = input('confirm', { required: true, autocomplete: 'off', placeholder: r.sub }), said = line(), go = node('button', { class: 'danger', text: `Delete for ${r.sub}` });
      const backup = button('Save a backup first', () => work(backup, said, 'workspace-backup', {}, x => { said.textContent = typeof x === 'string' ? `Saved ${x}.` : 'The backup is saved.'; }), { 'data-part': 'files.save' });
      const sure = node('form', { onsubmit: ev => { ev.preventDefault(); void work([go, look, backup], said, 'erase-apply', { sub: r.sub, what: r.what.join(','), proof: r.proof, reason: why.value, confirm: typed.value }, x => { found.replaceChildren(node('p', { class: 'result-line', text: x.text + (x.freed ? ` ${size(x.freed)} of space given back.` : '') })); gone.value = ''; void past(); chosen = ''; void load(); }); } },
        node('div', { class: 'forms' }, field('Reason', why), field(`Type ${r.sub} to confirm`, typed)), node('div', { class: 'pager' }, go, backup), said);
      found.replaceChildren(node('h3', { text: `What goes for ${r.sub}` }), r.rows.length ? table(r.rows.some(x => x[2]) ? r.headers : r.headers.slice(0, 2), r.rows.map(x => [x[0], count(x[1]), ...(r.rows.some(y => y[2]) ? [size(x[2])] : [])])) : node('p', { class: 'sub', text: r.known ? 'Nothing of this is there.' : `${r.sub} is not registered, and nothing of this is there.` }),
        r.stay.length ? node('div', {}, node('h3', { text: 'What stays' }), node('ul', { class: 'sub' }, ...r.stay.map(text => node('li', { text })))) : '', r.rows.length || r.what.includes('self') ? node('div', {}, node('p', {}, node('strong', { text: 'This cannot be undone. Only a backup brings it back.' })), sure) : '');
    });
  }
  async function past() {
    try { const r = await route('erase-history', {}); old.replaceChildren(...(r.rows.length ? [node('details', { class: 'run-part' }, node('summary', { text: `Deleted before (${count(r.rows.length)})` }), table(r.headers, r.rows))] : [])); } catch (e) { old.replaceChildren(); }
  }
  eraseBox.append(node('p', { class: 'sub', text: 'What goes is shown first. Only what belongs to this subnominal alone is deleted, also on the shared folder, so that it takes no space there any more.' }), eraseForm, told, found, old);
  function erase() { eraseBox.hidden = false; put(eraseBox); void past(); }

  /* ---- opening the screen ---- */
  let wanted = null; try { const go = JSON.parse(root.dataset.go || 'null'); if (go?.page === 'admin') wanted = go.sub; } catch (e) { /* the start of the tab */ }
  const shell = window.shellOpen; window.shellOpen = id => { shell(id); if (id === 'admin') { if (wanted) { chosen = wanted; tab = 'opening'; wanted = null; } fresh.hidden = viewer(); void load(); } };
  document.addEventListener('rights', () => { fresh.hidden = viewer(); if (!el('page-admin').hidden) void load(); });
  /* After something was done here, the list says it; what is open stays as it is. */
  const ended = window.jobEnded; window.jobEnded = id => { ended?.(id); if (!el('page-admin').hidden && data) setTimeout(() => {
    const had = row()?.pool, before = new Set(data.rows.filter(x => x.pool).map(x => x.sub));
    void load('list').then(() => { const made = chosen === '+' && data.rows.find(x => x.pool && !before.has(x.sub)); if (made) { tab = 'moved'; show(made.sub); window.toast?.(`${made.sub} is registered.`); } else if (chosen && chosen !== '+' && row()?.pool !== had) draw(); });
  }, 300); };
  window.subOpen = (sub, tab_ = 'moved') => { chosen = sub; tab = tab_; navigate('admin'); };
})();
