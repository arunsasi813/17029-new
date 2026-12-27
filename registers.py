"""The files loaded into each register: list them, correct a month, remove a file, export the rows.

A file can be loaded with the wrong month or into the wrong register. set_month() moves it, remove()
takes it out again. Both need a reason and are kept in register_audit; the archived original stays.

LG, RAF and EMD add a line that several files repeat only once, with the first file. When that file
is removed, the later files are read again from the archive and add the lines they had skipped, so
the register ends up exactly as if the removed file had never been loaded.
"""
import json
from contextlib import closing
from decimal import Decimal

import archive
import datastore
import emd
import engine as e
import linefiles
import pool
import rates
import related
import report_style
import ticket360
import tickets
import wildcard

# role: (table of the uploads, their rows: a kind of line file, for exchange rates a table)
TABLES = {'LG': ('ref_upload', 'ref_line'), 'RAF': ('ref_upload', 'ref_line'), 'EMD': ('emd_file', 'emd_row'),
          'Paid Seat': ('paid_file', 'paid_row'), 'Reissue': ('ticket_file', 'ticket_link'), 'Exchange rates': ('fx_file', 'fx_rate')}
HEAD = ('Month', 'File', 'Rows', 'Already registered', 'Loaded by', 'Loaded UTC')


def _tables(role):
    if role not in TABLES:
        raise ValueError('Choose a listed register.')
    return TABLES[role]


def _open(home, role):
    """The database that holds a register, with its tables."""
    if role == 'Reissue':
        return datastore.prepared(home, 'pool', lambda c: (pool._schema(c), tickets.prepare(c), _audit_table(c)))
    make = {'EMD': emd.schema, 'Paid Seat': related.paid_schema, 'Exchange rates': rates.schema}.get(role, ticket360.schema)
    return datastore.prepared(home, 'inputs', lambda c: (e._schema(c), make(c), _audit_table(c)))


