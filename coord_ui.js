/* Users & locks panel. desktop.py adds this script to index.html when the app starts.
   It shows who is working, which subnominals are locked, and lets people ask for a lock. */
(function () {
  'use strict';
  const POLL_OPEN = 5000, POLL_CLOSED = 10000;
  // Write screens and the locks they need: 'sub' reads the subnominal fields of the screen.
  const PAGES = { 'page-manual': 'sub', 'page-admin': 'sub', 'page-append': 'sub', 'page-pool-next': 'sub', 'page-pool-split': 'sub', 'page-pool-reissue': 'sub', 'page-reco': 'sub', 'page-pool-tags': 'sub', 'page-pool-gap': 'sub', 'page-entries': 'sub', 'page-accounts': ['config'], 'page-balances': ['balances'], 'page-year': ['config'],
    'page-ar': 'sub', 'page-tickets': ['inputs'], 'page-inputs': ['inputs'], 'page-ccd-diff': ['inputs'], 'page-paid': ['inputs'], 'page-emd': ['inputs'], 'page-rates': ['inputs'],
    'page-raf': ['inputs', 'config'], 'page-lg': ['inputs', 'config'], 'page-short': ['short', 'config'],
    'page-pool-registers': ['values'], 'page-input-review': ['config'], 'page-reports': ['config'], 'page-settings': ['settings'], 'page-staff': ['settings'], 'page-features': ['settings'], 'page-limits': ['config'], 'page-archive': ['inputs'] };
  let lastInput = Date.now(), timer = null, state = null, currentPage = '', answered = new Set(), asking = null, seenPool = -1;  // seenPool: the version of the pool this page last looked at

  function api() { const a = window.pywebview && window.pywebview.api; return a && typeof a.call === 'function' ? a : null; }
  async function call(op, q) {
    const a = api(); if (!a) throw Error('Bridge unavailable');
    const r = await a.call(op, q || {});
    if (!r.ok) throw Error(r.error);
    return r.value;
  }
  function make(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
    }
    for (const k of kids) if (k != null) e.append(k);
    return e;
  }
  function time(iso) {
    const d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  function screenName(id) {
    if (!id) return '';
    const b = document.querySelector('nav button[data-page="' + CSS.escape(id.replace(/^page-/, '')) + '"]');
    const head = document.querySelector('#' + CSS.escape('page-' + id.replace(/^page-/, '')) + ' h1');
    return b ? b.textContent.trim() : head ? head.textContent.trim() : id.replace(/^page-/, '');
  }
  function visiblePage() { const p = document.querySelector('.page:not([hidden])'); return p ? p.id : ''; }

  const css = `
  .coord-side{margin:14px 4px 0;padding-top:12px;border-top:1px solid color-mix(in srgb,var(--nav-dim,#9fb3c9) 26%,transparent)}
  .coord-open{all:unset;box-sizing:border-box;display:flex;align-items:center;gap:9px;width:100%;padding:8px 11px;border-radius:10px;
    color:var(--nav,#d8e3f0);font-size:12.6px;line-height:1.35;cursor:pointer}
  .coord-open:hover{background:var(--nav-hover,rgba(255,255,255,.07));color:var(--nav-strong,#fff)}
  .coord-open:focus-visible{outline:2px solid var(--focus,#2563eb);outline-offset:2px}
  .coord-dot{flex:none;width:8px;height:8px;border-radius:50%;background:var(--good,#0d9488);box-shadow:0 0 0 3px color-mix(in srgb,var(--good,#0d9488) 24%,transparent)}
  .coord-open[data-alert] .coord-dot{background:var(--danger,#c2410c);box-shadow:0 0 0 3px color-mix(in srgb,var(--danger,#c2410c) 26%,transparent)}
  .coord-open small{display:block;color:var(--nav-dim,#9fb3c9);font-size:11.3px}
  #coord-dialog,#coord-ask{border:1px solid var(--line-strong,#cfd9e6);border-radius:var(--r-lg,16px);padding:0;color:var(--ink,#0d1b2e);
    background:var(--solid,#fff);box-shadow:var(--sh-3,0 22px 46px -22px rgba(0,0,0,.35));max-width:min(860px,calc(100vw - 40px))}
  #coord-dialog{width:860px}
  #coord-ask{width:440px}
  #coord-dialog::backdrop,#coord-ask::backdrop{background:rgba(8,14,24,.45)}
  .coord-body{padding:18px 22px 20px}
  .coord-head{display:flex;justify-content:space-between;align-items:center;gap:12px}
  .coord-head h2,#coord-ask h2{margin:0;font-size:18px}
  .coord-body h3{margin:18px 0 8px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--sub,#5a6b82)}
  .coord-muted{color:var(--sub,#5a6b82);font-size:12.5px;margin:6px 0 0}
  .coord-msg:empty{display:none}
  .coord-msg{margin:10px 0 0;padding:8px 11px;border-radius:var(--r-sm,8px);background:var(--accent-soft,#e3f5f1);color:var(--accent-ink,#0b6b62);font-size:12.8px}
  .coord-msg[data-error]{background:color-mix(in srgb,var(--danger,#c2410c) 11%,var(--solid,#fff));color:var(--danger,#c2410c)}
  .coord-table{width:100%;border-collapse:collapse;table-layout:auto;font-size:12.4px}
  .coord-table th,.coord-table td{text-align:left;vertical-align:middle;padding:7px 9px;border-bottom:1px solid var(--line,#e2e9f1)}
  .coord-table td.coord-act{white-space:nowrap;text-align:right}
  .coord-empty{color:var(--sub,#5a6b82);font-size:12.8px;margin:2px 0}
  .coord-tag{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:650;background:var(--soft,#f2f6fa);color:var(--sub,#5a6b82)}
  .coord-tag[data-kind=live]{background:var(--accent-soft,#e3f5f1);color:var(--accent-ink,#0b6b62)}
  .coord-tag[data-kind=stale]{background:color-mix(in srgb,var(--danger,#c2410c) 13%,var(--solid,#fff));color:var(--danger,#c2410c)}
  .coord-quiet{background:var(--panel,#fff)!important;color:var(--ink,#0d1b2e)!important;border:1px solid var(--line-strong,#cfd9e6)!important;
    padding:5px 10px!important;font-size:12px!important;box-shadow:none!important}
  .coord-x{background:transparent!important;color:var(--sub,#5a6b82)!important;border:0!important;box-shadow:none!important;font-size:20px!important;padding:2px 8px!important}
  .coord-force{display:flex;gap:6px;justify-content:flex-end;align-items:center;margin-top:6px}
  .coord-force input{min-width:220px}
  .coord-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
  #coord-toasts{position:fixed;right:18px;bottom:18px;display:grid;gap:8px;z-index:2147483000;max-width:min(420px,calc(100vw - 36px))}
  .coord-toast{display:flex;gap:10px;align-items:flex-start;padding:11px 12px;border-radius:var(--r-md,12px);background:var(--solid,#fff);
    color:var(--ink,#0d1b2e);border:1px solid var(--line-strong,#cfd9e6);border-left:4px solid var(--accent,#0d9488);box-shadow:var(--sh-2,0 8px 20px -10px rgba(0,0,0,.3));font-size:12.8px}
  .coord-toast[data-kind=lost],.coord-toast[data-kind=offline],.coord-toast[data-kind=warning]{border-left-color:var(--danger,#c2410c)}
  .coord-toast[data-kind=notice]{border-left-color:var(--accent,#2563eb)}
  .coord-toast p{margin:0;flex:1}
  .coord-banner{display:grid;gap:6px;margin:0 0 14px;padding:10px 12px;border-radius:var(--r-md,12px);border:1px solid color-mix(in srgb,var(--warn,#b45309) 38%,transparent);
    border-left:4px solid var(--warn,#b45309);background:color-mix(in srgb,var(--warn,#b45309) 10%,var(--solid,#fff));color:var(--ink,#0d1b2e);font-size:13px}
  .coord-banner div{display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap}
  .coord-banner p{margin:0;flex:1;min-width:240px}
  .coord-folder{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px}
  .coord-folder input{flex:1;min-width:260px}
  #coord-events{max-height:220px;overflow:auto}
  details#coord-events-wrap summary{cursor:pointer;color:var(--sub,#5a6b82);font-size:12.5px;margin-top:16px}
  `;

  function build() {
    document.head.append(make('style', { id: 'coord-style', text: css }));
    const summary = make('span', { id: 'coord-summary', text: 'Users & locks' });
    const detail = make('small', { id: 'coord-detail', text: 'Checking…' });
    const open = make('button', { type: 'button', id: 'coord-toggle', class: 'coord-open', 'aria-haspopup': 'dialog', onclick: show },
      make('span', { class: 'coord-dot', 'aria-hidden': 'true' }), make('span', {}, summary, detail));
    const side = make('section', { class: 'coord-side', 'aria-label': 'Users and locks' }, open);
    const aside = document.querySelector('aside');
    if (aside) aside.append(side); else { side.style.cssText = 'position:fixed;left:12px;bottom:12px;background:var(--sidebar,#0e1b2c);border-radius:12px;padding:4px'; document.body.append(side); }

    const dialog = make('dialog', { id: 'coord-dialog', 'aria-labelledby': 'coord-title' },
      make('div', { class: 'coord-body' },
        make('div', { class: 'coord-head' }, make('h2', { id: 'coord-title', text: 'Users & locks' }),
          make('button', { type: 'button', class: 'coord-x', 'aria-label': 'Close', text: '×', onclick: () => dialog.close() })),
        make('p', { id: 'coord-me', class: 'coord-muted' }),
        make('p', { id: 'coord-msg', class: 'coord-msg', role: 'status', 'aria-live': 'polite' }),
        make('h3', { text: 'Locks' }), make('div', { id: 'coord-locks' }),
        make('h3', { text: 'Who is working' }), make('div', { id: 'coord-users' }),
        make('h3', { text: 'Shared folder for locks' }), make('p', { id: 'coord-folder', class: 'coord-muted' }),
        make('div', { id: 'coord-folder-admin', hidden: '' },
          make('div', { class: 'coord-folder' },
            make('input', { type: 'text', id: 'coord-folder-path', maxlength: '400', 'aria-label': 'Shared folder for locks', placeholder: '\\\\server\\share\\Project17029' }),
            make('button', { type: 'button', class: 'coord-quiet', text: 'Test folder', onclick: () => folderAct('coord-shared-test') }),
            make('button', { type: 'button', class: 'coord-quiet', text: 'Save for this PC', onclick: () => folderAct('coord-shared-save') }),
            make('button', { type: 'button', class: 'coord-quiet', text: 'Use the data folder', onclick: () => folderAct('coord-shared-clear') })),
          make('p', { id: 'coord-folder-msg', class: 'coord-msg', role: 'status', 'aria-live': 'polite' })),
        make('h3', { text: 'Shared data' }), make('p', { id: 'coord-data', class: 'coord-muted' }),
        make('div', { class: 'coord-folder' },
          make('button', { type: 'button', id: 'coord-data-share', class: 'coord-quiet', hidden: '', text: "Share this PC's data in the shared folder", onclick: () => dataAct('coord-data-share') }),
          make('button', { type: 'button', id: 'coord-data-copy', class: 'coord-quiet', hidden: '', text: 'Save full copies now', onclick: () => dataAct('coord-data-copy') })),
        make('p', { id: 'coord-data-msg', class: 'coord-msg', role: 'status', 'aria-live': 'polite' }),
        make('details', { id: 'coord-events-wrap', hidden: '', ontoggle: () => refresh() },
          make('summary', { text: 'Recent lock events (administrators)' }), make('div', { id: 'coord-events' })),
        make('p', { class: 'coord-muted', text: 'One app at a time can change a subnominal. Everyone can still view it. If the app holding a lock stops responding for 30 seconds, the next person can continue.' })));
    dialog.addEventListener('close', () => { schedule(); open.focus(); });
    const ask = make('dialog', { id: 'coord-ask', 'aria-labelledby': 'coord-ask-title' },
      make('div', { class: 'coord-body' }, make('h2', { id: 'coord-ask-title', text: 'Request for access' }),
        make('p', { id: 'coord-ask-text' }),
        make('div', { class: 'coord-actions' },
          make('button', { type: 'button', text: 'Release now', onclick: () => answer('release') }),
          make('button', { type: 'button', class: 'coord-quiet', text: 'Release in 5 minutes', onclick: () => answer('later') }),
          make('button', { type: 'button', class: 'coord-quiet', text: 'Decline', onclick: () => answer('decline') }))));
    ask.addEventListener('cancel', ev => { ev.preventDefault(); answer('decline'); });
    document.body.append(dialog, ask, make('div', { id: 'coord-toasts', role: 'status', 'aria-live': 'polite' }));
  }

  function show() { const d = document.getElementById('coord-dialog'); if (!d.open) d.showModal(); refresh(); }
  function message(text, error) {
    const m = document.getElementById('coord-msg'); m.textContent = text || '';
    if (error) m.setAttribute('data-error', ''); else m.removeAttribute('data-error');
  }
  async function act(op, q, after) {
    try { message(await call(op, q)); if (after) after(); } catch (e) { message(e.message, true); }
    refresh();
  }

  async function folderAct(op) {
    const m = document.getElementById('coord-folder-msg');
    m.removeAttribute('data-error'); m.textContent = op === 'coord-shared-test' ? 'Testing the folder…' : 'Saving…';
    try { m.textContent = await call(op, { path: document.getElementById('coord-folder-path').value }); }
    catch (e) { m.textContent = e.message; m.setAttribute('data-error', ''); }
  }

  async function dataAct(op) {
    const m = document.getElementById('coord-data-msg');
    if (op === 'coord-data-share' && !confirm("Copy this PC's databases and files to the shared folder and share them with every PC that uses it?\n\nThis PC's own data folder is left unchanged.")) return;
    m.removeAttribute('data-error');
    m.textContent = op === 'coord-data-share' ? 'Copying the data to the shared folder. This can take several minutes; keep the app open…' : 'Saving full copies…';
    for (const id of ['coord-data-share', 'coord-data-copy']) document.getElementById(id).disabled = true;
    try { m.textContent = await call(op, {}); }
    catch (e) { m.textContent = e.message; m.setAttribute('data-error', ''); }
    finally { for (const id of ['coord-data-share', 'coord-data-copy']) document.getElementById(id).disabled = false; }
  }

  function dataText(d) {
    if (!d) return '';
    if (d.mode === 'local' && d.waiting) return `The shared folder ${d.root} holds a shared workspace. Close and reopen the app to work on it.`;
    if (d.mode === 'local') return d.can_share
      ? `Each PC keeps its own data. The shared folder ${d.root} holds no shared workspace yet: an administrator can share this PC's data there, so every PC that uses the folder sees the same uploads, pool and reports.`
      : "Each PC keeps its own data. To share it, an administrator sets a shared folder for locks above, saves it, reopens the app and then shares this PC's data.";
    const v = d.versions || {};
    const versions = ['inputs', 'pool', 'access'].map(k => `${k} ${v[k] ?? 0}`).join(', ');
    if (d.mode === 'offline') return `Shared workspace in ${d.root}. The last check for changes failed (${d.error}), so you may not see the latest changes and saves may be refused. The app keeps trying.`;
    return `Shared workspace in ${d.root}. This PC's copy was checked ${time(d.checked) || 'just now'} (versions: ${versions}).`
      + (d.last_from ? ` Last change from another PC: ${d.last_from}.` : '') + ' Screens show other PCs\' changes when you open or refresh them.'
      + (d.cache ? ` The full data is in the shared folder, in files of at most ${d.part_mb} MB; every save is written there first. This PC keeps a working copy (${d.cache_mb} MB in ${d.cache}) so screens stay fast; it is a cache that the shared folder rebuilds if it is deleted.` : '')
      + (d.lines ? ` Register lines (LG, RAF, EMD, Paid Seat, Reissue, CCD): ${d.lines.loaded} of ${d.lines.shared} files on this PC (${d.lines.mb} MB). A screen copies the files it needs the first time; files not used for ${d.idle_days} days, or beyond ${d.lines.limit_mb} MB, are dropped again.` : '');
  }

  function pageScopes() {
    const page = document.querySelector('.page:not([hidden])');
    const rule = page && PAGES[page.id];
    if (!rule) return [];
    if (Array.isArray(rule)) return rule;
    const out = new Set();
    for (const f of page.querySelectorAll('[name="sub"],[name="subs"]')) {
      if (f.closest('[hidden]')) continue;
      for (const v of String(f.value || '').toUpperCase().split(/[\s,;]+/)) if (/^M[0-9]{1,6}$/.test(v)) out.add('sub-' + v);
    }
    return [...out];
  }
  const who = account => window.person ? window.person(account) : account;  // the name its user entered
  function bannerLine(l) {
    const text = l.live
      ? `${l.label} is being changed by ${who(l.account)} on ${l.pc} since ${time(l.since)} (${l.activity}). You can view it; saving changes to it waits until it is released.`
      : `${l.label} is locked by ${who(l.account)} on ${l.pc}, whose app has not responded for ${l.age} seconds. ` +
        (l.takeover_in ? `You can continue in about ${l.takeover_in} seconds.` : 'You can continue now.');
    const row = make('div', {}, make('p', { text }));
    if (l.live && state.level !== 'viewer') {
      const asked = state.requested.includes(l.scope);
      row.append(make('button', Object.assign({ type: 'button', class: 'coord-quiet', text: asked ? 'Request sent' : 'Request access',
        onclick: async ev => { ev.target.disabled = true; try { toast({ kind: 'reply', text: await call('coord-request', { scope: l.scope }) }); } catch (e) { toast({ kind: 'lost', text: e.message }); } refresh(); } },
        asked ? { disabled: '' } : {})));
    }
    return row;
  }
  function banner() {
    const page = document.querySelector('.page:not([hidden])');
    let box = document.getElementById('coord-banner');
    const wanted = state ? pageScopes() : [];
    const others = state ? state.leases.filter(l => !l.mine && wanted.includes(l.scope)) : [];
    if (!page || !others.length) { if (box) box.remove(); return; }
    if (!box) box = make('div', { id: 'coord-banner', class: 'coord-banner', role: 'status', 'aria-live': 'polite' });
    if (box.parentElement !== page) page.prepend(box);
    // Redraw only when something shown changes, so a button is never replaced under the pointer.
    const key = JSON.stringify([state.level, others.map(l => [l.scope, l.number, l.account, l.pc, l.live, l.live ? 0 : l.age, l.takeover_in,
      state.requested.includes(l.scope)])]);
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.replaceChildren(...others.map(bannerLine));
  }

  window.toast = text => toast({ kind: 'notice', text });
  window.dataText = d => dataText(d);
  function toast(n) {
    const box = document.getElementById('coord-toasts');
    const t = make('div', { class: 'coord-toast', 'data-kind': n.kind || '' }, make('p', { text: n.text }),
      make('button', { type: 'button', class: 'coord-x', 'aria-label': 'Dismiss', text: '×', onclick: () => t.remove() }));
    box.append(t);
    if (!['lost', 'offline', 'notice', 'warning'].includes(n.kind)) setTimeout(() => t.remove(), 15000);
    while (box.children.length > 4) box.firstChild.remove();
  }

  function table(headers, rows) {
    return make('table', { class: 'coord-table' }, make('thead', {}, make('tr', {}, ...headers.map(h => make('th', { scope: 'col', text: h })))),
      make('tbody', {}, ...rows));
  }

  function lockRow(l, s) {
    const actions = make('td', { class: 'coord-act' });
    let status;
    if (l.mine) {
      status = make('span', { class: 'coord-tag', 'data-kind': 'live', text: 'Yours' });
      const held = s.held.find(h => h.scope === l.scope);
      if (held && held.sticky && !held.busy) actions.append(make('button', { type: 'button', class: 'coord-quiet', text: 'Release', onclick: () => act('coord-leave', {}) }));
    } else if (l.live) {
      status = make('span', { class: 'coord-tag', 'data-kind': 'live', text: 'Active' });
      if (s.level !== 'viewer') {
        const asked = s.requested.includes(l.scope);
        actions.append(make('button', Object.assign({ type: 'button', class: 'coord-quiet', text: asked ? 'Requested' : 'Request access',
          onclick: () => act('coord-request', { scope: l.scope }) }, asked ? { disabled: '' } : {})));
      }
    } else {
      status = make('span', { class: 'coord-tag', 'data-kind': 'stale', text: l.takeover_in ? `No response for ${l.age} s` : 'Not responding: free to continue' });
    }
    if (s.admin && !l.mine) {
      const reason = make('input', { type: 'text', maxlength: '500', 'aria-label': 'Reason for forced release of ' + l.label, placeholder: 'Reason for forced release' });
      const form = make('div', { class: 'coord-force', hidden: '' }, reason,
        make('button', { type: 'button', class: 'coord-quiet', text: 'Confirm', onclick: () => act('coord-force', { scope: l.scope, reason: reason.value }) }));
      actions.append(' ', make('button', { type: 'button', class: 'coord-quiet', text: 'Force release',
        onclick: () => { form.hidden = !form.hidden; if (!form.hidden) reason.focus(); } }), form);
    }
    return make('tr', {}, make('td', {}, make('strong', { text: l.label })), make('td', { text: who(l.account) + ' · ' + l.pc }),
      make('td', { text: l.activity }), make('td', { text: time(l.since) }), make('td', {}, status), actions);
  }

  function render(s) {
    if (s.names && window.setNames) window.setNames(s.names);
    const others = s.sessions.filter(x => x.live && !x.me).length;
    const open = document.getElementById('coord-toggle');
    document.getElementById('coord-summary').textContent = 'Users & locks';
    document.getElementById('coord-detail').textContent = s.offline ? 'Shared folder unreachable'
      : `${others + 1} online · ${s.leases.length} ${s.leases.length === 1 ? 'lock' : 'locks'}` + (s.requests.length ? ' · request waiting' : '');
    if (s.offline || s.requests.length) open.setAttribute('data-alert', ''); else open.removeAttribute('data-alert');
    for (const n of s.notices) toast(n);
    banner();
    if (!asking) {
      const r = s.requests.find(x => !answered.has(x.scope + ':' + x.session));
      if (r) prompt(r);
    }
    const d = document.getElementById('coord-dialog');
    if (!d.open) return;
    document.getElementById('coord-me').textContent = `Signed in as ${who(s.me.account)} on ${s.me.pc}.`;
    const locks = document.getElementById('coord-locks');
    locks.replaceChildren(s.leases.length ? table(['Lock', 'Held by', 'Activity', 'Since', 'Status', ''], s.leases.map(l => lockRow(l, s)))
      : make('p', { class: 'coord-empty', text: 'Nothing is locked. Locks are taken while someone changes a subnominal or a shared setting.' }));
    const users = document.getElementById('coord-users');
    users.replaceChildren(table(['User', 'PC', 'Screen', 'Status', 'Locks'], s.sessions.map(x => make('tr', {},
      make('td', {}, x.me ? make('strong', { text: who(x.account) + ' (you)' }) : who(x.account)), make('td', { text: x.pc }),
      make('td', { text: screenName(x.screen) }),
      make('td', {}, make('span', { class: 'coord-tag', 'data-kind': x.live ? 'live' : 'stale',
        text: x.live ? (x.idle >= 300 ? `Idle ${Math.floor(x.idle / 60)} min` : 'Active') : `No response for ${x.age} s` })),
      make('td', { text: String(x.leases) })))));
    const where = s.folder || { path: '', source: 'data folder', network: false };
    document.getElementById('coord-folder').textContent = where.source.startsWith('data folder')
      ? `Locks are kept in this PC's data folder (${where.path}), so only apps that use this data folder share them.`
      : `Locks are kept in ${where.path}, ${where.network ? 'a network folder' : 'a local folder'}, set by ${where.source}. Every PC that should share locks must use the same folder.`;
    const folderAdmin = document.getElementById('coord-folder-admin');
    if (folderAdmin.hidden && s.admin) {
      folderAdmin.hidden = false;
      if (!where.source.startsWith('data folder')) document.getElementById('coord-folder-path').value = where.path.replace(/[\\/]coord$/, '');
    }
    document.getElementById('coord-data').textContent = dataText(s.data);
    document.getElementById('coord-data-share').hidden = !(s.admin && s.data && s.data.mode === 'local' && s.data.can_share);
    document.getElementById('coord-data-copy').hidden = !(s.admin && s.data && s.data.mode === 'shared');
    const wrap = document.getElementById('coord-events-wrap');
    wrap.hidden = !s.admin;
    if (s.events) document.getElementById('coord-events').replaceChildren(s.events.length ? table(['Time', 'Event', 'Lock', 'By', 'Detail'],
      s.events.map(e => make('tr', {}, make('td', { text: time(e.at) }), make('td', { text: e.event }),
        make('td', { text: (e.scope || '').replace(/^sub-/, '') }), make('td', { text: who(e.account) + ' · ' + e.pc }),
        make('td', { text: e.reason || e.activity || (e.previous ? 'from ' + e.previous.account : '') || e.holder || '' }))))
      : make('p', { class: 'coord-empty', text: 'No lock events yet this month.' }));
  }

  function prompt(r) {
    asking = r;
    document.getElementById('coord-ask-text').textContent = `${who(r.account)} on ${r.pc} asks for ${r.label}. If you release it, preview again before committing anything there.`;
    const d = document.getElementById('coord-ask'); if (!d.open) d.showModal();
  }
  async function answer(decision) {
    const r = asking; if (!r) return;
    answered.add(r.scope + ':' + r.session); asking = null;
    document.getElementById('coord-ask').close();
    try { toast({ kind: 'reply', text: await call('coord-reply', { scope: r.scope, session: r.session, decision }) }); }
    catch (e) { toast({ kind: 'reply', text: e.message }); }
    refresh();
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const d = document.getElementById('coord-dialog'), wrap = document.getElementById('coord-events-wrap');
      state = await call('coord-status', { page: visiblePage(), idle: String(Math.floor((Date.now() - lastInput) / 1000)),
        events: d.open && wrap.open ? '1' : '0', data: d.open ? '1' : '0' });
      render(state);
      if (window.rightsChanged) window.rightsChanged(state.rights);
      document.dispatchEvent(new CustomEvent('connection', { detail: state }));
      const pool = state.data && state.data.versions ? state.data.versions.pool : 0;
      if (pool !== seenPool) { seenPool = pool; if (window.poolChanged) window.poolChanged(); }
    } catch (e) {
      const detail = document.getElementById('coord-detail');
      if (detail) detail.textContent = /not enabled/.test(e.message) ? 'Not available' : 'Status unavailable';
      if (/not enabled/.test(e.message) && window.rightsChanged) window.rightsChanged('');
    }
    schedule();
  }
  function schedule() {
    clearTimeout(timer);
    const page = document.querySelector('.page:not([hidden])');
    const fast = document.getElementById('coord-dialog').open || (page && PAGES[page.id]);
    timer = setTimeout(refresh, fast ? POLL_OPEN : POLL_CLOSED);
  }

  function watchPages() {
    currentPage = visiblePage();
    const changed = () => {
      const now = visiblePage();
      if (now === currentPage) return;
      currentPage = now;
      banner();
      if (state && state.held.some(h => h.sticky && !h.busy)) call('coord-leave', {}).catch(() => {}).finally(refresh);
    };
    const obs = new MutationObserver(changed);
    for (const p of document.querySelectorAll('.page')) obs.observe(p, { attributes: true, attributeFilter: ['hidden'] });
  }

  function start() {
    build();
    for (const ev of ['keydown', 'pointerdown', 'wheel', 'input']) window.addEventListener(ev, () => { lastInput = Date.now(); }, { passive: true, capture: true });
    watchPages();
    let typing = null;
    document.addEventListener('input', ev => {
      if (ev.target && ev.target.matches && ev.target.matches('[name="sub"],[name="subs"]')) { clearTimeout(typing); typing = setTimeout(banner, 250); }
    }, true);
    document.addEventListener('change', ev => { if (ev.target && ev.target.matches && ev.target.matches('[name="sub"],[name="subs"]')) banner(); }, true);
    refresh();
  }
  function whenReady() {
    if (api()) { start(); return; }
    let tries = 0;
    const check = () => { if (api()) { window.removeEventListener('pywebviewready', check); clearInterval(iv); start(); } else if (++tries > 600) clearInterval(iv); };
    const iv = setInterval(check, 100);
    window.addEventListener('pywebviewready', check);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', whenReady); else whenReady();
})();
