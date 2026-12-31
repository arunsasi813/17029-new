"""Split one open exception line into parts, and put it back together. bulk_split.py does it for many lines of a list.

The parts carry the invoice, OF DOC, dates and notes of the line; their AED must total the line
exactly, and so must their entered value. The line itself stays as 'superseded', as for a
Receivables breakup, so balances and history do not change. As long as every part is still open the
split can be undone. A pending Receivables line can be split too, when every part has a document.

from_ccd() does the same for the invoices of Pending AR that a CCD file can break up into tickets:
the lines "taken from OF" while the CCD file was missing.
"""
import json
import re
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from uuid import uuid4

import archive
import closed
import engine as e
import generation as g
import gl_dates
import manual_items
import offsets
import more_notes
import order_codes
import pool
import sides

LIMIT = 2000
REST = 'Rest of the invoice, awaiting breakup'
HEAD = ('Split on', 'Subnominal', 'Line ID', 'Document', 'AED', 'Parts', 'Reason', 'By')
UID = re.compile(r'[A-Z0-9-]{4,40}')


def prepare(c):
    c.execute("CREATE TABLE IF NOT EXISTS item_split(id TEXT PRIMARY KEY,line_uid TEXT NOT NULL,sub TEXT NOT NULL,parts TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,"
              "at TEXT DEFAULT CURRENT_TIMESTAMP,undone_by TEXT NOT NULL DEFAULT '',undone_at TEXT NOT NULL DEFAULT '')")
    c.execute('CREATE INDEX IF NOT EXISTS item_split_line ON item_split(line_uid)')
    c.execute("CREATE INDEX IF NOT EXISTS item_split_undone ON item_split(sub) WHERE undone_at<>''")  # few, and read with every total: see twice()


def line(home, c, uid, allowed=None):
    uid = str(uid).strip().upper()
    find = lambda: c.execute('SELECT i.*,s.active FROM item i JOIN scope s USING(sub) WHERE line_uid=?', (uid,)).fetchone() if UID.fullmatch(uid) else None
    r = find()
    if not r and closed.was(c, uid):  # closed: nothing can be done with it, but it can be looked at
        with closed.Closed(home, c, archives=True) as files:
            r = find() if files.ids([uid]) else None
    if not r:
        raise ValueError('Line ID was not found.')
    if allowed is not None and r['sub'] not in allowed:
        raise ValueError('The line is outside your assigned subnominals.')
    if not r['active']:
        raise ValueError('Inactive subnominal is read-only.')
    return r


def sub_of(home, uid):
    with closing(offsets.connect(home)) as c:
        return line(home, c, uid)['sub']


def read(home, uid, allowed=None):
    """The line as the split screen shows it, with the split of it, or else the split it is a part of."""
    with closing(offsets.connect(home)) as c:
        r = line(home, c, uid, allowed)
        out = {k: r[k] for k in ('line_uid', 'sub', 'period', 'branch', 'doc', 'ofdoc', 'inv', 'ccy', 'fc', 'aed', 'tag', 'state')}
        out['gl_date'] = gl_dates.text(r['gl_date'], r['period'])
        found, above = c.execute("SELECT * FROM item_split WHERE line_uid=? AND undone_at=''", (r['line_uid'],)).fetchone() if r['state'] == 'superseded' else None, r['id']
        if not found:
            found, above = _split_of(c, r), r['parent']
        if found:
            parent = c.execute('SELECT line_uid,doc,aed FROM item WHERE id=?', (above,)).fetchone()
            out['split'] = dict(id=found['id'], line_uid=parent['line_uid'], doc=parent['doc'], aed=parent['aed'], reason=found['reason'], actor=found['actor'], at=found['at'],
                                parts=[list(x) for x in c.execute('SELECT line_uid,doc,fc,aed,state FROM item WHERE parent=? ORDER BY id', (above,))])
        return out


def _split_of(c, r):
    """The split a line is a part of: that of its parent. A part can be split again, so its own key does not tell."""
    return c.execute("SELECT s.* FROM item p JOIN item_split s ON s.line_uid=p.line_uid WHERE p.id=? AND s.undone_at=''", (r['parent'],)).fetchone() if r['parent'] else None


