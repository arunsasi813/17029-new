/* The shell around the screens: menu, top bar, themes, overview, "go to" window, loading several
   files at once, and the register screens. appearance.py adds this file to index.html, after the
   page's own script, whose helpers it uses (el, make, call, route, poll, table, amount, navigate). */
(function () {
  'use strict';
  const root = document.documentElement;
  const count = n => Number(n || 0).toLocaleString();
  const month = p => /^\d{4}-\d{2}$/.test(p || '') ? new Date(p + '-15').toLocaleDateString('en-GB', { month: 'short', year: 'numeric' }) : p || '';
  const size = n => n >= 1073741824 ? (n / 1073741824).toFixed(2) + ' GB' : n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : n ? Math.max(1, Math.round(n / 1024)) + ' KB' : '–';
  const some = (n, one, many = one + 's') => `${count(n)} ${n === 1 ? one : many}`;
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

  /* A time the app keeps in UTC, as the clock of this PC shows it. */
  const when = at => { const d = new Date(String(at || '').replace(' ', 'T') + 'Z'); return isNaN(d) ? '' : `${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}, ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`; };
  window.ui = { node, count, month, size, some, openPool, when };

  /* A line under a list or a result that says which months were not searched, because they are in the archive. */
  window.archiveNote = (at, text) => {
    let p = at.nextElementSibling;
    if (!p || !p.classList.contains('archive-note')) { if (!text) return; p = node('p', { class: 'archive-note', role: 'status' }); at.after(p); }
    p.textContent = text || ''; p.hidden = !text;
  };

  /* On a narrow window each row becomes a card, with the heading beside each value. */
  function labelled(t) {
    const heads = [...t.tHead.rows[0].cells].map(c => c.textContent);
    for (const row of t.tBodies[0].rows) [...row.cells].forEach((c, i) => { if (!c.dataset.label) c.dataset.label = heads[i] || ''; });
    return t;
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

  /* ---- the three tabs ----
     Debit and Credit are the same screens for two sets of subnominals. The page works for one of them: going from one to the other
     opens it anew, so that nothing of the one can stand on a screen of the other. The Dashboard shows both, without the menu. */
  const side = root.dataset.side === 'credit' ? 'credit' : 'debit', LAND = 'home';
  const DEBIT = new Set(['input-review', 'ccd-diff', 'rates', 'lg', 'raf', 'paid', 'emd', 'tickets', 'short']);  // OF alone has a credit subnominal
  const elsewhere = id => side === 'credit' && DEBIT.has(id);
  window.openTab = async (tab, go) => {
    if (tab === 'dash') return navigate('dash');
    if (tab === side) { if (go) window.openLines(go); else navigate(LAND); return; }
    if (window.running && !await window.mayLeave()) return window.toast?.('A check is still running here. Change between Debit and Credit when it has finished.');
    root.classList.add('leaving');
    try { await route('open-tab', { tab, go: go ? JSON.stringify(go) : '', year: root.dataset.year || '' }); } catch (e) { root.classList.remove('leaving'); window.toast?.(e.message); }
  };
  for (const b of document.querySelectorAll('.top-tabs [data-tab]')) b.onclick = () => window.openTab(b.dataset.tab);
  /* Open the Exception Pool with a filter: sub, period, doc, remark. */
  window.openLines = go => {
    const f = el('pool-filter').elements; for (const k of ['sub', 'period', 'doc', 'remark', 'account']) f[k].value = go[k] || '';
    localPages.pool = leftAt = 0; if (go.case) return window.openCase(go.case); if (go.page === 'manual') return window.manualShow(go.sub, go.issue ? { issue: go.issue } : {}); navigate(go.page === 'ar-manual' ? 'ar' : go.page || 'pool'); if (go.page === 'ar-manual') window.showManual();
  };
  let begun = false;
  function begin() {
    if (begun || document.readyState === 'loading') return; begun = true;  // once all scripts are there
    let go = null; try { go = JSON.parse(root.dataset.go || 'null'); } catch (e) { /* the start of the tab then */ }
    if (go) return window.openLines(go);
    navigate(root.dataset.tab === 'dash' && !window.pageOff('dash') ? 'dash' : LAND);
  }

  window.shellOpen = id => {
    begun = true;  // whoever chose a screen before the start was ready stays on it
    root.dataset.tab = id === 'dash' ? 'dash' : side;
    for (const b of document.querySelectorAll('.top-tabs [data-tab]')) b.dataset.tab === root.dataset.tab ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current');
    const parent = el('page-' + id).dataset.parent, b = pages.find(x => x.dataset.page === (parent || id));
    if (b) {
      const group = groupOf(b);
      el('crumb-group').textContent = parent ? title(b) : group ? group.querySelector('.nav-head').textContent : '';
      el('crumb-page').textContent = parent ? el('heading-' + id).textContent : title(b);
      b.scrollIntoView({ block: 'nearest' });
    }
    hideThemes();
    if (id === 'home' || id === 'todo') overview();
    if (id === 'doc360') { window.archiveLook?.(); window.aheadShown?.(); }
    if (registers[id] && registers[id].auto) registers[id].load(0);
  };

  /* ---- what is switched off for this person (features.py): it is refused by the app in any case, and not shown here ----
     A control names its parts in data-part, and is hidden when one of them is off. SHOWS: the controls that are in the page from the start. */
  const SHOWS = {
    'home.figures': '#home-tiles,#home-month,#home-todo,#home-chart,#home-close,#home-registers,h2:has(+#home-registers)', 'inputs.load': '#upload-one', 'inputs.remove': '#input-versions',
    'generate.draft': '#append', 'generate.manual': '#month-panel', 'generate.release': '#release-box', 'pool.export': '#pool-export', 'pool.split': '#line-split-open', 'pool.splits': '#split-many', 'pool.notes': '#page-pool-notes .panel:has(#annotation-lookup)', 'pool.bulk': '#page-pool-notes .panel:has(#notes-box)',
    'entries.accounts': '#pool-ticks,#line-account-open,#annotation-account,#pool-grid .pick', 'reco.approve': '#reco-review,#reco-select-all,#reco-grid .row-detail', 'manual.match': '#manual-find,#manual-selection-bar,#manual-grid,.pager:has(>#manual-prev),#manual-commit', 'manual.impact': '#manual-impact',
    'offsets.export': '#offset-export,#detail-xlsx', 'offsets.reopen': '#reopen-panel,#offsets-grid .pick', 'ar.breakup': '#ar-clear>.actions:has([data-slot]),#ar-clear>p:first-child', 'ar.ccd': '#ar-clear>.actions:has(#ar-ccd),#ar-clear>.actions+p',
    'short.load': '#page-short .panel:has(#so-preview)', 'short.export': '#so-export', 'doc360.files': '#d360-form label:has([name=files])', 'doc360.archive': '#d360-archive',
    ...Object.fromEntries(['summary', 'remarks', 'ageing', 'period', 'dated', 'custom'].map(k => ['reports.' + k, `[data-report-open=${k}]`])), 'reports.relations': '[data-report-open=relationships]', 'reports.export': '#report-download,#period-xlsx,#period-pack,#cr-export', 'lookup.export': '#lookup-export',
    'files.save': '#export-xlsx,#pool-export,#offset-export,#detail-xlsx,#so-export,#report-download,#period-xlsx,#period-pack,#cr-export,#lookup-export,#oc-template,#opening-template,#opening-edit',
    ...Object.fromEntries([['rates', 'Exchange rates'], ['lg', 'LG'], ['raf', 'RAF'], ['paid', 'Paid Seat'], ['emd', 'EMD'], ['reissue', 'Reissue']].map(([k, name]) => [k + '.load', `[data-files="${name}"]`])),
  };
  const FEATURE = { OF: 'inputs', SLP: 'inputs', CCD: 'inputs', 'Exchange IT': 'inputs', 'Exchange rates': 'rates', LG: 'lg', RAF: 'raf', 'Paid Seat': 'paid', EMD: 'emd', Reissue: 'reissue' };
  const LOADS = [...new Set(Object.values(FEATURE))].map(k => k + '.load');
  let off = {}, closed = new Set(), denied = false, token = null;
  const hiding = node('style', { id: 'rights-css' });
  document.head.append(hiding);
  const may = window.may = part => !(part in off);
  const mayLoad = role => role === 'Any' ? LOADS.some(may) : may(FEATURE[role] + '.load');
  window.pageOff = id => id === 'year' && !root.hasAttribute('data-years') || elsewhere(id) || closed.has(id) || denied && id !== 'settings' || ['staff', 'features', 'archive', 'limits', 'maintenance', 'year'].includes(id) && window.rights?.level !== 'admin';
  /* Choices of a drop-down that are switched off go; the first of the others is chosen then. */
  function choices(select, part) {
    const all = select.all = select.all || [...select.options], left = all.filter(o => may(part + o.value));
    if (left.length === select.options.length && left.every((o, i) => o === select.options[i])) return;
    const was = select.value; select.replaceChildren(...left);
    if (left.some(o => o.value === was)) select.value = was; else { select.selectedIndex = 0; select.dispatchEvent(new Event('change')); }
  }
  window.applyRights = d => {
    off = d.off || {}; closed = new Set(d.pages || []); denied = d.level === 'denied'; token = d.token ?? ''; window.rights = d;
    const css = [...closed].map(p => `[data-page="${p}"],[data-open="${p}"]`);
    for (const k of Object.keys(off)) css.push(`[data-part~="${k}"]`, SHOWS[k]);
    if (!mayLoad('Any')) css.push('[data-files="Any"]');
    if (!['document', 'original', 'conjunction'].some(k => may('reco.' + k))) css.push('#reco-form>label,#reco-form>.forms,#reco-form [type=submit]');
    hiding.textContent = css.some(Boolean) ? css.filter(Boolean).join(',') + '{display:none!important}' : '';
    for (const b of pages) b.hidden = denied && b.dataset.page !== 'settings' || elsewhere(b.dataset.page);
    for (const g of document.querySelectorAll('.nav-group')) g.hidden = g.id === 'nav-admin' ? d.level !== 'admin' : [...g.querySelectorAll('[data-page]')].every(b => window.pageOff(b.dataset.page));
    if (Object.keys(off).length || el('reco-form').elements.basis.all) choices(el('reco-form').elements.basis, 'reco.');
    const kinds = el('checks-box').querySelector('select'); if (kinds && (Object.keys(off).length || kinds.all)) choices(kinds, 'pool.');
    const steps = document.querySelector('#page-home .steps'); steps.previousElementSibling.hidden = [...steps.querySelectorAll('[data-open]')].every(b => window.pageOff(b.dataset.open));  // its heading
    const page = document.querySelector('.page:not([hidden])').id.slice(5);
    if (!begun && !denied) begin(); else if (window.pageOff(page)) navigate(denied ? 'settings' : LAND);
    document.dispatchEvent(new CustomEvent('rights', { detail: d }));
  };
  /* The panel of users and locks asks every few seconds: an administrator may have changed what this person can do. */
  window.rightsChanged = async now => {
    if (token === null || now === token) return;
    token = now;
    try { const d = await route('settings-status', {}); if (d.token === undefined && denied) return; window.applyRights(d); window.toast?.('An administrator changed what you can do in this workspace. The menu and the screens show it now.'); if (!el('page-home').hidden || !el('page-todo').hidden) overview(); } catch (e) { /* asked again with the next change */ }
  };
  window.refreshRights = async () => { try { window.applyRights(await route('settings-status', {})); } catch (e) { /* the next change asks again */ } };
  document.addEventListener('DOMContentLoaded', () => { if (window.rights) window.applyRights(window.rights); });  // the answer came before the page was complete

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
      return node('button', { type: 'button', class: 'theme-card' + (key === 'system' ? ' theme-system' : ''), 'data-pick': key, 'aria-pressed': String(key === wanted), onclick: () => pickTheme(key) },
        picture, node('span', {}, name, node('small', { text: note })));
    }));
  }
  /* The page styles, and how a page comes in: for any theme. */
  const now = key => root.dataset[key] || { shape: 'soft', motion: 'rise' }[key];
  async function wear(key, value) {
    root.dataset[key] = value; prefs[key] = value;
    for (const b of document.querySelectorAll(`[data-${key}-pick]`)) b.setAttribute('aria-pressed', String(b.dataset[key + 'Pick'] === value));
    const failed = await save({ [key]: value }); el('theme-status').textContent = failed ? 'It changed, but could not be saved: ' + failed : '';
  }
  function shapeCards(host) {
    host.replaceChildren(...look.shapes.map(([key, name, text]) => node('button', { type: 'button', class: 'style-card', 'data-shape-pick': key, 'aria-pressed': String(key === now('shape')), title: text, onclick: () => wear('shape', key) },
      node('span', { class: 'shape-art', 'data-art': key, 'aria-hidden': 'true' }, node('i'), node('i')), node('span', {}, name, host.id ? node('small', { text }) : null))));
  }
  function motionRow() {
    const said = () => { el('motion-note').textContent = look.motions.find(m => m[0] === now('motion'))[2] + '.'; };
    el('motion-row').replaceChildren(...look.motions.map(([key, name, text]) => node('button', { type: 'button', 'data-motion-pick': key, 'aria-pressed': String(key === now('motion')), title: text, onclick: async () => {
      await wear('motion', key); said(); const page = el('page-settings'); page.hidden = true; void page.offsetWidth; page.hidden = false;  // shows what it looks like
    } }, name))); said();
  }
  function styleCards() {
    el('style-grid').replaceChildren(...look.styles.map(s => {
      const c = s.head ? { title: '#' + s.title, head: '#' + s.head, band: '#' + s.band } : { title: '#fff', head: '#e9e9e9', band: '#fff' };
      return node('button', { type: 'button', class: 'style-card', 'data-style': s.key, 'aria-pressed': String(s.key === prefs.report_style), onclick: async () => {
        const failed = await save({ report_style: s.key });
        for (const b of el('style-grid').children) b.setAttribute('aria-pressed', String(b.dataset.style === s.key));
        el('theme-status').textContent = failed || 'Exports use ' + s.name + ' from now on.';
      } }, node('span', { class: 'style-art', 'aria-hidden': 'true' }, node('i', { style: 'background:' + c.title }), node('i', { style: 'background:' + c.head }), node('i'), node('i', { style: 'background:' + c.band }), node('i')),
        node('span', {}, s.name, node('small', { text: s.head ? '' : 'No colours or report page' })));
    }));
  }
  /* Whether document numbers are numbers or text in the Excel files (report_style.py). */
  function numbersRow() {
    const said = () => { el('numbers-note').textContent = look.numbers.find(n => n[0] === prefs.document_numbers)[2] + '.'; };
    el('numbers-row').replaceChildren(...look.numbers.map(([key, name, text]) => node('button', { type: 'button', 'data-numbers-pick': key, 'aria-pressed': String(key === prefs.document_numbers), title: text, onclick: async () => {
      const was = prefs.document_numbers, failed = await save({ document_numbers: key }); if (failed) { prefs.document_numbers = was; el('theme-status').textContent = failed; return; }
      for (const b of el('numbers-row').children) b.setAttribute('aria-pressed', String(b.dataset.numbersPick === key)); said(); el('theme-status').textContent = 'Excel files use this from now on.';
    } }, name))); said();
  }
  /* The logo on the first page of the reports, for everybody (report_logo.py). */
  const logoGrid = node('div', { class: 'style-grid', role: 'group', 'aria-label': 'Logo on the reports' }), logoSaid = node('p', { role: 'status' }), logoNote = node('p', { class: 'sub' }), logoPick = node('button', { type: 'button', text: 'Choose a picture', onclick: () => pickLogo() });
  el('appearance').after(node('div', { class: 'close-panel', id: 'report-logo' }, node('h2', { text: 'Logo on the reports' }), node('p', { text: 'Shown on the first page of the Excel reports and of the Document 360 PDF, for everybody. Lists to fill in and the style Plain have no first page, so they stay without it.' }), logoGrid, node('div', { class: 'pager' }, logoPick), logoNote, logoSaid));
  async function logos(r) {
    try { r ||= await route('report-logo', {}); } catch (e) { logoSaid.textContent = e.message; return; }
    const can = window.rights?.level === 'admin' && !root.dataset.year; logoPick.hidden = !can; logoNote.textContent = can ? (r.by ? `Chosen by ${window.person(r.by)} on ${when(r.at)}.` : '') : 'Only an administrator can change it.';
    const picture = { app: r.app, own: r.own?.url }, say = { none: 'The reports have no logo.', app: 'The reports have the logo of the app from now on.', own: 'The reports have your picture from now on.' };
    logoGrid.replaceChildren(...r.kinds.filter(([k]) => k !== 'own' || r.own).map(([k, name]) => node('button', { type: 'button', class: 'style-card', 'aria-pressed': String(k === r.kind), disabled: !can && k !== r.kind, onclick: () => can && keepLogo({ kind: k }, say[k]) },
      node('span', { class: 'logo-art' }, picture[k] ? node('img', { src: picture[k], alt: '' }) : '–'), node('span', {}, name, node('small', { text: k === 'own' ? r.own.name : '' })))));
  }
  async function keepLogo(q, text) { logoSaid.textContent = 'Saving…'; try { await logos(await route('report-logo-save', q)); logoSaid.textContent = text; } catch (e) { logoSaid.textContent = e.message; } }
  /* The picture is made small here, so that every report stays small. */
  async function pickLogo() {
    logoSaid.textContent = '';
    try {
      const r = await route('report-logo-pick', {}); if (!r) return; const picture = new Image(); picture.src = r.url; await picture.decode();
      const w = picture.naturalWidth || 300, h = picture.naturalHeight || 150, part = Math.min(1, 640 / w, 200 / h), sheet = document.createElement('canvas'); sheet.width = Math.max(1, Math.round(w * part)); sheet.height = Math.max(1, Math.round(h * part));
      const pen = sheet.getContext('2d'); pen.imageSmoothingQuality = 'high'; pen.drawImage(picture, 0, 0, sheet.width, sheet.height); await keepLogo({ kind: 'own', name: r.name, data: sheet.toDataURL('image/png') }, 'The reports have this picture from now on.');
    } catch (e) { logoSaid.textContent = e.name === 'EncodingError' ? 'This picture cannot be read. Use a PNG or JPG file.' : e.message; }
  }
  /* The names of the app and the style of its Overview, for everybody (look.py). */
  const namesSaid = node('p', { role: 'status' }), namesForm = node('form', {}), styleGrid = node('div', { class: 'style-grid', role: 'group', 'aria-label': 'Style of the Overview' }), namesNote = node('p', { class: 'sub' }), namesLog = node('details', { hidden: true });
  el('appearance').after(node('div', { class: 'close-panel', id: 'app-names' }, node('h2', { text: 'Names and Overview' }), node('p', { text: 'The title and the subtitle at the top left, the name of the window, and the style of the Overview. They count for everybody. The program file, the data folder and the reports keep their names.' }), namesForm, node('h3', { text: 'Style of the Overview' }), styleGrid, namesNote, namesLog, namesSaid));
  async function appNames(r) {
    try { r ||= await route('look', {}); } catch (e) { namesSaid.textContent = e.message; return; }
    const can = window.rights?.level === 'admin' && !root.dataset.year, put = (name, label, most) => { const x = node('input', { name, maxlength: String(most), value: r[name], placeholder: r.usual[name], autocomplete: 'off', disabled: !can }); return node('label', {}, label, x); };
    namesForm.replaceChildren(node('div', { class: 'forms' }, put('title', 'Display title', 40), put('subtitle', 'Subtitle', 60), put('app', 'App name (window and task bar)', 80)), can ? node('div', { class: 'pager' }, node('button', { class: 'primary', text: 'Save the names' }), node('button', { type: 'button', text: 'As delivered', onclick: () => keepNames({ title: '', subtitle: '', app: '' }, 'The names are as delivered.') })) : '');
    styleGrid.replaceChildren(...r.styles.map(([k, name, text]) => node('button', { type: 'button', class: 'style-card', 'aria-pressed': String(k === r.overview), disabled: !can && k !== r.overview, onclick: () => can && keepNames({ overview: k }, `The Overview is shown as ${name} from now on.`) }, node('span', { class: 'home-art', 'data-art': k, 'aria-hidden': 'true' }, ...Array.from({ length: 7 }, () => node('i'))), node('span', {}, name, node('small', { text })))));
    namesNote.textContent = can ? 'Others see a change when they switch between Dashboard, Debit and Credit, or start the app again.' : 'Only an administrator can change these.'; namesLog.hidden = !r.history.length; namesLog.replaceChildren(node('summary', { text: 'Who changed what' }), table(['What', 'Set to', 'By', 'On (UTC)'], r.history.map(h => [h[0], h[1], window.person(h[2]), h[3]])));
    document.querySelector('.identity strong').textContent = r.title; document.querySelector('.identity span').textContent = r.subtitle; document.title = r.app; root.dataset.overview = r.overview;
  }
  async function keepNames(q, text) { namesSaid.textContent = 'Saving…'; try { await appNames(await route('look-save', q)); namesSaid.textContent = text; } catch (e) { namesSaid.textContent = e.message; } }
  namesForm.onsubmit = e => { e.preventDefault(); void keepNames(formValues(namesForm), 'The names are saved.'); };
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
    const shapes = node('div', { class: 'style-grid' });
    pop.replaceChildren(node('h2', { text: 'Theme' }), grid, node('h2', { text: 'Page style' }), shapes); themeCards(grid); shapeCards(shapes);
    const at = themeButton.getBoundingClientRect();
    pop.style.top = at.bottom + 8 + 'px'; pop.style.right = Math.max(12, innerWidth - at.right) + 'px';
    pop.hidden = false; themeButton.setAttribute('aria-expanded', 'true');
  };
  document.addEventListener('pointerdown', e => { if (!pop.hidden && !pop.contains(e.target) && !themeButton.contains(e.target)) hideThemes(); });
  const effects = el('effects');
  effects.onchange = () => { root.dataset.effects = effects.checked ? 'on' : 'off'; save({ effects: root.dataset.effects }); };

  window.shellPreferences = async p => {
    prefs = p; chart_.form = p.home_chart || 'columns'; paint(p.theme || 'system');
    root.dataset.rail = p.rail; root.dataset.effects = p.effects; if (p.shape) root.dataset.shape = p.shape; if (p.motion) root.dataset.motion = p.motion; effects.checked = p.effects === 'on';
    try { await appearance(); themeCards(el('theme-grid')); shapeCards(el('shape-grid')); motionRow(); styleCards(); numbersRow(); void logos(); void appNames(); } catch (e) { el('theme-status').textContent = e.message; }
  };

  /* ---- overview ---- */
  function tile(label, value, note, page, tone) {
    return node('button', { type: 'button', class: 'tile', 'data-tone': tone, onclick: () => navigate(page) }, node('span', { text: label }), node('b', { text: value }), node('small', { text: note }));
  }
  /* Open AED by accounting month: one column a month, with its figures on hover, on focus and in a table. */
  const short = n => { const a = Math.abs(n), [d, u] = a >= 1e9 ? [1e9, 'B'] : a >= 1e6 ? [1e6, 'M'] : a >= 1e4 ? [1e3, 'K'] : [1, '']; return (n / d).toLocaleString('en-GB', { maximumFractionDigits: 1 }) + u; };
  function openPool(sub, period) {
    const f = el('pool-filter').elements;
    f.sub.value = sub; f.period.value = period; f.doc.value = f.remark.value = f.account.value = ''; localPages.pool = leftAt = 0; navigate('pool');
  }
  /* The number of things to do, in the menu and on the first card of the Overview. */
  window.todoCount = () => {
    const list = el('home-todo').querySelectorAll('ul.todo>li'), n = list.length, b = document.querySelector('nav button[data-page=todo]'), chip = el('home-todo-count');
    if (n) b.dataset.count = n > 99 ? '99+' : n; else delete b.dataset.count; b.title = n ? `To do: ${n}` : 'To do';
    chip.hidden = !n; chip.replaceChildren(node('b', { text: count(n) }), n === 1 ? 'thing to do' : 'things to do'); chip.dataset.tone = el('home-todo').querySelector('li[data-tone=bad]') ? 'bad' : 'wait';
    const none = el('home-todo').querySelector('.none'); none?.remove(); if (!n) el('home-todo').append(node('p', { class: 'none', text: 'Nothing waits for you.' }));
  };
  /* The month that was released last: large, with the months of the financial year below it. */
  function lastMonth(r) {
    const box = el('home-month'); box.hidden = !r; if (!r) return;
    const text = r.opening ? 'Opening balance' : r.behind.length ? `${count(r.n)} of ${count(r.of)} subnominals` : `All ${count(r.of)} subnominals`, [name, year] = month(r.month).split(' ');
    box.replaceChildren(node('small', { text: 'Last released month' }), node('strong', {}, name, node('span', { text: year })), window.yearStrip?.(r, true) || '', node('p', { 'data-tone': r.behind.length ? 'wait' : 'good', title: r.behind.length ? 'Behind: ' + r.behind.map(([s, m]) => `${s} (${month(m)})`).join(', ') : null, text }));
  }
  /* The open balance by month, for all subnominals or some, as columns, a line, bars or a table. */
  const FORMS = [['columns', 'Columns'], ['line', 'Line'], ['bars', 'Bars'], ['table', 'Table']], chart_ = { subs: new Set(), form: 'columns', r: null };
  const fils = v => BigInt(String(v).replace('.', '')), dirhams = n => { const a = n < 0n ? -n : n; return (n < 0n ? '-' : '') + a / 100n + '.' + String(a % 100n).padStart(2, '0'); };
  const plus = (a, b) => dirhams(fils(a) + fils(b));
  function monthRows() {
    const sums = new Map(); for (const [sub, months] of Object.entries(chart_.r.by_sub)) if (!chart_.subs.size || chart_.subs.has(sub)) for (const [m, [n, v]] of Object.entries(months)) { const x = sums.get(m) || [0, 0n]; sums.set(m, [x[0] + n, x[1] + fils(v)]); }
    const all = [...sums].sort(), late = all.slice(-chart_.r.months), early = all.slice(0, -chart_.r.months).map(x => x[1]);
    return [...(early.length ? [['Earlier', early.reduce((n, x) => n + x[0], 0), dirhams(early.reduce((n, x) => n + x[1], 0n))]] : []), ...late.map(([m, [n, v]]) => [m, n, dirhams(v)])];
  }
  function monthChart(r) {
    const box = el('home-chart'); chart_.r = r; box.hidden = r.ageing.length < 2; if (box.hidden) return box.replaceChildren();
    const subs = Object.keys(r.by_sub); for (const s of chart_.subs) if (!subs.includes(s)) chart_.subs.delete(s);
    const rows = monthRows(), total = rows.reduce((n, x) => [n[0] + x[1], n[1] + fils(x[2])], [0, 0n]), again = () => { const at = box.contains(document.activeElement) && document.activeElement.textContent; monthChart(chart_.r); if (at) [...box.querySelectorAll('button')].find(b => b.textContent === at)?.focus(); };
    const pick = subs.length < 2 ? null : node('div', { class: 'chip-row slicer', role: 'group', 'aria-label': 'Subnominals in the chart' }, node('button', { type: 'button', text: 'All', 'aria-pressed': String(!chart_.subs.size), onclick: () => { chart_.subs.clear(); again(); } }),
      ...subs.map(s => node('button', { type: 'button', text: s, 'aria-pressed': String(chart_.subs.has(s)), onclick: () => { chart_.subs.has(s) ? chart_.subs.delete(s) : chart_.subs.add(s); if (chart_.subs.size === subs.length) chart_.subs.clear(); again(); } })));
    const forms = node('div', { class: 'chip-row seg', role: 'group', 'aria-label': 'Show as' }, ...FORMS.map(([k, text]) => node('button', { type: 'button', text, 'aria-pressed': String(k === chart_.form), onclick: () => { chart_.form = k; route('save-appearance', { home_chart: k }).catch(() => { }); again(); } })));
    const body = !rows.length ? node('p', { text: 'Nothing is open in this choice.' }) : chart_.form === 'table' ? table(['Accounting month', 'Open lines', 'AED'], rows) : chart_.form === 'bars' ? monthBars(rows) : monthPlot(rows, chart_.form === 'line');
    box.replaceChildren(node('div', { class: 'chart-head' }, node('div', {}, node('h2', { id: 'home-chart-title', text: 'Open balance by month' }), node('p', { text: `${chart_.subs.size ? [...chart_.subs].sort().join(', ') : 'All subnominals'}: AED ${amount(dirhams(total[1]))} in ${count(total[0])} open and pending lines. Select a month to see them.` })), forms), pick || '', body,
      chart_.form === 'table' ? '' : node('details', { class: 'month-figures' }, node('summary', { text: 'Show the figures' }), table(['Accounting month', 'Open lines', 'AED'], rows)));
  }
  const ofMonth = r => r[0] === 'Earlier' ? navigate('reports') : openPool(chart_.subs.size === 1 ? [...chart_.subs][0] : '', r[0]), saidOf = r => `${r[0] === 'Earlier' ? 'Earlier months' : month(r[0])}: ${amount(r[2])} AED, ${count(r[1])} lines. ${r[0] === 'Earlier' ? 'Open the ageing report' : 'Open these lines'}`;
  const inShort = r => r[0] === 'Earlier' ? r[0] : new Date(r[0] + '-15').toLocaleDateString('en-GB', { month: 'short', year: '2-digit' });
  /* Names down, a bar for each month from a common zero. */
  function monthBars(rows) {
    const values = rows.map(r => Number(r[2])), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, part = v => (v / span * 100).toFixed(2) + '%';
    return node('div', { class: 'home-bars' }, ...rows.map((r, i) => node('button', { type: 'button', 'aria-label': saidOf(r), onclick: () => ofMonth(r) }, node('span', { text: inShort(r) }), node('i', {}, node('b', { style: `left:${part(Math.min(values[i], 0) - low)};width:${part(Math.abs(values[i]))}` })), node('em', { text: amount(r[2]) }), node('small', { text: `${count(r[1])} lines` }))));
  }
  function monthPlot(rows, line) {
    // One scale with a zero line: a month can have a credit balance.
    const values = rows.map(r => Number(r[2])), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, unit = 10 ** Math.floor(Math.log10(span / 3));
    const step = [1, 2, 2.5, 5, 10].map(x => x * unit).find(x => x * 4 >= span), first = Math.floor(low / step), last = Math.max(first + 1, Math.ceil(high / step));
    const ticks = Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step), bottom = ticks[0], range = ticks[ticks.length - 1] - bottom;
    const part = v => (v / range * 100).toFixed(2) + '%', at = v => 'bottom:' + part(v - bottom), tip = node('div', { class: 'month-tip', role: 'status', hidden: true });
    const show = (bar, r) => {
      tip.replaceChildren(node('strong', { text: amount(r[2]) + ' AED' }), `${r[0] === 'Earlier' ? 'All earlier months' : month(r[0])}: ${count(r[1])} open line${r[1] === 1 ? '' : 's'}`);
      tip.hidden = false;
      const room = chart.getBoundingClientRect(), b = bar.getBoundingClientRect(), w = tip.offsetWidth;
      tip.style.left = Math.max(0, Math.min(room.width - w, b.left - room.left + b.width / 2 - w / 2)) + 'px';
    };
    const hide = () => { tip.hidden = true; };
    const bars = rows.map((r, i) => {
      const v = values[i], bar = node('button', { type: 'button', class: 'month-bar', 'aria-label': saidOf(r), onclick: () => ofMonth(r) }, line ? node('u', { style: at(v) }) : v ? node('b', { class: v < 0 ? 'below' : null, style: `${at(Math.min(v, 0))};height:${part(Math.abs(v))}` }) : null);
      bar.addEventListener('pointerenter', () => show(bar, r)); bar.addEventListener('focus', () => show(bar, r));
      bar.addEventListener('pointerleave', hide); bar.addEventListener('blur', hide);
      return bar;
    });
    let path = null;
    if (line) {
      const ns = 'http://www.w3.org/2000/svg', x = i => ((i + .5) / rows.length * 100).toFixed(2), y = v => (100 - (v - bottom) / range * 100).toFixed(2), points = values.map((v, i) => `${x(i)},${y(v)}`), make_ = (tag, props) => { const e = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(props)) e.setAttribute(k, v); return e; };
      path = make_('svg', { viewBox: '0 0 100 100', preserveAspectRatio: 'none', 'aria-hidden': 'true', class: 'month-line' }); path.append(make_('polygon', { points: `${x(0)},${y(0)} ${points.join(' ')} ${x(rows.length - 1)},${y(0)}` }), make_('polyline', { points: points.join(' ') }));
    }
    const chart = node('div', { class: 'month-chart' },
      node('div', { class: 'month-axis', 'aria-hidden': 'true' }, ...ticks.map(v => node('span', { style: at(v), text: short(v) }))),
      node('div', { class: 'month-plot' }, ...ticks.map(v => node('i', { class: v ? null : 'zero', style: at(v) })), path || '', ...bars),
      node('div', { class: 'month-names', 'aria-hidden': 'true' }, ...rows.map(r => node('span', { text: inShort(r) }))), tip);
    return chart;
  }
  /* Where the close of each subnominal stands. */
  function closeStatus(rows, latest) {
    const box = el('home-close'), months = p => Number(p.slice(0, 4)) * 12 + Number(p.slice(5, 7));
    box.hidden = !rows.length;
    if (box.hidden) return box.replaceChildren();
    const stand = r => {
      if (!r.active) return ['Inactive', 'off'];
      const late = months(latest) - months(r.last);
      return late > 0 ? [`${late} month${late === 1 ? '' : 's'} behind`, 'wait'] : ['Up to date', ''];
    };
    const heads = [['Subnominal'], ['Close'], ['Last month'], ['Open lines', 1], ['Open AED', 1], ['Oldest open'], ['Receivables pending', 1], ['Proposals', 1], ['Differences to post', 1], ['OF minus pool AED', 1]];
    const number = n => node('td', { class: 'amount', text: n ? count(n) : '–' });
    box.replaceChildren(node('h2', { id: 'home-close-title', text: 'Subnominals' }), node('p', { text: 'Select a subnominal to see its open lines. "Behind" compares its last month with the latest month closed for any active subnominal.' }),
      node('div', { class: 'table-wrap' }, node('table', {}, node('thead', {}, node('tr', {}, ...heads.map(([h, right]) => node('th', { scope: 'col', class: right ? 'amount' : null, text: h })))),
        node('tbody', {}, ...rows.map(r => {
          const [text, tone] = stand(r);
          return node('tr', {}, node('td', {}, node('button', { type: 'button', class: 'link-cell', text: r.sub, onclick: () => openPool(r.sub, '') })), node('td', {}, node('span', { class: 'stand', 'data-tone': tone || null, text })),
            node('td', { class: 'solid', text: month(r.last) }), number(r.open), node('td', { class: 'amount', text: amount(r.net) }), node('td', { class: 'solid', text: month(r.oldest) || '–' }), number(r.pending), number(r.proposals), number(r.waiting),
            node('td', { class: 'amount' }, Number(r.gap) ? node('button', { type: 'button', class: 'link-cell', text: amount(r.gap), title: 'See what the difference is made of', onclick: () => window.openGap(r.sub) }) : '–'));
        })))));
    labelled(box.querySelector('table')); fits(box.querySelector('.table-wrap'));
  }
  async function overview() {
    try {
      const r = await route('overview', {});
      if (r.hidden) { el('home-line').textContent = 'Choose a screen in the menu.'; return; }
      el('home-line').textContent = r.released ? 'Exceptions, reconciliations and registers in one place.' : 'No month has been released yet. Load the monthly files to begin.';
      el('heading-home').textContent = document.querySelector('.identity span').textContent; lastMonth(r.release);
      const a = r.amounts, lines = (n, one, more = one + 's') => `${count(n)} ${n === 1 ? one : more}`, aed = x => node('b', {}, node('small', { text: 'AED' }), amount(x[1])), cards = [];
      if (a.open) { const docs = node('span', { class: 'beside' }), t = tile('Open exceptions', '', lines(a.open[0], 'line'), 'pool'); t.querySelector('b').replaceWith(node('b', {}, node('small', { text: 'AED' }), amount(a.open[1]), docs)); cards.push(t); route('overview-documents', {}).then(x => { docs.textContent = ` (${count(x.documents)})`; docs.title = lines(x.documents, 'document'); }, () => { }); }
      if (a.ar) { const both = [plus(a.ar[1], a.manual[1])], t = tile('Receivables pending', '', [lines(a.ar[0], 'invoice'), a.manual[0] ? lines(a.manual[0], 'manual item') : ''].filter(Boolean).join(' and '), 'ar', a.ar[0] + a.manual[0] ? 'wait' : ''); t.querySelector('b').replaceWith(aed([0, both[0]])); cards.push(t); }
      const gaps = r.close.filter(x => x.active && x.gap !== null), differ = gaps.filter(x => Number(x.gap)), post = r.waiting === null ? null : `To post: ${lines(r.waiting, 'difference')}, AED ${amount(r.post)}`;
      if (gaps.length) { const t = tile('OF minus open pool', '', differ.length ? `${count(differ.length)} of ${lines(gaps.length, 'subnominal')} ${differ.length === 1 ? 'differs' : 'differ'}` : 'Every subnominal agrees with OF', 'pool-gap', differ.length ? 'wait' : ''); t.querySelector('b').replaceWith(aed([0, gaps.map(x => x.gap).reduce(plus, '0.00')])); if (post) t.append(node('small', { class: 'post', text: post })); cards.push(t); }
      else if (post) cards.push(tile('Differences to post', count(r.waiting), 'Manual reco impact pool', 'manual', r.waiting ? 'wait' : ''));
      if (r.proposals !== null) cards.push(tile('Proposals to review', count(r.proposals), 'Mixed-source matches', 'reco', r.proposals ? 'wait' : ''));
      el('home-tiles').replaceChildren(...cards);
      window.homeTodo(r.todo);
      const latest = {};
      for (const [role, [, m]] of Object.entries(r.inputs)) if (m) (latest[m] = latest[m] || []).push(role);
      el('step-inputs').textContent = Object.keys(latest).sort().reverse().map(m => `${month(m)}: ${latest[m].join(', ')}`).join('; ') || 'OF, SLP, CCD and Exchange IT';
      const reg = (key, page) => { const v = r.registers[key]; return v ? [tile(key, v[0] ? month(v[1]) : 'Empty', v[0] ? `${count(v[0])} file${v[0] === 1 ? '' : 's'}` : 'No files loaded', page)] : []; };
      el('home-registers').replaceChildren(...reg('LG', 'lg'), ...reg('RAF', 'raf'), ...reg('Paid Seat', 'paid'), ...reg('EMD', 'emd'), ...reg('Reissue', 'tickets'),
        ...reg('Short / Over', 'short'), ...(r.rates ? [tile('Exchange rates', r.rates[1] ? month(r.rates[1]) : 'Empty', r.rates[0] ? `${count(r.rates[0])} currencies` : 'No rates loaded', 'rates')] : []));
      monthChart(r);
      closeStatus(r.close, r.close.filter(x => x.active).map(x => x.last).sort().pop() || '');
      el('home-status').textContent = '';
    } catch (e) { el('home-status').textContent = e.message; }
  }

  /* ---- go to a screen or action (Ctrl K) ---- */
  const list = node('div', { id: 'jump-list', role: 'listbox', 'aria-label': 'Screens and actions', hidden: true });
  const field = node('input', { type: 'text', placeholder: 'Go to a screen or an action', 'aria-label': 'Screen or action', 'aria-controls': 'jump-list', autocomplete: 'off', spellcheck: 'false', tabindex: '-1' });
  const jump = el('jump'), jumpButton = el('jump-open'); jump.append(field, list);
  let shown = [], at = 0;
  function actions() {
    const tabs = [['dash', 'Dashboard'], ['debit', 'Debit'], ['credit', 'Credit']].filter(([k]) => k !== root.dataset.tab && (k !== 'dash' || !window.pageOff('dash'))).map(([k, text]) => ({ text, note: 'Tab', run: () => window.openTab(k) }));
    const out = pages.filter(b => !window.pageOff(b.dataset.page)).map(b => ({ text: title(b), note: groupOf(b) ? groupOf(b).querySelector('.nav-head').textContent : '', run: () => navigate(b.dataset.page) }));
    for (const p of document.querySelectorAll('.page[data-parent]')) {
      const above = pages.find(b => b.dataset.page === p.dataset.parent); if (window.pageOff(p.id.slice(5)) || window.pageOff(p.dataset.parent)) continue;
      out.push({ text: p.querySelector('h1').textContent, note: title(above), run: () => navigate(p.id.slice(5)) });
    }
    if (mayLoad('Any')) out.push({ text: 'Load files of any kind', note: 'Action', run: () => pickFiles('Any') });
    for (const role of Object.keys(ROLES)) if (role !== 'Any' && mayLoad(role)) out.push({ text: `Load ${ROLES[role].name} files`, note: 'Action', run: () => pickFiles(role) });
    for (const [key, name] of look ? look.themes : []) out.push({ text: 'Theme: ' + name, note: 'Appearance', run: () => pickTheme(key) });
    return [...tabs, ...out];
  }
  function draw() {
    const words = field.value.toLowerCase().split(/\s+/).filter(Boolean);
    shown = actions().filter(a => words.every(w => (a.text + ' ' + a.note).toLowerCase().includes(w)));
    at = Math.max(0, Math.min(at, shown.length - 1));
    list.replaceChildren(...(shown.length ? shown.map((a, i) => node('button', { type: 'button', role: 'option', tabindex: '-1', 'aria-selected': i === at, onclick: () => go(i) }, a.text, node('small', { text: a.note }))) : [node('p', { class: 'sub', style: 'padding:6px 12px', text: 'Nothing matches.' })]));
    list.children[at]?.scrollIntoView({ block: 'nearest' });
  }
  const open = () => jump.classList.contains('open');
  function closeJump() { jump.classList.remove('open'); list.hidden = true; field.tabIndex = -1; field.value = ''; jumpButton.setAttribute('aria-expanded', 'false'); }
  function go(i) { const a = shown[i]; closeJump(); if (a) a.run(); }
  function openJump() {
    if (document.querySelector('dialog[open]')) return;
    if (open()) { closeJump(); return jumpButton.focus(); }
    at = 0; jump.classList.add('open'); list.hidden = false; field.tabIndex = 0; jumpButton.setAttribute('aria-expanded', 'true'); draw(); field.focus();
  }
  field.oninput = () => { at = 0; draw(); };
  field.onkeydown = e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); at += e.key === 'ArrowDown' ? 1 : -1; draw(); }
    else if (e.key === 'Enter') { e.preventDefault(); go(at); }
    else if (e.key === 'Escape') { e.preventDefault(); closeJump(); jumpButton.focus(); }
  };
  document.addEventListener('pointerdown', e => { if (open() && !jump.contains(e.target)) closeJump(); });
  jump.addEventListener('focusout', e => { if (open() && e.relatedTarget && !jump.contains(e.relatedTarget)) closeJump(); });
  el('jump-open').onclick = openJump;
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openJump(); }
    if (e.key === 'Escape' && !pop.hidden) { hideThemes(); themeButton.focus(); }
  });

  /* ---- load several files, a month for each ---- */
  const ROLES = {
    Any: { name: '' },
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
  // The kinds a file can be when any files are picked. several: takes a list of months; subs: can be for one subnominal.
  const KINDS = [['OF', 'OF', { several: true, subs: true }], ['SLP', 'SLP', { subs: true, must: true }], ['SLP|interim', 'SLP, interim', { subs: true, must: true }], ['CCD', 'CCD4009', {}], ['CCD|interim', 'CCD4009, interim', {}], ['CCD|difference', 'CCD4009, difference', {}],
    ['Exchange IT', 'Exchange IT', { several: true }], ['Exchange rates', 'Exchange rates', {}], ['LG', 'LG', {}], ['RAF', 'RAF', {}], ['Paid Seat', 'Paid Seat', {}], ['EMD', 'EMD', {}], ['Reissue', 'Reissue', {}]];
  // A rate file has its months in a column, or takes one here. Until its headings are known (offer), both are possible.
  const kindOf = r => {
    // An EMD file has its months in a column too, unless that column is taken off below.
    if ((r.kind ? r.kind.value : role) === 'EMD') return { optional: !!(r.optional && r.map?.month?.value) };
    if (!r.kind) return { optional: r.optional };
    if (r.kind.value === 'Exchange rates') return r.known === 'Exchange rates' ? { optional: r.optional } : { optional: true, offer: true };
    return (KINDS.find(k => k[0] === r.kind.value) || [])[2];
  };
  const MONTHS_LIST = /^\s*20\d\d-(0[1-9]|1[0-2])(\s*,\s*20\d\d-(0[1-9]|1[0-2]))*\s*$/;
  const waits = r => {
    if (!ready(r)) return '';
    const k = kindOf(r); if (!k) return 'a type';
    const value = r.month.value.trim();
    if (!k.optional && !value) return 'a month';
    if (k.several && !MONTHS_LIST.test(value)) return 'months such as 2026-09, 2026-10';
    if (k.must && !r.subs.value.trim()) return 'a subnominal';
    return r.map && (!r.kind || r.kind.value === 'EMD') && !r.map.emd.value ? 'an EMD number column' : '';
  };
  /* A CCD or SLP file of a month that is not closed yet is interim, and becomes official again with a month that is (closing_day.py). */
  function early(r) {
    if (!r.kind) return; const [role_, how] = r.kind.value.split('|'), text = how === 'difference' ? '' : window.closingSays?.(role_, r.month.value) || '';
    if (text && how !== 'interim' && [...r.kind.options].some(o => o.value === role_ + '|interim')) { r.kind.value = role_ + '|interim'; r.turned = true; } else if (!text && r.turned && how === 'interim') { r.kind.value = role_; r.turned = false; }
    r.early.hidden = !text; r.early.textContent = text;
  }
  function refresh() {
    rows.forEach(early);
    const n = rows.filter(ready).length, needs = rows.map(waits).filter(Boolean), open = needs.length;
    start.textContent = n ? `Load ${n} file${n === 1 ? '' : 's'}` : 'Load files';
    start.disabled = busy || !n || open > 0; again.disabled = shut.disabled = busy;
    if (!busy && open) status.textContent = `${open} file${open === 1 ? ' needs' : 's need'} ${[...new Set(needs)].join(' or ')}.`;
    else if (!busy && /^\d+ files? needs? /.test(status.textContent)) status.textContent = '';
  }
  function columns(f, r) {
    r.map = {};
    const box = node('div', { class: 'files-columns' });
    for (const [key, label] of f.fields) {
      const s = node('select', { onchange: () => { r.shape?.(); refresh(); } }, new Option(key === 'emd' ? 'Choose a column' : 'Not in this file', ''), ...f.headers.map(h => new Option(h, h)));
      s.value = f.columns[key] || ''; r.map[key] = s; box.append(node('label', {}, label, s));
    }
    const known = Object.values(f.columns).filter(Boolean).length;
    return node('details', { open: !f.columns.emd || known < 3 }, node('summary', { text: f.columns.emd ? `Columns: ${known} recognised` : 'Choose the columns' }), box,
      f.sample.length ? node('p', { class: 'files-sample', text: 'First row: ' + f.sample[0].filter(Boolean).join(' | ') }) : null);
  }
  function drawFiles(found) {
    const word = ROLES[role].month || 'Coverage month', any = role === 'Any';
    const tb = node('tbody');
    rows = [];
    rows = found.map(f => {
      const r = { id: f.id, name: f.name, problem: f.problem, optional: f.optional, known: f.role, state: '' };
      r.use = node('input', { type: 'checkbox', 'aria-label': 'Load ' + f.name, onchange: refresh }); r.use.checked = !f.problem; r.use.disabled = !!f.problem;
      r.month = node('input', { 'aria-label': `${word} of ${f.name}`, onchange: refresh, oninput: refresh }); r.month.disabled = !!f.problem;
      r.note = node('small', { text: f.problem || (f.note ? f.note[0].toUpperCase() + f.note.slice(1) : 'Choose the month') });
      r.early = node('small', { class: 'block early', role: 'status', hidden: true });
      const info = node('td', {}, node('span', { class: 'file-name', text: f.name }), r.note, r.early), when = node('td');
      const map = f.fields && !f.problem ? columns(f, r) : null;
      if (map) info.append(map);
      if (any) {
        r.kind = node('select', { 'aria-label': 'Type of ' + f.name, onchange: () => shape() }, new Option('Choose', ''), ...KINDS.filter(k => mayLoad(k[0].split('|')[0])).map(k => new Option(k[1], k[0]))); r.kind.value = (f.role || '') + (f.kind ? '|' + f.kind : ''); r.kind.disabled = !!f.problem;
        r.subs = node('input', { type: 'text', 'aria-label': 'Subnominal of ' + f.name, oninput: refresh, spellcheck: 'false' }); r.subs.value = f.subs || '';
      }
      function shape() {
        const k = kindOf(r) || {}, value = r.month.value || f.period || '';
        r.month.type = k.several ? 'text' : 'month'; r.month.placeholder = k.several ? '2026-09, 2026-10' : '';
        r.month.value = k.several ? value : value.split(',')[0].trim();
        if (f.optional && map) r.note.textContent = k.optional ? f.note[0].toUpperCase() + f.note.slice(1) : 'Choose the month';
        when.replaceChildren(k.optional && !k.offer ? node('span', { text: 'From the file' }) : r.month, ...(k.offer ? [node('small', { text: 'Only if the file has no Month column' })] : []));
        if (any && k.subs) { r.subs.placeholder = k.must ? 'M164' : 'All subnominals'; when.append(r.subs); }
        if (map) map.hidden = any && r.kind.value !== 'EMD';
        refresh();
      }
      r.shape = shape; shape();
      r.row = node('tr', { 'data-state': f.problem ? 'failed' : null }, node('td', {}, r.use), info, any ? node('td', {}, r.kind) : null, node('td', { text: size(f.size) }), when);
      tb.append(r.row); return r;
    });
    const all = node('input', { type: 'month' });
    const takes = r => !(kindOf(r) || {}).optional && !r.problem && r.state !== 'done';
    const many = rows.filter(takes).length > 1;
    body.replaceChildren(...(many ? [node('div', { class: 'files-all' }, node('label', {}, 'Same month for every file', all),
      node('button', { type: 'button', text: 'Apply to all', onclick: () => { if (!all.value) return all.focus(); for (const r of rows) if (takes(r)) r.month.value = all.value; refresh(); } }))] : []),
      node('div', { class: 'table-wrap' }, node('table', { class: 'files-list keep' }, node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'Load', style: 'width:52px' }), node('th', { scope: 'col', text: 'File' }), any ? node('th', { scope: 'col', text: 'Type', style: 'width:186px' }) : null, node('th', { scope: 'col', text: 'Size', style: 'width:86px' }), node('th', { scope: 'col', text: any ? 'Month and subnominal' : word, style: 'width:190px' }))), tb)));
    status.textContent = ''; refresh();
  }
  async function pickFiles(which) {
    if (picking || busy) return;
    picking = true; role = which;
    const place = document.querySelector('.page:not([hidden]) [role=status]');
    try {
      if (role === 'Any') await window.closingLook?.();
      const job = await route('files-pick', { role });
      if (!job) return;
      heading.textContent = role === 'Any' ? 'Load files' : `Load ${ROLES[role].name} files`;
      lead.textContent = role === 'Any' ? 'Each file is recognised by its content. Check its type and month, then load them together.' : role === 'Exchange rates' ? 'A file with a Month column needs no month here.' : role === 'EMD' ? 'The month of each row is taken from the column Month of Uplift. A file without it needs a month here.' : 'Check the month of each file, then load them together. The month is taken from the file name where it has one.';
      body.replaceChildren(node('p', { class: 'sub', text: 'Reading the files…' })); rows = []; status.textContent = ''; refresh();
      if (!files.open) files.showModal();
      drawFiles((await poll(job.id, status)).files);
    } catch (e) { if (files.open) status.textContent = e.message; else if (place) place.textContent = e.message; else alert(e.message); }
    finally { picking = false; }
  }
  /* What an OF file says about the entries that wait for their document number. */
  function foundEntries(found) {
    if (!found?.length) return '';
    document.dispatchEvent(new Event('entries-found'));
    return ` ${some(found.length, 'entry was', 'entries were')} found in OF: ${found.slice(0, 4).map(x => `${x[0]} is ${x[1]}`).join(', ')}${found.length > 4 ? ' and others' : ''}.`;
  }
  window.foundEntries = foundEntries;
  again.onclick = () => pickFiles(role);
  start.onclick = async () => {
    const todo = rows.filter(ready); if (!todo.length) return;
    busy = true; refresh(); status.textContent = 'Starting…';
    const items = todo.map(r => {
      const k = kindOf(r), [is, kind] = r.kind ? r.kind.value.split('|') : [role];
      return { id: r.id, role: is, kind, subs: k.subs ? r.subs.value : '', period: k.optional && !k.offer ? '' : r.month.value, columns: r.map && is === 'EMD' ? Object.fromEntries(Object.entries(r.map).map(([c, s]) => [c, s.value])) : null };
    });
    try {
      const job = await route('files-load', { role, items: JSON.stringify(items) });
      const done = await poll(job.id, status);
      done.files.forEach((x, i) => {
        const r = todo[i]; r.state = x.ok ? 'done' : 'failed'; r.row.dataset.state = r.state; r.note.textContent = x.text;
        if (x.ok) { r.use.checked = false; for (const input of r.row.querySelectorAll('input,select')) input.disabled = true; r.row.querySelector('details')?.remove(); r.map = null; }
      });
      status.textContent = `${done.loaded} loaded` + (done.failed ? `, ${done.failed} not loaded: see the reason under each file.` : '.') + foundEntries(done.entries);
      const loaded = new Set(items.filter((_, i) => done.files[i].ok).map(x => x.role));
      for (const one of loaded) document.dispatchEvent(new CustomEvent('files-loaded', { detail: one }));
      if (!el('page-home').hidden || !el('page-todo').hidden) overview();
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
        const made = table(r.headers, r.rows); if (key === 'emd') made.querySelector('table')?.classList.add('snug');  // several short codes beside a long file name
        el(key + '-grid').replaceChildren(made); window.archiveNote(info.closest('.pager'), r.note); if (after) after(r);
      } catch (e) { if (mine === turn) info.textContent = e.message; }
    }
    form.onsubmit = e => { e.preventDefault(); query = Object.fromEntries(new FormData(form)); load(0); };
    el(key + '-prev').onclick = () => load(page - 1); el(key + '-next').onclick = () => load(page + 1);
    document.addEventListener('files-loaded', e => { if (e.detail === which) load(0); });
    return { load, auto };
  }
  const registers = {
    emd: register('emd', 'emd-search', 'EMD', false),
    rates: register('rates', 'rates-search', 'Exchange rates', true),
    paid: { auto: true, load: () => browsePaid(0) },
  };

  /* ---- the files of each register: correct a month, remove one, export the rows ---- */
  const KEYS = { LG: 'lg', RAF: 'raf', 'Paid Seat': 'paid', EMD: 'emd', Reissue: 'ticket', 'Exchange rates': 'rates' };
  const change = node('dialog', { id: 'register-dialog', 'aria-labelledby': 'register-title' });
  document.body.append(change);
  function ask(role, f, op, after) {
    const removing = op === 'register-remove', said = node('p', { role: 'status', 'aria-live': 'polite' });
    const when = node('input', { type: 'month', required: true, value: f.period }), why = node('input', { type: 'text', required: true, maxlength: '500' });
    const go = node('button', { class: removing ? 'danger' : 'primary', text: removing ? 'Remove file' : 'Change month' }), stop = node('button', { type: 'button', text: 'Cancel', onclick: () => change.close() });
    const form = node('form', { onsubmit: async e => {
      e.preventDefault(); go.disabled = stop.disabled = true; said.textContent = 'Working…';
      try {
        const got = await route(op, { role, id: f.id, reason: why.value, ...(removing ? {} : { period: when.value }) });
        const text = got && got.id ? await poll(got.id, said) : got;
        change.close(); document.dispatchEvent(new CustomEvent('files-loaded', { detail: role })); after(text);
      } catch (error) { said.textContent = error.message; go.disabled = stop.disabled = false; }
    } }, node('div', { class: 'dialog-body' }, removing ? null : node('label', {}, 'Month', when), node('label', {}, 'Reason', why)), node('div', { class: 'dialog-foot' }, said, stop, go));
    change.replaceChildren(node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { id: 'register-title', text: removing ? 'Remove a file' : 'Change the month of a file' }),
      node('p', { text: removing ? `${f.name}: its ${count(f.rows)} rows leave the register. The original file is kept.` : `${f.name}: ${count(f.rows)} rows, now in ${month(f.period)}.` }))), form);
    change.showModal(); (removing ? why : when).focus();
  }
  change.addEventListener('cancel', e => { if (change.querySelector('.dialog-foot button:disabled')) e.preventDefault(); });
  for (const [role, key] of Object.entries(KEYS)) {
    let mayChange = false;
    const form = el(key + '-search'), panel = form.closest('.panel'), said = node('p', { role: 'status', 'aria-live': 'polite' }), grid = node('div');
    const box = node('details', { class: 'loaded-files' }, node('summary', { text: 'Loaded files' }), said, grid);
    panel.after(box);
    let turn = 0;
    async function show(message) {
      const mine = ++turn;
      try {
        const [r, access] = await Promise.all([route('register-files', { role }), route('settings-status', {})]);
        if (mine !== turn) return;
        mayChange = may(FEATURE[role] + '.correct') && (access.level === 'admin' || (access.upload && access.level !== 'viewer'));
        said.textContent = message || (r.files.length ? '' : 'No files are loaded.');
        const repeated = r.files.some(f => f.repeated != null);
        const act = (f, text, op) => node('button', { type: 'button', text, 'aria-label': `${text} ${f.name}`, onclick: () => ask(role, f, op, show) });
        grid.replaceChildren(...(r.files.length ? [node('div', { class: 'table-wrap' }, node('table', { class: 'keep' }, node('thead', {}, node('tr', {},
          ...['Month', 'File', 'Rows', ...(repeated ? ['Already registered'] : []), 'Loaded by', 'Loaded', ...(mayChange ? ['Correct'] : [])].map(h => node('th', { scope: 'col', class: /^(Rows|Already registered)$/.test(h) ? 'amount' : null, text: h })))),
          node('tbody', {}, ...r.files.map(f => node('tr', {}, node('td', { text: f.period.includes(' to ') ? f.period : month(f.period) }), node('td', {}, f.name, f.archived ? node('span', { class: 'chip archived', text: 'In the archive' }) : null), node('td', { class: 'amount', text: count(f.rows) }),
            repeated ? node('td', { class: 'amount', text: count(f.repeated) }) : null, node('td', { text: person(f.by) }), node('td', { text: when(f.at) }),
            mayChange ? node('td', { class: 'row-actions' }, ...f.archived ? [] : [f.period.includes(' to ') ? null : act(f, 'Month', 'register-month'), act(f, 'Remove', 'register-remove')].filter(Boolean)) : null)))))] : []),
          ...(r.changes.length ? [node('details', {}, node('summary', { text: 'Corrections made' }), table(['UTC', 'File', 'Change', 'Reason', 'By'], r.changes))] : []));
        if (r.files.length) fits(grid.firstElementChild);
      } catch (e) { said.textContent = e.message; }
    }
    box.ontoggle = () => { if (box.open && !grid.children.length) show(); };
    document.addEventListener('files-loaded', e => { if (e.detail === role && box.open) show(); else if (e.detail === role) grid.replaceChildren(); });
    const save = node('button', { type: 'button', text: 'Export to Excel', 'data-part': FEATURE[role] + '.export files.save', onclick: async () => {
      const info = panel.querySelector('.pager [role=status]'), was = info.textContent; save.disabled = true;
      try { const job = await route('register-export', { role, ...Object.fromEntries(new FormData(form)) }); if (job) { const r = await poll(job.id, info); info.textContent = `Saved ${r.file}, ${count(r.rows)} rows.`; } else info.textContent = was; }
      catch (e) { info.textContent = e.message; } finally { save.disabled = false; }
    } });
    form.querySelector('.forms').append(save);
  }

  /* ---- Settings > Storage (administrators) ---- */
  const clean = el('storage-clean'), said = el('storage-status');
  let found = null;
  async function storage(op, q, after) {
    const buttons = [el('storage-load'), el('storage-compact'), el('storage-remove'), el('storage-backups'), el('storage-recheck')], was = buttons.map(b => b.disabled);
    buttons.forEach(b => { b.disabled = true; });
    try { const job = await route(op, q); const r = await poll(job.id, said); said.textContent = ''; buttons.forEach((b, i) => { b.disabled = was[i]; }); await after(r); }
    catch (e) { said.textContent = e.message; buttons.forEach((b, i) => { b.disabled = was[i]; }); }
  }
  const check = message => storage('storage-status', { days: clean.elements.days.value || 30 }, r => {
    found = r; originals(r.originals);
    el('storage-grid').replaceChildren(table(['What', 'Where', 'Files', 'Size'], [...r.rows.map(x => [x[0], x[1], count(x[2]), size(x[3])]), ['Total', '', '', size(r.total)]]));
    el('storage-compact').disabled = !r.loose; clean.hidden = false; el('storage-remove').disabled = !r.drafts;
    el('storage-remove').textContent = r.drafts ? `Remove ${some(r.drafts, 'old draft')}` : 'No old drafts';
    drawPrepared(r.prepared);
    el('storage-backups').disabled = !r.backups; el('storage-backups').textContent = r.backups ? `Remove ${some(r.backups, 'upgrade backup')}` : 'No old upgrade backups';
    said.textContent = [message, r.loose ? `${some(r.loose, 'stored file is', 'stored files are')} not compressed yet (${size(r.loose_bytes)}).` : '', r.drafts ? `${some(r.drafts, 'unreleased draft')} older than ${r.days} days: ${size(r.drafts_bytes)}.` : '',
      r.backups ? `${some(r.backups, 'upgrade backup')} older than ${r.days} days: ${size(r.backups_bytes)}.` : ''].filter(Boolean).join(' ') || 'Everything is compressed, and there are no old drafts or upgrade backups.';
  });
  /* The uploaded originals, by the month they were uploaded in, to make room. */
  function originals(months) {
    const box = el('storage-originals'); box.hidden = !months.length; if (box.hidden) return;
    const rows = months.map(([m, n, bytes]) => [month(m), count(n), size(bytes)]), at = new Map(rows.map((r, i) => [r, months[i]]));
    box.replaceChildren(node('h3', { text: 'Uploaded originals by month of upload' }), node('p', { class: 'sub', text: 'Untouched copies of the uploaded files, kept only for downloading them again. Clearing a month makes room; the registers, the pool and generation are not affected.' }),
      table(['Uploaded in', 'Files', 'Size'], rows, { actionsWidth: 110, actions: r => { const [m, n, bytes] = at.get(r); return [node('button', { type: 'button', class: 'danger', text: 'Clear', onclick: () => {
        if (!confirm(`Clear ${some(n, 'original file')} uploaded in ${month(m)} (${size(bytes)})? They cannot be downloaded from here any more. What the app works with stays.`)) return;
        storage('originals-clear', { month: m, count: n }, d => check(d.left ? `${some(d.left, 'file')} of ${month(m)} could not be cleared; they may be open on another PC. Try again later.` : `${some(d.removed, 'original file')} of ${month(m)} cleared, ${size(d.freed)} freed.`));
      } })]; } }));
  }
  /* What was prepared for Document 360 goes only while that option is off. */
  const ahead = node('button', { type: 'button', id: 'storage-prepared', class: 'danger', hidden: true }); el('storage-backups').after(ahead);
  function drawPrepared(p) { ahead.hidden = !p.files; ahead.disabled = p.on; ahead.title = p.on ? 'Switch the option off first, under Document 360' : ''; ahead.textContent = `Remove ${some(p.files, 'prepared answer')} of Document 360`; ahead.dataset.n = p.files; }
  ahead.onclick = () => { if (confirm(`Remove ${some(Number(ahead.dataset.n), 'prepared answer')} of Document 360? They can be made again by switching the option on.`)) storage('prepared-clear', {}, r => check(`${some(r.removed, 'prepared answer')} removed.`)); };
  el('storage-load').onclick = el('storage-recheck').onclick = () => check();
  el('storage-compact').onclick = () => storage('storage-compact', {}, r => check(`${some(r.files, 'file')} compressed from ${size(r.before)} to ${size(r.after)}.`));
  el('storage-backups').onclick = () => {
    if (!found || !found.backups) return;
    if (String(found.days) !== clean.elements.days.value) { check(); return; }
    if (!confirm(`Remove ${some(found.backups, 'copy', 'copies')} of the databases (${size(found.backups_bytes)}) that the app made before an upgrade, more than ${found.days} days ago? This cannot be undone. Make a workspace backup first if you want a copy.`)) return;
    storage('storage-clean', { days: found.days, count: found.backups, what: 'backups' }, r => check(`${some(r.removed, 'upgrade backup')} removed, ${size(r.freed)} freed.`));
  };
  clean.onsubmit = e => {
    e.preventDefault(); if (!found || !found.drafts) return;
    if (String(found.days) !== clean.elements.days.value) { check(); return; }
    if (!confirm(`Remove ${some(found.drafts, 'draft')} older than ${found.days} days never released? The same inputs can generate the same draft again.`)) return;
    storage('storage-clean', { days: found.days, count: found.drafts }, r => check(`${some(r.removed, 'draft')} removed, ${size(r.freed)} freed.`));
  };

  /* ---- Settings > Backup and restore (administrators) ---- */
  const box = el('restore-box'), told = el('backup-status');
  async function job(button, op, q) {
    button.disabled = true;
    try { const j = await route(op, q); if (!j) return null; const r = await poll(j.id, told); told.textContent = ''; return r; }
    catch (e) { told.textContent = e.message; return null; } finally { button.disabled = false; }
  }
  el('restore-pick').onclick = async e => {
    box.replaceChildren(); const r = await job(e.currentTarget, 'restore-pick', {}); if (!r) return;
    const word = node('input', { name: 'confirm', autocomplete: 'off', spellcheck: 'false' }), why = node('input', { name: 'reason', maxlength: '500', required: true }), staff = node('input', { type: 'checkbox', disabled: !r.access });
    const go = node('button', { class: 'danger', text: 'Restore this backup', disabled: true }); word.oninput = () => { go.disabled = word.value.trim() !== 'RESTORE'; };
    const form = node('form', {}, node('h3', { text: `${r.name}${r.made ? `, made ${when(r.made)}` : ''}` }),
      node('p', { text: `Everything changed since then is taken back: releases, reconciliations, entries, notes and uploaded files. The workspace has ${some(r.files[0], 'loaded file')} now, the backup ${count(r.files[1])}. On a shared workspace this applies to every PC.` }),
      table(r.headers, r.rows, { empty: 'No subnominal has an opening pool, neither now nor in the backup.' }),
      node('label', { class: 'settings-check' }, staff, ' Staff, groups and features too' + (r.staff && !r.access ? ' (not possible: you are not an administrator in this backup)' : '')),
      node('div', { class: 'forms' }, node('label', {}, 'Reason', why), node('label', {}, 'Type RESTORE to confirm', word)), node('div', { class: 'pager' }, go, node('button', { type: 'button', text: 'Cancel', onclick: () => box.replaceChildren() })),
      node('p', { class: 'sub', text: 'The present state is saved as a backup first, so restoring that one brings it back.' }));
    form.onsubmit = async ev => {
      ev.preventDefault(); if (!form.reportValidity()) return;
      const d = await job(go, 'restore-apply', { confirm: word.value.trim(), reason: why.value, access: staff.checked ? '1' : '0' }); if (!d) { go.disabled = false; return; }
      box.replaceChildren(node('p', {}, `Restored: ${some(d.rows, 'row')} changed${d.files ? `, ${some(d.files, 'missing file')} put back` : ''}. The state before is saved as `, node('code', { text: d.before }), '.'));
      try { await refresh(); } catch (e) { /* the screens load themselves when they are opened */ }
    };
    box.append(form); form.scrollIntoView({ block: 'nearest' });
  };
})();
