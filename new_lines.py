"""New lines in the Exception Pool that total zero: to move an amount from one document to another, or to write a document that is in no file.

They are open lines like any other. Since they total 0.00 in their subnominal and month, the pool agrees with OF as before. The lines that were
added together are remembered as a set, and can be taken back together while all of them are open and none is in an entry or split.
"""
import json
from contextlib import closing
from uuid import uuid4

import accounts
import engine as e
import more_notes
import offsets
import order_codes
import pool
import sides
import tagging

LIMIT = 2000
BRANCHES = ('Spreadsheet', 'SLP', 'CCD', 'Receivables', 'Exch docs-IT', 'Manual invoice')
SOURCE = 'New lines'
HEAD = ('Added on', 'Subnominal', 'Month', 'Lines', 'Moved AED', 'Reason', 'By', 'State')


def prepare(c):
    c.execute("CREATE TABLE IF NOT EXISTS zero_set(id TEXT PRIMARY KEY,sub TEXT NOT NULL,period TEXT NOT NULL,uids TEXT NOT NULL,plus TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,undone_by TEXT NOT NULL DEFAULT '',undone_at TEXT NOT NULL DEFAULT '')")


def check(c, rows, branch):
    """The lines as [document, invoice, currency, entered value, AED, tag, comment, final remark, notes, order code], checked. They total zero."""
    if branch not in BRANCHES:
        raise ValueError('Choose one of the listed sources.')
    if not isinstance(rows, list) or not 2 <= len(rows) <= LIMIT:
        raise ValueError(f'Enter 2 to {LIMIT:,} lines.')
    out = []
    for n, p in enumerate(rows, 1):
        if not isinstance(p, dict):
            raise ValueError('Enter the lines again.')
        t = {k: ' '.join(str(p.get(k) or '').split()) for k in ('doc', 'inv', 'ccy', 'fc', 'aed', 'tag', 'comment', 'remarks', 'notes', 'order')}
        if any(len(v) > (2000 if k in ('comment', 'notes') else 200) for k, v in t.items()):
            raise ValueError(f'Line {n}: a text is too long.')
        if not t['doc'] and not t['inv']:
            raise ValueError(f'Line {n}: enter a document or an invoice.')
        ccy = t['ccy'].upper() or 'AED'
        if not (len(ccy) == 3 and ccy.isalpha()):
            raise ValueError(f'Line {n}: enter the currency with three letters, for example USD.')
        try:
            aed, fc = e.typed_money(t['aed'], 'AED amount'), e.typed_money(t['fc'], 'entered value') if t['fc'] else None
        except ValueError as exc:
            raise ValueError(f'Line {n}: {exc}') from None
        if not aed:
            raise ValueError(f'Line {n}: the AED amount cannot be zero.')
        if ccy == 'AED':
            if fc is not None and fc != aed:
                raise ValueError(f'Line {n}: an AED line has one amount.')
            fc = aed
        elif fc is not None and (fc > 0) != (aed > 0):
            raise ValueError(f'Line {n}: the entered value and the AED amount have different signs.')
        tag = t['tag'].title()
        if tag not in ('', 'Sale', 'Refund', 'Others'):
            raise ValueError(f'Line {n}: use Sale, Refund, Others or blank.')
        out.append([t['doc'], t['inv'].upper(), ccy, fc, aed, tag, t['comment'], accounts.canonical(c, t['remarks']) if t['remarks'] else '', t['notes'], order_codes.clean(t['order'])])
    net = sum((r[4] for r in out), e.ZERO)
    if net:
        raise ValueError(f'The lines have to total AED 0.00. They total {net:,.2f}.')
    return out


