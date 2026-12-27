/* The Dashboard, and the panel in Opening & Subnominals that says which subnominals are credit ones.
   The figures come from dashboard.py, one kind of information at a time. appearance.py adds this file after files_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work, tabs } = window.kit;
  const root = document.documentElement, NAME = { debit: 'Debit', credit: 'Credit' };
  const PICKS = [['all', 'All subnominals'], ['debit', 'Debit only'], ['credit', 'Credit only'], ['some', 'Selected'], ['pair', 'Selected with its credit']];
  const STYLES = [['chart', 'Chart'], ['table', 'Table'], ['tiles', 'Tiles'], ['both', 'Chart and table']];
  const short = n => { const a = Math.abs(n), [d, u] = a >= 1e9 ? [1e9, 'B'] : a >= 1e6 ? [1e6, 'M'] : a >= 1e4 ? [1e3, 'K'] : [1, '']; return (n / d).toLocaleString('en-GB', { maximumFractionDigits: 1 }) + u; };

  /* ---- 1. what is asked for ---- */
  const kind = node('select', { name: 'kind' }), style = options(node('select', { name: 'style' }), STYLES), by = options(node('select', { name: 'by' }), [['doc', 'Documents'], ['line', 'Lines']]);
  const show = options(node('select', { name: 'show' }), [['aed', 'Amount (AED)'], ['n', 'How many'], ['both', 'Amount and how many']]), young = options(node('select', { name: 'young' }), [['split', '0-1, 1-2, 2-3 months'], ['half', '0-1, 1-3 months'], ['whole', '0-3 months as one']]), pick = options(node('select', { name: 'pick' }), PICKS);
  const said = line(), subs = node('div', { class: 'dash-subs', hidden: true }), out = node('div');
  let chosen = new Set(), data = null, turn = 0, shown = true, hidden = new Set();
  let view = 'open';  // or impact, which is a kind of its own with choices of its own
  const wish = () => ({ kind: view === 'impact' ? 'impact' : kind.value || 'glance', ...(view === 'impact' ? impactWish() : {}), by: by.value, pick: pick.value, subs: [...chosen].join(','), young: young.value, ...(shown ? {} : { cards: '0' }) });
  const excel = button('Save to Excel', () => work(excel, said, 'dashboard-export', wish(), x => { said.textContent = `Saved ${x}.`; }), { 'data-part': 'files.save' });
  el('dash-box').append(node('div', { class: 'dash-asks' }, field('Information', kind), field('Style', style), field('Values', show), field('Count by', by), field('Ages up to 3 months', young), field('Subnominals', pick), node('div', { class: 'pager' }, button('Cards', () => whichCards(), { 'data-open-only': '', 'aria-haspopup': 'dialog', title: 'Which cards stand at the top, or none' }), excel, button('Refresh', () => load()))), subs, said, out);
  kind.parentElement.classList.add('wide');
  const keep = changes => { route('save-appearance', changes).catch(() => { /* only the next start does not know it */ }); };
  kind.onchange = () => { keep({ dash_kind: kind.value }); load(); };
  by.onchange = () => { keep({ dash_by: by.value }); load(); };
  style.onchange = () => { keep({ dash_style: style.value }); draw(); };
  young.onchange = () => { keep({ dash_young: young.value }); load(); };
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
      data = r; const may = r.kinds.some(k => k[0] === 'impact'); views.bar.hidden = !may; if (r.kind !== 'impact') options(kind, r.kinds.filter(k => k[0] !== 'impact'), r.kind); drawSubs(); draw(); said.textContent = '';
    } catch (e) { if (mine === turn && view === 'impact' && !data) { views.bar.hidden = true; setView('open'); return void load(); } if (mine === turn) { said.textContent = e.message; if (!data) options(kind, [['glance', 'At a glance']], 'glance'); } } finally { clearTimeout(slow); }
  }

  /* ---- 2. how it is shown ---- */
  const value = x => x ? show.value === 'n' || data.counts ? x[0] : Number(x[1]) : 0;
  const counted = n => some(n, data.unit.replace(/s$/, ''), data.unit);
  const written = x => !x ? '–' : show.value === 'n' || data.counts ? count(x[0]) : amount(x[1]) + (show.value === 'both' ? ` (${count(x[0])})` : '');
  /* The same for the eye: with both, how many stands small below the amount. */
  const figure = x => x && show.value === 'both' && !data.counts ? [amount(x[1]), node('small', { class: 'below-it', text: counted(x[0]) })] : [written(x)];
  const what = () => data.counts ? data.unit : show.value === 'n' ? data.unit === 'waiting' ? 'waiting' : data.unit : (data.what || 'Open balance') + ', AED' + (show.value === 'both' ? ' and how many ' + data.unit : '');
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
    const impact = data.kind === 'impact'; style.parentElement.hidden = impact || data.kind === 'glance'; young.parentElement.hidden = !(impact || data.kind === 'ageing' || data.ages || data.panels?.ages);
    if (impact) { const missing = emptyNote(); return out.replaceChildren(...(missing ? [missing] : impactPanels())); }
    const parts = shown && data.cards?.some(c => !hidden.has(c.name)) ? [topCards()] : [], missing = emptyNote();
    if (missing) parts.push(missing); else if (data.kind === 'glance') parts.push(...glance()); else {
      const s = style.value, ages = data.kind === 'remark_age', body = [headOf(data.title, `${data.note}. ${ages ? `${unitName()}, ages on ${dayOf(data.today)}` : what().replace(/^./, x => x.toUpperCase())}.`, !ages || s === 'tiles')];
      if (ages && s !== 'tiles') {
        body.push(ageStrip(data.ages)); if (s !== 'table') body.push(ageBars(data.ages));
        body.push(s === 'chart' ? node('details', { class: 'month-figures' }, node('summary', { text: 'Show the figures' }), heat(data.ages)) : heat(data.ages));
      } else {
        if (s === 'chart' || s === 'both') body.push(['months', 'ageing', 'matched'].includes(data.kind) ? columns(data.rows) : bars(data.rows));
        if (s === 'tiles') body.push(cards());
        if (s === 'table' || s === 'both') body.push(figures()); else body.push(node('details', { class: 'month-figures' }, node('summary', { text: 'Show the figures' }), figures()));
      }
      parts.push(node('section', { class: 'panel' }, ...body));
    }
    out.replaceChildren(...parts);
  }
  const headOf = (title, text, sides) => node('div', { class: 'dash-head' }, node('h2', { text: title }), sides && data.sides.length === 2 ? node('div', { class: 'legend' }, ...data.sides.map(s => node('span', {}, node('i', { 'data-side': s, 'aria-hidden': 'true' }), NAME[s]))) : null, node('p', { text }));
  const unitName = () => show.value === 'n' ? data.unit.replace(/^./, x => x.toUpperCase()) : show.value === 'both' ? `AED and ${data.unit}` : 'AED', dayOf = d => new Date(d + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  /* The cards that can stand at the top: all of them on or off, and each by itself. Kept for this PC. */
  const CARDS = ['Open balance', 'Older than 3 months', 'Older than 6 months', 'Without a final remark', 'Receivables pending', 'Manual items', 'Ready to be reconciled', 'Differ from OF', 'Entries waiting for OF', 'OF balance missing'];
  function whichCards() {
    const tick = (name, on, act) => { const box = node('input', { type: 'checkbox', autocomplete: 'off', onchange: () => act(box.checked) }); box.checked = on; return [box, node('label', { class: 'inline-switch' }, box, node('span', { text: name }))]; };
    const each = CARDS.map(name => tick(name, !hidden.has(name), on => { on ? hidden.delete(name) : hidden.add(name); keep({ dash_hide: CARDS.filter(x => hidden.has(x)).join('|') }); draw(); }));
    const usable = () => each.forEach(([box]) => { box.disabled = !shown; });
    const [, all] = tick('Show the cards', shown, on => { shown = on; keep({ dash_cards: on ? '1' : '0' }); usable(); on && !data?.cards ? load() : draw(); });
    const shut = button('Close', () => d.close(), { class: 'primary' }), d = node('dialog', { class: 'form-dialog', 'aria-label': 'Cards at the top', onclose: () => d.remove() }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: 'Cards at the top' }), node('p', { text: 'One without anything to say is left out by itself.' }))),
      node('div', { class: 'dialog-body card-ticks' }, all, node('div', {}, ...each.map(x => x[1]))), node('div', { class: 'dialog-foot' }, shut));
    usable(); document.body.append(d); d.showModal();
  }
  /* The cards at the top. The mark says how it stands: done, to be looked at, wrong. */
  const TONE = { good: ['✓', 'Fine'], wait: ['!', 'To be looked at'], bad: ['✕', 'Differs'], info: ['→', 'Can be done'] };
  function topCards() {
    const cards = data.cards.filter(c => !hidden.has(c.name)).map(c => {
      const page = { 'ar-manual': 'ar', 'reco-ready': 'reco' }[c.page] || c.page, leads = c.page === 'ar-manual' ? () => window.openTab('debit', { page: c.page }) : () => go(page, c.side);  // SLP is a file of the debit side
      const to = c.items && c.n && window.may('pool.view') ? () => items(c.items) : window.pageOff(page) ? null : leads, part = c.share == null ? null : Math.max(0, Math.min(1, c.share)), tone = TONE[c.tone];
      const many = some(c.n, c.unit.replace(/s$/, ''), c.unit), [first, second] = c.aed == null ? [count(c.n), c.unit] : show.value === 'n' ? [count(c.n), `AED ${amount(c.aed)}`] : [amount(c.aed), many], note = c.note.replace(/\b\d{4}-\d{2}\b/g, month);
      const rest = part == null ? note : (part && part < 0.01 ? 'under 1' : Math.round(part * 100)) + '% of all';
      return node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'tile', 'data-tone': c.tone || null, title: [c.name, rest].filter(Boolean).join(': ') },
        node('span', {}, node('span', { text: c.name }), tone ? node('i', { class: 'tone', 'aria-label': tone[1], role: 'img', text: tone[0] }) : null), node('b', { text: first }), node('small', {}, node('em', { text: second }), rest ? node('span', { class: 'rest', text: ' · ' + rest }) : null),
        part == null ? null : node('i', { class: 'share', 'aria-hidden': 'true', style: `width:${(part * 100).toFixed(1)}%` }));
    });
    const box = node('div', { class: 'tiles dash-cards' }, ...cards); widths.disconnect(); widths.observe(box); return box;
  }
  /* The cards always take the whole width: one row while each has room, else rows of the same length. The first card takes what would be left empty. */
  const ROOM = 158, widths = new ResizeObserver(([x]) => {
    const box = x.target, n = box.children.length, gap = 8, most = Math.max(2, Math.floor((x.contentRect.width + gap) / (ROOM + gap))), rows = Math.ceil(n / Math.min(n, most)), cols = Math.ceil(n / rows);
    box.style.setProperty('--cols', cols); box.style.setProperty('--first', 1 + cols * rows - n);
  });
  /* At a glance: the ageing by final remark across, months and subnominals side by side, the largest items. */
  function glance() {
    const p = data.panels, words = what().replace(/^./, x => x.toUpperCase());
    return [p.ages ? node('section', { class: 'panel' }, headOf('Ageing by final remarks', `${unitName()}, ages on ${dayOf(data.today)}. Select a figure to see its items.`), ageStrip(p.ages), heat(p.ages)) : null,
      node('div', { class: 'dash-two' }, node('section', { class: 'panel' }, headOf('By accounting month', `${words}. The latest 12 months one by one.`, true), columns(p.months)), node('section', { class: 'panel' }, headOf('By subnominal', words + '.', true), bars(data.rows))),
      p.largest?.rows.length ? node('section', { class: 'panel' }, headOf('Largest open items', 'The largest net amounts. Select a document to see everything about it.'), listing(p.largest)) : null].filter(Boolean);
  }
  const listing = (t, close) => table(t.headers, t.rows.map(r => r.map((v, i) => /month|Period|Released/.test(t.headers[i]) ? called(v) : v)), { onDoc: x => { close?.(); window.open360(x); } });
  /* How many items are in each age, as one bar, with its legend. A darker step is older. */
  const pct = (n, all) => { const p = n / (all || 1) * 100; return (p && p < 1 ? 'under 1' : Math.round(p)) + '%'; }, step = a => a[2] ? String(a[2]) : 'off';
  function ageStrip(t) {
    const [cells, all] = t.total, see = i => () => items({ age: t.ages[i][0] }), can = window.may('pool.view');
    return node('div', { class: 'age-all' }, node('div', { class: 'age-strip', 'aria-hidden': 'true' }, ...cells.map((x, i) => x[0] ? node('i', { 'data-step': step(t.ages[i]), style: `flex-grow:${x[0]}`, title: `${t.ages[i][0]}: ${count(x[0])} ${data.unit}, AED ${amount(x[1])}` }) : null)),
      node('div', { class: 'age-legend' }, ...cells.map((x, i) => node(x[0] && can ? 'button' : 'div', { ...(x[0] && can ? { type: 'button', onclick: see(i) } : {}), title: x[0] ? `AED ${amount(x[1])}` : null }, node('i', { 'data-step': step(t.ages[i]), 'aria-hidden': 'true' }), node('span', { text: t.ages[i][0] }), node('b', { text: count(x[0]) }), node('small', { text: pct(x[0], all[0]) })))));
  }
  /* The same for each final remark: how long a bar is says how many items it has. */
  function ageBars(t) {
    const most = Math.max(...t.rows.map(r => r[2][0]), 1);
    return node('div', { class: 'bars age-bars' }, ...t.rows.map(([name, cells, all]) => node('div', { class: 'bar-row', 'aria-label': `${name}: ` + cells.map((x, i) => x[0] ? `${t.ages[i][0]} ${count(x[0])}` : '').filter(Boolean).join(', '), tabindex: '0' }, node('span', { title: name, text: name === '(Blank)' ? 'No final remark' : name }),
      node('div', { class: 'age-strip', style: `width:${Math.max(0.6, all[0] / most * 100).toFixed(2)}%` }, ...cells.map((x, i) => x[0] ? node('i', { 'data-step': step(t.ages[i]), style: `flex-grow:${x[0]}`, title: `${name}, ${t.ages[i][0]}: ${count(x[0])} ${data.unit}, AED ${amount(x[1])}` }) : null)), node('em', {}, node('span', { text: `${count(all[0])} ${data.unit}` })))));
  }
  /* Final remarks down, ages across. A stronger ground is a larger figure. */
  const REMARKS = { head: 'Final remarks', name: 'Ageing by final remarks', may: r => r[0] !== 'Others', ask: (r, i, t) => ({ remark: r[0], ...(i === null ? {} : { age: t.ages[i][0] }) }), called: r => r[0] === '(Blank)' ? 'No final remark' : r[0], last: 'Oldest' };
  function heat(t, as = REMARKS) {
    const size_ = x => Math.abs(value(x)), high = Math.max(...t.rows.flatMap(r => r[1].map(size_)), 0) || 1, can = window.may('pool.view'), all = t.total[1];
    const cell = (x, of, i, r) => {
      if (!x[0]) return node('td', { class: 'num none', text: '–' });
      const words = `${as.called(r)}, ${t.ages[i][0]}: ${count(x[0])} ${data.unit}, AED ${amount(x[1])}, ${pct(x[0], of[0])} of the row`;
      return node('td', { class: 'num', style: `--heat:${(6 + 36 * Math.sqrt(size_(x) / high)).toFixed(1)}%` }, can && as.may(r) ? node('button', { type: 'button', title: words, 'aria-label': words, onclick: () => items(as.ask(r, i, t)) }, ...figure(x)) : node('span', { title: words }, ...figure(x)));
    };
    const wrap = node('div', { class: 'table-wrap lookup-wrap heat-wrap', tabindex: '0', role: 'region', 'aria-label': as.name }, node('table', { class: 'keep heat' + (as.kind ? ' ' + as.kind : '') }, node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: as.head }), ...t.ages.map(([a, old]) => node('th', { scope: 'col', class: old ? 'num old' : 'num', title: old && as.kind !== 'by-sub' ? 'Older than 6 months' : null, text: a })), node('th', { scope: 'col', class: 'num', text: 'Total' }), as.all === false ? null : node('th', { scope: 'col', text: 'Of all' }), as.last ? node('th', { scope: 'col', text: as.last }) : null)),
      node('tbody', {}, ...t.rows.map(r => { const [, cells, sum, oldest] = r; return node('tr', { 'data-class': as.mark?.(r) || null }, node('th', { scope: 'row' }, can && as.may(r) && sum[0] ? node('button', { type: 'button', class: 'link-cell', onclick: () => items(as.ask(r, null, t)), text: as.called(r) }) : as.called(r)), ...cells.map((x, i) => cell(x, sum, i, r)),
        node('td', { class: 'num sum' }, ...figure(sum)), as.all === false ? null : node('td', {}, node('div', { class: 'meter' }, node('div', {}, node('i', { style: `width:${(sum[0] / (all[0] || 1) * 100).toFixed(1)}%` })), node('small', { text: pct(sum[0], all[0]) }))), as.last ? node('td', { text: month(oldest) || '–' }) : null); })),
      node('tfoot', {}, node('tr', {}, node('th', { scope: 'row', text: 'Total' }), ...t.total[0].map(x => node('td', { class: 'num' }, ...(x[0] ? figure(x) : ['–']))), node('td', { class: 'num sum' }, ...figure(all)), as.all === false ? null : node('td', { text: some(all[0], data.unit.slice(0, -1), data.unit) }), as.last ? node('td') : null))));
    return wrap;
  }
  /* The items behind a figure, in a window of its own. ask_: remark and age, one of them or both. */
  async function items(ask_) {
    const text = line(), list = node('div'), q = { ...wish(), ...ask_ }, name = [data.impact?.rows.find(r => r[4] === ask_.cat)?.[0], ask_.of, ask_.remark === '(Blank)' ? 'No final remark' : ask_.remark, ask_.age].filter(Boolean).join(', ') || 'Open documents', note = node('p', { text: 'Looking for the items…' });
    const shut = button('Close', () => d.close(), { class: 'primary' }), save = button('Save to Excel', () => work(save, text, 'dashboard-export', { ...q, items: '1' }, x => { text.textContent = `Saved ${x}.`; }), { 'data-part': 'files.save' });
    const to = ask_.remark && !ask_.age ? lead([name, {}, { remark: ask_.remark }], data.sides.length === 1 ? data.sides[0] : root.dataset.side) : null, pool = to ? button('Open in the Exception Pool', () => { d.close(); to(); }) : null;
    const d = node('dialog', { class: 'form-dialog wide-dialog', 'aria-label': name, onclose: () => d.remove() }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: name }), note)), node('div', { class: 'dialog-body' }, list), node('div', { class: 'dialog-foot' }, text, pool, save, shut));
    document.body.append(d); d.showModal(); shut.focus();
    try {
      const r = await route('dashboard-items', q); if (!d.isConnected) return;
      note.textContent = `${count(r.total)} open ${r.unit}, AED ${amount(r.aed)}.${r.total > r.rows.length ? ` The ${count(r.rows.length)} largest are shown, the Excel file has all.` : ''}`;
      list.replaceChildren(r.rows.length ? listing(r, () => d.close()) : node('p', { class: 'sub', text: 'Nothing is open there any more.' }));
    } catch (e) { note.textContent = e.message; }
  }
  const go = (page, at) => { const side = at || (data.sides.length === 1 ? data.sides[0] : root.dataset.side); side === root.dataset.side ? navigate(page) : window.openTab(side, { page }); };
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
  function columns(rows) {
    const values = rows.flatMap(r => Object.values(r[1]).map(value)), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, unit = 10 ** Math.floor(Math.log10(span / 3));
    const whole = data.counts || show.value === 'n', step = Math.max(whole ? 1 : 0, [1, 2, whole ? 2 : 2.5, 5, 10].map(x => x * unit).find(x => x * 4 >= span)), first = Math.floor(low / step), last = Math.max(first + 1, Math.ceil(high / step));
    const ticks = Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step), bottom = ticks[0], range = ticks[ticks.length - 1] - bottom;
    const part = v => (v / range * 100).toFixed(2) + '%', at = v => 'bottom:' + part(v - bottom), tip = node('div', { class: 'month-tip', hidden: true });
    const chart = node('div', { class: 'month-chart dash-chart' }), two = data.sides.length === 2;
    const marks = rows.map(r => {
      const to = lead(r), bar = node('button', { type: 'button', class: 'month-bar' + (two ? ' two' : ''), 'aria-label': speak(r) + (to ? '. Open these lines' : ''), onclick: to },
        ...Object.entries(r[1]).map(([s, x]) => { const v = value(x); return v ? node('b', { 'data-side': s, class: v < 0 ? 'below' : null, style: `${at(Math.min(v, 0))};height:${part(Math.abs(v))}` }) : null; }));
      hint(tip, chart, bar, r); return bar;
    });
    const label = n => /^\d{4}-\d{2}$/.test(n) ? new Date(n + '-15').toLocaleDateString('en-GB', { month: 'short', year: '2-digit' }) : n;
    chart.append(node('div', { class: 'month-axis', 'aria-hidden': 'true' }, ...ticks.map(v => node('span', { style: at(v), text: short(v) }))),
      node('div', { class: 'month-plot' }, ...ticks.map(v => node('i', { class: v ? null : 'zero', style: at(v) })), ...marks), node('div', { class: 'month-names', 'aria-hidden': 'true' }, ...rows.map(r => node('span', { text: label(r[0]) }))), tip);
    return chart;
  }
  /* Names: one bar a line, from the zero line to the right or, below zero, to the left. */
  function bars(rows) {
    const values = rows.flatMap(r => Object.values(r[1]).map(value)), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, zero = -low / span * 100;
    const tip = node('div', { class: 'month-tip', hidden: true }), chart = node('div', { class: 'dash-chart' }), list = node('div', { class: 'bars', style: `--zero:${zero.toFixed(2)}%` });
    for (const r of rows) {
      const to = lead(r, Object.keys(r[1])[0]), sides = Object.entries(r[1]);
      const row = node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : { tabindex: '0' }), class: 'bar-row', 'aria-label': speak(r) + (to ? '. Open these lines' : '') },
        node('span', { title: r[0] }, called(r[0]), r[3] ? node('small', { text: r[3] }) : null),
        node('div', { class: 'bar-line' }, ...sides.map(([s, x]) => { const v = value(x), w = Math.abs(v) / span * 100; return node('b', { 'data-side': s, class: v < 0 ? 'below' : null, style: `width:${w.toFixed(2)}%;margin-left:${(v < 0 ? zero - w : zero).toFixed(2)}%` }); })),
        node('em', {}, ...sides.map(([, x]) => node('span', {}, ...figure(x)))));
      hint(tip, chart, row, r); list.append(row);
    }
    chart.append(list, tip); return chart;
  }
  function cards() {
    return node('div', { class: 'tiles dash-tiles' }, ...data.rows.map(r => {
      const sides = Object.entries(r[1]), to = lead(r, sides[0]?.[0]);
      return node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'tile', 'data-side': sides.length > 1 ? 'both' : sides[0]?.[0] }, node('span', { text: called(r[0]) + (r[3] ? `, ${r[3]}` : '') }),
        ...sides.map(([s, x]) => node('b', { text: (sides.length > 1 ? NAME[s] + ' ' : '') + (show.value === 'n' || data.counts ? count(x[0]) : amount(x[1])) })), node('small', { text: data.counts ? data.unit : sides.map(([s, x]) => show.value === 'n' ? amount(x[1]) + ' AED' : `${count(x[0])} ${data.unit}`).join(', ') }));
    }));
  }
  function figures() {
    if (data.table) return listing(data.table);
    const two = data.sides.length === 2, head = data.kind === 'months' ? 'Accounting month' : data.kind === 'subs' ? 'Subnominal' : data.title;
    const cells = s => [`${two ? NAME[s] + ' ' : ''}${two ? data.unit : data.unit.replace(/^./, x => x.toUpperCase())}`, ...(data.counts ? [] : [`${two ? NAME[s] + ' ' : ''}AED`])];
    const rows = data.rows.map(r => [called(r[0]), ...data.sides.flatMap(s => { const x = r[1][s] || [0, '0.00']; return data.counts ? [count(x[0])] : [count(x[0]), x[1]]; })]);
    if (rows.length > 1 && !data.partly) rows.push(['Total', ...data.sides.flatMap(s => { const x = data.total[s]; return data.counts ? [count(x[0])] : [count(x[0]), x[1]]; })]);
    return table([head, ...data.sides.flatMap(cells)], rows);
  }

  /* ---- 3. Impact: where the open balance probably goes, by the computed values (impact.py) ---- */
  const REGISTERS = [['raf', 'RAF'], ['lg', 'LG'], ['short', 'Short / Over'], ['emd', 'EMD'], ['others', 'Other subnominals']], percent = (name, more) => input(name, { type: 'number', min: '0', max: '100', step: 'any', inputmode: 'decimal', ...more });
  const every = percent('pct', { value: '10', required: true }), own = Object.fromEntries(REGISTERS.map(([k]) => [k, percent('pct_' + k)]));
  const linked = node('input', { type: 'checkbox', name: 'linked', autocomplete: 'off' }), beside = node('input', { type: 'checkbox', name: 'emdpaid', autocomplete: 'off' });
  const impactWish = () => ({ pct: every.value, pcts: REGISTERS.filter(([k]) => own[k].value !== '').map(([k]) => `${k}:${own[k].value}`).join(','), linked: linked.checked ? '1' : '0', emdpaid: beside.checked ? '1' : '0' });
  const impactAsks = node('div', { class: 'impact-asks', hidden: true }, node('fieldset', {}, node('legend', { text: 'Variance allowed, % of the open amount' }), field('All', every), ...REGISTERS.map(([k, name]) => field(name, own[k]))),
    node('div', { class: 'impact-ticks' }, node('label', { class: 'inline-switch' }, linked, node('span', { text: 'Count linked tickets of the next month as Next month' })), node('label', { class: 'inline-switch' }, beside, node('span', { text: 'Paid Seat also where EMD has another amount' }))));
  let typing = 0;
  const adjust = () => { clearTimeout(typing); const w = impactWish(); for (const k in own) own[k].placeholder = every.value; if ([every, ...Object.values(own)].every(x => x.checkValidity())) { keep({ dash_pct: w.pct, dash_pcts: w.pcts, dash_linked: w.linked, dash_emdpaid: w.emdpaid }); void load(); } else said.textContent = 'Enter the variance as a number from 0 to 100.'; };
  for (const x of [every, ...Object.values(own)]) { x.addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(adjust, 600); }); x.addEventListener('change', adjust); }
  linked.onchange = beside.onchange = adjust;
  const views = tabs([['open', 'Open balance'], ['impact', 'Impact']], key => { if (key === view) return; setView(key); keep({ dash_view: key }); data = null; out.replaceChildren(); void load(); });
  function setView(key) { view = key; for (const [k, b] of Object.entries(views.buttons)) b.setAttribute('aria-pressed', String(k === key)); impactAsks.hidden = key !== 'impact'; kind.parentElement.hidden = key === 'impact'; for (const b of el('dash-box').querySelectorAll('[data-open-only]')) b.hidden = key === 'impact'; if (key === 'impact') style.parentElement.hidden = true; }
  el('dash-box').querySelector('.dash-asks').before(views.bar); el('dash-box').querySelector('.dash-asks').after(impactAsks); views.bar.classList.add('dash-views'); setView('open');
  const stamp = at => { const [day, time] = at.split(' '); return dayOf(day) + (time ? ', ' + time : ''); };  // in the time of this PC already
  /* What stands below the choices. */
  function impactPanels() {
    const x = data.impact, by = Object.fromEntries(x.rows.map(r => [r[4], r])), all = x.total[1], can = window.may('pool.view'), words = `${unitName()}. A document is in one class only.`;
    const tile = (name, cell, note, tone, to) => node(to && cell[0] ? 'button' : 'div', { ...(to && cell[0] ? { type: 'button', onclick: to } : {}), class: 'tile', 'data-tone': tone || null }, node('span', {}, node('span', { text: name }), tone ? node('i', { class: 'tone', 'aria-label': TONE[tone][1], role: 'img', text: TONE[tone][0] }) : null),
      node('b', { text: show.value === 'n' ? count(cell[0]) : amount(cell[1]) }), node('small', {}, node('em', { text: show.value === 'n' ? `AED ${amount(cell[1])}` : counted(cell[0]) }), node('span', { class: 'rest', text: ` · ${note}` })), node('i', { class: 'share', 'aria-hidden': 'true', style: `width:${(cell[0] / (all[0] || 1) * 100).toFixed(1)}%` }));
    const behind = cat => can ? () => items({ cat }) : null, share = c => `${pct(c[0], all[0])} of all`;
    const cards = node('div', { class: 'tiles dash-cards' }, tile('Open balance', all, some(data.subs.length, 'subnominal')), tile('Explained', x.explained, share(x.explained), 'good'), tile('Possible P&L impact', by.pl[2], share(by.pl[2]), by.pl[2][0] ? 'bad' : 'good', behind('pl')),
      ...(by.open ? [tile('Not computed yet', by.open[2], share(by.open[2]), 'wait', behind('open'))] : []));
    widths.disconnect(); widths.observe(cards);
    const compute = window.pageOff('compute') ? null : button('Computations', () => go('compute'));
    const state = x.states.filter(s => s.at.length).map(s => `${s.name}${s.months.length ? ' ' + s.months.map(month).join(', ') : ''}: ${[...new Set(s.at)].map(stamp).join(' to ')}`).join(' · ');
    const warning = node('div', { class: 'impact-warning', role: 'note' }, node('i', { 'aria-hidden': 'true', text: '!' }), node('div', {}, node('strong', { text: x.warning }), ...x.notes.map(n => node('span', { text: n })), state ? node('small', { text: `Computed: ${state}.` }) : null), compute);
    const classes = { head: 'Class', name: 'Impact by age', may: () => true, ask: (r, i, t) => ({ cat: r[4], ...(i === null ? {} : { age: t.ages[i][0] }) }), called: r => r[0], last: 'Oldest', mark: r => r[4] };
    const subsOf = { head: 'Subnominal', name: 'Impact by subnominal', may: () => true, ask: (r, i, t) => ({ of: r[0], ...(i === null ? {} : { cat: t.ages[i][2] }) }), called: r => r[0], last: '', all: false, kind: 'by-sub' }, none = [0, '0.00'];
    const across = { ages: x.rows.map(r => [r[0], r[4] === 'pl', r[4]]), rows: x.subs.map(([s, , cells]) => [s, x.rows.map(r => cells[r[4]] || none), cells['']]), total: [x.rows.map(r => r[2]), all] };
    return [warning, cards, node('section', { class: 'panel' }, headOf('Where the open balance probably goes', `${words} Select a class to see its documents.`), classBars(x.rows, all, can)),
      node('section', { class: 'panel' }, headOf('Ageing', `${unitName()}, ages on ${dayOf(data.today)}. Select a figure to see its documents.`), heat(x, classes)), ...(x.subs.length > 1 ? [node('section', { class: 'panel' }, headOf('By subnominal', words), heat(across, subsOf))] : []),
      node('details', { class: 'panel impact-rules' }, node('summary', { text: 'How a document finds its class' }), node('ol', {}, ...x.rules.map(r => node('li', { text: r })))) ];
  }
  /* A line for each class, from zero to the right or, below zero, to the left; below its name what it is made of. */
  function classBars(rows, all, can) {
    const values = rows.map(r => value(r[2])), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, zero = -low / span * 100;
    return node('div', { class: 'bars impact-bars', style: `--zero:${zero.toFixed(2)}%` }, ...rows.map((r, i) => {
      const [name, , sum, , key, note, parts] = r, v = values[i], w = Math.abs(v) / span * 100, made = parts.map(([, text, n]) => `${text} ${count(n)}`).join(' · '), plain = !made || key === 'next' && parts.length === 1;
      return node(can && sum[0] ? 'button' : 'div', { ...(can && sum[0] ? { type: 'button', onclick: () => items({ cat: key }) } : {}), class: 'bar-row', 'data-class': key, title: `${name}: ${note}. ${count(sum[0])} ${data.unit}, AED ${amount(sum[1])}` },
        node('span', {}, node('b', { text: name }), node('small', { text: plain ? note : made }), key === 'pl' && sum[0] ? node('small', { text: `Debit ${amount(r[7][0])}, credit ${amount(r[7][1])}` }) : null), node('div', { class: 'bar-line' }, v ? node('b', { class: v < 0 ? 'below' : null, style: `width:${w.toFixed(2)}%;margin-left:${(v < 0 ? zero - w : zero).toFixed(2)}%` }) : null),
        node('em', {}, node('span', {}, ...(sum[0] ? figure(sum) : ['–']))), node('small', { class: 'of-all', text: sum[0] ? pct(sum[0], all[0]) : '' }));
    }));
  }

  let ready = false;  // ready: the choices of the last time are there

  /* ---- 4. Opening & Subnominals: debit or credit ---- */
  const sideForm = node('form', {}), sideSaid = line(), sideList = node('div'), other = input('debit', { list: 'debit-subs', placeholder: 'Link later' });
  const sub = input('sub', { list: 'side-subs', required: true, placeholder: 'e.g. M900' }), to = options(node('select', { name: 'to' }), [['credit', 'Credit'], ['debit', 'Debit']]), why = input('reason', { required: true, maxlength: '500' });
  const saveSide = node('button', { class: 'primary', text: 'Save' });
  sideForm.append(node('div', { class: 'forms' }, field('Subnominal', sub), field('It is a', to), field('Goes with debit subnominal', other), field('Reason', why)), node('div', { class: 'pager' }, saveSide), sideSaid,
    node('datalist', { id: 'side-subs' }), node('datalist', { id: 'debit-subs' }));
  to.onchange = () => { other.disabled = to.value === 'debit'; if (other.disabled) other.value = ''; };
  let known = [];
  sub.onchange = () => { const x = known.find(k => k.sub === sub.value.trim().toUpperCase()); if (x?.side === 'credit') { to.value = 'credit'; to.onchange(); other.value = x.other[0] || ''; } };
  sideForm.onsubmit = e => {
    e.preventDefault(); if (!sideForm.reportValidity()) return;
    work(saveSide, sideSaid, 'side-save', { sub: sub.value, to: to.value, debit: other.value, reason: why.value }, async text => { sideForm.reset(); to.onchange(); await sidePanel(); sideSaid.textContent = text; void loadSubCodes(); });
  };
  const sideBox = node('section', { class: 'close-panel', 'data-part': 'setup.opening' }, node('h2', { text: 'Debit and credit subnominals' }),
    node('p', { text: 'Every subnominal of nominal 17029 is a debit one until it is declared as credit here, with or without the debit subnominal it goes with. The Debit tab shows the debit ones, the Credit tab the credit ones, the Dashboard both.' }), sideForm, sideList);
  el('page-admin').querySelector('.intro').after(sideBox);
  async function sidePanel() {
    try {
      const r = await route('side-list', {}); known = r.rows;
      sideForm.querySelector('#side-subs').replaceChildren(...known.map(x => new Option(x.sub))); sideForm.querySelector('#debit-subs').replaceChildren(...known.filter(x => x.side === 'debit').map(x => new Option(x.sub)));
      const rows = known.map(x => [x.sub, NAME[x.side], x.other.join(', ') || (x.side === 'credit' ? 'Not linked yet' : '–'), month(x.last) || 'No opening yet', x.active ? 'Active' : 'Inactive', x.actor ? window.person(x.actor) : '–', when(x.at) || '–']), of = new Map(rows.map((row, i) => [row, known[i]]));
      const change = row => { const x = of.get(row); sub.value = x.sub; to.value = 'credit'; to.onchange(); other.value = x.side === 'credit' ? x.other[0] || '' : ''; why.value = ''; sideForm.scrollIntoView({ block: 'center' }); (x.side === 'credit' ? other : to).focus(); };
      sideList.replaceChildren(rows.length ? table(r.headers, rows, { ...(window.rights?.level === 'viewer' ? {} : { actionsWidth: 96, actions: row => [button('Change', () => change(row))] }) }) : node('p', { class: 'sub', text: 'No subnominal is registered yet.' }),
        ...(r.log.length ? [node('details', {}, node('summary', { text: 'Latest changes' }), table(r.log_headers, r.log.map(x => [when(x[0]), x[1], x[2], x[3], window.person(x[4])])))] : []));
    } catch (e) { sideSaid.textContent = e.message; }
  }

  /* ---- 5. the Input Centre of the Credit tab: OF is all it needs ---- */
  if (root.dataset.side === 'credit') {
    el('page-inputs').querySelector('.intro').after(node('p', { class: 'lead', text: 'A credit subnominal is made of the Receivables and Spreadsheet postings in OF, so the OF file of the month is all it needs. When one OF file holds the debit and the credit subnominals, load it once: both tabs use it. The documents of a receivable come with the clearing file, under Receivables Pending.' }));
    const role = el('upload-one').querySelector('[name=role]'); if (role) for (const o of [...role.options]) if (o.value !== 'OF') o.remove();
  }

  /* Once the last choices and the rights of this person are known. */
  const start = () => { if (ready && window.rights && !window.pageOff('dash') && !el('page-dash').hidden) void load(); };
  document.addEventListener('rights', () => { if (!data) start(); });
  const shell = window.shellOpen;
  window.shellOpen = id => {
    shell(id);
    if (id === 'dash') start();
    if (id === 'admin') void sidePanel();
  };
  const prefs = window.shellPreferences;
  window.shellPreferences = async p => {
    if (p.dash_kind) options(kind, [[p.dash_kind, '']], p.dash_kind);
    every.value = p.dash_pct || '10'; for (const x of (p.dash_pcts || '').split(',')) { const [k, v] = x.split(':'); if (own[k]) own[k].value = v; } for (const k in own) own[k].placeholder = every.value; linked.checked = p.dash_linked === '1'; beside.checked = p.dash_emdpaid === '1'; if (p.dash_view === 'impact') setView('impact');
    for (const [select, key] of [[style, 'dash_style'], [by, 'dash_by'], [show, 'dash_show'], [young, 'dash_young'], [pick, 'dash_pick']]) if (p[key]) select.value = p[key];
    shown = p.dash_cards !== '0'; hidden = new Set((p.dash_hide || '').split('|').filter(Boolean));
    ready = true; start();
    await prefs(p);
  };
})();
