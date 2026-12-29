"""For the tests: a workspace whose financial year was closed, as versions up to 2026.12.12 did it.

The app does not close years any more. What such a version left has to open, be looked at and be taken back (years.py), so the tests make one
the same way. Nothing of the app imports this file.
"""
import json
import os
import shutil
import tempfile
from collections import OrderedDict
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import accounts
import archive
import datastore
import engine as e
import intake
import linefiles
import pool
import sides
import year_ops
from years import CLOSED, _has, carried, is_closed, label, last, parse, place, read, write, year_of

GUARD = '_yc_'  # begins the names of the triggers that refuse changes
REGISTERS = ('LG', 'RAF', 'Paid Seat', 'EMD', 'Reissue', 'CCD')
USUAL = {'LG': 3, 'RAF': 3, 'Paid Seat': 3, 'EMD': 3, 'Reissue': 12, 'CCD': 3}  # months the new year uses when nothing is said

# What each table of the pool was for the next year.
EMPTY = ('allocation', 'input_used', 'item_split', 'offset_batch', 'offset_batch_member', 'offset_group', 'offset_group_number', 'offset_proposal', 'proposal_ticket', 'group_reversal', 'group_reversal_item',
         'release', 'variance_release', 'opening_history', 'opening_history_item', 'manual_impact', 'manual_impact_post', 'gap_post', 'auto_remark_run', 'next_run', 'next_linked', 'next_linked_run', 'report_copy', 'reco_run', 'closed_pack', 'closed_sum', 'closed_code', 'closed_out',
         'closed_shelf', 'original_file', 'opening_part', CLOSED)
OF_LINES = ('item_account', 'order_code', 'line_more', 'annotation_audit')  # by Line ID: of the lines that go over
OF_ENTRIES = ('entry_transfer', 'entry_seen')


def back(month, by):
    """The month so many months before."""
    n = int(month[:4]) * 12 + int(month[5:]) - 1 - by
    return f'{n // 12:04d}-{n % 12 + 1:02d}'


def set_up(home, text, reason, actor):
    """Say which financial year the workspace is in."""
    year, reason = parse(text), intake.reason_text(reason)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        now, latest = year_of(c), c.execute('SELECT max(last) FROM scope').fetchone()[0] or ''
        if latest > last(year):
            raise ValueError(f'{accounts.month_text(latest)} is released already, which is after the end of FY {label(year)}.')
        if carried(c):
            raise ValueError(f'FY {label(now)} follows the closing of the year before it. Its year cannot be changed.')
        if now == year:
            raise ValueError('Nothing changed.')
        c.execute('INSERT INTO fiscal(id,year,actor) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET year=excluded.year,actor=excluded.actor,at=CURRENT_TIMESTAMP', (year, actor))
        c.execute('INSERT INTO fiscal_log(year,what,reason,actor) VALUES(?,?,?,?)', (year, f'Set to FY {label(year)}' + (f', was {label(now)}' if now is not None else ''), reason, actor))
    return f'This workspace is in FY {label(year)}, until {accounts.month_text(last(year))}.'


