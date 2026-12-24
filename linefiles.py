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
"""
import csv
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

import datastore
import wildcard

FOLDER = 'lines'
CATALOG = 'line_file'
GROUP_ROWS = 20480    # lines a search reads at a time
KEEP_LOOSE = 3600     # seconds a file no upload names is kept: a save may be about to name it
I, V, M = 'INTEGER', 'VARCHAR', 'DECIMAL(18,2)'
T, N, U = 'ticket', 'number', 'line ID'  # texts that nearly always are a ticket, a plain whole number, or a Line ID, stored as numbers
NUMBER = re.compile(r'(?:[0-9]{3}-?)?[0-9]{10}')
REGULAR = "regexp_full_match({0}, '([0-9]{{3}}-?)?[0-9]{{10}}')"
PLAIN = "regexp_full_match({0}, '0|[1-9][0-9]{{0,17}}')"
SERIAL = "regexp_full_match({0}, 'L[0-9A-Z]{{9}}')"  # as the pool numbers its lines
DIGITS = "'0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'"


class Table:
    """One kind of line: its columns as SQL sees them, how they are stored, and the temporary table fetch() fills."""

    def __init__(self, dataset, upload, columns, order, key, indexes=(), signatures='', files=None, part=250_000):
        self.dataset, self.upload, self.order, self.files = dataset, upload, order, files  # files: the table of the uploads, and its columns
        self.part = part  # lines in one file, about 3 MB: what is sorted in memory at a time, however long the upload is
        # (name, type, what it usually is). For an amount or a Line ID the column it is stored as a difference to; for a text the
        # expression that usually gives it, with {column} for another one: it is stored only where it differs.
        self.columns = [(c + (None,))[:3] for c in columns]
        self.names = [c[0] for c in self.columns]
        self.key, self.indexes, self.signatures = key, indexes, signatures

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
            return f"CASE WHEN {name}_n IS NULL THEN {name}_x ELSE {name}_c||lpad(CAST({name}_n AS VARCHAR),10,'0') END"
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
        kind = next(k for n, k, _ in self.columns if n == name)
        texts = sorted({str(t) for t in texts})
        if kind == T:  # by the number first, which is quick, then exactly
            whole, other = parted(texts)
            return (f'(({name}_n IN (SELECT unnest(?::BIGINT[])) OR {name}_x IN (SELECT unnest(?::VARCHAR[]))) AND {self.shown(name)} IN (SELECT unnest(?::VARCHAR[])))',
                    [sorted(whole), sorted(other), texts])
        if kind not in (N, U):
            return f'{self.shown(name)} IN (SELECT unnest(?::VARCHAR[]))', [texts]
        numbers = [t for t in texts if re.fullmatch('0|[1-9][0-9]{0,17}' if kind == N else 'L[0-9A-Z]{9}', t)]
        whole = f'{name}_n' if kind == N else f'{name}_d+{next(b for n, _, b in self.columns if n == name)}'
        return (f'({whole} IN (SELECT unnest(?::BIGINT[])) OR {name}_x IN (SELECT unnest(?::VARCHAR[])))',
                [[int(t) if kind == N else int(t[1:], 36) for t in numbers], [t for t in texts if t not in set(numbers)]])

    def logical(self):
        """SELECT list that gives the lines back as they came, amounts as text."""
        return ', '.join(f'{self.shown(n)} AS {n}' if self.shown(n) != n else n for n in self.names)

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
    'emd_row': Table('inputs', 'file', (('file', I), ('line', I), ('emd', T), ('ticket', T), ('ccy', V), ('fc', M), ('aed', M, 'fc')), ('emd', 'line'), ('file', 'line'), ('(emd)', '(ticket)'), 'emd_sig',
                     ('emd_file', 'id,period,name')),
    'paid_row': Table('inputs', 'file', (('file', I), ('line', I), ('ticket', T), ('fc', M)), ('ticket', 'line'), ('file', 'line'), ('(ticket)',), files=('paid_file', 'id,period,name')),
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
    'ref_sig': SIGNATURES, 'emd_sig': SIGNATURES,
}


WORDS = dict(ref_line='LG and RAF lines', emd_row='EMD rows', paid_row='Paid Seat rows', ccd='CCD lines', ticket_link='Reissue links', closed='closed offset lines',
             ref_sig='LG and RAF signatures', emd_sig='EMD signatures')


def lit(text):
    return "'" + str(text).replace("'", "''") + "'"


def folder(home, table=''):
    return Path(home) / FOLDER / table if table else Path(home) / FOLDER


def signature(digest):
    """The number a line is recognised by when another upload repeats it: from the SHA-256 of all its source columns."""
    return int.from_bytes(digest[:8], 'big', signed=True)


def schema(c):
    c.execute(f'CREATE TABLE IF NOT EXISTS {CATALOG}(tbl TEXT NOT NULL,file INTEGER NOT NULL,part INTEGER NOT NULL,name TEXT NOT NULL,rows INTEGER NOT NULL,bytes INTEGER NOT NULL,'
              'PRIMARY KEY(tbl,file,part)) WITHOUT ROWID')


def listed(c, table, uploads=None):
    """[(upload, part, name, lines, bytes)] of a table in its catalog on connection c, for some uploads or all."""
    try:
        rows = c.execute(f'SELECT file,part,name,rows,bytes FROM main.{CATALOG} WHERE tbl=? ORDER BY file,part', (table,)).fetchall()
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc):
            return []
        raise
    wanted = None if uploads is None else {int(u) for u in uploads}
    return [tuple(r) for r in rows if wanted is None or r[0] in wanted]


def counts(c, table):
    """{upload: lines} of a table."""
    out = {}
    for file, _, _, rows, _ in listed(c, table):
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
    """

    def __init__(self, home, inputs=None, pool=None):
        self.home = Path(home)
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
            rows = listed(self._c[dataset], table, uploads)
        elif datastore.exists(self.home, dataset):
            with closing(datastore.connect(self.home, dataset, readonly=True)) as c:
                rows = listed(c, table, uploads)
        else:
            rows = []
        if rows:
            datastore.need_files(self.home, table, [r[2] for r in rows])
            lost = [r for r in rows if not (folder(self.home, table) / r[2]).is_file()]
            if lost:
                raise ValueError(f'{len(lost)} of the files with {WORDS[table]} are missing from {folder(self.home, table)}, for example {lost[0][2]}. '
                                 'Restore them from a backup of the workspace.')
        return rows

    def source(self, table, uploads=None):
        """The files of a table as a DuckDB relation, or '' when it has none."""
        rows = self.files(table, uploads)
        return 'read_parquet([' + ','.join(lit(folder(self.home, table) / r[2]) for r in rows) + '])' if rows else ''

    def view(self, *tables, uploads=None):
        """Give execute() these tables under their names, with every upload or only some."""
        for table in tables:
            spec, source = TABLES[table], self.source(table, uploads)
            self.db.execute(f"CREATE OR REPLACE VIEW {table} AS SELECT {spec.logical() if source else spec.empty()}{' FROM ' + source if source else ' WHERE false'}")
        return self

    def give(self, c, name, columns, where=''):
        """Give execute() a small table of the database on c, for example the uploads with their months and names. columns: 'id,period'; whole numbers end in #."""
        kinds = [(f'"{x.rstrip("#")}"', 'BIGINT' if x[-1] == '#' or x == 'id' else V) for x in columns.split(',')]
        self.db.execute(f"CREATE OR REPLACE TABLE {name}({', '.join(f'{x} {k}' for x, k in kinds)})")
        rows = c.execute(f"SELECT {', '.join(x for x, _ in kinds)} FROM {name}{' WHERE ' + where if where else ''}")
        while batch := rows.fetchmany(50000):
            self.db.execute(f"INSERT INTO {name} SELECT {', '.join(f'unnest(?::{k}[])' for _, k in kinds)}", [list(x) for x in zip(*batch)])
        return self

    def register(self, c, table, uploads=None):
        """A register for execute(): its lines, and the table of its uploads as the database on c has it."""
        return self.view(table, uploads=uploads).give(c, *TABLES[table].files)

    def execute(self, sql, args=()):
        """Run SQL written for SQLite, where LIKE does not tell upper from lower case and the inputs database is attached as feeds."""
        cur = self.db.cursor()
        if " LIKE '" in sql or any(isinstance(a, str) and a.upper() != a.lower() for a in args):  # LIKE is quicker, and the same without letters
            sql = sql.replace(' LIKE ', ' ILIKE ')
        cur.execute(sql.replace('feeds.', ''), list(args))
        return Rows(cur)

    def page(self, table, upload, start, take):
        """The numbers of the lines on a page of one upload, for IN (...), so that only those are read with all their columns."""
        found = self.db.execute(f'SELECT line FROM {self.source(table, [upload])} ORDER BY line LIMIT {int(take)} OFFSET {int(start)}').fetchall()
        return ','.join(str(r[0]) for r in found)

    # ---- lines in a temporary table of a SQLite connection ------------------------------------------------

    def matching(self, table, columns, numbers):
        """(condition, arguments) on the stored columns for documents, by their last ten digits, whatever their airline code."""
        whole, other = (numbers, set()) if isinstance(numbers, set) and all(isinstance(n, int) for n in numbers) else parted(numbers)
        found, args = [], []
        some = ','.join(map(str, sorted(whole)))
        for name in columns:
            if whole:  # few numbers are compared with what each part of a file holds, so most of it is not read; many go over faster as one text
                found.append(f'{name}_n IN ({some})' if len(whole) <= 200 else f"{name}_n IN (SELECT CAST(unnest(string_split(?,',')) AS BIGINT))")
                args += [] if len(whole) <= 200 else [some]
            if other:
                found.append(f'{name}_x IN (SELECT unnest(?))')
                args.append(sorted(other))
        return '(' + ' OR '.join(found) + ')' if found else 'false', args

    def fetch(self, c, table, columns=(), numbers=None, where='', args=(), uploads=None, seen=None):
        """Add lines to temp.<table> of c: of some documents (numbers, in columns), some uploads, or a condition on the stored
        columns. seen is called with each line. Returns how many were added."""
        conditions, bound = [], []
        if numbers is not None:
            found, more = self.matching(table, columns, numbers)
            conditions.append(found); bound += more
        if where:
            conditions.append(where); bound += list(args)
        source = '' if conditions[:1] == ['false'] else self.source(table, uploads)
        if not source:
            prepare(c, table)
            return 0
        return self.pull(c, table, f"SELECT {TABLES[table].logical()} FROM {source}{' WHERE ' + ' AND '.join(conditions) if conditions else ''}", bound, seen)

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
        ask, seen, sides = parted(docs)[0], set(), ('reissued', 'original')
        while ask:
            seen |= ask
            found = set()
            self.fetch(c, 'ticket_link', sides, ask, seen=lambda r: found.update(int(x[-10:]) for x in (r[:2] if whole else r[1:2])))
            ask = found - seen
            sides = sides if whole else sides[:1]
        return self

    def chains(self, docs):
        """{reissued: original} of the links links() brings for docs, without a table: for many documents."""
        ask, seen, sides, out = parted(docs)[0], set(), ('reissued', 'original'), {}
        source = self.source('ticket_link')
        while ask and source:
            seen |= ask
            where, args = self.matching('ticket_link', sides, ask)
            cur = self.db.execute(f"SELECT reissued,original FROM (SELECT {TABLES['ticket_link'].logical()} FROM {source} WHERE {where})", args)
            ask = set()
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
            csv.writer(f, quoting=csv.QUOTE_NOTNULL, lineterminator='\n').writerows(rows)
        return text if text.stat().st_size else None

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

    def write(self, table, upload, rows, against=None, tally='false'):
        """Within a save, on its connection: write the lines of upload to files and list them.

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
            self._place(table, upload, lines, kept, hashes[0])
            if signed:
                self._place(spec.signatures, upload, lines, kept, hashes[1])
        work.unlink()
        if signed:
            db.execute('DROP TABLE gone')
        db.execute(f'SET threads={threads}')
        return dict(rows=kept, repeated=total - kept if signed else 0, tally=counted)

    def _place(self, table, upload, lines, count, want):
        """Sort, write, check and list lines (a SELECT with their columns) as files of table. want: their hash."""
        spec, db = TABLES[table], self.db
        c = self._c[spec.dataset]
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
        schema(c)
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
    are fetched, and DuckDB for a part of a number or everything. uploads: only these, when they are known."""
    with Lines(home, **{TABLES[table].dataset: c}) as lines:
        if doc and not wildcard.used(doc):
            prepare(c, table)
            clear(c, table)
            lines.fetch(c, table, columns, [doc], uploads=uploads)
            yield c
        else:
            yield lines.register(c, table, uploads)


def ready(home, c, table, uploads=None):
    """Before a save that needs these files: copy those this PC lacks from the shared folder, so that the save does not wait for them."""
    Lines(home, **{TABLES[table].dataset: c}).files(table, uploads)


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
        inner = [n for n in spec.names if n != spec.upload]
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
