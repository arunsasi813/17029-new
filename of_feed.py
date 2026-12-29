"""What the app keeps of an OF file while it is loaded, so that nobody has to look it up again.

of_movement  the net movement of each subnominal and month. With the balance of the month before it says what the balance in OF
             should be, which is compared with the independent balance (balances.py) before a month is released.
of_entry     the document numbers under which OF posted the entries of the app: every entry carries its ID in its description
             (entries.py), so a posting with that ID in a description names the entry. Nobody has to type the number.
of_entry_code  the same by reconciliation code: what OF posted for each document of an entry, or for each currency.

Files loaded by an earlier version lack them; read() goes through these once when they are asked for.
"""
import re
from collections import defaultdict
from contextlib import closing
from decimal import Decimal

import archive
import datastore
import engine as e

NOMINAL = '17029'
DIGITS, LETTERS = '23456789', 'ABCDEFGHJKLMNPQRSTUVWXYZ'  # without 0, 1, I and O, which are misread
SIGNS = DIGITS + LETTERS
SAID = re.compile(r'(?i)descr|narrat|particular|remark|comment|detail|text')  # headings of the columns with a description
MARK = re.compile(rf'(?<![A-Z0-9])(E[0-9]{{6,9}}|E[{DIGITS}][{LETTERS}][{SIGNS}]{{2,5}})(?![A-Z0-9])')  # an entry ID, as written before and now


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS of_movement(file INTEGER NOT NULL,sub TEXT NOT NULL,period TEXT NOT NULL,lines INTEGER NOT NULL,cents INTEGER NOT NULL,PRIMARY KEY(file,sub,period)) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS of_entry(file INTEGER NOT NULL,entry TEXT NOT NULL,sub TEXT NOT NULL,doc TEXT NOT NULL,lines INTEGER NOT NULL,cents INTEGER NOT NULL,'
              'PRIMARY KEY(file,entry,sub,doc)) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS of_entry_code(file INTEGER NOT NULL,entry TEXT NOT NULL,sub TEXT NOT NULL,doc TEXT NOT NULL,code TEXT NOT NULL,period TEXT NOT NULL,lines INTEGER NOT NULL,cents INTEGER NOT NULL,'
              'PRIMARY KEY(file,entry,sub,doc,code,period)) WITHOUT ROWID')


# ---- the IDs of entries ------------------------------------------------------------------------------

def _check(body):
    """The last sign of an ID: a mistyped or accidental one does not fit."""
    return SIGNS[sum(SIGNS.index(x) * (i * 2 + 3) for i, x in enumerate(body)) % len(SIGNS)]


def code(n):
    """The ID of the nth entry: E, a digit, a letter, a sign and a check sign, for example E4K7P. After 6,144 entries one sign more."""
    first, more = len(DIGITS) * len(LETTERS), 1
    n -= 1
    while n >= first * len(SIGNS) ** more:
        n -= first * len(SIGNS) ** more
        more += 1
    size = first * len(SIGNS) ** more
    n = n * 2503 % size  # one after another they look different; 2503 shares no factor with the size
    tail = ''
    for _ in range(more):
        n, left = divmod(n, len(SIGNS))
        tail = SIGNS[left] + tail
    n, left = divmod(n, len(LETTERS))
    body = DIGITS[n] + LETTERS[left] + tail
    return 'E' + body + _check(body)


def is_code(text):
    """Whether a text is the ID of an entry, as written now or by an earlier version."""
    if re.fullmatch(r'E[0-9]{6,9}', text):
        return True
    return bool(MARK.fullmatch(text)) and _check(text[1:-1]) == text[-1]


def named(text):
    """The entry IDs in a description."""
    return {x for x in MARK.findall(text.upper()) if is_code(x)}


# ---- reading a file ----------------------------------------------------------------------------------

class Feed:
    """Takes the rows of an OF file one after another, then save()."""

    def __init__(self):
        self.moved = defaultdict(lambda: [0, 0])
        self.found = defaultdict(lambda: [0, 0])
        self.codes = defaultdict(lambda: [0, 0])
        self.said = None  # the columns with a description

    def add(self, r):
        if r['Nominal'] != NOMINAL:
            return
        if self.said is None:
            self.said = [k for k in r if SAID.search(k)] or [k for k in r if k not in e.SPECS['OF'][1]]
        sub, cents = r['Sub Nominal'].upper(), int(e.money(r['Accounted Value']) * 100)
        period = e.period_key(r['Financial Period'])
        at = self.moved[sub, period]
        at[0] += 1; at[1] += cents
        for k in self.said:
            if 'E' in (text := r[k].upper()):
                for ident in named(text):
                    doc = r.get('Document Number', '').strip()
                    for hit in (self.found[ident, sub, doc], self.codes[ident, sub, doc, r.get('Reconciliation Code', '').strip().upper(), period]):
                        hit[0] += 1; hit[1] += cents

    def save(self, c, file):
        c.execute('DELETE FROM of_movement WHERE file=?', (file,))
        for table in ('of_entry', 'of_entry_code'):
            c.execute(f'DELETE FROM {table} WHERE file=?', (file,))
        c.executemany('INSERT INTO of_movement VALUES(?,?,?,?,?)', ((file, *k, *v) for k, v in self.moved.items()))
        c.executemany('INSERT INTO of_entry VALUES(?,?,?,?,?,?)', ((file, *k, *v) for k, v in self.found.items()))
        c.executemany('INSERT INTO of_entry_code VALUES(?,?,?,?,?,?,?,?)', ((file, *k, *v) for k, v in self.codes.items()))


