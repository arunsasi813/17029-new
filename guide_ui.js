/* The user manual (guide.py): its screen, and the guide of each screen beside it, opened by the i next to the title or by F1. appearance.py adds this
   file after origin_ui.js. */
(function () {
  'use strict';
  const { node, some } = window.ui;
  const { button, line, input, work, saved } = window.kit;
  const root = document.documentElement, here = () => document.querySelector('.page:not([hidden])')?.id.slice(5) || '';
  let book = null, reading = null; const byId = new Map(), flat = [];
  /* The text comes once, when it is first asked for. */
  const load = () => book ? Promise.resolve() : reading || (reading = route('guide-read', {}).then(r => {
    for (const c of r.chapters) for (const s of c.sections) { s.chapter = c.title; flat.push(s); for (const id of s.ids) byId.set(id, s); } book = r;
  }).finally(() => { reading = null; }));
  const off = id => !!window.pageOff?.(id) || id === 'year' && !document.querySelector('nav button[data-page=year]')?.offsetParent && !root.dataset.year;
  const isPage = id => !!el('page-' + id), plain = runs => runs.map(x => x[1]).join('');

  /* ---- a section as it is read ---- */
  function put(runs, go) { return runs.map(([style, text, to]) => style === 'b' ? node('strong', { text }) : style === 'c' ? node('code', { text }) : style === 'a' ? button(text, () => go(to), { class: 'guide-link' }) : document.createTextNode(text)); }
  function body(s, go, pictures) {
    return s.blocks.map(b => {
      if (b.t === 'p') return node('p', {}, ...put(b.x, go));
      if (b.t === 'h') return node('h3', { text: b.x });
      if (b.t === 'note') return node('p', { class: 'guide-note' }, ...put(b.x, go));
      if (b.t === 'ol' || b.t === 'ul') return node(b.t, {}, ...b.items.map(x => node('li', {}, ...put(x, go))));
      if (b.t === 'table') return node('div', { class: 'guide-table' }, node('table', { class: 'keep' }, node('thead', {}, node('tr', {}, ...b.head.map(x => node('th', { scope: 'col' }, ...put(x, go))))), node('tbody', {}, ...b.rows.map(r => node('tr', {}, ...r.map(x => node('td', {}, ...put(x, go))))))));
      if (!pictures) return null;
      const img = node('img', { alt: b.x, loading: 'lazy' }), box = node('figure', { hidden: true }, img, node('figcaption', { text: b.x }));
      route('guide-picture', { name: b.name }).then(r => { img.src = r.url; box.hidden = false; }).catch(() => {}); return box;
    }).filter(Boolean);
  }

  /* ---- the screen of the manual ---- */
  const list = node('nav', { class: 'guide-list', 'aria-label': 'Sections of the manual' }), text = node('article', { class: 'guide-text', tabindex: '-1' }), said = line(), find = input('find', { type: 'search', placeholder: 'Search the manual', 'aria-label': 'Search the manual', oninput: () => draw() });
  el('guide-box').append(said, node('div', { class: 'guide-book' }, node('div', { class: 'guide-side' }, find, list), text)); let now = 'start';
  const words = s => s.words || (s.words = [s.title, ...s.blocks.flatMap(b => b.items ? b.items.map(plain) : b.rows ? [b.head, ...b.rows].map(r => r.map(plain).join(' ')) : [typeof b.x === 'string' ? b.x : plain(b.x)])]);
  function draw() {
    if (!book) return; const asked = find.value.trim().toLowerCase().split(/\s+/).filter(Boolean), hits = s => asked.every(w => words(s).some(t => t.toLowerCase().includes(w))), one = (s, more) => button(s.title, () => open(s.ids[0]), { class: 'guide-entry', 'aria-current': s === byId.get(now) ? 'true' : null, ...(more ? { title: more } : {}) });
    if (asked.length) { const found = flat.filter(hits).sort((a, b) => asked.every(w => b.title.toLowerCase().includes(w)) - asked.every(w => a.title.toLowerCase().includes(w)));
      list.replaceChildren(node('p', { class: 'sub', text: found.length ? some(found.length, 'section') : 'Nothing was found. Try one word, for example split.' }), ...found.map(s => node('div', { class: 'guide-hit' }, one(s), node('small', { text: (words(s).slice(1).find(t => asked.some(w => t.toLowerCase().includes(w))) || s.chapter).slice(0, 110) })))); return; }
    list.replaceChildren(...book.chapters.map(c => node('section', {}, node('h2', { text: c.title }), ...c.sections.map(s => one(s)))));
  }
  function show() {
    const s = byId.get(now), at = flat.indexOf(s), page = s.ids.find(isPage), step = (x, name) => x ? button(name(x.title), () => open(x.ids[0])) : node('span');
    text.replaceChildren(node('p', { class: 'guide-where', text: s.chapter + (s.admin ? ' · Administrators' : '') }), node('h2', { text: s.title }),
      ...(page ? [off(page) ? node('p', { class: 'sub', text: 'This screen is not switched on for your account.' }) : node('div', { class: 'pager' }, ...s.ids.filter(id => isPage(id) && !off(id)).map(id => button(s.ids.length > 1 ? `Open ${el('heading-' + id).textContent}` : 'Open this screen', () => leave(id))))] : []),
      ...body(s, open, true), node('div', { class: 'guide-steps' }, step(flat[at - 1], t => '‹ ' + t), step(flat[at + 1], t => t + ' ›')));
  }
  /* A screen that only one of the tabs Debit and Credit has stays closed in the Dashboard tab: the tab is opened with it. */
  const leave = id => id === 'dash' ? window.openTab('dash') : root.dataset.tab === 'dash' ? window.openTab('debit', { page: id }) : navigate(id);
  async function open(id) {
    if (here() !== 'guide') navigate('guide');
    try { await load(); } catch (e) { said.textContent = e.message; return; }
    now = byId.has(id) ? id : now; find.value = ''; draw(); show(); window.scrollTo(0, 0); text.focus({ preventScroll: true }); const mark = list.querySelector('[aria-current]'); if (mark) list.scrollTop = mark.offsetTop - list.offsetTop - list.clientHeight / 3;
  }
  window.openGuide = open;
  el('guide-open').onclick = () => open(here() === 'guide' ? 'start' : now);
  const pdf = (b, where) => work(b, where, 'guide-save', {}, saved(where));
  el('guide-pdf').onclick = e => pdf(e.currentTarget, said);

  /* ---- the guide beside a screen ---- */
  const title = node('strong'), inner = node('div', { class: 'guide-inner' }), note = line(), whole = button('Open in the manual', () => { const id = shown; close(); void open(id); }), side = node('section', { id: 'guide-side', role: 'complementary', hidden: true, 'aria-label': 'Guide for this screen' },
    node('header', {}, node('span', { class: 'guide-i', 'aria-hidden': 'true', text: 'i' }), title, button('×', () => close(), { class: 'close-x', 'aria-label': 'Close the guide', title: 'Close (Esc)' })), inner, node('footer', {}, whole, button('Download as PDF', e => pdf(e.currentTarget, note)), note));
  document.body.append(side); let shown = '', from = null;
  const fit = () => window.dispatchEvent(new Event('resize'));
  async function beside(id, start) {
    try { await load(); } catch (e) { window.toast?.(e.message); return; }
    const s = byId.get(id); if (!s) { void open('start'); return; }
    const first = side.hidden; shown = id; title.textContent = s.title; note.textContent = ''; inner.replaceChildren(...body(s, to => byId.get(to)?.ids.some(isPage) && !off(to) ? beside(to) : (close(), open(to)))); inner.scrollTop = 0;
    if (first) { from = start || document.activeElement; side.hidden = false; root.dataset.guide = '1'; fit(); side.querySelector('.close-x').focus({ preventScroll: true }); }
    for (const b of document.querySelectorAll('.guide-i[data-for]')) b.setAttribute('aria-expanded', b.dataset.for === id ? 'true' : 'false');
  }
  function close() { if (side.hidden) return; side.hidden = true; delete root.dataset.guide; for (const b of document.querySelectorAll('.guide-i[data-for]')) b.setAttribute('aria-expanded', 'false'); fit(); if (from?.isConnected) from.focus({ preventScroll: true }); }
  const sign = id => button('i', e => side.hidden || shown !== id ? beside(id, e.currentTarget) : close(), { class: 'guide-i', 'data-for': id, 'aria-label': `Guide for ${el('heading-' + id).textContent}`, 'aria-expanded': 'false', title: 'What this screen is for, and how to use it (F1)' });
  for (const h of document.querySelectorAll('.page h1[id^=heading-]')) {
    const id = h.id.slice(8); if (id === 'guide' || id === 'dash') continue; const row = node('div', { class: 'title-row' }); h.before(row); row.append(h, sign(id));
  }
  document.querySelector('.deck-acts')?.append(sign('dash'));  // the title of the Dashboard is out of sight
  document.addEventListener('keydown', e => {
    if (e.key === 'F1') { e.preventDefault(); const id = here(); if (document.querySelector('dialog[open]')) return; id === 'guide' ? void open('start') : side.hidden || shown !== id ? void beside(id) : close(); }
    else if (e.key === 'Escape' && !side.hidden && !document.querySelector('dialog[open]') && !e.defaultPrevented) close();
  });
  /* The guide follows from screen to screen while it is open. */
  const before = window.shellOpen; window.shellOpen = (id, ...more) => { before?.(id, ...more); if (id === 'guide') { close(); if (!book) void open(now); else { draw(); show(); } } else if (!side.hidden && shown !== id) void beside(id); };
})();
