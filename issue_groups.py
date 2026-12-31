"""Issue groups: lines and documents that belong to one matter, in one subnominal or across several, followed together until they are cleared.

A group is a list beside the pools. Nothing depends on it: no amount, no match, no entry and no month, and a line can be in any number of groups.
What is linked is a line, or a document:

  a line       is followed wherever it goes. Split, or broken up into its documents, its parts stand for it; cleared, it stays with the
               reconciliation that cleared it, also when that was packed into files (closed.py) or put in the archive.
  a document   stands for all its lines, with and without the airline code, in one subnominal or in all, cleared or open, and for those that come
               later.

From the lines come the figures of a group: what is open, its age, and its movement from month to month. A line comes in with its accounting month
and goes out in the month it was offset. Comments and what was done are in issue_note, files in attachments.py.
"""
import json
import re
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import attachments
import closed
import engine as e
import offsets
import pool
import report_style
import reports
import sides
import years

STATES = {'open': 'Open', 'closed': 'Closed'}
LIVE = ('open', 'pending', 'offset')
MOST = 5_000       # lines and documents that are linked in one go
LISTED = 200       # groups on one page
MONTHS = 36        # shown one by one; what came before is the opening
SAY, ABOUT, TITLE = 4000, 4000, 160
LINE_HEAD = ('Subnominal', 'Period', 'Document', 'Invoice', 'OF DOC', 'Branch', 'Sale / Refund', 'Currency', 'Accounted AED', 'State', 'Cleared on', 'Reconciliation', 'Age', 'Final remarks', 'Comment', 'Line ID', 'Linked by')
MOVE_HEAD = ('Month', 'Opening AED', 'New AED', 'Cleared AED', 'Closing AED', 'New lines', 'Cleared lines', 'Open lines')
CASE_HEAD = ('Reconciliation', 'Subnominal', 'Offset on', 'Matched by', 'Lines of this group', 'AED of this group', 'Lines in the case', 'Difference AED')
LIST_HEAD = ('Group', 'Title', 'State', 'Owner', 'Subnominals', 'Open lines', 'Open AED', 'Cleared lines', 'Cleared AED', 'Oldest month', 'Comments', 'Files', 'Last activity (UTC)', 'Opened on', 'Opened by')
NAME = 'Issue group'  # the column in the Exception Pool and its download


def prepare(c):
    c.execute("""CREATE TABLE IF NOT EXISTS issue_group(id INTEGER PRIMARY KEY,title TEXT NOT NULL,about TEXT NOT NULL DEFAULT '',state TEXT NOT NULL DEFAULT 'open',owner TEXT NOT NULL DEFAULT '',
        actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,closed_by TEXT,closed_at TEXT)""")
    # kind: line, with its Line ID as the key and its subnominal, or doc, with the number as offsets.ten() writes it and '' for every subnominal
    c.execute("CREATE TABLE IF NOT EXISTS issue_link(issue INTEGER NOT NULL,kind TEXT NOT NULL,key TEXT NOT NULL,sub TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(issue,kind,key,sub)) WITHOUT ROWID")
    c.execute('CREATE INDEX IF NOT EXISTS issue_link_key ON issue_link(kind,key)')
    c.execute("CREATE TABLE IF NOT EXISTS issue_note(id INTEGER PRIMARY KEY,issue INTEGER NOT NULL,kind TEXT NOT NULL,text TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,gone_by TEXT,gone_at TEXT)")
    c.execute('CREATE INDEX IF NOT EXISTS issue_note_of ON issue_note(issue)')


def name(n):
    return f'IG{int(n):04d}'


def _number(text):
    m = re.fullmatch(r'(?:IG)?0*([1-9][0-9]{0,8})', str(text or '').strip().upper())
    return int(m[1]) if m else 0


def find(c, ident):
    r = c.execute('SELECT * FROM issue_group WHERE id=?', (_number(ident),)).fetchone()
    if not r:
        raise ValueError('This issue group does not exist.')
    return r


def log(c, n, text, actor, kind='done'):
    """kind: say for a comment, done for what was done."""
    return c.execute('INSERT INTO issue_note(issue,kind,text,actor) VALUES(?,?,?,?)', (n, kind, text, actor)).lastrowid


def _text(value, what, most, least=0):
    value = str(value or '').replace('\r\n', '\n').strip()
    value = '\n'.join(' '.join(x.split()) if what == 'Title' else x.rstrip() for x in value.split('\n'))
    if what == 'Title':
        value = ' '.join(value.split())
    if not least <= len(value) <= most or any(ord(ch) < 32 and ch not in '\n\t' for ch in value):
        raise ValueError(f'{what}: enter {"at least one character and " if least else ""}at most {most:,} characters.')
    return value


# ---- the lines of groups -----------------------------------------------------------------------------

