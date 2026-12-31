/* Input Centre: which files each month has for each subnominal, and every file that was loaded, by month, with who loaded it and when.
   What is shown comes from loaded.py. appearance.py adds this file after entry_ui.js, whose helpers it uses (window.kit). */
(function () {
  'use strict';
  const { node, count, some, size, month, when } = window.ui;
  const { button, line, field, input, options, work, ask, reason, check } = window.kit;
  const SOURCES = ['OF', 'SLP', 'CCD', 'Exchange IT'], CALLED = { SLP: 'SLP3209', CCD: 'CCD4009' }, SHORT = { 'Exchange IT': 'IT', 'Paid Seat': 'Paid' };
  const called = role => CALLED[role] || role;
  const MARK = { full: '✓', interim: '!', none: '✕', archive: '✓', off: '–' }, SAID = { full: 'loaded', interim: 'only an interim file', none: 'missing', archive: 'in the archive', off: 'nothing to load' };
  const STATE = { used: ['Processed', 'good'], unused: ['Not processed yet', ''], kept: ['In the register', 'good'], archive: ['In the archive', ''], removed: ['Removed', 'bad'], other: ['Another version is in use', ''] };
  let board = { files: [], grid: { months: [], subs: [], registers: [], cells: {}, shared: {} }, unknown: 0, mine: null };
  const applies = (f, sub) => f.mode === 'all' || f.subs.includes(sub) === (f.mode === 'include');
  const meant = f => f.mode === 'all' ? 'All' : (f.mode === 'exclude' ? 'All except ' : '') + f.subs.join(', ');
  const whom = f => f.by ? window.person(f.by) : 'not recorded', loadedAt = f => when(f.at) + (f.by ? ` by ${window.person(f.by)}` : '');
  const loads = () => window.rights?.level !== 'viewer' && window.rights?.upload;

  /* ---- 1. months and subnominals ---- */
  const subPick = node('select', { name: 'subs', onchange: () => { chosen = subPick.value; drawGrid(); } }), spanPick = node('select', { name: 'months', onchange: () => drawGrid() }), wrap = node('div', { class: 'board-wrap' }), strip = node('div', { class: 'board-strip', hidden: true, 'aria-live': 'polite' }), tally = node('p', { class: 'sub' });
  const legend = node('div', { class: 'board-legend' }, ...[['full', 'Loaded'], ['interim', 'Interim only'], ['none', 'Missing'], ['archive', 'In the archive'], ['off', 'Nothing to load']].map(([k, t]) => node('span', {}, node('i', { 'data-state': k, 'aria-hidden': 'true', text: MARK[k] }), t)));
  let chosen = null;  // the subnominals to show: '' all, 'mine', or one
  const gridBox = node('section', { class: 'panel' }, node('h2', { text: 'Files by month' }), node('div', { class: 'forms board-picks' }, field('Subnominals', subPick), field('Months', spanPick)), legend, tally, wrap, strip,
    node('p', { class: 'sub', text: 'Select a mark to see its files. Nothing is missing for a month before the first one of the subnominal, for a month that is not over, or where the Exchange IT file says it is not for the subnominal. A register is expected from the first month it was loaded for.' }));
  const shownSubs = () => board.grid.subs.filter(s => chosen === 'mine' ? board.mine.includes(s) : !chosen || s === chosen);
  function shownMonths() { const all = board.grid.months, v = spanPick.value; return v === '12' ? all.slice(0, 12) : v ? all.filter(m => m.startsWith(v)) : all; }
  const byId = (role, ids) => ids.map(id => board.files.find(f => f.role === role && f.id === id)).filter(Boolean);
  function drawGrid() {
    const g = board.grid, subs = shownSubs(), months = shownMonths(), regs = chosen && chosen !== 'mine' ? [] : g.registers; strip.hidden = true;
    gridBox.hidden = !g.months.length; if (gridBox.hidden) return;
    const mark = (m, sub, role, [state, ids], first) => {
      const text = `${called(role)}${sub ? ' of ' + sub : ''}, ${month(m)}: ${SAID[state]}`;
      return node('td', { 'data-state': state, class: first ? 'first' : null }, node('button', { type: 'button', tabindex: '-1', 'aria-label': text, title: [text, ...byId(role, ids).map(f => `${f.name}, ${loadedAt(f)}`)].join('\n'), text: MARK[state], onclick: e => tell(e.currentTarget, m, sub, role, state, ids) }));
    };
    let missing = 0, interim = 0;
    /* How many files that is: an SLP file is for one subnominal, each of the others for all of them. */
    const files = (cells, state) => { const hit = cells.filter(c => c[2][0] === state); return hit.filter(c => c[1] === 'SLP').length + new Set(hit.filter(c => c[1] !== 'SLP').map(c => c[1])).size; };
    const rows = months.map(m => {
      const cells = [...subs.flatMap(s => g.cells[m][s].map((c, i) => [s, g.sources[i], c, !i])), ...regs.map((r, i) => ['', r, g.shared[m][g.registers.indexOf(r)], !i])], gone = files(cells, 'none'), half = files(cells, 'interim');
      missing += files(cells, 'none'); interim += files(cells, 'interim');
      return node('tr', {}, node('th', { scope: 'row' }, month(m), node('small', { class: gone ? 'bad' : half ? 'wait' : null, text: gone ? `${count(gone)} missing` : half ? `${count(half)} interim` : 'complete' })), ...cells.map(c => mark(m, ...c)));
    });
    const group = (name, roles, title) => [node('th', { scope: 'colgroup', colspan: roles.length, class: 'first', title: title || null, text: name })], sub_ = roles => roles.map((r, i) => node('th', { scope: 'col', class: i ? null : 'first', title: called(r), text: SHORT[r] || r }));
    wrap.replaceChildren(node('table', { class: 'keep board' }, node('thead', {}, node('tr', {}, node('th', { rowspan: '2', scope: 'col', text: 'Month' }), ...subs.flatMap(s => group(s, g.sources)), ...(regs.length ? group('Registers', regs, 'The same for all subnominals') : [])),
      node('tr', {}, ...subs.flatMap(() => sub_(g.sources)), ...(regs.length ? sub_(regs) : []))), node('tbody', {}, ...rows)));
    wrap.querySelector('tbody button')?.setAttribute('tabindex', '0');
    tally.textContent = missing || interim ? [missing ? some(missing, 'file is missing', 'files are missing') : '', interim ? `${some(interim, 'file is', 'files are')} there as interim only` : ''].filter(Boolean).join(', ') + '.' : 'Every month shown is complete.';
  }
  /* The arrow keys go from mark to mark, so that the Tab key does not stop at each of them. */
  wrap.addEventListener('keydown', e => {
    const step = { ArrowRight: [0, 1], ArrowLeft: [0, -1], ArrowDown: [1, 0], ArrowUp: [-1, 0] }[e.key], b = e.target.closest('td button'); if (!step || !b) return;
    const td = b.parentElement, to = td.parentElement.parentElement.rows[td.parentElement.sectionRowIndex + step[0]]?.cells[td.cellIndex + step[1]]?.querySelector('button'); if (!to) return;
    e.preventDefault(); b.tabIndex = -1; to.tabIndex = 0; to.focus();
  });
  function tell(b, m, sub, role, state, ids) {
    const found = byId(role, ids), more = { interim: 'Generation needs the official file, unless you allow the interim one there.', archive: 'An administrator can bring it back from the archive.', off: 'Nothing is missing here.' }[state] || '';
    for (const x of wrap.querySelectorAll('[aria-pressed]')) x.removeAttribute('aria-pressed'); b.setAttribute('aria-pressed', 'true');
    strip.replaceChildren(node('div', {}, node('strong', { text: `${called(role)}${sub ? ' of ' + sub : ''}, ${month(m)}` }), ...found.map(f => node('p', { text: `${f.name}, ${some(f.lines, 'line')}. Loaded ${loadedAt(f)}.` })), !found.length || more ? node('p', { class: 'sub', text: [state === 'none' ? 'No file is loaded.' : '', more].filter(Boolean).join(' ') }) : null),
      node('div', { class: 'pager' }, ['none', 'interim'].includes(state) && loads() ? button('Load files', () => document.querySelector('#page-inputs [data-files=Any]').click(), { 'data-part': role in PART ? PART[role] : 'inputs.load' }) : null, found.length ? button('Show in the list', () => { search.value = `${m} ${sub ? sub + ' ' : ''}${called(role)}`; kind.value = ''; drawList(); listBox.scrollIntoView({ block: 'start' }); }) : null, button('Close', () => { strip.hidden = true; b.removeAttribute('aria-pressed'); b.focus(); })));
    strip.hidden = false; strip.scrollIntoView({ block: 'nearest' });
  }
  const PART = { LG: 'lg.load', RAF: 'raf.load', 'Paid Seat': 'paid.load', EMD: 'emd.load', Reissue: 'reissue.load' };

  /* ---- 2. every file, by month ---- */
  const search = input('find', { type: 'search', placeholder: 'File name, user, subnominal, month or ID', oninput: () => drawList() }), kind = node('select', { name: 'kind', onchange: () => drawList() }), gone = check('gone', 'Removed files too', false), groups = node('div', { class: 'month-list' }), info = line(), who = node('div', { class: 'pager' }), said = line();
  gone.querySelector('input').onchange = () => drawList();
  const listBox = node('section', { class: 'panel' }, node('h2', { text: 'Registered files' }), node('div', { class: 'forms' }, field('Search', search), field('Kind of file', kind), gone), info, who, said, groups);
  let opened = null, whole = false;  // the months that are open, null until the list was drawn once; whether the older months are listed too
  /* Whether a file belongs to every word that is searched for. A subnominal finds the files that apply to it, also those for all. */
  function fits(f, m, words) {
    const text = [f.name, '#' + f.id, called(f.role), f.role, f.kind, meant(f), m, month(m), when(f.at), f.at, whom(f), f.by, STATE[f.state][0]].join(' ').toLowerCase();
    return words.every(w => /^\d{4}-\d{2}$/.test(w) ? m === w : text.includes(w) || /^m\d{1,6}$/.test(w) && SOURCES.includes(f.role) && applies(f, w.toUpperCase()));
  }
  function drawList() {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean), by = new Map(), shown = new Set(), asked = words.length || kind.value;
    for (const f of board.files) if ((!kind.value || f.role === kind.value) && (gone.querySelector('input').checked || !['removed', 'other'].includes(f.state)))
      for (const m of f.months.length ? f.months : ['']) if (fits(f, m, words)) { by.set(m, [...(by.get(m) || []), f]); shown.add(f); }
    const months = [...by.keys()].sort().reverse(); if (!opened) opened = new Set(months.slice(0, 1));
    info.textContent = !board.files.length ? 'No file is loaded yet.' : asked ? shown.size ? `${some(shown.size, 'file')} found in ${some(months.length, 'month')}.` : 'No file fits.' : `${some(shown.size, 'file')} in ${some(months.length, 'month')}. Open a month to see its files.`;
    const listed = asked || whole ? months : months.slice(0, 12), rest = months.length - listed.length;
    groups.replaceChildren(...listed.map((m, i) => {
      const files = by.get(m).sort((a, b) => order(a) - order(b) || a.id - b.id), body = node('div'), kinds = [...new Set(files.map(f => f.role))].map(r => { const n = files.filter(f => f.role === r).length; return called(r) + (n > 1 ? ` (${n})` : ''); }), last = files.reduce((a, b) => a.at > b.at ? a : b);
      const box = node('details', { open: asked ? i < 12 : opened.has(m) }, node('summary', {}, node('strong', { text: month(m) || 'Without a month' }), node('span', { class: 'kinds', text: kinds.join(', ') }), node('span', { class: 'last', text: `Last loaded ${loadedAt(last)}` })), body);
      const fill = () => { if (box.open && !body.childElementCount) body.replaceChildren(fileTable(files)); };
      box.ontoggle = () => { fill(); if (!asked) box.open ? opened.add(m) : opened.delete(m); }; fill(); return box;
    }), ...(rest ? [node('div', { class: 'pager' }, button(`Show ${some(rest, 'earlier month')}`, () => { whole = true; drawList(); }))] : []));
    who.replaceChildren(...(board.unknown && loads() ? [node('span', { text: `${some(board.unknown, 'file was', 'files were')} loaded before the app kept who loaded them.` }), button('Look it up in the history of the locks', e => work(e.currentTarget, said, 'files-who', {}, async ([n, no]) => { await show(); said.textContent = `Found for ${some(n, 'file')}.` + (no ? ` ${some(no, 'file is', 'files are')} not in the history.` : ''); }), { 'data-part': 'inputs.load' })] : []));
  }
  const ALL = [...SOURCES, 'LG', 'RAF', 'Paid Seat', 'EMD', 'Reissue', 'Exchange rates'], order = f => ALL.indexOf(f.role);
  function fileTable(files) {
    const of = new Map(), rows = files.map(f => { const row = [called(f.role), f.name, SOURCES.includes(f.role) ? meant(f) : '', count(f.lines), when(f.at), whom(f), STATE[f.state][0]]; of.set(row, f); return row; });
    const chip = (text, tone) => { const s = node('span', { class: 'chip', text }); if (tone) s.dataset.tone = tone; return s; };
    const small = text => node('small', { class: 'block', text });
    const removable = f => f.state === 'unused' && loads() && window.may('inputs.remove');
    const remove = f => button('Remove', () => ask('Remove a file', `${f.name}, ${some(f.lines, 'line')}. The month is without it until another file is loaded. The original is kept.`, [reason()], 'Remove the file', q => ['source-remove', { id: String(f.id), reason: q.reason }, async text => { own = true; document.dispatchEvent(new CustomEvent('files-loaded', { detail: f.role })); own = false; await show(); said.textContent = text; }], true));
    const actions = f => [f.original ? download({ role: f.role, id: f.id }, f.name) : null, removable(f) ? remove(f) : null].filter(Boolean);
    return table(['Kind', 'File', 'For', 'Lines', 'Loaded', 'Loaded by', 'State'], rows, { widths: { Kind: 116, For: 96, Lines: 80, Loaded: 148, State: 156 }, actionsWidth: 98,
      cells: {
        Kind: (x, r) => { const k = of.get(r).kind; return node('span', {}, x, k === 'interim' ? node('small', { class: 'block wait', text: 'interim' }) : k === 'difference' ? small('CCD difference') : null); },
        File: (x, r) => { const f = of.get(r); return node('span', {}, x, small([`#${f.id}`, f.months.length > 1 ? f.months.map(month).join(', ') : '', f.audit?.outside ? ccdAudit(f.audit) : ''].filter(Boolean).join(' · ')), ...f.log.filter(l => l[1] !== 'CCD difference').map(([at, what, why, by]) => small(`${{ remove: 'Removed', replace: 'Replaced' }[what] || what} ${when(at)} by ${window.person(by)}: ${why}`))); },
        State: (x, r) => chip(...STATE[of.get(r).state]),
      },
      ...(files.some(f => actions(f).length) ? { actions: r => actions(of.get(r)) } : {}) });
  }

  /* ---- 3. the files as they came, by the month they were uploaded in ---- */
  const download = (q, name) => button('Download', e => work(e.currentTarget, said, 'original-save', q, r => { said.textContent = `Saved ${r.name}, ${size(r.bytes)}, as it was uploaded.`; }), { 'data-part': 'inputs.original files.save', title: `Save ${name} as it was uploaded` });
  const rawFind = input('raw', { type: 'search', placeholder: 'File name, kind, user or date', oninput: () => drawRaw() }), rawInfo = node('p', { class: 'sub' }), rawMonths = node('div', { class: 'months' });
  const rawBox = node('section', { class: 'panel', 'data-part': 'inputs.original' }, node('h2', { text: 'Uploaded originals' }),
    node('p', { class: 'sub', text: 'Every uploaded file, untouched, by the month it was uploaded in: monthly files, registers, opening pools, breakups and lists. The app only keeps them for downloading. An administrator clears months in Settings > Storage.' }),
    node('div', { class: 'forms' }, field('Search', rawFind)), rawInfo, rawMonths);
  let raw = null, rawOpen = null;
  function drawRaw() {
    const words = rawFind.value.toLowerCase().split(/\s+/).filter(Boolean), by = new Map(), hits = (raw || []).filter(f => { const text = [f.name, f.kind, called(f.kind), f.ref, when(f.at), f.at, whom(f), f.by, month(f.month), f.month].join(' ').toLowerCase(); return words.every(w => text.includes(w)); });
    for (const f of hits) by.set(f.month, [...(by.get(f.month) || []), f]);
    if (!rawOpen) rawOpen = new Set([...by.keys()].slice(0, 1));
    rawInfo.textContent = !raw ? '' : !raw.length ? 'None yet. Files uploaded from now on are kept here; for those loaded before, use Download under Registered files.' : `${some(hits.length, 'file')}, ${size(hits.reduce((n, f) => n + f.bytes, 0))}.`;
    rawMonths.replaceChildren(...[...by].map(([m, files]) => {
      const body = node('div'), box = node('details', { open: words.length ? true : rawOpen.has(m) }, node('summary', {}, node('strong', { text: month(m) }), node('span', { class: 'kinds', text: some(files.length, 'file') }), node('span', { class: 'last', text: size(files.reduce((n, f) => n + f.bytes, 0)) })), body);
      const fill = () => { if (!box.open || body.childElementCount) return; const of = new Map(), rows = files.map(f => { const r = [called(f.kind), f.name, size(f.bytes), when(f.at), whom(f)]; of.set(r, f); return r; });
        body.replaceChildren(table(['Kind', 'File', 'Size', 'Uploaded', 'Uploaded by'], rows, { widths: { Kind: 170, Size: 96, Uploaded: 148 }, actionsWidth: 116, actions: r => [download({ key: of.get(r).key }, of.get(r).name)] })); };
      box.ontoggle = () => { fill(); if (!words.length) box.open ? rawOpen.add(m) : rawOpen.delete(m); }; fill(); return box;
    }));
  }

  let own = false;  // a removal here, which draws the list itself
  async function show() {
    try {
      board = await route('files-board', {}); const g = board.grid, kinds = ALL.filter(r => board.files.some(f => f.role === r)), was = [spanPick.value, kind.value];
      const mine = board.mine && g.subs.some(s => board.mine.includes(s)) && !g.subs.every(s => board.mine.includes(s)); if (chosen === null || chosen === 'mine' && !mine || chosen && chosen !== 'mine' && !g.subs.includes(chosen)) chosen = mine ? 'mine' : '';
      options(subPick, [...(mine ? [['mine', 'Assigned to me']] : []), ['', 'All subnominals'], ...g.subs.map(s => [s, s])], chosen);
      const years = [...new Set(g.months.map(m => m.slice(0, 4)))]; options(spanPick, [['12', 'Latest 12 months'], ...years.map(y => [y, y]), ...(g.months.length > 12 ? [['', 'All months']] : [])], [...years, '12', ''].includes(was[0]) && spanPick.dataset.set ? was[0] : '12'); spanPick.dataset.set = '1';
      options(kind, [['', 'All kinds'], ...kinds.map(r => [r, called(r)])], kinds.includes(was[1]) ? was[1] : ''); said.textContent = ''; drawGrid(); drawList();
      if (window.may('inputs.original')) { raw = await route('originals', {}); drawRaw(); }
    } catch (e) { info.textContent = e.message; }
  }
  window.filesShown = show;
  document.addEventListener('files-loaded', () => { if (!own && !el('page-inputs').hidden) void show(); });
  el('files').replaceChildren(gridBox, listBox, rawBox);
  /* ---- which version of a source counts, when a month has several ---- */
  const versionSaid = el('version-status');
  async function versions(text = '') {
    let list; try { list = await route('input-versions', {}); } catch (e) { versionSaid.textContent = e.message; return; }
    el('version-list').replaceChildren(...(list.length ? list.map(v => {
      const pick = options(node('select', { 'aria-label': `Version of ${v.role}, ${month(v.month)}` }), [...(v.now ? [] : [['', 'All of them count']]), ...v.files.map(([id, name, lines, at]) => [id, `${id}: ${name}, ${count(lines)} lines, ${window.ui.when(at)}`])], v.now || '');
      const use = button('Use this version', () => pick.value && work(use, versionSaid, 'activate', { id: pick.value }, r => versions(r)), { disabled: true }); pick.onchange = () => { use.disabled = !pick.value || Number(pick.value) === v.now; };
      return node('div', { class: 'version-row' }, field(`${v.role}, ${month(v.month)}`, pick), use);
    }) : [node('p', { class: 'none', text: 'Every month has one version of each file. Nothing is to choose.' })])); versionSaid.textContent = text;
  }
  const shownBefore = window.filesShown; window.filesShown = async (...more) => { const r = await shownBefore?.(...more); void versions(); void window.uploadShown?.(); return r; };
})();
