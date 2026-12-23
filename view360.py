"""360 view: everything the workspace holds about a document, on one screen, in Excel and as a PDF report.

A search can be a ticket, any other document number, an invoice, an OF DOC, a Line ID, an EMD number
or a reconciliation group. It is widened to the ticket's originals and reissues (the reissue
register) and to the numbers just before and after each of them, which are its conjunction tickets
when they have data too; those are listed apart and never added to the document's own totals.

collect() reads the databases: exception and offset lines in every state, reconciliations and
reopenings, splits, changes of the notes, LG, RAF, Paid Seat, EMD, Reissue, Short / Over and CCD lines
of its invoices. search_files() adds what the uploaded OF, SLP, CCD and Exchange IT files say: they
are not indexed by document, so each file is read once from start to end.
"""
import io
import json
import re
from collections import OrderedDict, defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import close_tools as ct
import datastore
import emd
import engine as e
import generation as g
import intake
import offsets
import people
import report_style
import short_over
import ticket360
import tickets
import wildcard

MAX_TICKETS = 60   # documents one search is widened to
MAX_ROWS = 2000    # rows kept of a section
MAX_MATCHES = 200  # documents listed for a search with *
OWN, NEXT, PREVIOUS = 'Searched', 'Next number (possible conjunction)', 'Previous number (possible conjunction)'
FINANCE = ('Ticket', *ct.HEAD[1:])
FILE_ROLES = ('OF', 'SLP', 'CCD', 'Exchange IT')
CCD_HEAD = ('Ticket', 'Coverage', 'Invoice', 'Document', 'Carrier', 'Sale / Refund', 'Billing currency', 'Billed amount', 'Charge currency', 'Charge amount', 'Source file', 'Source line')
OF_HEAD = ('Matched text', 'Month', 'Subnominal', 'Batch Source', 'Document Number', 'Invoice Number', 'GL Date', 'Currency', 'Entered Value', 'Accounted AED', 'Reconciliation Code', 'Source file', 'Source line')
SLP_HEAD = ('Matched text', 'Account Code', 'JV Source', 'Other Reference', 'Reference No', 'Fin. Year', 'Currency', 'Amount', 'Default AED', 'Coverage', 'Source file', 'Source line')
XIT_HEAD = ('Matched text', 'Account Code', 'S / R', 'Document', 'Month', 'AED', 'Source file', 'Source line')


# ---- what the search is about ---------------------------------------------------------------------------

def _short(t):
    return t[-10:]


def _identify(p, c, text):
    """(what the text is, documents, invoices, (condition, arguments) of pool lines without a document) for the text typed."""
    t = ' '.join(str(text or '').split())
    if not t or len(t) > 150:
        raise ValueError('Enter a ticket, document, invoice, OF DOC, Line ID, EMD number or reconciliation group.')
    key = tickets.ticket(t)
    if key:
        return 'Ticket', [key], [], None
    up = t.upper()
    found = p.execute('SELECT doc,inv FROM item WHERE line_uid=?', (up,)).fetchone()
    if found:
        return 'Line ID', [tickets.ticket(found['doc']) or found['doc']] if found['doc'] else [], [found['inv']] if found['inv'] and not found['doc'] else [], ('item.line_uid=?', [up])
    m = re.fullmatch(r'([A-Z0-9-]{6,30})/G([0-9]{3,9})', up)
    if m:
        child = p.execute('SELECT child FROM offset_group_number WHERE code=? AND n=?', (m[1], int(m[2]))).fetchone()
        docs = [r[0] for r in p.execute("SELECT DISTINCT doc FROM item WHERE reco_group=? AND doc<>''", (child[0],))] if child else []
        return 'Reconciliation group', [tickets.ticket(d) or d for d in docs], [], ('item.reco_group=?', [child[0] if child else '-'])
    inv = e.ccd_ref(t) if re.fullmatch(r'\d+/\d{2}-\d{2}', t) else up
    docs = [r[0] for r in p.execute("SELECT DISTINCT doc FROM item WHERE inv=? AND doc<>''", (inv,))]
    if docs or p.execute('SELECT 1 FROM item WHERE inv=? LIMIT 1', (inv,)).fetchone() or c.execute('SELECT 1 FROM ccd WHERE invoice=? LIMIT 1', (inv,)).fetchone():
        docs += [r[0] for r in c.execute("SELECT DISTINCT doc FROM ccd WHERE invoice=? AND doc<>'' AND " + intake.CCD_CURRENT.format(db='', t='ccd'), (inv,)) if r[0] not in docs]
        return 'Invoice', [tickets.ticket(d) or d for d in docs], [inv], None
    if p.execute('SELECT 1 FROM item WHERE doc=? LIMIT 1', (t,)).fetchone():
        return 'Document', [t], [], None
    docs = [r[0] for r in p.execute("SELECT DISTINCT doc FROM item WHERE ofdoc=? AND doc<>''", (t,))]
    if docs or p.execute('SELECT 1 FROM item WHERE ofdoc=? LIMIT 1', (t,)).fetchone():
        return 'OF DOC', [tickets.ticket(d) or d for d in docs], [], ("item.doc='' AND item.ofdoc=?", [t])
    return 'Document', [t], [], None


