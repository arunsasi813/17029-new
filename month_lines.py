"""All lines of a range of months, those still open and those offset, for some subnominals: on the screen Reports and as an Excel file.

The months are those the lines are of, or those in which they were added to the pool (BASIS). A line of an opening was added when the opening
was registered, a line of a month when that month was released, and what a breakup or a split made came with the line it was made from.
"""
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import archive
import close_tools
import closed
import engine as e
import linefiles
import offsets
import sides

BASIS = {'period': 'Accounting month of the lines', 'added': 'Month they were added to the pool'}
STATES = {'all': 'Exceptions and offsets', 'open': 'Exceptions, also pending ones', 'offset': 'Offsets'}
MOST = 120  # months in one range


def _asked(q):
    """(first month, last month, subnominals or [], which lines, which month counts) of a request."""
    first, last = e.period_key(q.get('first', '')), e.period_key(q.get('last') or q.get('first', ''))
    if first > last:
        first, last = last, first
    if (int(last[:4]) - int(first[:4])) * 12 + int(last[5:]) - int(first[5:]) >= MOST:
        raise ValueError(f'Choose at most {MOST} months.')
    state, basis = q.get('state') or 'all', q.get('basis') or 'period'
    if state not in STATES or basis not in BASIS:
        raise ValueError('Choose one of the listed kinds of lines.')
    return first, last, list(dict.fromkeys(e.normalize_sub(s) for s in str(q.get('subs') or '').split(',') if s.strip())), state, basis


def added(c):
    """{(subnominal, month of the lines): the month they were added in}."""
    out, opened = {}, {}
    for sub, at in c.execute("SELECT sub,max(at) FROM opening_history WHERE action IN ('register','replace-result','amend','carried') GROUP BY sub"):
        opened[sub] = at[:7]
    released = {(r[0], r[1]): r[2][:7] for r in c.execute('SELECT sub,period,at FROM release')}
    held = {(r[0], r[1]) for r in c.execute('SELECT DISTINCT sub,period FROM main.item')} | {(r[0], r[1]) for r in c.execute('SELECT sub,period FROM closed_sum')}
    for key in held:
        at = released.get(key) or opened.get(key[0])
        if at:
            out[key] = at
    return out


def _where(c, first, last, subs, state, basis):
    """(condition, arguments) on item for the lines in the database, and (condition or None, arguments) for the closed ones in files."""
    mine, args, found, more = [], [], [], []
    if subs:
        marks = ','.join('?' * len(subs))
        mine.append(f'item.sub IN ({marks})')
        found.append(f'sub IN ({marks})')
        args += subs
        more += subs
    if basis == 'period':
        mine.append('item.period BETWEEN ? AND ?')
        found.append('period BETWEEN ? AND ?')
        args += [first, last]
        more += [first, last]
    else:
        keys = sorted(f'{sub} {period}' for (sub, period), at in added(c).items() if first <= at <= last and (not subs or sub in subs))
        mine.append(f"item.sub||' '||item.period IN ({','.join('?' * len(keys)) or 'NULL'})")
        sql, arg = linefiles.many(keys)
        found.append(f"sub||' '||period IN (SELECT {sql})")
        args += keys
        more.append(arg)
    mine.append({'all': "item.state IN ('open','pending','offset')", 'open': "item.state IN ('open','pending')", 'offset': "item.state='offset'"}[state])
    side = lambda column: '' if subs else sides.only(c, column)
    return ' AND '.join(mine) + side('item.sub'), args, None if state == 'open' else ' AND '.join(found) + side('sub'), more


def _summary(c, x, asked, by):
    """[(*by, open lines, open AED, offset lines, offset AED)] of the lines that fit. by: columns."""
    mine, args, found, more = asked
    rows, names = {}, ','.join(by)
    for *key, still, n, v in c.execute(f"SELECT {names},state<>'offset',count(*),sum({e.cents('aed')}) FROM main.item AS item WHERE {mine} GROUP BY {names},state<>'offset'", args):
        row = rows.setdefault(tuple(key), [0, 0, 0, 0])
        row[0 if still else 2] += n
        row[1 if still else 3] += v
    if x.any and found is not None:
        for *key, n, v in x.ask(f'SELECT {names},count(*),CAST(sum(CAST(aed AS DECIMAL(18,2)))*100 AS BIGINT) FROM closed WHERE {found} GROUP BY {names}', more).fetchall():
            row = rows.setdefault(tuple(key), [0, 0, 0, 0])
            row[2] += n
            row[3] += int(v)
    money = lambda v: str(e.from_cents(v))
    return [(*key, r[0], money(r[1]), r[2], money(r[3]), r[0] + r[2], money(r[1] + r[3])) for key, r in sorted(rows.items())]


TOTALS = ('Exceptions', 'Exceptions AED', 'Offsets', 'Offsets AED', 'All lines', 'All AED')


def listing(home, q):
    """One page of the lines, and what they add up to by subnominal."""
    asked = _asked(q)
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    with closing(offsets.connect(home)) as c, closed.Closed(home, c) as x, c:
        c.execute('BEGIN')
        where = _where(c, *asked)
        by = _summary(c, x, where, ('sub',))
        total, page, ids = x.page(*where, page, size)
        rows = list(close_tools.values(home, c, f"item.id IN ({','.join(map(str, ids))})", ()))
        note = archive.note(c, 'Offset Pool') if asked[3] != 'open' else ''
    add = lambda i: str(sum((Decimal(r[i]) for r in by), e.ZERO)) if i in (2, 4, 6) else sum(r[i] for r in by)
    return dict(headers=close_tools.HEAD, rows=rows, total=total, page=page, note=note, sums=dict(headers=('Subnominal', *TOTALS), rows=[list(r) for r in by], total=['Total', *(add(i) for i in range(1, 7))] if len(by) > 1 else None))


def export(home, q, dest):
    import report_style
    first, last, subs, state, basis = asked = _asked(q)
    facts = [('Months', first if first == last else f'{first} to {last}'), ('The month is', BASIS[basis]), ('Lines', STATES[state]), ('Subnominals', ', '.join(subs) or 'All subnominals')]
    with report_style.Book(dest, 'Lines by month', facts) as b, closing(offsets.connect(home)) as c, closed.Closed(home, c) as x, c:
        c.execute('BEGIN')
        where = _where(c, *asked)
        number = lambda rows: [[Decimal(v) if i in at else v for i, v in enumerate(r)] for r in rows]
        by, at = _summary(c, x, where, ('sub',)), (2, 4, 6)
        b.sheet('By subnominal', ('Subnominal', *TOTALS), number(by), at)
        by, at = _summary(c, x, where, ('sub', 'period')), (3, 5, 7)
        b.sheet('By month', ('Subnominal', 'Month of the lines', *TOTALS), number(by), at)
        b.sheet('Lines', close_tools.HEAD, lambda cells: close_tools.ready(c, x, cells, *where), (9, 10))
    return Path(dest).name
