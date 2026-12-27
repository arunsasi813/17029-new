"""EMD register: what the EMD file of a month says of each EMD coupon. Reference only.

A row of the file is a coupon of an EMD: Document is the EMD number, which is also the document number of an exception, Coupon No its coupon,
Gross prorate value the amount in FC, Prorate currency its currency, and Month of Uplift its month. RFIC and RFIS are kept with it. There is
no linked ticket and no AED amount. So an EMD can have several rows, one for each coupon.

The columns are recognised by their headings, whatever else is in the file, and any that are not can be chosen on the screen. A choice is
remembered for files with the same headings. The file itself is archived, and a row that an earlier upload has too is not added twice: with a
coupon and a month it is the same row when all that is stored of it is the same, else when the whole row is.

Files with other headings can be loaded as well, also with a linked ticket, an AED amount or a column for each coupon.

The month: a file can hold several. Each row keeps its own (uplift in linefiles.py, table emd_row), emd_month names those of
each file, and the file itself stands in the register, and in the archive, under the last one. Rows without a month take that of the file.

A file can also say the coupon behind the number (176-8200000001-2). Files loaded by an earlier version, which did not keep the coupon, or not
RFIC, RFIS and the month, are read once more from their stored originals (read_coupons). emd_coupon and emd_read name the uploads that were
read with them, with the line files they had then: an earlier version on another PC may write them anew without.
"""
import csv
import json
import re
import shutil
import tempfile
from collections import Counter
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import archive
import datastore
import engine as e
import linefiles
import originals
import wildcard

COUPONS = ('c1', 'c2', 'c3', 'c4')
FIELDS = (('emd', 'EMD number'), ('coupon', 'Coupon number'), ('ccy', 'Currency'), ('fc', 'Amount FC'), ('rfic', 'RFIC'), ('rfis', 'RFIS'), ('month', 'Month'),
          ('ticket', 'Linked ticket'), ('aed', 'Amount AED'), *((c, f'Coupon {i} FC') for i, c in enumerate(COUPONS, 1)))
LATER = ('coupon', *COUPONS)  # the fields that versions up to December 2026 do not know
NEWEST = ('rfic', 'rfis', 'month')  # and those that 2026.12.4 does not know
RARE = ('ticket', 'aed', *COUPONS)  # offered on the screen only where a file has them
PRORATE = ('gross prorate value', 'gross prorated value', 'gross prorate amount', 'gross prorate', 'prorate currency', 'prorate currency code')
NAMES = {
    'emd': ('emd number', 'emd no', 'emd', 'emd document number', 'emd document no', 'emd document', 'emd ticket number', 'emd doc no',
            'document number', 'document no', 'doc no', 'document', 'other reference'),
    'ticket': ('linked ticket', 'associated ticket', 'associated ticket number', 'related ticket', 'original ticket', 'in connection with',
               'issued in connection with', 'icw', 'icw ticket', 'ticket number', 'ticket no', 'tickets', 'ticket'),
    'ccy': ('prorate currency', 'prorate currency code', 'currency code', 'currency', 'ccy', 'curr', 'billing currency'),
    'fc': ('gross prorate value', 'gross prorated value', 'gross prorate amount', 'gross prorate', 'amount fc', 'fc amount', 'emd amount', 'emd fc', 'amount in fc', 'entered value', 'billed amount', 'amount', 'fc', 'value'),
    'aed': ('amount aed', 'aed amount', 'amount in default currency', 'amount in aed', 'accounted value aed', 'accounted value', 'base amount', 'aed'),
    'coupon': tuple(f'{a}{b}{c}' for a in ('', 'emd ', 'ticket ', 'associated ', 'flight ') for b in ('coupon', 'cpn') for c in (' number', ' no', ' nbr', ' num', '', ' id')),
    'rfic': ('rfic', 'rfic code', 'reason for issuance code'), 'rfis': ('rfis', 'rfis code', 'rfisc', 'reason for issuance sub code', 'reason for issuance subcode'),
    'month': ('month of uplift', 'uplift month', 'month uplift', 'uplifted month', 'mth of uplift', 'uplift period', 'period of uplift'),
    # A file with a column for each coupon: Coupon 1, CPN1 Amount, Amount Coupon 1, C1.
    **{c: tuple(x for w in ('coupon ', 'coupon', 'cpn ', 'cpn', 'emd coupon ', 'emd cpn ', 'c') for x in (
        *(f'{w}{i}{end}' for end in ('', ' amount', ' fc', ' value', ' amount fc', ' fc amount', ' amt', ' fare')), *(f'{start}{w}{i}' for start in ('amount ', 'fc ', 'value ', 'amt '))))
       for i, c in enumerate(COUPONS, 1)},
}
HEAD = ('EMD number', 'Coupon', 'RFIC', 'RFIS', 'Period', 'Currency', 'Amount FC', 'Source file', 'Source line', 'Linked ticket', 'Amount AED')
SOME = HEAD[-2:]  # shown only when a row has one: see trimmed()
POOL = 'EMD'
NUMBER = re.compile(r'(?:([0-9]{3})\s*-?\s*)?([0-9]{10})(?:\s*-\s*([0-9]*))?')
LINES = "(SELECT coalesce(group_concat(name),'') FROM (SELECT name FROM " + linefiles.CATALOG + " WHERE tbl='emd_row' AND file={0} ORDER BY name))"  # the files with the lines of an upload
COUPON = re.compile(r'[^0-9]*0*([1-4])(?:\.0+)?[^0-9]*')


def schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS emd_file(id INTEGER PRIMARY KEY,period TEXT NOT NULL,name TEXT NOT NULL,sha TEXT UNIQUE,actor TEXT,'
              'accepted INTEGER,duplicates INTEGER,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    linefiles.schema(c)
    c.execute('CREATE TABLE IF NOT EXISTS emd_layout(heads TEXT PRIMARY KEY,columns TEXT NOT NULL,actor TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE TABLE IF NOT EXISTS emd_coupon(file INTEGER PRIMARY KEY,lines TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS emd_read(file INTEGER PRIMARY KEY,lines TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS emd_month(file INTEGER NOT NULL,month TEXT NOT NULL,PRIMARY KEY(file,month)) WITHOUT ROWID')


def _plain(text):
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', str(text or '').casefold()).split())


def _cell(v):
    if v is None:
        return ''
    if type(v) is str:
        return v.replace('\xa0', ' ').strip()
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
            for ws in book.worksheets:
                ws.reset_dimensions()  # some programs write a wrong size
            if len(book.worksheets) > 1:
                sheets = [ws for ws in book.worksheets if any('emd' in guess([_cell(v) for v in r]) for r in ws.iter_rows(max_row=15, values_only=True))]
                sheet = sheets[0] if len(sheets) == 1 else book.worksheets[0]
            else:
                sheet = book.worksheets[0]
            with closing(sheet.iter_rows(values_only=True)) as rows:
                for n, row in enumerate(rows, 1):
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
    heads, seen = list(top[best][1]), {}
    for i, h in enumerate(heads):  # a heading that comes again gets a number, so that each can be chosen
        seen[h] = seen.get(h, 0) + 1
        if h and seen[h] > 1:
            heads[i] = f'{h} ({seen[h]})'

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
        if len(sample) == 200:
            break
    rows.close()
    with closing(e.db(home)) as c:
        schema(c)
        columns = _columns(c, heads)
    out = dict(headers=[h for h in heads if h], columns=columns, sample=sample[:3], fields=[list(f) for f in FIELDS if f[0] not in RARE or f[0] in columns])
    if 'month' in columns:  # as far as the first rows say it; the whole file is read when it is loaded
        at = heads.index(columns['month'])
        found = {m for r in sample if (m := _month(r[at] if at < len(r) else '', None))}
        out.update(optional=bool(found), monthly=columns['month'], first=min(found, default=''))
    return out


def _columns(c, heads):
    """Field -> heading: as chosen before for files with these headings, else by their names."""
    kept, named = c.execute('SELECT columns FROM emd_layout WHERE heads=?', (_key(heads),)).fetchone(), guess(heads)
    if not kept:
        return named
    kept = json.loads(kept[0])
    more = kept.pop('also', {k: named.get(k, '') for k in LATER})  # a choice made before there were coupons says nothing on them
    more.update(kept.pop('more') if 'more' in kept else {k: v for k, v in named.items() if k in NEWEST or k not in kept and _plain(v) in PRORATE})
    columns = {k: v for k, v in kept.items() if v in heads}
    return {**columns, **{k: v for k, v in more.items() if v in heads and v not in columns.values()}}


def _keep_columns(c, heads, columns, actor):
    """Remember them for the next file with these headings. The later fields are apart: an earlier version refuses a field it does not know, and leaves out 'also'."""
    c.execute('INSERT OR REPLACE INTO emd_layout(heads,columns,actor) VALUES(?,?,?)', (_key(heads), json.dumps({**{k: v for k, v in columns.items() if k not in (*LATER, *NEWEST)}, 'also': {k: columns.get(k, '') for k in LATER}, 'more': {k: columns.get(k, '') for k in NEWEST}}), actor))


def number(text):
    """A 10- or 13-digit document number without dashes or coupon, or '' when text is not one."""
    if len(text) in (11, 12) and text.isdigit():  # Excel took the zeros of the airline code off a number: 572858263649 is 057-2858263649
        text = text.zfill(13)
    m = NUMBER.fullmatch(text)
    return (m[1] or '') + m[2] if m else ''


def _month(text, line):
    """The month of a cell such as 2026-09, 202609, SEP-26, 09/2026 or a date, '' for an empty one. line: None gives '' for what is none."""
    text = text.strip()
    if not text:
        return ''
    if m := re.fullmatch(r'(20[0-9]{2})[-/. ]?(0?[1-9]|1[0-2])(?:[-/. ]?[0-3][0-9](?:[ T].*)?)?', text):
        return f'{m[1]}-{int(m[2]):02d}'
    if m := re.fullmatch(r'(?:[0-3]?[0-9][-/. ])?(0?[1-9]|1[0-2])[-/. ]?(20[0-9]{2})(?:[ T].*)?', text):
        return f'{m[2]}-{int(m[1]):02d}'
    try:
        return e.period_key(text)
    except ValueError:
        import uploads
        found = uploads.month_in(text + '.')[0] if re.search('[0-9]', text) else ''
        if not found and line is not None:
            raise ValueError(f'Row {line}: "{text[:40]}" is not a month with its year. Choose "Not in this file" for the column with the month and give the month of the file.') from None
        return found


def add_rows(home, c, ident, heads, rows, columns, period=''):
    """Store the rows below heads for upload ident, except those another upload has. period: the month of rows that do not say one, by default
    the last month of the others. Returns dict(added, repeated, skipped: rows without an EMD number, first: what the first of them has that is
    no number, period: that of the file, months: {month: rows})."""
    at, layout = {k: heads.index(v) for k, v in columns.items()}, _key(heads)
    skipped, wrong, first, months, known, uplift = 0, 0, '', Counter(), {}, {'month', 'coupon'} <= columns.keys()
    wide = not columns.keys().isdisjoint(COUPONS)  # a column with the amount of each coupon

    def amount(text, field, line):
        if not text or text == '-':
            return None
        try:
            return e.money(text)
        except ValueError as exc:
            raise ValueError(f'Row {line}: {columns[field]} is not an amount ({text[:40]}).') from exc

    def parsed():
        nonlocal skipped, wrong, first
        places, head = [at.get(k) for k in ('emd', 'ticket', 'ccy', 'fc', 'aed', 'coupon', *COUPONS, *NEWEST)], f'[{e.quoted(layout)}, ['
        for line, row in rows:
            emd, ticket, ccy, fc, aed, coupon, *by, rfic, rfis, month = ['' if i is None or i >= len(row) else row[i] for i in places]
            this = number(emd) if emd else ''
            if not this:  # a total or a note below the table, or a document that is no EMD
                skipped += 1
                if emd:
                    wrong, first = wrong + 1, first or f'{emd[:30]} in row {line}'
                continue
            of = number(ticket) if ticket else ''
            if ticket and not of:
                raise ValueError(f'Row {line}: {ticket[:40]} is not a 10- or 13-digit ticket number. Nothing was imported from this file.')
            if month not in known:
                known[month] = _month(month, line)
            months[known[month]] += 1
            fc, aed, ccy, rfic, rfis = amount(fc, 'fc', line), amount(aed, 'aed', line), ccy.upper()[:3], rfic[:20].upper(), rfis[:20].upper()
            by = [amount(x, k, line) for x, k in zip(by, COUPONS)] if wide else [None] * 4
            if uplift:  # what is stored of the row says that it is the same coupon, whatever else a later file has beside it
                same = f'uplift|{this}|{of}|{coupon.lstrip("0")}|{ccy}|{fc}|{aed}|{by if wide else ""}|{rfic}|{rfis}|{known[month]}'
            else:
                same = head + ', '.join(map(e.quoted, row)) + ']]'  # json.dumps([layout, row]), several times faster
            if wide and any(x is not None for x in by):
                fc = sum((x for x in by if x is not None), e.ZERO) if fc is None else fc
            elif k := _coupon(coupon, emd, ticket):
                by[k - 1] = fc
            yield line, this, of, ccy, fc, aed, *by, rfic or None, rfis or None, known[month] or None, linefiles.signature(sha256(same.encode()).digest())
    with linefiles.Lines(home, inputs=c) as files:
        found = files.write('emd_row', ident, parsed(), [x for x in uploads(c, archives=True) if x != ident])
    good = sum(months.values())
    if wrong > good:
        raise ValueError(f'The column {columns["emd"]} has no EMD numbers: {first} is not a 10- or 13-digit number. Choose the column with the EMD number. Nothing was imported from this file.')
    own = {m for m in months if m}
    period = max(own, default='') if not period or own and not months[''] else period
    if not period:
        raise ValueError('Choose the month.')
    total = Counter()
    for m, n in months.items():
        total[m or period] += n
    c.execute('DELETE FROM emd_month WHERE file=?', (ident,))
    if own:
        c.executemany('INSERT INTO emd_month VALUES(?,?)', [(ident, m) for m in sorted(own | {period})])
    _mark(c, ident)
    return dict(added=found['rows'], repeated=found['repeated'], skipped=skipped, first=first, period=period, months=dict(sorted(total.items())))


def _coupon(coupon, emd, ticket):
    """The coupon of a row, 1 to 4: from its own column, or what is behind the EMD number or the ticket. None when none of them says one."""
    for text in (coupon, *(m[3] or '' for m in map(NUMBER.fullmatch, (emd, ticket)) if m)):
        if m := COUPON.fullmatch(text):
            return int(m[1])


# The months of files whose lines are still those they were read with: an earlier version may have written them anew, or given the number to another file.
MONTHS = f"(SELECT m.file,m.month FROM emd_month m JOIN emd_read k ON k.file=m.file AND k.lines={LINES.format('m.file')})"
OF_MONTH = f"id IN (SELECT file FROM {MONTHS} WHERE month=? UNION SELECT id FROM emd_file WHERE period=? AND id NOT IN (SELECT file FROM {MONTHS}))"  # files with rows of a month


def uploads(c, period='', archives=False):
    found = [r[0] for r in (c.execute(f'SELECT id FROM emd_file WHERE {OF_MONTH} ORDER BY id', (period,) * 2) if period else c.execute('SELECT id FROM emd_file ORDER BY id'))]
    return found if archives else linefiles.used(c, 'emd_row', found)


def reread(home, c, ident, name, packed):
    """Store the rows of an archived EMD file for its upload ident once more. Returns how many it has now, and how many are left to other files."""
    before = c.execute('SELECT period FROM emd_file WHERE id=?', (ident,)).fetchone()[0]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / ('input' + Path(name).suffix.lower())
        with datastore.read_original(packed) as a, open(copy, 'wb') as b:
            shutil.copyfileobj(a, b, 1024 * 1024)
        heads, rows = _table(copy)
        with closing(rows):
            found = add_rows(home, c, ident, heads, rows, _columns(c, heads), before)
    if found['period'] != before:
        c.execute('UPDATE emd_file SET period=? WHERE id=?', (found['period'], ident))
    return found['added'], found['repeated']


def _mark(c, ident):
    """Note that the lines an upload has now were read with all this version keeps."""
    for table in ('emd_coupon', 'emd_read'):
        c.execute(f'INSERT OR REPLACE INTO {table} SELECT ?,{LINES.format("?")}', (ident, ident))


def unread(c):
    """The uploads in use whose lines an earlier version wrote, without coupons, or without RFIC, RFIS and month: [(id, name, sha)]."""
    used = set(uploads(c))
    return [tuple(r) for r in c.execute(f'SELECT id,name,sha FROM emd_file f WHERE {LINES.format("f.id")} IS NOT (SELECT lines FROM emd_coupon k WHERE k.file=f.id) OR {LINES.format("f.id")} IS NOT (SELECT lines FROM emd_read k WHERE k.file=f.id) ORDER BY id') if r[0] in used]


def _has_coupons(packed, name, c):
    """Whether a stored original says more than an earlier version kept: the coupon of its rows, by its headings and its first rows, RFIC, RFIS,
    the month, or its amounts under the headings with prorate."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / ('input' + Path(name).suffix.lower())
        with datastore.read_original(packed) as a, open(copy, 'wb') as b:
            shutil.copyfileobj(a, b, 1024 * 1024)
        heads, rows = _table(copy)
        with closing(rows):
            columns = _columns(c, heads)
            if columns.keys() & {'coupon', *COUPONS, *NEWEST} or any(_plain(v) in PRORATE for v in columns.values()):
                return True
            at = [heads.index(columns[k]) for k in ('emd', 'ticket') if k in columns]
            return any(_coupon('', *[row[i] if i < len(row) else '' for i in (at * 2)[:2]]) for _, (_, row) in zip(range(500), rows))


def read_coupons(home, save=lambda label, fn: fn(), say=lambda text: None):
    """Read the coupons, RFIC, RFIS and months of files loaded before they were kept, one save for each file. Returns (files that have them,
    names of the files that could not be read again: their rows stay as they are)."""
    with closing(e.db(home)) as c:
        schema(c)
        waiting = unread(c)
    done, lost = 0, []
    for i, (ident, name, sha) in enumerate(waiting, 1):
        say(f'Reading the coupons of {name}' + (f', EMD file {i} of {len(waiting)}' if len(waiting) > 1 else ''))
        packed = datastore.stored(home, 'objects', sha or 'none')

        def read(has):
            with closing(e.db(home)) as c, c:
                if has:
                    linefiles.ready(home, c, 'emd_sig')
                c.execute('BEGIN IMMEDIATE')
                if ident not in {r[0] for r in unread(c)}:  # another PC was quicker
                    return
                if not has:
                    _mark(c, ident)
                else:
                    count = c.execute('SELECT accepted+duplicates FROM emd_file WHERE id=?', (ident,)).fetchone()[0]
                    linefiles.drop(c, 'emd_row', ident)
                    now, left = reread(home, c, ident, name, packed)
                    if now + left != count:
                        raise ValueError('The file gives another number of rows than it did.')
                    c.execute('UPDATE emd_file SET accepted=?,duplicates=? WHERE id=?', (now, left, ident))  # a coupon that another file has too is told apart better now
        try:
            if not packed.is_file():
                raise ValueError('The stored original is missing.')
            with closing(e.db(home)) as c:
                has = _has_coupons(packed, name, c)
            save('Coupons of EMD files', lambda: read(has))
            done += has
        except (ValueError, OSError):
            lost.append(name)
            save('Coupons of EMD files', lambda: read(False))
    return done, lost


def upload(home, path, period, actor, columns=None):
    path, period = Path(path), e.period_key(period) if str(period or '').strip() else ''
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
        with closing(rows), closing(e.db(home)) as c, c:
            schema(c)
            c.commit()
            linefiles.ready(home, c, 'emd_sig')  # repeated rows are found against every earlier upload
            c.execute('BEGIN IMMEDIATE')
            old = c.execute('SELECT period FROM emd_file WHERE sha=?', (sha,)).fetchone()
            if old:
                raise ValueError(f'This file is already registered for {old[0]}.')
            if not period and 'month' not in columns:
                raise ValueError('Choose the month.')
            ident = c.execute('INSERT INTO emd_file(period,name,sha,actor) VALUES(?,?,?,?)', (period, path.name, sha, actor)).lastrowid
            found = add_rows(home, c, ident, heads, rows, columns, period)
            if not found['added'] + found['repeated']:
                raise ValueError('No EMD rows were found below the headings.')
            period = found['period']
            archive.refuse(c, POOL, period)
            c.execute('UPDATE emd_file SET period=?,accepted=?,duplicates=? WHERE id=?', (period, found['added'], found['repeated'], ident))
            _keep_columns(c, heads, columns, actor)
            originals.keep(c, home, copy, POOL, ident, actor, path.name)
            if not (objects / sha).exists():
                datastore.keep(copy, objects / sha)
    return dict(inserted=found['added'], duplicates=found['repeated'], skipped=found['skipped'], month=period, months=found['months'] if 'month' in columns else {}, first=found['first'])


FROM = ' FROM emd_row r JOIN emd_file f ON f.id=r.file'
# The coupons a row has an amount for: '2', or '1, 2' of a file with a column for each.
SAYS = "replace(trim(" + '||'.join(f"CASE WHEN {{0}}.{c} IS NULL THEN '' ELSE '{i} ' END" for i, c in enumerate(COUPONS, 1)) + "),' ',', ')"
MONTH = "coalesce(r.uplift,f.period)"  # of a row
COLUMNS = ('r.emd', SAYS.format('r'), 'r.rfic', 'r.rfis', MONTH, 'r.ccy', 'r.fc', 'f.name', 'r.line', 'r.ticket', 'r.aed')
SELECT = ','.join(COLUMNS)


def matched(c):
    """EMD rows of a ticket family (c has the temporary tables family_lookup of view360 and emd_row)."""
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
        where += ['r.near', found]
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
        where.append(MONTH + '=?')
        args.append(e.period_key(period))
    return FROM + (' WHERE ' + ' AND '.join(where) if where else ''), args


ORDER = ' ORDER BY f.period DESC,r.file DESC,r.line'


def newest(c, month=''):
    """The uploads in the order their rows are shown."""
    return linefiles.used(c, 'emd_row', [r[0] for r in (c.execute(f'SELECT id FROM emd_file WHERE {OF_MONTH} ORDER BY period DESC,id DESC', (month,) * 2) if month else c.execute('SELECT id FROM emd_file ORDER BY period DESC,id DESC'))])


def months(c):
    """{file: the months of its rows}, for the files that have them in a column."""
    out = {}
    for ident, month in c.execute(f'SELECT file,month FROM {MONTHS} ORDER BY file,month'):
        out.setdefault(ident, []).append(month)
    return out


def trimmed(rows, at=0):
    """(headings, rows) without the linked ticket and the AED amount when no row has them. at: columns before those of HEAD."""
    drop = [at + i for i, name in enumerate(HEAD) if name in SOME and not any(r[at + i] for r in rows)]
    return [h for i, h in enumerate(HEAD, at) if i not in drop], [[v for i, v in enumerate(r) if i not in drop] for r in rows]


def opened(home, c, doc='', period=''):
    """Where the SQL of matching() runs: linefiles.search() for a number, a part of one, or all rows of a month."""
    doc = wildcard.clean(doc)
    return linefiles.search(home, c, 'emd_row', ('emd', 'ticket'), doc if wildcard.used(doc) else number(doc), uploads(c, e.period_key(period) if period.strip() else ''))


def search(home, doc='', period='', page=0, size=25):
    import offsets
    page, size = offsets.paging(page, size)
    tail, args = matching(doc, period)
    with closing(e.db(home)) as c:
        schema(c)
        month = e.period_key(period) if period.strip() else ''
        mixed = month and any(month in found and len(found) > 1 for found in months(c).values())
        if wildcard.clean(doc) or mixed:  # some rows of an upload
            with opened(home, c, doc, period) as found:
                total = found.execute('SELECT count(*)' + tail, args).fetchone()[0]
                page = min(page, max(0, (total - 1) // size))
                rows = [list(r) for r in found.execute(f'SELECT {SELECT}{tail}{ORDER} LIMIT ? OFFSET ?', (*args, size, page * size))]
        else:  # only the uploads the page shows are read
            count = linefiles.counts(c, 'emd_row')
            files = [(ident, count.get(ident, 0)) for ident in newest(c, month)]
            total = sum(n for _, n in files)
            page, rows = min(page, max(0, (total - 1) // size)), []
            parts = linefiles.pages(files, page, size)
            with linefiles.Lines(home, inputs=c) as lines:
                if parts:
                    lines.register(c, 'emd_row', [x for x, _, _ in parts])
                for ident, start, take in parts:
                    rows += [list(r) for r in lines.execute(f'SELECT {SELECT}{FROM} WHERE r.file=? AND r.line IN ({lines.page("emd_row", ident, start, take)}) ORDER BY r.line', (ident,))]
        note = archive.note(c, POOL, e.period_key(period) if period.strip() else '')
    head, rows = trimmed(rows)
    return dict(headers=head, rows=rows, total=total, page=page, note=note)
