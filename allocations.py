"""Allocation: which open lines of a subnominal are kept for a transfer that an entry of another subnominal brings.

M692 takes an entry for AED 100.00 of a document to M164. Its posting comes into the pool of M164 with a later month, +100.00 for the document,
and clears a line of -100.00 there. Until then that line must not be matched with anything else, so it is kept for the entry:

  one line has the amount, up to NEAR, or all open lines of the document together have it
                                it is kept without asking (settle()), unless that option is off
  several lines could be it, or the amount differs
                                a person of M164 ticks the lines (allocate()). When they are more than the entry, the difference is split off one of them as a
                                new open line. When they are less, they are kept all the same, and what is left of the posting stays open
  nothing here is for it        a person says so (leave())

The reconciliation leaves kept lines alone (holding.py). When the posting has arrived, the reconciliation of M164, or the button on the screen,
offsets each document against it first (clear_in()).

entry_kept holds the lines, entry_kept_choice what a person said about a transfer without lines. A row counts while its entry waits.
"""
import json
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from uuid import uuid4

import accounts
import engine as e
import holding
import offsets
import sides
import switches
import wildcard

NEAR = Decimal('0.10')  # what the lines may differ from the entry by to count as its amount
AUTO = 'entry-allocate-auto'
HOW = {'auto': 'Kept by the app', 'chosen': 'Chosen', 'split': 'Chosen, the rest split off', 'part': 'Chosen, less than the entry'}
STATES = {'choose': 'Choose the lines', 'exact': 'Choose the lines', 'kept': 'Kept for the entry', 'found': 'Posting is here: clear it', 'differs': 'Posted with another amount', 'none': 'No open line here', 'arrived': 'Posted, no line kept',
          'away': 'Not worked on in this app', 'left': 'Nothing here is for it', 'cleared': 'Cleared', 'cancelled': 'Entry cancelled'}
SHOWS = {'todo': ('choose', 'exact'), 'kept': ('kept', 'found', 'differs'), 'none': ('none', 'arrived', 'away'), 'done': ('cleared', 'left', 'cancelled')}
HEAD = ('Entry', 'From', 'To', 'Document', 'Entry AED', 'Open lines here', 'Open AED here', 'Kept AED', 'State', 'OF reference', 'Generated', 'By')
LINES = ('Line ID', 'Period', 'Document', 'Sale / Refund', 'Branch', 'Invoice', 'Currency', 'AED', 'Final remarks', 'Account', 'Comment')
MOST = 500  # lines of a document that are offered
DAYS = 400  # entries generated earlier are not looked at any more
money = lambda fils: str(e.from_cents(int(fils)))


def prepare(c):
    # doc: as entry_transfer has it. how: a key of HOW.
    c.execute('CREATE TABLE IF NOT EXISTS entry_kept(line_uid TEXT PRIMARY KEY,entry TEXT NOT NULL,sub TEXT NOT NULL,doc TEXT NOT NULL,how TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID')
    c.execute('CREATE INDEX IF NOT EXISTS entry_kept_entry ON entry_kept(entry,sub,doc)')
    # what: 'left' for nothing here is for it, 'choose' for a person took the lines out: the app does not choose any more then.
    c.execute('CREATE TABLE IF NOT EXISTS entry_kept_choice(entry TEXT NOT NULL,sub TEXT NOT NULL,doc TEXT NOT NULL,what TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(entry,sub,doc)) WITHOUT ROWID')


def on(c):
    return switches.on(c, holding.ALLOCATE)


# ---- how the transfers stand ---------------------------------------------------------------------------

_TABLES = ('kt', 'kref', 'kline', 'kcame', 'kk')