def _root(p, t):
    root = tickets.resolve_any(p, t)
    if not root and len(t) == 10:
        both = p.execute('SELECT reissued FROM ticket_link WHERE length(reissued)=13 AND substr(reissued,4)=? UNION SELECT original FROM ticket_link WHERE length(original)=13 AND substr(original,4)=? UNION SELECT reissued FROM ticket_link WHERE reissued=? UNION SELECT original FROM ticket_link WHERE original=? LIMIT 2', (t, t, t, t)).fetchall()
        if len(both) > 1:
            raise ValueError('This short ticket has multiple register matches. Enter the full carrier-prefixed ticket.')
    return root


def _family(p, root):
    return [r[0] for r in p.execute('WITH RECURSIVE f(t) AS (VALUES(?) UNION SELECT l.reissued FROM ticket_link l JOIN f ON l.original=f.t) SELECT t FROM f ORDER BY t', (root,))]


def _relate(p, kind, docs):
    """(relationship of every document, original of the first ticket). The searched ones come first."""
    out, original, cut = OrderedDict(), '', len(docs) > MAX_TICKETS
    for d in docs[:MAX_TICKETS]:
        t = tickets.ticket(d)
        if not t:
            out.setdefault(d, OWN)
            continue
        root = _root(p, t)
        family = _family(p, root) if root else [t]
        me = t if t in family else next((x for x in family if _short(x) == _short(t)), t)
        original = original or root
        out[me] = 'Searched and original' if me == root else OWN
        for x in family:
            out.setdefault(x, 'Original' if x == root else 'Reissued')
    return out, original, cut


def _long(p, c, members):
    """{10-digit number: the tickets with an airline code that the pools and registers hold for it}."""
    short = sorted({_short(t) for t in members if len(t) == 10 and tickets.ticket(t)})
    marks, out = ','.join('?' * len(short)), defaultdict(set)
    if not short:
        return out
    for db, sql in ((p, f'SELECT DISTINCT doc FROM item WHERE length(doc)>=13 AND substr(doc,-10) IN ({marks})'),
                    (c, f"SELECT DISTINCT carrier||doc FROM ref_line WHERE doc IN ({marks}) AND carrier<>''"),
                    *((c, f'SELECT DISTINCT {col} FROM {table} WHERE length({col})>=13 AND substr({col},-10) IN ({marks})') for table, col in (('emd_row', 'emd'), ('emd_row', 'ticket'), ('paid_row', 'ticket')))):
        for r in db.execute(sql, short):
            t = tickets.ticket(r[0])
            if t and len(t) == 13:
                out[_short(t)].add(t)
    return out


def _variants(p, c, members, airline=''):
    """Every way a document of the family is written in the pools and registers, to the document.

    airline: the code typed with the ticket. Without one, a number counts with every code it is stored with.
    """
    same = defaultdict(set)
    for t in members:
        if tickets.ticket(t):
            same[_short(t)].add(t)
    out = {}
    for t in members:
        out[t] = t
        if len(t) == 13 and tickets.ticket(t):
            out[t[:3] + '-' + t[3:]] = t
            if len(same[_short(t)]) == 1:
                root = tickets.resolve(p, _short(t))
                if not root or root == tickets.resolve(p, t):
                    out[_short(t)] = t
    for short, found in _long(p, c, members).items():
        for t in found:
            if t not in out and (not airline or t[:3] == airline):
                out[t] = out[t[:3] + '-' + t[3:]] = short
    return out


def _tables(p, c, variants, airline=''):
    for db in (p, c):
        db.execute('DROP TABLE IF EXISTS temp.family_lookup')
        db.execute('CREATE TEMP TABLE family_lookup(raw TEXT PRIMARY KEY, ticket TEXT NOT NULL)')
        db.executemany('INSERT INTO family_lookup VALUES(?,?)', variants.items())
    c.execute('DROP TABLE IF EXISTS temp.family_reference')
    c.execute('CREATE TEMP TABLE family_reference(doc,carrier,ticket,PRIMARY KEY(doc,carrier)) WITHOUT ROWID')
    for t in set(variants.values()):
        if tickets.ticket(t):
            c.execute('INSERT OR IGNORE INTO family_reference VALUES(?,?,?)', (_short(t), t[:3] if len(t) == 13 else airline, t))


