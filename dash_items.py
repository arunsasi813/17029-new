"""What is behind each figure of the Dashboard, as a list: the open documents or lines of a remark, an age, a month, a subnominal, an account
or a source, and for the cards what waits, what differs and what was reconciled. The page shows the first of them in a window, and the Excel
file has all. The documents behind the kind Impact come from impact.py.

items() answers dict(headers, rows, total, aed, unit): the largest first; aed None where the rows have no amount to add up.
"""
from contextlib import closing
from decimal import Decimal

import accounts
import balances
import dashboard
import engine as e
import entries
import impact
import movement
import of_gap
import offsets
import operations
import pool
import reports
import review
import sides
import years

SHOWN = 200
OPEN_ITEMS = ('Document', 'Subnominal', 'Oldest month', 'Invoice', 'Lines', 'AED', 'Final remarks', 'Age')
# what is asked for: (the part of the app a person needs for it, what a row is)
WHAT = {'waiting': ('ar.view', 'invoices'), 'manual': ('ar.view', 'lines'), 'ready': ('', 'documents'), 'gap': ('pool.gap', 'subnominals'), 'entries': ('entries.view', 'entries'),
        'balances': ('generate.balances', 'subnominals'), 'matched': ('offsets.view', 'reconciliations'), 'proposals': ('', 'proposals'), 'differences': ('', 'differences'), 'runs': ('', 'subnominals'), 'released': ('', 'subnominals'), 'moved': ('', 'months'), 'both': ('', 'documents')}
READY = {'one': 'One type: Sale or Refund', 'others': 'Among Others', 'pairs': 'With a receivable, for approval'}
FIELDS = ('review', 'remark', 'comment', 'month', 'of', 'account', 'source')  # a value of one of them picks the open items that have it; review: a key of review.KINDS


def _named(c, field):
    """(column of the open items, how a value of it is called on the Dashboard)."""
    if field == 'account':
        known = accounts.by_key(c)
        return 'account', lambda v: (known[v]['name'] if v in known else v) or 'No account yet'
    if field == 'review':
        return 'remark', review.Rules(c).of
    blank = lambda v: v or dashboard.BLANK
    return {'remark': ('remark', blank), 'comment': ('comment', blank), 'source': ('branch', blank), 'month': ('period', str), 'of': ('sub', str)}[field]


def _chosen(c, q, pick, given):
    """The subnominals a request is about: those of the Dashboard, of one side, or one of them; with partner, one and those it goes with."""
    subs, credit = dashboard._chosen(c, pick, given)
    one = e.normalize_sub(q['of']) if q.get('of') else ''
    if q.get('partner') == '1':
        found = [x for x in dashboard._with(subs, credit) if one in (x[0], *x[1])]
        subs = [s for s in dict.fromkeys(s for d, some, _ in found for s in (d, *some)) if s]
    elif one:
        subs = [s for s in subs if s == one]
    if q.get('half') in ('debit', 'credit'):  # side is the tab the page is on
        subs = [s for s in subs if (s in credit) == (q['half'] == 'credit')]
    return subs, credit


