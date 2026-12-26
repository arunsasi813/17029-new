"""Write locks (leases) and presence heartbeats kept as small files in a shared folder.

Folder layout under the coordination root:
  presence/<session>.json               rewritten every heartbeat, only by its own session
  leases/<scope>/<shard>/<number>       one file per lease number, created only if absent
  leases/<scope>/<shard>/<number>.free  written when that lease number ends
  requests/<scope>/<session>.json       a request for access; <session>.reply.json is the answer
  audit/<YYYY-MM>/<session>.jsonl       lock events, appended only by their own session

Safety rests on create-only-if-absent (Windows CREATE_NEW): exactly one session can create a
given lease number, numbers are never reused, and the highest existing number is the current
lease. Its number doubles as the fencing number. One session treats another as stopped only
when that session's heartbeat counter has not changed for STALE seconds, timed on its own
clock, so differences between PC clocks never matter.
"""
import json
import logging
import os
import re
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

HEARTBEAT = 5.0          # seconds between presence writes
STALE = 30.0             # seconds without a heartbeat change before a lease can be taken over
IDLE = 20 * 60.0         # seconds without input before screen holds are released
LATER = 5 * 60.0         # "release in 5 minutes"
RETRY = 10.0             # seconds to keep retrying a file held briefly by antivirus or backup
SHARD = 1000             # lease numbers per folder
GONE = 15 * 60.0         # presence files silent this long are tidied away
UI_TIMEOUT = 60.0        # the heartbeat stops this long after the last screen poll when nothing is held

LABELS = {'inputs': 'Inputs', 'config': 'Configuration', 'settings': 'Settings', 'short': 'Short / Over', 'ids': 'ID counters', 'values': 'Register values', 'balances': 'OF balances',
          'save': 'Saving shared data'}
_SCOPE = re.compile(r'sub-M[0-9]{1,6}|inputs|config|settings|short|values|balances|ids|save|test-[a-z0-9]{1,20}')
_SESSION = re.compile(r'[0-9a-f]{16}')
_NUMBER = re.compile(r'[0-9]{10}')


def shown(account):
    """How messages name a user; the app replaces this with people.show."""
    return account or ''


class LeaseLost(ValueError):
    """A change made under a lock is refused because the lock is gone or cannot be confirmed."""


class Later(ValueError):
    """Somebody else was first, and nothing was changed: the same can be asked again after a moment."""


class LeaseBusy(Later):
    """Another live session holds the scope."""

    def __init__(self, message, holder=None):
        super().__init__(message)
        self.holder = holder


def sub_scope(sub):
    return 'sub-' + sub


def label(scope):
    return scope[4:] if scope.startswith('sub-') else LABELS.get(scope, scope)


def check_scope(scope):
    if not isinstance(scope, str) or not _SCOPE.fullmatch(scope):
        raise ValueError('Invalid lock scope.')
    return scope


def stamp():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def clock_text(value):
    try:
        return datetime.fromisoformat(value).astimezone().strftime('%H:%M')
    except (TypeError, ValueError):
        return 'an unknown time'


def _transient(exc):
    # Sharing violations (antivirus, backup, a reader holding the file) and deletes still pending.
    return isinstance(exc, PermissionError) or getattr(exc, 'winerror', None) in (32, 33)


def _retry(fn, deadline=RETRY):
    end = time.monotonic() + deadline
    pause = 0.02
    while True:
        try:
            return fn()
        except (FileExistsError, FileNotFoundError, IsADirectoryError, NotADirectoryError):
            raise
        except OSError as exc:
            if not _transient(exc) or time.monotonic() >= end:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.5)


def _mkdir(path):
    _retry(lambda: path.mkdir(parents=True, exist_ok=True))


def _create(path, obj):
    """Create path holding obj only if it does not exist yet. False when it already exists."""
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode('utf-8')
    _mkdir(path.parent)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    try:
        fd = _retry(lambda: os.open(str(path), flags, 0o644))
    except FileExistsError:
        return False
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    return True


