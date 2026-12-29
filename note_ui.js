/* Suggested matches on Manual Reco (suggest.py) and the columns of its list, tags shared with other subnominals (shared_tags.py), and final
   remarks from the next month tag (auto_remarks.py). appearance.py adds this file after reco_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month } = window.ui;
  const { button, line, field, input, options, work, ask, tabs, reason, check, pager, doc360 } = window.kit;
  const zero = v => !Number(v), keep = changes => { route('save-appearance', changes).catch(() => { /* only the next start does not know it */ }); };
  const writes = () => window.rights?.level !== 'viewer';  // a viewer reads the shared tags, and the rest is not for them
  const span = text => text.includes(' to ') ? text.split(' to ').map(month).join(' to ') : month(text);

  /* ---- 1. Manual Reco: the columns of the list ---- */
  const columnsGo = el('manual-columns');
  columnsGo.onclick = () => {
    const { shown, all } = window.manualState(), names = all.length ? all.filter(([k]) => k !== 'uid') : [];
    if (!names.length) { el('manual-status').textContent = 'Find the open lines of a subnominal first.'; return; }
    const boxes = names.map(([k, name]) => check(k, name, shown.includes(k))), usual = ['period', 'doc', 'tag', 'branch', 'remarks', 'ccy', 'fc', 'aed'];
    const form = ask('Columns of the list', 'The Line ID is always there. Every column can be searched by a part of its text. Kept for the next time on this PC.', [node('div', { class: 'tick-list' }, ...boxes), node('div', { class: 'pager' }, button('The usual ones', () => { for (const b of boxes) { const x = b.querySelector('input'); x.checked = usual.includes(x.name); } }), button('All', () => { for (const b of boxes) b.querySelector('input').checked = true; }))],
      'Show these columns', () => { const keys = boxes.map(b => b.querySelector('input')).filter(x => x.checked).map(x => x.name), chosen = keys.length ? keys : usual; return ['save-appearance', { manual_columns: chosen.join('|') }, () => window.manualColumns(chosen)]; });
    form.classList.add('columns-form');
  };

  /* ---- 2. Manual Reco: suggested matches ---- */
  const KINDS = [['doc', 'Whole document', 'All its open lines net together, also a Sale with a Refund'], ['part', 'Part of a document', 'Some of its lines net, the others stay open'], ['linked', 'Linked tickets', 'Tickets of one reissue chain net together'], ['inv', 'Same invoice', 'Lines of one invoice with different documents'], ['digit', 'Similar ticket number', 'The opposite amount, and one digit differs or two are swapped']];
  const box = el('manual-suggest'), said = line(), result = node('div'), ticks = new Map();  // number of a suggestion -> [lines, net AED]
  const kinds = node('div', { class: 'tick-list' }, ...KINDS.map(([k, name, note]) => check(k, name, true, note))), tol = input('tolerance', { inputmode: 'decimal', placeholder: '0.01', maxlength: '20' });
  const go = node('button', { class: 'primary', text: 'Suggest matches' });
  const form = node('form', { 'data-write': '', onsubmit: e => { e.preventDefault(); void look(); } }, node('div', { class: 'forms' }, field('Tolerance AED', tol), go), node('details', { class: 'suggest-kinds' }, node('summary', { text: 'What to look for' }), kinds));
  box.append(node('section', { class: 'panel', 'aria-label': 'Suggested matches' }, node('h2', { text: 'Suggested matches' }), node('p', { class: 'sub', text: 'Looks through the open lines of the subnominal for what nets to 0.00, or within the tolerance, and that the reconciliation cannot take: first of all documents where a Sale clears a Refund. Nothing is offset until you accept.' }), form, said, result));
  let asked = null, filter = { kind: '', doc: '', exact: '' }, at = 0, last = null, turnNo = 0;
  async function look() {
    const { sub } = window.manualState(); if (!sub) { said.textContent = 'Enter the subnominal above first.'; return el('manual-find').elements.sub.focus(); }
    const wanted = [...kinds.querySelectorAll('input:checked')].map(x => x.name); if (!wanted.length) { said.textContent = 'Tick what to look for.'; return; }
    ticks.clear(); result.replaceChildren(); asked = { sub }; filter = { kind: '', doc: '', exact: '' }; at = 0;
    await work(go, said, 'manual-suggest', { sub, tolerance: tol.value.trim(), kinds: wanted.join(','), size: pageSize }, draw);
  }
  async function page(to = 0) {
    const mine = ++turnNo;
    try { const r = await route('manual-suggest-page', { ...asked, ...filter, page: to, size: pageSize }); if (mine === turnNo) draw(r); } catch (e) { if (mine === turnNo) said.textContent = e.message; }
  }
  const AED = v => node('td', { class: 'num' + (Number(v) < 0 ? ' neg' : ''), text: amount(v) });
  function draw(r) {
    last = r; at = r.page;
    if (!r.total) { result.replaceChildren(node('p', { class: 'sub', text: `Nothing was found among ${some(r.open[0], 'open line')} of ${r.sub} within AED ${amount(r.limit)}.` })); return; }
    const chip = (key, name, n) => button('', () => { filter.kind = key; void page(); }, { 'aria-pressed': String(filter.kind === key), disabled: !!key && !n }), chips = node('div', { class: 'chip-row', role: 'group', 'aria-label': 'Kind of match' });
    for (const [key, name, n] of [['', 'All', r.total], ...r.kinds.map(k => [k[0], k[1], k[3]])]) { const b = chip(key, name, n); b.append(name + ' ', node('b', { text: count(n) })); chips.append(b); }
    const doc = input('doc', { placeholder: 'Part of a document number', 'aria-label': 'Document', value: filter.doc }), exact = check('exact', 'Only those that net to 0.00', filter.exact === '1');
    doc.onchange = () => { filter.doc = doc.value.trim(); void page(); }; doc.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); doc.onchange(); } }; exact.querySelector('input').onchange = e => { filter.exact = e.target.checked ? '1' : ''; void page(); };
    const bar = node('div', { class: 'pager suggest-bar' }), turn = pager(page), all = node('input', { type: 'checkbox', 'aria-label': 'Tick this page' });
    const body = node('tbody'), boxes = [];
    for (const row of r.rows) {
      const [n, kind, why, docs, lines, up, down, net, months] = row, x = node('input', { type: 'checkbox', 'aria-label': `Take ${docs}` }); x.checked = ticks.has(n); boxes.push([x, n, lines, net]);
      x.onchange = () => { x.checked ? ticks.set(n, [lines, net]) : ticks.delete(n); tally(); };
      const more = button('Lines', () => void lines_(n, tr, more), { 'aria-expanded': 'false' }), whole = /^\d{10}$/.test(docs) ? button(docs, () => window.open360(docs), { class: 'link-cell', title: 'Document 360' }) : docs;
      const tr = node('tr', {}, node('td', {}, x), node('td', {}, whole), node('td', {}, node('span', { text: why }), node('small', { class: 'below-it', text: kind })), node('td', { class: 'num', text: count(lines) }), AED(up), AED(down), node('td', { class: 'num' + (zero(net) ? '' : ' differs'), text: amount(net) }), node('td', { text: span(months) }), node('td', {}, more));
      body.append(tr);
    }
    all.checked = boxes.length > 0 && boxes.every(([x]) => x.checked); all.onchange = () => { for (const [x] of boxes) if (x.checked !== all.checked) { x.checked = all.checked; x.onchange(); } };
    const save = button('Download the list (.xlsx)', () => work(save, said, 'manual-suggest-export', { ...asked, ...filter }, x => { said.textContent = `Saved ${x}.`; }), { 'data-part': 'files.save' });
    function tally() {
      const net = [...ticks.values()].reduce((sum, [, v]) => sum + Math.round(Number(v) * 100), 0) / 100, lines = [...ticks.values()].reduce((sum, [n]) => sum + n, 0), shown = r.shown;
      bar.replaceChildren(...[node('strong', { text: ticks.size ? `${some(ticks.size, 'match', 'matches')} ticked: ${some(lines, 'line')}, difference AED ${amount(net.toFixed(2))}` : 'Tick the matches to accept' }),
        button(ticks.size ? `Offset ${some(ticks.size, 'match', 'matches')}` : 'Offset the ticked', () => take({ ns: [...ticks.keys()].join(',') }, ticks.size, lines, net), { class: 'primary', disabled: !ticks.size, 'data-write': '' }),
        shown ? button(`Offset all ${count(shown)} of the list`, () => take({ every: '1', ...filter }, shown, r.shown_lines, Number(r.shown_net), r.shown_off), { 'data-write': '' }) : null, ticks.size ? button('Untick all', () => { ticks.clear(); for (const [x] of boxes) x.checked = false; all.checked = false; tally(); }) : null, save].filter(Boolean));
    }
    result.replaceChildren(chips, node('div', { class: 'forms suggest-filter' }, field('Document', doc), exact), bar,
      r.rows.length ? node('div', { class: 'table-wrap' }, node('table', { class: 'keep suggest-table' }, node('thead', {}, node('tr', {}, node('th', { scope: 'col' }, all), ...['Document', 'Why', 'Lines', 'Debit AED', 'Credit AED', 'Net AED', 'Months', ''].map((h, i) => node('th', { scope: 'col', class: i > 1 && i < 6 ? 'num' : null, text: h, 'aria-label': h ? null : 'Lines' })))), body)) : node('p', { class: 'sub', text: 'Nothing fits this filter.' }), turn.box);
    turn.show({ page: r.page, total: r.shown, rows: r.rows }); tally();
  }
  /* The lines of a suggestion, below its row. */
  async function lines_(n, tr, more) {
    const open = tr.nextElementSibling?.classList.contains('suggest-lines') ? tr.nextElementSibling : null;
    if (open) { open.remove(); more.setAttribute('aria-expanded', 'false'); return; }
    more.disabled = true;
    try { const r = await route('manual-suggest-lines', { n }); tr.after(node('tr', { class: 'suggest-lines' }, node('td', { colspan: '9' }, table(r.headers, r.rows, { ...doc360, primary: ['Line ID', 'Period', 'Document', 'Sale / Refund', 'Branch', 'Invoice', 'AED', 'Final remarks'] })))); more.setAttribute('aria-expanded', 'true'); } catch (e) { said.textContent = e.message; } finally { more.disabled = false; }
  }
  function take(q, n, lines, net, off) {
    const differ = off ?? [...ticks.values()].filter(([, v]) => !zero(v)).length;
    ask(`Offset ${some(n, 'match', 'matches')}`, `${some(lines, 'line')} of ${last.sub} ${lines === 1 ? 'moves' : 'move'} to the Offset Pool. ` + (differ ? `${some(differ, 'match has', 'matches have')} a difference, AED ${amount(net.toFixed(2))} together: each gets a reconciliation of its own, and its difference waits in the manual reco impact pool until you post it.` : 'Every match nets to 0.00, so nothing is posted.') + ' It can be undone under Offset Pool > Reopen.', [reason('Kept with each reconciliation')], `Offset ${some(n, 'match', 'matches')}`,
      v => ['manual-suggest-take', { ...asked, ...q, reason: v.reason }, async d => {
        ticks.clear(); await page(at); await window.manualDone();
        said.textContent = `${some(d.done, 'match', 'matches')} with ${some(d.lines, 'line')} offset.` + (d.exact ? ` ${d.exact}: ${some(d.exact_count, 'group')} at 0.00.` : '') + (d.differences ? ` ${some(d.differences, 'difference waits', 'differences wait')} in the manual reco impact pool, AED ${amount(d.waiting)}.` : '') + (d.left ? ` ${some(d.left, 'match was', 'matches were')} left: a line of it changed meanwhile.` : '');
      }]);
  }
  el('manual-find').elements.sub.addEventListener('input', () => { if (asked && asked.sub !== el('manual-find').elements.sub.value.trim()) { asked = null; ticks.clear(); result.replaceChildren(); said.textContent = ''; } });
  window.suggestFor = sub => { el('manual-find').elements.sub.value = sub; el('manual-find').elements.sub.dispatchEvent(new Event('input', { bubbles: true })); navigate('manual'); void look(); };

  /* ---- 3. tags shared with other subnominals ---- */
  const share = el('share-box'), shareSaid = line(), shareView = node('div'); let tab = 'in', chosen = null, inSub = '';
  const WHAT = [['remark', 'The final remark of each line'], ['account', 'The account and the entry of each line'], ['text', 'A text of your own']];
  const views = {
    in() {
      const sub = input('sub', { list: 'sub-codes', placeholder: 'All subnominals', value: inSub }), only = check('new', 'Only new ones', false), grid = node('div'), turn = pager(show), seen = button('Mark all as seen', () => work(seen, shareSaid, 'share-seen', { sub: sub.value.trim() }, () => show(0)), { 'data-write': '', hidden: true });
      async function show(to) {
        inSub = sub.value.trim();
        try {
          const r = await route('share-list', { way: 'in', sub: inSub, new: only.querySelector('input').checked ? '1' : '', page: to, size: pageSize }); if (!r.on) return off_();
          tabsOf.buttons.in.textContent = r.new ? `From others (${count(r.new)} new)` : 'From others'; seen.hidden = !r.new || !writes(); turn.show(r);
          const fresh = new Set(r.rows.filter((_, i) => r.fresh[i]));
          grid.replaceChildren(r.rows.length ? table([...r.headers, ''], r.rows.map(x => { const y = [...x, fresh.has(x) ? 'New' : '']; y[7] = window.person(y[7]); return y; }), { ...doc360, widths: { From: 72, For: 72, 'Open lines': 84, '': 56 } }) : node('p', { class: 'sub', text: 'Nobody shared a tag for a document that is open in your subnominals.' }));
        } catch (e) { shareSaid.textContent = e.message; }
      }
      sub.onchange = only.querySelector('input').onchange = () => show(0); void show(0);
      return [node('div', { class: 'forms' }, field('Subnominal', sub), only), node('div', { class: 'pager' }, seen, turn.box), grid];
    },
    out() {
      const grid = node('div'), turn = pager(show), marks = new Set(), back = button('Take the ticked back', () => work(back, shareSaid, 'share-back', { rows: JSON.stringify([...marks].map(x => x.split('|'))) }, d => { marks.clear(); shareSaid.textContent = `${some(d.removed, 'tag', 'tags')} taken back.`; void show(0); }), { 'data-write': '', disabled: true, hidden: !writes() });
      async function show(to) {
        try {
          const r = await route('share-list', { way: 'out', page: to, size: pageSize }); if (!r.on) return off_(); turn.show(r);
          const pick = row => { const key = `${row[1]}|${row[0]}`, x = node('input', { type: 'checkbox', class: 'pick', 'aria-label': `Tick the tag of ${row[0]}` }); x.checked = marks.has(key); x.onchange = () => { x.checked ? marks.add(key) : marks.delete(key); back.disabled = !marks.size; }; return x; };
          grid.replaceChildren(r.rows.length ? table(r.headers, r.rows.map(x => [...x.slice(0, 6), window.person(x[6])]), { ...doc360, ...(writes() ? { pick, pickOn: 'Document' } : {}), widths: { From: 72, Entry: 80 } }) : node('p', { class: 'sub', text: 'Your subnominals share no tag yet.' }));
        } catch (e) { shareSaid.textContent = e.message; }
      }
      void show(0); return [node('div', { class: 'pager' }, back, turn.box), grid];
    },
    share() {
      const what = options(node('select', { name: 'what' }), WHAT), own = input('text', { maxlength: '300', placeholder: 'e.g. Entry taken in December' }), ownField = field('Tag', own), plan = node('div'), status = line();
      const f = el('pool-filter').elements, sub = input('sub', { list: 'sub-codes', placeholder: 'M164', value: f.sub.value.trim() }), remark = node('select', { name: 'remark' }), doc = input('doc', { maxlength: '150', placeholder: 'Whole number, or part with %' });
      route('accounts-lists', {}).then(r => options(remark, [['', 'All final remarks'], ['(Blank)', 'Without a final remark'], ...r.remarks.map(t => [t, t])], chosen ? '' : f.remark.value.startsWith('REVIEW:') ? '' : f.remark.value), () => {});
      const shape = () => { ownField.hidden = what.value !== 'text'; plan.replaceChildren(); }; what.onchange = shape;
      const which = () => chosen ? { uids: chosen.join(',') } : { filter: JSON.stringify({ sub: sub.value.trim(), remark: remark.value, doc: doc.value.trim() }) }, q = () => ({ ...which(), what: what.value, text: own.value.trim() });
      const look_ = button('Check', () => work(look_, status, 'share-look', q(), r => {
        const yes = button(`Share ${some(r.documents, 'tag')}`, () => work([yes, look_], status, 'share-save', { ...q(), proof: r.proof }, d => { chosen = null; tab = 'out'; tabsOf.open('out'); shareSaid.textContent = `${some(d.documents, 'tag')} shared with ${d.subs.join(', ')}.`; }), { class: 'primary', disabled: !r.documents, 'data-write': '' });
        plan.replaceChildren(node('p', { text: r.documents ? `${some(r.documents, 'document is', 'documents are')} open in ${r.subs.join(', ')} too: they would see the tag.${r.same ? ` ${some(r.same, 'has', 'have')} this tag already.` : ''}` : 'There is nothing to share.' }), ...(r.left.length ? [node('ul', { class: 'd360-facts' }, ...r.left.map(([why, n]) => node('li', { text: `${some(n, 'document')} left out: ${why}.` })))] : []), node('div', { class: 'pager' }, yes),
          ...(r.rows.length ? [table(r.headers, r.rows, { ...doc360, widths: { Subnominal: 98 } })] : []));
      }), { class: 'primary' });
      shape();
      return [node('section', { class: 'panel', 'data-write': '' }, node('h2', { text: 'Share a tag' }), chosen ? node('p', {}, node('strong', { text: `${some(chosen.length, 'line')} ticked in the Exception Pool. ` }), button('Choose by a filter instead', () => { chosen = null; tabsOf.open('share'); })) : node('div', { class: 'forms' }, field('Lines of the subnominal', sub), field('With the final remark', remark), field('Document', doc)),
        node('div', { class: 'forms' }, field('What the others see', what), ownField, look_), status, plan)];
    },
  };
  const off_ = () => { shareView.replaceChildren(node('p', { class: 'sub', text: 'Sharing tags is switched off. An administrator can switch it on under Accounts & final remarks > Options.' })); };
  const tabsOf = tabs([['in', 'From others'], ['out', 'Shared by us'], ['share', 'Share a tag']], key => { tab = key; shareSaid.textContent = ''; shareView.replaceChildren(...views[key]()); });
  tabsOf.buttons.share.dataset.write = ''; share.append(tabsOf.bar, shareSaid, shareView);
  window.shareLines = uids => { chosen = uids; tab = 'share'; navigate('pool-share'); };
  window.openShared = sub => { inSub = sub; tab = 'in'; navigate('pool-share'); };

  /* ---- 4. Computations: final remarks from the next month tag ---- */
  const autoSaid = line(), autoState = node('p', { class: 'sub' }), autoView = node('div'), autoGo = button('Check the ticked subnominals', () => {
    const subs = window.computeTicked(); if (!subs.length) { autoSaid.textContent = 'Tick at least one subnominal above.'; return; }
    autoView.replaceChildren(); return work(autoGo, autoSaid, 'auto-remarks-look', { subs: subs.join(',') }, r => drawAuto(r, subs));
  });
  function drawAuto(r, subs) {
    const go_ = button(r.lines ? `Change ${some(r.lines, 'final remark')}` : 'Nothing to change', () => work([go_, autoGo], autoSaid, 'auto-remarks-save', { subs: subs.join(','), proof: r.proof }, d => { autoView.replaceChildren(); autoSaid.textContent = `${some(d.lines, 'final remark')} changed: ${count(d.under)} to Under review, ${count(d.sales)} to Sales-Invoice and ${count(d.refunds)} to Refunds-Credit note accounted in subsequent month.`; }), { class: 'primary', disabled: !r.lines, 'data-write': '' });
    autoView.replaceChildren(table(r.headers, r.rows, { primary: r.headers }), node('div', { class: 'pager' }, go_), ...(r.shown.length ? [node('details', { open: r.shown.length < 30 }, node('summary', { text: `Lines (${r.lines > r.shown.length ? 'first ' : ''}${count(r.shown.length)})` }), table(r.line_headers, r.shown, { ...doc360, primary: ['Line ID', 'Subnominal', 'Period', 'Document', 'Sale / Refund', 'AED', 'Final remark now', 'Final remark after'] }))] : []));
  }
  el('compute-box').append(node('section', { class: 'panel', 'data-part': 'pool.auto', 'data-write': '' }, node('div', { class: 'dash-head' }, node('h2', { text: 'Final remarks from the next month tag' })), autoState, node('div', { class: 'pager' }, autoGo), autoSaid, autoView));

  const auto = el('compute-box').lastElementChild, forWho = () => { auto.hidden = !writes() || !window.may('pool.auto'); box.hidden = !writes() || !window.may('manual.suggest'); tabsOf.buttons.share.hidden = !writes(); if (!writes() && tab === 'share') tab = 'in'; };
  document.addEventListener('rights', forWho);
  const shell = window.shellOpen, tools = window.toolOpen;
  window.shellOpen = id => {
    shell(id); forWho();
    if (id === 'manual') void window.manualAgain();
    if (id === 'manual') route('manual-tolerance', {}).then(r => { tol.title = `At most AED ${amount(r.maximum)}, set by an administrator`; }, () => {});
    if (id === 'compute') route('accounts-lists', {}).then(r => { autoState.textContent = 'Lines that say they are accounted in the subsequent month without a next month tag become Under review; lines of the current month with the tag, whose document has no open line in an earlier month, get the remark for a Sales-Invoice or a Refunds-Credit note. ' + (r.switches['auto-remarks'] ? 'It is switched on: it runs by itself after every next month tagging.' : 'It is switched off, so it runs only from here. An administrator can switch it on under Accounts & final remarks > Options.'); }, () => {});
  };
  window.toolOpen = id => { tools(id); if (id === 'pool-share') { shareView.replaceChildren(); tabsOf.open(tab); } };
})();
