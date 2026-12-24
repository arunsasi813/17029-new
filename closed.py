"""Closed lines of the Offset Pool in files, each with its reconciliation group.

    lines/closed/<sha256 of the file>.parquet

A line that was offset does not change again unless its case is reopened, and after some months nearly every
line of the pool is one. In the database such a line takes about 550 bytes with its group and the indexes;
sorted in a column file (linefiles.py) it takes about 20. So a reconciliation that offsets many lines
writes them straight to files (keep), smaller ones are gathered (sweep), and the database holds the lines
people work on: the pool stays as quick as in its first month.

The database keeps what totals need: closed_pack (what was written when), closed_sum (lines, cases and AED
of each subnominal and month), closed_code (those of each reconciliation), and closed_out, the groups that
were taken back out of the files because their case was reopened (back).

Only whole groups are packed, and only lines nothing else refers to (WHOLE, ALONE): a line with an account
or an entry, a part of a split, an Exchange Impact line or a group with a difference without a line stays
in the database. Packing changes no line: put back, a group is what it was, with the same IDs.

Reading: Closed.find() brings lines from the files beside those in the database. SQL on item, offset_group,
offset_batch_member and offset_group_number on that connection then finds both. For questions about very
many lines, Closed.ask() runs SQL on the files alone.
"""
import getpass
import os
import re
import sqlite3
from collections import deque
from datetime import datetime, timezone

import engine as e
import linefiles
import wildcard

TABLE = 'closed'
SPEC = linefiles.TABLES[TABLE]
_forced = int(os.environ.get('PROJECT17029_PACK') or 0)  # for tests: pack from this many lines on
LEAST = _forced or 20_000   # a reconciliation of this many lines goes straight to files
SWEEP = _forced or 50_000   # that many closed lines in the database are packed together
PACK = 500_000   # lines in one pack when many are gathered
ITEM = [n for n in SPEC.names if n != 'pack' and not n.startswith('g_')]
# What these columns hold for every packed line, with the type they have in item: SQLite then reads both kinds of lines as if they were one table.
FIXED = {'state': "CAST('offset' AS TEXT)", 'parent': 'CAST(NULL AS INTEGER)', 'split': 'CAST(NULL AS TEXT)'}
GROUP = dict(id='reco_group', sub='sub', doc='g_doc', day='g_day', mode='g_mode', residual='g_residual', impact='g_impact', unrepresented='g_unrepresented', tolerance='g_tolerance',
             reason='g_reason', actor='g_actor')
CENTS = 'CAST(CAST(aed AS DECIMAL(18,2))*100 AS HUGEINT)'
CHILD = SPEC.shown('reco_group')  # the ID of the group, on the columns as stored and as ask() names them
VIEWS = ('item', 'offset_group', 'offset_batch_member', 'offset_group_number')

_regular = lambda col: f"({col}=printf('%.2f',{col}) AND {col}<>'-0.00')"  # an amount as every version writes it
# A line that nothing else refers to; temp.tied is made by _tied(). Its state is looked at separately.
ALONE = ("(i.branch<>'Exchange Impact' AND i.parent IS NULL AND i.split IS NULL AND i.line_uid<>'' AND i.sub=g.sub "
         f"AND {_regular('i.aed')} AND (i.fc IS NULL OR {_regular('i.fc')}) AND NOT EXISTS(SELECT 1 FROM temp.tied t WHERE t.line_uid=i.line_uid))")
# A group of a reconciliation whose difference is on a line, or that has none.
PLAIN = "((g.mode='exchange' OR CAST(g.residual AS REAL)=0) AND CAST(g.unrepresented AS REAL)=0)"
WHOLE = (f'{PLAIN} AND NOT EXISTS(SELECT 1 FROM group_reversal r WHERE r.child=g.id) AND EXISTS(SELECT 1 FROM main.item i WHERE i.reco_group=g.id) '
         f"AND NOT EXISTS(SELECT 1 FROM main.item i WHERE i.reco_group=g.id AND (i.state='offset' AND {ALONE}) IS NOT TRUE)")