def _amount(value, what, n):
    try:
        return e.typed_money(str(value).strip(), what)
    except ValueError as exc:
        raise ValueError(f'Part {n}: {exc}') from None


def check(r, parts, rest=False, most=LIMIT):
    """The parts as [document, invoice, fc, aed, tag, comment], completed and checked against the line. rest: what the parts leave over is
    one more part, without a document, that stays pending."""
    if r['state'] not in ('open', 'pending'):
        raise ValueError('Only an open line can be split.')
    if r['branch'] == 'Exchange Impact':
        raise ValueError('An Exchange Impact line cannot be split.')
    if r['branch'] == 'Opening balance' and not r['doc']:
        raise ValueError('This is an opening without documents. Upload them under Opening & Subnominals, on the tab Opening of the subnominal: they are taken off this line.')
    if not isinstance(parts, list) or not (1 if rest else 2) <= len(parts) <= most:
        raise ValueError(f'Enter {1 if rest else 2} to {most:,} parts.')
    out, total = [], Decimal(r['aed'])
    fc_line = None if r['fc'] in (None, '') else Decimal(r['fc'])
    for n, p in enumerate(parts, 1):
        if not isinstance(p, dict):
            raise ValueError('Enter the parts again.')
        text = {k: str(p.get(k) or '').strip() for k in ('doc', 'inv', 'fc', 'aed', 'tag', 'comment', 'order')}
        if any(len(v) > 200 for k, v in text.items() if k != 'comment') or len(text['comment']) > 2000:
            raise ValueError(f'Part {n}: a text is too long.')
        fc = _amount(text['fc'], 'entered value', n) if text['fc'] else None
        if not text['aed'] and (fc is None or not fc_line):
            raise ValueError(f'Part {n}: enter the AED amount{", or the entered value in " + r["ccy"] if fc_line and r["ccy"] != "AED" else ""}.')
        aed = _amount(text['aed'], 'AED amount', n) if text['aed'] else None  # None: at the rate of the line, see _at_rate()
        if aed is not None and not aed:
            raise ValueError(f'Part {n}: the AED amount cannot be zero.')
        tag = text['tag'].title() or r['tag'] or ''
        if tag not in ('', 'Sale', 'Refund', 'Others', (r['tag'] or '')):
            raise ValueError(f'Part {n}: use Sale, Refund, Others or blank.')
        doc = text['doc'] or r['doc'] or ''
        if r['state'] == 'pending' and not doc:
            raise ValueError(f'Part {n}: enter the document. This line waits for its documents.')
        out.append([doc, text['inv'].upper() or r['inv'] or '', fc, aed, tag, text['comment'], order_codes.clean(text['order'])])
    _at_rate(out, fc_line, total)
    gap = total - sum((p[3] for p in out), e.ZERO)
    typed = [p[2] for p in out]
    if gap and rest:
        left = fc_line - sum(typed, e.ZERO) if fc_line is not None and all(x is not None for x in typed) else None
        out.append(['', r['inv'] or '', left, gap, r['tag'] or '', '', ''])
    elif gap:
        raise ValueError(f'The parts must total AED {total:,.2f}. {"Still to allot" if gap * total > 0 else "Allotted too much"}: {abs(gap):,.2f}.')
    given = [p[2] is not None for p in out]
    if fc_line is None:
        if any(given):
            raise ValueError('The line has no entered value, so its parts cannot have one.')
    elif not any(given):
        if r['ccy'] == 'AED' and fc_line == total:
            for p in out:
                p[2] = p[3]
        else:  # share the entered value as the AED is shared; the last part takes the rounding
            left = fc_line
            for p in out[:-1]:
                p[2] = e.round2(fc_line * p[3] / total) if total else e.ZERO
                left -= p[2]
            out[-1][2] = left
    elif not all(given):
        raise ValueError('Enter the entered value of every part, or of none.')
    elif sum((p[2] for p in out), e.ZERO) != fc_line:
        raise ValueError(f'The entered values must total {fc_line:,.2f} {r["ccy"]}.')
    return out