def _gather(c, where, args=()):
    """temp.kt: the transfers that fit where (t: entry_transfer, n: entry), with the lines they could take, those kept, and their postings."""
    import entries
    for name in _TABLES:
        c.execute(f'DROP TABLE IF EXISTS temp.{name}')
    c.execute(f"CREATE TEMP TABLE kt AS SELECT row_number() OVER (ORDER BY n.at DESC,n.rowid DESC,t.sub,t.doc) AS n,t.entry,t.sub,t.doc,{offsets.TEN.format('t.doc')} AS key,{e.cents('t.aed')} AS v,n.sub AS source,n.month,n.ref,n.state,n.at,n.actor,"
              f"coalesce(x.what,'') AS what FROM entry_transfer t JOIN entry n ON n.id=t.entry LEFT JOIN entry_kept_choice x ON x.entry=t.entry AND x.sub=t.sub AND x.doc=t.doc WHERE {where}", args)
    c.execute('CREATE UNIQUE INDEX temp.kt_n ON kt(n)')
    c.execute('CREATE TEMP TABLE kref(entry TEXT,ref TEXT,PRIMARY KEY(entry,ref)) WITHOUT ROWID')
    c.executemany('INSERT OR IGNORE INTO temp.kref VALUES(?,?)', [(ident, x) for ident, ref in c.execute("SELECT DISTINCT entry,ref FROM temp.kt WHERE ref<>''").fetchall() for x in entries._spelled(entries.refs_of(ref))])
    posted = f"EXISTS(SELECT 1 FROM temp.kref r WHERE r.entry=t.entry AND r.ref={entries.NUMBER.format('i')})"
    ways = ('i.doc=t.key', "substr(i.doc,-10)=t.key AND length(i.doc)>=13 AND length(t.key)=10")  # with and without the airline code
    find = lambda take, more: ' UNION '.join(f"SELECT {take} FROM temp.kt t CROSS JOIN item i ON {way} WHERE t.doc<>'' AND t.state='waiting' AND +i.sub=t.sub AND {more}" for way in ways)
    c.execute('CREATE TEMP TABLE kline AS ' + find(f"t.n AS n,i.id AS id,i.line_uid AS uid,{e.cents('i.aed')} AS v,EXISTS(SELECT 1 FROM item_account a WHERE a.line_uid=i.line_uid) AS given",
                                                  f"+i.state='open' AND i.branch<>'Exchange Impact' AND NOT {holding.busy(c, 'i.')} AND NOT {posted}"))
    c.execute('CREATE INDEX temp.kline_n ON kline(n)')
    c.execute('CREATE TEMP TABLE kcame AS ' + find(f"t.n AS n,i.id AS id,i.state AS state,{e.cents('i.aed')} AS v", f"+i.state IN ('open','offset') AND {posted}"))
    c.execute(f"CREATE TEMP TABLE kk AS SELECT t.n AS n,count(*) AS lines,sum(i.state='open') AS open,sum({e.cents('i.aed')}) AS v,max(k.how) AS how,max(k.actor) AS actor,max(k.at) AS at FROM temp.kt t CROSS JOIN entry_kept k ON k.entry=t.entry AND k.sub=t.sub AND k.doc=t.doc "
              "JOIN item i ON i.line_uid=k.line_uid GROUP BY t.n")
    c.execute('CREATE UNIQUE INDEX temp.kk_n ON kk(n)')


def exact(lines, need):
    """The IDs of the lines that have the amount of an entry without a doubt, or []. lines: [(id, fils, whether it has an account)]."""
    near = int(NEAR * 100)
    if not need:
        return []
    alone = [x for x in lines if abs(x[1] - need) <= near]
    alone = [x for x in alone if x[1] == need] or alone
    found = alone if len(alone) == 1 else lines if len(lines) > 1 and not alone and abs(sum(x[1] for x in lines) - need) <= near else []
    return [] if any(x[2] for x in found) else [x[0] for x in found]