def _write(path, obj):
    """Replace path with obj in one step, so nobody reads half a file."""
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode('utf-8')
    _mkdir(path.parent)
    tmp = path.with_name(f'.{path.name}.{uuid4().hex[:8]}.tmp')
    try:
        tmp.write_bytes(data)
        _retry(lambda: os.replace(tmp, path))
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _read(path):
    """The JSON object at path, None when absent, {} when unreadable or partly written."""
    try:
        raw = _retry(path.read_bytes)
    except (FileNotFoundError, NotADirectoryError):
        return None
    try:
        obj = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _exists(path):
    try:
        _retry(lambda: os.stat(path))
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False


def _names(path):
    try:
        return [e.name for e in os.scandir(path)]
    except (FileNotFoundError, NotADirectoryError):
        return []


def _unlink(path):
    try:
        _retry(path.unlink)
    except OSError:
        pass


class Coordinator:
    """One running app session: its heartbeat, the leases it holds and what it sees of others."""

    def __init__(self, root, account, pc=None, *, heartbeat=HEARTBEAT, stale=STALE, idle=IDLE,
                 later=LATER, shard=SHARD, gone=GONE, ui_timeout=UI_TIMEOUT):
        self.root = Path(root)
        self.account = account
        self.pc = str(pc or os.environ.get('COMPUTERNAME') or socket.gethostname() or 'PC')[:64]
        self.session = uuid4().hex[:16]
        self.heartbeat, self.stale, self.idle, self.later = heartbeat, stale, idle, later
        self.shard, self.gone, self.ui_timeout = shard, gone, ui_timeout
        self.started = stamp()
        self.screen = ''
        self.offline = False
        self.paused = ''  # why the folder is left alone (maintenance.py)
        self.version = ''  # of the app, for the list of who has which
        self._lock = threading.RLock()
        self._held = {}        # scope -> number, activity, since, uses, sticky, group, release_at, release_when_done
        self._unreleased = {}  # scope -> number whose .free marker could not be written yet
        self._seen = {}        # key -> [value, monotonic time it last changed]
        self._known = {}       # scope -> highest lease number seen (numbers only grow)
        self._content = {}     # (scope, number) -> lease file content (lease files never change)
        self._ended = {}       # (scope, number) -> .free content (never changes once written)
        self._presence = {}    # session -> (monotonic read time, content)
        self._requested = {}   # scope -> lease number asked for
        self._notices = []
        self._counter = 0
        self._thread = None
        self._wake = threading.Event()
        self._halt = False
        self._ui = None
        self._last_input = time.monotonic()

    # ---- paths -------------------------------------------------------------------------
    def _scope_dir(self, scope):
        return self.root / 'leases' / scope

    def _number_path(self, scope, n):
        return self._scope_dir(scope) / f'{n // self.shard:06d}' / f'{n:010d}'

    def _free_path(self, scope, n):
        p = self._number_path(scope, n)
        return p.with_name(p.name + '.free')

    def _presence_path(self, session):
        return self.root / 'presence' / f'{session}.json'

    def _request_dir(self, scope):
        return self.root / 'requests' / scope

    # ---- observing other sessions ------------------------------------------------------
    def _age(self, key, value):
        """Seconds since value last changed for key, timed on this PC's own clock."""
        now = time.monotonic()
        with self._lock:
            seen = self._seen.get(key)
            # A presence file that disappears is no heartbeat: it does not restart the clock.
            if seen is None or (value is not None and seen[0] != value):
                self._seen[key] = seen = [value, now]
            return now - seen[1]

    def _read_presence(self, session, fresh=None):
        # A re-read is skipped only briefly: well under one heartbeat, so a live session is never
        # mistaken for a stopped one.
        fresh = min(1.0, self.heartbeat / 4) if fresh is None else fresh
        now = time.monotonic()
        with self._lock:
            cached = self._presence.get(session)
        if cached and now - cached[0] < fresh:
            return cached[1]
        obj = _read(self._presence_path(session))
        with self._lock:
            self._presence[session] = (now, obj)
        return obj

    def _session_age(self, session):
        if session == self.session:
            return 0.0
        obj = self._read_presence(session) if _SESSION.fullmatch(session or '') else None
        return self._age(('session', session), obj.get('counter') if obj else None)

    def _lease(self, scope, n):
        """Lease number n of scope: None if never created, else its holder and state."""
        key = (scope, n)
        with self._lock:
            info = self._content.get(key)
            ended = self._ended.get(key)
        if info is None:
            info = _read(self._number_path(scope, n))
            if info is None:
                return None
            if info:
                with self._lock:
                    self._content[key] = info
        if ended is None:
            ended = _read(self._free_path(scope, n))
            if ended is not None:
                with self._lock:
                    self._ended[key] = ended
        lease = dict(info, scope=scope, number=n, free=ended is not None, ended=ended)
        session = info.get('session') if isinstance(info.get('session'), str) else ''
        lease['mine'] = session == self.session
        if lease['free']:
            lease.update(age=0.0, live=False)
        else:
            if lease['mine']:
                age = 0.0
            elif info and session:
                age = self._session_age(session)
            else:  # created but not yet written, or damaged: judged by how long it stays so
                age = self._age(('lease', scope, n), len(json.dumps(info)))
            lease.update(age=age, live=age < self.stale)
        return lease

    def _hint(self, scope):
        """Highest lease number in the folder listing, which may lag behind on a network share."""
        d = self._scope_dir(scope)
        shards = sorted((int(x) for x in _names(d) if x.isdigit()), reverse=True)
        for s in shards:
            nums = [int(x) for x in _names(d / f'{s:06d}') if _NUMBER.fullmatch(x)]
            if nums:
                return max(nums)
        return 0

    def _current(self, scope):
        """Latest lease of scope, following numbers past a listing that lags behind."""
        with self._lock:
            n = self._known.get(scope)
        if n is None or (n and not _exists(self._number_path(scope, n))):
            n = self._hint(scope)  # first look, or old numbers were tidied away
        lease = self._lease(scope, n) if n else None
        while True:
            nxt = self._lease(scope, n + 1)
            if nxt is None:
                break
            n, lease = n + 1, nxt
        with self._lock:
            self._known[scope] = max(n, self._known.get(scope, 0))
        return lease

    def _busy_text(self, lease):
        who = shown(lease.get('account')) or 'another user'
        pc = lease.get('pc') or 'another PC'
        text = (f"{label(lease['scope'])} is in use by {who} on {pc} since {clock_text(lease.get('since'))}"
                f" ({lease.get('activity') or 'a write activity'}).")
        if lease['age'] >= self.heartbeat * 3:
            text += (f' Their app has not responded for {int(lease["age"])} seconds; you can continue once'
                     f' it has been silent for {int(self.stale)} seconds.')
        else:
            text += ' You can still view it. To ask for it, open Users & locks in the sidebar and choose Request access.'
        return text

    # ---- taking and returning leases ---------------------------------------------------
    def _take(self, scope, activity):
        for _ in range(1000):
            lease = self._current(scope)
            n = lease['number'] if lease else 0
            held_by_other = bool(lease and not lease['free'])
            if held_by_other and lease['live']:
                raise LeaseBusy(self._busy_text(lease), lease)
            record = dict(scope=scope, number=n + 1, session=self.session, account=self.account,
                          pc=self.pc, activity=activity, since=stamp())
            if held_by_other:
                record['took_over'] = dict(number=n, account=lease.get('account', ''), pc=lease.get('pc', ''),
                                           session=lease.get('session', ''))
            if not _create(self._number_path(scope, n + 1), record):
                continue  # someone else created this number first; look at it next time round
            if _exists(self._number_path(scope, n + 2)):
                # Our view was behind; never keep a number below one that already exists.
                _create(self._free_path(scope, n + 1), dict(reason='superseded', at=stamp()))
                continue
            with self._lock:
                self._known[scope] = n + 1
                self._content[(scope, n + 1)] = record
            self._tidy(scope, n + 1)
            return record
        raise ValueError('Could not take the lock after many attempts. Try again.')

    def _tidy(self, scope, n):
        if n % self.shard or n // self.shard < 2:
            return
        old = self._scope_dir(scope) / f'{n // self.shard - 2:06d}'
        for name in _names(old):
            _unlink(old / name)
        try:
            old.rmdir()
        except OSError:
            pass

    def acquire(self, scopes, activity, *, group=None):
        """Take every scope, in name order, all or none. Returns the scopes, to pass to finish()."""
        scopes = sorted({check_scope(s) for s in scopes})
        if not scopes:
            return []
        if self.paused:
            raise ValueError(self.paused)
        self._ensure_running()
        taken = []
        try:
            for scope in scopes:
                with self._lock:
                    held = self._held.get(scope)
                if held and self._verify(scope):
                    with self._lock:
                        held['uses'] += 1
                        held['activity'] = activity
                        held['group'] = group or held['group']
                    taken.append(scope)
                    continue
                try:
                    record = self._take(scope, activity)
                except OSError as exc:
                    raise ValueError('The shared folder for locks cannot be reached. Check the network and try again.') from exc
                with self._lock:
                    self._held[scope] = dict(number=record['number'], activity=activity, since=record['since'], uses=1,
                                             sticky=False, group=group, release_at=None, release_when_done=False)
                taken.append(scope)
                if 'took_over' in record:
                    self._audit('takeover', scope, number=record['number'], activity=activity, previous=record['took_over'])
                else:
                    self._audit('acquire', scope, number=record['number'], activity=activity)
        except BaseException:
            for scope in reversed(taken):
                self._finish(scope, False)
            raise
        return scopes

    def finish(self, scopes, keep=False):
        """End one use of each scope. keep=True holds it for the open screen. Returns scopes lost meanwhile."""
        lost = []
        for scope in scopes:
            if self._verify(scope):
                self._finish(scope, keep)
            else:
                lost.append(scope)
        return lost

    def _finish(self, scope, keep):
        with self._lock:
            held = self._held.get(scope)
            if not held:
                return
            held['uses'] = max(0, held['uses'] - 1)
            others = []
            if keep:
                held['sticky'] = True
                others = [s for s, h in self._held.items() if s != scope and h['sticky'] and not h['uses']
                          and h['group'] and h['group'] == held['group']]
            release = not held['uses'] and (not held['sticky'] or held['release_when_done'])
        for s in others:
            self._release(s, 'moved to another subnominal')
        if release:
            self._release(scope, 'finished')

    def _release(self, scope, reason, event='release'):
        with self._lock:
            held = self._held.pop(scope, None)
        if not held:
            return False
        if not self._mark_free(scope, held['number'], reason):
            with self._lock:
                self._unreleased[scope] = (held['number'], reason)
        self._answer_requests(scope, 'released')
        self._audit(event, scope, number=held['number'], reason=reason)
        self._sleep_if_idle()
        return True

    def _mark_free(self, scope, n, reason):
        try:
            _create(self._free_path(scope, n), dict(session=self.session, account=self.account, reason=reason, at=stamp()))
            return True
        except OSError:
            return False

    def _verify(self, scope, strict=False):
        """True while this session still holds scope; on loss tell the user and forget it.

        strict: an unreachable shared folder counts as not confirmed (raises LeaseLost) instead of
        as still held. Commits use strict checks; the heartbeat does not.
        """
        with self._lock:
            held = self._held.get(scope)
        if not held:
            return False
        n = held['number']
        try:
            nxt = _read(self._number_path(scope, n + 1))
            ended = _read(self._free_path(scope, n))
        except OSError as exc:
            if strict:
                raise LeaseLost(f'The shared folder for locks cannot be reached, so your lock on {label(scope)} could not be '
                                f'confirmed. This change was not saved; try again when the folder is back. ({exc.strerror or exc})') from exc
            return True  # cannot tell while the share is unreachable
        if nxt is None and ended is None:
            return True
        with self._lock:
            self._held.pop(scope, None)
        if nxt is not None:
            who, pc = shown(nxt.get('account')) or 'another user', nxt.get('pc') or 'another PC'
            text = (f'Your lock on {label(scope)} was taken over by {who} on {pc} after your app stopped responding.'
                    ' It is read-only for you now; preview again before committing.')
        else:
            who = shown(ended.get('account')) or 'an administrator'
            text = (f'Your lock on {label(scope)} was released by {who}: {ended.get("reason") or "no reason given"}.'
                    ' Preview again before committing.')
        self._notify('lost', text, scope=scope)
        self._audit('lost', scope, number=n, by=(nxt or ended or {}).get('account', ''))
        return False

    def fence(self, scope, strict=False):
        """The fencing number to quote when publishing a change to scope; refuses if the lease is gone."""
        if not self._verify(scope, strict):
            raise LeaseLost(f'You no longer hold the lock on {label(scope)}, so this change was not saved. Preview again.')
        with self._lock:
            return self._held[scope]['number']

    def guard(self, scopes):
        """A check for datastore.fenced: refuses a commit unless every scope is still held, strictly."""
        scopes = tuple(scopes)

        def check():
            for scope in scopes:
                self.fence(scope, strict=True)
        return check

    def holds(self, scope):
        with self._lock:
            return scope in self._held

    def held_by_other(self, scope):
        """The live lease of scope when another session holds it, else None."""
        lease = self._current(check_scope(scope))
        if lease and not lease['free'] and not lease['mine'] and lease['live']:
            return lease
        return None

    def leave(self):
        """The user left the screen: release screen holds that no job is using."""
        with self._lock:
            done = [s for s, h in self._held.items() if h['sticky'] and not h['uses']]
        for scope in done:
            self._release(scope, 'left the screen')
        return [label(s) for s in done]

    def touch(self):
        with self._lock:
            self._last_input = time.monotonic()

    def _idle_seconds(self):
        return time.monotonic() - self._last_input

    # ---- requests and administrator release ---------------------------------------------
    def request(self, scope):
        check_scope(scope)
        lease = self._current(scope)
        if not lease or lease['free']:
            return f'{label(scope)} is free now. Try again.'
        if lease['mine']:
            return 'You already hold this lock.'
        _write(self._request_dir(scope) / f'{self.session}.json',
               dict(session=self.session, account=self.account, pc=self.pc, at=stamp(), number=lease['number']))
        with self._lock:
            self._requested[scope] = lease['number']
        self._audit('request', scope, number=lease['number'], holder=lease.get('account', ''))
        return f"Asked {shown(lease.get('account')) or 'the holder'} to release {label(scope)}. Their answer will appear here."

    def _send_reply(self, scope, session, decision, **extra):
        d = self._request_dir(scope)
        try:
            _write(d / f'{session}.reply.json', dict(decision=decision, account=self.account, pc=self.pc, at=stamp(), **extra))
        except OSError:
            pass
        _unlink(d / f'{session}.json')

    def _answer_requests(self, scope, decision):
        for name in _names(self._request_dir(scope)):
            m = re.fullmatch(r'([0-9a-f]{16})\.json', name)
            if m and m[1] != self.session:
                self._send_reply(scope, m[1], decision)

    def reply(self, scope, session, decision):
        check_scope(scope)
        if not _SESSION.fullmatch(session or ''):
            raise ValueError('Invalid request.')
        req = _read(self._request_dir(scope) / f'{session}.json')
        if req is None:
            raise ValueError('That request is no longer open.')
        with self._lock:
            held = self._held.get(scope)
        who = shown(req.get('account')) or 'another user'
        if decision == 'decline':
            self._send_reply(scope, session, 'declined')
            self._audit('decline', scope, requester=who)
            return f'Declined the request from {who}.'
        if not held:
            self._send_reply(scope, session, 'released')
            return 'You no longer hold this lock.'
        if decision == 'later':
            minutes = max(1, int(self.later // 60))
            with self._lock:
                held['release_at'] = time.monotonic() + self.later
            self._send_reply(scope, session, 'later', minutes=minutes)
            self._audit('release later', scope, requester=who, minutes=minutes)
            return f'{label(scope)} will be released in {minutes} minutes.'
        if decision == 'release':
            with self._lock:
                busy = held['uses'] > 0
                if busy:
                    held['release_when_done'] = True
            if busy:
                self._send_reply(scope, session, 'after-job')
                return f'{label(scope)} will be released as soon as the running job finishes.'
            self._release(scope, f'released on request from {who}')
            return f'Released {label(scope)}.'
        raise ValueError('Choose release, later or decline.')

    def force_release(self, scope, reason):
        check_scope(scope)
        reason = (reason or '').strip()
        if not 1 <= len(reason) <= 500:
            raise ValueError('Enter a reason for the forced release (1 to 500 characters).')
        if self.holds(scope):
            self._release(scope, reason)
            return f'Released your own lock on {label(scope)}.'
        lease = self._current(scope)
        if not lease or lease['free']:
            raise ValueError(f'{label(scope)} is not locked.')
        if not _create(self._free_path(scope, lease['number']),
                       dict(session=self.session, account=self.account, reason=reason, forced=True, at=stamp())):
            raise ValueError('That lock has just been released.')
        self._audit('force release', scope, number=lease['number'], holder=lease.get('account', ''),
                    holder_pc=lease.get('pc', ''), reason=reason)
        return f"Released {label(scope)} from {shown(lease.get('account')) or 'its holder'}."

    # ---- heartbeat ---------------------------------------------------------------------
    def _ensure_running(self):
        if self.paused:
            return
        with self._lock:
            t = self._thread
            if t and t.is_alive() and not self._halt:
                return
        if t and t.is_alive() and t is not threading.current_thread():
            t.join()
        with self._lock:
            if self._thread and self._thread.is_alive() and not self._halt:
                return
            self._halt = False
            self._wake.clear()
            self._thread = threading.Thread(target=self._run, name='lease-heartbeat', daemon=True)
            self._thread.start()
        self._beat()  # others see this session at once

    def _run(self):
        while True:
            self._wake.wait(self.heartbeat)
            with self._lock:
                if self._halt:
                    break
                self._wake.clear()
            try:
                self._tick()
            except Exception:
                logging.exception('Lock heartbeat failed')
        self._remove_presence()

    def _sleep_if_idle(self):
        now = time.monotonic()
        with self._lock:
            if self._held or self._unreleased or (self._ui is not None and now - self._ui < self.ui_timeout):
                return
            t = self._thread
            if not t or not t.is_alive() or self._halt:
                return
            self._halt = True
        self._wake.set()
        if t is not threading.current_thread():
            t.join(self.heartbeat + RETRY)

    def _beat(self):
        with self._lock:
            self._counter += 1
            leases = [dict(scope=s, number=h['number'], activity=h['activity'], since=h['since'], sticky=h['sticky'])
                      for s, h in sorted(self._held.items())]
            obj = dict(session=self.session, account=self.account, pc=self.pc, pid=os.getpid(), counter=self._counter,
                       started=self.started, updated=stamp(), screen=self.screen, idle=int(self._idle_seconds()),
                       leases=leases, version=self.version)
        try:
            _write(self._presence_path(self.session), obj)
        except OSError:
            if not self.offline:
                self.offline = True
                self._notify('offline', 'The shared folder for locks cannot be reached. Changes may be refused until it is back.')
            return
        if self.offline:
            self.offline = False
            self._notify('online', 'The shared folder for locks is reachable again.')

    def _tick(self):
        self._beat()
        for scope in list(self._held):
            self._verify(scope)
        with self._lock:
            pending = list(self._unreleased.items())
        for scope, (n, reason) in pending:
            if self._mark_free(scope, n, reason):
                with self._lock:
                    self._unreleased.pop(scope, None)
        now = time.monotonic()
        idle = self._idle_seconds()
        with self._lock:
            items = list(self._held.items())
        for scope, h in items:
            if h['uses']:
                continue
            if h['sticky'] and idle >= self.idle:
                self._release(scope, f'no input for {int(idle // 60)} minutes', 'idle release')
                self._notify('idle', f'Your hold on {label(scope)} was released after {int(idle // 60)} minutes without input.', scope=scope)
            elif h['release_at'] is not None and now >= h['release_at']:
                self._release(scope, 'released as agreed with a request')
        self._sessions()
        self._sleep_if_idle()

    def _remove_presence(self):
        if self.paused:
            return
        _unlink(self._presence_path(self.session))

    def stop(self):
        """Release everything this session holds and remove its presence file."""
        for scope in list(self._held):
            self._release(scope, 'app closed')
        with self._lock:
            requested = list(self._requested)
            self._requested.clear()
            self._halt = True
            self._ui = None
            t = self._thread
        for scope in requested:
            _unlink(self._request_dir(scope) / f'{self.session}.json')
        self._wake.set()
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(self.heartbeat + RETRY)
        self._remove_presence()

    def pause(self, text):
        """Give back every lock, and leave the folder alone until resume(). text: what somebody is told who needs a lock."""
        self.stop()
        with self._lock:
            self.paused = text

    def resume(self):
        with self._lock:
            self.paused = ''

    # ---- what the screen shows ---------------------------------------------------------
    def _notify(self, kind, text, **extra):
        with self._lock:
            self._notices.append(dict(kind=kind, text=text, at=stamp(), **extra))
            del self._notices[:-20]

    def _audit(self, event, scope, **detail):
        record = dict(at=stamp(), event=event, scope=scope, session=self.session, account=self.account, pc=self.pc, **detail)
        path = self.root / 'audit' / datetime.now().strftime('%Y-%m') / f'{self.session}.jsonl'
        try:
            _mkdir(path.parent)
            line = json.dumps(record, ensure_ascii=False) + '\n'

            def append():
                with open(path, 'a', encoding='utf-8') as f:
                    f.write(line)
            _retry(append)
        except OSError:
            logging.warning('Could not write lock audit event %s for %s', event, scope)

    def events(self, limit=50):
        rows = []
        if self.paused:
            return rows
        base = self.root / 'audit'
        for month in sorted((m for m in _names(base) if re.fullmatch(r'[0-9]{4}-[0-9]{2}', m)), reverse=True)[:2]:
            for name in _names(base / month):
                if not name.endswith('.jsonl'):
                    continue
                try:
                    text = _retry((base / month / name).read_text)
                except OSError:
                    continue
                for line in text.splitlines():
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(obj, dict):
                        rows.append(obj)
        rows.sort(key=lambda r: str(r.get('at', '')), reverse=True)
        return rows[:limit]

    def _sessions(self):
        out = []
        base = self.root / 'presence'
        for name in _names(base):
            m = re.fullmatch(r'([0-9a-f]{16})\.json', name)
            if not m:
                continue
            session = m[1]
            obj = self._read_presence(session) if session != self.session else None
            if session == self.session:
                age = 0.0
                obj = dict(account=self.account, pc=self.pc, screen=self.screen, started=self.started,
                           leases=[1] * len(self._held), idle=int(self._idle_seconds()), version=self.version)
            elif obj is None:
                continue
            else:
                age = self._age(('session', session), obj.get('counter'))
            if age >= self.gone and not obj.get('leases'):
                _unlink(base / name)
                continue
            out.append(dict(session=session, account=str(obj.get('account', '')), pc=str(obj.get('pc', '')),
                            screen=str(obj.get('screen', ''))[:40], started=str(obj.get('started', '')),
                            idle=obj.get('idle', 0) if isinstance(obj.get('idle'), int) else 0,
                            leases=len(obj.get('leases') or []), version=str(obj.get('version') or '')[:20], age=int(age), live=age < self.stale,
                            me=session == self.session))
        out.sort(key=lambda x: (not x['me'], not x['live'], x['account'], x['pc']))
        return out

    def _leases(self):
        out = []
        for scope in sorted(x for x in _names(self.root / 'leases') if _SCOPE.fullmatch(x)):
            lease = self._current(scope)
            if not lease or lease['free']:
                continue
            out.append(dict(scope=scope, label=label(scope), number=lease['number'], account=str(lease.get('account', '')),
                            pc=str(lease.get('pc', '')), session=str(lease.get('session', '')),
                            activity=str(lease.get('activity', '')), since=str(lease.get('since', '')),
                            live=lease['live'], mine=lease['mine'], age=int(lease['age']),
                            takeover_in=max(0, int(self.stale - lease['age']))))
        return out

    def _incoming(self):
        out = []
        with self._lock:
            scopes = list(self._held)
        for scope in scopes:
            d = self._request_dir(scope)
            for name in _names(d):
                m = re.fullmatch(r'([0-9a-f]{16})\.json', name)
                if not m:
                    continue
                req = _read(d / name)
                if req:
                    out.append(dict(scope=scope, label=label(scope), session=m[1], account=str(req.get('account', '')),
                                    pc=str(req.get('pc', '')), at=str(req.get('at', ''))))
        return out

    def _check_replies(self, leases):
        with self._lock:
            asked = dict(self._requested)
        current = {x['scope']: x for x in leases}
        for scope, number in asked.items():
            d = self._request_dir(scope)
            answer = _read(d / f'{self.session}.reply.json')
            lease = current.get(scope)
            if answer is not None:
                who = shown(answer.get('account')) or 'The holder'
                decision = answer.get('decision')
                text = {'declined': f'{who} declined your request for {label(scope)}.',
                        'later': f'{who} will release {label(scope)} in {answer.get("minutes", 5)} minutes.',
                        'after-job': f'{who} will release {label(scope)} when their running job finishes.'
                        }.get(decision, f'{label(scope)} has been released. You can continue now.')
                self._notify('reply', text, scope=scope, decision=decision)
                _unlink(d / f'{self.session}.reply.json')
                if decision in ('declined', 'released', None):
                    _unlink(d / f'{self.session}.json')
                    with self._lock:
                        self._requested.pop(scope, None)
                continue
            if lease is None or lease['number'] != number:
                if lease is None:
                    text = f'{label(scope)} is free now. You can continue.'
                elif lease['mine']:
                    text = f'You hold {label(scope)} now.'
                else:
                    text = f"{label(scope)} was released, but {shown(lease['account']) or 'another user'} took it first."
                self._notify('reply', text, scope=scope, decision='released')
                _unlink(d / f'{self.session}.json')
                with self._lock:
                    self._requested.pop(scope, None)

    def status(self, screen='', idle=0.0):
        """Everything the Users & locks panel shows. Also keeps the heartbeat running while the app is open."""
        now = time.monotonic()
        try:
            idle = max(0.0, float(idle))
        except (TypeError, ValueError):
            idle = 0.0
        with self._lock:
            self._ui = now
            self.screen = str(screen or '')[:40]
            self._last_input = max(self._last_input, now - idle)
        self._ensure_running()
        sessions, leases, incoming = ([], [], []) if self.paused else (self._sessions(), self._leases(), self._incoming())
        if not self.paused:
            self._check_replies(leases)
        with self._lock:
            notices, self._notices = self._notices, []
            held = [dict(scope=s, label=label(s), number=h['number'], activity=h['activity'], since=h['since'],
                         sticky=h['sticky'], busy=bool(h['uses'])) for s, h in sorted(self._held.items())]
            requested = sorted(self._requested)
        return dict(me=dict(session=self.session, account=self.account, pc=self.pc), offline=self.offline,
                    sessions=sessions, leases=leases, held=held, requests=incoming, requested=requested,
                    notices=notices, stale=int(self.stale), idle_limit=int(self.idle))
