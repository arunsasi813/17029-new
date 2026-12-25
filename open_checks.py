"""Two checks of the open pool: tickets open in more than one subnominal, and conjunction tickets.

Both read only the open and pending lines, for all subnominals together. A ticket is taken with its
original and reissued tickets, as the reissue register links them. A conjunction ticket is the one
with the next number: when both are open and one offsets the other, they share one exception.
Reconciliation offers such pairs of one subnominal as proposals (offsets.generate, basis
'conjunction'); lines of different subnominals cannot be offset here, they need a transfer in OF.
"""
from collections import Counter
from contextlib import closing
from pathlib import Path

import archive
import engine as e
import linefiles
import offsets
import report_style
import tickets
import sides

INTER = ('Ticket', 'Subnominals', 'Lines', 'AED by subnominal', 'Net AED', 'Result')
PAIRS = ('Ticket', 'Next ticket', 'Subnominal', 'Lines', 'Ticket AED', 'Next ticket AED', 'Net AED', 'Currency', 'Ticket FC', 'Next ticket FC', 'Net FC', 'Result')
LINES = ('Check', 'Ticket', 'Subnominal', 'Line ID', 'Accounting period', 'Document', 'Sale / Refund', 'Branch', 'Invoice', 'Currency', 'Entered value', 'Accounted AED', 'State', 'Comment', 'Final remarks')
NETS = 'Nets to zero'
NEAR = 100  # fils
STATE = "item.state IN ('open','pending')"
OPEN = STATE + " AND trim(item.doc)<>'' AND item.branch<>'Exchange Impact'"
CCY, FC = "upper(trim(coalesce(item.ccy,'')))", f"CASE WHEN count(nullif(item.fc,''))=count(*) THEN sum({e.cents('item.fc')}) END"  # FC in fils, not known when a line has none
MIXED = {True: ', type of a line not known', False: ', a Sale with a Refund'}  # Reconciliation proposes neither


def _money(n):
    return e.from_cents(n)


def _open(c, lines):
    """Give lines.db the tickets with open lines: open(k,sub), k the number its digits make with a 1 before them. A few lines too many, those
    of an Exchange Impact, are told apart where the lines are read. Returns {k: [documents]} of tickets that are not written the usual way,
    and [(document, subnominal)] of what is not a ticket."""
    db = lines.db
    db.execute('CREATE TABLE open(k BIGINT,sub VARCHAR)')
    odd, other, rest = {}, [], 0
    for (sub,) in c.execute('SELECT DISTINCT sub FROM item WHERE 1=1' + sides.only(c)).fetchall():
        texts, filled, text = c.execute(f"SELECT count(doc),count(nullif(doc,'')),group_concat(doc,char(10)) FROM item WHERE sub=? AND {STATE}", (sub,)).fetchone()  # from an index alone
        found = lines.listed('d', [text])
        if found:
            rest += filled - db.execute(f"INSERT INTO open SELECT CAST('1'||replace(d,'-','') AS BIGINT),? FROM {found} WHERE regexp_full_match(d,'([0-9]{{3}}-?)?[0-9]{{10}}')", [sub]).fetchone()[0]
            rest += text.count('\n') + 1 - texts  # a line break inside a document
    if rest:  # documents of another kind
        usual = "(length(doc) IN (10,13) AND doc NOT GLOB '*[^0-9]*' OR length(doc)=14 AND doc GLOB '[0-9][0-9][0-9]-*' AND substr(doc,5) NOT GLOB '*[^0-9]*')"
        for doc, sub in c.execute(f"SELECT DISTINCT doc,sub FROM item WHERE {STATE} AND doc<>'' AND NOT {usual}{sides.only(c)}"):
            if t := tickets.ticket(doc):
                odd.setdefault(int('1' + t), []).append((doc, sub))
            else:
                other.append((doc, sub))
        if odd:
            (k, ks), (s, subs) = linefiles.many((k for k, found in odd.items() for _ in found), 'BIGINT'), linefiles.many(sub for found in odd.values() for _, sub in found)
            db.execute(f'INSERT INTO open SELECT {k},{s}', [ks, subs])
    return {k: sorted({doc for doc, _ in found}) for k, found in odd.items()}, other


