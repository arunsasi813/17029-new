"""The financial years in the app: which one is open, looking at a closed one, closing, and following a closing another PC made.

The Bridge works in one year, the latest (Bridge._home). A page can show another one: it says so with every request (fy), and the request then
reads the folder of that year. Only what reads is allowed there. On a shared workspace the PC has a copy of the databases of a year as it has
of the current one; that of a closed year is downloaded when somebody opens it, and goes again when it was not used for some days.
"""
import os
import shutil
import time
from contextlib import closing
from pathlib import Path

import datastore
import pool
import replica
import shared_mode
import years

# Always about the year that is worked in, or about none: the app itself, staff, a person's own settings.
SAME = {'job', 'preferences', 'save-preferences', 'appearance', 'save-appearance', 'names', 'name-save', 'open-tab'}
# Of an administrator, and they only read.
LOOK = {'archive-list', 'archive-check', 'storage-status', 'workspace-backup'}
WATCH = 10  # seconds between two looks at the list of years
UNUSED = 14 * 86400  # seconds after which the copy of a closed year is dropped from a PC


def everywhere(op):
    """Whether an operation is not about the year the page shows."""
    return op in SAME or op.startswith(('coord-', 'settings-', 'feature-', 'year-', 'service-', 'maintenance-', 'release-', 'update-'))


def closed_text(year):
    return f'FY {years.label(year)} is closed. It can be looked at, searched and exported, but nothing can be changed. Choose the current year at the top.'


def allowed(op, year):
    """Refuse what would change a closed year."""
    import desktop
    import workspace
    if op not in workspace.READ | LOOK or op in desktop.SHARED_WRITES:
        raise ValueError(closed_text(year))


# ---- the folders of the years ----------------------------------------------------------------------------

def link(b):
    """Tell the data layer where the years are: what an earlier one has, and that staff is that of the current one."""
    found = years.read(b._top) if not b._sharing_now else b._known_years()
    datastore.staff_of(b._home, b._home)
    if not found:
        datastore.follow(b._home, ())
    for entry in found:
        home = folder(b, entry)
        datastore.follow(home, years.before(b._top, found, entry))
        datastore.staff_of(home, b._home)
    return found


def folder(b, entry):
    """This PC's folder with the databases of a year."""
    return replica.replica_home(shared_mode.base(), entry['id']) if b._sharing_now else years.place(b._top, entry)


def entry_of(b, text):
    year = years.parse(text)
    found = next((y for y in b._known_years() if y['year'] == year), None)
    if found is None:
        raise ValueError(f'There is no FY {years.label(year)} here.')
    return found


def home_of(b, text):
    """The folder of the year a page shows, or None for the current one."""
    found = b._known_years()
    if not text or not found or years.parse(text) == found[-1]['year']:
        return None
    entry = entry_of(b, text)
    home = folder(b, entry)
    if b._sharing_now and datastore.sharing(home) is None:
        raise ValueError(f'Open FY {text} at the top first.')
    return home


def ready(b, entry, say=lambda text: None):
    """Make a closed year readable on this PC. On a shared workspace its databases are downloaded, or brought up to date."""
    home = folder(b, entry)
    if not b._sharing_now:
        if not datastore.exists(home, 'pool'):
            raise ValueError(f'The folder of FY {years.label(entry["year"])}, {home}, is not there. It was moved or deleted.')
        return home
    if datastore.sharing(home) is None:
        root = years.place(b._top, entry)
        if not replica.ready(home, entry['id']):
            if replica.marker(root) is None:
                raise ValueError(f'The folder of FY {years.label(entry["year"])}, {root}, is not there. It was moved or deleted.')
            replica.join(root, home, entry['id'], progress=say)
        sharing = replica.Sharing(root, home, entry['id'], account=b._actor)
        sharing.sync()
        datastore.share_with(sharing)
        link(b)
    os.utime(home)  # it is in use
    return home


