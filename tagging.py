"""Accounts on open exception lines: what the next entry takes each of them to.

A line goes to one account as a whole, or its amount is shared over several accounts. A shared line
is split (split.py) into one part for each account, and whatever the amounts leave over becomes a
new open line without an account. Lines with an account get the remark "Reviewed entry to be
generated", which the entry generator (entries.py) works from.

template() writes the Excel list of open lines: an Entry drop-down for the whole line, one amount
column for each account chosen, a subnominal and amount for a transfer, and a drop-down of final remarks.
wishes() reads the list back (or pasted cells, or the choice made on the screen), check() says what
would change without saving anything, and apply() saves exactly what was checked.
"""
import getpass
import hashlib
import json
import re
from contextlib import closing
from decimal import Decimal
from itertools import repeat, zip_longest
from pathlib import Path
from uuid import uuid4

import accounts
import engine as e
import holding
import notes
import of_feed
import offsets
import more_notes
import order_codes
import originals
import pool
import review
import report_style
import reports
import sides
import split
import wildcard
from opening_workbook import opening_amount

SHEET = 'Exceptions'
FIXED = ('Line ID', 'Revision', 'Subnominal', 'Period', 'Document', 'Invoice', 'Branch', 'Sale / Refund', 'Currency', 'Accounted AED', 'Current final remarks', 'Current comment')
FIELDS = {
    'uid': ('line id', 'lineid', 'line'), 'version': ('revision',), 'common': notes.FIELDS['common'][1], 'doc': ('document', 'document number', 'ticket', 'ticket number'), 'inv': ('invoice', 'invoice number'),
    'ofdoc': ('of doc', 'of document'), 'sub': ('subnominal', 'sub nominal', 'sub'), 'period': ('period', 'month', 'accounting period'), 'entry': ('entry', 'account'),
    'to': ('transfer to', 'to subnominal', 'other subnominal code'), 'part': ('transfer amount',), 'remarks': ('final remarks', 'final remark', 'remarks', 'remark'), 'comment': ('comment', 'comments'), 'notes': ('notes', 'note'),
}
KEYS = ('uid', 'common', 'doc', 'inv', 'ofdoc', 'sub', 'period')
CLEAR = notes.CLEAR
LIMIT = 100_000
GIVE = 20_000  # lines given an account on the screen in one go
SHOW = 200
HEAD = ('Row', 'Line ID', 'Subnominal', 'Month', 'Document', 'AED', 'What happens')
ONLY = {'all': '', 'none': 'NONE', 'given': 'ANY'}
BLANK = '(Blank)'


def prepare(c):
    # entry: the entry the line is in, once one is generated; ref: the document that entry posts it under.
    c.execute("CREATE TABLE IF NOT EXISTS item_account(line_uid TEXT PRIMARY KEY,account TEXT NOT NULL,to_sub TEXT NOT NULL DEFAULT '',entry TEXT NOT NULL DEFAULT '',"
              "ref TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID")
    c.execute("CREATE INDEX IF NOT EXISTS item_account_entry ON item_account(entry) WHERE entry<>''")


FREE = 'Take it out under Entries > Allocation first.'


def held(c, uid):
    """The entry a line is in or kept for, or ''."""
    return holding.of(c, uid)[0]


def refuse(c, uids, doing):
    """ValueError when one of the lines is in an entry that still waits for its posting."""
    for uid in uids:
        entry, kept = holding.of(c, uid)
        if entry:
            raise ValueError(f'Line {uid} is ' + (f'kept for entry {entry} of another subnominal and cannot be {doing}. {FREE}' if kept else f'in entry {entry} and cannot be {doing}. Cancel the entry first.'))


def inherit(c, parent, children):
    """The parts of a split line keep its account and its order code."""
    refuse(c, [parent], 'split')
    order_codes.inherit(c, parent, children)
    more_notes.inherit(c, parent, children)
    r = c.execute('SELECT account,to_sub FROM item_account WHERE line_uid=?', (parent,)).fetchone()
    if not r:
        return
    c.executemany('INSERT INTO item_account(line_uid,account,to_sub,actor) VALUES(?,?,?,?)', [(u, r['account'], r['to_sub'], getpass.getuser()) for u in children])
    c.execute('DELETE FROM item_account WHERE line_uid=?', (parent,))


def rejoin(c, parent, children):
    """A split is undone: the line keeps the account when all its parts had the same one."""
    marks = ','.join('?' * len(children))
    refuse(c, children, 'put back together')
    found = c.execute(f'SELECT account,to_sub,count(*) FROM item_account WHERE line_uid IN ({marks}) GROUP BY account,to_sub', children).fetchall()
    c.execute(f'DELETE FROM item_account WHERE line_uid IN ({marks})', children)
    if len(found) == 1 and found[0][2] == len(children):
        c.execute('INSERT OR REPLACE INTO item_account(line_uid,account,to_sub,actor) VALUES(?,?,?,?)', (parent, found[0][0], found[0][1], getpass.getuser()))


