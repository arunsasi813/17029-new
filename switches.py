"""What is switched on or off for everyone in the workspace, by an administrator or, for ENTRIES, by who may work with entries.

The last row of a name counts. A name without a row is as NAMES says.
"""
from contextlib import closing

import pool

# name: (what it is, on without a word)
NAMES = {
    'auto-remarks': ('Final remarks from the next month tag, after each next month tagging', False),
    'auto-remarks-linked': ('A linked ticket in the next month counts as a next month tag for this', False),
    'shared-tags': ('Tags shared with the other subnominals of a document', True),
    'dash-comments': ('Comments under each final remark on the Dashboard', False),
    'entry-keep': ('Lines of an entry are kept for its posting', True),
    'entry-currency': ('Exchange is posted by currency, with a reconciliation code of its own', True),
    'entry-allocate': ('Allocation: the other subnominal keeps its lines for a transfer', True),
    'entry-allocate-auto': ('Allocation: a line with exactly the amount is kept without asking', True),
}
ENTRIES = tuple(n for n in NAMES if n.startswith('entry-'))  # under Entries > Options
TABLE = 'workspace_switch'


def prepare(c):
    c.execute(f'CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY,name TEXT NOT NULL,active INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def state(c):
    """{name: whether it is on}"""
    said = dict(c.execute(f'SELECT name,active FROM {TABLE} WHERE id IN (SELECT max(id) FROM {TABLE} GROUP BY name)'))
    return {name: bool(said.get(name, usual)) for name, (_, usual) in NAMES.items()}


def on(c, name):
    return state(c)[name]


def read(home, names=None):
    """names: only these; without them the ones an administrator switches."""
    names = names or [n for n in NAMES if n not in ENTRIES]
    with closing(pool.db(home)) as c:
        history = [[NAMES[n][0], 'On' if a else 'Off', actor, at[:16]] for n, a, actor, at in c.execute(f'SELECT name,active,actor,at FROM {TABLE} ORDER BY id DESC LIMIT 400') if n in names][:20]
        return dict(on=state(c), history=history, names={n: NAMES[n][0] for n in names})


def save(home, name, active, actor, names=None):
    if name not in (names or [n for n in NAMES if n not in ENTRIES]) or str(active) not in ('0', '1'):
        raise ValueError('Choose one of the listed switches.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if on(c, name) != (str(active) == '1'):
            c.execute(f'INSERT INTO {TABLE}(name,active,actor) VALUES(?,?,?)', (name, int(active), actor))
    return read(home, names)
