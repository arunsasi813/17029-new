"""Tags a subnominal shares about a document with the other subnominals that have it open too.

Somebody who took the entry of a document, or knows what is done about it, tells the others: the tag stands beside the document in their
Exception Pool, in a column of its own, as information. No amount and no match depends on it. A subnominal has one tag for a document;
sharing again takes its place. The final remark, the account with its entry, or a text can be shared.

An entry speaks only to the subnominals that were chosen in it, and only about the documents they receive: that is the Allocation
(allocations.py), not a tag. Who generates it can tick that the others with the same documents are told for information (NOTE).

An administrator can switch it off (switches.py): nothing is shown and nothing can be shared then, and the tags stay.
"""
import hashlib
import json
from contextlib import closing

import accounts
import engine as e
import offsets
import pool
import review
import sides
import switches
import tagging
import workspace

NAME = 'Tag of other subnominals'
SWITCH = 'shared-tags'
WHAT = {'remark': 'The final remark of the lines', 'account': 'The account and the entry of the lines', 'text': 'A text of your own'}
MOST = 20_000   # documents shared in one go
SHOW = 200
LONGEST = 300
NOTE = ' (for information)'  # ends the tag of an entry that is told to subnominals it does not go to
LOOK_HEAD = ('Document', 'Subnominal', 'Tag', 'Open in')
HEADS = {'in': ('Document', 'From', 'Tag', 'For', 'Open lines', 'Open AED', 'Shared on (UTC)', 'By'), 'out': ('Document', 'From', 'Tag', 'Open in', 'Entry', 'Shared on (UTC)', 'By')}
KEY = offsets.TEN
OPEN = "state IN ('open','pending')"
key = offsets.ten


def prepare(c):
    # doc: the document as KEY writes it; id: a later one is newer, for shared_tag_seen
    c.execute("CREATE TABLE IF NOT EXISTS shared_tag(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,doc TEXT NOT NULL,tag TEXT NOT NULL,entry TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(sub,doc))")
    c.execute('CREATE INDEX IF NOT EXISTS shared_tag_doc ON shared_tag(doc)')
    c.execute('CREATE TABLE IF NOT EXISTS shared_tag_seen(sub TEXT PRIMARY KEY,upto INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID')


def _on(c):
    if not switches.on(c, SWITCH):
        raise ValueError('Sharing tags is switched off. An administrator can switch it on under Accounts & final remarks > Options.')


def text(value):
    value = ' '.join(str(value or '').split())
    if not 1 <= len(value) <= LONGEST or accounts.CONTROL.search(value):
        raise ValueError(f'Tag: use 1 to {LONGEST} characters of plain text.')
    return value


# ---- what others shared ------------------------------------------------------------------------------

def _receivers(c, entries):
    """{(entry, subnominal, document)} these entries take an amount to."""
    return {(r[0], r[1], key(r[2])) for r in c.execute('SELECT entry,sub,doc FROM entry_transfer WHERE entry IN (SELECT value FROM json_each(?))', (json.dumps(sorted(entries)),))} if entries else set()


def _meant(entry, tag, doc, sub, receivers):
    """Whether a tag is for a subnominal. Versions before 2027.1.3 told every subnominal with the document that an entry was taken, also those
    it does not go to: such a tag is only for those it goes to. One for information is for the others."""
    return not entry or ((entry, sub, doc) in receivers) != tag.endswith(NOTE)


def beside(c, rows):
    """For pool lines, given as (subnominal, document), what other subnominals shared about each: 'M164: Entry taken'. '' where there is none."""
    docs = {key(doc) for _, doc in rows if doc}
    if not docs or not switches.on(c, SWITCH):
        return [''] * len(rows)
    found = {}
    for sub, doc, tag, entry in c.execute('SELECT sub,doc,tag,entry FROM shared_tag WHERE doc IN (SELECT value FROM json_each(?)) ORDER BY length(sub),sub', (json.dumps(sorted(docs)),)):
        found.setdefault(doc, []).append((sub, tag, entry))
    to = _receivers(c, {x[2] for some in found.values() for x in some if x[2]})
    return ['; '.join(f'{s}: {tag}' for s, tag, entry in found.get(key(doc), ()) if s != sub and _meant(entry, tag, key(doc), sub, to)) if doc else '' for sub, doc in rows]


