"""How large a difference may be: more for more lines, and once for a case an administrator allows.

There are two limits, each with an amount an administrator sets: the tolerance of Manual Reco (operations.maximum) and the difference with OF a month
is released with (of_gap.limit). Steps raise them by the number of lines: from 50 lines on another amount counts, from 200 on another, and so on.

A difference above the limit is a case. Who meets it asks for it with a reason; an administrator allows or refuses it, or allows their own at once.
What is allowed is this selection of lines, or this month of this draft, with this difference and nothing else: a line more or a new draft needs
a new case. It is used up by the offset or the release, whose ID it then keeps.
"""
import hashlib
import json
from contextlib import closing
from decimal import Decimal

import engine as e
import offsets

KINDS = {'manual': 'Manual Reco', 'release': 'Release of a month'}
STATES = {'waiting': 'Waits for an administrator', 'approved': 'Allowed', 'refused': 'Refused', 'used': 'Used', 'closed': 'Withdrawn'}
MOST_STEPS = 20
LARGEST = Decimal('1000000.00')
HEAD = ('Case', 'For', 'Subnominal', 'Month', 'Lines', 'Difference AED', 'Limit AED', 'Reason', 'Asked by', 'Asked (UTC)', 'State', 'Decided by', 'Answer', 'ID')


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS limit_step(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,steps TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute("""CREATE TABLE IF NOT EXISTS limit_case(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,sub TEXT NOT NULL,period TEXT NOT NULL DEFAULT '',lines INTEGER NOT NULL,amount TEXT NOT NULL,most TEXT NOT NULL,
        mark TEXT NOT NULL,items TEXT NOT NULL DEFAULT '[]',reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,state TEXT NOT NULL,decided_by TEXT NOT NULL DEFAULT '',decided_at TEXT NOT NULL DEFAULT '',
        answer TEXT NOT NULL DEFAULT '',code TEXT NOT NULL DEFAULT '')""")
    c.execute("CREATE INDEX IF NOT EXISTS limit_case_open ON limit_case(state) WHERE state IN ('waiting','approved','refused')")


# ---- the limits --------------------------------------------------------------------------------------

def base(c, kind):
    import of_gap
    import operations
    return operations.maximum(c) if kind == 'manual' else of_gap.limit(c)


def steps(c, kind):
    """[(from this number of lines, the largest difference)], the fewest lines first."""
    r = c.execute('SELECT steps FROM limit_step WHERE kind=? ORDER BY id DESC LIMIT 1', (kind,)).fetchone()
    return [(int(n), Decimal(v)) for n, v in json.loads(r[0])] if r else []


def most(c, kind, lines):
    """The largest difference for this number of lines."""
    out = base(c, kind)
    for n, v in steps(c, kind):
        if lines >= n:
            out = max(out, v)
    return out


def highest(c, kind):
    return max([base(c, kind), *(v for _, v in steps(c, kind))])


def read(home):
    with closing(offsets.connect(home)) as c:
        return {k: dict(name=name, base=str(base(c, k)), steps=[[n, str(v)] for n, v in steps(c, k)], history=[[_said(json.loads(s)), actor, at[:16], reason] for s, actor, at, reason in c.execute('SELECT steps,actor,at,reason FROM limit_step WHERE kind=? ORDER BY id DESC LIMIT 10', (k,))])
                for k, name in KINDS.items()}


def _said(some):
    return ', '.join(f'from {n:,} lines AED {Decimal(v):,.2f}' for n, v in some) or 'No steps'


def save(home, kind, given, reason, actor):
    from intake import reason_text
    reason = reason_text(reason)
    if kind not in KINDS or not isinstance(given, list) or len(given) > MOST_STEPS:
        raise ValueError(f'Enter at most {MOST_STEPS} steps.')
    out = []
    for row in given:
        n, v = (str(x).strip() for x in row)
        if not n and not v:
            continue
        if not n.isdigit() or not 2 <= int(n) <= 10_000_000:
            raise ValueError('Enter the number of lines a step begins with, 2 or more.')
        v = e.typed_money(v, 'largest difference')
        if not 0 <= v <= LARGEST:
            raise ValueError(f'Enter an amount from 0.00 to {LARGEST:,.2f}.')
        out.append((int(n), v))
    out.sort()
    if len({n for n, _ in out}) != len(out):
        raise ValueError('Two steps begin with the same number of lines.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        last = base(c, kind)
        for n, v in out:
            if v <= last:
                raise ValueError(f'A step has to allow more than the one before it: from {n:,} lines on more than AED {last:,.2f}.')
            last = v
        c.execute('INSERT INTO limit_step(kind,steps,reason,actor) VALUES(?,?,?,?)', (kind, json.dumps([[n, str(v)] for n, v in out]), reason, actor))
    return read(home)


# ---- a case above the limit --------------------------------------------------------------------------

def mark(rows):
    """What a selection of lines is known by: the lines and their amounts, in any order."""
    return hashlib.sha256(json.dumps(sorted((r['line_uid'], r['aed']) for r in rows)).encode()).hexdigest()


def approved(c, kind, sub, key):
    return c.execute("SELECT * FROM limit_case WHERE kind=? AND sub=? AND mark=? AND state='approved' ORDER BY id DESC LIMIT 1", (kind, sub, key)).fetchone()


def used(c, case, code):
    if case is not None:
        c.execute("UPDATE limit_case SET state='used',code=? WHERE id=?", (code, case['id']))


def ask(home, q, actor, admin, allowed=None):
    """q: kind; for manual the sub and ids of the lines, for release the run, sub and period of the draft. An administrator's own case is allowed at once."""
    from intake import reason_text
    kind, reason, sub = q.get('kind'), reason_text(q.get('reason')), e.normalize_sub(q.get('sub', ''))
    if kind not in KINDS:
        raise ValueError('Choose what the case is about.')
    if allowed is not None and sub not in allowed:
        raise ValueError('Subnominal is outside your assignments.')
    period, items = '', []
    if kind == 'release':
        lines, amount, period, key = _draft(home, q.get('run', ''), sub, q.get('period', ''))
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if kind == 'manual':
            items = json.loads(q.get('ids') or '[]')
            rows = c.execute("SELECT line_uid,aed FROM item WHERE sub=? AND state IN ('open','pending') AND line_uid IN (SELECT value FROM json_each(?))", (sub, json.dumps(items))).fetchall()
            if len(rows) != len(items) or len(rows) < 2:
                raise ValueError('Some selected lines are no longer open. Refresh your selection.')
            lines, amount, key = len(rows), sum((Decimal(r['aed']) for r in rows), e.ZERO), mark(rows)
        limit = most(c, kind, lines)
        if abs(amount) <= limit:
            raise ValueError(f'The difference of AED {amount:,.2f} is within the limit of AED {limit:,.2f}. Nobody has to allow it.')
        there = c.execute("SELECT * FROM limit_case WHERE kind=? AND sub=? AND mark=? AND state IN ('waiting','approved') ORDER BY id DESC LIMIT 1", (kind, sub, key)).fetchone()
        if there is None:
            c.execute("INSERT INTO limit_case(kind,sub,period,lines,amount,most,mark,items,reason,actor,state,decided_by,decided_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,CASE WHEN ? THEN datetime('now') ELSE '' END)",
                      (kind, sub, period, lines, str(amount), str(limit), key, json.dumps(items), reason, actor, 'approved' if admin else 'waiting', actor if admin else '', bool(admin)))
            there = c.execute('SELECT * FROM limit_case ORDER BY id DESC LIMIT 1').fetchone()
        elif admin and there['state'] == 'waiting':
            _decide(c, there['id'], True, reason, actor)
            there = c.execute('SELECT * FROM limit_case WHERE id=?', (there['id'],)).fetchone()
        return dict(case=there['id'], state=there['state'], said=STATES[there['state']])


def _draft(home, run, sub, period):
    """(lines, difference, period, mark) of a month in a draft."""
    import re

    import datastore
    period = e.period_key(period)
    file = datastore.area(home, 'exception-runs') / run / 'summary.json' if re.fullmatch('[a-f0-9]{32}', str(run)) else None
    row = next((r for r in json.loads(file.read_text(encoding='utf-8')) if r[:2] == [sub, period]), None) if file and file.is_file() else None
    if row is None or row[5] is None:
        raise ValueError('This draft is not there any more. Generate the month again.')
    return row[4], Decimal(row[5]) - Decimal(row[6]), period, f'{run} {period}'


def _decide(c, ident, yes, answer, actor):
    n = c.execute("UPDATE limit_case SET state=?,decided_by=?,decided_at=datetime('now'),answer=? WHERE id=? AND state='waiting'", ('approved' if yes else 'refused', actor, answer, ident)).rowcount
    if not n:
        raise ValueError('This case does not wait any more.')


def decide(home, ident, yes, answer, actor):
    from intake import reason_text
    answer = reason_text(answer)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        _decide(c, int(ident), yes, answer, actor)
    return dict(done=True)


def withdraw(home, ident, actor, admin):
    """Put a case away that is not used: by who asked for it, or by an administrator."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = c.execute("SELECT * FROM limit_case WHERE id=? AND state IN ('waiting','approved','refused')", (int(ident),)).fetchone()
        if r is None:
            raise ValueError('This case is closed already.')
        if not admin and r['actor'] != actor:
            raise ValueError('Only who asked for it, or an administrator, can put this case away.')
        c.execute("UPDATE limit_case SET state='closed' WHERE id=?", (r['id'],))
    return dict(done=True)


def _row(r):
    return [r['id'], KINDS[r['kind']], r['sub'], r['period'], r['lines'], r['amount'], r['most'], r['reason'], r['actor'], (r['at'] or '')[:16], STATES[r['state']], r['decided_by'], r['answer'], r['code']]


def cases(home, actor, admin, allowed=None):
    """The cases that wait, and the latest ones after them."""
    with closing(offsets.connect(home)) as c:
        rows = [r for r in c.execute("SELECT * FROM limit_case ORDER BY state='waiting' DESC,id DESC LIMIT 200") if admin or r['actor'] == actor or allowed is None or r['sub'] in allowed]
    return dict(headers=HEAD, rows=[_row(r) for r in rows], states=[r['state'] for r in rows], mine=[r['actor'] == actor for r in rows], waiting=sum(r['state'] == 'waiting' for r in rows))


def lines(home, ident, allowed=None):
    """What a case is about: its lines as they are now, for Manual Reco."""
    with closing(offsets.connect(home)) as c:
        r = c.execute('SELECT * FROM limit_case WHERE id=?', (int(ident),)).fetchone()
        if r is None or allowed is not None and r['sub'] not in allowed:
            raise ValueError('This case is not there.')
        ids = json.loads(r['items'])
        found = c.execute("SELECT line_uid,period,doc,inv,tag,branch,aed,remarks,comment,state FROM item WHERE line_uid IN (SELECT value FROM json_each(?)) ORDER BY doc,id", (json.dumps(ids),)).fetchall()
    return dict(case=r['id'], kind=r['kind'], sub=r['sub'], period=r['period'], amount=r['amount'], ids=ids, open=sum(x['state'] in ('open', 'pending') for x in found) == len(ids), aed={x['line_uid']: x['aed'] for x in found},
                headers=('Line ID', 'Period', 'Document', 'Invoice', 'Sale / Refund', 'Source', 'AED', 'Final remarks', 'Comment', 'State'), rows=[list(x) for x in found])


def todo(c, actor, admin):
    """What waits for a person: cases to decide (administrators), and their own that were decided."""
    pick = lambda where, args=(): [[r['id'], r['kind'], r['sub'], r['period'], r['lines'], r['amount'], r['actor'], r['answer']] for r in c.execute(f'SELECT * FROM limit_case WHERE {where} ORDER BY id', args)]
    return dict(decide=pick("state='waiting'") if admin else [], approved=pick("state='approved' AND actor=?", (actor,)), refused=pick("state='refused' AND actor=?", (actor,)))
