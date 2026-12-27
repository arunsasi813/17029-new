"""Register lines in files: each upload's LG, RAF, EMD, Paid Seat, Reissue and CCD lines once, as Parquet.

    lines/<table>/<sha256 of the file>.parquet

These lines are by far the most data the app holds. Sorted by ticket in a column file, a line takes
about 12 bytes; in a database table with the indexes a search needs it takes 160. A search reads only
the part of each file its tickets are in, so finding one among millions still takes milliseconds.

The database keeps the catalog, line_file: which files hold the lines of which upload. A file is written
once, checked by reading it back, and never changed, so on a shared workspace the same file serves every
PC: it is copied from the shared folder when a screen first needs it (datastore.need_files), and dropped
again when it was not used for a while. A long upload is written in portions, so no file is larger than
about 6 MB and writing one takes little memory.

Two ways to read:
  execute()  runs SQL on the lines in DuckDB: pages, counts, exports, searches for a part of a number.
             The tables have the columns, the texts and the names they always had.
  fetch()    puts the lines of some tickets, or of some uploads, into a temporary table of the same name on
             a SQLite connection, where SQL that joins them with other tables finds them. links() does so for
             tickets with the chain of their reissues.

A repeated line is found with its signature, 8 bytes of the SHA-256 of all its source columns. Those are
in files of their own (ref_sig, emd_sig): only the PC that uploads needs them.

Old uploads can be put in the archive (archive.py). They are named in line_archive, and nothing reads their
lines then, because every reader finds its files through listed(). Who has to see them says so: archives=True.
"""
import csv
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

import datastore
import stopping
import wildcard

_here = threading.local()  # what choosing() says
FOLDER = 'lines'
CATALOG = 'line_file'
ARCHIVE = 'line_archive'
GROUP_ROWS = 20480    # lines a search reads at a time
KEEP_LOOSE = 3600     # seconds a file no upload names is kept: a save may be about to name it
I, V, M = 'INTEGER', 'VARCHAR', 'DECIMAL(18,2)'
T, N, U = 'ticket', 'number', 'line ID'  # texts that nearly always are a ticket, a plain whole number, or a Line ID, stored as numbers
NUMBER = re.compile(r'(?:[0-9]{3}-?)?[0-9]{10}')
REGULAR = "regexp_full_match({0}, '([0-9]{{3}}-?)?[0-9]{{10}}')"
PLAIN = "regexp_full_match({0}, '0|[1-9][0-9]{{0,17}}')"
SERIAL = "regexp_full_match({0}, 'L[0-9A-Z]{{9}}')"  # as the pool numbers its lines
DIGITS = "'0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'"
SPLIT = '\x1f'  # between the values of a list in one text