def _written(k, odd):
    """Every way the ticket k can be written in the pool."""
    t = str(k)[1:]
    return [t] + ([t[:3] + '-' + t[3:]] if len(t) == 13 else []) + odd.get(k, [])


def _keep(c, sql, args):
    """temp.check_found: what a check found, in the order it is shown; net: AED in fils, note: why reconciliation does not take it."""
    c.execute('DROP TABLE IF EXISTS temp.check_found')
    c.execute('CREATE TEMP TABLE check_found AS ' + sql, args)


def _result(net):
    return NETS if not net else f'Within AED {NEAR / 100:.2f}' if abs(net) <= NEAR else ''


def inter(home, c, sub=''):
    """Each ticket family that is open in more than one subnominal; those that net to zero come first."""
    for name in ('check_key', 'check_sub'):
        c.execute(f'DROP TABLE IF EXISTS temp.{name}')
    c.execute('CREATE TEMP TABLE check_key(doc TEXT PRIMARY KEY,key TEXT NOT NULL) WITHOUT ROWID')  # the documents of such a family, by what they have in common
    with linefiles.Lines(home, pool=c) as lines:
        odd, other = _open(c, lines)
        lines.db.execute('CREATE TEMP TABLE asked AS SELECT DISTINCT k FROM open')
        tickets.climb(lines, either=True)
        # The first ticket of its chain, or its ten digits.
        lines.db.execute(f'CREATE TEMP TABLE keyed AS SELECT DISTINCT open.k,coalesce(top.t,{tickets.TEN}+open.k%{tickets.TEN}) AS key,open.sub FROM open LEFT JOIN top ON top.k=open.k')
        found = lines.db.execute('SELECT DISTINCT k,key FROM keyed WHERE key IN (SELECT key FROM keyed GROUP BY key HAVING count(DISTINCT sub)>1) ORDER BY k')
        while batch := found.fetchmany(20000):
            c.executemany('INSERT INTO temp.check_key VALUES(?,?)', ((doc, str(key)[1:]) for k, key in batch for doc in _written(k, odd)))
    many = Counter(doc for doc, _ in set(other))
    c.executemany('INSERT INTO temp.check_key VALUES(?,?)', ((doc, doc) for doc, n in many.items() if n > 1))
    c.execute('CREATE TEMP TABLE check_sub(key TEXT,sub TEXT,n INTEGER,v INTEGER,PRIMARY KEY(key,sub)) WITHOUT ROWID')
    c.execute(f"INSERT INTO temp.check_sub SELECT k.key,item.sub,count(*),sum({e.cents('item.aed')}) FROM temp.check_key k CROSS JOIN item ON item.doc=k.doc WHERE +{OPEN}{sides.only(c, 'item.sub')} GROUP BY 1,2")
    _keep(c, "SELECT key,sum(n) AS n,sum(v) AS net,'' AS note FROM temp.check_sub GROUP BY key HAVING count(*)>1 AND (:sub='' OR max(sub=:sub)) ORDER BY abs(sum(v)),key", dict(sub=sub))


def _inter_row(c, r):
    by = c.execute('SELECT sub,v FROM temp.check_sub WHERE key=? ORDER BY sub', (r['key'],)).fetchall()
    return [r['key'], ', '.join(s for s, _ in by), r['n'], '; '.join(f'{s} {_money(v):,.2f}' for s, v in by), str(_money(r['net'])), _result(r['net']) or 'Open balance']


def _inter_docs(c, r):
    return [d for (d,) in c.execute('SELECT doc FROM temp.check_key WHERE key=? ORDER BY 1', (r['key'],))]


def number(doc):
    """The ticket number without its airline code, or None."""
    t = tickets.ticket(doc)
    return int(t[-10:]) if t else None


def follows(a, b):
    """Whether b is the ticket after a, with the same airline code where both have one."""
    a, b = tickets.ticket(a), tickets.ticket(b)
    return bool(a and b) and int(b[-10:]) == int(a[-10:]) + 1 and (len(a) == 10 or len(b) == 10 or a[:3] == b[:3])