_COLS = 'id,line_uid,sub,period,branch,doc,inv,ofdoc,ccy,fc,aed,state,tag,gl_date,comment,remarks,reco_group,parent'


def _rows(c, where, args):
    return [dict(r) for r in c.execute(f'SELECT {_COLS} FROM item WHERE {where}', args)]


def _found(c, x, links):
    """{link: [lines it stands for]} for links (kind, key, sub): open, waiting and cleared ones. x: closed.Closed of the same connection, None
    when only what is in the database matters: every open line is."""
    uids, docs = {k[1] for k in links if k[0] == 'line'}, {k[1] for k in links if k[0] == 'doc'}
    if x and x.any and (uids or docs):
        x.find(*([closed.SPEC.among('line_uid', uids)] if uids else []), *(x.lines.ways(('doc',), sorted(docs)) if docs else []))
    out = {k: [] for k in links}
    # Lines, and in place of one that was split or broken up its parts, as deep as they go.
    if uids:
        at = {r['line_uid']: [r] for r in _rows(c, 'line_uid IN (SELECT value FROM json_each(?))', (json.dumps(sorted(uids)),))}
        while gone := {r['id']: uid for uid, rows in at.items() for r in rows if r['state'] == 'superseded'}:
            for uid in set(gone.values()):
                at[uid] = [r for r in at[uid] if r['state'] != 'superseded']
            for r in _rows(c, 'parent IN (SELECT value FROM json_each(?))', (json.dumps(sorted(gone)),)):
                at[gone[r['parent']]].append(r)
        for k in links:
            if k[0] == 'line':
                out[k] = [r for r in at.get(k[1], ()) if r['state'] in LIVE]
    if docs:
        by, given = defaultdict(list), json.dumps(sorted(docs))
        for r in (*_rows(c, 'doc IN (SELECT value FROM json_each(?))', (given,)), *_rows(c, 'substr(doc,-10) IN (SELECT value FROM json_each(?)) AND length(doc)>=13', (given,))):
            if r['state'] in LIVE:
                by[offsets.ten(r['doc'])].append(r)
        for k in links:
            if k[0] == 'doc':
                out[k] = [r for r in {r['id']: r for r in by.get(k[1], ())}.values() if k[2] in ('', r['sub'])]
    return out


def _members(c, x, ids, counts=None):
    """{group: {line: (its row, how it is linked)}}. A line that is linked by itself and by its document counts once, as a line.
    counts: takes how many lines each link stands for now."""
    links = defaultdict(list)
    for r in c.execute(f"SELECT issue,kind,key,sub FROM issue_link WHERE issue IN ({','.join(map(str, map(int, ids))) or 'NULL'})"):
        links[r['kind'], r['key'], r['sub'] if r['kind'] == 'doc' else ''].append(r['issue'])
    out = {n: {} for n in ids}
    for k, rows in sorted(_found(c, x, list(links)).items(), key=lambda kv: kv[0][0] == 'line'):  # lines last, so that they stay
        if counts is not None:
            counts[k] = len(rows)
        for r in rows:
            for n in links[k]:
                out[n][r['id']] = (r, 'Line' if k[0] == 'line' and r['line_uid'] == k[1] else f'Part of {k[1]}' if k[0] == 'line' else f'Document {k[1]}')
    return out


def _cleared(c, x, rows):
    """{reco_group: dict(code, day, how, doc, residual, lines)} of the cases that cleared these lines."""
    ids = sorted({r['reco_group'] for r in rows if r['state'] == 'offset' and r['reco_group']})
    read = lambda: {r['id']: dict(r) for r in c.execute("""SELECT g.id,g.day,g.doc,g.residual,g.reason,m.code,n.n FROM offset_group g LEFT JOIN offset_batch_member m ON m.child=g.id LEFT JOIN offset_group_number n ON n.child=g.id
                                               WHERE g.id IN (SELECT value FROM json_each(?))""", (json.dumps(ids),))} if ids else {}
    out = read()
    if x.any and out:
        x.groups(*{(g['code'], g['n']) for g in out.values() if g['code'] and g['n']})  # whole cases, for the number of their lines
    counts = dict(c.execute('SELECT reco_group,count(*) FROM item WHERE reco_group IN (SELECT value FROM json_each(?)) AND state=\'offset\' GROUP BY reco_group', (json.dumps(ids),)).fetchall()) if ids else {}
    for k, g in out.items():
        g.update(case=f"{g['code']}/G{g['n']:03}" if g['code'] and g['n'] else k, lines=counts.get(k, 0), how=g['doc'] if g['doc'] == 'Manual selection' else 'Document ' + (g['doc'] or ''))
    return out


def _aed(r):
    return Decimal(r['aed'])


def _two(v):
    return f'{v:.2f}'


def _sum(rows):
    return _two(sum((_aed(r) for r in rows), e.ZERO))


