/* The Admin panel: staff and groups, the features each may use, the archive of old months, and the limits.
   Only administrators see it. appearance.py adds this file after entry_ui.js, whose helpers it uses (window.kit). */
(function () {
  'use strict';
  const { node, count, some, month, size } = window.ui;
  const { button, line, field, input, options, work, ask, tabs, check, reason } = window.kit;
  const LEVELS = { viewer: 'Viewer', operator: 'Operator', reviewer: 'Reviewer', admin: 'Administrator' };
  const sum = list => list.reduce((a, b) => a + b, 0);

  /* ---- staff: people, groups, and what was changed ---- */
  const staffSaid = line(), staffView = node('div'), search = input('find', { type: 'search', placeholder: 'Name, account or group', oninput: () => drawPeople() }), peopleGrid = node('div');
  let book = { groups: [], users: [], me: '' }, staffTab = 'people';
  const called = u => u.name ? `${u.name} (${u.account})` : u.account;
  const allowed = (off, own) => off ? `${some(off, 'part')} off` + (own ? ', own settings' : '') : own ? 'All, own settings' : 'All';
  async function loadStaff(said = '') {
    try { book = await route('settings-users', {}); staffTabs.open(staffTab); staffSaid.textContent = said; } catch (e) { staffSaid.textContent = e.message; }
  }
  const groupPick = (value, blank) => options(node('select', { name: 'group_name', required: !blank }), [...(blank ? [['', blank]] : value ? [] : [['', 'Choose a group']]), ...book.groups.map(g => [g.name, `${g.name} (${LEVELS[g.level]})`])], value || '');
  function personForm(u) {
    const account = input('account', { required: true, maxlength: '180', placeholder: 'DOMAIN\\username', spellcheck: 'false' }), name = input('name', { maxlength: '60', placeholder: 'Asked at their first start when left blank' });
    if (u) { account.value = u.account; account.readOnly = true; name.value = u.name; }
    ask(u ? called(u) : 'Add a person', u ? '' : 'They open the app with their own Windows account. Enter it as their Settings screen shows it.', [
      node('div', { class: 'forms' }, field('Windows account', account), field('Name', name)), node('div', { class: 'forms' }, field('Group', groupPick(u?.group_name))),
      check('enabled', 'Enabled', !u || u.enabled, 'Untick it to stop this person from opening the workspace')],
    u ? 'Save' : 'Add the person', q => ['settings-user-save', { ...q, enabled: q.enabled || '0' }, () => loadStaff(`${q.name || q.account} is saved.`)]);
  }
  const severalForm = () => ask('Add several people', 'One line for each person: the Windows account, then the name and the group if you know them. Cells copied from Excel work too. Nothing is saved when a line is wrong.', [
    field('People', node('textarea', { name: 'text', rows: '8', required: true, spellcheck: 'false', placeholder: 'DOMAIN\\s600111, Priya Nair, M164 Operators\nDOMAIN\\s600112, Omar Said' })), field('Group of the lines without one', groupPick('', 'Every line has its group'))],
  'Add them', q => ['settings-staff-add', q, r => loadStaff(`${some(r.added, 'person', 'people')} added` + (r.changed ? `, ${count(r.changed)} changed.` : '.'))]);
  const removePerson = u => ask(`Remove ${called(u)}`, 'They can no longer open this workspace, and their own feature settings go. What they did keeps their name.', [], 'Remove the person', () => ['settings-user-remove', { account: u.account }, said => loadStaff(said)], true);
  function drawPeople() {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean), by = new Map(book.users.map(u => [u.account, u]));
    const found = book.users.filter(u => words.every(w => `${u.name} ${u.account} ${u.group_name} ${LEVELS[u.level]}`.toLowerCase().includes(w)));
    peopleGrid.replaceChildren(found.length ? table(['Name', 'Windows account', 'Group', 'Access level', 'Features', 'State'], found.map(u => [u.name || 'Not entered yet', u.account, u.group_name, LEVELS[u.level], allowed(u.off, u.own), u.enabled ? 'Enabled' : 'Disabled']), { actions: row => { const u = by.get(row[1]); return [
      button('Edit', () => personForm(u), { 'aria-label': 'Edit ' + called(u) }), button('Features', () => openFeatures('person', u.account), { 'aria-label': 'Features of ' + called(u) }), u.account === book.me ? null : button('Remove', () => removePerson(u), { 'aria-label': 'Remove ' + called(u) })]; }, actionsWidth: 230 }) : node('p', { text: 'Nobody fits this search.' }));
  }
  function groupForm(g) {
    const name = input('name', { required: true, maxlength: '48', placeholder: 'e.g. M164 Operators' }), level = options(node('select', { name: 'level' }), Object.entries(LEVELS), g?.level || 'viewer'), subs = input('subs', { maxlength: '1200', placeholder: 'e.g. M164, M692', list: 'sub-codes' });
    const release = check('release', 'May release a month into the Exception Pool', g?.release), upload = check('upload', 'May load files and correct them', g?.upload), what = node('p', { class: 'sub' });
    if (g) { name.value = g.name; subs.value = g.subs === '*' ? '' : g.subs; }
    const box = x => x.querySelector('input');
    function shape() {
      const v = level.value; subs.disabled = v !== 'operator'; subs.required = v === 'operator'; box(release).disabled = !['operator', 'reviewer'].includes(v); box(upload).disabled = v !== 'reviewer';
      if (box(release).disabled) box(release).checked = v === 'admin'; if (box(upload).disabled) box(upload).checked = v === 'admin';
      what.textContent = MEANING[v];
    }
    level.onchange = shape; shape();
    ask(g ? `Group ${g.name}` : 'Add a group', g && g.members ? `${some(g.members, 'person is', 'people are')} in this group: a change counts for all of them.` : '', [
      node('div', { class: 'forms' }, field('Group name', name), field('Access level', level)), what, node('div', { class: 'forms' }, field('Assigned subnominals', subs)), release, upload],
    g ? 'Save the group' : 'Add the group', q => ['settings-group-save', { was: g?.name || '', subs: '', release: '0', upload: '0', ...q }, () => loadStaff(`Group ${q.name} is saved.`)]);
  }
  const MEANING = { viewer: 'Looks at everything and exports it. Changes nothing.', operator: 'Works on the subnominals assigned to the group, and looks at the others.', reviewer: 'Works on every active subnominal.', admin: 'Works everywhere, and has the setup, the opening balances and this Admin panel.' };
  const removeGroup = g => ask(`Remove the group ${g.name}`, 'Nobody is in it. Its feature settings go with it.', [], 'Remove the group', () => ['settings-group-remove', { name: g.name }, said => loadStaff(said)], true);
  const sheets = {
    people: () => { drawPeople(); return [node('div', { class: 'tools' }, search, button('Add a person', () => personForm(), { class: 'primary' }), button('Add several people', severalForm)), peopleGrid]; },
    groups: () => { const by = new Map(book.groups.map(g => [g.name, g])); return [node('div', { class: 'tools' }, button('Add a group', () => groupForm(), { class: 'primary' })),
      table(['Group', 'Access level', 'Subnominals', 'Release a month', 'Load files', 'People', 'Features'], book.groups.map(g => [g.name, LEVELS[g.level], g.subs === '*' ? 'All active' : g.subs || 'None', g.release ? 'Yes' : 'No', g.upload ? 'Yes' : 'No', g.members, allowed(g.off)]), { actions: row => { const g = by.get(row[0]); return [
        button('Edit', () => groupForm(g), { 'aria-label': 'Edit ' + g.name }), button('Features', () => openFeatures('group', g.name), { 'aria-label': 'Features of ' + g.name }), g.members ? null : button('Remove', () => removeGroup(g), { 'aria-label': 'Remove ' + g.name })]; }, actionsWidth: 230 }),
      node('details', {}, node('summary', { text: 'What the access levels mean' }), node('ul', { class: 'd360-facts' }, ...Object.entries(MEANING).map(([k, text]) => node('li', {}, node('strong', { text: LEVELS[k] + ': ' }), text))), node('p', { class: 'sub', text: 'What a group may use within its level is under Features.' }))]; },
    changes: () => { const box = node('div'); work(null, staffSaid, 'settings-history', {}, r => box.replaceChildren(r.rows.length ? table(r.headers, r.rows, { widths: { 'When (UTC)': 164, Change: 420 } }) : node('p', { text: 'Nothing was changed yet.' }))); return [box]; },
  };
  const staffTabs = tabs([['people', 'People'], ['groups', 'Groups'], ['changes', 'Changes']], key => { staffTab = key; staffSaid.textContent = ''; staffView.replaceChildren(...sheets[key]()); });
  el('staff-box').append(staffTabs.bar, staffSaid, staffView);

  /* ---- features: ticks for everyone, a group or a person ---- */
  const said = line(), whomPick = node('select', { 'aria-label': 'Group or person', onchange: () => { if (leave()) { whom = whomPick.value; draft.clear(); drawFeatures(); } else whomPick.value = whom; } }), whomText = node('p', { class: 'sub' });
  const words = input('feature', { type: 'search', placeholder: 'Find a feature, e.g. entries', oninput: () => filterCards() }), grid = node('div', { class: 'feature-grid' }), ruled = node('div'), barText = node('strong');
  const keep = button('Save', () => saveFeatures(), { class: 'primary' }), undo = button('Undo', () => { draft.clear(); refresh(); }), bar = node('div', { class: 'save-bar', hidden: true }, barText, keep, undo);
  let plan = null, scope = 'everyone', whom = '', wantedScope = null, cards = [];
  const draft = new Map();  // part -> what it is to be: allowed, not allowed, or null for a person to have what the group has
  const person = () => scope === 'person', groupName = () => person() ? plan.users.find(u => u.account === whom)?.group_name : whom, group = () => plan.groups.find(g => g.name === groupName());
  const saved = () => (scope === 'everyone' ? plan.rules.everyone : plan.rules[scope][whom]) || {};
  /* A part that is given: only administrators have it until somebody ticks it. What holds without a tick of one's own. */
  const GIVEN = new Set(), always = part => (plan.rules.everyone[part] === true && scope !== 'everyone') || scope !== 'everyone' && group()?.level === 'admin';
  const inherited = part => GIVEN.has(part) ? always(part) || (plan.rules.group[groupName()] || {})[part] === true : (plan.rules.group[groupName()] || {})[part] !== false;
  const usual = part => GIVEN.has(part) ? always(part) : true;
  const own = part => draft.has(part) ? draft.get(part) : saved()[part] ?? null;
  const ticked = part => own(part) ?? (person() ? inherited(part) : usual(part));
  const blocked = part => scope !== 'everyone' && plan.rules.everyone[part] === false;
  const NEEDS = {}, TITLES = {};
  const works = part => !blocked(part) && ticked(part) && (!NEEDS[part] || works(NEEDS[part]));
  const leave = () => !draft.size || confirm(`Leave without saving ${some(draft.size, 'change')}?`);
  function put(part, on) {
    if (blocked(part)) return;
    const value = person() && on === inherited(part) ? null : on, before = saved()[part] ?? (person() ? null : usual(part));
    if (value === before) draft.delete(part); else draft.set(part, value);
  }
  /* What the access level of the group leaves out in any case. */
  function lacks(p) {
    const g = scope === 'everyone' ? null : group();
    if (!g || g.level === 'admin' || p.level === 'read') return '';
    const why = g.level === 'viewer' ? 'Viewer access' : p.level === 'upload' && !g.upload ? 'without the right to load files' : p.level === 'release' && !g.release ? 'without the right to release a month' : p.level === 'admin' ? 'only administrators' : '';
    return !why ? '' : p.level === 'admin' ? 'For administrators only' : p.look ? `Can look, not change: ${why}` : `Not usable: ${why}`;
  }
  function card(f) {
    const all = node('input', { type: 'checkbox', 'aria-label': `All of ${f.name}`, onchange: () => { for (const p of f.parts) if (!p.given) put(p.key, all.checked); refresh(); } }), state = node('span', { class: 'feature-state' });
    const rows = f.parts.map(p => {
      const box = node('input', { type: 'checkbox', onchange: () => { put(p.key, box.checked); refresh(); } }), note = node('small');
      return { p, box, note, row: node('li', {}, node('label', {}, box, node('span', {}, p.name, note))) };
    });
    const body = node('section', { class: 'feature', 'data-key': f.key }, node('header', {}, node('label', {}, all, node('span', {}, node('strong', { text: f.name }), node('small', { text: f.note }))), state), node('ul', {}, ...rows.map(r => r.row)));
    return { f, body, refresh() {
      const plain = rows.filter(r => !r.p.given), usable = plain.filter(r => works(r.p.key)).length, on = plain.filter(r => ticked(r.p.key) && !blocked(r.p.key)).length;
      all.checked = on === plain.length; all.indeterminate = on > 0 && on < plain.length; all.disabled = rows.every(r => blocked(r.p.key));
      state.textContent = usable === plain.length ? 'Allowed' : usable ? `${usable} of ${plain.length} allowed` : 'Off'; state.dataset.tone = usable === plain.length ? 'good' : usable ? 'wait' : 'bad';
      for (const r of rows) {
        const key = r.p.key, off = blocked(key), need = NEEDS[key] && !works(NEEDS[key]);
        r.box.checked = !off && ticked(key); r.box.disabled = off; r.row.dataset.off = String(!works(key)); r.row.dataset.changed = String(draft.has(key));
        r.note.textContent = off ? 'Off for everyone' : [ticked(key) && need ? `Off with "${TITLES[NEEDS[key]]}"` : '', person() && own(key) !== null ? 'Own setting' : '', r.p.given ? scope === 'everyone' ? 'Administrators always have it. Tick it to give it to everyone, or give it to a group or a person' : always(key) ? 'Has it already' : 'Tick it to give it' : '', lacks(r.p)].filter(Boolean).join('. ');
      }
    } };
  }
  function refresh() {
    for (const c of cards) c.refresh();
    const values = [...draft.values()], tell = [[values.filter(v => v === false).length, 'switched off'], [values.filter(v => v === true).length, 'allowed'], [values.filter(v => v === null).length, 'as the group']].filter(x => x[0]).map(([n, text]) => `${count(n)} ${text}`);
    bar.hidden = !draft.size; barText.textContent = `${some(draft.size, 'change')} not saved: ${tell.join(', ')}`;
    if (person()) asGroup.disabled = !Object.keys(saved()).length && !draft.size;
  }
  function filterCards() { const list = words.value.toLowerCase().split(/\s+/).filter(Boolean); for (const c of cards) c.body.hidden = !list.every(w => `${c.f.name} ${c.f.note} ${c.f.parts.map(p => p.name).join(' ')}`.toLowerCase().includes(w)); }
  const every = on => { for (const f of plan.features) for (const p of f.parts) if (!p.given) put(p.key, on); refresh(); };
  const asGroup = button('As the group', () => { for (const f of plan.features) for (const p of f.parts) if (saved()[p.key] === undefined) draft.delete(p.key); else draft.set(p.key, null); refresh(); });
  /* Several parts in words: a feature that is off as a whole by its name alone. */
  const named = parts => plan.features.map(f => { const mine = f.parts.filter(p => parts.includes(p.key)); return !mine.length ? '' : mine.length === f.parts.length ? f.name : `${f.name} (${mine.map(p => p.name).join('; ')})`; }).filter(Boolean).join(', ');
  function drawRules() {
    const rows = [], keys = [], add = (kind, key, label, set) => { const off = Object.keys(set).filter(k => !set[k]), on = Object.keys(set).filter(k => set[k]); if (off.length || on.length) { rows.push([label, named(off) || '–', named(on) || '–']); keys.push([kind, key]); } };
    add('everyone', '', 'Everyone', plan.rules.everyone);
    for (const [name, set] of Object.entries(plan.rules.group)) add('group', name, `Group ${name}`, set);
    for (const [account, set] of Object.entries(plan.rules.person)) add('person', account, called(plan.users.find(u => u.account === account) || { account }), set);
    ruled.replaceChildren(node('h2', { text: 'Where something is switched off' }), rows.length ? table(['For', 'Switched off', 'Allowed or given'], rows, { widths: { For: 210 }, actions: row => [button('Open', () => openFeatures(...keys[rows.indexOf(row)]))], actionsWidth: 90 }) : node('p', { text: 'Nothing. Everybody can use every feature their access level allows.' }));
  }
  function drawFeatures() {
    const list = scope === 'group' ? plan.groups.map(g => [g.name, `${g.name} (${LEVELS[g.level]}, ${some(g.members, 'person', 'people')})`]) : person() ? plan.users.map(u => [u.account, `${called(u)}, ${u.group_name}`]) : [];
    whomPick.hidden = scope === 'everyone'; options(whomPick, list, whom); if (!whomPick.value && list.length) whomPick.selectedIndex = 0; whom = scope === 'everyone' ? '' : whomPick.value;
    whomText.textContent = scope === 'everyone' ? 'What you untick here nobody can use, administrators included, even when it is allowed for a group or a person.' : person() ? `${groupName()} is the group of this person. Tick or untick what is to be different for this person only.` : 'What you untick here is off for everybody in this group, except for people who have their own setting.';
    asGroup.hidden = !person();
    for (const [k, b] of Object.entries(scopeTabs.buttons)) b.setAttribute('aria-pressed', String(k === scope));
    if (!cards.length) { for (const f of plan.features) for (const p of f.parts) { NEEDS[p.key] = p.needs; TITLES[p.key] = p.name; if (p.given) GIVEN.add(p.key); } cards = plan.features.map(card); grid.replaceChildren(...cards.map(c => c.body)); }
    refresh(); drawRules();
  }
  async function loadFeatures(text = '') {
    try { plan = await route('feature-list', {}); if (wantedScope) { [scope, whom] = wantedScope; wantedScope = null; } draft.clear(); drawFeatures(); said.textContent = text; } catch (e) { said.textContent = e.message; }
  }
  function saveFeatures() {
    const n = draft.size, forWhom = scope === 'everyone' ? 'everyone' : scope === 'group' ? `the group ${whom}` : called(plan.users.find(u => u.account === whom));
    return work([keep, undo], said, 'feature-save', { scope, name: whom, changes: JSON.stringify(Object.fromEntries(draft)) }, async () => { await loadFeatures(`Saved ${some(n, 'change')} for ${forWhom}. An app that is open follows within seconds.`); window.refreshRights?.(); });
  }
  function openFeatures(kind, key) { wantedScope = [kind, key]; if (el('page-features').hidden) navigate('features'); else if (leave()) loadFeatures(); window.scrollTo(0, 0); }
  const scopeTabs = tabs([['everyone', 'Everyone'], ['group', 'A group'], ['person', 'A person']], key => { if (key === scope) return; if (!leave()) { for (const [k, b] of Object.entries(scopeTabs.buttons)) b.setAttribute('aria-pressed', String(k === scope)); return; } scope = key; whom = ''; draft.clear(); if (plan) drawFeatures(); });
  /* What is switched on or off for everyone at once: more than a part that a person may use. */
  const wide = node('div'), wideSaid = line();
  async function drawWide(text = '') {
    try {
      const r = await route('switch-list', {}), rows = Object.entries(r.names).filter(([k]) => k !== 'auto-remarks-linked');
      wide.replaceChildren(node('div', { class: 'wide-switches' }, ...rows.map(([k, name]) => { const x = check(k, name, r.on[k]); x.firstChild.onchange = e => work(e.target, wideSaid, 'switch-save', { name: k, active: e.target.checked ? '1' : '0' }, () => drawWide('Saved. It counts for everyone from now on.')); return x; }))); wideSaid.textContent = text;
    } catch (e) { wideSaid.textContent = e.message; }
  }
  el('features-box').append(node('section', { class: 'panel', 'data-write': '' }, node('h2', { text: 'Options for everyone' }), node('p', { class: 'sub', text: 'These are switched on or off for the whole workspace. A tick is saved at once.' }), wide, wideSaid));
  el('features-box').append(node('div', { class: 'panel feature-for' }, node('div', { class: 'tools' }, scopeTabs.bar, whomPick), whomText, node('div', { class: 'tools' }, words, button('Allow everything', () => every(true)), button('Switch everything off', () => every(false)), asGroup)), said, grid, bar, ruled);

  /* ---- the archive: months by register ---- */
  const storeSaid = line(), tiles = node('div', { class: 'tiles small' }), matrix = node('div'), storeText = node('strong'), done = node('div'), log = node('div'), picked = new Set();  // 'kind|month'
  const away = button('Put in the archive', () => moveForm(true), { class: 'primary' }), back = button('Bring back', () => moveForm(false)), look = button('Check the open lines', () => checkOpen()), none = button('Untick all', () => { picked.clear(); drawTicks(); });
  const storeBar = node('div', { class: 'save-bar', hidden: true }, storeText, away, back, look, none);
  const upTo = input('month', { type: 'month', required: true }), kindPick = node('select', { name: 'kind' });
  let store = null;
  const cell = key => { const [kind, m] = key.split('|'); return store.cells[kind][m]; }, nameOf = kind => store.kinds.find(k => k.key === kind).name;
  const inUse = key => cell(key).state !== 'archive', isAway = key => cell(key).state !== 'use';
  const byKind = keys => { const out = {}; for (const key of keys) { const [kind, m] = key.split('|'); (out[kind] = out[kind] || []).push(m); } return out; };
  const spelled = keys => Object.entries(byKind(keys)).map(([kind, months]) => `${nameOf(kind)} ${months.length > 3 ? some(months.length, 'month') : months.sort().join(', ')}`).join('; ');
  async function loadStore(text = '') {
    await work(null, storeSaid, 'archive-list', {}, r => { store = r; for (const key of [...picked]) { const [k, m] = key.split('|'); if (!store.cells[k]?.[m]) picked.delete(key); } drawStore(); storeSaid.textContent = text; });
  }
  function drawStore() {
    const all = Object.values(store.cells).flatMap(rows => Object.values(rows)), some_ = f => all.filter(f), figure = (label, list, note) => node('div', { class: 'tile' }, node('span', { text: label }), node('b', { text: count(sum(list.map(c => c.lines))) }), node('small', { text: list.length ? `${size(sum(list.map(c => c.bytes)))}${note}` : 'No month' }));
    tiles.replaceChildren(figure('Lines in use', some_(c => c.state !== 'archive'), ' of line files that searches and reports read'), figure('Lines in the archive', some_(c => c.state === 'archive'), ' of line files that nothing reads'));
    const kinds = store.kinds.filter(k => Object.keys(store.cells[k.key]).length);
    const tick = (label, keys) => { const x = node('input', { type: 'checkbox', 'aria-label': label, onchange: () => { for (const k of keys()) x.checked ? picked.add(k) : picked.delete(k); drawTicks(); } }); x.keys = keys; return x; };
    const keysOf = kind => () => Object.keys(store.cells[kind]).map(m => `${kind}|${m}`), keysIn = m => () => kinds.filter(k => store.cells[k.key][m]).map(k => `${k.key}|${m}`);
    matrix.replaceChildren(!kinds.length ? node('p', { text: 'Nothing is loaded yet.' }) : node('div', { class: 'table-wrap lookup-wrap archive-wrap', tabindex: '0', role: 'group', 'aria-label': 'Months by register' }, node('table', { class: 'keep archive-table' }, node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'Month' }), ...kinds.map(k => node('th', { scope: 'col', class: 'amount' }, node('label', {}, tick(`Every month of ${k.name}`, keysOf(k.key)), node('span', {}, k.name, node('small', { text: k.key === 'Offset Pool' ? 'by offset date' : k.source ? 'file rows' : 'lines' }))))))),
      node('tbody', {}, ...store.months.map(m => node('tr', {}, node('th', { scope: 'row' }, node('label', {}, tick(`Everything of ${month(m)}`, keysIn(m)), month(m))), ...kinds.map(k => {
        const c = store.cells[k.key][m]; if (!c) return node('td', { class: 'amount', text: '–' });
        const x = tick(`${k.name} of ${month(m)}`, () => [`${k.key}|${m}`]), told = c.state === 'use' ? `${some(c.files, k.unit.slice(0, -1))}, ${size(c.bytes)}` : `${c.state === 'part' ? 'Partly in' : 'In'} the archive${c.at ? ` since ${c.at.slice(0, 10)}, by ${window.person(c.by)}: ${c.reason}` : ''}`;
        return node('td', { class: 'amount', 'data-state': c.state, title: told }, node('label', {}, x, node('span', {}, count(c.lines), c.state === 'use' ? null : node('small', { text: c.state === 'part' ? 'Partly archived' : 'Archived' }))));
      })))))));
    /* A first proposal: everything older than the last twelve months that have lines. */
    const [year, m] = (store.months[0] || '').split('-'), before = `${year - 1}-${m}`; if (!upTo.value && store.months.some(x => x <= before)) upTo.value = before;
    const had = kindPick.value; options(kindPick, [['registers', 'All five registers'], ['', 'Everything in the table'], ...kinds.map(k => [k.key, k.name])], had || 'registers'); if (!kindPick.value) kindPick.selectedIndex = 0;
    log.replaceChildren(node('h2', { text: 'What was archived and brought back' }), store.history.length ? table(store.headers, store.history, { widths: { 'When (UTC)': 164, Reason: 260 } }) : node('p', { text: 'Nothing yet.' }));
    drawTicks();
  }
  function drawTicks() {
    for (const x of matrix.querySelectorAll('input')) { const keys = x.keys(), on = keys.filter(k => picked.has(k)).length; x.checked = keys.length > 0 && on === keys.length; x.indeterminate = on > 0 && on < keys.length; }
    const keys = [...picked];
    storeBar.hidden = !keys.length; if (!keys.length) return;
    storeText.textContent = `${spelled(keys)}: ${count(sum(keys.map(k => cell(k).lines)))} lines`;
    away.hidden = !keys.some(inUse); back.hidden = !keys.some(isAway); look.hidden = !keys.some(k => inUse(k) && ['LG', 'RAF', 'Paid Seat', 'EMD', 'Reissue'].includes(k.split('|')[0]));
  }
  /* What somebody should know before these months are out of use. */
  function warnings(keys) {
    const has = kind => keys.some(k => k.startsWith(kind + '|')), source = kind => store.kinds.find(k => k.key === kind).source;
    const early = keys.filter(k => { const [kind, m] = k.split('|'); return source(kind) && kind !== 'CCD' && store.needed && m > store.needed; });
    return [early.length && `${spelled(early)}: not every active subnominal is closed up to there, so a month may still have to be generated from these files.`,
      has('CCD') && 'CCD4009: a later generation does not look for its invoices in these files.',
      has('Reissue') && 'Reissue Pool: links in the archive do not lead to an original ticket any more. Lines keep the original ticket they have.',
      has('Offset Pool') && 'Offset Pool: a case in the archive cannot be reopened. Lines with an account, an entry, a split or an Exchange Impact stay in use.'].filter(Boolean);
  }
  function moveForm(out) {
    const keys = [...picked].filter(out ? inUse : isAway), lines = sum(keys.map(k => cell(k).lines));
    ask(out ? 'Put these months in the archive' : 'Bring these months back', `${spelled(keys)}: ${count(lines)} lines.` + (out ? ' No search, list, report or match uses them until somebody brings them back. Document 360 finds them when "Look in the archive too" is ticked.' : ' Every search, list, report and match uses them again.'),
      [...(out && warnings(keys).length ? [node('ul', { class: 'd360-facts' }, ...warnings(keys).map(t => node('li', { text: t })))] : []), reason(out ? 'e.g. closed and audited' : 'e.g. asked for by audit')], out ? 'Put in the archive' : 'Bring back',
      q => [out ? 'archive-put' : 'archive-back', { picks: JSON.stringify(byKind(keys)), reason: q.reason }, async r => {
        picked.clear(); done.replaceChildren(node('ul', { class: 'd360-facts result-list' }, ...r.done.map(x => node('li', { 'data-tone': x.ok ? 'good' : 'bad', text: x.text })))); await loadStore(r.failed ? 'Not everything could be moved: see below.' : out ? 'The months are in the archive.' : 'The months are in use again.'); done.scrollIntoView({ block: 'nearest' });
        for (const x of r.done) if (x.ok) document.dispatchEvent(new CustomEvent('files-loaded', { detail: x.kind }));  // the other screens look again
      }]);
  }
  function checkOpen() {
    return work([look, away, back, none], storeSaid, 'archive-check', { picks: JSON.stringify(byKind([...picked].filter(inUse))) }, r => {
      const needed = r.rows.filter(x => x[3]), rest = r.rows.length - needed.length;
      done.replaceChildren(node('section', { class: 'panel' }, node('h2', { text: 'Open lines that name a document of these months' }), node('p', { class: 'sub', text: `The Exception Pool has ${some(r.open, 'open line')} with a ticket. ${needed.length ? `The months below name some of them, so somebody may still look there.${rest ? ` ${some(rest, 'other month names', 'other months name')} none.` : ''}` : 'None of them is in these months.'}` }),
        needed.length ? table(['What', 'Month', 'Lines', 'Open lines that name them'], needed.map(x => [nameOf(x[0]), x[1], x[2], x[3]])) : null)); done.scrollIntoView({ block: 'nearest' });
    });
  }
  const upForm = node('form', { class: 'tools', onsubmit: e => {
    e.preventDefault(); const kind = kindPick.value;
    for (const k of store?.kinds || []) if (!kind || kind === k.key || kind === 'registers' && !k.source && k.key !== 'Offset Pool') for (const [m, c] of Object.entries(store.cells[k.key])) if (m <= upTo.value && c.state !== 'archive') picked.add(`${k.key}|${m}`);
    drawTicks(); storeSaid.textContent = picked.size ? '' : 'No month up to there is in use.';
  } }, field('Tick every month up to', upTo), field('of', kindPick), node('button', { text: 'Tick them' }));
  el('archive-box').append(tiles, node('div', { class: 'panel' }, upForm, storeSaid, matrix), storeBar, done, log);

  /* ---- connection, on the Settings screen ---- */
  el('connection-open').onclick = () => el('coord-toggle').click();
  document.addEventListener('connection', e => {
    const d = e.detail.data, text = d && d.mode === 'local' && !d.can_share && !d.waiting ? 'This PC works on its own data. To share it with other PCs, an administrator chooses a network folder under Data folder, on this screen.' : window.dataText(d);
    if (el('connection-text').textContent !== text) el('connection-text').textContent = text;
    el('connection').dataset.tone = d && d.mode === 'offline' || e.detail.offline ? 'bad' : 'good';
  });

  const shell = window.shellOpen;
  window.shellOpen = id => {
    shell(id);
    if (id === 'staff') loadStaff();
    if (id === 'features') { loadFeatures(); void drawWide(); }
    if (id === 'archive') loadStore();
    if (id === 'limits') loadTolerance();
  };
})();
