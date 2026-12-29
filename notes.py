"""Comments, final remarks and notes for many exception lines at once, from Excel or pasted cells.

The list needs a column that says which line is meant (Line ID, Common Line ID, document or invoice; subnominal and
month narrow it down) and one or more text columns. A Common Line ID (common_id.py), a document or an invoice means every
open line that has it, the first one in every month. A list that has both a Line ID and a Common Line ID can be meant either way (BY). read() takes the list and finds the columns,
check() says what would change without saving anything, and apply() saves exactly what was checked.
An empty cell leaves the text as it is and [CLEAR] removes it. Every change is kept in the line's
history like one made on the screen (reports.update). A final remark that is not in the list is told by itself, so that
it can be added to the list and the check done again.
"""
import hashlib
import json
import re
from contextlib import closing

import accounts
import common_id
import engine as e
import more_notes
import order_codes
import originals
import pool
import reports
import review

FIELDS = {
    'uid': ('Line ID', ('line id', 'lineid', 'line')),
    'common': (common_id.NAME, ('common line id', 'common id', 'common lineid', 'commonid', 'common line')),
    'doc': ('Document', ('document', 'document number', 'doc', 'ticket', 'ticket number', 'ticket no', 'document no')),
    'inv': ('Invoice', ('invoice', 'invoice number', 'invoice no', 'invoice / credit note', 'invoice/credit note')),
    'ofdoc': ('OF DOC', ('of doc', 'of document')),
    'sub': ('Subnominal', ('subnominal', 'sub nominal', 'sub')),
    'period': ('Month', ('month', 'period', 'accounting period')),
    'version': ('Revision', ('revision',)),
    'comment': ('Comment', ('comment', 'comments')),
    'remarks': ('Final remarks', ('final remarks', 'final remark', 'remarks', 'remark')),
    'notes': ('Notes', ('notes', 'note', 'noted')),
    **{k: (more_notes.HEAD[k], more_notes.HEADS[k]) for k in more_notes.FIELDS},
    'order': (order_codes.NAME, order_codes.HEADS),
}
TEXTS = (*reports.META, *more_notes.FIELDS, 'order')
KEYS = ('uid', 'common', 'doc', 'inv', 'ofdoc')
BY = {'line': 'Its own line', 'common': f'Every open line with its {common_id.NAME}'}  # what a row of a list with both IDs is for
MODES = {'replace': 'Replace the text', 'append': 'Add after the text', 'fill': 'Only fill empty texts'}
SHOW = 200
HEAD = ('Row', 'Given', 'Line ID', 'Subnominal', 'Month', 'Document', 'AED', 'Result')
UID = re.compile(r'(?:[0-9]{10}|L[0-9A-Z]{9}|L-[0-9A-F]{32})')
CLEAR = '[CLEAR]'


def has_heads(first):
    """Whether the first row of pasted cells holds column names."""
    known = {n for _, names in FIELDS.values() for n in names}
    return any(' '.join(str(x).split()).casefold() in known for x in first)


def columns(headers, rows):
    """Which column holds what: by its name, else by what is in it."""
    out, free = {}, []
    for i, h in enumerate(headers):
        name = ' '.join(str(h).split()).casefold()
        field = next((k for k, (_, names) in FIELDS.items() if name in names), None)
        if field and field not in out:
            out[field] = i
        elif name != review.NAME.casefold():  # nobody writes that one
            free.append(i)
    if not any(k in out for k in KEYS):
        sample = rows[:200]
        for i in list(free):
            values = [r[i] for r in sample if r[i]]
            if not values:
                continue
            if sum(bool(re.fullmatch(r'L[0-9A-Z]{9}|L-[0-9A-F]{32}', v.upper())) for v in values) > len(values) / 2:
                out['uid'] = i
            elif sum(bool(re.fullmatch(r'[SRO]&?[0-9]{10}', v.upper())) for v in values) > len(values) / 2:
                out['common'] = i
            elif sum(bool(re.fullmatch(r'(?:[0-9]{3}-?)?[0-9]{10}', v)) for v in values) > len(values) / 2:
                out['doc'] = i
            else:
                continue
            free.remove(i)
            break
    if not any(k in out for k in TEXTS):
        names = headers and any(str(h).startswith('Column ') for h in headers)
        texts = [i for i in free if any(r[i] for r in rows[:200])]
        if names or len(texts) == 1:
            for field, i in zip(('comment', 'remarks', 'notes'), texts):
                out[field] = i
    return out


def described(data):
    """What the screen shows after a list is read."""
    return dict(name=data['name'], headers=data['headers'], rows=data['rows'][:8], count=len(data['rows']), columns=columns(data['headers'], data['rows']),
                fields=[[k, v[0]] for k, v in FIELDS.items()], modes=[[k, v] for k, v in MODES.items()], by=[[k, v] for k, v in BY.items()])


