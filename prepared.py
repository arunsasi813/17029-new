"""Document 360 in advance: the answer for every ticket of the Exception Pool as a file of its own, so that a search only has to read it.

An option an administrator switches on (switch()). While it is off nothing of this module runs, and the files that are there stay as they
are until somebody removes them (clear(), under Settings > Storage).

    <shared folder, or the data folder>/prepared-360/<SHAPE>/
        docs/<subnominal>/<place>/<ticket>.json.gz    what view360.gather() found, with everything a person sees of it later (view360.told())
        index/<place>.json.gz            the files of a place, what each depends on, and up to which uploads that was looked at
        uploads/<state>.json.gz          the uploads that were in use at that state
        claims/<place>.json              which app works on a place now

A ticket is in the folder of the subnominal that has it open, the first one when several have (wanted()), and there in the place of its last
digits (PLACES). The answer is about all of them. A file for each ticket, and not a table of many: one is read in a few accesses and a fraction
of a millisecond, and a change of one writes less than a kilobyte or two. In a Parquet file for each subnominal the same took fifty accesses and
4 to 17 ms, and each change would write the whole of it again (measured with 20,000 answers).

Versions up to 2026.12.12 had the places without the subnominals (BEFORE). Their files are moved, not made again: place after place, before the
place is brought up to date (_organise()). A search finds a file in both.

When a file may be used
    An answer depends on two things. The rows of its documents in the databases, those of the ticket, its originals and reissues, and the numbers
    just beside them: marks() makes a short mark of them, with indexes only, in a few milliseconds. And the lines of the registers, which
    are in files of their own (linefiles.py): they only change when an upload comes, goes, is renamed or is archived (uploads_of()). The file says
    both. A search compares the mark with the databases as they are now, and the uploads with those in use. When either differs the
    search is done as always. So an answer is never old, however far behind the preparing is, and nobody has to tell the files about a change.

How they are kept up to date
    Every open app has a Worker. It works while the person does nothing for some seconds and no job runs, a few documents at a time, and
    steps aside at once. It goes through the places: the tickets that are open now against the index, new and changed ones are made again,
    those that left the pool are removed. An app claims a place while it works on it, so that several apps do different ones. Nothing
    depends on that: two that make the same file write the same.

Tickets that belong together (reissues) are made together, as one search finds all of them.
"""
import gzip
import hashlib
import json
import logging
import os
import random
import shutil
import sqlite3
import threading
import time
import uuid
from array import array
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import closed
import common_id
import datastore
import emd
import engine as e
import linefiles
import offsets
import related
import short_over
import sides
import stopping
import ticket360
import tickets
import view360
import years

FOLDER = 'prepared-360'
SHAPE = 3        # of the files. Another number when view360.gather() gives something else than before, or they lie differently: test_prepared.py notices it
BEFORE = 2       # the same files without the folders of the subnominals
PLACES = 256     # folders the tickets are spread over, by their number
BATCH = 4        # tickets between two looks whether the person needs the computer
CHUNK = 40       # tickets the registers are asked for in one go
GONE = f'gone-{FOLDER}-'  # what clear() is removing
TABLE = 'prepared_switch'
# table of the uploads: the lines of it, and their columns with a document
UPLOADS = {'ref_line': ('ref_upload', ('doc',)), 'paid_row': ('paid_file', ('ticket',)), 'emd_row': ('emd_file', ('emd', 'ticket')), 'ticket_link': ('ticket_file', ('reissued', 'original')), closed.TABLE: ('closed_pack', ('doc',))}
TICKET = "(length({0})=10 AND {0} NOT GLOB '*[^0-9]*' OR length({0})=13 AND {0} NOT GLOB '*[^0-9]*' OR length({0})=14 AND substr({0},4,1)='-' AND substr({0},1,3)||substr({0},5) NOT GLOB '*[^0-9]*')"


# ---- the switch -----------------------------------------------------------------------------------------

def schema(c):
    c.execute(f'CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY,active INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def on(home):
    """Whether it is switched on. Reads the database on this PC only."""
    if not datastore.exists(home, 'pool'):
        return False
    with closing(datastore.connect(home, 'pool', readonly=True)) as c:
        found = linefiles.rows_of(c, f'SELECT active FROM main.{TABLE} ORDER BY id DESC LIMIT 1', ())
    return bool(found and found[0][0])


def switch(home, active, actor):
    if active != on(home):
        with closing(offsets.connect(home)) as c, c:
            schema(c)
            c.execute(f'INSERT INTO {TABLE}(active,actor) VALUES(?,?)', (int(bool(active)), actor))
    return on(home)


# ---- the files ------------------------------------------------------------------------------------------

def base(home):
    """The folder of all of it: with the shared data, or in the data folder."""
    s = datastore.sharing(home)
    return Path(s.root if s else home) / FOLDER


def folder(home):
    return base(home) / str(SHAPE)


def place_of(name):
    return f'{int(name[-10:]) % PLACES:02x}'


def _file(root, name, sub):
    return root / 'docs' / sub / place_of(name) / f'{name}.json.gz'


def _old(home, name):
    """The file of a ticket as BEFORE had it."""
    return base(home) / str(BEFORE) / 'docs' / place_of(name) / f'{name}.json.gz'


def _read(path):
    """A file as it was written, or None when it is not there or damaged."""
    try:
        return json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, EOFError, ValueError, gzip.BadGzipFile):
        return None


