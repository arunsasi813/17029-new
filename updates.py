"""New versions of the app, handed out through the shared folder.

    <shared folder>/app/version.json                     the published version: number, improvements, mandatory or optional
    <shared folder>/app/<version>/Project_17029_Desktop.exe

An administrator publishes an EXE once. Every other app then tells its user, who installs it with one click; when it is mandatory, the old
version cannot be used any more. A running program cannot be replaced on Windows, so it goes in these steps (install() in the old app, taken_over()
in the new one):

    1. The new EXE is copied beside the old one under a name of its own, "<name> <version>.exe", and compared with what was published.
    2. A small file (record()) says what is going on, and with which settings the old app was started. The new app is started with it.
    3. The new app says there that it runs. The old one closes. Until here nothing was changed: if the new one does not start, it is removed
       again and the old one goes on.
    4. The new app puts a copy of itself in the place of the old one, so that shortcuts stay valid. At the next start the file of step 1 goes.
"""
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import coord
import version
from maintenance import FOLDER

FILE, NAME = 'version.json', 'Project_17029_Desktop.exe'
START = 180.0   # seconds the new app may take to start: a virus scanner reads all of it first
CLOSE = 20.0    # seconds the new app waits for the old one to close before it opens the data
REPLACE = 900.0  # seconds it tries to take the place of the old one
NOTE_LINES, NOTE_LENGTH = 40, 400


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


# ---- what is published -----------------------------------------------------------------------------------

def folder(base):
    return Path(base) / FOLDER


def latest(base):
    """The published version, {} for none. Raises OSError when the folder cannot be reached."""
    try:
        r = json.loads((folder(base) / FILE).read_text(encoding='utf-8'))
        version.parse(r['version'])
        if not re.fullmatch('[0-9a-f]{64}', r['sha256']) or Path(r['file']).name != r['file'] or not isinstance(r['size'], int):
            raise ValueError('damaged')
        return r
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise OSError('The list of versions cannot be read.') from None


def wanted(base):
    """The published version when it is newer than this app, else {}."""
    r = latest(base)
    return r if r and version.newer(r['version'], version.current()) else {}


def program(path):
    """What an EXE is that somebody chose: dict(path, version, notes, size). Raises ValueError when it is not this app."""
    path = Path(path)
    if path.suffix.lower() != '.exe' or not path.is_file():
        raise ValueError('Choose the new version of the app, an .exe file.')
    said = version.of(path)
    if said['product'] != version.PRODUCT or not said['version']:
        raise ValueError(f'{path.name} is not a version of this app, or one from before versions had numbers (2026.12.1).')
    version.parse(said['version'])
    return dict(path=str(path), name=path.name, version=said['version'], notes=said['notes'], size=path.stat().st_size)


def _notes(text):
    lines = [' '.join(x.strip(' \t-•*').split()) for x in (text if isinstance(text, list) else str(text or '').splitlines())]
    lines = [x for x in lines if x]
    if not lines or len(lines) > NOTE_LINES or any(len(x) > NOTE_LENGTH for x in lines):
        raise ValueError(f'Write what is new, one improvement per line: 1 to {NOTE_LINES} lines of at most {NOTE_LENGTH} characters.')
    return lines


def _copy(source, target, say=lambda done: None):
    """Copy a file and return its SHA-256."""
    digest, done, size = hashlib.sha256(), 0, max(1, os.path.getsize(source))
    with open(source, 'rb') as src, open(target, 'wb') as out:
        while block := src.read(1024 * 1024):
            digest.update(block)
            out.write(block)
            done += len(block)
            say(done / size)
    return digest.hexdigest()


def publish(base, path, details, notes, required, actor, say=lambda done: None):
    """Hand out a version to every PC that uses this shared folder."""
    given, details = program(path), ' '.join(str(details or '').split())[:300]
    lines, old = _notes(notes), latest(base)
    if old and version.newer(old['version'], given['version']):
        raise ValueError(f'Version {old["version"]} is published already, and it is newer than {given["version"]}.')
    here = folder(base) / given['version']
    here.mkdir(parents=True, exist_ok=True)
    part = here / (NAME + '.part')
    try:
        sha = _copy(path, part, say)
        if not (old and old['version'] == given['version'] and old['sha256'] == sha and (here / NAME).is_file()):
            os.replace(part, here / NAME)
    finally:
        part.unlink(missing_ok=True)
    r = dict(version=given['version'], file=NAME, sha256=sha, size=given['size'], details=details, notes=lines, required=bool(required), by=actor, at=now(),
             before=[{k: old[k] for k in ('version', 'required', 'by', 'at')}, *old.get('before', [])][:20] if old and old['version'] != given['version'] else old.get('before', []) if old else [])
    coord._write(folder(base) / FILE, r)
    _tidy(base, given['version'])
    return r