BY_REVIEW = 'REVIEW:'  # begins a filter by review comment, followed by a key of review.KINDS


def condition(remark='', account='', line='item.', c=None):
    """The remark and account filters of a list of pool lines, as SQL and its arguments.

    remark: a remark, (Blank), or BY_REVIEW and a review comment, for which c is needed. account: the key of an account, or ANY, NONE, ENTRY (in an entry), or the ID of an entry.
    """
    remark, account, sql, args = ' '.join(str(remark or '').split()), str(account or '').strip().upper(), '', []
    if remark.startswith(BY_REVIEW):
        sql, args = review.condition(review.Rules(c), c, remark[len(BY_REVIEW):], line)
    elif remark:
        sql = f" AND trim({line}remarks)=''" if remark == BLANK else ' AND ' + accounts.carries(line)
        args += [] if remark == BLANK else [remark]
    if account:
        one = {'ANY': '', 'NONE': '', 'ENTRY': " AND x.entry<>''"}.get(account)
        if one is None:
            one = " AND x.entry=? AND x.entry<>''" if of_feed.is_code(account) else ' AND x.account=?'
            args.append(account)
        sql += f" AND {'NOT ' if account == 'NONE' else ''}EXISTS(SELECT 1 FROM item_account x WHERE x.line_uid={line}line_uid{one})"
    return sql, args


def labels(c, sub=''):
    """{line uid: (account, entry)} of the lines that have one, for a report over many lines."""
    known = accounts.by_key(c)
    return {r[0]: (named(known, r[1], r[2]), r[3]) for r in c.execute('SELECT a.line_uid,a.account,a.to_sub,a.entry FROM item_account a' + (' JOIN item i ON i.line_uid=a.line_uid WHERE i.sub=?' if sub else ''), (sub,) if sub else ())}


def named(known, key, to=''):
    """An account as the screens write it: 'RAF', 'Other subnominal M164'."""
    a = known.get(key)
    return ' '.join(x for x in (a['name'] if a else key, to) if x)


# ---- the Excel list ----------------------------------------------------------------------------------

def _where(sub, period, doc, remark, only, account, c=None):
    if only not in ONLY:
        raise ValueError('Choose which lines the list holds.')
    sql, args = " AND coalesce(a.entry,'')=''", []
    for given in condition(remark, account, 'i.', c), condition('', ONLY[only], 'i.'):
        sql += given[0]; args += given[1]
    if sub.strip():
        sql += ' AND i.sub=?'; args.append(e.normalize_sub(sub))
    if period.strip():
        sql += ' AND i.period=?'; args.append(e.period_key(period))
    doc = wildcard.clean(doc)
    if doc:
        more, extra = wildcard.pool(doc, 'i.')
        sql += ' AND ' + more; args += extra
    return sql, args


FROM = " FROM item i JOIN scope s ON s.sub=i.sub LEFT JOIN item_account a ON a.line_uid=i.line_uid WHERE i.state IN ('open','pending') AND s.active=1"


