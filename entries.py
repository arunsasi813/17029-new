"""Entries: the accounting that takes reviewed exception lines off 17029, from generation to clearing.

  1. preview() gathers the open lines of a subnominal that carry the chosen remark and an account
     (tagging.py) and builds the accounting: one line on the 17029 side for each document, and one
     for each account the document goes to. Every line has a reconciliation code: OF shows it with the posting,
     and the app reads it as the document of the posting (generation.py). It is the document. Accounts set up as "one line
     for the whole entry" (Exchange) are not posted by document: their lines are added up by currency, with one line on each
     side under a code of its own, currency, day and subnominal: USD122926692 (code_of()). Without the option for it (switches.py) the
     17029 side has the documents, and the account one line for all of them.
  2. generate() saves exactly what was previewed under a new entry ID. The lines get the comment and
     remark chosen and stay in the Exception Pool; export() writes the Excel file as often as needed.
  3. When an OF file is loaded, fetch() looks for the postings of the entry: Spreadsheet lines with its reconciliation codes and amounts
     (of_feed.match()). They give it the document number of OF. set_ref() keeps a number somebody types. The entry ID may stand in the
     descriptions, and then it is recognised too, but nothing depends on it.
  4. When a later month brings the postings of that OF document into the pool, clear() offsets each
     document of the entry against its posting, with a reconciliation ID like any other.

A transfer is also shown to the subnominal that receives it, which keeps its own lines for it (allocations.py). With allocation
switched off it is only listed there (incoming), until somebody marks it as seen. An amount is positive for a debit, as the Accounted Value of OF: a line of AED 100.00 in
the pool is taken off 17029 with a credit of 100.00 and is debited to its account.
"""
import getpass
import hashlib
import json
import re
import zlib
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
from itertools import groupby
from pathlib import Path

import accounts
import allocations
import closed
import engine as e
import holding
import offsets
import of_feed
import operations
import people
import pool
import report_style
import review
import shared_tags
import switches
import tagging

HEAD = ('Entry', 'Subnominal', 'Month', 'Generated', 'By', 'Documents', 'Lines', 'Debit AED', 'OF reference', 'State')
ROW_HEAD = ('Line', 'Document', 'Reconciliation code', 'Nominal', 'Subnominal', 'Cost centre', 'Debit AED', 'Credit AED', 'Account', 'Description')
DOC_HEAD = ('Reconciliation code', 'Lines', 'AED', 'Taken to')
LINE_HEAD = ('Line ID', 'Period', 'Document', 'Reconciliation code', 'Invoice', 'Currency', 'Accounted AED', 'Account', 'Comment')
CHECK_HEAD = ('Reconciliation code', 'Open lines', 'Entry AED', 'Posted in OF AED', 'Difference AED', 'State')
IN_HEAD = ('Entry', 'From', 'To', 'Month', 'Documents', 'Transfer AED', 'OF reference', 'State', 'Generated', 'By')
IN_DOC_HEAD = ('Document', 'Transfer AED', 'Open lines here', 'Open AED here', 'After the entry AED', 'Result')
SHOW = 200
REF = re.compile(r'[A-Z0-9][A-Z0-9/_.-]{0,39}')
LISTED = 'id,sub,month,remark,comment,docs,lines,debit,ref,ref_by,ref_at,state,actor,at,closed_by,closed_at,closed_reason'


def prepare(c):
    # payload: the accounting rows and the lines with the texts they had before, compressed (pack()).
    c.execute("CREATE TABLE IF NOT EXISTS entry(id TEXT PRIMARY KEY,sub TEXT NOT NULL,month TEXT NOT NULL,remark TEXT NOT NULL,comment TEXT NOT NULL,docs INTEGER NOT NULL,lines INTEGER NOT NULL,"
              "debit TEXT NOT NULL,ref TEXT NOT NULL DEFAULT '',ref_by TEXT NOT NULL DEFAULT '',ref_at TEXT NOT NULL DEFAULT '',state TEXT NOT NULL DEFAULT 'waiting',actor TEXT NOT NULL,"
              "at TEXT DEFAULT CURRENT_TIMESTAMP,closed_by TEXT NOT NULL DEFAULT '',closed_at TEXT NOT NULL DEFAULT '',closed_reason TEXT NOT NULL DEFAULT '',payload BLOB NOT NULL)")
    c.execute('CREATE INDEX IF NOT EXISTS entry_sub ON entry(sub,state)')
    c.execute('CREATE TABLE IF NOT EXISTS entry_transfer(entry TEXT NOT NULL,sub TEXT NOT NULL,doc TEXT NOT NULL,aed TEXT NOT NULL,PRIMARY KEY(entry,sub,doc)) WITHOUT ROWID')
    c.execute('CREATE INDEX IF NOT EXISTS entry_transfer_sub ON entry_transfer(sub,doc)')
    c.execute('CREATE TABLE IF NOT EXISTS entry_seen(entry TEXT NOT NULL,sub TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(entry,sub)) WITHOUT ROWID')


def pack(value):
    return zlib.compress(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode(), 9)


def unpack(blob):
    return json.loads(zlib.decompress(blob))


def _allowed(sub, allowed):
    sub = e.normalize_sub(sub)
    if allowed is not None and sub not in allowed:
        raise ValueError('Subnominal is outside your assignments.')
    return sub


def _next_id(c):
    c.execute("INSERT OR IGNORE INTO id_registry VALUES('entry',0)")
    if c.execute("UPDATE id_registry SET last=last+1 WHERE kind='entry'").rowcount != 1:
        raise ValueError('The register of entry IDs is missing.')
    return of_feed.code(c.execute('SELECT last FROM id_registry WHERE kind=?', ('entry',)).fetchone()[0])


# ---- building the accounting -------------------------------------------------------------------------

def _choice(c, q, allowed):
    """The generator form, checked: subnominal, month, remark looked for, remark and comment given afterwards."""
    sub = _allowed(q.get('sub', ''), allowed)
    last = offsets.active(c, sub)
    month = e.period_key(q['month']) if str(q.get('month') or '').strip() else pool.next_month(last)
    text = ' '.join(str(q.get('remark') or '').split()) or accounts.remark(c, 'READY')
    after = str(q.get('after') or '').strip()
    comment = str(q.get('comment') or '').strip()
    if len(comment) > 1000 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', comment):
        raise ValueError('Comment: use plain text of at most 1,000 characters.')
    return dict(sub=sub, month=month, remark=text, after=accounts.canonical(c, after) if after else accounts.remark(c, 'WAITING'), comment=accounts.check_variables(comment, 'Comment'),
                period=e.period_key(q['period']) if str(q.get('period') or '').strip() else '', accounts=sorted({str(k).upper() for k in q.get('accounts') or [] if k}),
                skip=sorted({str(x) for x in q.get('skip') or []}))


def code_of(sub, ccy, day=None):
    """The reconciliation code of what a subnominal posts by currency: USD122926692 is USD, 29 Dec 2026 and M692."""
    return f'{(ccy or "AED").strip().upper()}{(day or date.today()).strftime("%m%d%y")}{sub[1:]}'


def _by_currency(c, lines, sub):
    """The lines as they are posted: each with the code it goes under as ref, those of an account without documents by currency, after the others."""
    if not switches.on(c, 'entry-currency'):
        return lines
    whole = {k for k, a in accounts.by_key(c).items() if a['single'] and a['kind'] == 'account'}
    if not any(r['account'] in whole for r in lines):
        return lines
    out, later = [], {}
    for r in lines:
        if r['account'] in whole:
            code = code_of(sub, r['ccy'])
            later.setdefault(code, []).append(dict(r, ref=code, code=True, own=r['ref']))
        else:
            out.append(r)
    return out + [r for code in sorted(later) for r in later[code]]


def _lines(c, want):
    """The open lines with the remark, in document order: those with an account chosen here, and [lines, AED] of those without one."""
    sql = ("SELECT i.id,i.line_uid,i.period,i.doc,i.inv,i.ofdoc,i.ccy,i.aed,i.comment,i.remarks,i.annotation_version,a.account,a.to_sub,"
           "coalesce(nullif(trim(i.doc),''),nullif(trim(i.inv),''),nullif(trim(i.ofdoc),''),'') AS ref FROM item i LEFT JOIN item_account a ON a.line_uid=i.line_uid "
           f"WHERE i.sub=? AND i.state IN ('open','pending') AND {accounts.carries('i.')} AND NOT {holding.busy(c, 'i.')}")
    args = [want['sub'], want['remark']]
    if want['period']:
        sql += ' AND i.period=?'; args.append(want['period'])
    taken, bare, skip, chosen = [], [0, e.ZERO], set(want['skip']), set(want['accounts'])
    out = 0
    for r in c.execute(sql + ' ORDER BY ref,i.id', args):
        if not r['account']:
            bare[0] += 1; bare[1] += Decimal(r['aed'])
        elif chosen and r['account'] not in chosen:
            out += 1
        else:
            taken.append(r)
    return _by_currency(c, taken, want['sub']), bare, out, skip


