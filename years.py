"""Financial years, from April to March, each in a folder of its own.

    <data or shared folder>/            the first year: the databases, objects/, lines/ and the rest, as they always were
    <data or shared folder>/FY2027-28/  the next year, laid out the same
    <data or shared folder>/17029-years.json   the years, the latest last: that one is worked in

Every year is a whole workspace. When a year is closed (close()) the next one starts with what is still open: the open lines with
their account, entry, order code and comments, the OF balances as the opening, the staff and everything that is set up. The closed year keeps
what was reconciled, released, uploaded and reported in it. Triggers in its databases refuse every change, whichever PC or window tries, so
its closing balance stays what it is.

The register files are not copied. The new year has the list of them, and reads the ones it uses in the folder of the year that has them
(datastore.follow). The administrator chooses at the closing from which month on each register is used; the months before are in the archive
of the new year: nothing reads them until somebody asks for them for one run (choosing()), Document 360 is told to look there, or they are brought
back for good under Admin panel > Archive.

A closing is taken back by deleting the new year (undo()): the closed one can be worked in again, and is closed again later.
"""
import contextlib
import json
import os
import re
import shutil
import tempfile
from collections import OrderedDict
from contextlib import closing, nullcontext
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import accounts
import archive
import balances
import datastore
import engine as e
import headings
import intake
import linefiles
import pool
import sides

FILE = '17029-years.json'
START = 4  # April
FORMAT = 1
CLOSED = 'year_closed'  # a table with a row while the year is closed
GUARD = '_yc_'  # begins the names of the triggers that refuse changes
REGISTERS = ('LG', 'RAF', 'Paid Seat', 'EMD', 'Reissue', 'CCD')  # the administrator says how far back the new year uses them
USUAL = {'LG': 3, 'RAF': 3, 'Paid Seat': 3, 'EMD': 3, 'Reissue': 12, 'CCD': 3}  # months offered first

# What each table of the pool is for the next year. test_years.py fails when a table is in none of these.
EMPTY = ('allocation', 'input_used', 'item_split', 'offset_batch', 'offset_batch_member', 'offset_group', 'offset_group_number', 'offset_proposal', 'proposal_ticket', 'group_reversal', 'group_reversal_item',
         'release', 'variance_release', 'opening_history', 'opening_history_item', 'manual_impact', 'manual_impact_post', 'gap_post', 'auto_remark_run', 'next_run', 'next_linked', 'next_linked_run', 'report_copy', 'reco_run', 'closed_pack', 'closed_sum', 'closed_code', 'closed_out',
         'closed_shelf', 'original_file', 'opening_part', CLOSED)
OF_LINES = ('item_account', 'order_code', 'line_more', 'annotation_audit')  # by Line ID: of the lines that go over
OF_ENTRIES = ('entry_transfer', 'entry_seen')
CARRIED = ('item', 'scope', 'entry', 'of_balance', 'ar_given', 'line_file', 'line_archive', 'fiscal')  # looked at one by one in _pool()
KEPT = ('erased', 'prepared_switch', 'closing_day', 'report_logo', 'sub_off', 'account', 'account_audit', 'account_sub', 'entry_column', 'remark', 'review_link', 'workspace_switch', 'shared_tag', 'shared_tag_seen', 'gap_limit', 'manual_tolerance', 'sub_credit', 'sub_credit_log', 'subnominal_status', 'subnominal_audit', 'id_registry', 'ticket_file',
        'reissue_refresh', 'value_run', 'value_set', 'computed', 'other_set', 'report_relationship', 'report_relationship_audit', 'saved_report', 'saved_lookup', 'archive_log', 'register_audit', 'fiscal_log', 'rounded_to_2_decimals')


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


def back(month, by):
    """The month so many months before."""
    n = int(month[:4]) * 12 + int(month[5:]) - 1 - by
    return f'{n // 12:04d}-{n % 12 + 1:02d}'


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


def guess(c):
    """The year of a workspace nobody set one for: that of its latest month, or of today."""
    r = c.execute('SELECT max(last) FROM main.scope').fetchone() if _has(c, 'scope') else None
    return of_month(r[0] if r and r[0] else date.today().strftime('%Y-%m'))


def is_closed(c):
    return _has(c, CLOSED) and c.execute(f'SELECT 1 FROM main.{CLOSED}').fetchone() is not None


def within(c, period, what):
    """Refuse a month after the end of the year that is worked in."""
    year = year_of(c)
    if year is not None and period > last(year):
        raise ValueError(f'{accounts.month_text(period)} belongs to FY {label(of_month(period))}. {what} there after FY {label(year)} is closed, under Admin panel > Financial year.')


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


# ---- a closed year refuses changes ----------------------------------------------------------------------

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
    """Close the databases of a year for changes, or open them again. Each is a save of its own."""
    for dataset, connect in (('pool', pool.db), ('inputs', e.db)):
        def go():
            with closing(connect(home)) as c, c:
                c.execute('BEGIN IMMEDIATE')
                if on:
                    guard(c, year, actor)
                elif _has(c, CLOSED):
                    c.execute(f'DELETE FROM main.{CLOSED}')
        save(f'FY {label(year)}', go)


