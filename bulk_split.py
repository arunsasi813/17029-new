"""Many open lines split at once, from an Excel list or pasted cells.

A row of the list is one part of a line, and the rows of the same line are its parts. The template has the lines of a choice, each in
several rows: what the line is on the left, the part to fill in on the right. A list of one's own needs the line (its Line ID, or a
document or invoice that only one open line has) and the AED of each part.

check() says what would be split without saving anything, apply() splits exactly what was checked in one save, and back() undoes the splits
of a list. The rules for the parts of a line are those of split.check(). What is easier in a list: one part without an amount takes what the
others leave over, on a negative line the amounts can be typed without the minus, and what the parts leave over can stay a line of its own.
"""
import hashlib
import json
import re
from contextlib import closing
from decimal import Decimal
from itertools import repeat
from pathlib import Path
from uuid import uuid4

import common_id
import engine as e
import manual_items
import notes
import offsets
import order_codes
import originals
import pool
import receivables
import report_style
import sides
import split
import tagging

SHEET = 'Split'
LINE = ('Line ID', 'Subnominal', 'Period', 'Document', 'Invoice', 'Sale / Refund', 'Currency', 'Entered value', 'Accounted AED')
PART = ('Part document', 'Part invoice', 'Part entered value', 'Part AED', 'Part Sale / Refund', 'Part comment', 'Part order code')
LEFT = 'Left to allot'
FIELDS = {
    'uid': ('line id', 'lineid', 'line'), 'sub': ('subnominal', 'sub nominal', 'sub'), 'period': ('period', 'month', 'accounting period'),
    'doc': ('document', 'document number', 'doc', 'ticket', 'ticket number', 'ticket no', 'document no'), 'inv': ('invoice', 'invoice number', 'invoice no'),
    'whole': ('accounted aed',), 'p_doc': ('part document', 'new document'), 'p_inv': ('part invoice', 'new invoice'), 'p_fc': ('part entered value', 'part fc'),
    'p_aed': ('part aed', 'part amount', 'split aed', 'split amount'), 'p_tag': ('part sale / refund',), 'p_comment': ('part comment',), 'p_order': ('part order code',),
}
# In a list without the part columns of the template these are the parts, and the Line ID says which line is meant.
PLAIN = {'p_aed': ('aed', 'amount', 'amount aed', 'accounted aed'), 'p_doc': FIELDS['doc'], 'p_inv': FIELDS['inv'], 'p_fc': ('entered value', 'fc', 'fc amount'), 'p_tag': ('sale / refund', 'sale/refund', 'tag'),
         'p_comment': ('comment', 'comments'), 'p_order': order_codes.HEADS}
PARTS = tuple(PLAIN)
HEAD = ('Row', 'Line ID', 'Subnominal', 'Month', 'Document', 'AED', 'Parts')
LIMIT = 50_000    # lines and rows of a template
COUNTED = 10_000  # rows with a formula for what is left: each of them looks at all the rows
SHOW = 200
TIMES = 20        # rows of the template for each line
LIST = 'SPLIT-'   # begins the ID of a split; one of a list goes on with 12 digits of the list, a dash and a number


# ---- the template ------------------------------------------------------------------------------------

