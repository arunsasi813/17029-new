"""The archive: old months that nothing uses until an administrator brings them back.

Under Admin panel > Archive an administrator ticks months of LG, RAF, Paid Seat, EMD, Reissue, of the loaded OF,
SLP, CCD4009 and Exchange IT files, and of the Offset Pool. What is in the archive is not searched, listed,
exported, matched or generated from, so every screen has fewer lines to read, and a PC of a shared workspace drops
its copies of the files after a day. Only Document 360 looks there, when its tick says so. Nothing is deleted or
changed: brought back, a month is what it was.

What marks an upload as archived:
  registers      line_archive (linefiles.py). listed() leaves such uploads out, and every reader asks it for its files
  input files    intake_archive; intake.records() leaves them out. For a CCD file line_archive as well, for its lines
  Offset Pool    line_archive for whole packs of closed lines, closed_shelf for their reconciliations (closed.shelve)

These see the archive as well, so that archiving a month changes no result later: finding a line or a reissue link
that was loaded before, the totals of closed lines, a line asked for by its ID, backups, and sharing a workspace.
"""
import json
from collections import OrderedDict
from contextlib import closing

import engine as e
import linefiles

REGISTERS = OrderedDict((  # kind: (table of the uploads, their lines, condition on the uploads, columns with a ticket)
    ('LG', ('ref_upload', 'ref_line', "role='LG'", ('doc',))), ('RAF', ('ref_upload', 'ref_line', "role='RAF'", ('doc',))), ('Paid Seat', ('paid_file', 'paid_row', '1=1', ('ticket',))),
    ('EMD', ('emd_file', 'emd_row', '1=1', ('emd', 'ticket'))), ('Reissue', ('ticket_file', 'ticket_link', '1=1', ('reissued', 'original')))))
SOURCES = ('OF', 'SLP', 'CCD', 'Exchange IT')
OFFSETS = 'Offset Pool'
KINDS = (*REGISTERS, OFFSETS, *SOURCES)
NAMES = {'Reissue': 'Reissue Pool', 'CCD': 'CCD4009'}
BACK = 'An administrator can bring it back under Admin panel > Archive.'
MOST = 240  # months at a time

name = lambda kind: NAMES.get(kind, kind)


def _open(home, kind):
    import pool
    import registers
    if kind in REGISTERS:
        return registers._open(home, kind)
    return pool.db(home) if kind == OFFSETS else e.db(home)


def _log(c):
    c.execute('CREATE TABLE IF NOT EXISTS archive_log(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,month TEXT NOT NULL,action TEXT NOT NULL,files INTEGER NOT NULL,lines INTEGER NOT NULL,'
              'reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')


def spans(months):
    """'2025-01 to 2025-06, 2025-09' for a list of months."""
    out, number = [], lambda m: int(m[:4]) * 12 + int(m[5:7])
    for m in sorted(months):
        if out and number(m) == number(out[-1][1]) + 1:
            out[-1][1] = m
        else:
            out.append([m, m])
    return ', '.join(a if a == b else f'{a} to {b}' for a, b in out)


# ---- what is in the archive, for the other screens -----------------------------------------------------------------

def aside(c, kind):
    """The months of a kind that are in the archive, in their order. c: a connection to the database that holds it."""
    if kind in REGISTERS:
        table, lines, where, _ = REGISTERS[kind]
        away = linefiles.archived(c, lines)  # without those that are read for this run (linefiles.choosing)
        return sorted({r[1] for r in linefiles.rows_of(c, f'SELECT id,period FROM {table} WHERE {where}', ()) if r[0] in away}) if away else []
    if kind == OFFSETS:
        sql, args = 'SELECT DISTINCT month FROM closed_shelf', ()
    else:
        sql, args = 'SELECT DISTINCT m.value FROM intake_archive a JOIN files f ON f.id=a.file LEFT JOIN intake i ON i.file=f.id JOIN json_each(coalesce(i.months,json_array(f.coverage))) m WHERE f.role=?', (kind,)
    return sorted(r[0] for r in linefiles.rows_of(c, sql, args))