def _where(row, spot):
    """(SQL condition, arguments, what the row names) of the lines a row is about."""
    get = lambda k: row[spot[k]].strip() if k in spot else ''
    uid = get('uid').upper()
    common = common_id.parse(uid or get('common'))
    if uid and not common:
        if not UID.fullmatch(uid):
            raise ValueError('The Line ID is not valid.')
        return 'i.line_uid=?', [uid], uid
    parts, args, given = [], [], []
    if common:
        if '%' in common[1] or '*' in common[1]:
            raise ValueError(f'Write the whole {common_id.NAME}.')
        given.append(common[0] + common[1]); parts.append(COMMON); args.append(given[0])
    elif get('common'):
        raise ValueError(f'The {common_id.NAME} is not valid. It is S, R or O and the document, for example S2858123456.')
    doc = '' if common else get('doc')  # it is in the ID already
    if doc:
        plain = re.sub(r'[\s-]', '', doc)
        short = plain[-10:] if re.fullmatch(r'[0-9]{10}|[0-9]{13}', plain) else doc
        parts.append('i.doc IN (?,?,?)'); args += [doc, short, plain]; given.append(doc)
    for k in () if common else ('inv', 'ofdoc'):
        if get(k):
            parts.append(f'i.{k}=?'); args.append(get(k).upper() if k == 'inv' else get(k)); given.append(get(k))
    if not parts:
        raise ValueError('The row has no Line ID, Common Line ID, document or invoice.')
    if get('sub'):
        parts.append('i.sub=?'); args.append(e.normalize_sub(get('sub')))
    if get('period') and not common:  # that ID is meant for every month
        parts.append('i.period=?'); args.append(e.period_key(get('period')))
    return ' AND '.join(parts), args, ' / '.join(given)


COMMON = 'i.id IN (SELECT id FROM temp.note_common WHERE common=? COLLATE NOCASE)'


def _by_common(c):
    """The open lines by Common Line ID, for a list of any length."""
    c.execute('DROP TABLE IF EXISTS temp.note_common')
    c.execute(f"CREATE TEMP TABLE note_common AS SELECT {common_id.sql()} AS common,id FROM item WHERE state IN ('open','pending') AND doc<>''")
    c.execute('CREATE INDEX temp.note_common_at ON note_common(common COLLATE NOCASE)')


def _by_ofdoc(c):
    """The open lines by OF DOC, which the pool has no index for: a long list would read every open line for each of its rows."""
    c.execute('DROP TABLE IF EXISTS temp.note_ofdoc')
    c.execute('CREATE TEMP TABLE note_ofdoc AS SELECT ofdoc,id FROM item WHERE state IN (\'open\',\'pending\') AND ofdoc<>\'\'')
    c.execute('CREATE INDEX temp.note_ofdoc_at ON note_ofdoc(ofdoc)')


def _new(old, text, mode):
    if text == CLEAR:
        return ''
    if mode == 'fill':
        return old or text
    if mode == 'append' and old:
        return old if text in old else old + ' | ' + text
    return text


