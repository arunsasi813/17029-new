"""Two checks of the open pool: tickets open in more than one subnominal, and conjunction tickets.

Both read only the open and pending lines, for all subnominals together. A ticket is taken with its
original and reissued tickets, as the reissue register links them. A conjunction ticket is the one
with the next number: when both are open and one offsets the other, they share one exception.
Reconciliation offers such pairs of one subnominal as proposals (offsets.generate, basis
'conjunction'); lines of different subnominals cannot be offset here, they need a transfer in OF.
"""
from contextlib import closing
from pathlib import Path

import engine as e
import offsets
import report_style
import tickets

INTER = ('Ticket', 'Subnominals', 'Lines', 'AED by subnominal', 'Net AED', 'Result')
PAIRS = ('Ticket', 'Next ticket', 'Subnominal', 'Lines', 'Ticket AED', 'Next ticket AED', 'Net AED', 'Result')
LINES = ('Check', 'Ticket', 'Subnominal', 'Line ID', 'Accounting period', 'Document', 'Sale / Refund', 'Branch', 'Invoice', 'Accounted AED', 'State', 'Comment', 'Remarks')
NETS = 'Nets to zero'
NEAR = 100  # fils
OPEN = "item.state IN ('open','pending') AND trim(item.doc)<>'' AND item.branch<>'Exchange Impact'"
MIXED = {True: ', type of a line not known', False: ', a Sale with a Refund'}  # Reconciliation proposes neither


def _money(n):
    return e.from_cents(n)


def _sums(c):
    """temp.check_sum: the open and pending lines of each document and subnominal: how many, their AED in fils, and which types are among them."""
    for name in ('check_sum', 'check_kind'):
        c.execute(f'DROP TABLE IF EXISTS temp.{name}')
    c.execute('CREATE TEMP TABLE check_kind(tag TEXT,branch TEXT,kind TEXT)')
    c.executemany('INSERT INTO temp.check_kind VALUES(?,?,?)', [(r['tag'], r['branch'], offsets.category(r)) for r in c.execute(f'SELECT DISTINCT tag,branch FROM item WHERE {OPEN}')])
    c.execute(f"""CREATE TEMP TABLE check_sum AS SELECT item.doc AS doc,item.sub AS sub,count(*) AS n,sum({e.cents('aed')}) AS v,max(k.kind='') AS unknown,max(k.kind='Sale') AS sale,max(k.kind='Refund') AS refund
        FROM item JOIN temp.check_kind k ON k.tag IS item.tag AND k.branch IS item.branch WHERE {OPEN} GROUP BY item.doc,item.sub""")


def _keep(c, sql, args):
    """temp.check_found: what a check found, in the order it is shown; net: AED in fils, note: why reconciliation does not take it."""
    c.execute('DROP TABLE IF EXISTS temp.check_found')
    c.execute('CREATE TEMP TABLE check_found AS ' + sql, args)


def _result(net):
    return NETS if not net else f'Within AED {NEAR / 100:.2f}' if abs(net) <= NEAR else ''


def inter(home, c, sub=''):
    """Each ticket family that is open in more than one subnominal; those that net to zero come first."""
    _sums(c)
    docs = lambda: (d for (d,) in c.execute('SELECT DISTINCT doc FROM temp.check_sum'))
    tickets.load(home, c, docs())
    links = tickets.Known(c)

    def key(doc):
        t = tickets.ticket(doc)
        return t and links.named(t[-10:]) and tickets.resolve_any(links, doc) or (doc[-10:] if t else doc)
    for name in ('check_key', 'check_sub'):
        c.execute(f'DROP TABLE IF EXISTS temp.{name}')
    c.execute('CREATE TEMP TABLE check_key(doc TEXT PRIMARY KEY,key TEXT NOT NULL) WITHOUT ROWID')  # of the documents that are not their own key
    c.executemany('INSERT INTO temp.check_key VALUES(?,?)', ((d, k) for d in docs() if (k := key(d)) != d))
    c.execute('CREATE INDEX temp.check_docs ON check_key(key)')
    c.execute('CREATE TEMP TABLE check_sub(key TEXT,sub TEXT,n INTEGER,v INTEGER,PRIMARY KEY(key,sub)) WITHOUT ROWID')
    c.execute('INSERT INTO temp.check_sub SELECT coalesce(k.key,s.doc),s.sub,sum(s.n),sum(s.v) FROM temp.check_sum s LEFT JOIN temp.check_key k ON k.doc=s.doc GROUP BY 1,2')
    _keep(c, "SELECT key,sum(n) AS n,sum(v) AS net,'' AS note FROM temp.check_sub GROUP BY key HAVING count(*)>1 AND (:sub='' OR max(sub=:sub)) ORDER BY abs(sum(v)),key", dict(sub=sub))


