"""The manual invoice file: a workbook somebody keeps by hand with the documents of invoices, usually on the sheet 17029 or 17029-WP R.

Its lines are found for the invoices of Receivables Pending by the column Invoice/Credit Note. The Billed Amount is the entered value of a
document; the AED follows at the rate of the invoice (split.check). The lines of an invoice go to the Exception Pool as a split of its pending
line (split.py), all or only those the user ticks, or they are kept for cleaning: they stay under Receivables Pending, can be corrected and
divided there, and are loaded later. What the file says is never booked by itself.

Every line that was loaded or kept is remembered in manual_invoice_line with what it said in the file, so a newer issue of the file only brings
what is new. Nothing of the other lines is stored. Undoing the split of a line puts it back under cleaning (rejoin()).

What Invoice, Credit Memo, CM … mean, Sale, Refund or Others, is a list the user adds to (sale_word). A refund counts against the invoice even
when the file writes it without a minus, unless the invoice only adds up the way the file writes it.
"""
import json
import re
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

import accounts
import engine as e
import generation as g
import headings
import offsets
import order_codes
import receivables
import sides
import split

TABLE = 'manual_invoice_line'
SOURCE = 'Manual invoice file'
MOST = 50_000        # documents of one invoice in one save
TOP = 25             # rows in which the headings are looked for
USUAL = ('17029', '17029-WP R')
MEANINGS = ('Sale', 'Refund', 'Others')
WORDS = {'invoice': 'Sale', 'inv': 'Sale', 'sale': 'Sale', 'sales': 'Sale', 'credit memo': 'Refund', 'credit note': 'Refund', 'cm': 'Refund', 'cn': 'Refund', 'refund': 'Refund', 'refunds': 'Refund'}
# what is read: name of the column in messages, and how it can be written
FIELDS = {
    'inv': ('Invoice/Credit Note', ('invoice/credit note', 'invoice / credit note', 'invoice/credit note no', 'invoice/credit note number', 'invoice', 'invoice no', 'invoice number', 'credit note')),
    'doc': ('Document Number', ('document number', 'document no', 'document no.', 'document', 'ticket number', 'ticket')),
    'billed': ('Billed Amount', ('billed amount', 'billed amt', 'billing amount')),
    'ccy': ('Billing Currency', ('billing currency', 'billed currency', 'currency')),
    'word': ('Sale/Refund', ('sale/refund', 'sale / refund', 'sales/refund', 'sale or refund')),
    'order': ('Order code', order_codes.HEADS),
    'sub': ('Sub Nominal', ('sub nominal', 'subnominal', 'sub-nominal', '17029 sub nominal', '17029 subnominal', 'sub nominal code', 'nominal')),
}
NEEDED = ('inv', 'doc', 'billed', 'ccy')
SHOWN = ('Staff name', 'Carrier Numeric Code', 'Payment Method', 'Acquirer Name', 'Acquirer Account', 'Payment Ref.', 'Transaction Date', 'Invoice/Credit Note - Month')  # only shown
SAID = ('remarks', 'remarks 1', 'remarks 2', 'remark')
TICKET = re.compile(r'\d{10}')
STATES = {'complete': 'Complete', 'small': 'Small difference', 'part': 'In part', 'over': 'More than the invoice', 'choose': 'Choose the lines', 'ccy': 'Another currency', 'known': 'Nothing new'}


def prepare(c):
    c.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,root TEXT NOT NULL,inv TEXT NOT NULL,word TEXT NOT NULL DEFAULT '',print TEXT NOT NULL DEFAULT '',
        doc TEXT NOT NULL DEFAULT '',fc TEXT,aed TEXT,tag TEXT,code TEXT,comment TEXT,remarks TEXT,notes TEXT,said TEXT,file TEXT NOT NULL DEFAULT '',row INTEGER,
        state TEXT NOT NULL,line_uid TEXT,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    c.execute(f'CREATE INDEX IF NOT EXISTS {TABLE}_inv ON {TABLE}(inv)')
    c.execute(f"CREATE INDEX IF NOT EXISTS {TABLE}_kept ON {TABLE}(root) WHERE state='kept'")
    c.execute(f"CREATE INDEX IF NOT EXISTS {TABLE}_line ON {TABLE}(line_uid) WHERE line_uid<>''")
    c.execute('CREATE TABLE IF NOT EXISTS sale_word(word TEXT PRIMARY KEY,meaning TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID')


# ---- the words of the column Sale/Refund -------------------------------------------------------------

def plain(word):
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', str(word or '').casefold()).split())


def meanings(c):
    return {**WORDS, **dict(c.execute('SELECT word,meaning FROM sale_word'))}


def words(home):
    with closing(offsets.connect(home)) as c:
        own = {r[0]: r for r in c.execute('SELECT word,meaning,actor,at FROM sale_word')}
    return dict(meanings=MEANINGS, rows=[[w, own[w][1] if w in own else m, own[w][2] if w in own else '', own[w][3][:16] if w in own else ''] for w, m in sorted({**WORDS, **{w: r[1] for w, r in own.items()}}.items())])


