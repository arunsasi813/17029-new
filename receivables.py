"""Invoices of Receivables Pending, split into their documents on the screen, whole or in part.

The documents become open lines, as a breakup workbook or the CCD files would make them (pool.clear, split.from_ccd). What is not given to a
document stays pending as a line of its own, the rest, which can be split again later in any of the three ways. The steps are splits of
split.py, so the last one can be undone as long as its lines are open.

A document that is a receivable of the same sign in the pools already, or that is typed twice, is named first. It is only saved with a
reason, which stays with the split and in the comment of the line.
"""
import re
from collections import Counter
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import closed
import engine as e
import generation as g
import gl_dates
import more_notes
import offsets
import pool
import split

HEAD = ('Document', 'Found', 'Subnominal', 'Period', 'Invoice', 'AED', 'Line ID')
NAMED = 200  # of the documents that are there already


def key(doc):
    """How a document is compared: a ticket by its ten digits, with or without the airline code."""
    doc = str(doc or '').strip().upper()
    return doc[-10:] if re.fullmatch(r'\d{13}|\d{3}-\d{10}', doc) else doc


def _waiting(home, c, uid, allowed=None):
    r = split.line(home, c, uid, allowed)
    if r['state'] != 'pending':
        raise ValueError('This line does not wait for its documents. Split it under Exception Pool > Split a line.')
    return r


def top(c, r):
    """The invoice line of OF that r is the rest of, or r itself."""
    while r['parent']:
        above = c.execute('SELECT * FROM item WHERE id=?', (r['parent'],)).fetchone()
        if above is None or above['doc'] or above['branch'] != r['branch']:
            break
        r = above
    return r


def given(c, r):
    """Counter of (document, entered value) that were split off the invoice of the pending line r before."""
    before = Counter({(key(x[0]), Decimal(x[1])): x[2] for x in c.execute('SELECT doc,fc,n FROM ar_given WHERE line_uid IN (?,?)', (r['line_uid'], top(c, r)['line_uid']))})  # in an earlier year
    if not r['parent']:
        return before
    rows = c.execute('WITH RECURSIVE b(id) AS (VALUES(?) UNION SELECT i.id FROM b CROSS JOIN item i ON i.sub=? AND i.period=? AND i.parent=b.id) '
                     "SELECT i.doc,i.fc FROM b CROSS JOIN item i ON i.id=b.id WHERE i.doc<>'' AND i.state<>'superseded'", (top(c, r)['id'], r['sub'], r['period']))
    return before + Counter((key(doc), Decimal(fc)) for doc, fc in rows if fc not in (None, ''))


def without(rows, done, name):
    """rows without those of done (given()). name: (document, entered value) of a row."""
    done, out = Counter(done), []
    for row in rows:
        k = name(row)
        if done[k] > 0:
            done[k] -= 1
        else:
            out.append(row)
    return out


def read(home, uid, allowed=None):
    """A pending line for the screen: as split.read(), with how many documents were split off its invoice before."""
    out = split.read(home, uid, allowed)
    with closing(offsets.connect(home)) as c:
        r = _waiting(home, c, uid, allowed)
        out.update(done=sum(given(c, r).values()), whole=top(c, r)['aed'])
    return out


PENDING = ('Subnominal', 'Period', 'Invoice / Credit Note', 'OF DOC', 'OF GL Date', 'Currency', 'Entered value', 'Accounted AED', 'Pending reason', 'Document', 'Order code', 'Line ID', 'Comment', 'Final remarks', 'Notes', 'Source file', 'Source line', *more_notes.NAMES)


