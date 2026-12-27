"""What a picked file is, from its content: a monthly source (OF, SLP, CCD, Exchange IT) or a register file.

The headings decide the kind. An SLP3209 file is an SLP source, LG or RAF by the accounts in its
lines. Months and the subnominal are proposed from the lines, or from the file name where the lines
do not say. Nothing is stored here: the screen shows the proposal, and loading checks it again.
"""
import re
from collections import Counter
from contextlib import closing
from pathlib import Path

import datastore
import emd
import engine as e
import generation as g
import headings
import rates
import related
import ticket360

SOURCES = ('OF', 'SLP', 'CCD', 'Exchange IT')
REISSUED = {'DOCUMENT', 'REISSUED TICKET', 'REISSUED DOCUMENT'}


class Unknown(ValueError):
    """The headings match nothing the app loads: the user can still say what the file is."""


def _by_headings(rows, name):
    """The register whose headings are among the first rows of a table, or ''. EMD files have no fixed
    layout, so one is only proposed when a heading or the file name says EMD."""
    best = ''
    for row in rows:
        heads = [' '.join(str(v if v is not None else '').split()) for v in row]
        low = [h.casefold() for h in heads]
        if not headings.lacking(row, g.AUX['Exchange IT']):
            return 'Exchange IT'
        try:
            if related.paid_heads(row):
                return 'Paid Seat'
        except ValueError:  # it is one, and loading it says what is missing
            return 'Paid Seat'
        plain = {emd._plain(h) for h in heads}
        if plain & set(emd.PRORATE) and 'emd' in emd.guess(heads):
            return 'EMD'
        if 'original ticket' in low and REISSUED & {h.upper() for h in heads}:
            return 'Reissue'
        if set(low) & set(rates.HEADS['ccy']) and set(low) & set(rates.HEADS['rate']) and not any('emd' in h for h in low):
            return 'Exchange rates'
        if not best and ('emd' in name.casefold() or any('emd' in h for h in low)) and 'emd' in emd.guess(heads):
            best = 'EMD'
    return best


def _scan(path, role, fields):
    """Count the combinations of fields over all lines of a text source; quick, without checking the lines."""
    sep = e.SPECS[role][0]
    out, at = Counter(), None
    with datastore.open_text(path) as f:
        for line in f:
            cols = line.rstrip('\r\n').split(sep)
            if at is None:
                found = e.heading([c.strip().removeprefix('\ufeff').removeprefix('\\uFEFF') for c in cols], role)
                if found:
                    at = [found[1][found[0].index(x)] for x in fields]
                continue
            try:
                out[tuple(cols[i].strip() for i in at)] += 1
            except IndexError:
                continue  # a short or blank line: loading reports it with its number
    return out


def _source_of(path):
    """OF, SLP or CCD when the first lines hold their headings, else ''."""
    with datastore.open_text(path) as f:
        for n, line in enumerate(f):
            line = line.strip('\r\n').removeprefix('\ufeff').removeprefix('\\uFEFF')
            for role, (sep, required) in e.SPECS.items():
                if sep in line and not headings.lacking(line.split(sep), required):
                    return role
            if n >= 30:
                return ''
    return ''


def _lines(n):
    return f'{n:,} line' + ('' if n == 1 else 's')


def _months(counted):
    found = Counter()
    for (text, *_), n in counted.items():
        try:
            found[e.period_key(text)] += n
        except ValueError:
            continue
    return found


def _of(path):
    counted = _scan(path, 'OF', ('Financial Period', 'Nominal', 'Sub Nominal'))
    ours = {k: n for k, n in counted.items() if k[1] == '17029'}
    if not ours:
        raise ValueError('This OF file has no lines for nominal 17029.')
    subs = sorted({k[2].upper() for k in ours if re.fullmatch(r'[Mm][0-9]{1,6}', k[2])})
    months = sorted(_months(ours))
    if not months:
        raise ValueError('This OF file has no valid Financial Period.')
    note = _lines(sum(ours.values())) + ', ' + (f'subnominal {subs[0]} only' if len(subs) == 1 else f'{len(subs)} subnominals')
    return dict(period=', '.join(months), note=note, subs=subs[0] if len(subs) == 1 else '')


def _slp(home, path):
    """SLP source, LG or RAF, by the accounts of the lines."""
    accounts = Counter()
    for (code,), n in _scan(path, 'SLP', ('Account Code',)).items():
        accounts[code] += n
    if not accounts:
        raise ValueError('This SLP3209 file has no lines.')
    own = [a for a in accounts if re.fullmatch(r'17029-[0-9]{1,6}', a)]
    if len(own) == len(accounts):
        if len(own) > 1:
            raise ValueError(f'This SLP file has lines of {len(own)} subnominals ({", ".join("M" + a[6:] for a in sorted(own)[:5])}). Load one file for each subnominal.')
        return 'SLP', dict(note=_lines(accounts[own[0]]), subs='M' + own[0][6:])
    with closing(e.db(home)) as c:
        ticket360.schema(c)
        for role in ticket360.DEFAULT:
            if set(accounts) <= set(ticket360.get_codes(c, role)):
                return role, dict(note=_lines(sum(accounts.values())))
    raise ValueError('The accounts in this SLP3209 file belong to no single pool: ' + ', '.join(sorted(accounts)[:6]) + ('…' if len(accounts) > 6 else '')
                     + '. LG and RAF accounts are set on their screens.')


def _ccd(path):
    counted = Counter()
    for (text,), n in _scan(path, 'CCD', ('Process Date',)).items():
        try:
            counted[e.ccd_process_date(text)[:7]] += n
        except ValueError:
            continue
    if not counted:
        raise ValueError('This CCD file has no lines with a valid Process Date.')
    month, n = counted.most_common(1)[0]
    total = sum(counted.values())
    return dict(period=month, note=_lines(total) + ', ' + ('all' if n == total else f'{n * 100 // total}%') + f' processed in {month}')


def _exchange(path):
    months, n = Counter(), 0
    for _, row in g.excel_rows(path, g.AUX['Exchange IT']):
        n += 1
        try:
            months[g.month(row['FTNDAT'])] += 1
        except ValueError:
            continue
    return dict(period=', '.join(sorted(months)), note=_lines(n) if n else 'No lines')


def identify(home, path):
    """(role, proposal) for one file. The proposal has period, note and subs where the content gives them."""
    path = Path(path)
    suffix = path.suffix.lower()
    if not 0 < path.stat().st_size <= e.MAX_BYTES:
        raise ValueError('Choose a file up to 150 MiB.')
    if suffix == '.xlsx':
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            for ws in book.worksheets:
                ws.reset_dimensions()  # some programs write a wrong size
            role = next((r for r in (_by_headings(ws.iter_rows(max_row=15, values_only=True), path.name) for ws in book.worksheets) if r), '')
        finally:
            book.close()
        if role == 'Exchange IT':
            return role, _exchange(path)
    elif suffix in ('.txt', '.tsv', '.dlt', '.csv'):
        role = _source_of(path)
        if role == 'OF':
            return role, _of(path)
        if role == 'SLP':
            return _slp(home, path)
        if role == 'CCD':
            if suffix != '.dlt':
                raise ValueError('CCD4009 must be the original .dlt file.')
            return role, _ccd(path)
        top = []
        for _, row in emd._records(path):
            top.append(row)
            if len(top) == 15:
                break
        role = _by_headings(top, path.name)
    else:
        raise ValueError('Choose .tsv, .txt, .dlt, .csv or .xlsx files.')
    if not role:
        raise Unknown('Its headings are not known. Choose what it is, or leave it out.')
    return role, {}