def tidy(top, keep, now=None):
    """Drop the copies of closed years this PC did not open for some days. keep: IDs that stay in any case. Returns the names of all copies to leave alone."""
    out = {replica.replica_home('.', x).name for x in keep}
    for entry in years.read(top):
        home = replica.replica_home(shared_mode.base(), entry['id'])
        if home.name in out or not home.is_dir():
            continue
        if home.stat().st_mtime < (now or time.time()) - UNUSED:
            shutil.rmtree(home, ignore_errors=True)
        else:
            out.add(home.name)
    return out


def follow(b, say=lambda text: None):
    """Work in the latest year, after a closing or its undoing by this PC or another one. Returns whether the year changed."""
    b._years_seen = 0
    found = b._known_years()
    before = b._home
    if b._sharing_now:
        plan = shared_mode.detect(b._top)
        if plan is None or not plan['online']:
            raise ValueError(f'The shared folder {b._top} cannot be reached.')
        if plan['id'] == b._sharing_now.ident:
            return False
        old = b._sharing_now
        plan['using'] = [Path(before).name]  # the page asks how far this is meanwhile, in the copy that is open still
        sharing = shared_mode.open_shared(plan, account=b._actor, progress=say)
        old.stop()
        b._home = Path(plan['home'])
        b._share(sharing)
        _look_like(before, b._home)
    else:
        now = years.place(b._top, found[-1]) if found else Path(b._top)
        if now == b._home:
            return False
        b._home = now
    with b._lock:
        b._files.clear()
    link(b)
    b._open()
    return True


def _look_like(old, new):
    """This PC's own settings go along."""
    name = 'display-preferences.json'
    if (Path(old) / name).is_file() and not (Path(new) / name).is_file():
        shutil.copyfile(Path(old) / name, Path(new) / name)


def older(b, asked, shown=None):
    """{year: its workspace} of the years before the one shown that a search asks for: some by name, or all. A copy this PC lacks is downloaded."""
    found = b._known_years()
    before = [y for y in found[:-1] if shown is None or y['year'] < shown]
    if asked != ['all']:
        wanted = {years.parse(x) for x in asked}
        if wanted - {y['year'] for y in before}:
            raise ValueError('Choose earlier financial years that are listed.')
        before = [y for y in before if y['year'] in wanted]
    return {years.label(y['year']): ready(b, y, b._say) for y in reversed(before)}


# ---- what the page asks for ---------------------------------------------------------------------------------

def listing(b, fy=''):
    """The years for the choice at the top. fy: the one the page shows."""
    found = b._known_years()
    with closing(pool.db(b._home)) as c:
        now = years.year_of(c)
        guess = now if now is not None else years.guess(c)
    rows = [dict(fy=years.label(y['year']), current=y is found[-1], at=str(y.get('at') or '')[:10], by=y.get('by', '')) for y in found] or [dict(fy=years.label(guess), current=True, at='', by='')]
    return dict(years=rows[::-1], now=rows[-1]['fy'], set=now is not None, shown=fy or rows[-1]['fy'], mark=mark(b))


def mark(b):
    """A text that changes when the year that is worked in changes."""
    found = b._known_years()
    return (found[-1]['folder'] or 'first') if found else 'first'


def mine(b):
    """mark() of the year this app works in."""
    for y in b._known_years():
        if folder(b, y) == Path(b._home):
            return y['folder'] or 'first'
    return 'first' if not b._sharing_now or Path(b._sharing_now.root) == Path(b._top) else Path(b._sharing_now.root).name


def _save(b):
    return (lambda label, fn: b._sharing.run(label, fn, long=True)) if b._sharing else (lambda label, fn: fn())


def _own(fn):
    fn.saves_itself = True
    return fn


def _close(b, q):
    def work():
        entry = years.close(b._home, b._top, q.get('registers') or '{}', q.get('confirm', ''), q.get('reason', ''), b._actor, _save(b), b._say, shared_mode.base() if b._sharing_now else None)
        b._say(f'Opening FY {years.label(entry["year"])}')
        follow(b, b._say)
        return dict(year=years.label(entry['year']), folder=str(years.place(b._top, entry)))
    return b._start(_own(work))


