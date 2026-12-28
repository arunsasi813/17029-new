"""Loading several files at once, each with its own month.

Pick files of one register (LG, RAF, Paid Seat, Reissue, EMD, Exchange rates), or any files with
role ANY: then each is recognised by its content, OF, SLP, CCD and Exchange IT included. The screen
shows each with the month its content or name suggests; the user corrects what is wrong and loads
them in one job. Every file is its own save, so one that is refused does not hold back the others,
and the result says what happened to each.
"""
import re
from contextlib import closing
from datetime import date
from pathlib import Path

import ccd_diff
import closing_day
import datastore
import emd
import engine as e
import generation as g
import operations
import pool
import rates
import recognise
import related
import ticket360
import tickets

# role: (file dialog filter, wording of one file's result)
ROLES = {
    'LG': ('LG and RAF files (*.txt;*.dlt)', '{inserted:,} lines added, {duplicates:,} already registered, {unlinked:,} without a ticket'),
    'RAF': ('LG and RAF files (*.txt;*.dlt)', '{inserted:,} lines added, {duplicates:,} already registered, {unlinked:,} without a ticket'),
    'Paid Seat': ('Paid Seat files (*.xlsx;*.csv;*.txt;*.tsv)', '{rows:,} rows added'),
    'Reissue': ('Ticket lists (*.xlsx;*.csv)', '{added:,} links added, {duplicates:,} already registered'),
    'EMD': ('EMD files (*.xlsx;*.csv;*.txt;*.dlt;*.tsv)', '{inserted:,} rows added, {duplicates:,} already registered, {skipped:,} without an EMD number left out'),
    'Exchange rates': ('Exchange rate files (*.xlsx;*.csv)', '{added:,} rates added, {changed:,} changed, {same:,} unchanged'),
}
ANY = 'Any'
ANY_FILES = 'Files to load (*.tsv;*.txt;*.dlt;*.csv;*.xlsx)'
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


def look_any(home, path):
    """What the list shows for a file that may be of any kind: look() with its role, and months and subnominal for a source."""
    path = Path(path)
    named, how = month_in(path.name)
    blank = dict(name=path.name, size=0, period=named, note=how, optional=False, problem='', role='', subs='')
    try:
        blank['size'] = path.stat().st_size
        role, found = recognise.identify(home, path)
    except recognise.Unknown as exc:
        return dict(blank, note=str(exc))
    except (ValueError, OSError) as exc:
        return dict(blank, problem=str(exc))
    except Exception:  # a workbook openpyxl cannot open: protected, damaged or not a workbook
        return dict(blank, problem='The file cannot be opened. Check that it is not password protected or damaged.')
    if role not in recognise.SOURCES:
        out = dict(look(home, role, path), role=role, subs='')
        if found.get('note'):
            out['note'] = found['note'] + (f', month {how}' if named else '')
        elif named and out['note'] == how:
            out['note'] = f'month {how}'
        return out
    period = named if role in ('SLP', 'CCD') and named else found.get('period') or named
    note = found.get('note', '')
    if named and period == named and (role in ('SLP', 'CCD') or not found.get('period')):
        note += f'; month {how}'
    elif not period and role == 'Exchange IT':
        note += ': choose the month it was issued for'
    out = dict(blank, role=role, period=period, note=note, subs=found.get('subs', ''))
    if role == 'CCD' and period:
        with closing(e.db(home)) as c:
            held = [f for f in g.ccd_files(c) if f['coverage'] == period]
        if held:  # the month has its file: propose to load only what this one has more
            out.update(kind=ccd_diff.KIND, note=note + f'. {period} has a CCD file already: only new and changed lines are added')
    return out


def same_month(files):
    """Give files without a month the month of the others, when those all agree: the monthly sources first."""
    known = [f for f in files if f['period'] and not f['problem']]
    months = {f['period'] for f in known if f['role'] in recognise.SOURCES} or {f['period'] for f in known}
    if len(months) == 1 and ',' not in (month := months.pop()):
        for f in files:
            if not f['period'] and not f['problem'] and not f['optional']:
                f.update(period=month, note=f['note'].removesuffix(': choose the month it was issued for') + '; month of the other files' if f['role'] and f['note'] else f['note'] or 'month of the other files')
    return files