def conjunction(home, c, sub=''):
    """Each pair of consecutive open tickets whose amounts have opposite signs, of one subnominal when both have lines in one."""
    for name in ('check_ticket', 'check_sum', 'check_kind'):
        c.execute(f'DROP TABLE IF EXISTS temp.{name}')
    c.execute('CREATE TEMP TABLE check_ticket(k INTEGER,doc TEXT PRIMARY KEY)')  # the open tickets with an open one beside them
    with linefiles.Lines(home, pool=c) as lines:
        odd, _ = _open(c, lines)
        lines.db.execute(f'CREATE TEMP TABLE single AS SELECT DISTINCT k,k%{tickets.TEN} AS n,k//{tickets.TEN} AS code FROM open')
        found = lines.db.execute('SELECT DISTINCT unnest([a.k,b.k]) FROM single a JOIN single b ON b.n=a.n+1 AND (a.code=b.code OR a.code=1 OR b.code=1) ORDER BY 1')
        while batch := found.fetchmany(20000):
            c.executemany('INSERT INTO temp.check_ticket VALUES(?,?)', ((k, doc) for (k,) in batch for doc in _written(k, odd)))
    # Their open and pending lines by document and subnominal: how many, their AED in fils, and which types are among them.
    theirs = 'temp.check_ticket t CROSS JOIN item ON item.doc=t.doc'
    c.execute('CREATE TEMP TABLE check_kind(tag TEXT,branch TEXT,kind TEXT)')
    c.executemany('INSERT INTO temp.check_kind VALUES(?,?,?)', [(r['tag'], r['branch'], offsets.category(r)) for r in c.execute(f'SELECT DISTINCT tag,branch FROM {theirs} WHERE +{OPEN}{sides.only(c, "item.sub")}')])
    c.execute(f"""CREATE TEMP TABLE check_sum AS SELECT item.doc AS doc,item.sub AS sub,count(*) AS n,sum({e.cents('aed')}) AS v,max(k.kind='') AS unknown,max(k.kind='Sale') AS sale,max(k.kind='Refund') AS refund,
        CASE WHEN min({CCY})=max({CCY}) THEN min({CCY}) END AS ccy,{FC} AS fc
        FROM {theirs} JOIN temp.check_kind k ON k.tag IS item.tag AND k.branch IS item.branch WHERE +{OPEN}{sides.only(c, 'item.sub')} GROUP BY item.doc,item.sub""")
    c.execute(f'CREATE INDEX temp.check_number ON check_ticket(k%{tickets.TEN})')
    c.execute('CREATE INDEX temp.check_lines ON check_sum(doc,sub)')
    code = lambda t: f'{t}.k/{tickets.TEN}'  # 1 without an airline code
    _keep(c, f"""WITH pair AS MATERIALIZED (SELECT a.doc AS a,b.doc AS b,EXISTS(SELECT 1 FROM temp.check_sum x JOIN temp.check_sum y ON y.doc=b.doc AND y.sub=x.sub WHERE x.doc=a.doc) AS same
        FROM temp.check_ticket a CROSS JOIN temp.check_ticket b ON b.k%{tickets.TEN}=a.k%{tickets.TEN}+1 AND ({code('a')}={code('b')} OR {code('a')}=1 OR {code('b')}=1))
        SELECT p.a,p.b,x.sub AS sa,y.sub AS sb,x.n+y.n AS n,x.v AS va,y.v AS vb,x.v+y.v AS net,x.ccy AS ca,y.ccy AS cb,x.fc AS fa,y.fc AS fb,
          CASE WHEN x.sub<>y.sub THEN ', different subnominals' WHEN x.unknown OR y.unknown THEN {MIXED[True]!r} WHEN (x.sale OR y.sale) AND (x.refund OR y.refund) THEN {MIXED[False]!r} ELSE '' END AS note
        FROM pair p CROSS JOIN temp.check_sum x ON x.doc=p.a CROSS JOIN temp.check_sum y ON y.doc=p.b AND (y.sub=x.sub OR NOT p.same)
        WHERE (x.v<0 AND y.v>0 OR x.v>0 AND y.v<0) AND :sub IN ('',x.sub,y.sub) ORDER BY abs(x.v+y.v),p.a,p.b,x.sub,y.sub""", dict(sub=sub))


