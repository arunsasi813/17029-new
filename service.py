"""Maintenance and new versions as the page sees them: the operations of the screen Admin panel > Maintenance and updates, what every page is told,
and the plain window that is shown in place of the app when an old version may not be used any more.

The rules are in maintenance.py and updates.py. gate() stands before every operation of desktop.Bridge.
"""
import json
import logging
import threading
import time
from html import escape
from pathlib import Path

import branding
import maintenance
import people
import updates
import version

ADMIN = ('service-detail', 'maintenance-save', 'maintenance-extend', 'maintenance-say', 'maintenance-end', 'maintenance-through', 'release-pick', 'release-own', 'release-publish', 'release-withdraw')
EVERYONE = ('update-start', 'update-state', 'update-save', 'service-seen')
# What a disconnected app still does although it is no reading: its own settings, and what these screens need.
LOCAL = {'job', 'jobs-now', 'jobs-all', 'job-stop', 'preferences', 'save-preferences', 'appearance', 'save-appearance', 'settings-status', 'coord-status', 'coord-leave', 'open-tab', *ADMIN, *EVERYONE}
# What an old version still does when a new one is required.
FREE = LOCAL | {'names'}


WAIT = 1.5  # seconds a click waits for the shared folder at most


class Desk:
    """The state of both for one running app."""

    def __init__(self, bridge, args=()):
        self.b, self.watch = bridge, maintenance.Watch(bridge)
        self.updater = updates.Updater(args, self._leave)
        self.release, self._at, self.picked = {}, 0.0, None
        self._once, self._looking = threading.Lock(), None
        self.seen = set()  # what the page told already: it is loaded anew with every tab
        self.came = {}  # what is new in this version, to be told once

    def look(self, force=False):
        """Read what the shared folder says, when it is time. It can take long to answer, or not answer at all: a click does not wait for that."""
        if force:
            return self._look()
        with self._once:
            if self._looking and self._looking.is_alive() or self._at and time.monotonic() - self._at < (2.0 if self.watch.leaving else maintenance.LOOK):
                return
            self._at = time.monotonic()
            self._looking = threading.Thread(target=self._look, name='notices', daemon=True)
            self._looking.start()
        self._looking.join(WAIT)

    def _look(self):
        try:
            self.watch.look()
            try:
                self.release = updates.wanted(self.watch.base)
            except OSError:
                pass  # the folder is away, or the file is being replaced: what was known holds
        except Exception:
            logging.exception('The notices of the shared folder could not be read')

    def must(self):
        return bool(self.release.get('required'))

    def gate(self, op, writes):
        """Refuse what cannot be done now. writes: whether op changes something."""
        self.look()
        if self.must() and op not in FREE:
            raise ValueError(f'Version {self.release["version"]} of the app is required. Install it to go on: this version ({version.current()}) cannot be used any more.')
        if writes and op not in LOCAL and self.updater.state['state'] in ('running', 'done'):
            raise ValueError('The new version is being installed. This window closes when it is open; go on there.')
        self.watch.check(writes and op not in LOCAL)

    def told(self):
        self.look()
        r, (came, self.came) = self.release, (self.came, {})
        return dict(came=came or None, seen=sorted(self.seen), maintenance=self.watch.told(), version=version.current(), update=self.updater.state, installs=updates.home() is not None,
                    release={k: r.get(k) for k in ('version', 'details', 'notes', 'required', 'by', 'at', 'size')} if r else None)

    def _leave(self):
        """The new version runs: close this window."""
        time.sleep(1.5)
        try:
            self.b._window.destroy()
        except Exception:
            logging.exception('The window could not be closed after the update')


