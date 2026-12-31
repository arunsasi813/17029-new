"""What was loaded: every input and register file with who loaded it and when, and which files the months of each subnominal have.

The table files of the inputs holds the time of an upload (UTC). Who it was stands in source_audit, action UPLOAD. Files loaded by an
earlier version have no such row. find() looks them up in the history of the locks: only the person who held the inputs at that moment
can have loaded them.
"""
import getpass
import json
import re
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import datastore
import engine as e
import intake
import originals
import registers
import sides
import years
from ccd_diff import KIND as DIFFERENCE

SOURCES = ('OF', 'SLP', 'CCD', 'Exchange IT')
REGISTERS = {'LG': 'lg', 'RAF': 'raf', 'Paid Seat': 'paid', 'EMD': 'emd', 'Reissue': 'reissue', 'Exchange rates': 'rates'}  # register: its feature
MONTHLY = ('LG', 'RAF', 'Paid Seat', 'EMD', 'Reissue')  # the registers with a file for each month; a rate is only loaded where OF has none
UPLOAD, LOADS = 'upload', ('upload', 'CCD difference')  # actions of source_audit that brought a file in
MOST = 240  # months of the grid


def note(c, ident, actor=''):
    """Within the save of an upload: who loaded the file."""
    c.execute('INSERT INTO source_audit(file,action,reason,actor) VALUES(?,?,?,?)', (ident, UPLOAD, '', actor or getpass.getuser()))


# ---- the files ---------------------------------------------------------------------------------------

def _minute(at):
    return str(at or '')[:16].replace('T', ' ')


def came(c):
    """{file: (when, by whom)} for the input files, by None where that is not known."""
    out = {r[0]: (_minute(r[1]), None) for r in c.execute('SELECT id,uploaded FROM files')}
    out.update({r[0]: (_minute(r[1]), r[2]) for r in c.execute(f"SELECT file,stamped,actor FROM source_audit WHERE action IN ({','.join('?' * len(LOADS))}) ORDER BY rowid", LOADS) if r[0] in out})
    return out


def files(home, off=()):
    """Every file, latest first: [dict(role, id, kind, name, months, mode, subs, lines, at (UTC), by, state, ...)]. state: used, unused,
    kept (of a register), archive or removed. by is None when nobody looked up who loaded an older file. off: parts that are switched off."""
    out, log = [], {}
    with closing(e.db(home)) as c:
        for r in c.execute('SELECT file,action,reason,actor,stamped FROM source_audit ORDER BY rowid'):
            log.setdefault(r['file'], []).append(r)
        when = came(c)
        chosen = {(r['role'], r['period']): r['file'] for r in c.execute('SELECT role,period,file FROM active_generation_input')}
    since = years.began(home)
    for f in e.inventory(home):
        rows = log.get(f['id'], [])
        months, mode, subs = intake.record(f)
        if since and f['archived'] and max(months) < since:
            continue  # it is listed in the year it belongs to
        other = not f['months'] and f['role'] != 'SLP' and chosen.get((f['role'], f['coverage']), f['id']) != f['id']
        out.append(dict(role=f['role'], id=f['id'], kind=f['kind'], name=f['name'], months=months, mode=mode, subs=subs, lines=f['row_count'], audit=f['ccd_audit'],
                        at=when[f['id']][0], by=when[f['id']][1],
                        state='removed' if f['removed'] else 'archive' if f['archived'] else 'other' if other else 'used' if f['used'] else 'unused',
                        log=[[_minute(r['stamped']), r['action'], r['reason'], r['actor']] for r in rows if r['action'] != UPLOAD]))
    for role, listed in registers.every(home, [r for r, feature in REGISTERS.items() if feature + '.view' not in off]).items():
        for f in listed:
            out.append(dict(role=role, id=f['id'], kind='register', name=f['name'], months=f['months'] or _span(f['period']), mode='all', subs=[], lines=f['rows'], audit=None, at=_minute(f['at']), by=f['by'],
                            state='archive' if f['archived'] else 'kept', log=[]))
    if 'inputs.original' not in off:
        kept = {(r['kind'], r['ref']) for _, r in originals._rows(home)}
        for f in out:
            f['original'] = originals.offered(f['role'], f['kind'], f['id'], kept)
    return sorted(out, key=lambda f: (f['at'], f['id']), reverse=True)


