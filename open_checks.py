"""Two checks of the open pool: tickets open in more than one subnominal, and conjunction tickets.

Both read only the open and pending lines, for all subnominals together. A ticket is taken with its
original and reissued tickets, as the reissue register links them. A conjunction ticket is the one
with the next number: when both are open and one offsets the other, they share one exception.
Reconciliation offers such pairs of one subnominal as proposals (offsets.generate, basis
'conjunction'); lines of different subnominals cannot be offset here, they need a transfer in OF.
"""
from collections import defaultdict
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
MIXED = {True: ', type of a line not known', False: ', a Sale with a Refund'}  # Reconciliation proposes neither


def cents(d):
    return int(d * 100)


def _open(c):
    """Open and pending lines by document and subnominal: {document: {subnominal: [lines, fils, {(type, branch)}]}}."""
    out = defaultdict(dict)
    for doc, sub, tag, branch, n, total in c.execute(f"SELECT doc,sub,tag,branch,count(*),sum({e.cents('aed')}) FROM item WHERE state IN ('open','pending') AND trim(doc)<>'' AND branch<>'Exchange Impact' GROUP BY doc,sub,tag,branch"):
        one = out[doc].setdefault(sub, [0, 0, set()])
        one[0] += n
        one[1] += total
        one[2].add((tag, branch))
    return out


def _families(home, c, docs):
    """{document: its original ticket} for the documents the reissue register links."""
    tickets.load(home, c, docs)
    c.execute('CREATE TEMP TABLE IF NOT EXISTS check_doc(doc TEXT,line TEXT,PRIMARY KEY(doc,line)) WITHOUT ROWID')
    c.execute('DELETE FROM check_doc')
    # A ticket with its airline code is also looked for without it: the register can hold either.
    c.executemany('INSERT OR IGNORE INTO check_doc VALUES(?,?)', ((way, d) for d in docs if (t := tickets.ticket(d)) for way in {t, t[-10:]}))
    # One pass over the register with a lookup in check_doc for each ticket: the other way round reads the register once per document.
    linked = [r[0] for r in c.execute(' UNION '.join(f'SELECT d.line FROM ticket_link l CROSS JOIN check_doc d ON d.doc={key}' for key in ('l.reissued', 'l.original', 'substr(l.reissued,4)', 'substr(l.original,4)')))]
    return {d: root for d in linked if (root := tickets.resolve_any(c, d))}


def _money(n):
    return e.from_cents(n)


def inter(home, c, sub='', near=100):
    """[row, documents] for each ticket family open in more than one subnominal; those that net to zero come first."""
    lines = _open(c)
    roots = _families(home, c, lines)
    groups = defaultdict(lambda: [set(), defaultdict(lambda: [0, 0])])
    for doc, by in lines.items():
        key = roots.get(doc) or (doc[-10:] if tickets.ticket(doc) else doc)
        one = groups[key]
        one[0].add(doc)
        for s, (n, total, _) in by.items():
            one[1][s][0] += n
            one[1][s][1] += total
    out = []
    for key, (docs, by) in groups.items():
        if len(by) < 2 or (sub and sub not in by):
            continue
        net = sum(x[1] for x in by.values())
        out.append([[key, ', '.join(sorted(by)), sum(x[0] for x in by.values()), '; '.join(f'{s} {_money(x[1]):,.2f}' for s, x in sorted(by.items())), str(_money(net)),
                     NETS if not net else f'Within AED {near / 100:.2f}' if abs(net) <= near else 'Open balance'], sorted(docs)])
    out.sort(key=lambda x: (abs(cents(e.Decimal(x[0][4]))), x[0][0]))
    return out


def number(doc):
    """The ticket number without its airline code, or None."""
    t = tickets.ticket(doc)
    return int(t[-10:]) if t else None


def follows(a, b):
    """Whether b is the ticket after a, with the same airline code where both have one."""
    a, b = tickets.ticket(a), tickets.ticket(b)
    return bool(a and b) and int(b[-10:]) == int(a[-10:]) + 1 and (len(a) == 10 or len(b) == 10 or a[:3] == b[:3])


def _mixed(kinds):
    """Why reconciliation does not propose lines of these types together, or ''."""
    rows = [dict(tag=tag, branch=branch) for tag, branch in kinds]
    return '' if offsets.one_kind(rows) else MIXED[any(not offsets.category(r) for r in rows)]


def conjunction(home, c, sub='', near=100):
    """[row, documents] for each pair of consecutive open tickets whose amounts have opposite signs."""
    lines = _open(c)
    by_number = defaultdict(list)
    for doc in lines:
        n = number(doc)
        if n is not None:
            by_number[n].append(doc)
    out = []
    for n, docs in by_number.items():
        for a in docs:
            for b in by_number.get(n + 1, ()):
                if not follows(a, b):
                    continue
                same = set(lines[a]) & set(lines[b])
                pairs = [(s, s) for s in same] or [(x, y) for x in lines[a] for y in lines[b]]
                for x, y in pairs:
                    if sub and sub not in (x, y):
                        continue
                    (na, ta, ka), (nb, tb, kb) = lines[a][x], lines[b][y]
                    if ta * tb >= 0:
                        continue
                    net = ta + tb
                    result = NETS if not net else f'Within AED {near / 100:.2f}' if abs(net) <= near else 'Partly offsets'
                    out.append([[a, b, x if x == y else f'{x} and {y}', na + nb, str(_money(ta)), str(_money(tb)), str(_money(net)), result + (', different subnominals' if x != y else _mixed(ka | kb))], [a, b]])
    out.sort(key=lambda x: (abs(cents(e.Decimal(x[0][6]))), x[0][0]))
    return out


CHECKS = {'inter': ('Open in more than one subnominal', INTER, inter, (4,)), 'conjunction': ('Conjunction tickets', PAIRS, conjunction, (4, 5, 6))}


def run(home, kind, sub='', page=0, size=25):
    if kind not in CHECKS:
        raise ValueError('Choose a listed check.')
    page, size = offsets.paging(page, size)
    sub = e.normalize_sub(sub) if sub.strip() else ''
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        found = CHECKS[kind][2](home, c, sub)
    page = min(page, max(0, (len(found) - 1) // size))
    return dict(headers=CHECKS[kind][1], rows=[x[0] for x in found[page * size:(page + 1) * size]], total=len(found), page=page, nets=sum(x[0][-1].startswith(NETS) for x in found),
                ready=sum(x[0][-1] == NETS or x[0][-1].startswith('Within') and ',' not in x[0][-1] for x in found))


def export(home, sub, dest):
    """Both checks with their lines, one colour per ticket."""
    sub = e.normalize_sub(sub) if sub.strip() else ''
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        with report_style.Book(dest, 'Open Pool Checks', [('Subnominal', sub or 'All subnominals')]) as b:
            for kind, (title, head, find, money) in CHECKS.items():
                found = find(home, c, sub)
                b.sheet(title, head, (x[0] for x in found), money)

                def lines(found=found, title=title):
                    for row, docs in found:
                        marks = ','.join('?' * len(docs))
                        for r in c.execute(f"SELECT sub,line_uid,period,doc,tag,branch,inv,aed,state,comment,remarks FROM item WHERE state IN ('open','pending') AND doc IN ({marks}) ORDER BY sub,period,id", docs):
                            yield (title, row[0], *r)
                b.sheet('Lines - ' + ('subnominals' if kind == 'inter' else 'conjunction'), LINES, lines(), (9,))
    return Path(dest).name