def template(home, dest, sub='', period='', doc='', remark='', only='all', chosen=None, account='', hide=None):
    """The open lines as an Excel list with drop-downs; chosen: the accounts that get an amount column. hide: what is left out of the values of
    the registers at its right end (register_values.columns), None: without them."""
    import other_subs
    hide = other_subs.hidden(home, hide)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN')
        where, args = _where(sub, period, doc, remark, only, account, c)
        where += '' if sub.strip() else sides.only(c, 'i.sub')
        offered = accounts.offered(c)
        names = {a['key']: a['name'] for a in offered}
        single = [a for a in offered if a['kind'] == 'account']
        if chosen is not None:
            if set(chosen) - {a['key'] for a in single}:
                raise ValueError('Choose listed accounts for the amount columns.')
            single = [a for a in single if a['key'] in set(chosen)]
        transfer = next((a for a in offered if a['kind'] == 'transfer'), None)
        listed, subs = accounts.choices(c), accounts.subnominals(c)
        count = c.execute('SELECT count(*)' + FROM + where, args).fetchone()[0]
        if not count:
            raise ValueError('No open line fits this choice.')
        if count > LIMIT:
            raise ValueError(f'{count:,} lines fit this choice. Narrow it to {LIMIT:,} or fewer: choose a subnominal and a period.')
        ask = [a['name'] for a in single]
        headers, beside = [*FIXED, 'Entry', *ask, *(['Transfer to', 'Transfer amount'] if transfer else []), 'Final remarks', 'Comment', 'Notes'], []
        if hide is not None:
            import register_values
            beside = ['Entered value', *(name for _, some in register_values.columns(hide) for _, name, _ in some)]
        info = range(len(headers), len(headers) + len(beside))
        headers += beside

        def rows():
            blank, order = [None] * len(ask), ' ORDER BY i.sub,i.doc,i.id'
            values = register_values.beside(home, c, FROM + where + order, args, hide, 'i.') if beside else repeat(())
            lines = c.execute('SELECT i.line_uid,i.annotation_version,i.sub,i.period,i.doc,i.inv,i.branch,i.tag,i.ccy,i.aed,i.remarks,i.comment,a.account,a.to_sub,i.fc' + FROM + where + order, args)
            for r, held in zip(lines, values):
                yield [*tuple(r)[:9], Decimal(r['aed']), r['remarks'], r['comment'], names.get(r['account'], ''), *blank, *([r['to_sub'] or None, None] if transfer else []), None, None, None, *([r['fc'], *held] if beside else ())]
        facts = [('Subnominal', sub.strip().upper() or 'All subnominals'), ('Period', period)]
        with report_style.Book(dest, 'Accounts for entries', facts, cover=False) as b:
            at = {h: i for i, h in enumerate(headers)}
            wide = {0: 13, 4: 16, 5: 16, 9: 15, 10: 26, 11: 26, at['Entry']: 18, at['Final remarks']: 32, at['Comment']: 36, at['Notes']: 26}
            b.sheet(SHEET, headers, rows(), [j for j in info if headers[j].endswith((' AED', ' FC', ' value'))], widths=wide, colors=lambda row: None, freeze=1)
            ws, last = b.book.get_worksheet_by_name(SHEET), count + 500  # spare rows: a line may be repeated below
            typed = dict(bg_color='#FFFBEA', border=1, border_color='#E7E0C8')
            for h in ('Entry', 'Transfer to', 'Final remarks', 'Comment', 'Notes'):
                if h in at:
                    ws.set_column(at[h], at[h], wide.get(h) or wide.get(at[h]) or 16, b.format(**typed))
            amounts = [at[h] for h in (*ask, 'Transfer amount') if h in at]
            for j in amounts:
                ws.set_column(j, j, 15, b.format(num_format=report_style.MONEY, **typed))
                ws.data_validation(1, j, last, j, dict(validate='decimal', criteria='between', minimum=-1e13, maximum=1e13, ignore_blank=True, error_title='Amount',
                                                       error_message='Enter an amount in AED, or leave the cell empty.'))
            columns = ([a['name'] for a in offered] + [CLEAR], [s for s, _, _ in subs], listed)
            for h, values, col, text in (('Entry', columns[0], 'A', 'Choose a listed account.'), ('Transfer to', columns[1], 'B', 'Choose a listed subnominal.'),
                                         ('Final remarks', columns[2], 'C', '')):
                if h in at and values:
                    ws.data_validation(1, at[h], last, at[h], dict(validate='list', source=f'=Lists!${col}$2:${col}${len(values) + 1}', **(dict(error_title=h, error_message=text) if text else dict(show_error=False))))
            if amounts:  # amber while the amounts typed do not add up to the line
                cells = ','.join(f'${_col(j)}2' for j in amounts)
                ws.conditional_format(1, 9, last, 9, dict(type='formula', criteria=f'=AND(COUNT({cells})>0,ROUND(ABS(SUM({cells}))-ABS($J2),2)<>0)', format=b.format(bg_color='#FFE2A8', bold=True)))
            b.sheet('Lists', ('Entry', 'Subnominal', 'Final remarks', 'Subnominal name'), zip_longest(columns[0], columns[1], columns[2], [n for _, n, _ in subs]), listed=False)
            b.sheet('How to fill', ('Column', 'What to enter'), _help(ask, bool(transfer), accounts.remark(c, 'READY'), headers[info.start:]), widths={0: 24, 1: 110}, listed=False)
    return dict(file=Path(dest).name, lines=count)


def _col(j):
    from xlsxwriter.utility import xl_col_to_name
    return xl_col_to_name(j)


def _help(ask, transfer, ready, info=()):
    out = [('Entry', 'Choose the account when the whole line goes to it, for example Exchange. ' + CLEAR + ' takes the account off the line.')]
    if ask:
        out.append((', '.join(ask), 'For a line that goes to several accounts, enter the AED amount under each of them. The line is split: one line for each account.'))
        out.append(('Entry together with amounts', 'The account chosen under Entry takes what the amounts leave over. With Entry empty, what is left over becomes a new open line.'))
    if transfer:
        out.append(('Transfer to, Transfer amount', 'Choose the subnominal that takes the amount. Leave the amount empty when the whole line is transferred.'))
        out.append(('Several transfers of one line', 'Copy the row below, keep the Line ID, and enter the other subnominal and amount there.'))
    out += [('Sign of the amounts', 'On a negative line the amounts can be typed without the minus; the check shows how they were taken.'),
            ('Final remarks', f'Leave it empty: a line with an account gets "{ready}". Choose another one only when that one does not fit.'),
            ('Comment, Notes', 'Empty cells leave the text as it is. ' + CLEAR + ' removes it. A comment can hold <MONTH>, <ENTRY> or another variable, for example "Reviewed and cleared in <MONTH>": the entry of the line fills them in.'),
            ('Line ID, Revision', 'Do not change them. The revision prevents overwriting what somebody else entered meanwhile.')]
    if info:
        out.append((f'{info[0]} to {info[-1]}', 'For information, not read when the list is loaded. Registers computed: when the values were computed, on the screen Computations. doc: what the register held for the document of the line. '
                    'related: for its original and reissued tickets together, without the document itself.'))
    return out


