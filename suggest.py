"""Suggested matches for Manual Reco: groups of open lines of a subnominal that probably clear each other, each with its reason.

The reconciliation (offsets.py) takes a document when its Sale lines or its Refund lines net to zero. What it cannot take is looked for here,
within a tolerance the user enters, at most the one of the administrator:

    doc     all open lines of a document together: a Sale against a Refund, a line whose type is not known, or one type with a difference
    part    two lines of a document with the same amount and the opposite sign, or one line against all lines of the opposite sign
    linked  tickets of one reissue chain, together
    inv     lines of one invoice with different documents, together
    digit   two tickets with the opposite amount whose numbers differ by one digit or by two that changed places, or follow each other

They are asked in this order, and a line is in one suggestion only. Nothing is offset until somebody takes a suggestion: take() moves the lines
of each as a group of its own. What nets to 0.00 goes into one reconciliation; one with a difference gets its own, and the difference waits in
the manual reco impact pool like that of any manual reconciliation. Found keeps the list on this PC until the next search.
"""
import getpass
import json
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import closed
import datastore
import engine as e
import issue_work
import limits
import offsets
import operations
import sides

KINDS = {
    'doc': ('Whole document', 'All open lines of the document net, also a Sale with a Refund'),
    'part': ('Part of a document', 'Some lines of the document net, the others stay open'),
    'linked': ('Linked tickets', 'Tickets of one reissue chain net together'),
    'inv': ('Same invoice', 'Lines of one invoice with different documents net together'),
    'digit': ('Similar ticket number', 'The opposite amount, and a number that differs by one digit or two swapped ones'),
}
WHY = {
    'types': 'Sale against Refund', 'untyped': 'With a line whose type is not known', 'mixed': 'Sale or Refund with other lines', 'same': 'One type, with a difference', 'others': 'Among other lines',
    'pair': 'Same amount, opposite sign', 'one': 'One line against all of the opposite sign', 'linked': 'Linked by a reissue', 'inv': 'Same invoice',
    'digit': 'One digit differs', 'swap': 'Two digits changed places', 'next': 'The next ticket number',
}
HEAD = ('No.', 'Kind', 'Why', 'Document', 'Lines', 'Debit AED', 'Credit AED', 'Net AED', 'Months')
LINES = ('No.', 'Line ID', 'Period', 'Document', 'Sale / Refund', 'Branch', 'OF DOC', 'Invoice', 'Currency', 'Entered value', 'AED', 'Final remarks', 'Comment')
LONGEST = 200  # lines of an invoice or a chain that are looked at together
money = lambda fils: str(e.from_cents(int(fils)))


class Found:
    """The suggestions of the last search: a database in a folder of its own that goes with the next one."""

    def __init__(self):
        self.folder = datastore.own_folder('suggest')
        self.path = Path(self.folder.name) / 'suggest.sqlite'
        self.stats = {}
        with closing(self.open()) as k, k:
            k.executescript('CREATE TABLE grp(n INTEGER PRIMARY KEY,kind TEXT,why TEXT,doc TEXT,lines INTEGER,up INTEGER,down INTEGER,net INTEGER,first TEXT,last TEXT,done INTEGER DEFAULT 0);'
                            'CREATE TABLE line(n INTEGER,id INTEGER,token TEXT)')

    def open(self):
        k = datastore.scratch(self.path)
        k.execute('PRAGMA journal_mode=OFF')
        k.execute('PRAGMA synchronous=OFF')
        return k

    def close(self):
        self.folder.cleanup()


# ---- looking for them ---------------------------------------------------------------------------------

def _drop(c, *names):
    for name in names:
        c.execute(f'DROP TABLE IF EXISTS temp.{name}')


def _add(c, kind, sql, args=()):
    """Put suggestions into temp.sug. sql gives (group, id, why, how it is called), the lines of a group together."""
    c.execute('CREATE TEMP TABLE sug_now AS ' + sql, args)
    first = c.execute('SELECT coalesce(max(n),0) FROM temp.sug').fetchone()[0]
    c.execute('INSERT OR IGNORE INTO temp.sug(id,n,kind,why,doc) SELECT id,?+dense_rank() OVER (ORDER BY g),?,why,doc FROM temp.sug_now', (first, kind))
    _drop(c, 'sug_now')


