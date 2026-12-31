/* Limits by the number of lines, and the cases above a limit that an administrator allows (limits.py): the steps and the cases on the screen Limits,
   the question from Manual Reco and from the months of a draft, and what waits under To do. appearance.py adds this file after invoice_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, work, ask, doc360 } = window.kit;
  const admin = () => window.rights?.level === 'admin' && !document.documentElement.dataset.year;

  /* ---- the steps, below each of the two limits ---- */
  const PLACE = { manual: ['tolerance-panel', 'The maximum above counts for any number of lines. A step allows more from a number of lines on.'], release: ['gap-limit-panel', 'The largest difference above counts for any month. A step allows more for a month with many lines.'] }, boxes = {};
  for (const [kind, [panel, text]] of Object.entries(PLACE)) {
    const box = boxes[kind] = { rows: node('tbody'), said: line(), reason: input('reason', { required: true, maxlength: '500' }), history: node('div') };
    const add = (n = '', v = '') => box.rows.append(node('tr', {}, node('td', {}, input('n', { value: n, inputmode: 'numeric', placeholder: 'e.g. 50', 'aria-label': 'From this number of lines' })), node('td', { class: 'amount' }, input('v', { value: v, inputmode: 'decimal', placeholder: 'e.g. 5.00', 'aria-label': 'Largest difference AED' })), node('td', {}, button('×', e => e.currentTarget.closest('tr').remove(), { class: 'close-x', 'aria-label': 'Remove this step' }))));
    box.draw = r => { box.rows.replaceChildren(); for (const [n, v] of r.steps) add(String(n), v); if (!r.steps.length) add(); box.history.replaceChildren(r.history.length ? node('details', {}, node('summary', { text: 'Change history of the steps' }), table(['Steps', 'Account', 'When (UTC)', 'Reason'], r.history)) : ''); };
    const go = node('button', { class: 'primary', text: 'Save the steps' });
    const form = node('form', { 'data-write': '', onsubmit: e => { e.preventDefault(); const steps = [...box.rows.rows].map(tr => [...tr.querySelectorAll('input')].map(x => x.value.trim())); work(go, box.said, 'limit-steps-save', { kind, steps: JSON.stringify(steps), reason: box.reason.value }, r => { box.reason.value = ''; for (const k in boxes) boxes[k].draw(r[k]); box.said.textContent = 'Saved. The steps count from now on.'; }); } },
      node('h3', { text: 'By the number of lines' }), node('p', { class: 'sub', text }), node('table', { class: 'keep step-table' }, node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'From lines' }), node('th', { scope: 'col', class: 'amount', text: 'Largest difference AED' }), node('th'))), box.rows),
      node('div', { class: 'forms' }, button('Add a step', () => { add(); box.rows.lastElementChild.querySelector('input').focus(); }), field('Reason', box.reason), go), box.said, box.history);
    el(panel).append(form);
  }

  /* ---- the cases ---- */
  const said = line(), list = node('div'), view = node('div'), cases = node('div', { class: 'close-panel', id: 'limit-cases' }, node('h2', { text: 'Cases above a limit' }), node('p', { text: 'Who meets a difference above the limit can ask for this one case. Allowed is exactly that selection of lines, or that month of that draft, with that difference, and only once.' }), list, said, view);
  el('tolerance-panel').before(cases);
  const decide = (r, yes) => ask(yes ? `Allow case ${r[0]}` : `Refuse case ${r[0]}`, `${r[1]} of ${r[2]}${r[3] ? ', ' + month(r[3]) : ''}: ${some(r[4], 'line')}, difference AED ${amount(r[5])}, limit AED ${amount(r[6])}. ${window.person(r[8])}: ${r[7]}`, [field('Answer', input('answer', { required: true, maxlength: '500', placeholder: yes ? 'e.g. agreed with the airline' : 'What to do instead' }))], yes ? 'Allow this case' : 'Refuse it', q => ['limit-decide', { case: r[0], yes: yes ? '1' : '0', answer: q.answer }, () => { said.textContent = yes ? `Case ${r[0]} is allowed.` : `Case ${r[0]} is refused.`; return draw(); }], !yes);
  async function show(id) {
    const r = await route('limit-lines', { case: id }).catch(e => { said.textContent = e.message; }); if (!r) return;
    view.replaceChildren(node('section', { class: 'panel' }, node('h3', { text: `Lines of case ${id}` }), r.ids.length ? table(r.headers, r.rows, doc360) : node('p', { text: `The whole month ${month(r.period)} of ${r.sub} in its draft.` }), node('div', { class: 'pager' }, button('Close', () => view.replaceChildren()))));
  }
  async function draw() {
    try {
      const r = await route('limit-cases', {}); view.replaceChildren();
      list.replaceChildren(r.rows.length ? table(r.headers, r.rows.map(x => x.map((v, i) => [8, 11].includes(i) && v ? window.person(v) : i === 9 && v ? when(v) : i === 3 && v ? month(v) : v)), { primary: ['Case', 'For', 'Subnominal', 'Lines', 'Difference AED', 'Limit AED', 'Asked by', 'State'], actionsWidth: 260, actions: row => {
        const i = r.rows.findIndex(x => x[0] === row[0]), x = r.rows[i], state = r.states[i];
        return [button('Lines', () => show(x[0])), state === 'waiting' && admin() ? button('Allow', () => decide(x, true), { class: 'primary' }) : null, state === 'waiting' && admin() ? button('Refuse', () => decide(x, false)) : null, state !== 'used' && state !== 'closed' && (admin() || r.mine[i]) ? button('Put away', e => work(e.currentTarget, said, 'limit-withdraw', { case: x[0] }, draw)) : null].filter(Boolean);
      } }) : node('p', { class: 'sub', text: 'No case was asked for yet.' }));
    } catch (e) { said.textContent = e.message; }
  }
  const before = window.shellOpen; window.shellOpen = (id, ...more) => { before?.(id, ...more); if (id === 'limits') { void draw(); route('limit-steps', {}).then(r => { for (const k in boxes) boxes[k].draw(r[k]); }, e => { said.textContent = e.message; }); } };

  /* ---- asking for a case. q: what limits.ask() takes; done: called when it is allowed at once ---- */
  window.limitAsk = (q, x, box, done) => {
    const text = `The difference of AED ${amount(x.net)} is above the limit of AED ${amount(x.maximum)} for ${some(x.count, 'line')}.`, go = button(admin() ? 'Allow this case' : 'Ask an administrator', () => ask(admin() ? 'Allow this case' : 'Ask an administrator to allow this case', `${text} ${admin() ? 'You can allow it once, with a reason that stays with it.' : 'Administrators see it under To do. Once it is allowed you can go on with exactly this.'}`, [field('Reason', input('reason', { required: true, maxlength: '500' }))], admin() ? 'Allow it' : 'Send the question', v => ['limit-ask', { ...q, reason: v.reason }, r => {
      if (r.state === 'approved') { box.textContent = `Case ${r.case} is allowed.`; return done?.(r); } box.textContent = `Case ${r.case} waits for an administrator. You find the answer under To do.`;
    }]));
    box.replaceChildren(text + ' ', go);
  };
  /* An allowed case of Manual Reco: its lines are selected again. */
  async function goOn(id) {
    const r = await route('limit-lines', { case: id }).catch(e => { window.toast?.(e.message); }); if (!r) return;
    if (r.kind === 'release') return navigate('append'); if (!r.open) { window.toast?.('Some lines of this case are no longer open. Put the case away and select the lines again.'); return navigate('limits'); }
    window.manualShow(r.sub, {}); await window.manualPick(r.ids, r.aed);
  }

  /* ---- what waits (To do) ---- */
  const others = window.homeTodo;
  window.homeTodo = r => {
    others(r); const t = r.limits, ul = el('home-todo').querySelector('ul.todo'); if (!t || !ul) return;
    const what = x => x[1] === 'release' ? `${month(x[3])} of ${x[2]}` : `${some(x[4], 'line')} of ${x[2]}`, add = (tone, text, label, run) => ul.prepend(node('li', { 'data-tone': tone }, node('span', { text }), ...[].concat(label).map((l, i) => button(l, [].concat(run)[i]))));
    for (const x of t.refused) add('bad', `Case ${x[0]} is refused: ${what(x)}, difference AED ${amount(x[5])}. ${x[7]}`, 'Put away', e => work(e.currentTarget, line(), 'limit-withdraw', { case: x[0] }, () => window.shellOpen('todo')));
    for (const x of t.approved) add('good', `Case ${x[0]} is allowed: ${what(x)}, difference AED ${amount(x[5])}.`, 'Go on', () => goOn(x[0]));
    if (t.decide.length) add('bad', t.decide.length === 1 ? `${window.person(t.decide[0][6])} asks to allow a difference of AED ${amount(t.decide[0][5])} above the limit: ${what(t.decide[0])}.` : `${some(t.decide.length, 'case')} above a limit ${t.decide.length === 1 ? 'waits' : 'wait'} for you.`, 'Decide', () => navigate('limits'));
    window.todoCount();
  };
})();
