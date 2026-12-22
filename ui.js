/* The shell around the screens: menu, top bar, themes, overview, "go to" window, loading several
   files at once, and the register screens. appearance.py adds this file to index.html, after the
   page's own script, whose helpers it uses (el, make, call, route, poll, table, amount, navigate). */
(function () {
  'use strict';
  const root = document.documentElement;
  const count = n => Number(n || 0).toLocaleString();
  const month = p => /^\d{4}-\d{2}$/.test(p || '') ? new Date(p + '-15').toLocaleDateString('en-GB', { month: 'short', year: 'numeric' }) : p || '';
  const size = n => n >= 1073741824 ? (n / 1073741824).toFixed(2) + ' GB' : n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
  function node(tag, props, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') n.className = v; else if (k === 'text') n.textContent = v; else if (k === 'value') n.value = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v === true ? '' : v);
    }
    n.append(...kids.filter(k => k != null));
    return n;
  }

  /* ---- menu and top bar ---- */
  const pages = [...document.querySelectorAll('nav button[data-page]')];
  const title = b => b.textContent.trim();
  const groupOf = b => b.closest('.nav-group');
  let prefs = {};
  function openGroup(group, open) { group.querySelector('.nav-head').setAttribute('aria-expanded', String(open)); }
  for (const head of document.querySelectorAll('.nav-head')) head.onclick = () => openGroup(head.parentElement, head.getAttribute('aria-expanded') !== 'true');
  const save = async changes => { prefs = { ...prefs, ...changes }; try { await route('save-appearance', changes); return ''; } catch (e) { return e.message; } };
  el('nav-toggle').onclick = () => { const rail = root.dataset.rail === '1' ? '0' : '1'; root.dataset.rail = rail; save({ rail }); };
  const density = el('view-density');
  density.value = root.dataset.density;
  density.onchange = () => { root.dataset.density = density.value; save({ density: density.value }); };

  window.shellOpen = id => {
    const b = pages.find(x => x.dataset.page === id);
    if (b) {
      const group = groupOf(b);
      el('crumb-group').textContent = group ? group.querySelector('.nav-head').textContent : '';
      el('crumb-page').textContent = title(b);
      b.scrollIntoView({ block: 'nearest' });
    }
    hideThemes();
    if (id === 'home') overview();
    if (registers[id] && registers[id].auto) registers[id].load(0);
  };

  /* ---- themes and export styles ---- */
  const media = matchMedia('(prefers-color-scheme: dark)');
  let look = null, wanted = root.dataset.wanted || 'system';
  const resolve = t => t === 'system' ? (media.matches ? 'dark' : 'light') : t;
  function paint(theme) {
    wanted = theme; root.dataset.theme = resolve(theme);
    for (const b of document.querySelectorAll('.theme-card')) b.setAttribute('aria-pressed', String(b.dataset.pick === theme));
  }
  paint(wanted);
  media.addEventListener('change', () => paint(wanted));
  async function pickTheme(theme) {
    paint(theme);
    const failed = await save({ theme });
    el('theme-status').textContent = failed ? 'The theme changed, but could not be saved: ' + failed : '';
  }
  const art = theme => node('span', { class: 'theme-art', 'data-theme': theme, 'aria-hidden': 'true' }, node('i'), node('b'));
  function themeCards(host) {
    const list = [['system', 'Follow Windows', 'Pearl or Midnight'], ...look.themes];
    host.replaceChildren(...list.map(([key, name, note]) => {
      const picture = key === 'system' ? node('span', { class: 'theme-art', 'data-theme': 'light', 'aria-hidden': 'true' }, node('b'), node('span', { 'data-theme': 'dark', style: 'background:var(--backdrop),var(--bg);display:grid' }, node('b', { style: 'width:78%' }))) : art(key);
      return node('button', { type: 'button', class: 'theme-card' + (key === 'system' ? ' theme-system' : ''), 'data-pick': key, 'aria-pressed': key === wanted, onclick: () => pickTheme(key) },
        picture, node('span', {}, name, node('small', { text: note })));
    }));
  }
  function styleCards() {
    el('style-grid').replaceChildren(...look.styles.map(s => {
      const c = s.head ? { title: '#' + s.title, head: '#' + s.head, band: '#' + s.band } : { title: '#fff', head: '#e9e9e9', band: '#fff' };
      return node('button', { type: 'button', class: 'style-card', 'data-style': s.key, 'aria-pressed': s.key === prefs.report_style, onclick: async () => {
        const failed = await save({ report_style: s.key });
        for (const b of el('style-grid').children) b.setAttribute('aria-pressed', String(b.dataset.style === s.key));
        el('theme-status').textContent = failed || 'Exports use ' + s.name + ' from now on.';
      } }, node('span', { class: 'style-art', 'aria-hidden': 'true' }, node('i', { style: 'background:' + c.title }), node('i', { style: 'background:' + c.head }), node('i'), node('i', { style: 'background:' + c.band }), node('i')),
        node('span', {}, s.name, node('small', { text: s.head ? '' : 'No colours or report page' })));
    }));
  }
  async function appearance() {
    if (!look) look = await route('appearance', {});
    return look;
  }
  const pop = el('theme-pop'), themeButton = el('theme-open');
  function hideThemes() { pop.hidden = true; themeButton.setAttribute('aria-expanded', 'false'); }
  themeButton.onclick = async () => {
    if (!pop.hidden) return hideThemes();
    try { await appearance(); } catch (e) { return; }
    const grid = node('div', { class: 'theme-grid' });
    pop.replaceChildren(node('h2', { text: 'Theme' }), grid); themeCards(grid);
    const at = themeButton.getBoundingClientRect();
    pop.style.top = at.bottom + 8 + 'px'; pop.style.right = Math.max(12, innerWidth - at.right) + 'px';
    pop.hidden = false; themeButton.setAttribute('aria-expanded', 'true');
  };
  document.addEventListener('pointerdown', e => { if (!pop.hidden && !pop.contains(e.target) && !themeButton.contains(e.target)) hideThemes(); });
  const effects = el('effects');
  effects.onchange = () => { root.dataset.effects = effects.checked ? 'on' : 'off'; save({ effects: root.dataset.effects }); };

  window.shellPreferences = async p => {
    prefs = p; paint(p.theme || 'system');
    root.dataset.density = density.value = p.density; root.dataset.rail = p.rail; root.dataset.effects = p.effects; effects.checked = p.effects === 'on';
    try { await appearance(); themeCards(el('theme-grid')); styleCards(); } catch (e) { el('theme-status').textContent = e.message; }
    overview();
  };

  /* ---- overview ---- */
  function tile(label, value, note, page, tone) {
    return node('button', { type: 'button', class: 'tile', 'data-tone': tone, onclick: () => navigate(page) }, node('span', { text: label }), node('b', { text: value }), node('small', { text: note }));
  }
  async function overview() {
    try {
      const r = await route('overview', {});
      el('home-line').textContent = r.released ? `Last released month: ${month(r.released)}, ${count(r.subs)} subnominal${r.subs === 1 ? '' : 's'} in the pool.` : 'No month has been released yet. Load the monthly files to begin.';
      el('home-tiles').replaceChildren(
        tile('Open exceptions', count(r.open), 'Lines in the Exception Pool', 'pool'),
        tile('Receivables pending', count(r.pending), 'Invoices awaiting their breakup', 'ar', r.pending ? 'wait' : ''),
        tile('Proposals to review', count(r.proposals), 'Mixed-source matches', 'reco', r.proposals ? 'wait' : ''),
        tile('Differences to post', count(r.waiting), 'Manual reco impact pool', 'manual', r.waiting ? 'wait' : ''));
      const latest = {};
      for (const [role, [, m]] of Object.entries(r.inputs)) if (m) (latest[m] = latest[m] || []).push(role);
      el('step-inputs').textContent = Object.keys(latest).sort().reverse().map(m => `${month(m)}: ${latest[m].join(', ')}`).join('; ') || 'OF, SLP, CCD and Exchange IT';
      const reg = (label, key, page) => { const v = r.registers[key] || [0, '']; return tile(label, v[0] ? month(v[1]) : 'Empty', v[0] ? `${count(v[0])} file${v[0] === 1 ? '' : 's'}` : 'No files loaded', page); };
      el('home-registers').replaceChildren(reg('LG', 'LG', 'lg'), reg('RAF', 'RAF', 'raf'), reg('Paid Seat', 'Paid Seat', 'paid'), reg('EMD', 'EMD', 'emd'), reg('Reissue', 'Reissue', 'tickets'),
        reg('Short / Over', 'Short / Over', 'short'), tile('Exchange rates', r.rates[1] ? month(r.rates[1]) : 'Empty', r.rates[0] ? `${count(r.rates[0])} currencies` : 'No rates loaded', 'rates'));
      el('home-status').textContent = '';
    } catch (e) { el('home-status').textContent = e.message; }
  }

  /* ---- go to a screen or action (Ctrl K) ---- */
  const list = node('div', { id: 'jump-list', role: 'listbox', 'aria-label': 'Screens and actions' });
  const field = node('input', { type: 'text', placeholder: 'Type a screen or an action', 'aria-label': 'Screen or action', 'aria-controls': 'jump-list', autocomplete: 'off', spellcheck: 'false' });
  const jump = node('dialog', { id: 'jump-dialog', 'aria-label': 'Go to a screen or action' }, field, list);
  document.body.append(jump);
  let shown = [], at = 0;
  function actions() {
    const out = pages.map(b => ({ text: title(b), note: groupOf(b) ? groupOf(b).querySelector('.nav-head').textContent : '', run: () => navigate(b.dataset.page) }));
    for (const role of Object.keys(ROLES)) out.push({ text: `Load ${ROLES[role].name} files`, note: 'Action', run: () => pickFiles(role) });
    for (const [key, name] of look ? look.themes : []) out.push({ text: 'Theme: ' + name, note: 'Appearance', run: () => pickTheme(key) });
    return out;
  }
  function draw() {
    const words = field.value.toLowerCase().split(/\s+/).filter(Boolean);
    shown = actions().filter(a => words.every(w => (a.text + ' ' + a.note).toLowerCase().includes(w)));
    at = Math.max(0, Math.min(at, shown.length - 1));
    list.replaceChildren(...(shown.length ? shown.map((a, i) => node('button', { type: 'button', role: 'option', tabindex: '-1', 'aria-selected': i === at, onclick: () => go(i) }, a.text, node('small', { text: a.note }))) : [node('p', { class: 'sub', style: 'padding:6px 12px', text: 'Nothing matches.' })]));
    list.children[at]?.scrollIntoView({ block: 'nearest' });
  }
  function go(i) { const a = shown[i]; jump.close(); if (a) a.run(); }
  const openJump = () => { if (document.querySelector('dialog[open]')) return; field.value = ''; at = 0; jump.showModal(); draw(); field.focus(); };
  field.oninput = () => { at = 0; draw(); };
  field.onkeydown = e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); at += e.key === 'ArrowDown' ? 1 : -1; draw(); }
    else if (e.key === 'Enter') { e.preventDefault(); go(at); }
  };
  jump.addEventListener('click', e => { if (e.target === jump) jump.close(); });
  el('jump-open').onclick = openJump;
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openJump(); }
    if (e.key === 'Escape' && !pop.hidden) { hideThemes(); themeButton.focus(); }
  });

  /* ---- load several files, a month for each ---- */
  const ROLES = {
    'Exchange rates': { name: 'exchange rate', month: 'Month' }, LG: { name: 'LG' }, RAF: { name: 'RAF' }, 'Paid Seat': { name: 'Paid Seat' }, Reissue: { name: 'reissue' }, EMD: { name: 'EMD' },
  };
  const status = node('p', { role: 'status', 'aria-live': 'polite' }), body = node('div', { class: 'dialog-body' });
  const heading = node('h2', { id: 'files-title' }), lead = node('p');
  const again = node('button', { type: 'button', text: 'Pick other files' }), start = node('button', { type: 'button', class: 'primary' });
  const shut = node('button', { type: 'button', text: 'Close' });
  const files = node('dialog', { id: 'files-dialog', 'aria-labelledby': 'files-title' },
    node('div', { class: 'dialog-head' }, node('div', {}, heading, lead), node('button', { type: 'button', class: 'close-x', 'aria-label': 'Close', text: '×', onclick: () => close() })),
    body, node('div', { class: 'dialog-foot' }, status, again, shut, start));
  document.body.append(files);
  let role = '', rows = [], busy = false, picking = false;
  const close = () => { if (!busy) files.close(); };
  shut.onclick = close;
  files.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
  const ready = r => r.state !== 'done' && !r.problem && r.use.checked;
  const waits = r => ready(r) && ((!r.optional && !r.month.value) || (r.map && !r.map.emd.value));
  function refresh() {
    const n = rows.filter(ready).length, open = rows.filter(waits).length;
    start.textContent = n ? `Load ${n} file${n === 1 ? '' : 's'}` : 'Load files';
    start.disabled = busy || !n || open > 0; again.disabled = shut.disabled = busy;
    if (!busy && open) status.textContent = `${open} file${open === 1 ? ' needs' : 's need'} a month${rows.some(r => r.map) ? ' or an EMD number column' : ''}.`;
    else if (!busy && /^\d+ files? needs? /.test(status.textContent)) status.textContent = '';
  }
  function columns(f, r) {
    r.map = {};
    const box = node('div', { class: 'files-columns' });
    for (const [key, label] of f.fields) {
      const s = node('select', { onchange: refresh }, new Option(key === 'emd' ? 'Choose a column' : 'Not in this file', ''), ...f.headers.map(h => new Option(h, h)));
      s.value = f.columns[key] || ''; r.map[key] = s; box.append(node('label', {}, label, s));
    }
    const known = Object.values(f.columns).filter(Boolean).length;
    return node('details', { open: !f.columns.emd || known < 3 }, node('summary', { text: f.columns.emd ? `Columns: ${known} of ${f.fields.length} recognised` : 'Choose the columns' }), box,
      f.sample.length ? node('p', { class: 'files-sample', text: 'First row: ' + f.sample[0].filter(Boolean).join(' | ') }) : null);
  }
  function drawFiles(found) {
    const word = ROLES[role].month || 'Coverage month';
    const tb = node('tbody');
    rows = found.map(f => {
      const r = { id: f.id, name: f.name, problem: f.problem, optional: f.optional, state: '' };
      r.use = node('input', { type: 'checkbox', 'aria-label': 'Load ' + f.name, onchange: refresh }); r.use.checked = !f.problem; r.use.disabled = !!f.problem;
      r.month = node('input', { type: 'month', 'aria-label': `${word} of ${f.name}`, onchange: refresh, oninput: refresh }); r.month.value = f.period || ''; r.month.disabled = !!f.problem;
      r.note = node('small', { text: f.problem || (f.note ? f.note[0].toUpperCase() + f.note.slice(1) : 'Choose the month') });
      const what = f.optional ? node('span', { text: 'From the file' }) : r.month;
      const info = node('td', {}, node('span', { class: 'file-name', text: f.name }), r.note);
      if (f.fields && !f.problem) info.append(columns(f, r));
      r.row = node('tr', { 'data-state': f.problem ? 'failed' : null }, node('td', {}, r.use), info, node('td', { text: size(f.size) }), node('td', {}, what));
      tb.append(r.row); return r;
    });
    const all = node('input', { type: 'month' });
    const many = rows.filter(r => !r.optional && !r.problem).length > 1;
    body.replaceChildren(...(many ? [node('div', { class: 'files-all' }, node('label', {}, 'Same month for every file', all),
      node('button', { type: 'button', text: 'Apply to all', onclick: () => { if (!all.value) return all.focus(); for (const r of rows) if (!r.optional && !r.problem && r.state !== 'done') r.month.value = all.value; refresh(); } }))] : []),
      node('div', { class: 'table-wrap' }, node('table', { class: 'files-list keep' }, node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'Load', style: 'width:52px' }), node('th', { scope: 'col', text: 'File' }), node('th', { scope: 'col', text: 'Size', style: 'width:86px' }), node('th', { scope: 'col', text: word, style: 'width:184px' }))), tb)));
    status.textContent = ''; refresh();
  }
  async function pickFiles(which) {
    if (picking || busy) return;
    picking = true; role = which;
    const place = document.querySelector('.page:not([hidden]) [role=status]');
    try {
      const job = await route('files-pick', { role });
      if (!job) return;
      heading.textContent = `Load ${ROLES[role].name} files`;
      lead.textContent = role === 'Exchange rates' ? 'A file with a Month column needs no month here.' : 'Check the month of each file, then load them together. The month is taken from the file name where it has one.';
      body.replaceChildren(node('p', { class: 'sub', text: 'Reading the files…' })); rows = []; status.textContent = ''; refresh();
      if (!files.open) files.showModal();
      drawFiles((await poll(job.id, status)).files);
    } catch (e) { if (files.open) status.textContent = e.message; else if (place) place.textContent = e.message; else alert(e.message); }
    finally { picking = false; }
  }
  again.onclick = () => pickFiles(role);
  start.onclick = async () => {
    const todo = rows.filter(ready); if (!todo.length) return;
    busy = true; refresh(); status.textContent = 'Starting…';
    const items = todo.map(r => ({ id: r.id, period: r.optional ? '' : r.month.value, columns: r.map ? Object.fromEntries(Object.entries(r.map).map(([k, s]) => [k, s.value])) : null }));
    try {
      const job = await route('files-load', { role, items: JSON.stringify(items) });
      const done = await poll(job.id, status);
      done.files.forEach((x, i) => {
        const r = todo[i]; r.state = x.ok ? 'done' : 'failed'; r.row.dataset.state = r.state; r.note.textContent = x.text;
        if (x.ok) { r.use.checked = false; r.use.disabled = r.month.disabled = true; r.row.querySelector('details')?.remove(); r.map = null; }
      });
      status.textContent = `${done.loaded} loaded` + (done.failed ? `, ${done.failed} not loaded: see the reason under each file.` : '.');
      if (done.loaded) document.dispatchEvent(new CustomEvent('files-loaded', { detail: role }));
    } catch (e) { status.textContent = e.message; }
    finally { busy = false; const said = status.textContent; refresh(); status.textContent = said; }
  };
  for (const b of document.querySelectorAll('[data-files]')) b.onclick = () => pickFiles(b.dataset.files);

  /* ---- register screens: search, pages, recent uploads ---- */
  function register(key, op, which, auto, after) {
    const form = el(key + '-search'), info = el(key + '-info'); let page = 0, turn = 0, query = {};
    async function load(n) {
      const mine = ++turn;
      try {
        const r = await route(op, { ...query, page: n, size: el('page-size').value }); if (mine !== turn) return;
        page = r.page; const per = Number(el('page-size').value);
        info.textContent = r.total ? `${count(page * per + 1)} to ${count(page * per + r.rows.length)} of ${count(r.total)}` : 'No matching rows';
        el(key + '-prev').disabled = !page; el(key + '-next').disabled = (page + 1) * per >= r.total;
        el(key + '-grid').replaceChildren(table(r.headers, r.rows)); if (after) after(r);
      } catch (e) { if (mine === turn) info.textContent = e.message; }
    }
    form.onsubmit = e => { e.preventDefault(); query = Object.fromEntries(new FormData(form)); load(0); };
    el(key + '-prev').onclick = () => load(page - 1); el(key + '-next').onclick = () => load(page + 1);
    document.addEventListener('files-loaded', e => { if (e.detail === which) load(0); });
    return { load, auto };
  }
  const registers = {
    emd: register('emd', 'emd-search', 'EMD', false, r => el('emd-files').replaceChildren(table(['Month', 'File', 'Rows added', 'Already registered', 'Uploaded by', 'Uploaded UTC'], r.files))),
    rates: register('rates', 'rates-search', 'Exchange rates', true),
    paid: { auto: true, load: () => browsePaid(0) },
  };

  /* ---- Settings > Storage (administrators) ---- */
  const clean = el('storage-clean'), said = el('storage-status');
  let found = null;
  async function storage(op, q, after) {
    const buttons = [el('storage-load'), el('storage-compact'), el('storage-remove'), el('storage-recheck')], was = buttons.map(b => b.disabled);
    buttons.forEach(b => { b.disabled = true; });
    try { const job = await route(op, q); const r = await poll(job.id, said); said.textContent = ''; buttons.forEach((b, i) => { b.disabled = was[i]; }); await after(r); }
    catch (e) { said.textContent = e.message; buttons.forEach((b, i) => { b.disabled = was[i]; }); }
  }
  const check = message => storage('storage-status', { days: clean.elements.days.value || 30 }, r => {
    found = r;
    el('storage-grid').replaceChildren(table(['What', 'Where', 'Files', 'Size'], [...r.rows.map(x => [x[0], x[1], count(x[2]), size(x[3])]), ['Total', '', '', size(r.total)]]));
    el('storage-compact').disabled = !r.loose; clean.hidden = false; el('storage-remove').disabled = !r.drafts;
    el('storage-remove').textContent = r.drafts ? `Remove ${count(r.drafts)} old draft${r.drafts === 1 ? '' : 's'}` : 'No old drafts';
    said.textContent = [message, r.loose ? `${count(r.loose)} stored files (${size(r.loose_bytes)}) are not compressed yet.` : '', r.drafts ? `${count(r.drafts)} unreleased drafts older than ${r.days} days take ${size(r.drafts_bytes)}.` : ''].filter(Boolean).join(' ') || 'Everything is compressed and there are no old drafts.';
  });
  el('storage-load').onclick = el('storage-recheck').onclick = () => check();
  el('storage-compact').onclick = () => storage('storage-compact', {}, r => check(`${count(r.files)} files compressed from ${size(r.before)} to ${size(r.after)}.`));
  clean.onsubmit = e => {
    e.preventDefault(); if (!found || !found.drafts) return;
    if (String(found.days) !== clean.elements.days.value) { check(); return; }
    if (!confirm(`Remove ${count(found.drafts)} drafts older than ${found.days} days that were never released? The same inputs can generate them again.`)) return;
    storage('storage-clean', { days: found.days, count: found.drafts }, r => check(`${count(r.removed)} drafts removed, ${size(r.freed)} freed.`));
  };
})();
