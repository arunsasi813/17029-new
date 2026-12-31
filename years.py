"""Workspaces whose financial year was closed by a version up to 2026.12.12: opening them, looking at a closed year, and taking a closing back.

The app does not close years any more: a workspace goes on for as long as it is used, with old months in the archive (archive.py). Where a year
was closed, the folder looks like this, and it keeps working:

    <data or shared folder>/            the first year: the databases, objects/, lines/ and the rest, as they always were
    <data or shared folder>/FY2027-28/  the next year, laid out the same
    <data or shared folder>/17029-years.json   the years, the latest last: that one is worked in

Every year is a whole workspace. The next one started with what was still open. The closed year keeps what was reconciled, released, uploaded
and reported in it, and triggers in its databases refuse every change, whichever PC or window tries.

The register files were not copied. The next year has the list of them, and reads the ones it uses in the folder of the year that has them
(datastore.follow). The months before are in the archive of the next year: nothing reads them until somebody asks for them for one run
(reading()), Document 360 is told to look there, or they are brought back for good under Admin panel > Archive.

A closing is taken back by deleting the latest year (undo()): the one before it can be worked in again. testkit_years.py closes a year for the
tests, as those versions did.
"""
import contextlib
import json
import os
import re
from contextlib import closing, nullcontext
from datetime import date, timedelta, datetime
from pathlib import Path

import archive
import datastore
import engine as e
import intake
import linefiles
import pool

FILE = '17029-years.json'
START = 4  # April
FORMAT = 1
CLOSED = 'year_closed'  # a table with a row while the year is closed


# ---- the calendar ------------------------------------------------------------------------------------

def label(year):
    """2026 as 2026-27."""
    return f'{year}-{(year + 1) % 100:02d}'


def parse(text):
    m = re.fullmatch(r'(?:FY\s*)?(20\d\d)-(\d\d)', str(text or '').strip(), re.I)
    if not m or (int(m[1]) + 1) % 100 != int(m[2]):
        raise ValueError('Choose a financial year such as 2026-27.')
    return int(m[1])


def of_month(month):
    """The financial year of a month."""
    y, m = map(int, month.split('-'))
    return y if m >= START else y - 1


def first(year):
    return f'{year}-{START:02d}'


def last(year):
    return f'{year + 1}-{START - 1:02d}'


# ---- the years of a folder ---------------------------------------------------------------------------

def read(top):
    """[dict(year, folder, id, at, by)] of the years in top, the latest last; [] while there is only the first one."""
    import replica
    try:
        data = json.loads(replica._retry(lambda: (Path(top) / FILE).read_text(encoding='utf-8')))
        years = data['years']
        if data['format'] != FORMAT or not years or any(not isinstance(y['year'], int) or not re.fullmatch(r'(FY\d{4}-\d\d)?', y['folder']) for y in years):
            raise ValueError
        return years
    except (FileNotFoundError, NotADirectoryError):
        return []
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f'{Path(top) / FILE} is damaged or was written by a later version of the app.') from exc


def write(top, years):
    import replica
    target = Path(top) / FILE
    if len(years) < 2:
        replica._retry(lambda: target.unlink(missing_ok=True))
        return
    tmp = target.with_name(f'.{FILE}.{os.getpid()}.part')
    tmp.write_text(json.dumps(dict(format=FORMAT, years=years), indent=1), encoding='utf-8')
    try:
        replica._retry(lambda: os.replace(tmp, target))
    finally:
        tmp.unlink(missing_ok=True)


def place(top, entry):
    """The folder of a year."""
    return Path(top) / entry['folder'] if entry['folder'] else Path(top)


def current(top):
    """The folder of the year that is worked in."""
    found = read(top)
    return place(top, found[-1]) if found else Path(top)


def before(top, years, entry):
    """The folders of the years before one, the latest first."""
    return [place(top, y) for y in reversed(years[:years.index(entry)])]


def borrowed(home):
    """[(name below the workspace, path)] of the files this year uses and an earlier one holds: they belong into its backup."""
    if not datastore.earlier(home):
        return []
    home, out, aside = Path(home), {}, linefiles.set_aside(home)
    mine = [home.resolve(), *([s.root.resolve()] if (s := datastore.sharing(home)) else [])]
    def look(name, path):
        path = path.resolve()
        deep = max((len(Path(f).resolve().parts) for f in datastore.earlier(home) if path.is_relative_to(Path(f).resolve())), default=0)
        if path.is_file() and deep > max((len(m.parts) for m in mine if path.is_relative_to(m)), default=0):
            out[name] = path
    for table, name in linefiles.named(home) - aside:
        look(f'{linefiles.FOLDER}/{table}/{name}', linefiles.where(home, table, name))
    with closing(e.db(home)) as c:
        archive._registers(c)
        shas = {r['sha'] for r in intake.records(c) if not r['removed']}
        for table, lines in (('ref_upload', 'ref_line'), ('paid_file', 'paid_row'), ('emd_file', 'emd_row')):
            away = linefiles.archived(c, lines)
            shas |= {r[1] for r in c.execute(f'SELECT id,sha FROM {table}') if r[0] not in away and r[1]}
    for sha in shas:
        look(f'objects/{sha}', datastore.stored(home, 'objects', sha))
    return sorted(out.items())