def _open(home, c, q, subs, by_doc, most):
    """The open items. With but, a list of names, those of a field that are called otherwise: what the Dashboard puts together as one row. With
    group='review' each has its review comment beside its final remark."""
    age, today, young = q.get('age') or '', years.age_day(c, q.get('asat')), q.get('young') or 'split'
    if age and age not in dashboard.AGES:
        raise ValueError('Choose one of the ages.')
    with dashboard._Open(dashboard._facts(home, c), subs) as here:
        named = {(p, g): reports.bucket(g, p, today, True)[0] for p, g in here.ask('DISTINCT period,gl', by_doc)}
        tail, args = 'WHERE true', []
        for field in FIELDS:
            if not q.get(field) or field == 'of':
                continue
            column, called = _named(c, field)
            but = set(q['but']) if isinstance(q.get('but'), list) and field != 'review' and (field == 'comment' or not q.get('comment')) else None
            keys = [v for (v,) in here.ask(f'DISTINCT {column}', by_doc) if (called(v) not in but if but is not None else called(v) == q[field])]
            tail, args = tail + f' AND {column} IN (SELECT unnest(CAST(? AS VARCHAR[])))', [*args, keys]
        if age:
            tail, args = tail + ' AND period||chr(31)||gl IN (SELECT unnest(CAST(? AS VARCHAR[])))', [*args, [f'{p}\x1f{g}' for (p, g), a in named.items() if a in dashboard.AGES[age]]]
        source = here.docs if by_doc else here.lines
        total, aed = here.db.execute(f'SELECT count(*),coalesce(sum(v),0) FROM {source} {tail}', args).fetchone()
        rows = here.db.execute(f"SELECT k,sub,period,inv,{'n' if by_doc else '1'},v,remark,gl FROM {source} {tail} ORDER BY abs(v) DESC,sub,k LIMIT {int(most)}", args).fetchall()
    money = lambda v: str(e.from_cents(int(v)))
    beside = review.Rules(c).text if q.get('group') == 'review' else None
    return dict(headers=OPEN_ITEMS + ((review.NAME,) if beside else ()), rows=[[k, sub, period, inv, n, money(v), text or dashboard.BLANK, dashboard._aged(young, named[period, gl]), *([beside(text)] if beside else [])] for k, sub, period, inv, n, v, text, gl in rows],
                total=total, aed=money(aed), unit='documents' if by_doc else 'lines')


def _few(headers, rows, most, aed=None):
    return dict(headers=headers, rows=[list(r) for r in rows[:most]], total=len(rows), aed=aed)


def _pending(c, some, slp, most):
    where = f"FROM item WHERE state='pending' AND (coalesce(branch,'')='SLP')={int(slp)} AND sub IN ({some})"
    total, aed = c.execute(f"SELECT count(*),coalesce(sum({e.cents('aed')}),0) {where}").fetchone()
    rows = c.execute(f"SELECT coalesce(inv,''),sub,period,coalesce(ofdoc,''),coalesce(ccy,''),fc,aed,coalesce(remarks,'') {where} ORDER BY abs({e.cents('aed')}) DESC,id LIMIT {int(most)}").fetchall()
    return dict(headers=('Invoice', 'Subnominal', 'Period', 'OF DOC', 'Currency', 'Entered value', 'AED', 'Final remarks'), rows=[list(r) for r in rows], total=total, aed=str(e.from_cents(aed)))


def _ready(home, c, subs, most):
    subs = [s for s in subs if s not in sides.off(c, 'reco')]
    with dashboard._Open(dashboard._facts(home, c), subs) as here:
        rows = dashboard.ready_documents(here)
    money = lambda v: str(e.from_cents(int(v)))
    return _few(('Document', 'Subnominal', 'Reconciles', 'Lines', 'Debit AED', 'Credit AED', 'Net AED'), [[k, sub, READY[what], n, money(plus), money(minus), money(plus + minus)] for sub, k, what, n, plus, minus in rows if what in READY], most)


def _both(home, c, subs, credit, most):
    """The documents that are open on the debit and on the credit side."""
    debit, other = ([s for s in subs if (s in credit) == x] or [''] for x in (False, True))
    with dashboard._Open(dashboard._facts(home, c), subs) as here:
        own = lambda some: f"sub IN ({','.join(map(dashboard._lit, some))})"
        found = here.db.execute(f"""SELECT k,CAST(sum(v) FILTER ({own(debit)}) AS BIGINT) AS d,CAST(sum(v) FILTER ({own(other)}) AS BIGINT) AS c FROM {here.lines} WHERE NOT pending GROUP BY k
            HAVING bool_or({own(debit)}) AND bool_or({own(other)}) ORDER BY abs(sum(v)) DESC,k""").fetchall()
    money = lambda v: str(e.from_cents(int(v)))
    return _few(('Document', 'Debit AED', 'Credit AED', 'Net AED'), [[k, money(d), money(x), money(d + x)] for k, d, x in found], most, money(sum(d + x for _, d, x in found)))


