"""EMD register: EMD numbers with the ticket each belongs to, and amounts as supplied. Reference only.

There is no fixed layout for EMD files, so the columns are recognised by their headings, and any that
are not can be chosen on the screen. A choice is remembered for files with the same headings. Only
five columns are kept: EMD number, linked ticket, currency, amount FC and AED. The file itself is
archived, and a row repeated from an earlier upload is not added twice.
"""
import csv
import json
import re
import shutil
import tempfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import datastore
import engine as e
import wildcard

FIELDS = (('emd', 'EMD number'), ('ticket', 'Linked ticket'), ('ccy', 'Currency'), ('fc', 'Amount FC'), ('aed', 'Amount AED'))
NAMES = {
    'emd': ('emd number', 'emd no', 'emd', 'emd document number', 'emd document no', 'emd document', 'emd ticket number', 'emd doc no',
            'document number', 'document no', 'doc no', 'document', 'other reference'),
    'ticket': ('linked ticket', 'associated ticket', 'associated ticket number', 'related ticket', 'original ticket', 'in connection with',
               'issued in connection with', 'icw', 'icw ticket', 'ticket number', 'ticket no', 'tickets', 'ticket'),
    'ccy': ('currency code', 'currency', 'ccy', 'curr', 'billing currency'),
    'fc': ('amount fc', 'fc amount', 'emd amount', 'emd fc', 'amount in fc', 'entered value', 'billed amount', 'amount', 'fc', 'value'),
    'aed': ('amount aed', 'aed amount', 'amount in default currency', 'amount in aed', 'accounted value aed', 'accounted value', 'base amount', 'aed'),
}
HEAD = ('EMD number', 'Linked ticket', 'Period', 'Currency', 'Amount FC', 'Amount AED', 'Source file', 'Source line')
POOL = 'EMD'
NUMBER = re.compile(r'(?:([0-9]{3})\s*-?\s*)?([0-9]{10})(?:\s*-\s*[0-9]*)?')


def schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS emd_file(id INTEGER PRIMARY KEY,period TEXT NOT NULL,name TEXT NOT NULL,sha TEXT UNIQUE,actor TEXT,'
              'accepted INTEGER,duplicates INTEGER,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE TABLE IF NOT EXISTS emd_row(file INTEGER NOT NULL REFERENCES emd_file(id),line INTEGER NOT NULL,sig BLOB NOT NULL,'
              'emd TEXT NOT NULL,ticket TEXT NOT NULL,ccy TEXT,fc TEXT,aed TEXT,PRIMARY KEY(file,line)) WITHOUT ROWID')
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS emd_sig ON emd_row(sig)')
    c.execute('CREATE INDEX IF NOT EXISTS emd_number ON emd_row(emd)')
    c.execute("CREATE INDEX IF NOT EXISTS emd_ticket ON emd_row(ticket) WHERE ticket<>''")
    c.execute('CREATE TABLE IF NOT EXISTS emd_layout(heads TEXT PRIMARY KEY,columns TEXT NOT NULL,actor TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def _plain(text):
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', str(text or '').casefold()).split())


def _cell(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        v = int(v)
    return str(v).replace('\xa0', ' ').strip()


def guess(heads):
    """Field -> heading, for the headings whose meaning is clear."""
    plain = [_plain(h) for h in heads]
    out = {}
    for field, names in NAMES.items():
        for name in names:
            at = [i for i, h in enumerate(plain) if h == name and heads[i] not in out.values()]
            if len(at) == 1:
                out[field] = heads[at[0]]
                break
    return out


def _records(path):
    """Yield (line, cells) of an .xlsx, .csv, tab or pipe file: one table, blank rows left out."""
    suffix = path.suffix.lower()
    if suffix == '.xlsx':
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            if len(book.worksheets) > 1:
                sheets = [ws for ws in book.worksheets if any('emd' in guess([_cell(v) for v in r]) for r in ws.iter_rows(max_row=15, values_only=True))]
                sheet = sheets[0] if len(sheets) == 1 else book.worksheets[0]
            else:
                sheet = book.worksheets[0]
            for n, row in enumerate(sheet.iter_rows(values_only=True), 1):
                if any(v not in (None, '') for v in row):
                    yield n, [_cell(v) for v in row]
        finally:
            book.close()
        return
    if suffix not in ('.csv', '.txt', '.dlt', '.tsv'):
        raise ValueError('Choose an Excel workbook (.xlsx), a CSV file, or a tab or pipe delimited text file.')
    encoding = 'utf-8-sig'
    try:
        with open(path, encoding=encoding) as f:
            while f.read(1024 * 1024):
                pass
    except UnicodeDecodeError:
        encoding = 'cp1252'
    with open(path, encoding=encoding, newline='') as f:
        head = f.read(64 * 1024)
        f.seek(0)
        sep = max('|\t,;', key=head.count)
        if sep in '|\t':
            for n, line in enumerate(f, 1):
                if line.strip():
                    yield n, [_cell(v) for v in line.rstrip('\r\n').split(sep)]
        else:
            reader = csv.reader(f, delimiter=sep)
            for row in reader:
                if any(v.strip() for v in row):
                    yield reader.line_num, [_cell(v) for v in row]


def _table(path):
    """(headings, rows): the first of the top rows with the most recognised headings, and the rows below it."""
    rows = _records(Path(path))
    top = []
    for n, row in rows:
        top.append((n, row))
        if len(top) == 15:
            break
    if not top:
        rows.close()
        raise ValueError('The file is empty.')
    score = [(len(guess(r)) if 'emd' in guess(r) else 0, len([x for x in r if x])) for _, r in top]
    best = max(range(len(top)), key=lambda i: (score[i][0], score[i][1] if not any(s[0] for s in score) else 0, -i))
    heads = top[best][1]
    names = [h for h in heads if h]
    if len(set(names)) != len(names):
        rows.close()
        raise ValueError(f'Row {top[best][0]}: two columns have the same heading.')

    def below():
        try:
            yield from top[best + 1:]
            yield from rows
        finally:
            rows.close()
    return heads, below()


def _key(heads):
    return sha256(json.dumps([_plain(h) for h in heads]).encode()).hexdigest()[:32]


def inspect(home, path):
    """What the screen shows before loading: the headings, the column of each field, and the first rows."""
    heads, rows = _table(path)
    sample = []
    for _, r in rows:
        sample.append(r[:len(heads)])
        if len(sample) == 3:
            break
    rows.close()
    columns = guess(heads)
    with closing(e.db(home)) as c:
        schema(c)
        kept = c.execute('SELECT columns FROM emd_layout WHERE heads=?', (_key(heads),)).fetchone()
    if kept:
        columns = {k: v for k, v in json.loads(kept[0]).items() if v in heads}
    return dict(headers=[h for h in heads if h], columns=columns, sample=sample, fields=[list(f) for f in FIELDS])


def number(text):
    """A 10- or 13-digit document number without dashes or coupon, or '' when text is not one."""
    m = NUMBER.fullmatch(text)
    return (m[1] or '') + m[2] if m else ''


def add_rows(c, ident, heads, rows, columns):
    """Add the rows below heads to upload ident. Returns (added, already registered, rows without an EMD number)."""
    at, layout = {k: heads.index(v) for k, v in columns.items()}, _key(heads)
    accepted = duplicates = skipped = 0

    def amount(text, field, line):
        if not text or text == '-':
            return None
        try:
            return str(e.money(text))
        except ValueError as exc:
            raise ValueError(f'Row {line}: {columns[field]} is not an amount ({text[:40]}).') from exc
    for line, row in rows:
        cell = lambda k: row[at[k]] if k in at and at[k] < len(row) else ''
        if not cell('emd'):
            skipped += 1  # a total or a note below the table
            continue
        emd = number(cell('emd'))
        if not emd:
            raise ValueError(f'Row {line}: {cell("emd")[:40]} is not a 10- or 13-digit EMD number. Nothing was imported from this file.')
        ticket = number(cell('ticket')) if cell('ticket') else ''
        if cell('ticket') and not ticket:
            raise ValueError(f'Row {line}: {cell("ticket")[:40]} is not a 10- or 13-digit ticket number. Nothing was imported from this file.')
        sig = sha256(json.dumps([layout, row], ensure_ascii=False).encode()).digest()[:16]
        added = c.execute('INSERT INTO emd_row(file,line,sig,emd,ticket,ccy,fc,aed) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(sig) DO NOTHING',
                          (ident, line, sig, emd, ticket, cell('ccy').upper()[:3], amount(cell('fc'), 'fc', line), amount(cell('aed'), 'aed', line))).rowcount
        accepted += added
        duplicates += 1 - added
    return accepted, duplicates, skipped


def reread(c, ident, name, packed):
    """Add the rows of an archived EMD file that its upload ident does not hold yet. Returns how many."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / ('input' + Path(name).suffix.lower())
        with datastore.read_original(packed) as a, open(copy, 'wb') as b:
            shutil.copyfileobj(a, b, 1024 * 1024)
        heads, rows = _table(copy)
        with closing(rows):
            kept = c.execute('SELECT columns FROM emd_layout WHERE heads=?', (_key(heads),)).fetchone()
            columns = {k: v for k, v in (json.loads(kept[0]) if kept else guess(heads)).items() if v in heads}
            return add_rows(c, ident, heads, rows, columns)[0]


def upload(home, path, period, actor, columns=None):
    path, period = Path(path), e.period_key(period)
    if not 0 < path.stat().st_size <= e.MAX_BYTES:
        raise ValueError('Choose a file up to 150 MiB.')
    objects = datastore.area(home, 'objects')
    objects.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=objects) as tmp:
        copy = Path(tmp) / ('input' + path.suffix.lower())
        digest = sha256()
        with open(path, 'rb') as a, open(copy, 'wb') as b:
            while block := a.read(1024 * 1024):
                digest.update(block)
                b.write(block)
        sha = digest.hexdigest()
        heads, rows = _table(copy)
        columns = {k: v for k, v in (columns or inspect(home, copy)['columns']).items() if v}
        if 'emd' not in columns:
            rows.close()
            raise ValueError('Choose the column that holds the EMD number.')
        if len(set(columns.values())) != len(columns) or any(v not in heads for v in columns.values()) or set(columns) - {k for k, _ in FIELDS}:
            rows.close()
            raise ValueError('Choose a different column of this file for each field.')
        with closing(e.db(home)) as c:
            schema(c)
            c.commit()
            files = [r[0] for r in c.execute('SELECT id FROM emd_file')]
        datastore.need_lines(home, 'emd_row', files)  # repeated rows are found against every earlier upload
        with closing(rows), closing(e.db(home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            old = c.execute('SELECT period FROM emd_file WHERE sha=?', (sha,)).fetchone()
            if old:
                raise ValueError(f'This file is already registered for {old[0]}.')
            ident = c.execute('INSERT INTO emd_file(period,name,sha,actor) VALUES(?,?,?,?)', (period, path.name, sha, actor)).lastrowid
            accepted, duplicates, skipped = add_rows(c, ident, heads, rows, columns)
            if not accepted + duplicates:
                raise ValueError('No EMD rows were found below the headings.')
            c.execute('UPDATE emd_file SET accepted=?,duplicates=? WHERE id=?', (accepted, duplicates, ident))
            c.execute('INSERT OR REPLACE INTO emd_layout(heads,columns,actor) VALUES(?,?,?)', (_key(heads), json.dumps(columns), actor))
            if not (objects / sha).exists():
                datastore.keep(copy, objects / sha)
    return dict(inserted=accepted, duplicates=duplicates, skipped=skipped, month=period)


def need(home):
    if datastore.sharing(home):
        with closing(e.db(home)) as c:
            schema(c)
            files = [r[0] for r in c.execute('SELECT id FROM emd_file')]
        datastore.need_lines(home, 'emd_row', files)


FROM = ' FROM emd_row r JOIN emd_file f ON f.id=r.file'
SELECT = 'r.emd,r.ticket,f.period,r.ccy,r.fc,r.aed,f.name,r.line'


def matched(c):
    """EMD rows of a ticket family (c has the temporary table family_lookup of view360)."""
    for r in c.execute(f'''SELECT coalesce(t.ticket,n.ticket),{SELECT}{FROM} LEFT JOIN family_lookup t ON t.raw=r.ticket AND r.ticket<>''
            LEFT JOIN family_lookup n ON n.raw=r.emd WHERE (r.file,r.line) IN (SELECT file,line FROM emd_row WHERE ticket<>'' AND ticket IN (SELECT raw FROM family_lookup)
            UNION SELECT file,line FROM emd_row WHERE emd IN (SELECT raw FROM family_lookup)) ORDER BY r.file,r.line'''):
        yield list(r)


def matching(doc='', period=''):
    """(FROM and WHERE, arguments) of the EMD rows for a number and a month, each optional."""
    where, args = [], []
    doc = wildcard.clean(doc)
    if wildcard.used(doc):
        found, args = wildcard.either(wildcard.ticket('r.emd', doc), wildcard.ticket('r.ticket', doc))
        where.append(found)
    elif doc:
        key = number(doc)
        if not key:
            raise ValueError('Enter a 10- or 13-digit EMD or ticket number, or part of one with %.')
        short = [key] if len(key) == 10 else [key, key[3:]]
        marks = ','.join('?' * len(short))
        where.append(f"(r.emd IN ({marks}) OR (r.ticket<>'' AND r.ticket IN ({marks})))")
        args += short * 2
        if len(key) == 10:
            where[-1] = "(r.emd=? OR (r.ticket<>'' AND r.ticket=?) OR substr(r.emd,4)=? OR substr(r.ticket,4)=?)"
            args = [key] * 4
    if period.strip():
        where.append('f.period=?')
        args.append(e.period_key(period))
    return FROM + (' WHERE ' + ' AND '.join(where) if where else ''), args


ORDER = ' ORDER BY f.period DESC,r.file DESC,r.line'


def search(home, doc='', period='', page=0, size=25):
    import offsets
    page, size = offsets.paging(page, size)
    tail, args = matching(doc, period)
    need(home)
    with closing(e.db(home)) as c:
        schema(c)
        total = c.execute('SELECT count(*)' + tail, args).fetchone()[0]
        page = min(page, max(0, (total - 1) // size))
        rows = [list(r) for r in c.execute(f'SELECT {SELECT}{tail}{ORDER} LIMIT ? OFFSET ?', (*args, size, page * size))]
    return dict(headers=HEAD, rows=rows, total=total, page=page)
