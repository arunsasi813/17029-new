"""Exchange rates to AED from the monthly rate file, and the rule for when they are used.

Generation converts a CCD invoice with the OF Currency Conv Rate. That rate is not always right, so
the result is checked against what OF booked for the invoice (its Accounted Value). When it does
not tie, or OF gives no usable rate, the uploaded rate of the invoice's month is tried, and the
rate that comes nearest to the booked amount is used. choose() is that rule; every line keeps the
rate used and where it came from, and each use of a file rate is listed in the run's issues.

Rates are kept once per currency, month and upload; the latest upload of a month is the one in use,
and an upload stores only the rates that are new or changed.
"""
import csv
import hashlib
import re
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


def choose(ccy, raws, billed, booked, dates, period, fx):
    """Pick the rate for one invoice.

    ccy, raws    billing currency and the OF Currency Conv Rate text of each posting of the invoice
    billed       signed billed amounts of its CCD lines
    booked       the AED OF booked for it (sum of Accounted Value)
    dates        its OF Invoice Dates; their month's file rate is tried first, then period's
    Returns (rate, source, note): source 'OF' or 'Rate file <month>', note '' or a line for the issues list.
    """
    def off(rate):
        return sum((e.round2(b * rate) for b in billed), e.ZERO) - booked
    trouble, posted = '', None
    try:
        posted = of_rate(ccy, raws)
    except ValueError as exc:
        trouble = str(exc)
    if ccy == 'AED':
        if trouble:
            raise ValueError(trouble)
        return posted, 'OF', ''
    # Each line and each posting is rounded on its own: a difference within that rounding is a tie.
    rounding = HALF_CENT * (len(billed) + len(raws))
    if posted is not None and abs(off(posted)) <= rounding:
        return posted, 'OF', ''
    months = {m for m in map(month_of, dates) if m}
    order = [*(months if len(months) == 1 else ()), period]
    month = next((m for m in order if (ccy, m) in fx), None)
    if month is None:
        ask = f'Upload the exchange rate file with {ccy} for {order[0]} to use its rate.'
        if posted is None:
            raise ValueError(f'{trouble} No rate was chosen. {ask}')
        return posted, 'OF', f'OF rate {posted} gives AED {booked + off(posted):,.2f}; OF booked {booked:,.2f} (difference {off(posted):+,.2f}). {ask}'
    rate, source = fx[ccy, month], SOURCE + month
    if posted is None:
        return rate, source, f'{trouble} Rate {rate} of the exchange rate file ({ccy} {month}) was used; difference to OF {off(rate):+,.2f} AED.'
    if abs(off(rate)) < abs(off(posted)):
        return rate, source, (f'OF rate {posted} differs from the booked AED by {off(posted):+,.2f}; rate {rate} of the exchange rate file '
                              f'({ccy} {month}) differs by {off(rate):+,.2f} and was used.')
    return posted, 'OF', (f'OF rate {posted} differs from the booked AED by {off(posted):+,.2f}; rate {rate} of the exchange rate file '
                          f'({ccy} {month}) is not nearer ({off(rate):+,.2f}), so the OF rate was kept.')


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
                spot = {k: [i for i, x in enumerate(names) if x in options] for k, options in HEADS.items()}
                if spot['ccy'] and spot['rate']:
                    if any(len(v) > 1 for v in spot.values()):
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
