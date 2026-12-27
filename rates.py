"""Exchange rates to AED from the monthly rate file, and the rule for when they are used.

Generation converts a CCD invoice with the OF Currency Conv Rate or with an uploaded monthly rate, and
the result is checked against what OF booked for the invoice (its Accounted Value). What is left is the
exchange difference. The person who generates chooses one of WAYS. weigh() works out what each rate would
give for an invoice, pick() takes the rate of a way, and Differences compares the ways for a whole run.
Every line keeps the rate used and where it came from.

Rates are kept once per currency, month and upload; the latest upload of a month is the one in use,
and an upload stores only the rates that are new or changed.
"""
import csv
import hashlib
import heapq
import re
from collections import namedtuple
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import engine as e
import originals

HEADS = {
    'ccy': ('currency', 'currency code', 'ccy', 'from currency', 'curr'),
    'month': ('month', 'period', 'accounting month', 'accounting period', 'rate month', 'coverage month'),
    'rate': ('rate', 'exchange rate', 'rate to aed', 'aed rate', 'conversion rate', 'exch rate', 'conv rate'),
}
LIST_HEAD = ('Month', 'Currency', 'Rate to AED', 'Source file', 'Uploaded by', 'Uploaded UTC')
HALF_CENT = Decimal('0.005')
MAX_RATE = Decimal(100000)


def schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS fx_file(id INTEGER PRIMARY KEY, name TEXT NOT NULL, sha TEXT NOT NULL, actor TEXT NOT NULL, '
              'added INTEGER NOT NULL, changed INTEGER NOT NULL, at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE TABLE IF NOT EXISTS fx_rate(ccy TEXT NOT NULL, period TEXT NOT NULL, file INTEGER NOT NULL REFERENCES fx_file(id), '
              'rate TEXT NOT NULL, PRIMARY KEY(ccy, period, file)) WITHOUT ROWID')


SOURCE = 'Rate file '  # how a line says that its rate came from the exchange rate file