def _at_rate(parts, fc_line, total):
    """Give the parts [document, invoice, fc, aed, ...] without an AED amount theirs, at the rate of the line. When the entered values are complete
    the largest of them takes what rounding leaves, so that the AED is complete as well."""
    some = [p for p in parts if p[3] is None]
    for p in some:
        p[3] = e.round2(p[2] * total / fc_line)
    if some and all(p[2] is not None for p in parts) and sum((p[2] for p in parts), e.ZERO) == fc_line:
        max(some, key=lambda p: abs(p[3]))[3] += total - sum((p[3] for p in parts), e.ZERO)
    for p in some:
        if not p[3]:
            raise ValueError(f'{p[0] or "A part"}: {p[2]:,.2f} is less than 0.01 AED at the rate of the line. Enter its AED amount.')


def _apply(c, r, parts, reason, actor, key):
    uids = []
    for doc, inv, fc, aed, tag, comment, *order in parts:
        waits = r['state'] == 'pending' and not doc  # the rest of an invoice (receivables.py)
        i = pool.insert(c, r['sub'], r['period'], r['branch'], doc, r['ofdoc'] or '', inv, r['ccy'] or '', fc, aed, r['filename'], r['line'], 'pending' if waits else 'open', REST if waits else 'Part of a split line', r['id'], key, r['gl_date'], tag)
        c.execute('UPDATE item SET comment=?,remarks=?,notes=? WHERE id=?', (comment or r['comment'], r['remarks'], r['notes'], i))
        uids.append(c.execute('SELECT line_uid FROM item WHERE id=?', (i,)).fetchone()[0])
        if any(order):
            order_codes.put(c, {uids[-1]: order[0]}, actor)
    c.execute("UPDATE item SET state='superseded',reason=?,split=CASE WHEN parent IS NULL THEN ? ELSE split END WHERE id=?", (f'Split into {len(parts)} parts', key, r['id']))
    c.execute('INSERT INTO item_split(id,line_uid,sub,parts,reason,actor) VALUES(?,?,?,?,?,?)', (key, r['line_uid'], r['sub'], json.dumps([[u, p[0], None if p[2] is None else str(p[2]), str(p[3])] for u, p in zip(uids, parts)]), reason, actor))
    c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'", (r['sub'],))
    import tagging
    tagging.inherit(c, r['line_uid'], uids)
    return uids


def split(home, uid, parts, reason, actor, allowed=None):
    from intake import reason_text
    reason = reason_text(reason)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = line(home, c, uid, allowed)
        done = check(r, parts)
        uids = _apply(c, r, done, reason, actor, 'SPLIT-' + uuid4().hex)
    return dict(sub=r['sub'], line_uid=r['line_uid'], parts=uids, count=len(uids), aed=r['aed'])


def undo(home, uid, reason, actor, allowed=None):
    """Put a split line back together, from the Line ID of any of its parts."""
    from intake import reason_text
    reason = reason_text(reason)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        return rejoin(c, line(home, c, uid, allowed), reason, actor)


