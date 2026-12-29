"""The difference between OF and the Exception Pool: what it is made of, and an Exchange Impact line for it.

The closing balance in OF less the open lines of a subnominal has up to five parts:
  monthly      differences accepted without a line when a month was released
  offset       differences of reconciliations saved without a line
  waiting      differences of manual reconciliations that wait to be posted (operations.py)
  twice        lines an earlier version left in the pool when a split was undone (split.twice)
  unexplained  anything else; it should be 0.00
post() adds an Exchange Impact line for the parts chosen, so the pool agrees with OF again, and
marks what the line stands for: reopening a reconciliation it covers takes its share back.
For lines that count twice it adds nothing: they are taken out.
take_back() undoes a line that was added by mistake.

A month whose draft differs from OF is released with such a line too (pool.release), up to the
limit an administrator sets here.
"""
import hashlib
import json
import zlib
from contextlib import closing
from datetime import date
from decimal import Decimal

import accounts
import engine as e
import generation as g
import gl_dates
import offsets
import operations
import pool
import split
import sides

MOST = Decimal('100000000')
KINDS = {
    'monthly': 'Accepted without a line when a month was released',
    'offset': 'Reconciliations saved without a line',
    'waiting': 'Manual reconciliations waiting to be posted',
    'twice': 'Lines counted twice after a split was undone',
    'unexplained': 'Not explained',
}
HEAD = ('What it is', 'Cases', 'OF minus pool AED', 'Details')
POST_HEAD = ('Number', 'Posted', 'What it is', 'Exchange Impact AED', 'Line ID', 'By', 'Reason', 'State')
LIST_HEAD = ('Subnominal', 'Closed up to', 'OF closing AED', 'Open pool AED', 'OF minus pool AED', 'Of this not explained AED')