def guard(c, year, actor):
    """Within a save: from now on every change of the database on c is refused, by triggers of its own."""
    import replica
    c.execute(f'CREATE TABLE IF NOT EXISTS main.{CLOSED}(id INTEGER PRIMARY KEY CHECK(id=1),year INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    for table in replica._tables(c):
        if table != CLOSED:
            for how in ('INSERT', 'UPDATE', 'DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS main.{replica._q(GUARD + how[0].lower() + '_' + table)} AFTER {how} ON {replica._q(table)} WHEN EXISTS(SELECT 1 FROM {CLOSED}) "
                          f"BEGIN SELECT RAISE(ABORT,'FY {label(year)} is closed. Nothing can be changed in it.'); END")
    c.execute(f'INSERT OR REPLACE INTO main.{CLOSED}(id,year,actor) VALUES(1,?,?)', (year, actor))


def _flag(home, year, actor, save, on=True):
    """Close the databases of a year for changes. Each is a save of its own."""
    for dataset, connect in (('pool', pool.db), ('inputs', e.db)):
        def go():
            with closing(connect(home)) as c, c:
                c.execute('BEGIN IMMEDIATE')
                guard(c, year, actor) if on else c.execute(f'DELETE FROM main.{CLOSED}')
        save(f'FY {label(year)}', go)


def _held(c, end):
    return {(r['sub'], r['period']): r for r in c.execute("SELECT * FROM of_balance WHERE id IN (SELECT max(id) FROM of_balance WHERE kind='year' AND period=? GROUP BY sub)", (end,))}


def _table(c, year):
    """[dict] for each subnominal: what is open, the closing balance loaded for the year, and what is between them."""
    end, have, credits = last(year), _held(c, last(year)), sides.credits(c)
    opened = {s: (n, e.from_cents(v)) for s, n, v in c.execute(f"SELECT sub,count(*),sum({e.cents('aed')}) FROM item WHERE state IN ('open','pending') GROUP BY sub")}
    out = []
    for r in c.execute('SELECT * FROM scope' + (' WHERE 1=1' + sides.only(c) if sides.now() else '')).fetchall():
        sub, x = r['sub'], have.get((r['sub'], end))
        n, aed = opened.get(sub, (0, e.ZERO))
        gap = None if x is None else Decimal(x['aed']) - aed
        state = 'inactive' if not r['active'] else 'balance' if x is None else 'differs' if gap else 'ready'
        out.append(dict(sub=sub, side='credit' if sub in credits else 'debit', last=r['last'], lines=n, open=str(aed), balance=x['aed'] if x else None, at=x['at'] if x else '', by=x['actor'] if x else '',
                        gap=None if gap is None else str(gap), state=state, short=r['last'] < end))
    return sorted(out, key=lambda r: (len(r['sub']), r['sub']))


def picks(text, year):
    """{register: from which month on the new year uses it, '' for not at all} from what the screen sends: a number of months, all, or none."""
    try:
        given = json.loads(text) if isinstance(text, str) else text
        out = {}
        for kind in REGISTERS:
            value = str(given.get(kind, USUAL[kind])).strip()
            if value in ('all', 'none'):
                out[kind] = '0000-00' if value == 'all' else ''
            else:
                months = int(value)
                if not 0 <= months <= 600:
                    raise ValueError
                out[kind] = back(last(year), months - 1) if months else ''
        return out
    except (ValueError, TypeError, AttributeError):
        raise ValueError('Choose for each register how many months the new year uses.') from None


def _unguarded(c):
    """Take what refuses changes out of a copy of a closed database."""
    import replica
    for (name,) in c.execute("SELECT name FROM main.sqlite_master WHERE type='trigger'").fetchall():
        if name.startswith(GUARD):
            c.execute(f'DROP TRIGGER main.{replica._q(name)}')
    if _has(c, CLOSED):
        c.execute(f'DELETE FROM main.{CLOSED}')


def _pool(c, year, chosen, reason, actor):
    """Turn a copy of the pool of a closed year into the pool the next one starts with."""
    import receivables
    end, new = last(year), year + 1
    balance = {sub: r['aed'] for (sub, _), r in _held(c, end).items()}
    top = c.execute('SELECT coalesce(max(id),0) FROM item').fetchone()[0]
    top = max(top, (c.execute("SELECT last FROM id_registry WHERE kind='closed'").fetchone() or [0])[0])
    # What is left of an invoice has to know the documents that were split off it.
    given = []
    for r in c.execute("SELECT * FROM item WHERE state='pending' AND parent IS NOT NULL").fetchall():
        given += [(r['line_uid'], doc, str(fc), n) for (doc, fc), n in receivables.given(c, r).items()]
    c.execute("CREATE TEMP TABLE going AS SELECT line_uid,id FROM item WHERE state IN ('open','pending')")
    c.execute('CREATE UNIQUE INDEX temp.going_uid ON going(line_uid)')
    c.execute("DELETE FROM item WHERE state NOT IN ('open','pending') OR state IS NULL")
    c.execute('UPDATE item SET parent=NULL,split=NULL WHERE parent IS NOT NULL OR split IS NOT NULL')
    c.execute('DELETE FROM ar_given')
    c.executemany('INSERT INTO ar_given VALUES(?,?,?,?)', given)
    for table in EMPTY:
        if _has(c, table) and table != 'opening_history':
            c.execute(f'DELETE FROM main.{table}')
    c.execute('DELETE FROM opening_history')
    for table in OF_LINES:
        c.execute(f'DELETE FROM main.{table} WHERE line_uid NOT IN (SELECT line_uid FROM temp.going)')
    c.execute("DELETE FROM entry WHERE state<>'waiting' OR id NOT IN (SELECT entry FROM item_account WHERE entry<>'')")
    for table in OF_ENTRIES:
        c.execute(f'DELETE FROM main.{table} WHERE entry NOT IN (SELECT id FROM entry)')
    c.execute('DELETE FROM of_balance WHERE period<=?', (end,))
    for table in (linefiles.CATALOG, linefiles.ARCHIVE):
        c.execute(f"DELETE FROM main.{table} WHERE tbl='closed'")
    for r in c.execute('SELECT * FROM scope').fetchall():
        value = balance.get(r['sub'], r['balance']) if r['active'] else r['balance']
        c.execute('UPDATE scope SET last=?,balance=? WHERE sub=?', (end, value, r['sub']))
        c.execute('INSERT INTO opening_history(sub,action,period,balance,reason,actor) VALUES(?,?,?,?,?,?)', (r['sub'], 'carried', end, value, f'Closing of FY {label(year)}', actor))
    c.execute("INSERT INTO id_registry(kind,last) VALUES('closed',?) ON CONFLICT(kind) DO UPDATE SET last=max(last,excluded.last)", (top,))
    c.execute("DELETE FROM id_registry WHERE kind='unpacked'")
    c.execute('INSERT OR REPLACE INTO fiscal(id,year,carried,registers,actor) VALUES(1,?,?,?,?)', (new, max(top, 1), json.dumps(chosen), actor))
    c.execute('INSERT INTO fiscal_log(year,what,reason,actor) VALUES(?,?,?,?)', (new, f'Started with the closing of FY {label(year)}: {c.execute("SELECT count(*) FROM item").fetchone()[0]:,} open lines', reason, actor))
    c.execute('DROP TABLE temp.going')


def _inputs(c):
    """The same for the uploaded files and registers: everything stays listed, and what is not used goes into the archive afterwards."""
    if _has(c, 'original_file'):
        c.execute('DELETE FROM original_file')
    if _has(c, 'soc_batch'):  # the last snapshot of each Short / Over account is the one that is open
        c.execute('DELETE FROM soc_archive')
        c.execute('DELETE FROM soc_line WHERE batch NOT IN (SELECT latest FROM soc_account WHERE latest IS NOT NULL)')
        c.execute('DELETE FROM soc_batch WHERE id NOT IN (SELECT latest FROM soc_account WHERE latest IS NOT NULL)')


def _aside(work, year, chosen, actor, say):
    """Put the months the new year does not use into its archive, and take the ones it uses out of it: a month that was set aside at an
    earlier closing is used again when the administrator goes further back this time."""
    end, put, take = last(year), OrderedDict(), OrderedDict()
    for kind in (*archive.REGISTERS, *archive.SOURCES):
        with closing(archive._open(work, kind)) as c, c:
            if kind in archive.REGISTERS and kind != 'Reissue':
                archive._registers(c)
            held = archive._held(c, kind)
        since = chosen.get(kind, '')
        months = [m for m, x in held.items() if x['files'] and m <= end and (not since or m < since)]
        if months:
            put[kind] = sorted(months)
        if kind in chosen and since:
            months = [m for m, x in held.items() if x['out'] and since <= m <= end]
            if months:
                take[kind] = sorted(months)
    for some, away in ((put, True), (take, False)):
        if not some:
            continue
        done = archive.move(work, some, f'Closing of FY {label(year)}', actor, away, say=lambda text: say('Registers of the new year: ' + text))
        wrong = [r['text'] for r in done['done'] if not r['ok']]
        if wrong:
            raise ValueError(wrong[0])


def _prepare(home, work, year, chosen, reason, actor, say):
    """Make the databases of the next year in the empty folder work."""
    import compact
    import replica
    for dataset in (d for d in datastore.DATASETS if datastore.exists(home, d)):
        say(f'Copying the {dataset} data')
        target = datastore.snapshot(home, dataset, datastore.path(work, dataset))
        with closing(datastore.scratch(target)) as c:
            replica.detach(c)
            _unguarded(c)
            c.commit()
    say('Taking the open lines over')
    for dataset, connect in (('pool', lambda: pool.db(work)), ('inputs', lambda: e.db(work))):
        with closing(connect()) as c:
            c.execute('PRAGMA foreign_keys=OFF')
            with c:
                c.execute('BEGIN IMMEDIATE')
                _pool(c, year, chosen, reason, actor) if dataset == 'pool' else _inputs(c)
                if wrong := c.execute('PRAGMA main.foreign_key_check').fetchone():
                    raise RuntimeError(f'The lines taken over do not fit together ({wrong[0]}).')
    _aside(work, year, chosen, actor, say)
    _same(home, work, year)
    for dataset in ('inputs', 'pool'):
        compact.vacuum(work, dataset)


def _same(home, work, year):
    """The new year has to open with exactly what the closed one ended with, line by line."""
    said = "SELECT sub,line_uid,period,doc,inv,ofdoc,ccy,fc,aed,state,comment,remarks,notes,tag FROM item WHERE state IN ('open','pending') ORDER BY id"
    with closing(datastore.connect(home, 'pool', readonly=True)) as a, closing(datastore.connect(work, 'pool', readonly=True)) as b:
        old, new = a.execute(said), b.execute(said)
        while True:
            one, two = old.fetchmany(5000), new.fetchmany(5000)
            if [tuple(r) for r in one] != [tuple(r) for r in two]:
                raise RuntimeError('The open lines were not taken over as they are.')
            if not one:
                break
        opened = dict(b.execute(f"SELECT sub,sum({e.cents('aed')}) FROM item GROUP BY sub").fetchall())
        for r in b.execute('SELECT * FROM scope WHERE active=1'):
            if e.from_cents(opened.get(r['sub'], 0)) != Decimal(r['balance']):
                raise RuntimeError(f'{r["sub"]} would not open with its closing balance.')


def close(home, top, given, confirm, reason, actor, save=lambda label, fn: fn(), say=lambda text: None, replica_base=None):
    """Close the year that is worked in and start the next one. Returns the entry of the new year.

    replica_base: on a shared workspace, where the copies of this PC are."""
    import replica
    home, top, reason = Path(home), Path(top), intake.reason_text(reason)
    with closing(pool.db(home)) as c, sides.whole():
        year = year_of(c)
        if year is None:
            raise ValueError('Set the financial year first.')
        if confirm != f'CLOSE {label(year)}':
            raise ValueError(f'Type CLOSE {label(year)} to confirm.')
        if is_closed(c):
            raise ValueError(f'FY {label(year)} is closed, or a closing of it was interrupted. Open it again first.')
        rows = _table(c, year)
        left = [r['sub'] for r in rows if r['state'] in ('balance', 'differs')]
        if not rows or left:
            raise ValueError(f'FY {label(year)} cannot be closed yet: ' + ('there is no subnominal.' if not rows else f'{", ".join(left[:8])}{" and others" if len(left) > 8 else ""} {"has" if len(left) == 1 else "have"} no closing balance yet, or a difference.'))
    chosen = picks(given, year)
    shared = datastore.sharing(home)
    old = read(top) or [dict(year=year, folder='', id=shared.ident if shared else '', at='', by='')]
    entry = dict(year=year + 1, folder=f'FY{label(year + 1)}', id='', at='', by='')
    target = place(top, entry)
    if target.exists() and any(target.iterdir()):
        raise ValueError(f'The folder {target} is there already. Move it away first.')
    earlier = [place(top, y) for y in reversed(old)]
    say('Closing the year for changes')
    made = False
    try:
        _flag(home, year, actor, save)
        if shared:
            shared.sync()
        with tempfile.TemporaryDirectory(dir=home if not shared else None, prefix='.next-year-') as tmp:
            work = Path(tmp) / 'work'
            work.mkdir()
            _prepare(home, work, year, chosen, reason, actor, say)
            target.mkdir(parents=True, exist_ok=True)
            made = True
            if shared:
                # Its line files are those of the closed year, which the shared folder has.
                entry['id'] = replica.share(work, target, replica_base=replica_base, account=actor, progress=say, earlier=[*earlier, home])
            else:
                for dataset in (d for d in datastore.DATASETS if datastore.exists(work, d)):
                    os.replace(datastore.path(work, dataset), datastore.path(target, dataset))
        now = datetime.now().isoformat(timespec='seconds')
        write(top, [*old[:-1], dict(old[-1], at=now, by=actor), entry])
    except BaseException:
        if made:
            shutil.rmtree(target, ignore_errors=True)
        _flag(home, year, actor, save, on=False)
        raise
    return entry


def balance(home, values, period):
    """Load the closing balances of a year: {subnominal: AED}."""
    with closing(pool.db(home)) as c, c:
        c.executemany("INSERT INTO of_balance(sub,period,kind,aed,source,actor) VALUES(?,?,'year',?,'test','test')", [(s, period, str(e.money(v))) for s, v in values.items()])


def close_app(b, given='{}', confirm=None):
    """Close the year of a running app, set to that of its months when nobody set it."""
    with closing(pool.db(b._home)) as c:
        year = year_of(c)
    entry = close(b._home, b._top, given, confirm or f'CLOSE {label(year)}', 'audited', b._actor, year_ops._save(b), replica_base=__import__('shared_mode').base() if b._sharing_now else None)
    year_ops.follow(b)
    return dict(year=label(entry['year']))