def in_fc(by):
    """FC by currency, in fils, as text: each amount with its currency."""
    return ' + '.join(f'{ccy} {_money(v):,.2f}'.strip() for ccy, v in by if v is not None)


def _pair_fc(c, r):
    """The currency of a pair and the FC of its tickets and of both: of one currency as amounts, else each with its currency and nothing for both."""
    plain = lambda v: '' if v is None else str(_money(v))
    if r['ca'] is not None and r['ca'] == r['cb']:
        return [r['ca'], plain(r['fa']), plain(r['fb']), '' if None in (r['fa'], r['fb']) else plain(r['fa'] + r['fb'])]
    both = [[(ccy, fc)] if ccy is not None else [tuple(x) for x in c.execute(f'SELECT {CCY},{FC} FROM item WHERE doc=? AND sub=? AND +{OPEN} GROUP BY 1 ORDER BY 1', (doc, sub))]
            for ccy, fc, doc, sub in ((r['ca'], r['fa'], r['a'], r['sa']), (r['cb'], r['fb'], r['b'], r['sb']))]
    return [', '.join(sorted({ccy for by in both for ccy, _ in by if ccy})), *map(in_fc, both), '']


def _pair_row(c, r):
    return [r['a'], r['b'], r['sa'] if r['sa'] == r['sb'] else f"{r['sa']} and {r['sb']}", r['n'], *(str(_money(r[k])) for k in ('va', 'vb', 'net')), *_pair_fc(c, r), (_result(r['net']) or 'Partly offsets') + r['note']]


# Title, headings, what fills temp.check_found, a row of it, the documents of a row, the columns with amounts.
CHECKS = {'inter': ('Open in more than one subnominal', INTER, inter, _inter_row, _inter_docs, (4,)),
          'conjunction': ('Conjunction tickets', PAIRS, conjunction, _pair_row, lambda c, r: [r['a'], r['b']], (4, 5, 6, 8, 9, 10))}


def run(home, kind, sub='', page=0, size=25):
    if kind not in CHECKS:
        raise ValueError('Choose a listed check.')
    page, size = offsets.paging(page, size)
    sub = e.normalize_sub(sub) if sub.strip() else ''
    _, head, find, row, _, _ = CHECKS[kind]
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        find(home, c, sub)
        total, nets, ready = c.execute("SELECT count(*),coalesce(sum(net=0),0),coalesce(sum(abs(net)<=? AND note=''),0) FROM temp.check_found", (NEAR,)).fetchone()
        page = min(page, max(0, (total - 1) // size))
        rows = [row(c, r) for r in c.execute('SELECT * FROM temp.check_found ORDER BY rowid LIMIT ? OFFSET ?', (size, page * size)).fetchall()]
        note = archive.note(c, 'Reissue') if kind == 'inter' else ''
    return dict(headers=head, rows=rows, total=total, page=page, nets=nets, ready=ready, note=note)


def export(home, sub, dest, kinds=tuple(CHECKS)):
    """The checks, both of them or those of kinds, with their lines, one colour per ticket."""
    sub = e.normalize_sub(sub) if sub.strip() else ''
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        with report_style.Book(dest, 'Open Pool Checks', [('Subnominal', sub or 'All subnominals')]) as b:
            for kind in kinds:
                title, head, find, row, docs, money = CHECKS[kind]
                find(home, c, sub)
                found = lambda: c.execute('SELECT * FROM temp.check_found ORDER BY rowid')
                b.sheet(title, head, (row(c, r) for r in found()), money)

                def lines(docs=docs, title=title):
                    for r in found():
                        names = docs(c, r)
                        for x in c.execute(f"SELECT sub,line_uid,period,doc,tag,branch,inv,ccy,fc,aed,state,comment,remarks FROM item WHERE state IN ('open','pending') {sides.only(c)} AND doc IN ({','.join('?' * len(names))}) ORDER BY sub,period,id", names):
                            yield (title, r[0], *x)
                b.sheet('Lines - ' + ('subnominals' if kind == 'inter' else 'conjunction'), LINES, lines(), (10, 11))
    return Path(dest).name