def _has_data(p, c, t):
    raws = [t, _short(t)] + ([t[:3] + '-' + t[3:]] if len(t) == 13 else [])
    marks = ','.join('?' * len(raws))
    if p.execute(f"SELECT 1 FROM item WHERE doc IN ({marks}) AND state<>'opening-retired' LIMIT 1", raws).fetchone():
        return True
    if c.execute("SELECT 1 FROM ref_line WHERE doc=? AND (?='' OR carrier IN (?,'')) LIMIT 1", (_short(t), t[:3] if len(t) == 13 else '', t[:3] if len(t) == 13 else '')).fetchone():
        return True
    if c.execute(f'SELECT 1 FROM emd_row WHERE emd IN ({marks}) OR ticket IN ({marks}) LIMIT 1', (*raws, *raws)).fetchone():
        return True
    return c.execute(f'SELECT 1 FROM paid_row WHERE ticket IN ({marks}) LIMIT 1', raws).fetchone() is not None


def _neighbours(p, c, members):
    """The numbers just before and after the tickets that have data of their own."""
    known, out = {_short(t) for t in members if tickets.ticket(t)}, OrderedDict()
    for t in list(members):
        if not tickets.ticket(t):
            continue
        for step, label in ((1, NEXT), (-1, PREVIOUS)):
            n = int(_short(t)) + step
            if not 0 < n < 10 ** 10 or f'{n:010d}' in known:
                continue
            other = t[:-10] + f'{n:010d}'
            if other not in out and _has_data(p, c, other):
                out[other] = f'{label} of {t}' if len(members) > 1 else label
    return out


# ---- the sections ---------------------------------------------------------------------------------------

def _sections(p, c, invoices, also, variants, carriers):
    """(key, title, headings, rows, amount columns, (subnominal, AED) columns or None)."""
    def finance(where, args=()):
        for r in ct.values(p, where, args):
            yield [variants.get(r[3], r[3] or r[7] or r[6]), *r[1:]]
    mine = '(item.doc IN (SELECT raw FROM family_lookup)'
    extra = []
    if invoices:
        mine += f" OR item.doc='' AND item.inv IN ({','.join('?' * len(invoices))})"
        extra = list(invoices)
    if also:
        mine += f' OR {also[0]}'
        extra += also[1]
    mine += ')'
    money = (9, 10)
    yield 'open', 'Open lines (Exception Pool)', FINANCE, finance("item.state IN ('open','pending') AND " + mine, extra), money, (1, 10)
    yield 'offset', 'Offset lines (Offset Pool)', FINANCE, finance("item.state='offset' AND " + mine, extra), money, (1, 10)
    yield 'replaced', 'Lines replaced by a split or breakup', FINANCE, finance(f"item.state NOT IN ('open','pending','offset') AND ({mine} OR item.id IN (SELECT parent FROM item WHERE parent IS NOT NULL AND {mine}))", extra * 2), money, (1, 10)
    groups = f"SELECT DISTINCT reco_group FROM item WHERE state='offset' AND {mine}"
    yield 'reco', 'Reconciliations', ('Group', 'Subnominal', 'Offset on', 'Document', 'Treatment', 'Difference AED', 'Exchange Impact AED', 'Reason', 'Local account'), (
        [f"{r['code']}/G{r['n']:03}" if r['code'] else r['id'], r['sub'], r['day'], r['doc'], r['mode'], r['residual'], r['impact'], r['reason'], r['actor']] for r in p.execute(
            f"SELECT g.*,n.code,n.n FROM offset_group g LEFT JOIN offset_group_number n ON n.child=g.id WHERE g.id IN ({groups}) ORDER BY g.day,g.id", extra)), (5, 6), None
    uids = f"SELECT line_uid FROM item WHERE {mine}"
    yield 'reopened', 'Reopened offset cases', ('Group', 'Subnominal', 'Reopened on', 'Reopened by', 'Reason', 'Reversal AED', 'Line ID'), (
        list(r) for r in p.execute(f'SELECT h.code,h.sub,h.day,h.actor,h.reason,h.impact,i.line_uid FROM group_reversal_item i JOIN group_reversal h ON h.child=i.child WHERE i.line_uid IN ({uids}) ORDER BY h.day', extra)), (5,), None
    yield 'splits', 'Splits', ('Split on', 'Line ID', 'Parts', 'Reason', 'Split by', 'Undone'), (
        [r['at'], r['line_uid'], '; '.join(f'{u} {d} {a}' for u, d, _, a in json.loads(r['parts'])), r['reason'], r['actor'], r['undone_at']] for r in p.execute(f'SELECT * FROM item_split WHERE line_uid IN ({uids}) ORDER BY at', extra)), (), None
    for role in ticket360.DEFAULT:
        def refs(role=role):
            for r in ticket360.reader(c, role, " AND l.doc IN (SELECT doc FROM family_reference) AND EXISTS (SELECT 1 FROM family_reference k WHERE k.doc=l.doc AND k.carrier IN (l.carrier,''))"):
                yield [r[1] + r[0] if (r[1] + r[0]) in carriers else r[0], *r]
        yield role.lower(), f'{role} pool', ('Ticket', 'Document', *ticket360.REF_HEAD[1:]), refs(), (7, 8), (None, 8)
    yield 'paid', 'Paid Seat', ('Ticket', 'Stored ticket', 'Month', 'Paid Seat FC', 'Source file', 'Source line'), (list(r) for r in c.execute(
        'SELECT k.ticket,r.ticket,f.period,r.fc,f.name,r.line FROM family_lookup k JOIN paid_row r ON r.ticket=k.raw JOIN paid_file f ON f.id=r.file ORDER BY r.file,r.line')), (3,), None
    yield 'emd', 'EMD', ('Ticket', *emd.HEAD), emd.matched(c), (5, 6), (None, 6)
    yield 'reissue', 'Reissue register', ('Ticket', 'Direct original', 'Month', 'Source file', 'Uploaded by', 'Uploaded'), (list(r) for r in p.execute(
        "SELECT l.reissued,l.original,t.period,t.name,t.actor,replace(substr(t.at,1,16),'T',' ') FROM ticket_link l JOIN ticket_file t ON t.id=l.file JOIN family_lookup f ON l.reissued=f.raw WHERE f.ticket=l.reissued ORDER BY l.original,l.reissued")), (), None
    yield 'short', 'Short / Over Collection', ('Ticket', *short_over.HEAD), (list(r) for r in short_over.matched(c)), (6,), (None, 6)
    yield 'notes', 'Changes of comments, remarks and notes', ('Changed', 'Line ID', 'Changed by', 'From', 'Before', 'After'), (
        [r['at'], r['line_uid'], r['actor'], r['source'], _noted(r['before_json']), _noted(r['after_json'])] for r in p.execute(f'SELECT * FROM annotation_audit WHERE line_uid IN ({uids}) ORDER BY id', extra)), (), None


