/* Layouts of the Exception Pool (layouts.py): the window to choose, make and share them, the columns and filters of the list, and the window before the
   Excel file is saved. appearance.py adds this file after action_ui.js. */
(function () {
  'use strict';
  const { node, count, some } = window.ui;
  const { button, line, field, input, options, work, ask, saved } = window.kit;
  const admin = () => window.rights?.level === 'admin' && !document.documentElement.dataset.year, by = x => window.person(x);
  const said = { excel: 'Excel file', screen: 'list' };

  /* ---- choosing and making a layout ---- */
  /* kind: screen or excel. done(id): called when one counts for this person now. */
  async function chooser(kind, done) {
    let data, at = 0, spec, moved = null; const status = line(), pick = node('select', { 'aria-label': 'Layout' }), body = node('div', { class: 'layout-body' }), foot = node('div', { class: 'dialog-foot' }), find = input('find', { type: 'search', placeholder: 'Find a column', 'aria-label': 'Find a column' });
    try { data = await route('pool-layout-list', { kind }); } catch (e) { window.toast?.(e.message); return; }
    const box = node('dialog', { class: 'form-dialog wide-dialog layout-dialog', 'aria-label': 'Layouts', onclose: () => box.remove() }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: kind === 'screen' ? 'Columns and filters of the list' : 'Layouts of the Excel file' }), node('p', { text: 'Choose a layout, or make one: tick the columns, put them in order, and give them your own headings. A layout can be shown to everyone.' }))), node('div', { class: 'dialog-body' }, node('div', { class: 'forms' }, field('Layout', pick)), body), foot);
    const usual = new Map(data.columns), names = new Map(kind === 'excel' ? data.values : []);
    const delivered = () => kind === 'excel' ? { columns: data.usual.map(k => [k, '']), registers: 'beside', values: null } : { columns: SCREEN.map(k => [k, '']), filters: [...data.fields] };
    const row = () => data.rows.find(r => r.id === at);
    function start(id) { at = id; spec = structuredClone(row()?.spec || delivered()); draw(); }
    function fill() { options(pick, [[0, 'As delivered'], ...data.rows.map(r => [r.id, `${r.name}${r.mine ? '' : ` (${by(r.owner)})`}${r.all ? ' · default for everyone' : ''}${r.id === data.now ? ' · in use' : ''}`])], at); }
    pick.onchange = () => start(Number(pick.value));
    /* A list of columns: the chosen ones first, in their order. part: columns, or values of the registers. */
    function columns(part, known) {
      const list = node('ul', { class: 'layout-list' }), own = x => x[0] === 'text', put = next => { spec[part] = next; };  // own: a column with a fixed text, [text, heading, what stands in it]
      const chosen = () => spec[part] || [...known.keys()].map(k => [k, '']), place = x => chosen().indexOf(x), called = x => own(x) ? 'the fixed text' : known.get(x[0]);
      const move = (x, step) => () => { const next = [...chosen()], at = next.indexOf(x), to = at + step; if (to < 0 || to >= next.length) return; next.splice(at, 1); next.splice(to, 0, x); put(next); redraw(); list.querySelector('[data-moved] .layout-move button:' + (step < 0 ? 'first' : 'last') + '-of-type')?.focus(); };
      let last = null; const shift = (x, step) => () => { last = x; move(x, step)(); last = null; };
      const arrows = x => node('span', { class: 'layout-move' }, button('↑', shift(x, -1), { 'aria-label': `${called(x)} up`, disabled: !place(x) }), button('↓', shift(x, 1), { 'aria-label': `${called(x)} down`, disabled: place(x) === chosen().length - 1 }));
      const head = (x, hint) => input('head', { value: x[1] || '', placeholder: hint, maxlength: '60', 'aria-label': `Heading of ${called(x)}`, oninput: e => { x[1] = e.target.value; } });
      /* Dragging puts a column before the one it is dropped on. */
      const drag = (li, x) => {
        li.ondragstart = e => { moved = [part, x]; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', x[0]); }; li.ondragover = e => { if (moved?.[0] === part && moved[1] !== x) { e.preventDefault(); li.dataset.over = '1'; } }; li.ondragleave = () => { delete li.dataset.over; };
        li.ondrop = e => { e.preventDefault(); if (moved?.[0] !== part) return; const next = chosen().filter(y => y !== moved[1]); next.splice(next.indexOf(x), 0, moved[1]); put(next); redraw(); }; return li;
      };
      const taken = x => own(x)
        ? node('li', { class: 'layout-text', 'data-on': '1', draggable: 'true', 'data-moved': x === last ? '1' : null }, node('span', { class: 'layout-fixed' }, button('×', () => { put(chosen().filter(y => y !== x)); redraw(); }, { class: 'close-x', 'aria-label': 'Take the fixed text out', title: 'Take it out' }), input('text', { value: x[2] || '', placeholder: 'The text, or empty to fill in by hand', maxlength: '250', 'aria-label': 'Fixed text', oninput: e => { x[2] = e.target.value; } })), head(x, 'Heading'), arrows(x))
        : node('li', { 'data-key': x[0], 'data-on': '1', draggable: 'true', 'data-moved': x === last ? '1' : null }, tick(x[0], true), head(x, 'Heading as it is'), arrows(x));
      const tick = (k, is) => { const t = node('input', { type: 'checkbox', 'aria-label': known.get(k), onchange: () => { put(t.checked ? [...chosen(), [k, '']] : chosen().filter(x => x[0] !== k)); redraw(); } }); t.checked = is; return node('label', { class: 'inline-switch' }, t, node('span', { text: known.get(k) })); };
      function redraw() {
        const words = part === 'columns' ? find.value.trim().toLowerCase() : '', fits = text => !words || text.toLowerCase().includes(words), there = chosen().filter(x => own(x) || known.has(x[0]));
        list.replaceChildren(...there.filter(x => fits(own(x) ? `${x[1]} ${x[2]}` : `${known.get(x[0])} ${x[1] || ''}`)).map(x => drag(taken(x), x)), ...[...known.keys()].filter(k => !there.some(x => x[0] === k) && fits(known.get(k))).map(k => node('li', { 'data-key': k, 'data-on': '0' }, tick(k, false), node('span'), node('span'))));
      }
      if (!spec[part]) spec[part] = chosen(); redraw(); if (part === 'columns') find.oninput = redraw; return list;
    }
    function draw() {
      fill(); const r = row(), own = r?.mine || r && admin(), name = input('name', { value: r?.mine ? r.name : '', maxlength: '60', placeholder: 'Name of the layout' }), shared = node('input', { type: 'checkbox' }); shared.checked = !!r?.shared && r.mine;
      const parts = [node('div', { class: 'layout-side' }, node('div', { class: 'layout-tools' }, node('h3', { text: 'Columns' }), find, button('All', () => { spec.columns = [...spec.columns, ...[...usual.keys()].filter(k => !spec.columns.some(x => x[0] === k)).map(k => [k, ''])]; draw(); }), button('As delivered', () => { spec = { ...spec, ...delivered() }; draw(); }), kind === 'excel' ? button('Add a fixed text', () => { spec.columns = [['text', '', ''], ...spec.columns]; find.value = ''; draw(); body.querySelector('.layout-text [name=head]').focus(); }, { title: 'A column of your own with the same text on every line, or an empty one to fill in by hand' }) : ''), columns('columns', usual))];
      if (kind === 'screen') parts.push(node('div', { class: 'layout-side' }, node('h3', { text: 'Filters above the list' }), node('p', { class: 'sub', text: 'A filter finds a part of what the column shows; % and * work as elsewhere.' }), node('div', { class: 'layout-ticks' }, ...[...FIELDS.map(([k, t]) => [k, t]), ...data.filters.filter(([k]) => !['remarks', 'account', 'order'].includes(k))].map(([k, t]) => { const x = node('input', { type: 'checkbox', onchange: () => { spec.filters = x.checked ? [...spec.filters, k] : spec.filters.filter(f => f !== k); } }); x.checked = spec.filters.includes(k); return node('label', { class: 'inline-switch' }, x, node('span', { text: t })); }))));
      else {
        const values = node('div'), where = options(node('select', { 'aria-label': 'Values of the registers' }), data.registers, spec.registers || 'beside'), show = () => { spec.registers = where.value; values.replaceChildren(...(where.value === 'none' || !names.size ? [] : [columns('values', names)])); }; where.onchange = show;
        parts.push(node('div', { class: 'layout-side' }, node('h3', { text: 'Registers and conjunction tickets' }), field('Their values go', where), node('p', { class: 'warning-line', text: data.warning }), values)); show();
      }
      body.replaceChildren(node('div', { class: 'layout-parts' }, ...parts), node('div', { class: 'forms layout-name' }, field('Name', name), node('label', { class: 'inline-switch' }, shared, node('span', {}, 'Everyone can see and use it', node('small', { text: 'Only you can change it' })))));
      const send = (extra, buttons) => work(buttons, status, 'pool-layout-save', { kind, name: name.value, shared: shared.checked ? '1' : '0', spec: JSON.stringify(clean()), ...extra }, async x => { await again(x.layout); done?.(x.layout); });
      const clean = () => ({ ...spec, columns: spec.columns.map(([k, h, t]) => k === 'text' ? [k, (h || '').trim(), (t || '').trim()] : [k, (h || '').trim()]), ...(spec.values ? { values: spec.values.length === names.size && spec.values.every(([k, h], i) => !h && [...names.keys()][i] === k) ? null : spec.values.map(([k, h]) => [k, (h || '').trim()]) } : {}) });
      const need = () => { if (name.value.trim()) return true; status.textContent = 'Give the layout a name.'; name.focus(); return false; };
      const useIt = button(at ? 'Use it' : 'Use the columns as delivered', () => work(useIt, status, 'pool-layout-use', { kind, layout: at }, async () => { await again(at); done?.(at); status.textContent = `The ${said[kind]} uses it for you from now on.`; }));
      foot.replaceChildren(status, button('Close', () => box.close()), ...[
        data.own ? button('Follow the default', e => work(e.currentTarget, status, 'pool-layout-use', { kind, layout: '' }, async () => { await again(data.everyone); done?.(); status.textContent = data.everyone ? 'You follow the default of everyone again.' : 'You have the columns as delivered again.'; }), { title: 'What an administrator set for everyone' }) : null,
        admin() ? button('Default for everyone', e => { const b = e.currentTarget; if (!at) return work(b, status, 'pool-layout-use', { kind, layout: 0, use: 'all' }, async () => { await again(0); status.textContent = 'Everyone without a layout of their own has the columns as delivered.'; }); return work(b, status, 'pool-layout-use', { kind, layout: at, use: 'all' }, async () => { await again(at); done?.(at); status.textContent = `${row().name} is the default for everyone who has chosen no other.`; }); }) : null,
        own ? button('Remove', () => work([], status, 'pool-layout-remove', { layout: at }, async () => { await again(0); done?.(); status.textContent = 'The layout is removed.'; }), { class: 'danger' }) : null, useIt,
        own ? button('Save the changes', e => need() && send({ id: at, use: 'me' }, e.currentTarget)) : null, button(own ? 'Save as a new one' : 'Save as my layout', e => need() && send({ use: 'me' }, e.currentTarget), { class: own ? null : 'primary' })].filter(Boolean));
    }
    async function again(id) { data = await route('pool-layout-list', { kind }); start(data.rows.some(r => r.id === id) ? id : 0); status.textContent = id ? 'Saved. It counts for you from now on.' : ''; }
    document.body.append(box); start(data.rows.some(r => r.id === data.now) ? data.now : 0); box.showModal();
  }
  window.chooseLayout = chooser;

  /* ---- the list on the screen ---- */
  const form = el('pool-filter'), bar = form.querySelector('.filters'), more = input('more', { type: 'hidden' }); form.append(more);
  const FIELDS = [['sub', 'Subnominal'], ['period', 'Period'], ['doc', 'Document or invoice'], ['remark', 'Final remarks'], ['account', 'Account'], ['order', 'Order code']], SCREEN = ['sub', 'period', 'branch', 'doc', 'aed', 'uid', 'common', 'issue', 'files', 'original', 'remarks', 'review', 'account', 'entry', 'taken', 'shared', 'order', 'nextflag', 'linked'];
  let now = null, heads = new Map(), filterNames = new Map(), extra = new Map();  // the layout in use, and the headings of the columns by key
  const write = () => { more.value = JSON.stringify(Object.fromEntries([...extra].filter(([, x]) => x.value.trim()).map(([k, x]) => [k, x.value.trim()]))); };
  function filters() {
    const want = now?.filters || FIELDS.map(f => f[0]), kept = new Map([...extra].map(([k, x]) => [k, x.value])); for (const x of extra.values()) x.parentElement.remove(); extra = new Map();
    for (const [k] of FIELDS) { const label = form.elements[k].closest('label'); label.hidden = !want.includes(k); if (label.hidden && form.elements[k].value) form.elements[k].value = ''; }
    const before = bar.querySelector('button[type=submit]');
    for (const k of want.filter(k => filterNames.has(k) && !FIELDS.some(f => f[0] === k))) { const x = node('input', { autocomplete: 'off', spellcheck: 'false', maxlength: '200', placeholder: 'Any part', value: kept.get(k) || '', oninput: write }); extra.set(k, x); before.before(node('label', { class: 'more-filter' }, now?.columns.find(c => c[0] === k)?.[1] || filterNames.get(k), x)); }
    write();
  }
  /* The list was opened from elsewhere with filters of its own: the added ones are emptied, and a filter that counts is there to be seen. */
  window.poolAsked = () => {
    for (const x of extra.values()) x.value = ''; form.elements.order.value = ''; write(); const want = now?.filters || FIELDS.map(f => f[0]);
    for (const [k] of FIELDS) form.elements[k].closest('label').hidden = !want.includes(k) && !form.elements[k].value;
  };
  async function look() {
    try { const r = await route('pool-layout-list', { kind: 'screen' }); heads = new Map(r.columns); filterNames = new Map(r.filters); now = r.rows.find(x => x.id === r.now)?.spec || null; filters(); } catch (e) { now = null; }
  }
  const reload = async () => { await look(); await loadLocal('pool', 0); };
  bar.querySelector('#pool-export').before(button('Columns and filters', () => chooser('screen', reload), { id: 'pool-layout', 'aria-haspopup': 'dialog' }));
  /* The table of the list by the layout: the chosen columns in their order; what is not chosen is under View details. Without one, as delivered. */
  window.poolShown = (headers, rows, opts) => {
    if (!now) return table(headers, rows, opts);
    const values = headers.map(h => !!opts.beside?.heads[h]), wanted = now.columns.map(([k, h]) => [heads.get(k), h]).filter(([h]) => h), at = wanted.map(([h]) => headers.findIndex((x, i) => x === h && !values[i])), rest = headers.map((_, i) => i).filter(i => !values[i] && !at.includes(i)), tail = headers.map((_, i) => i).filter(i => values[i]);
    const names = wanted.map(([h]) => h), back = new Map(), put = r => { const x = [...at.map(i => i < 0 ? '' : r[i]), ...rest.map(i => r[i]), ...tail.map(i => r[i])]; back.set(x, r); return x; }, own = f => f && (row => f(back.get(row)));
    const host = table([...names, ...rest.map(i => headers[i]), ...tail.map(i => headers[i])], rows.map(put), { ...opts, primary: names, give: [], pick: own(opts.pick), rowData: own(opts.rowData), pickOn: names.includes('Subnominal') ? 'Subnominal' : names[0], cells: Object.fromEntries(Object.entries(opts.cells || {}).map(([k, f]) => [k, (x, row) => f(x, back.get(row))])), ...(opts.beside ? { beside: { ...opts.beside, hold: opts.beside.hold.filter(h => names.includes(h)) } } : {}) });
    const called = new Map(wanted.filter(([, h]) => h)); host.classList.add('own-columns'); host.style.setProperty('--columns', names.length);
    for (const th of host.querySelectorAll('thead th')) if (called.has(th.textContent)) { th.title = th.textContent; th.textContent = called.get(th.title); }
    for (const td of host.querySelectorAll('tbody td[data-label]')) if (called.has(td.dataset.label)) td.dataset.label = called.get(td.dataset.label);
    return host;
  };

  /* ---- before the Excel file is saved ---- */
  const status = el('pool-export-status'), go = el('pool-export');
  go.onclick = async () => {
    let r; try { r = await route('pool-layout-list', { kind: 'excel' }); } catch (e) { status.textContent = e.message; return; }
    const f = form.elements, own = {}, pickOf = (from, name) => { const x = from.cloneNode(true); x.name = name; x.value = from.value; return x; }, rows = node('div', { class: 'filter-rows' }), told = line();
    for (const [k] of FIELDS) own[k] = ['remark', 'account'].includes(k) ? pickOf(f[k], k) : input(k, { value: f[k].value, placeholder: f[k].placeholder });
    const known = r.columns.length ? filterNames.size ? [...filterNames] : (await route('pool-layout-list', { kind: 'screen' })).filters : [], add = (k = '', v = '') => { const s = options(node('select', { 'aria-label': 'Column' }), known, k || known[0][0]), x = input('v', { value: v, placeholder: 'Any part of the text', 'aria-label': 'Text' }), li = node('div', { class: 'filter-row' }, s, x, button('×', () => li.remove(), { class: 'close-x', 'aria-label': 'Remove this filter' })); rows.append(li); return x; };
    for (const [k, x] of extra) if (x.value.trim()) add(k, x.value.trim());
    const layout = node('select', { name: 'layout' }), lay = () => options(layout, [[0, 'As delivered'], ...r.rows.map(x => [x.id, `${x.name}${x.mine ? '' : ` (${by(x.owner)})`}${x.all ? ' · default for everyone' : ''}`])], r.now), what = node('p', { class: 'sub' }), tell = () => { const x = r.rows.find(y => y.id === Number(layout.value))?.spec; what.textContent = x ? `${some(x.columns.length, 'column')}; values of the registers: ${r.registers.find(y => y[0] === x.registers)[1].toLowerCase()}.` : 'All columns, with the values of the registers beside them.'; }; lay(); tell(); layout.onchange = tell;
    const save = node('button', { class: 'primary', text: 'Save the Excel file' }), box = node('dialog', { class: 'form-dialog', 'aria-label': 'Download the Exception Pool', onclose: () => box.remove() }, node('form', { onsubmit: e => {
      e.preventDefault(); const q = { layout: layout.value, more: JSON.stringify(Object.fromEntries([...rows.children].map(li => [li.children[0].value, li.children[1].value.trim()]).filter(x => x[1]))) }; for (const k in own) q[k] = own[k].value;
      work(save, told, 'export-pool', q, x => { box.close(); saved(status)(x); });
    } }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: 'Download the Exception Pool' }), node('p', { text: 'Which lines, and which layout. The filters are those of the list; change them here for this file only.' }))),
      node('div', { class: 'dialog-body' }, node('h3', { text: 'Lines' }), node('div', { class: 'forms' }, ...FIELDS.map(([k, t]) => field(t, own[k]))), rows, button('Add a filter', () => add().focus()), node('h3', { text: 'Layout' }), node('div', { class: 'forms' }, field('Columns', layout), button('Make or change a layout', () => chooser('excel', async () => { r = await route('pool-layout-list', { kind: 'excel' }); lay(); tell(); }))), what, node('p', { class: 'warning-line', text: r.warning })),
      node('div', { class: 'dialog-foot' }, told, button('Cancel', () => box.close()), save)));
    document.body.append(box); box.showModal();
  };
  void look().then(() => { if (now && !el('page-pool').hidden) void loadLocal('pool', localPages.pool); });
})();
