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

The reconciliations of old months can be put in the archive (archive.py, shelve). A pack is in it or not, so
one that also holds other reconciliations is divided first. Nothing above reads an archived pack, unless it is
asked to (Closed(archives=True)). closed_shelf names the archived reconciliations; the totals count them as before.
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
CENTS = 'CAST(CAST(CAST(aed AS DECIMAL(18,2)) AS DECIMAL(20,2))*100 AS HUGEINT)'  # by 18 digits: a text is read a hundred times as quick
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
    c.execute('CREATE TABLE IF NOT EXISTS closed_shelf(code TEXT PRIMARY KEY,month TEXT NOT NULL) WITHOUT ROWID')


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
    import sides
    more = '' if sub else sides.only(c)
    lines = c.execute(f"SELECT sub,sum(lines) FROM closed_sum WHERE ? IN ('',sub){more} GROUP BY sub", (sub,)).fetchall()
    cases = {r[0]: r[1] for r in c.execute(f"SELECT sub,sum(cases) FROM closed_code WHERE ? IN ('',sub){more} GROUP BY sub", (sub,))}
    return {r[0]: (r[1], cases.get(r[0], 0)) for r in lines}


def was(c, uid):
    """Whether a Line ID that is not in the database had a line: it is closed and in files, or was taken out."""
    if not held(c):
        return False
    last = c.execute("SELECT last FROM id_registry WHERE kind='line'").fetchone()[0]
    return not re.fullmatch('L[0-9A-Z]{9}', uid) or int(uid[1:], 36) <= last


def month(c, sub, period, before=False):
    """(lines, cases, AED in fils) of a subnominal and month in files. before: and of every month before it."""
    return tuple(c.execute(f"SELECT coalesce(sum(lines),0),coalesce(sum(cases),0),coalesce(sum(cents),0) FROM closed_sum WHERE sub=? AND period{'<=' if before else '='}?", (sub, period)).fetchone())


# A reconciliation of which every line is in the archive. {0}: its code.
SHELVED = '{0} IN (SELECT s.code FROM main.closed_shelf s WHERE NOT EXISTS(SELECT 1 FROM main.offset_batch_member m WHERE m.code=s.code))'


def shelved(c, code):
    """The month of a reconciliation that is in the archive, or ''."""
    r = c.execute('SELECT month FROM closed_shelf WHERE code=?', (code,)).fetchone()
    return r[0] if r else ''


# ---- reading ------------------------------------------------------------------------------------------------