def _noted(text):
    return '; '.join(f'{k.capitalize()}: {v}' for k, v in json.loads(text or '{}').items() if v)


MATCH_HEAD = ('Document', 'Type', 'Found in', 'Open lines', 'Open AED')


def find(home, text):
    """The documents that fit a search with * (wildcard.single), with where each is held and its open balance."""
    text = wildcard.clean(text)
    ticket360.need(home)
    emd.need(home)
    out = {}  # document as shown -> [type, places, open lines, open AED]
    coded = bool((wildcard.split(text) or ('',))[0])

    def add(value, kind, place, lines=0, aed=e.from_cents(0)):
        t = tickets.ticket(value)
        shown = (t if coded else _short(t)) if t else value
        one = out.setdefault(shown, ['Ticket' if t and kind != 'EMD' else kind, [], 0, e.from_cents(0)])
        if place not in one[1]:
            one[1].append(place)
        one[2] += lines
        one[3] += aed
    with closing(offsets.connect(home)) as p, closing(e.db(home)) as c:
        import related
        tickets.prepare(p); related.paid_schema(c); ticket360.schema(c); emd.schema(c); short_over.schema(c)
        p.execute('BEGIN'); c.execute('BEGIN')
        places = {'open': 'Exception Pool', 'pending': 'Exception Pool', 'offset': 'Offset Pool'}
        inv = [wildcard.match('inv', text)]
        if re.fullmatch(r'[0-9*]+/[0-9*]{2}-[0-9*]{2}', text):
            inv.append(wildcard.match('inv', re.sub('[/-]', '', text) + 'R'))
        for col, kind, (sql, args) in (('doc', 'Document', wildcard.ticket('doc', text)), ('inv', 'Invoice', wildcard.either(*inv)), ('ofdoc', 'OF DOC', wildcard.match('ofdoc', text))):
            for value, state, n, total in p.execute(f"SELECT {col},state,count(*),sum({e.cents('aed')}) FROM item WHERE {sql} AND state<>'opening-retired' GROUP BY {col},state", args):
                now = state in ('open', 'pending')
                add(value, kind, places.get(state, 'Earlier lines'), n if now else 0, e.from_cents(total if now else 0))
        sql, args = wildcard.either(*(wildcard.ticket(x, text) for x in ('l.reissued', 'l.original')))
        for pair in p.execute(f'SELECT l.reissued,l.original FROM ticket_link l WHERE {sql}', args):
            for value in pair:
                if wildcard.fits(text, value):
                    add(value, 'Ticket', 'Reissue Pool')
        filt, args, _ = ticket360.matching(text)
        for role, carrier, doc in c.execute('SELECT DISTINCT f.role,l.carrier,l.doc FROM ref_line l JOIN ref_upload f ON f.id=l.file WHERE 1=1' + filt, args):
            add(carrier + doc if carrier and coded else doc, 'Ticket', role + ' Pool')
        for table, col, kind, place in (('emd_row', 'emd', 'EMD', 'EMD register'), ('emd_row', 'ticket', 'Ticket', 'EMD register'), ('paid_row', 'ticket', 'Ticket', 'Paid Seat'), ('soc_line', 'doc', 'Document', 'Short / Over')):
            sql, args = wildcard.ticket(col, text)
            for (value,) in c.execute(f"SELECT DISTINCT {col} FROM {table} WHERE {col}<>'' AND {sql}", args):
                add(value, kind, place)
    rows = [[d, kind, ', '.join(sorted(at)), n, str(aed)] for d, (kind, at, n, aed) in sorted(out.items())]
    return dict(searched=text, headers=MATCH_HEAD, matches=rows[:MAX_MATCHES], total=len(rows))