def _used(c):
    """The OF files in use: {ID: (file, months, scope, subnominals)}."""
    import intake
    return {f['id']: (f, *intake.record(f)) for f in intake.records(c, 'OF', 'official') if not f['removed']}


def unread(c):
    """The OF files in use that were loaded before this was kept."""
    have = {r[0] for r in c.execute('SELECT DISTINCT file FROM of_movement')} - {r[0] for r in c.execute('SELECT DISTINCT file FROM of_entry WHERE file NOT IN (SELECT file FROM of_entry_code)')}
    return [f for ident, (f, *_) in _used(c).items() if ident not in have]


def read(home, say=lambda text: None):
    """Go through the OF files that were loaded before this was kept. Returns how many."""
    with closing(e.db(home)) as c:
        todo = [(f['id'], f['name'], f['sha']) for f in unread(c)]
    made = {}
    for i, (ident, name, sha) in enumerate(todo, 1):
        say(f'Reading OF file {i} of {len(todo)}: {name}')
        path = datastore.stored(home, 'objects', sha)
        if not path.is_file():
            continue
        feed = Feed()
        try:
            for _, r in e.rows(path, 'OF'):
                feed.add(r)
        except (ValueError, OSError):
            continue  # an old file this version would refuse: generation says what is wrong with it
        made[ident] = feed
    if made:
        with closing(e.db(home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            for ident, feed in made.items():
                feed.save(c, ident)
    return len(made)


# ---- what it is asked for ----------------------------------------------------------------------------

def movements(c, periods=None):
    """{(subnominal, month): net movement in OF} from the OF files in use, each only for what it was loaded for. A month with a file
    and no posting is in months()."""
    import intake
    out = {}
    for ident, (_, months, mode, subs) in _used(c).items():
        for sub, period, cents in c.execute('SELECT sub,period,cents FROM of_movement WHERE file=?', (ident,)):
            if period in months and (periods is None or period in periods) and intake.matches(mode, subs, sub):
                out[sub, period] = out.get((sub, period), 0) + cents
    return {k: e.from_cents(v) for k, v in out.items()}


def covered(c):
    """[(months, scope, subnominals)] of the OF files whose movements are known."""
    have = {r[0] for r in c.execute('SELECT DISTINCT file FROM of_movement')}
    return [x[1:] for ident, x in _used(c).items() if ident in have]


def movement(c, sub, period, known=None, files=None):
    """The movement of one subnominal and month, 0.00 for a file without a posting, or None when no OF file with it is loaded."""
    import intake
    known = movements(c, {period}) if known is None else known
    if (sub, period) in known:
        return known[sub, period]
    files = covered(c) if files is None else files
    return Decimal('0.00') if any(period in months and intake.matches(mode, subs, sub) for months, mode, subs in files) else None


def postings(c, idents):
    """{entry: {file: [(subnominal, document number, lines, cents)]}} for these entries, in the OF files in use."""
    out, used = {}, _used(c)
    for ident in idents:
        for r in c.execute('SELECT * FROM of_entry WHERE entry=?', (ident,)):
            if r['file'] in used and r['doc']:
                out.setdefault(ident, {}).setdefault((r['file'], used[r['file']][0]['name']), []).append((r['sub'], r['doc'], r['lines'], r['cents']))
    return out


def posted(c, ident):
    """[(subnominal, reconciliation code, document number, month, lines, cents, file)] of what the OF files in use have for an entry."""
    used = _used(c)
    return [(r['sub'], r['code'], r['doc'], r['period'], r['lines'], r['cents'], used[r['file']][0]['name']) for r in c.execute('SELECT * FROM of_entry_code WHERE entry=? ORDER BY sub,code,period', (ident,)) if r['file'] in used]


def away(c, period):
    """What to say when the OF file of a month is in the archive, or ''."""
    return archive.missing(c, 'OF', period)