# ---- reading the list --------------------------------------------------------------------------------

def has_heads(first):
    known = {n for names in FIELDS.values() for n in names}
    return sum(' '.join(str(x).split()).casefold() in known for x in first) > 0


def _amount(text, what):
    plain = text.replace(' ', '')
    if plain[:1] == '(' and plain[-1:] == ')':
        plain = '-' + plain[1:-1]
    try:
        return opening_amount(plain)
    except ValueError:
        raise ValueError(f'{what}: "{text[:30]}" is not an amount.') from None


def _fields(c, given, cache):
    """The comment, final remarks and notes of a row, checked; [CLEAR] is an empty text."""
    out = {}
    for k in reports.META:
        v = given.get(k, '').strip()
        if not v:
            continue
        if v.upper() == CLEAR:
            out[k] = ''
        elif k == 'remarks':
            if v not in cache:
                cache[v] = accounts.canonical(c, v)
            out[k] = cache[v]
        elif len(v) > 2000:
            raise ValueError('A text is longer than 2,000 characters.')
        else:
            out[k] = v
    return out


def _spot(headers, known):
    """(field -> column, account -> column, headings not used) of a list."""
    out, amounts, unused = {}, {}, []
    by_name = {a['name'].casefold(): a for a in known.values() if a['kind'] == 'account'}
    for i, h in enumerate(headers):
        name = ' '.join(str(h).split()).casefold()
        field = next((k for k, names in FIELDS.items() if name in names), None)
        if field and field not in out:
            out[field] = i
        elif name in by_name:
            amounts[by_name[name]['key']] = i
        elif name not in accounts.RESERVED and not accounts.VALUES.fullmatch(name) and not name.startswith('column '):
            unused.append(h)
    return out, amounts, unused


def wishes(c, data, allowed=None):
    """What the rows ask for, by line: ({line uid: wish}, problems, counts, headings not used)."""
    known = accounts.by_key(c)
    spot, amounts, unused = _spot(data['headers'], known)
    if not any(k in spot for k in ('uid', 'common', 'doc', 'inv')):
        raise ValueError('The list needs a column with the Line ID (or the Common Line ID, or the document). Download the Excel list and fill that one.')
    if not (amounts or any(k in spot for k in ('entry', 'to', 'remarks', 'comment', 'notes'))):
        raise ValueError('The list has no Entry, account or Final remarks column to read.')
    by_name = {a['name'].casefold(): a for a in known.values() if a['kind'] != 'own'}
    transfer = next((a['key'] for a in known.values() if a['kind'] == 'transfer' and a['active']), None)
    subs = {s for s, _, _ in accounts.subnominals(c)}
    keys = {k: spot[k] for k in KEYS if k in spot}
    out, bad, count, cache, by_common = {}, [], dict(rows=0, empty=0, missing=0, problems=0), {}, False
    for n, row in enumerate(data['rows'], 2 if data.get('named', True) else 1):
        get = lambda k: row[spot[k]].strip() if k in spot else ''
        shares = [(k, row[i].strip()) for k, i in amounts.items() if row[i].strip()]
        given = {k: get(k) for k in reports.META if get(k)}
        if not (shares or given or get('entry') or get('to') or get('part')):
            count['empty'] += 1
            continue
        count['rows'] += 1
        name = ''
        try:
            where, args, name = notes._where(row, keys)
            if where.startswith(notes.COMMON) and not by_common:
                notes._by_common(c)
                by_common = True
            found = c.execute("SELECT i.line_uid,i.sub FROM item i JOIN scope s ON s.sub=i.sub WHERE s.active=1 AND i.state IN ('open','pending') AND " + where, args).fetchall()
            mine = [r['line_uid'] for r in found if allowed is None or r['sub'] in allowed]
            if not mine:
                count['missing'] += 1
                bad.append([n, name, 'Outside your subnominals' if found else 'No open line found'])
                continue
            fields, items, clear = _fields(c, given, cache), [], False
            for key, text in shares:
                amount = _amount(text, known[key]['name'])
                if amount:
                    if not known[key]['active']:
                        raise ValueError(f'{known[key]["name"]} is not in use any more.')
                    items.append([key, '', amount])
            entry, to, part = get('entry'), get('to').upper(), get('part')
            if to:
                to = e.normalize_sub('M' + to if to.isdigit() else to)
                if to not in subs:
                    raise ValueError(f'{to} is not in the list of subnominals. An administrator can add it under Accounts & final remarks.')
            if entry.upper() == CLEAR:
                if items or to or part:
                    raise ValueError(f'{CLEAR} takes the account off the line, so the row cannot hold amounts or a transfer as well.')
                clear = True
            else:
                account = by_name.get(' '.join(entry.split()).casefold()) if entry else None
                if entry and (not account or not account['active']):
                    raise ValueError(f'"{entry[:40]}" is not an account of the list.')
                if (to or part) and not transfer:
                    raise ValueError('Transfers to another subnominal are not in use.')
                if part and not to:
                    raise ValueError('Choose the subnominal the amount is transferred to.')
                moved = _amount(part, 'Transfer amount') if part else None
                if account and account['kind'] == 'transfer':
                    if not to:
                        raise ValueError('Choose the subnominal under Transfer to.')
                    items.append([transfer, to, moved or None])
                else:
                    if to and moved:
                        items.append([transfer, to, moved])
                    elif to and account:
                        raise ValueError('Entry and Transfer to each ask for the rest of the line. Enter the transfer amount.')
                    elif to:
                        items.append([transfer, to, None])
                    if account:
                        items.append([account['key'], '', None])
            if len(mine) > 1 and any(x[2] is not None for x in items):
                raise ValueError(f'{len(mine):,} open lines fit {name}. Give the Line ID to share out an amount.')
            version = get('version') if 'uid' in spot and get('uid') else ''
            for uid in mine:
                w = out.setdefault(uid, dict(rows=[], version=version, items=[], fields={}, clear=False))
                w['rows'].append(n)
                w['clear'] = w['clear'] or clear
                if items:
                    w['items'] += [[*x, fields] for x in items]
                else:
                    w['fields'].update(fields)
        except ValueError as exc:
            count['problems'] += 1
            bad.append([n, name, str(exc)])
    return out, bad, count, unused