def _tidy(base, keep=''):
    """Only the published version stays on the shared folder."""
    try:
        for x in folder(base).iterdir():
            if x.is_dir() and x.name != keep and re.fullmatch(r'[0-9.]+', x.name):
                shutil.rmtree(x, ignore_errors=True)
    except OSError:
        pass


def withdraw(base):
    r = latest(base)
    if not r:
        raise ValueError('No version is published.')
    (folder(base) / FILE).unlink(missing_ok=True)
    _tidy(base)
    return r


def news(folder_, r):
    """What is new, to be told once on this PC: after an update (r: its record), or when somebody put a new EXE in place by hand. folder_: the data folder."""
    seen, now_ = Path(folder_) / 'last-version.txt', version.current()
    try:
        was = seen.read_text(encoding='utf-8').strip()
    except OSError:
        was = ''
    if was == now_:
        return {}
    try:
        seen.write_text(now_, encoding='utf-8')
    except OSError:
        return {}
    return dict(version=now_, before=r.get('before') or was, details=r.get('details', ''), notes=r.get('notes') or list(version.NOTES))


# ---- installing it on this PC ----------------------------------------------------------------------------

def record():
    return Path(os.environ.get('LOCALAPPDATA') or str(Path.home() / '.local' / 'share')) / 'Project17029' / 'update.json'


def _read(path=None):
    try:
        r = json.loads(Path(path or record()).read_text(encoding='utf-8'))
        return r if isinstance(r, dict) else {}
    except (OSError, ValueError):
        return {}


def _note(r, **more):
    r.update(more)
    path = Path(r['record'])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(r), encoding='utf-8')
    coord._retry(lambda: os.replace(tmp, path))
    return r


def own():
    """The program file this app runs from, or None when it runs from its source."""
    return Path(sys.executable) if getattr(sys, 'frozen', False) else None


def home():
    """Where the app has its place: the file it was started from, or, for a version that just took over, that of the one before it."""
    me, r = own(), _read()
    return Path(r['home']) if me and r.get('new') and Path(r['new']) == me else me


def command(path):
    """How a program file is started."""
    return [str(path)]


def _start(path, args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('_PYI', '_MEI'))}
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'  # it unpacks itself, in place of using what this one unpacked
    flags = dict(creationflags=0x00000008 | 0x00000200) if sys.platform == 'win32' else dict(start_new_session=True)  # it lives on when this one closes
    return subprocess.Popen([*command(path), *args], env=env, cwd=str(Path(path).parent), close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)


def fetch(base, release, target, say=lambda text, part=None: None):
    """Copy the published program to target and compare it with what was published."""
    target, part = Path(target), Path(str(target) + '.part')
    source = folder(base) / release['version'] / release['file']
    try:
        if shutil.disk_usage(target.parent).free < release['size'] * 2 + 50 * 1048576:
            raise ValueError(f'There is not enough room on the drive of {target.parent}. The new version needs {release["size"] * 2 // 1048576 + 50} MB.')
        sha = _copy(source, part, lambda done: say('Copying the new version', done * .8))
        say('Checking the copy', .85)
        if sha != release['sha256']:
            raise ValueError('The copy is not what was published. Try again; if it stays so, ask an administrator to publish the version again.')
        os.replace(part, target)
    except FileNotFoundError as exc:
        raise ValueError('The new version is not on the shared folder any more. Ask an administrator to publish it again.') from exc
    except PermissionError as exc:
        raise ValueError(f'You cannot write in {target.parent}, where the app is. Save the new version in another folder and start it from there.') from exc
    except OSError as exc:
        raise ValueError(f'The new version could not be copied ({exc.strerror or exc}). Try again.') from exc
    finally:
        part.unlink(missing_ok=True)
    return target


def install(base, release, args=(), say=lambda text, part=None: None):
    """Steps 1 to 3: get the new version and start it. When this returns, the old app has to close. Raises ValueError when it is still the old one."""
    place = home()
    if place is None:
        raise ValueError('This app runs from its source files. Only the EXE updates itself.')
    new, last = place.with_name(f'{place.stem} {release["version"]}.exe'), _read()
    left = [x for x in {*last.get('left', []), last.get('new')} - {None, str(new)} if os.path.exists(x)]  # of an update after which the app was not started again yet
    fetch(base, release, new, say)
    r = _note(dict(record=str(record()), state='new', version=release['version'], before=version.current(), home=str(place), new=str(new), old=str(own()), pid=os.getpid(), at=now(),
                   args=list(args), left=left, notes=release.get('notes', []), details=release.get('details', '')))
    say('Starting the new version', .9)
    try:
        started = _start(new, [*args, '--updated', r['record']])
    except OSError as exc:
        _drop(new)
        raise ValueError(f'The new version could not be started ({exc.strerror or exc}). You still have the version before it.') from exc
    end = time.monotonic() + START
    while time.monotonic() < end:
        if _read(r['record']).get('state') not in (None, 'new'):
            return new
        if started.poll() is not None and started.returncode:
            break
        time.sleep(.2)
    else:
        started.kill()
    _note(r, state='failed')
    _drop(new)
    raise ValueError('The new version did not start on this PC, so you still have the version before it. A virus scanner can be the reason; ask IT, or an administrator of the workspace.')