class Closed:
    """The closed lines in files for one operation on connection c of the pool. Use it in a with statement.

    While no line is in files it does nothing, and SQL finds what the database holds. archives: also the lines in the archive."""

    STEP = 1 << 14  # IDs that long lists are counted by

    def __init__(self, home, c, archives=False):
        self.c, self.any = c, held(c)
        self.lines = linefiles.Lines(home, pool=c, archives=archives)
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
                (code, codes), (n, numbers) = linefiles.many(r[0] for r in out), linefiles.many((r[1] for r in out), 'INTEGER')
                self.lines.db.execute(f'CREATE TABLE taken_out AS SELECT {code} AS code, {n} AS n', [codes, numbers])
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

    def find(self, *ways, docs=None):
        """Bring closed lines with their groups. docs: those of these documents, by their last ten digits; ways: those that meet one
        of these conditions [(condition, arguments)] on the columns as the files store them, as SPEC.among() gives it. Returns how many lines."""
        if not self.any:
            return 0
        self.show()
        return self._with_groups(self.lines.fetch(self.c, TABLE, ('doc',), docs, where=[(f"({where}) AND {self.left}", args) for where, args in ways or [('true', [])]]))

    def bring(self, where, args=()):
        """find() with a condition on closed i as ask() has it, with the numbers of linefiles.Lines.view()."""
        if not self.any:
            return 0
        self.make(numbers=True)
        # Their IDs first, so that all the columns are only put together for these lines.
        self.lines.db.execute(f'CREATE OR REPLACE TABLE brought AS SELECT i.id FROM {TABLE} i WHERE {where}', args)
        return self.find(('id IN (SELECT id FROM brought)', []))

    def sort(self, columns):
        """An index on what was brought, for a list that is not in the order of the IDs."""
        with linefiles.quiet(self.c):
            self.c.execute(f'CREATE INDEX IF NOT EXISTS temp.closed_order ON {TABLE}({columns})')

    def document(self, text):
        """Bring the lines of a document, invoice or OF DOC typed without wildcards, and those of groups for this document. A few
        others may come along: SQL that asks for wildcard.pool() leaves them out."""
        found = [*self.lines.ways(('doc',), [text, text.upper()]), wildcard.document('g_doc', text)]
        if not wildcard.whole(text):
            found += [SPEC.among('inv', wildcard.invoices(text)), SPEC.among('ofdoc', [text])]
        return self.find(*found)

    def ids(self, uids):
        """Bring the lines of these Line IDs."""
        return self.find(SPEC.among('line_uid', uids)) if uids else 0

    def groups(self, *wanted):
        """Bring whole groups: (reconciliation, number of the group, or None for all of them)."""
        of = {}
        for code, n in wanted:
            of.setdefault(linefiles.lit(code), set()).add(n)
        found = ' OR '.join(f'g_code={code}' + ('' if None in n else f" AND g_n IN ({','.join(map(str, sorted(n)))})") for code, n in of.items())
        return self.find((f"g_code IN ({','.join(of)}) AND ({found})", [])) if of else 0

    # ---- the files alone

    def ask(self, sql, args=()):
        """Run SQL for SQLite on the files: closed has the columns of item, those of its group as g_doc, g_day and so on, and 1 as
        g_first on one line of each group."""
        if not self._asked:
            self.make()
        return self.lines.execute(sql, args)

    def make(self, **more):
        """Make closed for ask(), with the columns linefiles.Lines.view() adds when asked: wanted, numbers."""
        self.lines.view(TABLE, uploads=None if self.any else (), where=self.left if self.any else 'true', **more)
        self._asked = True
        return self

    def originals(self, count, docs=(), where=None, args=()):
        """tickets.among() for these documents, and for those of the closed lines that meet a condition as ask() has it (None: no line does)."""
        import tickets
        found = f'SELECT doc FROM {TABLE} WHERE {where}' if self.any and where is not None else ''
        if found and not self._asked:
            self.make()
        return tickets.among(self.lines, count, docs, found, args)

    def codes(self, sub='', only=''):
        """[(reconciliation, lines)] in files, of one subnominal or all. only: a condition on closed_code."""
        import sides
        here = ('' if self.lines.archives else ' AND code NOT IN (SELECT code FROM closed_shelf)') + ('' if sub or not self.any else sides.only(self.c))
        return self.c.execute(f"SELECT code,lines FROM closed_code WHERE ? IN ('',sub){here}{only and ' AND ' + only} ORDER BY sub,code", (sub,)).fetchall() if self.any else []

    def batches(self, codes, most=200_000):
        """Conditions on closed for the lines of these reconciliations, given as codes() does, a few of them at a time: read one after
        another, any number of lines takes little memory."""
        some, count = [], 0
        for code, n in [*codes, (None, most)]:
            if some and count + n > most:
                yield f"g_code IN ({','.join(map(linefiles.lit, some))})"
                some, count = [], 0
            some.append(code)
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
            self.find((f"id IN ({','.join(map(str, ids))})", []))
        return total, page, ids

    def spans(self, where, args, most=50_000):
        """[(first ID, last ID)] of the closed lines of a list, some at a time and in their order: read one after another, a list of any
        length takes little memory."""
        steps = self._steps('0', (), where, args)
        low = count = 0
        for i, (step, n) in enumerate(steps, 1):
            count += n
            if i < len(steps) and count + steps[i][1] <= most:
                continue
            high = (step + 1) * self.STEP - 1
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
    c.execute('INSERT OR IGNORE INTO temp.tied SELECT line_uid FROM item_account UNION ALL SELECT line_uid FROM entry_kept UNION ALL SELECT line_uid FROM item_split UNION ALL SELECT line_uid FROM gap_post WHERE line_uid IS NOT NULL '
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


def sweep(c, home, least=None, say=lambda text: None, only=None):
    """Within a save: pack the closed lines that are in the database, when they have become many. Returns how many. only: those of
    these reconciliations, however few they are."""
    if only is None and waiting(c) < (SWEEP if least is None else least):
        return 0
    total = c.execute("SELECT count(*) FROM main.item WHERE state='offset'").fetchone()[0]
    _tied(c)
    # What stayed in the database when its reconciliation was archived stays until that comes back.
    done, codes = 0, deque(r[0] for r in c.execute('SELECT code FROM main.offset_batch_member GROUP BY code ORDER BY min(rowid)') if (not shelved(c, r[0]) if only is None else r[0] in only))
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
    stay = c.execute("SELECT last FROM id_registry WHERE kind='unpacked'").fetchone()
    left = total - done if only is None else min(total - done, stay[0] if stay else 0)  # of the others nobody knows yet whether they have to stay
    c.execute("INSERT INTO id_registry VALUES('unpacked',?) ON CONFLICT(kind) DO UPDATE SET last=excluded.last", (left,))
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


# ---- the archive --------------------------------------------------------------------------------------------

def months(c):
    """{month of the reconciliation: dict(lines, cases, codes, shelved)} of the closed lines, shelved: the lines of them in the archive."""
    out = {}
    of = lambda month: out.setdefault(month, dict(lines=0, cases=0, codes=0, shelved=0))
    for month, on, codes, cases, lines in c.execute("SELECT substr(b.day,1,7),s.code IS NOT NULL,count(*),sum(k.cases),sum(k.lines) FROM closed_code k JOIN main.offset_batch b ON b.id=k.code "
                                                    'LEFT JOIN closed_shelf s ON s.code=k.code GROUP BY 1,2'):
        m = of(month)
        m['lines'], m['cases'], m['codes'], m['shelved'] = m['lines'] + lines, m['cases'] + cases, m['codes'] + codes, m['shelved'] + (lines if on else 0)
    for month, cases, lines in c.execute("SELECT substr(b.day,1,7),count(DISTINCT m.child),count(*) FROM main.offset_batch b JOIN main.offset_batch_member m ON m.code=b.id "
                                         "JOIN main.item i ON i.reco_group=m.child AND i.state='offset' GROUP BY 1"):
        m = of(month)
        m['lines'], m['cases'] = m['lines'] + lines, m['cases'] + cases
    return out


def _apart(c, files, codes, say, gone=False):
    """Within a save: divide the packs that hold some of these reconciliations beside others. files: the line files to look at.
    Returns the packs that hold only these. gone: they are being deleted, and are not written again."""
    files.view(TABLE)
    files.db.execute('CREATE OR REPLACE TEMP TABLE shelf(code VARCHAR)')
    sql, given = linefiles.many(codes)
    files.db.execute(f'INSERT INTO shelf SELECT {sql}', [given])
    ours = []
    for pack, inside, count in files.db.execute(f'SELECT pack,count(*) FILTER (g_code IN (SELECT code FROM shelf)),count(*) FROM {TABLE} GROUP BY 1 ORDER BY 1').fetchall():
        if inside == count:
            ours.append(pack)
        elif inside:
            say(f'Dividing a file of {count:,} closed lines')
            at, actor = c.execute('SELECT at,actor FROM closed_pack WHERE id=?', (pack,)).fetchone()
            aside = c.execute(f"SELECT 1 FROM main.{linefiles.ARCHIVE} WHERE tbl=? AND file=?", (TABLE, pack)).fetchone()
            columns, moved = ','.join(f'CAST({n} AS {kind}) AS {n}' if kind == linefiles.M else n for n, kind, _ in SPEC.columns if n != 'pack'), 0
            for want, how in ((inside, 'IN'), (count - inside, 'NOT IN')):
                if gone and how == 'IN':
                    moved += want
                    continue
                new = 1 + c.execute('SELECT max(id) FROM closed_pack').fetchone()[0]
                some = f'FROM {TABLE} WHERE pack={pack} AND g_code {how} (SELECT code FROM shelf)'
                cases = files.db.execute(f'SELECT count(g_first) {some}').fetchone()[0]
                linefiles.whole('Closed lines', files.write(TABLE, new, f'SELECT {columns} {some}'), want)
                c.execute('INSERT INTO closed_pack VALUES(?,?,?,?,?)', (new, at, actor, want, cases))
                if aside:
                    c.execute(f'INSERT INTO main.{linefiles.ARCHIVE} VALUES(?,?)', (TABLE, new))
                if how == 'IN':
                    ours.append(new)
                moved += want
            _moved(moved, count)
            linefiles.drop(c, TABLE, pack)
            c.execute(f'DELETE FROM main.{linefiles.ARCHIVE} WHERE tbl=? AND file=?', (TABLE, pack))
            c.execute('DELETE FROM closed_pack WHERE id=?', (pack,))
    return ours


def shelve(c, home, wanted, say=lambda text: None):
    """Within a save: put the reconciliations made in these months in the archive, with all their closed lines that can be in files.
    Returns dict(lines, cases): what is in the archive for these months now, and left: closed lines that had to stay in use."""
    marks, wanted = ','.join('?' * len(wanted)), sorted(wanted)
    codes = {r[0] for r in c.execute(f'SELECT id FROM main.offset_batch WHERE substr(day,1,7) IN ({marks})', wanted)}
    sweep(c, home, say=say, only=codes)
    held_ = {r[0] for r in c.execute('SELECT code FROM closed_code')} & codes
    if held_:
        with linefiles.Lines(home, pool=c) as files:  # those that are in the archive already stay as they are
            packs = _apart(c, files, sorted(held_), say)
        c.executemany(f'INSERT OR IGNORE INTO main.{linefiles.ARCHIVE} VALUES(?,?)', [(TABLE, p) for p in packs])
        c.execute(f'INSERT OR IGNORE INTO closed_shelf SELECT id,substr(day,1,7) FROM main.offset_batch WHERE substr(day,1,7) IN ({marks}) AND id IN (SELECT code FROM closed_code)', wanted)
    lines, cases = c.execute(f'SELECT coalesce(sum(k.lines),0),coalesce(sum(k.cases),0) FROM closed_shelf s JOIN closed_code k ON k.code=s.code WHERE s.month IN ({marks})', wanted).fetchone()
    left = c.execute(f"SELECT count(*) FROM main.offset_batch b JOIN main.offset_batch_member m ON m.code=b.id JOIN main.item i ON i.reco_group=m.child AND i.state='offset' WHERE substr(b.day,1,7) IN ({marks})", wanted).fetchone()[0]
    return dict(lines=lines, cases=cases, left=left)


def unshelve(c, home, wanted, say=lambda text: None):
    """Within a save: bring the reconciliations of these months back from the archive. Returns dict(lines, cases)."""
    marks, wanted = ','.join('?' * len(wanted)), sorted(wanted)
    codes = [r[0] for r in c.execute(f'SELECT code FROM closed_shelf WHERE month IN ({marks}) ORDER BY code', wanted)]
    lines, cases = c.execute(f'SELECT coalesce(sum(k.lines),0),coalesce(sum(k.cases),0) FROM closed_shelf s JOIN closed_code k ON k.code=s.code WHERE s.month IN ({marks})', wanted).fetchone()
    if codes:
        with linefiles.Lines(home, pool=c, archives=True) as files:
            packs = _apart(c, files, codes, say)
        c.executemany(f'DELETE FROM main.{linefiles.ARCHIVE} WHERE tbl=? AND file=?', [(TABLE, p) for p in packs])
        c.execute(f'DELETE FROM closed_shelf WHERE month IN ({marks})', wanted)
    return dict(lines=lines, cases=cases)