# ---- what a wish does to its line --------------------------------------------------------------------

def _change(r, w, known, ready):
    """The change to a line as a dict, or None when it is already as wished. r: the line with its account (tagged, to_sub, entry)."""
    if r['entry']:
        raise ValueError(f'The line is in entry {r["entry"]}. Cancel the entry first.')
    if r['kept'] and (w['items'] or w['clear']):  # a comment does no harm
        raise ValueError(f'The line is kept for entry {r["kept"]} of another subnominal. {FREE}')
    if w['version'] and w['version'] != str(r['annotation_version']):
        raise ValueError('The line changed after the list was downloaded.')
    line = Decimal(r['aed'])
    out = dict(uid=r['line_uid'], version=r['annotation_version'], aed=str(line), sub=r['sub'], rows=w['rows'], parts=[], rest='0', flipped=False, fields={})
    differs = lambda fields: {k: v for k, v in fields.items() if v != r[k]}
    was = (r['account'], r['to_sub'] or '') if r['account'] else None
    if w['clear']:
        if w['items']:
            raise ValueError('One row takes the account off the line and another gives it one.')
        fields = differs({**({'remarks': ''} if r['remarks'] == ready else {}), **w['fields']})
        return dict(out, kind='clear', fields=fields) if was else dict(out, kind='note', fields=fields) if fields else None
    if not w['items']:
        fields = differs(w['fields'])
        return dict(out, kind='note', fields=fields) if fields else None
    shares, rest = [], []
    for key, to, amount, fields in w['items']:
        fields = {**w['fields'], **fields}
        if amount is None:
            if not any(x[:2] == [key, to] for x in rest):
                rest.append([key, to, fields])
            continue
        same = next((x for x in shares if x[0] == key and x[1] == to and x[3] == fields), None)
        if same:
            same[2] += amount
        else:
            shares.append([key, to, amount, fields])
    if len(rest) > 1:
        raise ValueError('Two accounts are to take the whole line. Enter the amount of each.')
    if any(x[1] == r['sub'] for x in [*shares, *rest]):
        raise ValueError(f'The line is in {r["sub"]} already. Choose the subnominal that takes it.')
    if shares and not line:
        raise ValueError('The line has no amount to share out.')
    if shares and line < 0 and all(x[2] > 0 for x in shares):
        shares, out['flipped'] = [[k, t, -a, f] for k, t, a, f in shares], True
    elif shares and line > 0 and all(x[2] < 0 for x in shares):
        raise ValueError('The amounts are negative and the line is positive. Check their sign.')
    left = line - sum((x[2] for x in shares), e.ZERO)
    if rest and not any(x[:2] == rest[0][:2] for x in shares) and (left or not shares):
        shares.append([rest[0][0], rest[0][1], left, rest[0][2]])
        left = e.ZERO
    shares = [x for x in shares if x[2] or not line]
    if not shares:
        raise ValueError('The amounts are all zero.')
    give = lambda fields: {'remarks': ready, **fields}
    if len(shares) == 1 and not left:
        key, to, _, fields = shares[0]
        if was == (key, to) and not any(x[2] is not None for x in w['items']):  # a filled-in cell of the list left as it was
            fields = differs(fields)
            return dict(out, kind='note', fields=fields) if fields else None
        fields = differs(give(fields))
        if was == (key, to) and not fields:
            return None
        return dict(out, kind='whole', parts=[[key, to, str(line), {}]], fields=fields)
    if r['branch'] == 'Exchange Impact':
        raise ValueError('An Exchange Impact line goes to one account as a whole.')
    if r['branch'] == 'Opening balance' and not r['doc']:
        raise ValueError('An opening line without documents goes to one account as a whole. Upload its documents to share it.')
    if r['state'] == 'pending' and not r['doc']:
        raise ValueError('The line waits for its breakup into documents (Pending AR). Give the whole line one account, or break it up first.')
    if len(shares) + bool(left) > split.LIMIT:
        raise ValueError(f'A line can be split into at most {split.LIMIT} parts.')
    return dict(out, kind='split', parts=[[k, t, str(a), give(f)] for k, t, a, f in shares], rest=str(left))


