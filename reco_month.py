"""Which month of each subnominal was reconciled last, and which subnominals have to be reconciled first.

When the exceptions of a month are added to the Exception Pool, the reconciliation by document comes first: until then computations,
accounts and entries work on lines that clear each other. Every such run is noted with the latest month the pool had then (note(), within the
save of offsets.generate). A subnominal is due when its pool has a later month than that, and something in it nets to 0.00 by document.

Of the time before this was noted, a reconciliation on or after the day the month was added counts as the run.
"""
from contextlib import closing

import offsets
import sides

TABLE = 'reco_run'
PART = 'reco.document'  # of the app, that a person needs to run it


def schema(c):
    c.execute(f'CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,period TEXT NOT NULL,documents INTEGER NOT NULL,proposals INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute(f'CREATE INDEX IF NOT EXISTS reco_run_sub ON {TABLE}(sub,id)')


def note(c, sub, period, documents, proposals, actor):
    """Within the save of a reconciliation by document."""
    c.execute(f'INSERT INTO {TABLE}(sub,period,documents,proposals,actor) VALUES(?,?,?,?,?)', (sub, period, documents, proposals, actor))


def listing(c, subs):
    """{subnominal: dict(month: the latest in the pool, added: when, done: the month reconciled last or '', at, by, later: whether a month
    was added since)} of these subnominals."""
    subs, marks = list(subs), ','.join('?' * len(subs))
    runs = {r[0]: r[1:] for r in c.execute(f'SELECT sub,period,at,actor FROM {TABLE} WHERE id IN (SELECT max(id) FROM {TABLE} WHERE sub IN ({marks}) GROUP BY sub)', subs)}
    old = {r[0]: r[1:] for r in c.execute(f'SELECT sub,max(day),actor FROM offset_batch WHERE sub IN ({marks}) GROUP BY sub', subs)}
    out = {}
    for sub, last, added in c.execute(f'SELECT s.sub,s.last,(SELECT r.at FROM release r WHERE r.sub=s.sub AND r.period=s.last) FROM scope s WHERE s.sub IN ({marks})', subs):
        done, at, by = runs.get(sub, ('', '', ''))
        if not done and sub in old:
            at, by = old[sub]
            released = [r[0] for r in c.execute('SELECT period FROM release WHERE sub=? AND substr(at,1,10)<=? ORDER BY period DESC LIMIT 1', (sub, at))]
            done = released[0] if released else '' if added else last
        # Without a release there is only the opening: nothing was added yet.
        out[sub] = dict(month=last, added=(added or '')[:16], done=done, at=(at or '')[:16], by=by or '', later=bool(added) and done < last)
    return out


def due(home, allowed=None):
    """[dict(sub, side, month, added, done, ready: documents that net to 0.00)] of the subnominals that are to be reconciled first. allowed: of the reader."""
    import dashboard
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        off = sides.off(c, 'reco')
        subs = [r[0] for r in c.execute('SELECT sub FROM scope WHERE active=1 ORDER BY length(sub),sub') if (allowed is None or r[0] in allowed) and r[0] not in off]
        rows = {s: x for s, x in listing(c, subs).items() if x['later']}
        if not rows:  # as nearly always: only now is it worth looking into the lines
            return []
        with dashboard._Open(dashboard._facts(home, c), list(rows)) as here:
            found = dashboard.ready(here)
        credit = sides.credits(c)
    ready = {s: sum(found[s][k] for k in ('one', 'others', 'pairs')) for s in found}
    return [dict(sub=s, side='credit' if s in credit else 'debit', month=x['month'], added=x['added'], done=x['done'], ready=ready[s]) for s, x in rows.items() if ready.get(s)]

