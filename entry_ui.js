/* Screens for accounts and entries: the accounts and final remarks an administrator keeps, accounts on open lines,
   entries with their OF reference (alloc_ui.js adds what follows one, Allocation and the options), the difference with OF, and reports saved
   as on a date. appearance.py adds this file after cases_ui.js, whose helpers it uses (window.kit). */
(function () {
  'use strict';
  const { node, count, some, month } = window.ui;
  const { button, line, field, input, options, work, saved, cents, plain, doc360 } = window.kit;
  const CLEAR = '[CLEAR]';

  /* ---- what the drop-downs offer, and who is asking ---- */
  let lists = { accounts: [], remarks: [], reviews: {}, kinds: [], switches: {}, subs: [], variables: [], ready: '', waiting: '' }, me = { level: '' };
  const admin = () => me.level === 'admin', writes = () => me.level !== 'viewer';
  const may = sub => writes() && (me.subs === '*' || String(me.subs || '').split(',').includes(sub));  // an operator changes the subnominals assigned to them
  const reads = sub => node('p', { class: 'sub', text: writes() ? `${sub} is not assigned to you: you can read this, not change it.` : 'Viewer access is read-only.' });
  async function load() {
    [lists, me] = await Promise.all([route('accounts-lists', {}), route('settings-status', {})]);
    el('all-subs').replaceChildren(...lists.subs.map(([code, name]) => new Option(name || code, code)));
  }
  /* A drop-down of the final remarks. A text a line carries that is no longer listed stays selectable. "Reviewed and cleared in" and a month is
     never in the list: the last choice asks for the month (typed). first: further choices, for a filter, where nothing is typed. */
  const TYPE = '\u0001', startOf = text => lists.starts.find(([s]) => text.toLowerCase().startsWith(s.toLowerCase() + ' ')), reviewOf = text => lists.reviews[text] || startOf(text)?.[1] || 'Under review';
  function remarkPick(select, value = '', blank = 'No final remark', first = []) {
    const all = [...lists.remarks, ...lists.used], own = [...first.map(x => x[0]), ...all];
    options(select, [['', blank], ...first, ...all.map(t => [t, t]), ...(value && !own.includes(value) ? [[value, startOf(value) ? value : `${value} (not in the list)`]] : []), ...(first.length ? [] : lists.starts.map(([t]) => [TYPE + t, `${t} … (enter the month)`]))], value);
    select.was = select.value; if (!first.length && !select.typed) { select.typed = true; select.addEventListener('change', monthText, true); }
    return select;
  }
  function monthText(e) {
    const select = e.currentTarget; if (!select.value.startsWith(TYPE)) { select.was = select.value; return; }
    e.stopImmediatePropagation(); const start = select.value.slice(1); select.value = select.was;
    const MONTHS = Array.from({ length: 12 }, (_, i) => new Date(2026, i, 15).toLocaleDateString('en-GB', { month: 'short' })), at = input('at', { required: true, maxlength: '60', list: 'month-names', value: MONTHS[new Date().getMonth()], spellcheck: 'false' });
    ask(start, 'The final remark is this text and what you enter, for example a month.', [node('datalist', { id: 'month-names' }, ...MONTHS.map(m => new Option(m))), field(start, at)], 'Use it', null, null, x => {
      const text = `${start} ${x.at.trim().replace(/\s+/g, ' ')}`; if (![...select.options].some(o => o.value === text)) select.add(new Option(text, text), select.options[1]);
      select.value = select.was = text; select.dispatchEvent(new Event('input', { bubbles: true })); select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    at.select();
  }
  /* The five review comments, as a filter of the pool: every line whose final remark belongs to one. */
  const reviewPairs = () => lists.kinds.map(([k, text]) => ['REVIEW:' + k, 'Review comment: ' + text]);
  const accountPairs = () => lists.accounts.map(a => [a.key, a.name]);
  const kindOf = key => lists.accounts.find(a => a.key === key)?.kind || '';

  /* Buttons that show one part of a screen at a time. */
  function tabs(names, show) {
    const buttons = {};
    const open = key => { for (const [k, b] of Object.entries(buttons)) b.setAttribute('aria-pressed', String(k === key)); return show(key); };
    for (const [key, text] of names) buttons[key] = button(text, () => open(key), { 'aria-pressed': 'false' });
    return { bar: node('div', { class: 'chip-row tabs' }, ...Object.values(buttons)), open, buttons };
  }
  /* Previous and next for rows that come one page at a time. */
  function pager(turn) {
    let at = 0;
    const prev = button('Previous', () => turn(at - 1)), next = button('Next', () => turn(at + 1)), info = node('span', { 'aria-live': 'polite' }), box = node('div', { class: 'pager', hidden: true }, prev, info, next);
    return { box, show(r) {
      at = r.page; box.hidden = r.total <= r.rows.length;
      info.textContent = `${count(at * pageSize + 1)} to ${count(at * pageSize + r.rows.length)} of ${count(r.total)}`;
      prev.disabled = !at; next.disabled = (at + 1) * pageSize >= r.total;
    } };
  }
  /* A window with a form. send(values) gives [operation, parameters, what to do with the result]; here: a function that takes the values itself. */
  function ask(title, note, parts, label, send, danger, here) {
    const said = line(), go = node('button', { class: danger ? 'danger' : 'primary', text: label }), shut = button('Cancel', () => box.close());
    const form = node('form', { onsubmit: e => {
      e.preventDefault(); if (here) { const x = formValues(form); box.close(); return here(x); } const [op, q, done] = send(formValues(form));
      work([go, shut], said, op, q, async r => { box.close(); await done(r); });
    } }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: title }), note ? node('p', { text: note }) : null)), node('div', { class: 'dialog-body' }, ...parts), node('div', { class: 'dialog-foot' }, said, shut, go));
    const box = node('dialog', { class: 'form-dialog', 'aria-label': title, onclose: () => box.remove() }, form);
    document.body.append(box); box.showModal(); box.querySelector('.dialog-body :is(input,select,textarea)')?.focus();
    return form;
  }
  const reason = (hint = '') => field('Reason', input('reason', { required: true, maxlength: '500', placeholder: hint || null }));
  const check = (name, label, on, hint) => { const x = node('input', { type: 'checkbox', name, value: '1' }); x.checked = !!on; return node('label', { class: 'inline-switch' }, x, node('span', {}, label, hint ? node('small', { text: hint }) : null)); };
  /* The rows of a table with only some of its columns. */
  const cut = (r, names) => { const at = names.map(n => r.headers.indexOf(n)); return [names, r.rows.map(row => at.map(i => row[i]))]; };
  /* Buttons that write a variable such as <MONTH> into the text field used last. */
  function variables(pairs, fields) {
    let last = null;
    const put = name => { const x = last?.isConnected ? last : fields()[0]; if (!x) return; const a = x.selectionStart ?? x.value.length, b = x.selectionEnd ?? a; x.setRangeText(`<${name}>`, a, b, 'end'); x.focus(); };
    const box = node('div', { class: 'chip-row variables' }, node('span', { text: 'Insert' }), ...pairs.map(([k, words]) => button(`<${k}>`, () => put(k), { title: words })));
    return { box, watch(x) { x.addEventListener('focus', () => { last = x; }); return x; } };
  }

  /* ---- the Exception Pool: remarks and accounts in the list, lines ticked for an account ---- */
  const poolForm = el('pool-filter').elements, tickBar = el('pool-ticks');
  const ticks = new Map();  // Line ID -> [subnominal, document, AED], over all pages; null when the ID was typed
  let every = null;         // in place of ticks: every line of a pool filter, as {filter, lines, aed, sub}
  const ID = poolHeaders.indexOf('Line ID'), COMMON = 'Common Line ID', LINKED = 'Next month linked ticket', REVIEW = 'Review comment', MORE = ['Additional comments', 'Additional notes'], SHARED = 'Tag of other subnominals', ISSUES = 'Issue group', CLIPS = 'Files';
  function poolPicks() {
    remarkPick(poolForm.remark, poolForm.remark.value, 'All final remarks', [['(Blank)', 'Without a final remark'], ...reviewPairs()]);
    const value = poolForm.account.value, pairs = [['', 'All lines'], ['NONE', 'Without an account'], ['ANY', 'With an account'], ['ENTRY', 'In an entry'], ...accountPairs()];
    options(poolForm.account, pairs.some(p => p[0] === value) ? pairs : [...pairs, [value, /^E\d+$/.test(value) ? 'Entry ' + value : value]], value);
  }
  /* Opens the pool with these filters. */
  function openLines(q) {
    for (const k of ['sub', 'period', 'doc']) poolForm[k].value = q[k] || '';
    for (const k of ['remark', 'account']) { const v = q[k] || ''; if (![...poolForm[k].options].some(o => o.value === v)) poolForm[k].append(new Option(v.startsWith('REVIEW:') ? 'Review comment' : v, v)); poolForm[k].value = v; }
    window.poolAsked?.(); localPages.pool = leftAt = 0; navigate('pool'); window.scrollTo(0, 0);
  }
  const total = () => { let n = 0n; for (const x of ticks.values()) { if (!x) return null; n += cents(x[2]); } return plain(n); };
  const ticked = () => { const n = total(); return `${some(ticks.size, 'line')} ticked${n === null ? '' : `, AED ${amount(n)}`}`; };
  function drawTicks() {
    const boxes = [...document.querySelectorAll('#pool-grid .pick')], page = node('input', { type: 'checkbox', onchange: () => { for (const b of boxes) if (b.checked !== page.checked) { b.checked = page.checked; b.dispatchEvent(new Event('change')); } } });
    page.checked = boxes.length > 0 && boxes.every(b => b.checked);
    tickBar.replaceChildren(...(boxes.length ? [node('label', { class: 'inline-switch' }, page, 'Tick this page')] : []),
      ...(ticks.size ? [node('strong', { text: ticked() }), button('Give them an account', () => { every = null; navigate('pool-tags'); }, { class: 'primary' }), lists.switches['shared-tags'] ? button('Share a tag', () => window.shareLines([...ticks.keys()]), { 'data-part': 'pool.share' }) : null, button('Add to an issue group', () => window.issueLines([...ticks.keys()], ticked() + '.', () => { ticks.clear(); drawTicks(); }), { 'data-part': 'issues.edit' }), ticks.size === 1 ? button('Files', () => { const [uid, x] = [...ticks][0]; window.lineFiles(uid, x?.[3] || ''); }, { 'data-part': 'attach.view' }) : null, button('Untick all', () => { ticks.clear(); for (const b of boxes) b.checked = false; drawTicks(); })].filter(Boolean) : []));
  }
  window.poolTable = (r, original) => {
    const shown = i => r.tags.some(t => t[i]), entry = shown(1), come = shown(2), end = poolHeaders.length;
    const headers = [...poolHeaders, 'Account', ...(entry ? ['Entry'] : []), ...(come || r.taken ? ['From other subnominals'] : []), ...(r.orders ? ['Order code'] : []), ...(original ? ['Original ticket'] : []), 'Next month', 'Next month coverage', 'Next month source', ...(r.linked ? [LINKED] : [])];
    const rows = r.rows.map((x, i) => [...x.slice(0, end), r.tags[i][0], ...(entry ? [r.tags[i][1]] : []), ...(come || r.taken ? [r.tags[i][2]] : []), ...(r.orders ? [r.orders[i]] : []), ...x.slice(end), ...(r.linked ? [r.linked[i]] : [])]);
    const inEntry = new Set(r.rows.filter((x, i) => r.tags[i][1]).map(x => x[ID]));
    headers.splice(ID + 1, 0, COMMON); rows.forEach((x, i) => x.splice(ID + 1, 0, r.common[i]));  // after the Line ID, so that what comes before keeps its place
    const put = (after, name, cells) => { const at = headers.indexOf(after) + 1; headers.splice(at, 0, name); rows.forEach((x, i) => x.splice(at, 0, cells[i])); };
    put('Final remarks', REVIEW, r.reviews); if (r.extra) { put('Notes', MORE[1], r.extra.map(x => x[1])); put('Notes', MORE[0], r.extra.map(x => x[0])); } if (r.shared) put('OF GL Date', SHARED, r.shared);
    if (r.files && window.may('attach.view')) put(COMMON, CLIPS, r.files); if (r.issues && window.may('issues.view')) put(COMMON, ISSUES, r.issues.map(x => x.map(g => g[0]).join(', ')));
    const issues = new Map(r.rows.map((x, i) => [x[ID], r.issues?.[i] || []])), next = headers.indexOf('Next month'), taken = new Map(r.rows.map((x, i) => [x[ID], r.taken?.[i]]).filter(x => x[1]));
    const mark = (x, row) => { const t = taken.get(row[ID]); if (!t) return node('span', { text: x || '–' }); const [state, id, from, aed, doc] = t, kept = state === 'kept';
      return button(kept ? `Kept for ${id}` : `${id} takes ${amount(aed)}`, () => window.openAllocation({ entry: id, sub: row[1], doc }, () => { counts(); return loadLocal('pool', localPages.pool); }), { class: 'taken-mark', 'data-kept': kept ? '1' : null, title: kept ? `This line waits for the posting of entry ${id} of ${from}` : `${from} has taken an entry of AED ${amount(aed)} for this document. Choose the lines it is for` }); };
    const pick = row => {
      const uid = row[ID]; if (!writes() || inEntry.has(uid)) return '';
      const box = node('input', { type: 'checkbox', class: 'pick', 'aria-label': 'Tick line ' + uid, onchange: () => { box.checked ? ticks.set(uid, [row[1], row[4] || row[5] || row[6], row[9], row[4]]) : ticks.delete(uid); drawTicks(); } });
      box.checked = ticks.has(uid); return box;
    };
    queueMicrotask(drawTicks);  // once the table is on the page
    const more = r.groups && window.registersBeside(r, { sub: 1, doc: 4, ccy: 7, fc: 8 });  // what the registers held, to the right of these columns
    const host = (window.poolShown || table)([...headers, ...(more ? more.headers : [])], more ? rows.map(x => [...x, ...more.start(x)]) : rows, {
      onID: uid => { navigate('pool-notes'); loadAnnotation(uid); }, ...doc360, pick, pickOn: 'Subnominal', links: { Entry: showEntry, [COMMON]: showCommon }, rowData: row => { const t = taken.get(row[ID]); return t ? { taken: t[0] } : null; }, ...(more ? { beside: more.beside } : {}), cells: { ...(more ? more.cells : {}), Branch: (v, row) => v === 'Exchange Impact' && window.may('doc360.search') ? button(v, () => window.open360(row[ID]), { class: 'line-link', title: 'Where this line comes from' }) : document.createTextNode(v || ''), 'From other subnominals': mark, [ISSUES]: (x, row) => node('span', { class: 'issue-chips' }, ...issues.get(row[ID]).slice(0, 2).map(g => window.kit.chipOf(g[0], '', g[2], g[1])), issues.get(row[ID]).length > 2 ? node('small', { text: `+${issues.get(row[ID]).length - 2}`, title: issues.get(row[ID]).slice(2).map(g => g.slice(0, 2).join(' ')).join(', ') }) : '', x ? '' : '–'), [CLIPS]: (x, row) => x ? button(`📎 ${x}`, () => window.lineFiles(row[ID], row[4]), { class: 'clip-mark', title: some(x, 'file'), 'data-part': 'attach.view' }) : node('span', { text: '–' }) },
      give: ['Branch', 'Order code', 'Original ticket', 'Period', COMMON, REVIEW, 'From other subnominals', LINKED, 'Next month', 'Entry', CLIPS, 'Final remarks'],
      primary: ['Subnominal', 'Period', ...(entry || come || r.taken || r.issues ? [] : ['Branch']), 'Document number', 'Accounted AED', 'Line ID', COMMON, ISSUES, CLIPS, 'Original ticket', 'Final remarks', REVIEW, 'Account', 'Entry', 'From other subnominals', SHARED, ...(r.orders ? ['Order code'] : []), ...(rows.some(x => x[next]) ? ['Next month'] : []), ...(r.linked ? [LINKED] : [])] });
    more ? more.follow(host) : el('pool-values').replaceChildren();
    return host;
  };
  /* ---- one text for all lines of a Common Line ID: S, R or O and the document ---- */
  const commonSaid = line(), commonPlan = node('div'), commonId = input('common', { required: true, maxlength: '60', placeholder: 'e.g. S2858212345', spellcheck: 'false' }), commonSub = input('sub', { placeholder: 'All subnominals', list: 'sub-codes' });
  const commonRemark = node('select', { name: 'remarks' }), commonComment = node('textarea', { name: 'comment', maxlength: '2000', rows: '2' }), commonNotes = node('textarea', { name: 'notes', maxlength: '2000', rows: '2' }), commonMore = MORE.map((_, i) => node('textarea', { name: i ? 'notes2' : 'comment2', maxlength: '2000', rows: '2' })), commonGo = node('button', { class: 'primary', text: 'Check the lines' });
  const commonForm = node('form', { 'data-write': '', onsubmit: e => {
    e.preventDefault(); commonPlan.replaceChildren(); const id = commonId.value.trim().toUpperCase(), texts = [['Comment', commonComment.value.trim()], ['Final remarks', commonRemark.value], ['Notes', commonNotes.value.trim()], ...MORE.map((n, i) => [n, commonMore[i].value.trim()])].filter(t => t[1]);
    if (!texts.length) { commonSaid.textContent = 'Enter a comment, a final remark or notes. What stays empty is not changed.'; return commonComment.focus(); }
    work(commonGo, commonSaid, 'notes-paste', { name: `Lines of ${id}`, cells: JSON.stringify([[COMMON, 'Subnominal', ...texts.map(t => t[0])], [id, commonSub.value.trim(), ...texts.map(t => t[1])]]) }, r => window.notePlan(r, commonPlan, commonSaid));
  } }, node('p', { class: 'sub', text: 'S and the document are all its Sale lines, R its Refund lines, O all others, in every month. The text goes to each open line; empty fields change nothing.' }),
    node('div', { class: 'forms' }, field(COMMON, commonId), field('Subnominal', commonSub), field('Final remarks', commonRemark)), node('div', { class: 'forms' }, field('Comment', commonComment), field('Notes', commonNotes)), node('div', { class: 'forms' }, ...MORE.map((n, i) => field(n, commonMore[i]))), node('div', { class: 'pager' }, commonGo));
  el('common-box').append(commonForm, commonSaid, commonPlan);
  for (const x of [commonId, commonSub, commonComment, commonNotes, commonRemark, ...commonMore]) x.addEventListener('input', () => commonPlan.replaceChildren());
  async function showCommon(id) { navigate('pool-notes'); await load(); remarkPick(commonRemark, '', 'Leave as it is'); commonId.value = id; commonPlan.replaceChildren(); commonSaid.textContent = ''; el('common-panel').scrollIntoView({ block: 'start' }); commonComment.focus({ preventScroll: true }); }
  /* The line form of Comments and notes: its final remarks, and what the line is taken to. */
  window.lineShown = async d => {
    await load(); const pick = annEdit.elements.remarks, told = el('annotation-review'); remarkPick(pick, d.remarks);
    pick.onchange = () => { told.textContent = `Review comment: ${pick.value === d.remarks ? d.review : reviewOf(pick.value)}`; }; pick.onchange();
    const r = await route('tag-read', { uid: d.line_uid }).catch(() => null), g = r?.given;
    el('annotation-account').textContent = g ? `Account: ${g.name}${g.entry ? `, in entry ${g.entry}` : ''}. Given by ${window.person(g.actor)}.` : 'No account is given yet.';
    el('line-account-open').disabled = !r || !!g?.entry;
    document.querySelector('#annotation-account+.line-values')?.remove(); el('annotation-account').after(window.valuesOf(d)); document.querySelector('.line-about')?.remove(); el('annotation-edit').after(window.aboutLine(d.line_uid));
  };
  el('line-account-open').onclick = () => { if (!lineEdit) return; const { line_uid: uid, sub, doc, aed } = lineEdit; ticks.clear(); ticks.set(uid, aed === undefined ? null : [sub, doc, aed]); every = null; navigate('pool-tags'); };

  /* ---- accounts on open lines ---- */
  const tagSaid = line(), chosen = node('div'), whole = node('select', { name: 'account', onchange: () => shape() }), to = input('to', { list: 'all-subs', placeholder: 'e.g. M164' }), toField = field('Subnominal that takes it', to);
  const tagRemark = node('select', { name: 'remarks' }), tagComment = input('comment', { maxlength: '2000', placeholder: 'Blank leaves it as it is', title: 'The entry of the line fills in variables such as <MONTH>' }), typed = input('uids', { placeholder: 'e.g. L000000012, L000000013', spellcheck: 'false', 'aria-label': 'Line IDs' });
  const wholeName = node('span', { text: 'Account' }), tagSave = node('button', { class: 'primary', text: 'Save' }), sharing = node('div'), summaryBox = node('div');
  let shares = null;  // the amounts of the one line that is chosen, when it can be shared
  function shape() { toField.hidden = kindOf(whole.value) !== 'transfer'; }
  /* One line over several accounts: a row for each, and what they leave over. */
  function sharesOf(r) {
    const all = cents(r.aed), rows = node('tbody'), left = node('strong', { role: 'status', 'aria-live': 'polite' });
    const read = () => [...rows.rows].map(tr => tr.read()).filter(x => x.aed);
    function rest() {
      let sum = 0n, bad = false; for (const x of read()) { const n = cents(x.aed); if (n === null) bad = true; else sum += n; }
      if (all < 0n && sum > 0n) sum = -sum;  // typed without the minus of the line
      return bad ? null : all - sum;
    }
    function tally() {
      const n = rest(), any = read().length;
      wholeName.textContent = any ? 'Account for what is left over' : 'Account';
      left.dataset.tone = n === 0n ? 'good' : 'wait';
      left.textContent = n === null ? 'An amount cannot be read.' : !any ? '' : n === 0n ? 'The amounts agree with the line.' : whole.value && whole.value !== CLEAR ? `AED ${amount(plain(n))} is left over for ${whole.selectedOptions[0].text}.` : `AED ${amount(plain(n))} is left over and becomes a new open line.`;
    }
    function add() {
      const account = options(node('select', { 'aria-label': 'Account', onchange: () => { other.hidden = kindOf(account.value) !== 'transfer'; tally(); } }), [['', 'Choose'], ...accountPairs()]);
      const other = input('to', { list: 'all-subs', placeholder: 'e.g. M164', hidden: true, 'aria-label': 'Subnominal that takes the amount' }), aed = input('aed', { inputmode: 'decimal', 'aria-label': 'AED', oninput: tally }), comment = input('comment', { maxlength: '2000', 'aria-label': 'Comment' });
      const tr = node('tr', {}, node('td', {}, account), node('td', {}, other), node('td', { class: 'amount' }, aed), node('td', {}, comment), node('td', {}, button('×', () => { tr.remove(); tally(); }, { class: 'close-x', 'aria-label': 'Remove this amount' })));
      tr.read = () => ({ account: account.value, to: other.hidden ? '' : other.value, aed: aed.value.trim(), comment: comment.value }); tr.aed = aed;
      rows.append(tr); return account;
    }
    const last = button('Put the rest here', () => { if (!rows.rows.length) add(); const x = rows.lastElementChild.aed; x.value = ''; const n = rest(); if (n !== null) x.value = plain(n); tally(); });
    add(); add(); whole.addEventListener('change', tally); tally();
    sharing.replaceChildren(node('details', { open: false }, node('summary', { text: `Share AED ${amount(r.aed)} over several accounts` }), node('p', { class: 'sub', text: 'Enter the amount of each account. The line is split into one line for each of them; what the amounts leave over becomes a new open line, or goes to the account chosen above.' }),
      node('div', { class: 'table-wrap' }, node('table', { class: 'keep split-table' }, node('thead', {}, node('tr', {}, ...['Account', 'Subnominal that takes it', 'AED', 'Comment', ''].map((h, i) => node('th', { scope: 'col', class: i === 2 ? 'amount' : null, text: h })))), rows)),
      node('div', { class: 'pager' }, button('Add an account', () => { add().focus(); tally(); }), last, left)));
    return { read, stop() { whole.removeEventListener('change', tally); wholeName.textContent = 'Account'; } };
  }
  /* Says which lines are chosen, and offers what can be done with them. */
  async function drawChosen() {
    shares?.stop(); shares = null; sharing.replaceChildren(); tagSave.disabled = !(every || ticks.size);
    const f = { sub: poolForm.sub.value.trim(), period: poolForm.period.value.trim(), doc: poolForm.doc.value.trim(), remark: poolForm.remark.value, account: poolForm.account.value };
    const words = [f.sub.toUpperCase(), f.period, f.doc && 'document ' + f.doc, f.remark === '(Blank)' ? 'without a final remark' : f.remark && `"${f.remark}"`, f.account && poolForm.account.selectedOptions[0]?.text.toLowerCase()].filter(Boolean).join(', ');
    const take = f.sub ? button(`Take every line of the filter (${words})`, () => work(take, tagSaid, 'tag-count', f, r => { if (!r.lines) { tagSaid.textContent = 'No line of this filter can be given an account.'; return; } every = { ...r, filter: f, words }; ticks.clear(); drawChosen(); })) : null;
    const clear = button('Choose none', () => { every = null; ticks.clear(); drawChosen(); });
    const uids = [...ticks.keys()], known = uids.filter(u => ticks.get(u));
    chosen.replaceChildren(node('p', {}, node('strong', { text: every ? `${some(every.lines, 'line')} of ${every.words}: AED ${amount(every.aed)}` : ticks.size ? ticked() : 'No line is chosen yet.' }),
      every ? ' Lines in an entry are left out.' : ticks.size ? '' : ' Tick lines in the Exception Pool' + (f.sub ? ', take every line its filter shows,' : '') + ' or enter their Line IDs.'),
      node('div', { class: 'pager' }, take, every || ticks.size ? clear : null, typed, button('Add these lines', () => { for (const x of typed.value.toUpperCase().split(/[\s,;]+/).filter(Boolean)) if (!ticks.has(x)) ticks.set(x, null); typed.value = ''; every = null; drawChosen(); })),
      ...(!every && known.length > 1 ? [table(['Line ID', 'Subnominal', 'Document', 'AED'], known.map(u => [u, ...ticks.get(u)]), { ...doc360, actions: row => [button('Leave out', () => { ticks.delete(row[0]); drawChosen(); })], actionsWidth: 120 })] : []));
    if (every && every.lines > every.most) { tagSaid.textContent = `At most ${count(every.most)} lines are changed in one go. Narrow the filter, or use the Excel list.`; tagSave.disabled = true; }
    if (every || uids.length !== 1) return;
    try {
      const r = await route('tag-read', { uid: uids[0] }); if (every || ticks.size !== 1 || !ticks.has(uids[0])) return;
      if (!ticks.get(uids[0])) ticks.set(uids[0], [r.sub, r.doc || r.inv || r.ofdoc, r.aed]);
      chosen.querySelector('p').replaceChildren(node('strong', { text: `Line ${r.line_uid}: ${r.sub}, ${month(r.period)}, ${r.doc || r.inv || r.ofdoc || 'no document'}, AED ${amount(r.aed)}` }), r.given ? ` It goes to ${r.given.name}.` : '');
      chosen.append(window.valuesOf(r));
      if (r.given?.entry) { tagSaid.textContent = `The line is in entry ${r.given.entry}. Cancel the entry first.`; tagSave.disabled = true; return; }
      if (r.can_share && !Object.is(Number(r.aed), 0)) shares = sharesOf(r);
    } catch (e) { tagSaid.textContent = e.message; tagSave.disabled = true; }
  }
  const result = d => [`${some(d.lines, 'line')} saved.`, d.split ? `${some(d.split, 'line is', 'lines are')} split into ${count(d.parts)}` + (d.rest ? `, ${d.rest === 1 ? 'one of them a new open line' : count(d.rest) + ' of them new open lines'} without an account.` : '.') : '', d.same ? `${some(d.same, 'line', 'lines')} already had it.` : ''].filter(Boolean).join(' ');
  const tagForm = node('form', { 'data-write': '', onsubmit: e => {
    e.preventDefault(); const amounts = shares?.read() || [];
    const q = { account: whole.value, to: to.value, remarks: tagRemark.value, comment: tagComment.value, ...(amounts.length ? { amounts: JSON.stringify(amounts) } : {}) };
    if (every) Object.assign(q, { filter: JSON.stringify(every.filter), expect: every.lines }); else q.uids = [...ticks.keys()].join(',');
    work(tagSave, tagSaid, 'tag-give', q, async d => { ticks.clear(); every = null; whole.value = to.value = tagRemark.value = tagComment.value = ''; shape(); await drawChosen(); tagSaid.textContent = result(d); await carried(); });
  } }, node('div', { class: 'forms' }, node('label', {}, wholeName, whole), toField, field('Final remarks', tagRemark), field('Comment', tagComment), tagSave), sharing);

  /* The Excel list: drop-downs for the whole line, a column of amounts for each account chosen here. */
  const listForm = node('form', {}), listSaid = line(), plan = node('div'), columns = node('div', { class: 'tick-list' }), pasted = node('textarea', { rows: '5', spellcheck: 'false', 'aria-label': 'Cells copied from Excel with their headings', placeholder: 'Line ID\tEntry\tRAF\tLG\tFinal remarks\tComment' });
  const listRemark = node('select', { name: 'remark' }), only = options(node('select', { name: 'only' }), [['all', 'All open lines'], ['none', 'Lines without an account'], ['given', 'Lines with an account']]);
  listForm.append(node('div', { class: 'forms' }, field('Subnominal', input('sub', { list: 'sub-codes', placeholder: 'All subnominals' })), field('Period', input('period', { type: 'month' })), field('Document or invoice', input('doc', { maxlength: '150', placeholder: 'Whole number, or part with %' })), field('Final remarks', listRemark), field('Lines', only)));
  const download = button('Download the Excel list', () => work([download, choose], listSaid, 'tag-template', { ...formValues(listForm), chosen: JSON.stringify([...columns.querySelectorAll('input:checked')].map(x => x.value)) }, r => { listSaid.textContent = `Saved ${r.file} with ${some(r.lines, 'line')}. Choose the Entry of each line, or enter amounts under the accounts, and load the file here.`; }), { class: 'primary', 'data-part': 'files.save' });
  const choose = button('Load the filled list', () => read('tag-file', {}), { 'data-write': '' }), use = button('Use the pasted cells', () => read('tag-paste', { text: pasted.value }), { 'data-write': '' });
  const read = (op, q) => { plan.replaceChildren(); return work([choose, use, download], listSaid, op, q, () => work([choose, use, download], listSaid, 'tag-check', {}, drawPlan)); };
  function drawPlan(r) {
    const status = line(), go = button(r.lines ? `Save ${some(r.lines, 'line')}` : 'Nothing to save', () => work([go, choose, use, download], status, 'tag-apply', { proof: r.proof, about: (r.subs || []).join(',') }, async d => { plan.replaceChildren(); pasted.value = ''; listSaid.textContent = `${r.name}: ${result(d)}`; await carried(); }), { class: 'primary' });
    go.disabled = !r.lines;
    const say = [[r.whole, 'line goes', 'lines go', ' to one account as a whole'], [r.split, 'line is', 'lines are', ' split over several accounts'], [r.clear, 'line loses', 'lines lose', ' the account'], [r.note, 'line gets', 'lines get', ' another final remark, comment or note only'], [r.same, 'line is', 'lines are', ' like that already'],
      [r.missing, 'row was', 'rows were', ' not found among the open lines'], [r.problems, 'row has', 'rows have', ' a problem']].filter(x => x[0]).map(([n, one, many, text]) => some(n, one, many) + text + '.');
    if (r.rest[0]) say.push(`${some(r.rest[0], 'new open line')} of AED ${amount(r.rest[1])} ${r.rest[0] === 1 ? 'holds' : 'in total hold'} what the amounts leave over.`);
    if (r.flipped) say.push(`On ${some(r.flipped, 'negative line')} the amounts were typed without the minus and are taken as negative.`);
    if (r.unused.length) say.push(`Not read, because no account or field has this name: ${r.unused.join(', ')}.`);
    plan.replaceChildren(node('h3', { text: r.name }), node('ul', { class: 'd360-facts' }, ...say.map(t => node('li', { text: t }))), ...(r.totals.length ? [table(['Account', 'Lines', 'AED'], r.totals)] : []), node('div', { class: 'pager' }, go, status),
      ...(r.shown.length ? [node('h3', { text: `Lines (${r.lines > r.shown.length ? 'first ' : ''}${count(r.shown.length)})` }), table(r.headers, r.shown, { ...doc360, widths: { Row: 54, 'Line ID': 108, Subnominal: 98, Month: 82, Document: 122, AED: 112 } })] : []),
      ...(r.not_used.length ? [node('details', { open: true }, node('summary', { text: 'Rows not used' }), table(['Row', 'Given', 'Why'], r.not_used, { widths: { Row: 54, Given: 150 } }))] : []));
  }
  /* What the open lines carry already, with a way to the lines and to their entry. */
  async function carried() {
    const r = await route('tag-summary', { sub: poolForm.sub.value.trim() });
    const key = name => lists.accounts.find(a => name === a.name || a.kind === 'transfer' && name.startsWith(a.name + ' '))?.key || (name ? 'ANY' : 'NONE');
    summaryBox.replaceChildren(node('h2', { text: 'What the open lines carry' }), r.rows.length ? table(r.headers, r.rows, { actions: row => [button('Show', () => openLines({ sub: row[0], remark: row[1], account: key(row[2]) })), row[1] === lists.ready && row[2] ? button('Entry', () => newEntry(row[0]), { 'data-part': 'entries.generate' }) : null], actionsWidth: 150, widths: { Subnominal: 110, 'Open lines': 96, AED: 140 } }) : node('p', { text: 'No line is open.' }));
  }
  const tagNote = node('p', { class: 'sub', text: 'Viewer access is read-only.', hidden: true });
  el('tags-box').append(tagNote,
    node('section', { class: 'panel' }, node('h2', { text: 'Lines chosen here' }), chosen, tagForm, tagSaid),
    node('section', { class: 'panel' }, node('h2', { text: 'Many lines by Excel' }), node('p', { class: 'sub', text: 'The list has a drop-down for lines that go to one account as a whole, and a column of amounts for each account ticked here. A line with several amounts is split when the list is loaded, and a final remark can be chosen for each line.' }), listForm,
      node('div', {}, node('strong', { class: 'small-title', text: 'Amount columns' }), columns), node('div', { class: 'pager' }, download, choose), node('details', {}, node('summary', { text: 'Paste cells instead' }), pasted, node('div', { class: 'pager' }, use)), listSaid, plan),
    node('section', { class: 'panel' }, summaryBox));
  async function openTags() {
    tagSaid.textContent = '';
    try {
      await load(); options(whole, [['', 'Choose an account'], ...accountPairs(), [CLEAR, 'Take the account off']], whole.value); shape();
      remarkPick(tagRemark, tagRemark.value, lists.ready); remarkPick(listRemark, poolForm.remark.value, 'All final remarks', [['(Blank)', 'Without a final remark']]);
      const f = listForm.elements; f.sub.value = poolForm.sub.value.trim().toUpperCase(); f.period.value = /^\d{4}-\d{2}$/.test(poolForm.period.value.trim()) ? poolForm.period.value.trim() : ''; f.doc.value = poolForm.doc.value;
      const off = new Set([...columns.querySelectorAll('input:not(:checked)')].map(x => x.value));
      columns.replaceChildren(...lists.accounts.filter(a => a.kind === 'account').map(a => { const x = node('input', { type: 'checkbox', value: a.key }); x.checked = !off.has(a.key); return node('label', { class: 'inline-switch' }, x, a.name); }));
      for (const x of [tagSave, download, choose, use]) x.disabled = !writes(); tagNote.hidden = writes();
      await drawChosen(); await carried();
    } catch (e) { tagSaid.textContent = e.message; }
  }

  /* ---- the difference with OF ---- */
  const gapSaid = line(), gapBody = node('div');
  let gapWanted = '';
  window.openGap = sub => { gapWanted = sub; navigate('pool-gap'); };
  async function gapList(said = '') {
    try {
      const r = await route('gap-list', {}); gapSaid.textContent = said;
      gapBody.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: 'Subnominals that differ from OF' }), r.rows.length ? table(r.headers, r.rows, { actions: row => [button('Open', () => gapOpen(row[0]))], actionsWidth: 100 })
        : node('p', { text: 'The open lines of every active subnominal total its closing balance in OF.' })));
    } catch (e) { gapSaid.textContent = e.message; }
  }
  async function gapOpen(sub, said = '') {
    try {
      await load(); const r = await route('gap-read', { sub }), limit = Number(r.limit), on = new Set(), posts = window.may('pool.post'), mine = posts && may(r.sub), zero = !Number(r.gap), over = key => key === 'unexplained' && !admin() && Math.abs(Number(r.rows[r.keys.indexOf(key)][2])) > limit;
      const why = input('reason', { required: true, maxlength: '500', placeholder: 'e.g. rounding of the April close' }), go = node('button', { class: 'primary', text: 'Add the Exchange Impact line' });
      const double = r.rows[r.keys.indexOf('twice')], others = r.keys.filter(k => k !== 'twice');  /* lines that count twice are taken out, the rest gets a line */
      const change = () => {
        const add = others.filter(k => on.has(k)), n = add.reduce((s, k) => s + cents(r.rows[r.keys.indexOf(k)][2]), 0n);
        const text = [on.has('twice') ? `take out ${some(double[1], 'line')}` : '', add.length ? `add ${add.length === 1 ? 'an Exchange Impact line' : `${add.length} Exchange Impact lines`} of AED ${amount(plain(n))}` : ''].filter(Boolean).join(' and ') || (others.length ? 'add the Exchange Impact line' : 'take the lines out');
        go.disabled = !on.size; go.textContent = text[0].toUpperCase() + text.slice(1);
      };
      const pick = row => { const key = r.keys[r.rows.indexOf(row)], x = node('input', { type: 'checkbox', class: 'pick', 'aria-label': (key === 'twice' ? 'Take out: ' : 'Add a line for: ') + row[0], onchange: () => { x.checked ? on.add(key) : on.delete(key); change(); } }); x.checked = !over(key) && r.active && mine; x.disabled = over(key) || !r.active || !mine; if (x.checked) on.add(key); return x; };
      gapBody.replaceChildren(node('div', { class: 'pager' }, button('Back to the list', () => gapList(), { class: 'back' }), button('Show its open lines', () => openLines({ sub: r.sub }))),
        node('section', { class: 'panel' }, node('h2', { text: `${r.sub}, closed up to ${month(r.last)}` }), table(['OF closing AED', 'Open pool AED', 'OF minus pool AED'], [[r.closing, r.open, r.gap]]),
          ...(zero && !r.rows.length ? [node('p', { text: 'The open lines total the closing balance in OF.' })] : [node('h3', { text: 'What the difference is made of' }), table(r.headers, r.rows, { pick, pickOn: 'What it is', widths: { Cases: 70, 'OF minus pool AED': 160 } }),
            ...(r.keys.some(over) ? [node('p', { class: 'sub', text: `Up to AED ${amount(limit)} of what nothing explains can be added here. An administrator can add more, once the cause is known.` })] : []),
            ...(!mine ? [posts ? reads(r.sub) : node('p', { class: 'sub', text: 'Adding a line for the difference is switched off for you.' })] : [node('form', { onsubmit: e => {
              e.preventDefault(); work(go, gapSaid, 'gap-post', { sub: r.sub, kinds: [...on].join(','), reason: why.value, proof: r.proof }, d => gapOpen(r.sub, [d.out ? `${some(d.out, 'line')} that counted twice ${d.out === 1 ? 'is' : 'are'} taken out.` : '', d.lines ? `${some(d.lines, 'Exchange Impact line')} of AED ${amount(d.total)} added to the Exception Pool of ${d.sub}.` : d.rows.length ? 'The parts cancel each other, so no line was needed.' : ''].filter(Boolean).join(' ')));
            } }, node('div', { class: 'forms' }, field('Reason', why), go)), ...(double ? [node('p', { class: 'sub', text: 'The lines that count twice were left in the pool by an earlier version of the app when a split was undone. Taking them out corrects the pool, and they cannot be put back.' })] : []), ...(others.length ? [node('p', { class: 'sub', text: 'An Exchange Impact line is a normal open line: it can be matched, given an account and taken into an entry. While it is open it can be taken back below.' })] : [])])])),
        ...(r.posted.length ? [node('section', { class: 'panel' }, node('h2', { text: 'What was done before' }), table(r.post_headers, r.posted, { actions: row => [row[7] === 'Open in the pool' && mine ? button('Take back', () => ask('Take the line back', `${row[4]}, AED ${amount(row[3])}, leaves the Exception Pool and the difference is shown again.`, [reason()], 'Take back', q => ['gap-back', { id: row[0], ...q }, () => gapOpen(r.sub, 'The line is taken back.')], true)) : null], actionsWidth: 112, widths: { Number: 72, Posted: 92, 'Exchange Impact AED': 120, 'Line ID': 104, State: 150 } }))] : []));
      change(); gapSaid.textContent = said;
    } catch (e) { gapSaid.textContent = e.message; }
  }
  el('gap-box').append(gapSaid, gapBody);

  /* ---- entries: a new one ---- */
  const page = el('entries-box'), entrySaid = line(), entryView = node('div');
  const CODE = { 'Reconciliation code': x => window.codeCell(x) };
  const slim = { 'Reconciliation code': 134, Line: 54, Document: 122, Nominal: 84, Subnominal: 98, 'Cost centre': 92, 'Debit AED': 110, 'Credit AED': 110, Lines: 62, 'Line ID': 108, Period: 78, Invoice: 118, Currency: 78, 'Accounted AED': 116, 'Open lines': 92, 'Transfer AED': 122 };
  const newSaid = line(), preview = node('div'), left = new Set();  // documents left out of the entry
  const newForm = node('form', {}), newRemark = node('select', { name: 'remark' }), newAfter = node('select', { name: 'after' }), newAccounts = node('div', { class: 'tick-list' }), newVariables = node('div');
  const newShare = check('share', 'Also tell subnominals this entry does not go to', false, 'Where the same documents are open they see "Entry … taken (for information)". Those an amount goes to have it under Allocation in any case');
  const newComment = input('comment', { maxlength: '1000', placeholder: 'e.g. Reviewed and cleared in <MONTH>. Blank leaves the comments as they are' }), newGo = node('button', { class: 'primary', text: 'Preview the entry' });
  newForm.append(node('div', { class: 'forms' }, field('Subnominal', input('sub', { list: 'sub-codes', required: true, placeholder: 'M164' })), field('Lines with the final remark', newRemark), field('Month of the entry', input('month', { type: 'month' })), field('Only lines of the period', input('period', { type: 'month' }))),
    node('div', {}, node('strong', { class: 'small-title', text: 'Accounts to take' }), newAccounts),
    node('div', { class: 'forms' }, field('Final remark afterwards', newAfter), field('Comment on the lines', newComment)), newVariables, newShare, node('div', { class: 'pager' }, newGo, node('span', { text: 'A blank month is the month after the last one released.' })));
  const wish = at => ({ ...formValues(newForm), accounts: JSON.stringify([...newAccounts.querySelectorAll('input')].every(x => x.checked) ? [] : [...newAccounts.querySelectorAll('input:checked')].map(x => x.value)), skip: JSON.stringify([...left]), page: at, size: pageSize });
  newForm.onsubmit = e => { e.preventDefault(); if (!newAccounts.querySelector('input:checked')) { newSaid.textContent = 'Tick at least one account.'; return; } show(0); };
  newForm.oninput = () => { preview.replaceChildren(); };
  newForm.elements.sub.addEventListener('input', () => left.clear());
  function show(at) { return work(newGo, newSaid, 'entry-preview', wish(at), r => drawPreview(r)); }
  function drawPreview(r) {
    const go = button('Generate the entry', () => work([go, newGo], status, 'entry-generate', { ...wish(0), proof: r.proof }, generated), { class: 'primary' }), status = line(), turn = pager(show), again = button('', () => show(0), { class: 'primary', hidden: true }), before = left.size;
    const changed = () => { const same = left.size === before; again.hidden = same; go.disabled = !same || stop; again.textContent = `Preview again without ${some(left.size, 'document')}`; if (!left.size) again.textContent = 'Preview again with every document'; };
    const mine = may(r.sub), stop = !r.docs || r.problems.length > 0, without = Number(r.without[0]);
    const pick = row => { const x = node('input', { type: 'checkbox', class: 'pick', 'aria-label': 'Take ' + (row[0] || 'lines without a document'), onchange: () => { x.checked ? left.delete(row[0]) : left.add(row[0]); changed(); } }); x.checked = !left.has(row[0]); return x; };
    turn.show({ page: r.page, total: r.total, rows: r.doc_rows });
    preview.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: `${r.sub}, ${r.month_text}` }),
      node('p', { text: r.docs ? `${some(r.docs, 'document')} with ${some(r.lines, 'line')} of AED ${amount(r.net)} in total become ${some(r.entry_rows, 'accounting line')}, debit AED ${amount(r.debit)}.` : `No open line of ${r.sub} with the final remark "${r.remark}" has an account.` }),
      ...r.problems.map(t => node('p', { class: 'confirm', text: t })),
      ...(r.elsewhere?.length ? [node('details', { class: 'run-part', open: r.elsewhere.length <= 8 }, node('summary', { text: `Open in another subnominal with exactly the opposite amount: ${some(r.elsewhere_all, 'document')}${r.elsewhere_all > r.elsewhere.length ? `, the first ${r.elsewhere.length} are listed` : ''}` }), node('p', { class: 'sub', text: 'This entry does not take them there, although both lines would clear each other. Check where the document belongs. When it is right like this, go on: the other subnominal is not told, unless you tick it above.' }), table(['Document', 'Entry AED', 'Also open in', 'The entry takes it to'], r.elsewhere.map(x => [x[0], x[1], x[2], x[3] || 'an account']), doc360))] : []),
      ...(without ? [node('p', { class: 'confirm' }, `${some(without, 'line')} of AED ${amount(r.without[1])} with this final remark ${without === 1 ? 'has' : 'have'} no account and ${without === 1 ? 'is' : 'are'} not in the entry. `, button(without === 1 ? 'Show it' : 'Show them', () => openLines({ sub: r.sub, remark: r.remark, account: 'NONE' })))] : []),
      ...(r.others ? [node('p', { class: 'sub', text: `${some(r.others, 'line')} of accounts not ticked ${r.others === 1 ? 'is' : 'are'} left for another entry.` })] : []),
      ...(left.size ? [node('p', { class: 'sub' }, `Left out: ${[...left].slice(0, 12).map(x => x || 'lines without a document').join(', ')}${left.size > 12 ? ` and ${left.size - 12} more` : ''}. `, button('Take them again', () => { left.clear(); show(0); }))] : []),
      ...(r.docs ? [table(['Account', 'Lines', 'AED'], r.by), node('p', { class: 'sub', text: r.comment ? `The lines get the final remark "${r.after}" and the comment "${r.comment}".` : `The lines get the final remark "${r.after}" and keep their comments${r.filled ? `; the variables in ${some(r.filled, 'comment')} are filled in` : ''}.` }), mine ? node('div', { class: 'pager' }, go, again, status) : reads(r.sub)] : [])),
      ...(r.docs ? [node('h2', { text: `Reconciliation codes (${count(r.codes)})` }), node('p', { class: 'sub', text: (mine ? 'Untick one to leave it out of this entry. ' : '') + (r.codes < r.docs || r.doc_rows.some(x => /^[A-Z]{3}\d{8,}$/.test(x[0])) ? 'The code is the document. What is posted by currency has a code of currency, day and subnominal.' : 'The code is the document.') }), turn.box, table(r.doc_headers, r.doc_rows, { cells: CODE, pick: mine ? pick : null, pickOn: 'Reconciliation code', widths: { 'Reconciliation code': 190, Lines: 62, AED: 130 } }),
        node('h2', { text: `Accounting (${r.entry_rows > r.rows.length ? `first ${count(r.rows.length)} of ` : ''}${count(r.entry_rows)} lines)` }), table(r.headers, r.rows, { ...doc360, cells: CODE, widths: slim })] : []));
    go.disabled = stop;
  }
  function generated(d) {
    left.clear(); const status = line(), save = button('Save the entry to Excel', () => work(save, status, 'entry-export', { id: d.id }, saved(status)), { class: 'primary', 'data-part': 'entries.export files.save' });
    preview.replaceChildren(node('section', { class: 'panel result' }, node('h2', { text: `Entry ${d.id} is generated` }), node('p', { text: `${some(d.docs, 'document')}, ${some(d.lines, 'line')}, debit AED ${amount(d.debit)}. The lines stay in the Exception Pool until the posting of ${d.id} arrives from OF.` + (d.to.length ? ` ${d.to.join(', ')}: ${d.kept ? `the lines for ${some(d.kept, 'transfer')} are kept already.` : ''} ${d.left ? `${d.kept ? 'The other' : 'The'} ${some(d.left, 'transfer')} ${d.left === 1 ? 'is' : 'are'} listed under Allocation.` : ''}` : '') + (d.told ? ` Subnominals it does not go to see "Entry ${d.id} taken (for information)" beside ${some(d.told, 'document')}.` : '') }),
      node('p', { text: 'Post the file in OF as a spreadsheet, with its reconciliation codes and amounts as they are. The app finds the posting by them in the next OF file that is loaded and takes its OF document number, and the lines are cleared once that month is in the pool.' }), node('div', { class: 'pager' }, save, button('Open the entry', () => openEntry(d.id)), button('Show its lines', () => openLines({ sub: d.sub, account: d.id }))), status));
    preview.scrollIntoView({ block: 'nearest' }); counts();
  }
  /* The generator for a subnominal, from another screen. */
  function newEntry(sub) { left.clear(); preview.replaceChildren(); newForm.elements.sub.value = sub; entryTab = 'new'; navigate('entries'); }

  /* ---- entries: the register ---- */
  /* The numbers come from the OF files: a posting with the reconciliation codes and the amounts of an entry. */
  const foundIn = r => !r.found.length ? 'No loaded OF file has an entry that still needs its number.' : `${some(r.found.length, 'entry has', 'entries have')} the document number from OF now: ${r.found.slice(0, 6).map(x => `${x[0]} is ${x[1]}`).join(', ')}${r.found.length > 6 ? ' and others' : ''}.`;
  const lookOf = button('Look in the loaded OF files', () => work(lookOf, entrySaid, 'entry-find', {}, async r => { await listEntries(0); counts(); entrySaid.textContent = foundIn(r) + (r.left ? ` ${some(r.left, 'entry is', 'entries are')} not in OF yet.` : ''); }), { 'data-part': 'entries.reference' });
  document.addEventListener('entries-found', () => { counts(); if (!el('page-entries').hidden && entryTab === 'list' && !entryView.querySelector('.d360-title')) void listEntries(0); });
  const listFilter = node('form', { onsubmit: e => { e.preventDefault(); listEntries(0); } }), listGrid = node('div'), listTurn = pager(at => listEntries(at)), which = options(node('select', { name: 'show' }), [['open', 'Entries still open'], ['all', 'All entries']]);
  listFilter.append(node('div', { class: 'filters' }, field('Subnominal', input('sub', { list: 'sub-codes', placeholder: 'All subnominals' })), field('Show', which), node('button', { text: 'Refresh' }), lookOf, button('Save the list to Excel', e => work(e.currentTarget, entrySaid, 'entry-list-export', formValues(listFilter), r => { entrySaid.textContent = `${some(r.entries, 'entry', 'entries')} saved in ${r.name}. Its first two columns can be filled in Excel and pasted below to enter the OF references.`; }), { 'data-part': 'entries.export files.save' })));
  which.onchange = () => listEntries(0);
  const many = node('textarea', { rows: '4', spellcheck: 'false', 'aria-label': 'Entries with their OF references', placeholder: 'E4K7P 262512345\nE8M2C 262512346' }), manyGo = button('Save the references', () => work(manyGo, entrySaid, 'entry-ref', { ref: many.value }, async r => { many.value = ''; await listEntries(0); entrySaid.textContent = referenced(r); }));
  const referenced = r => `${some(r.saved, 'reference')} saved.` + (r.left ? ` ${some(r.left, 'entry', 'entries')} without a number left as ${r.left === 1 ? 'it was' : 'they were'}.` : '') + (r.found ? ` The posting of ${r.found === r.saved ? (r.saved === 1 ? 'it' : 'all of them') : `${count(r.found)} of them`} is in the pool already: clear ${r.found === 1 ? 'it' : 'them'} now, or run the reconciliation.` : '');
  /* The reference of an entry in its row: a field to type it, or the document found in the pool. */
  function refCell(state) {
    const box = input('ref', { maxlength: '400', placeholder: state.suggest ? '' : 'OF number', 'aria-label': `OF reference of ${state.id}`, spellcheck: 'false' }); if (state.suggest) box.value = state.suggest;
    const go = button(state.suggest ? 'Confirm' : 'Save', () => { if (!box.value.trim()) return box.focus(); work(go, entrySaid, 'entry-ref', { id: state.id, ref: box.value }, async r => { await listEntries(0); entrySaid.textContent = `${state.id}: ${referenced(r)}`; counts(); }); }, { title: state.suggest ? 'This document in the pool has exactly the amounts of the entry' : null });
    box.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); go.click(); } };
    return node('div', { class: 'cell-form', 'data-part': 'entries.reference' }, box, go);
  }
  async function listEntries(at) {
    entrySaid.textContent = '';
    try {
      const r = await route('entry-list', { ...formValues(listFilter), page: at, size: pageSize }), by = new Map(r.states.map(s => [s.id, s]));
      const [heads, rows] = cut(r, ['Entry', 'Subnominal', 'Month', 'Documents', 'Debit AED', 'OF reference', 'State']); listTurn.show(r);
      const grid = table(heads, rows, { links: { Entry: id => openEntry(id) }, actions: row => [button('Open', () => openEntry(row[0])), by.get(row[0]).key === 'found' && writes() ? clearing(row[0], '', entrySaid, () => listEntries(at)) : null, button('Excel', e => work(e.currentTarget, entrySaid, 'entry-export', { id: row[0] }, saved(entrySaid)), { 'data-part': 'entries.export files.save' })], actionsWidth: 200, widths: { Entry: 92, Subnominal: 98, Month: 86, Documents: 92, 'Debit AED': 116 } });
      if (writes()) grid.querySelectorAll('tbody tr').forEach((tr, i) => { const s = by.get(rows[i][0]); if (s.key === 'reference') tr.cells[heads.indexOf('OF reference')].replaceChildren(refCell(s)); });
      listGrid.replaceChildren(r.total ? grid : node('p', { text: which.value === 'open' ? 'No entry waits for its posting.' : 'No entry has been generated yet.' }));
    } catch (e) { entrySaid.textContent = e.message; }
  }
  const clearing = (id, tolerance, status, after) => { const b = button('Clear', () => work(b, status, 'entry-clear', { id, tolerance: typeof tolerance === 'function' ? tolerance() : tolerance }, async d => { await after(); counts();
    status.textContent = `${d.id}: ${some(d.docs, 'document')} with ${some(d.lines, 'line')} moved to the Offset Pool under ${d.code}.` + (Number(d.difference) ? ` Exchange Impact AED ${amount(d.difference)}.` : '') + (d.left ? ` ${some(d.left, 'document stays', 'documents stay')} open.` : ''); }), { class: 'primary', 'data-part': 'entries.clear' }); return b; };

  /* ---- one entry ---- */
  async function openEntry(id, view = 'track') {
    entrySaid.textContent = '';
    const body = node('div'), said = line(), turn = pager(at => part(shown, at));
    let shown = view, facts = null;
    const parts = tabs([['track', 'Exception lines'], ['rows', 'Accounting'], ['check', 'Compared with OF'], ['moved', 'To other subnominals']], key => part(key, 0));
    entryView.replaceChildren(body); entryTab = 'list'; mark('list');
    async function part(key, at) {
      try {
        const r = await route('entry-detail', { id, view: key, page: at, size: pageSize, tolerance: near.value }); shown = key;
        if (!facts || facts.key !== r.key || facts.ref !== r.ref) head(r); facts = r; turn.show(r);
        rows.replaceChildren(...(key === 'check' ? [node('p', { class: 'sub', text: r.state !== 'waiting' ? 'Every line of the entry is dealt with.' : r.ref ? 'Each reconciliation code of the entry beside what OF posted for it. It is cleared when both total zero, within the tolerance.' : 'Enter the OF reference to compare the entry with its posting.' })] : []), ...(key === 'track' ? window.entryTrack(r) : [table(r.headers, r.rows, { ...doc360, cells: CODE, widths: { ...slim, To: 80, 'Kept AED': 116, 'Posted in OF AED': 128 } })]));
        parts.buttons.moved.hidden = !r.to.length;
      } catch (e) { said.textContent = e.message; }
    }
    const near = input('tolerance', { inputmode: 'decimal', placeholder: '0.01', maxlength: '20', onchange: () => shown === 'check' && part('check', 0) }), rows = node('div'), top = node('section', { class: 'panel' });
    function head(r) {
      const open = r.state === 'waiting' && r.key !== 'cleared', ref = input('ref', { maxlength: '400', required: true, placeholder: 'e.g. 262512345', spellcheck: 'false' }); ref.value = r.ref || r.suggest;
      const save = r.ref ? button('Change the reference', () => save.form.requestSubmit(), { 'data-part': 'entries.reference' }) : node('button', { class: 'primary', text: 'Save the reference', 'data-part': 'entries.reference' });
      top.replaceChildren(node('div', { class: 'd360-title' }, node('div', {}, node('h2', {}, `Entry ${r.id} `, node('span', { class: 'chip', 'data-tone': { found: 'good', cleared: 'good', differs: 'bad', late: 'bad', cancelled: 'bad', reference: 'wait', waiting: 'wait' }[r.key] || null, text: r.words })),
          node('p', { class: 'sub', text: `${r.sub}, ${r.month_text}. ${some(r.docs, 'document')}, ${some(r.lines, 'line')}, debit AED ${amount(r.debit)}. Generated on ${r.at.slice(0, 10)} by ${window.person(r.actor)}.` })),
        node('div', { class: 'pager' }, button('Save the entry to Excel', e => work(e.currentTarget, said, 'entry-export', { id: r.id }, saved(said)), { class: 'primary', 'data-part': 'entries.export files.save' }), button('Show its lines', () => openLines({ sub: r.sub, account: r.id })))),
        node('ul', { class: 'd360-facts' }, ...[r.comment && `Comment on the lines: ${r.comment}`, r.to.length && `Transfers to ${r.to.join(', ')}.`, r.ref && `OF reference ${r.ref}, ${/^OF file /.test(r.ref_by) ? 'found in the ' + r.ref_by : 'entered by ' + window.person(r.ref_by)} on ${r.ref_at.slice(0, 10)}.`, r.closed_reason && `${r.state === 'cancelled' ? 'Cancelled' : 'Closed'} by ${window.person(r.closed_by)} on ${r.closed_at.slice(0, 10)}: ${r.closed_reason}`].filter(Boolean).map(t => node('li', { text: t }))),
        ...(open && !may(r.sub) ? [reads(r.sub)] : open ? [node('form', { onsubmit: e => { e.preventDefault(); work(save, said, 'entry-ref', { id: r.id, ref: ref.value }, async d => { facts = null; await part(d.found ? 'check' : shown, 0); if (d.found) parts.open('check'); said.textContent = referenced(d); counts(); }); } },
          node('div', { class: 'forms' }, node('label', { 'data-part': 'entries.reference' }, r.suggest && !r.ref ? 'OF document number (found in the pool with the same amounts)' : 'OF document number', ref), save, ...(r.ref ? [field('Tolerance AED', near), clearing(r.id, () => near.value, said, () => { facts = null; return part(shown, 0); })] : []))),
          node('details', { 'data-part': 'entries.cancel' }, node('summary', { text: 'Cancel this entry' }), node('p', { class: 'sub', text: 'Its lines that are not cleared yet get back the comment and final remark they had, and keep their account. Use this when the entry was not posted, or was posted wrongly and reversed.' }),
            node('form', { onsubmit: e => { e.preventDefault(); const go = e.submitter; work(go, said, 'entry-cancel', { id: r.id, reason: e.currentTarget.elements.reason.value }, async d => { facts = null; await parts.open('track'); said.textContent = `${some(d.lines, 'line')} taken out of ${d.id}.`; counts(); }); } }, node('div', { class: 'forms' }, reason(), node('button', { class: 'danger', text: 'Cancel the entry' }))))] : []), said);
    }
    body.append(node('div', { class: 'pager' }, button('Back to the entries', () => tab.open('list'), { class: 'back' })), top, parts.bar, turn.box, rows);
    await parts.open(view); window.scrollTo(0, 0);
  }

  /* ---- what other subnominals transfer here ---- */
  const inFilter = node('form', { onsubmit: e => { e.preventDefault(); listIncoming(0); } }), inGrid = node('div'), inTurn = pager(at => listIncoming(at)), inShow = options(node('select', { name: 'show' }), [['new', 'Not seen yet'], ['all', 'All transfers']]);
  inFilter.append(node('div', { class: 'filters' }, field('Subnominal that receives them', input('sub', { list: 'sub-codes', placeholder: 'All subnominals' })), field('Show', inShow), node('button', { text: 'Refresh' })));
  inShow.onchange = () => listIncoming(0);
  async function listIncoming(at) {
    entrySaid.textContent = '';
    try {
      const r = await route('entry-incoming', { ...formValues(inFilter), page: at, size: pageSize }), [heads, rows] = cut(r, ['Entry', 'From', 'To', 'Month', 'Documents', 'Transfer AED', 'OF reference', 'State']); inTurn.show(r);
      inGrid.replaceChildren(r.total ? table(heads, rows, { actions: row => [button('Open', () => openIncoming(row[0], row[2])), inShow.value === 'new' && writes() ? button('Seen', e => work(e.currentTarget, entrySaid, 'entry-seen', { id: row[0], sub: row[2] }, () => { listIncoming(at); counts(); }), { title: 'Take it off this list' }) : null], actionsWidth: 140 })
        : node('p', { text: inShow.value === 'new' ? 'No new transfer from another subnominal.' : 'No other subnominal has taken an entry against one of yours.' }));
    } catch (e) { entrySaid.textContent = e.message; }
  }
  async function openIncoming(id, sub, at = 0) {
    entrySaid.textContent = '';
    try {
      const r = await route('entry-incoming-detail', { id, sub, page: at, size: pageSize }), turn = pager(n => openIncoming(id, sub, n)), said = line(); turn.show(r);
      const seen = button('Mark as seen', () => work(seen, said, 'entry-seen', { id, sub }, () => { counts(); return openIncoming(id, sub, at); }), { class: 'primary' });
      entryView.replaceChildren(node('div', { class: 'pager' }, button('Back to the transfers', () => tab.open('in'), { class: 'back' })),
        node('section', { class: 'panel' }, node('div', { class: 'd360-title' }, node('div', {}, node('h2', { text: `${r.source} transfers to ${r.sub}: entry ${r.id}` }), node('p', { class: 'sub', text: `${r.month}, ${some(r.total, 'document')}. Generated on ${r.at.slice(0, 10)} by ${window.person(r.actor)}.` })), node('div', { class: 'pager' }, r.seen || !may(r.sub) ? null : seen)),
          node('ul', { class: 'd360-facts' }, ...[r.state === 'cancelled' ? 'The entry was cancelled: nothing will arrive.' : r.ref ? `Posted in OF as ${r.ref}. The posting comes into the pool with the release of its month.` : 'The entry has no OF reference yet. Its posting comes into the pool with the release of its month.', !r.here && `${r.sub} is not worked on in this app.`,
            r.clears && `${some(r.clears, 'document')} of ${r.sub} will net to zero with it.`, r.comment && `Comment: ${r.comment}`, r.seen && `Seen by ${window.person(r.seen.actor)} on ${r.seen.at.slice(0, 10)}.`].filter(Boolean).map(t => node('li', { text: t }))), said),
        turn.box, table(r.headers, r.rows, { ...doc360, widths: slim }));
    } catch (e) { entrySaid.textContent = e.message; }
  }

  let entryTab = 'list', wanted = '';  // wanted: the entry another screen asks for
  const showEntry = id => { wanted = id; entryTab = 'list'; navigate('entries'); window.scrollTo(0, 0); };
  let into = null;  // the group and subnominal another screen asks for on the tab Allocation
  const tab = tabs([['list', 'Entries'], ['new', 'New entry'], ['in', 'Allocation'], ['options', 'Options']], async key => {
    entryTab = key; entrySaid.textContent = '';
    if (key === 'list') { entryView.replaceChildren(node('p', { class: 'sub', text: 'Each entry has a short ID, such as E4K7P. When an OF file is loaded that has its reconciliation codes with the same amounts in a spreadsheet posting, the entry gets the OF document number from there.' }), listFilter, listTurn.box, listGrid, node('details', { 'data-part': 'entries.reference' }, node('summary', { text: 'Enter OF references by hand' }), node('p', { class: 'sub', text: 'Only where OF does not show the entry ID. One entry on each line with its OF document number, or the first two columns copied from the saved list. An entry posted as several documents takes all their numbers, separated by commas.' }), many, node('div', { class: 'pager' }, manyGo))); manyGo.disabled = !writes(); return listEntries(0); }
    if (key === 'new') return entryView.replaceChildren(node('section', { class: 'panel' }, newForm, newSaid), preview);
    if (key === 'options') { const own = await window.entryOptions(); if (entryTab === key) entryView.replaceChildren(...own); return; }
    const wish = into || []; into = null; const own = await window.allocationTab(...wish); if (entryTab !== key) return;
    if (own) return entryView.replaceChildren(...own);
    entryView.replaceChildren(inFilter, inTurn.box, inGrid); return listIncoming(0);
  });
  const mark = key => { for (const [k, b] of Object.entries(tab.buttons)) b.setAttribute('aria-pressed', String(k === key)); };
  tab.buttons.new.dataset.part = 'entries.generate'; tab.buttons.in.dataset.part = 'entries.incoming';
  window.entryScreen = { may, writes, counts: () => counts() }; window.showEntry = id => showEntry(id);
  window.showAllocation = (which, sub = '') => { into = [which, sub]; entryTab = 'in'; navigate('entries'); };
  page.append(tab.bar, entrySaid, entryView);
  /* The numbers on the buttons, open entries and new transfers, and on the menu what needs somebody. */
  let looked = 0, soon = 0;
  function onMenu(r) {
    const b = document.querySelector('nav button[data-page=entries]'), n = r.reference.length + r.found.length + r.differs.length + r.late.length + r.new + r.allocate + r.arrived;
    if (n) b.dataset.count = n > 99 ? '99+' : n; else delete b.dataset.count;
    b.title = n ? `Entries: ${n} to do` : 'Entries'; looked = Date.now();
  }
  window.poolChanged = () => { clearTimeout(soon); soon = setTimeout(counts, Math.max(0, looked + 30000 - Date.now())); };  // also by another PC
  async function counts() {
    if (!window.may('entries.view')) return;
    try {
      const r = await route('entry-todo', {}), open = ['reference', 'found', 'differs', 'late', 'waiting'].reduce((n, k) => n + r[k].length, 0);
      onMenu(r);
      tab.buttons.list.textContent = open ? `Entries (${count(open)} open)` : 'Entries'; tab.buttons.in.textContent = r.allocation ? r.allocate ? `Allocation (${count(r.allocate)})` : 'Allocation' : r.new ? `From other subnominals (${count(r.new)} new)` : 'From other subnominals'; tab.buttons.in.toggleAttribute('data-due', !!r.allocate);
    } catch (e) { /* the list says what is wrong */ }
  }
  async function openEntries() {
    try {
      await load(); newShare.hidden = !lists.switches['shared-tags']; remarkPick(newRemark, newRemark.value || lists.ready, lists.ready); newRemark.options[0].remove(); newRemark.value = newRemark.value || lists.ready;
      remarkPick(newAfter, newAfter.value || lists.waiting, lists.waiting); newAfter.options[0].remove(); newAfter.value = newAfter.value || lists.waiting;
      const off = new Set([...newAccounts.querySelectorAll('input:not(:checked)')].map(x => x.value));
      newAccounts.replaceChildren(...lists.accounts.map(a => { const x = node('input', { type: 'checkbox', value: a.key }); x.checked = !off.has(a.key); return node('label', { class: 'inline-switch' }, x, a.name, a.coded ? null : node('small', { text: 'no nominal yet' })); }));
      newVariables.replaceChildren(variables(lists.variables, () => [newComment]).box);
      counts(); const id = wanted; wanted = ''; await (id ? openEntry(id) : tab.open(window.may({ new: 'entries.generate', in: 'entries.incoming' }[entryTab] || 'entries.view') ? entryTab : 'list'));
    } catch (e) { entrySaid.textContent = e.message; }
  }

  /* ---- accounts & remarks (changed by administrators) ---- */
  const setup = el('accounts-box'), setupSaid = line(), setupView = node('div'), setupNote = node('p', { class: 'sub' });
  let book = null, setupTab = 'accounts';  // book: everything of accounts-read
  const refresh = async said => { book = await route('accounts-read', {}); setupTabs.open(setupTab); setupSaid.textContent = said || ''; };
  const answer = r => refresh(r.text);
  function accountForm(a) {
    const own = a?.kind === 'own', move = a?.kind === 'transfer', give = (name, value, props) => { const x = vars.watch(input(name, { maxlength: '60', spellcheck: 'false', ...props })); x.value = value ?? ''; return x; };
    const vars = variables(book.variables, () => [...form.querySelectorAll('.with-variables input')].slice(-1));
    const form = ask(a ? `Account ${a.name}` : 'New account', own ? 'The 17029 side of every entry: one line for each document.' : move ? 'Takes an amount to the subnominal chosen on the line. <TO> stands for it.' : 'What an exception line can be taken to, and where the entry posts it.', [
      node('div', { class: 'forms' }, field('Name', give('name', a?.name, { required: true, maxlength: '30', placeholder: 'e.g. RAF' })), own ? null : field('Position in the lists', give('place', a?.place, { inputmode: 'numeric', maxlength: '3', placeholder: 'Last' }))),
      node('div', { class: 'forms with-variables' }, field('Nominal', give('nominal', a?.nominal, { placeholder: 'e.g. 16064' })), field('Subnominal', give('sub', a?.sub, { placeholder: 'e.g. Z<CUR>' })), field('Cost centre', give('centre', a?.centre))),
      node('div', { class: 'with-variables' }, field('Description of the entry line', give('text', a ? a.text : '<ENTRY> <ACCOUNT> <DOC>', { maxlength: '200' }))), vars.box,
      ...(own ? [] : [check('single', 'One line for the whole entry', a?.single, 'The amounts of all documents are added up, as for Exchange: one line for each currency, on both sides. See Entries > Options.'), check('active', 'In use', a ? a.active : true, 'An account not in use is no longer offered; lines and entries that have it keep it.')])],
      a ? 'Save the account' : 'Add the account', q => ['account-save', { key: a?.key || '', ...q, single: q.single || '0', active: own ? '1' : q.active || '0' }, answer]);
  }
  const KIND = key => book.review.kinds.find(k => k[0] === key)?.[1] || '';
  const reviewPick = (value, fixed) => { const x = options(node('select', { name: 'review', disabled: !!fixed }), book.review.kinds, value || 'UNDER'); return x; };
  const sheets = {
    /* The five review comments, each with the final remarks that belong to it; and the links by how a text starts. */
    review() {
      const r = book.review, changed = new Map(), go = button('Save the links', () => work(go, setupSaid, 'review-save', { links: JSON.stringify([...changed]) }, answer), { class: 'primary', disabled: true, 'data-write': '' });
      const choose = x => { const s = reviewPick(x.kind, x.fixed || !admin()); s.dataset.write = ''; s.setAttribute('aria-label', 'Review comment of ' + x.text); s.onchange = () => { s.value === x.kind ? changed.delete(x.text) : changed.set(x.text, s.value); go.disabled = !changed.size; go.textContent = changed.size ? `Save ${some(changed.size, 'link')}` : 'Save the links'; }; return s; };
      const LINK = { 'Not linked': 'Not linked, so it counts as Under review' }, how = x => LINK[x.link] || x.link;
      const lost = x => x.how === 'carried' && !x.fixed ? 'On open lines, not in the list' : '';
      const block = ([key, text]) => {
        const all = r.rows.filter(x => x.kind === key), mine = all.filter(x => !x.fixed), rules = r.starts.filter(x => x.kind === key), lines = all.reduce((n, x) => n + x.lines, 0) + (key === 'UNDER' ? r.blank : 0);
        const row = x => node('tr', {}, node('td', { text: x.text }), node('td', {}, node('small', { text: [how(x), lost(x)].filter(Boolean).join('. ') })), node('td', { class: 'num', text: count(x.lines) }), node('td', {}, choose(x)));
        return node('details', { class: 'review-block', open: mine.length > 0 || rules.length > 0 }, node('summary', {}, node('strong', { text }), node('span', { text: some(lines, 'open line') })),
          mine.length || key === 'UNDER' && r.blank ? node('div', { class: 'table-wrap' }, node('table', { class: 'keep review-table' }, node('thead', {}, node('tr', {}, ...['Final remark', 'Why it belongs here', 'Open lines', 'Review comment'].map((h, i) => node('th', { scope: 'col', class: i === 2 ? 'num' : null, text: h })))), node('tbody', {}, ...mine.map(row),
            key === 'UNDER' && r.blank ? node('tr', {}, node('td', {}, node('em', { text: 'No final remark' })), node('td', {}, node('small', { text: 'Lines without one are always Under review' })), node('td', { class: 'num', text: count(r.blank) }), node('td')) : null))) : node('p', { class: 'sub', text: rules.length ? 'No listed final remark is linked to it by itself.' : 'Only lines whose final remark is this text. No other final remark is linked to it.' }),
          ...rules.map(x => node('p', { class: 'review-rule' }, 'Every text that starts with ', node('b', { text: x.text.slice(0, -1).trim() }), `, for example ${x.text.replace('%', 'Nov')}: ${some(x.lines, 'open line')}. `, admin() ? button('Take away', e => work(e.currentTarget, setupSaid, 'review-save', { links: JSON.stringify([[x.text, '']]) }, answer), { 'data-write': '' }) : null)));
      };
      const start = input('start', { required: true, maxlength: '190', placeholder: 'e.g. Reviewed and cleared in' }), to = reviewPick('NEXT'), add = node('button', { text: 'Add the link', class: 'primary' });
      const form = node('form', { class: 'panel', 'data-write': '', onsubmit: e => { e.preventDefault(); work(add, setupSaid, 'review-save', { links: JSON.stringify([[start.value.trim().replace(/%*$/, '') + ' %', to.value]]) }, answer); } }, node('h2', { text: 'Link all final remarks that start alike' }), node('p', { class: 'sub', text: 'For remarks with a month or a name at the end. Such a text can be written on a line without adding each one to the list.' }), node('div', { class: 'forms' }, field('Final remarks that start with', start), field('Review comment', to), add));
      return [node('p', { class: 'sub', text: 'Every open line has one of five review comments. Nobody types it: it follows from the final remark, as linked here. It is shown in the Exception Pool, in Manual Reco and on the Dashboard, and never in a download.' }), ...r.kinds.map(block),
        admin() ? node('div', { class: 'pager' }, go) : null, r.gone.length && admin() ? node('p', { class: 'sub' }, 'Taken away: ', ...r.gone.map(t => button(`Put back "${t}"`, e => work(e.currentTarget, setupSaid, 'review-save', { links: JSON.stringify([[t, 'NEXT']]) }, answer)))) : null, admin() ? form : null];
    },
    /* What an administrator switches on or off for everyone. */
    async options() {
      const r = await route('switch-list', {}), set = name => e => work(e.currentTarget, setupSaid, 'switch-save', { name, active: r.on[name] ? '0' : '1' }, () => { setupTabs.open('options'); setupSaid.textContent = 'Saved. It counts for everyone from now on.'; });
      const card = (name, title, text, ...more) => node('section', { class: 'panel switch-card', 'data-on': r.on[name] ? '1' : '0' }, node('div', { class: 'switch-head' }, node('h2', { text: title }), node('span', { class: 'chip', 'data-tone': r.on[name] ? 'good' : null, text: r.on[name] ? '✓ On' : 'Off' }), admin() ? button(r.on[name] ? 'Switch off' : 'Switch on', set(name), { 'data-write': '' }) : null), ...text.map(t => node('p', { class: 'sub', text: t })), ...more);
      const linked = check('linked', 'A linked ticket in the next month counts as a next month tag too', r.on['auto-remarks-linked'], 'Otherwise only the document itself counts'); linked.querySelector('input').onchange = set('auto-remarks-linked'); linked.querySelector('input').disabled = !admin(); linked.dataset.write = '';
      return [card('auto-remarks', 'Final remarks from the next month tag', ['After every next month tagging, lines that say they are accounted in the subsequent month but have no next month tag become "Under review". Lines of the current month with the tag get "Refunds-Credit note accounted in subsequent month" when they are a Refund and "Sales-Invoice accounted in subsequent month" otherwise, unless the document has an open line in an earlier month.', 'Another final remark that somebody wrote stays, and lines in an entry are left alone. While this is off, the same can be checked and saved by hand under Computations.'], linked,
          r.last.length ? node('details', {}, node('summary', { text: 'Last runs' }), table(['Subnominal', 'Month', 'To Under review', 'To Sales-Invoice', 'To Refunds-Credit note', 'By', 'On (UTC)'], r.last)) : null),
        card('shared-tags', 'Tags shared with other subnominals', ['When a document is open in several subnominals, a person can tell the others what is done about it, for example that the entry is taken. The others see it in a column of its own in the Exception Pool, as information.', 'Switched off, nothing is shown and nothing can be shared. The tags that are there come back when it is switched on again.']),
        r.history.length ? node('details', {}, node('summary', { text: 'Who switched what' }), table(['Option', 'Set to', 'By', 'On (UTC)'], r.history.map(h => [h[0], h[1], window.person(h[2]), h[3]]))) : null];
    },
    accounts() {
      const rows = book.accounts.map(a => [a.name, a.nominal || '', a.sub, a.centre, a.text, a.single && a.kind !== 'own' ? 'One line' : 'A line per document', a.used, a.active ? 'In use' : 'Not in use']), by = new Map(rows.map((r, i) => [r, book.accounts[i]]));
      const widths = { Account: 118, Nominal: 84, Subnominal: 104, 'Cost centre': 94, 'In the entry': 128, Lines: 62, State: 92 }, grid = table(['Account', 'Nominal', 'Subnominal', 'Cost centre', 'Description', 'In the entry', 'Lines', 'State'], rows, admin() ? { widths, actions: row => { const a = by.get(row); return [button('Change', () => accountForm(a)), a.fixed || a.used ? null : button('Remove', e => work(e.currentTarget, setupSaid, 'account-remove', { key: a.key }, answer))]; }, actionsWidth: 170 } : { widths });
      const bare = book.accounts.filter(a => a.active && !a.nominal.trim()).map(a => a.name);
      return [bare.length ? node('p', { class: 'confirm', text: `${bare.join(', ')} ${bare.length === 1 ? 'has' : 'have'} no nominal yet. Lines can be given ${bare.length === 1 ? 'it' : 'them'}, but the entry can be generated only after an administrator enters ${bare.length === 1 ? 'it' : 'them'}.` }) : null, grid,
        admin() ? node('div', { class: 'pager' }, button('Add an account', () => accountForm(null), { class: 'primary' })) : null,
        node('details', {}, node('summary', { text: 'Variables for codes, descriptions and comments' }), table(['Variable', 'Stands for'], book.variables.map(([k, v]) => [`<${k}>`, v])))];
    },
    remarks() {
      const of = new Map(book.review.rows.map(r => [r.text, r])), said = text => KIND(of.get(text)?.kind);
      const rows = book.remarks.map(r => [r.place, r.text, said(r.text), r.key === 'READY' ? 'Set when a line gets an account' : r.key === 'WAITING' ? 'Set when an entry is generated' : r.key === 'CLEARED' ? 'Set when the posting clears the line' : '', r.active ? 'In use' : 'Not in use']), by = new Map(rows.map((r, i) => [r, book.remarks[i]]));
      const edit = r => { const text = input('text', { required: true, maxlength: '200' }), place = input('place', { inputmode: 'numeric', maxlength: '3', placeholder: 'Last' }); text.value = r?.text || ''; place.value = r?.place ?? ''; text.readOnly = !!of.get(r?.text)?.fixed;
        ask(r ? 'Change the final remark' : 'New final remark', r ? '' : 'It is offered in every drop-down of final remarks: on the line, in the Excel lists and in the entry generator.', [field('Final remark', text), node('div', { class: 'forms' }, field('Review comment it belongs to', reviewPick(r ? of.get(r.text)?.kind : 'UNDER', of.get(r?.text)?.fixed)), field('Position in the list', place)), ...(r ? [check('rename', 'Also change the open lines that carry the old text', true)] : []), ...(r?.fixed ? [] : [check('active', 'In use', r ? r.active : true)])],
          r ? 'Save the final remark' : 'Add the final remark', q => ['remark-save', { key: r?.key || '', ...q, active: r?.fixed ? '1' : q.active || '0' }, answer]); };
      const loose = node('div', { class: 'tick-list wide' }, ...book.unlisted.map(([t, n]) => check(t, t, false, some(n, 'open line'))));
      const add = button('Add the ticked texts to the list', () => work(add, setupSaid, 'remark-add', { texts: JSON.stringify([...loose.querySelectorAll('input:checked')].map(x => x.name)) }, answer));
      return [node('p', { class: 'sub', text: 'These texts can be given to a line as its final remark, and those that start as one of the links under Review comments says. Anything else belongs in the comment or the notes.' }),
        table(['Position', 'Final remark', 'Review comment', 'Set by the app', 'State'], rows, admin() ? { actions: row => { const r = by.get(row); return [button('Change', () => edit(r)), r.fixed ? null : button('Remove', e => work(e.currentTarget, setupSaid, 'remark-remove', { key: r.key }, answer))]; }, actionsWidth: 160 } : {}),
        admin() ? node('div', { class: 'pager' }, button('Add a final remark', () => edit(null), { class: 'primary' })) : null,
        book.unlisted.length ? node('section', { class: 'panel' }, node('h2', { text: 'On open lines, but not in the list' }), node('p', { class: 'sub', text: 'These texts were written before the list was kept. The lines keep them; tick the ones that should be offered from now on.' }), loose, admin() ? node('div', { class: 'pager' }, add) : null) : null];
    },
    subs() {
      const text = node('textarea', { rows: '4', spellcheck: 'false', 'aria-label': 'Subnominals to add', placeholder: 'M164 Refunds\nM200 Cargo' }), add = button('Add them', () => work([add, from], setupSaid, 'sub-add', { text: text.value }, answer), { class: 'primary' }), from = button('Take them from the loaded OF files', () => work([add, from], setupSaid, 'sub-from-of', {}, answer));
      return [node('p', { class: 'sub', text: 'An amount can be transferred to any of these subnominals, also when this app does not work on it or it is inactive. A name is optional.' }),
        ...(admin() ? [node('section', { class: 'panel' }, node('h2', { text: 'Add subnominals' }), text, node('div', { class: 'pager' }, add, from))] : []),
        table(['Subnominal', 'Name', 'In this app'], book.subs.map(([s, n, here]) => [s, n, here ? 'Yes' : 'No']), admin() ? { actions: row => [row[2] === 'No' ? button('Remove', e => work(e.currentTarget, setupSaid, 'sub-remove', { code: row[0] }, answer)) : null], actionsWidth: 120 } : {})];
    },
    file() {
      const rows = node('tbody'), vars = variables([...book.columns, ...book.variables], () => [...rows.querySelectorAll('[data-value]')].slice(-1));
      const add = (heading = '', value = '') => {
        const h = input('heading', { maxlength: '60', 'aria-label': 'Heading' }), v = vars.watch(input('value', { maxlength: '200', spellcheck: 'false', 'aria-label': 'What the column holds', 'data-value': '' })); h.value = heading; v.value = value;
        const move = up => () => { const other = up ? tr.previousElementSibling : tr.nextElementSibling; if (other) up ? other.before(tr) : other.after(tr); };
        const tr = node('tr', {}, node('td', {}, h), node('td', {}, v), ...(admin() ? [node('td', { class: 'row-actions' }, button('↑', move(true), { 'aria-label': 'Move up' }), button('↓', move(false), { 'aria-label': 'Move down' }), button('×', () => tr.remove(), { 'aria-label': 'Remove this column' }))] : []));
        if (!admin()) h.readOnly = v.readOnly = true;
        rows.append(tr); return h;
      };
      for (const [h, v] of book.layout) add(h, v);
      const keep = list => work([save, standard], setupSaid, 'layout-save', { columns: JSON.stringify(list) }, answer);
      const save = button('Save the columns', () => keep([...rows.rows].map(tr => [...tr.querySelectorAll('input')].map(x => x.value))), { class: 'primary' }), standard = button('Put the standard columns back', () => keep([]), { disabled: book.standard });
      return [node('p', { class: 'sub', text: 'The Excel file of an entry has these columns, in this order. Set the headings the OF upload needs, and what each column holds: a fixed text, one of the variables, or both.' }),
        node('div', { class: 'table-wrap' }, node('table', { class: 'keep split-table layout-table' }, node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'Heading' }), node('th', { scope: 'col', text: 'Holds' }), admin() ? node('th', { scope: 'col', 'aria-label': 'Order' }) : null)), rows)),
        ...(admin() ? [vars.box, node('div', { class: 'pager' }, button('Add a column', () => add().focus()), save, standard)] : []),
        node('details', {}, node('summary', { text: 'What the variables stand for' }), table(['Variable', 'Stands for'], [...book.columns, ...book.variables].map(([k, v]) => [`<${k}>`, v])))];
    },
    history: () => [table(['When (UTC)', 'What', 'Change', 'By'], book.history, { widths: { 'When (UTC)': 150, What: 220, By: 190 } })],
  };
  const setupTabs = tabs([['accounts', 'Accounts'], ['remarks', 'Final remarks'], ['review', 'Review comments'], ['subs', 'Subnominals'], ['file', 'Entry file'], ['options', 'Options'], ['history', 'Changes']], key => { setupTab = key; setupSaid.textContent = ''; const view = sheets[key](); if (view.then) { setupView.replaceChildren(); view.then(x => { if (setupTab === key) setupView.replaceChildren(...x.filter(Boolean)); }, e => { setupSaid.textContent = e.message; }); } else setupView.replaceChildren(...view.filter(Boolean)); });
  setup.append(setupNote, setupTabs.bar, setupSaid, setupView);
  async function openAccounts() { try { await load(); setupNote.textContent = admin() ? '' : 'Only an administrator can change these lists.'; await refresh(); } catch (e) { setupSaid.textContent = e.message; } }

  /* ---- reports saved as on a date ---- */
  const datedSaid = line(), datedView = node('div'), today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
  let copies = null;
  async function listDated(said = '') {
    const day = input('day', { type: 'date', required: true, max: today() }), go = node('button', { class: 'primary', text: 'Save the report' }), status = line(); day.value = today();
    const form = node('form', { 'data-part': 'reports.keep', onsubmit: e => { e.preventDefault(); work(go, status, 'dated-save', formValues(form), r => listDated(`${r.id} saved: ${some(r.lines, 'open line')} of AED ${amount(r.aed)}, ${window.ui.size(r.bytes)}.`)); } },
      node('div', { class: 'forms' }, field('As on', day), field('Title', input('title', { maxlength: '80', placeholder: 'e.g. November close' })), field('Subnominal', input('sub', { list: 'sub-codes', placeholder: 'All subnominals' })), field('Note', input('note', { maxlength: '500', placeholder: 'Optional' }))),
      node('div', { class: 'forms' }, field('Ageing buckets', options(node('select', { name: 'age_mode' }), [['standard', 'Standard: 0–3, 3–6, 6–12, 12+'], ['detailed', 'Detailed: 0–1, 1–2, 2–3, then standard']])), field('Ageing status', options(node('select', { name: 'age_status' }), [['calendar', 'Calendar ageing'], ['next-month', 'Use Next month for tagged lines']])), go), status);
    try {
      if (!me.level) await load();
      copies = await route('dated-list', {}); datedSaid.textContent = said;
      const [heads, rows] = cut(copies, ['Copy', 'As on', 'Title', 'Subnominal', 'Open lines', 'Open AED', 'Saved', 'By']);
      const names = rows.map(r => [r[0], `${r[0]}: ${r[1]}, ${r[2]}`]), then = options(node('select', {}), names, names[1]?.[0] || names[0]?.[0]), now = options(node('select', {}), [['now', 'The Exception Pool of today'], ...names]), compare = button('Compare', () => work(compare, datedSaid, 'dated-compare', { then: then.value, now: now.value }, drawCompared), { class: 'primary' });
      datedView.replaceChildren(!writes() ? node('p', { class: 'sub', text: rows.length ? 'Viewer access is read-only: saved reports can be opened, compared and saved to Excel.' : 'No report is saved yet.' }) : node('section', { class: 'panel' }, node('h2', { text: 'Save the report of today' }), node('p', { class: 'sub', text: 'Keeps the reconciliation summary, the ageing, the monthly totals by final remarks and every open line with its final remarks, comment, notes and account, as they are now. The date is the one the ageing is counted to.' }), form),
        ...(rows.length ? [node('h2', { text: `Saved reports (${window.ui.size(copies.bytes)})` }), table(heads, rows, { actions: row => [button('Open', () => openDated(row[0])), button('Excel', e => work(e.currentTarget, datedSaid, 'dated-export', { id: row[0] }, saved(datedSaid)), { 'data-part': 'reports.export files.save' }),
          admin() ? button('Remove', () => ask(`Remove ${row[0]}`, `${row[2]}, as on ${row[1]}. The report and its lines are deleted; that it existed, and your reason, stay on record.`, [reason()], 'Remove the report', q => ['dated-remove', { id: row[0], ...q }, () => listDated(`${row[0]} removed.`)], true)) : null], actionsWidth: 200, widths: { Copy: 78, 'As on': 98, Subnominal: 98, 'Open lines': 90, 'Open AED': 122 } }),
          node('section', { class: 'panel' }, node('h2', { text: 'What changed since' }), node('p', { class: 'sub', text: 'Compares two saved reports, or one with the pool of today: new lines, cleared lines with their offset, and lines with another amount, final remark, comment or account.' }), node('div', { class: 'forms' }, field('Earlier report', then), field('Compared with', now), compare))] : []));
    } catch (e) { datedSaid.textContent = e.message; }
  }
  const back = () => node('div', { class: 'pager' }, button('Back to the saved reports', () => listDated(), { class: 'back' }));
  async function openDated(id) {
    const rows = node('div'), info = node('p', { class: 'sub' }), title = node('h2'), about = node('p'), turn = pager(at => linesOf(at)), filter = node('form', { onsubmit: e => { e.preventDefault(); linesOf(0); } });
    filter.append(node('div', { class: 'filters' }, field('Subnominal', input('sub', { placeholder: 'All subnominals' })), field('Document or invoice', input('doc', { placeholder: 'Whole number, or part with %' })), field('Final remarks', input('remark', { placeholder: 'All final remarks', list: 'dated-remarks' })), node('button', { text: 'Show' })), node('datalist', { id: 'dated-remarks' }));
    const facts = r => { title.textContent = `${r.title}, as on ${r.day}`; about.textContent = `${r.id}: ${some(r.lines, 'open line')} of AED ${amount(r.aed)}, ${r.sub || 'all subnominals'}. Saved on ${r.at.slice(0, 10)} by ${window.person(r.actor)}.` + (r.note ? ' ' + r.note : ''); };
    async function linesOf(at) {
      datedSaid.textContent = '';
      try { const r = await route('dated-read', { id, view: 'lines', ...formValues(filter), page: at, size: pageSize }); facts(r); turn.show(r); info.textContent = `${some(r.total, 'line')}, AED ${amount(r.shown_aed)}`; rows.replaceChildren(table(r.headers, r.rows, { ...doc360, primary: ['Subnominal', 'Period', 'Document', 'Ageing bucket', 'Accounted AED', 'Final remarks', 'Account', 'Line ID'], widths: { 'Line ID': 104, Subnominal: 98, Period: 82, Document: 122, 'Ageing bucket': 116, 'Accounted AED': 116 }, links: { Entry: showEntry } })); } catch (e) { datedSaid.textContent = e.message; }
    }
    const views = tabs([['summary', 'Summary'], ['ageing', 'Ageing'], ['remarks', 'Monthly by Final remarks'], ['lines', 'Lines']], async key => {
      filter.hidden = turn.box.hidden = info.hidden = key !== 'lines'; rows.replaceChildren(); datedSaid.textContent = '';
      if (key === 'lines') return linesOf(0);
      try { const r = await route('dated-read', { id, view: key }); facts(r); rows.replaceChildren(table(r.headers, r.rows)); if (key === 'remarks') filter.querySelector('datalist').replaceChildren(...[...new Set(r.rows.map(x => x[r.headers.indexOf('Final remarks')]))].map(t => new Option(t))); } catch (e) { datedSaid.textContent = e.message; }
    });
    const xlsx = button('Save it to Excel', () => work(xlsx, datedSaid, 'dated-export', { id }, saved(datedSaid)), { class: 'primary', 'data-part': 'reports.export files.save' });
    datedView.replaceChildren(back(), node('section', { class: 'panel' }, node('div', { class: 'd360-title' }, node('div', {}, title, about), node('div', { class: 'pager' }, xlsx))), views.bar, filter, info, turn.box, rows); await views.open('summary');
  }
  function drawCompared(r) {
    const grid = node('div'), turn = pager(at => changes(kind, at)), xlsx = button('Save the comparison to Excel', () => work(xlsx, datedSaid, 'dated-changes-export', {}, saved(datedSaid)), { class: 'primary', 'data-part': 'reports.export files.save' });
    let kind = 'new';
    async function changes(key, at) { kind = key; try { const d = await route('dated-changes', { kind, page: at, size: pageSize }); turn.show(d); grid.replaceChildren(table(d.headers, d.rows, { ...doc360, primary: d.headers.filter(h => !/^(notes|comment|invoice)/i.test(h)), widths: { 'Line ID': 104, Subnominal: 98, Period: 82, Document: 122 } })); } catch (e) { datedSaid.textContent = e.message; } }
    const kinds = tabs([['new', `New lines (${count(r.count.new)})`], ['cleared', `Cleared lines (${count(r.count.cleared)})`], ['changed', `Changed lines (${count(r.count.changed)})`]], key => changes(key, 0)), name = s => s.id === 'now' ? 'the Exception Pool of today' : `${s.title} (${s.id}, ${s.day})`;
    datedView.replaceChildren(back(), node('section', { class: 'panel' }, node('div', { class: 'd360-title' }, node('div', {}, node('h2', { text: 'What changed' }), node('p', { text: `From ${name(r.then)} to ${name(r.now)}${r.sub ? ', ' + r.sub : ''}.` })), node('div', { class: 'pager' }, xlsx)),
      table(r.headers, r.rows, { primary: r.headers })), node('h2', { text: 'By final remarks' }), table(r.remark_headers, r.remark_rows), node('h2', { text: 'The lines' }), kinds.bar, turn.box, grid);
    kinds.open('new');
  }
  el('dated-box').append(datedSaid, datedView);
  for (const b of document.querySelectorAll('[data-report-open=dated]')) b.addEventListener('click', async () => { await load(); listDated(); });

  /* ---- the limit for a difference with OF (Settings) ---- */
  const limitForm = el('gap-limit-form'), limitSaid = el('gap-limit-status');
  const drawLimit = r => { limitForm.elements.maximum.value = r.maximum; el('gap-limit-history').replaceChildren(table(['Largest difference AED', 'Account', 'When (UTC)', 'Reason'], r.history)); };
  window.gapLimit = async () => { try { drawLimit(await route('gap-limit', {})); } catch (e) { limitSaid.textContent = e.message; } };
  limitForm.onsubmit = e => { e.preventDefault(); work(limitForm.querySelector('button'), limitSaid, 'gap-limit-save', formValues(limitForm), r => { limitForm.elements.reason.value = ''; drawLimit(r); limitSaid.textContent = `Differences up to AED ${amount(r.maximum)} are accepted from now on.`; }); };

  /* ---- what waits for somebody (Overview) ---- */
  window.homeTodo = r => {
    const box = el('home-todo'), rows = [], show = (key, sub = '') => { entryTab = key; if (key === 'list') { which.value = 'open'; listFilter.elements.sub.value = sub; } else { inShow.value = 'new'; inFilter.elements.sub.value = sub; } navigate('entries'); };
    const add = (n, text, label, run, tone) => { if (n) rows.push(node('li', { 'data-tone': tone || null }, node('span', { text }), button(label, run))); };
    const one = (ids, text, label, tone) => add(ids.length, text, label, () => ids.length === 1 ? showEntry(ids[0]) : show('list'), tone);
    one(r.found, `${some(r.found.length, 'entry has its', 'entries have their')} posting in the pool and can be cleared.`, 'Clear', 'good');
    one(r.differs, `${some(r.differs.length, 'entry was', 'entries were')} posted in OF with other amounts.`, 'Compare', 'bad');
    one(r.late, `${some(r.late.length, 'entry is', 'entries are')} not found in OF, though the month is released.`, 'Check', 'bad');
    one(r.reference, `${some(r.reference.length, 'entry has', 'entries have')} no OF reference yet.`, 'Enter');
    add(r.allocate, `${some(r.allocate, 'transfer')} of other subnominals ${r.allocate === 1 ? 'waits' : 'wait'} for your lines: ${r.allocate_some.slice(0, 3).map(([id, from, to]) => `${from} to ${to} (${id})`).join(', ')}${r.allocate_some.length > 3 ? ' …' : ''}`, 'Choose the lines', () => window.showAllocation('todo'));
    add(r.arrived, `${some(r.arrived, 'transfer has', 'transfers have')} the posting in the pool, and the lines kept for ${r.arrived === 1 ? 'it' : 'them'} can be cleared.`, 'Clear', () => window.showAllocation('kept'), 'good');
    add(r.new, `${some(r.new, 'transfer', 'transfers')} from other subnominals ${r.new === 1 ? 'is' : 'are'} new: ${r.new_rows.map(x => `${x[1]} to ${x[2]} (${x[0]})`).slice(0, 3).join(', ')}${r.new > 3 ? ' …' : ''}`, 'See', () => show('in'));
    for (const [sub, n, from] of (r.tags || []).slice(0, 4)) add(1, `${sub}: ${some(n, 'document has', 'documents have')} a new tag from ${from.split(',').join(', ')}.`, 'See', () => window.openShared(sub));
    const few = (list, draw) => { list.slice(0, 4).forEach(draw); if (list.length > 4) add(1, `${some(list.length - 4, 'more subnominal')} like this.`, 'See', () => navigate(list === r.gaps ? 'pool-gap' : 'pool-tags')); };
    few(r.gaps, ([sub, aed]) => add(1, `${sub}: OF and the open pool differ by AED ${amount(aed)}.`, 'See why', () => window.openGap(sub), 'bad'));
    few(r.ready, ([sub, n, given]) => given ? add(1, `${sub}: ${some(given, 'reviewed line is', 'reviewed lines are')} ready for an entry${n > given ? `, ${count(n - given)} still without an account` : ''}.`, 'Preview the entry', () => newEntry(sub)) : add(1, `${sub}: ${some(n, 'reviewed line has', 'reviewed lines have')} no account yet.`, 'Give one', () => load().then(() => { ticks.clear(); every = null; openLines({ sub, remark: lists.ready, account: 'NONE' }); })));
    onMenu(r); box.replaceChildren(node('ul', { class: 'todo' }, ...rows)); window.todoCount();
  };

  /* ---- opening the screens ---- */
  const others = window.toolOpen, shell = window.shellOpen;
  window.toolOpen = id => {
    others(id);
    if (id === 'pool-tags') openTags();
    if (id === 'pool-notes') load().then(() => remarkPick(commonRemark, commonRemark.value, 'Leave as it is'), () => {});
    if (id === 'pool-gap') { const sub = gapWanted || poolForm.sub.value.trim(); gapWanted = ''; sub ? gapOpen(sub) : gapList(); }
  };
  window.shellOpen = id => {
    shell(id);
    if (id === 'pool') load().then(poolPicks, () => {});
    if (id === 'entries') { const f = listFilter.elements, sub = poolForm.sub.value.trim().toUpperCase(); if (!newForm.elements.sub.value) newForm.elements.sub.value = sub; if (!f.sub.value && !inFilter.elements.sub.value) f.sub.value = ''; openEntries(); }
    if (id === 'accounts') openAccounts();
    if (id === 'limits') window.gapLimit();
  };
  Object.assign(window.kit, { ask, tabs, check, reason, pager });  // for values_ui.js and admin_ui.js
})();
