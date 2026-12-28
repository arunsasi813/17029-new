"""An opening that is entered as one amount, and the documents it is made of, uploaded later in full or in part.

When nobody has the breakup of an opening balance yet, register() enters the balance alone: one open line without a document, branch Opening
balance. It keeps the pool equal to OF from the first month on. add() puts the documents of a file into the pool and takes their total off
that line, as often as needed: what is left on it is what still has no documents. With the last of them it is gone. The balance of the
subnominal never changes by it. back() takes an upload out again, as long as nothing was done with its lines.

The line also comes into being when the file of an opening does not add up to the balance and the user takes the rest as one line
(pool.opening). It goes over into a new financial year like any open line, and its documents can be uploaded there.
"""
import hashlib
import json
from collections import OrderedDict
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal

import accounts
import engine as e
import opening_workbook as ow
import order_codes
import originals
import pool
import sides

BRANCH = 'Opening balance'
WHY = 'Opening balance without documents'
HEAD = ('Subnominal', 'Document Number', 'Invoice Number', 'OF DOC', 'Currency', 'Entered Value', 'Accounted Value (AED)', 'Branch', 'OF GL Date', 'Sale / Refund', 'Comment', 'Final remarks', 'Notes', 'Order code')
SHEET = 'Opening Items'


def prepare(c):
    """An upload: its lines are count lines of the pool from the ID first on. line: the Line ID of the opening line they were taken off."""
    c.execute('CREATE TABLE IF NOT EXISTS opening_part(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,line TEXT NOT NULL,first INTEGER NOT NULL,count INTEGER NOT NULL,aed TEXT NOT NULL,file TEXT NOT NULL,reason TEXT NOT NULL,'
              "actor TEXT NOT NULL,at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,back_by TEXT NOT NULL DEFAULT '',back_at TEXT NOT NULL DEFAULT '',back_reason TEXT NOT NULL DEFAULT '')")


def enter(c, sub, period, aed):
    """Within a save: the line for the part of an opening without documents."""
    return pool.insert(c, sub, period, BRANCH, '', '', '', 'AED', None, aed, WHY, '', 'open', WHY)


def _line(c, sub):
    """The line of a subnominal that waits for its documents, or None."""
    return c.execute("SELECT * FROM item WHERE sub=? AND branch=? AND doc='' AND state='open' ORDER BY id LIMIT 1", (sub, BRANCH)).fetchone()


def register(home, sub, period, closing_, actor):
    """Register the opening of a subnominal as one amount."""
    import operations
    import years
    sub, period, aed = e.normalize_sub(sub), e.period_key(period), ow.opening_amount(closing_)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        years.within(c, period, 'Open it')
        if c.execute('SELECT 1 FROM scope WHERE sub=?', (sub,)).fetchone():
            raise ValueError('Opening already registered for this subnominal.')
        if not operations.enabled(c, sub):
            raise ValueError('Inactive subnominal is read-only.')
        c.execute('INSERT INTO scope VALUES(?,?,1,?)', (sub, period, str(aed)))
        c.execute("INSERT INTO opening_history(sub,action,period,balance,reason,actor) VALUES(?,'register',?,?,?,?)", (sub, period, str(aed), 'Opening as one amount', actor))
        if aed:
            enter(c, sub, period, aed)
    return f'{sub} opening registered through {period} as one line of AED {aed:,.2f}. Upload its documents under Documents of an opening, all at once or in parts.' if aed else f'{sub} opening registered through {period} with AED 0.00.'


# ---- the documents ---------------------------------------------------------------------------------------

def listing(home, allowed=None):
    """The subnominals with such a line, or with uploads that were made for one."""
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN')
        only = lambda sub: allowed is None or sub in allowed
        rest = {r['sub']: r for r in c.execute("SELECT * FROM item WHERE branch=? AND doc='' AND state='open'" + sides.only(c), (BRANCH,)) if only(r['sub'])}
        parts = {}
        for r in c.execute('SELECT * FROM opening_part WHERE 1=1' + sides.only(c) + ' ORDER BY id DESC'):
            if only(r['sub']):
                parts.setdefault(r['sub'], []).append(r)
        out = []
        for sub in sorted({*rest, *parts}, key=lambda s: (len(s), s)):
            r, some = rest.get(sub), parts.get(sub, [])
            done = [x for x in some if not x['back_at']]
            uploaded = sum((Decimal(x['aed']) for x in done), e.ZERO)
            left = Decimal(r['aed']) if r else e.ZERO
            out.append(dict(sub=sub, period=r['period'] if r else '', line=r['line_uid'] if r else '', opening=str(e.round2(left + uploaded)), uploaded=str(e.round2(uploaded)), lines=sum(x['count'] for x in done), left=str(e.round2(left)),
                            parts=[dict(id=x['id'], file=x['file'], lines=x['count'], aed=x['aed'], actor=x['actor'], at=x['at'], reason=x['reason'], back=x['back_at'], back_by=x['back_by']) for x in some]))
        return out