def prepare(c):
    # detail: the months or reconciliation groups the line stands for (_pack), for reopening and taking back.
    c.execute("CREATE TABLE IF NOT EXISTS gap_post(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,kind TEXT NOT NULL,period TEXT NOT NULL,amount TEXT NOT NULL,line_uid TEXT NOT NULL,detail BLOB NOT NULL,actor TEXT NOT NULL,"
              "reason TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,back_by TEXT NOT NULL DEFAULT '',back_at TEXT NOT NULL DEFAULT '',back_reason TEXT NOT NULL DEFAULT '')")
    c.execute('CREATE TABLE IF NOT EXISTS gap_limit(id INTEGER PRIMARY KEY,maximum TEXT NOT NULL,actor TEXT NOT NULL,reason TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def _pack(values):
    return zlib.compress(json.dumps(values).encode(), 9)


def _unpack(detail):
    return json.loads(zlib.decompress(detail))


# ---- the limit for a month ---------------------------------------------------------------------------

def limit(c):
    """The largest difference a month can be released with."""
    r = c.execute('SELECT maximum FROM gap_limit ORDER BY id DESC LIMIT 1').fetchone()
    return Decimal(r[0]) if r else g.REVIEW_LIMIT


def limit_info(home):
    with closing(pool.db(home)) as c:
        return dict(maximum=str(limit(c)), default=str(g.REVIEW_LIMIT), history=[list(r) for r in c.execute('SELECT maximum,actor,substr(at,1,16),reason FROM gap_limit ORDER BY id DESC LIMIT 10')])


def save_limit(home, value, reason, actor):
    from intake import reason_text
    reason, value = reason_text(reason), e.typed_money(str(value).strip(), 'largest difference')
    if not 0 <= value <= MOST:
        raise ValueError(f'Enter an amount from 0.00 to {MOST:,.2f}.')
    with closing(pool.db(home)) as c, c:
        c.execute('INSERT INTO gap_limit(maximum,actor,reason) VALUES(?,?,?)', (str(value), actor, reason))
    return limit_info(home)


# ---- what the difference is made of ------------------------------------------------------------------

NO_LINE = "FROM offset_group WHERE unrepresented NOT IN ('0','0.00') AND NOT EXISTS(SELECT 1 FROM group_reversal WHERE child=offset_group.id)"


def figures(c, sub='', held=None):
    """{subnominal: dict(last, active, closing, open, and an amount for each of KINDS)}, OF minus pool.

    held: the open balances when the caller has them already, {subnominal: cents}.
    """
    only, args = (' AND sub=?', (sub,)) if sub else (sides.only(c), ())
    out = {r['sub']: dict(last=r['last'], active=r['active'], closing=Decimal(r['balance']), open=e.ZERO, **dict.fromkeys(KINDS, e.ZERO)) for r in c.execute('SELECT * FROM scope WHERE 1=1' + only, args)}
    if held is None:
        held = dict(c.execute(f"SELECT sub,sum({e.cents('aed')}) FROM item WHERE state IN ('open','pending')" + only + ' GROUP BY sub', args).fetchall())
    for s, cents in held.items():
        if s in out:
            out[s]['open'] = e.from_cents(cents)
    for s, v in c.execute("SELECT sub,residual FROM variance_release WHERE mode='no-line'" + only, args):
        out[s]['monthly'] += Decimal(v)
    for s, v in c.execute(f'SELECT sub,unrepresented {NO_LINE}' + only, args):
        out[s]['offset'] += Decimal(v)
    for s, v in operations.waiting(c, sub).items():
        out[s]['waiting'] += v
    for s, v in split.twice(c, sub).items():
        if s in out:
            out[s]['twice'] -= sum((Decimal(r['aed']) for r in v['live']), e.ZERO)
    for x in out.values():
        x['unexplained'] = x['closing'] - x['open'] - x['monthly'] - x['offset'] - x['waiting'] - x['twice']
    return out


def _few(names):
    return ', '.join(names[:6]) + (f' and {len(names) - 6:,} more' if len(names) > 6 else '')


def _parts(c, sub, x):
    """{kind: [amount, what it stands for, words]} of a subnominal, without those that are 0.00 and have no case."""
    months = c.execute("SELECT period,residual FROM variance_release WHERE mode='no-line' AND sub=? ORDER BY period", (sub,)).fetchall()
    groups = [r[0] for r in c.execute(f'SELECT id {NO_LINE} AND sub=? ORDER BY id', (sub,))]
    wait = [r[0] for r in c.execute("SELECT code FROM manual_impact WHERE sub=? AND state='waiting' ORDER BY rowid", (sub,))]
    double = [r['line_uid'] for r in split.twice(c, sub).get(sub, {}).get('live', ())]
    listed = ', '.join(f'{accounts.month_text(p)} {Decimal(v):,.2f}' for p, v in months[:6]) + (f' and {len(months) - 6:,} more' if len(months) > 6 else '')
    out = {'monthly': [x['monthly'], [p for p, _ in months], listed], 'offset': [x['offset'], groups, f'{len(groups):,} documents offset without a line' if groups else ''],
           'waiting': [x['waiting'], wait, _few(wait)],
           'twice': [x['twice'], double, _few(double) + ': the parts of a line that is back in the pool as a whole' if double else ''],
           'unexplained': [x['unexplained'], [], 'OF closing less the open lines and the differences above']}
    return {k: v for k, v in out.items() if v[0] or v[1]}


def _of(c, sub, allowed):
    sub = e.normalize_sub(sub)
    if allowed is not None and sub not in allowed:
        raise ValueError('Subnominal is outside your assignments.')
    x = figures(c, sub).get(sub)
    if not x:
        raise ValueError(f'{sub} has no Exception Pool yet.')
    return sub, x


def _proof(sub, x, parts):
    return hashlib.sha256(json.dumps([sub, x['last'], str(x['closing']), str(x['open']), {k: [str(v[0]), v[1]] for k, v in parts.items()}], sort_keys=True).encode()).hexdigest()


def read(home, sub, allowed=None):
    """One subnominal: its difference with OF by part, and the lines added for it before."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        sub, x = _of(c, sub, allowed)
        parts = _parts(c, sub, x)
        posted = []
        for r in c.execute('SELECT p.*,i.state AS now FROM gap_post p LEFT JOIN item i ON i.line_uid=p.line_uid WHERE p.sub=? ORDER BY p.id DESC LIMIT 20', (sub,)):
            if r['kind'] == 'twice':
                posted.append([r['id'], r['at'][:10], KINDS['twice'], '', '', r['actor'], r['reason'], 'Taken out: ' + _few(_unpack(r['detail']))])
                continue
            state = f'Taken back: {r["back_reason"]}' if r['back_at'] else {'open': 'Open in the pool', 'offset': 'Offset', 'superseded': 'Split'}.get(r['now'], r['now'] or '')
            posted.append([r['id'], r['at'][:10], KINDS[r['kind']], r['amount'], r['line_uid'], r['actor'], r['reason'], state])
        most = limit(c)
    return dict(sub=sub, last=x['last'], active=bool(x['active']), closing=str(x['closing']), open=str(x['open']), gap=str(x['closing'] - x['open']), limit=str(most),
                headers=HEAD, keys=list(parts), rows=[[KINDS[k], len(v[1]), str(v[0]), v[2]] for k, v in parts.items()], proof=_proof(sub, x, parts), post_headers=POST_HEAD, posted=posted)


def listing(home, allowed=None):
    """The subnominals whose pool differs from OF."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        found = figures(c)
    rows = [[s, accounts.month_text(x['last']), str(x['closing']), str(x['open']), str(x['closing'] - x['open']), str(x['unexplained'])] for s, x in sorted(found.items()) if x['active'] and (x['closing'] != x['open'] or x['twice']) and (allowed is None or s in allowed)]
    return dict(headers=LIST_HEAD, rows=rows)


# ---- the Exchange Impact line ------------------------------------------------------------------------

def post(home, sub, kinds, reason, actor, allowed=None, admin=False, proof=None):
    """Add an Exchange Impact line for each part chosen, as shown by read(); lines that count twice are taken out instead."""
    from intake import reason_text
    reason, kinds = reason_text(reason), [k for k in KINDS if k in kinds]
    if not kinds:
        raise ValueError('Choose what to add a line for.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        sub, x = _of(c, sub, allowed)
        period, parts = offsets.active(c, sub), _parts(c, sub, x)
        if _proof(sub, x, parts) != proof:
            raise ValueError('The pool changed since the difference was shown. Open it again.')
        kinds = [k for k in kinds if k in parts]
        if not kinds:
            raise ValueError('There is no difference to add a line for.')
        most = limit(c)
        if 'unexplained' in kinds and abs(parts['unexplained'][0]) > most and not admin:
            raise ValueError(f'The part that is not explained is more than AED {most:,.2f}. An administrator can add its line, once the reason is known.')
        rows, out = [], 0
        for kind in kinds:
            amount, stands, words = parts[kind]
            if kind == 'twice':
                out = len(split.take_out(c, sub, reason, actor))
                c.execute('INSERT INTO gap_post(sub,kind,period,amount,line_uid,detail,actor,reason) VALUES(?,?,?,?,?,?,?,?)', (sub, kind, period, str(amount), '', _pack(stands), actor, reason))
                continue
            if kind == 'waiting':  # it has a register of its own
                done = operations.settle(c, sub, None, reason)
                rows.append([kind, done['amount'], done['line']])
                continue
            rows.append([kind, str(amount), _post(c, sub, period, kind, amount, stands, words, reason, actor)])
    return dict(sub=sub, rows=rows, total=str(sum((Decimal(r[1]) for r in rows), e.ZERO)), lines=sum(bool(r[2]) for r in rows), out=out)


def _post(c, sub, period, kind, amount, stands, words, reason, actor):
    uid = ''
    if amount:
        # As of the last reconciliation the differences come from, or of the end of the month OF was compared with.
        day = c.execute('SELECT max(day) FROM offset_group WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(stands),)).fetchone()[0] if kind == 'offset' else gl_dates.last_day(period)
        i = pool.insert(c, sub, period, 'Exchange Impact', '', '', '', 'AED', None, amount, 'Difference with OF', '', 'open', reason, gl_date=str(day or date.today()))
        uid = c.execute('SELECT line_uid FROM item WHERE id=?', (i,)).fetchone()[0]
        said = {'monthly': f'Monthly differences with OF: {words}', 'offset': f'Differences of reconciliations: {words}', 'unexplained': 'Difference between OF and the pool'}[kind]
        c.execute('UPDATE item SET comment=? WHERE line_uid=?', (said[:1000], uid))
    if kind == 'monthly':
        c.executemany("UPDATE variance_release SET mode='exchange' WHERE sub=? AND period=?", ((sub, p) for p in stands))
    elif kind == 'offset':  # the line stands for them, so reopening one adds a line that takes its share back
        c.executemany("UPDATE offset_group SET impact=unrepresented,unrepresented='0' WHERE id=?", ((k,) for k in stands))
        _batches(c, stands)
    c.execute('INSERT INTO gap_post(sub,kind,period,amount,line_uid,detail,actor,reason) VALUES(?,?,?,?,?,?,?,?)', (sub, kind, period, str(amount), uid, _pack(stands), actor, reason))
    return uid


def _batches(c, groups):
    """The reconciliations of these groups show the impact of their groups."""
    codes = {r[0] for k in groups for r in c.execute('SELECT code FROM offset_batch_member WHERE child=?', (k,))}
    for code in codes:
        both = [e.ZERO, e.ZERO]
        for impact, left in c.execute('SELECT impact,unrepresented FROM offset_group WHERE id IN (SELECT child FROM offset_batch_member WHERE code=?)', (code,)):
            both[0] += Decimal(impact); both[1] += Decimal(left)
        c.execute('UPDATE offset_batch SET impact=?,unrepresented=? WHERE id=?', (*map(str, both), code))


def sub_of(home, ident):
    with closing(pool.db(home)) as c:
        r = c.execute('SELECT sub FROM gap_post WHERE id=?', (int(ident) if str(ident).isdigit() else 0,)).fetchone()
    return [r[0]] if r else []


def take_back(home, ident, reason, actor, allowed=None):
    """Remove a line post() added: the difference it stood for shows again."""
    from intake import reason_text
    reason = reason_text(reason)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = c.execute('SELECT * FROM gap_post WHERE id=?', (int(ident) if str(ident).isdigit() else 0,)).fetchone()
        if not r or r['back_at']:
            raise ValueError('The posting was not found, or is taken back already.')
        if r['kind'] == 'twice':
            raise ValueError('Lines that counted twice were taken out. They cannot be put back.')
        sub, _ = _of(c, r['sub'], allowed)
        offsets.active(c, sub)
        stands = _unpack(r['detail'])
        if r['line_uid']:
            line = c.execute("SELECT i.id,i.state,coalesce(a.entry,'') entry FROM item i LEFT JOIN item_account a ON a.line_uid=i.line_uid WHERE i.line_uid=?", (r['line_uid'],)).fetchone()
            if not line or line['state'] != 'open' or line['entry']:
                raise ValueError(f'Line {r["line_uid"]} is not open any more' + (f': it is in entry {line["entry"]}' if line and line['entry'] else '') + '. Reopen or cancel that first.')
        if r['kind'] == 'offset':
            for k in stands:
                if c.execute('SELECT 1 FROM group_reversal WHERE child=?', (k,)).fetchone():
                    raise ValueError('A reconciliation this line stands for was reopened since, and its share is taken back already. The line has to stay.')
            c.executemany("UPDATE offset_group SET unrepresented=impact,impact='0.00' WHERE id=?", ((k,) for k in stands))
            _batches(c, stands)
        elif r['kind'] == 'monthly':
            c.executemany("UPDATE variance_release SET mode='no-line' WHERE sub=? AND period=?", ((sub, p) for p in stands))
        if r['line_uid']:
            c.execute('DELETE FROM item_account WHERE line_uid=?', (r['line_uid'],))
            c.execute("UPDATE item SET state='deleted',reason=? WHERE id=?", (f'Taken back: {reason}'[:500], line['id']))
        c.execute('UPDATE gap_post SET back_by=?,back_at=CURRENT_TIMESTAMP,back_reason=? WHERE id=?', (actor, reason, r['id']))
    return dict(sub=sub, amount=r['amount'])