def run(b, op, q):
    """One of ADMIN or EVERYONE. The rights are checked before."""
    d = b._desk
    base, actor = d.watch.base, b._actor
    if op == 'update-start':
        d.look(force=True)
        if not d.release:
            raise ValueError('No newer version is published.')
        busy = b._busy()
        if busy:
            import jobs
            raise ValueError(f'{jobs.called(busy[0]["op"])} is still running. Install the new version when it is finished.')
        return d.updater.start(base, d.release)
    if op == 'update-state':
        return dict(d.updater.state, notes=list(version.NOTES))
    if op == 'service-seen':
        if len(d.seen) < 500:
            d.seen.add(str(q.get('key') or '')[:200])
        return None
    if op == 'update-save':
        d.look(force=True)
        if not d.release:
            raise ValueError('No newer version is published.')
        dest = b._dialog(save=True, filename=updates.NAME)
        return b._start(_unshared(lambda: dict(name=Path(updates.fetch(base, d.release, dest, lambda text, part=None: b._say(text))).name))) if dest else None
    if op == 'service-detail':
        return detail(b)
    if op == 'maintenance-save':
        maintenance.schedule(base, actor, b._coord.pc, q.get('start', ''), q.get('minutes', ''), q.get('reason', ''), q.get('auto') == '1')
    elif op == 'maintenance-extend':
        maintenance.extend(base, actor, q.get('minutes', ''))
    elif op == 'maintenance-say':
        maintenance.say(base, actor, q.get('text', ''))
    elif op == 'maintenance-end':
        maintenance.end(base, actor)
    elif op == 'maintenance-through':
        d.watch.go_through()
    elif op in ('release-pick', 'release-own'):
        if op == 'release-own':
            path = updates.own()
            if path is None:
                raise ValueError('This app runs from its source files. Choose the EXE instead.')
        else:
            path = b._dialog(slot='New version')
        if not path:
            return None
        d.picked = updates.program(path)
        old = updates.latest(base)
        return dict({k: v for k, v in d.picked.items() if k != 'path'}, published=old.get('version', ''), current=version.current())
    elif op == 'release-publish':
        if not d.picked or d.picked['version'] != q.get('version'):
            raise ValueError('Choose the EXE of the new version first.')
        picked = d.picked

        def work():
            r = updates.publish(base, picked['path'], q.get('details', ''), q.get('notes', ''), q.get('required') == '1', actor, lambda done: b._say(f'Copying to the shared folder: {round(done * 100)}%'))
            d.picked = None
            d.look(force=True)
            return dict(version=r['version'], required=r['required'])
        return b._start(_unshared(work))
    elif op == 'release-withdraw':
        r = updates.withdraw(base)
        d.release = {}
        d.look(force=True)
        return dict(detail(b), said=f'Version {r["version"]} is not offered any more.')
    d.look(force=True)
    return detail(b)


def _unshared(work):
    work.saves_itself = True  # nothing of it is in the databases of the workspace
    return work


def detail(b):
    """Everything the screen of the administrators shows."""
    d = b._desk
    notice = d.watch.notice
    try:
        published = updates.latest(d.watch.base)
    except OSError:
        published = {}
    status = b._coord._sessions() if not b._coord.paused else []
    return dict(d.told(), shared=d.watch.shared, folder=str(d.watch.base), before=notice.get('before', []) if d.watch.phase else maintenance._before(notice), log=notice.get('log', []) if d.watch.phase else [],
                published={k: v for k, v in published.items() if k != 'sha256'} or None,
                sessions=[dict(account=s.get('account', ''), pc=s.get('pc', ''), me=bool(s.get('me')), live=bool(s.get('live')), version=s.get('version') or '', idle=s.get('idle', 0), started=s.get('started', '')) for s in status if s.get('live')],
                exe=str(updates.home() or ''))


def clock(iso):
    """A moment of a notice as the clock of this PC shows it."""
    at = maintenance._time(iso).astimezone()
    return at.strftime('%H:%M' if at.date() == maintenance.now().astimezone().date() else '%H:%M on %d %b')


# ---- before the app opens ----------------------------------------------------------------------------------

def held(base, account):
    """The notice when maintenance keeps this person out now, else {}."""
    try:
        notice = maintenance.read(base)
    except OSError:
        return {}
    return notice if maintenance.phase(notice) == 'running' and notice.get('by') != account else {}


def offered(base):
    try:
        return updates.wanted(base)
    except OSError:
        return {}


PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<title>Project 17029</title><style>{css}
main{{max-width:40rem}}h2{{font-size:1rem;margin:1.1rem 0 .4rem}}ul{{margin:0 0 1rem;padding-left:1.2rem;max-height:17rem;overflow:auto}}li{{margin:.25rem 0}}
.go{{display:flex;flex-wrap:wrap;gap:.6rem;margin-top:1.2rem}}button{{font:inherit;padding:.5rem 1rem;border-radius:9px;border:1px solid var(--line);background:transparent;color:inherit;cursor:pointer}}
button.main{{background:var(--mark);border-color:var(--mark);color:#fff;font-weight:600}}@media (prefers-color-scheme:dark){{button.main{{color:#0d1420}}}}button:disabled{{opacity:.55;cursor:default}}
#said:empty{{display:none}}#said{{margin-top:1rem}}.done{{height:5px;border-radius:5px;background:var(--line);overflow:hidden;margin-top:1rem}}.done i{{display:block;height:100%;width:0;background:var(--mark);transition:width .3s}}</style></head>
<body><main>{logo}<h1>{title}</h1><p>{text}</p>{details}<h2>What is new in version {version}</h2><ul>{notes}</ul>
<div class="done" id="bar" hidden><i></i></div><p id="said" role="status" aria-live="polite"></p><div class="go"><button class="main" id="go">Update now</button><button id="save" hidden>Save the new version in another folder</button><button id="close">Close</button></div></main>
<script>const $=i=>document.getElementById(i),api=()=>window.pywebview&&window.pywebview.api;
async function look(){{const s=await api().state();$('said').textContent=s.text;$('bar').hidden=s.part==null;$('bar').firstChild.style.width=Math.round((s.part||0)*100)+'%';if(s.state==='running')return setTimeout(look,300);if(s.state==='failed'){{$('go').disabled=$('close').disabled=false;$('go').textContent='Try again';$('save').hidden=false;}}}}
$('go').onclick=async()=>{{if(!api())return;$('go').disabled=$('close').disabled=true;await api().update();look();}};
$('save').onclick=async()=>{{const t=await api().save();if(t)$('said').textContent=t;}};$('close').onclick=()=>api()&&api().close();</script></body></html>"""


def page(release, text):
    """The window in place of the app: what is new, and one button."""
    whole = branding.page('x', 'x')
    logo = whole[whole.index('<main'):].split('>', 1)[1].split('<h1>')[0]
    title = 'A new version of the app is required' if release.get('required') else 'A new version of the app is there'
    return PAGE.format(css=branding.PAGE_CSS, logo=logo, title=escape(title), text=escape(text), details=f'<p>{escape(release["details"])}</p>' if release.get('details') else '', version=escape(release['version']),
                       notes=''.join(f'<li>{escape(x)}</li>' for x in release.get('notes', [])))


class Gate:
    """What the buttons of page() do."""

    def __init__(self, base, release, args):
        self._base, self._release, self._window = base, release, None
        self._updater = updates.Updater(args, self._done)

    def _done(self):
        time.sleep(1.2)
        self._window.destroy()

    def update(self):
        return self._updater.start(self._base, self._release)

    def state(self):
        return self._updater.state

    def save(self):
        import webview
        chosen = self._window.create_file_dialog(webview.SAVE_DIALOG, save_filename=updates.NAME, file_types=('Program (*.exe)',))
        if not chosen:
            return ''
        try:
            path = updates.fetch(self._base, self._release, chosen if isinstance(chosen, str) else chosen[0])
        except ValueError as exc:
            return str(exc)
        return f'Saved as {path}. Close this window and start it from there.'

    def close(self):
        self._window.destroy()


def show_gate(base, release, args, text):
    """Show page() until it is closed."""
    import webview
    gate = Gate(base, release, args)
    gate._window = webview.create_window('Project 17029 | New version', html=page(release, text), js_api=gate, width=760, height=620)
    webview.start(gui='edgechromium', debug=False, http_server=False)
    updates.closed()
    return 0