def template(home, dest, allowed=None):
    """An Excel file for the documents of the openings that still lack some."""
    import report_style
    rows = [r for r in listing(home, allowed) if r['line']]
    if not rows:
        raise ValueError('No opening waits for its documents.')
    with closing(pool.db(home)) as c:
        remarks = [(r['text'],) for r in accounts.remarks(c)]
    with report_style.Book(dest, 'Documents of an opening', cover=False) as b:
        b.sheet(SHEET, HEAD, [[r['sub'], *[None] * (len(HEAD) - 1)] for r in rows], (5, 6), text=(0, 1, 2, 3, 4, 7, 8, 9, 10, 11, 12, 13))
        b.sheet('Still without documents', ('Subnominal', 'Opening month', 'Opening AED', 'Uploaded AED', 'Without documents AED'), [[r['sub'], r['period'], *(Decimal(r[k]) for k in ('opening', 'uploaded', 'left'))] for r in rows],
                (2, 3, 4), listed=False)
        b.sheet('How to', ('Step',), [('List the items the opening is made of, one on each row. All of them, or only those you have: the rest stays on the opening line and can be uploaded later.',),
                                      ('Several subnominals can be in one file.',), ('Each row needs a Document Number, an Invoice Number or an OF DOC, and its signed Accounted Value (AED).',),
                                      ('OF GL Date gives the age of an item. Without it the item is as old as the opening month.',),
                                      ('Sale / Refund: Sale, Refund, Others or blank. A Receivables row without a document waits for its breakup.',)], listed=False)
        b.sheet('Lists', ('Final remarks',), remarks, listed=False)
    return dict(name=dest.name, subs=len(rows))


def _rows(c, data):
    """The rows of a filled list, checked: [(row, subnominal, values as manual_month._row() gives them, order code)]."""
    import balances
    import manual_month
    names = [' '.join(str(h).split()).casefold() for h in data['headers']]
    at = {h: names.index(h.casefold()) for h in HEAD if h.casefold() in names}
    if lost := [h for h in ('Subnominal', 'Accounted Value (AED)') if h not in at]:
        raise ValueError(f"The list needs the column{'s' if len(lost) > 1 else ''} {' and '.join(lost)}, as in the template.")
    out, wrong = [], []
    number = lambda v: '' if not v.strip() else str(balances._money(v))
    for n, row in enumerate(data['rows'], 2):
        x = {h: str(row[i] if i < len(row) and row[i] is not None else '').strip() for h, i in at.items()}
        get = lambda h: x.get(h, '')
        if not any(v for h, v in x.items() if h != 'Subnominal'):
            continue  # a row of the template that nobody filled
        try:
            sub = e.normalize_sub(get('Subnominal'))
            r = manual_month._row(n, [get('Document Number'), get('Invoice Number'), get('OF DOC'), get('Currency'), number(get('Entered Value')), number(get('Accounted Value (AED)')), get('Branch'), get('OF GL Date'),
                                      get('Sale / Refund'), get('Comment'), get('Final remarks'), get('Notes'), '', ''])
            if r['branch'].casefold() == BRANCH.casefold():
                raise ValueError(f'use another Branch than {BRANCH}, which is the line these rows are taken off.')
            out.append((n, sub, dict(r, remark=accounts.canonical(c, r['notes'][1]) if r['notes'][1].strip() else ''), order_codes.clean(get('Order code'))))
        except ValueError as exc:
            wrong.append(f'Row {n}: {exc}')
    if wrong:
        raise ValueError('Nothing can be added. ' + ' '.join(wrong[:8]) + (f' And {len(wrong) - 8} more rows.' if len(wrong) > 8 else ''))
    if not out:
        raise ValueError('The list has no filled row.')
    return out


def _twice(c, sub, docs):
    """How many of the documents have an open line in the subnominal already."""
    c.execute('CREATE TEMP TABLE IF NOT EXISTS part_doc(doc TEXT PRIMARY KEY) WITHOUT ROWID')
    c.execute('DELETE FROM temp.part_doc')
    c.executemany('INSERT OR IGNORE INTO temp.part_doc VALUES(?)', ((d,) for d in docs if d))
    return c.execute("SELECT count(*) FROM temp.part_doc d WHERE EXISTS(SELECT 1 FROM item i WHERE i.sub=? AND i.state IN ('open','pending') AND i.doc=d.doc)", (sub,)).fetchone()[0]