def _standing(c):
    """How each transfer of temp.kt stands: [dict]."""
    here = {r[0] for r in c.execute('SELECT sub FROM scope WHERE active=1')}
    lines, came = defaultdict(list), {}
    for r in c.execute('SELECT n,id,v,given FROM temp.kline ORDER BY n,id'):
        lines[r['n']].append((r['id'], r['v'], r['given']))
    for n, open_, count, v in c.execute("SELECT n,sum(state='open'),count(*),sum(v) FROM temp.kcame GROUP BY n"):
        came[n] = open_, count, v
    kept = {r['n']: r for r in c.execute('SELECT * FROM temp.kk')}
    out = []
    for t in c.execute('SELECT * FROM temp.kt ORDER BY n'):
        some, k, (posted, count, sent), take = lines.get(t['n'], []), kept.get(t['n']), came.get(t['n'], (0, 0, 0)), []
        if t['state'] != 'waiting':
            state = 'cancelled'
        elif k:
            state = 'cleared' if not k['open'] else 'kept' if not posted else 'found' if abs(sent + k['v']) <= NEAR * 100 or k['how'] == 'part' and sent * k['v'] < 0 and abs(sent) > abs(k['v']) else 'differs'
        elif t['what'] == 'left':
            state = 'left'
        elif t['sub'] not in here:
            state = 'away'
        elif count and not posted:
            state = 'cleared'  # matched like any other line
        elif some:
            take = [] if t['what'] else exact(some, -t['v'])
            state = 'exact' if take else 'choose'
        else:
            state = 'arrived' if count else 'none'
        out.append(dict(n=t['n'], entry=t['entry'], source=t['source'], sub=t['sub'], doc=t['doc'], need=-t['v'], ref=t['ref'], at=t['at'], actor=t['actor'], month=t['month'], state=state, take=take, lines=len(some),
                        open=sum(x[1] for x in some), kept=k['v'] if k else 0, how=k['how'] if k else '', by=k['actor'] if k else ''))
    return out


def _scope(sub, allowed):
    where, args = '', []
    if str(sub or '').strip():
        where += ' AND t.sub=?'; args.append(e.normalize_sub(sub))
    if allowed is not None:
        where += f" AND t.sub IN ({','.join('?' * len(allowed))})"; args += sorted(allowed)
    return where, args


LIVE = f"n.state='waiting' AND n.at>=date('now','-{DAYS} days')"
UNKEPT = 'NOT EXISTS(SELECT 1 FROM entry_kept k WHERE k.entry=t.entry AND k.sub=t.sub AND k.doc=t.doc)'


def _keep(c, uids, entry, sub, doc, how, actor):
    c.executemany('INSERT INTO entry_kept(line_uid,entry,sub,doc,how,actor) VALUES(?,?,?,?,?,?)', [(u, entry, sub, doc, how, actor) for u in uids])
    c.execute('DELETE FROM entry_kept_choice WHERE entry=? AND sub=? AND doc=?', (entry, sub, doc))
    # A proposal with one of these lines is not to be approved any more.
    c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending' AND EXISTS(SELECT 1 FROM json_each(members) m JOIN item i ON i.id=json_extract(m.value,'$[0]') WHERE i.line_uid IN (SELECT value FROM json_each(?)))",
              (sub, json.dumps(list(uids))))


def settle(c, sub='', entry='', actor=''):
    """Within a save: keep the lines that have the amount of a transfer without a doubt. sub: only for this subnominal; entry: only of this
    entry. Returns how many transfers got their lines."""
    on_ = switches.state(c)
    if not on_[holding.ALLOCATE] or not on_[AUTO]:
        return 0
    where, args = _scope(sub, None)
    if entry:
        where += ' AND t.entry=?'; args.append(entry)
    if not c.execute(f"SELECT 1 FROM entry_transfer t JOIN entry n ON n.id=t.entry WHERE {LIVE}{where} LIMIT 1", args).fetchone():
        return 0
    _gather(c, f'{LIVE} AND {UNKEPT}{where}', args)
    used, done = set(), 0
    for t in reversed(_standing(c)):  # the earliest entry first
        if t['state'] == 'exact' and used.isdisjoint(t['take']):
            used.update(t['take'])
            uids = [r[0] for r in c.execute(f"SELECT line_uid FROM item WHERE id IN ({','.join('?' * len(t['take']))})", t['take'])]
            _keep(c, uids, t['entry'], t['sub'], t['doc'], 'auto', actor or 'app')
            done += 1
    return done