def _movement(rows, cases, today):
    """Rows of MOVE_HEAD for each month, the latest MONTHS of them."""
    now = today.strftime('%Y-%m')
    new, gone = defaultdict(list), defaultdict(list)
    for r in rows:
        came = r['period'] or now
        new[came].append(r)
        if r['state'] == 'offset':
            left = (cases.get(r['reco_group']) or {}).get('day', '')[:7] or came
            gone[max(left, came)].append(r)
    if not new:
        return []
    out, open_, n, m = [], e.ZERO, 0, min(new)
    last = max(now, *new, *gone) if gone else max(now, *new)
    while m <= last:
        a, b = new.get(m, ()), gone.get(m, ())
        up, down = sum(map(_aed, a), e.ZERO), sum(map(_aed, b), e.ZERO)
        n += len(a) - len(b)
        out.append([m, _two(open_), _two(up), _two(-down), _two(open_ + up - down), len(a), len(b), n])
        open_ += up - down
        m = pool.next_month(m)
    return out[-MONTHS:]


def _ages(rows, today):
    """dict(ages, rows): what is open by subnominal and age, [subnominal, [lines, AED] for each age, lines, AED], and all of it last."""
    labels = list(reports.age_labels(True))
    by = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r['state'] != 'offset':
            by[r['sub']][reports.bucket(r['gl_date'], r['period'], today, True)[0]].append(r)
    shown = [a for n, a in enumerate(labels) if n < 6 or any(a in x for x in by.values())]
    line = lambda name, of: [name, [[len(of(a)), _sum(of(a))] for a in shown], sum(len(of(a)) for a in shown), _sum([r for a in shown for r in of(a)])]
    out = [line(s, lambda a, x=x: x.get(a, ())) for s, x in sorted(by.items())]
    if len(out) > 1:
        out.append(line('All', lambda a: [r for x in by.values() for r in x.get(a, ())]))
    return dict(ages=shown, rows=out)


def _figures(rows):
    live, done = [r for r in rows if r['state'] != 'offset'], [r for r in rows if r['state'] == 'offset']
    return dict(lines=len(rows), open=len(live), open_aed=_sum(live), waiting=sum(r['state'] == 'pending' for r in live), cleared=len(done), cleared_aed=_sum(done), documents=len({offsets.ten(r['doc']) for r in rows if r['doc']}),
                subs=sorted({r['sub'] for r in rows}), oldest=min((r['period'] for r in live if r['period']), default=''))


# ---- the list of groups ------------------------------------------------------------------------------

def _wanted(c, q):
    """(condition, arguments) of the groups a list shows. find: a group, words of the title or description, a document or a Line ID."""
    where, args, state, text = ['1=1'], [], str(q.get('state') or 'open'), ' '.join(str(q.get('find') or '').split())
    if state not in (*STATES, 'all'):
        raise ValueError('Choose open, closed or all groups.')
    if state != 'all':
        where.append('g.state=?')
        args.append(state)
    if q.get('mine') == '1':
        where.append('(g.owner=? OR g.actor=?)')
        args += [q.get('me', '')] * 2
    if text:
        if len(text) > 200:
            raise ValueError('The search is too long.')
        up = attachments.ancestors(c, [text.upper()]).get(text.upper(), []) if re.fullmatch('L[0-9A-Z]{9}', text.upper()) else []
        doc = c.execute('SELECT doc FROM main.item WHERE line_uid=?', (text.upper(),)).fetchone()
        keys = json.dumps([text.upper(), text, offsets.ten(text), *up, *([offsets.ten(doc[0])] if doc and doc[0] else [])])
        # A document is also that of the lines that are linked by themselves.
        where.append("""(g.id=? OR instr(lower(g.title),lower(?))>0 OR instr(lower(g.about),lower(?))>0 OR EXISTS(SELECT 1 FROM issue_link l WHERE l.issue=g.id AND (l.key IN (SELECT value FROM json_each(?))
            OR l.kind='line' AND EXISTS(SELECT 1 FROM main.item i WHERE i.line_uid=l.key AND i.doc<>'' AND (i.doc=? OR substr(i.doc,-10)=?)))))""")
        args += [_number(text), text, text, keys, text, offsets.ten(text)]
    return ' AND '.join(where), args