def _plan(c, data, spot, mode, allowed, by='line'):
    """(changes, rows to show, rows not used, counts, {final remark that is not listed: rows}). changes: (line uid, its revision, {field: text},
    its subnominal). by: a key of BY; a row without a Common Line ID, of a line without a document, is for its own line in any case."""
    if by not in BY:
        raise ValueError('Choose what each row is for.')
    if mode not in MODES:
        raise ValueError('Choose what happens to a text that is already there.')
    width = len(data['headers'])
    spot = {k: int(v) for k, v in spot.items() if k in FIELDS and str(v).isdigit() and int(v) < width}
    texts = [k for k in TEXTS if k in spot]
    if not any(k in spot for k in KEYS):
        raise ValueError('Choose the column with the Line ID, the Common Line ID, the document or the invoice.')
    if not texts:
        raise ValueError('Choose the column with the comment, the final remarks, the notes or the order code.')
    if len(set(spot.values())) != len(spot):
        raise ValueError('Each column can be used for one thing only.')
    count, listed, unknown = dict(rows=0, lines=0, same=0, missing=0, problems=0, empty=0), {}, {}
    by_ofdoc = by_common = False
    wanted, first, shown, bad, lines = {}, {}, [], [], {}
    for n, row in enumerate(data['rows'], 2 if data.get('named', True) else 1):
        given = {k: row[spot[k]].strip() for k in texts if row[spot[k]].strip()}
        if not given:
            count['empty'] += 1
            continue
        count['rows'] += 1
        name = ''
        try:
            if any(len(v) > 2000 for v in given.values()):
                raise ValueError('A text is longer than 2,000 characters.')
            own = {k: v for k, v in spot.items() if k not in ('uid', 'version')} if by == 'common' and 'common' in spot and row[spot['common']].strip() else spot
            where, args, name = _where(row, own)
            if given.get('order', CLEAR) != CLEAR:
                given['order'] = order_codes.clean(given['order'])
            text = given.get('remarks')
            if text and text != CLEAR:  # as the list of final remarks writes it
                if text not in listed:
                    try:
                        listed[text] = accounts.canonical(c, text)
                    except accounts.Unlisted as exc:
                        listed[text] = exc
                if isinstance(listed[text], ValueError):
                    unknown[listed[text].text] = unknown.get(listed[text].text, 0) + 1
                    raise ValueError(f'"{listed[text].text[:80]}" is not in the list of final remarks yet.')
                given['remarks'] = listed[text]
            if where.startswith(COMMON) and not by_common:
                _by_common(c)
                by_common = True
            if where.startswith('i.ofdoc=?'):
                if not by_ofdoc:
                    _by_ofdoc(c)
                    by_ofdoc = True
                where = where.replace('i.ofdoc=?', 'i.id IN (SELECT id FROM temp.note_ofdoc WHERE ofdoc=?)').replace(' i.', ' +i.')
            found = c.execute("SELECT i.id,i.line_uid,i.sub,i.period,i.doc,i.aed,i.comment,i.remarks,i.notes,i.annotation_version FROM item i JOIN scope s ON s.sub=i.sub "
                              "WHERE s.active=1 AND +i.state IN ('open','pending') AND " + where + ' ORDER BY i.id', args).fetchall()  # +: by document, not every open line
            mine = [r for r in found if allowed is None or r['sub'] in allowed]
            if not mine:
                count['missing'] += 1
                bad.append([n, name, '', '', '', '', '', 'Outside your subnominals' if found else 'No open line found'])
                continue
            version = row[own['version']].strip() if 'version' in own else ''
            row_new = {}  # a row is used for all its lines or not at all
            codes = order_codes.of(c, [r['line_uid'] for r in mine]) if 'order' in texts else {}
            beside = more_notes.of(c, [r['line_uid'] for r in mine]) if any(k in texts for k in more_notes.FIELDS) else {}
            for r in mine:
                uid = r['line_uid']
                if version and 'uid' in own and version != str(r['annotation_version']):
                    raise ValueError('The line changed after the template was downloaded.')
                held = row_new[uid] = dict(wanted.get(uid) or {**{k: r[k] for k in reports.META}, 'order': codes.get(uid, ''), **beside.get(uid, more_notes.NONE)})
                for k, v in given.items():
                    if first.get((uid, k), v) != v and mode != 'append':
                        raise ValueError(f'An earlier row gives {uid} another {FIELDS[k][0].lower()}.')
                    held[k] = _new(held[k], v, 'replace' if k in ('remarks', 'order') and mode == 'append' else mode)  # a remark is one of the list
                    if len(held[k]) > 2000:
                        raise ValueError('The text would be longer than 2,000 characters.')
            wanted.update(row_new)
            for r in mine:
                uid = r['line_uid']
                first.update({(uid, k): v for k, v in given.items()})
                lines[uid] = dict(r, order=codes.get(uid, ''), **beside.get(uid, more_notes.NONE))
                if len(shown) < SHOW:
                    shown.append([n, name, uid, r['sub'], r['period'], r['doc'], r['aed'], None])
        except ValueError as exc:
            count['problems'] += 1
            bad.append([n, name, '', '', '', '', '', str(exc)])
    changes = []
    for uid, new in wanted.items():
        r = lines[uid]
        fields = {k: new[k] for k in texts if new[k] != r[k]}
        if fields:
            changes.append((uid, r['annotation_version'], fields, r['sub']))
        else:
            count['same'] += 1
    changing = {x[0]: x[2] for x in changes}
    for line in shown:
        line[7] = '; '.join(f'{FIELDS[k][0]}: {v or "(cleared)"}' for k, v in changing.get(line[2], {}).items())[:300] or 'No change'
    count['lines'] = len(changes)
    return changes, shown, bad, count, unknown


def _proof(changes):
    return hashlib.sha256(json.dumps(changes, sort_keys=True).encode()).hexdigest()


def check(home, data, spot, mode, allowed=None, by='line'):
    with closing(pool.db(home)) as c:
        c.execute('BEGIN')
        changes, shown, bad, count, unknown = _plan(c, data, spot, mode, allowed, by)
        c.rollback()
    return dict(count, proof=_proof(changes), headers=HEAD, lines_shown=shown, not_used=bad[:SHOW], new_remarks=[[t, n] for t, n in sorted(unknown.items(), key=lambda x: (-x[1], x[0]))][:SHOW], subs=sorted({x[3] for x in changes}))


def apply(home, data, spot, mode, proof, allowed=None, by='line'):
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        changes, _, _, count, _ = _plan(c, data, spot, mode, allowed, by)
        if _proof(changes) != proof:
            raise ValueError('The lines changed after the check. Check the list again.')
        if not changes:
            raise ValueError('The list changes nothing.')
        for uid, version, fields, _ in changes:
            source = 'List: ' + data['name'][:120]
            if 'order' in fields:
                order_codes.put(c, {uid: fields.pop('order')}, source=source)
            more = {k: fields.pop(k) for k in more_notes.FIELDS if k in fields}
            if more:
                more_notes.put(c, {uid: more}, source=source)
            if fields:
                reports.update(c, uid, version, fields, source, allowed=allowed)
        if data.get('path'):
            originals.keep(c, home, data['path'], 'List of comments and final remarks', name=data['name'])
    return dict(lines=len(changes), rows=count['rows'], missing=count['missing'], problems=count['problems'])
