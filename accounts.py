"""Accounts for entries, the list of final remarks, the list of subnominals and the layout of the entry file.

An administrator keeps them on the Accounts & final remarks screen:

  accounts     what an open exception line can be taken to: RAF, LG, Revenue, Exchange, another
               subnominal ... each with the nominal, subnominal and cost centre the entry posts to
  remarks      the texts every Final remarks drop-down offers; only these, and texts that start as a link of
               review.py says, can be given to a line. The five review comments are always among them
  subnominals  the 17029 subnominals an amount can be transferred to, in use in this app or not
  entry file   the columns of the Excel file of an entry, in the order the OF upload needs

Codes and texts can hold variables such as <CUR> or <MONTH>, see VARIABLES. The accounts and
remarks every workspace starts with are listed here and the tables hold only what an administrator
saved, so all PCs of a shared workspace start equal.
"""
import re
from contextlib import closing
from datetime import date

import engine as e
import headings as columns_of
import pool
import review

VARIABLES = {
    'CUR': 'currency of the document: AED when its lines differ or have none',
    'SUB': 'subnominal of the entry, for example M692',
    'SUBNO': 'the same without the letter, for example 692',
    'TO': 'subnominal that receives a transfer, for example M164',
    'TONO': 'the same without the letter, for example 164',
    'DOC': 'document; for what is posted by currency its reconciliation code',
    'ACCOUNT': 'name of the account, for example RAF',
    'ENTRY': 'entry ID, for example E4K7P',
    'MONTH': 'month of the entry, for example Dec 2026',
    'PERIOD': 'the same as 2026-12',
    'DATE': 'day the entry is generated',
}
# Only for the columns of the entry file.
COLUMNS = {
    'LINE': 'number of the line',
    'NOMINAL': 'nominal of the line',
    'SUBNOMINAL': 'subnominal of the line',
    'CENTRE': 'cost centre of the line',
    'DEBIT': 'debit AED',
    'CREDIT': 'credit AED',
    'AMOUNT': 'debit less credit, AED',
    'TEXT': 'description of the line',
    'RECO': 'reconciliation code of the line: the document, or for what is posted by currency its currency, day and subnominal, for example USD122926692',
}
MONEY = ('DEBIT', 'CREDIT', 'AMOUNT')
VARIABLE = re.compile(r'<\s*([A-Za-z]+)\s*>')
KINDS = {'own': '17029 side of the entry', 'account': 'Account', 'transfer': 'Other subnominal'}


def _account(key, name, kind, nominal, sub, place, single=0):
    return dict(key=key, name=name, kind=kind, nominal=nominal, sub=sub, centre='', text='<ENTRY> <ACCOUNT> <DOC>', single=single, active=1, place=place)


DEFAULTS = (
    _account('OWN', '17029', 'own', '17029', '<SUB>', 0),
    _account('RAF', 'RAF', 'account', '', '', 1),
    _account('LG', 'LG', 'account', '', '', 2),
    _account('REVENUE', 'Revenue', 'account', '', '', 3),
    _account('EXCHANGE', 'Exchange', 'account', '', 'Z<CUR>', 4, 1),
    _account('TRANSFER', 'Other subnominal', 'transfer', '17029', '<TO>', 5),
)
REMARKS = (
    dict(key='READY', text='Reviewed entry to be generated', active=1, place=1),
    dict(key='WAITING', text='Entry generated, waiting for OF', active=1, place=2),
    dict(key='CLEARED', text='Entry posted in OF and cleared', active=1, place=3),  # only on lines in the Offset Pool
    *(dict(key=key, text=text, active=1, place=n) for n, (key, text) in enumerate(review.KINDS.items(), 4)),  # the review comments
)
LAYOUT = (('Entry ID', '<ENTRY>'), ('Line', '<LINE>'), ('Accounting Month', '<MONTH>'), ('Nominal', '<NOMINAL>'), ('Subnominal', '<SUBNOMINAL>'), ('Cost Centre', '<CENTRE>'),
          ('Currency', 'AED'), ('Debit', '<DEBIT>'), ('Credit', '<CREDIT>'), ('Reconciliation Code', '<RECO>'), ('Description', '<TEXT>'))
