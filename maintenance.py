"""Maintenance of the shared folder: an administrator says when and how long, everyone else is told, and while it runs their apps are
disconnected.

    <shared folder>/app/maintenance.json

The notice is a small file of its own, outside the databases, so that an app that is disconnected, or not connected yet, can read it. It is
the only thing such an app still looks at (and the published version, updates.py).

    planned    from its scheduling until its start. Everyone who opens the app is told, and a bar at the top counts down.
    running    from the start until an administrator ends it, or until the planned end when it was set to end by itself. The administrator who
               started it stays connected. Everyone else: no syncing, no saving, no locks, no file of the shared folder is read. They see the
               copy on their PC. Whoever opens the app is told and not connected.

Watch is the part of an app that connects and disconnects it. It looks at the notice when the page asks for the state, every few seconds
(service.Desk).
"""
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import coord

FOLDER, FILE = 'app', 'maintenance.json'
LOOK = 10.0      # seconds between two looks at the notice
LEAST, MOST = 5, 7 * 24 * 60  # minutes
KEPT = 30        # finished ones that stay listed


def now():
    return datetime.now(timezone.utc)


def _iso(t):
    return t.astimezone(timezone.utc).isoformat(timespec='seconds')


def _time(text):
    return datetime.fromisoformat(text)


def path(base):
    return Path(base) / FOLDER / FILE