def note(c, kind, month=''):
    """What a list or search has to say on the archive, or ''. month: the only one it looked at."""
    out = aside(c, kind)
    if month:
        return f'{name(kind)} of {month} is in the archive and was not searched. {BACK}' if month in out else ''
    return f'Not searched: {"reconciliations made in" if kind == OFFSETS else name(kind) + " of"} {spans(out)}, in the archive.' if out else ''


def notes(home, *kinds):
    """note() for some kinds, for a step that has no connection of its own to ask."""
    out = []
    for kind in dict.fromkeys(kinds):
        with closing(_open(home, kind)) as c:
            out.append(note(c, kind))
    return ' '.join(filter(None, out))


def refuse(c, kind, month):
    """A file cannot be added to a month in the archive: it would be used without the others of that month."""
    if month in aside(c, kind):
        raise ValueError(f'{name(kind)} of {month} is in the archive, so no file can be added to it. {BACK}')


def missing(c, kind, month):
    """What to say when a step needs a file of a month: that it is in the archive, or ''."""
    return f'The {name(kind)} file of {month} is in the archive. {BACK}' if month in aside(c, kind) else ''


def months(home):
    """{kind: its months in the archive}, for those that have any."""
    out = {}
    for kinds in ([k for k in KINDS if k not in ('Reissue', OFFSETS)], ['Reissue', OFFSETS]):
        with closing(_open(home, kinds[0])) as c:
            if kinds[0] in REGISTERS and kinds[0] != 'Reissue':
                _registers(c)
            out.update((k, found) for k in kinds if (found := aside(c, k)))
    return {k: out[k] for k in KINDS if k in out}


def _registers(c):
    """The tables of every register in the inputs database, in case one was never opened."""
    import emd
    import related
    import ticket360
    for schema in (ticket360.schema, related.paid_schema, emd.schema):
        schema(c)


# ---- the screen of the administrator ----------------------------------------------------------------------------------

def _held(c, kind):
    """{month: dict(files: IDs in use, out: IDs in the archive, lines, bytes)} of a register or a kind of input file."""
    out = {}
    of = lambda month: out.setdefault(month, dict(files=[], out=[], lines=0, bytes=0))
    if kind in REGISTERS:
        table, lines, where, _ = REGISTERS[kind]
        sizes, gone = {}, linefiles.archived(c, lines)
        for file, _, _, rows, size in linefiles.listed(c, lines, archives=True):
            had = sizes.get(file, (0, 0))
            sizes[file] = (had[0] + rows, had[1] + size)
        found = [(r[0], r[1], *sizes.get(r[0], (0, 0)), r[0] in gone) for r in c.execute(f'SELECT id,period FROM {table} WHERE {where}')]
    else:
        import intake
        found = [(r['id'], max(intake.record(r)[0]), r['row_count'], 0, r['archived']) for r in intake.records(c, kind, archives=True) if not r['removed']]
    for ident, month, rows, size, gone in found:
        m = of(month)
        m['out' if gone else 'files'].append(ident)
        m['lines'] += rows
        m['bytes'] += size
    return out


def _offsets(c):
    import closed
    size = sum(r[4] for r in linefiles.listed(c, closed.TABLE, archives=True))
    found = closed.months(c)
    each = size / (sum(m['lines'] for m in found.values()) or 1)
    return {month: dict(m, bytes=int(m['lines'] * each)) for month, m in found.items()}