def prepare(c):
    linefiles.schema(c)
    c.execute('CREATE TABLE IF NOT EXISTS closed_pack(id INTEGER PRIMARY KEY,at TEXT NOT NULL,actor TEXT NOT NULL,lines INTEGER NOT NULL,cases INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS closed_sum(sub TEXT NOT NULL,period TEXT NOT NULL,lines INTEGER NOT NULL,cases INTEGER NOT NULL,cents INTEGER NOT NULL,PRIMARY KEY(sub,period)) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS closed_code(code TEXT PRIMARY KEY,sub TEXT NOT NULL,lines INTEGER NOT NULL,cases INTEGER NOT NULL,cents INTEGER NOT NULL) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS closed_out(code TEXT NOT NULL,n INTEGER NOT NULL,PRIMARY KEY(code,n)) WITHOUT ROWID')


def held(c):
    """Whether any closed line is in files."""
    try:
        return c.execute('SELECT 1 FROM main.closed_pack LIMIT 1').fetchone() is not None
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc):  # a database this version has not prepared yet, opened to read
            return False
        raise


def waiting(c):
    """How many closed lines the database holds, without those that had to stay the last time."""
    stay = c.execute("SELECT last FROM id_registry WHERE kind='unpacked'").fetchone()
    return c.execute("SELECT count(*) FROM main.item WHERE state='offset'").fetchone()[0] - (stay[0] if stay else 0)


def by_sub(c, sub=''):
    """{subnominal: (lines, cases)} in files."""
    if not held(c):
        return {}
    lines = c.execute("SELECT sub,sum(lines) FROM closed_sum WHERE ? IN ('',sub) GROUP BY sub", (sub,)).fetchall()
    cases = {r[0]: r[1] for r in c.execute("SELECT sub,sum(cases) FROM closed_code WHERE ? IN ('',sub) GROUP BY sub", (sub,))}
    return {r[0]: (r[1], cases.get(r[0], 0)) for r in lines}


def was(c, uid):
    """Whether a Line ID that is not in the database had a line: it is closed and in files, or was taken out."""
    if not held(c):
        return False
    last = c.execute("SELECT last FROM id_registry WHERE kind='line'").fetchone()[0]
    return not re.fullmatch('L[0-9A-Z]{9}', uid) or int(uid[1:], 36) <= last


def month(c, sub, period):
    """(lines, cases, AED in fils) of a subnominal and month in files."""
    r = c.execute('SELECT lines,cases,cents FROM closed_sum WHERE sub=? AND period=?', (sub, period)).fetchone()
    return tuple(r) if r else (0, 0, 0)


# ---- reading ------------------------------------------------------------------------------------------------