def template(home, dest, q):
    """The list to fill in. q: sub, period, doc, remark and account choose the lines; times: rows for each; empty='1': no lines, to type or
    paste them."""
    empty, times, manual = str(q.get('empty') or '') == '1', str(q.get('times') or '2').strip(), str(q.get('manual') or '') == '1'
    if not times.isdigit() or not 1 <= int(times) <= TIMES:
        raise ValueError(f'Choose 1 to {TIMES} rows for each line.')
    times = int(times)
    where, args = tagging._where(q.get('sub', ''), q.get('period', ''), q.get('doc', ''), q.get('remark', ''), 'all', q.get('account', ''))
    where += " AND i.branch<>'Exchange Impact' AND NOT (i.branch='Opening balance' AND i.doc='') AND coalesce(a.entry,'')=''"  # these cannot be split
    if manual:
        where += f' AND i.{manual_items.WAITING.replace(" AND ", " AND i.")}'
    if empty:
        where += ' AND 0'
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN')
        where += '' if str(q.get('sub') or '').strip() else sides.only(c, 'i.sub')
        count = c.execute('SELECT count(*)' + tagging.FROM + where, args).fetchone()[0]
        if not count and not empty:
            raise ValueError('No manual item waits for its documents in this choice.' if manual else 'No open line that can be split fits this choice.')
        if count * times > LIMIT:
            raise ValueError(f'{count:,} lines fit this choice, too many for this list. Narrow it by subnominal, period or document, or take the empty template.')
        n = count * times
        last = n + 1000  # spare rows: a line may need more parts
        headers = (*LINE, *PART, *([LEFT] if n <= COUNTED else []))
        at = {h: i for i, h in enumerate(headers)}
        col = tagging._col
        facts = [('Subnominal', q.get('sub', '').strip().upper() or 'All subnominals'), ('Period', q.get('period', ''))]
        with report_style.Book(dest, 'Split open lines', facts, cover=False) as b:
            money = b.format(num_format=report_style.MONEY, italic=True)
            aed, uid = (f'${col(at[h])}$2:${col(at[h])}${last + 1}' for h in ('Part AED', 'Line ID'))
            row = report_style.ROW
            formula = (f"IF(COUNTIFS({uid},$A{row},{aed},\"&lt;&gt;\")=0,\"\",ROUND(${col(at['Accounted AED'])}{row}-SUMIFS({aed},{uid},$A{row}),2))")
            left = [report_style.Ready(f'<c r="{col(at[LEFT])}{row}" s="{money._get_xf_index()}"><f>{formula}</f></c>')] if LEFT in at else []

            def rows():
                for r in c.execute('SELECT i.line_uid,i.sub,i.period,i.doc,i.inv,i.tag,i.ccy,i.fc,i.aed' + tagging.FROM + where + ' ORDER BY i.sub,i.doc,i.id', args):
                    line = [*tuple(r)[:7], None if r['fc'] in (None, '') else Decimal(r['fc']), Decimal(r['aed']), *repeat(None, len(PART)), *left]
                    yield from repeat(line, times)
            b.sheet(SHEET, headers, rows(), [at[h] for h in ('Entered value', 'Accounted AED', 'Part entered value', 'Part AED')], colors=lambda _: None, freeze=1,
                    widths={0: 13, 3: 16, 4: 16, **{at[h]: w for h, w in zip(PART, (18, 16, 17, 16, 15, 36, 18))}, **({at[LEFT]: 14} if left else {})})
            ws, typed = b.book.get_worksheet_by_name(SHEET), dict(bg_color='#FFFBEA', border=1, border_color='#E7E0C8')
            for h, width in zip(PART, (18, 16, 17, 16, 15, 36, 18)):
                ws.set_column(at[h], at[h], width, b.format(**typed, num_format=report_style.MONEY if h in ('Part entered value', 'Part AED') else '@' if h != 'Part comment' else 'General'))
            for h in ('Part entered value', 'Part AED'):
                ws.data_validation(1, at[h], last, at[h], dict(validate='decimal', criteria='between', minimum=-1e13, maximum=1e13, ignore_blank=True, error_title='Amount', error_message='Enter an amount, or leave the cell empty.'))
            ws.data_validation(1, at['Part Sale / Refund'], last, at['Part Sale / Refund'], dict(validate='list', source=['Sale', 'Refund', 'Others'], error_title='Sale / Refund', error_message='Choose Sale, Refund or Others, or leave it empty.'))
            if left:
                here, cell = (1, at[LEFT], last, at[LEFT]), f'${col(at[LEFT])}2'
                ws.conditional_format(*here, dict(type='formula', criteria=f'=AND(ISNUMBER({cell}),{cell}<>0)', format=b.format(bg_color='#FFE2A8', bold=True)))
                ws.conditional_format(*here, dict(type='formula', criteria=f'=AND(ISNUMBER({cell}),{cell}=0)', format=b.format(bg_color='#D8F0DF')))
            b.sheet('How to fill', ('Column', 'What to enter'), HELP, widths={0: 30, 1: 112}, listed=False)
    return dict(file=Path(dest).name, lines=count, rows=n)