# Headings of the Excel list of open lines: an account cannot have one of these names (tagging.py). VALUES: those of its columns with what the registers hold.
VALUES = re.compile(r'(lg|raf|short / over|paid seat|emd) (doc|related) (coupon [1-4] |total )?(aed|fc)|conjunction (ticket|aed|fc)|registers computed|entered value')
RESERVED = {'line id', 'revision', 'subnominal', 'period', 'month', 'document', 'invoice', 'of doc', 'branch', 'sale / refund', 'currency', 'accounted aed', 'aed', 'current remarks', 'current final remarks', 'final remarks', 'final remark',
            'current comment', 'additional comments', 'additional notes', 'review comment', 'entry', 'transfer to', 'transfer amount', 'remarks', 'remark', 'comment', 'comments', 'notes', 'note', 'left open'}
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9 .&/()_-]{0,29}')
CONTROL = re.compile(r'[\x00-\x1f\ud800-\udfff]')
MOST = dict(accounts=60, remarks=200, subs=5000, columns=40)


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS account(key TEXT PRIMARY KEY,name TEXT NOT NULL,kind TEXT NOT NULL,nominal TEXT NOT NULL,sub TEXT NOT NULL,centre TEXT NOT NULL,'
              'text TEXT NOT NULL,single INTEGER NOT NULL,active INTEGER NOT NULL,place INTEGER NOT NULL) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS remark(key TEXT PRIMARY KEY,text TEXT NOT NULL,active INTEGER NOT NULL,place INTEGER NOT NULL) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS account_sub(sub TEXT PRIMARY KEY,name TEXT NOT NULL) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS entry_column(place INTEGER PRIMARY KEY,heading TEXT NOT NULL,value TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS account_audit(id INTEGER PRIMARY KEY,what TEXT NOT NULL,detail TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


# ---- variables ---------------------------------------------------------------------------------------

def month_text(period):
    """2026-12 as Dec 2026."""
    y, m = map(int, period.split('-'))
    return date(y, m, 1).strftime('%b %Y')


def fill(pattern, values):
    """pattern with its variables replaced; a variable without a value leaves nothing behind."""
    text = VARIABLE.sub(lambda m: str(values.get(m[1].upper()) or ''), pattern)
    return ' '.join(text.split()) if text != pattern else pattern


def check_variables(pattern, what, columns=False):
    """pattern, or ValueError when it names a variable that does not exist."""
    known = {**VARIABLES, **(COLUMNS if columns else {})}
    for name in VARIABLE.findall(pattern):
        if name.upper() not in known:
            raise ValueError(f'{what}: <{name}> is not a variable. Use {", ".join(f"<{k}>" for k in known)}.')
    return pattern


def holds_variables(text):
    """Whether a comment written by a user names variables, and only ones that exist: the entry fills them in."""
    names = VARIABLE.findall(text or '')
    return bool(names) and all(n.upper() in VARIABLES for n in names)


def currency(found):
    """The currency an entry line of a document stands for: the one of its lines, AED when they differ or have none."""
    names = {(x or '').strip().upper() or 'AED' for x in found}
    return names.pop() if len(names) == 1 else 'AED'


# ---- reading -----------------------------------------------------------------------------------------

def _merged(c, table, defaults):
    rows = {d['key']: dict(d) for d in defaults}
    rows.update({r['key']: dict(r) for r in c.execute(f'SELECT * FROM {table}')})
    return rows


def accounts(c, every=False):
    """The accounts in their order, the 17029 side first; every: also those not in use any more."""
    rows = sorted(_merged(c, 'account', DEFAULTS).values(), key=lambda a: (a['kind'] != 'own', a['place'], a['name'].casefold()))
    return [a for a in rows if every or a['active']]


def offered(c):
    """The accounts a line can be given."""
    return [a for a in accounts(c) if a['kind'] != 'own']


def by_key(c):
    return _merged(c, 'account', DEFAULTS)


FINAL = 'Final remarks'  # the heading of these texts on the screens and in the files


def headings(names):
    """The headings of a file as this version names them: earlier ones wrote Remarks."""
    return tuple(FINAL if n == 'Remarks' else n for n in names)


def _remarks(c):
    """{key: row} of the final remarks. A review comment somebody listed before it came with the app is there once, under the key it has."""
    rows = _merged(c, 'remark', REMARKS)
    listed = {review.FIXED[p] for k, r in rows.items() if k not in review.KINDS and (p := review.plain(r['text'])) in review.FIXED}
    return {k: dict(r, active=1) if review.plain(r['text']) in review.FIXED else r for k, r in rows.items() if k not in listed}


def remarks(c, every=False):
    rows = sorted(_remarks(c).values(), key=lambda r: (r['place'], r['text'].casefold()))
    return [r for r in rows if every or r['active'] and r['key'] != 'CLEARED']


def in_use(c, rules=None):
    """The final remarks of open lines that are not listed but may be given, such as "Reviewed and cleared in Nov": [text], those most lines have first."""
    rules, listed = rules or review.Rules(c), {r['text'].casefold() for r in remarks(c, True)}
    found = c.execute("SELECT trim(remarks) t,count(*) n FROM item INDEXED BY item_remark WHERE state IN ('open','pending') AND trim(remarks)<>'' GROUP BY t ORDER BY n DESC,t").fetchall()
    return [t for t, _ in found if t.casefold() not in listed and rules.start(t)][:60]


def choices(c):
    """The final remarks a drop-down offers: the list, and those of in_use()."""
    return [r['text'] for r in remarks(c)] + in_use(c)


def remark(c, key):
    """The text of a remark the app itself sets: READY with an account, WAITING with an entry, CLEARED when that is offset."""
    return _merged(c, 'remark', REMARKS)[key]['text']


def fixed(kind, c):
    """The text of a review comment as the list of final remarks writes it."""
    return next((r['text'] for r in remarks(c) if review.FIXED.get(review.plain(r['text'])) == kind), review.KINDS[kind])


class Unlisted(ValueError):
    """The final remark is not in the list. text: how it was written."""

    def __init__(self, text, message):
        super().__init__(message)
        self.text = text


def canonical(c, text):
    """A remark as the list writes it; Unlisted when it is not in the list and does not start as one of the links says."""
    text = ' '.join(str(text).split())
    for r in remarks(c):
        if r['text'].casefold() == text.casefold():
            return r['text']
    if len(text) <= 200 and review.Rules(c).start(text):
        return text
    raise Unlisted(text, f'"{text[:80]}" is not in the list of final remarks. Choose a listed one, write "Reviewed and cleared in" and a month, or ask an administrator to add it under Accounts & final remarks.')


def carries(line=''):
    """SQL: the line has this remark (an argument other than ''). The first part lets SQLite use the index of the lines that have one."""
    return f"trim({line}remarks)<>'' AND trim({line}remarks)=? COLLATE NOCASE"


def unlisted(c):
    """Final remarks open lines carry that are not in the list, with the number of lines, most used first."""
    known, rules = {r['text'].casefold() for r in remarks(c)}, review.Rules(c)
    rows = c.execute("SELECT trim(remarks) t,count(*) n FROM item INDEXED BY item_remark WHERE state IN ('open','pending') AND trim(remarks)<>'' GROUP BY t ORDER BY n DESC,t").fetchall()
    return [[t, n] for t, n in rows if t.casefold() not in known and not rules.start(t)]


def subnominals(c):
    """Every known 17029 subnominal: (code, name, whether this app works on it), listed by an administrator or in use here."""
    known = {r[0]: [r[0], r[1], False] for r in c.execute('SELECT sub,name FROM account_sub')}
    for (sub,) in c.execute('SELECT sub FROM scope UNION SELECT sub FROM subnominal_status'):
        known.setdefault(sub, [sub, '', False])[2] = True
    return sorted(known.values(), key=lambda r: (int(r[0][1:]), r[0]))


def layout(c):
    rows = [(r[0], r[1]) for r in c.execute('SELECT heading,value FROM entry_column ORDER BY place')]
    return rows or list(LAYOUT)


def lists(home):
    """What the drop-downs of the screens offer."""
    import switches
    with closing(pool.db(home)) as c:
        return dict(accounts=[dict(key=a['key'], name=a['name'], kind=a['kind'], coded=bool(a['nominal'].strip())) for a in offered(c)],
                    remarks=[r['text'] for r in remarks(c)], used=in_use(c), starts=review.begins(review.Rules(c)), reviews=review.pairs(c), kinds=[[k, t] for k, t in review.KINDS.items()], switches=switches.state(c), subs=subnominals(c), ready=remark(c, 'READY'), waiting=remark(c, 'WAITING'),
                    variables=[[k, v] for k, v in VARIABLES.items()])


def read(home):
    """Everything the Accounts & final remarks screen shows."""
    with closing(pool.db(home)) as c:
        c.execute('BEGIN')
        used = dict(c.execute("SELECT account,count(*) FROM item_account GROUP BY account").fetchall())
        out = dict(accounts=[dict(a, used=used.get(a['key'], 0), fixed=any(a['key'] == d['key'] for d in DEFAULTS)) for a in accounts(c, True)], kinds=KINDS,
                   remarks=[dict(r, fixed=any(r['key'] == d['key'] for d in REMARKS) or review.plain(r['text']) in review.FIXED) for r in remarks(c, True)], review=review.listing(c), unlisted=unlisted(c)[:MOST['remarks']],
                   subs=subnominals(c), layout=[list(x) for x in layout(c)], standard=[tuple(x) for x in layout(c)] == list(LAYOUT),
                   variables=[[k, v] for k, v in VARIABLES.items()], columns=[[k, v] for k, v in COLUMNS.items()],
                   history=[list(r) for r in c.execute('SELECT at,what,detail,actor FROM account_audit ORDER BY id DESC LIMIT 30')])
        c.rollback()
    return out


# ---- saving (administrators) -------------------------------------------------------------------------

def _note(c, what, detail, actor):
    c.execute('INSERT INTO account_audit(what,detail,actor) VALUES(?,?,?)', (what, detail[:1000], actor))


def _text(value, what, most=60, columns=False):
    value = str(value or '').strip()
    if len(value) > most or CONTROL.search(value):
        raise ValueError(f'{what}: use plain text of at most {most} characters.')
    return check_variables(value, what, columns)


def _place(value, last):
    value = str(value or '').strip()
    if not value:
        return last + 1
    if not value.isdigit() or int(value) > 999:
        raise ValueError('Position: enter a number from 0 to 999.')
    return int(value)


def save_account(home, q, actor):
    """Add an account (no key) or change one; what the request leaves out stays as it is."""
    key = str(q.get('key') or '').strip().upper()
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        rows = by_key(c)
        if key and key not in rows:
            raise ValueError('The account was not found. Open the screen again.')
        old = rows.get(key)
        kind = old['kind'] if old else 'transfer' if q.get('kind') == 'transfer' else 'account'
        q = {**(old or {}), **q}
        name = ' '.join(str(q.get('name') or '').split())
        if not NAME.fullmatch(name):
            raise ValueError('Name: use 1 to 30 letters, digits, spaces and . & / ( ) - _, beginning with a letter or digit.')
        if name.casefold() in RESERVED or VALUES.fullmatch(name.casefold()):
            raise ValueError(f'"{name}" is a column of the Excel list already. Choose another name.')
        if any(k != key and a['name'].casefold() == name.casefold() for k, a in rows.items()):
            raise ValueError(f'There is already an account called {name}.')
        if not old and len(rows) >= MOST['accounts']:
            raise ValueError(f'At most {MOST["accounts"]} accounts can be set up.')
        new = dict(name=name, kind=kind, nominal=_text(q.get('nominal'), 'Nominal'), sub=_text(q.get('sub'), 'Subnominal'), centre=_text(q.get('centre'), 'Cost centre'),
                   text=_text(q.get('text'), 'Description', 200), single=int(kind != 'own' and str(q.get('single')) == '1'), active=int(kind == 'own' or str(q.get('active', '1')) != '0'),
                   place=_place(q.get('place'), max(a['place'] for a in rows.values())) if kind != 'own' else 0)
        if kind == 'own' and not (new['nominal'] and new['sub']):
            raise ValueError('The 17029 side needs its nominal and subnominal.')
        if kind == 'transfer' and not re.search(r'<\s*TO(?:NO)?\s*>', new['sub'], re.I):
            raise ValueError('Subnominal: a transfer needs <TO> or <TONO>, the subnominal chosen on the line.')
        if kind == 'transfer' and new['active'] and any(k != key and a['kind'] == 'transfer' and a['active'] for k, a in rows.items()):
            raise ValueError('There is one account for transfers to another subnominal. Change that one.')
        if not key:
            key = f'A{max([int(k[1:]) for k in rows if re.fullmatch(r"A[0-9]+", k)] or [0]) + 1}'
        c.execute('INSERT INTO account(key,name,kind,nominal,sub,centre,text,single,active,place) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET name=excluded.name,'
                  'nominal=excluded.nominal,sub=excluded.sub,centre=excluded.centre,text=excluded.text,single=excluded.single,active=excluded.active,place=excluded.place',
                  (key, *(new[k] for k in ('name', 'kind', 'nominal', 'sub', 'centre', 'text', 'single', 'active', 'place'))))
        changed = [f'{k}: {old[k] if old[k] != "" else "blank"} → {v if v != "" else "blank"}' for k, v in new.items() if old and old[k] != v]
        _note(c, 'Account ' + name, 'Added' if not old else '; '.join(changed) or 'Saved without a change', actor)
    return dict(key=key, text=f'{name} saved.' + ('' if new['nominal'] else ' Enter its nominal before an entry is generated.'))


def remove_account(home, key, actor):
    """Take an account off the list that no line was ever given."""
    key = str(key or '').strip().upper()
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT name FROM account WHERE key=?', (key,)).fetchone()
        if not row or any(d['key'] == key for d in DEFAULTS):
            raise ValueError('This account cannot be removed. Untick "In use" instead.')
        if c.execute('SELECT 1 FROM item_account WHERE account=? LIMIT 1', (key,)).fetchone():
            raise ValueError(f'Lines carry {row["name"]}. Untick "In use" instead, so that they keep it.')
        c.execute('DELETE FROM account WHERE key=?', (key,))
        _note(c, 'Account ' + row['name'], 'Removed', actor)
    return dict(text=f'{row["name"]} removed.')


def _remark_text(value):
    text = ' '.join(str(value or '').split())
    if not 1 <= len(text) <= 200 or CONTROL.search(text) or text.startswith('['):
        raise ValueError('Remark: use 1 to 200 characters of plain text.')
    return text


def save_remark(home, q, actor):
    """Add a remark (no key), change its text, or stop offering it. rename=1 also changes the open lines that carry the old text. review: the
    review comment it belongs to, a key of review.KINDS; left out, a changed text keeps the link of the old one."""
    key, text = str(q.get('key') or '').strip().upper(), _remark_text(q.get('text'))
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        rows = _remarks(c)
        if key and key not in rows:
            raise ValueError('The final remark was not found. Open the screen again.')
        old = rows.get(key)
        if key in review.KINDS and text != old['text']:
            raise ValueError('This is one of the five review comments. Its text cannot be changed; link other final remarks to it.')
        if any(k != key and r['text'].casefold() == text.casefold() for k, r in rows.items()):
            raise ValueError('This final remark is already in the list.')
        if not old and len(rows) >= MOST['remarks']:
            raise ValueError(f'At most {MOST["remarks"]} final remarks can be listed.')
        active = int(str(q.get('active', '1')) != '0')
        if not active and any(key == d['key'] for d in REMARKS):
            raise ValueError('The app sets this final remark itself. Its text can be changed, but it stays in the list.')
        key = key or _next_remark(rows)
        place = _place(q.get('place'), max(r['place'] for r in rows.values())) if str(q.get('place') or '').strip() or not old else old['place']
        c.execute('INSERT INTO remark(key,text,active,place) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET text=excluded.text,active=excluded.active,place=excluded.place', (key, text, active, place))
        lines, linked = 0, review.Rules(c)
        kind = str(q.get('review') or '')
        if not kind and old and old['text'] != text and review.plain(text) not in review.FIXED:
            kind = linked.exact.get(review.plain(old['text']), '')
        if kind:
            review.put(c, text, kind, actor)
        if old and old['text'] != text and str(q.get('rename')) == '1':
            lines = c.execute("UPDATE item SET remarks=?,annotation_version=annotation_version+1 WHERE state IN ('open','pending') AND " + carries(), (text, old['text'])).rowcount
            c.execute("UPDATE entry SET remark=? WHERE state='waiting' AND remark=? COLLATE NOCASE", (text, old['text']))
        _note(c, 'Final remark ' + text, 'Added' if not old else '; '.join(x for x in ('was: ' + old['text'] if old['text'] != text else '', '' if active else 'no longer offered',
                                                                               f'changed on {lines:,} open lines' if lines else '') if x) or 'Saved', actor)
    return dict(key=key, lines=lines, text='Final remark saved.' + (f' {lines:,} open lines now carry the new text.' if lines else ''))


def _next_remark(rows):
    return f'R{max([int(k[1:]) for k in rows if re.fullmatch(r"R[0-9]+", k)] or [0]) + 1}'


def add_remarks(home, texts, actor, reviews=None):
    """Add several final remarks, such as those open lines already carry; listed ones are left as they are. reviews: {text: the review comment
    it belongs to}, for the new ones."""
    given, reviews = list(dict.fromkeys(_remark_text(t) for t in texts)), {_remark_text(t): review.kind_of(k) for t, k in (reviews or {}).items() if k}
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        rows = _remarks(c)
        known = {r['text'].casefold(): k for k, r in rows.items()}
        added = 0
        for text in given:
            if text.casefold() in known:
                c.execute('UPDATE remark SET active=1 WHERE key=?', (known[text.casefold()],))
                continue
            if len(rows) >= MOST['remarks']:
                raise ValueError(f'At most {MOST["remarks"]} final remarks can be listed. Add the ones in use one at a time.')
            key = _next_remark(rows)
            rows[key] = dict(key=key, text=text, active=1, place=max(r['place'] for r in rows.values()) + 1)
            known[text.casefold()] = key
            c.execute('INSERT INTO remark(key,text,active,place) VALUES(?,?,?,?)', (key, text, 1, rows[key]['place']))
            added += 1
            if text in reviews:
                review.put(c, text, reviews[text], actor)
        if added:
            _note(c, 'Final remarks', f'{added:,} added: ' + '; '.join(given), actor)
    return dict(added=added, text=f'{added:,} final remark{"" if added == 1 else "s"} added to the list.')


def remove_remark(home, key, actor):
    key = str(key or '').strip().upper()
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT text FROM remark WHERE key=?', (key,)).fetchone()
        if not row or any(d['key'] == key for d in REMARKS):
            raise ValueError('This final remark cannot be removed.')
        c.execute('DELETE FROM remark WHERE key=?', (key,))
        _note(c, 'Final remark ' + row['text'], 'Removed from the list; lines keep it', actor)
    return dict(text='Final remark removed from the list. Lines that carry it keep it.')


def parse_subs(text):
    """Subnominals from typed or pasted lines: the code first, its name after it."""
    out = {}
    for n, line in enumerate(str(text or '').splitlines(), 1):
        parts = [p.strip() for p in re.split(r'[\t;,|]| - ', line.strip(), maxsplit=1)] if re.search(r'[\t;,|]| - ', line) else line.strip().split(None, 1)
        if not parts or not parts[0]:
            continue
        code = re.sub(r'^17029[-. ]?', '', parts[0].upper())
        code = 'M' + code if re.fullmatch(r'[0-9]{1,6}', code) else code
        if n == 1 and not re.fullmatch(r'M[0-9]{1,6}', code):
            continue  # a heading
        try:
            out[e.normalize_sub(code)] = ' '.join((parts[1] if len(parts) > 1 else '').split())[:80]
        except ValueError:
            raise ValueError(f'Line {n}: "{parts[0][:40]}" is not a subnominal. Write one on each line, for example M164 Refunds.') from None
    if not out:
        raise ValueError('Enter the subnominals, one on each line, for example M164 Refunds.')
    if len(out) > MOST['subs']:
        raise ValueError(f'Enter at most {MOST["subs"]:,} subnominals.')
    return out


def save_subs(home, text, actor):
    return _add_subs(home, parse_subs(text), actor, 'Subnominals')


def _add_subs(home, found, actor, what):
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        have = dict(c.execute('SELECT sub,name FROM account_sub').fetchall())
        new = {s: n for s, n in found.items() if s not in have}
        named = {s: n for s, n in found.items() if s in have and n and n != have[s]}
        c.executemany('INSERT INTO account_sub(sub,name) VALUES(?,?) ON CONFLICT(sub) DO UPDATE SET name=excluded.name', [*new.items(), *named.items()])
        if new or named:
            _note(c, what, '; '.join(f'{len(x):,} {word}: ' + ', '.join(x) for word, x in (('added', new), ('renamed', named)) if x), actor)
    return dict(added=len(new), named=len(named), text=f'{len(new):,} subnominal{"" if len(new) == 1 else "s"} added' + (f', {len(named):,} renamed' if named else '') + '.')


def remove_sub(home, sub, actor):
    sub = e.normalize_sub(sub)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute('DELETE FROM account_sub WHERE sub=?', (sub,)).rowcount:
            raise ValueError(f'{sub} is listed because this app works on it.')
        _note(c, 'Subnominals', f'{sub} removed', actor)
    return dict(text=f'{sub} removed from the list.')


def subs_from_of(home, actor, say=lambda text: None):
    """Add every subnominal of nominal 17029 the loaded OF files hold postings of."""
    import datastore
    import intake
    found = {}
    with closing(e.db(home)) as c:
        files = {r['sha']: r['name'] for r in intake.records(c) if r['role'] == 'OF' and not r['removed']}
    for i, (sha, name) in enumerate(files.items(), 1):
        say(f'Reading OF file {i:,} of {len(files):,}: {name}')
        path = datastore.stored(home, 'objects', sha)
        if not path.is_file():
            continue
        with datastore.open_text(path) as f:
            head = None
            for line in f:
                cells = line.rstrip('\r\n').split('\t')
                if head is None:
                    if at := columns_of.places(cells, ('Nominal', 'Sub Nominal')):
                        head = at['Nominal'], at['Sub Nominal']
                    continue
                if len(cells) > max(head) and cells[head[0]].strip() == '17029':
                    sub = cells[head[1]].strip().upper()
                    if sub not in found and re.fullmatch(r'M[0-9]{1,6}', sub):
                        found[sub] = ''
    if not files:
        raise ValueError('No OF file is loaded yet. Type or paste the subnominals.')
    return _add_subs(home, found, actor, 'Subnominals from the OF files')


def save_layout(home, columns, actor):
    """The columns of the entry file, as (heading, value); an empty list puts the standard ones back."""
    if not isinstance(columns, list) or len(columns) > MOST['columns']:
        raise ValueError(f'Use at most {MOST["columns"]} columns.')
    out = []
    for n, column in enumerate(columns, 1):
        if not isinstance(column, (list, tuple)) or len(column) != 2:
            raise ValueError('Enter the columns again.')
        heading, value = ' '.join(str(column[0] or '').split()), _text(column[1], f'Column {n}', 200, True)
        if not heading and not value:
            continue
        if not 1 <= len(heading) <= 60 or CONTROL.search(heading):
            raise ValueError(f'Column {n}: enter a heading of at most 60 characters.')
        out.append((heading, value))
    if out:
        if len({h.casefold() for h, _ in out}) != len(out):
            raise ValueError('Two columns have the same heading.')
        names = {v.upper() for _, value in out for v in VARIABLE.findall(value)}
        if not ('AMOUNT' in names or {'DEBIT', 'CREDIT'} <= names):
            raise ValueError('The file needs the amounts: <DEBIT> and <CREDIT>, or <AMOUNT>.')
        if 'NOMINAL' not in names:
            raise ValueError('The file needs the nominal: add a column with <NOMINAL>.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('DELETE FROM entry_column')
        if out and out != list(LAYOUT):
            c.executemany('INSERT INTO entry_column(place,heading,value) VALUES(?,?,?)', [(n, h, v) for n, (h, v) in enumerate(out, 1)])
        _note(c, 'Entry file', 'Columns: ' + ', '.join(f'{h} = {v or "(blank)"}' for h, v in out) if out else 'Standard columns', actor)
    return dict(text='Columns of the entry file saved.' if out else 'The entry file has the standard columns again.')
