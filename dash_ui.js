/* The Dashboard.
   The Dashboard is a set of slides, listed at its left. A slide shows one kind of information of dashboard.py in the room the window has,
   without scrolling: what does not fit goes to the next page of the slide. A figure opens what is behind it. The charts are in chart_ui.js.
   appearance.py adds this file after chart_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work } = window.kit;
  const { svg, moveChart, spark, ring, scale, short, countUp } = window.charts;
  const root = document.documentElement, NAME = { debit: 'Debit', credit: 'Credit' };
  const PICKS = [['all', 'All subnominals'], ['debit', 'Debit only'], ['credit', 'Credit only'], ['some', 'Selected'], ['pair', 'Selected with its credit']];

  /* ---- 1. the slides, and what is asked for ---- */
  const GROUPS = [['Overview', ['glance', 'movement', 'close', 'matched']], ['Ageing', ['impact', 'impact_subs', 'remark_age', 'ageing']], ['Open balance', ['months', 'subs', 'remarks', 'accounts', 'sources', 'pairs', 'largest']]];
  const BRIEF = { impact: 'By impact', impact_subs: 'Impact by subnominal', remark_age: 'By final remark', ageing: 'By age', months: 'By month', largest: 'Largest items' };  // shorter names for the list of slides
  const ICONS = { glance: 'M4 4h7v8H4z M13 4h7v5h-7z M13 11h7v9h-7z M4 14h7v6H4z', movement: 'M3 17l5-6 4 3 8-9 M15 5h5v5', close: 'M5 4h14v16H5z M8 9l2 2 4-4 M8 16h8', matched: 'M4 8h13l-3-3 M20 16H7l3 3', impact: 'M12 3l9 16H3z M12 10v4 M12 16.500v.01', impact_subs: 'M4 5h16v14H4z M4 10h16 M10 10v9',
    remark_age: 'M5 4h14v11H9l-4 4z M9 8h6 M9 11h4', ageing: 'M12 4a8 8 0 1 0 .01 0 M12 8v4l3 2', months: 'M4 6h16v14H4z M4 10h16 M8 3v4 M16 3v4', subs: 'M4 6h10 M4 12h16 M4 18h7', remarks: 'M4 4h9l7 7-8 8-8-8z M8 8h.01', accounts: 'M4 9l8-5 8 5 M5 9v9 M10 9v9 M14 9v9 M19 9v9 M3 20h18', sources: 'M12 3v10 M8 9l4 4 4-4 M4 15v5h16v-5', pairs: 'M12 4v16 M4 8h5 M4 12h5 M15 8h5 M15 12h5', largest: 'M5 20V10 M10 20V4 M15 20v-7 M20 20v-4' };
  const FORMS = { glance: [], impact: ['table', 'chart'], remark_age: ['table', 'chart'], impact_subs: [], largest: [] }, FORM = { chart: 'Chart', table: 'Table', tiles: 'Tiles' };
  const formsOf = key => FORMS[key] || ['chart', 'table', 'tiles'], aged = key => ['impact', 'remark_age'].includes(key);
  let slides = [], at = 'glance', page = 0, pages = 1, style = 'chart', ageStyle = 'table', away = new Set();  // slides: [key, name]; away: those left out
  let chosen = new Set(), data = null, turnNo = 0, shown = true, hidden = new Set(), kept = new Map(), waiting = false;
  const by = options(node('select', { name: 'by' }), [['doc', 'Documents'], ['line', 'Lines']]), show = options(node('select', { name: 'show' }), [['aed', 'Amount (AED)'], ['n', 'How many'], ['both', 'Amount and how many']]);
  const young = options(node('select', { name: 'young' }), [['split', '0-1, 1-2, 2-3 months'], ['half', '0-1, 1-3 months'], ['whole', '0-3 months as one']]), group = options(node('select', { name: 'group' }), [['review', 'Review comment'], ['remark', 'Final remark']]), pick = options(node('select', { name: 'pick' }), PICKS), which = button('', () => chooseSubs(), { hidden: true, 'aria-haspopup': 'dialog', class: 'dash-which' });
  const asat = options(node('select', { name: 'asat' }), [['month', 'Previous month end'], ['today', 'Today'], ['date', 'A date…']]), asDate = node('input', { type: 'date', max: new Date().toLocaleDateString('en-CA'), 'aria-label': 'Ages as on this date', hidden: true }), asOn = () => asat.value === 'date' ? asDate.value || 'month' : asat.value;
  const said = line(), out = node('div', { class: 'deck-stage' }), names = node('div', { class: 'deck-names', role: 'group', 'aria-label': 'Slides' }), list = node('select', { name: 'slide', 'aria-label': 'Slide' }), place = node('span', { class: 'deck-place', 'aria-live': 'polite' });
  const prev = button('', () => turn(-1), { class: 'deck-turn', 'aria-label': 'Previous slide', title: 'Previous slide (left arrow key)' }), next = button('', () => turn(1), { class: 'deck-turn', 'aria-label': 'Next slide', title: 'Next slide (right arrow key)' });
  prev.append(svg('M15 5l-7 7 7 7')); next.append(svg('M9 5l7 7-7 7'));
  const last = node('div', { class: 'deck-last' }), rail = node('div', { class: 'deck-rail' }, last, names), chipLast = node('span', { class: 'deck-chip' });
  const grouped = key => ['remark_age', 'remarks'].includes(key), spread = new Set();  // spread: the review comments whose final remarks are shown
  const kindOf = key => key === 'impact_subs' ? 'impact' : key;
  const wish = () => { const kind = kindOf(at); return { kind, by: by.value, pick: pick.value, subs: ['some', 'pair'].includes(pick.value) ? [...chosen].join(',') : '', young: young.value, asat: asOn(), ...(grouped(at) ? { group: group.value } : {}), ...(kind === 'impact' ? impactWish() : {}), ...(kind === 'glance' && shown ? {} : { cards: '0' }) }; };
  const excel = button('Excel', () => work(excel, said, 'dashboard-export', wish(), x => { said.textContent = `Saved ${x}.`; }), { 'data-part': 'files.save', title: 'Save this slide to Excel' });
  const pill = (text, x) => node('label', { class: 'pill', title: text }, node('span', { text }), x), mark = (b, d) => { b.prepend(svg(d)); return b; }, groupPill = pill('Show by', group);  // on the slides of the remarks, in their head
  const bar = node('div', { class: 'deck-bar' }, list, chipLast, pill('Subnominals', pick), which, pill('Values', show), pill('Count by', by), pill('Ages', young), pill('Ages as on', asat), asDate, node('div', { class: 'deck-acts' }, said,
    mark(button('Slides', () => whichSlides(), { 'aria-haspopup': 'dialog', title: 'Which slides and cards are shown' }), 'M4 7h10 M18 7h2 M4 17h2 M10 17h10 M16 5v4 M8 15v4'), mark(excel, 'M12 4v11 M8 11l4 4 4-4 M5 20h14'),
    mark(button('', () => { kept = new Map(); void load(); }, { class: 'only-icon', 'aria-label': 'Refresh', title: 'Work the figures out again' }), 'M20 11a8 8 0 1 0-2.500 6 M20 5v6h-6'), node('span', { class: 'deck-step' }, prev, place, next)));
  const main = node('div', { class: 'deck-main' }, bar, out), deck = node('div', { class: 'deck' }, rail, main); el('dash-box').append(deck);
  const keep = changes => { route('save-appearance', changes).catch(() => { /* only the next start does not know it */ }); };
  by.onchange = () => { keep({ dash_by: by.value }); again(); };
  young.onchange = () => { keep({ dash_young: young.value }); again(); };
  asat.onchange = () => { asDate.hidden = asat.value !== 'date'; if (asat.value !== 'date') keep({ dash_asat: asat.value }); else if (!asDate.value) { asDate.focus(); return; } again(); };
  asDate.onchange = () => { if (asDate.value && asDate.validity.valid) again(); };
  group.onchange = () => { keep({ dash_group: group.value }); again(); };
  show.onchange = () => { keep({ dash_show: show.value }); page = 0; draw(); };
  pick.onchange = () => { if (['all', 'debit', 'credit'].includes(pick.value)) { keep({ dash_pick: pick.value }); chosen = new Set(); } else { choose(); chooseSubs(); } again(); };
  list.onchange = () => open(list.value);
  const again = () => { page = 0; drawWhich(); void load(); };
  /* Selected: any of them. Selected with its credit: one, with those it goes with. */
  function choose() {
    if (!data?.every.length) return;
    const own = data.every.filter(([s]) => chosen.has(s));
    if (pick.value === 'pair') { const start = own[0] || data.every.find(([s]) => data.every.some(x => x[2] === s)) || data.every[0]; chosen = new Set([start[0]]); } else if (!own.length) chosen = new Set([data.every[0][0]]);
  }
  function drawWhich() { which.hidden = !['some', 'pair'].includes(pick.value); const own = [...chosen]; which.textContent = own.length > 3 ? `${own.slice(0, 2).join(', ')} and ${own.length - 2} more` : own.join(', ') || 'Choose'; }
  function chooseSubs() {
    if (!data?.every.length) return;
    const one = pick.value === 'pair', box = node('div', { class: 'dash-subs' });
    const fill = () => box.replaceChildren(...data.every.map(([s, side, other]) => {
      const b = button('', () => { if (one) chosen = new Set([s]); else chosen.has(s) && chosen.size > 1 ? chosen.delete(s) : chosen.add(s); fill(); again(); }, { 'aria-pressed': String(chosen.has(s)), title: side === 'credit' ? `Credit${other ? ', goes with ' + other : ', not linked yet'}` : 'Debit' });
      b.append(node('i', { 'data-side': side, 'aria-hidden': 'true' }), s); return b;
    }));
    fill(); dialog(one ? 'Subnominal' : 'Subnominals', one ? 'Its credit or debit subnominals are shown with it.' : 'Tick one or more. The slides follow at once.', [box]);
  }
  /* A window over the slides. */
  function dialog(title, note, body, foot = [], wide = false) {
    const shut = button('Close', () => d.close(), { class: 'primary' }), text = note instanceof Node ? note : node('p', { text: note });
    const d = node('dialog', { class: 'form-dialog' + (wide ? ' wide-dialog' : ''), 'aria-label': title, onclose: () => d.remove() }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: title }), text)), node('div', { class: 'dialog-body' }, ...body), node('div', { class: 'dialog-foot' }, ...foot, shut));
    document.body.append(d); d.showModal(); shut.focus(); return d;
  }

  const live = () => slides.filter(([k]) => !away.has(k));
  function open(key, first = 0) { if (!slides.some(s => s[0] === key)) return; if (key !== at) keep({ dash_kind: key }); at = key; page = first; drawBar(); void load(); }
  /* One page or one slide on or back. After the last comes the first. */
  function turn(step) {
    if (!data || waiting) return;
    if (page + step >= 0 && page + step < pages) { page += step; return draw(step); }
    const all = live(), i = all.findIndex(([k]) => k === at); if (all.length < 2 && i >= 0) { page = 0; return draw(step); }
    out.dataset.way = step > 0 ? 'on' : 'back'; open(all[(i + step + all.length) % all.length][0]);
  }
  function drawBar() {
    const all = live(), i = all.findIndex(([k]) => k === at), known = new Map(all), tight = deck.clientWidth < 1080; bar.classList.toggle('tight', tight); rail.hidden = tight;
    const one = k => { const b = button(BRIEF[k] || known.get(k), () => open(k), { 'aria-pressed': String(k === at), title: known.get(k) }); b.prepend(svg(ICONS[k] || ICONS.subs)); return b; };
    const was = names.contains(document.activeElement); names.replaceChildren(...GROUPS.map(([head, keys]) => [head, keys.filter(k => known.has(k))]).filter(([, keys]) => keys.length).flatMap(([head, keys]) => [node('small', { text: head }), ...keys.map(one)])); options(list, all, at);
    if (was) names.querySelector('[aria-pressed=true]')?.focus();
    prev.disabled = next.disabled = all.length < 2 && pages < 2; place.textContent = i < 0 ? '' : `${i + 1} of ${all.length}`;
    asat.parentElement.hidden = !['glance', 'impact', 'remark_age', 'ageing'].includes(at); asDate.hidden = asat.parentElement.hidden || asat.value !== 'date'; young.parentElement.hidden = !['glance', 'impact', 'remark_age', 'ageing'].includes(at); by.parentElement.hidden = ['movement', 'close', 'matched'].includes(at); show.parentElement.hidden = at === 'movement'; excel.title = grouped(at) && group.value === 'review' ? 'Save this slide to Excel: a download lists the final remarks, not the review comments' : 'Save this slide to Excel'; impactAsks.hidden = kindOf(at) !== 'impact'; drawLast();
  }
  /* The month that was released last, on every slide. */
  function drawLast() {
    const r = data?.released; last.hidden = chipLast.hidden = !r; if (!r) return;
    const text = r.opening ? 'Opening balance' : `${count(r.n)} of ${some(r.of, 'subnominal')}`, open_ = () => items({ what: 'released' }, 'Last released month'), tip = r.opening ? 'No month was added yet' : `Added on ${dayOf(r.at.slice(0, 10))}` + (r.behind.length ? `. Behind: ${r.behind.map(([s, m]) => `${s} (${month(m)})`).join(', ')}` : '');
    last.replaceChildren(node('button', { type: 'button', title: tip, onclick: open_ }, node('small', { text: 'Last released month' }), node('strong', { text: month(r.month) }), node('span', { text })));
    chipLast.hidden = !bar.classList.contains('tight') && rail.clientHeight > 0; chipLast.replaceChildren(node('button', { type: 'button', title: tip, onclick: open_ }, 'Released to ', node('strong', { text: month(r.month) })));
  }
  /* The financial year, April to March, as twelve marks: released by all, by some, not yet. */
  window.yearStrip = yearStrip;
  function yearStrip(r, letters = false) {
    const [y, m] = r.month.split('-').map(Number), first = m < 4 ? y - 1 : y, low = r.behind.reduce((x, [, b]) => b < x ? b : x, r.month);
    return node('span', { class: 'year-strip', 'aria-hidden': 'true' }, ...Array.from({ length: 12 }, (_, i) => { const n = (i + 3) % 12, k = `${first + (i > 8)}-${String(n + 1).padStart(2, '0')}`; return node('i', { 'data-is': k <= low ? 'done' : k <= r.month ? 'part' : null, title: month(k) }, letters ? node('em', { text: 'JFMAMJJASOND'[n] }) : null); }));
  }
  document.addEventListener('keydown', e => {
    if (el('page-dash').hidden || document.querySelector('dialog[open]') || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || e.target.closest?.('input,select,textarea,[contenteditable]')) return;
    const step = { ArrowRight: 1, PageDown: 1, ArrowLeft: -1, PageUp: -1 }[e.key]; if (step) { e.preventDefault(); turn(step); }
  });
  /* The figures of a slide, kept until something else is asked for or Refresh. */
  function get(q) {
    const key = JSON.stringify(q); if (kept.size > 40) kept = new Map();
    if (!kept.has(key)) { const p = route('dashboard', q); kept.set(key, p); p.catch(() => kept.delete(key)); }
    return kept.get(key);
  }
  async function load() {
    const mine = ++turnNo, slow = setTimeout(() => { if (mine === turnNo) { said.textContent = 'Working out the figures…'; out.classList.add('busy'); } }, 250); waiting = true;
    try {
      const r = await get(wish()); if (mine !== turnNo) return;
      data = r; talk = new Map(); heard.clear(); slides = r.kinds.flatMap(([k, name]) => k === 'impact' ? [[k, name], ['impact_subs', 'Impact by subnominal']] : [[k, name]]); waiting = false; said.textContent = ''; drawBar(); drawWhich(); draw();
      // The next slide is worked out in the meantime, so that it is there at once.
      const all = live(), after = all[(all.findIndex(([k]) => k === at) + 1) % all.length]; if (after && after[0] !== at) setTimeout(() => { if (mine === turnNo && !el('page-dash').hidden) { const now = at; at = after[0]; const q = wish(); at = now; get(q).catch(() => { /* said when it is opened */ }); } }, 150);
    } catch (e) {
      if (mine !== turnNo) return; waiting = false;
      if (!slides.length && at !== 'glance') { at = 'glance'; return void load(); }  // the last one is switched off for this person now
      said.textContent = e.message;
    } finally { clearTimeout(slow); if (mine === turnNo) out.classList.remove('busy'); }
  }

  /* ---- 2. one slide ---- */
  const value = x => x ? show.value === 'n' || data.counts ? x[0] : Number(x[1]) : 0;
  const counted = n => some(n, data.unit.replace(/s$/, ''), data.unit);
  const written = x => !x ? '–' : show.value === 'n' || data.counts ? count(x[0]) : amount(x[1]) + (show.value === 'both' ? ` (${count(x[0])})` : '');
  /* The same for the eye: with both, how many stands small below the amount. */
  const figure = x => x && show.value === 'both' && !data.counts ? [amount(x[1]), node('small', { class: 'below-it', text: counted(x[0]) })] : [written(x)];
  const upper = text => text.replace(/^./, x => x.toUpperCase()), called = name => /^\d{4}-\d{2}$/.test(name) ? month(name) : name;
  const unitName = () => data.counts || show.value === 'n' ? upper(data.unit) : show.value === 'both' ? `AED and ${data.unit}` : 'AED', dayOf = d => new Date(d + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  const pct = (n, all) => { const p = n / (all || 1) * 100; return (p && p < 1 ? 'under 1' : Math.round(p)) + '%'; }, step = a => a[2] ? String(a[2]) : 'off', can = () => window.may('pool.view');
  /* A figure, as a button that opens what is behind it. ask_: see dash_items.py. */
  const fig = (x, ask_, title, more = {}) => ask_ && can() && x[0] ? node('button', { type: 'button', class: 'fig', ...more, onclick: () => items(ask_, title) }, ...(more.kids || figure(x))) : node('span', { title: more.title }, ...(more.kids || (x[0] ? figure(x) : ['–'])));

  /* By review comment a row has the final remarks that belong to it as its last item: they follow it while it is spread. */
  const kidsOf = r => { const last_ = r[r.length - 1]; return r[2]?.review || r[4]?.review ? last_ : []; }, kindOfRow = r => r[2]?.review || r[4]?.review;
  /* A final remark can show the comments of its items below it, when an administrator switched that on. They are asked for when it is opened. */
  let talk = new Map(); const heard = new Set(), hasTalk = r => data.comments && !kindOfRow(r) && !r.deep && r[0] !== 'All others' && ['remark_age', 'remarks'].includes(at);
  const deepOf = r => { if (!hasTalk(r) || !heard.has(r[0]) || !talk.has(r[0])) return []; const list = talk.get(r[0]); return list.map(k => Object.assign([...k], { under: r.under || 'none', deep: r[0], among: list, review: r.under })); };
  const spreadOut = rows => rows.flatMap(r => { const kids = kidsOf(r); return kids.length && spread.has(kindOfRow(r)) ? [r, ...kids.flatMap(k => { const x = Object.assign([...k], { under: kindOfRow(r), among: kids }); return [x, ...deepOf(x)]; })] : [r, ...deepOf(r)]; });
  async function listen(name) {
    if (heard.has(name)) { heard.delete(name); return draw(); }
    try {
      if (!talk.has(name)) {
        const mine = talk, r = await route('dashboard-comments', { ...wish(), remark: name }); if (mine !== talk || !data.comments) return;
        const at_ = r.ages && data.ages.ages.map(([a]) => r.ages.indexOf(a)); talk.set(name, r.ages ? r.rows.map(([n, cells, ...more]) => [n, at_.map(i => i < 0 ? [0, '0.00'] : cells[i]), ...more]) : r.rows);
      }
      heard.add(name); draw(); [...out.querySelectorAll('[data-remark-of]')].find(x => x.dataset.remarkOf === name)?.querySelector('.twist')?.focus();
    } catch (e) { said.textContent = e.message; }
  }
  /* The button that opens and closes a review comment. */
  function twist(r) {
    if (hasTalk(r)) { const open = heard.has(r[0]), words = `${open ? 'Hide' : 'Show'} the comments under ${r[0]}`; return node('button', { type: 'button', class: 'twist', 'aria-expanded': String(open), 'aria-label': words, title: words, onclick: e => { e.stopPropagation(); void listen(r[0]); } }, svg('M9 6l6 6-6 6')); }
    const kids = kidsOf(r), kind = kindOfRow(r); if (!kind) return null; if (!kids.length) return node('i', { class: 'twist none', 'aria-hidden': 'true' });
    const open = spread.has(kind); return node('button', { type: 'button', class: 'twist', 'aria-expanded': String(open), 'aria-label': `${open ? 'Hide' : 'Show'} the ${some(kids.length, 'final remark')} of ${r[0]}`, title: open ? 'Hide its final remarks' : `Show its ${some(kids.length, 'final remark')}`, onclick: e => { e.stopPropagation(); open ? spread.delete(kind) : spread.add(kind); draw(); out.querySelector(`[data-kind-of="${kind}"] .twist`)?.focus(); } }, svg('M9 6l6 6-6 6'));
  }
  const deepAsk = r => ({ remark: r.deep, ...(r.review ? { review: r.review } : {}), comment: r[0], ...(r[0] === 'All others' ? { but: besides(r) } : {}) });
  const besides = r => r.among.map(k => k[0]).filter(x => x !== r[0]);
  /* What a row of data.rows stands for, as a question for what is behind it. */
  function askOf(row) {
    if (row[2]?.review) return { review: row[2].review };
    if (row.deep) return deepAsk(row);
    if (row.under) return { review: row.under, remark: row[0], ...(row[0] === 'All others' ? { but: besides(row) } : {}) };
    const name = row[0], rest = field_ => ({ [field_]: name, ...(name === 'All others' || name === 'Earlier' ? { but: data.rows.map(r => r[0]).filter(x => x !== name) } : {}) });
    const own = { subs: () => ({ of: name }), months: () => rest('month'), ageing: () => ({ age: name }), remarks: () => rest('remark'), accounts: () => rest('account'), sources: () => rest('source'), close: () => ({ what: 'gap', of: name }), matched: () => ({ what: 'matched', ...rest('month') }), pairs: () => ({ of: row[2]?.sub, partner: '1' }) }[data.kind];
    return own ? own() : null;
  }
  /* On the bars and tiles of two sides a click on one of them asks for that side. */
  const clicked = (row, name) => { const ask_ = askOf(row); return !ask_ || !can() || !Object.values(row[1]).some(x => x[0]) && data.kind !== 'close' ? null : e => { const hit = e.target.closest('[data-side]'), side = data.sides.length === 2 && hit && e.currentTarget.contains(hit) && hit.dataset.side; items(side ? { ...ask_, half: side } : ask_, called(name || row[0]) + (side ? `, ${NAME[side].toLowerCase()}` : '')); }; };

  /* form: how the slide shows it now. Gives what it is made of: nodes, one of them with rows that can go to the next page. */
  function content(form) {
    const ages = data.ages || data.panels?.ages;
    if (at === 'glance') return [...(shown && data.cards ? topCards() : []), panels(), ages ? node('div', { class: 'deck-ages' }, node('h3', { text: `Ages of the open ${data.unit}` }), ageStrip(ages)) : null];
    if (at === 'movement' && !data.movement.months.length) return [node('p', { class: 'sub', text: 'No month was released yet. These are the opening balances.' }), moveTable()];
    if (at === 'movement') return form === 'table' ? [moveTable()] : form === 'tiles' ? [moveTiles()] : [totals(), moveChart(data.movement.total, { click: moved })];
    if (at === 'impact') return form === 'chart' ? [classBars(data.impact.rows, data.impact.total[1])] : [ageStrip(data.impact), heat(data.impact, CLASSES)];
    if (at === 'impact_subs') { const x = data.impact, none = [0, '0.00']; return [heat({ ages: x.rows.map(r => [r[0], r[4] === 'pl', r[4]]), rows: x.subs.map(([s, , cells]) => [s, x.rows.map(r => cells[r[4]] || none), cells['']]), total: [x.rows.map(r => r[2]), x.total[1]] }, SUBS)]; }
    if (at === 'remark_age') return form === 'chart' ? [ageStrip(ages), ageBars(ages)] : [ageStrip(ages), heat(ages)];
    if (at === 'largest') return [figures()];
    return [form === 'table' ? null : totals(), form === 'table' ? figures() : form === 'tiles' ? cards() : ['months', 'ageing', 'matched'].includes(data.kind) ? columns(data.rows) : bars(spreadOut(data.rows))];
  }
  const ages_ = () => data.ages.rows, wants = () => { const forms = formsOf(at), want = aged(at) ? ageStyle : style; return forms.includes(want) ? want : forms[0] || ''; };
  function draw(way) {
    if (!data || kindOf(at) !== data.kind) return;
    const forms = formsOf(at), form = wants(), missing = emptyNote(), [, title] = slides.find(s => s[0] === at) || [], dated = young.parentElement.hidden ? '' : ` Ages as on ${dayOf(data.today)}.`;
    const switch_ = forms.length ? node('div', { class: 'chip-row seg', role: 'group', 'aria-label': 'Show as' }, ...forms.map(f => button(FORM[f], () => { if (aged(at)) keep({ dash_age_style: ageStyle = f }); else keep({ dash_style: style = f }); page = 0; draw(); }, { 'aria-pressed': String(f === form) }))) : null;
    const note = at === 'impact_subs' ? 'What probably clears the open balance of each subnominal' : data.note, two = !missing && data.sides.length === 2 && !['glance', 'movement', 'impact', 'impact_subs', 'remark_age', 'largest'].includes(at);
    const what = at === 'glance' ? `${some(data.subs.length, 'subnominal')}${data.sides.length === 2 ? ', debit and credit' : data.sides.length ? ', ' + data.sides[0] : ''}.` : `${data.what ? data.what + ', ' : ''}${at === 'movement' ? 'AED' : unitName()}.`;
    const body = node('div', { class: 'deck-body', 'data-kind': at, 'data-form': form }, ...(missing ? [missing] : content(form).filter(Boolean))), rows = node('span', { class: 'deck-rows' });
    if (!missing && kindOf(at) === 'impact') body.prepend(warning());
    const cell = at === 'movement' && form === 'table' ? node('div', { class: 'chip-row seg', role: 'group', 'aria-label': 'What the months show' }, ...[['moved', 'Movement'], ['closing', 'Balance']].map(([k, text]) => button(text, () => { keep({ dash_move: moveCell = k }); draw(); }, { 'aria-pressed': String(k === moveCell) }))) : null;
    const nested = !missing && grouped(at) && data.group === 'review' && form !== 'tiles' ? (at === 'remark_age' ? ages_() : data.rows).filter(r => kidsOf(r).length).map(kindOfRow) : [], all_ = nested.length > 0 && nested.every(k => spread.has(k));
    const spreadGo = nested.length ? button(all_ ? 'Hide the final remarks' : 'Show the final remarks', () => { for (const k of nested) all_ ? spread.delete(k) : spread.add(k); draw(); }, { class: 'deck-spread' }) : null;
    const slide = node('section', { class: 'panel deck-slide', 'aria-label': title }, node('div', { class: 'deck-head' }, node('div', {}, node('h2', { text: title }), node('p', { title: note, text: `${note}. ${what}${dated}` })), two ? node('div', { class: 'legend' }, ...data.sides.map(s => node('span', {}, node('i', { 'data-side': s, 'aria-hidden': 'true' }), NAME[s]))) : null, rows, spreadGo, grouped(at) ? groupPill : null, cell, switch_), body);
    const from = way ? way > 0 ? 'on' : 'back' : out.dataset.way || ''; delete out.dataset.way; if (from) slide.dataset.way = from;
    widths.disconnect(); out.replaceChildren(slide); const tiles = body.querySelector('.dash-cards'); if (tiles) widths.observe(tiles);
    fit(); slide.classList.add('fresh'); setTimeout(() => slide.classList.remove('fresh'), 1000); countUp(slide);  // what moves in is measured where it ends
  }
  /* A slide never scrolls. Its rows take the room there is, from close to roomy; those that do not fit go to the next page of the slide. */
  const ROWS = '.heat tbody tr,.deck-table tbody tr,.bars>.bar-row,.bars>.bar-nest,.dash-tiles>.tile';
  function fit(again = false) {
    const body = out.querySelector('.deck-body'), info = out.querySelector('.deck-rows'); pages = 1;
    if (!body?.clientHeight) return;
    if (at === 'glance') { fitPanels(body); info.textContent = ''; prev.disabled = next.disabled = live().length < 2; return; }
    const units = [...body.querySelectorAll(ROWS)], wide = body.querySelector('.table-wrap'), box = body.getBoundingClientRect(), tiles = !!body.querySelector('.dash-tiles');
    const set = n => body.style.setProperty('--row', n + 'px'), top = u => u.getBoundingClientRect().top, bottom = u => u.getBoundingClientRect().bottom;
    for (const u of units) u.hidden = false; set(0); if (!again) info.textContent = '';
    for (const size of ['', 'less', 'least', 'tiny']) { body.dataset.size = size; if (!wide || wide.scrollWidth <= wide.clientWidth + 1) break; }
    if (!units.length) { prev.disabled = next.disabled = live().length < 2; return; }
    const last = body.lastElementChild, strip = wide && body.querySelector('.age-all'); let starts, first, end, less = 0; if (strip) strip.hidden = false;
    for (let turn_ = 0; turn_ < 16; turn_++) {
      for (const u of units) u.hidden = false;
      const room = box.bottom - top(units[0]) - (bottom(last) - bottom(units.at(-1))) - 1 - less; starts = [0];
      for (let i = 1, from = top(units[0]); i < units.length; i++) if (bottom(units[i]) - from > room && top(units[i]) > top(units[i - 1]) + 1) { starts.push(i); from = top(units[i]); }
      if (starts.length > 1 && strip && !strip.hidden) { strip.hidden = true; continue; }  // rather all rows than the bar above them, which the last line has as well
      pages = starts.length; page = Math.min(page, pages - 1); first = starts[page]; end = starts[page + 1] ?? units.length;
      units.forEach((u, i) => { u.hidden = i < first || i >= end; });
      const over = bottom(last) - box.bottom; if (over <= 0.5 || end - first < 2) break; less += Math.ceil(over);  // the rows of this page can be higher or the columns narrower
    }
    const room = box.bottom - top(units[first]) - (bottom(last) - bottom(units[end - 1])) - 1;
    // The room that is left goes to the rows, to all pages alike.
    const seen = units.slice(first, end), most = pages > 1 ? Math.max(...starts.map((s, i) => (starts[i + 1] ?? units.length) - s)) : seen.length, lines = tiles ? new Set(seen.map(u => Math.round(top(u)))).size : most;
    if (!body.dataset.size && !tiles && room / lines > 43) { body.dataset.size = 'more'; if (bottom(last) > box.bottom || wide && wide.scrollWidth > wide.clientWidth + 1) body.dataset.size = ''; }
    let high = Math.min(tiles ? 150 : body.dataset.size === 'more' ? 58 : 42, Math.floor(room / lines) - (tiles ? 8 : 0)); set(high);
    while (high > 0 && bottom(last) > box.bottom + 0.5) set(high -= 1);
    if (pages > 1) info.textContent = `${count(first + 1)} to ${count(end)} of ${count(units.length)}`;
    place.textContent = place.textContent.split(',')[0] + (pages > 1 ? `, page ${page + 1} of ${pages}` : ''); prev.disabled = next.disabled = live().length < 2 && pages < 2;
    if (!again && Math.abs(body.getBoundingClientRect().height - box.height) > 1) fit(true);  // these texts have made the bar or the head higher
  }
  let sized = 0; new ResizeObserver(() => { cancelAnimationFrame(sized); sized = requestAnimationFrame(() => { if (out.clientHeight && data) { drawBar(); if (at === 'movement' && wants() === 'table') draw(); else fit(); } }); }).observe(out);

  /* Which slides there are, and which cards At a glance has. Kept for this PC. */
  const CARDS = ['Open balance', 'Last released month', 'Reconciliation month', 'Older than 3 months', 'Older than 6 months', 'Without a final remark', 'Receivables pending', 'Manual items', 'Ready to be reconciled', 'Differ from OF', 'Entries waiting for OF', 'OF balance missing'];
  function whichSlides() {
    const tick = (name, on, act) => { const box = node('input', { type: 'checkbox', autocomplete: 'off', onchange: () => act(box.checked, box) }); box.checked = on; return [box, node('label', { class: 'inline-switch' }, box, node('span', { text: name }))]; };
    const own = slides.map(([k, name]) => tick(name, !away.has(k), (on, box) => {
      if (!on && live().length < 2) { box.checked = true; return; }  // one stays
      on ? away.delete(k) : away.add(k); keep({ dash_off: [...away].join('|') }); if (k === at && !on) open(live()[0][0]); else drawBar();
    }));
    const each = CARDS.map(name => tick(name, !hidden.has(name), on => { on ? hidden.delete(name) : hidden.add(name); keep({ dash_hide: CARDS.filter(x => hidden.has(x)).join('|') }); draw(); }));
    const usable = () => each.forEach(([box]) => { box.disabled = !shown; });
    const [, all] = tick('Show the cards', shown, on => { shown = on; keep({ dash_cards: on ? '1' : '0' }); usable(); void load(); });
    usable(); dialog('Slides', 'Choose what the arrows go through. A card without anything to say is left out by itself.', [node('div', { class: 'card-ticks' }, node('div', {}, ...own.map(x => x[1]))), node('h3', { text: 'Cards of At a glance' }), node('div', { class: 'card-ticks' }, all, node('div', {}, ...each.map(x => x[1])))]);
  }
  /* The cards. The mark says how it stands: done, to be looked at, wrong. */
  const TONE = { good: ['✓', 'Fine'], wait: ['!', 'To be looked at'], bad: ['✕', 'Differs'], info: ['→', 'Can be done'] };
  const inWords = text => text.replace(/\b\d{4}-\d{2}-\d{2}\b/g, dayOf).replace(/\b\d{4}-\d{2}\b/g, month);
  const actOf = c => c.items && (c.n || c.month) && can() ? () => items(c.items, c.name, c) : opens(c);
  const toneMark = c => { const tone = TONE[c.tone]; return tone ? node('i', { class: 'tone', 'aria-label': tone[1], role: 'img', text: tone[0] }) : null; };
  /* Three wide ones at the top: the released month, how far it is reconciled, and the open balance. The others are small ones below them. */
  function topCards() {
    const seen = data.cards.filter(c => !hidden.has(c.name)), by_ = name => seen.find(c => c.name === name), wide = [by_('Last released month'), by_('Reconciliation month'), by_('Open balance')].filter(Boolean), rest = seen.filter(c => !wide.includes(c));
    return [wide.length ? node('div', { class: 'dash-hero', style: `--n:${wide.length}` }, ...wide.map(heroCard)) : null, rest.length ? node('div', { class: 'tiles dash-cards' }, ...rest.map(smallCard)) : null];
  }
  function heroCard(c) {
    const to = actOf(c), note = inWords(c.note), box = (kids, more = {}) => node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'tile hero-card', 'data-tone': c.tone || null, title: [c.name, note].filter(Boolean).join(': '), ...more }, ...kids);
    const text = (first, second, third) => node('span', { class: 'hero-text' }, node('small', {}, c.name, toneMark(c)), node('b', { text: first }), node('span', { text: second }), third ? node('small', { class: 'rest', text: third }) : null);
    if (c.name === 'Last released month') return box([text(month(c.month), `${count(c.n)} ${c.unit}`, note), yearStrip(data.released, true)]);
    if (c.name === 'Reconciliation month') { const of = Number(c.unit.replace(/\D+/g, '')) || 1; return box([ring(c.n / of, `${count(c.n)}/${count(of)}`), text(month(c.month), `${count(c.n)} ${c.unit}`, note)]); }
    const t = (data.panels?.movement?.total || []).filter(x => x.n > x.loaded), now = t[t.length - 1], up = now && Number(now.moved), figure_ = show.value === 'n' ? [count(c.n), `AED ${amount(c.aed)}`] : [amount(c.aed), some(c.n, c.unit.replace(/s$/, ''), c.unit)];
    const side = now ? node('span', { class: 'hero-line' }, spark(t.map(x => Number(x.closing))), node('small', {}, 'OF balance ', node('strong', { text: amount(now.closing) })), node('small', { text: `${up > 0 ? '▲' : up < 0 ? '▼' : ''} ${amount(Math.abs(up))} in ${month(now.month)}` })) : null;
    return box([text(...figure_, note), side], { class: 'tile hero-card hero-open' });
  }
  function smallCard(c) {
    const to = actOf(c), part = c.share == null ? null : Math.max(0, Math.min(1, c.share)), note = inWords(c.note), many = some(c.n, c.unit.replace(/s$/, ''), c.unit);
    const [first, second] = c.aed == null ? [count(c.n), c.unit] : show.value === 'n' ? [count(c.n), `AED ${amount(c.aed)}`] : [amount(c.aed), many], share = part == null ? '' : (part && part < 0.01 ? 'under 1' : Math.round(part * 100)) + '%';
    return node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'tile', 'data-tone': c.tone || null, title: [c.name, share ? share + ' of all' : note].filter(Boolean).join(': ') },
      node('span', {}, node('span', { text: c.name }), toneMark(c)), node('b', { text: first }), node('small', {}, node('em', { text: second }), share ? node('span', { class: 'of', text: share }) : null), part == null ? null : node('i', { class: 'share', 'aria-hidden': 'true', style: `width:${(part * 100).toFixed(1)}%` }));
  }
  /* Two charts in the room that is left: the balance in OF, and the open balance by subnominal. */
  function panels() {
    const t = data.panels?.movement, rows = data.rows.filter(r => Object.values(r[1]).some(x => x[0])).sort((a, b) => Math.abs(total(b)) - Math.abs(total(a)));
    const panel = (key, title, body) => node('section', { class: 'mini', 'data-kind': key }, node('div', { class: 'mini-head' }, node('h3', { text: title }), live().some(([k]) => k === key) ? button('Open', () => open(key), { class: 'mini-open', 'aria-label': `Open the slide ${title}` }) : null), body);
    const all = [t?.months.length ? panel('movement', 'Balance in OF', moveChart(t.total, { small: true, click: moved })) : null, rows.length ? panel('subs', 'Open balance by subnominal', bars(rows)) : null].filter(Boolean);
    return all.length ? node('div', { class: 'dash-panels', style: `--n:${all.length}` }, ...all) : null;
  }
  const total = r => Object.values(r[1]).reduce((n, x) => n + value(x), 0);
  function fitPanels(body) {
    const box = body.querySelector('.dash-panels'); body.dataset.size = ''; if (box) { box.hidden = false; if (box.clientHeight < 150) box.hidden = true; } if (body.scrollHeight > body.clientHeight + 1) body.dataset.size = 'least'; const ages_ = body.querySelector('.deck-ages'); if (ages_) { ages_.hidden = false; if (body.scrollHeight > body.clientHeight + 1) ages_.hidden = true; } if (!box || box.hidden) return;
    const rows = [...box.querySelectorAll('.bar-row')], end = box.getBoundingClientRect().bottom - 9; for (const r of rows) r.hidden = false;
    if (!rows.length) return;
    const each = Math.min(30, Math.floor((end - rows[0].getBoundingClientRect().top) / rows.length)); box.style.setProperty('--each', Math.max(22, each) + 'px');
    for (let i = rows.length - 1; i > 0 && rows[i].getBoundingClientRect().bottom > end; i--) rows[i].hidden = true;
  }
  /* What a chart adds up to, above it. */
  function totals() {
    const stat = (name, text, to, note) => node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'stat', title: note || null }, node('small', { text: name }), node('b', { text }));
    if (at === 'movement') { const t = data.movement, end = t.total.filter(x => x.n > x.loaded).pop() || t.total[t.total.length - 1]; return t.months.length ? node('div', { class: 'deck-stats' }, stat(`Balance before ${month(t.months[0])}`, amount(t.opening)), stat(`Moved in ${some(t.months.length, 'month')}`, amount((cents_(t.closing) - cents_(t.opening)) / 100), () => moved()), stat(`Moved in ${month(end.month)}`, amount(end.moved), () => moved(end)), stat('Balance now', amount(t.closing))) : null; }
    if (data.kind === 'pairs' || !data.total || data.partly) return null;
    const sum = data.sides.reduce((n, s) => [n[0] + (data.total[s]?.[0] || 0), n[1] + cents_(data.total[s]?.[1] || 0)], [0, 0]), as = x => data.counts || show.value === 'n' ? count(x[0]) : amount(x[1]), most = data.rows.length > 1 && data.kind !== 'close' ? data.rows.reduce((a, b) => Math.abs(total(b)) > Math.abs(total(a)) ? b : a) : null, two = data.sides.length === 2;
    const name = data.kind === 'close' ? 'Difference with OF' : data.counts ? 'Reconciliations' : show.value === 'n' ? `Open ${data.unit}` : 'Open balance, AED';
    return node('div', { class: 'deck-stats' }, stat(name, data.kind === 'close' ? amount(sum[1] / 100) : as([sum[0], sum[1] / 100])), ...(two ? data.sides.map(s => { const x = data.total[s] || [0, 0]; return stat(NAME[s], data.kind === 'close' ? amount(x[1]) : as(x)); }) : []), most ? stat(`Largest: ${most[0] === '(Blank)' ? 'Blank' : called(most[0])}`, as(Object.values(most[1]).reduce((n, x) => [n[0] + x[0], n[1] + Number(x[1])], [0, 0])), clicked(most)) : null);
  }
  const cents_ = v => Math.round(Number(v) * 100);

  /* ---- the balance movement: how the balance in OF went from month to month (movement.py) ---- */
  let moveCell = 'moved';
  const moved = (m, sub_) => items({ what: 'moved', ...(m ? { month: m.month || m } : {}), ...(sub_ ? { of: sub_ } : {}) }, [sub_, m ? month(m.month || m) : '', 'balance movement'].filter(Boolean).join(', ').replace(/^./, x => x.toUpperCase()));
  /* The latest months that have room; what moved before them is in the balance they start from. */
  function moveTable() {
    const t = data.movement, room = Math.max(1, Math.floor((out.clientWidth - 30 - 88 - 2 * 118 - 86) / 96)), first = Math.max(0, t.months.length - room), months = t.months.slice(first), side = new Map(data.every.map(([s, how]) => [s, how]));
    const before = r => (cents_(r.opening) + r.cells.slice(0, first).reduce((n, k) => n + (k ? cents_(k[0]) : 0), 0)) / 100, pickCell = k => moveCell === 'moved' ? k[0] : k[1], high = Math.max(1, ...t.rows.flatMap(r => r.cells.slice(first).map(k => k ? Math.abs(Number(k[0])) : 0)));
    const act = (text, to, label) => can() && to ? node('button', { type: 'button', class: 'fig', 'aria-label': label, onclick: to }, text) : node('span', { text });
    const cell = (k, r, i) => k ? node('td', { class: 'num', style: `--heat:${(4 + 34 * Math.sqrt(Math.abs(Number(k[0])) / high)).toFixed(1)}%`, 'data-is': k[2] === 'loaded' ? 'loaded' : null, title: `${r.sub}, ${month(months[i])}: moved ${amount(k[0])}, balance ${amount(k[1])}${k[2] === 'loaded' ? '. Not released yet' : ''}` }, act(amount(pickCell(k)), () => moved(months[i], r.sub), `${r.sub}, ${month(months[i])}: ${amount(pickCell(k))}`)) : node('td', { class: 'num none', text: '–' });
    const lines = t.total.slice(first), start = t.rows.reduce((n, r) => n + cents_(before(r)), 0) / 100;
    return node('div', { class: 'table-wrap heat-wrap', role: 'region', 'aria-label': 'Balance movement' }, node('table', { class: 'keep heat move-table' },
      node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'Subnominal' }), node('th', { scope: 'col', class: 'num', text: months.length ? `Before ${month(months[0])}` : 'Opening' }), ...months.map(m => node('th', { scope: 'col', class: 'num', text: month(m) })), node('th', { scope: 'col', class: 'num', text: 'Balance now' }), node('th', { scope: 'col', text: 'Released to' }))),
      node('tbody', {}, ...t.rows.map(r => node('tr', {}, node('th', { scope: 'row' }, act(r.sub, () => moved(null, r.sub), `${r.sub}, balance movement`)), node('td', { class: 'num' }, act(amount(before(r)), () => moved(null, r.sub), `${r.sub}, balance before`)), ...r.cells.slice(first).map((k, i) => cell(k, r, i)), node('td', { class: 'num sum' }, act(amount(r.closing), () => moved(null, r.sub), `${r.sub}, balance now`)), node('td', { class: 'part', text: month(r.last), 'data-side': side.get(r.sub) })))),
      t.rows.length > 1 ? node('tfoot', {}, node('tr', {}, node('th', { scope: 'row', text: 'Total' }), node('td', { class: 'num' }, act(amount(start), () => moved(), 'Balance before, all')), ...lines.map(x => node('td', { class: 'num' }, act(amount(moveCell === 'moved' ? x.moved : x.closing), () => moved(x), `${month(x.month)}: ${amount(x.moved)}`))), node('td', { class: 'num sum' }, act(amount(t.closing), () => moved(), 'Balance now, all')), node('td'))) : null));
  }
  function moveTiles() {
    const side = new Map(data.every.map(([s, how]) => [s, how]));
    return node('div', { class: 'tiles dash-tiles move-tiles' }, ...data.movement.rows.map(r => {
      const seen = r.cells.filter(Boolean), end = seen[seen.length - 1], up = end ? Number(end[0]) : 0, to = can() && seen.length ? () => moved(null, r.sub) : null;
      return node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'tile', 'data-of': side.get(r.sub) }, node('span', { text: r.sub }), node('b', { text: amount(r.closing) }), node('small', { text: end ? `${up > 0 ? '▲' : up < 0 ? '▼' : ''} ${amount(Math.abs(up))} in ${month(data.movement.months[r.cells.lastIndexOf(end)])}` : `Opening of ${month(r.start)}` }), spark([Number(r.opening), ...seen.map(k => Number(k[1]))]));
    }));
  }
  /* The screen a card is about. */
  function opens(c) {
    const page_ = { 'ar-manual': 'ar', 'reco-ready': 'reco' }[c.page] || c.page;
    return window.pageOff(page_) ? null : c.page === 'ar-manual' ? () => window.openTab('debit', { page: c.page }) : () => go(page_, c.side);  // SLP is a file of the debit side
  }
  /* The small cards take the whole width in rows of the same length. The last row can be shorter: its cards are then wider. */
  const ROOM = 158, widths = new ResizeObserver(([x]) => {
    const box = x.target, n = box.children.length, gap = 10, most = Math.max(2, Math.floor((x.contentRect.width + gap) / (ROOM + gap))), rows = Math.ceil(n / most), cols = Math.ceil(n / rows), left = n - cols * (rows - 1);
    box.style.setProperty('--cols', cols * left); [...box.children].forEach((t, i) => { t.style.gridColumn = `span ${i < cols * (rows - 1) ? left : cols}`; });
  });
  /* How many items are in each age, as one bar, with its legend. A darker step is older. */
  function ageStrip(t) {
    const [cells, all] = t.total, see = i => () => items({ age: t.ages[i][0] }, t.ages[i][0]), may = can();
    return node('div', { class: 'age-all' }, node('div', { class: 'age-strip', 'aria-hidden': 'true' }, ...cells.map((x, i) => x[0] ? node('i', { 'data-step': step(t.ages[i]), style: `flex-grow:${x[0]}`, title: `${t.ages[i][0]}: ${count(x[0])} ${data.unit}, AED ${amount(x[1])}`, ...(may ? { onclick: see(i), class: 'open' } : {}) }) : null)),
      node('div', { class: 'age-legend' }, ...cells.map((x, i) => node(x[0] && may ? 'button' : 'div', { ...(x[0] && may ? { type: 'button', onclick: see(i) } : {}), title: x[0] ? `AED ${amount(x[1])}` : null }, node('i', { 'data-step': step(t.ages[i]), 'aria-hidden': 'true' }), node('span', { text: t.ages[i][0] }), node('b', { text: count(x[0]) }), node('small', { text: pct(x[0], all[0]) })))));
  }
  /* A bar of a review comment has its button before it, and those of its final remarks stand further in. */
  const nest = (r, row) => { const t = twist(r); return t || r.under ? node('div', { class: 'bar-nest' + (r.deep ? ' kid deep' : r.under ? ' kid' : ''), 'data-kind-of': kindOfRow(r) || null, 'data-remark-of': hasTalk(r) ? r[0] : null }, t, row) : row; };
  /* The same for each final remark: how long a bar is says how many items it has. */
  function ageBars(t) {
    const most = Math.max(...t.rows.map(r => r[2][0]), 1), as = REMARKS;
    return node('div', { class: 'bars age-bars' }, ...spreadOut(t.rows).map(r => {
      const [, cells, all] = r, name = as.called(r), may = can() && all[0];
      return nest(r, node(may ? 'button' : 'div', { ...(may ? { type: 'button', onclick: e => { const i = e.target.dataset.age; items(as.ask(r, i ? Number(i) : null, t), name + (i ? `, ${t.ages[i][0]}` : '')); } } : {}), class: 'bar-row', 'aria-label': `${name}: ` + cells.map((x, i) => x[0] ? `${t.ages[i][0]} ${count(x[0])}` : '').filter(Boolean).join(', ') }, node('span', { title: name, text: name }),
        node('div', { class: 'age-strip', style: `width:${Math.max(0.6, all[0] / most * 100).toFixed(2)}%` }, ...cells.map((x, i) => x[0] ? node('i', { 'data-step': step(t.ages[i]), 'data-age': i, style: `flex-grow:${x[0]}`, title: `${name}, ${t.ages[i][0]}: ${count(x[0])} ${data.unit}, AED ${amount(x[1])}` }) : null)), node('em', {}, node('span', { text: `${count(all[0])} ${data.unit}` }))));
    }));
  }
  /* Names down, ages or classes across. A stronger ground is a larger figure. as: how a row is called and what is behind it. */
  const REMARKS = { head: 'Final remarks', name: 'Ageing by final remarks', called: r => r[0] === '(Blank)' ? r.deep ? 'No comment' : 'No final remark' : r[0], last: 'Oldest', across: a => ({ age: a[0] }),
    ask: (r, i, t) => r.deep ? { ...deepAsk(r), ...(i === null ? {} : { age: t.ages[i][0] }) } : ({ ...(r[4]?.review ? { review: r[4].review } : { remark: r[0], ...(r.under ? { review: r.under } : {}), ...(r[4] ? {} : { but: r.under ? besides(r) : t.rows.map(x => x[0]).filter(x => x !== r[0]) }) }), ...(i === null ? {} : { age: t.ages[i][0] }) }) };
  const CLASSES = { head: 'Impact', name: 'Ageing by impact', called: r => r[0], last: 'Oldest', mark: r => r[4], tip: r => r[5], across: a => ({ age: a[0] }), ask: (r, i, t) => ({ cat: r[4], ...(i === null ? {} : { age: t.ages[i][0] }) }) };
  const SUBS = { head: 'Subnominal', name: 'Impact by subnominal', called: r => r[0], kind: 'by-sub', across: a => ({ cat: a[2] }), ask: (r, i, t) => ({ of: r[0], ...(i === null ? {} : { cat: t.ages[i][2] }) }) };
  function heat(t, as = REMARKS) {
    const size_ = x => Math.abs(value(x)), high = Math.max(...t.rows.flatMap(r => r[1].map(size_)), 0) || 1, all = t.total[1], of = (x, sum) => `${count(x[0])} ${data.unit}, AED ${amount(x[1])}, ${pct(x[0], sum[0])} of the row`;
    const cell = (x, sum, i, r) => {
      const name = `${as.called(r)}, ${t.ages[i][0]}`, words = `${name}: ${of(x, sum)}`;
      return x[0] ? node('td', { class: 'num', style: `--heat:${(6 + 36 * Math.sqrt(size_(x) / high)).toFixed(1)}%` }, fig(x, as.ask(r, i, t), name, { title: words, 'aria-label': words })) : node('td', { class: 'num none', text: '–' });
    };
    return node('div', { class: 'table-wrap heat-wrap', role: 'region', 'aria-label': as.name }, node('table', { class: 'keep heat' + (as.kind ? ' ' + as.kind : '') },
      node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: t.rows[0]?.[4]?.review ? 'Review comment' : as.head }), ...t.ages.map(([a, old]) => node('th', { scope: 'col', class: old ? 'num old' : 'num', title: old && as.last ? 'Older than 6 months' : null, text: a })), node('th', { scope: 'col', class: 'num', text: 'Total' }), as.last ? node('th', { scope: 'col', class: 'num', text: 'Of all' }) : null, as.last ? node('th', { scope: 'col', text: as.last }) : null)),
      node('tbody', {}, ...spreadOut(t.rows).map(r => {
        const [, cells, sum, oldest] = r, ask_ = as.ask(r, null, t), name = as.called(r);
        return node('tr', { 'data-class': as.mark?.(r) || null, class: r.deep ? 'kid deep' : r.under ? 'kid' : null, 'data-kind-of': kindOfRow(r) || null, 'data-remark-of': as === REMARKS && hasTalk(r) ? r[0] : null }, node('th', { scope: 'row', title: as.tip?.(r) || name }, twist(r), fig(sum[0] ? sum : [0], ask_, name, { kids: [name] })), ...cells.map((x, i) => cell(x, sum, i, r)), node('td', { class: 'num sum' }, fig(sum, ask_, name)),
          as.last ? node('td', { class: 'num part' }, fig(sum, ask_, name, { kids: [sum[0] ? pct(sum[0], all[0]) : '–'] })) : null, as.last ? node('td', { class: 'part', text: month(oldest) || '–' }) : null);
      })),
      node('tfoot', {}, node('tr', {}, node('th', { scope: 'row', text: 'Total' }), ...t.total[0].map((x, i) => node('td', { class: 'num' }, fig(x, as.across(t.ages[i]), t.ages[i][0]))), node('td', { class: 'num sum' }, fig(all, {}, 'Open balance')), as.last ? node('td', { class: 'num part', text: all[0] ? '100%' : '–' }) : null, as.last ? node('td') : null))));
  }
  /* What is behind a figure, in a window of its own. card: with a button to the screen the card is about. */
  async function items(ask_, name, card = null) {
    const text = line(), box = node('div'), q = { ...wish(), ...ask_, title: name }, note = node('p', { text: 'Looking for them…' }), plain = !ask_.what && !ask_.but && !ask_.age && !ask_.partner && data.kind !== 'impact' && ['of', 'remark', 'review', 'month'].some(k => ask_[k]);
    const save = button('Save to Excel', () => work(save, text, 'dashboard-export', { ...q, items: '1' }, x => { text.textContent = `Saved ${x}.`; }), { 'data-part': 'files.save' });
    // The Exception Pool shows one side at a time, so a choice of both sides gets a button for each.
    const at_ = ask_.of ? [data.every.find(x => x[0] === ask_.of)?.[1]] : ask_.half ? [ask_.half] : data.sides, pool = plain ? at_.filter(Boolean).map(s => button(at_.length > 1 ? `${NAME[s]} lines in the pool` : 'Open in the Exception Pool', () => { d.close(); window.openTab(s, { ...(ask_.of ? { sub: ask_.of } : {}), ...(ask_.remark ? { remark: ask_.remark } : ask_.review ? { remark: 'REVIEW:' + ask_.review } : {}), ...(ask_.month ? { period: ask_.month } : {}) }); })) : [];
    const to = card && card.page !== 'pool' && opens(card), page_ = to ? button('Open the screen', () => { d.close(); to(); }) : null;
    const d = dialog(name, note, [box], [text, page_, ...pool, save].filter(Boolean), true);
    try {
      const r = await route('dashboard-items', q); if (!d.isConnected) return;
      note.textContent = `${count(r.total)} ${/documents|lines/.test(r.unit) && !ask_.what ? 'open ' : ''}${r.total === 1 ? r.unit.replace(/ies$/, 'y').replace(/s$/, '') : r.unit}${r.aed == null ? '' : `, AED ${amount(r.aed)}`}.${r.total > r.rows.length ? ` The first ${count(r.rows.length)} are shown, the Excel file has all.` : ''}`;
      box.replaceChildren(r.rows.length ? table(r.headers, r.rows.map(row => row.map((v, i) => /month|Period|Released/i.test(r.headers[i]) ? called(v) : /^By$/.test(r.headers[i]) ? window.person(v) : v)), { onDoc: x => { d.close(); window.open360(x); } }) : node('p', { class: 'sub', text: 'There is nothing any more.' }));
    } catch (e) { note.textContent = e.message; }
  }
  const go = (page_, at_) => { const side = at_ || (data.sides.length === 1 ? data.sides[0] : root.dataset.side); side === root.dataset.side ? navigate(page_) : window.openTab(side, { page: page_ }); };
  function emptyNote() {
    const text = !data.every.length ? 'No subnominal has an opening pool yet. Register one under Opening & Subnominals.' : data.pick === 'credit' && !data.subs.length || data.kind === 'pairs' && !data.rows.length ? 'No credit subnominal is declared yet, or none for this choice. Declare and link them under Opening & Subnominals.' : !data.rows.length ? 'Nothing is open here.' : '';
    return text ? node('div', { class: 'deck-empty' }, node('p', { class: 'sub', text }), /Opening &/.test(text) && !window.pageOff('admin') ? button('Opening & Subnominals', () => navigate('admin')) : null) : null;
  }
  /* The hint of a mark: every side of its row. */
  function hint(tip, chart, mark, row) {
    const open_ = () => {
      tip.replaceChildren(node('strong', { text: called(row[0]) }), ...Object.entries(row[1]).map(([s, x]) => node('div', { text: `${data.sides.length === 2 ? NAME[s] + ': ' : ''}${data.counts ? '' : amount(x[1]) + ' AED, '}${count(x[0])} ${x[0] === 1 && data.unit.endsWith('s') ? data.unit.slice(0, -1) : data.unit}` })));
      tip.hidden = false; const room = chart.getBoundingClientRect(), b = mark.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
      tip.style.left = Math.max(0, Math.min(room.width - w, b.left - room.left + b.width / 2 - w / 2)) + 'px'; tip.style.top = (b.height > 60 ? 0 : b.top - room.top > h + 8 ? b.top - room.top - h - 4 : Math.min(b.bottom - room.top + 6, room.height - h)) + 'px';
    }, shut = () => { tip.hidden = true; };
    mark.addEventListener('pointerenter', open_); mark.addEventListener('focus', open_); mark.addEventListener('pointerleave', shut); mark.addEventListener('blur', shut);
  }
  const speak = row => `${called(row[0])}: ` + Object.entries(row[1]).map(([s, x]) => `${data.sides.length === 2 ? NAME[s] + ' ' : ''}${written(x)}`).join(', ');
  /* Months and ages, in their order: columns from one zero line. */
  function columns(rows) {
    const { ticks, bottom, range } = scale(rows.flatMap(r => Object.values(r[1]).map(value)), data.counts || show.value === 'n');
    const part = v => (v / range * 100).toFixed(2) + '%', at_ = v => 'bottom:' + part(v - bottom), tip = node('div', { class: 'month-tip', hidden: true });
    const chart = node('div', { class: 'month-chart dash-chart' }), two = data.sides.length === 2;
    const marks = rows.map(r => {
      const to = clicked(r), mark = node('button', { type: 'button', class: 'month-bar' + (two ? ' two' : ''), 'aria-label': speak(r), onclick: to },
        ...Object.entries(r[1]).map(([s, x]) => { const v = value(x); return v ? node('b', { 'data-side': s, class: v < 0 ? 'below' : null, style: `${at_(Math.min(v, 0))};height:${part(Math.abs(v))}` }) : null; }));
      hint(tip, chart, mark, r); return mark;
    });
    const label = n => /^\d{4}-\d{2}$/.test(n) ? new Date(n + '-15').toLocaleDateString('en-GB', { month: 'short', year: '2-digit' }) : n;
    chart.append(node('div', { class: 'month-axis', 'aria-hidden': 'true' }, ...ticks.map(v => node('span', { style: at_(v), text: short(v) }))),
      node('div', { class: 'month-plot' }, ...ticks.map(v => node('i', { class: v ? null : 'zero', style: at_(v) })), ...marks), node('div', { class: 'month-names', 'aria-hidden': 'true' }, ...rows.map(r => node('span', { text: label(r[0]) }))), tip);
    return chart;
  }
  /* Names: one bar a line, from the zero line to the right or, below zero, to the left. */
  function bars(rows) {
    const values = rows.flatMap(r => Object.values(r[1]).map(value)), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, zero = -low / span * 100;
    const tip = node('div', { class: 'month-tip', hidden: true }), chart = node('div', { class: 'dash-chart' }), box = node('div', { class: 'bars', style: `--zero:${zero.toFixed(2)}%` });
    for (const r of rows) {
      const to = clicked(r), sides = Object.entries(r[1]);
      const row = node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'bar-row', 'aria-label': speak(r) },
        node('span', { title: r[0], text: r[0] === '(Blank)' ? 'Blank' : called(r[0]) }),
        node('div', { class: 'bar-line' }, ...sides.map(([s, x]) => { const v = value(x), w = Math.abs(v) / span * 100; return v ? node('b', { 'data-side': s, class: v < 0 ? 'below' : null, style: `width:${w.toFixed(2)}%;margin-left:${(v < 0 ? zero - w : zero).toFixed(2)}%` }) : null; })),
        node('em', {}, ...sides.map(([s, x]) => node('span', { 'data-side': s }, ...figure(x)))));
      hint(tip, chart, row, r); box.append(nest(r, row));
    }
    chart.append(box, tip); return chart;
  }
  function cards() {
    return node('div', { class: 'tiles dash-tiles' }, ...data.rows.map(r => {
      const sides = Object.entries(r[1]), to = clicked(r);
      return node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: to } : {}), class: 'tile', 'data-of': sides.length > 1 ? 'both' : sides[0]?.[0] }, node('span', { text: called(r[0]) }),
        ...sides.map(([s, x]) => node('b', { 'data-side': s, text: (sides.length > 1 ? NAME[s] + ' ' : '') + (show.value === 'n' || data.counts ? count(x[0]) : amount(x[1])) })), node('small', { text: data.counts ? data.unit : sides.map(([, x]) => show.value === 'n' ? amount(x[1]) + ' AED' : `${count(x[0])} ${data.unit}`).join(', ') }));
    }));
  }
  /* A table whose figures open what is behind them. cells: rows of [text, what a click does or null]; the last row is the total when foot. */
  function grid(headers, cells, foot, marks = []) {
    const number = headers.map(h => /AED|lines|documents|waiting|reconciliations|^Lines$|open on both/i.test(h) && !/month/i.test(h)), money = headers.map(h => /AED/.test(h));
    const td = ([v, act], i, of, of_) => { const text = v === '' || v == null ? '–' : money[i] ? amount(v) : typeof v === 'number' ? count(v) : String(v); return node(i ? 'td' : 'th', { class: number[i] ? 'num' : null, ...(i ? {} : { scope: 'row' }), title: i ? null : text }, i ? null : of_, act && can() ? node('button', { type: 'button', class: 'fig', 'aria-label': `${headers[i]}: ${text}${of ? ', ' + of : ''}`, onclick: act }, text) : node('span', { text })); };
    const line_ = (row, n) => { const r = marks[n]; return node('tr', { class: r?.deep ? 'kid deep' : r?.under ? 'kid' : null, 'data-kind-of': r ? kindOfRow(r) || null : null, 'data-remark-of': r && hasTalk(r) ? r[0] : null }, ...row.map((x, i) => td(x, i, row[0][0], r ? twist(r) : null))); };
    return node('div', { class: 'table-wrap' }, node('table', { class: 'keep heat deck-table' }, node('thead', {}, node('tr', {}, ...headers.map((h, i) => node('th', { scope: 'col', class: number[i] ? 'num' : null, text: h })))), node('tbody', {}, ...cells.map(line_)), foot ? node('tfoot', {}, line_(foot, -1)) : null));
  }
  function figures() {
    const two = data.sides.length === 2, see = (ask_, name) => () => items(ask_, name);
    if (data.table) {
      const { headers, rows } = data.table, doc = x => () => window.open360(x);
      const act = { largest: r => r.map(() => doc(r[0])), close: r => r.map((v, i) => i === 6 ? v ? see({ what: 'proposals', of: r[0] }, `${r[0]}, proposals waiting`) : null : i === 7 ? v ? see({ what: 'differences', of: r[0] }, `${r[0]}, differences waiting`) : null : i === 8 ? see({ what: 'gap', of: r[0] }, `${r[0]}, difference with OF`) : i > 8 ? see({ what: 'runs', of: r[0] }, `${r[0]}, reconciliations`) : r[3] ? see({ of: r[0] }, r[0]) : null),
        pairs: (r, n) => { const of = data.rows[n][2].sub, name = data.rows[n][0], q = { of, partner: '1' }; return r.map((v, i) => i > 4 ? r[5] ? see({ what: 'both', ...q }, `${name}, open on both sides`) : null : [0, 2].includes(i) ? r[0] ? see({ ...q, half: 'debit' }, `${name}, debit`) : null : [1, 3].includes(i) ? see({ ...q, half: 'credit' }, `${name}, credit`) : see(q, name)); } }[data.kind];
      return grid(headers, rows.map((r, n) => { const acts = act ? act(r, n) : []; return r.map((v, i) => [/month|Period|Released/i.test(headers[i]) ? called(v) : v, acts[i]]); }));
    }
    const head = { months: 'Accounting month', subs: 'Subnominal', matched: 'Month', ageing: 'Age', remarks: data.group === 'review' ? 'Review comment' : 'Final remark', accounts: 'Account', sources: 'Source' }[data.kind] || data.title;
    const heads = data.sides.flatMap(s => [`${two ? NAME[s] + ' ' : ''}${two ? data.unit : upper(data.unit)}`, ...(data.counts ? [] : [`${two ? NAME[s] + ' ' : ''}AED`])]);
    const sided = (x, ask_, name) => data.sides.flatMap(s => { const v = x[s] || [0, '0.00'], act = ask_ && v[0] ? see(two ? { ...ask_, half: s } : ask_, name + (two ? `, ${NAME[s].toLowerCase()}` : '')) : null; return data.counts ? [[v[0], act]] : [[v[0], act], [v[1], act]]; });
    const shown_ = spreadOut(data.rows), rows = shown_.map(r => { const ask_ = askOf(r), name = called(r[0]); return [[name, ask_ && Object.values(r[1]).some(x => x[0]) ? see(ask_, name) : null], ...sided(r[1], ask_, name)]; });
    return grid([head, ...heads], rows, rows.length > 1 && !data.partly ? [['Total', null], ...sided(data.total, data.kind === 'matched' ? { what: 'matched' } : {}, data.kind === 'matched' ? 'Reconciliations' : 'Open balance')] : null, data.kind === 'remarks' && (data.group === 'review' || data.comments) ? shown_ : []);
  }

  /* ---- 3. Impact: what probably clears the open balance, by the computed values (impact.py) ---- */
  const REGISTERS = [['raf', 'RAF'], ['lg', 'LG'], ['short', 'Short / Over'], ['emd', 'EMD'], ['others', 'Other subnominals']], percent = (name, more) => input(name, { type: 'number', min: '0', max: '100', step: 'any', inputmode: 'decimal', ...more });
  const every = percent('pct', { value: '10', required: true }), own = Object.fromEntries(REGISTERS.map(([k]) => [k, percent('pct_' + k)]));
  const linked = node('input', { type: 'checkbox', name: 'linked', autocomplete: 'off' }), beside = node('input', { type: 'checkbox', name: 'emdpaid', autocomplete: 'off' });
  const impactWish = () => ({ pct: every.value, pcts: REGISTERS.filter(([k]) => own[k].value !== '').map(([k]) => `${k}:${own[k].value}`).join(','), linked: linked.checked ? '1' : '0', emdpaid: beside.checked ? '1' : '0' });
  const single = button('', () => dialog('Variance by register', 'In % of the open amount. A register without one uses the variance for all.', [node('div', { class: 'forms impact-own' }, ...REGISTERS.map(([k, name]) => field(name, own[k])))]), { 'aria-haspopup': 'dialog' });
  const impactAsks = node('div', { class: 'impact-asks', hidden: true }, node('label', { class: 'impact-pct', title: 'How far the amount of a register may be from the open amount' }, node('span', { text: 'Variance %' }), every), single, node('label', { class: 'inline-switch' }, linked, node('span', { text: 'Linked tickets count as Next month' })), node('label', { class: 'inline-switch' }, beside, node('span', { text: 'Paid Seat also where EMD has another amount' })));
  let typing = 0;
  const sayOwn = () => { const set = REGISTERS.filter(([k]) => own[k].value !== ''); single.textContent = set.length ? set.map(([k, name]) => `${name} ${own[k].value}%`).join(', ') : 'By register'; for (const k in own) own[k].placeholder = every.value; };
  const adjust = () => { clearTimeout(typing); const w = impactWish(); sayOwn(); if ([every, ...Object.values(own)].every(x => x.checkValidity())) { keep({ dash_pct: w.pct, dash_pcts: w.pcts, dash_linked: w.linked, dash_emdpaid: w.emdpaid }); void load(); } else said.textContent = 'Enter the variance as a number from 0 to 100.'; };
  for (const x of [every, ...Object.values(own)]) { x.addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(adjust, 600); }); x.addEventListener('change', adjust); }
  linked.onchange = beside.onchange = adjust; sayOwn(); out.before(impactAsks);
  const stamp = at_ => { const [day, time] = at_.split(' '); return dayOf(day) + (time ? ', ' + time : ''); };  // in the time of this PC already
  /* One line on the slide; what is computed, what is missing and the rules behind a button. */
  function warning() {
    const x = data.impact, late = x.notes.length;
    const more = button(late ? `Details, ${some(late, 'note')}` : 'Details', () => {
      const state = x.states.filter(s => s.at.length).map(s => `${s.name}${s.months.length ? ' ' + s.months.map(month).join(', ') : ''}: ${[...new Set(s.at)].map(stamp).join(' to ')}`);
      const compute = window.pageOff('compute') ? null : button('Computations', () => { d.close(); go('compute'); });
      const d = dialog('How this is worked out', x.warning, [...(late ? [node('h3', { text: 'To know' }), node('ul', { class: 'impact-rules' }, ...x.notes.map(n => node('li', { text: n })))] : []), ...(state.length ? [node('h3', { text: 'Computed' }), node('ul', { class: 'impact-rules' }, ...state.map(n => node('li', { text: n })))] : []), node('h3', { text: 'How a document finds its class' }), node('ol', { class: 'impact-rules' }, ...x.rules.map(r => node('li', { text: r })))], [compute].filter(Boolean));
    });
    return node('div', { class: 'impact-warning', role: 'note' }, node('i', { 'aria-hidden': 'true', text: '!' }), node('span', { title: x.warning, text: x.warning }), more);
  }
  /* A line for each class, from zero to the right or, below zero, to the left; below its name what it is made of. */
  function classBars(rows, all) {
    const values = rows.map(r => value(r[2])), high = Math.max(...values, 0), low = Math.min(...values, 0), span = high - low || 1, zero = -low / span * 100;
    return node('div', { class: 'bars impact-bars', style: `--zero:${zero.toFixed(2)}%` }, ...rows.map((r, i) => {
      const [name, , sum, , key, note, parts] = r, v = values[i], w = Math.abs(v) / span * 100, plain = !parts.length || key === 'next' && parts.length === 1, to = can() && sum[0];
      const made = plain ? [note] : parts.flatMap(([p, text, n], j) => [j ? ' · ' : '', node('u', { 'data-part': p, title: text, text: `${text} ${count(n)}` })]);
      const act = e => { const p = e.target.dataset.part, text = e.target.title; items(p ? { cat: key, ...(/^\d+$/.test(p) ? { mask: p } : { part: p }) } : { cat: key }, p ? `${name}, ${text}` : name); };
      return node(to ? 'button' : 'div', { ...(to ? { type: 'button', onclick: act } : {}), class: 'bar-row', 'data-class': key, 'aria-label': `${name}: ${note}. ${count(sum[0])} ${data.unit}, AED ${amount(sum[1])}` },
        node('span', {}, node('b', { text: name }), node('small', {}, ...made), key === 'pl' && sum[0] ? node('small', { text: `Debit ${amount(r[7][0])}, credit ${amount(r[7][1])}` }) : null), node('div', { class: 'bar-line' }, v ? node('b', { class: v < 0 ? 'below' : null, style: `width:${w.toFixed(2)}%;margin-left:${(v < 0 ? zero - w : zero).toFixed(2)}%` }) : null),
        node('em', {}, node('span', {}, ...(sum[0] ? figure(sum) : ['–']))), node('small', { class: 'of-all', text: sum[0] ? pct(sum[0], all[0]) : '' }));
    }));
  }

  let ready = false;  // ready: the choices of the last time are there

  /* ---- 4. the Input Centre of the Credit tab: OF is all it needs ---- */
  if (root.dataset.side === 'credit') {
    el('page-inputs').querySelector('.intro').after(node('p', { class: 'lead', text: 'A credit subnominal is made of the Receivables and Spreadsheet postings in OF, so the OF file of the month is all it needs. When one OF file holds the debit and the credit subnominals, load it once: both tabs use it. The documents of a receivable come with the clearing file, under Receivables Pending.' }));
    const role = el('upload-one').querySelector('[name=role]'); if (role) for (const o of [...role.options]) if (o.value !== 'OF') o.remove();
  }

  /* Once the last choices and the rights of this person are known. */
  const start = () => { if (ready && window.rights && !window.pageOff('dash') && !el('page-dash').hidden) { kept = new Map(); void load(); } };
  document.addEventListener('rights', () => { if (!data) start(); });
  const shell = window.shellOpen;
  window.shellOpen = id => {
    shell(id);
    if (id === 'dash') start();
  };
  const prefs = window.shellPreferences;
  window.shellPreferences = async p => {
    if (p.dash_kind) at = p.dash_kind;
    every.value = p.dash_pct || '10'; for (const x of (p.dash_pcts || '').split(',')) { const [k, v] = x.split(':'); if (own[k]) own[k].value = v; } linked.checked = p.dash_linked === '1'; beside.checked = p.dash_emdpaid === '1'; sayOwn();
    for (const [select, key] of [[by, 'dash_by'], [group, 'dash_group'], [show, 'dash_show'], [young, 'dash_young'], [asat, 'dash_asat'], [pick, 'dash_pick']]) if (p[key]) select.value = p[key];
    moveCell = p.dash_move || 'moved'; style = p.dash_style === 'both' ? 'chart' : p.dash_style || 'chart'; ageStyle = p.dash_age_style || 'table'; away = new Set((p.dash_off || '').split('|').filter(Boolean));
    shown = p.dash_cards !== '0'; hidden = new Set((p.dash_hide || '').split('|').filter(Boolean));
    ready = true; start();
    await prefs(p);
  };
})();