def listing(home):
    """Every month that can be archived, by kind: how many files and lines it has, and where it is."""
    cells, log, needed = {}, [], ''
    for kind in KINDS:
        with closing(_open(home, kind)) as c, c:
            _log(c)
            c.execute('BEGIN')
            last = {r['month']: r for r in c.execute('SELECT * FROM archive_log WHERE id IN (SELECT max(id) FROM archive_log WHERE kind=? GROUP BY month)', (kind,))}
            if kind == OFFSETS:
                needed = c.execute('SELECT min(last) FROM scope WHERE active=1').fetchone()[0] or ''  # every subnominal is closed up to here
                rows = {month: dict(files=m['cases'], lines=m['lines'], bytes=m['bytes'], state='archive' if m['shelved'] and m['shelved'] == m['lines'] else 'part' if m['shelved'] else 'use', held=m['lines'] - m['shelved'])
                        for month, m in _offsets(c).items() if month}
            else:
                rows = {month: dict(files=len(m['files']) + len(m['out']), lines=m['lines'], bytes=m['bytes'], state='archive' if not m['files'] else 'part' if m['out'] else 'use')
                        for month, m in _held(c, kind).items()}
            for month, m in rows.items():
                if m['state'] != 'use' and month in last:
                    m.update(by=last[month]['actor'], at=last[month]['at'], reason=last[month]['reason'])
            cells[kind] = rows
            log += _history(c, kind)
    log.sort(key=lambda r: r[0], reverse=True)
    return dict(kinds=[dict(key=k, name=name(k), unit='cases' if k == OFFSETS else 'files', source=k in SOURCES) for k in KINDS], months=sorted({m for rows in cells.values() for m in rows}, reverse=True), cells=cells, needed=needed,
                headers=('When (UTC)', 'What', 'Months', 'Change', 'Lines', 'Reason', 'By'), history=log[:200])


def _history(c, kind):
    """What was done with a kind, latest first: the months moved together are one row."""
    rows = OrderedDict()
    for r in c.execute('SELECT * FROM archive_log WHERE kind=? ORDER BY id DESC LIMIT 1000', (kind,)):
        one = rows.setdefault((r['at'], r['action'], r['reason'], r['actor']), [[], 0])
        one[0].append(r['month'])
        one[1] += r['lines']
    return [[at, name(kind), spans(found), 'Archived' if action == 'archive' else 'Brought back', lines, reason, actor] for (at, action, reason, actor), (found, lines) in rows.items()]


def picks(text):
    """{kind: [months]} from what the screen sends."""
    try:
        found = json.loads(text)
    except (TypeError, ValueError):
        found = None
    if not isinstance(found, dict) or not found or set(found) - set(KINDS) or any(not isinstance(v, list) or not 0 < len(v) <= MOST for v in found.values()):
        raise ValueError('Tick the months first.')
    return OrderedDict((k, sorted({e.period_key(m) for m in found[k]})) for k in KINDS if k in found)


def check(home, wanted, say=lambda text: None):
    """How many open lines name a document that is in the lines of these months: a look at what is still needed before it is archived."""
    import offsets
    import open_checks
    rows = []
    with closing(offsets.connect(home)) as p, closing(_open(home, 'LG')) as c, linefiles.Lines(home, inputs=c, pool=p) as files:
        _registers(c)
        say('Reading the open lines')
        open_checks._open(p, files)
        total = files.db.execute('SELECT count(*) FROM open').fetchone()[0]
        for kind, months_ in wanted.items():
            if kind not in REGISTERS:
                continue
            table, lines, _, columns = REGISTERS[kind]
            held = _held(p if kind == 'Reissue' else c, kind)
            for month in months_:
                say(f'{name(kind)} of {month}')
                source = files.source(lines, held.get(month, {}).get('files', ()))
                if not source:
                    continue
                named = ' UNION ALL '.join(f'SELECT {x}_n AS n FROM {source} WHERE {x}_n IS NOT NULL' for x in columns)
                rows.append([kind, month, held[month]['lines'], files.db.execute(f'SELECT count(*) FROM open WHERE k%10000000000 IN (SELECT n FROM ({named}))').fetchone()[0]])
    return dict(rows=rows, open=total)


def _reason(text):
    text = str(text or '').strip()
    if not 1 <= len(text) <= 500:
        raise ValueError('Enter a reason (1 to 500 characters).')
    return text