class Table:
    """One kind of line: its columns as SQL sees them, how they are stored, and the temporary table fetch() fills."""

    def __init__(self, dataset, upload, columns, order, key, indexes=(), signatures='', files=None, part=250_000, added=()):
        self.dataset, self.upload, self.order, self.files = dataset, upload, order, files  # files: the table of the uploads, and its columns
        self.part = part  # lines in one file, about 3 MB: what is sorted in memory at a time, however long the upload is
        # (name, type, what it usually is). For an amount or a Line ID the column it is stored as a difference to; for a text the
        # expression that usually gives it, with {column} for another one: it is stored only where it differs.
        self.columns = [(c + (None,))[:3] for c in columns]
        self.names = [c[0] for c in self.columns]
        self.key, self.indexes, self.signatures = key, indexes, signatures
        self.added = added  # amounts and texts that files of earlier versions do not have

    def stored(self):
        """SELECT list that turns the lines as they came into the stored columns."""
        out = []
        for name, kind, base in self.columns:
            if kind == T:  # airline code and number apart: numbers pack well and are found by their last ten digits
                fits = REGULAR.format(name)
                out += [f'CASE WHEN {fits} THEN left({name},length({name})-10) END AS {name}_c', f'CASE WHEN {fits} THEN CAST(right({name},10) AS BIGINT) END AS {name}_n',
                        f'CASE WHEN {fits} THEN NULL ELSE {name} END AS {name}_x']
            elif kind == N:
                out += [f'CASE WHEN {PLAIN.format(name)} THEN CAST({name} AS BIGINT) END AS {name}_n', f'CASE WHEN {PLAIN.format(name)} THEN NULL ELSE {name} END AS {name}_x']
            elif kind == U:  # numbered in the order of the lines, so the difference hardly changes
                value = '+'.join(f'(strpos({DIGITS},substr({name},{i + 2},1))-1)*{36 ** (8 - i)}' for i in range(9))
                out += [f'CASE WHEN {SERIAL.format(name)} THEN {value}-{base} END AS {name}_d', f'CASE WHEN {SERIAL.format(name)} THEN NULL ELSE {name} END AS {name}_x']
            elif kind == V and base:
                out.append(f"nullif({name},{base.format_map({n: n for n in self.names})}) AS {name}")
            elif base:  # mostly the same amount again
                out.append(f'CAST({name}-coalesce({base},0) AS {M}) AS {name}')
            else:
                out.append(name)
        return ', '.join(out)

    def shown(self, name):
        kind, base = next((k, b) for n, k, b in self.columns if n == name)
        if kind == T:
            return f"CASE WHEN {name}_n>=1000000000 THEN {name}_c||{name}_n WHEN {name}_n IS NULL THEN {name}_x ELSE {name}_c||lpad(CAST({name}_n AS VARCHAR),10,'0') END"
        if kind == N:
            return f'coalesce(CAST({name}_n AS VARCHAR),{name}_x)'
        if kind == U:
            return f"CASE WHEN {name}_d IS NULL THEN {name}_x ELSE 'L'||" + '||'.join(f'substr({DIGITS},CAST((({name}_d+{base})//{36 ** (8 - i)})%36 AS INTEGER)+1,1)' for i in range(9)) + ' END'
        if kind == V and base:
            return f"coalesce({name},{base.format_map({n: self.shown(n) for n in self.names if '{' + n + '}' in base})})"
        if kind == M:
            return f"CAST(CAST({name}+coalesce({base},0) AS {M}) AS VARCHAR)" if base else f'CAST({name} AS VARCHAR)'
        return name

    def among(self, name, texts):
        """(condition, arguments) on the stored columns: the column holds one of these texts."""
        kind, base = next((k, b) for n, k, b in self.columns if n == name)
        texts = sorted({str(t) for t in texts})
        shown = lambda: (lambda sql, arg: (f'{self.shown(name)} IN (SELECT {sql})', arg))(*many(texts))
        if kind not in (T, N, U):
            found, arg = shown()
            return found, [arg]
        if kind == T:
            whole, other = map(sorted, parted(texts))
        else:
            numbers = {t for t in texts if re.fullmatch('0|[1-9][0-9]{0,17}' if kind == N else 'L[0-9A-Z]{9}', t)}
            whole, other = [int(t) if kind == N else int(t[1:], 36) for t in sorted(numbers)], [t for t in texts if t not in numbers]
        found, args = [], []
        for column, how, values in ((f'{name}_d+{base}' if kind == U else f'{name}_n', 'BIGINT', whole), (f'{name}_x', V, other)):
            if values:
                sql, arg = many(values, how)
                found.append(f'{column} IN (SELECT {sql})')
                args.append(arg)
        if kind == T and whole:  # by the number first, which is quick, then exactly
            exact, arg = shown()
            return f"(({' OR '.join(found)}) AND {exact})", [*args, arg]
        return '(' + ' OR '.join(found) + ')' if found else 'false', args

    def near(self, wanted):
        """A condition on the stored columns that every line meets in which wildcard.ticket() or match() finds what is wanted: [(column,
        text with wildcards)], any of them. For a ticket it only looks at the number, which takes a tenth of the time of a look at the
        text. A query names it first, as the column near of view(), and then the exact condition, which decides among the lines left:
        DuckDB tests such conditions in the order they are written."""
        found = []
        for name, text in wanted:
            kind, base = next((k, b) for n, k, b in self.columns if n == name)
            if kind == T:
                found.append(f"{name}_n IS NULL OR {_near(f'{name}_n', f'{name}_c', 'carrier' if 'carrier' in self.names else '', text)}")
            elif kind == V and base in {'{' + n + '}' for n in self.names}:  # as another column, unless it is there
                found.append(f'{name} IS NOT NULL OR {self.near([(base[1:-1], text)])}')
            else:
                sql, args = wildcard.match(self.shown(name), text)
                parts = Lines.dialect(sql, args).split('?')
                found.append(''.join(x for pair in zip(parts, [*map(lit, args), '']) for x in pair))
        return '(' + ' OR '.join(found) + ')'

    def logical(self):
        """SELECT list that gives the lines back as they came, amounts as text."""
        return ', '.join(f'{self.shown(n)} AS {n}' if self.shown(n) != n else n for n in self.names)

    def numbers(self):
        """{column: (kind, SQL of the number it is stored as, NULL for a line where it is not)}: the last ten digits of a ticket, a whole
        number, a Line ID as SERIAL has them, an amount in fils."""
        out = {n: (kind, {T: f'{n}_n', N: f'{n}_n', U: f'{n}_d+{base}', M: f"CAST(CAST({n}{f'+coalesce({base},0)' if base else ''} AS DECIMAL(20,2))*100 AS BIGINT)"}[kind]) for n, kind, base in self.columns if kind in (T, N, U, M)}
        same = {n: base[1:-1] for n, kind, base in self.columns if kind == V and base and base[1:-1] in out}  # as another column, unless it is there
        return {**out, **{n: (out[other][0], f'CASE WHEN {n} IS NULL THEN {out[other][1]} END') for n, other in same.items()}}

    def sorting(self):
        kinds = {n: k for n, k, _ in self.columns}
        return ', '.join(f'{n}_n NULLS LAST, {n}_x' if kinds[n] in (T, N) else n for n in self.order)

    def empty(self):
        kind = dict.fromkeys((T, M, N, U), V)
        return ', '.join(f'CAST(NULL AS {kind.get(k, k)}) AS {n}' for n, k, _ in self.columns)

    def create(self, name):
        kind = dict.fromkeys((T, M, N, U, V), 'TEXT')
        return f"CREATE TEMP TABLE IF NOT EXISTS {name}({', '.join(f'{n} {kind.get(k, k)}' for n, k, _ in self.columns)}, PRIMARY KEY({', '.join(self.key)})) WITHOUT ROWID"


