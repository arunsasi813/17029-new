"""The independent balances of OF, in one place: a month is added to the Exception Pool only when the balance of its subnominal is there.

Somebody takes the balances from OF, for all subnominals or for some, and loads them here from Excel, by copy and paste or by typing.
Nothing is filled in by the app, because the balance is the check on what the app makes. pool.release() reads it from here.

of_balance keeps every balance that was ever loaded; the latest one of a subnominal and month counts. kind: 'month' for the balance a
month is released with, 'year' for the closing balance of a financial year (years.py).
"""
import getpass
import re
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import engine as e
import lookup
import of_feed
import originals
import pool
import report_style
import sides

KINDS = ('month', 'year')
COLUMNS = ('Subnominal', 'Month', 'OF balance (AED)')
HEAD = ('Subnominal', 'Released to', 'Balance there AED', 'Month', 'OF balance AED', 'Loaded', 'By', 'Movement in OF AED', 'Expected AED', 'Difference AED', 'State')
NAMES = {'sub': r'sub ?-? ?nominal|sub|sub account|subnominal code', 'period': r'month|period|accounting month|accounting period|financial period', 'aed': r'(of )?(closing )?balance( ?\(?aed\)?)?|of closing( ?\(?aed\)?)?|independent (of )?(closing|balance).*|closing( ?\(?aed\)?)?|closing (value|amount)s?( ?\(?aed\)?)?|amount( ?\(?aed\)?)?'}
MOST = 5000


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS of_balance(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,period TEXT NOT NULL,kind TEXT NOT NULL,aed TEXT NOT NULL,source TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE INDEX IF NOT EXISTS of_balance_sub ON of_balance(sub,period,kind)')


def held(c, kind='month', periods=None):
    """{(subnominal, month): row} of the balances that count."""
    where = f" AND period IN ({','.join('?' * len(periods))})" if periods else ''
    return {(r['sub'], r['period']): r for r in c.execute(f'SELECT * FROM of_balance WHERE id IN (SELECT max(id) FROM of_balance WHERE kind=?{where} GROUP BY sub,period)', (kind, *(periods or ())))}


def of(c, sub, period, kind='month'):
    """The balance loaded for a subnominal and month, or None."""
    r = c.execute('SELECT aed FROM of_balance WHERE sub=? AND period=? AND kind=? ORDER BY id DESC LIMIT 1', (sub, period, kind)).fetchone()
    return Decimal(r[0]) if r else None


def needed(c, sub, period):
    """of(), refused when there is none."""
    found = of(c, sub, period)
    if found is None:
        import accounts
        raise ValueError(f'Load the OF balance of {sub} for {accounts.month_text(period)} first, under OF Balances.')
    return found


# ---- the screen --------------------------------------------------------------------------------------

def listing(home, allowed=None):
    """Every active subnominal with the month it is released to, the month that is next, and what OF and the balance say of it."""
    with closing(pool.db(home)) as c, closing(e.db(home)) as i:
        scopes = c.execute('SELECT * FROM scope WHERE active=1' + sides.only(c)).fetchall()
        have, credits = held(c), sides.credits(c)
        due = {r['sub']: pool.next_month(r['last']) for r in scopes}
        moved, files = of_feed.movements(i, set(due.values())), of_feed.covered(i)
        waiting = len(of_feed.unread(i))
        rows = []
        for r in sorted(scopes, key=lambda r: (len(r['sub']), r['sub'])):
            sub, month = r['sub'], due[r['sub']]
            if allowed is not None and sub not in allowed:
                continue
            x, move = have.get((sub, month)), of_feed.movement(i, sub, month, moved, files)
            expected = None if move is None else Decimal(r['balance']) + move
            gap = None if x is None or expected is None else Decimal(x['aed']) - expected
            state = 'missing' if x is None else 'unknown' if gap is None else 'differs' if gap else 'agrees'
            rows.append(dict(sub=sub, side='credit' if sub in credits else 'debit', last=r['last'], balance=r['balance'], month=month, aed=x['aed'] if x else None, at=x['at'] if x else '',
                             by=x['actor'] if x else '', source=x['source'] if x else '', move=None if move is None else str(move), expected=None if expected is None else str(expected),
                             gap=None if gap is None else str(gap), state=state, later=sorted(p for s, p in have if s == sub and p > month)))
        log = [list(r) for r in c.execute("SELECT at,sub,period,aed,source,actor FROM of_balance WHERE kind='month'" + sides.only(c) + ' ORDER BY id DESC LIMIT 100')]
    return dict(headers=HEAD, rows=rows, unread=waiting, log=log, log_headers=('Loaded', 'Subnominal', 'Month', 'OF balance AED', 'From', 'By'))


def template(home, dest, month='', kind='month', allowed=None, year=''):
    """An Excel list of the subnominals with the month each needs a balance for. The balances are left empty."""
    month = e.period_key(month) if str(month).strip() else ''
    with closing(pool.db(home)) as c:
        scopes, credits = c.execute('SELECT * FROM scope WHERE active=1' + sides.only(c)).fetchall(), sides.credits(c)
        have = held(c, kind)
    rows = []
    for r in sorted(scopes, key=lambda r: (len(r['sub']), r['sub'])):
        if allowed is None or r['sub'] in allowed:
            due = month or pool.next_month(r['last'])
            x = have.get((r['sub'], due))
            rows.append([r['sub'], due, Decimal(x['aed']) if x else None, 'Credit' if r['sub'] in credits else 'Debit', credits.get(r['sub'], ''), r['last']])
    if not rows:
        raise ValueError('There is no active subnominal with an opening pool yet.')
    title = f'OF closing balances of {year}' if year else 'OF balances'
    with report_style.Book(dest, title, cover=False) as b:
        b.sheet('Balances', (*COLUMNS, 'Side', 'Goes with', 'Released to'), rows, (2,), text=(0, 1))
        b.sheet('How to', ('Step',), [('Enter the balance of each subnominal as OF shows it at the end of the month, with its sign.',), ('Rows without a balance are left out. Rows can be added and removed.',),
                                      ('The columns Side, Goes with and Released to are for information.',)], listed=False)
    return dict(name=dest.name, rows=len(rows))


# ---- loading them ------------------------------------------------------------------------------------

def _month(value):
    if isinstance(value, (date, datetime)):
        return value.strftime('%Y-%m')
    text = str(value or '').strip()
    if re.fullmatch(r'\d{4}-\d\d-\d\d.*', text):
        text = text[:7]
    return e.period_key(text)


def _money(value):
    found = lookup.number(value)
    if found is None:
        raise ValueError(f'"{str(value)[:30]}" is not an amount')
    return e.round2(found)


def parse(data, month=''):
    """[(row number, subnominal, month, amount)] of a list lookup.py has read. month: for a list without one."""
    at = {}
    for i, name in enumerate(data['headers']):
        text = ' '.join(str(name or '').casefold().split())
        for key, pattern in NAMES.items():
            if key not in at and re.fullmatch(pattern, text):
                at[key] = i
                break
    if 'sub' not in at or 'aed' not in at:
        raise ValueError('The list needs the columns Subnominal and OF balance (AED), and Month unless one is chosen on the screen.')
    if 'period' not in at and not month:
        raise ValueError('The list has no column Month. Choose the month on the screen, or use the template.')
    month = e.period_key(month) if month else ''
    out, wrong, seen = [], [], {}
    for n, row in enumerate(data['rows'], 2):
        cell = lambda key: row[at[key]] if key in at and at[key] < len(row) else None
        sub, aed = cell('sub'), cell('aed')
        if sub in (None, '') or aed is None or isinstance(aed, str) and not aed.strip():
            continue  # an empty row, or a subnominal without a balance
        try:
            sub = e.normalize_sub(str(sub))
            period = _month(cell('period')) if cell('period') not in (None, '') else month
            if not period:
                raise ValueError('has no month')
            aed = _money(aed)
            if seen.setdefault((sub, period), aed) != aed:
                raise ValueError(f'{sub} is listed twice for {period} with different balances')
            out.append((n, sub, period, aed))
        except (ValueError, InvalidOperation) as exc:
            wrong.append(f'Row {n}: {exc}.')
    if wrong:
        raise ValueError('Nothing was loaded. ' + ' '.join(x.replace('..', '.') for x in wrong[:8]) + (f' And {len(wrong) - 8} more rows.' if len(wrong) > 8 else ''))
    if not out:
        raise ValueError('The list has no subnominal with a balance.')
    if len(out) > MOST:
        raise ValueError(f'Load at most {MOST:,} balances at a time.')
    return out


def save(home, rows, source, actor, kind='month', allowed=None, only=None, file=None):
    """Keep balances. rows: as parse() gives them; only: the one month they must be for. Returns how many were kept, were there already,
    were left out because the subnominal is not in the app or not assigned, and those of a month that is released with another balance."""
    source = str(source or '')[:200]
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        have = held(c, kind)
        scopes = {r['sub']: r for r in c.execute('SELECT * FROM scope')}
        kept, same, unknown, refused, outside = [], 0, set(), [], set()
        for _, sub, period, aed in rows:
            if only and period != only:
                raise ValueError(f'The list has a balance for {period}. The closing balances of the year are those of {only}.')
            if sub not in scopes:
                unknown.add(sub)
                continue
            if allowed is not None and sub not in allowed:
                outside.add(sub)
                continue
            if kind == 'month' and period <= scopes[sub]['last']:
                was = c.execute('SELECT closing FROM release WHERE sub=? AND period=?', (sub, period)).fetchone()
                was = Decimal(was[0]) if was else Decimal(scopes[sub]['balance']) if period == scopes[sub]['last'] else None
                if was is None or was == aed:
                    same += 1
                else:
                    refused.append([sub, period, str(was), str(aed)])
                continue
            now = have.get((sub, period))
            if now is not None and Decimal(now['aed']) == aed:
                same += 1
                continue
            kept.append((sub, period, kind, str(aed), source, actor or getpass.getuser()))
        c.executemany('INSERT INTO of_balance(sub,period,kind,aed,source,actor) VALUES(?,?,?,?,?,?)', kept)
        if file is not None and kept:
            originals.keep(c, home, file, 'OF balances', '', actor, source)
    return dict(kept=len(kept), same=same, unknown=sorted(unknown, key=lambda s: (len(s), s)), outside=sorted(outside), refused=refused, months=sorted({k[1] for k in kept}), name=source)


def typed(home, items, actor, kind='month', allowed=None, only=None):
    """save() for balances typed on the screen: [dict(sub, period, aed)]."""
    if not isinstance(items, list) or not items or any(not isinstance(x, dict) for x in items):
        raise ValueError('Enter a balance first.')
    rows = [(n, e.normalize_sub(str(x.get('sub') or '')), e.period_key(str(x.get('period') or '')), e.typed_money(str(x.get('aed') or ''), 'balance')) for n, x in enumerate(items, 1)]
    return save(home, rows, 'typed', actor, kind, allowed, only)


def pasted(home, text, month, actor, kind='month', allowed=None, only=None):
    """save() for cells copied from Excel, with their headings or as subnominal, month, balance or subnominal, balance."""
    first = str(text or '').strip('\r\n').split('\n', 1)[0]
    named = not re.match(r'\s*M\d{1,6}\b', first, re.I)
    data = lookup.read_text(text, named)
    if not named:
        width = max(map(len, data['rows']), default=0)
        data['headers'] = list(COLUMNS[:3]) if width >= 3 else [COLUMNS[0], COLUMNS[2]]
    return save(home, parse(data, month), 'pasted', actor, kind, allowed, only)


def from_file(home, path, month, actor, kind='month', allowed=None, only=None):
    """save() for an Excel or CSV list."""
    data = lookup.read_file(path)
    return save(home, parse(data, month), data['name'], actor, kind, allowed, only, path)