def _said(x, known, ready):
    """What a change does, in words."""
    money = lambda v: f'{Decimal(v):,.2f}'
    text = [f'{dict(comment="Comment", remarks="Final remarks", notes="Notes")[k]}: {v or "(cleared)"}' for k, v in x['fields'].items() if not (k == 'remarks' and v == ready)]
    if x['kind'] == 'split':
        text = [f'{named(known, k, t)} {money(a)}' for k, t, a, _ in x['parts']] + ([f'new open line {money(x["rest"])}'] if Decimal(x['rest']) else [])
        said = {v for _, _, _, f in x['parts'] for k, v in f.items() if v and v != ready}
        text += [s[:80] for s in sorted(said)]
    elif x['kind'] == 'whole':
        text.insert(0, named(known, x['parts'][0][0], x['parts'][0][1]) + ', whole line')
    elif x['kind'] == 'clear':
        text.insert(0, 'Account taken off')
    return '; '.join(text)[:300] + (' (taken as negative, like the line)' if x['flipped'] else '')


KEPT = "coalesce((SELECT k.entry FROM entry_kept k JOIN entry n ON n.id=k.entry WHERE k.line_uid=i.line_uid AND n.state='waiting'),'')"
LINE = f"SELECT i.*,s.active,a.account,a.to_sub,coalesce(a.entry,'') entry,{KEPT} kept FROM item i JOIN scope s ON s.sub=i.sub LEFT JOIN item_account a ON a.line_uid=i.line_uid WHERE i.line_uid=?"


def _plan(c, asked, allowed):
    """(changes, problems by line, number of lines that stay as they are)."""
    known, ready = accounts.by_key(c), accounts.remark(c, 'READY')
    changes, bad, same = [], [], 0
    for uid, w in asked.items():
        r = c.execute(LINE, (uid,)).fetchone()
        try:
            if not r or r['state'] not in ('open', 'pending'):
                raise ValueError('The line is not open any more.')
            if allowed is not None and r['sub'] not in allowed:
                raise ValueError('The line is outside your assigned subnominals.')
            if not r['active']:
                raise ValueError('Inactive subnominal is read-only.')
            x = _change(r, w, known, ready)
        except ValueError as exc:
            bad.append([w['rows'][0] if w['rows'] else '', uid, str(exc)])
            continue
        if x is None:
            same += 1
            continue
        x['show'] = [r['sub'], r['period'], r['doc'] or r['inv'] or r['ofdoc'] or '', r['aed'], _said(x, known, ready)]
        changes.append(x)
    return changes, bad, same


def _proof(changes):
    return hashlib.sha256(json.dumps(changes, sort_keys=True).encode()).hexdigest()


def _totals(changes, known):
    """[account, lines, AED] of the changes, and the new open lines left over."""
    by, rest = {}, [0, e.ZERO]
    for x in changes:
        for key, to, aed, _ in x['parts']:
            at = by.setdefault(named(known, key, to), [0, e.ZERO])
            at[0] += 1; at[1] += Decimal(aed)
        if Decimal(x['rest']):
            rest[0] += 1; rest[1] += Decimal(x['rest'])
    return [[k, n, str(v)] for k, (n, v) in sorted(by.items())], [rest[0], str(rest[1])]


def check(home, data, allowed=None):
    """What a list would change, with the proof apply() needs. Nothing is saved."""
    with closing(pool.db(home)) as c:
        c.execute('BEGIN')
        asked, bad, count, unused = wishes(c, data, allowed)
        changes, more, same = _plan(c, asked, allowed)
        totals, rest = _totals(changes, accounts.by_key(c))
        ready = accounts.remark(c, 'READY')
        c.rollback()
    kinds = [x['kind'] for x in changes]
    problems = sorted([*bad, *more], key=lambda x: (not isinstance(x[0], int), x[0]))
    return dict(count, problems=count['problems'] + len(more), lines=len(changes), whole=kinds.count('whole'), split=kinds.count('split'), clear=kinds.count('clear'), note=kinds.count('note'),
                same=same, flipped=sum(x['flipped'] for x in changes), totals=totals, rest=rest, ready=ready, proof=_proof(changes), headers=HEAD, unused=unused[:20],
                shown=[[x['rows'][0] if x['rows'] else '', x['uid'], *x['show']] for x in changes[:SHOW]], not_used=problems[:SHOW], subs=sorted({x['sub'] for x in changes}))