SIGNATURES = Table('inputs', 'file', (('file', I), ('sig', 'BIGINT')), ('sig',), ('file', 'sig'), part=1_000_000)
TABLES = {
    'ref_line': Table('inputs', 'file', (('file', I), ('line', I), ('doc', T), ('carrier', V), ('coupon', V), ('account', V), ('ccy', V), ('fc', M), ('aed', M, 'fc'),
                                         ('refno', V), ('jv', V), ('other', V)), ('doc', 'line'), ('file', 'line'), ('(doc,carrier)',), 'ref_sig',
                      ('ref_upload', 'id,role,period,name')),
    'emd_row': Table('inputs', 'file', (('file', I), ('line', I), ('emd', T), ('ticket', T), ('ccy', V), ('fc', M), ('aed', M, 'fc'),
                                          ('c1', M, 'fc'), ('c2', M, 'fc'), ('c3', M, 'fc'), ('c4', M, 'fc'), ('rfic', V), ('rfis', V), ('uplift', V)), ('emd', 'line'), ('file', 'line'), ('(emd)', '(ticket)'), 'emd_sig',
                     ('emd_file', 'id,period,name'), added=('c1', 'c2', 'c3', 'c4', 'rfic', 'rfis', 'uplift')),  # c1 to c4: the FC by coupon; uplift: the month the row says itself
    'paid_row': Table('inputs', 'file', (('file', I), ('line', I), ('ticket', T), ('fc', M), ('ccy', V), ('status', V), ('och', M), ('tax', M), ('cre', M), ('pos', M), ('ho', M), ('loc', M), ('csh', M), ('lcl', M)),
                      ('ticket', 'line'), ('file', 'line'), ('(ticket)',), files=('paid_file', 'id,period,name'), added=('ccy', 'status', 'och', 'tax', 'cre', 'pos', 'ho', 'loc', 'csh', 'lcl')),  # NULL in a file of tickets and amounts only
    'ccd': Table('inputs', 'file_id', (('file_id', I), ('line', I), ('invoice', V), ('currency', V), ('amount', M), ('carrier', V), ('doc', T), ('charge', M, 'amount'), ('charge_ccy', V), ('tag', V),
                                       ('identity', 'BIGINT')), ('invoice', 'currency', 'line'), ('file_id', 'line'), ('(invoice,currency,file_id)',),
                 files=('files', 'id,role,coverage,kind,name')),
    'ticket_link': Table('pool', 'file', (('reissued', T), ('original', T), ('file', I)), ('reissued',), ('reissued',),
                         ('(original)', '(substr(reissued,4)) WHERE length(reissued)=13', '(substr(original,4)) WHERE length(original)=13'), files=('ticket_file', 'id,period,name,actor,at'), part=500_000),
    # The closed lines of the Offset Pool, each with its reconciliation group (closed.py).
    'closed': Table('pool', 'pack', (('pack', I), ('id', 'BIGINT'), ('sub', V), ('period', V), ('branch', V), ('doc', T), ('ofdoc', N), ('inv', V), ('ccy', V), ('fc', M), ('aed', M, 'fc'),
                                     ('filename', V), ('line', N), ('reason', V), ('gl_date', V), ('tag', V), ('row_token', V),
                                     ('reco_group', V, "'AUTO-'||{g_code}||printf('G%03d',{g_n})"), ('original_ticket', T), ('line_uid', U, 'id'), ('comment', V), ('remarks', V), ('notes', V),
                                     ('annotation_version', I), ('next_period', V), ('next_source', V),
                                     ('g_doc', V, '{doc}'), ('g_day', V), ('g_mode', V), ('g_residual', V), ('g_impact', V), ('g_unrepresented', V), ('g_tolerance', V), ('g_reason', V), ('g_actor', V),
                                     ('g_code', V), ('g_n', I), ('g_first', I)),
                    ('g_code', 'doc', 'g_n', 'id'), ('id',), ('(doc)', '(line_uid)', '(reco_group)')),
    # What the registers held for the open documents when somebody computed it (register_values.py): a set of lines for each subnominal, k the ticket.
    'register_value': Table('pool', 'pack', (('pack', I), ('sub', V), ('k', 'BIGINT'), ('run', I), ('months', V), ('lines', I), ('money', V), ('fc', M), ('aed', M), ('kin', 'BIGINT'), ('kins', I),
                                             *((k + end, M) for k in ('lg', 'raf', 'short', 'paid') for end in ('', '_r')), *((k + end, V) for k in ('c1', 'c2', 'c3', 'c4', 'emd', 'ccy') for end in ('', '_r')),
                                             ('next', V), ('next_aed', M), ('next_fc', V), ('next_ccy', V), ('pay', V), ('pay_r', V), ('pay_ccy', V), ('pay_ccy_r', V)), ('k',), ('k',),
                            added=('pay', 'pay_r', 'pay_ccy', 'pay_ccy_r')),  # Paid Seat with its currency; paid has the same without it, for an earlier version
    # What the other subnominals had open for the open documents of one, when somebody computed it (other_subs.py).
    'other_value': Table('pool', 'pack', (('pack', I), ('sub', V), ('k', 'BIGINT'), ('oth', M), ('oth_in', V), ('oth_r', M), ('oth_in_r', V), ('oth_o', M), ('oth_in_o', V)), ('k',), ('k',),
                         added=('oth_o', 'oth_in_o')),
    'ref_sig': SIGNATURES, 'emd_sig': SIGNATURES,
}


WORDS = dict(register_value='computed register values', other_value='values of other subnominals', ref_line='LG and RAF lines', emd_row='EMD rows', paid_row='Paid Seat rows', ccd='CCD lines', ticket_link='Reissue links', closed='closed offset lines',
             ref_sig='LG and RAF signatures', emd_sig='EMD signatures')


def lit(text):
    return "'" + str(text).replace("'", "''") + "'"


def _placed(n, text):
    """SQL: the ten digits of n end in text, where * is any digit."""
    found, text = [], text[-10:]
    for run in re.finditer('[0-9]+', text):
        size, low = len(run[0]), 10 ** (len(text) - run.end())
        if size + len(text) - run.end() == 10:
            found.append(f'{n} BETWEEN {int(run[0]) * low} AND {(int(run[0]) + 1) * low - 1}')
        else:
            found.append(f'({n}//{low})%{10 ** size}={int(run[0])}' if low > 1 else f'{n}%{10 ** size}={int(run[0])}')
    return ' AND '.join(found) or 'true'