def _documents(c, tol):
    """What is left of each document when its types that net to 0.00 by themselves are out: the reconciliation takes these."""
    c.execute('CREATE TEMP TABLE sug_out AS SELECT key,kind FROM temp.sug_line WHERE kind<>\'\' GROUP BY key,kind HAVING sum(v)=0 AND min(v)<0 AND max(v)>0')
    c.execute('DELETE FROM temp.sug_line WHERE (key,kind) IN (SELECT key,kind FROM temp.sug_out)')
    _drop(c, 'sug_out')
    why = "CASE WHEN max(kind='Sale') AND max(kind='Refund') THEN 'types' WHEN max(kind='') THEN 'untyped' WHEN max(kind='Other') AND max(kind IN ('Sale','Refund')) THEN 'mixed' WHEN max(kind='Other') THEN 'others' ELSE 'same' END"
    c.execute(f'CREATE TEMP TABLE sug_key AS SELECT key,{why} AS why FROM temp.sug_line GROUP BY key HAVING min(v)<0 AND max(v)>0 AND abs(sum(v))<=?', (tol,))
    _add(c, 'doc', 'SELECT s.key AS g,s.id,k.why,s.key AS doc FROM temp.sug_key k JOIN temp.sug_line s ON s.key=k.key')
    _drop(c, 'sug_key')


FREE = 'NOT EXISTS(SELECT 1 FROM temp.sug x WHERE x.id=s.id)'


def _parts(c, tol):
    # The first +100 with the first -100 of the document, the second with the second …
    c.execute(f'CREATE TEMP TABLE sug_rank AS SELECT s.id,s.key,s.v,row_number() OVER (PARTITION BY s.key,s.v ORDER BY s.id) AS k FROM temp.sug_line s WHERE {FREE}')
    c.execute('CREATE INDEX temp.sug_rank_at ON sug_rank(key,v,k)')
    c.execute('CREATE TEMP TABLE sug_pair AS SELECT a.id AS a,b.id AS b,a.key AS doc FROM temp.sug_rank a JOIN temp.sug_rank b ON b.key=a.key AND b.v=-a.v AND b.k=a.k WHERE a.v>0')
    _add(c, 'part', "SELECT a AS g,a AS id,'pair' AS why,doc FROM temp.sug_pair UNION ALL SELECT a,b,'pair',doc FROM temp.sug_pair")
    _drop(c, 'sug_rank', 'sug_pair')
    # One line against all those of the opposite sign, where the document has other lines as well.
    c.execute(f'CREATE TEMP TABLE sug_side AS SELECT s.key,sign(s.v) AS way,sum(s.v) AS v,count(*) AS n FROM temp.sug_line s WHERE {FREE} AND s.v<>0 GROUP BY s.key,sign(s.v)')
    c.execute('CREATE INDEX temp.sug_side_at ON sug_side(key)')
    c.execute(f"""CREATE TEMP TABLE sug_one AS SELECT key,id,way FROM (SELECT s.key,s.id,sign(s.v) AS way,row_number() OVER (PARTITION BY s.key ORDER BY abs(s.v+o.v),abs(s.v) DESC,s.id) AS k
        FROM temp.sug_line s JOIN temp.sug_side o ON o.key=s.key AND o.way=-sign(s.v) WHERE s.v<>0 AND abs(s.v+o.v)<=? AND {FREE}) WHERE k=1""", (tol,))
    _add(c, 'part', f"SELECT o.key AS g,s.id,'one' AS why,o.key AS doc FROM temp.sug_one o JOIN temp.sug_line s ON s.key=o.key AND (s.id=o.id OR sign(s.v)=-o.way) WHERE {FREE}")
    _drop(c, 'sug_side', 'sug_one')


def _grouped(c, kind, tol):
    """The free lines of temp.sug_by(id,by,doc) that net within the tolerance, by what they have in common and with different documents."""
    c.execute(f'DELETE FROM temp.sug_by WHERE id IN (SELECT id FROM temp.sug)')
    c.execute(f'CREATE TEMP TABLE sug_key AS SELECT b.by FROM temp.sug_by b JOIN temp.sug_all s ON s.id=b.id GROUP BY b.by HAVING min(s.v)<0 AND max(s.v)>0 AND abs(sum(s.v))<=? AND count(DISTINCT b.doc)>1 AND count(*)<=?', (tol, LONGEST))
    _add(c, kind, f"SELECT k.by AS g,b.id,'{kind}' AS why,k.by AS doc FROM temp.sug_key k JOIN temp.sug_by b ON b.by=k.by")
    _drop(c, 'sug_key', 'sug_by')