def rejoin(c, r, reason, actor):
    """Within a save: undo the split the line r is a part of."""
    found = _split_of(c, r)
    if not found:
        raise ValueError('This line is not a part of a split line.')
    parts = c.execute('SELECT id,line_uid,state FROM item WHERE parent=?', (r['parent'],)).fetchall()
    double = twice(c, r['sub']).get(r['sub'])
    if double and {r['parent'], *(p['id'] for p in parts)} & {p['parent'] for p in double['parts']}:
        raise ValueError('Lines that an earlier undo left in the pool count twice below this line. Take them out under Difference with OF first.')
    busy = [p['line_uid'] for p in parts if p['state'] not in ('open', 'pending')]  # pending: the rest of an invoice
    if busy:
        raise ValueError(f'{len(busy)} part(s) are no longer open ({", ".join(busy[:3])}). Reopen the offset or undo their own split first.')
    parent = c.execute('SELECT * FROM item WHERE id=?', (r['parent'],)).fetchone()
    waits = not parent['doc'] and (parent['branch'] == 'Receivables' or manual_items.waited(parent))
    import tagging
    tagging.rejoin(c, parent['line_uid'], [p['line_uid'] for p in parts])
    import attachments
    import issue_groups
    import manual_invoices
    manual_invoices.rejoin(c, [p['line_uid'] for p in parts])
    issue_groups.rejoin(c, parent['line_uid'], [p['line_uid'] for p in parts])
    attachments.rejoin(c, parent['line_uid'], [p['line_uid'] for p in parts])
    for table in ('order_code', more_notes.TABLE):
        c.executemany(f'DELETE FROM {table} WHERE line_uid=?', [(p['line_uid'],) for p in parts])
    c.executemany('DELETE FROM item WHERE id=?', [(p['id'],) for p in parts])
    above = _split_of(c, parent)  # the line can itself be a part
    c.execute('UPDATE item SET state=?,reason=?,split=? WHERE id=?', ('pending' if waits else 'open', 'Awaiting breakup' if waits else '', above['id'] if above else None, parent['id']))
    c.execute('UPDATE item_split SET undone_by=?,undone_at=CURRENT_TIMESTAMP,reason=reason||? WHERE id=?', (actor, ' | Undone: ' + reason, found['id']))
    c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'", (r['sub'],))
    return dict(sub=r['sub'], line_uid=parent['line_uid'], parts=len(parts), aed=parent['aed'])


# ---- lines an undone split left behind ----------------------------------------------------------------

def twice(c, sub=''):
    """The lines that count twice, {subnominal: dict(parts, rows, live)}; undo() cannot leave any now.

    Undoing a split removes its parts. The first version with splits forgot a part that had been split
    itself: the line came back, and that part or the lines below it stayed in the pool. parts: the parts
    of undone splits that are still there. rows: these and every line below them, by ID. live: those of
    rows the pool counts, or an offset holds.
    """
    uids = [p[0] for r in c.execute("SELECT parts FROM item_split WHERE undone_at<>'' AND ? IN ('',sub)", (sub,)).fetchall() for p in json.loads(r[0])]
    out = {}
    for n in range(0, len(uids), 500):
        some = uids[n:n + 500]
        for p in c.execute(f"SELECT id,parent,line_uid,sub,period FROM item WHERE line_uid IN ({','.join('?' * len(some))})", some).fetchall():
            x = out.setdefault(p['sub'], dict(parts=[], rows={}))
            x['parts'].append(p)
            # CROSS JOIN keeps this order, so the index item_parent finds the parts of each line
            for r in c.execute('WITH RECURSIVE b(id) AS (VALUES(?) UNION SELECT i.id FROM b CROSS JOIN item i ON i.sub=? AND i.period=? AND i.parent=b.id) SELECT i.id,i.line_uid,i.aed,i.state FROM b CROSS JOIN item i ON i.id=b.id', (p['id'], p['sub'], p['period'])):
                x['rows'][r['id']] = r
    for x in out.values():
        x['rows'] = [x['rows'][k] for k in sorted(x['rows'])]
        x['live'] = [r for r in x['rows'] if r['state'] in ('open', 'pending', 'offset')]
    return {s: x for s, x in out.items() if x['live']}


def take_out(c, sub, reason, actor):
    """Remove the lines that count twice, as undoing the split should have done."""
    import tagging
    x = twice(c, sub).get(sub)
    if not x:
        raise ValueError('No line counts twice.')
    uids = [r['line_uid'] for r in x['live']]
    busy = [r['line_uid'] for r in x['live'] if r['state'] == 'offset']
    if busy:
        raise ValueError(f'{len(busy)} of the lines that count twice {"is" if len(busy) == 1 else "are"} offset ({", ".join(busy[:3])}). Reopen that reconciliation first, then take the lines out.')
    tagging.refuse(c, uids, 'taken out')
    c.executemany('DELETE FROM item_account WHERE line_uid=?', ((u,) for u in uids))
    c.executemany('DELETE FROM item WHERE id=?', ((r['id'],) for r in reversed(x['rows'])))  # a part has a higher ID than its line
    c.executemany("UPDATE item_split SET undone_by=?,undone_at=CURRENT_TIMESTAMP,reason=reason||? WHERE line_uid=? AND undone_at=''", ((actor, ' | Counted twice, taken out: ' + reason, r['line_uid']) for r in x['rows']))
    c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'", (sub,))
    return uids