HELP = (
    ('One row for each part', 'The rows with the same Line ID are the parts of that line. A line needs at least two of them. For more parts copy a row below and keep its Line ID. Rows without anything in the yellow cells are not read.'),
    ('Part AED', 'The AED amount of the part. The parts have to total the Accounted AED of the line. Empty with a Part entered value: at the rate of the line. The amount of one part can stay empty otherwise: it takes what the others leave over. On a negative line the amounts can be typed without the minus.'),
    ('Part document, Part invoice', 'Enter them where a part belongs to another document or invoice. The number can be new: it does not have to be in the pool. Empty: as on the line.'),
    ('Part entered value', 'The amount in the currency of the line, for every part or for none. It is enough by itself: the AED follows at the rate of the line. Empty: shared like the AED.'),
    ('Part Sale / Refund, Part comment, Part order code', 'Empty: as on the line.'),
    (LEFT, 'Counts what is still to be allotted to parts of the line. It has to be zero, or the check on the screen offers to keep what is left over as an open line of its own.'),
    ('A list of your own', 'It needs a Line ID and the AED of each part. In place of the Line ID a Document or Invoice (with Subnominal and Period) will do, together with a column Part AED, when only one open line has it.'),
    ('Example', 'Line L000000012 of AED 100.00 for two tickets: a row with Part document 2858212345 and Part AED 60.00, and a row with Part document 2858212346 and an empty Part AED, which takes 40.00.'),
)


# ---- reading the list --------------------------------------------------------------------------------

def _name(h):
    return ' '.join(str(h).split()).casefold()


def has_heads(first):
    known = {n for names in (*FIELDS.values(), *PLAIN.values()) for n in names}
    return sum(_name(x) in known for x in first) > 1


def columns(headers):
    """{field: place} of a list, by its headings."""
    names, out = [_name(h) for h in headers], {}

    def take(fields):
        for k, known in fields.items():
            i = next((i for i, n in enumerate(names) if n in known and i not in out.values()), None)
            if i is not None and k not in out:
                out[k] = i
    take({k: v for k, v in FIELDS.items() if k.startswith('p_')})
    if 'p_aed' in out or 'p_fc' in out:  # the columns of the template: the others say which line it is
        take({k: v for k, v in FIELDS.items() if not k.startswith('p_')})
    else:
        take({'uid': FIELDS['uid']})
        if 'uid' in out:
            take(PLAIN)
            take({k: FIELDS[k] for k in ('sub', 'period')})
    if 'p_aed' not in out and 'p_fc' not in out:
        raise ValueError('The list has no column Part AED or Part entered value. Download the template, or name the column with the amounts of the parts so.')
    if not any(k in out for k in ('uid', 'doc', 'inv')):
        raise ValueError('The list has no column that says which line is split: Line ID, Document or Invoice.')
    return out


FIND = f"SELECT i.*,s.active,coalesce(nullif(a.entry,''),{tagging.KEPT}) entry FROM item i JOIN scope s ON s.sub=i.sub LEFT JOIN item_account a ON a.line_uid=i.line_uid WHERE "


def _new(c, row, keys):
    """The document a row names in place of a line, when no line of the pool has it: the number of a new part. '' otherwise."""
    said = next((t for k in ('uid', 'doc') if k in keys and (t := row[keys[k]].strip())), '')
    if not said or re.fullmatch(r'L[0-9A-Z-]{6,}', said.upper()) or common_id.parse(said):  # a Line ID, also one with a slip
        return ''
    ten = receivables.key(said)
    return '' if c.execute('SELECT 1 FROM item WHERE doc IN (?,?) OR line_uid=? LIMIT 1', (said, ten, said)).fetchone() else said


