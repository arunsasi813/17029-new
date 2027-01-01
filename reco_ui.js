/* Reconciliation: what is ready, and the figures that are confirmed before anything is offset or an Exchange Impact line is posted
   (reco_check.py). It stands on the screen Reconciliation, for a run and for the approval of proposals, and on Manual Reco.
   appearance.py adds this file after run_ui.js. */
(function () {
  'use strict';
  const { node, count, some } = window.ui;
  const { button, line, work } = window.kit;
  const form = el('reco-form'), readyBox = el('reco-ready'), checkBox = el('reco-check'), root = document.documentElement;
  const doc360 = { onDoc: x => window.open360(x) }, zero = v => !Number(v);

  /* ---- the figures ---- */
  const tile = (name, value, note, tone) => node('div', { class: 'tile', 'data-tone': tone || null }, node('span', { text: name }), node('b', { text: value }), node('small', { text: note }));
  function figures(r) {
    const d = r.done, posts = !zero(r.impact), lines = some(d.lines, 'line');
    return node('div', { class: 'tiles small reco-tiles' }, tile('Documents', count(d.documents), lines), tile('Debit AED', amount(d.debit), 'positive lines'), tile('Credit AED', amount(d.credit), 'negative lines'),
      tile('Difference AED', amount(d.difference), d.off ? `${some(d.off, 'document')} with a difference` : 'every document nets to 0.00', zero(d.difference) && !d.off ? 'good' : 'wait'),
      tile('Exchange Impact AED', amount(r.impact), posts ? 'one line is posted' : zero(r.without) ? 'nothing is posted' : `AED ${amount(r.without)} is recorded without a line`, posts ? 'wait' : null),
      tile('Open AED after', amount(r.after[1]), `${amount(r.before[1])} before; ${count(r.after[0])} of ${some(r.before[0], 'line')} stay open`));
  }
  const save = (r, told) => { const b = button('Download the details (.xlsx)', () => work(b, told, 'reco-check-export', { proof: r.proof }, x => { told.textContent = `Saved ${x.name}.`; }), { 'data-part': 'files.save' }); return b; };
  const listed = r => r.shown.length ? node('details', { class: 'run-part' }, node('summary', { text: `Documents, the largest differences first (${r.shown.length >= 100 ? 'first 100' : count(r.shown.length)})` }), table(r.group_headers, r.shown, doc360)) : null;

  /* ---- a run ---- */
  function show(r) {
    const told = line(), d = r.done, later = r.later, pairs = r.basis === 'conjunction', q = { sub: r.sub, tolerance: r.tolerance, mode: r.mode, basis: r.basis, ...(r.steps ? { steps: JSON.stringify(r.steps) } : { at_once: r.at_once, ...(r.others ? { others: '1' } : {}) }), proof: r.proof };
    const does = [d.documents ? `Offset ${some(d.documents, 'document')}` + (zero(r.impact) ? '' : ` and post AED ${amount(r.impact)}`) : '', later ? `${d.documents ? 'make' : 'Make'} ${some(later.documents, 'proposal')}` : ''].filter(Boolean).join(', ');
    const go = does || r.entries ? button(does || 'Clear the entries', () => work([go, drop], told, r.steps ? 'reco-steps-run' : 'reco-generate', q, async x => { close(); await (r.steps ? window.stepsDone(x) : window.recoDone(x, pairs)); }), { class: 'primary' }) : null, drop = button(go ? 'Cancel' : 'Close', close);
    checkBox.replaceChildren(node('section', { class: 'panel', 'aria-label': 'What would be reconciled' }, node('h2', { text: `${r.sub}: ${go ? 'confirm the reconciliation' : 'nothing to reconcile'}` }),
      node('p', { class: 'sub', text: go ? 'Nothing is offset yet, and no line is posted. This is what the run would do now.' : 'No open document agrees with these choices. The table says why they stay open.' }),
      r.entries ? node('p', { text: `First ${some(r.entries, 'entry is', 'entries are')} cleared against the posting found in OF: ${some(r.entry_docs, 'document')} (${r.entry_codes}). The figures below are without them.` }) : null,
      d.documents ? figures(r) : null, r.by.length ? table(r.headers, r.by) : null,
      later ? node('p', { text: `${some(later.documents, 'match', 'matches')} with ${some(later.lines, 'line')}, difference AED ${amount(later.difference)}, ${later.documents === 1 ? 'becomes a proposal that waits' : 'become proposals that wait'} for your approval.` }) : null,
      node('div', { class: 'pager' }, go, r.by.length || r.why.length ? save(r, told) : null, drop), told, listed(r),
      r.why.length || r.held[0] ? node('details', { class: 'run-part', open: !go }, node('summary', { text: 'What stays open, and why' }), r.why.length ? table(r.why_headers, r.why) : null, r.held[0] ? node('p', { class: 'sub', text: `${some(r.held[0], 'document')} with ${some(r.held[1], 'line')} ${r.held[0] === 1 ? 'is' : 'are'} in an entry that waits for its posting in OF. ${r.held[0] === 1 ? 'It is' : 'They are'} cleared from the entry.` }) : null) : null));
    checkBox.scrollIntoView({ block: 'nearest' }); go?.focus({ preventScroll: true });
  }
  function close() { checkBox.replaceChildren(); window.stepsTook?.(null); }
  window.recoCheckDrawn = r => show(r);

  /* ---- approving proposals: choosing the treatment shows the figures, and then they can be accepted ---- */
  const approve = node('div', { id: 'reco-approve-box' }); let approved = '';
  el('reco-review').querySelector('.actions').before(approve);
  const accept = el('reco-review').querySelector('[type=submit]');
  async function approval(f) {
    const asked = window.recoAsked(), mode = f.elements.mode.value, key = JSON.stringify([asked, mode]), told = line(); approved = ''; accept.disabled = true; approve.replaceChildren(told);
    if (!asked || !mode) return;
    await work(null, told, 'reco-approve-check', { ...asked, mode }, r => { if (JSON.stringify([window.recoAsked(), f.elements.mode.value]) !== key) return; approved = key; accept.disabled = false; approve.replaceChildren(figures(r), node('div', { class: 'pager' }, save(r, told)), told, listed(r) || ''); });
  }
  function leave() { approved = ''; accept.disabled = true; approve.replaceChildren(); }

  /* ---- Manual Reco: the same figures below the preview ---- */
  const manualBox = node('div', { id: 'manual-check' }); el('manual-status').after(manualBox); let asking = 0;
  async function manual(q) { const mine = ++asking, told = line(); manualBox.replaceChildren(told); await work(null, told, 'manual-check', { ...q, ids: JSON.stringify(q.ids) }, r => { if (mine !== asking) return; manualBox.replaceChildren(figures({ ...r, impact: '0.00', without: '0.00' }), node('div', { class: 'pager' }, save(r, told)), told); if (!zero(r.done.difference)) manualBox.querySelectorAll('.tile')[4].querySelector('small').textContent = 'the difference waits in the manual reco impact pool'; }); }

  /* ---- what is ready, by subnominal ---- */
  let turn = 0;
  async function ready() {
    const mine = ++turn; let r; try { r = await route('reco-ready', {}); } catch (e) { return; } if (mine !== turn) return;
    const go = x => { form.elements.sub.value = x.sub; form.elements.sub.dispatchEvent(new Event('change', { bubbles: true })); form.elements.basis.value = 'document'; form.elements.basis.dispatchEvent(new Event('change')); if (x.others) form.elements.others.checked = true; if (!form.elements.mode.value) form.elements.mode.value = 'exchange'; form.requestSubmit(); };
    const cell = n => n ? count(n) : '–', rows = r.rows.map(x => [x.sub, cell(x.one), cell(x.others), cell(x.pairs), cell(x.waits), cell(x.types), cell(x.held)]), of = new Map(rows.map((y, i) => [y, r.rows[i]]));
    readyBox.replaceChildren(...(rows.length || r.beyond ? [node('details', { class: 'run-part', open: rows.length <= 12 }, node('summary', { text: `Ready to be reconciled: documents that net to 0.00 (${some(r.rows.length, 'subnominal')})` }),
      rows.length ? table(['Subnominal', 'Sale or Refund', 'Among Others', 'With a receivable, for approval', 'Proposals waiting', 'Only by Manual Reco', 'In an entry'], rows, { actionsWidth: 170, actions: y => { const x = of.get(y); return [x.one + x.others + x.pairs ? button('Check', () => go(x)) : null, x.types && window.may('manual.suggest') ? button('Suggest', () => window.suggestFor(x.sub), { title: 'Suggested matches on Manual Reco' }) : null]; } }) : null,
      node('p', { class: 'sub', text: 'Only by Manual Reco: a Sale nets only against a Refund, or a line has no type; Suggested matches there finds them. In an entry: the lines wait for its posting in OF.'  }), r.beyond ? node('div', { class: 'pager' }, button(`${some(r.beyond, 'more document', 'more documents')} ready in the ${root.dataset.side === 'credit' ? 'Debit' : 'Credit'} tab`, () => window.openTab(root.dataset.side === 'credit' ? 'debit' : 'credit', { page: 'reco' }))) : null)] : []));
  }
  const shell = window.shellOpen; window.shellOpen = id => { shell(id); if (id === 'reco') void ready(); };
  window.recoCheck = { show, close, ready, approval, leave, manual, leaveManual() { asking++; manualBox.replaceChildren(); }, approved: f => approved === JSON.stringify([window.recoAsked(), f.elements.mode.value]) };
  leave();
})();
