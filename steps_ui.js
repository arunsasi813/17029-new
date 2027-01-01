/* Reconciliation in steps (reco_steps.py), on the screen Reconciliation beside the one as before: which steps run, in which order and by which rule.
   What a run would do is shown and confirmed as for the other one (reco_ui.js). The steps themselves are in a slim sidebar at the right that is opened
   to change them; the screen says in one line which run. appearance.py adds this file after origin_ui.js. */
(function () {
  'use strict';
  const { node, count, some, when } = window.ui;
  const { button, line, field, input, options, work, tabs } = window.kit;
  const old = el('reco-form'), page = el('page-reco'), check = el('reco-check'), said = line(), list = node('ol', { class: 'steps-list' }), whose = node('p', { class: 'sub' }), strip = node('ol', { class: 'steps-strip' }), note = node('span', { class: 'steps-note' }), kept = line(), marks = new Map(), chips = new Map();
  let book = null, steps = [], tab = 'usual', drag = null;
  const sub = input('sub', { required: true, placeholder: 'e.g. M164', list: 'sub-codes' }), basis = node('select', { name: 'basis' }), tolerance = input('tolerance', { value: '0.01', inputmode: 'decimal', required: true }), mode = options(node('select', { name: 'mode', required: true }), [['exchange', 'Create Exchange Impact line'], ['no-line', 'No line; record the difference']]);
  const go = node('button', { class: 'primary', text: 'Check what would be reconciled' }), mine = button('Save as my order', () => keep('me', steps), { 'data-part': 'reco.order' }), back = button('Back to the order of everyone', () => keep('me', null), { 'data-part': 'reco.order' }), everyone = button('Set for everyone', () => keep('all', steps), { 'data-part': 'reco.orders' }), plain = button('As delivered', () => { steps = book.usual.map(x => [...x]); changed(); }, { 'data-part': 'reco.order', title: 'Shows the steps as they come with the app; nothing is saved' });
  const form = node('form', { id: 'steps-form', 'data-write': '', hidden: true, onsubmit: e => { e.preventDefault(); run(); } },
    node('p', { class: 'sub', text: 'The open lines of each document are matched by one step after another. What one step takes is gone for the next. You see everything before it is offset, and nothing waits as a proposal.' }),
    node('div', { class: 'forms' }, field('Subnominal', sub), field('Match by', basis), field('Absolute tolerance (AED)', tolerance), field('Difference that is left', mode)),
    node('div', { class: 'steps-run' }, node('strong', { text: 'Steps that run, in this order' }), note, button('Change the steps', () => toggle(page.dataset.steps !== 'open'), { class: 'steps-change' }), strip), node('div', { class: 'pager' }, go), said);
  old.before(form);
  /* The sidebar: a bar with the number of steps, or the whole list. */
  const badge = node('b', { class: 'steps-count' }), rail = node('button', { type: 'button', class: 'steps-rail', 'aria-controls': 'steps-panel', 'aria-expanded': 'false', title: 'Open the steps to change them', onclick: () => toggle(true) }, node('i', { 'aria-hidden': 'true', text: '‹' }), badge, node('span', { text: 'Steps' }));
  const hide = button('Hide', () => toggle(false), { title: 'Close the steps (Esc)' }), panel = node('div', { id: 'steps-panel', hidden: true }, node('header', {}, node('h2', { text: 'Steps and their order' }), hide), whose, list, node('footer', {}, mine, everyone, back, plain, kept));
  const side = node('section', { id: 'steps-side', 'aria-label': 'Steps of the reconciliation', 'data-write': '', hidden: true, onkeydown: e => { if (e.key === 'Escape' && page.dataset.steps === 'open') { e.stopPropagation(); toggle(false); rail.focus(); } } }, node('div', { class: 'steps-sticky' }, rail, panel));
  page.append(side);
  function toggle(open) { page.dataset.steps = open ? 'open' : 'closed'; panel.hidden = !open; rail.hidden = open; rail.setAttribute('aria-expanded', String(open)); const b = form.querySelector('.steps-change'); b.textContent = open ? 'Hide the steps' : 'Change the steps'; b.setAttribute('aria-expanded', String(open)); if (open) hide.focus({ preventScroll: true }); else kept.textContent = ''; }
  /* What belongs to the reconciliation as before is put aside while the steps are shown. */
  const aside = () => [old, ...[...page.querySelectorAll('p')].filter(p => p.textContent.includes('waits below as a proposal')), ...page.querySelectorAll('#reco-status, #reco-grid, #reco-review'), el('reco-select-all').closest('.pager'), ...[...page.querySelectorAll('h2')].filter(h => h.textContent === 'Pending proposals')];
  const both = tabs([['usual', 'Standard'], ['steps', 'In steps']], k => show(k)), press = both.buttons; press.steps.dataset.part = 'reco.steps'; form.before(both.bar); el('reco-ready').before(check);  // the figures stand right below what was asked
  function show(k) {
    if (k === tab && book) return; tab = k; const on = k === 'steps'; window.recoCheck.close(); form.hidden = side.hidden = !on; if (on) toggle(false); else delete page.dataset.steps; for (const x of aside()) x.classList.toggle('steps-away', on); for (const n in press) press[n].setAttribute('aria-pressed', String(n === k));
    if (on) { if (!sub.value) sub.value = old.elements.sub.value; void load(); } else if (sub.value && !old.elements.sub.value) old.elements.sub.value = sub.value;
  }
  /* An order that was changed and not saved is kept while the app is open. */
  async function load() { try { const r = await route('reco-steps', {}), own = book && !same(steps, book.steps) ? steps : null; take(r); if (own && r.own) { steps = own; draw(); } } catch (e) { said.textContent = e.message; } }
  function take(r) { book = r; steps = r.steps.map(x => [...x]); if (!basis.options.length) options(basis, r.bases, 'document'); draw(); }
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b), may = () => window.rights?.level !== 'viewer';
  /* A change makes what was checked out of date. */
  const changed = focus => { draw(); window.recoCheck.close(); if (focus) list.querySelector(focus)?.focus({ preventScroll: true }); };
  const brief = name => name.replace(/^A part of the lines: /, 'Part: ').replace(/, also .*$/, '');
  function draw() {
    const fixed = !book.own && !book.all || !may(), altered = !same(steps, book.steps), on = steps.filter(x => x[1]); marks.clear(); chips.clear();
    strip.replaceChildren(...on.map((x, i) => { const took = node('em'); chips.set(x[0], took); return node('li', { title: `${book.names[x[0]][0]}: ${book.rules.find(r => r[0] === x[2])[1].toLowerCase()}` }, node('b', { text: String(i + 1) }), brief(book.names[x[0]][0]), took); }));
    note.textContent = !on.length ? 'No step is switched on.' : altered ? 'Changed, not saved.' : ''; badge.textContent = String(on.length); rail.toggleAttribute('data-changed', altered);
    whose.textContent = fixed ? 'You run the steps as they are. Changing them is switched off for you.' : altered ? 'Changed, not saved. You can run it like this, or keep it.' : book.mine ? 'This is your own order.' : book.everyone ? `This is the order for everyone, set by ${window.person(book.everyone.actor)}${when ? ` on ${when(book.everyone.at)}` : ''}.` : 'This is the order as it comes with the app.';
    mine.hidden = !book.own || !altered; back.hidden = !book.own || !book.mine && !altered; back.textContent = book.mine ? 'Back to the order of everyone' : 'Undo'; back.onclick = book.mine ? () => keep('me', null) : () => { steps = book.steps.map(x => [...x]); changed(); }; everyone.hidden = !book.all; everyone.disabled = !altered && !book.mine; plain.hidden = fixed || same(steps, book.usual);
    let n = 0; list.replaceChildren(...steps.map((x, i) => {
      const [name, text] = book.names[x[0]], tick = node('input', { type: 'checkbox', disabled: fixed, 'aria-label': name, onchange: () => { x[1] = tick.checked ? 1 : 0; changed(`[data-of="${x[0]}"] input`); } }); tick.checked = !!x[1];
      const rule = options(node('select', { 'aria-label': `Rule for ${name}`, disabled: fixed, onchange: () => { x[2] = rule.value; changed(`[data-of="${x[0]}"] select`); } }), book.rules, x[2]), took = node('span', { class: 'steps-took' }); marks.set(x[0], took);
      const move = by => () => { const to = i + by; [steps[i], steps[to]] = [steps[to], steps[i]]; changed(); list.children[to].querySelector(by < 0 ? '.up' : '.down').focus(); };
      const li = node('li', { 'data-on': x[1] ? '1' : '0', 'data-of': x[0], draggable: fixed ? null : 'true' }, node('b', { class: 'steps-n', text: x[1] ? String(++n) : '–' }), node('label', { class: 'inline-switch' }, tick, node('span', { text: name })), fixed ? '' : node('span', { class: 'layout-move' }, button('↑', move(-1), { class: 'up', 'aria-label': `${name} up`, disabled: !i }), button('↓', move(1), { class: 'down', 'aria-label': `${name} down`, disabled: i === steps.length - 1 })), node('small', { class: 'steps-text', text }), x[1] ? node('div', { class: 'steps-rule' }, rule, took) : '');
      li.ondragstart = e => { drag = x; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', x[0]); }; li.ondragover = e => { if (drag && drag !== x) { e.preventDefault(); li.dataset.over = steps.indexOf(drag) > steps.indexOf(x) ? 'above' : 'below'; } }; li.ondragleave = () => { delete li.dataset.over; };
      li.ondrop = e => { e.preventDefault(); if (!drag) return; const at = steps.indexOf(x), from = steps.indexOf(drag); steps.splice(from, 1); steps.splice(at, 0, drag); drag = null; changed(); }; return li;
    }));
    window.stepsTook(last);
  }
  const keep = (whom, order) => work([mine, back, everyone], kept, 'reco-steps-save', { for: whom, steps: order ? JSON.stringify(order) : '' }, r => { take(r); if (!order) window.recoCheck.close(); kept.textContent = whom === 'all' ? 'Everyone without an order of their own works with this one now.' : order ? 'Saved as your order.' : 'You work with the order of everyone again.'; });
  const run = () => work(go, said, 'reco-steps-check', { sub: sub.value.trim(), tolerance: tolerance.value.trim(), mode: mode.value, basis: basis.value, ...(same(steps, book.steps) ? {} : { steps: JSON.stringify(steps) }) }, r => { window.recoCheck.show(r); window.stepsTook(r.took); });
  /* What each step takes stands beside it until the check is closed. */
  let last = null;
  window.stepsTook = took => {
    last = took;
    for (const x of [...marks.values(), ...chips.values()]) { x.textContent = x.title = ''; delete x.dataset.tone; }
    for (const [k, docs, lines] of took || []) for (const x of [marks.get(k), chips.get(k)]) if (x) { x.textContent = docs ? some(docs, 'match', 'matches') : 'nothing'; x.title = docs ? some(lines, 'line') : ''; x.dataset.tone = docs ? 'good' : 'none'; }
  };
  window.stepsDone = async r => { show('steps'); said.textContent = r.auto ? `${some(r.auto, 'match', 'matches')} with ${some(r.moved, 'line')} offset under ${r.code}.` + (Number(r.difference) ? ` Difference AED ${amount(r.difference)}.` : '') : 'Nothing was offset.'; window.archiveNote?.(said, r.note); await window.recoCheck.ready(); };
  /* A check that was started before the page was loaded anew, opened from Jobs. */
  window.stepsDrawn = async r => { show('steps'); await load(); steps = r.steps.map(x => [...x]); for (const [k, x] of Object.entries({ sub, basis, tolerance, mode })) x.value = r[k]; draw(); window.recoCheck.show(r); window.stepsTook(r.took); };
  old.addEventListener('submit', () => { if (tab !== 'usual') show('usual'); }, true);
  old.elements.sub.addEventListener('change', () => { if (old.elements.sub.value) sub.value = old.elements.sub.value; }); sub.addEventListener('change', () => { old.elements.sub.value = sub.value; old.elements.sub.dispatchEvent(new Event('change', { bubbles: true })); window.recoCheck.close(); });
  /* Whoever may not match in the usual way has the steps alone. */
  const before = window.shellOpen; window.shellOpen = (id, ...more) => { before?.(id, ...more); if (id !== 'reco') return; if (tab === 'steps') toggle(false); const usual = ['reco.document', 'reco.original', 'reco.conjunction'].some(window.may), some_ = window.may('reco.steps'); both.bar.hidden = !(usual && some_); if (!usual && some_) show('steps'); else if (!some_ && tab === 'steps') show('usual'); };
  press.usual.setAttribute('aria-pressed', 'true'); press.steps.setAttribute('aria-pressed', 'false'); window.recoSteps = show;
})();