def _write(path, value):
    """Write a file in one step. Returns its size, 0 when somebody reads it at this moment: it is made another time then."""
    data = gzip.compress(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8'), 6, mtime=0)
    tmp = path.with_name(f'.{uuid.uuid4().hex}.tmp')
    try:
        tmp.write_bytes(data)
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
    for wait in (.02, .1, None):
        try:
            os.replace(tmp, path)
            return len(data)
        except PermissionError:
            if wait is None:
                _unlink(tmp)
                return 0
            time.sleep(wait)


def _names(path):
    """The folders in a folder."""
    try:
        return sorted(x.name for x in os.scandir(path) if x.is_dir())
    except OSError:
        return []


def _digest(value, size=8):
    return hashlib.blake2b(repr(value).encode('utf-8', 'surrogatepass'), digest_size=size).hexdigest()


# ---- what an answer depends on ----------------------------------------------------------------------------

_LINES = ('SELECT w.n,i.id,i.line_uid,i.reco_group,i.parent FROM temp.mark_wanted w CROSS JOIN main.item i ON i.doc=w.n',
          'SELECT w.n,i.id,i.line_uid,i.reco_group,i.parent FROM temp.mark_wanted w CROSS JOIN main.item i ON substr(i.doc,-10)=w.n AND length(i.doc)>=13')
# What Document 360 reads of a line, table by table, for the lines in temp.mark_line. The payload of an entry is never changed, only its length is looked at.
_POOL = ('SELECT l.n,1,i.* FROM temp.mark_line l CROSS JOIN main.item i ON i.id=l.id',
         'SELECT l.n,2,i.* FROM temp.mark_line l CROSS JOIN main.item i ON i.id=l.parent',
         'SELECT l.n,3,a.*,k.* FROM temp.mark_line l CROSS JOIN main.item_account a ON a.line_uid=l.uid LEFT JOIN main.account k ON k.key=a.account',
         "SELECT l.n,4,x.id,x.sub,x.month,x.remark,x.comment,x.docs,x.lines,x.debit,x.ref,x.ref_by,x.ref_at,x.state,x.actor,x.at,x.closed_by,x.closed_at,x.closed_reason,length(x.payload) FROM temp.mark_line l CROSS JOIN main.item_account a ON a.line_uid=l.uid CROSS JOIN main.entry x ON x.id=a.entry",
         'SELECT l.n,5,a.* FROM temp.mark_line l CROSS JOIN main.annotation_audit a ON a.line_uid=l.uid',
         'SELECT l.n,6,s.* FROM temp.mark_line l CROSS JOIN main.item_split s ON s.line_uid=l.uid',
         'SELECT l.n,7,r.child,r.line_uid,g.code,g.sub,g.day,g.actor,g.reason,g.impact FROM temp.mark_line l CROSS JOIN main.group_reversal_item r ON r.line_uid=l.uid JOIN main.group_reversal g ON g.child=r.child',
         'SELECT l.n,8,o.* FROM temp.mark_line l CROSS JOIN main.order_code o ON o.line_uid=l.uid',
         'SELECT l.n,13,o.* FROM temp.mark_line l CROSS JOIN main.line_more o ON o.line_uid=l.uid',
         "SELECT l.n,9,g.*,m.code,m.n FROM temp.mark_line l CROSS JOIN main.offset_group g ON g.id=l.grp LEFT JOIN main.offset_group_number m ON m.child=g.id WHERE l.grp<>''",
         'SELECT l.n,14,k.*,x.sub,x.month,x.ref,x.state FROM temp.mark_line l CROSS JOIN main.entry_kept k ON k.line_uid=l.uid JOIN main.entry x ON x.id=k.entry',
         'SELECT substr(t.doc,-10),10,t.*,x.sub,x.month,x.ref,x.state,x.actor,x.at FROM main.entry_transfer t JOIN main.entry x ON x.id=t.entry WHERE substr(t.doc,-10) IN (SELECT n FROM temp.mark_wanted)')
_INPUTS = tuple(f'SELECT w.n,{n},l.*,b.n,b.s,b.name,b.day,a.active FROM temp.mark_wanted w CROSS JOIN main.soc_line l ON {how} JOIN main.soc_batch b ON b.id=l.batch JOIN main.soc_account a ON a.n=b.n AND a.s=b.s AND a.latest=b.id'
                for n, how in ((11, 'l.doc=w.n'), (12, 'substr(l.doc,-10)=w.n AND length(l.doc)=13')))


def ready(p, c):
    """The tables marks() reads, on databases an earlier version left."""
    tickets.prepare(p)
    for make in (related.paid_schema, ticket360.schema, emd.schema, short_over.schema):
        make(c)


def marks(p, c, numbers):
    """{number: a mark of the rows the two databases have for it, '' for none}. numbers: the last ten digits of tickets."""
    numbers = list(dict.fromkeys(numbers))
    for db in (p, c):
        with linefiles.quiet(db):
            db.execute('CREATE TEMP TABLE IF NOT EXISTS mark_wanted(n TEXT PRIMARY KEY) WITHOUT ROWID')
            db.execute('DELETE FROM temp.mark_wanted')
            db.executemany('INSERT INTO temp.mark_wanted VALUES(?)', ((n,) for n in numbers))
    with linefiles.quiet(p):
        p.execute('CREATE TEMP TABLE IF NOT EXISTS mark_line(n TEXT,id INTEGER,uid TEXT,grp TEXT,parent INTEGER)')
        p.execute('DELETE FROM temp.mark_line')
        for sql in _LINES:
            p.execute('INSERT INTO temp.mark_line ' + sql)
    found = {n: [] for n in numbers}
    some = p.execute('SELECT 1 FROM temp.mark_line LIMIT 1').fetchone()
    for db, statements in ((p, _POOL if some else _POOL[-1:]), (c, _INPUTS)):
        for sql in statements:
            for r in db.execute(sql):
                found[r[0]].append(repr(tuple(r)))
    return {n: _digest(sorted(rows)) if rows else '' for n, rows in found.items()}


def key(numbers, known):
    """The mark of an answer: of all the numbers it is about."""
    return _digest([(n, known[n]) for n in sorted(numbers) if known[n]])


def uploads_of(p, c):
    """{upload: a mark of its name, month and files} of the registers in use, without those in the archive."""
    out = {}
    for table, (files, _) in UPLOADS.items():
        db = p if linefiles.TABLES[table].dataset == 'pool' else c
        names = {}
        for upload, _, name, _, _ in linefiles.listed(db, table):
            names.setdefault(upload, []).append(name)
        months = {}
        if table == 'emd_row':
            for file, month in linefiles.rows_of(db, 'SELECT file,month FROM main.emd_month ORDER BY file,month', ()):
                months.setdefault(file, []).append(month)
        rows = {r[0]: tuple(r) for r in linefiles.rows_of(db, f'SELECT * FROM main.{files}', ())}
        for upload, some in names.items():
            out[f'{table}:{upload}'] = _digest((rows.get(upload), some, months.get(upload)), 6)
    return out


def state_of(uploads):
    return _digest(sorted(uploads.items()), 6)


def shorts(ticket_list):
    return list(dict.fromkeys(t[-10:] for t in ticket_list))


def _used(r, numbers):
    """The uploads that have a line on one of these numbers, of what the search has loaded."""
    out, marks_ = [], ','.join('?' * len(numbers))
    for table, (_, columns) in UPLOADS.items():
        db = r.p if linefiles.TABLES[table].dataset == 'pool' else r.c
        upload = linefiles.TABLES[table].upload
        for column in columns:
            out += [f'{table}:{x[0]}' for x in linefiles.rows_of(db, f'SELECT DISTINCT {upload} FROM temp.{table} WHERE substr({column},-10) IN ({marks_})', numbers)]
    return sorted(set(out))


class Touched:
    """What changed in the registers between two states of their uploads: the numbers in the uploads that came, and the uploads that went or
    were changed."""
    def __init__(self, home, before, now):
        came = [x for x, mark in now.items() if before.get(x) != mark]
        self.gone = {x for x, mark in before.items() if now.get(x) != mark}
        self.numbers = array('q')
        by = {}
        for x in came:
            table, _, upload = x.partition(':')
            by.setdefault(table, []).append(int(upload))
        with linefiles.Lines(home) as files:
            parts = [f'SELECT {column}_n AS n FROM {source} WHERE {column}_n IS NOT NULL' for table, some in by.items() for source in [files.source(table, some)] if source for column in UPLOADS[table][1]]
            if parts:
                cur = files.db.execute(f"SELECT DISTINCT n FROM ({' UNION ALL '.join(parts)}) ORDER BY n")
                while batch := cur.fetchmany(20000):
                    self.numbers.extend(x[0] for x in batch)

    def has(self, number):
        i = bisect_left(self.numbers, int(number))
        return i < len(self.numbers) and self.numbers[i] == int(number)


# ---- a search ---------------------------------------------------------------------------------------------

def named(text):
    """(ticket of a search, whether it is a Common Line ID), ('', False) when it is for something else."""
    text = ' '.join(str(text or '').split())
    if not text or len(text) > 150:
        return '', False
    common = common_id.parse(text)
    return tickets.ticket(common[1] if common else text), bool(common)


def answer(home, text, hide=()):
    """The answer of view360.collect() from its file, or None when there is none or it is not up to date."""
    name, common = named(text)
    s = datastore.sharing(home)
    if not name or not on(home) or s and (s.paused or s.info().get('error')):  # a folder that does not answer would keep the person waiting
        return None
    root = folder(home)
    with closing(offsets.connect(home)) as p, closing(e.db(home)) as c:
        ready(p, c)
        p.execute('BEGIN')
        c.execute('BEGIN')
        sub = home_of(p, name)
        kept = _read(_file(root, name, sub)) if sub else None
        if not kept:
            kept, root = _read(_old(home, name)) if sub else None, base(home) / str(BEFORE)
            if not kept:
                return None
        now = state_of(uploads_of(p, c))
        if key(kept['numbers'], marks(p, c, kept['numbers'])) != kept['key']:
            return None
        if kept['uploads'] != now:
            index = _read(root / 'index' / f'{place_of(name)}.json.gz')
            if not index or index['uploads'] != now or index['docs'].get(name, [])[:2] != [kept['key'], kept['uploads']]:
                return None
    data = kept['data']
    return view360.told(home, dict(data, kind=common_id.NAME, airlines=[]) if common else data, text, hide)


# ---- making the files ---------------------------------------------------------------------------------------

OPEN = f"state IN ('open','pending') AND doc<>'' AND {TICKET.format('doc')}"


LIVE = f"{OPEN} AND coalesce(next_source,'')=''"


class Open:
    """The tickets that are open, by place, each with the subnominal whose folder it is in: the first that has it open. Those with an airline code
    are there with it and without. A ticket whose open lines are all tagged as next month is left out: the next month clears it, so hardly anybody
    looks it up. A search for it is done as always."""

    def __init__(self, p):
        self.subs, found = [r[0] for r in p.execute(f'SELECT DISTINCT sub FROM main.item WHERE {LIVE} ORDER BY sub')], {}
        number = {s: n for n, s in enumerate(self.subs)}
        for d, sub in p.execute(f'SELECT doc,min(sub) FROM main.item WHERE {LIVE} GROUP BY doc'):
            d = d.replace('-', '')
            for x in {d, d[-10:]}:
                some = found.setdefault(place_of(x), ([], array('H')))
                some[0].append(x); some[1].append(number[sub])
        self.names, self.at = {}, {}
        for place in list(found):  # two lists side by side, which take less memory than pairs
            names, at = found.pop(place)
            order = sorted(range(len(names)), key=lambda i: (names[i], at[i]))
            first = [i for n, i in enumerate(order) if not n or names[order[n - 1]] != names[i]]
            self.names[place], self.at[place] = [names[i] for i in first], array('H', (at[i] for i in first))

    def of(self, place):
        return self.names.get(place, [])

    def sub(self, name):
        """The subnominal of a ticket, '' when it is not open."""
        some = self.names.get(place_of(name), ())
        i = bisect_left(some, name)
        return self.subs[self.at[place_of(name)][i]] if i < len(some) and some[i] == name else ''


def wanted(p):
    """{place: sorted tickets} of Open."""
    return Open(p).names


def home_of(p, name):
    """The subnominal whose folder a ticket is in, asked for one ticket: as Open has it."""
    ways, args = ['doc IN (?,?)'], [name, f'{name[:3]}-{name[3:]}']
    if len(name) == 10:
        ways.append('substr(doc,-10)=? AND length(doc)>=13'); args.append(name)
    found = [r[0] for way, some in zip(ways, (args[:2], args[2:])) for r in p.execute(f'SELECT min(sub) FROM main.item WHERE {way} AND {LIVE.replace("state IN", "+state IN")}', some) if r[0]]
    return min(found, default='')


class Work:
    """Bringing the files up to date, place after place. free: says whether to go on; rest: waits a moment between two batches."""

    def __init__(self, home, who='', free=lambda: True, rest=lambda took: None, seen=None):
        self.home, self.root, self.who, self.free, self.rest = Path(home), folder(home), who or uuid.uuid4().hex[:8], free, rest
        self.claims = {} if seen is None else seen  # what other apps said when they were seen first: {place: (text, when)}
        self.made = self.removed = self.moved = 0
        self._touched, self._stored = {}, set()

    # ---- which app works on what

    CLAIM = 150.0  # seconds after which a claim that did not change is no longer believed

    def claim(self, place, take=True):
        """Say that this app works on a place. False when another one does."""
        path = self.root / 'claims' / f'{place}.json'
        text = json.dumps(dict(by=self.who, n=uuid.uuid4().hex[:8]))
        for _ in range(2):
            try:
                with open(path, 'x', encoding='utf-8') as f:
                    f.write(text)
                return True
            except FileNotFoundError:
                path.parent.mkdir(parents=True, exist_ok=True)
            except (FileExistsError, PermissionError):
                break
        try:
            other = path.read_text(encoding='utf-8')
        except OSError:
            return False
        if f'"by": "{self.who}"' not in other:
            first, when = self.claims.get(place, ('', 0))
            if first != other:
                self.claims[place] = other, time.monotonic()
                return False
            if time.monotonic() - when < self.CLAIM:
                return False
        try:
            path.write_text(text, encoding='utf-8')
        except OSError:  # somebody looks at it, or takes it over as well: with the next round
            return False
        self.claims.pop(place, None)
        return True

    def release(self, place):
        """Say that this app is done with a place. Another one can read the claim at this moment, and Windows does not delete it then."""
        _unlink(self.root / 'claims' / f'{place}.json', (.01, .05, .2, .5))

    # ---- what is to be done

    def _state(self, p, c):
        """The state of the uploads now, kept once under its name."""
        uploads = uploads_of(p, c)
        now = state_of(uploads)
        if now not in self._stored:
            path = self.root / 'uploads' / f'{now}.json.gz'
            if not path.is_file():
                _write(path, uploads)
            self._stored.add(now)
        return now, uploads

    def _since(self, before, now, uploads):
        """Touched between the state before and now, None when that one is not known any more: then everything counts as changed."""
        if (before, now) not in self._touched:
            old = _read(self.root / 'uploads' / f'{before}.json.gz')
            if len(self._touched) > 3:
                self._touched.clear()
            self._touched[before, now] = None if old is None else Touched(self.home, old, uploads)
        return self._touched[before, now]

    def look(self, place, names):
        """(index, tickets to make, whether the index is to be written) of a place. names: the tickets that are open."""
        index = _read(self.root / 'index' / f'{place}.json.gz') or dict(uploads='', docs={}, listed=0)
        moved = self._organise(place, index)
        docs = index['docs']
        for n in [n for n in docs if docs[n][5] != self.open.sub(n)]:  # it is not open any more, or its folder is another one now
            self._remove(place, n, docs.pop(n)[5])
            moved = True
        with closing(offsets.connect(self.home)) as p, closing(e.db(self.home)) as c:
            ready(p, c)
            p.execute('BEGIN')
            c.execute('BEGIN')
            now, uploads = self._state(p, c)
            kept = [n for n in names if n in docs]
            known = marks(p, c, {x for n in kept for x in docs[n][2]})
        touched = self._since(index['uploads'], now, uploads) if kept and index['uploads'] != now else False
        good = set()
        for n in kept:
            mark, made, numbers, used, *_ = docs[n]
            if mark != key(numbers, known) or made != now and touched is not False and (touched is None or any(map(touched.has, numbers)) or not touched.gone.isdisjoint(used)):
                continue
            good.add(n)
        todo = [n for n in names if n not in good]
        gone = [n for n in docs if n not in good]
        changed = moved or bool(gone) or index['uploads'] != now
        open_ = set(names)
        for n in gone:
            if n not in open_:
                self._remove(place, n, docs[n][5])
        index.update(uploads=now, docs={n: docs[n] for n in docs if n in good})
        return index, todo, changed

    def _remove(self, place, name, sub):
        try:
            (self.root / 'docs' / sub / place / f'{name}.json.gz').unlink()
            self.removed += 1
        except OSError:  # gone already, or read at this moment: _stray() finds it later
            pass

    def _there(self, place):
        """{ticket: its subnominals} of the files in a place. What a write that was cut off left goes."""
        out = {}
        for sub in _names(self.root / 'docs'):
            try:
                for x in os.scandir(self.root / 'docs' / sub / place):
                    if x.name.endswith('.json.gz'):
                        out.setdefault(x.name.removesuffix('.json.gz'), []).append(sub)
                    elif time.time() - x.stat().st_mtime > 3600:
                        _unlink(x.path)
            except OSError:
                pass
        return out

    def _organise(self, place, index):
        """Move what an earlier version prepared in a place into the folders of the subnominals, with what its index says of it. Nothing is
        made again for it. Returns whether something was moved."""
        old = base(self.home) / str(BEFORE)
        try:
            files = {x.name.removesuffix('.json.gz'): x.path for x in os.scandir(old / 'docs' / place) if x.name.endswith('.json.gz')}
        except OSError:
            return False
        was = _read(old / 'index' / f'{place}.json.gz') if files else None
        docs, moves = (was or {}).get('docs', {}), []
        same = bool(was) and (not index['docs'] or index['uploads'] == was['uploads'])  # one index says up to which uploads all its files were looked at
        for name, path in files.items():
            sub = self.open.sub(name)
            if sub and same and name in docs and name not in index['docs']:
                moves.append((name, path, sub))
            else:  # not open any more, or made here meanwhile
                _unlink(path)
        if moves:
            index['uploads'] = was['uploads']
        for (state,) in {(x[1],) for x in docs.values()} | {(index['uploads'],)}:
            if state and not (self.root / 'uploads' / f'{state}.json.gz').is_file() and (known := _read(old / 'uploads' / f'{state}.json.gz')) is not None:
                _write(self.root / 'uploads' / f'{state}.json.gz', known)

        def move(one):
            name, path, sub = one
            target = _file(self.root, name, sub)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, target)
                return name, sub
            except OSError:  # somebody reads it at this moment: with the next round
                return None
        with ThreadPoolExecutor(8) as pool:
            for done in pool.map(move, moves):
                if done:
                    index['docs'][done[0]] = [*docs[done[0]][:5], done[1]]
                    self.moved += 1
        try:
            os.rmdir(old / 'docs' / place)
        except OSError:
            pass
        return bool(moves)

    def take(self, place):
        """Bring one place up to date. Returns (tickets made, whether everything was done)."""
        names = self.open.of(place)
        index, todo, changed = self.look(place, names)
        there = self._there(place) if todo or time.time() - index.get('listed', 0) > 86400 else None
        if there is not None:
            for name, subs in there.items():
                for sub in subs:
                    if sub != self.open.sub(name):
                        self._remove(place, name, sub)
            index['listed'], changed = int(time.time()), True
        made, first = 0, True
        while todo and self.free():
            if not first and not self.claim(place):  # it took so long that another app went on with it
                return made, False
            first = False
            some, todo = todo[:CHUNK], todo[CHUNK:]
            left = self._chunk(place, some, index, there or {})
            made += len(some) - len(left)
            todo = left + todo
            changed = True
            if left:
                break
        if changed:
            _write(self.root / 'index' / f'{place}.json.gz', index)
        return made, not todo

    def _chunk(self, place, names, index, there):
        """Make the files of some tickets of a place, and of the open ones they belong together with. Returns those that are left when the person needs the computer."""
        with view360.reading(self.home) as r:
            now, _ = self._state(r.p, r.c)
            done = set()
            have = [n for n in names if self.open.sub(n) in there.get(n, ())]  # made with a related ticket of another place
            for n in have:
                kept = _read(_file(self.root, n, self.open.sub(n)))
                if kept and kept['uploads'] == now and kept['key'] == key(kept['numbers'], marks(r.p, r.c, kept['numbers'])):
                    index['docs'][n] = [kept['key'], now, kept['numbers'], kept['used'], kept.get('size', 0), self.open.sub(n)]
                    done.add(n)
            rest = [n for n in names if n not in done]
            about = view360.ahead(r, rest) if rest else {}  # ticket: (it with those it belongs to, these and the numbers beside them)
            known = marks(r.p, r.c, {x[-10:] for n in rest for x in about.get(n, ((), [n]))[1]})
            batch, began = 0, time.monotonic()
            for n in rest:
                for x in () if n in done else (n, *self._family(about.get(n, ((),))[0], n, done)):
                    if x not in about and x != n:  # of another place, or later in this one
                        about.update(view360.ahead(r, [x]))
                        known.update(marks(r.p, r.c, shorts(about.get(x, ((), [x]))[1])))
                    numbers = shorts(about.get(x, ((), [x]))[1])
                    entry = self._make(r, x, numbers, key(numbers, known), now)
                    if entry is None:
                        continue
                    done.add(x)
                    if place_of(x) == place:
                        index['docs'][x] = entry
                    batch += 1
                    if batch >= BATCH:
                        self.rest(time.monotonic() - began)
                        batch, began = 0, time.monotonic()
                        if not self.free():
                            return [y for y in names if y not in done]
        return [y for y in names if y not in done]

    def _family(self, members, name, done):
        """The other open tickets that one search finds with this one."""
        out = dict.fromkeys(x for t in members for x in (t, t[-10:]) if x != name and x not in done and self._is_open(x))
        return list(out)[:view360.MAX_TICKETS]

    def _is_open(self, name):
        return bool(self.open.sub(name))

    def _make(self, r, name, numbers, mark, now):
        """Search one ticket and write its file. Returns what the index says on it, None when it could not be written."""
        sub = self.open.sub(name)
        try:
            data = view360.gather(r, name)
        except ValueError:  # it cannot be answered, such as a number with several originals: the search says so
            _unlink(_file(self.root, name, sub), (.02, .1))
            return [mark, now, numbers, [], 0, sub]
        used = _used(r, numbers)
        size = _write(_file(self.root, name, sub), dict(name=name, key=mark, uploads=now, numbers=numbers, used=used, data=data))
        if not size:
            return None
        self.made += 1
        return [mark, now, numbers, used, size, sub]

    # ---- all places

    def round(self, start=None, due=lambda place: True):
        """Go once through the places that are due, from any of them. Gives (place, tickets made, whether it is complete) after each."""
        with closing(offsets.connect(self.home)) as p:
            self.open = Open(p)
        left = set(_names(base(self.home) / str(BEFORE) / 'docs'))
        first = random.randrange(PLACES) if start is None else start
        for i in range(PLACES):
            place = f'{(first + i) % PLACES:02x}'
            if not due(place):
                continue
            if not self.free():
                return
            if not self.open.of(place) and place not in left and not (self.root / 'index' / f'{place}.json.gz').is_file():
                yield place, 0, True
            elif not self.claim(place):
                yield place, 0, False
            else:
                try:
                    made, complete = self.take(place)
                finally:
                    self.release(place)
                yield place, made, complete

    def tidy(self, now):
        """After every place was looked at with the uploads of now: the lists of earlier ones are not needed any more, and neither is what the
        earlier version left, once no app with it wrote there for a week."""
        old = base(self.home) / str(BEFORE)
        try:
            if old.is_dir() and not _names(old / 'docs') and all(time.time() - x.stat().st_mtime > 7 * 86400 for x in os.scandir(old / 'index')):
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
        try:
            for x in os.scandir(self.root / 'uploads'):
                if x.name != f'{now}.json.gz' and time.time() - x.stat().st_mtime > 86400:
                    _unlink(x.path)
        except OSError:
            pass