def _near(n, code, carrier, text):
    """Table.near() for one ticket column. n: its last ten digits, code: the airline code it is written with, or '', carrier: a column
    with the airline code, or ''."""
    if re.fullmatch('[0-9*]{3}-[0-9%*]+', text):
        text = text[4:]
    elif '-' in text:  # stands only after an airline code
        return '(' + ' OR '.join(f"contains({c},'-')" for c in (code, carrier) if c) + ')'
    if re.search('[^0-9%*]', text):
        return 'true' if carrier else 'false'
    if '%' not in text:
        return f'({_placed(n, text)})' if len(text) >= 10 else 'false'
    front = lambda text: _placed(n, text.ljust(10, '*')) if len(text) <= 10 else 'false'  # the ten digits start with it
    like = lambda c, text: f"{c} LIKE {lit(text.replace('*', '_'))}"
    head, *middle, tail = text.split('%')
    run = max((r for part in middle for r in re.findall('[0-9]+', part)), key=len, default='')
    found = [_placed(n, tail)]
    if head.strip('*'):
        ways, own = [front(head)], [f"{like(code, head[:3] + '%')} AND {front(head[3:])}"]
        if head[3:4] == '*':  # in place of the hyphen
            own.append(f"{like(code, head[:3] + '-')} AND {front(head[4:])}")
        ways.append(f"{code}<>'' AND ({' OR '.join(own)})")
        if carrier:
            ways += [f'{like(carrier, head[:i])} AND {front(head[i:])}' for i in range(1, min(3, len(head)) + 1)] + [f"{like(carrier, head + '%')}", f'length({carrier})>3']
        found.append('(' + ' OR '.join(ways) + ')')
    if len(run) > 1:
        size = len(run)
        ways = [_placed(n, run + '*' * after) for after in range(11 - size)]
        across = lambda c, most: [f"{like(c, '%' + run[:i])} AND {front(run[i:])}" for i in range(1, min(most, size - 1) + 1)] + [f'contains({c},{lit(run)})']
        ways.append(f"{code}<>'' AND ({' OR '.join(across(f'left({code},3)', 3))})")
        if carrier:
            ways.append(f"{carrier}<>'' AND ({' OR '.join(across(carrier, size))})")
        found.append('(' + ' OR '.join(ways) + ')')
    if carrier and len(found) > 1:
        found = [found[0], f"({' AND '.join(found[1:])} OR {code}<>'' AND {carrier}<>'')"]
    return '(' + ' AND '.join(found) + ')'


def many(values, kind=V):
    """(SQL, argument) that gives these values in a query, for ... IN (SELECT {SQL}). They go over as one text: DuckDB takes a tenth of
    a millisecond for each item of a list, a hundred times as long."""
    values = list(values)
    if not values or any(v is None for v in values) or kind == V and any(SPLIT in v for v in values):
        return f'unnest(?::{kind}[])', values
    text = 'unnest(string_split(?,chr(31)))'
    return text if kind == V else f'CAST({text} AS {kind})', SPLIT.join(map(str, values))


def folder(home, table=''):
    return Path(home) / FOLDER / table if table else Path(home) / FOLDER


def where(home, table, name):
    """Where a line file is: in this workspace, or in that of an earlier year which has it (datastore.follow). Its own place when it is nowhere."""
    own = folder(home, table) / name
    if not own.is_file():
        for older in datastore.earlier(home):
            if (older / FOLDER / table / name).is_file():
                return older / FOLDER / table / name
    return own


def signature(digest):
    """The number a line is recognised by when another upload repeats it: from the SHA-256 of all its source columns."""
    return int.from_bytes(digest[:8], 'big', signed=True)


def schema(c):
    c.execute(f'CREATE TABLE IF NOT EXISTS {CATALOG}(tbl TEXT NOT NULL,file INTEGER NOT NULL,part INTEGER NOT NULL,name TEXT NOT NULL,rows INTEGER NOT NULL,bytes INTEGER NOT NULL,'
              'PRIMARY KEY(tbl,file,part)) WITHOUT ROWID')
    c.execute(f'CREATE TABLE IF NOT EXISTS {ARCHIVE}(tbl TEXT NOT NULL,file INTEGER NOT NULL,PRIMARY KEY(tbl,file)) WITHOUT ROWID')


def rows_of(c, sql, args):
    """The rows of a query, none when a table is missing."""
    try:
        return c.execute(sql, args).fetchall()
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc):  # a database this version has not prepared yet, opened to read
            return []
        raise


@contextmanager
def choosing(also=(), never=()):
    """For one run on this thread. also: {(table, upload)} that are read although they are in the archive, such as months of an earlier
    year (years.py). never: those that are left out even by who reads the archive."""
    was = getattr(_here, 'chosen', None)
    _here.chosen = (frozenset(also), frozenset(never))
    try:
        yield
    finally:
        _here.chosen = was


def _chosen(table, which):
    found = getattr(_here, 'chosen', None)
    return {file for name, file in found[which] if name == table} if found else set()


def archived(c, table):
    """The uploads of a table that are in the archive."""
    return {r[0] for r in rows_of(c, f'SELECT file FROM main.{ARCHIVE} WHERE tbl=?', (table,))} - _chosen(table, 0)


def used(c, table, uploads):
    """Those of these uploads that are not in the archive, in the same order."""
    out = archived(c, table)
    return [x for x in uploads if x not in out]


def listed(c, table, uploads=None, archives=False):
    """[(upload, part, name, lines, bytes)] of a table in its catalog on connection c, for some uploads or all. archives: also those in the archive."""
    wanted, out = None if uploads is None else {int(u) for u in uploads}, _chosen(table, 1) if archives else archived(c, table)
    return [tuple(r) for r in rows_of(c, f'SELECT file,part,name,rows,bytes FROM main.{CATALOG} WHERE tbl=? ORDER BY file,part', (table,))
            if (wanted is None or r[0] in wanted) and r[0] not in out]


def counts(c, table, archives=False):
    """{upload: lines} of a table."""
    out = {}
    for file, _, _, rows, _ in listed(c, table, archives=archives):
        out[file] = out.get(file, 0) + rows
    return out


def drop(c, table, upload):
    """Within a save: the lines of an upload are taken out of the register. Its files go once nothing names them (tidy)."""
    for name in (table, TABLES[table].signatures):
        if name:
            c.execute(f'DELETE FROM main.{CATALOG} WHERE tbl=? AND file=?', (name, int(upload)))


def parted(numbers):
    """(last ten digits as numbers, other texts) of documents, for a search in a ticket column."""
    whole, other = set(), set()
    for n in numbers:
        n = str(n or '')
        if NUMBER.fullmatch(n):
            whole.add(int(n[-10:]))
        elif n:
            other.add(n)
    return whole, other


class Rows:
    """The answer to a query, read as a SQLite cursor is."""

    def __init__(self, cur):
        self.cur, self.fetchone, self.fetchmany, self.fetchall = cur, cur.fetchone, cur.fetchmany, cur.fetchall

    def __iter__(self):
        while batch := self.cur.fetchmany(2000):
            yield from batch


