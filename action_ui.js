/* The Activity Log (actions.py), who made a reconciliation wherever one is opened, and what was done with a line. appearance.py adds this file after
   line_ui.js. */
(function () {
  'use strict';
  const { node, count, some, when } = window.ui;
  const { button, line, field, input, options, work, saved, pager, doc360 } = window.kit;
  const at = v => v ? v.length > 10 ? when(v) : new Date(v + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '', by = v => v ? window.person(v) : 'Not recorded';
  const local = heads => ['When', ...heads.slice(1)];  // shown in the time of this PC
  const area = node('select', { name: 'area' }), who = node('select', { name: 'who' }), said = line(), out = node('div'), turn = pager(n => load(n));
  const form = node('form', { onsubmit: e => { e.preventDefault(); void load(0); } }, node('div', { class: 'filters' }, field('Kind', area), field('Person', who), field('Subnominal', input('sub', { list: 'sub-codes', placeholder: 'All' })), field('ID', input('ref', { placeholder: 'Reconciliation, line, entry …', maxlength: '60' })), field('From', input('first', { type: 'date' })), field('To', input('last', { type: 'date' })), field('Text', input('text', { maxlength: '100', placeholder: 'In what or details' })), node('button', { class: 'primary', text: 'Show' })));
  const save = button('Download to Excel (.xlsx)', () => work(save, said, 'actions-export', formValues(form), saved(said)), { 'data-part': 'files.save' });
  const go = { case: id => window.openCase(id), line: id => window.manualShow ? lineOf(id) : null, entry: id => window.showEntry?.(id), issue: id => window.openIssue?.(id) };
  async function load(n = 0) {
    await work([], said, 'actions', { ...formValues(form), page: n, size: pageSize }, r => {
      if (!area.options.length) { options(area, [['', 'Everything'], ...r.areas]); } const was = who.value; options(who, [['', 'Everyone'], ...r.people.map(p => [p, window.person(p)])], was);
      turn.show(r); const kinds = new Map(r.rows.map((x, i) => [x[4], r.opens[i]])), rows = r.rows.map(x => [at(x[0]), by(x[1]), x[2], x[3], x[4], x[5]]);
      out.replaceChildren(node('p', { class: 'sub', text: `${some(r.total, 'action')}.` }), r.rows.length ? table(local(r.headers), rows, { primary: local(r.headers), widths: { When: 142, Who: 170, Subnominal: 92, ID: 128 }, cells: { ID: v => v && go[kinds.get(v)] ? button(shortID(v), () => go[kinds.get(v)](v), { class: 'line-link', title: v }) : document.createTextNode(v || '') } }) : node('p', { text: 'Nothing was done that fits.' }), turn.box);
    });
  }
  el('log-box').append(form, node('div', { class: 'pager' }, save), said, out);

  /* Everything that was done with a line, in a window. */
  async function lineOf(uid) {
    const r = await route('action-line', { uid }).catch(e => { window.toast?.(e.message); }); if (!r) return;
    const box = node('dialog', { class: 'form-dialog wide-dialog', 'aria-label': 'What was done with the line', onclose: () => box.remove() }, node('div', { class: 'dialog-head' }, node('div', {}, node('h2', { text: `What was done with ${r.uid}` }), node('p', { text: [r.sub, r.doc].filter(Boolean).join(' · ') }))),
      node('div', { class: 'dialog-body' }, r.rows.length ? table(local(r.headers), r.rows.map(x => [at(x[0]), by(x[1]), ...x.slice(2)]), { primary: local(r.headers), cells: { Reconciliation: v => v ? button(v, () => { box.close(); window.openCase(v); }, { class: 'line-link' }) : document.createTextNode('') } }) : node('p', { text: 'Nothing is recorded for this line.' })), node('div', { class: 'dialog-foot' }, button('Close', () => box.close(), { class: 'primary' })));
    document.body.append(box); box.showModal();
  }
  window.lineHistory = lineOf;
  el('line-history').onclick = () => { const uid = el('annotation-lookup').elements.uid.value.trim(); if (uid) void lineOf(uid); };

  /* Who made a reconciliation: below its lines, wherever its code is opened. */
  window.whoDid = async (key, status) => {
    const code = String(key || '').trim(); if (!code) return; status.parentElement.querySelector('.who-did')?.remove();
    try {
      const r = await route('action-case', { code: code.split('/')[0] }); if (!r.by) return;
      const box = node('p', { class: 'who-did' }, node('strong', { text: `Offset by ${by(r.by)}` }), ` on ${at(r.at)}.` + (r.reason ? ` ${r.reason}.` : ''), ...r.back.map(([b, t, n]) => ` Reopened by ${by(b)} on ${at(t)} (${some(n, 'group')}).`));
      status.parentElement.querySelector('.who-did')?.remove(); status.after(box);
    } catch (e) { /* the lines are shown without it */ }
  };
  const before = window.shellOpen; window.shellOpen = (id, ...more) => { before?.(id, ...more); if (id === 'log') void load(0); };
})();
