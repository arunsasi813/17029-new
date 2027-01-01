"""Reconciliation in steps: the open lines of a document are matched by one rule after another, in an order people choose.

It stands beside the reconciliation of offsets.py, which stays as it is. There the app decides what belongs together and asks for the rest;
here the order decides, and everything a run would offset is shown before it is done (reco_check.py), so nothing waits as a proposal.

A step is a rule of STEPS and whether it may leave a difference. The first five take all lines of their types that a document still has, 'all' takes
the whole document whatever its types are, and the last five look for a part of the lines that nets: first two lines, then the fewest lines that do,
the oldest first. What one step takes is gone for the next. Lines without a type (neither Sale, Refund nor Others for sure) are only taken with the
whole document.

An order belongs to who made it, as a layout does (layouts.py). Everyone starts with the order an administrator, or somebody allowed to, set for
everyone, and without one with USUAL.
"""
import getpass
import json
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from hashlib import sha256

import archive
import closed
import engine as e
import offsets
import sides

# key: (name, kinds of its lines, whether only a part of them has to net)
STEPS = {
    'ss': ('Sale with Sale', ('Sale',), False), 'rr': ('Refund with Refund', ('Refund',), False),
    'so': ('Sale with Others', ('Sale', 'Other'), False), 'ro': ('Refund with Others', ('Refund', 'Other'), False), 'oo': ('Others with Others', ('Other',), False),
    'all': ('The whole document, also a Sale with a Refund', (), False),
    'ss+': ('A part of the lines: Sale with Sale', ('Sale',), True), 'rr+': ('A part of the lines: Refund with Refund', ('Refund',), True),
    'so+': ('A part of the lines: Sale with Others', ('Sale', 'Other'), True), 'ro+': ('A part of the lines: Refund with Others', ('Refund', 'Other'), True), 'oo+': ('A part of the lines: Others with Others', ('Other',), True),
}
SAID = {  # what each does, for the screen
    'ss': 'All open Sale lines of the document net', 'rr': 'All open Refund lines of the document net', 'so': 'Its Sale lines net together with its receivable, spreadsheet and manual lines', 'ro': 'Its Refund lines net together with its receivable, spreadsheet and manual lines',
    'oo': 'Its receivable, spreadsheet and manual lines net among themselves', 'all': 'Everything that is still open of the document nets, whatever the types are',
    'ss+': 'Some of its Sale lines net; the others stay open', 'rr+': 'Some of its Refund lines net; the others stay open', 'so+': 'Some Sale lines net with some of the Others', 'ro+': 'Some Refund lines net with some of the Others', 'oo+': 'Some of the Others net among themselves',
}
RULES = {'tol': 'Within the tolerance', 'zero': 'Only at 0.00'}
# [step, on, rule] as it is without an order of anybody: the whole lines first; parts are there to be switched on.
USUAL = [['ss', 1, 'tol'], ['rr', 1, 'tol'], ['so', 1, 'tol'], ['ro', 1, 'tol'], ['oo', 1, 'tol'], ['all', 0, 'zero'], ['ss+', 0, 'zero'], ['rr+', 0, 'zero'], ['so+', 0, 'zero'], ['ro+', 0, 'zero'], ['oo+', 0, 'zero']]
BASES = {'document': 'Document number', 'original': 'Original ticket'}
MANY = 26  # lines of a document up to which every part is tried. Of more: two lines, and each of the LARGE largest against AGAINST others, TRIES times at most
LARGE, AGAINST, TRIES = 12, 17, 300
NAME = 60


def prepare(c):
    c.execute("CREATE TABLE IF NOT EXISTS reco_order(owner TEXT PRIMARY KEY,spec TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID")  # owner: a person, or '' for everyone


# ---- orders -------------------------------------------------------------------------------------------

def clean(spec):
    """An order as it is kept: every step once, those that are not named at the end and off."""
    try:
        given = [[str(x[0]), int(bool(int(x[1]))), str(x[2])] for x in (json.loads(spec) if isinstance(spec, str) else spec)]
    except (ValueError, TypeError, IndexError):
        raise ValueError('The steps could not be read. Open the screen again.') from None
    names = [x[0] for x in given]
    if set(names) - STEPS.keys() or len(set(names)) != len(names) or any(x[2] not in RULES for x in given):
        raise ValueError('One of the steps is not known, or there twice. Open the screen again.')
    return given + [[k, 0, rule] for k, _, rule in USUAL if k not in names]


def _key(account):
    return str(account or '').replace('/', '\\').split('\\')[-1].lower()