# ---- is it ready to be closed ------------------------------------------------------------------------------

HEAD = ('Subnominal', 'Released to', 'Open lines', 'Open AED', 'Closing balance in OF AED', 'Loaded', 'By', 'OF minus open lines AED', 'State')


def _table(c, year):
    """[dict] for each subnominal: what is open, the closing balance loaded for the year, and what is between them."""
    end, have, credits = last(year), balances.held(c, 'year', [last(year)]), sides.credits(c)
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


def _months(home, end):
    """{register: [(month, files, lines, files in the archive)]} of the months up to end, for choosing how many the next year uses."""
    out = {}
    for kind in REGISTERS:
        with closing(archive._open(home, kind)) as c, c:
            if kind in archive.REGISTERS and kind != 'Reissue':
                archive._registers(c)
            held = archive._held(c, kind)
        out[kind] = [[m, len(x['files']) + len(x['out']), x['lines'], len(x['out'])] for m, x in sorted(held.items()) if m <= end]
    return out


def status(home, top, full=True):
    """What the screens of the closing show."""
    with closing(pool.db(home)) as c:
        year, found = year_of(c), guess(c)
        at = year if year is not None else found
        rows = _table(c, at)
        with sides.whole():
            every = _table(c, at)
        log = [[r['at'], f'FY {label(r["year"])}', r['what'], r['reason'], r['actor']] for r in c.execute('SELECT * FROM fiscal_log ORDER BY id DESC LIMIT 50')]
        chosen = json.loads(r[0]) if (r := c.execute('SELECT registers FROM fiscal').fetchone()) else {}
        stuck = is_closed(c)
    todo = {k: [r['sub'] for r in every if r['state'] == k] for k in ('balance', 'differs')}
    years = read(top)
    return dict(year=label(at), set=year is not None, end=last(at), end_text=accounts.month_text(last(at)), next=label(at + 1), rows=rows, headers=HEAD, todo=todo, ready=year is not None and bool(every) and not any(todo.values()),
                subs=len(every), months=_months(home, last(at)) if full else {}, usual=USUAL, chosen=chosen, log=log, log_headers=('When (UTC)', 'Year', 'What', 'Reason', 'By'), stuck=stuck,
                years=[dict(fy=label(y['year']), at=y.get('at', ''), by=y.get('by', '')) for y in years])


# ---- the lines that explain a difference --------------------------------------------------------------------

LINE_HEAD = ('Subnominal', 'Document Number', 'Invoice Number', 'OF DOC', 'Currency', 'Entered Value', 'Accounted Value (AED)', 'Branch', 'Sale / Refund', 'Comment', 'Final remarks', 'Order code')
SOURCE = 'Annual closing'


def line_template(home, dest, allowed=None):
    """An Excel file to list the exceptions that explain the differences, with the subnominals that have one."""
    import report_style
    with closing(pool.db(home)) as c:
        year = year_of(c)
        rows = [r for r in _table(c, year if year is not None else guess(c)) if r['state'] == 'differs' and (allowed is None or r['sub'] in allowed)]
        remarks = [(r['text'],) for r in accounts.remarks(c)]
    if not rows:
        raise ValueError('No subnominal has a difference that is still to be explained.')
    with report_style.Book(dest, 'Exceptions at the closing', cover=False) as b:
        b.sheet('Exceptions', LINE_HEAD, [[r['sub'], *[None] * 4, None, Decimal(r['gap']), None, None, None, None, None] for r in rows], (5, 6), text=(0, 1, 2, 3, 4, 7, 8, 9, 10, 11))
        b.sheet('Differences', ('Subnominal', 'Closing balance in OF AED', 'Open lines AED', 'To explain AED'), [[r['sub'], Decimal(r['balance']), Decimal(r['open']), Decimal(r['gap'])] for r in rows], (1, 2, 3))
        b.sheet('How to', ('Step',), [('List the open items that are missing in the pool, or that must come off it, one on each row. The rows of a subnominal must add up to its difference.',),
                                      ('The first sheet starts with one row for each difference. Replace it by the real items.',), ('Each row needs a Document Number, an Invoice Number or an OF DOC.',),
                                      ('Sale / Refund: Sale, Refund, Others or blank. A Receivables row without a document waits for its breakup.',)], listed=False)
        b.sheet('Lists', ('Final remarks',), remarks, listed=False)
    return dict(name=dest.name, subs=len(rows))


