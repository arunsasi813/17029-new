"""How the balance of each subnominal in OF moved, month by month: for the slide Balance movement of the Dashboard and for Opening & Subnominals.

The balances are the independent ones of OF: the closing balance a month was released with, and before the first month the balance of the
opening. A month is opening + movement = closing, and the closing of one month is the opening of the next. The month after the last released
one is there as soon as its balance is loaded under OF Balances; it has the state 'loaded' until it is released.
"""
from collections import defaultdict
from contextlib import closing
from decimal import Decimal

import engine as e
import offsets
import sides

SHOWN = 24  # months at most, the latest
_LATEST = "SELECT max(id) FROM opening_history WHERE action IN ('register','replace-result','amend','carried') GROUP BY sub"


def series(c, subs):
    """{subnominal: dict(start: the month of its opening, balance: of then, rows: [dict(month, opening, moved, closing, state: 'released' or
    'loaded', at: when it was added, accepted: the difference that was accepted with the release)])}, amounts in fils, months in their order."""
    import balances
    import pool
    subs = list(subs)
    marks = ','.join('?' * len(subs))
    out, accepted = {}, {r[:2]: int(r[2]) for r in map(tuple, c.execute(f"SELECT sub,period,{e.cents('residual')} FROM variance_release WHERE sub IN ({marks})", subs))}
    released = defaultdict(list)
    for sub, month, net, control, at in c.execute(f"SELECT sub,period,{e.cents('net')},{e.cents('closing')},substr(at,1,16) FROM release WHERE sub IN ({marks}) ORDER BY sub,period", subs):
        released[sub].append(dict(month=month, opening=control - net, moved=net, closing=control, state='released', at=at, accepted=accepted.get((sub, month), 0)))
    have = balances.held(c)
    for sub, last, balance in c.execute(f"SELECT sub,last,{e.cents('balance')} FROM scope WHERE sub IN ({marks})", subs):
        rows = released.get(sub, [])
        start = _before(rows[0]['month']) if rows else last
        first = rows[0]['opening'] if rows else balance
        month, now = pool.next_month(last), balance
        while x := have.get((sub, month)):
            value = int(Decimal(x['aed']) * 100)
            rows.append(dict(month=month, opening=now, moved=value - now, closing=value, state='loaded', at=str(x['at'])[:16], accepted=0))
            month, now = pool.next_month(month), value
        out[sub] = dict(start=start, balance=first, rows=rows)
    return out


def _before(month):
    y, m = map(int, month.split('-'))
    return f'{y - (m == 1)}-{(m - 2) % 12 + 1:02d}'


def table(c, subs, most=SHOWN):
    """The movement of some subnominals side by side: dict(months, rows: [dict(sub, start, opening: the balance before the first of the months,
    or of its opening when that came later, cells: one for each month, [moved, closing, state] or None, closing, last)], total: for each month
    dict(month, opening, moved, joined: openings that came in with it, closing, n: subnominals with a movement, of: those there are))."""
    found = series(c, subs)
    months = sorted({r['month'] for x in found.values() for r in x['rows']})[-most:]
    money = lambda v: str(e.from_cents(v))
    rows, total, known, end = [], [], {}, 0
    for sub in subs:
        x = found.get(sub)
        if x is None:
            continue
        by = {r['month']: r for r in x['rows']}
        earlier = [r for r in x['rows'] if not months or r['month'] < months[0]]
        opening = earlier[-1]['closing'] if earlier else x['balance']
        known[sub] = (x, by, opening)
        shown = [by.get(m) for m in months]
        close = next((r['closing'] for r in reversed(shown) if r), opening)
        end += close
        rows.append(dict(sub=sub, start=x['start'], opening=money(opening), cells=[r and [money(r['moved']), money(r['closing']), r['state']] for r in shown], closing=money(close),
                         last=next((r['month'] for r in reversed(x['rows']) if r['state'] == 'released'), x['start'])))
    balance = {sub: opening for sub, (x, by, opening) in known.items() if not months or x['start'] < months[0]}
    for month in months:
        joined = {sub: opening for sub, (x, _, opening) in known.items() if sub not in balance and x['start'] <= month}
        before, hits = sum(balance.values()), [(sub, by[month]) for sub, (_, by, _) in known.items() if month in by]
        balance.update(joined)
        for sub, r in hits:
            balance[sub] = r['closing']
        total.append(dict(month=month, opening=money(before), moved=money(sum(r['moved'] for _, r in hits)), joined=money(sum(joined.values())), closing=money(sum(balance.values())),
                          n=len(hits), of=len(balance), loaded=sum(r['state'] == 'loaded' for _, r in hits)))
    return dict(months=months, rows=rows, total=total, opening=money(sum(opening for *_, opening in known.values())), closing=money(end))


HEAD = ('Subnominal', 'Side', 'Month', 'Opening balance AED', 'Movement AED', 'Closing balance AED', 'State', 'Added on', 'Difference accepted AED')
STATE = {'released': 'Released', 'loaded': 'Waiting for release'}