def sql(c, line='item.'):
    """beside() as an SQL expression for exports, or '' while nothing is shared or it is switched off."""
    if not switches.on(c, SWITCH) or not c.execute('SELECT 1 FROM shared_tag LIMIT 1').fetchone():
        return ''
    known = {}
    for sub, doc, tag, entry in c.execute('SELECT sub,doc,tag,entry FROM shared_tag ORDER BY length(sub),sub'):
        known.setdefault(doc, []).append((sub, tag, entry))
    to = _receivers(c, {x[2] for some in known.values() for x in some if x[2]})
    c.create_function('tag_beside', 2, lambda sub, doc: '; '.join(f'{s}: {tag}' for s, tag, entry in known.get(key(doc), ()) if s != sub and _meant(entry, tag, key(doc), sub, to)) if doc else '')
    return f'tag_beside({line}sub,{line}doc)'


# ---- sharing -----------------------------------------------------------------------------------------

def _elsewhere(c, docs):
    """{document: {subnominal: AED in fils}} of the open lines of these documents in every subnominal."""
    c.execute('DROP TABLE IF EXISTS temp.tag_doc')
    c.execute('CREATE TEMP TABLE tag_doc(doc TEXT PRIMARY KEY) WITHOUT ROWID')
    c.executemany('INSERT OR IGNORE INTO temp.tag_doc VALUES(?)', ((d,) for d in docs))
    out = {}
    for doc, sub, v in c.execute(f"""SELECT doc,sub,sum(v) FROM (SELECT t.doc AS doc,i.sub AS sub,{e.cents('i.aed')} AS v FROM temp.tag_doc t CROSS JOIN main.item i ON i.doc=t.doc WHERE +i.{OPEN}
            UNION ALL SELECT t.doc,i.sub,{e.cents('i.aed')} FROM temp.tag_doc t CROSS JOIN main.item i ON substr(i.doc,-10)=t.doc AND length(i.doc)>=13 WHERE +i.{OPEN} AND {KEY.format('i.doc')}=t.doc) GROUP BY doc,sub"""):
        out.setdefault(doc, {})[sub] = v
    return out


def _chosen(c, q, allowed):
    """The open lines a person chose: Line IDs, or a filter of the Exception Pool as tagging.give() has it."""
    if q.get('filter'):
        given = q['filter'] if isinstance(q['filter'], dict) else json.loads(q['filter'])
        where, args = tagging._fitting(given, c)
        rows = c.execute('SELECT i.sub,i.doc,i.remarks,i.line_uid' + tagging.FROM.replace("AND s.active=1", '') + where.replace(" AND coalesce(a.entry,'')=''", '') + ' ORDER BY i.id LIMIT ?', (*args, 5 * MOST)).fetchall()
    else:
        uids = q.get('uids') or []
        uids = list(dict.fromkeys(str(u).strip().upper() for u in (uids.split(',') if isinstance(uids, str) else uids) if str(u).strip()))
        if not uids or len(uids) > MOST:
            raise ValueError(f'Choose 1 to {MOST:,} lines.')
        rows = c.execute(f"SELECT sub,doc,remarks,line_uid FROM item WHERE line_uid IN (SELECT value FROM json_each(?)) AND {OPEN} ORDER BY id", (json.dumps(uids),)).fetchall()
        if len(rows) != len(uids):
            raise ValueError('Some of the lines are not open any more. Choose them again.')
    if outside := sorted({r['sub'] for r in rows if allowed is not None and r['sub'] not in allowed}):
        raise ValueError(f"{', '.join(outside[:3])} is outside your assigned subnominals.")
    if not rows:
        raise ValueError('No open line fits this choice.')
    return rows