def _summaries(home, c, x, groups):
    """[(row of LIST_HEAD, figures)] for these groups."""
    ids = [g['id'] for g in groups]
    some = ','.join(map(str, ids)) or 'NULL'
    said = dict(c.execute(f"SELECT issue,count(*) FROM issue_note WHERE kind='say' AND gone_at IS NULL AND issue IN ({some}) GROUP BY issue").fetchall())
    last = dict(c.execute(f'SELECT issue,max(at) FROM issue_note WHERE issue IN ({some}) GROUP BY issue').fetchall())
    files = dict(c.execute(f"SELECT CAST(key AS INTEGER),count(*) FROM attachment WHERE kind='group' AND gone_at IS NULL AND CAST(key AS INTEGER) IN ({some}) GROUP BY key").fetchall())
    members, out = _members(c, x, ids), []
    for g in groups:
        f = _figures([r for r, _ in members[g['id']].values()])
        out.append(([name(g['id']), g['title'], STATES[g['state']], g['owner'], ', '.join(f['subs']), f['open'], f['open_aed'], f['cleared'], f['cleared_aed'], f['oldest'], said.get(g['id'], 0), files.get(g['id'], 0),
                     str(last.get(g['id']) or g['at'])[:16], str(g['at'])[:10], g['actor']], f))
    return out