# ---- what a workspace says of its year ----------------------------------------------------------------

def prepare(c):
    # carried: the highest ID of the lines the year began with. registers: from which month on each register is used, as chosen at the closing.
    c.execute("CREATE TABLE IF NOT EXISTS fiscal(id INTEGER PRIMARY KEY CHECK(id=1),year INTEGER NOT NULL,carried INTEGER NOT NULL DEFAULT 0,registers TEXT NOT NULL DEFAULT '{}',actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.execute('CREATE TABLE IF NOT EXISTS fiscal_log(id INTEGER PRIMARY KEY,year INTEGER NOT NULL,what TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    # The documents that were split off an invoice in an earlier year, for what is left of it (receivables.given).
    c.execute('CREATE TABLE IF NOT EXISTS ar_given(line_uid TEXT NOT NULL,doc TEXT NOT NULL,fc TEXT NOT NULL,n INTEGER NOT NULL,PRIMARY KEY(line_uid,doc,fc)) WITHOUT ROWID')


def _has(c, table):
    return c.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def year_of(c):
    """The financial year of the workspace on connection c as an administrator set it, or None."""
    r = c.execute('SELECT year FROM main.fiscal').fetchone() if _has(c, 'fiscal') else None
    return r[0] if r else None


def as_at(c):
    """The day the open lines are looked at: today, in a closed year its last one, so that its ages stay as they were closed."""
    if _has(c, CLOSED) and c.execute(f'SELECT 1 FROM main.{CLOSED} LIMIT 1').fetchone() and (year := year_of(c)) is not None:
        return min(date.today(), date(year + 1, 3, 31))
    return date.today()


def age_day(c, choice=''):
    """The day open items are aged at on the Dashboard and in the ageing report. choice: '' or 'month' for the last day of the month before this one,
    'today', or a day as YYYY-MM-DD. A closed year has its last day unless another one is asked for."""
    now, choice = as_at(c), str(choice or '').strip()
    if choice in ('', 'month'):
        return now if now != date.today() else now.replace(day=1) - timedelta(days=1)
    if choice == 'today':
        return now
    try:
        day = date.fromisoformat(choice) if len(choice) == 10 else None
    except ValueError:
        day = None
    if day is None or not date(2000, 1, 1) <= day <= date.today():
        raise ValueError('Choose the end of the previous month, today, or an earlier day for the ages.')
    return day


def carried(c):
    """The highest ID of the lines that came from the year before, 0 in a first year."""
    r = c.execute('SELECT carried FROM main.fiscal').fetchone() if _has(c, 'fiscal') else None
    return r[0] if r else 0


def began(home):
    """The first month of a year that follows a closed one, '' for a first year. What is before it and in the archive is shown in the earlier years."""
    if not datastore.exists(home, 'pool'):
        return ''
    with closing(datastore.connect(home, 'pool', readonly=True)) as c:
        return first(year_of(c)) if carried(c) else ''


def said(home):
    """The year of a workspace as text, '' while nobody set it."""
    if not datastore.exists(home, 'pool'):
        return ''
    with closing(datastore.connect(home, 'pool', readonly=True)) as c:
        return label(y) if (y := year_of(c)) is not None else ''


def is_closed(c):
    return _has(c, CLOSED) and c.execute(f'SELECT 1 FROM main.{CLOSED}').fetchone() is not None


def _open_again(home, year, save):
    """Let the databases of a closed year be changed again. Each is a save of its own."""
    for dataset, connect in (('pool', pool.db), ('inputs', e.db)):
        def go():
            with closing(connect(home)) as c, c:
                c.execute('BEGIN IMMEDIATE')
                if _has(c, CLOSED):
                    c.execute(f'DELETE FROM main.{CLOSED}')
        save(f'FY {label(year)}', go)


# ---- taking a closing back ------------------------------------------------------------------------------------------

def mend(home, reason, actor, save=lambda label, fn: fn()):
    """Open a year again whose closing was interrupted, so that there is no year after it."""
    reason = intake.reason_text(reason)
    with closing(pool.db(home)) as c:
        year, stuck = year_of(c), is_closed(c)
    if not stuck:
        with closing(e.db(home)) as c:
            stuck = is_closed(c)
    if not stuck:
        raise ValueError('This year is open.')
    _open_again(home, year, save)
    save(f'FY {label(year)}', lambda: note(home, year, 'Opened again', reason, actor))
    return f'FY {label(year)} is open again.'


def note(home, year, what, reason, actor):
    with closing(pool.db(home)) as c, c:
        c.execute('INSERT INTO fiscal_log(year,what,reason,actor) VALUES(?,?,?,?)', (year, what, reason, actor))


def lost(home):
    """What was done in a year, for who wants to delete it: {what: how many}."""
    with closing(pool.db(home)) as c, closing(e.db(home)) as i:
        top, year = carried(c), year_of(c)
        out = {'months released': c.execute('SELECT count(*) FROM release').fetchone()[0], 'lines added to the pool': c.execute('SELECT count(*) FROM item WHERE id>?', (top,)).fetchone()[0],
               'lines reconciled': c.execute("SELECT count(*) FROM item WHERE state='offset'").fetchone()[0] + c.execute('SELECT coalesce(sum(lines),0) FROM closed_sum').fetchone()[0],
               'entries generated': c.execute('SELECT count(*) FROM entry WHERE at>(SELECT at FROM fiscal)').fetchone()[0], 'uploads': 0}
        for d in (c, i):
            if _has(d, 'original_file'):
                out['uploads'] += d.execute('SELECT count(*) FROM original_file').fetchone()[0]
    return year, {k: v for k, v in out.items() if v}


def undo(top, home, old_home, confirm, reason, actor, save=lambda label, fn: fn(), say=lambda text: None):
    """Delete the year that is worked in and open the one before it again. home, old_home: this PC's folders of the two years.

    Everything in it is kept as a ZIP file under backups. save: for the closed year. Returns dict(name of the ZIP, the year that is open)."""
    import close_tools
    top, reason, found = Path(top), intake.reason_text(reason), read(top)
    if len(found) < 2:
        raise ValueError('There is no closed year before this one.')
    entry, old = found[-1], found[-2]
    if confirm != f'DELETE {label(entry["year"])}':
        raise ValueError(f'Type DELETE {label(entry["year"])} to confirm.')
    say('Saving the year that is deleted')
    kept = top / 'backups' / f'before-delete-FY{label(entry["year"])}-{datetime.now():%Y%m%d-%H%M%S}.zip'
    kept.parent.mkdir(parents=True, exist_ok=True)
    close_tools.zip_output(kept, lambda z: close_tools.backup_into(Path(home), z))
    write(top, [*found[:-2], dict(old, at='', by='')])
    say(f'Opening FY {label(old["year"])} again')
    _open_again(old_home, old['year'], save)
    datastore.staff_of(old_home, old_home)
    if datastore.exists(home, 'access') and datastore.exists(old_home, 'access'):  # who joined or left meanwhile stays so
        import restore
        save('Staff', lambda: restore._dataset(old_home, home, 'access'))
    save(f'FY {label(old["year"])}', lambda: note(old_home, old['year'], f'Opened again: FY {label(entry["year"])} was deleted, kept as {kept.name}', reason, actor))
    return dict(name=kept.name, year=old['year'], folder=place(top, entry))


# ---- earlier years for one run ------------------------------------------------------------------------------------------

TABLES = {'LG': ('ref_line',), 'RAF': ('ref_line',), 'Paid Seat': ('paid_row',), 'EMD': ('emd_row',), 'Reissue': ('ticket_link',), 'CCD': ('ccd',)}


def _away(home, kinds):
    """{register: {month: IDs of its files}} of the earlier years that are in the archive of this one."""
    with closing(pool.db(home)) as c:
        year = year_of(c) if carried(c) or year_of(c) is not None else None
    if year is None:
        return {}
    out = {}
    for kind in kinds:
        with closing(archive._open(home, kind)) as c, c:
            if kind in archive.REGISTERS and kind != 'Reissue':
                archive._registers(c)
            out[kind] = {m: x for m, x in archive._held(c, kind).items() if x['out'] and m < first(year)}
    return out


def periods(home, kinds):
    """The months of earlier years a run can read too: {register: [[month, lines]]}."""
    kinds = [k for k in kinds if k in TABLES]
    return {k: [[m, x['lines']] for m, x in sorted(v.items())] for k, v in _away(home, kinds).items() if v}


def also(home, text):
    """{(table, upload)} for linefiles.choosing(), and a sentence, from {register: [months]} as the screen sends it."""
    try:
        given = json.loads(text) if text else {}
        if not isinstance(given, dict) or any(k not in TABLES or not isinstance(v, list) for k, v in given.items()):
            raise ValueError
    except ValueError:
        raise ValueError('Choose the months of the earlier years again.') from None
    given = {k: sorted({e.period_key(m) for m in v}) for k, v in given.items() if v}
    if not given:
        return frozenset(), ''
    there, out, said = _away(home, given), set(), []
    for kind, months in given.items():
        lost = [m for m in months if m not in there.get(kind, {})]
        if lost:
            raise ValueError(f'{archive.name(kind)} of {archive.spans(lost)} is not in an earlier year.')
        out |= {(table, x) for m in months for table in TABLES[kind] for x in there[kind][m]['out']}
        said.append(f'{archive.name(kind)} of {archive.spans(months)}')
    return frozenset(out), 'Read for this run too: ' + '; '.join(said) + '.'


@contextlib.contextmanager
def reading(home, text):
    """Within it, on this thread, the chosen months of earlier years are read too. Gives the sentence that says so."""
    found, said = also(home, text)
    with linefiles.choosing(found) if found else nullcontext():
        yield said