def _wishes(c, q, allowed):
    """({(subnominal, document): tag}, what is left out as {reason: documents}, {document: {subnominal: fils}})."""
    what, own = q.get('what') or 'remark', ''
    if what not in WHAT:
        raise ValueError('Choose what is shared.')
    if what == 'text':
        own = text(q.get('text'))
    rows, wanted, left = _chosen(c, q, allowed), {}, {}
    given = tagging.labels(c, rows[0]['sub'] if len({r['sub'] for r in rows}) == 1 else '') if what == 'account' else {}
    for r in rows:
        if not r['doc']:
            left.setdefault('no document number', set()).add(r['line_uid'])
            continue
        said = own or (' '.join(r['remarks'].split()) if what == 'remark' else ', '.join(filter(None, (given.get(r['line_uid'], ('', ''))[0], (x := given.get(r['line_uid'], ('', ''))[1]) and f'entry {x}'))))
        wanted.setdefault((r['sub'], key(r['doc'])), {})[said] = 1
    found, tags = _elsewhere(c, {doc for _, doc in wanted}), {}
    for (sub, doc), said in wanted.items():
        said = [x for x in said if x]
        if not set(found.get(doc, ())) - {sub}:
            left.setdefault('not open in another subnominal', set()).add((sub, doc))
        elif not said:
            left.setdefault('no final remark to share' if what == 'remark' else 'no account to share', set()).add((sub, doc))
        else:
            tags[sub, doc] = ' | '.join(said)[:LONGEST]
    if len(tags) > MOST:
        raise ValueError(f'At most {MOST:,} documents are shared in one go. Narrow the choice.')
    return tags, {k: len(v) for k, v in left.items()}, found


def _proof(tags):
    return hashlib.sha256(json.dumps(sorted([*k, v] for k, v in tags.items())).encode()).hexdigest()


def look(home, q, allowed=None):
    """What would be shared: nothing is saved."""
    with closing(pool.db(home)) as c:
        c.execute('BEGIN')
        _on(c)
        tags, left, found = _wishes(c, q, allowed)
        have = {(r[0], r[1]): r[2] for r in c.execute('SELECT sub,doc,tag FROM shared_tag')} if tags else {}
        c.rollback()
    told = sorted({s for (sub, doc) in tags for s in found[doc] if s != sub}, key=lambda s: (len(s), s))
    rows = [[doc, sub, tag, ', '.join(f'{s} {e.from_cents(v):,.2f}' for s, v in sorted(found[doc].items()) if s != sub)] for (sub, doc), tag in list(tags.items())[:SHOW]]
    return dict(proof=_proof(tags), documents=len(tags), same=sum(have.get(k) == v for k, v in tags.items()), left=[[k, n] for k, n in left.items()], subs=told, headers=LOOK_HEAD, rows=rows)


def _put(c, tags, actor, entry=''):
    for (sub, doc), tag in tags.items():
        c.execute('DELETE FROM shared_tag WHERE sub=? AND doc=?', (sub, doc))  # a new ID: it is news again
        c.execute('INSERT INTO shared_tag(sub,doc,tag,entry,actor) VALUES(?,?,?,?,?)', (sub, doc, tag, entry, actor))


def share(home, q, actor, allowed=None):
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        _on(c)
        tags, _, found = _wishes(c, q, allowed)
        if _proof(tags) != q.get('proof'):
            raise ValueError('The lines changed after the check. Check them again.')
        if not tags:
            raise ValueError('There is nothing to share.')
        have = {(r[0], r[1]): r[2] for r in c.execute('SELECT sub,doc,tag FROM shared_tag')}
        new = {k: v for k, v in tags.items() if have.get(k) != v}
        _put(c, new, actor)
    return dict(documents=len(tags), new=len(new), subs=sorted({s for (sub, doc) in tags for s in found[doc] if s != sub}, key=lambda s: (len(s), s)))