def _digits(c):
    """Whole tickets with the opposite amount and nearly the same number."""
    c.execute(f"CREATE TEMP TABLE sug_net AS SELECT s.key,sum(s.v) AS v FROM temp.sug_line s WHERE {FREE} AND length(s.key)=10 AND s.key NOT GLOB '*[^0-9]*' GROUP BY s.key HAVING sum(s.v)<>0")
    both, plus, minus, pairs, used = {}, {}, {}, [], set()
    for doc, v in c.execute('SELECT key,v FROM temp.sug_net WHERE abs(v) IN (SELECT abs(v) FROM temp.sug_net GROUP BY abs(v) HAVING min(v)<0 AND max(v)>0) ORDER BY key'):
        both.setdefault(abs(v), ([], []))[v < 0].append(doc)
    for amount, (up, down) in both.items():
        minus, plus = set(down), {}
        for doc in down:
            for i in range(10):
                plus.setdefault(doc[:i] + '*' + doc[i + 1:], []).append(doc)
        for doc in up:
            n, found = int(doc), {}
            for other in (f'{n + 1:010d}', f'{n - 1:010d}'):
                if other in minus:
                    found[other] = 'next'
            for i in range(10):
                for other in plus.get(doc[:i] + '*' + doc[i + 1:], ()):
                    found.setdefault(other, 'digit')
            for i in range(9):
                other = doc[:i] + doc[i + 1] + doc[i] + doc[i + 2:]
                if other in minus and other != doc:
                    found.setdefault(other, 'swap')
            found = {k: w for k, w in found.items() if k not in used}
            if len(found) == 1:  # with several there is no telling which
                (other, why), = found.items()
                pairs.append((doc, other, why))
                used |= {doc, other}
    c.execute('CREATE TEMP TABLE sug_near(a TEXT,b TEXT,why TEXT)')
    c.executemany('INSERT INTO temp.sug_near VALUES(?,?,?)', pairs)
    _add(c, 'digit', f"SELECT p.a AS g,s.id,p.why,p.a||' / '||p.b AS doc FROM temp.sug_near p JOIN temp.sug_line s ON s.key IN (p.a,p.b) WHERE {FREE}")
    _drop(c, 'sug_near', 'sug_net')