def add(home, data, name, reason, actor, allowed=None, proof=None, path=None):
    """Put the documents of a list into the pool and take them off the opening lines. Without proof the list is only checked. data: the
    columns and rows of the list; name: how its lines are named; path: the file, which is kept as it came."""
    from intake import reason_text
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE' if proof else 'BEGIN')
        rows, by, wrong = _rows(c, data), OrderedDict(), []
        for x in rows:
            by.setdefault(x[1], []).append(x)
        lines, shown = {}, []
        for sub, some in by.items():
            r = _line(c, sub)
            if allowed is not None and sub not in allowed:
                wrong.append(f'{sub} is not one of your subnominals.')
            elif r is None:
                wrong.append(f'{sub} has no opening line without documents.')
            elif not c.execute('SELECT active FROM scope WHERE sub=?', (sub,)).fetchone()[0]:
                wrong.append(f'{sub} is inactive.')
            elif held := c.execute("SELECT entry FROM item_account WHERE line_uid=? AND entry<>''", (r['line_uid'],)).fetchone():
                wrong.append(f'The opening line of {sub} is in the entry {held[0]}. Cancel the entry first.')
            else:
                total = sum((x[2]['aed'] for x in some), e.ZERO)
                lines[sub] = r, total
                shown.append([sub, len(some), str(total), r['aed'], str(e.round2(Decimal(r['aed']) - total)), _twice(c, sub, {x[2]['doc'] for x in some})])
        if wrong:
            raise ValueError('Nothing can be added. ' + ' '.join(wrong[:8]))
        mark = hashlib.sha256(json.dumps([shown, [[n, sub, {k: str(v) for k, v in r.items()}, order] for n, sub, r, order in rows]], sort_keys=True).encode()).hexdigest()
        if not proof:
            return dict(headers=('Subnominal', 'Documents', 'Their total AED', 'Opening line now AED', 'Left without documents AED', 'Open already'), rows=shown, proof=mark, lines=len(rows), subs=list(by))
        if proof != mark:
            raise ValueError('The pool changed after the check. Check the list again.')
        reason, waits = reason_text(reason), lambda r: r['branch'].casefold() == 'receivables' and not r['doc']
        for sub, some in by.items():
            line, total = lines[sub]
            top, = c.execute(f'SELECT {pool.NEXT_ID}').fetchone()
            pool.insert_all(c, ((sub, line['period'], r['branch'], r['doc'], r['ofdoc'], r['inv'], r['ccy'], r['fc'], r['aed'], name, n, 'pending' if waits(r) else 'open', 'Awaiting breakup' if waits(r) else 'Opening balance',
                                 r['gl'], r['tag'], r['notes'][0], r['remark'], r['notes'][2]) for n, _, r, _ in some))
            made = [x[0] for x in c.execute('SELECT line_uid FROM item WHERE id>=? ORDER BY id', (top,))]
            order_codes.put(c, {uid: order for uid, (*_, order) in zip(made, some) if order}, actor)
            _set(c, line, Decimal(line['aed']) - total)
            c.execute('INSERT INTO opening_part(sub,line,first,count,aed,file,reason,actor) VALUES(?,?,?,?,?,?,?,?)', (sub, line['line_uid'], top, len(some), str(total), name, reason, actor))
            _tell(c, sub, line['period'], f'{len(some):,} documents, AED {total:,.2f}: {reason}', actor)
        if path:
            originals.keep(c, home, path, 'Documents of an opening', actor=actor)
    return dict(added=len(rows), rows=shown)


def _set(c, line, aed):
    """What is left on the opening line. Without an amount it is no longer in the pool."""
    c.execute('UPDATE item SET aed=?,state=?,reason=?,annotation_version=annotation_version+1 WHERE id=?', (str(e.round2(aed)), 'open' if aed else 'opening-retired', WHY if aed else 'Every document of the opening is there', line['id']))
    if not aed:
        c.execute('DELETE FROM item_account WHERE line_uid=?', (line['line_uid'],))


def _tell(c, sub, period, reason, actor):
    """In the history of the opening, which also says to an open screen that it changed."""
    balance = c.execute('SELECT balance FROM scope WHERE sub=?', (sub,)).fetchone()[0]
    c.execute("INSERT INTO opening_history(sub,action,period,balance,reason,actor) VALUES(?,'documents',?,?,?,?)", (sub, period, balance, reason[:500], actor))