def export(home, q, dest):
    """The list of what is pending, all of it, as an Excel file: with the filters of the screen."""
    import order_codes
    import report_style
    import sides
    kind = q.get('kind', '')
    sql, args, sub, period, doc, _ = pool._listed(q.get('sub', ''), q.get('period', ''), True, q.get('doc', ''), order=q.get('order', ''), kind=kind)
    facts = [('Lines', {'': 'Receivables that wait for their documents', 'manual': 'Manual items of SLP that wait for their documents'}.get(kind, 'Manual items of SLP, also those with a ticket')), ('Subnominal', sub or 'All subnominals'), ('Period', period or 'All periods'),
             *([('Invoice or OF DOC', doc)] if doc else []), *([('Order code', q['order'])] if q.get('order', '').strip() else [])]
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        where = f"FROM item WHERE {sql}{'' if sub else sides.only(c)}"
        total, aed = c.execute(f"SELECT count(*),coalesce(sum({e.cents('aed')}),0) {where}", args).fetchone()
        facts += [('Lines listed', f'{total:,}'), ('AED', e.from_cents(aed))]

        def rows():
            for r in c.execute(f"SELECT sub,period,inv,ofdoc,gl_date,ccy,fc,aed,reason,doc,{order_codes.SQL.format('item.line_uid')},line_uid,comment,remarks,notes,filename,line,{','.join(more_notes.sql('item.line_uid'))} {where} ORDER BY sub,period,id", args):
                r = list(r)
                r[4] = gl_dates.text(r[4], r[1])
                r[6], r[7] = (Decimal(v) if v not in (None, '') else None for v in r[6:8])
                yield r
        if kind:
            with report_style.Book(dest, 'Manual items', facts) as b:
                b.sheet('Pending', PENDING, rows(), (6, 7))
            return Path(dest).name
        begun = _begun(c, f"SELECT * {where}", args)
        facts += [('Fully pending', f'{total - len(begun):,}'), ('Part updated', f'{len(begun):,}')]
        with report_style.Book(dest, 'Receivables Pending', facts) as b:
            b.sheet('Fully pending', PENDING, (r for r in rows() if r[11] not in begun), (6, 7))
            b.sheet('Part updated', (*PENDING[:8], *BEGUN, *PENDING[8:]), ([*r[:8], *begun[r[11]]['sums'], *r[8:]] for r in rows() if r[11] in begun), (*range(6, 8), *range(8, 8 + len(BEGUN) - 2)))
            b.sheet('Documents of part updated', DETAIL, ([x['of'][0], x['of'][1], x['of'][2], *d] for x in sorted(begun.values(), key=lambda x: x['of']) for d in x['docs']), (5, 6))
    return Path(dest).name


BEGUN = ('Invoice: entered value', 'Invoice: AED', 'Loaded: entered value', 'Loaded: AED', 'In cleaning: entered value', 'Not found yet: entered value', 'Documents loaded', 'Lines in cleaning')
DETAIL = ('Subnominal', 'Period', 'Invoice / Credit Note', 'Where', 'Document', 'Entered value', 'Accounted AED', 'Sale / Refund', 'Line ID or file')


def _begun(c, sql, args):
    """{Line ID: dict(of, sums, docs)} of the pending invoices of which some documents are known: loaded to the pool, or kept for cleaning."""
    import manual_invoices
    kept, out = manual_invoices.count(c), {}
    for r in c.execute(sql, args).fetchall():
        whole = top(c, r) if r['parent'] else r
        if whole['line_uid'] == r['line_uid'] and r['line_uid'] not in kept:
            continue
        docs = []
        if r['parent']:
            for x in c.execute('WITH RECURSIVE b(id) AS (VALUES(?) UNION SELECT i.id FROM b CROSS JOIN item i ON i.sub=? AND i.period=? AND i.parent=b.id) '
                               "SELECT i.doc,i.fc,i.aed,i.tag,i.line_uid,i.state FROM b CROSS JOIN item i ON i.id=b.id WHERE i.doc<>'' AND i.state<>'superseded' ORDER BY i.id", (whole['id'], r['sub'], r['period'])):
                docs.append(['In the pool, open' if x['state'] == 'open' else 'In the pool, reconciled', x['doc'], *(Decimal(v) if v not in (None, '') else None for v in (x['fc'], x['aed'])), x['tag'], x['line_uid']])
        for x in c.execute(f"SELECT doc,fc,aed,tag,file FROM {manual_invoices.TABLE} WHERE root=? AND state='kept' ORDER BY id", (whole['line_uid'],)) if whole['line_uid'] in kept else ():
            docs.append(['In cleaning', x['doc'], *(Decimal(v) if v not in (None, '') else None for v in (x['fc'], x['aed'])), x['tag'], x['file']])
        fc = lambda x: Decimal(x['fc'] or x['aed'])
        cleaning = sum((d[2] or e.ZERO for d in docs if d[0] == 'In cleaning'), e.ZERO)
        out[r['line_uid']] = dict(of=(r['sub'], r['period'], r['inv']), docs=docs, sums=[fc(whole), Decimal(whole['aed']), fc(whole) - fc(r), Decimal(whole['aed']) - Decimal(r['aed']), cleaning, fc(r) - cleaning,
                                  sum(d[0] != 'In cleaning' for d in docs), sum(d[0] == 'In cleaning' for d in docs)])
    return out


