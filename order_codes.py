"""The order code of a pool line, for debit and credit subnominals.

It comes with the receivables breakup file, in a column of its own that may be missing or partly empty. It can be given or changed later: by
loading the same file again with the column, with the list for comments and final remarks (notes.py), on the screen when a receivable is split,
or for one line. It is information: no amount and no match depends on it. It is kept by the ID of the line, so it stays with the line when
that is reconciled, reopened, packed into a file or carried into another financial year.
"""
import getpass
import json
import re

import wildcard

NAME = 'Order code'
HEADS = ('order code', 'ordercode', 'order codes', 'order no', 'order no.', 'order number', 'order id', 'order reference', 'order ref', 'order')
LONGEST = 60


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS order_code(line_uid TEXT PRIMARY KEY,code TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID')
    c.execute('CREATE INDEX IF NOT EXISTS order_code_at ON order_code(code)')


def is_head(text):
    return ' '.join(str(text or '').replace('_', ' ').split()).casefold() in HEADS


def clean(value):
    """An order code as it is kept: plain text of one line. A whole number from Excel has no decimals."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = ' '.join(str('' if value is None else value).split()).upper()
    if len(text) > LONGEST or re.search(r'[\x00-\x1f\ud800-\udfff]', text):
        raise ValueError(f'An order code has at most {LONGEST} characters.')
    return text


def of(c, uids):
    """{Line ID: order code} for some lines."""
    uids = list(uids)
    return dict(c.execute('SELECT line_uid,code FROM order_code WHERE line_uid IN (SELECT value FROM json_each(?))', (json.dumps(uids),)).fetchall()) if uids else {}


def put(c, codes, actor='', source=''):
    """Within a save: {Line ID: order code}, '' to take it away. Returns how many changed. The change goes into the history of the line."""
    now, changed = of(c, codes), 0
    actor = actor or getpass.getuser()
    for uid, code in codes.items():
        code, was = clean(code), now.get(uid, '')
        if code == was:
            continue
        if code:
            c.execute('INSERT INTO order_code(line_uid,code,actor) VALUES(?,?,?) ON CONFLICT(line_uid) DO UPDATE SET code=excluded.code,actor=excluded.actor,at=CURRENT_TIMESTAMP', (uid, code, actor))
        else:
            c.execute('DELETE FROM order_code WHERE line_uid=?', (uid,))
        if source and (was or source != 'Receivables breakup'):  # what a line came with is no change of it
            c.execute('INSERT INTO annotation_audit(line_uid,actor,source,before_json,after_json) VALUES(?,?,?,?,?)', (uid, actor, source, json.dumps(dict(order=was)), json.dumps(dict(order=code))))
        changed += 1
    return changed


def inherit(c, parent, children):
    """The parts of a split line have its order code, unless they got one of their own."""
    r = c.execute('SELECT code,actor FROM order_code WHERE line_uid=?', (parent,)).fetchone()
    if r:
        c.executemany('INSERT OR IGNORE INTO order_code(line_uid,code,actor) VALUES(?,?,?)', ((u, r[0], r[1]) for u in children))


def condition(text, line='line_uid'):
    """(SQL, arguments) of the lines with an order code, whole or with wildcards; ('', []) without one."""
    text = wildcard.clean(text)
    if not text:
        return '', []
    found, args = wildcard.match('code', text) if wildcard.used(text) else ('code=?', [text.upper()])
    return f' AND {line} IN (SELECT line_uid FROM main.order_code WHERE {found})', args


# ---- in SQL. {0}: the Line ID

SQL = "coalesce((SELECT oc.code FROM main.order_code oc WHERE oc.line_uid={0}),'')"
FILED = "coalesce((SELECT oc.code FROM order_of oc WHERE oc.uid={0}),'')"  # on the closed lines in files, after filed()


def filed(c, lines):
    """Give the lines in files (linefiles.Lines) the order codes, for SQL with FILED."""
    import linefiles
    lines.db.execute('CREATE OR REPLACE TABLE order_of(uid VARCHAR, code VARCHAR)')
    rows = c.execute('SELECT line_uid,code FROM main.order_code')
    while batch := rows.fetchmany(50000):
        (a, uids), (b, codes) = linefiles.many(r[0] for r in batch), linefiles.many(r[1] for r in batch)
        lines.db.execute(f'INSERT INTO order_of SELECT {a}, {b}', [uids, codes])


# ---- the receivables breakup file ----------------------------------------------------------------------

def later(home, c, groups, sub='', period='', actor=''):
    """Within a save: codes of a breakup file for lines that have their documents already. groups: {invoice: {document, its last ten digits:
    order code}}. Returns how many changed."""
    import closed
    if not groups:
        return 0
    want, invoices = {}, sorted(groups)
    with closed.Closed(home, c) as files:
        if files.any:
            files.find(closed.SPEC.among('inv', invoices))
        for r in c.execute("SELECT line_uid,inv,doc,sub,period FROM item WHERE inv IN (SELECT value FROM json_each(?)) AND doc<>'' AND branch='Receivables' AND state IN ('open','offset')", (json.dumps(invoices),)):
            code = groups[r[1]].get(r[2][-10:])
            if code and sub in ('', r[3]) and period in ('', r[4]):
                want[r[0]] = code
    return put(c, want, actor, 'Receivables breakup')