# ---- the screen ------------------------------------------------------------------------------------------

def _cells(t):
    return [t['entry'], t['source'], t['sub'], t['doc'], money(-t['need']), t['lines'], money(t['open']), money(t['kept']) if t['kept'] else '', STATES[t['state']] + (f' ({HOW[t["how"]].lower()})' if t['state'] == 'kept' else ''), t['ref'], t['at'][:10], t['actor']]


def listing(home, q, allowed=None):
    """The transfers to the subnominals of a person, by document. show: a key of SHOWS or all. Returns a page, and the figures of each group."""
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    show = q.get('show') or 'todo'
    if show not in (*SHOWS, 'all'):
        raise ValueError('Choose which transfers to list.')
    where, args = _scope(q.get('sub'), allowed)
    doc = wildcard.clean(str(q.get('doc') or '')).upper()
    if doc:
        found, more = wildcard.match('t.doc', doc) if wildcard.used(doc) else ("instr(upper(t.doc),?)>0", [doc])
        where += ' AND ' + found; args += more
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        if not on(c):
            return dict(on=False, headers=HEAD, rows=[], states=[], total=0, page=0, groups={}, subs=[])
        _gather(c, ('n.at>=date(\'now\',\'-%d days\')' % DAYS) + where + ('' if str(q.get('sub') or '').strip() else sides.only(c, 't.sub')), args)
        every = _standing(c)
        c.rollback()
    groups = {k: [sum(t['state'] in some for t in every), money(sum(-t['need'] for t in every if t['state'] in some))] for k, some in SHOWS.items()}
    rows = [t for t in every if show == 'all' or t['state'] in SHOWS[show]]
    page = min(page, max(0, (len(rows) - 1) // size))
    some = rows[page * size:(page + 1) * size]
    return dict(on=True, headers=HEAD, rows=[_cells(t) for t in some], states=[dict(entry=t['entry'], sub=t['sub'], doc=t['doc'], state=t['state']) for t in some], total=len(rows), page=page, groups=groups,
                clear=sorted({t['sub'] for t in every if t['state'] == 'found'}))


def count(c, allowed=None):
    """How many transfers wait for somebody to choose lines, and how many can be cleared: (to do, [(entry, from, to)] of the latest, to clear)."""
    if not on(c):
        return 0, [], 0
    where, args = _scope('', allowed)
    _gather(c, f"{LIVE}{where}{sides.only(c, 't.sub')}", args)
    every = _standing(c)
    todo = [t for t in every if t['state'] in SHOWS['todo']]
    return len(todo), list(dict.fromkeys((t['entry'], t['source'], t['sub']) for t in todo))[:5], sum(t['state'] == 'found' for t in every)


def _one(c, ident, sub, doc, allowed, waiting=True):
    import entries
    en, _ = entries._entry(c, ident)
    sub, doc = entries._allowed(sub, allowed), str(doc or '')
    offsets.active(c, sub)
    if not on(c):
        raise ValueError('Allocation is switched off, under Entries > Options.')
    if waiting and en['state'] != 'waiting':
        raise ValueError(f'{en["id"]} is {en["state"]}.')
    _gather(c, 't.entry=? AND t.sub=? AND t.doc=?', (en['id'], sub, doc))
    found = _standing(c)
    if not found:
        raise ValueError(f'{en["id"]} transfers nothing to {sub} for this document.')
    return en, found[0]


def _rows(c, where, args=()):
    known = accounts.by_key(c)
    import tagging
    return [[r['line_uid'], r['period'], r['doc'], r['tag'] or '', r['branch'], r['inv'] or '', r['ccy'] or '', r['aed'], r['remarks'] or '', tagging.named(known, r['account'], r['to_sub']) if r['account'] else '', r['comment'] or '']
            for r in c.execute(f'SELECT i.*,a.account,a.to_sub FROM item i LEFT JOIN item_account a ON a.line_uid=i.line_uid WHERE {where} ORDER BY i.id LIMIT {MOST}', args)]


def detail(home, q, allowed=None):
    """One transfer with the lines that can be kept for it. find: also the open lines of the subnominal with this document or invoice."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        en, t = _one(c, q.get('id'), q.get('sub', ''), q.get('doc'), allowed, False)
        rows = _rows(c, 'i.id IN (SELECT id FROM temp.kline)') if t['state'] in ('choose', 'exact', 'none', 'left', 'arrived') else _rows(c, 'i.line_uid IN (SELECT line_uid FROM entry_kept WHERE entry=? AND sub=? AND doc=?)', (en['id'], t['sub'], t['doc']))
        take = {r[0] for r in c.execute(f"SELECT line_uid FROM item WHERE id IN ({','.join('?' * len(t['take']))})", t['take'])}
        more, text = [], wildcard.clean(str(q.get('find') or ''))
        if text:
            part, args = wildcard.pool(text, 'i.')
            have = {r[0] for r in rows}
            more = [r for r in _rows(c, f"{part} AND i.sub=? AND {TAKE.format(busy=holding.busy(c, 'i.'))}", (*args, t['sub'])) if r[0] not in have]
        c.rollback()
    return dict(id=en['id'], source=en['sub'], sub=t['sub'], doc=t['doc'], month=accounts.month_text(en['month']), actor=en['actor'], at=en['at'], ref=en['ref'], aed=money(-t['need']), need=money(t['need']), near=str(NEAR), state=t['state'],
                words=STATES[t['state']], how=HOW.get(t['how'], ''), by=t['by'], headers=LINES, rows=rows, more=more, take=sorted(take))


# What a person can choose: any open line that belongs to no entry. Exchange Impact and an opening without documents go to an account as a whole.
TAKE = "i.state='open' AND i.branch<>'Exchange Impact' AND NOT (i.branch='Opening balance' AND i.doc='') AND NOT {busy}"


def allocate(home, q, actor, allowed=None):
    """Keep the lines a person chose for a transfer. ids: their Line IDs. how: '' when they have the amount, split to take the difference off
    the line named line as a new open line, part to keep less than the entry transfers."""
    import split
    uids, how = [str(u).strip().upper() for u in (json.loads(q['ids']) if isinstance(q.get('ids'), str) else q.get('ids') or [])], q.get('how') or ''
    if not uids or len(uids) > MOST or len(set(uids)) != len(uids):
        raise ValueError('Tick the lines that are for the entry.')
    if how not in ('', 'split', 'part'):
        raise ValueError('Choose what happens with the difference.')
    rest = None
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        en, t = _one(c, q.get('id'), q.get('sub', ''), q.get('doc'), allowed)
        if t['state'] in ('kept', 'found', 'differs', 'cleared'):
            raise ValueError('Lines are kept for this transfer already. Take them out first.')
        rows = c.execute(f"SELECT i.* FROM item i WHERE i.sub=? AND i.line_uid IN (SELECT value FROM json_each(?)) AND {TAKE.format(busy=holding.busy(c, 'i.'))} ORDER BY i.id", (t['sub'], json.dumps(uids))).fetchall()
        if len(rows) != len(uids):
            raise ValueError('Some of the lines are no longer open, or belong to an entry. Open the transfer again.')
        need, total = e.from_cents(t['need']), sum((Decimal(r['aed']) for r in rows), e.ZERO)
        over = total - need
        if abs(over) <= NEAR:
            how = 'chosen'
        elif total * need <= 0:
            raise ValueError(f'The lines total AED {total:,.2f}. The entry needs AED {need:,.2f}, with the same sign.')
        elif abs(total) < abs(need):
            if how != 'part':
                raise ValueError(f'The lines are AED {abs(over):,.2f} less than the entry. Tick more lines, or keep them all the same.')
        elif how != 'split':
            raise ValueError(f'The lines are AED {abs(over):,.2f} more than the entry. Untick a line, or let the difference be split off.')
        else:
            r = _to_split(rows, over, str(q.get('line') or '').strip().upper())
            made = split._apply(c, r, split.check(r, [dict(aed=str(Decimal(r['aed']) - over)), dict(aed=str(over))]), f'Kept for entry {en["id"]} of {en["sub"]}, the rest split off', actor, 'SPLIT-' + uuid4().hex)
            uids, rest = [u for u in uids if u != r['line_uid']] + made[:1], [made[1], str(over)]
        _keep(c, uids, en['id'], t['sub'], t['doc'], how, actor)
    return dict(id=en['id'], sub=t['sub'], doc=t['doc'], lines=len(uids), aed=str(need if how == 'split' else total), need=str(need), how=how, rest=rest)


def _to_split(rows, over, wanted=''):
    """The line the difference is taken off: the one asked for, or the largest that is more than it."""
    fit = sorted((r for r in rows if Decimal(r['aed']) * over > 0 and abs(Decimal(r['aed'])) > abs(over)), key=lambda r: (-abs(Decimal(r['aed'])), r['id']))
    if wanted:
        fit = [r for r in fit if r['line_uid'] == wanted]
    if not fit:
        raise ValueError(f'No ticked line is large enough to take the difference of AED {over:,.2f} off it. Untick a line instead.')
    return fit[0]


def release(home, q, actor, allowed=None):
    """Take the lines kept for a transfer out again: they are open lines like any other, and the app does not choose for it any more."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        en, t = _one(c, q.get('id'), q.get('sub', ''), q.get('doc'), allowed)
        n = c.execute("DELETE FROM entry_kept WHERE entry=? AND sub=? AND doc=? AND line_uid IN (SELECT line_uid FROM item WHERE state='open')", (en['id'], t['sub'], t['doc'])).rowcount
        if not n and t['state'] != 'left':
            raise ValueError('No open line is kept for this transfer.')
        _choice(c, en['id'], t, 'choose', actor)
    return dict(id=en['id'], sub=t['sub'], doc=t['doc'], lines=n)


def leave(home, q, actor, allowed=None):
    """Say that no line of the subnominal is for a transfer."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        en, t = _one(c, q.get('id'), q.get('sub', ''), q.get('doc'), allowed)
        if t['kept']:
            raise ValueError('Take the lines out first that are kept for it.')
        _choice(c, en['id'], t, 'left', actor)
    return dict(id=en['id'], sub=t['sub'], doc=t['doc'])


def _choice(c, ident, t, what, actor):
    c.execute('INSERT INTO entry_kept_choice(entry,sub,doc,what,actor) VALUES(?,?,?,?,?) ON CONFLICT(entry,sub,doc) DO UPDATE SET what=excluded.what,actor=excluded.actor,at=CURRENT_TIMESTAMP', (ident, t['sub'], t['doc'], what, actor))


def gone(c, ident):
    """Within a save: an entry was cancelled. Its transfers do not come, so the lines kept for them are free."""
    c.execute("DELETE FROM entry_kept WHERE entry=? AND line_uid NOT IN (SELECT line_uid FROM item WHERE state='offset')", (ident,))
    c.execute('DELETE FROM entry_kept_choice WHERE entry=?', (ident,))


# ---- clearing when the posting arrives ---------------------------------------------------------------------

def clear_in(c, sub, period, tol, only=''):
    """Within a save: offset the lines of a subnominal that are kept for entries against their postings. Returns the figures as
    entries.clear_all() does. only: one entry."""
    import entries
    import split
    out = dict(entries=0, docs=0, lines=0, difference=e.ZERO, codes=[])
    if not on(c):
        return out
    tol, total = max(tol, NEAR), lambda rows: sum((Decimal(r['aed']) for r in rows), e.ZERO)
    ready = c.execute("SELECT DISTINCT n.id,n.sub,n.ref FROM entry_kept k JOIN entry n ON n.id=k.entry JOIN item i ON i.line_uid=k.line_uid WHERE k.sub=? AND n.state='waiting' AND n.ref<>'' AND i.state='open' AND ? IN ('',n.id) ORDER BY n.at,n.rowid", (sub, only)).fetchall()
    for en in ready:
        refs = entries._spelled(entries.refs_of(en['ref']))
        posted = c.execute(f"SELECT * FROM item i WHERE i.sub=? AND i.state='open' AND {entries.NUMBER.format('i')} IN ({','.join('?' * len(refs))}) AND i.branch<>'Exchange Impact' AND NOT {holding.busy(c, 'i.')} ORDER BY i.id", (sub, *refs)).fetchall()
        if not posted:
            continue
        by, free = defaultdict(list), {p['id']: p for p in posted}
        for p in posted:
            by[offsets.ten((p['doc'] or '').strip())].append(p)
        kept = defaultdict(list)
        for r in c.execute("SELECT i.*,k.doc AS for_doc,k.how FROM entry_kept k JOIN item i ON i.line_uid=k.line_uid WHERE k.entry=? AND k.sub=? AND i.state='open' ORDER BY k.doc,i.id", (en['id'], sub)):
            kept[r['for_doc']].append(r)
        groups, left = [], []
        for doc, mine in kept.items():
            here = [p for p in by.get(offsets.ten(doc.strip()), ()) if p['id'] in free] if doc else []
            net = total(mine) + total(here)
            if here and abs(net) > tol and mine[0]['how'] == 'part' and total(here) * net > 0:
                here = _part_of(c, split, here, net, en, free)  # what the lines do not need of the posting stays open
                net = total(mine) + total(here) if here else net
            if not here or abs(net) > tol:
                left += mine
                continue
            for p in here:
                free.pop(p['id'], None)
            groups.append((doc, mine + here, net))
        if left and free and abs(total(left) + total(free.values())) <= tol:  # OF has one line for the whole of it
            groups.append((f'Entry {en["id"]}', left + list(free.values()), total(left) + total(free.values())))
        if not groups:
            continue
        code, net = offsets.next_code(c), e.ZERO
        for doc, rows, residual in groups:
            offsets.move(c, sub, doc, rows, residual, tol, 'exchange', f'Entry {en["id"]} of {en["sub"]} posted as OF {en["ref"]}', True, period, code)
            net += residual; out['lines'] += len(rows)
        offsets.post_batch(c, code, sub, period, 'exchange', net, note=f'Entry {en["id"]} of {en["sub"]}')
        out['entries'] += 1; out['docs'] += len(groups); out['difference'] += net; out['codes'].append(code)
    return out


def _part_of(c, split, here, rest, en, free):
    """Split what is left over off a posting, and give the lines of it that are used. [] when none is large enough."""
    line = next((p for p in sorted(here, key=lambda p: -abs(Decimal(p['aed']))) if Decimal(p['aed']) * rest > 0 and abs(Decimal(p['aed'])) > abs(rest)), None)
    if line is None:
        return []
    made = split._apply(c, line, split.check(line, [dict(aed=str(Decimal(line['aed']) - rest)), dict(aed=str(rest), comment=f'Left of entry {en["id"]} of {en["sub"]}')]), f'Entry {en["id"]}: the kept lines are less', 'app', 'SPLIT-' + uuid4().hex)
    free.pop(line['id'], None)
    return [p for p in here if p['id'] != line['id']] + [c.execute('SELECT * FROM item WHERE line_uid=?', (made[0],)).fetchone()]


def clear(home, q, actor, allowed=None):
    """Offset what is kept for an entry in one subnominal, or for every entry there, against the postings that arrived."""
    import closed
    import entries
    import operations
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        sub = entries._allowed(q.get('sub', ''), allowed)
        period = offsets.active(c, sub)
        sides.refuse(c, sub, 'reco')
        ident = str(q.get('id') or '').strip().upper()
        done = clear_in(c, sub, period, operations.tolerance(c, None), ident)
        if not done['docs']:
            raise ValueError('No posting that arrived agrees with the kept lines.')
        closed.sweep(c, home)
    return dict(done, sub=sub, difference=str(done['difference']), codes=', '.join(done['codes']))


# ---- what the other screens say ------------------------------------------------------------------------------

def _posting(c, uid, ident):
    """Whether a line is the posting of an entry itself."""
    import entries
    ref = c.execute('SELECT ref FROM entry WHERE id=?', (ident,)).fetchone()[0]
    refs = entries._spelled(entries.refs_of(ref)) if ref else ()
    return bool(refs) and c.execute(f"SELECT 1 FROM item WHERE line_uid=? AND {entries.NUMBER.format('item')} IN ({','.join('?' * len(refs))})", (uid, *refs)).fetchone() is not None


def marks(c, rows):
    """{line uid: (state, entry, from, AED, document)} for one page of the pool. rows: (line uid, subnominal, document). kept: the line is kept for the entry;
    take: an entry was taken for its document, and no line is kept for it yet."""
    if not on(c) or not c.execute('SELECT 1 FROM entry_transfer LIMIT 1').fetchone():
        return {}
    out, known = {}, {}
    for uid, sub, doc in rows:
        k = c.execute("SELECT k.entry,n.sub,t.aed,k.doc FROM entry_kept k JOIN entry n ON n.id=k.entry LEFT JOIN entry_transfer t ON t.entry=k.entry AND t.sub=k.sub AND t.doc=k.doc WHERE k.line_uid=? AND n.state='waiting'", (uid,)).fetchone()
        if k:
            out[uid] = ('kept', k[0], k[1], k[2] or '', k[3])
            continue
        if not doc:
            continue
        if (sub, doc) not in known:
            known[sub, doc] = c.execute(f"SELECT t.entry,n.sub,t.aed,t.doc FROM entry_transfer t JOIN entry n ON n.id=t.entry WHERE t.sub=? AND t.doc IN (?,?) AND n.state='waiting' AND {UNKEPT} "
                                        "AND NOT EXISTS(SELECT 1 FROM entry_kept_choice x WHERE x.entry=t.entry AND x.sub=t.sub AND x.doc=t.doc AND x.what='left') ORDER BY n.at LIMIT 1", (sub, doc, offsets.ten(doc))).fetchone()
        t = known[sub, doc]
        if t and not holding.of(c, uid)[0] and not _posting(c, uid, t[0]):
            out[uid] = ('take', *t)
    return out


NAME = 'Entry of another subnominal'  # the column in the download of the Exception Pool


def sql(c, line='item.'):
    """SQL: what marks() says of a line, as a text for a file. '' when there is nothing to say of any line."""
    if not on(c) or not c.execute("SELECT 1 FROM entry_transfer t JOIN entry n ON n.id=t.entry WHERE n.state='waiting' LIMIT 1").fetchone():
        return ''
    subs = [r[0] for r in c.execute("SELECT DISTINCT t.sub FROM entry_transfer t JOIN entry n ON n.id=t.entry WHERE n.state='waiting'")]
    some = c.execute("SELECT i.line_uid,i.sub,i.doc FROM item i JOIN entry_kept k ON k.line_uid=i.line_uid UNION SELECT i.line_uid,i.sub,i.doc FROM item i "
                     f"WHERE i.sub IN ({','.join('?' * len(subs))}) AND i.state IN ('open','pending') AND i.doc<>'' AND (EXISTS(SELECT 1 FROM entry_transfer t WHERE t.sub=i.sub AND t.doc=i.doc) "
                     f"OR EXISTS(SELECT 1 FROM entry_transfer t WHERE t.sub=i.sub AND t.doc={offsets.TEN.format('i.doc')}))", subs).fetchall()
    c.execute('CREATE TEMP TABLE IF NOT EXISTS taken(line_uid TEXT PRIMARY KEY,said TEXT NOT NULL) WITHOUT ROWID')
    c.execute('DELETE FROM temp.taken')
    c.executemany('INSERT INTO temp.taken VALUES(?,?)', ((uid, f'Kept for {ident} of {sub}' if what == 'kept' else f'{ident} of {sub} takes AED {aed}') for uid, (what, ident, sub, aed, _) in marks(c, some).items()))
    return f"coalesce((SELECT said FROM temp.taken WHERE line_uid={line}line_uid),'')"
