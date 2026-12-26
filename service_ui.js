/* Maintenance and new versions: the bar under the tabs and the windows everyone sees, and the screen Admin panel > Maintenance and updates.
   What is told comes with every status of the locks panel (event connection); the rules are in service.py. appearance.py adds this file after
   run_ui.js. */
(function () {
  'use strict';
  const { node, count, some, size, when } = window.ui;
  const { button, line, field, input, options, work, ask, check } = window.kit;
  const root = document.documentElement, onPage = () => document.querySelector('.page:not([hidden])')?.id.slice(5) || '';
  let told = null, seen = new Set(), later = false, looking = '';  // looking: the maintenance during which somebody chose to look at the data
  const admin = () => window.rights?.level === 'admin', name = account => account ? window.person(account) : '';
  /* ---- times, as this PC shows them ---- */
  const clock = iso => new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  const dayOf = iso => { const d = new Date(iso), n = new Date(), days = Math.round((new Date(d).setHours(0, 0, 0, 0) - n.setHours(0, 0, 0, 0)) / 864e5); return days === 0 ? 'today' : days === 1 ? 'tomorrow' : d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }); };
  const span = m => `${dayOf(m.start)} ${clock(m.start)} to ${dayOf(m.start) === dayOf(m.until) ? '' : dayOf(m.until) + ' '}${clock(m.until)}`;
  const longFor = min => min < 1 ? 'less than a minute' : min < 60 ? `${Math.round(min)} min` : min < 1440 ? `${Math.floor(min / 60)} h ${Math.round(min % 60)} min`.replace(' 0 min', '') : `${Math.floor(min / 1440)} d ${Math.round(min % 1440 / 60)} h`.replace(' 0 h', '');
  const left = iso => (new Date(iso) - Date.now()) / 6e4, sentence = t => /[.!?]$/.test(t) ? t : t + '.';
  async function saw(key) { seen.add(key); try { await route('service-seen', { key }); } catch (e) { /* it is told once more then */ } }

  /* ---- 1. the bar ---- */
  const bar = node('div', { id: 'notice-bar', role: 'status', 'aria-live': 'polite', hidden: true }); document.querySelector('.topbar').append(bar);
  function drawBar() {
    const m = told?.maintenance, r = told?.release, parts = []; let tone = 'plan', text = '';
    if (m?.changed) { tone = 'stop'; text = m.changed; }
    else if (m?.phase === 'running') {
      tone = m.away || m.leaving ? 'stop' : 'run'; const over = left(m.until);
      text = `Maintenance is running, planned until ${clock(m.until)}${over > 0 ? ` (${longFor(over)} left)` : ''}: ${sentence(m.reason)}${m.status ? ` ${sentence(m.status)}` : ''}` + (m.away ? ' You are disconnected from the shared folder and can only look at the data.' : m.leaving ? ' Your running job is finished first, then the app disconnects.' : ' The others are disconnected.');
    } else if (m?.phase === 'planned') { const min = left(m.start); tone = min <= 60 ? 'soon' : 'plan'; text = `Maintenance ${span(m)}${min <= 1440 ? `, in ${longFor(min)}` : ''}: ${sentence(m.reason)} Save your work before it starts.`; }
    else if (r && !r.required) { tone = 'new'; text = `Version ${r.version} of the app is available.`; parts.push(button('Update now', () => popup(r)), button('×', () => { later = true; drawBar(); }, { class: 'job-close', 'aria-label': 'Dismiss', title: 'Dismiss' })); }
    if (m?.phase && admin()) parts.push(onPage() === 'maintenance' ? null : button('Manage', () => navigate('maintenance')));
    if (m?.phase === 'running' && m.away) parts.push(button('Maintenance screen', () => { looking = ''; tell(); }));
    if (m?.phase === 'running' && m.away && admin()) parts.push(button('Take part', e => join(e.currentTarget, line())));
    if (tone === 'new' && later) text = '';
    bar.hidden = !text; root.toggleAttribute('data-notice', !!text); bar.dataset.tone = tone; const key = JSON.stringify([tone, text, parts.length, onPage() === 'maintenance']); if (bar.dataset.key === key) return; bar.dataset.key = key;
    bar.replaceChildren(node('i', { class: 'notice-mark', 'aria-hidden': 'true' }), node('span', { text, title: text }), ...parts.filter(Boolean));
  }

  /* ---- 2. windows ---- */
  let open = null;
  const shut = () => { const d = open?.d; open = null; d?.close(); };
  function windowOf(key, title, kids, fixed) {
    if (open?.key === key) return open.d; shut();
    const d = node('dialog', { class: 'service-dialog', 'aria-label': title }, node('h2', { text: title }), ...kids); open = { key, d };
    d.addEventListener('cancel', e => { if (fixed) e.preventDefault(); }); d.addEventListener('close', () => { d.remove(); if (open?.d === d) open = null; });
    document.body.append(d); d.showModal(); return d;
  }
  const list = notes => node('ul', {}, ...notes.map(t => node('li', { text: t }))), ok = (text, key) => button(text, () => { if (key) void saw(key); shut(); }, { class: 'primary' });
  function tellMaintenance(m) {
    if (m.phase === 'running' && m.away) return looking === m.id ? false : drawScreen(m);
    const key = `${m.phase} ${m.id} ${m.start}`; if (seen.has(key) || m.mine || m.through) return false;
    if (m.phase === 'planned') windowOf(key, 'Maintenance is planned', [node('p', {}, node('strong', { text: span(m) }), ` (in ${longFor(left(m.start))})`), node('p', { text: sentence(m.reason) }),
      node('p', { class: 'sub', text: `During this time the app disconnects from the shared folder: nothing can be saved or loaded, and you see the data as it was before. Finish and save your work before it starts. Planned by ${name(m.by)}.` }), node('div', { class: 'pager' }, ok('I have read it', key))]);
    else return false;
    return true;
  }
  /* ---- the screen everyone else sees while maintenance runs ---- */
  const join = (b, said) => work(b, said, 'maintenance-through', {}, d => { shut(); take(d); navigate('maintenance'); });
  /* A wheel with teeth, around the middle of its own coordinates. */
  function wheel(teeth, r, hole) {
    const at = (a, d) => `${(Math.cos(a) * d).toFixed(2)} ${(Math.sin(a) * d).toFixed(2)}`, step = 2 * Math.PI / teeth, out = [];
    for (let i = 0; i < teeth; i++) { const a = i * step; out.push(at(a - step * .27, r * .8), at(a - step * .16, r), at(a + step * .16, r), at(a + step * .27, r * .8)); }
    return `M${out.join('L')}ZM${hole} 0A${hole} ${hole} 0 1 0 ${-hole} 0A${hole} ${hole} 0 1 0 ${hole} 0Z`;
  }
  const wheels = () => {
    const box = node('div', { class: 'wheels', 'aria-hidden': 'true' });
    box.innerHTML = `<svg viewBox="0 0 200 130"><g transform="translate(76 68)"><path class="turn" fill-rule="evenodd" d="${wheel(12, 46, 15)}"/></g><g transform="translate(142 41)"><path class="turn back" fill-rule="evenodd" d="${wheel(8, 30, 9.5)}"/></g><g transform="translate(136 100)"><path class="turn slow" fill-rule="evenodd" d="${wheel(8, 21, 6.5)}"/></g></svg>`;
    return box;
  };
  let screen = null;
  /* m: what is told on it. preview: an administrator looks at what the others see. */
  function drawScreen(m, preview) {
    const key = 'running screen'; let x = screen;
    if (open?.key !== key) {
      const said = line(), title = node('h1', { text: 'Maintenance is running' }), why = node('p', { class: 'why' }), now = node('p', { class: 'now' }), when_ = node('p', { class: 'when' }), track = node('div', { class: 'job-track' }, node('b')), about = node('p', { class: 'sub' }), sure = node('div', { class: 'confirm', hidden: true });
      const end = button('End maintenance', () => { sure.hidden = false; sure.querySelector('button').focus(); });
      sure.append(node('p', { text: 'End it for everyone? Do this only when the work on the shared folder is finished. The apps connect again within some seconds.' }), node('div', { class: 'pager' }, button('End it now', e => work(e.currentTarget, said, 'maintenance-end', {}, d => { shut(); take(d); window.toast?.('Maintenance is ended. The others connect again by themselves.'); }), { class: 'primary' }), button('Cancel', () => { sure.hidden = true; end.focus(); })));
      const part = button('Take part in the maintenance', e => join(e.currentTarget, said), { class: 'primary' }), look = button('Look at the data (read only)', () => { looking = told.maintenance.id; shut(); drawBar(); });
      const buttons = preview ? [button('Close', () => shut(), { class: 'primary' })] : admin() ? [part, end, look] : [look];
      const d = windowOf(key, 'Maintenance is running', [node('div', { class: 'maintenance-card' }, wheels(), title, why, now, track, when_, about, node('div', { class: 'pager' }, ...buttons), sure, said)], !preview); d.classList.add('maintenance-screen'); d.querySelector('h2').remove();
      x = screen = { why, now, when_, track, about };
    }
    const from = new Date(m.start), to = new Date(m.until), done = Math.max(.02, Math.min(1, (Date.now() - from) / (to - from || 1))), over = left(m.until), set = (e, text) => { if (e.textContent !== text) e.textContent = text; };
    set(x.why, sentence(m.reason)); set(x.now, m.status ? sentence(m.status) : ''); x.now.hidden = !m.status; x.track.firstChild.style.width = (done * 100).toFixed(1) + '%';
    set(x.when_, over > 0 ? `Planned until ${dayOf(m.until) === 'today' ? '' : dayOf(m.until) + ' '}${clock(m.until)}, ${longFor(over)} left` : 'It takes a little longer than planned');
    set(x.about, `Your app is disconnected from the shared folder and connects again by itself when it is over. Nothing you saved is lost.${m.by ? ` The maintenance is done by ${name(m.by)}.` : ''}`);
    return true;
  }
  /* A new version: what is in it, and one button. A required one cannot be put off. */
  const keyOf = r => `update ${r.version}${r.required ? ' required' : ''}`;
  function popup(r) {
    const must = r.required, said = node('p', { role: 'status', class: 'sub' }), track = node('div', { class: 'job-track', hidden: true }, node('b')), go = button('Update now', start, { class: 'primary' }), put = button('Save it in another folder', () => work(put, said, 'update-save', {}, x => { if (x) said.textContent = `Saved ${x.name}. Close this app and start the new one from there.`; }), { hidden: true });
    const not = must ? null : button('Later', () => { void saw('update ' + r.version); shut(); });
    const gone = must && admin() ? button('Do not require it', () => work(gone, said, 'release-withdraw', {}, d => { shut(); take(d); }), { title: 'Takes the version back for everyone' }) : null;
    windowOf(keyOf(r), must ? `Version ${r.version} is required` : `Version ${r.version} is available`, [node('p', { text: must ? `This version (${told.version}) cannot be used any more. Your data and settings stay as they are.` : `You have version ${told.version}. Your data and settings stay as they are.` }), r.details ? node('p', { text: r.details }) : null,
      node('h3', { text: 'What is new' }), list(r.notes || []), track, said, node('div', { class: 'pager' }, go, not, put, gone)].filter(Boolean), must);
    async function start() {
      go.disabled = true; if (not) not.disabled = true; put.hidden = true; said.textContent = '';
      try { let s = await route('update-start', {}); while (s.state === 'running') { said.textContent = s.text + '…'; track.hidden = s.part == null; track.firstChild.style.width = Math.round((s.part || 0) * 100) + '%'; await new Promise(f => setTimeout(f, 400)); s = await route('update-state', {}); } said.textContent = s.text; if (s.state === 'done') return; } catch (e) { said.textContent = e.message; }
      go.disabled = false; go.textContent = 'Try again'; put.hidden = false; track.hidden = true; if (not) not.disabled = false;
    }
  }
  const tellNews = c => windowOf('news ' + c.version, `This is version ${c.version}`, [c.before ? node('p', { text: `It took the place of version ${c.before}.` }) : null, c.details ? node('p', { text: c.details }) : null, node('h3', { text: 'What is new' }), list(c.notes), node('div', { class: 'pager' }, ok('Continue'))].filter(Boolean));
  let news = null;
  function tell() {
    const m = told.maintenance, r = told.release; if (told.came) news = told.came;
    const busy = ['running', 'done'].includes(told.update.state);  // the window shows how far the update is
    if (open?.key.startsWith('update ') && !busy && (!r || open.key !== keyOf(r))) shut();  // taken back, or offered in another way
    if (r?.required) { if (!busy && open?.key !== keyOf(r)) popup(r); return; }
    if (open?.key === 'running screen') { if (m.phase === 'running' && m.away) return void drawScreen(m); if (!open.d.querySelector('.preview')) shut(); }
    if (open) return;
    if (m.phase && tellMaintenance(m)) return;
    if (news) { const c = news; news = null; return void tellNews(c); }
    if (r && !seen.has('update ' + r.version)) return popup(r);
    if (m.phase === 'planned' && !m.mine) for (const min of [5, 15]) if (left(m.start) <= min && !seen.has(`soon ${min} ${m.id}`)) { void saw(`soon ${min} ${m.id}`); if (min === 5) void saw(`soon 15 ${m.id}`); window.toast?.(`Maintenance starts in ${longFor(left(m.start))}. Save your work now.`); break; }
  }
  /* What the app says. detail: that of the screen below comes with more. */
  function take(s) { if (!s) return; told = s; for (const k of s.seen || []) seen.add(k); drawBar(); tell(); drawVersion(); }
  document.addEventListener('connection', e => { take(e.detail.service); if (onPage() === 'maintenance' && admin()) void load(); });
  setInterval(() => { if (!told) return; drawBar(); if (open?.key === 'running screen' && told.maintenance.away) drawScreen(told.maintenance); }, 20000);

  /* ---- 3. Settings: the version of this app ---- */
  const versionBox = el('app-version'), versionSaid = line();
  function drawVersion() {
    const r = told.release, key = told.version + (r?.version || ''); if (versionBox.dataset.key === key) return; versionBox.dataset.key = key;
    versionBox.replaceChildren(node('h2', { text: 'Version of the app' }), node('p', { text: `Version ${told.version}. ` + (r ? `Version ${r.version} is available.` : 'No newer version is published.') }),
      node('div', { class: 'pager' }, r ? button(`Update to ${r.version}`, () => popup(r), { class: 'primary' }) : null, button('What is new in this version', () => work(versionBox.querySelector('button:last-child'), versionSaid, 'update-state', {}, s => tellNews({ version: told.version, notes: s.notes })))), versionSaid);
  }

  /* ---- 4. Admin panel > Maintenance and updates ---- */
  const box = el('maintenance-box'), nowBox = node('div'), people = node('div'), past = node('div'), planSaid = line(), offered = node('div'), filePlan = node('div'), fileSaid = line();
  const start = input('start', { type: 'datetime-local' }), minutes = options(node('select', { name: 'minutes' }), [[15, '15 minutes'], [30, '30 minutes'], [45, '45 minutes'], [60, '1 hour'], [90, '1 h 30 min'], [120, '2 hours'], [180, '3 hours'], [240, '4 hours'], [480, '8 hours'], [1440, '1 day'], [2880, '2 days']].map(([v, t]) => [String(v), t]), '60');
  const why = input('reason', { required: true, maxlength: '500', placeholder: 'e.g. New version of the app and a check of the data' }), auto = check('auto', 'Ends by itself at that time', true, 'Untick it when nobody may connect again before you end it'), plan_ = node('button', { class: 'primary', text: 'Plan it' }), atOnce = button('Start now', () => send(''));
  const pad = n => String(n).padStart(2, '0'), stamp = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const form = node('form', { onsubmit: e => { e.preventDefault(); if (!start.value) { planSaid.textContent = 'Enter the day and time of the start, or choose Start now.'; return start.focus(); } send(start.value); } }, node('div', { class: 'forms' }, field('Start', start), field('How long', minutes)), field('What is done (everyone reads it)', why), auto, node('div', { class: 'pager' }, plan_, atOnce));
  function send(at) {
    if (!why.reportValidity()) return;
    const go = () => work([plan_, atOnce], planSaid, 'maintenance-save', { start: at, minutes: minutes.value, reason: why.value, auto: auto.querySelector('input').checked ? '1' : '0' }, d => { show(d); planSaid.textContent = at ? 'Planned. Everyone who has the app open or opens it is told now.' : 'Started. The others are disconnected within some seconds, once their running jobs are finished.'; });
    if (at) return go();
    ask('Start maintenance now', 'Everyone else is disconnected from the shared folder within some seconds. Running jobs are finished first. What somebody typed and did not save yet cannot be saved until it is over.', [], 'Start now', () => ['maintenance-save', { start: '', minutes: minutes.value, reason: why.value, auto: auto.querySelector('input').checked ? '1' : '0' }, d => { show(d); planSaid.textContent = 'Started.'; }]);
  }
  const act = (b, op, q, said) => work(b, planSaid, op, q, d => { show(d); planSaid.textContent = said; });
  const status = input('status', { maxlength: '300', placeholder: 'e.g. The data is being converted, about half done' });
  let detail = null, first = true;
  async function load() { try { const d = await route('service-detail', {}); if (onPage() === 'maintenance') show(d); } catch (e) { planSaid.textContent = e.message; } }
  function show(d) {
    detail = d; take(d); const m = d.maintenance, busy = document.activeElement === status;
    if (first) { first = false; const t = new Date(Date.now() + 36e5); t.setMinutes(0, 0, 0); start.value = stamp(t); }
    const chip = (text, tone) => node('span', { class: 'chip', 'data-tone': tone, text }), more = n => button(n < 60 ? `${n} min longer` : '1 hour longer', e => act(e.currentTarget, 'maintenance-extend', { minutes: n }, 'The end is moved.'));
    form.hidden = m.phase === 'running'; plan_.textContent = m.phase === 'planned' ? 'Change it' : 'Plan it';
    if (!busy) nowBox.replaceChildren(...(m.phase === 'running' ? [node('p', {}, chip('Running', 'wait'), ' ', node('strong', { text: `until ${dayOf(m.until) === 'today' ? '' : dayOf(m.until) + ' '}${clock(m.until)}` }), ` (${left(m.until) > 0 ? longFor(left(m.until)) + ' left' : 'the planned time is over'}). ${sentence(m.reason)} ${m.auto ? 'It ends by itself then.' : 'It goes on until you end it.'} Started by ${name(m.by)}.`),
      node('form', { class: 'forms', onsubmit: e => { e.preventDefault(); act(e.target.querySelector('button'), 'maintenance-say', { text: status.value }, 'Everyone reads it now.'); } }, field('How far it is (everyone reads it)', status), node('button', { text: 'Tell everyone' })),
      node('div', { class: 'pager' }, button('End maintenance', e => act(e.currentTarget, 'maintenance-end', {}, 'Ended. The others connect again by themselves within some seconds.'), { class: 'primary' }), more(15), more(60), button('Show what the others see', () => { drawScreen(told.maintenance, true); open.d.querySelector('.maintenance-card').classList.add('preview'); }))]
      : m.phase === 'planned' ? [node('p', {}, chip('Planned', 'good'), ' ', node('strong', { text: span(m) }), ` (in ${longFor(left(m.start))}). ${sentence(m.reason)} Planned by ${name(m.by)}.`), node('div', { class: 'pager' }, button('Call it off', e => act(e.currentTarget, 'maintenance-end', {}, 'Called off.')))]
        : [node('p', { class: 'sub', text: d.shared ? 'No maintenance is planned.' : 'This PC works on its own data folder. Maintenance and updates reach other PCs only through a shared folder (Settings).' })]));
    const others = d.sessions.filter(s => !s.me), old = s => s.version !== (d.published?.version || d.version);
    people.replaceChildren(node('h3', { text: m.phase === 'running' ? others.length ? `Still connected: ${some(others.length, 'app')}` : 'Everyone else is disconnected' : `Open now: ${some(d.sessions.length, 'app')}` }),
      ...(d.sessions.length ? [table(['Person', 'PC', 'Version', 'Open since', 'Last input'], d.sessions.map(s => [name(s.account) + (s.me ? ' (you)' : ''), s.pc, s.version ? s.version + (old(s) ? ' (older)' : '') : 'before 2026.12.1', s.started ? `${dayOf(s.started)} ${clock(s.started)}` : '', s.idle < 60 ? 'now' : longFor(s.idle / 60) + ' ago']))] : []));
    past.replaceChildren(...(d.before.length ? [node('details', {}, node('summary', { text: `Earlier maintenance (${count(d.before.length)})` }), table(['Planned from', 'Planned until', 'Ended', 'What was done', 'By'], d.before.map(x => [when(local(x.start)), when(local(x.until)), x.ended ? when(local(x.ended)) : 'at the planned time', x.reason, name(x.by)])))] : []));
    const p = d.published;
    offered.replaceChildren(...(p ? [node('p', {}, chip(p.required ? 'Mandatory' : 'Optional', p.required ? 'wait' : 'good'), ' ', node('strong', { text: `Version ${p.version}` }), ` published ${when(local(p.at))} by ${name(p.by)}, ${size(p.size)}. ${p.details || ''}`), node('details', {}, node('summary', { text: `What is new (${count(p.notes.length)})` }), list(p.notes)),
      node('div', { class: 'pager' }, button('Take it back', e => { const b = e.currentTarget; ask(`Take version ${p.version} back`, 'It is not offered any more, and nobody has to install it. Who has it already keeps it.', [], 'Take it back', () => ['release-withdraw', {}, x => { show(x); fileSaid.textContent = x.said; }]); }))]
      : [node('p', { class: 'sub', text: 'No version is published. Everyone keeps the version they have.' })]));
  }
  const local = iso => { const t = new Date(iso); return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())} ${pad(t.getHours())}:${pad(t.getMinutes())}`; };
  /* Publishing: the file says its version and what is new. */
  const pickFile = button('Choose the new EXE', () => chosen('release-pick', pickFile), { class: 'primary' }), pickOwn = button('Publish the version I am using', () => chosen('release-own', pickOwn));
  const chosen = (op, b) => work([pickFile, pickOwn], fileSaid, op, {}, r => { if (r) draft(r); });
  function draft(r) {
    const about = input('details', { maxlength: '300', placeholder: 'One sentence about this version (optional)' }), notes = node('textarea', { name: 'notes', rows: '7', required: true }), must = node('input', { type: 'radio', name: 'required', value: '1' }), may = node('input', { type: 'radio', name: 'required', value: '0' }), go = node('button', { class: 'primary', text: `Publish version ${r.version}` }), said = line();
    notes.value = r.notes.join('\n'); may.checked = true;
    filePlan.replaceChildren(node('form', { class: 'confirm', onsubmit: e => { e.preventDefault(); work(go, said, 'release-publish', { version: r.version, details: about.value, notes: notes.value, required: must.checked ? '1' : '0' }, x => { filePlan.replaceChildren(); fileSaid.textContent = `Version ${x.version} is published. ` + (x.required ? 'Every older app asks for it within some seconds and cannot be used without it.' : 'Every older app offers it.'); void load(); }); } },
      node('p', {}, node('strong', { text: `Version ${r.version}` }), `, ${r.name}, ${size(r.size)}. You are using version ${r.current}.` + (r.published ? ` Version ${r.published} is published now.` : '')), field('About this version', about), field('What is new, one improvement per line', notes),
      node('fieldset', { class: 'choices' }, node('legend', { text: 'Update' }), node('label', { class: 'inline-switch' }, may, node('span', {}, 'Optional', node('small', { text: 'Everyone is asked once, and can do it later' }))), node('label', { class: 'inline-switch' }, must, node('span', {}, 'Mandatory', node('small', { text: 'Older versions cannot be used any more until they are updated' })))),
      node('div', { class: 'pager' }, go, button('Cancel', () => filePlan.replaceChildren())), said));
  }
  box.append(node('section', { class: 'panel' }, node('h2', { text: 'Maintenance' }), node('p', { class: 'sub', text: 'Before you change or replace something in the shared folder. Everyone is told when it is planned, warned before it starts, and disconnected while it runs. You stay connected.' }), nowBox, form, planSaid, people, past),
    node('section', { class: 'panel' }, node('h2', { text: 'Versions of the app' }), node('p', { class: 'sub', text: 'Publish a new EXE once. Every other app then offers it, copies it from the shared folder, takes its place and opens again.' }), offered, node('div', { class: 'pager' }, pickFile, pickOwn), fileSaid, filePlan));
  const shell = window.shellOpen;
  window.shellOpen = id => { shell(id); if (id === 'maintenance') void load(); if (told) drawBar(); };
})();