def orders(c, actor):
    """(the order that counts for a person, whether it is their own, who set the one for everyone and when or None)."""
    have = {r['owner']: r for r in c.execute("SELECT * FROM reco_order WHERE owner IN ('',?)", (_key(actor),))}
    mine, all_ = have.get(_key(actor)), have.get('')
    given = mine or all_
    return clean(given['spec']) if given else [list(x) for x in USUAL], mine is not None, dict(spec=clean(all_['spec']), actor=all_['actor'], at=all_['at']) if all_ else None


def read(home, actor, may):
    """What the screen shows. may: whether the person can change their own order, and the one for everyone."""
    with closing(offsets.connect(home)) as c:
        now, mine, all_ = orders(c, actor)
    return dict(steps=now, mine=mine, everyone=all_, usual=USUAL, names={k: [v[0], SAID[k], int(v[2])] for k, v in STEPS.items()}, rules=[[k, v] for k, v in RULES.items()], bases=[[k, v] for k, v in BASES.items()], own=may[0], all=may[1])


def save(home, q, actor, may):
    """Keep an order. for: me or all. steps: the order, or '' to go back to the one of everyone (me) or to the usual one (all)."""
    whom = q.get('for') or 'me'
    if whom not in ('me', 'all'):
        raise ValueError('Choose whether the order is for you or for everyone.')
    if not may[whom == 'all']:
        raise ValueError('Only an administrator, or somebody who was given it under Admin panel > Features, can set the order for everyone.' if whom == 'all' else 'Changing the order is switched off for you. You work with the order of everyone.')
    owner = '' if whom == 'all' else _key(actor)
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if str(q.get('steps') or '').strip():
            spec = clean(q['steps'])
            if not any(x[1] for x in spec):
                raise ValueError('Switch on at least one step.')
            c.execute('INSERT INTO reco_order(owner,spec,actor) VALUES(?,?,?) ON CONFLICT(owner) DO UPDATE SET spec=excluded.spec,actor=excluded.actor,at=CURRENT_TIMESTAMP', (owner, json.dumps(spec), actor))
        else:
            c.execute('DELETE FROM reco_order WHERE owner=?', (owner,))
    return read(home, actor, may)


def asked(home, q, actor, may):
    """The steps of a run: as sent by somebody who may change them, else the order that counts for the person."""
    with closing(offsets.connect(home)) as c:
        now, _, _ = orders(c, actor)
    spec = clean(q['steps']) if str(q.get('steps') or '').strip() else now
    if spec != now and not may[0]:
        raise ValueError('Changing the order is switched off for you. Run the steps as they are.')
    return spec


# ---- a part of some lines that nets ---------------------------------------------------------------------

def part(lines, tol, both=None):
    """The fewest lines that net within tol, or []. lines: [(id, fils, kind)], the oldest first. both: two kinds that each have to be in it.

    Every part is a part of the first half of the lines and one of the second. For each sum of a half, with what is in it (signs and kinds), the one
    with the fewest and oldest lines is enough, which makes 2 x 2^13 parts of 26 lines instead of 2^26."""
    full = 3 | (12 if both else 0)
    half = len(lines) // 2

    def sums(some, first):
        out = {(0, 0): (0, 0)}  # (sum, what is in it) -> (how many, which)
        for i, (_, v, kind) in enumerate(some, first):
            sign = (1 if v > 0 else 2) | ((4 if kind == both[0] else 8) if both else 0)
            for (total, has), (n, mask) in list(out.items()):
                key, one = (total + v, has | sign), (n + 1, mask | 1 << i)
                if key not in out or one < out[key]:
                    out[key] = one
        return out
    left, right = sums(lines[:half], 0), sums(lines[half:], half)
    best = None
    if tol:
        from bisect import bisect_left
        rest = sorted((total, has, *x) for (total, has), x in right.items())
        for (total, has), (n, mask) in left.items():
            i = bisect_left(rest, (-tol - total,))
            while i < len(rest) and rest[i][0] <= tol - total:
                other, more, m, also = rest[i]
                i += 1
                if has | more == full and (best is None or (n + m, abs(total + other), mask | also) < best):
                    best = n + m, abs(total + other), mask | also
    else:
        by = defaultdict(list)
        for (total, has), x in right.items():
            by[total].append((has, *x))
        for (total, has), (n, mask) in left.items():
            for more, m, also in by.get(-total, ()):
                if has | more == full and (best is None or (n + m, 0, mask | also) < best):
                    best = n + m, 0, mask | also
    return [x for i, x in enumerate(lines) if best[2] >> i & 1] if best else []