def versions(home):
    """The sources of which a month has several official files, where one is chosen to count: [dict(role, month, now, files: [[ID, name, lines, when]])].
    now is None while all of them count. Files with their own months or subnominals are not among them: they are replaced, not chosen."""
    out = {}
    with closing(e.db(home)) as c:
        chosen = {(r['role'], r['period']): r['file'] for r in c.execute('SELECT role,period,file FROM active_generation_input')}
        for r in c.execute("SELECT f.id,f.role,f.coverage,f.name,f.row_count,f.uploaded FROM files f WHERE f.kind='official' AND f.role<>'SLP' AND NOT EXISTS(SELECT 1 FROM intake i WHERE i.file=f.id) "
                           'AND NOT EXISTS(SELECT 1 FROM intake_archive a WHERE a.file=f.id) ORDER BY f.coverage DESC,f.role,f.id DESC'):
            out.setdefault((r['role'], r['coverage']), []).append([r['id'], r['name'], r['row_count'], _minute(r['uploaded'])])
    return [dict(role=role, month=month, now=chosen.get((role, month)), files=rows) for (role, month), rows in out.items() if len(rows) > 1]


def _span(period):
    """The months of '2026-09' or '2026-09 to 2026-11'."""
    first, _, last = str(period or '').partition(' to ')
    if not re.fullmatch(r'\d{4}-\d\d', first):
        return []
    return _months(first, last or first)


def _months(first, last):
    out = [first]
    while out[-1] < last and len(out) < MOST:
        out.append(_next(out[-1]))
    return out


def _next(month, by=1):
    n = int(month[:4]) * 12 + int(month[5:]) - 1 + by
    return f'{n // 12:04}-{n % 12 + 1:02}'


# ---- which months have them --------------------------------------------------------------------------

