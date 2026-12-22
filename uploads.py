"""Loading several register files at once, each with its own month.

Pick files (LG, RAF, Paid Seat, Reissue, EMD, Exchange rates), see each with the month its name or
content suggests, set or correct the months, then load them in one job. Every file is its own save,
so one that is refused does not hold back the others, and the result says what happened to each.
"""
import re
from datetime import date
from pathlib import Path

import emd
import rates
import related
import ticket360
import tickets

MAX_FILES = 60
# role: (file dialog filter, wording of one file's result)
ROLES = {
    'LG': ('LG and RAF files (*.txt;*.dlt)', '{inserted:,} lines added, {duplicates:,} already registered, {unlinked:,} without a ticket'),
    'RAF': ('LG and RAF files (*.txt;*.dlt)', '{inserted:,} lines added, {duplicates:,} already registered, {unlinked:,} without a ticket'),
    'Paid Seat': ('Excel workbooks (*.xlsx)', '{rows:,} rows added'),
    'Reissue': ('Ticket lists (*.xlsx;*.csv)', '{added:,} links added, {duplicates:,} already registered'),
    'EMD': ('EMD files (*.xlsx;*.csv;*.txt;*.dlt;*.tsv)', '{inserted:,} rows added, {duplicates:,} already registered, {skipped:,} without an EMD number left out'),
    'Exchange rates': ('Exchange rate files (*.xlsx;*.csv)', '{added:,} rates added, {changed:,} changed, {same:,} unchanged'),
}
MONTHS = {m: i for i, m in enumerate('jan feb mar apr may jun jul aug sep oct nov dec'.split(), 1)}
NAMES = r'(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)'


def month_in(name, today=None):
    """(month, note) a file name suggests: 'LG SEP-26.txt', 'raf_2026-09.dlt', 'Paid 092026.xlsx'. ('', '') when none does."""
    text = Path(name).stem.casefold()
    year = lambda y: int(y) if len(y) == 4 else 2000 + int(y)
    found = []
    for m in re.finditer(r'(?<![0-9])(20[0-9]{2})[-_. ]?(0[1-9]|1[0-2])(?:[-_. ]?[0-3][0-9])?(?![0-9])', text):
        found.append((m.start(), f'{m[1]}-{m[2]}'))
    for m in re.finditer(r'(?<![0-9])(?:[0-3][0-9][-_. ]?)?(0[1-9]|1[0-2])[-_. ]?(20[0-9]{2})(?![0-9])', text):
        found.append((m.start(), f'{m[2]}-{m[1]}'))
    for m in re.finditer(rf"(?<![a-z]){NAMES}[-_.' ]*(20[0-9]{{2}}|[0-9]{{2}})(?![0-9])", text):
        found.append((m.start(), f'{year(m[2])}-{MONTHS[m[1][:3]]:02d}'))
    for m in re.finditer(rf"(?<![0-9])(20[0-9]{{2}})[-_.' ]*{NAMES}(?![a-z])", text):
        found.append((m.start(), f'{m[1]}-{MONTHS[m[2][:3]]:02d}'))
    months = {m for _, m in found}
    if len(months) == 1:
        return months.pop(), 'from the file name'
    if months:
        return '', 'the file name has more than one month'
    named = {MONTHS[m[1][:3]] for m in re.finditer(rf'(?<![a-z]){NAMES}(?![a-z])', text)}
    if len(named) == 1:
        today, month = today or date.today(), named.pop()
        return f'{today.year - (month > today.month)}-{month:02d}', 'from the file name, year assumed'
    return '', ''


def look(home, role, path):
    """What the list shows for one picked file."""
    path = Path(path)
    month, note = month_in(path.name)
    out = dict(name=path.name, size=0, period=month, note=note, optional=False, problem='')
    try:
        out['size'] = path.stat().st_size
        if role == 'EMD':
            out.update(emd.inspect(home, path))
        elif role == 'Exchange rates':
            try:
                found = rates.read(path)
                months = sorted({m for _, m in found})
                span = months[0] if len(months) == 1 else f'{months[0]} to {months[-1]}'
                out.update(optional=True, period='', note=f'{len(found):,} rates for {span}, months taken from the file')
            except ValueError as exc:
                if 'no Month column' not in str(exc):
                    raise
                out['note'] = 'No Month column: choose the month' + (f' ({note})' if note else '')
    except (ValueError, OSError) as exc:
        out['problem'] = str(exc)
    except Exception:  # a workbook openpyxl cannot open: protected, damaged or not a workbook
        out['problem'] = 'The file cannot be opened. Check that it is not password protected or damaged.'
    return out


def load(home, role, path, period, actor, columns=None):
    """Load one file into its register; returns the wording of the result."""
    if role not in ROLES:
        raise ValueError('Choose a listed file type.')
    if not period and role != 'Exchange rates':
        raise ValueError('Choose the month.')
    if role in ticket360.DEFAULT:
        try:
            result = ticket360.upload(home, role, path, period, actor)
        except ValueError as exc:
            if 'required header not found' in str(exc):
                raise ValueError(f'This is not an SLP3209 file: its headings were not found. Choose the SLP3209 text file with the {role} lines.') from exc
            raise
    elif role == 'Paid Seat':
        result = related.paid_upload(home, path, period, actor)
    elif role == 'Reissue':
        result = tickets.upload(home, path, period)
    elif role == 'EMD':
        result = emd.upload(home, path, period, actor, columns)
    else:
        result = rates.upload(home, path, period, actor)
    text = ROLES[role][1].format(**result)
    if result.get('changes'):
        text += ': ' + '; '.join(result['changes'][:5]) + (' and more' if len(result['changes']) > 5 else '')
    return text + '.'


def load_all(home, role, items, actor, save=lambda label, fn: fn(), say=lambda text: None):
    """Load items (path, period, columns) in order. save wraps each file's save (replica.Sharing.run on a shared workspace)."""
    out = []
    for i, (path, period, columns) in enumerate(items, 1):
        name = Path(path).name
        say(f'Loading {i} of {len(items)}: {name}')
        try:
            text = save(f'{role} upload', lambda: load(home, role, path, period, actor, columns))
            out.append(dict(name=name, period=period, ok=True, text=text))
        except (ValueError, UnicodeError) as exc:
            out.append(dict(name=name, period=period, ok=False, text=str(exc)))
        except OSError as exc:
            out.append(dict(name=name, period=period, ok=False, text=f'The file cannot be read ({exc.strerror or exc}).'))
    return dict(files=out, loaded=sum(r['ok'] for r in out), failed=sum(not r['ok'] for r in out))
