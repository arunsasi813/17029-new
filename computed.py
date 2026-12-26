"""When each computation of a subnominal was made last, by whom, and what it was made from.

reissue: the original ticket of the open lines (tickets.py). next: whether they are in the files of the next month (related.py). registers: what
the registers hold for them (register_values.py). others: what other subnominals have open for them (other_subs.py). Each writes its line in
the same save as its result, so that the screen Computations (computations.py) says how things stand on every PC.
"""
import json
from datetime import datetime, timezone

KINDS = ('reissue', 'next', 'registers', 'others')


def prepare(c):
    """at: in UTC. month: the one that was asked for, '' for all. last: the newest line of the pool then. uses: what it was made from, for
    saying what changed later."""
    c.execute('CREATE TABLE IF NOT EXISTS computed(kind TEXT NOT NULL,sub TEXT NOT NULL,at TEXT NOT NULL,actor TEXT NOT NULL,month TEXT NOT NULL,last INTEGER NOT NULL,said TEXT NOT NULL,uses TEXT NOT NULL,'
              'PRIMARY KEY(kind,sub)) WITHOUT ROWID')


def note(c, kind, sub, actor, said, month='', uses=None, last=None):
    """Within the save of a computation."""
    if last is None:
        last = c.execute('SELECT coalesce(max(id),0) FROM item').fetchone()[0]
    c.execute('INSERT OR REPLACE INTO computed VALUES(?,?,?,?,?,?,?,?)', (kind, sub, datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M'), actor, month, last, said, json.dumps(uses or {}, sort_keys=True)))


def local(at):
    """A time of the table as the clock of this PC shows it."""
    return datetime.fromisoformat(at).replace(tzinfo=timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M')


def rows(c):
    """{(kind, subnominal): row}."""
    return {(r['kind'], r['sub']): r for r in c.execute('SELECT * FROM computed')}