def suggest(home, uid, allowed=None):
    """The documents the official CCD files have for the invoice, without those split off before, with the AED shared as the invoice's.

    parts: [[document, entered value, AED, Sale / Refund, month of the file]]. complete: they add up to the line."""
    with closing(offsets.connect(home)) as c:
        r = dict(_waiting(home, c, uid, allowed))
        whole, done = dict(top(c, r)), given(c, r)
    if not r['inv'] or r['fc'] in (None, ''):
        raise ValueError('The line has no invoice or no entered value, so the CCD files cannot be searched for it.')
    found = {}
    with closing(e.db(home)) as c, g.CcdLines(home) as ccd:
        ccd.expect([(r['inv'], r['ccy'])])
        for f in g.ccd_files(c):
            for x in ccd.find(r['inv'], r['ccy'], f):
                found.setdefault(x['identity'], (x['doc'] or '', e.round2(x['billed']), x['tag'] or '', f['coverage']))
    rows = without(sorted(found.values(), key=lambda x: (x[3], x[0])), done, lambda x: (key(x[0]), x[1]))
    fc, aed = Decimal(whole['fc']), Decimal(whole['aed'])
    parts = [[doc, billed, e.round2(aed * billed / fc) if fc else billed, tag, month] for doc, billed, tag, month in rows]
    complete = bool(parts) and sum((p[1] for p in parts), e.ZERO) == Decimal(r['fc'])
    if complete:  # the largest takes the rounding, so that they add up to the AED of OF
        max(parts, key=lambda p: abs(p[2]))[2] += Decimal(r['aed']) - sum((p[2] for p in parts), e.ZERO)
    return dict(parts=[[doc, str(a), str(b), tag, month] for doc, a, b, tag, month in parts], complete=complete, more=max(0, len(parts) - split.LIMIT))


def there(home, c, parts, branch='Receivables'):
    """The documents of parts, as split.check() gives them, that are a receivable of the same sign already, as rows of HEAD. branch: SLP for a
    manual item. A ticket is in SLP for other reasons as well, so only a line of the same amount counts there."""
    mine, rows = {}, []
    for n, (doc, inv, _, aed, *_) in enumerate(parts, 1):
        if doc:
            mine.setdefault((key(doc), aed > 0), []).append((n, doc, inv, aed))
    for some in mine.values():
        if len(some) > 1:
            rows += [[doc, 'Typed on parts ' + ', '.join(str(x[0]) for x in some), '', '', inv, str(aed), ''] for _, doc, inv, aed in some[1:]]
    docs = sorted({k for k, _ in mine})
    with closed.Closed(home, c) as files:
        files.find(docs=[d for d in docs if d.isdigit() and len(d) == 10])
        for i in range(0, len(docs), 400):
            some = docs[i:i + 400]
            marks = ','.join('?' * len(some))
            for r in c.execute(f"SELECT doc,sub,period,inv,aed,line_uid,state FROM item WHERE branch='{branch}' AND state IN ('open','offset') AND (doc IN ({marks}) OR length(doc)>=13 AND substr(doc,-10) IN ({marks})) ORDER BY id", (*some, *some)):
                match = mine.get((key(r['doc']), Decimal(r['aed']) > 0))
                if match and (branch == 'Receivables' or any(Decimal(r['aed']) == x[3] for x in match)):
                    rows.append([r['doc'], ('Open' if r['state'] == 'open' else 'Reconciled') + (', same invoice' if r['inv'] and r['inv'] == match[0][2] else ''), r['sub'], r['period'], r['inv'], r['aed'], r['line_uid']])
    return rows


def split_off(home, uid, parts, reason, accept, actor, allowed=None):
    """Give documents of a pending line their amounts; what is left stays pending.

    When documents are there already and accept, the reason to take them all the same, is blank, nothing is saved and they are returned."""
    from intake import reason_text
    reason = reason_text(reason)
    with closing(offsets.connect(home)) as c:
        r = dict(_waiting(home, c, uid, allowed))
        done = split.check(r, parts, rest=True)
        found = there(home, c, done, r['branch'])
    if found and not str(accept or '').strip():
        return dict(duplicates=found[:NAMED], count=len(found), headers=HEAD)
    if found:
        accept, twice = reason_text(accept), {key(x[0]) for x in found}
        for p in done:
            if key(p[0]) in twice:
                p[5] = (p[5] + ' | ' if p[5] else '') + 'Duplicate accepted: ' + accept
        reason += f' | Duplicates accepted ({", ".join(sorted(twice)[:5])}{", …" if len(twice) > 5 else ""}): {accept}'
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        now = _waiting(home, c, uid, allowed)
        if (now['aed'], now['fc'], now['inv']) != (r['aed'], r['fc'], r['inv']):
            raise ValueError('The line changed meanwhile. Open it again.')
        uids = split._apply(c, now, done, reason, actor, 'SPLIT-' + uuid4().hex)
    rest = done[-1] if not done[-1][0] else None
    return dict(sub=r['sub'], line_uid=r['line_uid'], count=len(done) - bool(rest), left=str(rest[3]) if rest else '', rest=uids[-1] if rest else '')