def _note(c, kind, month, action, files, lines, reason, actor):
    c.execute('INSERT INTO archive_log(kind,month,action,files,lines,reason,actor) VALUES(?,?,?,?,?,?,?)', (kind, month, action, files, lines, reason, actor))


def _nothing(months_, held, away):
    """Why none of the months can be moved."""
    if not any(m in held for m in months_):
        return f'There is nothing of {spans(months_)}.'
    return 'These months are in the archive already.' if away else 'These months are not in the archive.'


def _move(home, kind, months_, reason, actor, away, say):
    """Put months of one kind in the archive (away) or bring them back, in one save. Returns what was done, in words."""
    import closed
    with closing(_open(home, kind)) as c, c:
        _log(c)
        c.execute('BEGIN IMMEDIATE')
        action = 'archive' if away else 'back'
        if kind == OFFSETS:
            before = closed.months(c)
            there = [m for m in months_ if m in before and (before[m]['shelved'] < before[m]['lines'] if away else before[m]['shelved'])]
            if not there:
                raise ValueError(_nothing(months_, before, away))
            done = (closed.shelve if away else closed.unshelve)(c, home, there, say)
            after = closed.months(c)
            moved = [m for m in there if after[m]['shelved'] != before[m]['shelved']]
            if not moved:
                raise ValueError(f'The closed lines of {spans(there)} have to stay in use: they have an account, an entry, a split or an Exchange Impact line.')
            for m in moved:
                _note(c, kind, m, action, 0, abs(after[m]['shelved'] - before[m]['shelved']), reason, actor)
            text = f'{done["lines"]:,} lines of {done["cases"]:,} cases'
            return text + (f'. {done["left"]:,} lines with an account, an entry, a split or an Exchange Impact line stay in use' if done.get('left') else ''), moved
        held = _held(c, kind)
        there = [m for m in months_ if held.get(m, {}).get('files' if away else 'out')]
        if not there:
            raise ValueError(_nothing(months_, held, away))
        lines = REGISTERS[kind][1] if kind in REGISTERS else 'ccd' if kind == 'CCD' else ''
        for m in there:
            ids = held[m]['files' if away else 'out']
            if lines:
                c.executemany(f'INSERT OR IGNORE INTO main.{linefiles.ARCHIVE} VALUES(?,?)' if away else f'DELETE FROM main.{linefiles.ARCHIVE} WHERE tbl=? AND file=?', [(lines, x) for x in ids])
            if kind in SOURCES:
                c.executemany('INSERT OR IGNORE INTO intake_archive VALUES(?)' if away else 'DELETE FROM intake_archive WHERE file=?', [(x,) for x in ids])
            _note(c, kind, m, action, len(ids), held[m]['lines'], reason, actor)
        files, rows = sum(len(held[m]['files' if away else 'out']) for m in there), sum(held[m]['lines'] for m in there)
        return f'{rows:,} line{"" if rows == 1 else "s"} in {files:,} file{"" if files == 1 else "s"}', there


def move(home, wanted, reason, actor, away=True, save=lambda label, fn: fn(), say=lambda text: None):
    """Put months in the archive, or bring them back. wanted: from picks(). Each kind is a save of its own: save wraps it (replica.Sharing.run
    on a shared workspace), so one that cannot be moved does not hold back the others."""
    reason, out = _reason(reason), []
    for kind, months_ in wanted.items():
        say(f'{name(kind)}: {spans(months_)}')
        try:
            text, there = save('Archive', lambda: _move(home, kind, months_, reason, actor, away, say))
            out.append(dict(kind=kind, ok=True, text=f'{name(kind)}, {spans(there)}: {text}.'))
        except ValueError as exc:
            out.append(dict(kind=kind, ok=False, text=f'{name(kind)}: {exc}'))
    return dict(done=out, moved=sum(r['ok'] for r in out), failed=sum(not r['ok'] for r in out))