def closed():
    """The old app: everything is closed, the new one can open the data."""
    r = _read()
    if r.get('pid') == os.getpid() and r.get('state') == 'started':
        _note(r, state='closed')


def _drop(path, seconds=5.0):
    """Remove a program file; one that still runs cannot be."""
    end = time.monotonic() + seconds
    while True:
        try:
            Path(path).unlink(missing_ok=True)
            return True
        except OSError:
            if time.monotonic() >= end:
                return False
        time.sleep(.3)


def taken_over(path, begin=True):
    """The new app, first thing: say that it runs, and wait until the old one is closed. Returns the record, {} when this is not an update.
    begin: go on with step 4 in the background."""
    r = _read(path)
    me = own()
    if not r or not me or Path(r.get('new', '')) != me:
        return {}
    _note(r, state='started')
    end = time.monotonic() + CLOSE
    while time.monotonic() < end and _read(path).get('state') == 'started':
        time.sleep(.1)
    if begin:
        threading.Thread(target=settle, args=(r,), name='update', daemon=True).start()
    return r


def settle(r, seconds=REPLACE):
    """Step 4: take the place of the old program. It can be replaced once no window of it is open any more."""
    place, new = Path(r['home']), Path(r['new'])
    part = Path(str(place) + '.part')
    try:
        _copy(new, part)
        end = time.monotonic() + seconds
        while True:
            try:
                os.replace(part, place)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise
            time.sleep(.5)
        _note(r, state='done')
        logging.info('Version %s took the place of version %s', r['version'], r['before'])
        return True
    except OSError as exc:
        logging.warning('The program of the old version could not be replaced: %s', exc)
        _note(r, state='waiting')
        return False
    finally:
        part.unlink(missing_ok=True)


def tidy():
    """At a usual start: remove the copy the last update was started from."""
    r, me = _read(), own()
    new = Path(r['new']) if r.get('new') else None
    if not me or not new or new == me or Path(r.get('home', '')) != me:
        return False
    ours = [p for p in (new, *map(Path, r.get('left') or [])) if re.fullmatch(re.escape(me.stem) + r' [0-9.]+\.exe', p.name) and p.parent == me.parent]
    if ours and all([_drop(p, 1.0) for p in ours]):
        record().unlink(missing_ok=True)
        return True
    return False


class Updater:
    """One installation at a time, with what the page shows of it. done: called when the new app runs, to close this one."""

    def __init__(self, args=(), done=lambda: None):
        self.args, self.done, self._lock = list(args), done, threading.Lock()
        self.state = dict(state='', text='', part=None)

    def _run(self, base, release):
        try:
            install(base, release, self.args, lambda text, part=None: self.state.update(text=text, part=part))
        except Exception as exc:
            if not isinstance(exc, ValueError):
                logging.exception('The update failed')
            self.state = dict(state='failed', text=str(exc) if isinstance(exc, ValueError) else 'The update failed. You still have the version before it. See desktop.log.', part=None)
            return
        self.state = dict(state='done', text='The new version is open. This window closes.', part=1)
        self.done()

    def start(self, base, release):
        with self._lock:
            if self.state['state'] == 'running':
                return self.state
            self.state = dict(state='running', text='Copying the new version', part=0)
        threading.Thread(target=self._run, args=(base, release), name='update', daemon=True).start()
        return self.state


def check(base, handed=None):
    """--update-test: install what is published in a folder without a window, for build_windows.py. Each step says how it went in result.json."""
    base = Path(base)
    os.environ['LOCALAPPDATA'] = str(base / 'local')
    said = base / 'result.json'
    if handed:  # the new version
        r = taken_over(handed, begin=False)
        ok = bool(r) and settle(r, 60)
        said.write_text(json.dumps(dict(ran=version.current(), before=r.get('before'), replaced=ok)), encoding='utf-8')
        return 0 if ok else 1
    if tidy():
        said.write_text(json.dumps(dict(ran=version.current(), tidied=True)), encoding='utf-8')
        return 0
    try:
        install(base, wanted(base), ['--update-test', str(base)])
    except Exception as exc:
        said.write_text(json.dumps(dict(ran=version.current(), error=str(exc))), encoding='utf-8')
        return 1
    closed()
    return 0