def listing(home, q):
    size, page = LISTED, max(0, int(q.get('page') or 0))
    with sides.whole(), closing(offsets.connect(home)) as c, closed.Closed(home, c, archives=True) as x, c:
        c.execute('BEGIN')
        where, args = _wanted(c, q)
        total = c.execute(f'SELECT count(*) FROM issue_group g WHERE {where}', args).fetchone()[0]
        page = min(page, max(0, (total - 1) // size))
        groups = c.execute(f'SELECT g.* FROM issue_group g WHERE {where} ORDER BY g.id DESC LIMIT ? OFFSET ?', (*args, size, page * size)).fetchall()
        rows = _summaries(home, c, x, groups)
        counts = dict(c.execute('SELECT state,count(*) FROM issue_group GROUP BY state').fetchall())
    return dict(headers=LIST_HEAD, rows=[r for r, _ in rows], total=total, page=page, size=size, counts={k: counts.get(k, 0) for k in STATES}, open_lines=sum(f['open'] for _, f in rows), open_aed=_two(sum((Decimal(f['open_aed']) for _, f in rows), e.ZERO)))


# ---- one group ---------------------------------------------------------------------------------------

SHOWS = {'all': 'All lines', 'open': 'Open', 'cleared': 'Cleared'}


def _line(r, how, cases, today):
    g = cases.get(r['reco_group']) if r['state'] == 'offset' else None
    return [r['sub'], r['period'], r['doc'] or '', r['inv'] or '', r['ofdoc'] or '', r['branch'], r['tag'], r['ccy'], r['aed'], {'open': 'Open', 'pending': 'Waits for its documents', 'offset': 'Cleared'}[r['state']], g['day'] if g else '', g['case'] if g else '',
            '' if r['state'] == 'offset' else reports.bucket(r['gl_date'], r['period'], today, True)[0], r['remarks'], r['comment'], r['line_uid'], how]


def _read(c, x, ids, counts=None):
    """({group: its rows with how they are linked, in their order}, cases, day)."""
    order = lambda rh: (rh[0]['state'] == 'offset', rh[0]['sub'], rh[0]['period'] or '', rh[0]['id'])
    here = {n: sorted(of.values(), key=order) for n, of in _members(c, x, ids, counts).items()}
    return here, _cleared(c, x, [r for of in here.values() for r, _ in of]), years.as_at(c)


def _case_rows(rows, cases):
    by = defaultdict(list)
    for r in rows:
        if r['state'] == 'offset' and r['reco_group'] in cases:
            by[r['reco_group']].append(r)
    return [[g['case'], mine[0]['sub'], g['day'], g['how'], len(mine), _sum(mine), g['lines'], g['residual']] for k, mine in by.items() for g in [cases[k]]]


def detail(home, q):
    """Everything about a group. show, page, size: which of its lines."""
    show, size, page = str(q.get('show') or 'all'), min(500, max(10, int(q.get('size') or 25))), max(0, int(q.get('page') or 0))
    if show not in SHOWS:
        raise ValueError('Choose all, open or cleared lines.')
    with sides.whole(), closing(offsets.connect(home)) as c, closed.Closed(home, c, archives=True) as x, c:
        c.execute('BEGIN')
        g = find(c, q.get('id'))
        counts = {}
        here, cases, today = _read(c, x, [g['id']], counts)
        here = here[g['id']]
        rows = [r for r, _ in here]
        some = [(r, how) for r, how in here if show == 'all' or (r['state'] == 'offset') == (show == 'cleared')]
        page = min(page, max(0, (len(some) - 1) // size))
        on_page = some[page * size:(page + 1) * size]
        links = c.execute('SELECT kind,key,sub,actor,at FROM issue_link WHERE issue=? ORDER BY kind,key,sub', (g['id'],)).fetchall()
        clips = attachments.counts(c, [(r['line_uid'], r['doc']) for r, _ in on_page])
        import issue_work
        return dict(id=name(g['id']), lock=issue_work.state(c, g['id']), locks=[[k, v] for k, v in issue_work.LOCKS.items()], title=g['title'], about=g['about'], state=g['state'], owner=g['owner'], by=g['actor'], at=str(g['at'])[:16], closed_by=g['closed_by'] or '', closed_at=str(g['closed_at'] or '')[:16], **_figures(rows), credit=sorted({r['sub'] for r in rows} & sides.credits(c).keys()),
                    headers=LINE_HEAD, rows=[_line(r, how, cases, today) for r, how in on_page], clips=clips, total=len(some), page=page, size=size, show=show,
                    move_headers=MOVE_HEAD, movement=_movement(rows, cases, today), ages=_ages(rows, today), case_headers=CASE_HEAD, cases=_case_rows(rows, cases)[:500],
                    links=[[r['kind'], r['key'], r['sub'], r['actor'], str(r['at'])[:16], counts.get((r['kind'], r['key'], r['sub'] if r['kind'] == 'doc' else ''), 0)] for r in links],
                    notes=[dict(id=r['id'], kind=r['kind'], text=r['text'], by=r['actor'], at=str(r['at'])[:16]) for r in c.execute('SELECT * FROM issue_note WHERE issue=? AND gone_at IS NULL ORDER BY id DESC LIMIT 500', (g['id'],))],
                    files=attachments.of(home, c, 'group', g['id']), line_files=attachments.of_lines(c, [(r['line_uid'], r['doc']) for r in rows]))


def lines_of(c, ident, sub):
    """The IDs of the open lines of a group in one subnominal, for the list of Manual Reco."""
    n = find(c, ident)['id']
    return sorted(i for i, (r, _) in _members(c, None, [n])[n].items() if r['state'] != 'offset' and r['sub'] == sub)


# ---- opening, changing, closing ----------------------------------------------------------------------

def save(home, q, actor):
    """Open a group, or change its title, description and owner."""
    title, about, owner = _text(q.get('title'), 'Title', TITLE, 1), _text(q.get('about'), 'Description', ABOUT), ' '.join(str(q.get('owner') or '').split())[:120]
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if q.get('id'):
            g = find(c, q['id'])
            changed = [what for what, a, b in (('title', g['title'], title), ('description', g['about'], about), ('owner', g['owner'], owner)) if a != b]
            c.execute('UPDATE issue_group SET title=?,about=?,owner=? WHERE id=?', (title, about, owner, g['id']))
            if changed:
                log(c, g['id'], f'Changed the {" and the ".join(changed)}', actor)
            return dict(id=name(g['id']), title=title)
        n = c.execute('INSERT INTO issue_group(title,about,owner,actor) VALUES(?,?,?,?)', (title, about, owner or actor, actor)).lastrowid
        log(c, n, 'Opened the group', actor)
    return dict(id=name(n), title=title)


def close(home, ident, state, text, actor):
    """Close a group, or open it again. Its lines and figures stay as they are, and go on."""
    if state not in STATES:
        raise ValueError('Choose open or closed.')
    text = _text(text, 'Comment', SAY)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        g = find(c, ident)
        if g['state'] == state:
            raise ValueError(f'{name(g["id"])} is {state} already.')
        c.execute('UPDATE issue_group SET state=?,closed_by=?,closed_at=CASE WHEN ? THEN CURRENT_TIMESTAMP END WHERE id=?', (state, actor if state == 'closed' else None, state == 'closed', g['id']))
        log(c, g['id'], ('Closed the group' if state == 'closed' else 'Opened the group again') + (f': {text}' if text else ''), actor)
    return dict(id=name(g['id']), state=state)


def say(home, ident, text, actor):
    text = _text(text, 'Comment', SAY, 1)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        note = log(c, find(c, ident)['id'], text, actor, 'say')
    return dict(id=ident, note=note)


def unsay(home, note, actor, admin=False):
    """Take a comment back: who wrote it, or an administrator."""
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = c.execute("SELECT * FROM issue_note WHERE id=? AND kind='say' AND gone_at IS NULL", (int(note) if str(note).isdigit() else -1,)).fetchone()
        if not r:
            raise ValueError('This comment is not there any more.')
        if r['actor'] != actor and not admin:
            raise ValueError('Only the person who wrote a comment, or an administrator, can take it back.')
        c.execute('UPDATE issue_note SET gone_by=?,gone_at=CURRENT_TIMESTAMP WHERE id=?', (actor, r['id']))
    return dict(id=name(r['issue']), note=r['id'])


# ---- linking -----------------------------------------------------------------------------------------

def _asked(home, c, x, q):
    """({(kind, key, sub)}, [what was not found]) of what somebody ticked or typed. whole: documents in place of lines; sub: of one subnominal only."""
    uids = q.get('uids') or []
    uids = [str(u).strip().upper() for u in (uids.split(',') if isinstance(uids, str) else uids) if str(u).strip()]
    typed = [t for t in (' '.join(t.split()) for t in re.split(r'[\n\t,;]+', str(q.get('text') or ''))) if t]
    whole, only = q.get('whole') == '1', e.normalize_sub(q['sub']) if str(q.get('sub') or '').strip() else ''
    if len(uids) + len(typed) > MOST:
        raise ValueError(f'At most {MOST:,} lines and documents are linked in one go.')
    ids = list(dict.fromkeys(uids + [t.upper() for t in typed if re.fullmatch('L[0-9A-Z]{9}', t.upper())]))
    if x.any and ids:
        x.ids(ids)
    lines = {r['line_uid']: r for r in _rows(c, 'line_uid IN (SELECT value FROM json_each(?))', (json.dumps(ids),))} if ids else {}
    out, lost = {}, []
    for u in ids:
        r = lines.get(u)
        if not r:
            if u not in map(str.upper, typed):
                lost.append(u)
            continue
        out[('doc', offsets.ten(r['doc']), only) if whole and r['doc'] else ('line', u, r['sub'])] = 1
    typed, cases = [t for t in typed if t.upper() not in lines], {}
    codes = {}  # a reconciliation, or one group of it: every line it cleared
    for t in typed:
        if (m := re.fullmatch(r'([0-9A-Z]{4,20})(?:/G0*([0-9]+))?', t.upper())) and c.execute('SELECT 1 FROM main.offset_batch WHERE id=?', (m[1],)).fetchone():
            codes[t] = m[1], int(m[2]) if m[2] else None
    if x.any and codes:
        x.groups(*set(codes.values()))
    for t, (code, n) in codes.items():
        cases[t] = _rows(c, """state='offset' AND reco_group IN (SELECT m.child FROM offset_batch_member m LEFT JOIN offset_group_number n ON n.child=m.child WHERE m.code=? AND (? IS NULL OR n.n=?))""", (code, n, n))
    for rows in cases.values():
        for r in rows:
            if only in ('', r['sub']):
                out['line', r['line_uid'], r['sub']] = 1
    if len(out) > MOST:
        raise ValueError(f'At most {MOST:,} lines and documents are linked in one go.')
    docs = {t: offsets.ten(t) for t in typed if not cases.get(t)}
    found = _found(c, x, [('doc', d, only) for d in set(docs.values())])
    for t, d in docs.items():
        if found['doc', d, only]:
            out['doc', d, only] = 1
            continue
        # An invoice or a reference of OF names lines that have no document.
        rows = [r for r in _rows(c, "(inv=? OR ofdoc=?) AND inv||ofdoc<>''", (t.upper(), t)) if r['state'] in LIVE and only in ('', r['sub'])]
        for r in rows:
            out['line', r['line_uid'], r['sub']] = 1
        if not rows:
            lost.append(t)
    return out, lost


def add(home, ident, q, actor):
    """Link lines and documents: ticked ones (uids) and typed ones (text), whole documents with whole."""
    with sides.whole(), closing(offsets.connect(home)) as c, closed.Closed(home, c, archives=True) as x, c:
        c.execute('BEGIN IMMEDIATE')
        g = find(c, ident)
        wanted, lost = _asked(home, c, x, q)
        have = {tuple(r) for r in c.execute('SELECT kind,key,sub FROM issue_link WHERE issue=?', (g['id'],))}
        new = [k for k in wanted if k not in have and not (k[0] == 'doc' and ('doc', k[1], '') in have)]
        if not wanted:
            raise ValueError('None of these was found among the open and cleared lines: ' + ', '.join(lost[:5]) + (' …' if len(lost) > 5 else '') if lost else 'Tick lines, or enter documents or Line IDs.')
        c.executemany('INSERT INTO issue_link(issue,kind,key,sub,actor) VALUES(?,?,?,?,?)', ((g['id'], *k, actor) for k in new))
        lines, docs = sum(k[0] == 'line' for k in new), sum(k[0] == 'doc' for k in new)
        said = ' and '.join(f'{n:,} {what}{"" if n == 1 else "s"}' for n, what in ((docs, 'document'), (lines, 'line')) if n)
        if new:
            log(c, g['id'], f'Added {said}' + (f': {", ".join(k[1] for k in new[:5])}' + (' …' if len(new) > 5 else '')), actor)
    return dict(id=name(g['id']), title=g['title'], added=len(new), lines=lines, docs=docs, already=len(wanted) - len(new), lost=lost[:50], lost_count=len(lost), said=said)


def drop(home, ident, links, actor):
    """Take links out. links: [[kind, key, subnominal]] as detail() gives them, or [line, Line ID] of a line of the group."""
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        g, gone, held = find(c, ident), [], []
        for k in links:
            kind, key, *sub = [str(v) for v in k]
            if sub:
                n = c.execute('DELETE FROM issue_link WHERE issue=? AND kind=? AND key=? AND sub=?', (g['id'], kind, key, sub[0])).rowcount
            else:  # a line on the screen: linked by itself, or as a part of the line that is
                n = c.execute("DELETE FROM issue_link WHERE issue=? AND kind='line' AND key=?", (g['id'], key)).rowcount
            (gone if n else held).append(key)
        if not gone:
            raise ValueError('These lines are in the group through their document or the line they were split from. Take that out under Linked.' if held else 'Tick what is to be taken out.')
        log(c, g['id'], f'Took out {", ".join(gone[:5])}' + (f' and {len(gone) - 5} more' if len(gone) > 5 else ''), actor)
    return dict(id=name(g['id']), gone=len(gone), held=held)


def rejoin(c, parent, parts):
    """A split is undone: what was linked to a part is linked to the whole line again."""
    for p in parts:
        c.execute("INSERT OR IGNORE INTO issue_link(issue,kind,key,sub,actor,at) SELECT issue,kind,?,sub,actor,at FROM issue_link WHERE kind='line' AND key=?", (parent, p))
        c.execute("DELETE FROM issue_link WHERE kind='line' AND key=?", (p,))


# ---- what other screens say --------------------------------------------------------------------------

def marks(c, rows, every=False):
    """For lines given as (Line ID, subnominal, document) the groups each is in: [[id, title], ...]. every: closed groups as well. None while there is no group."""
    if not rows or not c.execute('SELECT 1 FROM issue_link LIMIT 1').fetchone():
        return None
    above = attachments.ancestors(c, [r[0] for r in rows])
    uids = {u for uid, *_ in rows for u in (uid, *above.get(uid, ()))}
    docs = {offsets.ten(d) for *_, d in rows if d}
    lines, doc = defaultdict(dict), defaultdict(list)
    sql = "SELECT l.key,l.sub,g.id,g.title,g.state FROM issue_link l JOIN issue_group g ON g.id=l.issue WHERE l.kind=? AND l.key IN (SELECT value FROM json_each(?))" + ('' if every else " AND g.state='open'")
    for r in c.execute(sql, ('line', json.dumps(sorted(uids)))):
        lines[r['key']][r['id']] = (r['title'], r['state'])
    for r in c.execute(sql, ('doc', json.dumps(sorted(docs)))):
        doc[r['key']].append((r['sub'], r['id'], (r['title'], r['state'])))
    out = []
    for uid, sub, d in rows:
        here = {n: t for u in (uid, *above.get(uid, ())) for n, t in lines[u].items()}
        here.update({n: t for s, n, t in doc[offsets.ten(d)] if s in ('', sub)} if d else {})
        out.append([[name(n), t, s] for n, (t, s) in sorted(here.items())])
    return out


def sql(c, line='item.'):
    """SQL: the open groups of a line, as a text for a file. '' while no open line is in one."""
    if not c.execute("SELECT 1 FROM issue_link l JOIN issue_group g ON g.id=l.issue WHERE g.state='open' LIMIT 1").fetchone():
        return ''
    ids = [r[0] for r in c.execute("SELECT id FROM issue_group WHERE state='open'")]
    by = defaultdict(set)
    for n, here in _members(c, None, ids).items():
        for r, _ in here.values():
            if r['state'] != 'offset':
                by[r['line_uid']].add(n)
    if not by:
        return ''
    c.execute('CREATE TEMP TABLE IF NOT EXISTS in_issue(line_uid TEXT PRIMARY KEY,said TEXT NOT NULL) WITHOUT ROWID')
    c.execute('DELETE FROM temp.in_issue')
    c.executemany('INSERT INTO temp.in_issue VALUES(?,?)', ((u, ', '.join(name(n) for n in sorted(ns))) for u, ns in by.items()))
    return f"coalesce((SELECT said FROM temp.in_issue WHERE line_uid={line}line_uid),'')"


def about(home, q):
    """What Document 360 and the page of a line say: the groups and files of a document, or of a line with its document."""
    uid, doc = str(q.get('uid') or '').strip().upper(), ' '.join(str(q.get('doc') or '').split())
    with sides.whole(), closing(offsets.connect(home)) as c, closed.Closed(home, c, archives=True) as x, c:
        c.execute('BEGIN')
        if uid:
            files = attachments.of(home, c, 'line', uid)
            r = c.execute('SELECT line_uid,sub,doc FROM item WHERE line_uid=?', (uid,)).fetchone()
            rows = [tuple(r)] if r else []
        else:
            if not doc:
                raise ValueError('Enter a document.')
            files = attachments.of(home, c, 'doc', doc)
            rows = [(r['line_uid'], r['sub'], r['doc']) for r in _found(c, x, [('doc', offsets.ten(doc), '')])['doc', offsets.ten(doc), '']]
            on = json.dumps(sorted({u for u, _, _ in rows} | {u for up in attachments.ancestors(c, [r[0] for r in rows]).values() for u in up}))
            files += [attachments._shown(r, f'Line {r["key"]} in {r["sub"]}') for r in c.execute("SELECT * FROM attachment WHERE kind='line' AND gone_at IS NULL AND key IN (SELECT value FROM json_each(?)) ORDER BY id", (on,))]
        found = marks(c, rows or [('', '', doc)], True) or []
    return dict(uid=uid, doc=offsets.ten(doc) if doc else offsets.ten(rows[0][2]) if rows and rows[0][2] else '', groups=[list(g) for g in {tuple(g): 1 for here in found for g in here}], files=files)


def names(home):
    """The open groups, for a choice: [[id, title]], the latest first."""
    with closing(pool.db(home)) as c:
        return [[name(r[0]), r[1]] for r in c.execute("SELECT id,title FROM issue_group WHERE state='open' ORDER BY id DESC LIMIT 1000")]


# ---- Excel -------------------------------------------------------------------------------------------

def export(home, q, dest, say=lambda text: None):
    """One group with everything about it, or all groups of the list with their lines."""
    import people
    money = lambda v: Decimal(v)
    with sides.whole(), closing(offsets.connect(home)) as c, closed.Closed(home, c, archives=True) as x, c:
        c.execute('BEGIN')
        if q.get('id'):
            groups = [find(c, q['id'])]
        else:
            where, args = _wanted(c, q)
            groups = c.execute(f'SELECT g.* FROM issue_group g WHERE {where} ORDER BY g.id', args).fetchall()
        if not groups:
            raise ValueError('There is no group to save.')
        one = groups[0] if q.get('id') else None
        rows = _summaries(home, c, x, groups)
        facts = [('Group', f'{name(one["id"])} {one["title"]}'), ('State', STATES[one['state']])] if one else [('Groups', len(groups)), ('State', {'all': 'Open and closed'}.get(str(q.get('state') or 'open')) or STATES[str(q.get('state') or 'open')])]
        with report_style.Book(dest, 'Issue group' if one else 'Issue groups', facts) as b:
            b.sheet('Groups', (*LIST_HEAD, 'Description'), [[*r[:3], people.show(r[3]), r[4], r[5], money(r[6]), r[7], money(r[8]), *r[9:14], people.show(r[14]), g['about']] for (r, _), g in zip(rows, groups)])
            say(f'Reading the lines of {len(groups):,} group{"" if len(groups) == 1 else "s"}')
            of, cases, today = _read(c, x, [g['id'] for g in groups])
            read = [(g, of[g['id']], cases, today) for g in groups]
            own = lambda head: head if one else ('Group', *head)
            put = lambda g, row: row if one else [name(g['id']), *row]
            at = LINE_HEAD.index('Accounted AED')
            b.sheet('Lines', own(LINE_HEAD), (put(g, [money(v) if i == at else v for i, v in enumerate(_line(r, how, cases, today))]) for g, here, cases, today in read for r, how in here))
            b.sheet('Movement', own(MOVE_HEAD), (put(g, [m[0], *map(money, m[1:5]), *m[5:]]) for g, here, cases, today in read for m in _movement([r for r, _ in here], cases, today)))
            labels = list(reports.age_labels(True))

            def ages():
                for g, here, _, today in read:
                    a = _ages([r for r, _ in here], today)
                    for s, cells, n, v in a['rows']:
                        got = dict(zip(a['ages'], cells))
                        yield put(g, [s, *(money(got[k][1]) if k in got and got[k][0] else None for k in labels), n, money(v)])
            b.sheet('Ageing', own(('Subnominal', *labels, 'Open lines', 'Open AED')), ages())
            b.sheet('Offset cases', own(CASE_HEAD), (put(g, [*r[:5], money(r[5]), r[6], money(r[7])]) for g, here, cases, _ in read for r in _case_rows([r for r, _ in here], cases)))
            some = ','.join(str(g['id']) for g in groups)
            by = {g['id']: g for g in groups}
            b.sheet('Comments', own(('On (UTC)', 'By', 'What', 'Text')), (put(by[r['issue']], [str(r['at'])[:16], people.show(r['actor']), 'Comment' if r['kind'] == 'say' else 'Done', r['text']])
                    for r in c.execute(f'SELECT * FROM issue_note WHERE gone_at IS NULL AND issue IN ({some}) ORDER BY issue,id')), widths={3 + (not one): 90})
            b.sheet('Files', own(('File', 'Attached to', 'About', 'Bytes', 'Attached on (UTC)', 'By')), (put(g, [f['name'], f['about'] or 'The group', f['note'], f['bytes'], f['at'], people.show(f['by'])])
                    for g, here, *_ in read for f in (*attachments.of(home, c, 'group', g['id']), *attachments.of_lines(c, [(r['line_uid'], r['doc']) for r, _ in here]))))
    return Path(dest).name