def _values(want, ident, **more):
    sub = want['sub']
    return dict(SUB=sub, SUBNO=sub[1:], ENTRY=ident, MONTH=accounts.month_text(want['month']), PERIOD=want['month'], DATE=date.today().strftime('%d %b %Y'), **more)


def _said(want, comment, ident, day=None):
    """The comment an entry gives its lines, as one sentence for all of them: what differs from line to line is named."""
    return accounts.fill(comment, dict(_values(want, ident, DOC='document', ACCOUNT='account', CUR='currency', TO='subnominal', TONO='subnominal'), **(dict(DATE=_day(day)) if day else {})))


def _day(at):
    return date.fromisoformat(at[:10]).strftime('%d %b %Y')


def _side(a, values, aed):
    """One accounting row: [reconciliation code, nominal, subnominal, cost centre, currency, AED, description, account, to subnominal, 1 for the
    17029 side]. The code is the document, but for what is posted by currency (code_of())."""
    get = lambda k: accounts.fill(a[k], values)
    text = get('text')
    return [values.get('DOC', ''), get('nominal'), get('sub'), get('centre'), values.get('CUR', ''), str(aed), text[:240], values.get('ACCOUNT', ''), values.get('TO', ''), int(a['kind'] == 'own')]


def _coded(r):
    """Whether a line goes under a code by currency."""
    return isinstance(r, dict) and bool(r.get('code'))


def _documents(lines):
    return len({r['own'] if _coded(r) else r['ref'] for r in lines})


def _accounting(lines, want, known, ident):
    """The rows of the entry for lines (in document order) and a summary of each document."""
    rows, docs, whole = [], [], {}
    for ref, members in groupby(lines, key=lambda r: r['ref']):
        members = list(members)
        shares = {}
        for r in members:
            shares.setdefault((r['account'], r['to_sub'] or ''), []).append(r)
        order = sorted(shares, key=lambda k: (known[k[0]]['place'], known[k[0]]['name'], k[1]))
        net = sum((Decimal(r['aed']) for r in members), e.ZERO)
        names = [tagging.named(known, *k) for k in order]
        if net:
            rows.append(_side(known['OWN'], _values(want, ident, DOC=ref, ACCOUNT=', '.join(names), CUR=accounts.currency(r['ccy'] for r in members)), -net))
        said = []
        for key, name in zip(order, names):
            a, to = known[key[0]], key[1]
            aed = sum((Decimal(r['aed']) for r in shares[key]), e.ZERO)
            said.append(f'{name} {aed:,.2f}')
            values = _values(want, ident, DOC=ref, ACCOUNT=a['name'], CUR=accounts.currency(r['ccy'] for r in shares[key]), TO=to, TONO=to[1:])
            if a['single'] and not _coded(members[0]):
                side = _side(a, values, 0)
                at = whole.setdefault((key[0], to, *side[1:4]), [side, e.ZERO, 0, a, values])
                at[1] += aed; at[2] += 1
            elif aed:
                rows.append(_side(a, values, aed))
        docs.append([ref, len(members), str(net), '; '.join(said)])
    for side, aed, n, a, values in whole.values():
        if aed:  # one line for all documents: it names a document only when there is just one
            rows.append(_side(a, values if n == 1 else dict(values, DOC=''), aed))
    return rows, docs


def _build(c, q, allowed, ident='E……'):
    want = _choice(c, q, allowed)
    lines, bare, out, skip = _lines(c, want)
    known = accounts.by_key(c)
    every = sorted({r['ref'] for r in lines})
    lines = [r for r in lines if r['ref'] not in skip]
    missing = sorted({known[r['account']]['name'] for r in lines if not known[r['account']]['nominal'].strip()})
    rows, docs = _accounting(lines, want, known, ident)
    by = {}
    for r in lines:
        at = by.setdefault(tagging.named(known, r['account'], r['to_sub']), [0, e.ZERO])
        at[0] += 1; at[1] += Decimal(r['aed'])
    problems = []
    if missing:
        problems.append(f'Enter the nominal of {", ".join(missing)} under Accounts & final remarks first.')
    if lines and not rows:
        problems.append('The lines of each document net to zero, so there is nothing to post. Use Reconciliation or Manual Reconciliation for them.')
    code = hashlib.sha256(json.dumps([want, [[r['line_uid'], r['annotation_version'], r['aed'], r['account'], r['to_sub'], r['ref']] for r in lines], [known[k] for k in sorted(known)]], sort_keys=True).encode()).hexdigest()
    return dict(want=want, lines=lines, rows=rows, docs=docs, bare=bare, others=out, known=known, problems=problems, proof=code, by=by, skipped=len(set(every) & skip), refs=len(every))


def _shown(rows, codes=(), start=1):
    """Accounting rows as the screen lists them. codes: the reconciliation codes that are not a document."""
    out = []
    for n, (doc, nominal, sub, centre, _, aed, text, account, to, _) in enumerate(rows, start):
        aed = Decimal(aed)
        out.append([n, '' if doc in codes else doc, doc, nominal, sub, centre, str(aed) if aed > 0 else '', str(-aed) if aed < 0 else '', ' '.join(x for x in (account, to) if x), text])
    return out


def _debit(rows):
    return sum((Decimal(r[5]) for r in rows if Decimal(r[5]) > 0), e.ZERO)


def _elsewhere(c, lines, sub):
    """The documents another subnominal has open with exactly the opposite amount, although the entry does not take them there:
    [[document, AED of the entry, subnominal, where the entry takes it]]. The two would clear each other."""
    net, goes = defaultdict(int), defaultdict(set)
    for r in lines:
        if not _coded(r) and r['ref']:
            net[offsets.ten(r['ref'])] += int(Decimal(r['aed']) * 100)
            goes[offsets.ten(r['ref'])].add(r['to_sub'] or '')
    c.execute('CREATE TEMP TABLE IF NOT EXISTS entry_doc(doc PRIMARY KEY) WITHOUT ROWID')  # without a type, or the index for tickets with an airline code is not used
    c.execute('DELETE FROM temp.entry_doc')
    c.executemany('INSERT INTO temp.entry_doc VALUES(?)', ((k,) for k, v in net.items() if v))
    ways = ('i.doc=d.doc', "substr(i.doc,-10)=d.doc AND length(i.doc)>=13 AND length(d.doc)=10")
    found = c.execute('SELECT doc,sub,sum(v) AS v FROM (' + ' UNION '.join(f"SELECT d.doc AS doc,i.sub AS sub,i.id AS id,{e.cents('i.aed')} AS v FROM temp.entry_doc d CROSS JOIN item i ON {way} WHERE +i.state='open' AND +i.sub<>? AND i.sub IN (SELECT sub FROM scope WHERE active=1)" for way in ways)
                      + ') GROUP BY doc,sub ORDER BY doc,sub', (sub, sub)).fetchall()
    return [[r['doc'], str(e.from_cents(net[r['doc']])), r['sub'], ', '.join(sorted(x for x in goes[r['doc']] if x))] for r in found if r['v'] == -net[r['doc']] and r['sub'] not in goes[r['doc']]]