def by_entry(c, sub, ident, docs, actor):
    """Within a save: an entry was generated for these documents of a subnominal, and the others that have them open are told for information, without
    those it goes to: they have it under Allocation. Returns how many documents they are told about."""
    if not switches.on(c, SWITCH):
        return 0
    docs = {key(d) for d in docs if d}
    found, to = _elsewhere(c, docs), _receivers(c, {ident})
    tags = {(sub, d): f'Entry {ident} taken{NOTE}' for d in docs if any(s != sub and (ident, s, d) not in to for s in found.get(d, ()))}
    _put(c, tags, actor, ident)
    return len(tags)


def entry_gone(c, ident):
    """Within a save: an entry was cancelled, and what it told with it."""
    return c.execute("DELETE FROM shared_tag WHERE entry=? AND entry<>''", (ident,)).rowcount


def take_back(home, rows, actor, allowed=None):
    """rows: [(subnominal, document)] of tags this side shared."""
    rows = [(e.normalize_sub(s), key(str(d).strip())) for s, d in rows]
    if not 1 <= len(rows) <= MOST:
        raise ValueError('Tick the tags to take back.')
    for sub, _ in rows:
        if allowed is not None and sub not in allowed:
            raise ValueError(f'{sub} is outside your assigned subnominals.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        n = sum(c.execute('DELETE FROM shared_tag WHERE sub=? AND doc=?', r).rowcount for r in rows)
    return dict(removed=n)


# ---- the lists ---------------------------------------------------------------------------------------

def _here(c, allowed, sub=''):
    """temp.tag_in: every tag with each other subnominal that has the document open now: id, to_sub, lines, v. Of the subnominals a person works
    on, or one of them."""
    c.execute('DROP TABLE IF EXISTS temp.tag_in')
    mine, args = '', []
    if sub:
        mine, args = ' AND i.sub=?', [e.normalize_sub(sub)]
    elif allowed is not None:
        mine, args = f" AND i.sub IN ({','.join('?' * len(allowed)) or 'NULL'})", sorted(allowed)
    else:
        mine = sides.only(c, 'i.sub')
    v = e.cents('i.aed')
    c.execute(f"""CREATE TEMP TABLE tag_in AS SELECT id,to_sub,count(*) AS lines,sum(v) AS v FROM (
        SELECT t.id AS id,i.sub AS to_sub,{v} AS v FROM main.shared_tag t CROSS JOIN main.item i ON i.doc=t.doc WHERE i.sub<>t.sub AND +i.{OPEN}{mine}
        UNION ALL SELECT t.id,i.sub,{v} FROM main.shared_tag t CROSS JOIN main.item i ON substr(i.doc,-10)=t.doc AND length(i.doc)>=13 WHERE i.sub<>t.sub AND +i.{OPEN} AND {KEY.format('i.doc')}=t.doc{mine}) GROUP BY id,to_sub""", (*args, *args))
    told = c.execute("SELECT n.rowid,t.entry,t.tag,t.doc,n.to_sub FROM temp.tag_in n JOIN main.shared_tag t ON t.id=n.id WHERE t.entry<>''").fetchall()
    to = _receivers(c, {r[1] for r in told})
    c.executemany('DELETE FROM temp.tag_in WHERE rowid=?', ((r[0],) for r in told if not _meant(r[1], r[2], r[3], r[4], to)))


UNSEEN = 'n.id>coalesce((SELECT s.upto FROM main.shared_tag_seen s WHERE s.sub=n.to_sub),0)'


def listing(home, q, allowed=None):
    """way 'in': the tags others shared for documents that are open in my subnominals. 'out': those my subnominals shared. new='1': only the unseen."""
    way = q.get('way') or 'in'
    if way not in HEADS:
        raise ValueError('Choose which tags to list.')
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    with closing(pool.db(home)) as c:
        c.execute('BEGIN')
        if not switches.on(c, SWITCH):
            return dict(on=False, headers=HEADS[way], rows=[], total=0, page=0, new=0)
        if way == 'in':
            _here(c, allowed, str(q.get('sub') or '').strip())
            source = 'FROM temp.tag_in n JOIN main.shared_tag t ON t.id=n.id' + (f' WHERE {UNSEEN}' if q.get('new') == '1' else '')
            total = c.execute(f'SELECT count(*) {source}').fetchone()[0]
            page = min(page, max(0, (total - 1) // size))
            found = c.execute(f'SELECT t.doc,t.sub,t.tag,n.to_sub,n.lines,n.v,substr(t.at,1,16),t.actor,{UNSEEN} {source} ORDER BY t.id DESC,n.to_sub LIMIT ? OFFSET ?', (size, page * size)).fetchall()
            rows, fresh = [[*r[:5], str(e.from_cents(r[5])), r[6], r[7]] for r in found], [bool(r[8]) for r in found]
            new = c.execute(f'SELECT count(*) FROM temp.tag_in n WHERE {UNSEEN}').fetchone()[0]
            out = dict(rows=rows, fresh=fresh, new=new)
        else:
            sub = str(q.get('sub') or '').strip()
            where, args = (' WHERE sub=?', [e.normalize_sub(sub)]) if sub else (f" WHERE sub IN ({','.join('?' * len(allowed)) or 'NULL'})", sorted(allowed)) if allowed is not None else (' WHERE 1=1' + sides.only(c), [])
            total = c.execute(f'SELECT count(*) FROM shared_tag{where}', args).fetchone()[0]
            page = min(page, max(0, (total - 1) // size))
            found = c.execute(f'SELECT doc,sub,tag,entry,substr(at,1,16),actor FROM shared_tag{where} ORDER BY id DESC LIMIT ? OFFSET ?', (*args, size, page * size)).fetchall()
            open_, to = _elsewhere(c, {r[0] for r in found}), _receivers(c, {r[3] for r in found if r[3]})
            where_ = lambda r: [s for s in sorted(open_.get(r[0], ())) if s != r[1]]
            out = dict(rows=[[r[0], r[1], r[2], ', '.join(s for s in where_(r) if _meant(r[3], r[2], r[0], s, to)) or ('Nobody sees it' if where_(r) else 'Nowhere any more'), *r[3:]] for r in found], new=0)
        c.rollback()
    return dict(out, on=True, headers=HEADS[way], total=total, page=page)


def seen(home, actor, allowed=None, sub=''):
    """The tags that are there now were seen, for the subnominals a person works on or one of them."""
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        _here(c, allowed, sub)
        rows = c.execute(f'SELECT n.to_sub,max(n.id) FROM temp.tag_in n WHERE {UNSEEN} GROUP BY n.to_sub').fetchall()
        for to_sub, last in rows:
            c.execute('INSERT INTO shared_tag_seen(sub,upto,actor) VALUES(?,?,?) ON CONFLICT(sub) DO UPDATE SET upto=excluded.upto,actor=excluded.actor,at=CURRENT_TIMESTAMP', (to_sub, last, actor))
    return dict(subs=len(rows))


def news(home, allowed=None):
    """For the Overview: [subnominal, how many tags are new, from which]."""
    with closing(pool.db(home)) as c:
        if not switches.on(c, SWITCH) or not c.execute('SELECT 1 FROM shared_tag LIMIT 1').fetchone():
            return []
        _here(c, allowed)
        return [[r[0], r[1], r[2]] for r in c.execute(f"SELECT n.to_sub,count(*),group_concat(DISTINCT t.sub) FROM temp.tag_in n JOIN main.shared_tag t ON t.id=n.id WHERE {UNSEEN} GROUP BY n.to_sub ORDER BY 2 DESC,1")]