def save_words(home, given, actor):
    """given: {word: Sale, Refund or Others}"""
    if not isinstance(given, dict) or not given:
        raise ValueError('Choose what the word means.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        for word, meaning in given.items():
            word = plain(word)
            if not word or len(word) > 60:
                raise ValueError('Enter the word as the file has it, with at most 60 characters.')
            if meaning not in MEANINGS:
                raise ValueError(f'Choose Sale, Refund or Others for "{word}".')
            c.execute('INSERT INTO sale_word(word,meaning,actor) VALUES(?,?,?) ON CONFLICT(word) DO UPDATE SET meaning=excluded.meaning,actor=excluded.actor,at=CURRENT_TIMESTAMP', (word, meaning, actor))
    return words(home)


# ---- reading the file --------------------------------------------------------------------------------

def inv_key(text):
    """How an invoice is compared: 395099/26-27, 3950992627R and 395099-2627R are the same."""
    return re.sub('[^A-Z0-9]', '', g.invoice_key(text))


def _text(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if hasattr(value, 'strftime'):
        value = value.strftime('%d %b %Y')
    return ' '.join(str('' if value is None else value).split())


def document(value):
    """A ticket as the pool has it, by its ten digits; any other text as it is."""
    text = _text(value).upper()
    return text[-10:] if re.fullmatch(r'\d{13}|\d{3}-\d{10}', text) else text.zfill(10) if isinstance(value, (int, float)) and re.fullmatch(r'\d{7,9}', text) else text


def _heads(ws):
    """(number of the row with the headings, {field: place}, {shown name: place}, [places of remarks]) or the names that are missing."""
    best = None
    for n, row in enumerate(ws.iter_rows(max_row=TOP, values_only=True), 1):
        names = [headings.plain(x) for x in row]
        at = {}
        for k, (_, known) in FIELDS.items():
            i = next((names.index(x) for x in known if x in names and names.index(x) not in at.values()), None)
            if i is not None:
                at[k] = i
        lost = [FIELDS[k][0] for k in NEEDED if k not in at]
        if not lost:
            shown = {h: names.index(headings.plain(h)) for h in SHOWN if headings.plain(h) in names}
            return n, at, shown, [i for i, x in enumerate(names) if x in SAID]
        if len(lost) < len(NEEDED) and (best is None or len(lost) < len(best)):
            best = lost
    return best or [FIELDS[k][0] for k in NEEDED]


def _open(path):
    from openpyxl import load_workbook
    path = Path(path)
    if path.suffix.lower() not in ('.xlsx', '.xlsm'):
        raise ValueError('Save the file as an Excel workbook (.xlsx) first.')
    try:
        return load_workbook(path, read_only=True, data_only=True)
    except (OSError, ValueError, KeyError) as exc:
        raise ValueError(f'{path.name} could not be read as an Excel workbook ({exc}).') from None


def sheets(path):
    """The sheets of the workbook: [{name, ready, lost, chosen}]. The usual ones are chosen, else the only one that has the columns."""
    book, out = _open(path), []
    try:
        for ws in book.worksheets:
            ws.reset_dimensions()
            found = _heads(ws)
            out.append(dict(name=ws.title, ready=isinstance(found, tuple), lost=[] if isinstance(found, tuple) else found, chosen=False))
    finally:
        book.close()
    ready = [s for s in out if s['ready']]
    usual = [s for s in ready if s['name'].strip().casefold() in [u.casefold() for u in USUAL]]
    for s in usual[:1] or (ready if len(ready) == 1 else []):
        s['chosen'] = True
    return out


def _wanted(c):
    """The invoices whose lines are worth keeping in memory: those that wait, and those a line was taken for."""
    return {inv_key(r[0]) for r in c.execute("SELECT DISTINCT inv FROM item WHERE state='pending' AND branch<>'SLP' AND inv<>''")}


def read(home, path, names, say=lambda text: None):
    """The lines of the chosen sheets for the invoices that wait, and by invoice the number and the amount of the others."""
    names = [str(n) for n in names or ()]
    if not names:
        raise ValueError('Choose the sheet to read.')
    with closing(offsets.connect(home)) as c:
        wanted = _wanted(c)
    book = _open(path)
    rows, others, notes, total, lacks = [], {}, [], 0, set()
    try:
        for name in names:
            if name not in book.sheetnames:
                raise ValueError(f'The workbook has no sheet {name}.')
            ws = book[name]
            ws.reset_dimensions()
            found = _heads(ws)
            if not isinstance(found, tuple):
                raise ValueError(f'The sheet {name} lacks the column{"s" if len(found) > 1 else ""} {", ".join(found)}.')
            top, at, shown, said = found
            lacks |= {FIELDS[k][0] for k in ('word', 'order') if k not in at}
            say(f'Reading the sheet {name}')
            for n, row in enumerate(ws.iter_rows(min_row=top + 1, values_only=True), top + 1):
                cell = lambda k: row[at[k]] if k in at and at[k] < len(row) else None
                inv = _text(cell('inv')).upper()
                if not inv:
                    if any(cell(k) not in (None, '') for k in ('doc', 'billed')):
                        notes.append([name, n, 'It names no invoice.'])
                    continue
                total += 1
                if total % 20000 == 0:
                    say(f'Reading the sheet {name}: {total:,} lines')
                value, key = cell('billed'), inv_key(inv)
                try:
                    billed = e.round2(Decimal(_text(value).replace(',', ''))) if not isinstance(value, float) else e.round2(Decimal(repr(value)))
                except InvalidOperation:
                    notes.append([name, n, f'Its Billed Amount "{_text(value)[:40]}" is no number.' if _text(value) else 'It has no Billed Amount.'])
                    continue
                if key not in wanted:
                    x = others.setdefault(key, [inv, _text(cell('ccy')).upper(), 0, e.ZERO])
                    x[2] += 1
                    x[3] += billed
                    continue
                try:
                    code = order_codes.clean(cell('order'))
                except ValueError:
                    code = ''
                rows.append(dict(n=len(rows), sheet=name, row=n, inv=inv, key=key, doc=document(cell('doc'))[:200], ccy=_text(cell('ccy')).upper(), billed=billed, word=_text(cell('word')), order=code, sub=_text(cell('sub')),
                                 said=' | '.join(dict.fromkeys(filter(None, (_text(row[i]) for i in said if i < len(row)))))[:1000], more={h: _text(row[i]) for h, i in shown.items() if i < len(row) and _text(row[i])}))
    finally:
        book.close()
    return dict(name=Path(path).name, sheets=names, path=str(path), rows=rows, others=others, notes=notes[:500], bad=len(notes), total=total, lacks=sorted(lacks))


# ---- what waits, and what was taken before -----------------------------------------------------------

def _pending(c, allowed=None, side=True):
    """{invoice: [the pending lines]}, each a dict with root, the Line ID of the invoice line of OF."""
    out = defaultdict(list)
    for r in c.execute(f"SELECT i.id,i.line_uid,i.sub,i.period,i.inv,i.ofdoc,i.ccy,i.fc,i.aed,i.parent,i.branch FROM item i WHERE i.state='pending' AND i.branch<>'SLP' AND i.inv<>''{sides.only(c, 'i.sub') if side else ''} ORDER BY i.id").fetchall():
        if allowed is None or r['sub'] in allowed:
            x = dict(r)
            x['root'] = receivables.top(c, r)['line_uid'] if r['parent'] else r['line_uid']
            out[inv_key(r['inv'])].append(x)
    return out


def _print(x):
    return f"{x['doc']}|{x['ccy']}|{x['billed']}"


def _known(c, keys):
    """{invoice: [the lines taken before]}"""
    out = defaultdict(list)
    for r in c.execute(f'SELECT * FROM {TABLE} WHERE inv IN (SELECT value FROM json_each(?))', (json.dumps(sorted(keys)),)):
        out[r['inv']].append(r)
    return out


def _mark(rows, known, done):
    """Say in every line of a file for one invoice whether it was taken before: kept, loaded, or in the pool in another way (done: receivables.given).
    A line is found by document, currency and amount, first with the same word in Sale/Refund, then with any."""
    taken = Counter(receivables.key(k['doc']) for k in known if k['state'] == 'loaded')
    for x in rows:
        x['state'] = x['was'] = x['hit'] = ''
    for name, ours in ((lambda k: (k['print'], k['word']), lambda x: (_print(x), plain(x['word']))), (lambda k: k['print'], _print)):
        left = defaultdict(list)
        for k in reversed(known):
            if k['print']:
                left[name(k)].append(k)
        for x in rows:
            if not x['state'] and (some := left.get(ours(x))):
                hit = some.pop()
                x['state'], x['was'], x['hit'] = hit['state'], hit['line_uid'] or '', hit['id']
        used = {x['hit'] for x in rows if x['hit']}
        known = [k for k in known if k['id'] not in used]
    done = Counter(done)
    for (doc, fc), n in list(done.items()):  # what this file brought itself is in there as well
        less = min(n, taken[doc])
        done[doc, fc] -= less
        taken[doc] -= less
    for x in rows:
        if not x['state'] and x['doc']:
            for v in (x['fc'], -x['fc']):
                if done[receivables.key(x['doc']), v] > 0:
                    done[receivables.key(x['doc']), v] -= 1
                    x['state'] = 'pool'
                    break
    return rows


def _signed(rows, saying, whole):
    """Give the lines of an invoice their tag and their amount with a sign. whole: the entered values the invoice waits for."""
    for x in rows:
        x['tag'] = saying.get(plain(x['word']), '') if x['word'] else ''
        x['fc'] = -abs(x['billed']) if x['tag'] == 'Refund' else x['billed']
    if whole is None or not rows:
        return
    ours, written = sum((x['fc'] for x in rows), e.ZERO), sum((x['billed'] for x in rows), e.ZERO)
    if ours != whole and written == whole:
        for x in rows:
            x['fc'] = x['billed']
    elif ours != whole and whole and all(x['fc'] == 0 or (x['fc'] > 0) != (whole > 0) for x in rows):  # OF has the credit note the other way round
        for x in rows:
            x['fc'] = -x['fc']


def _code(text):
    """M164 for what a file can have in its subnominal column: 17029-164, M164, 164."""
    m = re.fullmatch(r'(?:17029[-/ ]?|M)?(\d{2,4})', text.strip().upper())
    return 'M' + m[1] if m else text.strip().upper()


def _fc(p):
    return Decimal(p['fc'] or p['aed'])


def _look(rows, waits, limit):
    """(state, gap, subs) of the new lines of an invoice against the pending lines of it."""
    whole = sum(map(_fc, waits), e.ZERO)
    aed = sum((Decimal(p['aed']) for p in waits), e.ZERO)
    fresh = [x for x in rows if not x['state']]
    gap = whole - sum((x['fc'] for x in fresh), e.ZERO)
    ccy = {p['ccy'] or '' for p in waits}
    if not fresh:
        return 'known', gap
    if any(x['ccy'] and x['ccy'] not in ccy for x in fresh) or len(ccy) > 1:
        return 'ccy', gap
    if gap == 0:
        return 'complete' if len(waits) == 1 or _shared(fresh, waits) else 'choose', gap
    if whole and abs(gap * aed / whole) <= limit:
        return 'small', gap
    return 'part' if (gap > 0) == (whole > 0) else 'over', gap


def _shared(fresh, waits):
    """{root: [lines]} when an invoice waits in several subnominals and the column of the file divides it exactly as OF has it; else None."""
    if len(waits) == 1:
        return {waits[0]['root']: fresh}
    by = defaultdict(list)
    for x in fresh:
        by[_code(x['sub'])].append(x)
    if len({p['sub'] for p in waits}) != len(waits) or set(by) != {p['sub'] for p in waits}:
        return None
    if any(sum((x['fc'] for x in by[p['sub']]), e.ZERO) != _fc(p) for p in waits):
        return None
    return {p['root']: by[p['sub']] for p in waits}


def _all(c, data, allowed):
    """[(invoice, its lines of the file, its pending lines, state, gap)] of the file that is open."""
    from operations import maximum
    waits, saying, limit, by = _pending(c, allowed), meanings(c), maximum(c), defaultdict(list)
    for x in data['rows']:
        if x['key'] in waits:
            by[x['key']].append(x)
    known, out = _known(c, by), []
    for key, rows in by.items():
        mine = waits[key]
        # lines of an earlier issue stay out of the sum the sign is decided by, so they are found first by the amounts as written
        for x in rows:
            x['fc'] = x['billed']
        done = Counter()
        for p in mine:
            if p['parent'] or known[key]:
                done += receivables.given(c, c.execute('SELECT * FROM item WHERE id=?', (p['id'],)).fetchone())
        _mark(rows, known[key], done)
        fresh = [x for x in rows if not x['state']]
        _signed(rows, saying, None)
        _signed(fresh, saying, sum(map(_fc, mine), e.ZERO))
        out.append((key, rows, mine, *_look(rows, mine, limit)))
    return out, saying


def unknown(rows, saying):
    """[[word as written, lines]] of the words nobody has said the meaning of."""
    n = Counter(x['word'] for x in rows if x['word'] and plain(x['word']) not in saying)
    seen = {}
    for w, k in n.most_common():
        seen.setdefault(plain(w), [w, 0])[1] += k
    return [v for k, v in seen.items() if k]


HEAD = ('Invoice', 'Subnominal', 'Period', 'Currency', 'Pending amount', 'Amount in the file', 'Difference', 'Lines', 'Taken before', 'Result')
OTHER = ('Invoice', 'Currency', 'Lines', 'Billed amount', 'What the app knows')


def overview(home, data, q, allowed=None):
    """The invoices of the open file that wait. state, sub, inv: filters."""
    size, page = max(1, min(int(q.get('size') or 25), 200)), max(0, int(q.get('page') or 0))
    with closing(offsets.connect(home)) as c:
        found, saying = _all(c, data, allowed)
        words_ = unknown([x for _, rows, *_ in found for x in rows if not x['state']], saying)
        counts, want, sub, part = Counter(f[3] for f in found), q.get('state', ''), str(q.get('sub') or '').strip().upper(), inv_key(q.get('inv', ''))
        order = {k: i for i, k in enumerate(STATES)}
        some = sorted((f for f in found if (not want or f[3] == want) and (not sub or any(p['sub'] == _code(sub) for p in f[2])) and (not part or part in f[0])), key=lambda f: (order[f[3]], f[0]))
        others = [] if not data['others'] else _others(c, data)
    rows, keys = [], []
    for key, lines, waits, state, gap in some[page * size:(page + 1) * size]:
        fresh = [x for x in lines if not x['state']]
        rows.append([waits[0]['inv'], ', '.join(sorted({p['sub'] for p in waits})), ', '.join(sorted({p['period'] for p in waits})), ', '.join(sorted({p['ccy'] or '' for p in waits})),
                     str(sum(map(_fc, waits), e.ZERO)), str(sum((x['fc'] for x in fresh), e.ZERO)), str(gap), len(fresh), len(lines) - len(fresh), STATES[state]])
        keys.append(key)
    return dict(name=data['name'], sheets=data['sheets'], lines=data['total'], headers=HEAD, rows=rows, keys=keys, total=len(some), page=page, counts={k: counts[k] for k in STATES if counts[k]}, states=STATES, words=words_, meanings=MEANINGS,
                lacks=data['lacks'], notes=data['notes'][:50], bad=data['bad'], others=others[:200], other_head=OTHER, other_count=len(others))


def _others(c, data):
    have = _known(c, data['others'])
    exist = {inv_key(r[0]) for r in c.execute("SELECT DISTINCT inv FROM item WHERE inv<>'' AND branch<>'SLP'")}
    out = []
    for key, (inv, ccy, n, billed) in sorted(data['others'].items(), key=lambda x: x[0]):
        out.append([inv, ccy, n, str(billed), 'Loaded before' if have.get(key) else 'Broken up already' if key in exist else 'Not among the invoices of the pool'])
    return out


LINE = ('n', 'doc', 'fc', 'tag', 'word', 'order', 'sub', 'said', 'ccy', 'billed', 'state', 'was', 'sheet', 'row')


def _target(p, kept=0):
    return dict(uid=p['line_uid'], root=p['root'], sub=p['sub'], period=p['period'], inv=p['inv'], ofdoc=p['ofdoc'], ccy=p['ccy'] or '', fc=p['fc'] or p['aed'], aed=p['aed'], kept=kept)


def invoice(home, data, key, allowed=None):
    """Everything of the file about one invoice: its lines, and the pending lines they can go to."""
    from operations import maximum
    with closing(offsets.connect(home)) as c:
        rows = [x for x in data['rows'] if x['key'] == key]
        found, saying = _all(c, dict(data, rows=rows), allowed)
        if not found:
            raise ValueError('The invoice does not wait for its documents any more. Read the file again.')
        _, rows, waits, state, gap = found[0]
        kept = Counter(r['root'] for r in _known(c, [key])[key] if r['state'] == 'kept')
        limit = maximum(c)
    share = _shared([x for x in rows if not x['state']], waits) or {}
    to = {x['n']: root for root, some in share.items() for x in some}
    return dict(key=key, state=state, said=STATES[state], gap=str(gap), limit=str(limit), targets=[_target(p, kept[p['root']]) for p in waits], tags=MEANINGS,
                rows=[dict({k: str(x[k]) if k in ('fc', 'billed') else x[k] for k in LINE}, more=x['more'], to=to.get(x['n'], '')) for x in rows], words=unknown(rows, saying))


# ---- taking lines ------------------------------------------------------------------------------------

def _by_uid(c, uid, allowed):
    r = c.execute("SELECT i.*,s.active FROM item i JOIN scope s ON s.sub=i.sub WHERE i.line_uid=? AND i.state='pending' AND i.branch<>'SLP'", (str(uid or ''),)).fetchone()
    if r is None or allowed is not None and r['sub'] not in allowed:
        raise ValueError('The invoice does not wait for its documents any more. Open it again.')
    if not r['active']:
        raise ValueError(f"{r['sub']} is inactive and read-only.")
    return r


def _money(text, what, n):
    text = str(text or '').strip()
    return str(split._amount(text, what, n)) if text else ''


def _clean(c, rows):
    """The lines of the screen, checked: dicts with doc, fc, aed, tag, comment, remarks, notes, order."""
    out, remarks = [], {}
    if not isinstance(rows, list) or len(rows) > MOST:
        raise ValueError(f'Take at most {MOST:,} lines at once.')
    for n, x in enumerate(rows, 1):
        if not isinstance(x, dict):
            raise ValueError('Enter the lines again.')
        tag = str(x.get('tag') or '').strip().title()
        if tag not in ('', *MEANINGS):
            raise ValueError(f'Line {n}: use Sale, Refund, Others or blank.')
        texts = {k: ' '.join(str(x.get(k) or '').split()) for k in ('comment', 'remarks', 'notes')}
        if any(len(v) > 2000 for v in texts.values()) or len(str(x.get('doc') or '')) > 200:
            raise ValueError(f'Line {n}: a text is too long.')
        if texts['remarks']:
            if texts['remarks'] not in remarks:
                remarks[texts['remarks']] = accounts.canonical(c, texts['remarks'])
            texts['remarks'] = remarks[texts['remarks']]
        out.append(dict(texts, doc=document(str(x.get('doc') or '')), fc=_money(x.get('fc'), 'entered value', n), aed=_money(x.get('aed'), 'AED amount', n), tag=tag, order=order_codes.clean(x.get('order')), on=bool(x.get('on', True)),
                        id=int(x['id']) if x.get('id') not in (None, '') else None, n=int(x['n']) if x.get('n') not in (None, '') else None))
    return out


def _load(home, c, r, lines, reason, accept, actor, partial):
    """Within a save: split the pending line r into these lines. Returns (Line IDs, what stays pending or None, the duplicates when nothing was done)."""
    if not lines:
        raise ValueError('Tick the lines to load.')
    parts = [{k: x[k] for k in ('doc', 'fc', 'aed', 'tag', 'comment', 'order')} for x in lines]
    if r['fc'] in (None, ''):  # the invoice has only an AED amount
        parts = [dict(p, aed=p['aed'] or p['fc'], fc='') for p in parts]
    done = split.check(r, parts, rest=True, most=MOST)
    rest = done[-1] if len(done) > len(lines) else None
    if rest and not partial:
        ccy = r['ccy'] or 'AED'
        raise ValueError(f"The lines make {Decimal(r['fc'] or r['aed']) - (rest[2] if rest[2] is not None else rest[3]):,.2f} of {ccy} {Decimal(r['fc'] or r['aed']):,.2f}. Tick that the invoice is loaded in part, or correct the amounts.")
    found = receivables.there(home, c, done, r['branch'])
    if found and not str(accept or '').strip():
        return [], None, found
    if found:
        from intake import reason_text
        accept, twice = reason_text(accept), {receivables.key(x[0]) for x in found}
        for p in done:
            if p[0] and receivables.key(p[0]) in twice:
                p[5] = (p[5] + ' | ' if p[5] else '') + 'Duplicate accepted: ' + accept
        reason += f' | Duplicates accepted ({len(twice)}): {accept}'
    uids = split._apply(c, r, done, reason, actor, 'SPLIT-' + uuid4().hex)
    c.executemany("UPDATE item SET remarks=CASE WHEN ?<>'' THEN ? ELSE remarks END,notes=CASE WHEN ?<>'' THEN ? ELSE notes END WHERE line_uid=?", [(x['remarks'], x['remarks'], x['notes'], x['notes'], u) for x, u in zip(lines, uids) if x['remarks'] or x['notes']])
    return uids, rest, []


def _write(c, r, root, lines, uids, rows, data, actor):
    """Remember lines: kept when uids is None, else loaded as these. rows: {n: line of the file}."""
    key = inv_key(r['inv'])
    for i, x in enumerate(lines):
        f = rows.get(x['n']) if x['n'] is not None else None
        loaded = uids is not None
        texts = (None,) * 6 if loaded else (x['aed'], x['order'], x['comment'], x['remarks'], x['notes'], f['said'] if f else x.get('said') or '')
        if x['id'] is not None:
            done = c.execute(f"UPDATE {TABLE} SET doc=?,fc=?,tag=?,aed=?,code=?,comment=?,remarks=?,notes=?,said=CASE WHEN ? THEN NULL ELSE said END,state=?,line_uid=?,actor=?,at=CURRENT_TIMESTAMP WHERE id=? AND state='kept' AND root=?",
                             (x['doc'], x['fc'], x['tag'], *texts[:5], loaded, 'loaded' if loaded else 'kept', uids[i] if loaded else '', actor, x['id'], root)).rowcount
            if not done:
                raise ValueError('Somebody changed these lines meanwhile. Open the invoice again.')
            continue
        c.execute(f'INSERT INTO {TABLE}(sub,root,inv,word,print,doc,fc,aed,tag,code,comment,remarks,notes,said,file,row,state,line_uid,actor) VALUES({",".join("?" * 19)})',
                  (r['sub'], root, key, plain(f['word']) if f else '', _print(f) if f else '', x['doc'], x['fc'], texts[0], x['tag'], *texts[1:], f"{data['name']} · {f['sheet']}" if f else '', f['row'] if f else None,
                   'loaded' if loaded else 'kept', uids[i] if loaded else '', actor))


def take(home, data, q, actor, allowed=None):
    """Load lines of one invoice to the Exception Pool, or keep them for cleaning.

    uid: the pending line. rows: the lines as the screen has them, n: line of the file, id: line that was kept, on: ticked. mode: load or keep.
    Kept lines are saved as they are now, ticked or not; load takes the ticked ones. gone: IDs of kept lines that were removed."""
    mode, partial = q.get('mode'), q.get('partial') == '1'
    if mode not in ('load', 'keep'):
        raise ValueError('Choose whether to load the lines or to keep them.')
    given, gone = json.loads(q.get('rows') or '[]'), [int(x) for x in json.loads(q.get('gone') or '[]')]
    files = {x['n']: x for x in data['rows']} if data else {}
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = _by_uid(c, q.get('uid'), allowed)
        root, lines = receivables.top(c, r)['line_uid'], _clean(c, given)
        used = [x['n'] for x in lines if x['n'] is not None]
        if len(set(used)) != len(used) or any(n not in files or files[n]['key'] != inv_key(r['inv']) for n in used):
            raise ValueError('The file was read again meanwhile. Open the invoice again.')
        if used:  # nobody took them in between
            some = [x for x in files.values() if x['key'] == inv_key(r['inv'])]
            _mark(some, _known(c, [inv_key(r['inv'])])[inv_key(r['inv'])], Counter())
            if any(files[n]['state'] for n in used):
                raise ValueError('Some of the lines were taken meanwhile. Open the invoice again.')
        for i in gone:
            c.execute(f"DELETE FROM {TABLE} WHERE id=? AND state='kept' AND root=?", (i, root))
        ticked = [x for x in lines if x['on']] if mode == 'load' else []
        kept = [x for x in lines if not x['on']] if mode == 'load' else lines
        if mode == 'keep' and not lines and not gone:
            raise ValueError('Tick the lines to keep.')
        _write(c, r, root, [x for x in kept if x['id'] is not None or mode == 'keep'], None, files, data, actor)
        if used and data.get('path'):
            _original(home, c, data, actor)
        if mode == 'keep':
            return dict(kept=len(lines), sub=r['sub'], inv=r['inv'])
        said = f"{SOURCE} {data['name']}" if used else 'Cleaned lines of the manual invoice file'
        uids, rest, twice = _load(home, c, r, ticked, (str(q.get('reason') or '').strip() + ' | ' if str(q.get('reason') or '').strip() else '') + said, q.get('accept'), actor, partial)
        if twice:
            c.rollback()
            return dict(duplicates=twice[:receivables.NAMED], twice=len(twice), headers=receivables.HEAD)
        _write(c, r, root, ticked, uids, files, data, actor)
        return dict(count=len(ticked), sub=r['sub'], inv=r['inv'], left=str(rest[3]) if rest else '', left_fc=str(rest[2]) if rest and rest[2] is not None else '', ccy=r['ccy'] or 'AED', rest=uids[-1] if rest else '')


def _original(home, c, data, actor):
    """Keep the uploaded workbook as it is, once."""
    import originals
    if not data.get('kept') and Path(data['path']).is_file():
        originals.keep(c, home, data['path'], SOURCE, actor=actor)
        data['kept'] = True


def take_all(home, data, q, actor, allowed=None, say=lambda text: None):
    """Load or keep every invoice of the file that is complete, or those of keys. An invoice with a document that is there already is left to be looked at."""
    mode, keys = q.get('mode'), set(json.loads(q.get('keys') or '[]'))
    if mode not in ('load', 'keep'):
        raise ValueError('Choose whether to load the lines or to keep them.')
    out, left = dict(invoices=0, lines=0, subs=set()), []
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        found, saying = _all(c, data, allowed)
        plan = []
        for key, rows, waits, state, _ in found:
            if keys and key not in keys or state == 'known' or not keys and state != 'complete' and mode == 'load':
                continue
            fresh = [x for x in rows if not x['state']]
            share = _shared(fresh, waits)
            why = STATES[state] if state != 'complete' and mode == 'load' else 'It waits in several subnominals: say which lines go where.' if not share else 'A line has no document.' if mode == 'load' and any(not x['doc'] for x in fresh) else \
                'Say what its words under Sale/Refund mean first.' if mode == 'load' and unknown(fresh, saying) else ''
            if why:
                left.append([waits[0]['inv'], ', '.join(sorted({p['sub'] for p in waits})), why])
                continue
            plan += [(p, share[p['root']]) for p in waits]
        if mode == 'load' and plan:
            say('Looking for documents that are there already')
            typed = lambda x: [x['doc'], '', x['fc'], x['fc'], '']
            again = defaultdict(set)
            for x in receivables.there(home, c, [typed(x) for _, some in plan for x in some]):
                again[receivables.key(x[0])].add(x[1])
            bad = {p['inv'] for p, some in plan if any(receivables.key(x['doc']) in again for x in some)}
            left += [[inv, ', '.join(sorted({p['sub'] for p, _ in plan if p['inv'] == inv})), 'A document is a receivable already, or is there twice.'] for inv in sorted(bad)]
            plan = [x for x in plan if x[0]['inv'] not in bad]
        for n, (p, some) in enumerate(plan, 1):
            if n % 50 == 0:
                say(f'{n:,} of {len(plan):,} invoices')
            r = _by_uid(c, p['line_uid'], allowed)
            lines = [dict(doc=x['doc'], fc=str(x['fc']) if p['fc'] else '', aed='' if p['fc'] else str(x['fc']), tag=x['tag'], order=x['order'], comment='', remarks='', notes='', n=x['n'], id=None) for x in some]
            uids = None
            if mode == 'load':
                try:
                    done = split.check(r, lines, rest=True, most=MOST)
                except ValueError as exc:
                    left.append([p['inv'], p['sub'], str(exc)])
                    continue
                uids = split._apply(c, r, done, f"{SOURCE} {data['name']}", actor, 'SPLIT-' + uuid4().hex)
            _write(c, r, p['root'], lines, uids, {x['n']: x for x in some}, data, actor)
            out['invoices'] += 1
            out['lines'] += len(lines)
            out['subs'].add(p['sub'])
        if out['invoices']:
            _original(home, c, data, actor)
    return dict(out, subs=sorted(out['subs']), mode=mode, left=left[:200], left_count=len(left), left_head=('Invoice', 'Subnominal', 'Why it was left'))


# ---- lines that are kept for cleaning ----------------------------------------------------------------

KEPT = ('Invoice', 'Subnominal', 'Period', 'Currency', 'Pending amount', 'Amount in cleaning', 'Difference', 'Lines', 'To complete', 'Last change', 'By')


def _roots(c, roots):
    """{root: the line that waits for it now}"""
    out = {}
    for root in roots:
        r = c.execute("""WITH RECURSIVE b(id) AS (SELECT id FROM item WHERE line_uid=? UNION SELECT i.id FROM b JOIN item i ON i.parent=b.id)
            SELECT i.* FROM b JOIN item i ON i.id=b.id WHERE i.state='pending' ORDER BY i.id DESC LIMIT 1""", (root,)).fetchone()
        if r:
            out[root] = dict(r, root=root)
    return out


def kept(home, q, allowed=None):
    """The invoices with lines under cleaning."""
    size, page = max(1, min(int(q.get('size') or 25), 200)), max(0, int(q.get('page') or 0))
    sub, inv = str(q.get('sub') or '').strip(), inv_key(q.get('inv', ''))
    with closing(offsets.connect(home)) as c:
        found = {}
        for r in c.execute(f"SELECT root,sub,inv,fc,doc,actor,at FROM {TABLE} WHERE state='kept'{sides.only(c)} ORDER BY at"):
            if (allowed is None or r['sub'] in allowed) and (not sub or r['sub'] == e.normalize_sub(sub)) and (not inv or inv in r['inv']):
                x = found.setdefault(r['root'], dict(sub=r['sub'], inv=r['inv'], n=0, fc=e.ZERO, open=0))
                x['n'] += 1
                x['fc'] += Decimal(r['fc'] or 0)
                x['open'] += not r['doc'] or not r['fc']
                x['at'], x['by'] = r['at'], r['actor']
        roots = sorted(found, key=lambda k: (found[k]['sub'], found[k]['inv']))
        some = roots[page * size:(page + 1) * size]
        now = _roots(c, some)
    rows = []
    for k in some:
        x, p = found[k], now.get(k)
        whole = Decimal(p['fc'] or p['aed']) if p else None
        rows.append([p['inv'] if p else x['inv'], x['sub'], p['period'] if p else '', p['ccy'] or 'AED' if p else '', str(whole) if p else '', str(x['fc']), str(whole - x['fc']) if p else '', x['n'], x['open'] or '' if p else 'Waits no more', x['at'][:16], x['by']])
    return dict(headers=KEPT, rows=rows, roots=some, total=len(roots), page=page, lines=sum(x['n'] for x in found.values()))


def count(c):
    """{Line ID of the invoice line of OF: lines kept for it}"""
    return dict(c.execute(f"SELECT root,count(*) FROM {TABLE} WHERE state='kept' GROUP BY root"))


def kept_lines(home, root, allowed=None):
    from operations import maximum
    with closing(offsets.connect(home)) as c:
        rows = c.execute(f"SELECT * FROM {TABLE} WHERE root=? AND state='kept' ORDER BY id", (str(root or ''),)).fetchall()
        if not rows or allowed is not None and rows[0]['sub'] not in allowed:
            raise ValueError('No line of this invoice is kept any more.')
        p = _roots(c, [root]).get(root)
        limit = maximum(c)
    return dict(key=rows[0]['inv'], root=root, sub=rows[0]['sub'], limit=str(limit), tags=MEANINGS, targets=[_target(p, len(rows))] if p else [],
                rows=[dict(id=r['id'], doc=r['doc'], fc=r['fc'] or '', aed=r['aed'] or '', tag=r['tag'] or '', word=r['word'], order=r['code'] or '', comment=r['comment'] or '', remarks=r['remarks'] or '', notes=r['notes'] or '', said=r['said'] or '',
                           file=r['file'], row=r['row'], by=r['actor'], at=r['at'][:16]) for r in rows])


def forget(home, roots, actor, allowed=None):
    """Take every line of these invoices out of cleaning. The next file offers them again."""
    if not isinstance(roots, list) or not roots:
        raise ValueError('Choose the invoice.')
    n = 0
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        for root in roots:
            r = c.execute(f"SELECT sub FROM {TABLE} WHERE root=? AND state='kept' LIMIT 1", (str(root),)).fetchone()
            if r and allowed is not None and r['sub'] not in allowed:
                raise ValueError('This subnominal is outside your assignment.')
            n += c.execute(f"DELETE FROM {TABLE} WHERE root=? AND state='kept'", (str(root),)).rowcount
    return dict(lines=n)


def subs_of(home, roots=(), uids=()):
    """The subnominals of invoices, by the Line ID of their OF line, or of their pending line."""
    with closing(offsets.connect(home)) as c:
        return sorted({r[0] for some in (roots, uids) for r in c.execute('SELECT DISTINCT sub FROM item WHERE line_uid IN (SELECT value FROM json_each(?))', (json.dumps([str(x) for x in some]),))} |
                      {r[0] for r in c.execute(f'SELECT DISTINCT sub FROM {TABLE} WHERE root IN (SELECT value FROM json_each(?))', (json.dumps([str(x) for x in roots]),))})


def subs_in(home, data, allowed=None):
    with closing(offsets.connect(home)) as c:
        have = {x['key'] for x in data['rows']}
        return sorted({p['sub'] for k, some in _pending(c, allowed).items() if k in have for p in some})


def rejoin(c, parts):
    """Within the undoing of a split, before its parts go: the lines that made them are kept for cleaning again, as they were loaded."""
    for uid in parts:
        r = c.execute(f"SELECT id FROM {TABLE} WHERE line_uid=? AND state='loaded'", (uid,)).fetchone()
        if r:
            x = c.execute('SELECT doc,fc,aed,tag,comment,remarks,notes FROM item WHERE line_uid=?', (uid,)).fetchone()
            code = order_codes.of(c, [uid]).get(uid, '')
            c.execute(f"UPDATE {TABLE} SET state='kept',line_uid='',doc=?,fc=?,aed=?,tag=?,comment=?,remarks=?,notes=?,code=?,at=CURRENT_TIMESTAMP WHERE id=?", (x['doc'] or '', x['fc'], '', x['tag'], x['comment'], x['remarks'], x['notes'], code, r['id']))
