"""What can be done with the open lines of an issue group: keep them out of the reconciliation, reconcile them among themselves, and write one text on
all of them.

The lock of a group counts while the group is open. 'auto' leaves its lines out of the reconciliation, its proposals and the suggested matches; 'all'
also out of Manual Reco, except for a selection made within the group. A line that comes to the group later is locked with it. A line in an entry
stays the entry's: its posting clears it as before.
"""
import json
from collections import defaultdict
from contextlib import closing
from decimal import Decimal

import engine as e
import holding
import issue_groups
import limits
import offsets
import operations

LOCKS = {'': 'Not locked', 'auto': 'Out of the reconciliation and the suggested matches', 'all': 'Also out of Manual Reco, except within the group'}
MOST = 2000  # sets of one step
TEXTS = {'comment': 'Comment', 'remarks': 'Final remarks', 'notes': 'Notes'}
SET_HEAD = ('Subnominal', 'What nets', 'Lines', 'Net AED')


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS issue_lock(issue INTEGER PRIMARY KEY,mode TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


# ---- the lock ----------------------------------------------------------------------------------------

def _locking(c, modes, but=0):
    marks = ','.join(f"'{m}'" for m in modes)
    return [r[0] for r in c.execute(f"SELECT l.issue FROM issue_lock l JOIN issue_group g ON g.id=l.issue WHERE l.mode IN ({marks}) AND g.state='open' AND l.issue<>?", (int(but or 0),))]


def lines(c, modes=('auto', 'all'), but=0):
    """{number of an open line: [the groups that lock it]}. but: a group whose own lock does not count."""
    out = defaultdict(list)
    ids = _locking(c, modes, but)
    for n, here in (issue_groups._members(c, None, ids) if ids else {}).items():
        for i, (r, _) in here.items():
            if r['state'] != 'offset':
                out[i].append(n)
    return out


def sql(c, line='item.', modes=('auto', 'all'), but=0):
    """SQL: whether a line is locked. '0' while nothing is. line: its table, with the dot."""
    some = lines(c, modes, but)
    if not some:
        return '0'
    name = f"lock_{'_'.join(modes)}"
    c.execute(f'CREATE TEMP TABLE IF NOT EXISTS {name}(id INTEGER PRIMARY KEY)')
    c.execute(f'DELETE FROM temp.{name}')
    c.executemany(f'INSERT INTO temp.{name} VALUES(?)', ((i,) for i in some))
    return f'{line}id IN (SELECT id FROM temp.{name})'


def kept(c, line='item.'):
    """SQL: whether the reconciliation leaves a line alone, for an entry (holding.py) or because its issue group is locked."""
    ways = [x for x in (holding.sql(c, line), sql(c, line)) if x != '0']
    return f"({' OR '.join(ways)})" if ways else '0'


def refuse(c, rows, within=0):
    """Say which group locks lines against a selection in Manual Reco. within: the group the selection is made in; then all lines have to be in it."""
    if within:
        mine = set(issue_groups._members(c, None, [within])[within])
        if any(r['id'] not in mine for r in rows):
            raise ValueError(f'Some selected lines are not in {issue_groups.name(within)}. Select only lines of the group.')
    some = lines(c, ('all',), within)
    held = [r for r in rows if r['id'] in some]
    if held:
        groups = ', '.join(sorted({issue_groups.name(n) for r in held for n in some[r['id']]}))
        raise ValueError(f"{len(held):,} of the lines {'is' if len(held) == 1 else 'are'} locked in {groups}. Reconcile {'it' if len(held) == 1 else 'them'} within the group, or take the lock away there.")


def number(c, ident):
    return issue_groups.find(c, ident)['id'] if ident else 0


def lock(home, ident, mode, actor):
    mode = str(mode or '')
    if mode not in LOCKS:
        raise ValueError('Choose one of the listed locks.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        g = issue_groups.find(c, ident)
        if g['state'] != 'open':
            raise ValueError('A closed group locks nothing. Open it again first.')
        was = c.execute('SELECT mode FROM issue_lock WHERE issue=?', (g['id'],)).fetchone()
        if (was[0] if was else '') != mode:
            c.execute('DELETE FROM issue_lock WHERE issue=?', (g['id'],))
            if mode:
                c.execute('INSERT INTO issue_lock(issue,mode,actor) VALUES(?,?,?)', (g['id'], mode, actor))
            issue_groups.log(c, g['id'], f'Lock: {LOCKS[mode]}.', actor)
            # A proposal made before may have a line that is locked now.
            for sub in {r['sub'] for r, _ in issue_groups._members(c, None, [g['id']])[g['id']].values() if r['state'] != 'offset'}:
                c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'", (sub,))
    return dict(mode=mode, said=LOCKS[mode])


def state(c, n):
    r = c.execute('SELECT mode,actor,substr(at,1,16) AS at FROM issue_lock WHERE issue=?', (n,)).fetchone()
    return dict(mode=r['mode'], by=r['actor'], at=r['at']) if r else dict(mode='', by='', at='')


# ---- reconciling within the group --------------------------------------------------------------------

def _open(c, n):
    """The lines of a group that can be offset: open, and not kept for an entry."""
    rows = [r for r, _ in issue_groups._members(c, None, [n])[n].values() if r['state'] == 'open']
    held = {r[0] for r in c.execute(f"SELECT id FROM item WHERE id IN (SELECT value FROM json_each(?)) AND {holding.sql(c)}", (json.dumps([r['id'] for r in rows]),))}
    return [r for r in rows if r['id'] not in held], len(held)


def sets(home, ident, tolerance=None):
    """What nets within the group: each document of a subnominal, and all other open lines of a subnominal together."""
    with closing(offsets.connect(home)) as c:
        n = number(c, ident)
        rows, held = _open(c, n)
        limit, out, by, rest = operations.tolerance(c, tolerance, limits.highest(c, 'manual')), [], defaultdict(list), defaultdict(list)
        for r in rows:
            by[r['sub'], offsets.ten(r['doc']) if r['doc'] else ''].append(r)

        def nets(some):
            net = offsets.eligible(some, min(limit, limits.most(c, 'manual', len(some))))
            return None if net is None else net
        for (sub, doc), some in sorted(by.items()):
            net = nets(some) if doc else None
            if net is None:
                rest[sub] += some
            else:
                out.append([sub, some[0]['doc'], len(some), str(net), [r['line_uid'] for r in some]])
        for sub, some in sorted(rest.items()):
            net = nets(some)
            if net is not None:
                out.append([sub, 'All other open lines of the group', len(some), str(net), [r['line_uid'] for r in some]])
    return dict(headers=SET_HEAD, rows=[x[:4] for x in out[:MOST]], uids=[x[4] for x in out[:MOST]], open=len(rows), held=held, limit=str(limit), left=len(rows) - sum(x[2] for x in out))


def take(home, ident, chosen, tolerance, reason, allowed=None, say=lambda text: None):
    """Offset sets of lines within the group, each as a reconciliation of its own."""
    from intake import reason_text
    reason = reason_text(reason)
    if not isinstance(chosen, list) or not 1 <= len(chosen) <= MOST:
        raise ValueError(f'Tick 1 to {MOST:,} sets.')
    with closing(offsets.connect(home)) as c:
        n = number(c, ident)
        subs = {r[0]: r[1] for r in c.execute('SELECT line_uid,sub FROM item WHERE line_uid IN (SELECT value FROM json_each(?))', (json.dumps([u for x in chosen for u in x]),))}
    done, codes, left, waits = 0, [], [], e.ZERO
    for at, ids in enumerate(chosen, 1):
        say(f'{at:,} of {len(chosen):,}')
        sub = subs.get(ids[0], '')
        try:
            if not sub:
                raise ValueError('The lines are not there any more.')
            r = operations.check(home, sub, ids, allowed, tol=tolerance, issue=n)
            if r.get('over'):
                raise ValueError(f"The difference of AED {r['net']} is above the limit of AED {r['maximum']}.")
            r = operations.check(home, sub, ids, allowed, r['proof'], f'{issue_groups.name(n)}: {reason}'[:500], tolerance, n)
        except ValueError as exc:
            left.append([sub, len(ids), str(exc)])
            continue
        done += 1
        codes.append(r['code'])
        waits += Decimal(r['net'])
    if done:
        with closing(offsets.connect(home)) as c, c:
            import getpass
            issue_groups.log(c, n, f"Reconciled within the group: {done:,} set{'' if done == 1 else 's'} ({', '.join(codes[:5])}{', …' if len(codes) > 5 else ''}).", getpass.getuser())
    return dict(done=done, codes=codes, waiting=str(waits), left=left, left_head=('Subnominal', 'Lines', 'Why it was left'))


# ---- one text for many lines -------------------------------------------------------------------------

def text(home, ident, uids, q, allowed=None):
    """Write a comment, a final remark or notes on the ticked open lines of a group, or on all of them (uids None). how: one of notes.MODES."""
    import notes
    given = {k: ' '.join(str(q.get(k) or '').split()) for k in TEXTS}
    given = {k: v for k, v in given.items() if v}
    how = q.get('how') or 'replace'
    if not given:
        raise ValueError('Enter a comment, a final remark or notes. Write [CLEAR] to empty one.')
    if how not in notes.MODES:
        raise ValueError('Choose what happens to the text that is there.')
    with closing(offsets.connect(home)) as c:
        n = number(c, ident)
        mine = [r['line_uid'] for r, _ in issue_groups._members(c, None, [n])[n].values() if r['state'] in ('open', 'pending')]
    some = mine if uids is None else [u for u in uids if u in set(mine)]
    if not some:
        raise ValueError('No open line of the group is ticked.' if uids is not None else 'No line of the group is open.')
    heads = ['Line ID', *(TEXTS[k] for k in given)]
    data = dict(headers=heads, rows=[[u, *given.values()] for u in some], name=f'Issue group {issue_groups.name(n)}', named=True)
    spot = notes.columns(heads, data['rows'])
    found = notes.check(home, data, spot, how, allowed)
    if found['new_remarks']:
        raise ValueError(f'"{found["new_remarks"][0][0]}" is not in the list of final remarks. Choose a listed one, or ask an administrator to add it.')
    if found['lines'] == 0:
        return dict(lines=0, of=len(some), left=len(some))
    done = notes.apply(home, data, spot, how, found['proof'], allowed)
    return dict(lines=done['lines'], of=len(some), left=len(some) - done['lines'])


def subs(home, ident, uids=None):
    with closing(offsets.connect(home)) as c:
        n = number(c, ident)
        return sorted({r['sub'] for r, _ in issue_groups._members(c, None, [n])[n].values() if r['state'] != 'offset' and (uids is None or r['line_uid'] in set(uids))})


def _uids(q):
    return None if q.get('all') == '1' else [str(u) for u in json.loads(q.get('uids') or '[]')]


OPS = {
    'issue-lock': lambda b, q, perms, allowed: lock(b._data, q.get('id'), q.get('mode'), b._actor),
    'issue-sets': lambda b, q, perms, allowed: sets(b._data, q.get('id'), q.get('tolerance')),
    'issue-take': lambda b, q, perms, allowed: b._start(lambda: take(b._data, q.get('id'), json.loads(q.get('sets') or '[]'), q.get('tolerance'), q.get('reason', ''), allowed, b._say)),
    'issue-text': lambda b, q, perms, allowed: b._start(lambda: text(b._data, q.get('id'), _uids(q), q, allowed)),
}