def _inter_row(c, r):
    by = c.execute('SELECT sub,v FROM temp.check_sub WHERE key=? ORDER BY sub', (r['key'],)).fetchall()
    return [r['key'], ', '.join(s for s, _ in by), r['n'], '; '.join(f'{s} {_money(v):,.2f}' for s, v in by), str(_money(r['net'])), _result(r['net']) or 'Open balance']


def _inter_docs(c, r):
    # A document that is the key of others can have another key itself: the ticket of the register for the one, the ten digits for the other.
    return [d for (d,) in c.execute('SELECT doc FROM temp.check_key WHERE key=:key UNION SELECT doc FROM (SELECT :key AS doc) WHERE NOT EXISTS(SELECT 1 FROM temp.check_key WHERE doc=:key) ORDER BY 1', dict(key=r['key']))]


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
    _sums(c)
    c.execute('DROP TABLE IF EXISTS temp.check_ticket')
    c.execute('CREATE TEMP TABLE check_ticket(number INTEGER,code TEXT,doc TEXT)')
    c.executemany('INSERT INTO temp.check_ticket VALUES(?,?,?)', ((int(t[-10:]), t[:-10], d) for (d,) in c.execute('SELECT DISTINCT doc FROM temp.check_sum') if (t := tickets.ticket(d))))
    c.execute('CREATE INDEX temp.check_number ON check_ticket(number)')
    c.execute('CREATE INDEX temp.check_lines ON check_sum(doc,sub)')
    _keep(c, f"""WITH pair AS MATERIALIZED (SELECT a.doc AS a,b.doc AS b,EXISTS(SELECT 1 FROM temp.check_sum x JOIN temp.check_sum y ON y.doc=b.doc AND y.sub=x.sub WHERE x.doc=a.doc) AS same
        FROM temp.check_ticket a CROSS JOIN temp.check_ticket b ON b.number=a.number+1 AND (a.code=b.code OR a.code='' OR b.code=''))
        SELECT p.a,p.b,x.sub AS sa,y.sub AS sb,x.n+y.n AS n,x.v AS va,y.v AS vb,x.v+y.v AS net,
          CASE WHEN x.sub<>y.sub THEN ', different subnominals' WHEN x.unknown OR y.unknown THEN {MIXED[True]!r} WHEN (x.sale OR y.sale) AND (x.refund OR y.refund) THEN {MIXED[False]!r} ELSE '' END AS note
        FROM pair p CROSS JOIN temp.check_sum x ON x.doc=p.a CROSS JOIN temp.check_sum y ON y.doc=p.b AND (y.sub=x.sub OR NOT p.same)
        WHERE (x.v<0 AND y.v>0 OR x.v>0 AND y.v<0) AND :sub IN ('',x.sub,y.sub) ORDER BY abs(x.v+y.v),p.a,p.b,x.sub,y.sub""", dict(sub=sub))


def _pair_row(c, r):
    return [r['a'], r['b'], r['sa'] if r['sa'] == r['sb'] else f"{r['sa']} and {r['sb']}", r['n'], *(str(_money(r[k])) for k in ('va', 'vb', 'net')), (_result(r['net']) or 'Partly offsets') + r['note']]


# Title, headings, what fills temp.check_found, a row of it, the documents of a row, the columns with amounts.
CHECKS = {'inter': ('Open in more than one subnominal', INTER, inter, _inter_row, _inter_docs, (4,)),
          'conjunction': ('Conjunction tickets', PAIRS, conjunction, _pair_row, lambda c, r: [r['a'], r['b']], (4, 5, 6))}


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
    return dict(headers=head, rows=rows, total=total, page=page, nets=nets, ready=ready)


def export(home, sub, dest):
    """Both checks with their lines, one colour per ticket."""
    sub = e.normalize_sub(sub) if sub.strip() else ''
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        with report_style.Book(dest, 'Open Pool Checks', [('Subnominal', sub or 'All subnominals')]) as b:
            for kind, (title, head, find, row, docs, money) in CHECKS.items():
                find(home, c, sub)
                found = lambda: c.execute('SELECT * FROM temp.check_found ORDER BY rowid')
                b.sheet(title, head, (row(c, r) for r in found()), money)

                def lines(docs=docs, title=title):
                    for r in found():
                        names = docs(c, r)
                        for x in c.execute(f"SELECT sub,line_uid,period,doc,tag,branch,inv,aed,state,comment,remarks FROM item WHERE state IN ('open','pending') AND doc IN ({','.join('?' * len(names))}) ORDER BY sub,period,id", names):
                            yield (title, r[0], *x)
                b.sheet('Lines - ' + ('subnominals' if kind == 'inter' else 'conjunction'), LINES, lines(), (9,))
    return Path(dest).name