def pairs(lines, tol, both=None):
    """Two lines at a time that net within tol, in one go: those at 0.00 first, and always the oldest. Returns ([[line, line], …], the other lines)."""
    from bisect import bisect_left, insort
    fits = lambda x, y: not both or x[2] != y[2]
    out, gone = [], set()
    there = defaultdict(list)  # the negative lines by amount and kind, the oldest last
    for x in reversed(lines):
        if x[1] < 0:
            there[-x[1], x[2]].append(x)
    kinds = both or sorted({x[2] for x in lines})
    for x in lines:
        if x[1] > 0:
            ways = [q for k in kinds if (not both or k != x[2]) and (q := there.get((x[1], k)))]
            if ways:
                y = min(ways, key=lambda q: q[-1][0]).pop()
                out.append(sorted((x, y)))
                gone |= {x[0], y[0]}
    if tol:
        minus = []  # (amount, ID, line) of those that are left
        for x in lines:
            if x[1] < 0 and x[0] not in gone:
                insort(minus, (-x[1], x[0], x))
        for x in lines:
            if x[1] > 0 and x[0] not in gone:
                near = [y for y in minus[bisect_left(minus, (x[1] - tol,)):bisect_left(minus, (x[1] + tol + 1,))] if fits(x, y[2])]
                if near:
                    y = min(near, key=lambda y: (abs(y[0] - x[1]), y[1]))
                    minus.remove(y)
                    out.append(sorted((x, y[2])))
                    gone |= {x[0], y[1]}
    return out, [x for x in lines if x[0] not in gone]


def parts(lines, tol, both=None):
    """Every part that is taken, one after another, and whether there were too many lines to try all of them."""
    out, lines = pairs([x for x in lines if x[1]], tol, both)
    cut, tries = False, 0
    while len(lines) > 2 and any(x[1] > 0 for x in lines) and any(x[1] < 0 for x in lines) and (not both or len({x[2] for x in lines}) > 1):
        if len(lines) <= MANY:
            found = part(lines, tol, both)
        else:  # the largest lines, each against the largest of the other sign that fit below it
            cut, found = True, []
            for x in sorted(lines, key=lambda x: (-abs(x[1]), x[0]))[:LARGE]:
                others = sorted((y for y in lines if (y[1] > 0) != (x[1] > 0) and abs(y[1]) <= abs(x[1]) + tol), key=lambda y: (-abs(y[1]), y[0]))[:AGAINST]
                tries += 1
                found = part(sorted([x, *others]), tol, both) if others else []
                if found or tries > TRIES:
                    break
        if not found:
            break
        out.append(found)
        gone = {x[0] for x in found}
        lines = [x for x in lines if x[0] not in gone]
    return out, cut


# ---- a run ------------------------------------------------------------------------------------------------

def plan(c, steps, tol):
    """Within a save, over temp.scan of offsets.scan(): what the steps take, in temp.fits (n, key, kind, lines, net, step) and temp.member (n, id). Returns
    {step: [documents, lines]} and the documents with too many lines to try every part."""
    c.execute('CREATE TEMP TABLE fits(n INTEGER PRIMARY KEY,key TEXT NOT NULL,kind TEXT NOT NULL,lines INTEGER NOT NULL,net INTEGER NOT NULL,step TEXT NOT NULL)')
    c.execute('CREATE TEMP TABLE member(id INTEGER PRIMARY KEY,n INTEGER NOT NULL)')
    c.execute('CREATE TEMP TABLE many(key TEXT PRIMARY KEY) WITHOUT ROWID')
    fils, done = int(tol * 100), {}
    left = 'NOT EXISTS(SELECT 1 FROM temp.member m WHERE m.id=s.id)'
    for step, on, rule in steps:
        if not on:
            continue
        name, kinds, some = STEPS[step]
        near, first = fils if rule == 'tol' else 0, c.execute('SELECT coalesce(max(n),0) FROM temp.fits').fetchone()[0]
        among = f"s.kind IN ({','.join(repr(k) for k in kinds)})" if kinds else '1'
        every = f' AND count(DISTINCT s.kind)={len(kinds)}' if len(kinds) > 1 else ''
        if not some:
            c.execute(f"INSERT INTO temp.fits SELECT ?+row_number() OVER (ORDER BY key),key,?,lines,net,? FROM (SELECT s.key,count(*) AS lines,sum(s.v) AS net FROM temp.scan s WHERE {among} AND {left} GROUP BY s.key "
                      f"HAVING min(s.v)<0 AND max(s.v)>0 AND abs(sum(s.v))<=?{every})", (first, name, step, near))
            c.execute(f'INSERT INTO temp.member SELECT s.id,f.n FROM temp.fits f CROSS JOIN temp.scan s ON s.key=f.key WHERE f.n>? AND {among} AND {left}', (first,))
        else:
            fits, member, n = [], [], first
            rows = c.execute(f"SELECT s.key,s.id,s.v,s.kind FROM temp.scan s WHERE {among} AND {left} AND s.key IN (SELECT s.key FROM temp.scan s WHERE {among} AND {left} GROUP BY s.key HAVING min(s.v)<0 AND max(s.v)>0{every}) ORDER BY s.key,s.id")
            def take(key, lines):
                nonlocal n
                found, cut = parts(lines, near, kinds if len(kinds) > 1 else None)
                if cut:
                    c.execute('INSERT OR IGNORE INTO temp.many VALUES(?)', (key,))
                for x in found:
                    n += 1
                    fits.append((n, key, name, len(x), sum(y[1] for y in x), step))
                    member.extend((y[0], n) for y in x)
            key, lines = None, []
            for r in rows.fetchall():
                if r[0] != key and lines:
                    take(key, lines)
                    lines = []
                key = r[0]
                lines.append((r[1], r[2], r[3]))
            if lines:
                take(key, lines)
            c.executemany('INSERT INTO temp.fits VALUES(?,?,?,?,?,?)', fits)
            c.executemany('INSERT INTO temp.member VALUES(?,?)', member)
        done[step] = list(c.execute('SELECT count(*),coalesce(sum(lines),0) FROM temp.fits WHERE n>?', (first,)).fetchone())
    return done