def _wishes(c, data, allowed):
    """({Line ID: dict(rows, parts, line)}, problems, counts) of a list."""
    spot, asked, bad, count, named = columns(data['headers']), {}, [], dict(rows=0, empty=0), {}
    keys = {k: i for k, i in spot.items() if not k.startswith('p_')}
    above = None  # the line of the row before: a further part can be written below it without its Line ID, or only with the new document
    for n, row in enumerate(data['rows'], 2 if data.get('named', True) else 1):
        part = {k[2:]: row[spot[k]].strip() for k in PARTS if k in spot}
        if not any(part.values()):
            count['empty'] += 1
            continue
        count['rows'] += 1
        name = tuple(row[i].strip() for k, i in keys.items() if k != 'whole')
        if above and not any(row[keys[k]].strip() for k in ('uid', 'common', 'doc', 'inv', 'ofdoc') if k in keys):
            name = above
        try:
            if name not in named and above and not part.get('doc') and (new := _new(c, row, keys)):
                asked[named[above][0]['line_uid']].setdefault('maybe', []).append((n, dict(part, doc=new), new))
                continue
            if name not in named:
                where, args, given = notes._where(row, keys)
                found = c.execute(FIND + where + " AND +i.state IN ('open','pending') ORDER BY i.state='pending' DESC,i.id LIMIT 3", args).fetchall()
                mine = [r for r in found if allowed is None or r['sub'] in allowed]
                if len(mine) > 1 and [r['state'] for r in mine[:2]] == ['pending', 'open']:
                    mine = mine[:1]  # by an invoice or reference: the one that waits for its documents, not those split off it before
                named[name] = (mine[0] if len(mine) == 1 else None, given or row[keys['uid']], 'Outside your subnominals' if found and not mine else 'No open line found' if not mine else 'More than one open line has it: use the Line ID')
            r, given, why = named[name]
            if r is None:
                raise ValueError(f'{given}: {why}.')
            if 'uid' in keys and 'doc' in keys and not part.get('doc') and (doc := row[keys['doc']].strip()) and receivables.key(doc) != receivables.key(r['doc'] or r['inv'] or '') and row[keys['uid']].strip().upper() == r['line_uid']:
                part['doc'] = doc  # the new number was written over the document of the line
            if 'whole' in keys and row[keys['whole']].strip() and tagging._amount(row[keys['whole']], 'Accounted AED') != Decimal(r['aed']):
                raise ValueError(f"The line has AED {Decimal(r['aed']):,.2f} now, not {row[keys['whole']].strip()}. Download the template again.")
            for k, what in (('aed', 'Part AED'), ('fc', 'Part entered value')):
                if part.get(k):
                    part[k] = str(tagging._amount(part[k], what))
        except ValueError as exc:
            uid = named[name][0]['line_uid'] if name in named and named[name][0] is not None else ''
            bad.append([n, uid or ' / '.join(filter(None, name))[:60], str(exc)])
            if uid:  # the whole line is left as it is
                asked.setdefault(uid, dict(rows=[], parts=[], line=r))['wrong'] = True
            continue
        x, above = asked.setdefault(r['line_uid'], dict(rows=[], parts=[], line=r)), name
        x['rows'].append(n)
        x['parts'].append(part)
    return asked, bad, count


def _plain(part):
    return {k: str(tagging._amount(v, 'Part ' + k)) if k in ('aed', 'fc') and v else v for k, v in part.items()}


def _at_rate(r, parts):
    """The parts with the AED of those that have only an entered value, at the rate of the line, and whether the minus was added to them."""
    whole = Decimal(r['fc']) if r['fc'] not in (None, '') else e.ZERO
    if not whole or not any(p.get('fc') and not p.get('aed') for p in parts):
        return parts, False
    turned = whole < 0 and all(p.get('fc') and not p.get('aed') and Decimal(p['fc']) > 0 for p in parts)
    work = [['', '', Decimal(p['fc']) * (-1 if turned else 1) if p.get('fc') else None, Decimal(p['aed']) if p.get('aed') else None] for p in parts]
    split._at_rate([w for w in work if w[2] is not None] if any(w[2] is None and w[3] is None for w in work) else work, whole, Decimal(r['aed']))
    return [{**p, **({'fc': str(w[2])} if w[2] is not None else {}), **({'aed': str(w[3])} if w[3] is not None else {})} for p, w in zip(parts, work)], turned


