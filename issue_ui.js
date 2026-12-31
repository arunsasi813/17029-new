/* Issue groups (issue_groups.py): the groups in a list, and everything about the one that is chosen beside it, and what other screens show of
   them; attachments (attachments.py): the box with the files of a group, a line or a document, wherever it stands. appearance.py adds this file
   after note_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work, saved, ask, check, pager, doc360 } = window.kit;
  const { moveChart, countUp } = window.charts;
  const root = document.documentElement, viewer = () => window.rights?.level === 'viewer', admin = () => window.rights?.level === 'admin', me = () => window.rights?.account || '';
  const edits = () => !viewer() && window.may('issues.edit') && !root.dataset.year, attaches = () => !viewer() && window.may('attach.add') && !root.dataset.year;
  const fileSize = n => n < 1e3 ? `${count(n)} bytes` : n < 1e6 ? `${(n / 1e3).toFixed(0)} KB` : `${(n / 1e6).toFixed(1)} MB`, same = (a, b) => String(a).toLowerCase() === String(b).toLowerCase();
  const byWhom = (by, at) => `${window.person(by)}, ${when(at)}`;

  /* ---- 1. the box with files ---- */
  const KIND = { pdf: 'PDF', msg: 'Mail', eml: 'Mail', xlsx: 'Excel', xls: 'Excel', xlsm: 'Excel', csv: 'CSV', doc: 'Word', docx: 'Word', ppt: 'Slides', pptx: 'Slides', png: 'Picture', jpg: 'Picture', jpeg: 'Picture', gif: 'Picture', bmp: 'Picture', tif: 'Picture', tiff: 'Picture', webp: 'Picture', heic: 'Picture', zip: 'Archive', '7z': 'Archive', rar: 'Archive', txt: 'Text' };
  const kindOf = name => { const end = name.includes('.') ? name.split('.').pop().toLowerCase() : ''; return KIND[end] || end.slice(0, 5).toUpperCase() || 'File'; };
  /* kind: group, line or doc. rows: its files, when they are known already. changed: called with the files after one came or went. */
  function clips(kind, key, { rows = null, changed = null, empty = 'No file is attached yet.', fixed = false } = {}) {
    const said = line(), list = node('ul', { class: 'clips' }), note = input('note', { maxlength: '300', placeholder: 'What it is about (optional)', 'aria-label': 'What the file is about' });
    const add = button('Attach files', () => work(add, said, 'attach-add', { kind, key, note: note.value }, done), { class: 'primary' });
    const box = node('div', { class: fixed ? 'clip-list' : 'clip-box' }, list, attaches() && !fixed ? node('div', { class: 'clip-add' }, add, note, node('span', { class: 'sub', text: 'or drop files here, or paste a screenshot with Ctrl V' })) : null, said);
    const done = r => { if (!r) return; note.value = ''; draw(r.rows); said.textContent = (r.added ? `${some(r.added, 'file')} attached.` : '') + (r.same?.length ? ` ${r.same.join(', ')} ${r.same.length === 1 ? 'is' : 'are'} attached already.` : ''); changed?.(r.rows); };
    function draw(rows) {
      list.replaceChildren(...rows.map(x => {
        const open = button(x.name, () => work(open, said, 'attach-open', { id: x.id }, () => { said.textContent = `${x.name} is opened as a copy. What you change in it is not kept here.`; }), { class: 'link-button', title: 'Open a copy' });
        const save = button('Save a copy', () => work(save, said, 'attach-save', { id: x.id }, r => r && saved(said)(r)));
        const out = !x.about && attaches() && (admin() || same(x.by, me())) ? button('Take out', () => { if (out.dataset.sure) { void work(out, said, 'attach-remove', { id: x.id }, r => { draw(r.rows); said.textContent = `${r.name} is taken out.`; changed?.(r.rows); }); return; } out.dataset.sure = '1'; out.textContent = 'Take it out?'; setTimeout(() => { delete out.dataset.sure; out.textContent = 'Take out'; }, 4000); }) : null;
        return node('li', {}, node('span', { class: 'clip-kind', text: kindOf(x.name) }), node('div', {}, open, node('small', { text: [fileSize(x.bytes), byWhom(x.by, x.at), x.about].filter(Boolean).join(' · ') }), x.note ? node('p', { text: x.note }) : null), node('div', { class: 'clip-do' }, save, out));
      }), ...(rows.length ? [] : [node('li', { class: 'none', text: empty })]));
    }
    async function take(files) {
      const all = [...files]; if (!all.length || !attaches() || fixed) return; let last = null, n = 0; const twice = [];
      for (const f of all) {
        if (f.size > 40 * 1024 * 1024) { said.textContent = `${f.name} is larger than 40 MB. Use "Attach files" for it.`; return; }
        said.textContent = `Attaching ${f.name}…`;
        try {
          const data = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(Error(`${f.name} cannot be read.`)); r.readAsDataURL(f); });
          const now = new Date(), stamp = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${String(now.getHours()).padStart(2, '0')}.${String(now.getMinutes()).padStart(2, '0')}.${String(now.getSeconds()).padStart(2, '0')}`;
          const r = await route('attach-paste', { kind, key, name: f.name && f.name !== 'image.png' ? f.name : `Screenshot ${stamp}.png`, data: /^data:[^,]*;base64,/.test(data) ? data : data.replace(/^data:([^,]*),/, 'data:$1;base64,'), note: note.value });
          last = r; n += r.added; twice.push(...r.same);
        } catch (e) { said.textContent = e.message; if (last) { draw(last.rows); changed?.(last.rows); } return; }
      }
      done({ rows: last.rows, added: n, same: twice });
    }
    box.addEventListener('dragover', e => { if (attaches() && !fixed && e.dataTransfer?.types.includes('Files')) { e.preventDefault(); box.dataset.over = '1'; } });
    box.addEventListener('dragleave', e => { if (!box.contains(e.relatedTarget)) delete box.dataset.over; });
    box.addEventListener('drop', e => { delete box.dataset.over; if (!e.dataTransfer?.files.length) return; e.preventDefault(); void take(e.dataTransfer.files); });
    box.take = take; box.setAttribute('data-clips', kind); if (rows) draw(rows); else route('attach-list', { kind, key }).then(r => draw(r.rows), e => { said.textContent = e.message; });
    return box;
  }
  /* A picture that is pasted goes to the box on the screen, not when somebody pastes text into a field. */
  document.addEventListener('paste', e => {
    const files = [...(e.clipboardData?.files || [])]; if (!files.length || e.clipboardData.getData('text/plain')) return;
    const at = [...document.querySelectorAll('dialog[open] .clip-box,.page:not([hidden]) .clip-box')].filter(x => x.offsetParent), box = at.find(x => x.closest('dialog')) || at.find(x => x.contains(document.activeElement)) || at[0];
    if (box) { e.preventDefault(); void box.take(files); }
  });
  function dialog(title, note, ...kids) {
    const box = node('dialog', { class: 'form-dialog clip-dialog', 'aria-label': title, onclose: () => box.remove() }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: title }), note ? node('p', { text: note }) : null)), node('div', { class: 'dialog-body' }, ...kids), node('div', { class: 'dialog-foot' }, button('Close', () => box.close(), { class: 'primary' })));
    document.body.append(box); box.showModal(); return box;
  }
  const poolAgain = () => { if (!el('page-pool').hidden) void loadLocal('pool', localPages.pool); };
  /* The files of one line, and of its document. */
  window.lineFiles = (uid, doc = '') => {
    let went = false; const changed = () => { went = true; };
    const box = dialog(`Files of line ${uid}`, doc ? `Document ${doc}. A file of the document is seen on all its lines, in every subnominal.` : '', node('section', {}, node('h3', { text: 'This line' }), clips('line', uid, { changed })), ...(doc ? [node('section', {}, node('h3', { text: `Document ${doc}` }), clips('doc', doc, { changed }))] : []));
    box.addEventListener('close', () => { if (went) poolAgain(); });
  };

  /* ---- 2. adding to a group, from any screen ---- */
  const chipOf = (id, title, state, about = '') => button(title ? `${id} ${title}` : id, () => window.openIssue(id), { class: 'issue-chip', 'data-state': state || null, title: `Open ${id}${about ? ` ${about}` : ''}${state === 'closed' ? ', which is closed' : ''}` });
  /* what: {uids} or {text}, name: how it is called. done: called when it is added. whole: the choice of documents in place of lines is offered. */
  async function addTo(what, name, { whole = true, done = null } = {}) {
    let groups; try { groups = await route('issue-names', {}); } catch (e) { window.toast?.(e.message); return; }
    const pick = options(node('select', { name: 'group' }), [['', 'A new group'], ...groups.map(([id, title]) => [id, `${id} ${title}`])], groups[0]?.[0] || ''), title = input('title', { maxlength: '160', placeholder: 'e.g. Refunds posted twice in August' }), fresh = field('Title of the new group', title);
    const seek = input('seek', { type: 'search', placeholder: 'Find a group by its number or title', autocomplete: 'off' }), found = field('Find', seek); found.hidden = groups.length < 12;
    seek.oninput = () => { const t = seek.value.trim().toLowerCase(), keep = pick.value, some_ = groups.filter(([id, n]) => `${id} ${n}`.toLowerCase().includes(t)); options(pick, [['', 'A new group'], ...some_.map(([id, n]) => [id, `${id} ${n}`])], some_.some(g => g[0] === keep) ? keep : some_[0]?.[0] || ''); shape(); };
    const shape = () => { fresh.hidden = !!pick.value; title.required = !pick.value; }; pick.onchange = shape; shape();
    const how = node('div', { class: 'tick-list', role: 'radiogroup', 'aria-label': 'What is linked' }, ...[['0', 'These lines only', 'Followed when they are split or cleared'], ['1', 'Their whole documents', 'Every line of them in all subnominals, also what comes later']].map(([v, text, hint], i) => { const x = node('input', { type: 'radio', name: 'whole', value: v }); x.checked = !i; return node('label', { class: 'inline-switch' }, x, node('span', {}, text, node('small', { text: hint }))); }));
    ask('Add to an issue group', name, [field('Group', pick), found, fresh, ...(whole ? [how] : [])], 'Add', null, null, async x => {
      try {
        const g = x.group ? { id: x.group } : await route('issue-save', { title: x.title }), r = await route('issue-add', { id: g.id, ...what, whole: whole ? x.whole : '0' });
        told(r); if (!el('page-issues').hidden) void load(); poolAgain(); done?.(r);
      } catch (e) { window.toast?.(e.message); }
    });
  }
  const words = r => (r.added ? `${r.said} added to ${r.id} ${r.title}.` : `Nothing new for ${r.id} ${r.title}.`) + (r.already && r.added ? ` ${count(r.already)} ${r.already === 1 ? 'was' : 'were'} in it already.` : r.already ? ' Everything is in it already.' : '') + (r.lost_count ? ` Not found: ${r.lost.slice(0, 5).join(', ')}${r.lost_count > 5 ? ` and ${count(r.lost_count - 5)} more` : ''}.` : '');
  const told = r => window.toast?.(words(r));
  window.issueLines = (uids, name, done) => void addTo({ uids: uids.join(',') }, name, { done });
  window.issueCases = (codes, done) => void addTo({ text: codes.join('\n') }, `${some(codes.length, 'reconciliation')} of the Offset Pool: all lines ${codes.length === 1 ? 'it' : 'they'} cleared.`, { whole: false, done });

  /* ---- 3. what the page of a line and Document 360 say ---- */
  function about(q, host) {
    if (!window.may('issues.view') && !window.may('attach.view')) return;
    const body = node('div'), kind = q.uid ? 'line' : 'doc', key = q.uid || q.doc; host.replaceChildren(body);
    const load_ = () => route('issue-about', q).then(r => {
      const groups = window.may('issues.view') ? node('div', { class: 'about-groups' }, node('h3', { text: 'Issue groups' }), node('div', { class: 'chip-row' }, ...(r.groups.length ? r.groups.map(g => chipOf(...g)) : [node('p', { class: 'sub', text: 'In no group.' })]), edits() ? button('Add to an issue group', () => q.uid ? addTo({ uids: q.uid }, `Line ${q.uid}`, { done: load_ }) : addTo({ text: q.doc }, `Document ${q.doc}: every line of it, in all subnominals, also what comes later.`, { whole: false, done: load_ })) : null)) : null;
      const files = window.may('attach.view') ? node('div', {}, node('h3', { text: 'Files' }), clips(kind, key, { rows: r.files })) : null; body.replaceChildren(...[groups, files].filter(Boolean));
    }, () => { host.replaceChildren(); });
    void load_();
  }
  window.aboutDoc = doc => { const host = node('section', { class: 'panel about-box' }); about({ doc }, host); return host; };
  window.aboutLine = uid => { const host = node('div', { class: 'about-box line-about' }); about({ uid }, host); return host; };

  /* ---- 4. the list of groups ---- */
  let data = null, chosen = '', tab = 'lines', turn = 0, one = null, show = 'all', at = 0, picked = new Map(), saying = true, draft = '';
  const box = el('issues-box'), said = line(), rows = node('div', { class: 'subs-rows' }), detail = node('section', { class: 'subs-detail', 'aria-live': 'polite' }), find = input('find', { type: 'search', placeholder: 'Title, document or Line ID', 'aria-label': 'Find a group', autocomplete: 'off', spellcheck: 'false' });
  const state = options(node('select', { 'aria-label': 'Which groups' }), [['open', 'Open groups'], ['closed', 'Closed groups'], ['all', 'All groups']]), mine = check('mine', 'Only mine'), turnBox = pager(p => void load(p));
  const fresh = button('Open a group', () => edit(null), { class: 'primary' }), xlsx = button('Save the list to Excel', () => work(xlsx, said, 'issue-export', asked(), r => r && saved(said)(r)), { 'data-part': 'issues.export files.save' });
  const asked = () => ({ find: find.value.trim(), state: state.value, mine: mine.querySelector('input').checked ? '1' : '0' });
  box.append(node('div', { class: 'subs issues' }, node('div', { class: 'subs-list' }, fresh, find, node('div', { class: 'issue-which' }, state, mine), rows, turnBox.box, xlsx, said), detail));
  let wait = 0; find.oninput = () => { clearTimeout(wait); wait = setTimeout(() => void load(), 260); }; state.onchange = () => void load(); mine.querySelector('input').onchange = () => void load();
  /* alone: only the list, what is beside it is drawn already. */
  async function load(page = data?.page || 0, alone = false) {
    const mine_ = ++turn;
    try {
      const r = await route('issue-list', { ...asked(), page }); if (mine_ !== turn) return; data = r; said.textContent = '';
      for (const o of state.options) o.textContent = { open: 'Open groups', closed: 'Closed groups', all: 'All groups' }[o.value] + ` (${count(o.value === 'all' ? r.counts.open + r.counts.closed : r.counts[o.value])})`;
      list(); if (alone) return; if (chosen) await read(); else draw();
    } catch (e) { if (mine_ === turn) said.textContent = e.message; }
  }
  function list() {
    const held = rows.contains(document.activeElement) ? document.activeElement.dataset.sub : null;
    rows.replaceChildren(...data.rows.map(x => node('button', { type: 'button', class: 'sub-row', 'data-sub': x[0], 'aria-current': x[0] === chosen ? 'true' : null, onclick: () => open_(x[0]) }, node('i', { 'data-state': x[2].toLowerCase(), title: x[2] }), node('strong', { text: x[1] }), node('b', { text: x[5] ? amount(x[6]) : '' }),
      node('small', { text: [x[0], x[5] ? `${count(x[5])} open` : '', x[7] ? `${count(x[7])} cleared` : '', x[4], x[10] ? some(x[10], 'comment') : '', x[11] ? some(x[11], 'file') : ''].filter(Boolean).join(' · ') }))), ...(data.rows.length ? [] : [node('p', { class: 'sub', text: find.value.trim() ? 'No group fits.' : 'No group here yet.' })]));
    turnBox.show({ page: data.page, total: data.total, rows: data.rows }); turnBox.box.hidden = data.total <= data.size; xlsx.hidden = !data.total; if (held) rows.querySelector(`[data-sub="${held}"]`)?.focus();
  }
  function open_(id, tab_) { if (id !== chosen) { show = 'all'; at = 0; picked = new Map(); draft = ''; tab = 'lines'; one = null; } if (tab_) tab = tab_; chosen = id; list(); void read().then(() => { if (innerWidth < 900 || detail.getBoundingClientRect().top < 0) detail.scrollIntoView({ block: 'start', behavior: 'smooth' }); }); }
  window.openIssue = (id, tab_) => { find.value = ''; state.value = 'all'; chosen = ''; data = data || { rows: [], page: 0, total: 0, size: 1, counts: { open: 0, closed: 0 } }; navigate('issues'); if (!el('page-issues').hidden) open_(id, tab_); };

  /* ---- 5. one group ---- */
  const sideOf = sub => one?.credit.includes(sub) ? 'credit' : 'debit', here = sub => sideOf(sub) === (root.dataset.side || 'debit'), toCase = (code, sub) => here(sub) ? window.openCase(code) : window.openTab(sideOf(sub), { page: 'offsets', case: code });  // the other tab shows the other subnominals
  let reads = 0;
  async function read() {
    const mine_ = ++reads, id = chosen;
    try { const r = await route('issue-read', { id, show, page: at, size: pageSize }); if (mine_ !== reads || id !== chosen) return; one = r; at = r.page; draw(); } catch (e) { if (mine_ === reads) { one = null; detail.replaceChildren(node('p', { text: e.message })); } }
  }
  const again = async () => { await read(); void load(undefined, true); };  // a comment or a file is there at once, and then in the list
  const body = node('div', { class: 'sub-body' }), top = node('div', { class: 'sub-top' }), status = line();
  function draw() {
    if (!one || !chosen) {
      detail.replaceChildren(node('div', { class: 'issue-start' }, node('h2', { text: 'Track one matter in one place' }), node('p', { text: 'When several lines or documents have the same issue, put them in a group. It follows them until they are cleared, in one subnominal or across several, and keeps its comments and files together.' }),
        node('ul', {}, ...['Open a group here, or tick lines in the Exception Pool and choose "Add to an issue group".', 'A line that is split is followed by its parts. A document brings all its lines, also those of later months.', 'Cleared lines stay in the group with their reconciliation. Nothing else in the app changes through a group.'].map(text => node('li', { text }))),
        data?.total ? node('div', { class: 'deck-stats' }, ...[['Groups', count(data.total)], ['Open lines', count(data.open_lines)], ['Open AED', amount(data.open_aed)]].map(([k, v]) => node('div', { class: 'stat' }, node('small', { text: k }), node('b', { text: v })))) : null)); countUp(detail); return;
    }
    const g = one, stat = (name, v, note = '', title = null) => node('div', { class: 'stat', title }, node('small', { text: name }), node('b', { text: v }), node('small', { text: note })), can = edits();
    const tabs = [['lines', `Lines (${count(g.lines)})`], ['moved', 'Movement & ageing'], ['cases', `Offset cases (${count(g.cases.length)})`], ['say', `Comments (${count(g.notes.filter(n => n.kind === 'say').length)})`], ...(window.may('attach.view') ? [['files', `Files (${count(g.files.length + g.line_files.length)})`]] : []), ['links', `Linked (${count(g.links.length)})`]];
    if (!tabs.some(([k]) => k === tab)) tab = 'lines';
    const out = button('Excel', () => work(out, status, 'issue-export', { id: g.id }, r => r && saved(status)(r)), { 'data-part': 'issues.export files.save' });
    const again = g.state === 'closed', close_ = button(again ? 'Open it again' : 'Close the group', () => ask(again ? `Open ${g.id} again` : `Close ${g.id}`, again ? '' : `${g.open ? `${some(g.open, 'line is', 'lines are')} still open. ` : 'Every line is cleared. '}The group keeps everything and can be opened again.`, [field('Comment (optional)', node('textarea', { name: 'text', rows: '3', maxlength: '4000' }))], again ? 'Open it again' : 'Close the group', x => ['issue-state', { id: g.id, state: again ? 'open' : 'closed', text: x.text }, () => load()]));
    top.replaceChildren(node('div', { class: 'sub-title' }, node('h2', { text: g.title }), node('span', { class: 'chip', text: g.id }), node('span', { class: 'chip', 'data-tone': again ? 'good' : 'wait', text: again ? 'Closed' : 'Open' }), g.lock.mode && !again ? node('span', { class: 'chip lock-chip', 'data-tone': 'bad', title: `${g.locks.find(([k]) => k === g.lock.mode)[1]}. By ${byWhom(g.lock.by, g.lock.at)}`, text: g.lock.mode === 'all' ? 'Locked' : 'Locked for the reconciliation' }) : '', node('div', { class: 'pager issue-do' }, ...(can ? [button('Add lines', () => adding(g), { class: 'primary' }), button('Edit', () => edit(g)), works() && !again ? button(g.lock.mode ? 'Change the lock' : 'Lock', () => lock(g)) : null, close_] : []), out)),
      node('p', { class: 'sub issue-who', text: `Opened by ${byWhom(g.by, g.at)}.${g.owner ? ` Owner: ${window.person(g.owner)}.` : ''}${again ? ` Closed by ${byWhom(g.closed_by, g.closed_at)}.` : ''}` }), g.about ? node('p', { class: 'issue-about', text: g.about }) : '',
      node('div', { class: 'deck-stats' }, stat('Open AED', amount(g.open_aed), some(g.open, 'line') + (g.waiting ? `, ${count(g.waiting)} waiting for documents` : '')), stat('Cleared AED', amount(g.cleared_aed), some(g.cleared, 'line')), stat('Documents', count(g.documents), some(g.lines, 'line')), stat('Subnominals', count(g.subs.length), g.subs.slice(0, 4).join(', ') + (g.subs.length > 4 ? ' …' : ''), g.subs.join(', ')), g.oldest ? stat('Oldest open month', month(g.oldest), g.ages.rows.length ? short(oldestAge(g)) : '') : null), status,
      node('div', { class: 'sub-tabs', role: 'tablist' }, ...tabs.map(([k, text]) => button(text, () => { tab = k; draw(); }, { role: 'tab', 'aria-selected': String(k === tab) }))));
    detail.replaceChildren(top, body); countUp(top); ({ lines, moved, cases, say, files, links })[tab](g);
  }
  /* Keep the lines of the group out of the reconciliation; reconcile them among themselves; one text for many of them (issue_work.py). */
  const works = () => edits() && window.may('issues.work');
  function lock(g) {
    const pick = node('div', { class: 'choices' }, ...g.locks.map(([k, text]) => { const x = node('input', { type: 'radio', name: 'mode', value: k }); x.checked = k === g.lock.mode; return node('label', { class: 'inline-switch' }, x, node('span', { text })); }));
    ask(`Lock ${g.id}`, 'It counts for every open line of the group, also those that come later, while the group is open. Lines in an entry are still cleared by its posting.', [pick], 'Save the lock', q => ['issue-lock', { id: g.id, mode: q.mode || '' }, async r => { await read(); status.textContent = `${r.said}.`; }]);
  }
  const several = n => some(n, 'line');
  function write(g, uids) {
    const how = options(node('select', { name: 'how' }), [['replace', 'Replace the text that is there'], ['append', 'Add it after the text'], ['fill', 'Only where there is no text']]), n = uids ? uids.length : g.open;
    ask(uids ? `Text for ${several(n)}` : `Text for all ${several(n)} that are open`, 'Leave a field empty to keep it as it is. Write [CLEAR] to empty it.', [field('Comment', node('textarea', { name: 'comment', rows: '2', maxlength: '2000' })), field('Final remark', input('remarks', { list: 'mi-remarks', maxlength: '200' })), field('Notes', node('textarea', { name: 'notes', rows: '2', maxlength: '2000' })), field('Text that is there', how)], 'Write it', q => ['issue-text', { ...q, id: g.id, ...(uids ? { uids: JSON.stringify(uids) } : { all: '1' }) }, async r => { picked.clear(); await read(); status.textContent = `${several(r.lines)} changed.` + (r.left ? ` ${several(r.left)} had it already or stay as they are.` : ''); }]);
    route('accounts-lists', {}).then(r => el('mi-remarks').replaceChildren(...r.remarks.map(t => new Option(t))), () => { });
  }
  /* The ticked lines as one reconciliation: checked first, then confirmed with a reason. */
  async function offset(g) {
    const uids = [...picked.keys()], subs = new Set([...picked.values()].map(x => x[0])), sub = [...subs][0]; if (subs.size > 1) { status.textContent = 'Lines of different subnominals cannot be offset together. Tick those of one.'; return; }
    const tol = input('tolerance', { inputmode: 'decimal', placeholder: '0.01', maxlength: '20' }), why = input('reason', { required: true, maxlength: '500' }), told = line(); let proof = null;
    const go = node('button', { class: 'primary', text: 'Check' }), form = node('form', { onsubmit: e => {
      e.preventDefault(); const q = { sub, ids: uids.join(','), tolerance: tol.value.trim(), issue: g.id };
      if (!proof) return work(go, told, 'manual-preview', q, r => { if (r.over) return window.limitAsk({ kind: 'manual', sub, ids: JSON.stringify(uids) }, r, told, () => { told.textContent = 'The case is allowed. Check again.'; }); proof = r.proof; tol.readOnly = true; told.textContent = `${several(r.count)}, net difference AED ${amount(r.net)}` + (Number(r.net) ? ': it waits in the manual reco impact pool.' : '.'); go.textContent = 'Offset them'; });
      return work(go, told, 'manual-commit', { ...q, proof, reason: why.value }, async r => { box_.close(); picked.clear(); await load(); status.textContent = `${r.code}: ${several(r.count)} offset within ${g.id}.`; });
    } }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: `Reconcile ${several(uids.length)} of ${sub}` }), node('p', { text: `Within ${g.id}: only its lines, also when they are locked.` }))), node('div', { class: 'dialog-body' }, node('div', { class: 'forms' }, field('Tolerance AED', tol), field('Reason', why)), told), node('div', { class: 'dialog-foot' }, button('Cancel', () => box_.close()), go));
    const box_ = node('dialog', { class: 'form-dialog', 'aria-label': 'Reconcile within the group', onclose: () => box_.remove() }, form); document.body.append(box_); box_.showModal(); why.focus();
  }
  /* What nets within the group: ticked sets are offset, each as a reconciliation of its own. */
  async function within(g, tolerance = '') {
    const told = line(), tol = input('tolerance', { value: tolerance, inputmode: 'decimal', placeholder: '0.01', maxlength: '20' }), why = input('reason', { maxlength: '500', placeholder: 'e.g. agreed with the airline' }), host = node('section', { class: 'panel within-box' }); body.replaceChildren(host, told);
    await work([], told, 'issue-sets', { id: g.id, tolerance }, r => {
      const ticks = r.rows.map(() => { const x = node('input', { type: 'checkbox' }); x.checked = true; x.onchange = say_; return x; }), go = button('', () => { if (!why.value.trim()) { told.textContent = 'Enter a reason.'; return why.focus(); } work(go, told, 'issue-take', { id: g.id, tolerance, reason: why.value, sets: JSON.stringify(r.uids.filter((_, i) => ticks[i].checked)) }, async x => { await load(); status.textContent = `${some(x.done, 'reconciliation')} made within ${g.id}` + (Number(x.waiting) ? `, AED ${amount(x.waiting)} waits in the manual reco impact pool.` : '.') + (x.left.length ? ` ${some(x.left.length, 'set')} left: ${x.left.slice(0, 2).map(l => l[2]).join(' ')}` : ''); }); }, { class: 'primary' });
      function say_() { const n = ticks.filter(x => x.checked).length; go.textContent = n ? `Offset ${some(n, 'set')}` : 'Nothing is ticked'; go.disabled = !n; }
      host.replaceChildren(node('h3', { text: 'Reconcile within the group' }), node('p', { class: 'sub', text: `${several(r.open)} of the group ${r.open === 1 ? 'is' : 'are'} open${r.held ? `, ${several(r.held)} kept for an entry left out` : ''}. Listed is what nets: each document of a subnominal, and the other lines of a subnominal together. ${r.left ? `${several(r.left)} net with nothing.` : ''}` }),
        node('form', { class: 'forms', onsubmit: e => { e.preventDefault(); void within(g, tol.value.trim()); } }, field('Tolerance AED', tol), node('button', { text: 'Look again' }), field('Reason', why)),
        r.rows.length ? node('div', { class: 'table-wrap' }, node('table', { class: 'keep' }, node('thead', {}, node('tr', {}, node('th'), ...r.headers.map((h, i) => node('th', { scope: 'col', class: i > 1 ? 'amount' : null, text: h })))), node('tbody', {}, ...r.rows.map((x, i) => node('tr', {}, node('td', {}, ticks[i]), node('td', { text: x[0] }), node('td', { text: x[1] }), node('td', { class: 'amount', text: count(x[2]) }), node('td', { class: 'amount', text: amount(x[3]) })))))) : node('p', { text: 'Nothing in the group nets within this tolerance. Tick lines in the list to offset them together.' }),
        node('div', { class: 'pager' }, r.rows.length ? go : '', button('Back to the lines', () => { tab = 'lines'; draw(); }))); if (r.rows.length) say_();
    });
  }
  const MAIN = ['Subnominal', 'Period', 'Document', 'Accounted AED', 'State', 'Reconciliation', 'Age', 'Line ID'];
  /* 'Over 6 to 12 months' as '6-12 months'. */
  const short = age => age.replace(/^Over (\d+) to (\d+)/, '$1-$2').replace(/^Up to 1 month$/, '0-1 month'), oldestAge = g => { const [, cells] = g.ages.rows[g.ages.rows.length - 1]; let last = ''; cells.forEach(([n], i) => { if (n && /month|year/.test(g.ages.ages[i])) last = g.ages.ages[i]; }); return last; };
  function lines(g) {
    const chips = node('div', { class: 'chip-row' }, ...[['all', 'All lines', g.lines], ['open', 'Open', g.open], ['cleared', 'Cleared', g.cleared]].map(([k, name, n]) => button(`${name} (${count(n)})`, () => { show = k; at = 0; void read(); }, { 'aria-pressed': String(k === g.show) })));
    if (!g.lines) return body.replaceChildren(node('p', { text: 'No line is in this group yet.' }), ...(edits() ? [button('Add lines', () => adding(g), { class: 'primary' })] : []));
    const ID = g.headers.indexOf('Line ID'), DOC = g.headers.indexOf('Document'), STATE = g.headers.indexOf('State'), RECO = g.headers.indexOf('Reconciliation'), clip = new Map(g.rows.map((r, i) => [r[ID], g.clips[i]])), bar = node('div', { class: 'tag-bar issue-bar', 'aria-live': 'polite' });
    const AGE = g.headers.indexOf('Age'), headers = [...g.headers, 'Files'], rows_ = g.rows.map(r => [...r.map((x, i) => i === AGE ? short(x) : x), '']), chosen_ = () => {
      const n = picked.size, [uid, x] = [...picked][0] || []; bar.hidden = !n;
      bar.replaceChildren(...(n ? [node('strong', { text: `${some(n, 'line')} ticked` }), works() && n > 1 && window.may('manual.match') && [...picked.values()].every(x => x[1] !== 'Cleared') ? button('Reconcile them', () => offset(g), { class: 'primary' }) : null, works() && [...picked.values()].some(x => x[1] !== 'Cleared') ? button('Write a comment', () => write(g, [...picked].filter(([, x]) => x[1] !== 'Cleared').map(([u]) => u))) : null, edits() ? button('Take out of the group', () => work([], status, 'issue-drop', { id: g.id, links: JSON.stringify([...picked.keys()].map(u => ['line', u])) }, async r => { picked.clear(); await load(); status.textContent = `${some(r.gone, 'line')} taken out.` + (r.held.length ? ` ${r.held.join(', ')} ${r.held.length === 1 ? 'is' : 'are'} in the group through the document or the line split: take that out under Linked.` : ''); })) : null, n === 1 && window.may('attach.view') ? button('Files', () => window.lineFiles(uid, x[2])) : null, button('Untick all', () => { picked.clear(); draw(); })] : []).filter(Boolean));
    };
    const match = window.may('manual.match') && !viewer() && g.open > 1 ? g.subs.map(s => button(`Match in Manual Reco: ${s}`, () => here(s) ? window.manualShow(s, { issue: g.id }) : window.openTab(sideOf(s), { page: 'manual', sub: s, issue: g.id }))) : [];
    const page_ = pager(p => { at = p; void read(); });
    const doing = works() && g.open && g.state === 'open' ? node('div', { class: 'chip-row' }, g.open > 1 && window.may('manual.match') ? button('Reconcile within the group', () => within(g)) : null, button('Comment on all open lines', () => write(g, null))) : '';
    body.replaceChildren(node('div', { class: 'issue-head' }, chips, doing, ...(match.length && match.length < 5 ? [node('div', { class: 'chip-row' }, ...match)] : [])), edits() ? bar : '', table(headers, rows_, { ...doc360, primary: MAIN.concat(g.clips.some(Boolean) ? ['Files'] : []), pickOn: 'Subnominal', give: ['Age', 'Period', 'Files'],
      pick: edits() ? row => { const x = node('input', { type: 'checkbox', class: 'pick', 'aria-label': 'Tick line ' + row[ID], onchange: () => { x.checked ? picked.set(row[ID], [row[0], row[STATE], row[DOC]]) : picked.delete(row[ID]); chosen_(); } }); x.checked = picked.has(row[ID]); return x; } : null,
      onID: uid => { const x = g.rows.find(r => r[ID] === uid); if (x[STATE] === 'Cleared') return toCase(x[RECO], x[0]); navigate('pool-notes'); loadAnnotation(uid); }, links: { Reconciliation: code => toCase(code, g.rows.find(r => r[RECO] === code)[0]) }, cells: { Files: (x, row) => { const n = clip.get(row[ID]); return n || window.may('attach.view') && attaches() ? button(n ? `📎 ${n}` : 'Attach', () => window.lineFiles(row[ID], row[DOC]), { class: 'clip-mark', title: n ? some(n, 'file') : 'Attach a file to this line or its document' }) : node('span', { text: '–' }); } },
      rowData: row => row[STATE] === 'Cleared' ? { cleared: '1' } : null }), page_.box);
    page_.show(g); chosen_();
  }
  function moved(g) {
    if (!g.movement.length) return body.replaceChildren(node('p', { text: 'There is no line to show a movement of.' }));
    const total = g.movement.map(([m, opening, up, down, closing, a, b, n]) => ({ month: m, opening, moved: (Number(up) + Number(down)).toFixed(2), closing, joined: '0', up, down, a, b, n })), chart = node('div', { class: 'sub-chart fresh' });
    const ages = g.ages, high = Math.max(...ages.rows.flatMap(r => r[1].map(c => Math.abs(Number(c[1])))), 1);
    body.replaceChildren(node('h3', { text: 'Movement by month' }), node('p', { class: 'sub', text: 'A line comes in with its accounting month and goes out in the month it was offset.' }), chart,
      table(g.move_headers, [...g.movement].reverse().map(r => [month(r[0]), ...r.slice(1, 5), ...r.slice(5).map(count)])),
      node('h3', { text: 'Age of what is open' }), ages.rows.length ? node('div', { class: 'table-wrap heat-wrap', role: 'region', 'aria-label': 'Open lines by subnominal and age' }, node('table', { class: 'keep heat by-sub' }, node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'Subnominal' }), ...ages.ages.map(a => node('th', { scope: 'col', class: 'num', text: short(a) })), node('th', { scope: 'col', class: 'num', text: 'All' }))),
        node('tbody', {}, ...ages.rows.map(([sub, cells, n, aed]) => node('tr', { class: sub === 'All' ? 'sum' : null }, node('th', { scope: 'row', text: sub }), ...cells.map(([k, v]) => k ? node('td', { class: 'num', style: sub === 'All' ? null : `--heat:${(6 + 36 * Math.sqrt(Math.abs(Number(v)) / high)).toFixed(1)}%`, title: some(k, 'line') }, node('span', {}, amount(v), node('small', { text: some(k, 'line') }))) : node('td', { class: 'num none', text: '–' })), node('td', { class: 'num sum', title: some(n, 'line') }, amount(aed), node('small', { text: some(n, 'line') }))))))) : node('p', { text: 'Every line of the group is cleared.' }));
    chart.append(moveChart(total, { name: 'Open amount of the group by month', about: x => [['Before', amount(x.opening)], ['New', `${amount(x.up)} (${count(x.a)})`], ['Cleared', `${amount(x.down)} (${count(x.b)})`], ['Open at the end', `${amount(x.closing)} (${count(x.n)})`]] }));
  }
  function cases(g) {
    body.replaceChildren(g.cases.length ? node('p', { class: 'sub', text: 'The reconciliations that cleared lines of this group. "Lines in the case" counts all its lines, also those outside the group.' }) : node('p', { text: 'No line of this group is cleared yet.' }), ...(g.cases.length ? [table(g.case_headers, g.cases, { ...doc360, links: { Reconciliation: code => toCase(code, g.cases.find(c => c[0] === code)[1]) } })] : []));
  }
  function say(g) {
    const text = node('textarea', { name: 'text', rows: '3', maxlength: '4000', placeholder: 'Write a comment for everybody who follows this group', 'aria-label': 'Comment', oninput: () => { draft = text.value; } }), go = node('button', { class: 'primary', text: 'Add the comment' }), note = line(); text.value = draft;
    const form = node('form', { class: 'say-form', onsubmit: e => { e.preventDefault(); if (!text.value.trim()) { text.focus(); return; } void work(go, note, 'issue-say', { id: g.id, text: text.value }, () => { draft = ''; return again(); }); } }, text, node('div', { class: 'pager' }, go), note);
    text.onkeydown = e => { if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); form.requestSubmit(); } };
    const all = check('all', 'Show what was done as well', saying); all.querySelector('input').onchange = e => { saying = e.target.checked; draw(); };
    const some_ = g.notes.filter(n => saying || n.kind === 'say');
    body.replaceChildren(...(edits() ? [form] : []), all, node('ol', { class: 'notes' }, ...some_.map(n => node('li', { 'data-kind': n.kind }, node('div', {}, node('strong', { text: window.person(n.by) }), node('small', { text: when(n.at) }), n.kind === 'say' && edits() && (admin() || same(n.by, me())) ? button('Take back', e => work(e.currentTarget, note, 'issue-unsay', { note: n.id }, again), { class: 'link-button' }) : null), node('p', { text: n.text })))), ...(some_.length ? [] : [node('p', { class: 'sub', text: 'No comment yet.' })]));
  }
  function files(g) { body.replaceChildren(node('p', { class: 'sub', text: 'Files about the matter as a whole. To attach one to a single line or document, tick the line under Lines and choose Files.' }), clips('group', g.id, { rows: g.files, changed: () => void again() }), ...(g.line_files.length ? [node('h3', { text: 'Files of its lines and documents' }), clips('group', g.id, { rows: g.line_files, fixed: true })] : [])); }
  function links(g) {
    const NAME = { line: 'Line', doc: 'Document' }, go = (l, b) => work(b, status, 'issue-drop', { id: g.id, links: JSON.stringify([l.slice(0, 3)]) }, async () => { await load(); status.textContent = `${l[1]} is taken out.`; });
    body.replaceChildren(node('p', { class: 'sub', text: 'What was linked to this group. A line stands for itself and its parts; a document for all its lines, also those that come later.' }), g.links.length ? table(['What', 'Number', 'Subnominal', 'Lines now', 'Linked by', 'On'], g.links.map(l => [NAME[l[0]], l[1], l[0] === 'doc' && !l[2] ? 'All' : l[2], l[5] ? count(l[5]) : 'None', window.person(l[3]), when(l[4])]), edits() ? { actionsWidth: 110, actions: row => { const l = g.links.find(x => x[1] === row[1] && NAME[x[0]] === row[0] && (x[2] === row[2] || row[2] === 'All' && !x[2])); return [button('Take out', e => go(l, e.currentTarget))]; } } : {}) : node('p', { text: 'Nothing is linked yet.' }));
  }

  /* ---- 6. forms ---- */
  function edit(g) {
    const title = input('title', { required: true, maxlength: '160', value: g?.title || '', placeholder: 'e.g. Refunds posted twice in August' }), about_ = node('textarea', { name: 'about', rows: '4', maxlength: '4000', placeholder: 'What the issue is, and what is being done about it' }), owner = input('owner', { maxlength: '120', value: g ? g.owner : me(), placeholder: 'Who follows it up' }); about_.value = g?.about || '';
    const start = node('textarea', { name: 'text', rows: '3', placeholder: 'Documents, Line IDs or reconciliation codes, one per line', spellcheck: 'false' });
    ask(g ? `Edit ${g.id}` : 'Open a group', g ? '' : 'Give the matter a name. Lines and documents can be added now or at any time.', [field('Title', title), field('Description', about_), field('Owner', owner), ...(g ? [] : [field('Lines and documents (optional)', start)])], g ? 'Save' : 'Open the group', x => ['issue-save', { ...(g ? { id: g.id } : {}), title: x.title, about: x.about, owner: x.owner }, async r => {
      let text = ''; if (!g && x.text?.trim()) try { text = words(await route('issue-add', { id: r.id, text: x.text })); } catch (e) { text = e.message; }
      if (!g) { chosen = r.id; tab = 'lines'; show = 'all'; at = 0; picked = new Map(); draft = ''; find.value = ''; state.value = 'open'; } await load(g ? undefined : 0); if (text) status.textContent = text;
    }]);
  }
  function adding(g) {
    const text = node('textarea', { name: 'text', rows: '7', required: true, spellcheck: 'false', placeholder: 'One per line, or pasted from Excel:\n2858212345\n176-2858212346\nL000000012\n7001/26-27' }), sub = input('sub', { list: 'sub-codes', placeholder: 'All subnominals', autocomplete: 'off' });
    ask(`Add to ${g.id}`, 'Documents, invoices, Line IDs or reconciliation codes such as 000004/G002. Open and cleared lines are found. Or tick lines in the Exception Pool.', [field('What belongs to it', text), field('Documents of one subnominal only', sub)], 'Add', x => ['issue-add', { id: g.id, text: x.text, sub: x.sub }, async r => { tab = 'lines'; await load(); status.textContent = words(r); }]);
  }

  /* ---- 7. opening the screen ---- */
  const shell = window.shellOpen; window.shellOpen = id => { shell(id); if (id === 'issues') { fresh.hidden = !edits(); void load(); } };
  document.addEventListener('rights', () => { fresh.hidden = !edits(); if (!el('page-issues').hidden) void load(); });
  Object.assign(window.kit, { clips, chipOf });
})();
