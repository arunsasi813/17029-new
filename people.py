"""Names of the people who use the workspace.

Every record keeps the Windows account that made it. On first use the app asks for a name; from
then on screens, exports and the Users & locks panel show the name with the account. Names are kept
once per user in the access database, so every PC of a shared workspace shows the same ones.
"""
import re
from contextlib import closing

import datastore

ACCOUNT_HEAD = re.compile(r'(?i)^(account|local account|actor|user|by|uploaded by|saved by|changed by|loaded by|split by|reopened by|made by)$')
MAX = 60
_names = {}


def key(account):
    """The user name without its domain: records hold both DOMAIN\\user and user."""
    return str(account or '').strip().replace('/', '\\').rsplit('\\', 1)[-1].casefold()


def clean(name):
    name = ' '.join(str(name or '').split())
    if not 2 <= len(name) <= MAX or not any(ch.isalpha() for ch in name) or any(ch in '<>"\\/|;=' or ord(ch) < 32 for ch in name):
        raise ValueError(f'Enter your name with 2 to {MAX} letters, for example Priya Nair.')
    return name


def load(home):
    """Read the names; they are used by show() until the next call."""
    global _names
    if not datastore.exists(home, 'access'):
        return {}
    with closing(datastore.connect(home, 'access')) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='person'").fetchone():
            _names = {}
        else:
            _names = {r[0]: r[1] for r in c.execute('SELECT account,name FROM person')}
    return dict(_names)


def put(c, account, name):
    """Within a save on the access database: the name of a user."""
    c.execute('CREATE TABLE IF NOT EXISTS person(account TEXT PRIMARY KEY,name TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute('INSERT INTO person(account,name) VALUES(?,?) ON CONFLICT(account) DO UPDATE SET name=excluded.name,at=CURRENT_TIMESTAMP', (key(account), clean(name)))


def save(home, account, name):
    name = clean(name)
    with closing(datastore.connect(home, 'access')) as c, c:
        c.execute('BEGIN IMMEDIATE')
        put(c, account, name)
    load(home)
    return name


def mine(home, account):
    names = load(home)
    return dict(account=account, name=names.get(key(account), ''), names=names)


def show(account):
    """'Priya Nair (user)', or the account when no name is known."""
    name = _names.get(key(account))
    return f'{name} ({key(account)})' if name else str(account or '')