def bring(home, say=lambda text: None):
    """Make everything now, without looking at anybody: for the tests and measurements."""
    work = Work(home)
    for n, _ in enumerate(work.round(0), 1):
        say(f'{n} of {PLACES}')
    return work


# ---- in the background --------------------------------------------------------------------------------------

class Worker:
    """The part of an open app: one thread, only while the option is on, that works when nobody else does.

    aside() is called with everything the person does; hold() keeps it away while a job replaces whole databases."""
    QUIET = 4.0     # seconds after the last thing the person did
    AWAY = 60.0     # seconds after which the person is taken to be away: shorter rests then
    EVERY = 300.0   # seconds between two looks at a place whose databases have changed meanwhile
    LOOK = 15.0     # seconds between two looks at the switch

    def __init__(self, bridge):
        self.b, self._thread, self._stop, self._lock = bridge, None, threading.Event(), threading.RLock()
        self._last, self._looked = time.monotonic() - self.QUIET, -self.LOOK
        self.now, self.made, self.removed, self.at = 'off', 0, 0, None
        self._last_state, self._swept = None, False
        self._claims, self._places = {}, {}  # place: (state of the databases it is up to date with, when that was seen)

    def aside(self):
        self._last = time.monotonic()

    def look(self, now=False):
        """Start or end the thread as the switch says. Costs next to nothing: it is called with the calls of the page."""
        if not now and time.monotonic() - self._looked < self.LOOK:
            return
        self._looked = time.monotonic()
        try:
            active = on(self.b._home)
        except Exception:  # the databases are being replaced
            return
        if active and not (self._thread and self._thread.is_alive() and not self._stop.is_set()):
            self._stop, self._places, self.now = threading.Event(), {}, 'waits'
            self._thread = threading.Thread(target=self._loop, args=(self._stop,), name='prepare-360', daemon=True)
            self._thread.start()
        elif not active:
            self._stop.set()
            self.now = 'off'

    def stop(self):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(3)

    def hold(self):
        """A lock the worker needs for its work: who has it is alone with the databases."""
        return self._lock

    def free(self):
        b = self.b
        if self._stop.is_set() or time.monotonic() - self._last < self.QUIET or stopping._guests or b._desk.watch.away or any(not j.done() for j in list(b._jobs.values())):
            return False
        s = datastore.sharing(b._home)
        return not s or not (s.paused or s.info().get('error'))

    def answer(self, text, hide=()):
        """answer() of the workspace this app works in, None when the option is off or anything is in the way: the search is done then."""
        if self.now == 'off':
            return None
        try:
            return answer(self.b._home, text, hide)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            logging.info('A prepared answer could not be used.', exc_info=True)
            return None

    def earlier(self):
        """Where the files of the closed financial years are: nothing reads them any more."""
        return [Path(years.place(self.b._top, x)) / FOLDER for x in self.b._known_years()[:-1]]

    def state(self):
        """What the screen Document 360 says without asking the shared folder."""
        return dict(on=self.now != 'off', now=self.now, made=self.made, removed=self.removed, at=self.at, due=sum(self._places.get(f'{i:02x}', (0,))[0] != self._last_state for i in range(PLACES)))

    def _rest(self, took):
        away = time.monotonic() - self._last > self.AWAY
        self._stop.wait(max(.01, min(1.0, took * (.3 if away else 1.5))))

    def _state(self):
        home = self.b._home
        s = datastore.sharing(home)
        v = s.info()['versions'] if s else {n: datastore.version(home, n) for n in ('pool', 'inputs')}
        return str(home), v.get('pool'), v.get('inputs')

    def _due(self, place, state):
        seen, when = self._places.get(place, (None, 0.0))
        return seen != state and (seen is None or seen[0] != state[0] or time.monotonic() - when >= self.EVERY)

    def _loop(self, stop):
        wait = 1.0
        while not stop.wait(wait):
            wait = 1.0
            try:
                if time.monotonic() - self._looked > self.LOOK:
                    self.look()  # also when the page asks for nothing, such as in a window in the background
                if stop.is_set() or not self.free():
                    self.now = 'waits' if not stop.is_set() else self.now
                    continue
                state = self._last_state = self._state()
                if not any(self._due(f'{i:02x}', state) for i in range(PLACES)):
                    self.now, wait = 'done', 3.0
                    if not self._swept:
                        self._swept = _remove([x for x in self.earlier() if x.is_dir()], free=self.free)[1]
                    continue
                if not self._round(state):
                    wait = 5.0  # another app has the rest, or the person is back
            except Exception:  # the folder is away, or a database is replaced: later again
                logging.info('Document 360 in advance: later again.', exc_info=True)
                self.now, wait = 'waits', 30.0

    def _round(self, state):
        """Go through the places that are due. Returns whether all of them are up to date now."""
        complete, count = True, 0
        with sides.whole():
            work = Work(self.b._home, f'{self.b._coord.pc} {self.b._coord.session}', self.free, self._rest, self._claims)
            steps = work.round(due=lambda place: self._due(place, state))
            while self.free():
                if not self._lock.acquire(blocking=False):  # a job has just taken the databases for itself: do not stand in its queue
                    self.now = 'waits'
                    break
                try:  # for one place at a time
                    step = next(steps, None)
                finally:
                    self._lock.release()
                if step is None:
                    break
                place, made, whole = step
                self.now, count, complete = 'works', count + 1, complete and whole
                if whole:
                    self._places[place] = state, time.monotonic()
                self.made, self.removed, work.removed = self.made + made, self.removed + work.removed, 0
                if made:
                    self.at = time.time()
                self._rest(.01)
        steps.close()
        if complete and count == PLACES:
            work.tidy(*work._stored)
        datastore.give_back()
        return complete and not any(self._due(f'{i:02x}', state) for i in range(PLACES))


