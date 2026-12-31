/* A line without a document in Document 360: for Exchange Impact the reconciliations, the released month or the reopened case behind it (origin.py).
   appearance.py adds this file after layout_ui.js. */
(function () {
  'use strict';
  const { node, count, some } = window.ui;
  const { button, line, work, saved, doc360 } = window.kit;
  const STATES = { open: 'Open', pending: 'Waiting', offset: 'Offset' }, GROUP = ['Reconciliation ID', 'Subnominal', 'Offset on', 'Document', 'Lines', 'Difference AED', 'Exchange Impact AED', 'By', 'Reason'], LINE = ['Reconciliation ID', 'Line ID', 'Subnominal', 'Period', 'Document', 'Branch', 'Accounted AED', 'Final remarks'];
  const word = (x, one, more) => `${count(x.total)} ${x.total === 1 ? one : more}`;
  /* The page of a line, in place of the answer for a document. */
  window.lineOrigin = x => {
    const said = line(), links = { 'Reconciliation ID': v => window.openCase(v) }, xlsx = button('Excel report', () => work(xlsx, said, 'line-origin-export', { uid: x.uid }, saved(said)), { 'data-part': 'doc360.export files.save' });
    const rest = t => t.total > t.rows.length ? node('p', { class: 'sub', text: `The first ${count(t.rows.length)} are shown. The Excel report holds all of them.` }) : null;
    const groups = t => table(t.headers, t.rows, { ...doc360, primary: t.rows.some(r => r[9]) ? [...GROUP, 'Reopened'] : GROUP, links, cells: { Document: v => / documents$/.test(v) || !v ? document.createTextNode(v) : button(v, () => window.open360(v), { class: 'line-link', title: 'Open Document 360' }) } }), lines = t => table(t.headers, t.rows, { ...doc360, primary: LINE, links, onID: v => window.open360(v) });
    const cleared = x.cleared;
    return [node('section', { class: 'panel d360-head' }, node('div', { class: 'd360-title' }, node('div', {}, node('h2', { text: `${x.branch || 'Line'} ${x.uid}` }), node('p', { class: 'sub', text: [x.sub, x.period, `AED ${amount(x.aed)}`, x.date && `OF GL Date ${x.date}`, STATES[x.state] || x.state].filter(Boolean).join(' · ') })),
      node('div', { class: 'pager' }, button('Who did what', () => window.lineHistory(x.uid)), x.state === 'offset' ? null : button('Comments and notes', () => { navigate('pool-notes'); loadAnnotation(x.uid); }, { 'data-part': 'pool.notes' }), xlsx)), said,
      node('ul', { class: 'd360-facts' }, ...[x.words || (x.impact ? 'Nothing is recorded about where this line comes from.' : `A line without a document, from ${x.source || 'the pool'}.`), x.part && `It is a part of the split line ${x.part}.`, cleared ? `Cleared in reconciliation ${cleared.code}.` : '', x.inv && `Invoice ${x.inv}.`, ...x.texts.map(([k, v]) => `${k}: ${v}`)].filter(Boolean).map(t => node('li', { text: t })))),
    x.groups.total ? node('section', { class: 'panel' }, node('h2', { text: `Where it comes from: ${word(x.groups, 'reconciliation', 'reconciliations')}` }), node('p', { class: 'sub', text: `Together an Exchange Impact of AED ${amount(x.total)}. Click a Reconciliation ID to open it in the Offset Pool, or a document to see everything about it.` }), groups(x.groups), rest(x.groups)) : null,
    x.lines.total ? node('section', { class: 'panel' }, node('h2', { text: `The lines that were offset (${count(x.lines.total)})` }), lines(x.lines), rest(x.lines)) : null,
    x.months.total ? node('section', { class: 'panel' }, node('h2', { text: `Where it comes from: ${word(x.months, 'released month', 'released months')}` }), table(x.months.headers, x.months.rows, { primary: x.months.headers })) : null,
    cleared?.groups.total ? node('section', { class: 'panel' }, node('h2', { text: `Cleared in ${cleared.code}` }), groups(cleared.groups), node('h3', { text: `With these lines (${count(cleared.lines.total)})` }), lines(cleared.lines), rest(cleared.lines)) : null].filter(Boolean);
  };
})();
