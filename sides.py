"""Debit and credit subnominals.

Every debit subnominal of nominal 17029 has a credit subnominal for its exceptions in the same nominal. A subnominal is a debit one unless it is
declared here as credit, with the debit subnominal it goes with or without one yet. A credit subnominal consists of Receivables and
Spreadsheet postings only, so its months are generated from OF alone (generation.generate). The Debit tab of the app shows the debit subnominals, the Credit tab the credit ones, and the Dashboard
either or both (dashboard.py).

The page says with every request which tab it is on, and the bridge keeps that for the thread (use()). A list that is asked for all
subnominals then adds only() to its condition. Without a tab, as in tests, reports of the command line and saves, nothing is left out.
"""
import re
import threading
from contextlib import closing, contextmanager

import datastore
import engine as e
import pool

SIDES = ('debit', 'credit')
# What an administrator can switch off for a subnominal, one by one: it is then left out there. Everything else goes on as before.
SWITCHES = {'reco': 'Reconciliation', 'dash': 'Dashboard', 'home': 'Overview', 'reports': 'Reports'}
FREE = ('sub-movement', 'erase-look', 'erase-apply', 'sub-parts-save', 'side-save', 'side-list', 'sub-add', 'sub-remove', 'account-save', '360-search')  # requests whose sub may belong to the other tab
_here = threading.local()