def history(home, sub='', limit=50, of=''):
    """The latest splits. Those of one list (bulk_split.py) are one row, and lists names the list of a row; of: the lines of a list."""
    key = "CASE WHEN substr(h.id,19,1)='-' THEN substr(h.id,1,18) ELSE h.id END"
    with closing(offsets.connect(home)) as c:
        where, args = (' WHERE h.sub=?', [e.normalize_sub(sub)]) if sub.strip() else (sides.only(c, 'h.sub').replace(' AND', ' WHERE', 1), [])
        if of:
            where, args, key, limit = where + (' AND' if where else ' WHERE') + ' h.id>? AND h.id<?', [*args, of + '-', of + '.'], 'h.id', 1000
        rows, lists = [], []
        for r in c.execute(f"SELECT {key} k,count(*) n,min(h.id) id,max(h.at) at,min(h.sub) sub,count(DISTINCT h.sub) subs,min(h.line_uid) line_uid,min(i.doc) doc,sum({e.cents('i.aed')}) aed,sum(json_array_length(h.parts)) parts,"
                           f"min(h.reason) reason,min(h.actor) actor,sum(h.undone_at='') live FROM item_split h JOIN item i ON i.line_uid=h.line_uid{where} GROUP BY k ORDER BY max(h.rowid) DESC LIMIT ?", (*args, limit)):
            whole = r['k'] != r['id']  # a list, also of one line
            rows.append([r['at'], r['sub'] if r['subs'] == 1 else f"{r['subs']} subnominals", f"List of {r['n']:,} line{'' if r['n'] == 1 else 's'}" if whole else r['line_uid'], '' if whole else r['doc'], str(e.from_cents(r['aed'])), r['parts'], r['reason'], r['actor']])
            lists.append(dict(id=r['k'], live=r['live']) if whole else None)
    return dict(headers=HEAD, rows=rows, lists=lists)


# ---- Pending AR lines that a CCD file breaks up ------------------------------------------------------