# ---- what an administrator sees and does --------------------------------------------------------------------

def _indexes(root):
    with ThreadPoolExecutor(8) as pool:
        return [x for x in pool.map(lambda i: _read(root / 'index' / f'{i:02x}.json.gz'), range(PLACES)) if x]


def progress(home):
    """dict(on, open: tickets that are open, left: those left out as next month, ready: those with a file, bytes, uploads: those looked at with the uploads of now)."""
    active = on(home)
    found = _indexes(folder(home)) if base(home).is_dir() else []
    docs, by = {n: x[4] for i in found for n, x in i['docs'].items()}, {}
    for x in (x for i in found for x in i['docs'].values()):
        one = by.setdefault(x[5], [0, 0])
        one[0] += 1; one[1] += x[4]
    old = base(home) / str(BEFORE) / 'docs'
    with closing(offsets.connect(home)) as p, closing(e.db(home)) as c:
        ready(p, c)
        now = state_of(uploads_of(p, c))
        open_ = [n for some in wanted(p).values() for n in some]
        left = p.execute(f"SELECT count(*) FROM (SELECT substr(doc,-10) FROM main.item WHERE {OPEN} GROUP BY 1 HAVING min(coalesce(next_source,''))<>'')").fetchone()[0]
        last = linefiles.rows_of(p, f"SELECT active,actor,at FROM main.{TABLE} ORDER BY id DESC LIMIT 1", ())
    current = {n for i in found if i['uploads'] == now for n in i['docs']}
    return dict(on=active, left=left, open=len(open_), ready=sum(n in current for n in open_), files=len(docs), bytes=sum(docs.values()), by=[[s, *v] for s, v in sorted(by.items(), key=lambda x: (len(x[0]), x[0]))], move=len(_names(old)), folder=str(base(home)), last=list(last[0]) if last else None)