def apply(home, data, proof, actor, allowed=None):
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        asked, _, _, _ = wishes(c, data, allowed)
        changes, _, _ = _plan(c, asked, allowed)
        if _proof(changes) != proof:
            raise ValueError('The lines or the accounts changed after the check. Check the list again.')
        if not changes:
            raise ValueError('The list changes nothing.')
        if data.get('path'):
            originals.keep(c, home, data['path'], 'List of accounts', '', actor, data['name'])
        return _save(c, changes, actor, 'List: ' + data['name'][:120])


def _fitting(q, c):
    """The lines a filter of the Exception Pool shows for one subnominal, without those in an entry, as SQL and its arguments."""
    if not str(q.get('sub') or '').strip():
        raise ValueError('Filter the Exception Pool by one subnominal first.')
    return _where(*(str(q.get(k) or '') for k in ('sub', 'period', 'doc', 'remark')), 'all', str(q.get('account') or ''), c)


def fitting(home, q):
    """How many lines a filter of the Exception Pool would give an account, and their AED."""
    with closing(pool.db(home)) as c:
        where, args = _fitting(q, c)
        n, v = c.execute(f"SELECT count(*),coalesce(sum({e.cents('i.aed')}),0)" + FROM + where, args).fetchone()
    return dict(sub=e.normalize_sub(q['sub']), lines=n, aed=str(e.from_cents(v)), most=GIVE)


def give(home, uids, q, actor, allowed=None):
    """Give lines chosen on the screen their account.

    q: account (a key, or [CLEAR]), to, remarks, comment, notes; for one line also amounts, a list of dict(account, to, aed, comment).
    In place of uids, q can hold filter (that of the Exception Pool) and expect, the number of lines fitting() found for it.
    """
    uids = list(dict.fromkeys(str(u).strip().upper() for u in uids))
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if q.get('filter'):
            where, args = _fitting(q['filter'], c)
            uids = [r[0] for r in c.execute('SELECT i.line_uid' + FROM + where + ' ORDER BY i.id LIMIT ?', (*args, GIVE + 1))]
            if len(uids) <= GIVE and str(len(uids)) != str(q.get('expect')):
                raise ValueError('The lines of this filter changed meanwhile. Count them again.')
        if not 1 <= len(uids) <= GIVE:
            raise ValueError(f'Choose 1 to {GIVE:,} lines. Use the Excel list for more.')
        known, subs = accounts.by_key(c), {s for s, _, _ in accounts.subnominals(c)}

        def item(account, to, amount, more):
            a = known.get(str(account or '').strip().upper())
            if not a or a['kind'] == 'own' or not a['active']:
                raise ValueError('Choose a listed account.')
            to = str(to or '').strip().upper()
            if a['kind'] == 'transfer':
                if not to:
                    raise ValueError('Choose the subnominal the amount is transferred to.')
                to = e.normalize_sub(to)
                if to not in subs:
                    raise ValueError(f'{to} is not in the list of subnominals. An administrator can add it under Accounts & final remarks.')
            return [a['key'], to if a['kind'] == 'transfer' else '', amount, more]
        fields, cache = _fields(c, {k: str(q.get(k) or '') for k in reports.META}, {}), {}
        amounts = q.get('amounts') or []
        if amounts and len(uids) > 1:
            raise ValueError('Amounts can be shared out on one line at a time.')
        items = [item(x.get('account'), x.get('to'), _amount(str(x.get('aed') or ''), 'AED amount'), {**fields, **_fields(c, {'comment': str(x.get('comment') or '')}, cache)}) for x in amounts]
        clear = str(q.get('account') or '') == CLEAR
        if q.get('account') and not clear:
            items.append(item(q['account'], q.get('to'), None, fields))
        if not items and not clear and not fields:
            raise ValueError('Choose an account.')
        changes, bad, same = _plan(c, {u: dict(rows=[], version='', items=[list(x) for x in items], fields=dict(fields), clear=clear) for u in uids}, allowed)
        if bad:
            raise ValueError(f'{bad[0][1]}: {bad[0][2]}' + (f' {len(bad) - 1:,} more line(s) cannot be changed.' if len(bad) > 1 else ''))
        if not changes:
            return dict(lines=0, whole=0, split=0, parts=0, rest=0, clear=0, note=0, same=same)
        return dict(_save(c, changes, actor, 'Accounts'), same=same)