def collect(home, text):
    """Everything the databases hold about a document, its originals, reissues and conjunction tickets."""
    ticket360.need(home)
    emd.need(home)
    with closing(offsets.connect(home)) as p, closing(e.db(home)) as c:
        import related
        tickets.prepare(p); related.paid_schema(c); ticket360.schema(c); emd.schema(c); short_over.schema(c)
        p.execute('BEGIN'); c.execute('BEGIN')
        kind, docs, invoices, also = _identify(p, c, text)
        members, original, cut = _relate(p, kind, docs)
        near = _neighbours(p, c, members)
        everyone = OrderedDict(members, **near)
        typed = tickets.ticket(' '.join(str(text or '').split()))
        airline = typed[:3] if typed and len(typed) == 13 else ''
        variants = _variants(p, c, everyone, airline)
        _tables(p, c, variants, airline)
        invoices = list(dict.fromkeys([*invoices]))
        sections, per = [], {t: {} for t in everyone}  # per: document -> section -> [lines, AED or None]
        lines, found = defaultdict(lambda: [0, e.ZERO]), set(invoices)  # lines: (open/offset, document, subnominal) -> [lines, AED]
        for key, title, head, rows, money, amount in _sections(p, c, invoices, also, variants, set(everyone)):
            kept, own, others, total = [], 0, 0, e.ZERO
            for r in rows:
                if len(kept) < MAX_ROWS:
                    kept.append([str(v) if isinstance(v, Decimal) else v for v in r])
                aed = Decimal(r[amount[1]] or 0) if amount else None
                if head[0] == 'Ticket':
                    cell = per.setdefault(r[0], {}).setdefault(key, [0, None])
                    cell[0] += 1
                    if amount:
                        cell[1] = (cell[1] or e.ZERO) + aed
                if head[0] == 'Ticket' and r[0] in near:
                    others += 1
                else:
                    own += 1
                    total += aed or e.ZERO
                if key in ('open', 'offset'):
                    at = lines[key, r[0], r[1]]
                    at[0] += 1
                    at[1] += aed
                    found.add(r[7] or '')
            if own or others:
                one = dict(key=key, title=title, headers=list(head), rows=kept, count=own, others=others, money=list(money))
                sections.append(dict(one, aed=str(total)) if amount else one)
        found = sorted(found - {''})[:40]
    out = dict(searched=str(text).strip(), kind=kind, original=original, cut=cut,
               members=[dict(ticket=t, relationship=rel, near=t in near, pools={k: [n, None if a is None else str(a)] for k, (n, a) in per.get(t, {}).items()}) for t, rel in everyone.items()],
               sections=sections, invoices=found, searched_files=None,
               airlines=sorted({t[:3] for t, m in variants.items() if len(t) == 13 and typed and len(typed) == 10 and m == typed}))
    out['position'], out['facts'] = _position(out, lines, near)
    out['files'] = _file_status(home)
    return out


def _position(out, lines, near):
    """(open and offset balance by subnominal, sentences that say where the document stands)."""
    by = defaultdict(lambda: [0, e.ZERO, 0, e.ZERO])
    for (key, t, sub), (n, aed) in lines.items():
        if t not in near:
            at = 0 if key == 'open' else 2
            by[sub][at] += n
            by[sub][at + 1] += aed
    position = [[s, v[0], str(v[1]), v[2], str(v[3])] for s, v in sorted(by.items())]
    opened = {s: v[1] for s, v in by.items() if v[0]}
    say = []
    count = lambda n, one, many=None: f'{n:,} {one if n == 1 else many or one + "s"}'
    if opened:
        total = sum(opened.values(), e.ZERO)
        say.append(f'{count(sum(v[0] for v in by.values()), "line")} open, AED {total:,.2f}: ' + '; '.join(f'{s} {a:,.2f}' for s, a in sorted(opened.items())) + '.')
    elif by:
        say.append('No line is open. ' + count(sum(v[2] for v in by.values()), 'line') + ' in the Offset Pool.')
    else:
        say.append('Nothing in the Exception Pool or the Offset Pool.')
    if len(opened) > 1:
        total = sum(opened.values(), e.ZERO)
        say.append(f'Open in {len(opened)} subnominals ({", ".join(sorted(opened))}). ' + ('Together they net to zero: a transfer between the subnominals in OF would clear them.' if not total else f'Together AED {total:,.2f}. Check whether one side was booked to the wrong subnominal.'))
    apart = defaultdict(dict)
    for (key, t, sub), (n, aed) in lines.items():
        if key == 'open' and t in near:
            apart[t][sub] = [n, aed]
    for t, subs in apart.items():
        for sub, (n, aed) in sorted(subs.items()):
            both = aed + opened[sub] if sub in opened else None
            say.append(f'{t} has the {"next" if near[t].startswith("Next") else "previous"} number and {count(n, "open line")} in {sub}, AED {aed:,.2f}.'
                       + ('' if both is None else ' Together they net to zero: probably conjunction tickets that share the exception.' if not both else f' Together with this document AED {both:,.2f}.'))
    for s in out['sections']:
        if s['key'] in ('lg', 'raf', 'emd', 'short') and 'aed' in s:
            say.append(f'{s["title"]}: {count(s["count"], "line")}, AED {Decimal(s["aed"]):,.2f}.')
    if len(out['airlines']) > 1:
        say.append(f'The number is stored with the airline codes {", ".join(out["airlines"])}: all are included. Enter the 13-digit ticket to see one of them.')
    if out['cut']:
        say.append(f'The search covers the first {MAX_TICKETS} documents only.')
    return position, say