def prepare(c):
    c.execute("CREATE TABLE IF NOT EXISTS sub_credit(sub TEXT PRIMARY KEY,debit TEXT NOT NULL DEFAULT '',nominal TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID")
    c.execute('CREATE TABLE IF NOT EXISTS sub_credit_log(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,said TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


# ---- the tab a request comes from --------------------------------------------------------------------

def use(side, part=''):
    """The tab this thread works for from now on: debit, credit or '' for both. part: what it works on, of SWITCHES: the subnominals that are
    switched off for it are left out as those of the other tab are."""
    _here.side = side if side in SIDES else ''
    _here.part = part if part in SWITCHES else ''


def part():
    return getattr(_here, 'part', '')


def part_of(op):
    """The part of SWITCHES that a request belongs to, or ''."""
    return ('home' if op == 'overview' else 'dash' if op.startswith('dashboard') else 'reco' if op.startswith('reco-') and op != 'reco-offsets' or op in ('manual-search', 'manual-preview', 'manual-check', 'manual-commit') or op.startswith('manual-suggest')
            else 'reports' if op.startswith(('report-', 'custom-run', 'custom-export', 'dated-', 'period-t', 'period-e')) and op != 'dated-remove' else '')


def off(c, name=None):
    """The subnominals that are switched off for a part, by default the one the thread works on."""
    name = part() if name is None else name
    if not name or not c.execute("SELECT 1 FROM main.sqlite_master WHERE name='sub_off'").fetchone():
        return frozenset()
    return frozenset(r[0] for r in c.execute('SELECT sub FROM main.sub_off WHERE part=?', (name,)))


def refuse(c, sub, name):
    """Refuse a subnominal that is switched off for a part."""
    if sub in off(c, name):
        raise ValueError(f'{sub} is switched off for {SWITCHES[name]}. An administrator can switch it on under Opening & Subnominals.')


@contextmanager
def whole():
    """Within it, both sides, whatever tab the request comes from."""
    was = now(), part()
    use('', was[1])
    try:
        yield
    finally:
        use(*was)


def now():
    return getattr(_here, 'side', '')


def credits(c):
    """{credit subnominal: its debit subnominal, '' for none yet}. c: a connection to the pool."""
    if not c.execute("SELECT 1 FROM main.sqlite_master WHERE name='sub_credit'").fetchone():
        return {}
    return {r[0]: r[1] for r in c.execute('SELECT sub,debit FROM main.sub_credit ORDER BY sub')}


def only(c, column='sub'):
    """SQL that leaves out the subnominals of the other tab, to add to a condition; '' when there is none."""
    side, out = now(), sorted(off(c))
    if out:
        less = f" AND {column} NOT IN ({','.join(f"'{s}'" for s in out)})"
        return less + _tab(c, column, side)
    return _tab(c, column, side)


def _tab(c, column, side):
    if not side:
        return ''
    subs = ','.join(f"'{s}'" for s in credits(c))  # codes: M and digits
    if side == 'debit':
        return f' AND {column} NOT IN ({subs})' if subs else ''
    return f' AND {column} IN ({subs})' if subs else ' AND 1=0'


def mine(c):
    """The subnominals of the tab as a set, or None when nothing is left out."""
    less = off(c)
    if not now() and not less:
        return None
    found = credits(c) if now() else {}
    if now() == 'credit':
        return frozenset(found) - less
    if not found and not less:
        return None
    # Those of the workspace, and others an entry transferred something to.
    tables = [t for t in ('scope', 'subnominal_status', 'entry_transfer') if _has(c, t)]
    every = {r[0] for t in tables for r in c.execute(f'SELECT DISTINCT sub FROM main.{t}')}
    return frozenset(every - found.keys() - less)


def _has(c, *tables):
    return all(c.execute('SELECT 1 FROM main.sqlite_master WHERE name=?', (t,)).fetchone() for t in tables)


def _look(home):
    return datastore.connect(home, 'pool', readonly=True) if datastore.exists(home, 'pool') else pool.db(home)


def allowed(home, given):
    """given (the subnominals of a person, None for all) as far as they belong to the tab."""
    if not now() and not part():
        return given
    with closing(_look(home)) as c:
        some = mine(c)
    return given if some is None else some if given is None else frozenset(given) & some


def check(home, sub):
    """Refuse a subnominal of the other tab."""
    if not now() and not part() or not re.fullmatch(r'\s*M\d+\s*', str(sub or ''), re.I):
        return
    sub = e.normalize_sub(sub)
    with closing(_look(home)) as c:
        credit = sub in credits(c)
        refuse(c, sub, part())
    if credit and now() == 'debit':
        raise ValueError(f'{sub} is a credit subnominal. Open it in the Credit tab.')
    if not credit and now() == 'credit':
        raise ValueError(f'{sub} is not a credit subnominal. Open it in the Debit tab, or declare it as credit under Opening & Subnominals.')


# ---- the switches ----------------------------------------------------------------------------------------

def switches(home):
    """Every subnominal of the workspace with the parts that are switched off for it."""
    with closing(pool.db(home)) as c:
        gone = {}
        if _has(c, 'sub_off'):
            for r in c.execute('SELECT sub,part,actor,at FROM sub_off'):
                gone.setdefault(r['sub'], {})[r['part']] = f'{r["actor"]}, {r["at"][:10]}'
        subs, credit = [r[0] for r in c.execute('SELECT sub FROM scope ORDER BY length(sub),sub')], credits(c)
    return dict(parts=list(SWITCHES.items()), rows=[dict(sub=s, side='credit' if s in credit else 'debit', off=gone.get(s, {})) for s in dict.fromkeys([*subs, *gone])])


def switch(home, subs, name, on, actor):
    """Switch a part on or off for some subnominals."""
    subs = sorted({e.normalize_sub(s) for s in subs})
    if name not in SWITCHES or not subs:
        raise ValueError('Choose a subnominal and what is switched on or off for it.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS sub_off(sub TEXT NOT NULL,part TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(sub,part)) WITHOUT ROWID')
        for s in subs:
            if on:
                c.execute('DELETE FROM sub_off WHERE sub=? AND part=?', (s, name))
            else:
                c.execute('INSERT OR IGNORE INTO sub_off(sub,part,actor) VALUES(?,?,?)', (s, name, actor))
    return f"{', '.join(subs)}: {SWITCHES[name]} switched {'on' if on else 'off'}."


# ---- declaring them ----------------------------------------------------------------------------------

HEAD = ('Subnominal', 'Side', 'Goes with', 'Released to', 'State', 'Set by', 'Set on')
LOG = ('Changed', 'Subnominal', 'Change', 'Reason', 'By')


def listing(home):
    """Every subnominal of the workspace with its side and what it goes with, and the latest changes."""
    import operations
    with closing(pool.db(home)) as c:
        rows = {r['sub']: r for r in c.execute('SELECT * FROM sub_credit')} if _has(c, 'sub_credit') else {}
        log = [list(r) for r in c.execute('SELECT at,sub,said,reason,actor FROM sub_credit_log ORDER BY id DESC LIMIT 20')] if _has(c, 'sub_credit_log') else []
    with whole():
        known = {sub: (active, last) for sub, active, last in operations.registry(home)}
    with_ = {}
    for sub, r in rows.items():
        if r['debit']:
            with_.setdefault(r['debit'], []).append(sub)
    out = []
    for sub in sorted({*known, *rows, *with_}, key=lambda s: (len(s), s)):
        active, last = known.get(sub, (1, None))
        r = rows.get(sub)
        out.append(dict(sub=sub, side='credit' if r else 'debit', other=[r['debit']] if r and r['debit'] else with_.get(sub, []), nominal=r['nominal'] if r else '', last=last or '',
                        active=bool(active), known=sub in known, actor=r['actor'] if r else '', at=str(r['at'])[:16] if r else ''))
    return dict(headers=HEAD, rows=out, log=log, log_headers=LOG)


def save(home, sub, side, debit, nominal, reason, actor):
    """Say that a subnominal is a credit one, with its debit subnominal or without, or that it is a debit one again."""
    from intake import reason_text
    sub, reason = e.normalize_sub(sub), reason_text(reason)
    debit, nominal = e.normalize_sub(debit) if str(debit or '').strip() else '', str(nominal or '').strip()
    if side not in SIDES:
        raise ValueError('Choose Debit or Credit.')
    if nominal and not re.fullmatch(r'\d{3,10}', nominal):
        raise ValueError('Enter the credit nominal as its account number, or leave it blank.')
    if debit == sub:
        raise ValueError('A subnominal cannot go with itself.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        prepare(c)
        old = c.execute('SELECT * FROM sub_credit WHERE sub=?', (sub,)).fetchone()
        if side == 'debit':
            if old is None:
                raise ValueError(f'{sub} is a debit subnominal already.')
            c.execute('DELETE FROM sub_credit WHERE sub=?', (sub,))
            said = 'Debit again' + (f', no longer with {old["debit"]}' if old['debit'] else '')
        else:
            if debit and c.execute('SELECT 1 FROM sub_credit WHERE sub=?', (debit,)).fetchone():
                raise ValueError(f'{debit} is a credit subnominal itself. Choose a debit one.')
            users = [r[0] for r in c.execute('SELECT sub FROM sub_credit WHERE debit=? ORDER BY sub', (sub,))]
            if users:
                raise ValueError(f'{sub} is the debit subnominal of {", ".join(users)}. Change that first.')
            if old is not None and (old['debit'], old['nominal']) == (debit, nominal):
                raise ValueError('Nothing changed.')
            c.execute('INSERT OR REPLACE INTO sub_credit(sub,debit,nominal,actor) VALUES(?,?,?,?)', (sub, debit, nominal, actor))
            said = f'Credit{" of " + nominal if nominal else ""}, ' + (f'goes with {debit}' if debit else 'not linked to a debit subnominal yet')
        c.execute('INSERT INTO sub_credit_log(sub,said,reason,actor) VALUES(?,?,?,?)', (sub, said, reason, actor))
    return f'{sub}: {said[0].lower() + said[1:]}.'