def _proof(c, *what):
    digest = sha256(json.dumps([str(x) for x in what]).encode())
    for r in c.execute('SELECT f.n,f.key,f.step,f.lines,f.net,sum(m.id) FROM temp.fits f JOIN temp.member m ON m.n=f.n GROUP BY f.n ORDER BY f.n'):
        digest.update(repr(tuple(r)).encode())
    return digest.hexdigest()


def run(home, sub, tolerance, mode, basis, steps, checked=None, look=None):
    """Match the open lines of a subnominal by the steps, in their order. checked: the proof of the check that was confirmed; when something changed
    since, nothing is done. look: a function that is given (connection, result, proof) once everything is worked out; then nothing is saved."""
    sub, tol = e.normalize_sub(sub), e.typed_money(tolerance, 'tolerance')
    if tol < 0 or mode not in ('exchange', 'no-line'):
        raise ValueError('Use a nonnegative AED tolerance and select a treatment.')
    if basis not in BASES:
        raise ValueError('Choose what the lines are matched by.')
    steps = clean(steps)
    if not any(on for _, on, _ in steps):
        raise ValueError('Switch on at least one step.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        period = offsets.active(c, sub)
        sides.refuse(c, sub, 'reco')
        offsets.recover_tags(c, home, sub)
        out = offsets.arrived(c, sub, period, tol)
        offsets.scan(c, home, sub, basis)
        out['steps'] = [[k, *v] for k, v in plan(c, steps, tol).items()]
        out['many'] = c.execute('SELECT count(*) FROM temp.many').fetchone()[0]
        out['note'] = archive.note(c, 'Reissue') if basis == 'original' else ''
        now = _proof(c, sub, tol, mode, basis, steps)
        if look:
            try:
                return look(c, out, now)
            finally:
                c.rollback()
        if now != checked:
            raise ValueError('The open lines or the steps changed since the check. Nothing was offset; check again.')
        # Proposals of the other reconciliation can hold lines that go now.
        c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending' AND EXISTS(SELECT 1 FROM json_each(members) x JOIN temp.member m ON m.id=json_extract(x.value,'$[0]'))", (sub,))
        code, groups, moved, net = offsets.offset(c, home, sub, tol, mode, 'In steps, same original ticket: ' if basis == 'original' else 'In steps, same document: ', 'temp.member')
        offsets.post_batch(c, code, sub, period, mode, net, groups=groups)
        if basis == 'document' and {'ss', 'rr'} <= {k for k, on, _ in steps if on}:
            import reco_month
            reco_month.note(c, sub, period, groups, 0, getpass.getuser())
        closed.sweep(c, home)
        out.update(code=code, auto=groups, moved=moved, difference=net, unrepresented=net if mode == 'no-line' else e.ZERO)
    return {k: str(v) if isinstance(v, Decimal) else v for k, v in out.items()}