def current(c):
    """The rates in use: (currency, month) -> Decimal. The latest upload of a month wins."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='fx_rate'").fetchone():
        return {}
    return {(r[0], r[1]): Decimal(r[2]) for r in c.execute('SELECT ccy,period,rate FROM fx_rate ORDER BY ccy,period,file')}


# ---- which rate converts an invoice ----------------------------------------------------------------

def month_of(value):
    """The month of an OF date such as 2026-09-18, 18-SEP-26 or 09/18/2026 (month first), or '' when it has none."""
    text = str(value or '').strip()
    m = re.match(r'(\d{1,2})/(\d{1,2})/(\d{4})\b', text)
    if m:
        a, b, year = int(m[1]), int(m[2]), m[3]
        month = a if a <= 12 else b
        return f'{year}-{month:02d}' if 1 <= month <= 12 else ''
    m = re.match(r'(20\d{2})-(0[1-9]|1[0-2])(?:-\d{2})?\b', text)
    if m:
        return f'{m[1]}-{m[2]}'
    try:
        return e.ccd_process_date(text.split(' ')[0])[:7]
    except ValueError:
        return ''


def of_rate(ccy, raws):
    """The one valid rate OF gives for an invoice. Raises ValueError with what is wrong when there is none."""
    rates = set()
    for raw in raws:
        if not raw and ccy == 'AED':
            rates.add(Decimal(1))
            continue
        try:
            r = e.val(raw)
        except ValueError:
            raise ValueError('Missing or invalid OF Currency Conv Rate.') from None
        if r <= 0 or (ccy == 'AED' and r != 1):
            raise ValueError('Invalid OF Currency Conv Rate; an AED posting must have a rate of 1.')
        rates.add(r)
    if len(rates) != 1:
        raise ValueError('Conflicting OF Currency Conv Rates for the same invoice and currency.')
    return rates.pop()


# Which rate converts the invoices of a run.
#   differ  the OF rate; an uploaded one where the OF rate leaves an exchange difference and the uploaded one comes nearer
#   file    the uploaded rate for every invoice; the OF rate only where none is uploaded
#   of      the OF rate, whatever the difference
WAYS = {'differ': 'Uploaded rate where there is an exchange difference', 'file': 'Uploaded rate for every invoice', 'of': 'OF rate for every invoice'}
Weighed = namedtuple('Weighed', 'ccy posted trouble booked rounding off months files')


def weigh(ccy, raws, billed, booked, dates, period, fx):
    """What each rate would give for one invoice.

    ccy, raws    billing currency and the OF Currency Conv Rate text of each posting of the invoice
    billed       signed billed amounts of its CCD lines
    booked       the AED OF booked for it (sum of Accounted Value)
    dates        its OF Invoice Dates; the uploaded rate of their month comes first, then that of period
    posted is the OF rate or None, with trouble saying why, and off its difference to booked. months: where an uploaded rate
    is looked for; files: [(month, rate, difference)] of those that are uploaded.
    """
    def off(rate):
        return sum((e.round2(b * rate) for b in billed), e.ZERO) - booked
    trouble, posted = '', None
    try:
        posted = of_rate(ccy, raws)
    except ValueError as exc:
        trouble = str(exc)
    named = {m for m in map(month_of, dates) if m}
    months = list(dict.fromkeys([*(named if len(named) == 1 else ()), period]))
    files = [] if ccy == 'AED' else [(m, fx[ccy, m], off(fx[ccy, m])) for m in months if (ccy, m) in fx]
    # Each line and each posting is rounded on its own: a difference within that rounding is a tie.
    return Weighed(ccy, posted, trouble, booked, HALF_CENT * (len(billed) + len(raws)), None if posted is None else off(posted), months, files)


def pick(w, way='differ'):
    """The rate of one invoice: (rate, source, note, difference to OF). source: 'OF' or 'Rate file <month>'; note: '' or a line for
    the issues list. Raises ValueError when there is no rate."""
    if w.ccy == 'AED':
        if w.posted is None:
            raise ValueError(w.trouble)
        return w.posted, 'OF', '', w.off
    ties = w.posted is not None and abs(w.off) <= w.rounding
    ask = f'Upload the exchange rate file with {w.ccy} for {w.months[0]} to use its rate.'
    gives = lambda: f'OF rate {w.posted} gives AED {w.booked + w.off:,.2f}; OF booked {w.booked:,.2f} (difference {w.off:+,.2f}).'
    if way == 'of':
        if w.posted is None:
            raise ValueError(f'{w.trouble} No rate was chosen: this run uses OF rates only. Generate with the uploaded exchange rates to use the rate of the file.')
        return w.posted, 'OF', '' if ties else gives() + ' This run uses OF rates only.', w.off
    if ties and (way == 'differ' or not w.files):
        return w.posted, 'OF', '', w.off
    if not w.files:
        if w.posted is None:
            raise ValueError(f'{w.trouble} No rate was chosen. {ask}')
        return w.posted, 'OF', f'{gives()} {ask}', w.off
    month, rate, off = w.files[0] if way == 'file' else min(w.files, key=lambda x: abs(x[2]))
    source = SOURCE + month
    if w.posted is None:
        return rate, source, f'{w.trouble} Rate {rate} of the exchange rate file ({w.ccy} {month}) was used; difference to OF {off:+,.2f} AED.', off
    if way == 'file':
        return rate, source, '' if abs(off) <= w.rounding else (f'Rate {rate} of the exchange rate file ({w.ccy} {month}) differs from the booked AED by {off:+,.2f}; '
                                                                f'OF rate {w.posted} differs by {w.off:+,.2f}.'), off
    if abs(off) < abs(w.off):
        return rate, source, (f'OF rate {w.posted} differs from the booked AED by {w.off:+,.2f}; rate {rate} of the exchange rate file '
                              f'({w.ccy} {month}) differs by {off:+,.2f} and was used.'), off
    return w.posted, 'OF', (f'OF rate {w.posted} differs from the booked AED by {w.off:+,.2f}; rate {rate} of the exchange rate file '
                            f'({w.ccy} {month}) is not nearer ({off:+,.2f}), so the OF rate was kept.'), w.off


def choose(ccy, raws, billed, booked, dates, period, fx, way='differ'):
    """weigh() and pick() in one: (rate, source, note)."""
    return pick(weigh(ccy, raws, billed, booked, dates, period, fx), way)[:3]


class Differences:
    """The exchange differences of a run: what each way gives, by currency, and the invoices that differ."""
    HEAD = ('Subnominal', 'Period', 'Invoice Number', 'OF DOC', 'Currency', 'Billed amount', 'OF AED', 'Exchange difference (AED)', 'Rate used', 'Rate source', 'OF rate', 'Difference by OF (AED)',
            'Uploaded rate', 'Month of the uploaded rate', 'Difference by upload (AED)')
    MONEY, BY = (5, 6, 7, 11, 14), ('Subnominal', 'Period', 'Currency', 'Invoices', 'Uploaded where different (AED)', 'Uploaded for all (AED)', 'OF for all (AED)')  # BY: the ways in their order
    SHOWN = 200

    def __init__(self, way, write=lambda row: None):
        if way not in WAYS:
            raise ValueError('Choose a listed way to use the exchange rates.')
        self.way, self.write, self.scopes, self.lacking, self.top, self.count = way, write, {}, {}, [], 0

    def add(self, sub, period, inv, ofdoc, billed, w):
        """One invoice in a foreign currency, also when no rate can be chosen for it."""
        got = {}
        for way in WAYS:
            try:
                got[way] = pick(w, way)
            except ValueError:
                got[way] = None
        totals = self.scopes.setdefault((sub, period, w.ccy), dict(n=0, **{way: [e.ZERO, 0, 0] for way in WAYS}))  # AED, invoices that differ, invoices without a rate
        totals['n'] += 1
        for way, x in got.items():
            one = totals[way]
            if x is None:
                one[2] += 1
            else:
                one[0] += x[3]
                one[1] += abs(x[3]) > w.rounding
        if not w.files:
            key = sub, period, w.ccy, w.months[0]
            self.lacking[key] = self.lacking.get(key, 0) + 1
        if any(x is None or x[3] for x in got.values()):
            used, (month, rate, off) = got[self.way], w.files[0] if w.files else ('', None, None)
            row = (sub, period, inv, ofdoc, w.ccy, billed, w.booked, used and used[3], used and used[0], used[1] if used else 'No usable rate', w.posted, w.off, rate, month, off)
            self.write(row)
            self.count += 1
            size = abs(used[3]) if used else abs(w.booked), max(abs(x[3]) if x else abs(w.booked) for x in got.values())  # the largest of the draft first
            heapq.heappush(self.top, (size, -self.count, [str(v) if isinstance(v, Decimal) else v for v in row]))
            if len(self.top) > self.SHOWN:
                heapq.heappop(self.top)

    def of(self, sub, period):
        """{way: (AED, invoices without a rate)} of one subnominal and month."""
        mine = [t for (s, p, _), t in self.scopes.items() if (s, p) == (sub, period)]
        return {way: (sum((t[way][0] for t in mine), e.ZERO), sum(t[way][2] for t in mine)) for way in WAYS} if mine else {}

    def told(self):
        """For the screen, or None without an invoice in a foreign currency."""
        if not self.scopes:
            return None
        every = lambda way, i: sum((t[way][i] for t in self.scopes.values()), e.ZERO if i == 0 else 0)
        return dict(way=self.way, invoices=sum(t['n'] for t in self.scopes.values()),
                    ways=[dict(way=way, name=name, aed=str(every(way, 0)), differ=every(way, 1), without=every(way, 2)) for way, name in WAYS.items()],
                    by_headers=self.BY, by=[[*key, t['n'], *(str(t[way][0]) for way in WAYS)] for key, t in self.scopes.items()],
                    lacking=[[ccy, month, sum(n for (*_, c, m), n in self.lacking.items() if (c, m) == (ccy, month))] for ccy, month in sorted({k[2:] for k in self.lacking})],
                    headers=self.HEAD, rows=[row for *_, row in sorted(self.top, reverse=True)], count=self.count)


# ---- the rate file ------------------------------------------------------------------------------------

def _sheets(path):
    """Yield (sheet name, rows) of an .xlsx, or the single table of a .csv."""
    if path.suffix.lower() == '.csv':
        with path.open(encoding='utf-8-sig', newline='') as f:
            yield path.name, enumerate(csv.reader(f), 1)
        return
    from openpyxl import load_workbook
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in book.worksheets:
            ws.reset_dimensions()  # some programs write a wrong size
            yield ws.title, enumerate(ws.iter_rows(values_only=True), 1)
    finally:
        book.close()


def _month(value, line):
    if isinstance(value, (date, datetime)):
        return value.strftime('%Y-%m')
    text = str(value or '').strip()
    try:
        return e.period_key(text)
    except ValueError:
        found = month_of(text)
        if not found:
            raise ValueError(f'Row {line}: enter the month as 2026-09, SEP-26 or a date.') from None
        return found


def _number(value, line):
    try:
        rate = Decimal(repr(value)) if isinstance(value, float) else e.val(str(value if value is not None else ''))
    except (ValueError, ArithmeticError):
        raise ValueError(f'Row {line}: the rate is missing or not a number.') from None
    if not 0 < rate <= MAX_RATE:
        raise ValueError(f'Row {line}: the rate must be above zero.')
    return rate.normalize()


def read(path, period=''):
    """The rates in a workbook or CSV: {(currency, month): rate}. period is used when the file has no month column."""
    path = Path(path)
    if path.suffix.lower() not in ('.xlsx', '.csv'):
        raise ValueError('Choose an Excel workbook (.xlsx) or a CSV file with the exchange rates.')
    for _, rows in _sheets(path):
        columns = None
        found = {}
        for n, row in rows:
            if columns is None:
                if n > 15:
                    break
                names = [' '.join(str(x if x is not None else '').split()).casefold() for x in row]
                spot = {k: [names.index(x) for x in options if x in names] for k, options in HEADS.items()}  # the usual name comes first
                if spot['ccy'] and spot['rate']:
                    if any(names.count(names[v[0]]) > 1 for v in spot.values() if v):
                        raise ValueError('The currency, month and rate columns must each appear once.')
                    columns = {k: v[0] for k, v in spot.items() if v}
                    if 'month' not in columns and not period:
                        raise ValueError('The file has no Month column. Choose the month these rates are for.')
                continue
            get = lambda k: row[columns[k]] if columns[k] < len(row) else None
            ccy = str(get('ccy') or '').strip().upper()
            if not ccy and get('rate') in (None, ''):
                continue
            if not re.fullmatch(r'[A-Z]{3}', ccy):
                raise ValueError(f'Row {n}: {ccy or "the currency"} is not a three-letter currency code.')
            key = ccy, _month(get('month'), n) if 'month' in columns else period
            rate = _number(get('rate'), n)
            if ccy == 'AED' and rate != 1:
                raise ValueError(f'Row {n}: the AED rate must be 1.')
            if found.setdefault(key, rate) != rate:
                raise ValueError(f'Row {n}: {ccy} {key[1]} appears twice with different rates.')
        if columns is not None:
            if not found:
                raise ValueError('The file has no rates below its headings.')
            return found
    raise ValueError('No sheet has the headings Currency and Rate (and Month). Check the file.')


def upload(home, path, period, actor):
    """Register a rate file. Returns how many rates are new, changed and unchanged."""
    path = Path(path)
    if not 0 < path.stat().st_size <= 20 * 1024 * 1024:
        raise ValueError('The exchange rate file must be between 1 byte and 20 MB.')
    period = e.period_key(period) if period else ''
    data = path.read_bytes()
    found = read(path, period)
    with closing(e.db(home)) as c, c:
        schema(c)
        c.execute('BEGIN IMMEDIATE')
        have = current(c)
        new = {k: v for k, v in found.items() if k not in have}
        changed = {k: v for k, v in found.items() if k in have and have[k] != v}
        if new or changed:
            sha = hashlib.sha256(data).hexdigest()
            ident = c.execute('INSERT INTO fx_file(name, sha, actor, added, changed) VALUES(?,?,?,?,?)',
                              (path.name, sha, actor, len(new), len(changed))).lastrowid
            c.executemany('INSERT INTO fx_rate(ccy, period, file, rate) VALUES(?,?,?,?)',
                          [(ccy, month, ident, format(rate, 'f')) for (ccy, month), rate in sorted((new | changed).items())])
            originals.keep(c, home, path, 'Exchange rates', ident, actor)
    changes = [f'{ccy} {month}: {have[ccy, month]:f} to {rate:f}' for (ccy, month), rate in sorted(changed.items())]
    return dict(added=len(new), changed=len(changed), same=len(found) - len(new) - len(changed), changes=changes[:20],
                months=sorted({m for _, m in found}))


def matching(ccy='', period=''):
    """(FROM and WHERE, arguments) of the rates in use for a currency and a month, each optional."""
    where, args = [], []
    if ccy.strip():
        where.append('r.ccy=?')
        args.append(ccy.strip().upper())
    if period.strip():
        where.append('r.period=?')
        args.append(e.period_key(period))
    return (' FROM fx_rate r JOIN fx_file f ON f.id=r.file WHERE r.file=(SELECT max(file) FROM fx_rate x WHERE x.ccy=r.ccy AND x.period=r.period)'
            + ''.join(' AND ' + w for w in where)), args


SELECT, ORDER = 'SELECT r.period,r.ccy,r.rate,f.name,f.actor,f.at', ' ORDER BY r.period DESC,r.ccy'


def search(home, ccy='', period='', page=0, size=25):
    import offsets
    page, size = offsets.paging(page, size)
    frm, args = matching(ccy, period)
    with closing(e.db(home)) as c:
        schema(c)
        total = c.execute('SELECT count(*)' + frm, args).fetchone()[0]
        page = min(page, max(0, (total - 1) // size))
        rows = [list(r) for r in c.execute(SELECT + frm + ORDER + ' LIMIT ? OFFSET ?', (*args, size, page * size))]
    return dict(headers=LIST_HEAD, rows=rows, total=total, page=page)