def _save(c, changes, actor, source):
    """Write the changes within the caller's transaction."""
    known, ready, who = accounts.by_key(c), accounts.remark(c, 'READY'), getpass.getuser()
    done = dict(lines=len(changes), whole=0, split=0, parts=0, rest=0, clear=0, note=0)
    put = "INSERT INTO item_account(line_uid,account,to_sub,actor) VALUES(?,?,?,?) ON CONFLICT(line_uid) DO UPDATE SET account=excluded.account,to_sub=excluded.to_sub,actor=excluded.actor,at=CURRENT_TIMESTAMP"
    for x in changes:
        r = c.execute(LINE, (x['uid'],)).fetchone()
        done[x['kind']] += 1
        before = dict({k: r[k] for k in reports.META}, account=named(known, r['account'], r['to_sub']) if r['account'] else '')
        if x['kind'] == 'split':
            c.execute('DELETE FROM item_account WHERE line_uid=?', (x['uid'],))
            rest = Decimal(x['rest'])
            ask = [dict(aed=a) for _, _, a, _ in x['parts']] + ([dict(aed=x['rest'])] if rest else [])  # document, invoice and tag as on the line
            uids = split._apply(c, r, split.check(r, ask), 'Accounts: ' + _said(x, known, ready)[:400], actor, 'SPLIT-' + uuid4().hex)
            for uid, (key, to, _, fields) in zip(uids, x['parts']):
                c.execute(put, (uid, key, to, actor))
                _write(c, uid, before, dict(before, account=named(known, key, to), **fields), who, source)
            if rest and r['remarks'] == ready:  # what is left over has not been reviewed
                c.execute("UPDATE item SET remarks='' WHERE line_uid=?", (uids[-1],))
            done['parts'] += len(uids); done['rest'] += bool(rest)
            continue
        after = dict(before, **x['fields'])
        if x['kind'] == 'whole':
            key, to, _, _ = x['parts'][0]
            c.execute(put, (x['uid'], key, to, actor))
            after['account'] = named(known, key, to)
        elif x['kind'] == 'clear':
            c.execute('DELETE FROM item_account WHERE line_uid=?', (x['uid'],))
            after['account'] = ''
        _write(c, x['uid'], before, after, who, source)
    return done


def _write(c, uid, before, after, who, source):
    """The new texts of a line, and what changed for its history."""
    changed = [k for k in after if after[k] != before.get(k, '')]
    c.execute('UPDATE item SET comment=?,remarks=?,notes=?,annotation_version=annotation_version+1 WHERE line_uid=?', (*(after[k] for k in reports.META), uid))
    c.execute('INSERT INTO annotation_audit(line_uid,actor,source,before_json,after_json) VALUES(?,?,?,?,?)', (uid, who, source, json.dumps({k: before.get(k, '') for k in changed}), json.dumps({k: after[k] for k in changed})))


# ---- one line on the screen --------------------------------------------------------------------------

def read(home, uid, allowed=None):
    """A line with its account, for the form that gives it one."""
    with closing(pool.db(home)) as c:
        r = split.line(home, c, uid, allowed)
        a = c.execute('SELECT account,to_sub,entry,actor,at FROM item_account WHERE line_uid=?', (r['line_uid'],)).fetchone()
        out = {k: r[k] for k in ('line_uid', 'sub', 'period', 'branch', 'doc', 'ofdoc', 'inv', 'ccy', 'aed', 'tag', 'state', 'comment', 'remarks', 'notes')}
        out['given'] = dict(a, name=named(accounts.by_key(c), a['account'], a['to_sub'])) if a else None
        out['can_share'] = r['branch'] != 'Exchange Impact' and not (r['branch'] == 'Opening balance' and not r['doc']) and bool(r['state'] == 'open' or r['doc'])
    return out


def subs_of(home, uids):
    """The subnominals of lines, for the locks of a change to them."""
    uids = [str(u).strip().upper() for u in uids][:5000]
    with closing(pool.db(home)) as c:
        found = {s for i in range(0, len(uids), 500) for (s,) in c.execute(f"SELECT DISTINCT sub FROM item WHERE line_uid IN ({','.join('?' * len(uids[i:i + 500]))})", uids[i:i + 500])}
    return sorted(found)


def summary(home, sub=''):
    """How many open lines have which account and remark, for the screen: [subnominal, remark, account, lines, AED]."""
    where, args = _where(sub, '', '', '', 'all', '')
    with closing(pool.db(home)) as c:
        known = accounts.by_key(c)
        rows = c.execute(f"SELECT i.sub,trim(i.remarks) t,a.account,a.to_sub,count(*) n,sum({e.cents('i.aed')}) v" + FROM + where + ' GROUP BY i.sub,t,a.account,a.to_sub', args).fetchall()
    rows.sort(key=lambda r: (r['sub'], r['t'], known[r['account']]['place'] if r['account'] in known else 0, r['to_sub'] or ''))
    return dict(headers=('Subnominal', 'Final remarks', 'Account', 'Open lines', 'AED'),
                rows=[[r['sub'], r['t'] or BLANK, named(known, r['account'], r['to_sub']) if r['account'] else '', r['n'], str(e.from_cents(r['v']))] for r in rows])
