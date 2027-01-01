"""Layouts of the Exception Pool: which columns it shows, in which order and under which headings, on the screen and in its Excel file.

A layout belongs to who made it. It can be shown to everyone, who can then use it or copy it but not change it. Which one counts for a person is their own
choice; without one the default an administrator set for everyone; without that the columns as delivered. A layout of the screen also says by which
columns the list can be filtered; one of the Excel file, where the values of the registers go (REGISTERS) and which of them.

A layout of the Excel file can also have columns with a fixed text of one's own (TEXT): a heading, and the same text on every line, or none for a column to fill in by hand.
They are kept beside the columns, with their place, so that an earlier version of the app leaves them out and reads the rest.

COLUMNS names each column by a key. A layout keeps the keys, and a heading only where somebody changed it, so that a new version can add columns.
"""
import json
from contextlib import closing

import allocations
import common_id
import issue_groups
import more_notes
import offsets
import register_values
import related
import shared_tags

WARNING = 'Registers are for information purposes only and should not be used for tagging without review.'
KINDS = {'excel': 'Excel file', 'screen': 'Screen'}
# key: (heading in the Excel file, heading on the screen); '' where it is not offered
COLUMNS = {
    'id': ('Item ID', 'ID'), 'sub': ('Subnominal', 'Subnominal'), 'period': ('Period', 'Period'), 'doc': ('Document', 'Document number'), 'tag': ('Sale / Refund', 'Sale / Refund'), 'branch': ('Branch', 'Branch'),
    'ofdoc': ('OF DOC', 'OF DOC'), 'inv': ('Invoice', 'Invoice number'), 'ccy': ('Currency', 'Currency'), 'fc': ('Entered Value', 'Entered value'), 'aed': ('Accounted AED', 'Accounted AED'), 'gl': ('OF GL Date', 'OF GL Date'),
    'state': ('State', 'Status'), 'filename': ('Source file', ''), 'line': ('Source line', ''), 'case': ('Reconciliation ID', ''), 'uid': ('Line ID', 'Line ID'), 'common': (common_id.NAME, common_id.NAME),
    'comment': ('Comment', 'Comment'), 'remarks': ('Final remarks', 'Final remarks'), 'review': ('', 'Review comment'), 'notes': ('Notes', 'Notes'), 'original': ('Original Document', 'Original ticket'), 'nextflag': ('Next month', 'Next month'),
    'next': ('Next month coverage', 'Next month coverage'), 'source': ('Next month source', 'Next month source'), 'linked': (related.LINKED_NAME, 'Next month linked ticket'), 'account': ('Account', 'Account'), 'entry': ('Entry', 'Entry'),
    'order': ('Order code', 'Order code'), 'comment2': (more_notes.NAMES[0], more_notes.NAMES[0]), 'notes2': (more_notes.NAMES[1], more_notes.NAMES[1]), 'shared': (shared_tags.NAME, 'Tag of other subnominals'),
    'taken': (allocations.NAME, 'From other subnominals'), 'issue': (issue_groups.NAME, 'Issue group'), 'files': ('', 'Files'), 'age': ('Age', ''),
}
USUAL = [k for k, (excel, _) in COLUMNS.items() if excel and k != 'age']  # the Excel file as delivered; the last three only when a line has one
MAYBE = ('shared', 'taken', 'issue')
# what the list can be filtered by, beside the fields that are always there
FILTERS = ('tag', 'branch', 'inv', 'ofdoc', 'ccy', 'fc', 'aed', 'gl', 'uid', 'common', 'comment', 'remarks', 'review', 'notes', 'comment2', 'notes2', 'original', 'next', 'source', 'account', 'entry', 'shared', 'order')
FIELDS = ('sub', 'period', 'doc', 'remark', 'account', 'order')  # the fields of the screen as delivered
REGISTERS = {'beside': 'Beside the columns', 'sheet': 'On a sheet of their own', 'none': 'Left out'}
NAME, HEAD = 60, 60  # letters
TEXT, TEXTS, LONG = 'text', 20, 250  # the key of a column with a fixed text in the order of a layout: [TEXT, heading, text]; how many; letters of the text