def _lines(c, path):
    """The rows of a filled file, checked: [(row, subnominal, values for pool.insert_all, order code)]."""
    import lookup
    import manual_month
    import order_codes
    data = lookup.read_file(path, 'Exceptions')
    at = headings.places(data['headers'], LINE_HEAD[:8], LINE_HEAD[8:], 'The list')
    if at is None:
        raise ValueError(f"The list lacks the column {', '.join(headings.lacking(data['headers'], LINE_HEAD[:8]))}. Use the template.")
    read_ = [at.get(h) for h in LINE_HEAD]  # other columns do not matter
    out, wrong = [], []
    for n, row in enumerate(data['rows'], 2):
        cells = [str(row[i]) if i is not None and i < len(row) else '' for i in read_]
        if not any(cells):
            continue
        try:
            sub = e.normalize_sub(cells[0])
            _, doc, inv, ofdoc, ccy, fc, aed, branch, tag, comment, remark, order = cells
            number = lambda v: '' if v.strip() == '' else str(balances._money(v))
            r = manual_month._row(n, [doc, inv, ofdoc, ccy, number(fc), number(aed), branch, '', tag, comment, remark, '', '', ''])
            out.append((n, sub, dict(r, remark=accounts.canonical(c, remark) if remark.strip() else ''), order_codes.clean(order)))
        except ValueError as exc:
            wrong.append(f'Row {n}: {exc}')
    if wrong:
        raise ValueError('Nothing can be added. ' + ' '.join(wrong[:8]) + (f' And {len(wrong) - 8} more rows.' if len(wrong) > 8 else ''))
    return out


def add_lines(home, path, reason, actor, allowed=None, proof=None):
    """Add the exceptions of a filled file, so that the pool agrees with the closing balances. Without proof they are only checked.

    The rows of each subnominal have to be its difference, to the fils."""
    import hashlib
    import order_codes
    import originals
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE' if proof else 'BEGIN')
        year = year_of(c)
        if year is None:
            raise ValueError('Set the financial year first, under Admin panel > Financial year.')
        with sides.whole():
            table = {r['sub']: r for r in _table(c, year)}
        rows, total = _lines(c, path), OrderedDict()
        for _, sub, r, _ in rows:
            at = total.setdefault(sub, [0, e.ZERO])
            at[0] += 1
            at[1] += r['aed']
        wrong = []
        for sub, (n, aed) in total.items():
            x = table.get(sub)
            if x is None or allowed is not None and sub not in allowed:
                wrong.append(f'{sub} is not one of your subnominals here.')
            elif x['state'] != 'differs':
                wrong.append(f'{sub} has no difference to explain.' if x['state'] == 'ready' else f'{sub} has no closing balance yet.' if x['state'] == 'balance' else f'{sub} is inactive.')
            elif aed != Decimal(x['gap']):
                wrong.append(f'{sub}: the rows add up to {aed:,.2f}, the difference is {Decimal(x["gap"]):,.2f}.')
        if wrong:
            raise ValueError('Nothing can be added. ' + ' '.join(wrong[:8]))
        mark = hashlib.sha256(repr([[k, v[0], str(v[1]), table[k]['open'], table[k]['balance']] for k, v in total.items()]).encode()).hexdigest()
        shown = [[sub, n, str(aed), table[sub]['gap']] for sub, (n, aed) in total.items()]
        if not proof:
            return dict(rows=shown, headers=('Subnominal', 'Rows', 'Their total AED', 'Difference AED'), proof=mark, lines=len(rows), subs=list(total))
        if proof != mark:
            raise ValueError('The pool changed after the check. Check the file again.')
        reason, end, top = intake.reason_text(reason), last(year), c.execute('SELECT coalesce(max(id),0) FROM item').fetchone()[0]
        waits = lambda r: r['branch'].casefold() == 'receivables' and not r['doc']
        pool.insert_all(c, ((sub, end, r['branch'], r['doc'], r['ofdoc'], r['inv'], r['ccy'], r['fc'], r['aed'], f'{SOURCE} FY {label(year)}', n, 'pending' if waits(r) else 'open',
                             'Awaiting breakup' if waits(r) else reason, '', r['tag'], r['notes'][0], r['remark'], '') for n, sub, r, _ in rows))
        made = [r[0] for r in c.execute('SELECT line_uid FROM item WHERE id>? ORDER BY id', (top,))]
        order_codes.put(c, {uid: order for uid, (*_, order) in zip(made, rows) if order}, actor)
        c.executemany('INSERT INTO fiscal_log(year,what,reason,actor) VALUES(?,?,?,?)', ((year, f'{sub}: {n:,} exceptions added at the closing, AED {aed:,.2f}', reason, actor) for sub, (n, aed) in total.items()))
        # The lines stand for whatever OF has up to the end of the year, so no month before it can be released any more.
        c.executemany('UPDATE scope SET last=?,balance=? WHERE sub=?', ((end, table[sub]['balance'], sub) for sub in total))
        originals.keep(c, home, path, 'Exceptions at the closing', actor=actor)
    return dict(added=len(rows), subs=list(total))


# ---- what goes over into the next year ------------------------------------------------------------------------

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
    balance = {sub: r['aed'] for (sub, _), r in balances.held(c, 'year', [end]).items()}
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


# ---- closing a year, and taking that back -------------------------------------------------------------------------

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
    _flag(home, year, actor, save, on=False)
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
    _flag(old_home, old['year'], actor, save, on=False)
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