# ---- the uploaded files -----------------------------------------------------------------------------------

def _file_list(home):
    with closing(e.db(home)) as c:
        rows = [dict(r) for r in intake.records(c) if r['role'] in FILE_ROLES and not r['removed']]
    seen, out = set(), []
    for r in rows:
        if r['sha'] not in seen:
            seen.add(r['sha'])
            out.append(r)
    return sorted(out, key=lambda r: (r['coverage'], r['role']), reverse=True)


def _file_status(home):
    files, size = _file_list(home), 0
    for r in files:
        try:
            size += (datastore.area(home, 'objects') / r['sha']).stat().st_size if r['role'] != 'CCD' else 0
        except OSError:
            pass
    return dict(count=len(files), bytes=size, shared=bool(datastore.sharing(home)))


def _hits(stream, terms, chunk=4 * 1024 * 1024):
    """(line number, line bytes, term) of the lines that hold one of the terms as a whole number or word."""
    carry, line = b'', 1
    edge = lambda b: not (48 <= b <= 57 or 65 <= b <= 90 or 97 <= b <= 122)
    while True:
        block = stream.read(chunk)
        data = carry + block
        if not data:
            return
        if block:
            cut = data.rfind(b'\n') + 1
            data, carry = (data[:cut], data[cut:]) if cut else (b'', data)
        else:
            carry = b''
        found = {}
        for t in terms:
            at = data.find(t)
            while at >= 0:
                end = at + len(t)
                if (at == 0 or edge(data[at - 1])) and (end >= len(data) or edge(data[end])):
                    start = data.rfind(b'\n', 0, at) + 1
                    found.setdefault(start, t)
                at = data.find(t, end)
        done = 0
        for start in sorted(found):
            line += data.count(b'\n', done, start)
            done = start
            stop = data.find(b'\n', start)
            yield line, data[start:stop if stop >= 0 else len(data)], found[start]
        line += data.count(b'\n', done)
        if not block:
            return


def _lines_of(path, role, terms):
    """(line, {column: value}, term) of the lines of an OF or SLP original that hold a term."""
    sep, required = e.SPECS[role]
    header = None
    with datastore.read_original(path) as f:
        top = io.BytesIO(f.read(256 * 1024))
    for raw in top.read().split(b'\n')[:40]:
        cols = [x.strip() for x in raw.decode('utf-8-sig', 'replace').strip('\r\n').removeprefix('\\uFEFF').split(sep)]
        if required <= set(cols):
            header = cols
            break
    if not header:
        return
    with datastore.read_original(path) as f:
        for n, raw, term in _hits(f, terms):
            cols = [x.strip() for x in raw.decode('utf-8', 'replace').strip('\r\n').split(sep)]
            if len(cols) == len(header) and cols != header:
                yield n, dict(zip(header, cols)), term.decode()


def _in_workbook(path, terms):
    """Whether any of the terms is in the cells of an .xlsx, without reading it as a workbook."""
    from zipfile import BadZipFile, ZipFile
    try:
        with ZipFile(path) as z:
            for name in z.namelist():
                if name.startswith('xl/worksheets/') or name == 'xl/sharedStrings.xml':
                    data = z.read(name)
                    if any(t in data for t in terms):
                        return True
    except (BadZipFile, OSError):
        pass
    return False


