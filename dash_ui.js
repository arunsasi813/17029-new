/* The Dashboard, the start of the Credit tab, and the panel in Opening & Subnominals that says which subnominals are credit ones.
   The figures come from dashboard.py, one kind of information at a time. appearance.py adds this file after files_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work } = window.kit;
  const root = document.documentElement, NAME = { debit: 'Debit', credit: 'Credit' };
  const PICKS = [['all', 'All subnominals'], ['debit', 'Debit only'], ['credit', 'Credit only'], ['some', 'Selected'], ['pair', 'Selected with its credit']];
  const STYLES = [['chart', 'Chart'], ['table', 'Table'], ['tiles', 'Tiles'], ['both', 'Chart and table']];
  const short = n => { const a = Math.abs(n), [d, u] = a >= 1e9 ? [1e9, 'B'] : a >= 1e6 ? [1e6, 'M'] : a >= 1e4 ? [1e3, 'K'] : [1, '']; return (n / d).toLocaleString('en-GB', { maximumFractionDigits: 1 }) + u; };

  /* ---- 1. what is asked for ---- */
  const kind = node('select', { name: 'kind' }), style = options(node('select', { name: 'style' }), STYLES), by = options(node('select', { name: 'by' }), [['doc', 'Documents'], ['line', 'Lines']]);
  const show = options(node('select', { name: 'show' }), [['aed', 'Amount (AED)'], ['n', 'How many']]), pick = options(node('select', { name: 'pick' }), PICKS);
  const said = line(), subs = node('div', { class: 'dash-subs', hidden: true }), out = node('div');
  let chosen = new Set(), data = null, turn = 0;
  const wish = () => ({ kind: kind.value || 'summary', by: by.value, pick: pick.value, subs: [...chosen].join(',') });
  const excel = button('Save to Excel', () => work(excel, said, 'dashboard-export', wish(), x => { said.textContent = `Saved ${x}.`; }), { 'data-part': 'files.save' });
  el('dash-box').append(node('div', { class: 'dash-asks' }, field('Information', kind), field('Style', style), field('Values', show), field('Count by', by), field('Subnominals', pick), node('div', { class: 'pager' }, excel, button('Refresh', () => load()))), subs, said, out);
  kind.parentElement.classList.add('wide');
  const keep = changes => { route('save-appearance', changes).catch(() => { /* only the next start does not know it */ }); };
  kind.onchange = () => { keep({ dash_kind: kind.value }); load(); };
  by.onchange = () => { keep({ dash_by: by.value }); load(); };
  style.onchange = () => { keep({ dash_style: style.value }); draw(); };
  show.onchange = () => { keep({ dash_show: show.value }); draw(); };
  pick.onchange = () => { if (['all', 'debit', 'credit'].includes(pick.value)) { keep({ dash_pick: pick.value }); chosen = new Set(); } else choose(); load(); };
  /* Selected: any of them. Selected with its credit: one, with those it goes with. */
  function choose() {
    if (!data?.every.length) return;
    const own = data.every.filter(([s]) => chosen.has(s));
    if (pick.value === 'pair') { const start = own[0] || data.every.find(([s]) => data.every.some(x => x[2] === s)) || data.every[0]; chosen = new Set([start[0]]); } else if (!own.length) chosen = new Set([data.every[0][0]]);
  }
  function drawSubs() {
    subs.hidden = !['some', 'pair'].includes(pick.value); if (subs.hidden) return;
    const one = pick.value === 'pair';
    subs.replaceChildren(node('span', { text: one ? 'Subnominal' : 'Subnominals' }), ...data.every.map(([s, side, other]) => {
      const b = button('', () => { if (one) chosen = new Set([s]); else chosen.has(s) && chosen.size > 1 ? chosen.delete(s) : chosen.add(s); drawSubs(); load(); }, { 'aria-pressed': String(chosen.has(s)), title: side === 'credit' ? `Credit${other ? ', goes with ' + other : ', not linked yet'}` : 'Debit' });
      b.append(node('i', { 'data-side': side, 'aria-hidden': 'true' }), s); return b;
    }));
  }
  async function load() {
    const mine = ++turn; said.textContent = data ? '' : 'Working out the figures…'; const slow = setTimeout(() => { if (mine === turn) said.textContent = 'Working out the figures…'; }, 400);
    try {
      const r = await route('dashboard', wish()); if (mine !== turn) return;
      data = r; options(kind, r.kinds, r.kind); drawSubs(); draw(); said.textContent = '';
    } catch (e) { if (mine === turn) { said.textContent = e.message; if (!data) options(kind, [['summary', 'Summary']], 'summary'); } } finally { clearTimeout(slow); }
  }

  /* ---- 2. how it is shown ---- */
  const value = x => x ? show.value === 'n' || data.counts ? x[0] : Number(x[1]) : 0;
  const written = x => !x ? '–' : show.value === 'n' || data.counts ? count(x[0]) : amount(x[1]);
  const what = () => data.counts ? data.unit : show.value === 'n' ? data.unit === 'waiting' ? 'waiting' : data.unit : (data.what || 'Open balance') + ', AED';
  const called = name => /^\d{4}-\d{2}$/.test(name) ? month(name) : name;
  /* A click leads to the lines, in the tab of their side. */
  function lead(row, side) {
    const go = row[2]; if (!go || !window.may('pool.view')) return null;
    const own = data.sides.length === 1 ? data.sides[0] : side; if (!own && !go.sub) return null;
    const at = go.sub ? data.every.find(x => x[0] === go.sub)?.[1] || own : own;
    const only = !go.sub && data.pick === 'some' && data.subs.length === 1 ? { sub: data.subs[0] } : {};
    return () => { const q = { ...only, ...go }; at === root.dataset.side ? window.openLines(q) : window.openTab(at, q); };
  }
  function draw() {
    if (!data) return;
    el('dash-note').textContent = `${data.subs.length ? some(data.subs.length, 'subnominal') : 'No subnominal'}${data.sides.length === 2 ? ', debit and credit' : data.sides.length ? ', ' + data.sides[0] : ''}. ${data.kind === 'matched' ? 'Reconciliations made in the app.' : `Open and pending lines${data.by === 'doc' ? ', counted by document number' : ''}.`}`;
    const parts = [];
    if (data.tiles) parts.push(node('div', { class: 'tiles dash-figures' }, ...data.tiles.map(([k, name, v, note, page]) => {
      const text = k === 'aed' ? amount(v) : k === 'month' ? month(v) || '–' : count(v), props = { type: 'button', class: 'tile', onclick: () => go(page) };
      return node('button', props, node('span', { text: name }), node('b', { text }), node('small', { text: note }));
    })));
    const missing = emptyNote();
    if (missing) parts.push(missing); else {
      const head = node('div', { class: 'dash-head' }, node('h2', { text: data.kind === 'summary' ? 'By subnominal' : data.title }), data.sides.length === 2 ? node('div', { class: 'legend' }, ...data.sides.map(s => node('span', {}, node('i', { 'data-side': s, 'aria-hidden': 'true' }), NAME[s]))) : null,
        node('p', { text: `${data.note}. ${what().replace(/^./, x => x.toUpperCase())}.` }));
      const s = style.value, body = [head];
      if (s === 'chart' || s === 'both') body.push(['months', 'ageing', 'matched'].includes(data.kind) ? columns() : bars());
      if (s === 'tiles') body.push(cards());
      if (s === 'table' || s === 'both') body.push(figures()); else body.push(node('details', { class: 'month-figures' }, node('summary', { text: 'Show the figures' }), figures()));
      parts.push(node('section', { class: 'panel' }, ...body));
    }
    out.replaceChildren(...parts);
  }
  const go = page => { const side = data.sides.length === 1 ? data.sides[0] : root.dataset.side; side === root.dataset.side ? navigate(page) : window.openTab(side, { page }); };
  function emptyNote() {
    const setup = () => node('div', { class: 'pager' }, button('Opening & Subnominals', () => navigate('admin')));
    const text = !data.every.length ? 'No subnominal has an opening pool yet. Register one under Opening & Subnominals.' : data.pick === 'credit' && !data.subs.length || data.kind === 'pairs' && !data.rows.length ? 'No credit subnominal is declared yet, or none for this choice. Declare and link them under Opening & Subnominals.' : !data.rows.length ? 'Nothing is open here.' : '';
    return text ? node('section', { class: 'panel' }, node('h2', { text: data.title }), node('p', { class: 'sub', text }), /Opening &/.test(text) && !window.pageOff('admin') ? setup() : null) : null;
  }
  /* The hint of a mark: every side of its row. */
  function hint(tip, chart, mark, row) {
    const open = () => {
      tip.replaceChildren(node('strong', { text: called(row[0]) }), ...Object.entries(row[1]).map(([s, x]) => node('div', { text: `${data.sides.length === 2 ? NAME[s] + ': ' : ''}${data.counts ? '' : amount(x[1]) + ' AED, '}${count(x[0])} ${x[0] === 1 && data.unit.endsWith('s') ? data.unit.slice(0, -1) : data.unit}` })));
      tip.hidden = false; const room = chart.getBoundingClientRect(), b = mark.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
      tip.style.left = Math.max(0, Math.min(room.width - w, b.left - room.left + b.width / 2 - w / 2)) + 'px'; tip.style.top = (b.height > 60 ? 0 : b.top - room.top > h + 8 ? b.top - room.top - h - 4 : b.bottom - room.top + 6) + 'px';
    }, shut = () => { tip.hidden = true; };
    mark.addEventListener('pointerenter', open); mark.addEventListener('focus', open); mark.addEventListener('pointerleave', shut); mark.addEventListener('blur', shut);
  }
  const speak = row => `${called(row[0])}: ` + Object.entries(row[1]).map(([s, x]) => `${data.sides.length === 2 ? NAME[s] + ' ' : ''}${written(x)}`).join(', ');
  /* Months and ages, in their order: columns from one zero line. */
  function columns() {
    const values = data.rows.flatMap(r => Object.values(r[1]).map(value)), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, unit = 10 ** Math.floor(Math.log10(span / 3));
    const whole = data.counts || show.value === 'n', step = Math.max(whole ? 1 : 0, [1, 2, whole ? 2 : 2.5, 5, 10].map(x => x * unit).find(x => x * 4 >= span)), first = Math.floor(low / step), last = Math.max(first + 1, Math.ceil(high / step));
    const ticks = Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step), bottom = ticks[0], range = ticks[ticks.length - 1] - bottom;
    const part = v => (v / range * 100).toFixed(2) + '%', at = v => 'bottom:' + part(v - bottom), tip = node('div', { class: 'month-tip', hidden: true });
    const chart = node('div', { class: 'month-chart dash-chart' }), two = data.sides.length === 2;
    const marks = data.rows.map(r => {
      const to = lead(r), bar = node('button', { type: 'button', class: 'month-bar' + (two ? ' two' : ''), 'aria-label': speak(r) + (to ? '. Open these lines' : ''), onclick: to },
        ...Object.entries(r[1]).map(([s, x]) => { const v = value(x); return v ? node('b', { 'data-side': s, class: v < 0 ? 'below' : null, style: `${at(Math.min(v, 0))};height:${part(Math.abs(v))}` }) : null; }));
      hint(tip, chart, bar, r); return bar;
    });
    const label = n => /^\d{4}-\d{2}$/.test(n) ? new Date(n + '-15').toLocaleDateString('en-GB', { month: 'short', year: '2-digit' }) : n;
    chart.append(node('div', { class: 'month-axis', 'aria-hidden': 'true' }, ...ticks.map(v => node('span', { style: at(v), text: short(v) }))),
      node('div', { class: 'month-plot' }, ...ticks.map(v => node('i', { class: v ? null : 'zero', style: at(v) })), ...marks), node('div', { class: 'month-names', 'aria-hidden': 'true' }, ...data.rows.map(r => node('span', { text: label(r[0]) }))), tip);
    return chart;
  }
  /* Names: one bar a line, from the zero line to the right or, below zero, to the left. */
  function bars() {
    const values = data.rows.flatMap(r => Object.values(r[1]).map(value)), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, zero = -low / span * 100;
    const tip = node('div', { class: 'month-tip', hidden: true }), chart = node('div', { class: 'dash-chart' }), list = node('div', { class: 'bars', style: `--zero:${zero.toFixed(2)}%` });
    for (const r of data.rows) {
      const to = lead(r, Object.keys(r[1])[0]), sides = Object.entries(r[1]);
      const row = node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : { tabindex: '0' }), class: 'bar-row', 'aria-label': speak(r) + (to ? '. Open these lines' : '') },
        node('span', { title: r[0] }, called(r[0]), r[3] ? node('small', { text: r[3] }) : null),
        node('div', { class: 'bar-line' }, ...sides.map(([s, x]) => { const v = value(x), w = Math.abs(v) / span * 100; return node('b', { 'data-side': s, class: v < 0 ? 'below' : null, style: `width:${w.toFixed(2)}%;margin-left:${(v < 0 ? zero - w : zero).toFixed(2)}%` }); })),
        node('em', {}, ...sides.map(([, x]) => node('span', { text: written(x) }))));
      hint(tip, chart, row, r); list.append(row);
    }
    chart.append(list, tip); return chart;
  }
  function cards() {
    return node('div', { class: 'tiles dash-tiles' }, ...data.rows.map(r => {
      const sides = Object.entries(r[1]), to = lead(r, sides[0]?.[0]);
      return node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'tile', 'data-side': sides.length > 1 ? 'both' : sides[0]?.[0] }, node('span', { text: called(r[0]) + (r[3] ? `, ${r[3]}` : '') }),
        ...sides.map(([s, x]) => node('b', { text: (sides.length > 1 ? NAME[s] + ' ' : '') + written(x) })), node('small', { text: data.counts ? data.unit : sides.map(([s, x]) => show.value === 'n' ? amount(x[1]) + ' AED' : `${count(x[0])} ${data.unit}`).join(', ') }));
    }));
  }
  function figures() {
    if (data.table) return table(data.table.headers, data.table.rows.map(r => r.map((v, i) => /month|Period|Released/.test(data.table.headers[i]) ? called(v) : v)), { onDoc: x => window.open360(x) });
    const two = data.sides.length === 2, head = data.kind === 'months' ? 'Accounting month' : data.kind === 'subs' || data.kind === 'summary' ? 'Subnominal' : data.title;
    const cells = s => [`${two ? NAME[s] + ' ' : ''}${two ? data.unit : data.unit.replace(/^./, x => x.toUpperCase())}`, ...(data.counts ? [] : [`${two ? NAME[s] + ' ' : ''}AED`])];
    const rows = data.rows.map(r => [called(r[0]), ...data.sides.flatMap(s => { const x = r[1][s] || [0, '0.00']; return data.counts ? [count(x[0])] : [count(x[0]), x[1]]; })]);
    if (rows.length > 1 && !data.partly) rows.push(['Total', ...data.sides.flatMap(s => { const x = data.total[s]; return data.counts ? [count(x[0])] : [count(x[0]), x[1]]; })]);
    return table([head, ...data.sides.flatMap(cells)], rows);
  }

  /* ---- 3. the start of the Credit tab ---- */
  const credit = el('credit-box'), creditSaid = line();
  async function creditStart() {
    try {
      const [list, r] = await Promise.all([route('side-list', {}), window.pageOff('dash') ? null : route('dashboard', { kind: 'pairs', pick: 'credit', by: 'doc' })]), own = list.rows.filter(x => x.side === 'credit');
      const open = new Map((r?.table?.rows || []).map(x => [x[1], x]));
      credit.replaceChildren(node('section', { class: 'panel wip' }, node('h2', { text: 'Work in progress' }),
        node('p', { text: 'What works here: declaring credit subnominals, registering their opening, and all of Pools & matching for them. What comes later: loading the monthly files of the credit nominal and generating its exceptions. Their file layout is still to be agreed.' }),
        node('ol', { class: 'credit-steps' }, node('li', { text: 'Declare the credit subnominals, with the debit subnominal each goes with. The link can also be made or changed later.' }), node('li', { text: 'Register the opening pool of each one.' }), node('li', { text: 'Reconcile, comment, split and take entries as on the debit side. The Dashboard shows both sides together.' })),
        node('div', { class: 'pager' }, window.pageOff('admin') ? null : button('Opening & Subnominals', () => navigate('admin'), { class: 'primary' }), window.pageOff('pool') ? null : button('Exception Pool', () => navigate('pool')), button('Dashboard, debit with credit', () => { pick.value = 'all'; wanted = 'pairs'; navigate('dash'); }))),
        node('section', { class: 'panel' }, node('h2', { text: 'Credit subnominals' }), own.length ? table(['Subnominal', 'Goes with', 'Credit nominal', 'Released to', 'Credit open AED', 'Debit open AED', 'Documents open on both sides'],
          own.map(x => { const o = [...open.values()].find(v => v[1].split(', ').includes(x.sub)); return [x.sub, x.other.join(', ') || 'Not linked yet', x.nominal || '–', month(x.last) || 'No opening yet', o ? o[3] : '0.00', o ? o[2] : '0.00', o ? count(o[5]) : '0']; }))
          : node('p', { class: 'sub', text: 'None is declared yet.' })), creditSaid);
    } catch (e) { creditSaid.textContent = e.message; credit.append(creditSaid); }
  }
  let wanted = '', ready = false;  // ready: the choices of the last time are there

  /* ---- 4. Opening & Subnominals: debit or credit ---- */
  const sideForm = node('form', {}), sideSaid = line(), sideList = node('div'), other = input('debit', { list: 'debit-subs', placeholder: 'Link later' });
  const sub = input('sub', { list: 'side-subs', required: true, placeholder: 'e.g. M900' }), to = options(node('select', { name: 'to' }), [['credit', 'Credit'], ['debit', 'Debit']]), nominal = input('nominal', { inputmode: 'numeric', maxlength: '10', placeholder: 'Optional' }), why = input('reason', { required: true, maxlength: '500' });
  const saveSide = node('button', { class: 'primary', text: 'Save' });
  sideForm.append(node('div', { class: 'forms' }, field('Subnominal', sub), field('It is a', to), field('Goes with debit subnominal', other), field('Credit nominal', nominal), field('Reason', why)), node('div', { class: 'pager' }, saveSide), sideSaid,
    node('datalist', { id: 'side-subs' }), node('datalist', { id: 'debit-subs' }));
  to.onchange = () => { other.disabled = nominal.disabled = to.value === 'debit'; if (other.disabled) other.value = nominal.value = ''; };
  let known = [];
  sub.onchange = () => { const x = known.find(k => k.sub === sub.value.trim().toUpperCase()); if (x?.side === 'credit') { to.value = 'credit'; to.onchange(); other.value = x.other[0] || ''; nominal.value = x.nominal; } };
  sideForm.onsubmit = e => {
    e.preventDefault(); if (!sideForm.reportValidity()) return;
    work(saveSide, sideSaid, 'side-save', { sub: sub.value, to: to.value, debit: other.value, nominal: nominal.value, reason: why.value }, async text => { sideForm.reset(); to.onchange(); await sidePanel(); sideSaid.textContent = text; void loadSubCodes(); });
  };
  const sideBox = node('section', { class: 'close-panel', 'data-part': 'setup.opening' }, node('h2', { text: 'Debit and credit subnominals' }),
    node('p', { text: 'Every subnominal is a debit one until it is declared as credit here, with or without the debit subnominal it goes with. The Debit tab shows the debit ones, the Credit tab the credit ones, the Dashboard both.' }), sideForm, sideList);
  el('page-admin').querySelector('.intro').after(sideBox);
  async function sidePanel() {
    try {
      const r = await route('side-list', {}); known = r.rows;
      sideForm.querySelector('#side-subs').replaceChildren(...known.map(x => new Option(x.sub))); sideForm.querySelector('#debit-subs').replaceChildren(...known.filter(x => x.side === 'debit').map(x => new Option(x.sub)));
      const rows = known.map(x => [x.sub, NAME[x.side], x.other.join(', ') || (x.side === 'credit' ? 'Not linked yet' : '–'), x.nominal || '–', month(x.last) || 'No opening yet', x.active ? 'Active' : 'Inactive', x.actor ? window.person(x.actor) : '–', when(x.at) || '–']), of = new Map(rows.map((row, i) => [row, known[i]]));
      const change = row => { const x = of.get(row); sub.value = x.sub; to.value = 'credit'; to.onchange(); other.value = x.side === 'credit' ? x.other[0] || '' : ''; nominal.value = x.nominal; why.value = ''; sideForm.scrollIntoView({ block: 'center' }); (x.side === 'credit' ? other : to).focus(); };
      sideList.replaceChildren(rows.length ? table(r.headers, rows, { ...(window.rights?.level === 'viewer' ? {} : { actionsWidth: 96, actions: row => [button('Change', () => change(row))] }) }) : node('p', { class: 'sub', text: 'No subnominal is registered yet.' }),
        ...(r.log.length ? [node('details', {}, node('summary', { text: 'Latest changes' }), table(r.log_headers, r.log.map(x => [when(x[0]), x[1], x[2], x[3], window.person(x[4])])))] : []));
    } catch (e) { sideSaid.textContent = e.message; }
  }

  /* ---- 5. the Input Centre of the Credit tab ---- */
  if (root.dataset.side === 'credit') {
    el('page-inputs').querySelector('.intro').after(node('section', { class: 'panel wip' }, node('h2', { text: 'Work in progress' }),
      node('p', { text: 'The monthly files of the credit nominal cannot be loaded yet: their layout is still to be agreed. Below are the files and registers of the workspace, which both sides use. They are loaded in the Debit tab.' })));
    document.head.append(node('style', { text: '#page-inputs .intro-actions,#page-inputs [data-files],#page-inputs #upload-one,#files>section:first-child,#page-inputs details:has(>#activate){display:none!important}' }));
  }

  /* Once the last choices and the rights of this person are known. */
  const start = () => { if (ready && window.rights && !window.pageOff('dash') && !el('page-dash').hidden) void load(); };
  document.addEventListener('rights', () => { if (!data) start(); });
  const shell = window.shellOpen;
  window.shellOpen = id => {
    shell(id);
    if (id === 'dash') { if (wanted) { options(kind, [[wanted, '']], wanted); wanted = ''; } start(); }
    if (id === 'credit') void creditStart();
    if (id === 'admin') void sidePanel();
  };
  const prefs = window.shellPreferences;
  window.shellPreferences = async p => {
    if (p.dash_kind) options(kind, [[p.dash_kind, '']], p.dash_kind);
    for (const [select, key] of [[style, 'dash_style'], [by, 'dash_by'], [show, 'dash_show'], [pick, 'dash_pick']]) if (p[key]) select.value = p[key];
    ready = true; start();
    await prefs(p);
  };
})();
