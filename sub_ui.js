/* Opening & Subnominals: where a subnominal takes part (sides.py, the switches), and deleting it or a part of what the app has on it so that
   it can be started again (erase.py). appearance.py adds this file after reco_ui.js. */
(function () {
  'use strict';
  const { node, count, some } = window.ui;
  const { button, line, field, input, work } = window.kit;
  const admin = () => window.rights?.level === 'admin', size = n => n == null ? '' : n < 1e4 ? `${count(n)} bytes` : n < 1e6 ? `${(n / 1e3).toFixed(0)} KB` : `${(n / 1e6).toFixed(1)} MB`;

  /* ---- 1. the switches ---- */
  const switchBox = el('switch-box'), switchSaid = line(); let turn = 0;
  async function switches() {
    const mine = ++turn; let r; try { r = await route('sub-parts', {}); } catch (e) { return; } if (mine !== turn) return;
    const can = admin() && !document.documentElement.dataset.year; switchBox.hidden = !r.rows.length; if (!r.rows.length) return;
    const set = (subs, part, on, box) => work(null, switchSaid, 'sub-parts-save', { subs: subs.join(','), part, on: on ? '1' : '0' }, async text => { switchSaid.textContent = text; await switches(); }).then(() => { if (box && box.checked !== on) void switches(); });
    const tick = (label, on, act, some_) => { const x = node('input', { type: 'checkbox', autocomplete: 'off', 'aria-label': label, disabled: !can, onchange: () => { const to = x.checked; x.disabled = true; void act(to, x); } }); x.checked = on; x.indeterminate = !!some_; return x; };
    switchBox.replaceChildren(node('h2', { text: 'Where a subnominal takes part' }), node('p', { text: 'Take the tick away to leave a subnominal out there. Nothing is deleted: its files, lines and months go on as before, and it is back as soon as the tick is.' + (can ? '' : ' Only an administrator can change it.') }),
      node('div', { class: 'table-wrap lookup-wrap form-wrap', tabindex: '0', role: 'region', 'aria-label': 'Where each subnominal takes part' }, node('table', { class: 'keep part-ticks' },
        node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: 'Subnominal' }), ...r.parts.map(([k, name]) => { const out = r.rows.filter(x => x.off[k]).length; return node('th', { scope: 'col', class: 'tick' }, node('span', { text: name + ' ' }), r.rows.length > 1 ? tick(`${name} for every subnominal`, !out, to => set(r.rows.map(x => x.sub), k, to), out && out < r.rows.length) : null); }))),
        node('tbody', {}, ...r.rows.map(x => node('tr', {}, node('th', { scope: 'row' }, x.sub, x.side === 'credit' ? node('small', { text: ' credit' }) : null), ...r.parts.map(([k, name]) => node('td', { class: 'tick', title: x.off[k] ? `Switched off by ${x.off[k]}` : null }, tick(`${name} for ${x.sub}`, !x.off[k], (to, box) => set([x.sub], k, to, box))))))))), switchSaid);
  }

  /* ---- 2. deleting ---- */
  const eraseBox = el('erase-box');
  const WAYS = [['restart', 'Start it again', 'Its opening, both pools, months, entries and drafts go. Its uploaded files and OF balances stay, so the months can be generated again after a new opening.', 'pools'],
    ['all', 'Delete it completely', 'All that goes with Start it again, and its OF balances, saved reports, name and link, and the uploaded files that are for it alone.', 'pools,balances,files,reports,self'],
    ['offsets', 'Only the Offset Pool', 'Completed reconciliations with their lines. The open lines and the months stay.', 'offsets'],
    ['files', 'Only its uploaded files', 'Files with lines of this subnominal only, with the copies kept for downloading.', 'files'],
    ['some', 'Choose the parts', 'Tick one by one what goes.', '']];
  const PARTS = [['pools', 'Exception Pool, Offset Pool, opening and months'], ['offsets', 'Only the Offset Pool'], ['drafts', 'Drafts of Generate Exceptions'], ['values', 'Computed values'], ['balances', 'OF balances'], ['files', 'Uploaded files for it alone'], ['reports', 'Saved reports for it alone'], ['self', 'Its name, link and switches']];
  const sub = input('sub', { required: true, list: 'sub-codes', placeholder: 'e.g. M164', autocomplete: 'off' }), told = line(), found = node('div'), old = node('div');
  const ways = node('div', { class: 'erase-ways', role: 'radiogroup', 'aria-label': 'What is deleted' }, ...WAYS.map(([k, name, text], i) => { const x = node('input', { type: 'radio', name: 'way', value: k, onchange: () => { ticks.hidden = k !== 'some'; found.replaceChildren(); } }); x.checked = !i; return node('label', {}, x, node('span', {}, node('strong', { text: name }), node('small', { text }))); }));
  const ticks = node('div', { class: 'card-ticks', hidden: true }, node('div', {}, ...PARTS.map(([k, name]) => node('label', { class: 'inline-switch' }, node('input', { type: 'checkbox', name: 'part', value: k, autocomplete: 'off', onchange: () => found.replaceChildren() }), node('span', { text: name })))));
  const look = button('Check what would be deleted', () => check());
  const form = node('form', { onsubmit: ev => { ev.preventDefault(); void check(); } }, node('div', { class: 'forms' }, field('Subnominal', sub)), ways, ticks, node('div', { class: 'pager' }, look));
  sub.oninput = () => found.replaceChildren();
  const what = () => { const k = form.querySelector('[name=way]:checked').value; return k === 'some' ? [...ticks.querySelectorAll(':checked')].map(x => x.value).join(',') : WAYS.find(w => w[0] === k)[3]; };
  async function check() {
    if (!form.reportValidity()) return; found.replaceChildren();
    await work(look, told, 'erase-look', { sub: sub.value, what: what() }, r => {
      const why = input('reason', { required: true, maxlength: '500' }), typed = input('confirm', { required: true, autocomplete: 'off', placeholder: r.sub }), said = line(), go = node('button', { class: 'danger', text: `Delete for ${r.sub}` });
      const backup = button('Save a backup first', () => work(backup, said, 'workspace-backup', {}, x => { said.textContent = typeof x === 'string' ? `Saved ${x}.` : 'The backup is saved.'; }), { 'data-part': 'files.save' });
      const sure = node('form', { onsubmit: ev => { ev.preventDefault(); void work([go, look, backup], said, 'erase-apply', { sub: r.sub, what: r.what.join(','), proof: r.proof, reason: why.value, confirm: typed.value }, x => { found.replaceChildren(node('p', { class: 'result-line', text: x.text + (x.freed ? ` ${size(x.freed)} of space given back.` : '') })); sub.value = ''; void past(); void switches(); }); } },
        node('div', { class: 'forms' }, field('Reason', why), field(`Type ${r.sub} to confirm`, typed)), node('div', { class: 'pager' }, go, backup), said);
      found.replaceChildren(node('h3', { text: `What goes for ${r.sub}` }), r.rows.length ? table(r.rows.some(x => x[2]) ? r.headers : r.headers.slice(0, 2), r.rows.map(x => [x[0], count(x[1]), ...(r.rows.some(y => y[2]) ? [size(x[2])] : [])])) : node('p', { class: 'sub', text: r.known ? 'Nothing of this is there.' : `${r.sub} is not registered, and nothing of this is there.` }),
        r.stay.length ? node('div', {}, node('h3', { text: 'What stays' }), node('ul', { class: 'sub' }, ...r.stay.map(text => node('li', { text })))) : '', r.rows.length || r.what.includes('self') ? node('div', {}, node('p', {}, node('strong', { text: 'This cannot be undone. Only a backup brings it back.' })), sure) : '');
    });
  }
  async function past() {
    try { const r = await route('erase-history', {}); old.replaceChildren(...(r.rows.length ? [node('details', { class: 'run-part' }, node('summary', { text: `Deleted before (${count(r.rows.length)})` }), table(r.headers, r.rows))] : [])); } catch (e) { old.replaceChildren(); }
  }
  eraseBox.append(node('h2', { text: 'Delete a subnominal, or start it again' }), node('p', { text: 'What goes is shown first. Only what belongs to this subnominal alone is deleted, also on the shared folder, so that it takes no space there any more.' }), form, told, found, old);
  function open() { void switches(); eraseBox.hidden = !admin() || !!document.documentElement.dataset.year; if (!eraseBox.hidden) void past(); }
  const shell = window.shellOpen; window.shellOpen = id => { shell(id); if (id === 'admin') open(); };
  document.addEventListener('rights', () => { if (!el('page-admin').hidden) open(); });
})();