def search_files(home, view, say=lambda text: None):
    """Add the lines of the uploaded OF, SLP, CCD and Exchange IT files to a result of collect()."""
    own = [m['ticket'] for m in view['members']]
    names = {_short(t) if tickets.ticket(t) else t: t for t in own}
    terms = [t.encode() for t in dict.fromkeys([*names, *view['invoices']]) if len(t) >= 5]
    if view['kind'] == 'OF DOC':
        terms.append(view['searched'].encode())
    files = _file_list(home)
    rows = {r: [] for r in FILE_ROLES}
    counts = {r: 0 for r in FILE_ROLES}
    totals = {'SLP': [8, e.ZERO], 'OF': [9, e.ZERO], 'Exchange IT': [5, e.ZERO]}  # role: its AED column, the sum
    trouble = []

    def add(role, row):
        counts[role] += 1
        if role in totals and row[totals[role][0]]:
            totals[role][1] += Decimal(row[totals[role][0]])
        if len(rows[role]) < MAX_ROWS:
            rows[role].append(row)
    called = lambda term: names.get(term, term)
    if terms:
        say('Reading the CCD lines')
        datastore.need_lines(home, 'ccd')
        with closing(e.db(home)) as c:
            docs = [t for t in names]
            where = f"d.doc IN ({','.join('?' * len(docs))})" + (f" OR d.invoice IN ({','.join('?' * len(view['invoices']))})" if view['invoices'] else '')
            named = f"CASE f.kind WHEN 'official' THEN f.name ELSE f.name||' ('||f.kind||')' END"
            for r in c.execute(f'SELECT d.doc,f.coverage,d.invoice,d.doc AS document,d.carrier,d.tag,d.currency,d.amount,d.charge_ccy,d.charge,{named},d.line FROM ccd d JOIN files f ON f.id=d.file_id WHERE ({where}) '
                               f"AND {intake.CCD_CURRENT.format(db='', t='d')} AND NOT EXISTS(SELECT 1 FROM intake i WHERE i.file=f.id AND i.removed=1) ORDER BY f.coverage,d.file_id,d.line", (*docs, *view['invoices'])):
                add('CCD', [called(r[0]), *tuple(r)[1:]])
        rest = [f for f in files if f['role'] != 'CCD']
        for n, f in enumerate(rest, 1):
            say(f'Searching file {n} of {len(rest)}: {f["role"]} {f["coverage"]}')
            path = datastore.area(home, 'objects') / f['sha']
            try:
                if f['role'] == 'Exchange IT':
                    if _in_workbook(path, terms):
                        for line, r in g.excel_rows(path, *g.AUX['Exchange IT']):
                            doc = str(r['DOCNUM'] or '').strip()
                            hit = next((t for t in names if t and (doc == t or doc.replace('-', '').endswith(t) and len(t) == 10)), None)
                            if hit:
                                add('Exchange IT', [called(hit), str(r['ACCCOD'] or ''), str(r['PROTYP'] or ''), doc, _month(r['FTNDAT']), _signed(r), f['name'], line])
                    continue
                for line, r, term in _lines_of(path, f['role'], terms):
                    if f['role'] == 'OF':
                        if r['Nominal'] == '17029':
                            add('OF', [called(term), r['Financial Period'], r['Sub Nominal'], r['Batch Source'], r.get('Document Number', ''), r.get('Invoice Number', ''), r.get('GL Date', ''), r['Currency'], r['Entered Value'], _aed(r['Accounted Value']), r['Reconciliation Code'], f['name'], line])
                    else:
                        add('SLP', [called(term), r['Account Code'], r['JV Source'], r['Other Reference'], r['Reference No'], r['Fin. Year'], r['Currency Code'], r['Amount'], _aed(r['Amount in Default Currency']), f['coverage'], f['name'], line])
            except (OSError, ValueError, KeyError) as exc:
                trouble.append(f'{f["name"]}: {exc}')
    out = dict(view, sections=[s for s in view['sections'] if s['key'] not in ('f-of', 'f-slp', 'f-ccd', 'f-exchange')], searched_files=dict(files=len(files), trouble=trouble[:10], found=sum(counts.values())))
    for role, key, title, head, money in (('CCD', 'f-ccd', 'CCD files', CCD_HEAD, (7, 9)), ('SLP', 'f-slp', 'SLP files', SLP_HEAD, (7, 8)), ('OF', 'f-of', 'OF files', OF_HEAD, (8, 9)), ('Exchange IT', 'f-exchange', 'Exchange IT files', XIT_HEAD, (5,))):
        if counts[role]:
            one = dict(key=key, title=title, headers=list(head), rows=[[str(v) if isinstance(v, Decimal) else v for v in r] for r in rows[role]], count=counts[role], others=0, money=list(money))
            if role in totals:
                one['aed'] = str(totals[role][1])
            out['sections'].append(one)
    return out


def _aed(text):
    try:
        return str(e.money(text))
    except ValueError:
        return ''


def _month(value):
    try:
        return g.month(value)
    except ValueError:
        return str(value or '')


def _signed(r):
    try:
        v = g.money(r['EXCAMT'])
    except ValueError:
        return ''
    return str(-v if str(r['PROTYP'] or '').strip().upper() == 'R' else v)


# ---- Excel and PDF ------------------------------------------------------------------------------------------