def lines(c, subs, month='', since=''):
    """The months behind a figure, each as a row of HEAD, the latest first, and at the end of a subnominal its opening. month: only that one;
    since: from that one on."""
    credit, money, out = sides.credits(c), lambda v: str(e.from_cents(v)), []
    for sub, x in series(c, subs).items():
        side = 'Credit' if sub in credit else 'Debit'
        out += [[sub, side, r['month'], money(r['opening']), money(r['moved']), money(r['closing']), STATE[r['state']], r['at'][:10], money(r['accepted']) if r['accepted'] else '']
                for r in reversed(x['rows']) if (not month or r['month'] == month) and r['month'] >= since]
        if not month and not since:
            out.append([sub, side, x['start'], '', '', money(x['balance']), 'Opening', '', ''])
    return out


def released(c, subs):
    """The latest month that was released: dict(month, n: subnominals released to it, of, at: when the last of them was, behind: [[subnominal,
    its month]], opening: whether it is only the month of the openings), or None without a subnominal."""
    marks = ','.join('?' * len(subs))
    rows = c.execute(f'SELECT s.sub,s.last,(SELECT substr(r.at,1,16) FROM release r WHERE r.sub=s.sub AND r.period=s.last) FROM scope s WHERE s.active=1 AND s.sub IN ({marks}) ORDER BY length(s.sub),s.sub', list(subs)).fetchall()
    if not rows:
        return None
    month = max(r[1] for r in rows)
    here = [r for r in rows if r[1] == month]
    at = max((r[2] for r in here if r[2]), default='')
    return dict(month=month, n=len(here), of=len(rows), at=at, behind=[[r[0], r[1]] for r in rows if r[1] < month], opening=not at)


def export(d, dest):
    """The slide as an Excel file. d: as dashboard.read() gives it for the kind movement."""
    from pathlib import Path

    import report_style
    x, side = d['movement'], {s: how.capitalize() for s, how, _ in d['every']}
    facts = [('Information', d['title']), ('Subnominals', ', '.join(d['subs']) or 'None'), ('Months', f'{x["months"][0]} to {x["months"][-1]}' if x['months'] else 'No month was added yet'), ('Balances', 'Independent balances of OF at the end of each month')]
    put, months = Decimal, x['months']
    with report_style.Book(dest, 'Balance movement', facts) as b:
        for name, i, first in (('Movement', 0, 'Opening balance AED'), ('Closing balances', 1, 'Opening balance AED')):
            rows = [[r['sub'], side.get(r['sub'], ''), put(r['opening']), *(put(k[i]) if k else None for k in r['cells']), put(r['closing']), r['last']] for r in x['rows']]
            total = [['Total', '', put(x['opening']), *(put(t['moved' if i == 0 else 'closing']) for t in x['total']), put(x['closing']), '']] if len(rows) > 1 else []
            b.sheet(name, ('Subnominal', 'Side', first, *(f'{m} AED' for m in months), 'Closing balance AED', 'Released to'), rows + total, range(2, 4 + len(months)))
        if months:
            b.sheet('By month', ('Month', 'Opening balance AED', 'Movement AED', 'Openings added AED', 'Closing balance AED', 'Subnominals released', 'Of'),
                    [[t['month'], put(t['opening']), put(t['moved']), put(t['joined']), put(t['closing']), t['n'] - t['loaded'], t['of']] for t in x['total']], (1, 2, 3, 4))
            b.chart('Movement in OF by month, AED', 0, 2)
    return Path(dest).name


# ---- Opening & Subnominals ---------------------------------------------------------------------------

def overview(home):
    """Every subnominal with what the screen Opening & Subnominals says of it: side, link, opening, the month it is released to, its balance in
    OF and the closing balances of its latest months, for a small line."""
    import balances
    import opening_parts
    import pool
    listed = sides.listing(home)
    with sides.whole(), closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        scopes = {r['sub']: dict(r) for r in c.execute('SELECT * FROM scope')}
        moved = series(c, scopes)
        opened = {r['sub']: r for r in c.execute(f'SELECT * FROM opening_history WHERE id IN ({_LATEST})')}
        whole = {r[0] for r in c.execute("SELECT DISTINCT sub FROM main.item WHERE branch=? AND doc='' AND state='open' UNION SELECT sub FROM opening_part", (opening_parts.BRANCH,))}  # entered as one amount
        have, off = balances.held(c), {}
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='sub_off'").fetchone():
            for sub, part in c.execute('SELECT sub,part FROM sub_off'):
                off.setdefault(sub, []).append(part)
    out = []
    for x in listed['rows']:
        s, m, o = scopes.get(x['sub']), moved.get(x['sub']), opened.get(x['sub'])
        rows = [r for r in m['rows'] if r['state'] == 'released'] if m else []
        latest = rows[-1] if rows else None
        out.append(dict(x, off=off.get(x['sub'], []), pool=bool(s), balance=str(e.from_cents(rows[-1]['closing'] if rows else m['balance'])) if m else None,
                        moved=str(e.from_cents(latest['moved'])) if latest else None, line=[int(v) / 100 for v in ([m['balance']] if m else []) + [r['closing'] for r in rows][-12:]],
                        start=m['start'] if m else '', opening=str(e.from_cents(m['balance'])) if m else None, next=pool.next_month(s['last']) if s else '', loaded=bool(s) and (x['sub'], pool.next_month(s['last'])) in have, parts=x['sub'] in whole,
                        opened=dict(at=str(o['at'])[:16], by=o['actor'], action=o['action'], reason=o['reason']) if o else None))
    return dict(rows=out, log=listed['log'], log_headers=listed['log_headers'])
