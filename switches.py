"""What an administrator switches on or off for everyone in the workspace.

The last row of a name counts. A name without a row is as NAMES says.
"""
from contextlib import closing

import pool

# name: (what it is, on without a word)
NAMES = {
    'auto-remarks': ('Final remarks from the next month tag, after each next month tagging', False),
    'auto-remarks-linked': ('A linked ticket in the next month counts as a next month tag for this', False),
    'shared-tags': ('Tags shared with the other subnominals of a document', True),
}
TABLE = 'workspace_switch'


def prepare(c):
    c.execute(f'CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY,name TEXT NOT NULL,active INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def state(c):
    """{name: whether it is on}"""
    said = dict(c.execute(f'SELECT name,active FROM {TABLE} WHERE id IN (SELECT max(id) FROM {TABLE} GROUP BY name)'))
    return {name: bool(said.get(name, usual)) for name, (_, usual) in NAMES.items()}


def on(c, name):
    return state(c)[name]


def read(home):
    with closing(pool.db(home)) as c:
        history = [[NAMES[n][0], 'On' if a else 'Off', actor, at[:16]] for n, a, actor, at in c.execute(f'SELECT name,active,actor,at FROM {TABLE} ORDER BY id DESC LIMIT 20') if n in NAMES]
        return dict(on=state(c), history=history)


def save(home, name, active, actor):
    if name not in NAMES or str(active) not in ('0', '1'):
        raise ValueError('Choose one of the listed switches.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if on(c, name) != (str(active) == '1'):
            c.execute(f'INSERT INTO {TABLE}(name,active,actor) VALUES(?,?,?)', (name, int(active), actor))
    return read(home)