def _delete(b, q):
    def work():
        found = years.read(b._top)
        if len(found) < 2:
            raise ValueError('There is no closed year before this one.')
        old = ready(b, found[-2], b._say)
        gone, gone_sharing, sharing = b._home, b._sharing_now, datastore.sharing(old)
        save = (lambda label, fn: sharing.run(label, fn, long=True)) if sharing else (lambda label, fn: fn())
        done = years.undo(b._top, gone, old, q.get('confirm', ''), q.get('reason', ''), b._actor, save, b._say)
        if sharing:
            datastore.unshare(sharing)  # opened anew below, as the year that is worked in
        follow(b, b._say)
        if gone_sharing:
            datastore.unshare(gone_sharing)
        b._say(f'Deleting FY {years.label(found[-1]["year"])}')
        for path in {Path(done['folder']), Path(gone)}:
            away = path.with_name(f'.deleted-{path.name}-{int(time.time())}')
            try:
                os.replace(path, away)
            except OSError:  # a file in it is open somewhere
                away = path
            shutil.rmtree(away, ignore_errors=True)
        return dict(year=years.label(done['year']), kept=done['name'])
    return b._start(_own(work))


def _mend(b, q):
    return b._start(_own(lambda: years.mend(b._home, q.get('reason', ''), b._actor, _save(b))))


def _open(b, q, page):
    """Show another year, the one named in q['to'] or the current one: page(fy) loads the page anew."""
    text = q.get('to', '')
    if not text or years.parse(text) == (b._known_years() or [dict(year=years.parse(text))])[-1]['year']:
        return page('')
    entry = entry_of(b, text)

    def work():
        ready(b, entry, b._say)
        return page(years.label(entry['year']))
    return b._start(_own(work))


def _file(b, q, allowed):
    path = b._dialog(slot='Closing lines')
    if not path:
        return None

    def look():
        with b._lock:
            b._files.pop('closing lines', None)
        found = years.add_lines(b._home, path, '', b._actor, allowed)
        with b._lock:
            b._files['closing lines'] = dict(path=path, proof=found['proof'], subs=found['subs'])
        return dict(found, name=path.name)
    return b._start(look)


def _add(b, q, allowed):
    with b._lock:
        held = b._files.get('closing lines')
    if not held or held['proof'] != q.get('proof'):
        raise ValueError('Check the file first.')
    return b._start(years.add_lines, b._home, held['path'], q.get('reason', ''), b._actor, allowed, held['proof'])


def run(b, op, q, perms, page):
    """An operation about the years. page: loads the page for a year."""
    import workspace
    mine_ = workspace.scope_set(perms)
    if op == 'year-list':
        return listing(b, q.get('shows', ''))
    if op == 'year-open':
        return _open(b, q, page)
    if op == 'year-follow':
        return b._start(_own(lambda: dict(changed=follow(b, b._say))))
    if op == 'year-status':
        return b._start(lambda: dict(years.status(b._home, b._top), lost=years.lost(b._home)[1] if len(b._known_years()) > 1 else {}))
    if op == 'year-setup':
        return years.set_up(b._home, q.get('year', ''), q.get('reason', ''), b._actor)
    if op == 'year-lines-template':
        dest = b._dialog(save=True, filename='17029_Closing_Exceptions.xlsx')
        return b._start(years.line_template, b._home, b._xlsx_path(dest), mine_) if dest else None
    if op == 'year-lines-file':
        return _file(b, q, mine_)
    if op == 'year-lines-add':
        return _add(b, q, mine_)
    if op == 'year-periods':
        return years.periods(b._home, [k for k in q.get('kinds', '').split(',') if k])
    if op == 'year-close':
        return _close(b, q)
    if op == 'year-delete':
        return _delete(b, q)
    if op == 'year-mend':
        return _mend(b, q)
    raise ValueError('Unknown operation.')