def size(home, earlier=()):
    """(files, bytes) of what is prepared, from the indexes. earlier: the folders of closed years."""
    files = total = 0
    for one in (base(home), *earlier):
        for shape in one.iterdir() if one.is_dir() else ():
            if shape.is_dir() and _names(shape / 'docs'):  # not an index whose files were moved
                for i in _indexes(shape):
                    files, total = files + len(i['docs']), total + sum(x[4] for x in i['docs'].values())
    return files, total


def clear(home, earlier=(), say=lambda text: None):
    """Remove everything that was prepared, also in the folders of closed years. Only while the option is off."""
    if on(home):
        raise ValueError('Switch the option off first, under Document 360. Then the prepared files can be removed.')
    return dict(removed=_remove([base(home), *earlier], say)[0])


def _remove(folders, say=lambda text: None, free=lambda: True):
    """Remove these folders, and what an app that was closed meanwhile left of them. Returns (files, whether it is finished)."""
    count, away = 0, []
    for one in folders:
        if one.is_dir():
            target = one.with_name(GONE + uuid.uuid4().hex[:8])
            try:  # out of the way at once
                one.rename(target)
            except OSError:  # somebody reads a file in it: then where it is
                target = one
            away.append(target)
        away += [x for x in one.parent.glob(GONE + '*') if x not in away]
    for one in away:
        places = [d for d in (*one.glob('*/docs/*/*'), *one.glob('*/docs/*'), *one.glob('docs/*')) if d.is_dir()]  # with the subnominals, without them, and one form alone
        for n, d in enumerate(places, 1):
            stopping.check()
            if not free():
                return count, False
            say(f'Removing the prepared files, folder {n} of {len(places)}')
            names = [x.path for x in os.scandir(d) if x.is_file()]
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(_unlink, names))
            count += len(names)
        shutil.rmtree(one, ignore_errors=True)
    return count, True


def _unlink(path, waits=()):
    """Delete a file, if it is there. waits: how long to wait before each further try while somebody has it open. What cannot be deleted stays."""
    for wait in (*waits, None):
        try:
            os.unlink(path)
            return
        except PermissionError:
            if wait is not None:
                time.sleep(wait)
        except OSError:
            return
