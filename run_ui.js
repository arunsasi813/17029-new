/* What runs beside the screens: the bar at the top, which leads back to a running or finished job (jobs.py), and the screen Computations
   (computations.py). And the documents of an opening that was entered as one amount (opening_parts.py). appearance.py adds this file after
   close_ui.js. */
(function () {
  'use strict';
  const { node, count, some, month, when } = window.ui;
  const { button, line, field, input, work, ask, reason, check } = window.kit;
  const root = document.documentElement, onPage = () => document.querySelector('.page:not([hidden])')?.id.slice(5) || '';

  /* ---- 1. the bar at the top ---- */
  const bar = node('div', { id: 'jobs-bar', role: 'status', 'aria-live': 'polite', hidden: true }), own = new Set();
  document.querySelector('.topbar').append(bar);
  let now = [], timer = 0, asked = 0;
  /* A job is worth a place in the bar when it is a long one, or when its screen was left. */
  const worth = j => j.lane === 'compute' ? j.page !== onPage() || !j.done : j.done ? j.page !== onPage() || !own.has(j.id) : Date.now() / 1000 - j.at > (j.lane === 'heavy' ? 1.2 : 4) && (j.lane === 'heavy' || j.kept && j.page !== onPage());
  function draw() {
    const shown = now.filter(worth); bar.hidden = !shown.length; root.toggleAttribute('data-jobs', !!shown.length);
    bar.replaceChildren(...shown.map(j => {
      const part = j.part == null ? null : Math.round(j.part * 100), here = j.page === onPage() && !j.done;
      const text = node(here ? 'span' : 'button', { ...(here ? {} : { type: 'button', onclick: () => show(j), title: j.done ? 'Show the result' : 'Go to this screen' }), class: 'job-text' },
        node('i', { class: 'job-mark', 'data-state': j.done ? j.failed ? 'bad' : 'good' : 'busy', 'aria-hidden': 'true', text: j.done ? j.failed ? '!' : '✓' : '' }), node('strong', { text: j.name }), node('span', { text: j.step || (j.done ? '' : 'Working…') }));
      return node('div', { class: 'job', 'data-done': j.done ? '' : null }, text,
        j.done ? null : node('div', { class: 'job-track' + (part == null ? ' moving' : ''), role: 'progressbar', 'aria-label': j.name, ...(part == null ? {} : { 'aria-valuenow': part, 'aria-valuemin': 0, 'aria-valuemax': 100 }) }, node('b', { style: part == null ? null : `width:${Math.max(2, part)}%` })),
        !j.done && part != null ? node('small', { text: part + '%' }) : null, here ? null : button(j.done ? 'Show' : 'Go to it', () => show(j)), j.stop ? stopButton(j) : null, j.done ? button('×', () => seen(j.id), { class: 'job-close', 'aria-label': 'Dismiss', title: 'Dismiss' }) : null);
    }));
  }
  /* Stops at once: what it had not saved is not saved. The Computations can also end after their step, on their own screen. */
  function stopButton(j) {
    const waits = j.stopping || j.state === 'stopping';
    return button(waits ? 'Stopping…' : 'Stop', () => ask(`Stop: ${j.name}`, 'It ends now. What it has not saved yet is not saved; steps it had already saved stay.', [], 'Stop the job', () => ['job-stop', { id: j.id }, r => { paintJobs(r); void watch(); }], true), { class: 'job-stop', disabled: waits });
  }
  async function seen(id) { now = now.filter(j => j.id !== id); draw(); try { now = await route('jobs-now', { seen: id }); draw(); } catch (e) { /* the next look says it */ } }
  /* The open list of the pool shows the new values, unless somebody is in the middle of something there. */
  function renew() { if (onPage() === 'pool' && !document.querySelector('#pool-grid .detail-expansion:not([hidden])') && !document.activeElement?.closest('#pool-filter')) void loadLocal('pool', localPages.pool); }
  /* What ended on the screen that is open now needs no place in the bar. */
  function settle() { for (const j of now) if (j.done && j.page === onPage() && j.tab === root.dataset.tab) own.has(j.id) ? void seen(j.id) : void result(j); }
  async function watch() {
    clearTimeout(timer); const mine = ++asked;
    try { const r = await route('jobs-now', {}); if (mine !== asked) return; const ended = r.some(j => j.lane === 'compute' && j.done && now.some(x => x.id === j.id && !x.done)); now = r; draw(); settle(); if (ended) renew(); } catch (e) { return; }
    if (now.some(j => !j.done)) timer = setTimeout(watch, now.some(j => !j.done && worth(j)) ? 900 : 500);
  }
  window.jobBegan = id => { own.add(id); clearTimeout(timer); timer = setTimeout(watch, 350); };
  window.jobEnded = () => { clearTimeout(timer); timer = setTimeout(watch, 60); };
  /* Whether the page may be loaded anew: not while a job runs whose result only this page can use, such as a preview. */
  window.mayLeave = async () => { try { now = await route('jobs-now', {}); } catch (e) { return !window.running; } return !now.some(j => !j.done && !j.kept && own.has(j.id)); };
  /* The screen Jobs: those that run, with their progress, and the latest that ended. */
  const jobsBox = el('jobs-box'), STATE = { done: ['✓', 'good', 'Finished'], stopped: ['■', 'wait', 'Stopped'], failed: ['!', 'bad', 'Not completed'] }, clock = at => new Date(at * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const lasted = s => s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`; let looking = 0;
  function paintJobs(r) {
    if (onPage() !== 'jobs') return;
    const frame = (name, head, rows) => node('div', { class: 'table-wrap lookup-wrap form-wrap', tabindex: '0', role: 'region', 'aria-label': name }, node('table', { class: 'keep jobs' }, node('thead', {}, node('tr', {}, ...head.map(h => node('th', { scope: 'col', text: h })))), node('tbody', {}, ...rows)));
    const running = r.running.map(j => { const part = j.part == null ? null : Math.round(j.part * 100); return node('tr', {}, node('td', {}, node('strong', { text: j.name })), node('td', {}, node('div', { class: 'job-doing' }, node('div', { class: 'job-track' + (part == null ? ' moving' : ''), role: 'progressbar', 'aria-label': j.name, ...(part == null ? {} : { 'aria-valuenow': part, 'aria-valuemin': 0, 'aria-valuemax': 100 }) }, node('b', { style: part == null ? null : `width:${Math.max(2, part)}%` })), node('small', { text: j.state === 'stopping' ? 'Stopping…' : j.step || 'Working…' }))),
      node('td', { text: clock(j.at) }), node('td', { text: lasted(j.seconds) }), node('td', {}, node('div', { class: 'pager' }, j.stop ? stopButton(j) : node('small', { text: 'Cannot be stopped half way' }), j.page && j.page !== 'jobs' ? button('Go to it', () => show({ ...j, done: false })) : null))); });
    const past = r.past.map(j => { const [mark, tone, words] = STATE[j.state]; return node('tr', {}, node('td', {}, node('span', { class: 'chip', 'data-tone': tone, text: `${mark} ${words}` })), node('td', {}, node('strong', { text: j.name })), node('td', { text: j.text }), node('td', { text: clock(j.at) }), node('td', { text: lasted(j.seconds) })); });
    const keep = document.activeElement?.closest?.('#jobs-box .job-stop');
    jobsBox.replaceChildren(node('h2', { text: 'Running' }), running.length ? frame('Running jobs', ['Job', 'What it is doing', 'Started', 'For', ''], running) : node('p', { class: 'sub', text: 'Nothing is running in this window.' }),
      node('h2', { text: 'Finished' }), past.length ? frame('Finished jobs', ['', 'Job', 'How it ended', 'Started', 'Took'], past) : node('p', { class: 'sub', text: 'Nothing yet since the app was opened.' }),
      node('p', { class: 'sub', text: 'Jobs of other PCs are not listed here. Users & locks at the bottom left says who is changing which subnominal.' }));
    if (keep) jobsBox.querySelector('.job-stop')?.focus();
  }
  async function lookJobs(again = true) {
    const mine = ++looking; if (onPage() !== 'jobs') return;
    try { const r = await route('jobs-all', {}); if (mine !== looking) return; if (!document.querySelector('dialog[open]')) paintJobs(r); } catch (e) { jobsBox.replaceChildren(node('p', { class: 'sub', text: e.message })); }
    if (again) setTimeout(() => { if (mine === looking) void lookJobs(); }, 1000);
  }
  /* Back to the screen of a job. When the page was loaded anew since, its result is asked for and drawn there. */
  const DRAWN = { generate: 'runDrawn', 'reco-generate': 'recoDrawn', 'reco-check': 'recoCheckDrawn', 'reco-steps-check': 'stepsDrawn', 'reco-steps-run': 'stepsDone' };  // as the screens name them
  async function result(j) {
    try { const r = await route('job', { id: j.id }); if (r.state !== 'done') return; if (j.op === 'compute-start') void load(); else if (DRAWN[j.op]) window[DRAWN[j.op]](r.result); else window.toast?.(`${j.name}: ${j.step}`); } catch (e) { window.toast?.(`${j.name}: ${e.message}`); }
    void seen(j.id);
  }
  function show(j) {
    const tab = j.tab === 'dash' ? 'dash' : j.tab, there = tab === root.dataset.tab || tab === 'dash' || tab === root.dataset.side && root.dataset.tab !== 'dash';
    if (!there) return window.openTab(tab, { page: j.page || 'home' });
    if (j.page && j.page !== onPage()) navigate(j.page);
    if (j.done) own.has(j.id) ? void seen(j.id) : void result(j); else draw();
  }
  const shell = window.shellOpen;
  window.shellOpen = id => {
    shell(id); if (id === 'compute') void open(); if (id === 'jobs') void lookJobs();
    settle(); draw();
  };
  document.addEventListener('rights', () => { if (!asked) void watch(); if (onPage() === 'compute' && !table_) void open(); });

  /* ---- 2. Computations ---- */
  const box = el('compute-box'), WHAT = { reissue: 'The original ticket of each open document', next: 'Whether a document, or a ticket linked to it by a reissue, is in the files of the next month', registers: 'What LG, RAF, Short / Over, Paid Seat and EMD hold', others: 'What other subnominals have open for it, its original ticket and its related tickets' };
  const STAND = { ok: ['Up to date', 'good'], late: ['Out of date', 'wait'], never: ['Not yet', ''] }, STEP = { waiting: ['Waiting', ''], running: ['Running', 'busy'], done: ['Done', 'good'], failed: ['Not possible', 'bad'], nofile: ['No file yet', 'wait'], stopped: ['Stopped', ''] };
  const said = line(), kindsBox = node('div', { class: 'kind-cards' }), late = check('late', 'Only what is not up to date', true, 'Leaves out what was computed and has not changed since'), blank = check('new', 'Registers: only documents without values', false, 'Documents that were computed keep their values');
  const next = input('month', { type: 'month' }), period = input('period', { type: 'month' }), more = node('details', {}, node('summary', { text: 'More options' }), node('div', { class: 'forms' }, field('Next coverage month (blank: the month after the released one)', next), field('Only the lines of the accounting month', period)), blank);
  const go = node('button', { class: 'primary' }), halt = button('Stop after this step', () => work(halt, said, 'compute-stop', {}, () => refresh())), progress = node('div', { class: 'run-line', hidden: true }), grid = node('div'), form = node('form', { class: 'panel', 'data-write': '', onsubmit: e => { e.preventDefault(); void begin(); } });
  let ticked = new Set(), wanted = null, table_ = null, live = 0, first = true;
  const runs = () => window.rights?.level !== 'viewer';
  window.computeTicked = () => table_ ? table_.rows.map(r => r.sub).filter(s => ticked.has(s)) : [];  // for note_ui.js
  form.append(kindsBox, late, more, node('div', { class: 'pager' }, node('span', { class: 'with-years' }, go, window.yearsButton('registers')), halt, button('See the register values', () => navigate('pool-registers'), { 'data-part': 'pool.registers' })), said);
  box.append(form, node('section', { class: 'panel' }, node('div', { class: 'dash-head' }, node('h2', { text: 'Subnominals' }), node('p', { text: 'The subnominals you work on in this tab. Each is done by itself, one after another.' })), progress, grid));
  async function open() {
    if (first) { first = false; const one = el('pool-filter').elements.sub.value.trim().toUpperCase(); if (one) ticked = new Set([one]); }
    await load();
  }
  async function load() {
    const mine = ++live;
    try { const r = await route('compute-list', {}); if (mine !== live) return; if (!table_ && !ticked.size) ticked = new Set(r.rows.map(x => x.sub)); table_ = r; paint(); } catch (e) { if (mine === live) said.textContent = e.message; return; }
    if (table_.run?.running) follow(mine);
  }
  /* While it runs only the run is asked for; how things stand is read again when a subnominal is done. */
  function follow(mine) {
    setTimeout(async () => {
      if (mine !== live || onPage() !== 'compute') return;
      try {
        const r = await route('compute-list', { only: 'run' }); if (mine !== live) return;
        const before = table_.run; table_.run = r.run; if (!r.run.running || r.run.left !== before.left) return void load(); paint(); follow(mine);
      } catch (e) { said.textContent = e.message; }
    }, 700);
  }
  const refresh = () => load();
  function paint() {
    const r = table_, run = r.run, busy = !!run?.running, kinds = r.kinds; if (!wanted) wanted = new Set(kinds.map(k => k[0]));
    kindsBox.replaceChildren(...kinds.map(([k, name]) => { const x = node('input', { type: 'checkbox', onchange: () => { x.checked ? wanted.add(k) : wanted.delete(k); label(); } }); x.checked = wanted.has(k); return node('label', { class: 'kind-card' }, x, node('span', {}, node('strong', { text: name }), node('small', { text: WHAT[k] }))); }));
    more.hidden = !kinds.some(([k]) => k !== 'others'); halt.hidden = !busy; halt.disabled = !!run?.stopping; halt.textContent = run?.stopping ? 'Stops after this step…' : 'Stop after this step'; form.hidden = !runs();
    progress.hidden = !run; if (run) {
      const ended = run.done + run.failed + run.nofile, share = run.total ? Math.round(ended / run.total * 100) : 100;
      progress.replaceChildren(node('div', { class: 'job-track', role: 'progressbar', 'aria-valuenow': share, 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-label': 'Progress of the run' }, node('b', { style: `width:${Math.max(busy ? 2 : 0, share)}%` })),
        node('span', { text: `${busy ? '' : 'Last run: '}${count(run.done)} of ${count(run.total)} done${run.nofile ? `, ${count(run.nofile)} without a file yet` : ''}${run.failed ? `, ${count(run.failed)} not possible` : ''}${!busy && run.left ? `, ${count(run.left)} not started` : ''}, ${took(run.seconds)}.` }));
    }
    const steps = new Map((run?.steps || []).map(s => [s.sub + ' ' + s.kind, s])), all = node('input', { type: 'checkbox', 'aria-label': 'Tick every subnominal', onchange: () => { ticked = new Set(all.checked ? r.rows.map(x => x.sub) : []); paint(); } }); all.checked = r.rows.length > 0 && r.rows.every(x => ticked.has(x.sub));
    grid.replaceChildren(r.rows.length ? node('div', { class: 'table-wrap lookup-wrap form-wrap', tabindex: '0', role: 'region', 'aria-label': 'Computations of each subnominal' }, node('table', { class: 'keep compute' },
      node('thead', {}, node('tr', {}, runs() ? node('th', { scope: 'col', class: 'tick' }, all) : null, node('th', { scope: 'col', text: 'Subnominal' }), node('th', { scope: 'col', text: 'Released to' }), ...kinds.map(k => node('th', { scope: 'col', text: k[1] })), runs() ? node('th', { scope: 'col' }) : null)),
      node('tbody', {}, ...r.rows.map(x => {
        const box_ = node('input', { type: 'checkbox', 'aria-label': `Tick ${x.sub}`, onchange: () => { box_.checked ? ticked.add(x.sub) : ticked.delete(x.sub); label(); } }); box_.checked = ticked.has(x.sub);
        return node('tr', {}, runs() ? node('td', { class: 'tick' }, box_) : null, node('td', {}, node('strong', { text: x.sub })), node('td', { text: month(x.last) }), ...kinds.map(([k]) => cell(x.cells[k], steps.get(x.sub + ' ' + k), busy)),
          runs() ? node('td', {}, button('Run', () => begin([x.sub]), { 'data-write': '', title: `Run what is ticked above for ${x.sub} only`, disabled: busy })) : null);
      })))) : node('p', { class: 'sub', text: 'No active subnominal of this tab is assigned to you.' }));
    label();
  }
  const took = s => s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
  function cell(c, step, busy) {
    const told = step && ['failed', 'nofile'].includes(step.state), live_ = step && (busy || told) ? step : null, [text, tone] = live_ && (live_.state !== 'done') ? STEP[live_.state] : STAND[c.state];
    const under = told || live_?.state === 'waiting' && live_.text ? live_.text : c.state === 'never' ? '' : c.why || c.said;
    return node('td', { class: 'stand-cell' }, node('span', { class: 'chip', 'data-tone': tone || null }, tone === 'busy' ? node('i', { class: 'job-mark', 'data-state': 'busy', 'aria-hidden': 'true' }) : null, text),
      c.at && live_?.state !== 'running' ? node('small', { text: stampOf(c.at), title: c.actor ? 'By ' + window.person(c.actor) : null }) : null, under ? node('small', { class: 'why', text: under, title: c.said || null }) : null);
  }
  /* The time is that of this PC already. */
  const stampOf = at => { const [day, time] = at.split(' '); return new Date(day + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) + ', ' + time; };
  function label() { const n = table_.rows.filter(x => ticked.has(x.sub)).length; go.textContent = n ? `Run for ${some(n, 'subnominal')}` : 'Run'; go.disabled = !n || !wanted.size || !!table_.run?.running; }
  async function begin(subs) {
    const q = { subs: (subs || table_.rows.map(x => x.sub).filter(s => ticked.has(s))).join(','), kinds: [...wanted].join(','), only: late.querySelector('input').checked && !subs ? 'late' : '', month: next.value, period: period.value, new: blank.querySelector('input').checked ? '1' : '', years: window.yearsFor('registers') };
    said.textContent = '';
    try { const j = await route('compute-start', q); own.add(j.id); void watch(); await load(); } catch (e) { said.textContent = e.message; }
  }
  /* From another screen: this subnominal, or all. */
  window.computeFor = (sub, kinds) => { ticked = new Set(sub ? [sub] : []); first = false; if (kinds) wanted = new Set(kinds); navigate('compute'); };

  /* ---- 3. the documents of an opening ---- */
  const parts = el('parts-box'), told = line(), listBox = node('div'), planBox = node('div'), pasted = node('textarea', { rows: '4', spellcheck: 'false', 'aria-label': 'Cells copied from Excel with their headings', placeholder: 'Subnominal\tDocument Number\tAccounted Value (AED)\nM164\t2858123456\t1250.00' });
  const take = button('Load the filled list', () => read({}), { class: 'primary', 'data-write': '' }), give = button('Download the list to fill in', () => work([take, give], told, 'part-template', {}, r => { if (r) told.textContent = `Saved ${r.name}.`; }), { 'data-part': 'files.save' }), use = button('Check the pasted cells', () => read({ text: pasted.value }), { 'data-write': '' });
  const tools = node('div', {}, node('div', { class: 'pager' }, take, give), node('details', {}, node('summary', { text: 'Or paste cells from Excel' }), pasted, node('div', { class: 'pager' }, use)));
  const read = q => work([take, use], told, 'part-file', q, r => { if (r) plan(r); });
  function plan(r) {
    const why = input('reason', { required: true, maxlength: '500' }), sure = node('button', { class: 'primary', text: `Add ${some(r.lines, 'document')} to the pool` }), state = line(), twice = r.rows.reduce((n, x) => n + x[5], 0);
    planBox.replaceChildren(node('form', { class: 'confirm', onsubmit: e => { e.preventDefault(); work(sure, state, 'part-add', { proof: r.proof, reason: why.value }, async x => { planBox.replaceChildren(); pasted.value = ''; await partList(); told.textContent = `${some(x.added, 'document')} added.`; }); } },
      node('p', { text: `${r.name}. The documents go into the pool and their total comes off the opening line. The balance of the subnominal stays the same.` }), table(r.headers, r.rows.map(x => x.map((v, i) => i === 1 || i === 5 ? count(v) : v))),
      twice ? node('p', { class: 'sub', text: `${some(twice, 'document has', 'documents have')} an open line already. Check that ${twice === 1 ? 'it is' : 'they are'} not in the pool from another file.` }) : null, node('div', { class: 'forms' }, field('Reason', why), sure), state));
    planBox.scrollIntoView({ block: 'nearest' });
  }
  let only = '';  // the subnominal the screen is about, or all
  async function partList(sub) {
    if (sub !== undefined) only = sub;
    try {
      const r = (await route('part-list', {})).filter(x => !only || x.sub === only), waits = r.filter(x => x.line);
      parts.hidden = !r.length; tools.hidden = !waits.length;
      listBox.replaceChildren(...(r.length ? [table(['Subnominal', 'Opening month', 'Opening AED', 'Documents', 'Uploaded AED', 'Without documents AED'], r.map(x => [x.sub, month(x.period) || '–', x.opening, count(x.lines), x.uploaded, x.left]))] : []),
        ...r.filter(x => x.parts.length).map(x => node('details', {}, node('summary', { text: `Uploads of ${x.sub} (${count(x.parts.length)})` }), table(['Uploaded', 'File', 'Documents', 'AED', 'By', 'State'], x.parts.map(p => [when(p.at.slice(0, 16)), p.file, count(p.lines), p.aed, window.person(p.actor), p.back ? 'Taken back' : 'In the pool']),
          { actionsWidth: 110, actions: row => { const p = x.parts[rowsOf(x).indexOf(row[0] + row[1] + row[3])]; return !p || p.back || !runs() ? [] : [button('Take back', () => ask('Take the upload back', `${some(p.lines, 'line')} of ${p.file} leave the pool, and AED ${amount(p.aed)} goes back on the opening line. This works while nothing was done with them.`, [reason()], 'Take back', q => ['part-back', { id: p.id, reason: q.reason }, () => partList()]), { 'data-write': '' })]; } }))));
    } catch (e) { told.textContent = e.message; }
  }
  const rowsOf = x => x.parts.map(p => when(p.at.slice(0, 16)) + p.file + p.aed);
  parts.append(node('p', { class: 'sub',  text: 'For openings that were entered as one amount. Upload their documents all at once or in parts: what has no documents yet stays on the opening line.' }), tools, told, planBox, listBox);
  window.partList = partList;
  const admin = window.shellOpen;
  window.shellOpen = id => { admin(id); if (id === 'admin') void partList(''); };
  /* The last month of Generate Exceptions is the first one, until somebody enters another. */
  const months_ = el('append').elements, until = months_.to_period; let ownEnd = false;
  months_.from_period.addEventListener('input', () => { if (!ownEnd || !until.value) { until.value = months_.from_period.value; ownEnd = false; } });
  until.addEventListener('input', () => { ownEnd = !!until.value && until.value !== months_.from_period.value; });
})();