def _gap(c, subs, most, every):
    found = of_gap.figures(c)
    rows = [[s, found[s]['last'], str(e.round2(found[s]['closing'])), str(e.round2(found[s]['open'])), str(e.round2(found[s]['closing'] - found[s]['open']))] for s in subs if s in found and (every or found[s]['closing'] != found[s]['open'])]
    return _few(('Subnominal', 'Released to', 'OF balance AED', 'Open AED', 'Difference AED'), rows, most, str(sum((Decimal(r[4]) for r in rows), e.ZERO)))


def _balances(c, subs, some, most):
    have = balances.held(c)
    rows = [[r['sub'], r['last'], pool.next_month(r['last'])] for r in c.execute(f'SELECT sub,last FROM scope WHERE active=1 AND sub IN ({some}) ORDER BY sub')]
    return _few(('Subnominal', 'Released to', 'Month without an OF balance'), [r for r in rows if (r[0], r[2]) not in have], most)


def _runs(home, c, subs, most):
    """How far each subnominal is reconciled by document, those to be reconciled first at the top."""
    import reco_month
    subs = [s for s in subs if s not in sides.off(c, 'reco')]
    with dashboard._Open(dashboard._facts(home, c), subs) as here:
        ready = {s: sum(x[k] for k in ('one', 'others', 'pairs')) for s, x in dashboard.ready(here).items()}
    rows = [[s, x['month'], x['added'][:10], x['done'], x['at'][:10], x['by'], ready.get(s, 0), 'Reconcile first' if x['later'] and ready.get(s) else 'Nothing to reconcile' if x['later'] else 'Done' if x['done'] else 'Only the opening'] for s, x in reco_month.listing(c, subs).items()]
    return _few(('Subnominal', 'Latest month in the pool', 'Added on', 'Reconciled to month', 'Last reconciliation', 'By', 'Documents ready now', 'State'), sorted(rows, key=lambda r: (r[7] != 'Reconcile first', len(r[0]), r[0])), most)


def _released(c, subs, most):
    """The month each subnominal is released to, with its balance in OF, those behind the others first."""
    credit, have, moved = sides.credits(c), balances.held(c), movement.series(c, subs)
    rows = []
    for s, last in c.execute(f"SELECT sub,last FROM scope WHERE active=1 AND sub IN ({','.join('?' * len(subs))}) ORDER BY last,length(sub),sub", subs):
        x, next_ = [r for r in moved[s]['rows'] if r['state'] == 'released'], pool.next_month(last)
        money = lambda v: str(e.from_cents(v))
        rows.append([s, 'Credit' if s in credit else 'Debit', last, x[-1]['at'][:10] if x else 'Opening', money(x[-1]['moved']) if x else '', money(x[-1]['closing'] if x else moved[s]['balance']), next_, 'Loaded' if (s, next_) in have else 'Missing'])
    return _few(('Subnominal', 'Side', 'Released to', 'Added on', 'Movement AED', 'OF balance AED', 'Next month', 'OF balance of it'), rows, most)


def _matched(c, q, some, most):
    where, args, but = f'FROM offset_batch WHERE sub IN ({some})', [], q.get('but')
    if q.get('month'):
        names = list(but) if isinstance(but, list) else [q['month']]
        where, args = where + f" AND substr(day,1,7) {'NOT ' if isinstance(but, list) else ''}IN ({','.join('?' * len(names))})", names
    total = c.execute('SELECT count(*) ' + where, args).fetchone()[0]
    rows = c.execute(f"SELECT coalesce(doc,''),sub,day,coalesce(mode,''),coalesce(residual,'0.00'),coalesce(impact,'0.00'),coalesce(reason,''),coalesce(actor,'') {where} ORDER BY day DESC,rowid DESC LIMIT {int(most)}", args).fetchall()
    return dict(headers=('Document or groups', 'Subnominal', 'Reconciled on', 'Way', 'Difference AED', 'Exchange impact AED', 'Reason', 'By'), rows=[list(r) for r in rows], total=total, aed=None)