def find(home, sub, tolerance=None, kinds=None, allowed=None, say=lambda text: None):
    """Look for the matches. Returns Found; stats has the counts."""
    sub = e.normalize_sub(sub)
    if allowed is not None and sub not in allowed:
        raise ValueError('Subnominal is outside your assignments.')
    kinds = [k for k in KINDS if k in (kinds.split(',') if isinstance(kinds, str) and kinds else kinds or KINDS)]
    if not kinds:
        raise ValueError('Tick at least one kind of match.')
    found = Found()
    try:
        with closing(offsets.connect(home)) as c:
            c.execute('BEGIN')
            offsets.active(c, sub)
            sides.refuse(c, sub, 'reco')
            limit = operations.tolerance(c, tolerance, limits.highest(c, 'manual'))
            tol = int(limit * 100)
            say('Reading the open lines')
            offsets.scan(c, home, sub, 'document')
            c.execute('CREATE TEMP TABLE sug_line(id INTEGER PRIMARY KEY,key TEXT,kind TEXT,v INTEGER)')
            c.execute('INSERT INTO temp.sug_line SELECT id,key,kind,v FROM temp.scan')
            _drop(c, 'scan', 'kinds', 'ticket', 'named')
            c.execute(f"CREATE TEMP TABLE sug_all AS SELECT id,{e.cents('aed')} AS v FROM item WHERE sub=? AND state='open' AND branch<>'Exchange Impact' AND NOT {issue_work.kept(c)}", (sub,))
            c.execute('CREATE UNIQUE INDEX temp.sug_all_id ON sug_all(id)')
            c.execute('CREATE TEMP TABLE sug(id INTEGER PRIMARY KEY,n INTEGER,kind TEXT,why TEXT,doc TEXT)')
            total = c.execute('SELECT count(*),coalesce(sum(v),0) FROM temp.sug_all').fetchone()
            # Documents are always worked out, so that a line that belongs to one is not taken for something else.
            say('Whole documents')
            _documents(c, tol)
            _within(c)
            c.execute('CREATE INDEX temp.sug_line_key ON sug_line(key,v)')
            if 'part' in kinds:
                say('Parts of documents')
                _parts(c, tol)
            if 'linked' in kinds:
                say('Following the reissue links')
                offsets.scan(c, home, sub, 'original')
                c.execute(f"CREATE TEMP TABLE sug_by AS SELECT s.id,s.key AS by,{offsets.TEN.format('i.doc')} AS doc FROM temp.scan s JOIN item i ON i.id=s.id JOIN temp.sug_line l ON l.id=s.id")
                _drop(c, 'scan', 'kinds', 'ticket', 'named', 'roots')
                _grouped(c, 'linked', tol)
            if 'inv' in kinds:
                say('Lines of one invoice')
                c.execute(f"CREATE TEMP TABLE sug_by AS SELECT i.id,upper(trim(i.inv)) AS by,{offsets.TEN.format('i.doc')} AS doc FROM temp.sug_all s JOIN item i ON i.id=s.id WHERE trim(coalesce(i.inv,''))<>'' AND (i.doc='' OR EXISTS(SELECT 1 FROM temp.sug_line l WHERE l.id=i.id))")
                _grouped(c, 'inv', tol)
            if 'digit' in kinds:
                say('Similar ticket numbers')
                _digits(c)
            if 'doc' not in kinds:
                c.execute("DELETE FROM temp.sug WHERE kind='doc'")
            _within(c)
            _keep(c, found)
            c.rollback()
        with closing(found.open()) as k:
            by = {r[0]: r[1:] for r in k.execute('SELECT kind,count(*),sum(lines),sum(net),sum(net<>0) FROM grp GROUP BY kind')}
        found.stats = dict(sub=sub, limit=str(limit), kinds=[[x, KINDS[x][0], KINDS[x][1], *(lambda r: (r[0], r[1], money(r[2]), r[3]))(by.get(x, (0, 0, 0, 0)))] for x in kinds],
                           total=sum(r[0] for r in by.values()), lines=sum(r[1] for r in by.values()), open=[total[0], money(total[1])], asked=kinds)
    except BaseException:
        found.close()
        raise
    return found


def _within(c):
    """Take out what differs by more than its number of lines allows (limits.py)."""
    if limits.steps(c, 'manual'):
        by = 'CASE ' + ' '.join(f'WHEN count(*)>={n} THEN {int(v * 100)}' for n, v in reversed(limits.steps(c, 'manual'))) + f" ELSE {int(limits.base(c, 'manual') * 100)} END"
        c.execute(f'DELETE FROM temp.sug WHERE n IN (SELECT s.n FROM temp.sug s JOIN temp.sug_all a USING(id) GROUP BY s.n HAVING abs(sum(a.v))>{by})')


def _keep(c, found):
    order = 'CASE s.kind ' + ' '.join(f"WHEN '{k}' THEN {n}" for n, k in enumerate(KINDS)) + ' END'
    c.execute(f"""CREATE TEMP TABLE sug_group AS SELECT row_number() OVER (ORDER BY {order},s.net<>0,s.up DESC,s.n) AS no,s.* FROM (SELECT g.n,g.kind,max(g.why) AS why,max(g.doc) AS doc,count(*) AS lines,sum(max(a.v,0)) AS up,sum(min(a.v,0)) AS down,sum(a.v) AS net,
        min(i.period) AS first,max(i.period) AS last FROM temp.sug g JOIN temp.sug_all a ON a.id=g.id JOIN item i ON i.id=g.id GROUP BY g.n) s WHERE s.up>0 AND s.down<0""")
    c.execute('CREATE INDEX temp.sug_group_n ON sug_group(n)')
    with closing(found.open()) as k, k:
        rows = c.execute('SELECT no,kind,why,doc,lines,up,down,net,first,last FROM temp.sug_group ORDER BY no')
        while some := rows.fetchmany(20000):
            k.executemany('INSERT INTO grp(n,kind,why,doc,lines,up,down,net,first,last) VALUES(?,?,?,?,?,?,?,?,?,?)', map(tuple, some))
        rows = c.execute('SELECT g.no,s.id,i.row_token FROM temp.sug s JOIN temp.sug_group g ON g.n=s.n JOIN item i ON i.id=s.id ORDER BY g.no,s.id')
        while some := rows.fetchmany(20000):
            k.executemany('INSERT INTO line VALUES(?,?,?)', map(tuple, some))
        k.execute('CREATE INDEX line_n ON line(n)')