def look(home, role, path):
    """What the list shows for one picked file."""
    path = Path(path)
    month, note = month_in(path.name)
    out = dict(name=path.name, size=0, period=month, note=note, optional=False, problem='')
    try:
        out['size'] = path.stat().st_size
        if role == 'EMD':
            out.update(found := emd.inspect(home, path))
            if found.get('optional'):  # the file says its months itself
                out.update(period='', note=f"Month from the column {found['monthly']}, for example {found['first']}")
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


def load_source(home, role, path, periods, actor, subs='', kind='official'):
    """Register a monthly source (OF, SLP, CCD, Exchange IT) for its months; returns the wording of the result."""
    subs = ', '.join(s for s in re.split(r'[,\s]+', subs or '') if s)
    options = dict(mode='include' if subs else 'all', subs=subs)
    if subs:
        with closing(pool.db(home)) as c:
            for sub in subs.split(', '):
                if not operations.enabled(c, e.normalize_sub(sub)):
                    raise ValueError(f'Subnominal {sub} is inactive.')
    path = Path(path)
    if role == 'CCD' and kind == ccd_diff.KIND:
        return ccd_diff.wording(ccd_diff.load(home, periods, path, actor, 'Loaded with the monthly files'))
    r, said = closing_day.register(home, role, periods, path, options, actor, kind)
    if r is None:  # loaded as a difference on the interim file before it
        return said
    text = f'{"Already registered" if r["duplicate"] else "Stored"} as file {r["id"]}, {r["row_count"]:,} rows'
    audit = r.get('ccd_audit')
    if audit and audit['outside']:
        text += f'; {audit["outside"]:,} lines have a Process Date outside {audit["coverage"]}'
    return text + '.' + (' ' + said if said else '')


def load(home, role, path, period, actor, columns=None, subs='', kind='official'):
    """Load one file into its register or as a monthly source; returns the wording of the result."""
    if role in recognise.SOURCES:
        if not period:
            raise ValueError('Choose the month.')
        return load_source(home, role, path, period, actor, subs, kind)
    if role not in ROLES:
        raise ValueError('Choose a listed file type.')
    if not period and role not in ('Exchange rates', 'EMD'):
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
        result = tickets.upload(home, path, period, actor)
    elif role == 'EMD':
        result = emd.upload(home, path, period, actor, columns)
    else:
        result = rates.upload(home, path, period, actor)
    text = ROLES[role][1].format(**result)
    if role == 'Paid Seat':
        text += related.paid_said(result)
    if role == 'EMD':
        if result['first']:
            text += f" (the first is {result['first']})"
        if result['months']:
            text += '; ' + ', '.join(f'{m}: {n:,}' for m, n in result['months'].items()) + (' row' if sum(result['months'].values()) == 1 else ' rows')
    if result.get('changes'):
        text += ': ' + '; '.join(result['changes'][:5]) + (' and more' if len(result['changes']) > 5 else '')
    return text + '.'


def load_all(home, items, actor, save=lambda label, fn: fn(), say=lambda text: None):
    """Load items (dicts: role, path, period, and columns, subs, kind where they apply) in order.

    save wraps each file's save (replica.Sharing.run on a shared workspace)."""
    out = []
    for i, item in enumerate(items, 1):
        role, path, period = item['role'], item['path'], item['period']
        name = Path(path).name
        say(f'Loading {i} of {len(items)}: {name}')
        try:
            text = save(f'{role} upload', lambda: load(home, role, path, period, actor, item.get('columns'), item.get('subs', ''), item.get('kind') or 'official'))
            out.append(dict(name=name, period=period, ok=True, text=text))
        except (ValueError, UnicodeError) as exc:
            out.append(dict(name=name, period=period, ok=False, text=str(exc)))
        except OSError as exc:
            out.append(dict(name=name, period=period, ok=False, text=datastore.full(exc) or f'The file cannot be read ({exc.strerror or exc}).'))
        except Exception as exc:  # the drive or the memory is full: the files before it are loaded, and the rest may be smaller
            if not (text := datastore.full(exc)):
                raise
            out.append(dict(name=name, period=period, ok=False, text=text))
    if any(r['ok'] and item['role'] == 'OF' for r, item in zip(out, items)):
        import entries
        found = save('Entries found in OF', lambda: entries.fetch(home, say))
    else:
        found = []
    return dict(files=out, loaded=sum(r['ok'] for r in out), failed=sum(not r['ok'] for r in out), entries=found)
