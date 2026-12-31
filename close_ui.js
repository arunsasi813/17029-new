/* OF Balances and adding months to the Exception Pool (balances.py). And for a workspace whose financial year was closed by an earlier version:
   the year at the top, looking at a closed one, taking the closing back, and reading earlier years for one run (year_ops.py).
   appearance.py adds this file after dash_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, options, work, cents, plain } = window.kit;
  const root = document.documentElement, shown = root.dataset.year || '';  // the closed year this page shows, '' for the current one
  const SIDE = { debit: 'Debit', credit: 'Credit' }, person = x => x ? window.person(x) : '–', short = x => person(x).replace(/ \(.*\)$/, ''), stamp = x => when(String(x || '').slice(0, 16)) || '–';
  const chip = (text, tone) => node('span', { class: 'chip', 'data-tone': tone, text });
  const num = x => node('td', { class: 'amount', text: x == null || x === '' ? '–' : amount(x) });
  const cell = x => node('td', {}, x == null || x === '' ? '–' : x);
  /* A table with fields in it. head: text, or [text] for a column of amounts. */
  const grid = (head, rows, props = {}) => node('div', { class: 'table-wrap lookup-wrap form-wrap', tabindex: '0', role: 'group', 'aria-label': props.label }, node('table', { class: 'keep form-table' },
    node('thead', {}, node('tr', {}, ...head.map(h => node('th', { scope: 'col', class: Array.isArray(h) ? 'amount' : null, text: Array.isArray(h) ? h[0] : h })))), node('tbody', {}, ...rows)));

  /* ---- 1. the year at the top ---- */
  const pick = el('year-pick'), note = el('year-note');
  let years = [], now = '', opened = null;  // opened: the mark of the year this window works in
  async function openYear(fy, page) {
    if (window.running && !await window.mayLeave()) { window.toast?.('A check is still running here. Change the year when it has finished.'); return false; }
    root.classList.add('leaving');
    try { const r = await route('year-open', { to: fy, tab: root.dataset.tab === 'dash' ? 'dash' : root.dataset.side, ...(page ? { page } : {}) }); if (r?.id) await poll(r.id, note); return true; }
    catch (e) { root.classList.remove('leaving'); window.toast?.(e.message); return false; }
  }
  pick.onchange = async () => { if (!await openYear(pick.value === now ? '' : pick.value)) pick.value = shown || now; };
  async function listYears() {
    try {
      const r = await route('year-list', {}); years = r.years; now = r.now; opened = opened || r.mark;
      options(pick, years.map(y => [y.fy, `FY ${y.fy}${y.current ? ' (current)' : ''}`]), shown || now);
      root.toggleAttribute('data-years', years.length > 1 || r.stuck); pick.parentElement.hidden = years.length < 2; pick.title = 'Look at another financial year';
      if (shown) note.replaceChildren(node('span', {}, node('strong', { text: `FY ${shown} is closed. ` }), 'You can look, search and download here. Nothing can be changed.'), button(`Go to FY ${now}, the current year`, () => openYear('')));
      note.hidden = !shown;
      document.dispatchEvent(new CustomEvent('years', { detail: r }));
    } catch (e) { /* the rest of the page says what is wrong */ }
  }
  const earlier = () => { const at = years.findIndex(y => y.fy === (shown || now)); return years.slice(at + 1); };  // latest first
  /* Another PC closed the year, or deleted the new one: this window goes along. */
  const moved = node('dialog', { id: 'year-dialog', 'aria-labelledby': 'year-dialog-title' }), movedSaid = line();
  moved.append(node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { id: 'year-dialog-title', text: 'The financial year changed' }), node('p', { text: 'The year was closed, or a closing was taken back, on another PC. What is on this screen can no longer be saved.' }))),
    node('div', { class: 'dialog-foot' }, movedSaid, button('Go to the current year', e => work(e.currentTarget, movedSaid, 'year-follow', {}, async () => { opened = null; await openYear(''); }), { class: 'primary' })));
  moved.addEventListener('cancel', e => e.preventDefault());
  document.body.append(moved);
  document.addEventListener('connection', e => { const y = e.detail.year; if (y && y[0] !== y[1] && !moved.open && !window.running) moved.showModal(); });

  /* In a closed year the controls that change something are grey, and a click on one says why. The app refuses them in any case. */
  const WRITES = ['#upload-one', '#activate', '[data-files]', '#append', '#month-panel', '#release-box form', '#notes-box', '#annotation-edit button', '#annotation-edit :is(input,textarea,select)', '#line-split-open', '#split-panel', '#split-lookup', '#split-many', '#parts-box form',
    '#reco-form', '#reco-review', '#reco-select-all', '#manual-form button', '#manual-commit', '#manual-find', '#manual-grid input', '#manual-selection-bar', '.pick', '#pool-ticks', '#ar-clear', '#ar-ccd', '#ar-manual .manual-list button', '#ar-manual .actions button', '#ar-grid .row-actions button', '#reopen-panel', '#pool-opening', '#opening-manage', '#sub-state',
    '#oc-upload', '#oc-apply', '#oc-reason', '#restore-pick', '#tolerance-form', '#gap-limit-panel form', '#so-preview', '#so-commit', '[data-write]', '[data-part~="entries.generate"]', '[data-part~="entries.reference"]', '[data-part~="entries.clear"]', '[data-part~="entries.cancel"]'];
  if (shown) {
    const all = WRITES.join(','), text = `FY ${shown} is closed: nothing can be changed in it.`;
    document.head.append(node('style', { text: `:is(${all}){opacity:.45;filter:grayscale(1);cursor:not-allowed}:is(${all}) *{cursor:not-allowed}:is(${all}) :is(${all}){opacity:1}` }));
    const stop = e => { const at = e.target.closest?.(all); if (!at || e.type === 'click' && !e.target.closest('button,input,select,textarea,a,label,summary')) return; if (e.target.closest('summary,[data-part~="files.save"],.back')) return; e.preventDefault(); e.stopImmediatePropagation(); window.toast?.(text); };
    for (const kind of ['click', 'submit', 'keydown', 'beforeinput']) document.addEventListener(kind, e => { if (kind !== 'keydown' || [' ', 'Enter'].includes(e.key) && !e.target.closest?.('summary')) stop(e); }, true);
    document.addEventListener('pointerover', e => { const at = e.target.closest?.(all); if (at && !at.title) at.title = text; }, { passive: true });
  }

  /* ---- 2. OF Balances ---- */
  const body = el('balances-box'), both = { side: '' };  // debit and credit in one place
  /* What a load did, in words. */
  function told(r) {
    const months = r.months.map(m => month(m)).join(', ');
    return [r.kept ? `${some(r.kept, 'balance')} loaded${months ? ` for ${months}` : ''}.` : 'No new balance.', r.same ? `${count(r.same)} ${r.same === 1 ? 'was' : 'were'} there already.` : '',
      r.unknown.length ? `Left out, because they have no opening pool here: ${r.unknown.slice(0, 8).join(', ')}${r.unknown.length > 8 ? ` and ${r.unknown.length - 8} more` : ''}.` : '',
      r.outside.length ? `Not assigned to you: ${r.outside.slice(0, 8).join(', ')}.` : '',
      ...r.refused.map(([s, p, was, is]) => `${s} ${month(p)} is released with ${amount(was)}, the list says ${amount(is)}.`)].filter(Boolean).join(' ');
  }
  /* The three ways to load balances: a file, cells from Excel, or typed into the table. */
  function loader(said, after) {
    const q = () => ({ ...both, month: period.value }), period = input('month', { type: 'month', 'aria-label': 'Month' }), done = async r => { await after(); said.textContent = told(r); };
    const text = node('textarea', { rows: '5', spellcheck: 'false', 'aria-label': 'Cells copied from Excel', placeholder: 'M164\t2026-09\t125000.00\nM205\t2026-09\t-4410.75' });
    const get = button('Download the list to fill in', () => work(all, said, 'balance-template', q(), r => { said.textContent = `Saved ${r.name} with ${some(r.rows, 'subnominal')}.`; }), { 'data-part': 'files.save' });
    const load = button('Load the filled list', () => work(all, said, 'balance-file', q(), done), { class: 'primary', 'data-write': '' }), use = button('Load the pasted cells', () => work(all, said, 'balance-paste', { ...q(), text: text.value }, async r => { text.value = ''; await done(r); }), { 'data-write': '' }), all = [get, load, use];
    return node('div', { class: 'panel' }, node('div', { class: 'pager' }, load, get, node('label', { class: 'inline-switch month-for' }, 'For a list without a month', period)),
      node('details', {}, node('summary', { text: 'Or paste cells from Excel' }), text, node('div', { class: 'pager' }, use)), said);
  }
  const typed = (row, value) => input('aed', { value: value == null ? '' : value, inputmode: 'decimal', class: 'amount-field', 'aria-label': `OF balance of ${row}`, placeholder: '0.00', 'data-write': '' });
  const STATE = { missing: ['Balance missing', 'wait'], agrees: ['Agrees with OF', 'good'], differs: ['Differs', 'bad'], unknown: ['OF file not loaded', ''] };
  async function monthly(said) {
    const r = await route('balance-list', both), fields = new Map();
    const rows = r.rows.map(x => {
      const own = typed(x.sub, x.aed); fields.set(own, x);
      return node('tr', { 'data-state': x.state }, node('td', {}, node('strong', { text: x.sub }), node('small', { text: SIDE[x.side] })), cell(month(x.last)), num(x.balance), cell(month(x.month)), node('td', { class: 'amount' }, own), num(x.move), num(x.expected), num(x.gap),
        node('td', {}, chip(...STATE[x.state])), node('td', { class: 'quiet-cell', title: x.at ? `${stamp(x.at)}, ${person(x.by)}` : null }, ...(x.at ? [stamp(x.at).split(',')[0], node('small', { text: short(x.by) })] : ['–']), x.later.length ? node('small', { text: `Also there: ${x.later.map(m => month(m)).join(', ')}` }) : null));
    });
    const keep = button('Save what is typed', () => {
      const items = [...fields].filter(([f, x]) => f.value.trim() && cents(f.value) !== cents(x.aed ?? '')).map(([f, x]) => ({ sub: x.sub, period: x.month, aed: f.value.replace(/[,\s]/g, '') }));
      if (!items.length) { said.textContent = 'Type a balance first.'; return; }
      work(keep, said, 'balance-save', { ...both, items: JSON.stringify(items) }, async x => { await balances(); body.said.textContent = told(x); });
    }, { class: 'primary', 'data-write': '' });
    const waits = r.rows.filter(x => x.state === 'missing').length, off = r.rows.filter(x => x.state === 'differs').length;
    return [loader(said, () => balances()),
      r.unread ? node('div', { class: 'confirm' }, node('p', { text: `${some(r.unread, 'OF file was', 'OF files were')} loaded with an earlier version, so ${r.unread === 1 ? 'its' : 'their'} movements are not known yet.` }), node('div', { class: 'pager' }, button('Read them now', e => work(e.currentTarget, said, 'entry-find', {}, () => balances()), { 'data-write': '' }))) : null,
      r.rows.length ? node('section', {}, node('div', { class: 'dash-head' }, node('h2', { text: 'The next month of each subnominal' }), node('p', { text: `${some(r.rows.length, 'subnominal')}. ${waits ? `${count(waits)} without a balance.` : 'Every balance is here.'}${off ? ` ${count(off)} ${off === 1 ? 'differs' : 'differ'} from what OF moved.` : ''}` })),
        grid(['Subnominal', 'Released to', ['Balance there'], 'Month', ['OF balance AED'], ['Movement in OF'], ['Expected'], ['Difference'], 'State', 'Loaded'], rows, { label: 'OF balances' }), node('div', { class: 'pager' }, keep, button('Generate exceptions', () => navigate('append')))) : node('p', { class: 'sub', text: 'No subnominal has an opening pool yet. Register one under Opening & Subnominals.' }),
      r.log.length ? node('details', {}, node('summary', { text: 'What was loaded' }), table(r.log_headers, r.log.map(x => [stamp(x[0]), x[1], month(x[2]), x[3], x[4], person(x[5])]))) : null];
  }
  let asked = 0;
  async function balances() {
    const mine = ++asked, said = line();
    try { const parts = await monthly(said); if (mine !== asked) return; body.said = said; body.replaceChildren(...parts.filter(Boolean)); }
    catch (e) { if (mine === asked) { said.textContent = e.message; body.replaceChildren(said); } }
  }

  /* ---- 3. months of a draft into the Exception Pool ---- */
  const host = el('release-rows');
  const READY = { ready: ['Ready', 'good'], variance: ['Small difference with OF', 'wait'], over: ['Above the limit', 'bad'], balance: ['OF balance missing', 'wait'], differs: ['Balance differs', 'bad'] };
  window.releaseRows = async run => {
    if (!window.may('generate.release')) return;
    const wrap = el('release-box'); wrap.hidden = false;
    try {
      const [rows, cap] = await Promise.all([route('release-options', { run }), route('gap-limit', {}).catch(() => null)]); if (run !== latestRun) return;
      const said = line(), ticks = new Map(), odd = rows.filter(x => x.state === 'variance');
      if (!rows.length) { host.replaceChildren(node('p', { text: 'No month of this draft can be added now: it must tie to OF, follow the last released month, and the subnominal needs an opening pool.' })); return; }
      const can = x => x.state === 'ready' || x.state === 'variance';
      const list = rows.map(x => {
        const box = input('go', { type: 'checkbox', 'aria-label': `Add ${x.sub} ${month(x.period)}`, disabled: !can(x), checked: can(x), onchange: () => { follow(x, box.checked); draw(); } }); ticks.set(x, box);
        return node('tr', { 'data-state': x.state }, node('td', {}, box), node('td', {}, node('strong', { text: x.sub })), cell(month(x.period)), num(x.before), num(x.net), num(x.expected), num(x.balance), num(x.off), node('td', {}, chip(...READY[x.state]), x.variance ? node('small', { text: `Draft minus OF: ${amount(x.variance)}` + (x.state === 'over' ? `, limit ${amount(x.limit)}` : '') }) : null, x.case && x.state !== 'over' ? node('small', { text: `Case ${x.case[0]} allows it` }) : null, x.state === 'over' ? over(x) : null));
      });
      /* A difference above the limit: this month of this draft can be allowed by an administrator. */
      function over(x) {
        const box = node('p', { class: 'over-limit' }); if (x.case?.[1] === 'waiting') { box.textContent = `Case ${x.case[0]} waits for an administrator.`; return box; }
        window.limitAsk({ kind: 'release', run, sub: x.sub, period: x.period }, { net: String(x.variance).startsWith('-') ? x.variance.slice(1) : x.variance === '0.00' ? x.variance : '-' + x.variance, maximum: x.limit, count: x.lines }, box, () => window.releaseRows(run)); if (x.case?.[1] === 'refused') box.prepend(`Case ${x.case[0]} was refused: ${x.case[2]} `); return box;
      }
      /* A month can only follow the one before it. */
      function follow(x, on) { for (const [y, b] of ticks) if (y.sub === x.sub && can(y) && (on ? y.period < x.period : y.period > x.period)) b.checked = on; }
      const how = options(node('select', { name: 'mode' }), [['exchange', 'Add the difference as an Exchange Impact line'], ['no-line', 'Accept it without a line']]), why = input('reason', { maxlength: '500', placeholder: 'Required for a month with a difference' });
      const more = node('div', { class: 'forms' }, field('Small difference with OF', how), field('Reason', why)), go = node('button', { class: 'primary' });
      const picked = () => [...ticks].filter(([, b]) => b.checked).map(([x]) => x);
      function draw() { const some_ = picked(); go.textContent = some_.length ? `Add ${some(some_.length, 'month')} to the Exception Pool` : 'Add to the Exception Pool'; go.disabled = !some_.length; more.hidden = !some_.some(x => x.state === 'variance'); why.required = !more.hidden; }
      const form = node('form', { onsubmit: e => {
        e.preventDefault(); const some_ = picked(); if (!some_.length || !form.reportValidity()) return;
        work(go, said, 'pool-release', { run, scopes: JSON.stringify(some_.map(x => [x.sub, x.period])), confirmed: 'yes', mode: more.hidden ? 'exact' : some_.length === 1 && some_[0].state !== 'variance' ? 'exact' : how.value, reason: why.value }, async r => {
          const out = typeof r === 'string' ? [[some_[0].sub, some_[0].period, true, r]] : r.released; await window.releaseRows(run);
          host.prepend(node('ul', { class: 'result-list' }, ...out.map(([, , ok, text]) => node('li', { 'data-tone': ok ? 'good' : 'bad', text }))));
          if (out.some(x => x[2])) host.append(node('div', { class: 'pager' }, button('Exception Pool', () => navigate('pool'))));
        });
      } }, grid(['', 'Subnominal', 'Month', ['Balance before'], ['Movement in OF'], ['Expected balance'], ['OF balance loaded'], ['Difference'], 'State'], list, { label: 'Months that can be added' }), more,
        odd.length ? node('p', { class: 'sub', text: `A difference with OF of up to AED ${cap ? amount(cap.maximum) : '10.00'} can be accepted, and more for a month with many lines when an administrator has set steps under Admin panel > Limits.` }) : null,
        node('div', { class: 'pager' }, go, rows.some(x => x.state === 'balance' || x.state === 'differs') ? button('OF Balances', () => navigate('balances')) : null), said);
      host.replaceChildren(node('p', { class: 'sub', text: rows.some(x => x.state === 'balance') ? 'A month needs its OF balance first. Load the balances of all subnominals in one go under OF Balances.' : 'The balance before plus the movement in OF has to be the OF balance loaded.' }), form); draw();
    } catch (e) { if (run === latestRun) host.replaceChildren(node('p', { text: e.message })); }
  };

  /* ---- 4. taking a closing back, for administrators ---- */
  const yearBox = el('year-box'), yearSaid = line(), REG = { CCD: 'CCD4009', Reissue: 'Reissue Pool' };
  async function yearPage() {
    try {
      const list = await route('year-list', {}), closed = list.years.filter(y => !y.current), parts = [];
      if (list.stuck) parts.push(node('section', { class: 'panel' }, node('h2', { text: 'A closing was interrupted' }), node('p', { text: 'An earlier version of the app closed this workspace for changes, but the next year was not made. Open it again to go on.' }),
        reasoned('Open it again', 'year-mend', {}, async text => { await yearPage(); yearSaid.textContent = text; })));
      if (closed.length) {
        const lost = Object.entries(await route('year-lost', {})).map(([k, n]) => `${count(n)} ${k}`), last = closed[0];
        parts.push(node('section', { class: 'panel' }, node('h2', { text: 'Years' }), table(['Year', 'State', 'Closed on', 'Closed by'], list.years.map(y => [`FY ${y.fy}`, y.current ? 'Current' : 'Closed', y.at ? stamp(y.at + ' 12:00').split(',')[0] : '', y.by ? person(y.by) : ''])),
          node('details', {}, node('summary', { text: `Take the closing of FY ${last.fy} back: delete FY ${list.now}` }), node('p', { text: `FY ${last.fy} can be worked in again, as it was when it was closed. FY ${list.now} is deleted${lost.length ? ` with ${lost.join(', ')}` : ''}, and kept as a ZIP file under backups.` }),
            reasoned(`Delete FY ${list.now}`, 'year-delete', {}, async x => { opened = null; await openYear(''); }, `DELETE ${list.now}`, 'danger'))));
      }
      yearBox.replaceChildren(yearSaid, ...(parts.length ? parts : [node('p', { text: 'No year is closed in this workspace.' })]));
    } catch (e) { yearSaid.textContent = e.message; yearBox.replaceChildren(yearSaid); }
  }
  /* A step that needs a reason, and for the big ones a word to type. */
  function reasoned(text, op, q, after, word, tone) {
    const why = input('reason', { required: true, maxlength: '500' }), sure = word ? input('confirm', { required: true, placeholder: word, spellcheck: 'false' }) : null, go = node('button', { class: tone || 'primary', text });
    const f = node('form', { onsubmit: e => { e.preventDefault(); if (sure && sure.value.trim().toUpperCase() !== word) { sure.setCustomValidity(`Type ${word}`); sure.reportValidity(); sure.setCustomValidity(''); return; } work(go, yearSaid, op, { ...(typeof q === 'function' ? q() : q), reason: why.value, ...(word ? { confirm: word } : {}) }, after); yearSaid.scrollIntoView({ block: 'nearest' }); } },
      node('div', { class: 'forms' }, field('Reason', why), ...(sure ? [field(`Type ${word} to confirm`, sure)] : []), go));
    return f;
  }

  /* ---- 5. earlier years for one run: a small button beside Run on the screen Computations ---- */
  const KINDS = { registers: ['Reissue', 'LG', 'RAF', 'Paid Seat', 'EMD'] }, extra = {};
  window.yearsFor = key => { const g = extra[key]?.chosen; if (!g) return ''; const out = Object.fromEntries([...g].filter(([, m]) => m.size).map(([k, m]) => [k, [...m]])); return Object.keys(out).length ? JSON.stringify(out) : ''; };
  const ICON = 'M4 6h16v14H4z M4 10h16 M8 3v5 M16 3v5 M12 12.500v5 M9.500 15h5';
  function extraButton(key) {
    const mine = extra[key] = { chosen: new Map() }, dot = node('b', { hidden: true }), holder = node('span', { class: 'icon' });
    holder.innerHTML = `<svg aria-hidden="true" viewBox="0 0 24 24" class="module-icon"><path d="${ICON}"/></svg>`;
    const b = button('', async () => {
      const said = line(), list = node('div'), close = button('Done', () => d.close(), { class: 'primary' }), d = node('dialog', { class: 'years-dialog', 'aria-label': 'Earlier years for this run' }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: 'Read earlier years too' }), node('p', { text: 'For the next run on this screen only. The months chosen at the closing are always read.' }))), node('div', { class: 'dialog-body' }, said, list), node('div', { class: 'dialog-foot' }, button('Clear', () => { mine.chosen.clear(); draw(); }), close));
      let there = {};
      const fy = m => { const y = Number(m.slice(0, 4)) - (m.slice(5) < '04'); return `${y}-${String((y + 1) % 100).padStart(2, '0')}`; };
      function draw() {
        list.replaceChildren(...Object.entries(there).map(([k, months]) => {
          const set = mine.chosen.get(k) || new Set(), by = Map.groupBy ? Map.groupBy(months, m => fy(m[0])) : months.reduce((o, m) => o.set(fy(m[0]), [...(o.get(fy(m[0])) || []), m]), new Map());
          const flip = (some_, on) => { for (const m of some_) on ? set.add(m) : set.delete(m); mine.chosen.set(k, set); draw(); };
          return node('fieldset', {}, node('legend', { text: REG[k] || k }), ...[...by].reverse().map(([y, own]) => { const all = own.map(m => m[0]), full = all.every(m => set.has(m)); return node('div', { class: 'chip-row' }, button(`FY ${y}`, () => flip(all, !full), { 'aria-pressed': String(full), class: 'whole' }), ...own.map(([m, n]) => button(month(m), () => flip([m], !set.has(m)), { 'aria-pressed': String(set.has(m)), title: some(n, 'line') }))); }));
        }));
        const n = [...mine.chosen.values()].reduce((a, s) => a + s.size, 0); dot.hidden = !n; dot.textContent = n; b.title = n ? `${some(n, 'earlier month')} for the next run` : 'Read earlier years too, for one run';
      }
      document.body.append(d); d.addEventListener('close', () => d.remove()); d.showModal(); said.textContent = 'Looking for earlier months…';
      try { there = await route('year-periods', { kinds: KINDS[key].join(',') }); said.textContent = Object.keys(there).length ? '' : 'Every loaded month of the earlier years is read already.'; draw(); } catch (e) { said.textContent = e.message; }
    }, { class: 'icon-button years-button', 'aria-label': 'Read earlier years too, for one run', title: 'Read earlier years too, for one run', hidden: true });
    b.append(holder, dot); document.addEventListener('years', () => { b.hidden = !earlier().length || !!shown; });
    return b;
  }
  window.yearsButton = extraButton;  // for run_ui.js

  /* ---- 6. Document 360 in earlier years ---- */
  const wide = el('d360-years'); let asks = new Set();
  window.years360 = () => { const all = earlier().map(y => y.fy).filter(y => asks.has(y)); return all.length ? all.length === earlier().length ? 'all' : all.join(',') : ''; };
  function draw360() {
    const own = earlier(); wide.hidden = !own.length; if (wide.hidden) return;
    const every = own.every(y => asks.has(y.fy));
    wide.replaceChildren(node('span', { text: 'Look in earlier years too' }), ...(own.length > 1 ? [button('All', () => { asks = every ? new Set() : new Set(own.map(y => y.fy)); draw360(); }, { 'aria-pressed': String(every) })] : []), ...own.map(y => button(`FY ${y.fy}`, () => { asks.has(y.fy) ? asks.delete(y.fy) : asks.add(y.fy); draw360(); }, { 'aria-pressed': String(asks.has(y.fy)) })));
  }
  document.addEventListener('years', draw360);

  const shell = window.shellOpen;
  window.shellOpen = id => {
    shell(id);
    if (id === 'balances') void balances();
    if (id === 'year') void yearPage();
  };
  document.addEventListener('rights', () => { void listYears(); }, { once: true });
  document.addEventListener('rights', draw360);
})();