def prepare(c):
    c.execute("CREATE TABLE IF NOT EXISTS pool_layout(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,name TEXT NOT NULL,owner TEXT NOT NULL,shared INTEGER NOT NULL DEFAULT 0,spec TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.execute("CREATE TABLE IF NOT EXISTS pool_layout_use(kind TEXT NOT NULL,person TEXT NOT NULL,layout INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(kind,person)) WITHOUT ROWID")


def _key(account):
    return str(account or '').replace('/', '\\').split('\\')[-1].lower()


def offered(kind):
    """[[key, usual heading]] of a kind, in the order as delivered."""
    return [[k, names[0 if kind == 'excel' else 1]] for k, names in COLUMNS.items() if names[0 if kind == 'excel' else 1]]


def registers(hide=()):
    """[[key, heading]] of the values of the registers that can come into the Excel file."""
    return [[key, name] for _, some in register_values.columns(hide) for key, name, _ in some]


def clean(kind, spec):
    """A layout as it is kept: dict(columns: [[key, own heading or '']]), and for the screen filters, for the Excel file registers and values."""
    if kind not in KINDS or not isinstance(spec, dict):
        raise ValueError('Choose a layout of the screen or of the Excel file.')

    def listed(some, known, what):
        out, seen = [], set()
        for x in some if isinstance(some, list) else ():
            key, head = (x[0], ' '.join(str(x[1] or '').split())) if isinstance(x, list) and len(x) == 2 else (None, '')
            if key not in known or key in seen:
                raise ValueError(f'One of the {what} is not known, or there twice. Open the layout again.')
            if len(head) > HEAD:
                raise ValueError(f'A heading has at most {HEAD} characters.')
            seen.add(key)
            out.append([key, '' if head == known[key] else head])
        return out
    known = dict(offered(kind))
    order = [x for x in spec.get('columns') or ()] if isinstance(spec.get('columns'), list) else []
    own = lambda x: isinstance(x, list) and len(x) == 3 and x[0] == TEXT
    columns, texts = listed([x for x in order if not own(x)], known, 'columns'), []
    for at, x in enumerate(order):
        if own(x):
            head, text = (' '.join(str(v or '').split()) for v in x[1:])
            if not head or len(head) > HEAD or len(text) > LONG:
                raise ValueError(f'A column with a fixed text needs a heading of at most {HEAD} characters, and its text has at most {LONG}.')
            texts.append([at, head, text])
    if texts and kind != 'excel':
        raise ValueError('Only the Excel file can have columns with a fixed text.')
    if len(texts) > TEXTS:
        raise ValueError(f'At most {TEXTS} columns can have a fixed text.')
    if not columns:
        raise ValueError('Choose at least one column.')
    heads = [*(h or known[k] for k, h in columns), *(head for _, head, _ in texts)]
    if kind == 'screen':
        filters = [f for f in spec.get('filters') or () if f in FILTERS or f in FIELDS]
        return dict(columns=columns, filters=list(dict.fromkeys(filters)))
    where = spec.get('registers') or 'beside'
    if where not in REGISTERS:
        raise ValueError('Choose where the values of the registers go.')
    values = None if spec.get('values') is None else listed(spec['values'], dict(registers()), 'register values')
    if where == 'beside':
        names = dict(registers())
        heads += [h or names[k] for k, h in (values if values is not None else [[k, ''] for k in names])]
    twice = [h for h in heads if [x.casefold() for x in heads].count(h.casefold()) > 1]
    if twice:
        raise ValueError(f'Two columns are called "{twice[0]}". Give each its own heading.')
    return dict(columns=columns, registers=where, values=values, **(dict(texts=texts) if texts else {}))


def ordered(spec):
    """The columns of a layout in their order, [key, own heading] and [TEXT, heading, text]."""
    out = [list(x) for x in spec['columns']]
    for at, head, text in spec.get('texts') or ():
        out.insert(at, [TEXT, head, text])
    return out


def _uses(c, kind):
    return dict(c.execute('SELECT person,layout FROM pool_layout_use WHERE kind=?', (kind,)).fetchall())


def chosen(c, kind, actor):
    """The layout that counts for a person: dict(id, name, spec), or None for the columns as delivered."""
    uses = _uses(c, kind)
    for person in (_key(actor), ''):
        ident = uses.get(person)
        if ident == 0:  # chosen: as delivered
            return None
        r = c.execute('SELECT * FROM pool_layout WHERE id=? AND kind=?', (ident, kind)).fetchone() if ident else None
        if r:
            return dict(id=r['id'], name=r['name'], spec=json.loads(r['spec']))
    return None


def find(c, kind, ident, actor):
    """A layout by its ID as somebody asks for it: their own, or one that is shown to everyone."""
    r = c.execute('SELECT * FROM pool_layout WHERE id=? AND kind=?', (int(ident or 0), kind)).fetchone()
    if r is None or not r['shared'] and _key(r['owner']) != _key(actor) and _uses(c, kind).get('') != r['id']:
        raise ValueError('This layout is not there any more. Choose another one.')
    return dict(id=r['id'], name=r['name'], spec=json.loads(r['spec']))


def _open(spec):
    """A layout as the screen has it: with the fixed texts among its columns."""
    return {**{k: v for k, v in spec.items() if k != 'texts'}, 'columns': ordered(spec)}


def listing(home, kind, actor, hide=()):
    if kind not in KINDS:
        raise ValueError('Choose a layout of the screen or of the Excel file.')
    with closing(offsets.connect(home)) as c:
        uses, now = _uses(c, kind), chosen(c, kind, actor)
        rows = [dict(id=r['id'], name=r['name'], owner=r['owner'], shared=bool(r['shared']), mine=_key(r['owner']) == _key(actor), all=uses.get('') == r['id'], spec=_open(json.loads(r['spec'])))
                for r in c.execute('SELECT * FROM pool_layout WHERE kind=? ORDER BY name COLLATE NOCASE,id', (kind,)) if r['shared'] or _key(r['owner']) == _key(actor) or uses.get('') == r['id']]
    out = dict(kind=kind, rows=rows, now=now['id'] if now else 0, own=_key(actor) in uses, everyone=uses.get('', 0), columns=offered(kind))
    if kind == 'excel':
        out.update(usual=USUAL, maybe=MAYBE, registers=[[k, v] for k, v in REGISTERS.items()], values=registers(hide), warning=WARNING)
    else:
        out.update(filters=[[k, COLUMNS[k][1]] for k in FILTERS], fields=FIELDS)
    return out


def save(home, q, actor, admin):
    """Keep a layout: a new one, or (id) one that is there. use: me or all, to have it count at once. Returns its ID."""
    kind, name = q.get('kind'), ' '.join(str(q.get('name') or '').split())
    spec, shared = clean(kind, json.loads(q.get('spec') or '{}')), q.get('shared') == '1' or q.get('use') == 'all'
    if not name or len(name) > NAME:
        raise ValueError(f'Give the layout a name of at most {NAME} characters.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        ident = int(q.get('id') or 0)
        r = c.execute('SELECT * FROM pool_layout WHERE id=? AND kind=?', (ident, kind)).fetchone() if ident else None
        if ident and r is None:
            raise ValueError('This layout is not there any more. Save it as a new one.')
        if r and _key(r['owner']) != _key(actor) and not admin:
            raise ValueError('Only who made this layout can change it. Save yours under another name.')
        same = c.execute('SELECT id FROM pool_layout WHERE kind=? AND name=? COLLATE NOCASE AND lower(owner)=lower(?) AND id<>?', (kind, name, r['owner'] if r else actor, ident)).fetchone()
        if same:
            raise ValueError(f'You have a layout "{name}" already. Change that one, or choose another name.')
        if r:
            c.execute('UPDATE pool_layout SET name=?,shared=?,spec=?,at=CURRENT_TIMESTAMP WHERE id=?', (name, int(shared), json.dumps(spec), ident))
        else:
            ident = c.execute('INSERT INTO pool_layout(kind,name,owner,shared,spec) VALUES(?,?,?,?,?)', (kind, name, actor, int(shared), json.dumps(spec))).lastrowid
        if q.get('use'):
            _use(c, kind, ident, q['use'], actor, admin)
    return dict(layout=ident)


def _use(c, kind, ident, scope, actor, admin):
    if scope not in ('me', 'all'):
        raise ValueError('Choose whether it counts for you or for everyone.')
    if scope == 'all' and not admin:
        raise ValueError('Only an administrator can set the default for everyone.')
    c.execute('INSERT INTO pool_layout_use(kind,person,layout,actor) VALUES(?,?,?,?) ON CONFLICT(kind,person) DO UPDATE SET layout=excluded.layout,actor=excluded.actor,at=CURRENT_TIMESTAMP', (kind, '' if scope == 'all' else _key(actor), ident, actor))


def use(home, q, actor, admin):
    """Have a layout count for a person or for everyone. layout: its ID, 0 for the columns as delivered, '' for a person to follow the default again."""
    kind, ident, scope = q.get('kind'), str(q.get('layout', '')), q.get('use') or 'me'
    if kind not in KINDS:
        raise ValueError('Choose a layout of the screen or of the Excel file.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if ident == '':
            c.execute('DELETE FROM pool_layout_use WHERE kind=? AND person=?', (kind, _key(actor)))
        else:
            if int(ident):
                find(c, kind, ident, actor)
                if scope == 'all':
                    c.execute('UPDATE pool_layout SET shared=1 WHERE id=?', (int(ident),))
            _use(c, kind, int(ident), scope, actor, admin)
    return dict(done=True)


def remove(home, ident, actor, admin):
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = c.execute('SELECT * FROM pool_layout WHERE id=?', (int(ident or 0),)).fetchone()
        if r is None:
            raise ValueError('This layout is not there any more.')
        if _key(r['owner']) != _key(actor) and not admin:
            raise ValueError('Only who made this layout can remove it.')
        c.execute('DELETE FROM pool_layout_use WHERE layout=?', (r['id'],))
        c.execute('DELETE FROM pool_layout WHERE id=?', (r['id'],))
    return dict(done=True)


# ---- filters -----------------------------------------------------------------------------------------

def where(c, given, line='id'):
    """(SQL beginning with AND, arguments) of filters {key of FILTERS: text}: each a part of what the column shows, as in Manual Reco."""
    import operations
    given = {k: ' '.join(str(v or '').split()) for k, v in (given or {}).items()}
    given = {k: v for k, v in given.items() if v}
    if not given:
        return '', []
    if set(given) - set(FILTERS) or any(len(v) > 500 for v in given.values()):
        raise ValueError('Choose one of the listed columns to filter by.')
    named, parts, args = operations.columns(c), [], []
    for k, text in given.items():
        sql, extra = operations._filter(k, named[k], text, False)
        parts.append(sql)
        args += extra
    return f" AND {line} IN (SELECT i.id FROM item i WHERE i.state IN ('open','pending') AND {' AND '.join(parts)})", args


def asked(q):
    """The filters of a request: q['more'] as JSON."""
    try:
        given = json.loads(q.get('more') or '{}')
    except ValueError:
        given = None
    if not isinstance(given, dict):
        raise ValueError('Enter the filters again.')
    return given


def _admin(perms):
    return perms['level'] == 'admin'


OPS = {
    'pool-layout-list': lambda b, q, perms, allowed: listing(b._data, q.get('kind'), b._actor, _hide(perms)),
    'pool-layout-save': lambda b, q, perms, allowed: save(b._data, q, b._actor, _admin(perms)),
    'pool-layout-use': lambda b, q, perms, allowed: use(b._data, q, b._actor, _admin(perms)),
    'pool-layout-remove': lambda b, q, perms, allowed: remove(b._data, q.get('layout'), b._actor, _admin(perms)),
}


def _hide(perms):
    import entry_ops
    return entry_ops.beside(perms) or ()