def add(home, q, actor, allowed=None):
    """q: sub, period (a released month, by default the last one), branch, rows (JSON), reason."""
    from intake import reason_text
    reason, sub = reason_text(q.get('reason')), e.normalize_sub(q.get('sub', ''))
    if allowed is not None and sub not in allowed:
        raise ValueError('Subnominal is outside your assignments.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        last = offsets.active(c, sub)
        period = e.period_key(q['period']) if str(q.get('period') or '').strip() else last
        if period > last:
            raise ValueError(f'{sub} is released up to {last}. Choose that month or an earlier one.')
        rows, key, uids = check(c, json.loads(q.get('rows') or '[]'), q.get('branch') or BRANCHES[0]), 'ZERO-' + uuid4().hex, []
        for n, (doc, inv, ccy, fc, aed, tag, comment, remarks, notes, code) in enumerate(rows, 1):
            i = pool.insert(c, sub, period, q.get('branch') or BRANCHES[0], doc, '', inv, ccy, fc, aed, SOURCE, n, 'open', reason, tag=tag)
            c.execute('UPDATE item SET comment=?,remarks=?,notes=? WHERE id=?', (comment, remarks, notes, i))
            uids.append(c.execute('SELECT line_uid FROM item WHERE id=?', (i,)).fetchone()[0])
            if code:
                order_codes.put(c, {uids[-1]: code}, actor)
        plus = sum((r[4] for r in rows if r[4] > 0), e.ZERO)
        c.execute('INSERT INTO zero_set(id,sub,period,uids,plus,reason,actor) VALUES(?,?,?,?,?,?,?)', (key, sub, period, json.dumps(uids), str(plus), reason, actor))
        c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'", (sub,))
    return dict(set=key, sub=sub, period=period, lines=uids, count=len(uids), moved=str(plus))


def _live(c, r):
    """The lines of a set, when all of them can be taken back; else why not."""
    uids = json.loads(r['uids'])
    rows = c.execute('SELECT id,line_uid,state FROM item WHERE line_uid IN (SELECT value FROM json_each(?))', (json.dumps(uids),)).fetchall()
    if len(rows) != len(uids) or any(x['state'] != 'open' for x in rows):
        return None, 'Some of the lines are offset or split. Reopen or undo that first.'
    if any(tagging.held(c, u) for u in uids):
        return None, 'Some of the lines are in an entry. Cancel the entry first.'
    return rows, ''


def undo(home, ident, reason, actor, allowed=None):
    from intake import reason_text
    reason = reason_text(reason)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = c.execute("SELECT * FROM zero_set WHERE id=? AND undone_at=''", (str(ident or ''),)).fetchone()
        if r is None:
            raise ValueError('These lines were taken back already.')
        if allowed is not None and r['sub'] not in allowed:
            raise ValueError('Subnominal is outside your assignments.')
        offsets.active(c, r['sub'])
        rows, why = _live(c, r)
        if rows is None:
            raise ValueError(why)
        uids = [(x['line_uid'],) for x in rows]
        for table in ('item_account', 'order_code', more_notes.TABLE):
            c.executemany(f'DELETE FROM {table} WHERE line_uid=?', uids)
        c.executemany('DELETE FROM item WHERE id=?', [(x['id'],) for x in rows])
        c.execute("UPDATE zero_set SET undone_by=?,undone_at=CURRENT_TIMESTAMP,reason=reason||? WHERE id=?", (actor, ' | Taken back: ' + reason, r['id']))
        c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'", (r['sub'],))
    return dict(sub=r['sub'], count=len(rows))


def listing(home, sub=''):
    sub = e.normalize_sub(sub) if str(sub or '').strip() else ''
    with closing(offsets.connect(home)) as c:
        rows = c.execute(f"SELECT * FROM zero_set WHERE ? IN ('',sub){'' if sub else sides.only(c)} ORDER BY rowid DESC LIMIT 50", (sub,)).fetchall()
        live = {r['id']: not r['undone_at'] and _live(c, r)[0] is not None for r in rows}
    return dict(headers=HEAD, rows=[[r['at'][:16], r['sub'], r['period'], len(json.loads(r['uids'])), r['plus'], r['reason'], r['actor'], 'Taken back' if r['undone_at'] else 'In the pool' if live[r['id']] else 'In use'] for r in rows],
                ids=[r['id'] for r in rows], live=[live[r['id']] for r in rows], lines=[json.loads(r['uids']) for r in rows], branches=BRANCHES)


def sub_of(home, ident):
    with closing(offsets.connect(home)) as c:
        r = c.execute('SELECT sub FROM zero_set WHERE id=?', (str(ident or ''),)).fetchone()
    return r[0] if r else ''


OPS = {
    'new-lines': lambda b, q, perms, allowed: listing(b._data, q.get('sub', '')),
    'new-lines-add': lambda b, q, perms, allowed: b._start(lambda: add(b._data, q, b._actor, allowed)),
    'new-lines-undo': lambda b, q, perms, allowed: b._start(lambda: undo(b._data, q.get('set'), q.get('reason', ''), b._actor, allowed)),
}