def _audit_table(c):
    c.execute('CREATE TABLE IF NOT EXISTS register_audit(id INTEGER PRIMARY KEY,role TEXT NOT NULL,file INTEGER NOT NULL,name TEXT NOT NULL,sha TEXT,'
              'action TEXT NOT NULL,detail TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def _rows(c, role):
    """The files of a register on a connection to its database, latest first."""
    lines = _tables(role)[1]
    of = {}  # file: its months, when it has several
    count, away = linefiles.counts(c, lines, archives=True), linefiles.archived(c, lines)
    if role in ('LG', 'RAF'):
        rows = c.execute('SELECT id,period,name,accepted,duplicates,actor,at FROM ref_upload WHERE role=? ORDER BY id DESC', (role,))
    elif role == 'EMD':
        rows, of = c.execute('SELECT id,period,name,accepted,duplicates,actor,at FROM emd_file ORDER BY id DESC').fetchall(), emd.months(c)
    elif role == 'Paid Seat':
        rows = ((*r[:3], count.get(r[0], 0), None, *r[3:]) for r in c.execute('SELECT id,period,name,actor,at FROM paid_file ORDER BY id DESC'))
    elif role == 'Reissue':
        rows = ((*r[:3], count.get(r[0], 0), None, *r[3:]) for r in c.execute('SELECT id,period,name,actor,at FROM ticket_file ORDER BY id DESC'))
    else:
        rows = c.execute("SELECT f.id,(SELECT CASE WHEN min(period)=max(period) THEN min(period) ELSE min(period)||' to '||max(period) END FROM fx_rate WHERE file=f.id),"
                         'f.name,(SELECT count(*) FROM fx_rate WHERE file=f.id),NULL,f.actor,f.at FROM fx_file f ORDER BY f.id DESC')
    said = lambda ident, period: f'{of[ident][0]} to {of[ident][-1]}' if len(of.get(ident, ())) > 1 else period or ''
    return [dict(id=r[0], archived=r[0] in away, period=said(r[0], r[1]), last=(r[1] or '')[-7:], months=of.get(r[0]), name=r[2], rows=r[3] or 0, repeated=r[4], by=r[5] or '', at=(r[6] or '')[:16].replace('T', ' ')) for r in rows]


def _today(home, rows):
    """Without the files of earlier years that this one does not use: they are listed there."""
    import years
    since = years.began(home)
    return [r for r in rows if not (r['archived'] and r['last'] < since)] if since else rows


def files(home, role):
    """The files loaded into a register, latest first, each with its ID and whether it is in the archive, and the latest changes to that list."""
    _tables(role)
    with closing(_open(home, role)) as c:
        rows = _today(home, _rows(c, role))
        changes = [list(r) for r in c.execute('SELECT at,name,detail,reason,actor FROM register_audit WHERE role=? ORDER BY id DESC LIMIT 20', (role,))]
    return dict(files=rows, changes=changes)


def every(home, roles):
    """{register: its files}, of those that were used. Unlike files() it makes no table: on a shared workspace that would be a save."""
    out = {}
    for dataset, mine in (('inputs', [r for r in roles if r != 'Reissue']), ('pool', [r for r in roles if r == 'Reissue'])):
        if mine and datastore.exists(home, dataset):
            with closing(datastore.connect(home, dataset, readonly=True)) as c:
                there = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                out.update({r: _rows(c, r) for r in mine if {_tables(r)[0], 'line_file', 'line_archive'} <= there})
    return {r: _today(home, out[r]) for r in roles if r in out}


def _reason(text):
    text = str(text or '').strip()
    if not 1 <= len(text) <= 500:
        raise ValueError('Enter a reason (1 to 500 characters).')
    return text


def _file(c, role, ident):
    table = _tables(role)[0]
    row = c.execute(f"SELECT * FROM {table} WHERE id=?{' AND role=?' if table == 'ref_upload' else ''}",
                    (int(ident), role) if table == 'ref_upload' else (int(ident),)).fetchone()
    if row is None:
        raise ValueError('This file is no longer in the register. Refresh the list.')
    if row['id'] in linefiles.archived(c, _tables(role)[1]):
        raise ValueError('This file is in the archive. ' + archive.BACK)
    return dict(row)


def _note(c, role, row, action, detail, reason, actor):
    c.execute('INSERT INTO register_audit(role,file,name,sha,action,detail,reason,actor) VALUES(?,?,?,?,?,?,?,?)',
              (role, row['id'], row['name'], row.get('sha'), action, detail, reason, actor))


def set_month(home, role, ident, period, reason, actor):
    """Move a loaded file, with all its rows, to another month."""
    period, reason = e.period_key(period), _reason(reason)
    table, lines = _tables(role)
    with closing(_open(home, role)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        row = _file(c, role, ident)
        if role == 'Exchange rates':
            months = [r[0] for r in c.execute('SELECT DISTINCT period FROM fx_rate WHERE file=?', (row['id'],))]
            if len(months) != 1:
                raise ValueError('This file has rates for several months, taken from its Month column. Correct the file and load it again.')
            before = months[0]
        elif role == 'EMD' and row['id'] in emd.months(c):
            raise ValueError('The month of these rows comes from the column Month of Uplift of the file. Correct the file and load it again.')
        else:
            before = row['period']
        if before == period:
            raise ValueError(f'The file is already in {period}.')
        if role in archive.REGISTERS:
            archive.refuse(c, role, period)
        if role == 'Exchange rates':
            c.execute('UPDATE fx_rate SET period=? WHERE file=?', (period, row['id']))
        else:
            c.execute(f'UPDATE {table} SET period=? WHERE id=?', (period, row['id']))
        _note(c, role, row, 'month', f'Month changed from {before} to {period}', reason, actor)
    return f'{row["name"]} moved from {before} to {period}.'


def _reread(home, c, role, removed, say):
    """Later files are stored again, now with the lines they had skipped because the removed file held them. Returns how many lines more. An
    earlier EMD file can have left lines to a later one as well, when it was read again after that (emd.read_coupons)."""
    if role == 'EMD':
        later = c.execute('SELECT * FROM emd_file WHERE id<>? AND duplicates>0 ORDER BY id', (removed,)).fetchall()
    else:
        later = c.execute('SELECT * FROM ref_upload WHERE role=? AND id>? AND duplicates>0 ORDER BY id', (role, removed)).fetchall()
    total, lines = 0, _tables(role)[1]
    held = linefiles.counts(c, lines, archives=True)  # a later file in the archive stays there, with the lines it gets now
    for i, f in enumerate(later, 1):
        say(f'Reading a later file again, {i} of {len(later)}: {f["name"]}')
        packed = datastore.stored(home, 'objects', f['sha'])
        if not packed.is_file():
            raise ValueError(f'The stored original of {f["name"]} is missing, so the lines it shares with this file cannot be kept. Nothing was changed.')
        linefiles.drop(c, lines, f['id'])
        if role == 'EMD':
            added = emd.reread(home, c, f['id'], f['name'], packed)[0] - held.get(f['id'], 0)
            c.execute('UPDATE emd_file SET accepted=accepted+?,duplicates=duplicates-? WHERE id=?', (added, added, f['id']))
        else:
            now, _, unlinked = ticket360.add_lines(home, c, f['id'], packed, role, json.loads(f['codes']))
            added = now - held.get(f['id'], 0)
            c.execute('UPDATE ref_upload SET accepted=accepted+?,duplicates=duplicates-?,unlinked=? WHERE id=?', (added, added, unlinked, f['id']))
        total += added
    return total


def remove(home, role, ident, reason, actor, say=lambda text: None):
    """Take a loaded file and its rows out of a register."""
    reason = _reason(reason)
    table, lines = _tables(role)
    with closing(_open(home, role)) as c, c:
        if role in ('LG', 'RAF', 'EMD'):
            say('Reading the register')
            linefiles.ready(home, c, linefiles.TABLES[lines].signatures)
        c.execute('BEGIN IMMEDIATE')
        row = _file(c, role, ident)
        say(f'Removing {row["name"]}')
        kept, more = 0, ''
        if role == 'Exchange rates':
            pairs = c.execute('SELECT ccy,period FROM fx_rate WHERE file=?', (row['id'],)).fetchall()
            count = c.execute(f'DELETE FROM {lines} WHERE file=?', (row['id'],)).rowcount
            left = sum(1 for p in pairs if c.execute('SELECT 1 FROM fx_rate WHERE ccy=? AND period=? LIMIT 1', tuple(p)).fetchone())
            more = f' {left:,} of them now come from an earlier file; {len(pairs) - left:,} have no rate any more.'
        else:
            count = linefiles.counts(c, lines).get(row['id'], 0)
            linefiles.drop(c, lines, row['id'])
            if role in ('LG', 'RAF', 'EMD'):
                kept = _reread(home, c, role, row['id'], say)
                if kept:
                    more = f' {kept:,} of them are also in files loaded later and stay with those.'
            elif role == 'Reissue' and count:
                more = ' If links from this file were used to refresh original tickets, run Reissues under Computations again for those subnominals.'
        c.execute(f'DELETE FROM {table} WHERE id=?', (row['id'],))
        if role == 'EMD':
            for name in ('emd_coupon', 'emd_read', 'emd_month'):
                c.execute(f'DELETE FROM {name} WHERE file=?', (row['id'],))
        _note(c, role, row, 'remove', f'Removed from {row.get("period") or "the register"}: {count:,} rows' + (f', {kept:,} kept by later files' if kept else ''), reason, actor)
    return f'{row["name"]} was removed with {count:,} rows.{more} The original file is kept.'


TURN = 250_000  # lines sorted at a time


def _turns(found, table, alias, ids, tail, args):
    """tail and args of a query for some lines at a time, in the order of the uploads ids: sorting a million lines at once takes 300 MB."""
    if not ids or not isinstance(found, linefiles.Lines):
        yield tail, args
        return
    for ident in ids:
        low, high = found.db.execute(f'SELECT min(line),max(line) FROM {found.source(table, [ident])}').fetchone()
        for at in range(low, high + 1, TURN) if low is not None else ():
            yield f"{tail}{' AND ' if ' WHERE ' in tail else ' WHERE '}{alias}.file=? AND {alias}.line BETWEEN ? AND ?", (*args, ident, at, at + TURN - 1)


def export(home, role, q, dest):
    """Save the rows of a register, for the filter on its screen, as a workbook."""
    _tables(role)
    doc, period, ccy = (str(q.get(k, '')).strip() for k in ('doc', 'period', 'ccy'))
    month = e.period_key(period) if period else ''
    facts = [('Month', month or 'All months')]
    if role in archive.REGISTERS:
        with closing(_open(home, role)) as c:
            facts.append(('Archive', archive.note(c, role, month)))
    if role == 'Exchange rates':
        facts.append(('Currency', ccy.upper() or 'All currencies'))
    else:
        facts.append(('Ticket' if role != 'EMD' else 'EMD or ticket', doc or 'All'))

    def lines(c, cells):
        """The rows of a register in line files, for its sheet."""
        with opened(c) as found:
            for sql, part in _turns(found, _tables(role)[1], alias, not doc and uploads(c), tail, args):
                yield from cells.rows(found, columns, sql + order, part, whole=[columns.index(alias + '.line')])
    if role in ('LG', 'RAF'):
        filt, args, month = ticket360.matching(doc, month)
        head, money, columns, order, alias, tail, args = ticket360.REF_HEAD, (6, 7), ticket360.COLUMNS, ticket360.ORDER, 'l', ticket360.FROM + filt, (role, *args)
        uploads = lambda c: ticket360.uploads(c, role, month)
        opened = lambda c: linefiles.search(home, c, 'ref_line', ('doc',), wildcard.clean(doc), uploads(c))
    elif role == 'EMD':
        tail, args = emd.matching(doc, month)
        uploads, opened = lambda c: emd.newest(c, month), lambda c: emd.opened(home, c, doc, month)
        with closing(_open(home, role)) as c, opened(c) as found:  # the linked ticket and the AED amount only when there are any
            has = found.execute("SELECT count(nullif(r.ticket,'')),count(r.aed)" + tail, args).fetchone()
        keep = [i for i, name in enumerate(emd.HEAD) if name not in emd.SOME or has[emd.SOME.index(name)]]
        head, columns, order, alias = [emd.HEAD[i] for i in keep], tuple(emd.COLUMNS[i] for i in keep), emd.ORDER, 'r'
        money = tuple(i for i, name in enumerate(head) if name.startswith('Amount'))
    elif role == 'Paid Seat':
        tail, args = related.paid_matching(doc, month)
        head, money, columns, order, alias = related.PAID_HEAD, related.PAID_MONEY, related.PAID_COLUMNS, related.PAID_ORDER, 'r'
        uploads, opened = lambda c: related.paid_uploads(c, month), lambda c: related.paid_opened(home, c, doc, month)
    elif role == 'Reissue':
        head, money = tickets.REISSUE_HEAD, ()
        lines = lambda c, cells: tickets.links(home, c, tickets.matching(home, c, doc, month), cells=cells)
    else:
        tail, args = rates.matching(ccy, month)
        head, money = rates.LIST_HEAD, ()
        lines = lambda c, cells: ([r[0], r[1], Decimal(r[2]), *r[3:]] for r in c.execute(rates.SELECT + tail + rates.ORDER, args))
    title = {'LG': 'LG Pool', 'RAF': 'RAF Pool', 'EMD': 'EMD Register', 'Reissue': 'Reissue Pool'}.get(role, role)
    with report_style.Book(dest, title, facts) as b, closing(_open(home, role)) as c:
        c.execute('BEGIN')
        count = b.sheet(title, head, lambda cells: lines(c, cells), money)
    return dict(file=dest.name, rows=count)