def _parts(r, parts, keep):
    """(the parts of a line as split.check() gives them, whether the minus was added, whether what is left over is a part). keep: what the
    parts leave over becomes one. Of a line that waits for its documents one document is enough, and the rest waits on."""
    if not r['active']:
        raise ValueError('Inactive subnominal is read-only.')
    if r['entry']:
        raise ValueError(f"The line is in entry {r['entry']}. Cancel the entry first.")
    parts, turned = _at_rate(r, parts)
    whole, blank = Decimal(r['aed']), [p for p in parts if not p.get('aed')]
    if len(blank) > 1:
        raise ValueError('More than one part has no AED amount.')
    given = [Decimal(p['aed']) for p in parts if p.get('aed')]
    flipped = whole < 0 and bool(given) and all(v > 0 for v in given)
    if flipped:
        parts = [{**p, **{k: str(-Decimal(p[k])) for k in ('aed', 'fc') if p.get(k)}} for p in parts]
        given = [-v for v in given]
    rest, added = whole - sum(given, e.ZERO), False
    if blank:
        if not rest:
            raise ValueError('Nothing is left over for the part without an AED amount.')
        parts = [p if p.get('aed') else {**p, 'aed': str(rest)} for p in parts]
    elif rest and keep and (rest > 0) == (whole > 0) and abs(rest) < abs(whole):
        parts, added = [*parts, dict(aed=str(rest))], True
        if any(p.get('fc') for p in parts) and r['fc'] not in (None, ''):
            parts[-1]['fc'] = str(Decimal(r['fc']) - sum((Decimal(p['fc']) for p in parts if p.get('fc')), e.ZERO))
    if r['state'] == 'pending':
        if added:
            parts = parts[:-1]
        elif rest and not blank:
            raise ValueError(f'The documents total AED {sum(given, e.ZERO):,.2f} of {whole:,.2f}.' + (' Tick that the rest is kept, and it waits on.' if (rest > 0) == (whole > 0) and abs(rest) < abs(whole) else ''))
        return split.check(r, parts, rest=True), flipped or turned, added
    if len(parts) == 1:
        raise ValueError('Only one part is given. Add a row for each further part, or keep what is left over as an open line.')
    return split.check(r, parts), flipped or turned, added


def _plan(c, data, keep, allowed):
    """(changes, problems, counts). changes: dict(uid, rows, line, parts, flipped, rest)."""
    asked, bad, count = _wishes(c, data, allowed)
    changes = []
    for uid, w in asked.items():
        if w.get('wrong'):
            continue
        if more := w.get('maybe'):  # rows below with a number no line has: new documents of this line, when it adds up with them
            try:
                _parts(w['line'], [*w['parts'], *(_plain(p) for _, p, _ in more)], False)
                w['parts'], w['rows'] = [*w['parts'], *(_plain(p) for _, p, _ in more)], [*w['rows'], *(n for n, *_ in more)]
            except ValueError:
                bad += [[n, new, f'{new}: No open line found. For a new document enter the Line ID of the line that is split, and the number under Part document.'] for n, _, new in more]
        try:
            parts, flipped, rest = _parts(w['line'], w['parts'], keep)
        except ValueError as exc:
            bad.append([w['rows'][0], uid, str(exc)])
            continue
        changes.append(dict(uid=uid, rows=w['rows'], line=w['line'], parts=parts, flipped=flipped, rest=rest))
    return changes, sorted(bad, key=lambda x: x[0]), count


def _proof(changes):
    told = [[x['uid'], x['line']['aed'], x['line']['fc'], x['line']['state'], [[None if v is None else str(v) for v in p] for p in x['parts']]] for x in changes]
    return hashlib.sha256(json.dumps(told).encode()).hexdigest()