POOL_COLUMNS = (('open', 'Open lines', 'Open AED'), ('offset', 'Offset lines', 'Offset AED'), ('lg', 'LG lines', 'LG AED'), ('raf', 'RAF lines', 'RAF AED'), ('emd', 'EMD rows', 'EMD AED'), ('paid', 'Paid Seat rows', None), ('short', 'Short / Over lines', 'Short / Over AED'))


def member_table(view):
    """(headings, rows, amount columns) of the documents of the view with their totals, for the pools that have any."""
    used = [x for x in POOL_COLUMNS if any(x[0] in m['pools'] for m in view['members'])]
    head, money = ['Ticket', 'Relationship'], []
    for key, lines, aed in used:
        head.append(lines)
        if aed:
            money.append(len(head))
            head.append(aed)
    rows = []
    for m in view['members']:
        row = [m['ticket'], m['relationship']]
        for key, lines, aed in used:
            n, a = m['pools'].get(key, (0, None))
            row.append(n or '')
            if aed:
                row.append(a if n else '')
        rows.append(row)
    return head, rows, tuple(money)


def counted(s):
    """How many lines a section has and their AED; those of the neighbouring numbers are counted apart."""
    text = f'{s["count"]:,} line{"" if s["count"] == 1 else "s"}' + (f', AED {Decimal(s["aed"]):,.2f}' if 'aed' in s else '')
    return text + (f'; {s["others"]:,} more of the next or previous number' if s['others'] else '')


def _facts(view):
    return [('Searched', view['searched']), ('Found as', view['kind']), ('Original ticket', view['original']), ('Documents', len(view['members'])),
            ('Source files', f'{view["searched_files"]["files"]} files searched' if view['searched_files'] else 'Not searched')]


def excel(view, dest):
    head, rows, money = member_table(view)
    with report_style.Book(dest, 'Document 360', _facts(view)) as b:
        b.sheet('Summary', ('Where it stands',), [[x] for x in view['facts']], widths={0: 120}, listed=False)
        b.sheet('Documents', head, rows, money)
        b.sheet('By subnominal', ('Subnominal', 'Open lines', 'Open AED', 'Offset lines', 'Offset AED'), view['position'], (2, 4))
        for s in view['sections']:
            b.sheet(re.sub(r"\s*[\[\]:*?/\\]\s*", ' ', s['title'])[:31], s['headers'], s['rows'], s['money'])
    return Path(dest).name


# Columns a page has no room for; the Excel export has them all.
PDF_SKIP = {'State', 'Source line', 'Next month', 'Original Document', 'Stored ticket', 'Reference No', 'Carrier', 'Coupon', 'Uploaded', 'Entered Value'}
PDF_ROWS = 150


def report(view, dest, account=''):
    import pdf
    look = report_style.STYLES[report_style.current()]
    name = people.show(account) if account else ''
    r = pdf.Report('360 report', f'{view["kind"]} {view["searched"]}' + (f'   |   Original ticket {view["original"]}' if view['original'] and view['original'] != view['searched'] else ''), look, name)
    r.heading('Where it stands')
    r.lines(view['facts'])
    if view['position']:
        r.heading('By subnominal')
        r.table(('Subnominal', 'Open lines', 'Open AED', 'Offset lines', 'Offset AED'), [[p[0], p[1], _shown(p[2]), p[3], _shown(p[4])] for p in view['position']], (1, 2, 3, 4), size=8.5)
    head, rows, money = member_table(view)
    r.heading('Documents', f'{len(rows)} in all')
    r.table(head, [[_shown(v) if i in money else v for i, v in enumerate(row)] for row in rows], tuple(i for i in range(2, len(head))), size=8.5)
    for s in view['sections']:
        keep = [i for i, h in enumerate(s['headers']) if h not in PDF_SKIP and any(row[i] not in (None, '') for row in s['rows'])]
        who = {i for i in keep if people.ACCOUNT_HEAD.match(s['headers'][i])}
        r.heading(s['title'], counted(s))
        r.table([s['headers'][i] for i in keep], [[_shown(row[i]) if i in s['money'] else people.show(row[i]) if i in who else row[i] for i in keep] for row in s['rows'][:PDF_ROWS]], tuple(k for k, i in enumerate(keep) if i in s['money']))
        if s['count'] + s['others'] > PDF_ROWS:
            r.lines([f'The first {PDF_ROWS} of {s["count"] + s["others"]:,} lines. The Excel export has the others.'], 8.5)
    done = view['searched_files']
    r.lines([f'The uploaded OF, SLP, CCD and Exchange IT files were searched ({done["files"]} files).' if done else 'The uploaded OF, SLP, CCD and Exchange IT files were not searched for this report.'], 8.5)
    return r.save(dest)


def _shown(v):
    try:
        return f'{Decimal(str(v)):,.2f}' if v not in (None, '') else ''
    except ArithmeticError:
        return str(v)