def read(base):
    """The notice as a dict, {} when there is none. Raises OSError when the folder cannot be reached."""
    try:
        found = json.loads(path(base).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (ValueError, UnicodeError):  # being replaced, or damaged
        raise OSError('The maintenance notice cannot be read.') from None
    return found if isinstance(found, dict) and found.get('id') and found.get('start') and found.get('until') else {}


def phase(notice, at=None):
    """planned, running or '' for none."""
    if not notice or notice.get('ended'):
        return ''
    at = at or now()
    if at < _time(notice['start']):
        return 'planned'
    return '' if notice.get('auto') and at >= _time(notice['until']) else 'running'


def words(notice, at=None):
    """What somebody is told whose app is not connected because of it."""
    until = _time(notice['until']).astimezone()
    day = '' if until.date() == (at or now()).astimezone().date() else until.strftime(' on %d %b')
    reason = notice['reason'] if notice['reason'][-1:] in '.!?' else notice['reason'] + '.'
    return (f"Maintenance of the shared workspace is running, planned until {until.strftime('%H:%M')}{day}: {reason} "
            'Your app is disconnected from the shared folder. You can look at the copy on this PC; nothing can be saved until it is over. The app connects again by itself.')


# ---- what administrators do ---------------------------------------------------------------------------

def _save(base, notice):
    coord._write(path(base), notice)
    return notice


def _log(notice, actor, what):
    notice['log'] = [*notice.get('log', []), [_iso(now()), actor, what]][-50:]
    return notice


def _text(value, name, most=500, least=1):
    text = ' '.join(str(value or '').split())
    if not least <= len(text) <= most:
        raise ValueError(f'Enter {name} (1 to {most} characters).')
    return text


def _minutes(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = 0
    if not LEAST <= n <= MOST:
        raise ValueError(f'Choose a duration of {LEAST} minutes to {MOST // 1440} days.')
    return n


def schedule(base, actor, pc, start, minutes, reason, auto=True):
    """Plan maintenance, or change what is planned. start: the local time of this PC as 2026-12-27T18:00, or '' for now."""
    minutes, reason, old, at = _minutes(minutes), _text(reason, 'what is done, as everyone will read it'), read(base), now()
    if phase(old) == 'running':
        raise ValueError('Maintenance is running already. End it first, or extend it.')
    if start:
        try:
            begin = datetime.fromisoformat(str(start)).astimezone()
        except ValueError:
            raise ValueError('Enter the day and time of the start.') from None
        if begin < at - timedelta(minutes=5):
            raise ValueError('The start is in the past. Choose a later time, or start now.')
        if begin > at + timedelta(days=90):
            raise ValueError('Plan maintenance at most 90 days ahead.')
    else:
        begin = at
    changed = phase(old) == 'planned'
    notice = dict(id=old['id'] if changed else uuid4().hex, start=_iso(max(begin, at) if start else at), until=_iso(max(begin, at) + timedelta(minutes=minutes)), auto=bool(auto), reason=reason, status='',
                  by=actor, pc=pc, at=_iso(at), ended='', ended_by='', log=old.get('log', []) if changed else [], before=_before(old) if not changed else old.get('before', []))
    return _save(base, _log(notice, actor, ('Changed' if changed else 'Planned') if start else 'Started'))


def _before(old):
    """The finished ones, with old as the latest of them."""
    if not old:
        return []
    return [{k: old.get(k, '') for k in ('start', 'until', 'ended', 'reason', 'by', 'ended_by')}, *old.get('before', [])][:KEPT]


def _current(base):
    notice = read(base)
    if not phase(notice):
        raise ValueError('No maintenance is planned or running.')
    return notice


def extend(base, actor, minutes):
    """Move the planned end. From now on when it is over already."""
    notice, n = _current(base), _minutes(minutes)
    until = max(_time(notice['until']), now()) + timedelta(minutes=n)
    if until > _time(notice['start']) + timedelta(minutes=MOST):
        raise ValueError(f'Maintenance can take at most {MOST // 1440} days.')
    notice['until'] = _iso(until)
    return _save(base, _log(notice, actor, f'{n} minutes longer'))


def say(base, actor, text):
    """How far it is, for everyone who waits."""
    notice = _current(base)
    notice['status'] = ' '.join(str(text or '').split())[:300]
    return _save(base, _log(notice, actor, 'Said: ' + notice['status'] if notice['status'] else 'Took the message back'))


def end(base, actor):
    """End it, or call off what is planned."""
    notice = _current(base)
    planned = phase(notice) == 'planned'
    notice.update(ended=_iso(now()), ended_by=actor)
    return _save(base, _log(notice, actor, 'Called off' if planned else 'Ended'))


# ---- the app of each person ------------------------------------------------------------------------------

class Watch:
    """Looks at the notice for one running app (desktop.Bridge) and connects and disconnects it."""

    def __init__(self, bridge):
        self.b, self.notice, self.through, self.away, self.leaving = bridge, {}, '', False, False
        self.changed = ''  # why the app has to be started again after maintenance
        self._lock = threading.Lock()

    @property
    def base(self):
        """The folder every PC of the workspace shares: with the data, or only with the locks, or the data folder of a PC on its own."""
        return Path(self.b._top) if self.b._sharing_now else Path(self.b._coord.root).parent

    @property
    def shared(self):
        return bool(self.b._sharing_now) or not str(self.b._coord_where.get('source', '')).startswith('data folder')

    def look(self):
        """Read the notice again, and act on it. service.Desk says when."""
        with self._lock:
            try:
                self.notice = read(self.base)
            except OSError:
                pass  # the folder is away: what was known holds
            self._act()

    @property
    def phase(self):
        return phase(self.notice)

    def exempt(self):
        """Whether this app stays connected: that of the administrator who does it, or one who chose to."""
        return self.notice.get('by') == self.b._actor or self.through == self.notice.get('id')

    def holds(self):
        return self.phase == 'running' and not self.exempt()

    def _act(self):
        if self.holds():
            if not self.away:
                self.leaving = True
                if not self.b._busy():  # a job that runs saves first; no new one starts
                    self._leave()
        else:
            self.leaving = False
            if self.away:
                self._back()

    def _leave(self):
        text = words(self.notice)
        if self.b._sharing_now:
            self.b._sharing_now.pause(text)
        self.b._coord.pause(text)
        self.away, self.leaving = True, False
        logging.info('Disconnected from the shared folder for maintenance')

    def _back(self):
        """Connect again, unless the workspace is another one now."""
        import replica
        s = self.b._sharing_now
        if s:
            try:
                info = replica.marker(s.root)
            except OSError:
                return  # not there yet: at the next look
            except ValueError as exc:
                self.changed = str(exc)
                return
            if not info or info.get('id') != s.ident or info.get('app') != replica.APP:
                self.changed = 'The shared workspace was changed during the maintenance. Close the app and start it again to work on it.'
                return
        # away is the last: whoever sees it gone finds everything connected. When something fails here, the next look tries it all again.
        if s:
            s.resume()
        self.b._coord.resume()
        self.b._coord._notify('online', 'Maintenance is over. The app is connected to the shared folder again.')
        self.away, self.changed = False, ''
        logging.info('Connected to the shared folder again')

    def check(self, writes):
        """Refuse an operation while the app is disconnected, or about to be. writes: whether it changes something or starts a job that does."""
        if writes and (self.away or self.leaving or self.holds()):
            raise ValueError(self.changed or words(self.notice))

    def go_through(self):
        """An administrator connects during the maintenance of another one."""
        self.through = self.notice.get('id', '')
        self.look()

    def told(self):
        """For the page."""
        n, p = self.notice, self.phase
        out = dict(phase=p, away=self.away, leaving=self.leaving, changed=self.changed)
        if p:
            out.update({k: n.get(k, '') for k in ('id', 'start', 'until', 'auto', 'reason', 'status', 'by', 'pc')}, mine=n.get('by') == self.b._actor, through=self.through == n['id'], now=_iso(now()))
        return out