def items(home, q, off=(), most=SHOWN):
    """q: as dashboard.read(), with one or more of remark, month, of (a subnominal), account, source, half (debit or credit) and age; or what, one of WHAT."""
    _, kind, pick, given, by_doc = dashboard._asked(q, off)
    if kind == 'impact':
        with dashboard._impact(home, q, off) as (files, today, young, _):
            return impact.items(files, q, today, young, most)
    what = q.get('what') or ''
    if what and (what not in WHAT or WHAT[what][0] in off):
        raise ValueError('Choose one of the listed figures.')
    with sides.whole(), closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        subs, credit = _chosen(c, q, pick, given)
        some = ','.join(map(dashboard._lit, subs)) or 'NULL'
        if not what:
            return _open(home, c, q, subs, by_doc, most)
        if what in ('waiting', 'manual'):
            out = _pending(c, some, what == 'manual', most)
        elif what == 'ready':
            out = _ready(home, c, subs, most)
        elif what == 'both':
            out = _both(home, c, subs, credit, most)
        elif what == 'gap':
            out = _gap(c, subs, most, bool(q.get('of')))
        elif what == 'runs':
            out = _runs(home, c, subs, most)
        elif what == 'released':
            out = _released(c, subs, most)
        elif what == 'moved':
            rows = movement.lines(c, subs, q.get('month') or '', q.get('since') or '')
            moved = [Decimal(r[4]) for r in rows if r[4]]
            out = dict(_few(movement.HEAD, rows, most, str(sum(moved, e.ZERO))), total=len(moved))
        elif what == 'balances':
            out = _balances(c, subs, some, most)
        elif what == 'matched':
            out = _matched(c, q, some, most)
        elif what == 'entries':
            out = _few(('Entry', 'Subnominal', 'Month', 'Final remarks', 'Documents', 'Lines', 'Debit AED', 'OF document', 'By', 'On'),
                       c.execute(f"SELECT id,sub,month,remark,docs,lines,debit,ref,actor,substr(at,1,10) FROM entry WHERE {entries.WAITS} AND sub IN ({some}) ORDER BY at DESC,id").fetchall(), most)
        elif what == 'proposals':
            out = _few(('Document', 'Subnominal', 'Difference AED'), c.execute(f"SELECT doc,sub,residual FROM offset_proposal WHERE state='pending' AND sub IN ({some}) ORDER BY sub,doc").fetchall(), most)
        else:
            operations.prepare(c)
            out = _few(('Code', 'Subnominal', 'Period', 'AED', 'Lines', 'Reason', 'By', 'On'), c.execute(f"SELECT code,sub,period,amount,lines,reason,actor,substr(at,1,10) FROM manual_impact WHERE state='waiting' AND sub IN ({some}) ORDER BY at DESC,code").fetchall(), most)
    return dict(out, unit=WHAT[what][1])


def export(home, q, dest, off=()):
    """All of what items() gives, as an Excel file. A download has the final remarks and not the review comment: the ones it stands for are told."""
    import report_style
    from pathlib import Path
    r, of, title = items(home, dict(q, group='remark'), off, 1_000_000), q.get('remark'), q.get('title')
    if q.get('review'):
        at = r['headers'].index('Final remarks')
        found = list(dict.fromkeys(x[at] for x in r['rows']))
        title, of = 'Open items by final remark', '; '.join(found[:20]) + (f' and {len(found) - 20} more' if len(found) > 20 else '')
    named = (('Figure', title), ('Final remarks', of), ('Comment', q.get('comment')), ('Month', q.get('month')), ('Subnominal', q.get('of')), ('Account', q.get('account')), ('Source', q.get('source')), ('Side', q.get('half')), ('Age', q.get('age')))
    facts = [*((name, value) for name, value in named if value), ('Listed', f'{r["total"]:,} {r["unit"]}'), *([('AED', Decimal(r['aed']))] if r['aed'] is not None else [])]
    at = [i for i, h in enumerate(r['headers']) if 'AED' in h or h == 'Entered value']
    number = lambda v: Decimal(v) if v not in (None, '') else None
    name = 'Details' if q.get('what') else 'Open items'
    with report_style.Book(dest, name, facts) as b:
        b.sheet(name, r['headers'], [[number(v) if i in at else v for i, v in enumerate(row)] for row in r['rows']], at)
    return Path(dest).name