def preview(home, q, allowed=None):
    """What the entry would be; nothing is saved."""
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        x = _build(c, q, allowed)
        want = x['want']
        total = len(x['docs'])  # the reconciliation codes; documents: how many documents they are for
        page = min(page, max(0, (total - 1) // size))
        other = _elsewhere(c, x['lines'], want['sub'])
        return dict(elsewhere=other[:SHOW], elsewhere_all=len(other), sub=want['sub'], month=want['month'], month_text=accounts.month_text(want['month']), remark=want['remark'], after=want['after'], comment=_said(want, want['comment'], 'E……'),
                    lines=len(x['lines']), docs=_documents(x['lines']), codes=total, skipped=x['skipped'], filled=0 if want['comment'] else sum(accounts.holds_variables(r['comment']) for r in x['lines']), net=str(sum((Decimal(r['aed']) for r in x['lines']), e.ZERO)), debit=str(_debit(x['rows'])), entry_rows=len(x['rows']),
                    without=[x['bare'][0], str(x['bare'][1])], others=x['others'], problems=x['problems'], proof=x['proof'], by=[[k, n, str(v)] for k, (n, v) in x['by'].items()],
                    headers=ROW_HEAD, rows=_shown(x['rows'][:SHOW], {r['ref'] for r in x['lines'] if _coded(r)}), doc_headers=DOC_HEAD, doc_rows=x['docs'][page * size:(page + 1) * size], total=total, page=page)


def generate(home, q, proof, actor, allowed=None):
    """Save the previewed entry; returns its ID. share='1' in q: subnominals it does not go to, but that have a document of it open, get a tag for information (shared_tags.py)."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        x = _build(c, q, allowed)
        if x['proof'] != proof:
            raise ValueError('The lines or the accounts changed after the preview. Preview the entry again.')
        if x['problems']:
            raise ValueError(x['problems'][0])
        if not x['lines']:
            raise ValueError('No line with this remark has an account.')
        want, known, ident = x['want'], x['known'], _next_id(c)
        rows, docs = _accounting(x['lines'], want, known, ident)
        if sum((Decimal(r[5]) for r in rows), e.ZERO):
            raise ValueError('The entry does not balance. Nothing was saved.')
        kept, notes, moves = [], {}, defaultdict(lambda: e.ZERO)
        for r in x['lines']:
            name = tagging.named(known, r['account'], r['to_sub'])
            text = want['comment'] or (r['comment'] if accounts.holds_variables(r['comment']) else '')
            own = r['own'] if _coded(r) else r['ref']
            key = (text, own, r['account'], r['to_sub'], r['ccy'])
            if key not in notes:
                notes[key] = accounts.fill(text, _values(want, ident, DOC=own, ACCOUNT=name, CUR=(r['ccy'] or 'AED').upper(), TO=r['to_sub'], TONO=(r['to_sub'] or '')[1:]))
            comment = notes[key] or r['comment']
            kept.append([r['line_uid'], r['ref'], r['period'], r['doc'], r['inv'], r['ccy'], r['aed'], r['account'], r['to_sub'], name, r['comment'], r['remarks'], comment])
            if r['to_sub']:
                moves[r['to_sub'], r['ref']] += Decimal(r['aed'])
        c.execute('INSERT INTO entry(id,sub,month,remark,comment,docs,lines,debit,actor,payload) VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (ident, want['sub'], want['month'], want['after'], want['comment'], _documents(x['lines']), len(kept), str(_debit(rows)), actor, pack(dict(rows=rows, lines=kept, codes=sorted({r['ref'] for r in x['lines'] if _coded(r)})))))
        c.executemany('UPDATE item_account SET entry=?,ref=? WHERE line_uid=?', ((ident, k[1], k[0]) for k in kept))
        c.executemany('UPDATE item SET comment=?,remarks=?,annotation_version=annotation_version+1 WHERE line_uid=?', ((k[12], want['after'], k[0]) for k in kept))
        c.executemany('INSERT INTO entry_transfer VALUES(?,?,?,?)', ((ident, sub, ref, str(aed)) for (sub, ref), aed in moves.items()))
        c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'", (want['sub'],))
        told = shared_tags.by_entry(c, want['sub'], ident, {k[3] for k in kept}, actor) if q.get('share') == '1' else 0
        found = allocations.settle(c, entry=ident) if moves else 0
    return dict(id=ident, told=told, kept=found, left=len(moves) - found if moves else 0, sub=want['sub'], month=want['month'], docs=_documents(x['lines']), codes=len(docs), lines=len(kept), debit=str(_debit(rows)), to=sorted({k[0] for k in moves}))


# ---- the Excel file ----------------------------------------------------------------------------------

def _cells(layout, rows, en):
    """The rows of the entry file: one cell for each column of the layout."""
    want = dict(sub=en['sub'], month=en['month'])
    day = _day(en['at'])
    plain = [accounts.VARIABLE.fullmatch(value) for _, value in layout]
    for n, (doc, nominal, sub, centre, cur, aed, text, account, to, _) in enumerate(rows, 1):
        aed = Decimal(aed)
        values = dict(_values(want, en['id'], DOC=doc, RECO=doc, ACCOUNT=account, CUR=cur, TO=to, TONO=to[1:]), DATE=day, LINE=n, NOMINAL=nominal, SUBNOMINAL=sub, CENTRE=centre, TEXT=text)
        money = dict(DEBIT=aed if aed > 0 else None, CREDIT=-aed if aed < 0 else None, AMOUNT=aed)
        out = []
        for (_, value), one in zip(layout, plain):
            name = one[1].upper() if one else ''
            out.append(money[name] if name in money else n if name == 'LINE' else accounts.fill(value, {**values, **{k: '' if v is None else f'{v:.2f}' for k, v in money.items()}}))
        yield out


def export(home, ident, dest, allowed=None):
    """The entry as an Excel file: the sheet for the OF upload first, then the lines behind it."""
    with closing(pool.db(home)) as c:
        en, data = _entry(c, ident, allowed, True)
        layout = accounts.layout(c)
    by = {}
    for r in data['rows']:
        at = by.setdefault((r[1], r[2], '17029 side' if r[9] else ' '.join(x for x in (r[7], r[8]) if x)), [e.ZERO, e.ZERO])
        aed = Decimal(r[5])
        at[0 if aed > 0 else 1] += abs(aed)
    facts = [('Entry', en['id']), ('Subnominal', en['sub']), ('Month', accounts.month_text(en['month'])), ('Generated', f'{en["at"]} UTC by {people.show(en["actor"])}'), ('OF reference', en['ref']),
             ('Documents', en['docs']), ('Lines', en['lines']), ('Comment on the lines', _said(en, en['comment'], en['id'], en['at'])), *([('State', 'Cancelled: ' + en['closed_reason'])] if en['state'] == 'cancelled' else [])]
    with report_style.Book(dest, f'Entry {en["id"]}', cover=False) as b:
        # The document and the reconciliation code can stand under any heading of the layout.
        b.sheet('Entry', [h for h, _ in layout], _cells(layout, data['rows'], en), docs=[i for i, (_, v) in enumerate(layout) if (m := accounts.VARIABLE.fullmatch(v)) and m[1].upper() in ('DOC', 'RECO')], money=[i for i, (_, v) in enumerate(layout) if (m := accounts.VARIABLE.fullmatch(v)) and m[1].upper() in accounts.MONEY])
        b.sheet('Totals', ('Nominal', 'Subnominal', 'Account', 'Debit AED', 'Credit AED'), [[*k, *v] for k, v in by.items()] + [['Total', '', '', sum((v[0] for v in by.values()), e.ZERO), sum((v[1] for v in by.values()), e.ZERO)]])
        b.sheet('Lines', LINE_HEAD, ([k[0], k[2], k[3], k[1], k[4], k[5], Decimal(k[6]), k[9], k[12]] for k in data['lines']), docs=[LINE_HEAD.index('Reconciliation code')])
        b.sheet('About', ('Field', 'Value'), report_style.grid(facts), listed=False)
    return Path(dest).name


def file_name(home, ident, allowed=None):
    with closing(pool.db(home)) as c:
        en, _ = _entry(c, ident, allowed)
    return f'{en["id"]}_{en["sub"]}_{en["month"]}.xlsx'


# ---- the register of entries -------------------------------------------------------------------------

def _entry(c, ident, allowed=None, whole=False):
    ident = str(ident or '').strip().upper()
    r = c.execute(f'SELECT {LISTED}{",payload" if whole else ""} FROM entry WHERE id=?', (ident,)).fetchone() if of_feed.is_code(ident) else None
    if not r:
        raise ValueError('The entry was not found.')
    if allowed is not None and r['sub'] not in allowed and not c.execute(f'SELECT 1 FROM entry_transfer WHERE entry=? AND sub IN ({",".join("?" * len(allowed))}) LIMIT 1', (ident, *allowed)).fetchone():
        raise ValueError('The entry is outside your assigned subnominals.')
    return r, unpack(r['payload']) if whole else None


def _writable(c, ident, allowed):
    """An entry its own subnominal can still work on."""
    en, _ = _entry(c, ident)
    _allowed(en['sub'], allowed)
    offsets.active(c, en['sub'])
    if en['state'] != 'waiting':
        raise ValueError(f'{en["id"]} is {en["state"]}.')
    return en


def sub_of(home, idents):
    with closing(pool.db(home)) as c:
        return sorted({_entry(c, i)[0]['sub'] for i in ([idents] if isinstance(idents, str) else idents)})


def refs_of(text):
    """The OF document numbers of a reference: one, or several separated by commas or spaces."""
    out = list(dict.fromkeys(x for x in re.split(r'[\s,;]+', str(text or '').upper()) if x))
    for x in out:
        if not REF.fullmatch(x):
            raise ValueError(f'"{x[:40]}" is not an OF document number.')
    if len(out) > 20:
        raise ValueError('Enter at most 20 OF document numbers for one entry.')
    return out


def _spelled(refs):
    """The references as NUMBER writes the OF document of a pool line: without leading zeros."""
    return sorted({x.lstrip('0') or x for x in refs})


NUMBER = "ltrim(upper(trim({}.ofdoc)),'0')"


def _state(c, en, last):
    """(key, words) of where an entry stands."""
    if en['state'] == 'cancelled':
        return 'cancelled', 'Cancelled'
    total, cleared = c.execute("SELECT count(*),coalesce(sum(i.state='offset'),0) FROM item_account a JOIN item i ON i.line_uid=a.line_uid WHERE a.entry=? AND a.entry<>''", (en['id'],)).fetchone()
    if en['state'] == 'closed':
        return 'closed', f'Closed: {cleared:,} of {en["lines"]:,} lines cleared'
    if total and cleared == total:
        return 'cleared', 'Cleared'
    part = f'{cleared:,} of {total:,} lines cleared. ' if cleared else ''
    if not en['ref']:
        return 'reference', part + 'Not seen in OF yet'
    if _found(c, en):
        if _match(c, en, operations.tolerance(c, None))[0]:
            return 'found', part + 'Posting found in OF'
        return 'differs', part + 'Posted in OF with other amounts'
    if last and last >= en['month']:
        return 'late', part + f'Not found in OF up to {accounts.month_text(last)}'
    return 'waiting', part + f'Waiting for {accounts.month_text(en["month"])}'


POSTED = "p.state='open' AND p.branch<>'Exchange Impact' AND NOT EXISTS(SELECT 1 FROM item_account x WHERE x.line_uid=p.line_uid AND x.entry<>'')"


def _found(c, en):
    """Whether the pool holds a posting of the entry's OF reference for a document that is still open."""
    refs = _spelled(refs_of(en['ref']))
    # The postings first: there are few or none, while the entry can have as many lines as the subnominal.
    here = {r[0] for r in c.execute(f"SELECT p.doc FROM item p WHERE p.sub=? AND p.state='open' AND {NUMBER.format('p')} IN ({','.join('?' * len(refs))}) AND {POSTED}", (en['sub'], *refs))} if refs else ()
    if not here:
        return False
    ours = (r[0] for r in c.execute("SELECT a.ref FROM item_account a JOIN item i ON i.line_uid=a.line_uid WHERE a.entry=? AND a.entry<>'' AND i.state IN ('open','pending')", (en['id'],)))
    names = {x for d in here for x in ((d, d[-10:]) if len(d) >= 13 else (d,))}
    return next(ours, None) is not None if '' in here else any(ref in names for ref in ours)


def _suggest(c, en):
    """The OF document whose postings are exactly those of the entry, when its reference was not entered yet."""
    nets = c.execute(f"SELECT a.ref,sum({e.cents('i.aed')}) v FROM item_account a JOIN item i ON i.line_uid=a.line_uid WHERE a.entry=? AND a.entry<>'' AND i.state IN ('open','pending') GROUP BY a.ref HAVING v<>0", (en['id'],)).fetchall()
    found = None
    for ref, cents in nets:
        if not ref:
            continue
        here = {r[0] for r in c.execute(f"SELECT p.ofdoc FROM item p WHERE p.sub=? AND p.doc=? AND p.ofdoc<>'' AND {e.cents('p.aed')}=? AND {POSTED}", (en['sub'], ref, -cents))}
        found = here if found is None else found & here
        if not found:
            return ''
    return sorted(found)[0] if found and len(found) == 1 else ''


# An entry with a line that is not cleared yet.
WAITS = "state='waiting' AND EXISTS(SELECT 1 FROM item_account a JOIN item i ON i.line_uid=a.line_uid WHERE a.entry=entry.id AND a.entry<>'' AND i.state IN ('open','pending'))"


def _wanted(q, allowed):
    """(WHERE, its values) of the entries a list asks for. show: open (default) or all."""
    show, args, where = q.get('show') or 'open', [], ' WHERE 1=1'
    if str(q.get('sub') or '').strip():
        where += ' AND sub=?'; args.append(e.normalize_sub(q['sub']))
    if allowed is not None:
        where += f' AND sub IN ({",".join("?" * len(allowed))})'; args += sorted(allowed)
    if show == 'open':
        where += ' AND ' + WAITS
    elif show != 'all':
        raise ValueError('Choose which entries to list.')
    return where, args


def _listed(c, en, last):
    """(state, cells) of an entry in a list."""
    key, words = _state(c, en, last.get(en['sub']))
    return key, [en['id'], en['sub'], accounts.month_text(en['month']), en['at'][:10], en['actor'], en['docs'], en['lines'], en['debit'], en['ref'], words]


def listing(home, q, allowed=None):
    """The entries, newest first."""
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    where, args = _wanted(q, allowed)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        last = dict(c.execute('SELECT sub,last FROM scope').fetchall())
        total = c.execute('SELECT count(*) FROM entry' + where, args).fetchone()[0]
        page = min(page, max(0, (total - 1) // size))
        rows, states = [], []
        for en in c.execute(f'SELECT {LISTED} FROM entry{where} ORDER BY at DESC,rowid DESC LIMIT ? OFFSET ?', (*args, size, page * size)).fetchall():
            key, cells = _listed(c, en, last)
            rows.append(cells)
            states.append(dict(id=en['id'], key=key, suggest=_suggest(c, en) if key == 'reference' else ''))
    return dict(headers=HEAD, rows=rows, states=states, total=total, page=page)


LIST_HEAD = ('Entry', 'OF reference', 'Subnominal', 'Month', 'State', 'Documents', 'Lines', 'Debit AED', 'Open lines', 'Open AED', 'Generated', 'By', 'Remark', 'Comment on the lines',
             'Reference by', 'Reference on', 'Closed by', 'Closed on', 'Reason')
MOVE_HEAD = ('Entry', 'OF reference', 'From', 'To', 'Month', 'Document', 'Transfer AED', 'State there', 'Kept AED')


def export_list(home, q, dest, allowed=None):
    """The entries of a list as an Excel file, with what is still open of each, and what they transfer to other subnominals."""
    where, args = _wanted(q, allowed)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        last = dict(c.execute('SELECT sub,last FROM scope').fetchall())
        rows, moves = [], []
        for en in c.execute(f'SELECT {LISTED} FROM entry{where} ORDER BY at DESC,rowid DESC', args).fetchall():
            _, (ident, sub, month, day, actor, docs, lines, debit, ref, words) = _listed(c, en, last)
            left, cents = c.execute(f"SELECT count(*),coalesce(sum({e.cents('i.aed')}),0) FROM item_account a JOIN item i ON i.line_uid=a.line_uid WHERE a.entry=? AND a.entry<>'' AND i.state IN ('open','pending')", (ident,)).fetchone()
            rows.append([ident, ref, sub, month, words, docs, lines, Decimal(debit), left, e.from_cents(cents), day, people.show(actor), en['remark'], _said(en, en['comment'], ident, en['at']),
                         people.show(en['ref_by']) if en['ref_by'] else '', (en['ref_at'] or '')[:10], people.show(en['closed_by']) if en['closed_by'] else '', (en['closed_at'] or '')[:10], en['closed_reason']])
            if en['state'] != 'cancelled':
                moves += [[ident, ref, sub, r[0], month, r[1], Decimal(r[2]), r[3], Decimal(r[4]) if r[4] else None] for r in _moved(home, c, en)]
    if not rows:
        raise ValueError('There is no entry to save.')
    with report_style.Book(dest, 'Entries', cover=False) as b:
        b.sheet('Entries', LIST_HEAD, rows)
        if moves:
            b.sheet('Transfers', MOVE_HEAD, moves)
    return dict(name=Path(dest).name, entries=len(rows))


def listed_refs(text, ident=''):
    """[(entry, OF reference)] of one entry, or of a list with one entry on each line. The heading and entries without a number are left out."""
    if ident:
        return [(ident, text)]
    lines = [line.replace('\t', ' ').split(None, 1) for line in str(text or '').splitlines() if line.strip()]
    given = [(x[0], x[1].strip()) for x in lines if len(x) == 2 and x[0].upper() != 'ENTRY']
    if not given:
        raise ValueError('Write one entry on each line, with its OF document number after it: E4K7P 262512345.')
    if len({g[0].upper() for g in given}) != len(given):
        raise ValueError('An entry is listed twice.')
    return given


def set_ref(home, text, actor, allowed=None, ident=''):
    """Keep the OF document number of an entry, or of several, typed by somebody: 'E4K7P 262512345' on each line."""
    given = listed_refs(text, ident)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        found = 0
        for name, value in given:
            en = _writable(c, name, allowed)
            refs = refs_of(value)
            c.execute("UPDATE entry SET ref=?,ref_by=?,ref_at=CURRENT_TIMESTAMP WHERE id=?", (', '.join(refs), actor if refs else '', en['id']))
            if refs:
                en = _entry(c, en['id'])[0]
                found += _found(c, en)
                for (sub,) in c.execute('SELECT DISTINCT sub FROM entry_transfer WHERE entry=?', (en['id'],)).fetchall():
                    tell(c, sub, en['id'])
    left = 0 if ident else sum(of_feed.is_code(line.strip().upper()) for line in str(text or '').splitlines())
    return dict(saved=len(given), left=left, found=found, subs=sorted({s for s in sub_of(home, [g[0] for g in given])}))


BY_FILE = 'OF file '  # ref_by of a number that came from a file


def _posts(payload):
    """What OF will have of an entry in nominal 17029, on its own side and where it transfers to: [(subnominal, reconciliation code, cents)]."""
    return [(r[2].strip().upper(), r[0].strip().upper(), int(Decimal(r[5]) * 100)) for r in payload['rows'] if r[1].strip() == of_feed.NOMINAL and r[0].strip() and Decimal(r[5])]


def _by_code(home, waiting):
    """Look for the postings of these entries by reconciliation code and amount, for what is not known of them yet."""
    with closing(e.db(home)) as i:
        have = {ident: [(r[0], offsets.ten(r[1]), r[5]) for r in of_feed.posted(i, ident)] for ident in waiting}
    wanted = {}
    with closing(offsets.connect(home)) as c:
        for ident, en in sorted(waiting.items(), key=lambda x: (x[1]['at'], x[0])):
            left = _posts(unpack(c.execute('SELECT payload FROM entry WHERE id=?', (ident,)).fetchone()[0]))
            known = defaultdict(int)
            for sub, code, cents in have[ident]:
                known[sub, code] += cents
            left = [x for x in left if known.get((x[0], offsets.ten(x[1]))) != x[2]]
            if left:
                wanted[ident] = en['at'], left
    return of_feed.match(home, wanted)


def fetch(home, say=lambda text: None):
    """Give the entries the document numbers under which the loaded OF files have them: [[entry, numbers, file]] of those that got one.

    A number somebody typed stays. An entry OF posted in several documents, or in several months, gets all of them."""
    with closing(offsets.connect(home)) as c:
        waiting = {r['id']: r for r in c.execute(f"SELECT {LISTED} FROM entry WHERE state='waiting' AND (ref='' OR ref_by LIKE ?)", (BY_FILE + '%',))}
    if not waiting:
        return []
    say('Looking for the entries in OF')
    _by_code(home, waiting)
    with closing(e.db(home)) as i:
        found = of_feed.postings(i, waiting)
    given = []
    for ident, files in found.items():
        en, have = waiting[ident], refs_of(waiting[ident]['ref'])
        refs, last = list(have), ''
        for (_, name), rows in sorted(files.items()):
            own = sorted(rows, key=lambda r: r[0] != en['sub'])  # its own side first; OF can have the side of a transfer under another number
            fresh = [doc for doc in dict.fromkeys(r[1].upper() for r in own) if REF.fullmatch(doc) and doc not in refs]
            if fresh:
                refs, last = refs + fresh, name
        if last and len(refs) <= 20:
            given.append([ident, ', '.join(refs), last])
    if given:
        with closing(offsets.connect(home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            for ident, refs, name in given:
                c.execute("UPDATE entry SET ref=?,ref_by=?,ref_at=CURRENT_TIMESTAMP WHERE id=? AND state='waiting' AND (ref='' OR ref_by LIKE ?)", (refs, (BY_FILE + name)[:200], ident, BY_FILE + '%'))
                for (sub,) in c.execute('SELECT DISTINCT sub FROM entry_transfer WHERE entry=?', (ident,)).fetchall():
                    tell(c, sub, ident)
    return given


def from_pool(c, sub):
    """Within a save: the same for what is in the pool already, before a subnominal is reconciled. Its open Spreadsheet lines of months that were released
    after an entry was generated, with a code and the amount of the entry, give it their OF document number. Returns how many entries got one."""
    every = c.execute(f"SELECT {LISTED},payload FROM entry n WHERE state='waiting' AND (sub=? OR EXISTS(SELECT 1 FROM entry_transfer t WHERE t.entry=n.id AND t.sub=?)) ORDER BY at,rowid", (sub, sub)).fetchall()
    if not every:
        return 0
    want = {en['id']: [(offsets.ten(code), cents) for at, code, cents in _posts(unpack(en['payload'])) if at == sub] for en in every}
    c.execute('CREATE TEMP TABLE IF NOT EXISTS entry_code(code PRIMARY KEY) WITHOUT ROWID')  # without a type, as in _elsewhere()
    c.execute('DELETE FROM temp.entry_code')
    c.executemany('INSERT OR IGNORE INTO temp.entry_code VALUES(?)', ((code,) for rows in want.values() for code, _ in rows))
    here = defaultdict(list)
    ways = ('p.doc=d.code', "substr(p.doc,-10)=d.code AND length(p.doc)>=13 AND length(d.code)=10")
    for r in c.execute(' UNION '.join(f"SELECT d.code AS code,p.id AS id,p.ofdoc AS ofdoc,{e.cents('p.aed')} AS v,r.at AS at FROM temp.entry_code d CROSS JOIN item p ON {way} JOIN release r ON r.sub=p.sub AND r.period=p.period "
                                      f"WHERE +p.sub=? AND p.branch='Spreadsheet' AND trim(p.ofdoc)<>'' AND {POSTED}" for way in ways) + ' ORDER BY id', (sub, sub)):
        here[r['code'], r['v']].append(dict(r))
    used, seen, given = set(), set(), 0
    for known in (True, False):  # what has its number first, so that two entries do not take the same line
        for en in every:
            refs = refs_of(en['ref'])
            # The side of a transfer can stand in OF under a number of its own; a number somebody typed is left as it is.
            if known and not refs or not known and refs and (en['id'] in seen or en['sub'] == sub or not en['ref_by'].startswith(BY_FILE)):
                continue
            spelled, fresh = set(_spelled(refs)), []
            for code, cents in want[en['id']]:
                line = next((x for x in here.get((code, cents), ()) if x['id'] not in used and x['at'] >= en['at'] and (not known or (x['ofdoc'].strip().upper().lstrip('0') in spelled))), None)
                if line:
                    used.add(line['id'])
                    seen.add(en['id'])
                    if not known and REF.fullmatch(line['ofdoc'].strip().upper()):
                        fresh.append(line['ofdoc'].strip().upper())
            fresh = [x for x in dict.fromkeys(fresh) if x not in refs]
            if fresh and len(refs) + len(fresh) <= 20:
                c.execute('UPDATE entry SET ref=?,ref_by=?,ref_at=CURRENT_TIMESTAMP WHERE id=?', (', '.join([*refs, *fresh]), BY_FILE + 'of a month in the Exception Pool', en['id']))
                given += 1
    return given


def look(home, say=lambda text: None):
    """fetch(), after reading the OF files that were loaded before their descriptions were looked at."""
    read = of_feed.read(home, say)
    given = fetch(home, say)
    with closing(offsets.connect(home)) as c:
        left = c.execute("SELECT count(*) FROM entry WHERE state='waiting' AND ref=''").fetchone()[0]
    return dict(found=given, read=read, left=left)


# ---- clearing when the postings arrive ---------------------------------------------------------------

def _match(c, en, tol):
    """(groups to offset, documents that stay open, postings not used).

    A group is (document, lines, difference). Each document is compared with the postings of the
    entry's OF reference for it; what then remains on both sides may still agree as a whole, as when
    OF has one line for the entry.
    """
    refs = _spelled(refs_of(en['ref']))
    mine = c.execute("SELECT i.*,a.ref AS entry_ref FROM item_account a JOIN item i ON i.line_uid=a.line_uid WHERE a.entry=? AND a.entry<>'' AND i.state IN ('open','pending') ORDER BY a.ref,i.id", (en['id'],)).fetchall()
    posted = c.execute(f"SELECT p.* FROM item p WHERE p.sub=? AND {NUMBER.format('p')} IN ({','.join('?' * len(refs))}) AND {POSTED} ORDER BY p.id", (en['sub'], *refs)).fetchall() if refs else []
    free, by = {p['id']: p for p in posted}, defaultdict(list)
    for p in posted:
        by[offsets.ten((p['doc'] or '').strip().upper())].append(p)
    groups, left = [], []
    total = lambda rows: sum((Decimal(r['aed']) for r in rows), e.ZERO)
    for ref, rows in groupby(mine, key=lambda r: r['entry_ref']):
        rows = list(rows)
        net, here = total(rows), [p for p in by.get(offsets.ten(ref.strip().upper()), ()) if p['id'] in free]
        exact = next((p for p in here if Decimal(p['aed']) == -net), None)
        take = [exact] if exact and net else here if here and abs(net + total(here)) <= tol else None
        if take is None and not net and posted and len(rows) > 1:
            take = []  # nothing was posted for a document whose lines net to zero
        if take is None:
            left.append((ref, rows, net, total(here), len(here)))
            continue
        for p in take:
            del free[p['id']]
        groups.append((ref, rows + take, net + total(take)))
    if left and free:
        rows = [r for x in left for r in x[1]] + list(free.values())
        if abs(total(rows)) <= tol:
            groups.append((f'Entry {en["id"]}', rows, total(rows)))
            left, free = [], {}
    return groups, left, list(free.values())


def _offset(c, en, period, tol):
    """Offset what _match() finds for one entry, under one reconciliation ID: (documents, lines, difference, documents left)."""
    groups, left, _ = _match(c, en, tol)
    if not groups:
        return 0, 0, e.ZERO, len(left), ''
    code, net, count = offsets.next_code(c), e.ZERO, 0
    for ref, rows, residual in groups:
        offsets.take_up(c, rows)
        offsets.move(c, en['sub'], ref, rows, residual, tol, 'exchange', f'Entry {en["id"]} posted as OF {en["ref"]}', True, period, code)
        net += residual; count += len(rows)
    cleared = accounts.remark(c, 'CLEARED')
    c.executemany('UPDATE item SET remarks=? WHERE id=? AND remarks=?', ((cleared, r['id'], en['remark']) for _, rows, _ in groups for r in rows if 'entry_ref' in r.keys()))
    offsets.post_batch(c, code, en['sub'], period, 'exchange', net, note=f'Entry {en["id"]}')
    return len(groups), count, net, len(left), code


def clear_all(c, sub, period, tol):
    """Within a save: clear every entry of a subnominal whose postings are in the pool (first step of Reconciliation)."""
    out = dict(entries=0, docs=0, lines=0, difference=e.ZERO, codes=[])
    for en in c.execute(f"SELECT {LISTED} FROM entry WHERE sub=? AND state='waiting' AND ref<>'' ORDER BY at,rowid", (sub,)).fetchall():
        if not _found(c, en):
            continue
        docs, lines, net, _, code = _offset(c, en, period, tol)
        if docs:
            out['entries'] += 1; out['docs'] += docs; out['lines'] += lines; out['difference'] += net; out['codes'].append(code)
    return out


def clear(home, ident, tolerance, actor, allowed=None):
    """Offset the lines of one entry against its postings."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        en = _writable(c, ident, allowed)
        if not en['ref']:
            raise ValueError('Enter the OF reference of the entry first.')
        tol = operations.tolerance(c, tolerance)
        docs, lines, net, left, code = _offset(c, en, offsets.active(c, en['sub']), tol)
        if not docs:
            raise ValueError(f'No posting of OF {en["ref"]} agrees with a document of {en["id"]} within AED {tol}. Open the entry to compare them.')
        closed.sweep(c, home)
    return dict(id=en['id'], sub=en['sub'], docs=docs, lines=lines, difference=str(net), left=left, code=code)


def wrote(c, lines, args=()):
    """What entries wrote on some lines, read from the entries: [when, line ID, who, entry, before, after].

    lines: a SELECT of line IDs. The history of a line keeps only what no entry holds, such as a
    cancellation; that one also names the entry a line was in.
    """
    mine = {r[0] for r in c.execute(lines, args)}
    names = {r[0] for r in c.execute(f"SELECT DISTINCT entry FROM item_account WHERE entry<>'' AND line_uid IN ({lines})", args)}
    names |= {r[0].split()[1] for r in c.execute(f"SELECT DISTINCT source FROM annotation_audit WHERE source LIKE 'Entry E% cancelled' AND line_uid IN ({lines})", args)}
    for name in sorted(names):
        en, data = _entry(c, name, None, True)
        for k in data['lines']:
            if k[0] in mine:
                before, after = dict(comment=k[10], remarks=k[11]), dict(comment=k[12], remarks=en['remark'], entry=name)
                yield [en['at'], k[0], en['actor'], 'Entry ' + name, {x: v for x, v in before.items() if v != after[x]}, {x: v for x, v in after.items() if v != before.get(x)}]


def cancel(home, ident, reason, actor, allowed=None):
    """Take the lines that are not cleared out of an entry: they keep their account and get back the comment and remark they had."""
    from intake import reason_text
    reason = reason_text(reason)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        en = _writable(c, ident, allowed)
        _, data = _entry(c, en['id'], None, True)
        who, back = getpass.getuser(), 0
        listed, ready, rules = {r['text'].casefold() for r in accounts.remarks(c)}, accounts.remark(c, 'READY'), review.Rules(c)
        for uid, *_, comment, remarks, given in data['lines']:
            r = c.execute("SELECT i.comment,i.remarks FROM item i JOIN item_account a ON a.line_uid=i.line_uid WHERE i.line_uid=? AND a.entry=? AND i.state IN ('open','pending')", (uid, en['id'])).fetchone()
            if not r:
                continue
            was = remarks if remarks.strip().casefold() in listed or rules.start(remarks) else ready  # the list may have changed since
            new = (comment if r['comment'] == given else r['comment'], was if r['remarks'] == en['remark'] else r['remarks'])
            c.execute('UPDATE item SET comment=?,remarks=?,annotation_version=annotation_version+1 WHERE line_uid=?', (*new, uid))
            c.execute("UPDATE item_account SET entry='',ref='' WHERE line_uid=?", (uid,))
            c.execute('INSERT INTO annotation_audit(line_uid,actor,source,before_json,after_json) VALUES(?,?,?,?,?)',
                      (uid, who, f'Entry {en["id"]} cancelled', json.dumps(dict(comment=r['comment'], remarks=r['remarks'], entry=en['id'])), json.dumps(dict(comment=new[0], remarks=new[1]))))
            back += 1
        if not back:
            raise ValueError(f'Every line of {en["id"]} is cleared. Reopen the offset case first.')
        state = 'cancelled' if back == en['lines'] else 'closed'
        c.execute('UPDATE entry SET state=?,closed_by=?,closed_at=CURRENT_TIMESTAMP,closed_reason=? WHERE id=?', (state, actor, reason, en['id']))
        shared_tags.entry_gone(c, en['id'])
        allocations.gone(c, en['id'])
    return dict(id=en['id'], sub=en['sub'], lines=back, state=state)


def _before(c, en):
    """What a line of an entry is that is not in it: an entry that came over from a closed year has only its open lines here."""
    import years
    r = c.execute('SELECT at FROM fiscal').fetchone() if years.carried(c) else None
    return 'Cleared or taken out in an earlier year' if r and en['at'] < r[0] else 'Not in the entry any more'


TRACK = ('Reconciliation code', 'Document', 'Line ID', 'Period', 'Invoice', 'Currency', 'Account', 'Entry AED', 'Line now', 'Posted in OF AED', 'Open now AED', 'State', 'Comment')
MOVED = ('To', 'Document', 'Transfer AED', 'State there', 'Kept AED', 'Posted in OF AED')


def _track(home, c, en, data):
    """The exception lines the entry was generated from, with their state now. On the first line of each reconciliation code: what OF posted for it on
    the side of the subnominal, and what is open for it now. Returns (rows, dict(codes, posted, open, cleared))."""
    norm = lambda x: offsets.ten(str(x or '').strip().upper())
    with closing(e.db(home)) as i:
        seen = of_feed.posted(i, en['id'])
    sent = defaultdict(int)
    for sub, code, _, _, _, cents, _ in seen:
        if sub == en['sub']:
            sent[norm(code)] += cents
    if not seen and en['ref']:  # loaded with an earlier version, or without the entry ID: what came into the pool with its document number
        refs = _spelled(refs_of(en['ref']))
        for doc, cents in c.execute(f"SELECT doc,{e.cents('aed')} FROM item p WHERE sub=? AND state IN ('open','offset') AND branch<>'Exchange Impact' AND {NUMBER.format('p')} IN ({','.join('?' * len(refs))}) AND line_uid NOT IN (SELECT line_uid FROM item_account WHERE entry=?)", (en['sub'], *refs, en['id'])):
            sent[norm(doc)] += cents
    codes, now = set(data.get('codes', ())), {}
    for r in c.execute("SELECT i.line_uid,i.state,i.reco_group,i.aed FROM item_account a JOIN item i ON i.line_uid=a.line_uid WHERE a.entry=? AND a.entry<>''", (en['id'],)):
        now[r['line_uid']] = r
    gone, rows, first, figures = _before(c, en), [], set(), dict(codes=0, posted=0, open=0, cleared=0)
    lines = sorted(data['lines'], key=lambda k: (k[1] in codes, k[1]))
    took = defaultdict(int)
    for k in lines:
        took[k[1]] += int(Decimal(k[6]) * 100)
    c.execute('CREATE TEMP TABLE IF NOT EXISTS track_code(code TEXT PRIMARY KEY) WITHOUT ROWID')
    c.execute('DELETE FROM temp.track_code')
    c.executemany('INSERT INTO temp.track_code VALUES(?)', ((x,) for x in took if x))
    left = dict(c.execute(f"SELECT t.code,sum({e.cents('i.aed')}) FROM temp.track_code t CROSS JOIN item i ON i.doc=t.code WHERE +i.sub=? AND +i.state IN ('open','pending') GROUP BY t.code", (en['sub'],)).fetchall())
    own = defaultdict(int)  # what is open of the lines that go under a code by currency
    for k in lines:
        if k[1] in codes and k[0] in now and now[k[0]]['state'] in ('open', 'pending'):
            own[k[1]] += int(Decimal(now[k[0]]['aed']) * 100)
    for k in lines:
        code, r = k[1], now.get(k[0])
        there = r is not None and r['state'] in ('open', 'pending')
        cells = [code, k[3], k[0], k[2], k[4], k[5], k[9], k[6], 'Open' if there else _where_to(c, r) if r is not None else gone, '', '', '', k[12]]
        if code not in first:
            first.add(code)
            figures['codes'] += 1
            posted, open_ = sent.get(norm(code)), left.get(code, 0) + own.get(code, 0)
            net = took[code]
            state = ('Not posted yet' if net else 'Nets to zero') if posted is None else 'Posted, agrees' if posted == -net else f'Differs by {e.from_cents(posted + net):,.2f}'
            figures['posted'] += posted is not None; figures['open'] += open_
            cells[9:12] = ['' if posted is None else str(e.from_cents(posted)), str(e.from_cents(open_)), state]
        figures['cleared'] += r is not None and not there
        rows.append(cells)
    figures['open'] = str(e.from_cents(figures['open']))
    other = sorted(k for k in sent if k not in {norm(x) for x in first})
    return rows, dict(figures, lines=len(rows), others=[[x, str(e.from_cents(sent[x]))] for x in other][:20])


def _where_to(c, r):
    """What a line of an entry is now that is not open: the reconciliation that cleared it."""
    if r['state'] != 'offset':
        return 'Split or replaced'
    n = c.execute('SELECT code,n FROM offset_group_number WHERE child=?', (r['reco_group'],)).fetchone()
    return f'Cleared in {n[0]}/G{n[1]:03}' if n else 'Cleared'


def _moved(home, c, en):
    """What the entry transfers to other subnominals, and how it stands there."""
    with closing(e.db(home)) as i:
        sent = defaultdict(int)
        for sub, code, _, _, _, cents, _ in of_feed.posted(i, en['id']):
            sent[sub, offsets.ten(code)] += cents
    if not allocations.on(c):
        return [[r['sub'], r['doc'], r['aed'], '', '', str(e.from_cents(sent[r['sub'], offsets.ten(r['doc'])])) if (r['sub'], offsets.ten(r['doc'])) in sent else ''] for r in c.execute('SELECT * FROM entry_transfer WHERE entry=? ORDER BY sub,doc', (en['id'],))]
    allocations._gather(c, 't.entry=?', (en['id'],))
    return [[t['sub'], t['doc'], str(e.from_cents(-t['need'])), allocations.STATES[t['state']] + (f' ({allocations.HOW[t["how"]].lower()})' if t['state'] == 'kept' else ''), str(e.from_cents(t['kept'])) if t['kept'] else '',
             str(e.from_cents(sent[t['sub'], offsets.ten(t['doc'])])) if (t['sub'], offsets.ten(t['doc'])) in sent else ''] for t in sorted(allocations._standing(c), key=lambda t: (t['sub'], t['doc']))]


def detail(home, q, allowed=None):
    """One entry: its facts, and a page of its exception lines as they stand now (track), its accounting (rows), its documents against OF (check), or
    what it transfers (moved)."""
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    view = q.get('view') or 'track'
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        en, data = _entry(c, q.get('id'), allowed, True)
        last = c.execute('SELECT last FROM scope WHERE sub=?', (en['sub'],)).fetchone()
        key, words = _state(c, en, last[0] if last else '')
        out = dict({k: en[k] for k in LISTED.split(',')}, comment=_said(en, en['comment'], en['id'], en['at']), month_text=accounts.month_text(en['month']), key=key, words=words, suggest=_suggest(c, en) if key == 'reference' else '', to=[r[0] for r in c.execute('SELECT DISTINCT sub FROM entry_transfer WHERE entry=? ORDER BY sub', (en['id'],))])
        if view == 'rows':
            headers, rows = ROW_HEAD, _shown(data['rows'], data.get('codes', ()))
        elif view == 'track':
            headers, (rows, out['track']) = TRACK, _track(home, c, en, data)
        elif view == 'moved':
            headers, rows = MOVED, _moved(home, c, en)
        elif view == 'check':
            groups, left, spare = _match(c, en, operations.tolerance(c, q.get('tolerance'))) if en['state'] == 'waiting' else ([], [], [])
            own = lambda rows: [r for r in rows if 'entry_ref' in r.keys()]
            headers, rows = CHECK_HEAD, []
            for ref, members, net in groups:
                here = own(members)
                aed = sum((Decimal(r['aed']) for r in here), e.ZERO)
                rows.append([ref, len(here), str(aed), str(net - aed), str(net), 'Agrees'])
            rows += [[ref, len(members), str(net), str(posted), str(net + posted), 'Differs' if n else 'Posting missing' if key == 'late' else 'Waiting for its posting'] for ref, members, net, posted, n in left]
            told = {ref for ref, *_, n in left if n}  # their postings are in the rows above
            rows += [[p['doc'] or p['ofdoc'], 0, '0.00', p['aed'], p['aed'], 'Posted, not in the entry'] for p in spare if (p['doc'] or '').strip() not in told]
            out['agrees'] = len(groups)
        else:
            raise ValueError('Choose a view of the entry.')
    total = len(rows)
    page = min(page, max(0, (total - 1) // size))
    return dict(out, view=view, headers=headers, rows=rows[page * size:(page + 1) * size], total=total, page=page)


# ---- the subnominals that receive a transfer ---------------------------------------------------------

def tell(c, sub, ident=''):
    """Within a save: say on the postings a subnominal received which entry they come from, when they have no comment yet."""
    sql = "SELECT t.doc,n.id,n.sub,n.ref FROM entry_transfer t JOIN entry n ON n.id=t.entry WHERE t.sub=? AND n.ref<>'' AND n.state<>'cancelled'" + (' AND n.id=?' if ident else " AND n.at>=date('now','-400 days')")
    done = 0
    for doc, entry, source, ref in c.execute(sql, (sub, ident) if ident else (sub,)).fetchall():
        refs = _spelled(refs_of(ref))
        done += c.execute(f"UPDATE item SET comment=?,annotation_version=annotation_version+1 WHERE sub=? AND state='open' AND doc=? AND comment='' AND {NUMBER.format('item')} IN ({','.join('?' * len(refs))})",
                          (f'From {source}, entry {entry}', sub, doc, *refs)).rowcount
    return done


def incoming(home, q, allowed=None):
    """Transfers other subnominals took an entry for. show: new (not marked as seen) or all."""
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    show, args, where = q.get('show') or 'new', [], ' WHERE 1=1'
    if str(q.get('sub') or '').strip():
        where += ' AND t.sub=?'; args.append(e.normalize_sub(q['sub']))
    if allowed is not None:
        where += f' AND t.sub IN ({",".join("?" * len(allowed))})'; args += sorted(allowed)
    if show == 'new':
        where += " AND n.state<>'cancelled' AND NOT EXISTS(SELECT 1 FROM entry_seen s WHERE s.entry=t.entry AND s.sub=t.sub)"
    elif show != 'all':
        raise ValueError('Choose which transfers to list.')
    base = ' FROM entry_transfer t JOIN entry n ON n.id=t.entry' + where + ' GROUP BY t.entry,t.sub'
    with closing(offsets.connect(home)) as c, closed.Closed(home, c, archives=True) as files, c:
        c.execute('BEGIN')
        total = c.execute('SELECT count(*) FROM (SELECT 1' + base + ')', args).fetchone()[0]
        page = min(page, max(0, (total - 1) // size))
        found = c.execute(f"SELECT t.entry,t.sub,n.sub AS source,n.month,n.ref,n.state,n.at,n.actor,count(*) docs,sum({e.cents('t.aed')}) v{base} ORDER BY n.at DESC,t.entry DESC,t.sub LIMIT ? OFFSET ?", (*args, size, page * size)).fetchall()
        here = lambda rows: {(r['entry'], r['sub']) for r in rows if _arrived(c, r['entry'], r['sub'], r['ref'])}
        posted = here(found)
        left = [r for r in found if r['ref'] and r['state'] != 'cancelled' and (r['entry'], r['sub']) not in posted]
        if left and files.any:  # their postings may be among the closed lines in files
            files.find(docs=[doc for r in left for (doc,) in c.execute('SELECT doc FROM entry_transfer WHERE entry=? AND sub=?', (r['entry'], r['sub']))])
            posted |= here(left)
        rows = [[r['entry'], r['source'], r['sub'], accounts.month_text(r['month']), r['docs'], str(e.from_cents(r['v'])), r['ref'],
                 'Cancelled' if r['state'] == 'cancelled' else 'In the pool' if (r['entry'], r['sub']) in posted else 'Entry taken', r['at'][:10], r['actor']] for r in found]
    return dict(headers=IN_HEAD, rows=rows, total=total, page=page)


def _arrived(c, ident, sub, ref):
    refs = _spelled(refs_of(ref))
    return bool(refs) and c.execute(f"SELECT 1 FROM entry_transfer t JOIN item p ON p.sub=t.sub AND p.doc=t.doc AND p.state IN ('open','offset') AND {NUMBER.format('p')} IN ({','.join('?' * len(refs))}) WHERE t.entry=? AND t.sub=? LIMIT 1",
                                    (*refs, ident, sub)).fetchone() is not None


def incoming_detail(home, q, allowed=None):
    """The documents of one transfer beside the open lines the receiving subnominal has for them."""
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    sub = _allowed(q.get('sub', ''), allowed)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        en, _ = _entry(c, q.get('id'))
        refs = _spelled(refs_of(en['ref'])) if en['ref'] else []
        found = c.execute('SELECT doc,aed FROM entry_transfer WHERE entry=? AND sub=? ORDER BY doc', (en['id'], sub)).fetchall()
        if not found:
            raise ValueError(f'{en["id"]} transfers nothing to {sub}.')
        mine = bool(c.execute('SELECT 1 FROM scope WHERE sub=?', (sub,)).fetchone())
        rows, clears = [], 0
        for doc, aed in found:
            open_, cents = c.execute(f"SELECT count(*),coalesce(sum({e.cents('aed')}),0) FROM item WHERE sub=? AND state IN ('open','pending') AND doc=?", (sub, doc)).fetchone() if doc else (0, 0)
            here = c.execute(f"SELECT coalesce(sum({e.cents('aed')}),0) FROM item WHERE sub=? AND state='open' AND doc=? AND {NUMBER.format('item')} IN ({','.join('?' * len(refs))})", (sub, doc, *refs)).fetchone()[0] if doc and refs else 0
            now, posted = e.from_cents(cents), bool(here)
            after = now if posted else now + Decimal(aed)
            clears += bool(open_ and not after)
            rows.append([doc, aed, open_, str(now), str(after), ('Posted. ' if posted else '') + ('Nets to zero' if open_ and not after else 'Open amount remains' if open_ else 'New open line' if not posted else '')])
        seen = c.execute('SELECT actor,at FROM entry_seen WHERE entry=? AND sub=?', (en['id'], sub)).fetchone()
        page = min(page, max(0, (len(rows) - 1) // size))
        return dict(id=en['id'], source=en['sub'], sub=sub, month=accounts.month_text(en['month']), ref=en['ref'], comment=_said(en, en['comment'], en['id'], en['at']), actor=en['actor'], at=en['at'], state=en['state'], here=mine, clears=clears,
                    seen=dict(seen) if seen else None, headers=IN_DOC_HEAD, rows=rows[page * size:(page + 1) * size], total=len(rows), page=page)


def seen(home, ident, sub, actor, allowed=None):
    sub = _allowed(sub, allowed)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        en, _ = _entry(c, ident)
        if not c.execute('SELECT 1 FROM entry_transfer WHERE entry=? AND sub=?', (en['id'], sub)).fetchone():
            raise ValueError(f'{en["id"]} transfers nothing to {sub}.')
        c.execute('INSERT OR IGNORE INTO entry_seen(entry,sub,actor) VALUES(?,?,?)', (en['id'], sub, actor))
    return dict(id=en['id'], sub=sub)


# ---- what the other screens say about entries --------------------------------------------------------

def todo(home, allowed=None):
    """What waits for somebody, for the Overview: entries without a reference, entries to clear, new transfers, lines ready for an entry."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        last = dict(c.execute('SELECT sub,last FROM scope').fetchall())
        count = defaultdict(list)
        for en in c.execute(f'SELECT {LISTED} FROM entry WHERE {WAITS} ORDER BY at').fetchall():
            if allowed is None or en['sub'] in allowed:
                count[_state(c, en, last.get(en['sub']))[0]].append(en['id'])
        ready = accounts.remark(c, 'READY')
        rows = c.execute(f"SELECT i.sub,count(*),count(a.line_uid) FROM item i JOIN scope s ON s.sub=i.sub LEFT JOIN item_account a ON a.line_uid=i.line_uid WHERE s.active=1 AND i.state IN ('open','pending') AND {accounts.carries('i.')} AND coalesce(a.entry,'')='' GROUP BY i.sub ORDER BY i.sub", (ready,)).fetchall()
        rows = [list(r) for r in rows if allowed is None or r[0] in allowed]
        take, some, came = allocations.count(c, allowed)
        shared = allocations.on(c)
        c.rollback()
    new = dict(total=0, rows=[]) if shared else incoming(home, dict(show='new', size=10), allowed)
    return dict(allocate=take, allocate_some=some, arrived=came, allocation=shared, reference=count['reference'], found=count['found'], differs=count['differs'], late=count['late'], waiting=count['waiting'], tags=shared_tags.news(home, allowed), new=new['total'], new_rows=new['rows'][:5], ready=rows)


def marks(c, rows):
    """(account, entry, transfers coming in) of pool lines, for one page of the pool list. rows: (line uid, subnominal, document)."""
    known, out = accounts.by_key(c), {}
    for uid, sub, doc in rows:
        a = c.execute('SELECT account,to_sub,entry FROM item_account WHERE line_uid=?', (uid,)).fetchone()
        come = [f'{x[1]} {x[0]}: {Decimal(x[2]):,.2f}' for x in c.execute("SELECT t.entry,n.sub,t.aed FROM entry_transfer t JOIN entry n ON n.id=t.entry WHERE t.sub=? AND t.doc=? AND n.state='waiting' ORDER BY t.entry LIMIT 3", (sub, doc))] if doc else []
        out[uid] = (tagging.named(known, a['account'], a['to_sub']) if a else '', a['entry'] if a else '', 'From ' + '; '.join(come) if come else '')
    return out