def _starts(home, sources):
    """{subnominal: the first month it needs files for}. A registered one that is active: the month after its opening. A new one, whose
    opening is not registered yet: the first month of the files that name it, or of OF when it is only declared as credit or debit."""
    starts, inactive, declared, only = {}, set(), set(), None
    if datastore.exists(home, 'pool'):
        with closing(datastore.connect(home, 'pool', readonly=True)) as p:
            if len(p.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name IN ('scope','release')").fetchall()) == 2:  # as a read must not make them
                released = dict(p.execute('SELECT sub,min(period) FROM release GROUP BY sub'))
                for r in p.execute('SELECT sub,last,active FROM scope WHERE 1=1' + sides.only(p)):
                    if r['active']:
                        starts[r['sub']] = min(released.get(r['sub']) or '9999', _next(r['last']))
                    else:
                        inactive.add(r['sub'])
            credit = sides.credits(p)
            declared, only = {*credit, *filter(None, credit.values())}, set(credit)
    here = {'credit': lambda s: s in (only or ()), 'debit': lambda s: s not in (only or ())}.get(sides.now(), lambda s: True)
    named = {}
    for f in sources:
        if f['mode'] == 'include':
            for s in f['subs']:
                named[s] = min(named.get(s, '9999'), f['months'][0])
    first = min((f['months'][0] for f in sources if f['role'] == 'OF'), default='')
    for s in {*named, *(declared if first else ())} - starts.keys() - inactive:
        if here(s):
            starts[s] = named.get(s) or first
    return starts


def grid(home, every, today=None):
    """Which files each month has, for each active subnominal and each new one. every: files().

    cells[month][subnominal]: a state for each of SOURCES, shared[month]: one for each of the registers that are used. A state is
    [full | interim | archive | none | off, IDs of the files]. off: nothing is missing, because the month is before the first one of the
    subnominal, or not over yet, or the Exchange IT file of the month says that it is not for this subnominal."""
    now = (today or date.today()).strftime('%Y-%m')
    here = [f for f in every if f['state'] not in ('removed', 'other') and f['kind'] != DIFFERENCE and f['months']]
    sources, kept = [f for f in here if f['role'] in SOURCES], [f for f in here if f['role'] in MONTHLY]
    starts = _starts(home, sources)
    firsts = [*starts.values(), *(f['months'][0] for f in sources if f['role'] != 'CCD')] or [f['months'][0] for f in here]
    if not firsts:
        return dict(months=[], subs=[], registers=[], cells={}, shared={}, sources=SOURCES)
    begin = max(min(firsts), years.began(home))  # a year after another one starts with its first month
    months = _months(begin, max([_next(now, -1), begin, *(f['months'][-1] for f in here)]))
    by = {}
    for f in here:
        for m in f['months']:
            by.setdefault((f['role'], m), []).append(f)

    def state(found, wanted):
        for name, interim, away in (('full', False, False), ('archive', False, True), ('interim', True, False), ('archive', True, True)):
            some = [f['id'] for f in found if (f['kind'] == 'interim') == interim and (f['state'] == 'archive') == away]
            if some:
                return [name, some]
        return ['none' if wanted else 'off', []]

    wanted_ = ('OF',) if sides.now() == 'credit' else SOURCES  # OF alone has a credit subnominal
    cells, shared, begun = {}, {}, {} if sides.now() == 'credit' else {r: min(f['months'][0] for f in kept if f['role'] == r) for r in MONTHLY if any(f['role'] == r for f in kept)}
    for m in months:
        for s, first in starts.items():
            row = cells.setdefault(m, {})[s] = []
            for role in wanted_:
                there = by.get((role, m), [])
                mine = [f for f in there if intake.matches(f['mode'], f['subs'], s)]
                aside = role == 'Exchange IT' and any(f['kind'] == 'official' for f in there) and not mine
                row.append(state(mine, first <= m < now and not aside))
        shared[m] = [state(by.get((r, m), []), first <= m < now) for r, first in begun.items()]
    return dict(months=months[::-1], subs=sorted(starts, key=lambda s: (len(s), s)), registers=list(begun), cells=cells, shared=shared, sources=wanted_)


def board(home, off=(), today=None):
    every = files(home, off)
    return dict(files=every, grid=grid(home, every, today), unknown=sum(f['by'] is None for f in every))


# ---- who loaded the files of earlier versions --------------------------------------------------------

def _time(text):
    try:
        t = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _held(root, months):
    """[(from, to, account)]: who held the lock of the inputs, from the history in the folders of some months."""
    out = []
    for month in months:
        for path in sorted((Path(root) / 'audit' / month).glob('*.jsonl')):
            begun = {}
            try:
                lines = path.read_text(encoding='utf-8').splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    r = json.loads(line)
                    if r['scope'] != 'inputs' or not (at := _time(r['at'])):
                        continue
                    if r['event'] in ('acquire', 'takeover'):
                        begun[r['number']] = at, str(r['account'])
                    elif r['event'] in ('release', 'lost') and r.get('number') in begun:
                        start, who = begun.pop(r['number'])
                        out.append((start, at, who))
                except (ValueError, TypeError, KeyError):
                    continue
    return out


def find(home, root):
    """Look up who loaded the files that have no user, and keep it. A file whose moment is not in the history is kept without a user, so that
    it is not looked for again. Returns (found, not found)."""
    with closing(e.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        rows = c.execute(f"SELECT id,uploaded FROM files WHERE id NOT IN (SELECT file FROM source_audit WHERE action IN ({','.join('?' * len(LOADS))}))", LOADS).fetchall()
        times = {r['id']: t for r in rows if (t := _time(r['uploaded']))}
        months = {(t.astimezone() + timedelta(days=d)).strftime('%Y-%m') for t in times.values() for d in (-1, 0, 1)}
        held, found = _held(root, sorted(months)), 0
        for r in rows:
            t = times.get(r['id'])
            who = set()
            for near in (timedelta(0), timedelta(seconds=2)):  # both clocks count whole seconds
                who = who or {a for start, end, a in held if t and start - near <= t <= end + near}
            found += len(who) == 1
            c.execute('INSERT INTO source_audit(file,action,reason,actor,stamped) VALUES(?,?,?,?,?)', (r['id'], UPLOAD, 'from the history of the locks', who.pop() if len(who) == 1 else '', r['uploaded']))
    return found, len(rows) - found
