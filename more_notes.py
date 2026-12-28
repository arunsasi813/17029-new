"""Additional comments and Additional notes: two more texts of a pool line, beside its comment, final remarks and notes.

Free text, as the comment and the notes. They are kept by the ID of the line, like its order code (order_codes.py), so they stay with the line
when that is split, reconciled, reopened, packed into a file or carried into another financial year. Only lines that have one take space.
"""
import getpass
import json
import re

HEAD = {'comment2': 'Additional comments', 'notes2': 'Additional notes'}
FIELDS = tuple(HEAD)
NAMES = tuple(HEAD.values())
HEADS = {'comment2': ('additional comments', 'additional comment', 'comment 2', 'comments 2', 'more comments'), 'notes2': ('additional notes', 'additional note', 'note 2', 'notes 2', 'more notes')}
TABLE = 'line_more'
LONGEST = 2000


def prepare(c):
    c.execute(f"CREATE TABLE IF NOT EXISTS {TABLE}(line_uid TEXT PRIMARY KEY,comment2 TEXT NOT NULL DEFAULT '',notes2 TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID")


def clean(value):
    text = str('' if value is None else value).strip()
    if len(text) > LONGEST or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', text):
        raise ValueError(f'Use plain text, at most {LONGEST:,} characters per field.')
    return text


def of(c, uids):
    """{Line ID: {comment2, notes2}} of the lines that have one of them."""
    uids = list(uids)
    return {r[0]: dict(comment2=r[1], notes2=r[2]) for r in c.execute(f'SELECT line_uid,comment2,notes2 FROM {TABLE} WHERE line_uid IN (SELECT value FROM json_each(?))', (json.dumps(uids),))} if uids else {}


NONE = dict.fromkeys(FIELDS, '')


def put(c, texts, actor='', source=''):
    """Within a save: {Line ID: {field: text}}, '' to take it away. Returns how many lines changed. The change goes into the history of the line."""
    now, changed = of(c, texts), 0
    actor = actor or getpass.getuser()
    for uid, given in texts.items():
        was = now.get(uid, NONE)
        new = {**was, **{k: clean(given[k]) for k in FIELDS if k in given}}
        if new == was:
            continue
        if any(new.values()):
            c.execute(f'INSERT INTO {TABLE}(line_uid,comment2,notes2,actor) VALUES(?,?,?,?) ON CONFLICT(line_uid) DO UPDATE SET comment2=excluded.comment2,notes2=excluded.notes2,actor=excluded.actor,at=CURRENT_TIMESTAMP',
                      (uid, new['comment2'], new['notes2'], actor))
        else:
            c.execute(f'DELETE FROM {TABLE} WHERE line_uid=?', (uid,))
        if source:
            some = [k for k in FIELDS if new[k] != was[k]]
            c.execute('INSERT INTO annotation_audit(line_uid,actor,source,before_json,after_json) VALUES(?,?,?,?,?)', (uid, actor, source, json.dumps({k: was[k] for k in some}), json.dumps({k: new[k] for k in some})))
        changed += 1
    return changed


def inherit(c, parent, children):
    """The parts of a split line have its texts, unless they got their own."""
    r = c.execute(f'SELECT comment2,notes2,actor FROM {TABLE} WHERE line_uid=?', (parent,)).fetchone()
    if r:
        c.executemany(f'INSERT OR IGNORE INTO {TABLE}(line_uid,comment2,notes2,actor) VALUES(?,?,?,?)', ((u, *r) for u in children))


# ---- in SQL. {0}: the Line ID

SQL = tuple(f"coalesce((SELECT mn.{k} FROM main.{TABLE} mn WHERE mn.line_uid={{0}}),'')" for k in FIELDS)
FILED = tuple(f"coalesce((SELECT mn.{k} FROM more_of mn WHERE mn.uid={{0}}),'')" for k in FIELDS)  # on the closed lines in files, after filed()


def sql(line):
    return tuple(x.format(line) for x in SQL)


def in_files(line):
    return tuple(x.format(line) for x in FILED)


def filed(c, lines):
    """Give the lines in files (linefiles.Lines) these texts, for SQL with FILED."""
    import linefiles
    lines.db.execute('CREATE OR REPLACE TABLE more_of(uid VARCHAR, comment2 VARCHAR, notes2 VARCHAR)')
    rows = c.execute(f'SELECT line_uid,comment2,notes2 FROM main.{TABLE}')
    while batch := rows.fetchmany(20000):
        parts = [linefiles.many(r[i] for r in batch) for i in range(3)]
        lines.db.execute(f'INSERT INTO more_of SELECT {",".join(p[0] for p in parts)}', [p[1] for p in parts])