class Closed:
    """The closed lines in files for one operation on connection c of the pool. Use it in a with statement.

    While no line is in files it does nothing, and SQL finds what the database holds."""

    STEP = 1 << 14  # IDs that long lists are counted by

    def __init__(self, home, c):
        self.c, self.any = c, held(c)
        self.lines = linefiles.Lines(home, pool=c)
        self._shown = self._asked = False
        self._left = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.lines.close()

    @property
    def left(self):
        """The condition that leaves out the groups taken back."""
        if self._left is None:
            out = self.c.execute('SELECT code,n FROM closed_out').fetchall()
            if out:
                self.lines.db.execute('CREATE TABLE taken_out AS SELECT unnest(?::VARCHAR[]) AS code, unnest(?::INTEGER[]) AS n', [[r[0] for r in out], [r[1] for r in out]])
            self._left = 'NOT EXISTS(SELECT 1 FROM taken_out t WHERE t.code=g_code AND t.n=g_n)' if out else 'true'
        return self._left

    # ---- beside the lines of the database

    def show(self):
        """From now on item, offset_group, offset_batch_member and offset_group_number also hold the lines find() brings."""
        if self._shown:
            return
        c = self.c
        columns = [r[1] for r in c.execute('PRAGMA main.table_info(item)')]
        with linefiles.quiet(c):
            linefiles.prepare(c, TABLE)
            c.execute(f"CREATE TEMP TABLE IF NOT EXISTS closed_group({', '.join(k + ' TEXT' for k in GROUP)}, code TEXT, n INTEGER, PRIMARY KEY(id)) WITHOUT ROWID")
            c.execute(f"CREATE TEMP VIEW IF NOT EXISTS item AS SELECT {','.join(columns)} FROM main.item UNION ALL SELECT {','.join(FIXED.get(k, k) for k in columns)} FROM temp.{TABLE}")
            c.execute(f"CREATE TEMP VIEW IF NOT EXISTS offset_group AS SELECT {','.join(GROUP)} FROM main.offset_group UNION ALL SELECT {','.join(GROUP)} FROM temp.closed_group")
            c.execute('CREATE TEMP VIEW IF NOT EXISTS offset_batch_member AS SELECT child,code FROM main.offset_batch_member UNION ALL SELECT id,code FROM temp.closed_group')
            c.execute('CREATE TEMP VIEW IF NOT EXISTS offset_group_number AS SELECT child,code,n FROM main.offset_group_number UNION ALL SELECT id,code,n FROM temp.closed_group')
        self._shown = True

    def clear(self):
        """Take away what find() brought."""
        if self._shown:
            linefiles.clear(self.c, TABLE, 'closed_group')

    def _with_groups(self, count):
        if count:
            with linefiles.quiet(self.c):
                self.c.execute(f"INSERT OR IGNORE INTO temp.closed_group SELECT {','.join(GROUP.values())},g_code,g_n FROM temp.{TABLE}")
        return count

    def find(self, where='', args=(), docs=None):
        """Bring closed lines with their groups. docs: those of these documents, by their last ten digits; where: a condition on
        the columns as the files store them, as SPEC.among() gives it. Returns how many lines."""
        if not self.any:
            return 0
        self.show()
        return self._with_groups(self.lines.fetch(self.c, TABLE, ('doc',), docs, where=f"({where or 'true'}) AND {self.left}", args=args))

    def bring(self, where, args=()):
        """find() with a condition on closed i as ask() has it."""
        if not self.any:
            return 0
        self.show()
        self.ask('SELECT 1')  # makes closed
        return self._with_groups(self.lines.pull(self.c, TABLE, f"SELECT {','.join('i.' + n for n in SPEC.names)} FROM {TABLE} i WHERE {where}", args))

    def sort(self, columns):
        """An index on what was brought, for a list that is not in the order of the IDs."""
        with linefiles.quiet(self.c):
            self.c.execute(f'CREATE INDEX IF NOT EXISTS temp.closed_order ON {TABLE}({columns})')

    def document(self, text):
        """Bring the lines of a document, invoice or OF DOC typed without wildcards, and those of groups for this document. A few
        others may come along: SQL that asks for wildcard.pool() leaves them out."""
        found = [self.lines.matching(TABLE, ('doc',), [text, text.upper()]), wildcard.document('g_doc', text)]
        if not wildcard.whole(text):
            found += [SPEC.among('inv', wildcard.invoices(text)), SPEC.among('ofdoc', [text])]
        return self.find(*wildcard.either(*found))

    def ids(self, uids):
        """Bring the lines of these Line IDs."""
        return self.find(*SPEC.among('line_uid', uids)) if uids else 0

    def groups(self, *wanted):
        """Bring whole groups: (reconciliation, number of the group, or None for all of them)."""
        return self.find(' OR '.join('g_code=?' if n is None else 'g_code=? AND g_n=?' for _, n in wanted), [x for w in wanted for x in w if x is not None]) if wanted else 0

    # ---- the files alone

    def ask(self, sql, args=()):
        """Run SQL for SQLite on the files: closed has the columns of item, those of its group as g_doc, g_day and so on, and 1 as
        g_first on one line of each group."""
        if not self._asked:
            source = self.lines.source(TABLE) if self.any else ''
            self.lines.db.execute(f"CREATE VIEW {TABLE} AS SELECT * FROM (SELECT {SPEC.logical() if source else SPEC.empty()}{' FROM ' + source if source else ' WHERE false'}) WHERE {self.left if source else 'true'}")
            self._asked = True
        return self.lines.execute(sql, args)

    def rows(self, columns, sub='', only='', where='', most=200_000):
        """The lines of the files, or of one subnominal, by reconciliation, group and ID. only: a condition on closed_code, where: one on
        closed. They are read a few reconciliations at a time, so any number of them takes little memory."""
        codes, count = [], 0
        for code, n in [*self.c.execute(f"SELECT code,lines FROM closed_code WHERE ? IN ('',sub){only and ' AND ' + only} ORDER BY sub,code", (sub,)).fetchall(), (None, most)] if self.any else ():
            if codes and count + n > most:
                yield from self.ask(f"SELECT {columns} FROM {TABLE} WHERE g_code IN ({','.join(map(linefiles.lit, codes))}){where and ' AND ' + where} ORDER BY sub,g_code,g_n,id")
                codes, count = [], 0
            codes.append(code)
            count += n

    # ---- long lists in the order of the lines' IDs. main: a condition on item in the database; where: the same on the files, on
    #      columns that are stored as they are (sub, period, g_code, g_n) or CHILD; None when no closed line can fit

    def _steps(self, main, margs, where, args):
        """[(step of IDs, lines)] on both sides."""
        out = {r[0]: r[1] for r in self.c.execute(f'SELECT id/{self.STEP},count(*) FROM main.item AS item WHERE {main} GROUP BY 1', margs)}
        if self.any and where is not None:
            for step, n in self.ask(f'SELECT id//{self.STEP},count(*) FROM {TABLE} WHERE {where} GROUP BY 1', args):
                out[step] = out.get(step, 0) + n
        return sorted(out.items())

    def page(self, main, margs, where, args, page, size):
        """(lines in all, page, IDs of the lines on it); the closed ones among them are brought."""
        steps = self._steps(main, margs, where, args)
        total = sum(n for _, n in steps)
        page = min(page, max(0, (total - 1) // size))
        start, ids = page * size, []
        for step, n in steps:
            if start >= n:
                start -= n
                continue
            span = (step * self.STEP, (step + 1) * self.STEP - 1)
            here = [r[0] for r in self.c.execute(f'SELECT id FROM main.item AS item WHERE id BETWEEN ? AND ? AND ({main})', (*span, *margs))]
            if self.any and where is not None:
                here += [r[0] for r in self.ask(f'SELECT id FROM {TABLE} WHERE id BETWEEN ? AND ? AND ({where})', (*span, *args))]
            ids += sorted(here)[start:start + size - len(ids)]
            start = 0
            if len(ids) == size:
                break
        if ids and self.any and where is not None:
            self.find(f"id IN ({','.join(map(str, ids))})")
        return total, page, ids

    def spans(self, main, margs, where, args, most=50_000):
        """Yield (first, last) IDs that cover a list in order. Each time the closed lines between them are brought in place of those
        before, so that a list of any length takes little memory."""
        if not self.any or where is None:
            yield 0, 1 << 62
            return
        low = count = 0
        steps = self._steps(main, margs, where, args)
        for i, (step, n) in enumerate(steps, 1):
            count += n
            if i < len(steps) and count + steps[i][1] <= most:
                continue
            high = (step + 1) * self.STEP - 1
            self.clear()
            self.find(f'id BETWEEN {low} AND {high} AND ({where})', args)
            yield low, high
            low, count = high + 1, 0


# ---- packing ------------------------------------------------------------------------------------------------

def _columns(**other):
    """SELECT list of a pack: lines i with their group g, and the reconciliation as other gives it."""
    columns = {**{k: 'i.' + k for k in ITEM}, **{v: 'g.' + k for k, v in GROUP.items() if v.startswith('g_')}, **other}
    return ','.join(columns[k] for k in SPEC.names if k not in ('pack', 'g_first'))


def _marked(rows):
    """The rows of a pack, given group by group, with g_first added."""
    at, before = SPEC.names.index('reco_group') - 1, None
    for r in rows:
        yield (*r, None if r[at] == before else 1)
        before = r[at]


def _tied(c):
    """temp.tied: the lines something refers to by their Line ID or as the line they are a part of."""
    known = {*ITEM, *FIXED}
    unknown = [r[1] for r in c.execute('PRAGMA main.table_info(item)') if r[1] not in known]
    if unknown:  # a later version added a column: it would be lost
        raise RuntimeError('Pool lines have columns this version cannot pack: ' + ', '.join(unknown))
    c.execute('CREATE TEMP TABLE IF NOT EXISTS tied(line_uid TEXT PRIMARY KEY) WITHOUT ROWID')
    c.execute('DELETE FROM temp.tied')
    c.execute('INSERT OR IGNORE INTO temp.tied SELECT line_uid FROM item_account UNION ALL SELECT line_uid FROM item_split UNION ALL SELECT line_uid FROM gap_post WHERE line_uid IS NOT NULL '
              'UNION ALL SELECT p.line_uid FROM main.item x JOIN main.item p ON p.id=x.parent WHERE x.parent IS NOT NULL '
              'UNION ALL SELECT p.line_uid FROM allocation x JOIN main.item p ON p.id=x.parent')


def _store(c, files, rows):
    """Within a save: write rows as one pack and add them to the totals. Returns how many; execute() of files then knows the pack as closed."""
    pack = 1 + (c.execute('SELECT max(id) FROM closed_pack').fetchone()[0] or 0)
    count = files.write(TABLE, pack, _marked(rows))['rows']
    if not count:
        return 0
    db = files.view(TABLE, uploads=[pack]).db
    cases, last = db.execute(f'SELECT count(g_first),max(id) FROM {TABLE}').fetchone()
    c.execute('INSERT INTO closed_pack VALUES(?,?,?,?,?)', (pack, datetime.now(timezone.utc).isoformat(timespec='seconds'), getpass.getuser(), count, cases))
    _add(c, db.execute(f'SELECT sub,period,count(*),count(DISTINCT reco_group),CAST(sum({CENTS}) AS BIGINT) FROM {TABLE} GROUP BY 1,2').fetchall(),
         db.execute(f'SELECT g_code,min(sub),count(*),count(g_first),CAST(sum({CENTS}) AS BIGINT) FROM {TABLE} GROUP BY 1').fetchall())
    c.execute("INSERT INTO id_registry VALUES('closed',?) ON CONFLICT(kind) DO UPDATE SET last=max(last,excluded.last)", (last,))
    return count


def _add(c, months, codes, sign=1):
    c.executemany('INSERT INTO closed_sum VALUES(?,?,?,?,?) ON CONFLICT(sub,period) DO UPDATE SET lines=lines+excluded.lines,cases=cases+excluded.cases,cents=cents+excluded.cents',
                  [(sub, period, sign * n, sign * k, sign * v) for sub, period, n, k, v in months])
    c.executemany('INSERT INTO closed_code VALUES(?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET lines=lines+excluded.lines,cases=cases+excluded.cases,cents=cents+excluded.cents',
                  [(code, sub, sign * n, sign * k, sign * v) for code, sub, n, k, v in codes])
    c.execute('DELETE FROM closed_sum WHERE lines=0')
    c.execute('DELETE FROM closed_code WHERE lines=0')


def _moved(gone, count):
    if gone != count:
        raise RuntimeError(f'Closed lines could not be moved to files: {gone:,} of {count:,}. Nothing was saved.')


def keep(c, home, code):
    """Within a save: put groups of a new reconciliation straight into files and take their lines out of the database.

    temp.made holds the groups (the columns of offset_group, and n, the number in the reconciliation), temp.moved the open lines
    of them (child, id), in that order. Those that were packed are taken out of both; the others have to be saved in the database.
    Returns how many lines were packed."""
    if c.execute('SELECT count(*) FROM temp.moved').fetchone()[0] < LEAST:
        return 0
    _tied(c)
    lines = 'temp.moved v CROSS JOIN temp.made g ON g.id=v.child CROSS JOIN main.item i ON i.id=v.id'
    c.execute('CREATE TEMP TABLE stays(child TEXT PRIMARY KEY) WITHOUT ROWID')
    c.execute(f'INSERT OR IGNORE INTO temp.stays SELECT v.child FROM {lines} WHERE ({PLAIN} AND {ALONE}) IS NOT TRUE')
    ours = 'child NOT IN (SELECT child FROM temp.stays)'
    with linefiles.Lines(home, pool=c) as files:
        count = _store(c, files, c.execute(f"SELECT {_columns(reco_group='v.child', g_code='?', g_n='g.n')} FROM {lines} WHERE v.{ours} ORDER BY v.child,v.id", (code,)))
    _moved(c.execute(f'DELETE FROM main.item WHERE id IN (SELECT id FROM temp.moved WHERE {ours})').rowcount, count)
    c.execute(f'DELETE FROM temp.moved WHERE {ours}')
    c.execute('DELETE FROM temp.made WHERE id NOT IN (SELECT child FROM temp.stays)')
    c.execute('DROP TABLE temp.stays')
    return count


def sweep(c, home, least=None, say=lambda text: None):
    """Within a save: pack the closed lines that are in the database, when they have become many. Returns how many."""
    if waiting(c) < (SWEEP if least is None else least):
        return 0
    total = c.execute("SELECT count(*) FROM main.item WHERE state='offset'").fetchone()[0]
    _tied(c)
    done, codes = 0, deque(r[0] for r in c.execute('SELECT code FROM main.offset_batch_member GROUP BY code ORDER BY min(rowid)'))
    c.execute('CREATE TEMP TABLE packed(id INTEGER PRIMARY KEY,child TEXT NOT NULL)')
    select = (f"SELECT {_columns(g_code='n.code', g_n='n.n')} FROM main.offset_group_number n CROSS JOIN main.offset_group g ON g.id=n.child CROSS JOIN main.item i ON i.reco_group=g.id "
              'WHERE n.code=? AND EXISTS(SELECT 1 FROM main.offset_batch_member b WHERE b.child=n.child AND b.code=n.code) '
              f'AND NOT EXISTS(SELECT 1 FROM closed_out o WHERE o.code=n.code AND o.n=n.n) AND {WHOLE}')

    def some():
        count = 0
        while codes and count < PACK:
            for r in c.execute(select, (codes.popleft(),)):
                count += 1
                yield r
    while codes:
        with linefiles.Lines(home, pool=c) as files:
            count = _store(c, files, some())
            if not count:
                continue
            c.execute('DELETE FROM temp.packed')
            packed = files.db.execute(f'SELECT id,reco_group FROM {TABLE}')
            while batch := packed.fetchmany(20000):
                c.executemany('INSERT INTO temp.packed VALUES(?,?)', batch)
        for table, key in (('offset_group_number', 'child'), ('offset_batch_member', 'child'), ('offset_group', 'id')):
            c.execute(f'DELETE FROM main.{table} WHERE {key} IN (SELECT child FROM temp.packed)')
        _moved(c.execute('DELETE FROM main.item WHERE id IN (SELECT id FROM temp.packed)').rowcount, count)
        done += count
        say(f'Closed offset lines, {done:,} of {total:,}')
    c.execute('DROP TABLE temp.packed')
    c.execute("INSERT INTO id_registry VALUES('unpacked',?) ON CONFLICT(kind) DO UPDATE SET last=excluded.last", (total - done,))
    return done


def back(c, home, *wanted):
    """Within a save: put groups back into the database as they were, for their case is reopened. wanted: as for Closed.groups().
    Returns how many groups."""
    linefiles.clear(c, TABLE, 'closed_group')  # what was looked at before
    with Closed(home, c) as files:
        count = files.groups(*wanted)
    for view in VIEWS:  # what follows changes the lines of the database
        c.execute(f'DROP VIEW IF EXISTS temp.{view}')
    if not count:
        return 0
    rows, columns = f'temp.{TABLE}', [r[1] for r in c.execute('PRAGMA main.table_info(item)')]
    c.execute(f"INSERT INTO main.item({','.join(columns)}) SELECT {','.join(FIXED.get(k, k) for k in columns)} FROM {rows} ORDER BY id")
    c.execute(f"INSERT INTO main.offset_group({','.join(GROUP)}) SELECT {','.join(GROUP)} FROM temp.closed_group ORDER BY code,n")
    c.execute('INSERT INTO main.offset_batch_member(child,code) SELECT id,code FROM temp.closed_group ORDER BY code,n')
    c.execute('INSERT INTO main.offset_group_number(child,code,n) SELECT id,code,n FROM temp.closed_group ORDER BY code,n')
    count = c.execute('INSERT INTO closed_out(code,n) SELECT code,n FROM temp.closed_group').rowcount
    aed = e.cents('aed')
    _add(c, c.execute(f'SELECT sub,period,count(*),count(DISTINCT reco_group),sum({aed}) FROM {rows} GROUP BY sub,period').fetchall(),
         c.execute(f'SELECT g_code,min(sub),count(*),count(DISTINCT reco_group),sum({aed}) FROM {rows} GROUP BY g_code').fetchall(), -1)
    linefiles.clear(c, TABLE, 'closed_group')
    return count