# ---- showing them ---------------------------------------------------------------------------------------

def _where(q):
    """The filter of the list: kind, why, a part of the document, only what nets to 0.00."""
    sql, args = ' WHERE done=0', []
    if q.get('kind'):
        if q['kind'] not in KINDS:
            raise ValueError('Choose one of the listed kinds.')
        sql += ' AND kind=?'; args.append(q['kind'])
    if str(q.get('doc') or '').strip():
        sql += ' AND instr(upper(doc),upper(?))>0'; args.append(str(q['doc']).strip()[:100])
    if q.get('exact') == '1':
        sql += ' AND net=0'
    return sql, args


def _row(r):
    return [r['n'], KINDS[r['kind']][0], WHY[r['why']], r['doc'], r['lines'], money(r['up']), money(r['down']), money(r['net']), r['first'] if r['first'] == r['last'] else f"{r['first']} to {r['last']}"]


def page(found, q):
    at, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    where, args = _where(q)
    with closing(found.open()) as k:
        k.row_factory = datastore.sqlite3.Row
        total, lines, net, off = k.execute(f'SELECT count(*),coalesce(sum(lines),0),coalesce(sum(net),0),coalesce(sum(net<>0),0) FROM grp{where}', args).fetchone()
        at = min(at, max(0, (total - 1) // size))
        rows = [_row(r) for r in k.execute(f'SELECT * FROM grp{where} ORDER BY n LIMIT ? OFFSET ?', (*args, size, at * size))]
    return dict(found.stats, headers=HEAD, rows=rows, page=at, shown=total, shown_lines=lines, shown_net=money(net), shown_off=off)


def _lines(c, ids):
    found = {r['id']: r for r in c.execute('SELECT id,line_uid,period,doc,tag,branch,ofdoc,inv,ccy,fc,aed,remarks,comment,row_token,state FROM item WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(ids),))}
    return found


def lines(home, found, n):
    """The lines of one suggestion."""
    with closing(found.open()) as k:
        ids = [r[0] for r in k.execute('SELECT id FROM line WHERE n=? ORDER BY id', (int(n),))]
    if not ids:
        raise ValueError('This suggestion is gone. Look for matches again.')
    with closing(offsets.connect(home)) as c:
        have = _lines(c, ids)
    return dict(headers=LINES[1:], rows=[[have[i][k] for k in ('line_uid', 'period', 'doc', 'tag', 'branch', 'ofdoc', 'inv', 'ccy', 'fc', 'aed', 'remarks', 'comment')] for i in ids if i in have])


def export(home, found, q, dest):
    """The suggestions of the list, and their lines, as an Excel file."""
    import report_style
    where, args = _where(q)
    s = found.stats
    with closing(offsets.connect(home)) as c, closing(found.open()) as k, report_style.Book(dest, 'Suggested matches', [('Subnominal', s['sub']), ('Tolerance AED', Decimal(s['limit'])), ('State', 'Suggestions: nothing is offset')]) as b:
        k.row_factory = datastore.sqlite3.Row
        b.sheet('Suggestions', HEAD, ([*r[:5], *map(Decimal, r[5:8]), r[8]] for r in map(_row, k.execute(f'SELECT * FROM grp{where} ORDER BY n', args).fetchall())), (5, 6, 7))

        def rows():
            all_ = k.execute(f'SELECT l.n,l.id FROM line l JOIN grp USING(n){where} ORDER BY l.n,l.id', args)
            while some := all_.fetchmany(5000):
                have = _lines(c, [r[1] for r in some])
                for n, i in some:
                    if r := have.get(i):
                        yield [n, r['line_uid'], r['period'], r['doc'], r['tag'], r['branch'], r['ofdoc'], r['inv'], r['ccy'], None if r['fc'] in (None, '') else Decimal(r['fc']), Decimal(r['aed']), r['remarks'], r['comment']]
        b.sheet('Lines', LINES, rows(), (9, 10))
    return Path(dest).name


# ---- taking them -----------------------------------------------------------------------------------------

def take(home, found, q, reason, actor=None, allowed=None):
    """Offset the ticked suggestions (ns), or with every='1' all of the list as it is filtered. Those with a line that changed since are left.
    Returns dict(done, lines, left, code, exact, codes, waiting: the differences that wait)."""
    from intake import reason_text
    reason, s = reason_text(reason), found.stats
    sub, limit = s['sub'], Decimal(s['limit'])
    if allowed is not None and sub not in allowed:
        raise ValueError('Subnominal is outside your assignments.')
    with closing(found.open()) as k:
        if q.get('every') == '1':
            where, args = _where(q)
        else:
            ns = [int(n) for n in (q.get('ns').split(',') if isinstance(q.get('ns'), str) else q.get('ns') or []) if str(n).strip()]
            if not ns:
                raise ValueError('Tick at least one suggestion.')
            where, args = ' WHERE done=0 AND n IN (SELECT value FROM json_each(?))', [json.dumps(ns)]
        groups = [tuple(r) for r in k.execute(f'SELECT n,kind,why,doc,net FROM grp{where} ORDER BY n', args)]
        if not groups:
            raise ValueError('These suggestions are gone. Look for matches again.')
        members = {}
        for n, i, token in k.execute(f'SELECT l.n,l.id,l.token FROM line l JOIN grp USING(n){where} ORDER BY l.n,l.id', args):
            members.setdefault(n, []).append((i, token))
    done, left, moved, exact, codes, waits = [], 0, 0, '', [], e.ZERO
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        period = offsets.active(c, sub)
        sides.refuse(c, sub, 'reco')
        if limit > limits.highest(c, 'manual'):
            raise ValueError('The largest tolerance was lowered since. Look for matches again.')
        busy = {r[0] for r in c.execute(f"SELECT id FROM item WHERE sub=? AND state='open' AND {issue_work.kept(c)}", (sub,))}
        for at in range(0, len(groups), 500):
            some = groups[at:at + 500]
            have = _lines(c, [i for g in some for i, _ in members[g[0]]])
            for n, kind, why, doc, _ in some:
                rows = [have.get(i) for i, _ in members[n]]
                if any(r is None or r['state'] != 'open' or r['row_token'] != token or r['id'] in busy for r, (_, token) in zip(rows, members[n])):
                    left += 1
                    continue
                net = offsets.eligible(rows, min(limit, limits.most(c, 'manual', len(rows))))
                if net is None:
                    left += 1
                    continue
                told = f'{reason} ({KINDS[kind][0]}: {WHY[why]})'[:500]
                if net:
                    code = offsets.next_code(c)
                    offsets.move(c, sub, doc, rows, net, limit, 'exchange', told, False, period, code)
                    offsets.post_batch(c, code, sub, period, 'exchange', net, line=False, note='Exchange Impact waits in the manual reco impact pool')
                    c.execute('INSERT INTO manual_impact(code,sub,period,amount,tolerance,lines,actor,reason) VALUES(?,?,?,?,?,?,?,?)', (code, sub, period, str(net), str(limit), len(rows), getpass.getuser(), told))
                    codes.append(code)
                    waits += net
                else:
                    exact = exact or offsets.next_code(c)
                    offsets.move(c, sub, doc, rows, net, limit, 'exchange', told, False, period, exact)
                done.append(n)
                moved += len(rows)
        if exact:
            offsets.post_batch(c, exact, sub, period, 'exchange', e.ZERO, line=False)
        closed.sweep(c, home)
    with closing(found.open()) as k, k:
        k.executemany('UPDATE grp SET done=1 WHERE n=?', [(n,) for n in done])
    return dict(sub=sub, done=len(done), lines=moved, left=left, exact=exact, exact_count=len(done) - len(codes), codes=codes[:20], differences=len(codes), waiting=str(waits))