def sub_of(home, ident):
    with closing(pool.db(home)) as c:
        r = c.execute('SELECT sub FROM opening_part WHERE id=?', (_number(ident),)).fetchone()
        if r is None:
            raise ValueError('This upload is no longer in the list. Refresh it.')
        return r[0]


def _number(ident):
    if not str(ident or '').isdigit():
        raise ValueError('Choose an upload of the list.')
    return int(ident)


def back(home, ident, reason, actor, allowed=None):
    """Take the lines of an upload out of the pool and put their total back on the opening line."""
    from intake import reason_text
    reason = reason_text(reason)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = c.execute("SELECT * FROM opening_part WHERE id=? AND back_at=''", (_number(ident),)).fetchone()
        if r is None:
            raise ValueError('This upload was taken back already.')
        if allowed is not None and r['sub'] not in allowed:
            raise ValueError('The upload is outside your assigned subnominals.')
        where, args = 'id BETWEEN ? AND ? AND sub=?', (r['first'], r['first'] + r['count'] - 1, r['sub'])
        n, free, fils = c.execute(f"SELECT count(*),sum(state IN ('open','pending') AND parent IS NULL AND NOT coalesce(split,0) AND line_uid NOT IN (SELECT line_uid FROM item_account WHERE entry<>'')),"
                                  f"sum({e.cents('aed')}) FROM item WHERE {where}", args).fetchone()
        if n != r['count'] or free != n or e.from_cents(fils) != Decimal(r['aed']):
            raise ValueError('Lines of this upload were reconciled, split, changed or put into an entry. Undo that first.')
        line = c.execute('SELECT * FROM item WHERE line_uid=?', (r['line'],)).fetchone()
        if line is None or line['state'] not in ('open', 'opening-retired') or c.execute("SELECT 1 FROM item_account WHERE line_uid=? AND entry<>''", (r['line'],)).fetchone():
            raise ValueError('The opening line itself was reconciled or put into an entry. Undo that first.')
        for table in ('item_account', 'order_code', 'line_more', 'annotation_audit'):
            c.execute(f'DELETE FROM {table} WHERE line_uid IN (SELECT line_uid FROM item WHERE {where})', args)
        c.execute(f'DELETE FROM item WHERE {where}', args)
        _set(c, line, Decimal(line['aed']) + Decimal(r['aed']))
        c.execute('UPDATE opening_part SET back_by=?,back_at=?,back_reason=? WHERE id=?', (actor, datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'), reason, r['id']))
        _tell(c, r['sub'], line['period'], f"{r['count']:,} documents taken back, AED {Decimal(r['aed']):,.2f}: {reason}", actor)
    return dict(sub=r['sub'], lines=r['count'], aed=r['aed'])


# ---- the operations -----------------------------------------------------------------------------------------

def _template(b, q, perms, allowed):
    dest = b._dialog(save=True, filename='17029_Opening_Documents.xlsx')
    return b._start(template, b._data, b._xlsx_path(dest), allowed) if dest else None


def _check(b, q, perms, allowed):
    """A file, or cells pasted from Excel with their headings."""
    import lookup
    text, path = str(q.get('text') or ''), None
    if not text.strip():
        path = b._dialog(slot='Documents of an opening')
        if not path:
            return None

    def look():
        with b._lock:
            b._files.pop('opening part', None)
        data = lookup.read_file(path, SHEET) if path else lookup.read_text(text)
        name = path.name if path else 'Pasted opening items'
        found = add(b._data, data, name, '', b._actor, allowed)
        with b._lock:
            b._files['opening part'] = dict(data=data, name=name, path=path, proof=found['proof'], subs=found['subs'])
        return dict(found, name=name)
    return b._start(look)


def _add(b, q, perms, allowed):
    with b._lock:
        held = b._files.get('opening part')
    if not held or held['proof'] != q.get('proof'):
        raise ValueError('Check the list first.')
    return b._start(add, b._data, held['data'], held['name'], q.get('reason', ''), b._actor, allowed, held['proof'], held['path'])


OPS = {
    'part-list': lambda b, q, perms, allowed: listing(b._data, allowed),
    'part-template': _template, 'part-file': _check, 'part-add': _add,
    'part-back': lambda b, q, perms, allowed: b._start(back, b._data, q.get('id'), q.get('reason', ''), b._actor, allowed),
    'opening-total': lambda b, q, perms, allowed: b._start(register, b._data, q.get('sub', ''), q.get('period', ''), q.get('closing', ''), b._actor),
}