def from_ccd(home, sub, actor, allowed=None, say=lambda text: None):
    """Break up the pending lines of a subnominal whose invoice is in the official CCD files."""
    import receivables
    sub = e.normalize_sub(sub)
    if allowed is not None and sub not in allowed:
        raise ValueError('Subnominal is outside your assignments.')
    with closing(offsets.connect(home)) as c:
        offsets.active(c, sub)
        waiting = [dict(r) for r in c.execute("SELECT * FROM item WHERE sub=? AND state='pending' AND NOT EXISTS(SELECT 1 FROM item_account a WHERE a.line_uid=item.line_uid AND a.entry<>'') ORDER BY id", (sub,)) if re.fullmatch(r'\d+R', r['inv'] or '') and r['fc'] not in (None, '')]
        for r in waiting:
            r.update(whole=receivables.top(c, r)['fc'], done=receivables.given(c, r))
        # The CCD lines of an invoice can be in the pool already, taken with the month (generation.py, part): what waits is what was missing then.
        beside = _beside(home, c, sub, {r['inv'] for r in waiting})
    found, left, seen, claimed = [], [], defaultdict(int), set()
    for r in waiting:
        seen[r['inv'], r['ccy']] += 1
    with closing(e.db(home)) as c, g.CcdLines(home) as ccd:
        files = g.ccd_files(c)
        by_month = defaultdict(list)
        for f in files:
            by_month[f['coverage']].append(f)
        ccd.expect(seen)
        for n, r in enumerate(waiting, 1):
            if n % 50 == 1:
                say(f'Looking up invoice {n:,} of {len(waiting):,}')
            try:
                if seen[r['inv'], r['ccy']] > 1:
                    raise ValueError('The invoice is on more than one pending line.')
                order, had = g.ordered(r['period'], files), beside.get(r['inv'])
                if had:
                    matches = receivables.without(g.every_ccd(ccd.find, by_month, order, r['inv'], r['ccy']), had, lambda m: receivables.key(m[0]['doc']))
                    more = sum((e.round2(m[0]['billed']) for m in matches), e.ZERO)
                    if not matches or more != Decimal(r['whole']):
                        raise ValueError(f"The CCD files have {more:,.2f} {r['ccy']} more than was taken for the invoice, and {Decimal(r['whole']):,.2f} waits.")
                else:
                    matches = g.picked_ccd(ccd.find, by_month, order, r['inv'], r['ccy'], Decimal(r['whole']))
                ids = {m[0]['identity'] for m in matches}
                if r['done']:  # the rest of an invoice: without the documents split off on the screen
                    matches = receivables.without(matches, r['done'], lambda m: (receivables.key(m[0]['doc']), e.round2(m[0]['billed'])))
                    if sum((e.round2(m[0]['billed']) for m in matches), e.ZERO) != Decimal(r['fc']):
                        raise ValueError('The documents split off before are not those of the CCD file, so the rest stays pending.')
                if ids & claimed:
                    raise ValueError('A CCD payment is already used by another invoice.')
                parts = _priced(r, matches)
                claimed |= ids
                found.append((r, parts))
            except ValueError as exc:
                left.append([r['line_uid'], r['period'], r['inv'], r['ccy'], r['fc'], r['aed'], str(exc)])
    done = tickets = 0
    if found:
        say(f'Saving {len(found):,} invoices')
        with closing(offsets.connect(home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            offsets.active(c, sub)
            for r, parts in found:
                now = c.execute("SELECT * FROM item WHERE id=? AND line_uid=? AND state='pending' AND aed=? AND fc=?", (r['id'], r['line_uid'], r['aed'], r['fc'])).fetchone()
                if now is None:
                    raise ValueError('A pending line changed meanwhile. Nothing was saved; run it again.')
                _apply(c, now, parts, 'Broken up from the CCD files', actor, 'SPLIT-' + uuid4().hex)
                done, tickets = done + 1, tickets + len(parts)
    return dict(sub=sub, checked=len(waiting), done=done, tickets=tickets, left=left[:200], left_count=len(left), note=archive.notes(home, 'CCD') if left else '',
                left_headers=('Line ID', 'Period', 'Invoice', 'Currency', 'Entered Value', 'Accounted AED', 'Why it stays pending'))


def _beside(home, c, sub, invoices):
    """{invoice: Counter of the documents of its CCD lines in the pools}, those that are offset among them."""
    from collections import Counter
    import receivables
    out, invoices = {}, sorted(x for x in invoices if x)
    with closed.Closed(home, c) as files:
        if invoices:
            files.find(closed.SPEC.among('inv', invoices))
        for i in range(0, len(invoices), 400):
            some = invoices[i:i + 400]
            for inv, doc in c.execute(f"SELECT inv,doc FROM item WHERE sub=? AND branch='CCD' AND state IN ('open','offset') AND doc<>'' AND inv IN ({','.join('?' * len(some))})", (sub, *some)):
                out.setdefault(inv, Counter())[receivables.key(doc)] += 1
    return out


def _priced(r, matches):
    """The tickets of an invoice with the AED OF booked shared by their billed amounts; the largest takes the rounding."""
    fc, aed = Decimal(r['fc']), Decimal(r['aed'])
    if not fc:
        raise ValueError('The invoice total is zero, so its AED cannot be shared.')
    parts = []
    for m, _, _ in matches:
        billed = e.round2(m['billed'])
        if not re.fullmatch(r'\d{6,14}', m['doc'] or ''):
            raise ValueError('A CCD line of the invoice has no document number.')
        parts.append([m['doc'], r['inv'], billed, e.round2(aed * billed / fc), m['tag'] or '', ''])
    parts.sort(key=lambda p: abs(p[3]))
    parts[-1][3] += aed - sum((p[3] for p in parts), e.ZERO)
    parts = [p for p in parts if p[3] or p[2]]
    return parts