def _said(x):
    r, out = x['line'], []
    for doc, inv, fc, aed, tag, *_ in x['parts']:
        more = [doc if doc != (r['doc'] or '') else '', inv if inv != (r['inv'] or '') else '', tag if tag != (r['tag'] or '') else '']
        out.append(' '.join(filter(None, [*more, f'{aed:,.2f}'])))
    return ('; '.join(out)[:300] + (' (taken as negative, like the line)' if x['flipped'] else ''))


def check(home, data, keep=False, allowed=None):
    """What a list would split, with the proof apply() needs. Nothing is saved."""
    with closing(pool.db(home)) as c:
        c.execute('BEGIN')
        changes, bad, count = _plan(c, data, keep, allowed)
        c.rollback()
    return dict(count, lines=len(changes), parts=sum(len(x['parts']) for x in changes), aed=str(sum((Decimal(x['line']['aed']) for x in changes), e.ZERO)), flipped=sum(x['flipped'] for x in changes),
                rest=sum(x['rest'] for x in changes), problems=len(bad), proof=_proof(changes), subs=sorted({x['line']['sub'] for x in changes}), headers=HEAD,
                shown=[[x['rows'][0], x['uid'], x['line']['sub'], x['line']['period'], x['line']['doc'] or x['line']['inv'] or x['line']['ofdoc'] or '', x['line']['aed'], _said(x)] for x in changes[:SHOW]], not_used=bad[:SHOW])


def apply(home, data, keep, proof, reason, actor, allowed=None, say=lambda text: None):
    from intake import reason_text
    reason = reason_text(reason)
    ident = LIST + uuid4().hex[:12]
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        changes, _, _ = _plan(c, data, keep, allowed)
        if _proof(changes) != proof:
            raise ValueError('The lines changed after the check. Check the list again.')
        if not changes:
            raise ValueError('The list splits nothing.')
        for n, x in enumerate(changes, 1):
            if n % 500 == 1:
                say(f'Splitting line {n:,} of {len(changes):,}')
            split._apply(c, x['line'], x['parts'], reason, actor, f'{ident}-{n}')
        if data.get('path'):
            originals.keep(c, home, data['path'], 'List of splits', ident, actor, data['name'])
    return dict(id=ident, lines=len(changes), parts=sum(len(x['parts']) for x in changes))


# ---- taking a list back ------------------------------------------------------------------------------

def is_list(ident):
    return bool(re.fullmatch(LIST + '[0-9a-f]{12}', str(ident or '')))


def _splits(c, ident):
    if not is_list(ident):
        raise ValueError('This list was not found.')
    rows = c.execute('SELECT * FROM item_split WHERE id>? AND id<? ORDER BY rowid DESC', (ident + '-', ident + '.')).fetchall()
    if not rows:
        raise ValueError('This list was not found.')
    return rows


def subs(home, ident):
    """The subnominals of a list, for the locks."""
    with closing(offsets.connect(home)) as c:
        return sorted({r['sub'] for r in _splits(c, ident)})


def back(home, ident, reason, actor, allowed=None):
    """Undo the splits of a list. A line stays split when one of its parts is not open any more; the answer names it."""
    from intake import reason_text
    reason = reason_text(reason)
    done, left = 0, []
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        for s in _splits(c, ident):
            if s['undone_at']:
                continue
            c.execute('SAVEPOINT one')
            try:
                part = c.execute('SELECT i.*,s.active FROM item p JOIN item i ON i.parent=p.id JOIN scope s ON s.sub=i.sub WHERE p.line_uid=? LIMIT 1', (s['line_uid'],)).fetchone()
                if part is None:
                    raise ValueError('its parts were not found')
                if allowed is not None and part['sub'] not in allowed:
                    raise ValueError('outside your assigned subnominals')
                if not part['active']:
                    raise ValueError('inactive subnominal')
                split.rejoin(c, part, reason, actor)
                done += 1
            except ValueError as exc:
                c.execute('ROLLBACK TO one')
                left.append([s['line_uid'], str(exc)])
            c.execute('RELEASE one')
        if not done:
            raise ValueError('No split of this list can be undone. ' + (f'{left[0][0]}: {left[0][1]}' if left else 'They are undone already.'))
    return dict(done=done, left=left[:SHOW], left_count=len(left))