class Lines:
    """The line files of one workspace, for one operation. Not shared between threads.

    inputs, pool: open connections to those databases whose catalog is read, as during a save, so that
    lines it has just listed are found too. Without one, the database is opened for a moment.
    archives: read the uploads in the archive as well.
    """

    def __init__(self, home, inputs=None, pool=None, archives=False):
        self.home, self.archives = Path(home), archives
        self._c = {k: v for k, v in (('inputs', inputs), ('pool', pool)) if v is not None}
        self._db = self._tmp = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None
        if self._tmp is not None:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None

    @property
    def temp(self):
        if self._tmp is None:
            folder(self.home).mkdir(parents=True, exist_ok=True)
            self._tmp = Path(tempfile.mkdtemp(prefix='.work-', dir=folder(self.home)))
        return self._tmp

    @property
    def db(self):
        if self._db is None:
            self._db = datastore.duck(self.temp / 'spill')
        return self._db

    def files(self, table, uploads=None):
        """The catalog rows of a table; on a shared workspace their files are copied to this PC first."""
        dataset = TABLES[table].dataset
        if dataset in self._c:
            rows = listed(self._c[dataset], table, uploads, self.archives)
        elif datastore.exists(self.home, dataset):
            with closing(datastore.connect(self.home, dataset, readonly=True)) as c:
                rows = listed(c, table, uploads, self.archives)
        else:
            rows = []
        if rows:
            datastore.need_files(self.home, table, [r[2] for r in rows])
            lost = [r for r in rows if not where(self.home, table, r[2]).is_file()]
            if lost:
                raise ValueError(f'{len(lost)} of the files with {WORDS[table]} are missing from {folder(self.home, table)}, for example {lost[0][2]}. '
                                 + ('Compute them again.' if table in ('register_value', 'other_value') else 'Restore them from a backup of the workspace.'))
        return rows

    def source(self, table, uploads=None):
        """The files of a table as a DuckDB relation, or '' when it has none."""
        rows, added = self.files(table, uploads), TABLES[table].added
        if not rows:
            return ''
        files = '[' + ','.join(lit(where(self.home, table, r[2])) for r in rows) + ']'
        if added:  # empty where a file does not have them
            return f"(SELECT * FROM read_parquet({files}, union_by_name=true) UNION ALL BY NAME SELECT {', '.join(f'CAST(NULL AS {kind}) AS {n}' for n, kind, _ in TABLES[table].columns if n in added)} WHERE false)"
        return f'read_parquet({files})'

    def view(self, *tables, uploads=None, wanted=(), numbers=False, where='true'):
        """Give execute() these tables under their names, with every upload or only some, and only the lines that meet a condition.
        wanted: they also get the column near, what Table.near() says on it. numbers: and those of Table.numbers(), with _n after the name;
        for a ticket column also, with _d, the last ten digits anywhere in the text, 0 when it has none."""
        for table in tables:
            spec, source = TABLES[table], self.source(table, uploads)
            more = [f'{spec.near(wanted) if source else True} AS near'] if wanted else []
            if numbers:
                given = {f'{n}_n': sql for n, (_, sql) in spec.numbers().items()}
                given.update({f'{n}_d': f"coalesce({n}_n,try_cast(right(regexp_replace({n}_x,'[^0-9]','','g'),10) AS BIGINT),0)" for n, kind, _ in spec.columns if kind == T})
                more += [f"{sql if source else 'CAST(NULL AS BIGINT)'} AS {name}" for name, sql in given.items()]
            self.db.execute(f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM (SELECT {', '.join([spec.logical() if source else spec.empty(), *more])}{' FROM ' + source if source else ' WHERE false'}) WHERE {where}")
        return self

    def give(self, c, name, columns, where=''):
        """Give execute() a small table of the database on c, for example the uploads with their months and names. columns: 'id,period'; whole numbers end in #."""
        kinds = [(f'"{x.rstrip("#")}"', 'BIGINT' if x[-1] == '#' or x == 'id' else V) for x in columns.split(',')]
        self.db.execute(f"CREATE OR REPLACE TABLE {name}({', '.join(f'{x} {k}' for x, k in kinds)})")
        rows = c.execute(f"SELECT {', '.join(x for x, _ in kinds)} FROM {name}{' WHERE ' + where if where else ''}")
        while batch := rows.fetchmany(50000):
            columns = [many(values, k) for values, (_, k) in zip(zip(*batch), kinds)]
            self.db.execute(f"INSERT INTO {name} SELECT {', '.join(sql for sql, _ in columns)}", [values for _, values in columns])
        return self

    def register(self, c, table, uploads=None, **more):
        """A register for execute(): its lines as in view(), and the table of its uploads as the database on c has it."""
        return self.view(table, uploads=uploads, **more).give(c, *TABLES[table].files)

    @staticmethod
    def dialect(sql, args=()):
        """SQL written for SQLite, where LIKE does not tell upper from lower case and the inputs database is attached as feeds."""
        if " LIKE '" in sql or any(isinstance(a, str) and a.upper() != a.lower() for a in args):  # LIKE is quicker, and the same without letters
            sql = sql.replace(' LIKE ', ' ILIKE ')
        return sql.replace('feeds.', '')

    def execute(self, sql, args=()):
        """Run SQL written for SQLite."""
        cur = self.db.cursor()
        cur.execute(self.dialect(sql, args), list(args))
        return Rows(cur)

    def page(self, table, upload, start, take):
        """The numbers of the lines on a page of one upload, for IN (...), so that only those are read with all their columns."""
        found = self.db.execute(f'SELECT line FROM {self.source(table, [upload])} ORDER BY line LIMIT {int(take)} OFFSET {int(start)}').fetchall()
        return ','.join(str(r[0]) for r in found)

    # ---- lines in a temporary table of a SQLite connection ------------------------------------------------

    def ways(self, columns, numbers):
        """[(condition, arguments)] on the stored columns for documents, by their last ten digits, whatever their airline code. A line
        with one of them meets one of the conditions. Ask them one at a time: DuckDB then reads only the parts of the files a number
        can be in, and only the lines it finds with all their columns."""
        whole, other = (numbers, set()) if isinstance(numbers, set) and all(isinstance(n, int) for n in numbers) else parted(numbers)
        found = []
        for name in columns:
            if whole and len(whole) <= 200:  # so few are compared with what each part of a file holds
                found.append((f"{name}_n IN ({','.join(map(str, sorted(whole)))})", []))
            for column, kind, values in ((f'{name}_n', 'BIGINT', whole if len(whole) > 200 else ()), (f'{name}_x', V, other)):
                if values:
                    sql, arg = many(sorted(values), kind)
                    found.append((f'{column} IN (SELECT {sql})', [arg]))
        return found

    def fetch(self, c, table, columns=(), numbers=None, where='', args=(), uploads=None, seen=None):
        """Add lines to temp.<table> of c: of some documents (numbers, in columns), some uploads, or a condition on the stored
        columns, or several [(condition, arguments)] of which a line has to meet one. seen is called with each line, for some lines
        more than once. Returns how many were added."""
        ways = where if isinstance(where, list) else [(where, list(args))]
        if numbers is not None:
            ways = [(' AND '.join(filter(None, (found, other))), [*more, *bound]) for found, more in self.ways(columns, numbers) for other, bound in ways]
        source = self.source(table, uploads) if ways else ''
        if not source:
            prepare(c, table)
            return 0
        return sum(self.pull(c, table, f"SELECT {TABLES[table].logical()} FROM {source}{' WHERE ' + found if found else ''}", more, seen) for found, more in ways)

    def pull(self, c, table, sql, args=(), seen=None):
        """Add the lines a DuckDB query gives, with every column of the table in its order, to temp.<table> of c."""
        prepare(c, table, index=False)
        cur, count = self.db.cursor(), 0
        cur.execute(sql, list(args))
        with quiet(c):
            into = f"INSERT OR IGNORE INTO temp.{table} VALUES({','.join('?' * len(TABLES[table].names))})"
            while batch := cur.fetchmany(5000):
                count += c.executemany(into, batch).rowcount
                for r in batch if seen else ():
                    seen(r)
        cur.close()
        prepare(c, table)
        return count

    def links(self, c, docs, whole=False):
        """Put into temp.ticket_link of c what a search for docs in the reissue register follows: every link that names one of
        them, by its last ten digits, and the originals above. whole: the complete families, so also the reissues below."""
        prepare(c, 'ticket_link')
        ask, seen, sides = parted(str(d or '').strip() for d in docs)[0], set(), ('reissued', 'original')
        while ask:
            seen |= ask
            found = set()
            self.fetch(c, 'ticket_link', sides, ask, seen=lambda r: found.update(int(x[-10:]) for x in (r[:2] if whole else r[1:2])))
            ask = found - seen
            sides = sides if whole else sides[:1]
        return self

    def chains(self, docs):
        """{reissued: original} of the links links() brings for docs, without a table: for many documents."""
        ask, seen, sides, out = parted(str(d or '').strip() for d in docs)[0], set(), ('reissued', 'original'), {}
        source = self.source('ticket_link')
        while ask and source:
            seen |= ask
            ways, ask = self.ways(sides, ask), set()
            for where, args in ways:
                cur = self.db.execute(f"SELECT reissued,original FROM (SELECT {TABLES['ticket_link'].logical()} FROM {source} WHERE {where})", args)
                while batch := cur.fetchmany(5000):
                    for reissued, original in batch:
                        out.setdefault(reissued, original)
                        ask.add(int(original[-10:]))
            ask, sides = ask - seen, sides[:1]
        return out

    # ---- writing --------------------------------------------------------------------------------------------

    def stage(self, rows):
        """Put rows for write() into a work file. Before the save begins, reading a long upload does not hold up other saves."""
        text = self.temp / f'{uuid.uuid4().hex}.csv'
        with open(text, 'w', encoding='utf-8', newline='') as f:
            csv.writer(f, quoting=csv.QUOTE_NOTNULL, lineterminator='\n').writerows(stopping.checked(rows))
        return text if text.stat().st_size else None

    def listed(self, name, texts):
        """Texts, or longer ones with many of them on a line each, as a DuckDB relation with one column: from a work file, which is
        quicker than a parameter. Line breaks and NUL inside one are not kept. '' when there are none."""
        text = self.temp / f'{uuid.uuid4().hex}.txt'
        with open(text, 'w', encoding='utf-8', newline='') as f:
            f.writelines(x.replace('\0', ' ').replace('\r', ' ') + '\n' for x in texts if x)
        return (f"read_csv({lit(text)}, header=false, delim='', quote='', escape='', columns={{{lit(name)}: 'VARCHAR'}}, auto_detect=false, new_line='\\n', max_line_size=1000000)"
                if text.stat().st_size else '')

    def staged(self, name, columns, text):
        """Give execute() what stage() wrote as a table. columns: 'line,doc'; whole numbers end in #."""
        kinds = [(f'"{x.rstrip("#")}"', 'BIGINT' if x[-1] == '#' else V) for x in columns.split(',')]
        self.db.execute(f"CREATE OR REPLACE TEMP TABLE {name} AS SELECT * FROM {self._text(text, [(x[1:-1], k) for x, k in kinds])}")
        text.unlink()
        return self

    @staticmethod
    def _text(text, columns):
        """The work file of stage() as a DuckDB relation. columns: [(name, type)]."""
        columns = '{' + ', '.join(f'{lit(n)}: {lit(V if k in (T, N, U) else k)}' for n, k in columns) + '}'
        return (f"read_csv({lit(text)}, header=false, delim=',', quote='\"', escape='\"', columns={columns}, auto_detect=false, strict_mode=true, parallel=false, new_line='\\n', "
                'allow_quoted_nulls=false, max_line_size=1000000)')

    def write(self, table, upload, rows, against=None, tally='false', to=None):
        """Within a save, on its connection: write the lines of upload to files and list them. to: a list that gets the rows of the catalog
        instead, for a save that comes later: enter().

        rows: tuples in the order of the table's columns without the upload, with a signature() at the end for a table that finds
        repeated lines, what stage() gave for them, or a query for execute() that gives them; against: the uploads repeated lines
        are looked for in, None for all. Returns dict(rows, repeated, tally): lines kept, lines left out because an earlier upload
        or an earlier line of this one is the same, and the kept lines for which the condition tally holds.
        """
        import duckdb  # here, so that the app starts without it
        spec = TABLES[table]
        signed = bool(spec.signatures)
        inner = [(n, k) for n, k, _ in spec.columns if n != spec.upload] + ([('sig', 'BIGINT')] if signed else [])
        text = rows if isinstance(rows, (Path, str)) else self.stage(rows)
        if text is None:
            return dict(rows=0, repeated=0, tally=0)
        source = f'({text})' if isinstance(text, str) else self._text(text, inner)
        db, given = self.db, ', '.join(f'CAST({int(upload)} AS INTEGER) AS {n}' if n == spec.upload else n for n in spec.names)
        threads = db.execute("SELECT current_setting('threads')").fetchone()[0]
        db.execute('SET threads=1')  # as quick here, with half the memory
        # Every question reads the work file again, which is quick, instead of holding the lines in memory.
        work = self.temp / f'{uuid.uuid4().hex}.parquet'
        try:
            db.execute(f"COPY (SELECT {given}{', sig' if signed else ''} FROM {source}) TO {lit(work)} (FORMAT PARQUET, COMPRESSION LZ4, ROW_GROUP_SIZE {GROUP_ROWS})")
        except duckdb.ConversionException as exc:
            raise ValueError(f'{WORDS[table]}: an amount has more than 16 digits before its decimal point. Nothing was imported.') from exc
        if isinstance(text, Path):
            text.unlink()
        lines = f'SELECT * FROM read_parquet({lit(work)})'
        if signed:
            db.execute(f'CREATE OR REPLACE TEMP TABLE marks AS SELECT line, sig FROM ({lines})')
            total, earlier = db.execute('SELECT count(*) FROM marks').fetchone()[0], self.source(spec.signatures, against)
            db.execute('CREATE OR REPLACE TEMP TABLE gone AS SELECT line FROM marks WHERE line NOT IN (SELECT min(line) FROM marks GROUP BY sig)'
                       + (f' UNION SELECT line FROM marks WHERE sig IN (SELECT sig FROM {earlier})' if earlier else ''))
            db.execute('DROP TABLE marks')
            lines += ' WHERE line NOT IN (SELECT line FROM gone)'
        plain = lambda t: ', '.join(f'CAST({n} AS VARCHAR)' if k == M else n for n, k, _ in t.columns)
        kept, counted, *hashes = db.execute(f"SELECT count(*), count(*) FILTER ({tally}), bit_xor(hash({plain(spec)})){', bit_xor(hash(' + plain(SIGNATURES) + '))' if signed else ''} FROM ({lines})").fetchone()
        if kept:
            self._place(table, upload, lines, kept, hashes[0], to)
            if signed:
                self._place(spec.signatures, upload, lines, kept, hashes[1], to)
        work.unlink()
        if signed:
            db.execute('DROP TABLE gone')
        db.execute(f'SET threads={threads}')
        return dict(rows=kept, repeated=total - kept if signed else 0, tally=counted)

    def _place(self, table, upload, lines, count, want, to=None):
        """Sort, write, check and list lines (a SELECT with their columns) as files of table. want: their hash."""
        spec, db = TABLES[table], self.db
        target = folder(self.home, table)
        target.mkdir(parents=True, exist_ok=True)
        key, parts = spec.key[-1], -(-count // spec.part)
        if parts > 1:  # which part each line is in; every part holds its own range of tickets
            db.execute(f'CREATE OR REPLACE TEMP TABLE portion AS SELECT k, (row_number() OVER (ORDER BY {spec.sorting()})-1)//{-(-count // parts)} AS part '
                       f'FROM (SELECT {key} AS k, {spec.stored()} FROM ({lines}))')
        back, listing = 0, []
        for part in range(parts):
            made = self.temp / f'{uuid.uuid4().hex}.parquet'
            some = f' WHERE {key} IN (SELECT k FROM portion WHERE part={part})' if parts > 1 else ''
            db.execute(f'COPY (SELECT * FROM (SELECT {spec.stored()} FROM ({lines}){some}) ORDER BY {spec.sorting()}) TO {lit(made)} '
                       f'(FORMAT PARQUET, COMPRESSION ZSTD, COMPRESSION_LEVEL 9, PARQUET_VERSION V2, ROW_GROUP_SIZE {GROUP_ROWS})')
            n, found = db.execute(f"SELECT count(*), bit_xor(hash({', '.join(spec.shown(x) for x in spec.names)})) FROM read_parquet({lit(made)})").fetchone()
            back ^= found
            digest = hashlib.sha256(made.read_bytes()).hexdigest()
            listing.append((table, int(upload), part + 1, f'{digest}.parquet', n, made.stat().st_size))
            place(made, target / f'{digest}.parquet')
        if parts > 1:
            db.execute('DROP TABLE portion')
        if back != want or sum(x[4] for x in listing) != count:
            raise RuntimeError('The lines could not be read back as they were written. Nothing was saved.')
        if to is not None:
            to += listing
            return
        c = self._c[spec.dataset]
        schema(c)
        enter(c, listing)


def enter(c, listing):
    """Within a save: files that write() made are listed in the catalog."""
    c.executemany(f'INSERT INTO main.{CATALOG}(tbl,file,part,name,rows,bytes) VALUES(?,?,?,?,?,?)', listing)


def place(made, target):
    """Move a finished file to its name. A file of that name has the same content, so it stays; its time says it is in use."""
    if target.is_file():
        os.utime(target)
        Path(made).unlink()
    else:
        os.replace(made, target)


@contextmanager
def search(home, c, table, columns, doc='', uploads=None):
    """Something whose execute() runs SQL on a register: c itself for a whole ticket number, whose few lines
    are fetched, and DuckDB for a part of a number, where the register has the column near of view(), or
    everything. uploads: only these, when they are known."""
    with Lines(home, **{TABLES[table].dataset: c}) as lines:
        if doc and not wildcard.used(doc):
            prepare(c, table)
            clear(c, table)
            lines.fetch(c, table, columns, [doc], uploads=uploads)
            yield c
        else:
            yield lines.register(c, table, uploads, wanted=[(name, doc) for name in columns] if doc else ())


def ready(home, c, table, uploads=None):
    """Before a save that needs these files, also archived ones: copy those this PC lacks from the shared folder, so that the save does not wait for them."""
    Lines(home, **{TABLES[table].dataset: c}, archives=True).files(table, uploads)


def pages(files, page, size):
    """Where a page is in uploads listed in the order they are shown: [(upload, first line, how many)]. files: [(upload, lines)]."""
    start, out = page * size, []
    for upload, count in files:
        if size and start < count:
            take = min(size, count - start)
            out.append((upload, start, take))
            size, start = size - take, 0
        else:
            start = max(0, start - count)
    return out


class quiet:
    """A transaction of its own for temporary tables of c, unless one is open already. Nothing shared changes, so nothing is published."""

    def __init__(self, c):
        self.c = c

    def __enter__(self):
        self.own = not self.c.in_transaction
        if self.own:
            self.c.execute('BEGIN')

    def __exit__(self, kind, *exc):
        if self.own and self.c.in_transaction:
            (sqlite3.Connection.commit if kind is None else sqlite3.Connection.rollback)(self.c)


def prepare(c, *tables, index=True):
    """The temporary tables fetch() fills, empty when nothing was fetched, so SQL on them works either way."""
    with quiet(c):
        for table in tables:
            spec = TABLES[table]
            c.execute(spec.create(table))
            if index:
                for i, columns in enumerate(spec.indexes):
                    c.execute(f'CREATE INDEX IF NOT EXISTS temp.tmp_{table}_{i} ON {table}{columns}')


def clear(c, *tables):
    with quiet(c):
        for table in tables:
            if c.execute("SELECT 1 FROM temp.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                c.execute(f'DELETE FROM temp.{table}')


# ---- the files on this PC -----------------------------------------------------------------------------------

def named(home):
    """{(table, file name)} of every line file the databases of a workspace list."""
    out = set()
    for dataset in {t.dataset for t in TABLES.values()}:
        if datastore.exists(home, dataset):
            with closing(datastore.connect(home, dataset, readonly=True)) as c:
                try:
                    out |= {(r[0], r[1]) for r in c.execute(f'SELECT tbl,name FROM main.{CATALOG}')}
                except sqlite3.OperationalError as exc:
                    if 'no such table' not in str(exc):
                        raise
    return out


def set_aside(home):
    """{(table, file name)} of the line files of uploads in the archive."""
    out = set()
    for dataset in {t.dataset for t in TABLES.values()}:
        if datastore.exists(home, dataset):
            with closing(datastore.connect(home, dataset, readonly=True)) as c:
                out |= {(r[0], r[1]) for r in rows_of(c, f'SELECT f.tbl,f.name FROM main.{CATALOG} f JOIN main.{ARCHIVE} a ON a.tbl=f.tbl AND a.file=f.file', ())}
    return out


def present(home):
    """[(table, path, bytes, last used)] of the line files on this PC."""
    out = []
    for table in TABLES:
        try:
            with os.scandir(folder(home, table)) as entries:
                out += [(table, Path(x.path), x.stat().st_size, x.stat().st_mtime) for x in entries if x.name.endswith('.parquet')]
        except OSError:
            continue
    return out


def tidy(home, now=None):
    """Remove files that no upload names any more, and work left by an interrupted upload. Returns (files, bytes)."""
    now, count, size = now or time.time(), 0, 0
    keep = named(home)
    for table, path, n, used in present(home):
        if (table, path.name) not in keep and used < now - KEEP_LOOSE:
            try:
                path.unlink()
                count, size = count + 1, size + n
            except OSError:  # in use: next time
                pass
    for left in folder(home).glob('.work-*'):
        try:
            if left.stat().st_mtime < now - 86400:
                shutil.rmtree(left, ignore_errors=True)
        except OSError:
            pass
    return count, size


# ---- lines an earlier version kept in the databases ------------------------------------------------------------

def old_tables(c):
    """The register tables that are still in the database on c."""
    have = {n for (n,) in c.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
    return [t for t in TABLES if t in have]


def whole(what, found, count):
    """Stop an upgrade that would lose a line. found: what write() returned."""
    if found['rows'] != count:
        raise RuntimeError(f'{what}: {found["rows"]:,} of {count:,} were carried over.')


def move_in(c, home, say=lambda text: None):
    """Within a transaction: write the lines of old database tables to files, upload by upload, and drop the tables."""
    for table in old_tables(c):
        spec = TABLES[table]
        there = {r[1] for r in c.execute(f'PRAGMA main.table_info("{table}")')}
        inner = [n if n in there else f'NULL AS {n}' for n in spec.names if n != spec.upload]
        uploads = [r[0] for r in c.execute(f'SELECT DISTINCT {spec.upload} FROM main.{table} ORDER BY 1')]
        with Lines(home, **{spec.dataset: c}) as files:
            for i, upload in enumerate(uploads, 1):
                say(f'{WORDS[table]}, file {i} of {len(uploads)}')
                select = ','.join(inner) + (',sig' if spec.signatures else '')
                rows = map(tuple, c.execute(f'SELECT {select} FROM main.{table} WHERE {spec.upload}=? ORDER BY {spec.key[-1]}', (upload,)))
                count = c.execute(f'SELECT count(*) FROM main.{table} WHERE {spec.upload}=?', (upload,)).fetchone()[0]
                skip = 1 if table == 'ref_line' else 0  # LG and RAF signatures began with a letter for the register
                if spec.signatures or table == 'ccd':  # the last column is a fingerprint, longer than it is kept now
                    rows = ((*r[:-1], None if r[-1] is None else signature(r[-1][skip:])) for r in rows)
                whole(WORDS[table], files.write(table, upload, rows, against=()), count)
        c.execute(f'DROP TABLE main.{table}')
