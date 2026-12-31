"""Bulk lookup: match a list of values (an Excel or CSV file, or pasted cells) against a workspace table.

Rules are OR groups of AND conditions. Each rule needs at least one condition that pairs a field of
the table with a column of the list by equality (same text, document or ticket, last characters,
amount). Those pairs are indexed, so thousands of values against the largest table take seconds.
The other conditions (contains, within, different, at least, at most, blank) and conditions on a
typed value only narrow the matches. Nothing in the workspace is changed: the databases are opened
read-only and the list is held in temporary tables of the connection.
"""
import csv
import datetime as dt
import io
import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

import archive
import closed
import datastore
import gl_dates
import layouts
import linefiles
import more_notes
import order_codes
import related
import report_builder as rb
import report_style
import stopping

MAX_COLUMNS = 250
MAX_CELL = 1000
MAX_LINES = 500_000       # matching lines kept when every match is shown,
LINES_A_ROW = 3           # or so many for each row of a longer list
MAX_COUNTED = 3_000_000   # matching lines counted when only the first match is shown,
COUNTED_A_ROW = 10        # or so many for each row
MAX_RULES = 10
MAX_CONDITIONS = 10
PREVIEW = 200
TIME_LIMIT = 600

# ---- what can be looked up ----------------------------------------------------------------------

LABELS = {
    'line_uid': 'Line ID', 'common_id': 'Common Line ID', 'order_code': 'Order code', **dict(zip(rb.MORE_NOTES, more_notes.NAMES)), 'remarks': 'Final remarks', 'sub': 'Subnominal', 'period': 'Accounting period', 'doc': 'Document', 'inv': 'Invoice',
    'ofdoc': 'OF DOC', 'ccy': 'Currency', 'fc': 'Entered / billed FC', 'aed': 'Accounted AED', 'state': 'State',
    'gl_date': 'OF GL Date', 'original_ticket': 'Original ticket', 'next_source': 'Next month source',
    'next_period': 'Next month period', 'reco_group': 'Reconciliation group', 'filename': 'Source file',
    'line': 'Source line', 'next_month': 'Next month', 'source_file': 'Source file', 'source_line': 'Source line',
    'reissued': 'Reissued ticket', 'original': 'Original ticket', 'ticket': 'Ticket', 'fc_amount': 'FC',
    'other_reference': 'Other Reference', 'reference_no': 'Reference No', 'jv_source': 'JV Source',
    'system_ref': 'System Ref No', 'reco_code': 'Primary Reco Code', 'extract_date': 'Extract date',
    'nominal': 'Nominal', 'sub_nom': 'Sub Nom', 'file_id': 'File ID', 'group_id': 'Group ID', 'id': 'ID',
    'last': 'Latest released month', 'balance': 'Balance AED', 'net': 'Net AED', 'closing': 'Closing AED',
    'residual': 'Residual AED', 'impact': 'Exchange impact AED', 'unrepresented': 'Unrepresented AED',
    'tolerance': 'Tolerance AED', 'amount': 'Amount', 'currency': 'Currency', 'invoice': 'Invoice',
    'row_count': 'Rows', 'coverage': 'Coverage', 'emd': 'EMD number', 'coupon': 'Coupon', 'next_linked': related.LINKED_NAME, 'rfic': 'RFIC', 'rfis': 'RFIS', 'refund_status': 'Refund status', **{name: related.PAID_TITLES[k] for k, name in related.PAID_NAMES.items()}, 'rate': 'Rate to AED', 'charge': 'Charge amount',
    'charge_ccy': 'Charge currency', 'tag': 'Tag', 'uploaded': 'Uploaded UTC', 'entry_ref': 'OF reference', 'docs': 'Documents',
    'lines': 'Lines', 'debit': 'Debit AED', 'from_sub': 'From subnominal', 'to_sub': 'To subnominal', 'month': 'Accounting month',
}


def label(key):
    return LABELS.get(key) or key.replace('_', ' ').capitalize()


def _model(key, group, default, **change):
    name, frm, where, fields, numeric = rb.MODELS[key]
    return dict(dict(label=name, group=group, frm=frm, where=where, fields=dict(fields), numeric=set(numeric.split()),
                     ident='i.id' if frm in ('item i', 'offset_group i') else 'i.rowid', default=default), **change)


def _ref(role):
    fields = {'ticket': 'i.doc', 'carrier': 'i.carrier', 'coupon': 'i.coupon', 'period': 'f.period', 'account': 'i.account',
              'ccy': 'i.ccy', 'fc': 'i.fc', 'aed': 'i.aed', 'source_file': 'f.name', 'source_line': 'i.line',
              'other_reference': "coalesce(i.other,i.carrier||'-'||i.doc||'-'||i.coupon)", 'reference_no': 'i.refno', 'jv_source': 'i.jv'}
    return dict(label=f'{role} Pool lines', group='Registers', frm='ref_line i JOIN feeds.ref_upload f ON f.id=i.file',
                where=f"f.role='{role}'", fields=fields, numeric={'fc', 'aed'}, ident="i.file||'/'||i.line", default='ticket', lines='ref_line',
                order='i.file, i.line')


# Tables that have some of their lines in files, among the closed lines of the Offset Pool: what report_builder.CLOSED calls them, and
# both kinds of lines in the order the database alone has them. LIMIT -1 has SQLite keep that order in the join.
_ITEMS = '(SELECT * FROM item ORDER BY id LIMIT -1) i'
CLOSED = {'offset': ('offset', "(SELECT * FROM item WHERE state='offset' ORDER BY sub,period,id LIMIT -1) i"), 'all_items': ('offset', _ITEMS), 'opening_lines': ('opening_lines', _ITEMS),
          'offset_groups': ('offset_groups', '(SELECT g.* FROM offset_group g LEFT JOIN offset_group_number n ON n.child=g.id ORDER BY n.code,n.n LIMIT -1) i')}
SOURCES = {
    'exception': _model('exception', 'Pools', 'doc'),
    'offset': _model('offset', 'Pools', 'doc'),
    'all_items': _model('exception', 'Pools', 'doc', label='Pool lines in any state', where='1=1'),
    'opening_lines': _model('opening_lines', 'Pools', 'doc'),
    'lg': _ref('LG'),
    'raf': _ref('RAF'),
    'reissue': _model('reissue', 'Registers', 'reissued', ident='i.reissued', lines='ticket_link', order='i.reissued'),
    'paid': dict(label='Paid Seat reference rows', group='Registers', frm='paid_row i JOIN feeds.paid_file f ON f.id=i.file',
                 where='1=1', fields={'ticket': 'i.ticket', 'ccy': 'i.ccy', 'fc': 'i.fc', 'refund_status': 'i.status', **{name: 'i.' + k for k, name in related.PAID_NAMES.items()}, 'period': 'f.period', 'source_file': 'f.name',
                                      'source_line': 'i.line'}, numeric={'fc', *related.PAID_NAMES.values()}, ident="i.file||'/'||i.line", default='ticket', lines='paid_row',
                 order='i.file, i.line'),
    'short_over': dict(label='Short / Over open lines', group='Registers',
                       frm='feeds.soc_account a JOIN feeds.soc_batch b ON b.id=a.latest JOIN feeds.soc_line i ON i.batch=b.id',
                       where='a.active=1', fields={'nominal': 'b.n', 'sub_nom': 'b.s', 'system_ref': 'i.ref', 'reco_code': 'i.code',
                                                   'doc': 'i.doc', 'aed': 'i.aed', 'extract_date': 'b.day', 'source_file': 'b.name',
                                                   'source_line': 'i.line'},
                       numeric={'aed'}, ident="i.batch||'/'||i.ref", default='doc'),
    'ccd': dict(label='CCD indexed invoice lines', group='Inputs', frm='ccd i LEFT JOIN feeds.files f ON f.id=i.file_id',
                where=rb.MODELS['ccd'][2], fields={**rb.MODELS['ccd'][3], 'source_file': 'f.name', 'coverage': 'f.coverage'},
                numeric={'amount', 'charge'}, ident="i.file_id||'/'||i.line", default='doc', lines='ccd', order='i.file_id, i.line'),
    'emd': _model('emd', 'Registers', 'emd', ident="i.file||'/'||i.line", lines='emd_row', order='i.file, i.line'),
    'rates': _model('rates', 'Inputs', 'ccy', ident="i.ccy||'/'||i.period"),
    'input': _model('input', 'Inputs', 'name'),
    'offset_groups': _model('offset_groups', 'Reconciliation', 'doc'),
    'reversals': _model('reversals', 'Reconciliation', 'line_uid'),
    'reversal_members': _model('reversal_members', 'Reconciliation', 'doc'),
    'entries': _model('entries', 'Reconciliation', 'entry', ident='i.id'),
    'transfers': _model('transfers', 'Reconciliation', 'doc', ident="i.entry||'/'||i.sub||'/'||i.doc"),
    'scope': _model('scope', 'Subnominals and releases', 'sub'),
    'release': _model('release', 'Subnominals and releases', 'sub'),
    'opening_log': _model('opening_log', 'Subnominals and releases', 'sub'),
    'paid_files': _model('paid_files', 'Registers', 'name'),
}

# Tables whose old months can be in the archive (archive.py), where a lookup does not look.
ASIDE = {'lg': 'LG', 'raf': 'RAF', 'reissue': 'Reissue', 'paid': 'Paid Seat', 'emd': 'EMD', 'ccd': 'CCD', **dict.fromkeys(CLOSED, archive.OFFSETS)}

# key: (wording, pairs by equality, parameter)
KINDS = {
    'same': ('is the same as', True, None),
    'ticket': ('is the same document or ticket as', True, None),
    'last': ('ends with the same last characters as', True, 'count'),
    'exact': ('is exactly', True, None),
    'amount': ('is the same amount as', True, None),
    'amount_abs': ('is the same amount, either sign, as', True, None),
    'within': ('is within the tolerance of', False, 'tolerance'),
    'contains': ('contains', False, None),
    'differs': ('is different from', False, None),
    'from': ('is at least', False, None),
    'to': ('is at most', False, None),
    'blank': ('is blank', False, None),
}
HELP = {
    'same': 'Ignores upper/lower case and spaces at either end.',
    'ticket': 'Ignores spaces, dashes, slashes and leading zeros, so 176-1234567890 matches 1761234567890.',
    'last': 'Compares the last characters (default 10) after removing spaces, dashes and slashes.',
    'exact': 'Character for character.',
    'amount': 'Compares numbers to 2 decimals; 1,250.5 matches 1250.50.',
    'amount_abs': 'Like the same amount, but -100 also matches 100.',
    'within': 'The difference between the two amounts is at most the tolerance.',
    'contains': 'The field contains the value anywhere, ignoring case.',
    'differs': 'Numbers are compared as amounts, other text ignoring case.',
    'from': 'Numbers are compared as amounts, dates and periods as text (2026-01 is before 2026-02).',
    'to': 'Numbers are compared as amounts, dates and periods as text.',
    'blank': 'The field is empty.',
}


def catalog(sources=SOURCES):
    tables = [dict(key=k, label=s['label'], group=s['group'], default=s['default'],
                   fields=[dict(key=f, label=label(f), numeric=f in s['numeric']) for f in s['fields']])
              for k, s in sources.items()]
    kinds = [dict(key=k, label=v[0], join=v[1], param=v[2], help=HELP[k]) for k, v in KINDS.items()]
    return dict(tables=tables, kinds=kinds, limits=dict(columns=MAX_COLUMNS, lines=MAX_LINES))

# ---- reading the list ---------------------------------------------------------------------------


def _cell(v):
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v or v in (float('inf'), float('-inf')):
            return ''
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))  # Excel keeps long document numbers as numbers
        return f'{v:.15g}'
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if v.time() == dt.time(0) else v.isoformat(sep=' ', timespec='seconds')
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    return str(v).replace('\x00', '').replace('\xa0', ' ').strip()


def _table(records, header):
    head, rows = None, []
    for rec in stopping.checked(records):
        rec = [_cell(x) for x in rec]
        while rec and rec[-1] == '':
            rec.pop()
        if not rec:
            continue
        if header and head is None:
            if rec[0] == layouts.WARNING and not any(rec[1:]):
                continue  # the line above the headings of an Exception Pool file
            head = rec
            continue
        if any(len(x) > MAX_CELL for x in rec):
            raise ValueError(f'Row {len(rows) + (2 if header else 1)} has a value longer than {MAX_CELL:,} characters.')
        rows.append(rec)
    if not rows:
        raise ValueError('No values were found below the column names.' if head else 'No values were found.')
    width = max(len(head or ()), *(len(r) for r in rows))
    if width > MAX_COLUMNS:
        raise ValueError(f'Use at most {MAX_COLUMNS} columns. Remove the columns you do not need.')
    names, seen = [], set()
    for i in range(width):
        if header:
            name = (head[i] if i < len(head) else '')[:100] or f'Column {i + 1}'
        else:
            name = 'Value' if width == 1 else f'Column {i + 1}'
        base, n = name, 1
        while name.lower() in seen:
            n += 1
            name = f'{base} ({n})'
        seen.add(name.lower())
        names.append(name)
    return dict(headers=names, rows=[r if len(r) == width else r + [''] * (width - len(r)) for r in rows])


def read_file(path, sheet=None):
    """Read a list from an .xlsx workbook (first sheet with data, or the one named) or a CSV / text file. The first row names the columns."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in ('.xlsx', '.xlsm'):
        from openpyxl import load_workbook
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
        except (OSError, ValueError, KeyError) as exc:
            raise ValueError(f'{path.name} could not be read as an Excel workbook ({exc}).') from None
        try:
            names = list(wb.sheetnames)
            name = sheet if sheet in names else report_style.data_sheet(wb)
            ws = wb[name]
            ws.reset_dimensions()  # some programs write a wrong sheet size
            data = _table(ws.iter_rows(values_only=True), True)
        finally:
            wb.close()
        return dict(data, name=path.name, sheets=names, sheet=name)
    if ext in ('.csv', '.txt', '.tsv'):
        encoding = 'utf-8-sig'
        try:
            with open(path, encoding=encoding) as f:
                while f.read(1024 * 1024):
                    pass
        except UnicodeDecodeError:
            encoding = 'cp1252'
        with open(path, encoding=encoding, newline='') as f:
            first = f.readline()
            f.seek(0)
            sep = '\t' if '\t' in first else ';' if first.count(';') > first.count(',') else ','
            return dict(_table(csv.reader(f, delimiter=sep), True), name=path.name, sheets=[], sheet='')
    if ext == '.xls':
        raise ValueError('Save the .xls workbook as .xlsx (Excel Workbook) first.')
    raise ValueError('Choose an Excel workbook (.xlsx) or a CSV or text file.')


SEPARATORS = {'tab': '\t', 'comma': ',', 'semicolon': ';', 'none': None}


def read_text(text, header=True, sep='auto'):
    """Read pasted cells. Cells copied from Excel are separated by tabs; 'none' keeps one value per line."""
    text = str(text or '')
    if len(text) > 100_000_000:
        raise ValueError('The pasted text is too large. Use a file instead.')
    if sep == 'auto':
        sep = 'tab' if '\t' in text else 'none'
    if sep not in SEPARATORS:
        raise ValueError('Choose how the values are separated.')
    d = SEPARATORS[sep]
    records = csv.reader(io.StringIO(text, newline=''), delimiter=d) if d else ([line] for line in text.splitlines())
    return dict(_table(records, bool(header)), name='Pasted values', sheets=[], sheet='')


def preview(data, rows=8):
    return dict(name=data['name'], sheet=data.get('sheet', ''), sheets=data.get('sheets', []), headers=data['headers'],
                rows=data['rows'][:rows], count=len(data['rows']))

# ---- matching -----------------------------------------------------------------------------------

_NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?')
_CENT = Decimal('0.01')


def number(v):
    """A typed or stored amount as Decimal, or None. Accepts 1,250.50 and (100.00) for a negative."""
    if v is None or isinstance(v, bytes):
        return None
    if isinstance(v, (int, float)):
        return None if isinstance(v, float) and (v != v or v in (float('inf'), float('-inf'))) else Decimal(str(v))
    t = str(v).strip().replace(',', '')
    negative = len(t) > 2 and t[0] == '(' and t[-1] == ')'
    if negative:
        t = t[1:-1].strip()
    if not _NUMBER.fullmatch(t):
        return None
    d = Decimal(t)
    return -d if negative else d


def _cents(v):
    d = number(v)
    if d is None or abs(d) >= Decimal('1e15'):
        return None
    try:
        return int(d.quantize(_CENT, rounding=ROUND_HALF_UP) * 100)
    except InvalidOperation:
        return None


def _compare(a, b):
    x, y = number(a), number(b)
    if x is not None and y is not None:
        return (x > y) - (x < y)
    a = '' if a is None else str(a).strip().upper()
    b = '' if b is None else str(b).strip().upper()
    return (a > b) - (a < b)


def _text(x):
    return f'UPPER(TRIM(CAST({x} AS TEXT)))'


def _plain(x):
    return f"REPLACE(REPLACE(REPLACE({_text(x)},' ',''),'-',''),'/','')"


def _key(kind, x, n):
    """SQL for the value a pairing condition compares; both sides go through the same expression."""
    if kind == 'same':
        return _text(x)
    if kind == 'exact':
        return f'CAST({x} AS TEXT)'
    if kind == 'ticket':
        return f"LTRIM({_plain(x)},'0')"
    if kind == 'last':
        return f'CASE WHEN length({_plain(x)})>={int(n)} THEN substr({_plain(x)},-{int(n)}) END'
    if kind == 'amount':
        return f'lk_cents({x})'
    if kind == 'amount_abs':
        return f'abs(lk_cents({x}))'
    raise ValueError('Unknown match.')


def _narrow(kind, f, v, n):
    if kind == 'blank':
        return f"coalesce(TRIM(CAST({f} AS TEXT)),'')=''"
    if kind == 'contains':
        return f"(TRIM(CAST({v} AS TEXT))<>'' AND instr({_text(f)},{_text(v)})>0)"
    if kind == 'within':
        return f'abs(lk_cents({f})-lk_cents({v}))<={int(Decimal(n) * 100)}'
    if kind == 'differs':
        return f'lk_compare({f},{v})<>0'
    if kind == 'from':
        return f'lk_compare({f},{v})>=0'
    if kind == 'to':
        return f'lk_compare({f},{v})<=0'
    if KINDS.get(kind, (0, 0))[1]:
        return f'{_key(kind, f, n)}={_key(kind, v, n)}'
    raise ValueError('Unknown match.')


def _alike(field, how, f, v):
    """(field, value) as SQL that can be compared: a GL date is written as the lines show it, and for a range by year, month and day."""
    if field != 'gl_date':
        return f, v
    ranged = how in ('from', 'to')
    return (gl_dates.sortable(f) if ranged else f), f'lk_date({v},{int(ranged)})'


def _literal(text):
    return "'" + text.replace("'", "''") + "'"


def config(raw, headers=None):
    """Check a lookup definition. headers=None checks it without a list (when saving)."""
    q = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(q, dict):
        raise ValueError('Invalid lookup definition.')
    table = q.get('table')
    if table not in SOURCES:
        raise ValueError('Choose the table to look in.')
    fields = SOURCES[table]['fields']
    rules = q.get('rules')
    if not isinstance(rules, list) or not 1 <= len(rules) <= MAX_RULES:
        raise ValueError(f'Add 1 to {MAX_RULES} rules.')
    clean = []
    for g, rule in enumerate(rules, 1):
        if not isinstance(rule, list) or not 1 <= len(rule) <= MAX_CONDITIONS:
            raise ValueError(f'Rule {g}: add 1 to {MAX_CONDITIONS} conditions.')
        out = []
        for x in rule:
            if not isinstance(x, dict) or x.get('field') not in fields:
                raise ValueError(f'Rule {g}: choose a field of the table for each condition.')
            how = x.get('how')
            if how not in KINDS:
                raise ValueError(f'Rule {g}: choose how {label(x["field"])} is compared.')
            column = str(x.get('input') or '')
            value = str(x.get('value') or '')
            if len(value) > 500 or '\x00' in value:
                raise ValueError(f'Rule {g}: a typed value is longer than 500 characters.')
            n = None
            if KINDS[how][2] == 'count':
                try:
                    n = int(x.get('n') or 10)
                except (TypeError, ValueError):
                    n = 0
                if not 1 <= n <= 30:
                    raise ValueError(f'Rule {g}: enter how many last characters to compare (1 to 30).')
            elif KINDS[how][2] == 'tolerance':
                t = number(x.get('n'))
                if t is None or t < 0 or t != t.quantize(_CENT) or t > Decimal('1e12'):
                    raise ValueError(f'Rule {g}: enter the tolerance as an amount with at most 2 decimals, for example 1.00.')
                n = str(t.quantize(_CENT))  # kept as typed, so a saved setup shows it again
            if how == 'blank':
                column = value = ''
            elif column:
                if headers is not None and column not in headers:
                    raise ValueError(f'Rule {g}: the list has no column "{column}". Choose a column of this list.')
            elif not value:
                raise ValueError(f'Rule {g}: choose a column of the list, or type a value, for {label(x["field"])} {KINDS[how][0]}.')
            out.append(dict(field=x['field'], how=how, input=column, value='' if column else value, n=n))
        if not any(KINDS[x['how']][1] and x['input'] for x in out):
            raise ValueError(f'Rule {g} needs at least one condition that compares a field with a column of the list '
                             '(same, same document or ticket, last characters, exactly or same amount). '
                             'Contains, within, different, at least, at most and blank only narrow the matches.')
        clean.append(out)
    columns = q.get('columns')
    if not isinstance(columns, list) or not columns or any(k not in fields for k in columns) or len(set(columns)) != len(columns):
        raise ValueError('Choose the columns to return from the table.')
    keep = q.get('keep', None)
    if keep is None:
        keep = list(headers or [])
    if not isinstance(keep, list) or len(set(keep)) != len(keep) or (headers is not None and any(k not in headers for k in keep)):
        raise ValueError('Choose the columns of your list to show.')
    mode = q.get('mode', 'all')
    if mode not in ('all', 'first'):
        raise ValueError('Choose whether to show every matching line or only the first.')
    return dict(table=table, rules=clean, columns=columns, keep=keep, mode=mode, missing=bool(q.get('missing', True)))


def describe(q):
    """The rules in words, for the screen and the export."""
    out = []
    for g, rule in enumerate(q['rules'], 1):
        parts = []
        for x in rule:
            what = label(x['field'])
            if x['how'] == 'blank':
                parts.append(f'{what} is blank')
                continue
            if x['how'] == 'last':
                words = f'ends with the same last {x["n"]} characters as'
            elif x['how'] == 'within':
                words = f'is within {x["n"]} of'
            else:
                words = KINDS[x['how']][0]
            other = f'column "{x["input"]}"' if x['input'] else f'"{x["value"]}"'
            parts.append(f'{what} {words} {other}')
        out.append(f'Rule {g}: ' + ' and '.join(parts))
    return out


def _stored(kind, how, n, values):
    """(the numbers, what the stored number is taken modulo to compare it with them, 0 for as it is): every line a file stores as a
    number (linefiles.Table.numbers) whose key is that of one of the values has one of them."""
    out, base = set(), 36 if kind == linefiles.U else 10
    for v in values:
        key = v if how == 'exact' else v.strip(' ').upper()
        if how in ('ticket', 'last'):
            key = re.sub('[ /-]', '', key)
            key = key.lstrip('0') if how == 'ticket' else key[-n:] if len(key) >= n else ''
        if kind == linefiles.U:
            whole = re.fullmatch('[0-9A-Z]+' if how == 'last' and n < 10 else 'L[0-9A-Z]{9}', key)
        elif kind == linefiles.T:
            whole = re.fullmatch('[0-9]{1,13}' if how in ('ticket', 'last') else '([0-9]{3}-?)?[0-9]{10}', key)
        else:
            whole = re.fullmatch('[0-9]{1,18}', key)
        if whole:
            out.add(int(key[-9:] if kind == linefiles.U else key[-10:] if kind == linefiles.T else key, base))
    return sorted(out), base ** n if how == 'last' and n < {linefiles.U: 10, linefiles.T: 10}.get(kind, 18) else 0


def _fitting(fields, q, data, table):
    """(condition, arguments) for DuckDB that lets through every line of the table a rule can match: those that agree with the list in
    each of its equal pairs. Where the files store a number, it is compared, which is much quicker than the text. The lookup itself
    then decides, with every condition. Text is compared there the way SQLite does it; here at least the same lines have to pass."""
    col, found, args, numbers = {h: i for i, h in enumerate(data['headers'])}, [], [], linefiles.TABLES[table].numbers()
    for rule in q['rules']:
        pairs = []
        for x in rule:
            if not KINDS[x['how']][1] or not x['input']:
                continue
            field, values = fields[x['field']], sorted({r[col[x['input']]] for r in data['rows']} - {''})
            if x['field'] == 'gl_date':
                values = sorted(map(gl_dates.sought, values))
            kind = numbers.get(field[2:], ('',))[0]
            if x['how'].startswith('amount'):
                if kind != linefiles.M:  # an amount in a column of texts
                    continue
                sql, arg = linefiles.many(sorted({n if x['how'] == 'amount' else abs(n) for v in values if (n := _cents(v)) is not None}), 'BIGINT')
                pairs.append((1, f"{field + '_n' if x['how'] == 'amount' else f'abs({field}_n)'} IN (SELECT {sql})", [arg]))
                continue
            sql, texts = linefiles.many(values)
            key, listed = _key(x['how'], field, x['n']), f"(SELECT k FROM (SELECT {_key(x['how'], 'v', x['n'])} AS k FROM (SELECT {sql} AS v)) WHERE k<>'')"
            if kind in ('', linefiles.M):
                pairs.append((2, f'{key} IN {listed}', [texts]))
                continue
            wanted, part = _stored(kind, x['how'], x['n'], values)
            sql, wanted = linefiles.many(wanted, 'BIGINT')
            pairs.append((0, f"({field}_n{part and f'%{part}' or ''} IN (SELECT {sql}) OR CASE WHEN {field}_n IS NULL THEN {key} END IN {listed})", [wanted, texts]))
        if not pairs:  # every line is looked at
            return '1=1', []
        pairs.sort(key=lambda x: x[0])
        found.append('(' + ' AND '.join(sql for _, sql, _ in pairs) + ')')
        args += [a for _, _, some in pairs for a in some]
    return ' OR '.join(found), args


def _load(home, c, source, q, data):
    """Put the register lines that can match into the temporary table the lookup reads."""
    table, spec = source['lines'], linefiles.TABLES[source['lines']]
    if not datastore.exists(home, spec.dataset):
        raise ValueError(f'{source["label"]} has no data in this workspace yet.')
    found, args = _fitting(source['fields'], q, data, table)
    with closing(datastore.connect(home, spec.dataset, readonly=True)) as at, linefiles.Lines(home, **{spec.dataset: at}) as files:
        files.register(at, table, numbers=True)
        where = source['where'] if table != 'ccd' else '1=1'
        files.pull(c, table, f"SELECT {', '.join('i.' + n for n in spec.names)} FROM {source['frm'].replace('feeds.', '')} WHERE ({where}) AND ({found})", args)


def _connect(home):
    c = datastore.connect(home, 'pool', readonly=True)
    try:
        c.row_factory = None
        c.execute('PRAGMA query_only=OFF')  # only temporary tables are written; the files are opened read-only
        if datastore.exists(home, 'inputs'):
            datastore.attach(c, home, 'inputs', 'feeds', readonly=True)
        c.create_function('lk_cents', 1, _cents, deterministic=True)
        c.create_function('lk_date', 2, lambda v, ranged: gl_dates.sought(v or '', bool(ranged)), deterministic=True)
        c.create_function('lk_compare', 2, _compare, deterministic=True)
        return c
    except BaseException:
        c.close()
        raise


def run(home, data, raw, dest=None, actor=''):
    """Look up every row of data (headers, rows) with the definition raw. Returns a preview, or writes dest (.xlsx)."""
    started = time.monotonic()
    headers, rows = data['headers'], data['rows']
    q = config(raw, headers)
    source = SOURCES[q['table']]
    fields = source['fields']
    col = {h: i for i, h in enumerate(headers)}
    multi = len(q['rules']) > 1
    found = {}            # input row -> {line: (values, rule)}, or [values, rule] for the first match only
    counts = Counter()    # matching lines per input row
    seen = set()          # (row, line) already counted, when only the first match is kept
    looked = set()        # input rows with a value to look up
    total = 0
    most = max(MAX_LINES, LINES_A_ROW * len(rows)) if q['mode'] == 'all' else max(MAX_COUNTED, COUNTED_A_ROW * len(rows))
    with closing(_connect(home)) as c, closed.Closed(home, c) as files:
        stop = started + TIME_LIMIT
        c.set_progress_handler(lambda: int(time.monotonic() > stop), 100_000)
        try:
            if source.get('lines'):
                _load(home, c, source, q, data)
            elif q['table'] in CLOSED and files.any:
                kind, frm = CLOSED[q['table']]
                _, where, own = rb.closed_side(c, kind)
                if 'order_code' in json.dumps(q):
                    order_codes.filed(c, files.lines)
                if any(k in json.dumps(q) for k in rb.MORE_NOTES):
                    more_notes.filed(c, files.lines)
                fits, args = _fitting(own, q, data, closed.TABLE)
                files.bring(f'({where}) AND ({fits})', args)
                files.sort('sub,period,id')
                source = dict(source, frm=frm)
            c.execute('CREATE TEMP TABLE lk_in(rid INTEGER PRIMARY KEY, '
                      + ', '.join(f'c{i} TEXT' for i in range(len(headers))) + ')')
            c.executemany(f'INSERT INTO temp.lk_in VALUES (?{", ?" * len(headers)})', ((n, *r) for n, r in enumerate(rows, 1)))
            for g, rule in enumerate(q['rules'], 1):
                pairs = [x for x in rule if KINDS[x['how']][1] and x['input']]
                others = [x for x in rule if x not in pairs]
                keys = [_key(x['how'], _alike(x['field'], x['how'], '', f'ln.c{col[x["input"]]}')[1], x['n']) for x in pairs]
                t = f'lk_k{g}'
                c.execute(f'CREATE TEMP TABLE {t} AS SELECT rid, '
                          + ', '.join(f'{k} AS k{j}' for j, k in enumerate(keys)) + ' FROM temp.lk_in ln')
                c.execute(f'DELETE FROM temp.{t} WHERE ' + ' OR '.join(f"k{j} IS NULL OR k{j}=''" for j in range(len(keys))))
                c.execute(f'CREATE INDEX temp.{t}_key ON {t}(' + ', '.join(f'k{j}' for j in range(len(keys))) + ')')
                looked.update(r[0] for r in c.execute(f'SELECT rid FROM temp.{t}'))
                where = [f'({source["where"]})']
                where += [f'lk.k{j}={_key(x["how"], fields[x["field"]], x["n"])}' for j, x in enumerate(pairs)]
                joined = False
                for x in others:
                    if x['input']:
                        joined = True
                        other = f'ln.c{col[x["input"]]}'
                    else:
                        other = _literal(x['value'])
                    where.append(_narrow(x['how'], *_alike(x['field'], x['how'], fields[x['field']], other), x['n']))
                select = ', '.join(fields[k] for k in q['columns'])
                sql = (f'SELECT lk.rid, {source["ident"]}, {select} FROM {source["frm"]} CROSS JOIN temp.{t} lk'
                       + (' JOIN temp.lk_in ln ON ln.rid=lk.rid' if joined else '') + ' WHERE ' + ' AND '.join(where)
                       + (f' ORDER BY {source["order"]}' if source.get('order') else ''))
                for row in c.execute(sql):
                    rid, line, values = row[0], row[1], row[2:]
                    if q['mode'] == 'all':
                        m = found.setdefault(rid, {})
                        if line in m:
                            continue
                        m[line] = (values, g)
                        counts[rid] += 1
                        total += 1
                        if total > most:
                            raise ValueError(f'More than {most:,} lines match. Add a condition, or show only the first match.')
                    else:
                        if multi:
                            if (rid, line) in seen:
                                continue
                            seen.add((rid, line))
                        counts[rid] += 1
                        total += 1
                        if total > most:
                            raise ValueError(f'More than {most:,} lines match. Add a condition to the rules.')
                        if rid not in found:
                            found[rid] = (values, g)
        except sqlite3.OperationalError as exc:
            text = str(exc)
            if 'interrupted' in text:
                raise ValueError(f'The lookup took longer than {TIME_LIMIT // 60} minutes. Add a condition or use a shorter list.') from None
            if 'no such table' in text or 'no such column' in text:
                raise ValueError(f'{source["label"]} has no data in this workspace yet.') from None
            raise
    return _result(q, data, found, counts, looked, multi, started, dest, actor, archive.notes(home, ASIDE[q['table']]) if q['table'] in ASIDE else '')


def _result(q, data, found, counts, looked, multi, started, dest, actor, note=''):
    headers, rows = data['headers'], data['rows']
    source = SOURCES[q['table']]
    keep = [headers.index(h) for h in q['keep']]
    names = [label(k) for k in q['columns']]
    taken = {h.lower() for h in q['keep']} | {'input row', 'result', 'matching lines', 'matched by'}
    names = [f'{n} (table)' if n.lower() in taken else n for n in names]
    head = ['Input row', *q['keep'], 'Result', 'Matching lines', *(['Matched by'] if multi else []), *names]
    numeric = [len(head) - len(names) + i for i, k in enumerate(q['columns']) if k in source['numeric']]
    blank = [''] * len(names)
    out, summary = [], Counter()
    for rid, r in enumerate(rows, 1):
        base = [rid, *(r[i] for i in keep)]
        m = found.get(rid)
        if m:
            summary['found'] += 1
            if q['mode'] == 'all':
                for values, g in m.values():
                    out.append([*base, 'Found', counts[rid], *([f'Rule {g}'] if multi else []), *values])
            else:
                values, g = m
                out.append([*base, 'Found', counts[rid], *([f'Rule {g}'] if multi else []), *values])
            continue
        state = 'Not found' if rid in looked else 'Blank value'
        summary['not_found' if rid in looked else 'blank'] += 1
        if q['missing']:
            out.append([*base, state, 0, *([''] if multi else []), *blank])
    used = sorted({x['input'] for rule in q['rules'] for x in rule if x['input']}, key=headers.index)
    idx = [headers.index(h) for h in used]
    repeats = Counter(tuple(r[i].strip().upper() for i in idx) for r in rows)
    summary = dict(rows=len(rows), found=summary['found'], not_found=summary['not_found'], blank=summary['blank'],
                   lines=sum(counts.values()), repeated=sum(n - 1 for k, n in repeats.items() if n > 1 and any(k)),
                   seconds=round(time.monotonic() - started, 1))
    basis = dict(table=source['label'], name=data['name'], sheet=data.get('sheet', ''), rules=describe(q), q=q, actor=actor, note=note)
    if dest is not None:
        return export(Path(dest), head, out, numeric, summary, basis)
    return dict(headers=head, rows=out[:PREVIEW], total=len(out), summary=summary, rules=basis['rules'],
                table=source['label'], note=note)


def export(dest, head, rows, numeric, summary, basis):
    if len(rows) >= 1_048_575:
        raise ValueError('The result has more rows than an Excel sheet holds. Leave out the values not found, or show only the first match.')
    result = head.index('Result')
    q = basis['q']
    lines = [('Looked in', basis['table']), *([('Archive', basis['note'])] if basis['note'] else []),
             ('Values from', basis['name'] + (f' (sheet {basis["sheet"]})' if basis['sheet'] else '')),
             *(('Rule' if i == 0 else '', text) for i, text in enumerate(basis['rules'])),
             ('Rules are combined', 'A row is found when any rule matches; all conditions of a rule must match.'),
             ('When several lines match', 'Every matching line is shown' if q['mode'] == 'all' else 'The first match is shown, with the number of matching lines'),
             ('Values not found', 'Included' if q['missing'] else 'Left out'),
             ('Columns returned', ', '.join(label(k) for k in q['columns'])),
             ('Rows in the list', summary['rows']), ('Found', summary['found']), ('Not found', summary['not_found']),
             ('Blank values', summary['blank']), ('Matching lines', summary['lines']),
             ('Values repeated in the list', summary['repeated']),
             ('Run by', basis['actor']), ('Run at (UTC)', dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')),
             ('Definition', json.dumps(q, ensure_ascii=False))]
    dest.parent.mkdir(parents=True, exist_ok=True)
    facts = [('Looked in', basis['table']), ('Values from', basis['name']), ('Rows in the list', f'{summary["rows"]:,}'),
             ('Found', f'{summary["found"]:,}'), ('Not found', f'{summary["not_found"]:,}'), ('Archive', basis['note'])]
    with report_style.Book(dest, 'Bulk Lookup', facts) as b:
        b.sheet('Lookup result', head, rows, numeric)
        b.sheet('Not found', head[:result + 1], (r[:result + 1] for r in rows if r[result] != 'Found'))
        b.sheet('Lookup basis', ('Item', 'Value'), lines, listed=False, widths={0: 28, 1: 100})
    return dict(file=dest.name, rows=len(rows), summary=summary)

# ---- saved setups -------------------------------------------------------------------------------


def _saved_schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS saved_lookup(actor TEXT, name TEXT, payload TEXT NOT NULL, '
              'updated TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(actor, name))')


def save(home, actor, name, raw):
    q = config(raw)
    name = str(name or '').strip()
    if not re.fullmatch(r'[\w .()-]{1,80}', name):
        raise ValueError('Enter a name for the setup, up to 80 letters, digits, spaces, dots, dashes or brackets.')
    with closing(datastore.connect(home, 'pool')) as c, c:
        _saved_schema(c)
        c.execute('INSERT INTO saved_lookup(actor, name, payload) VALUES (?,?,?) ON CONFLICT(actor, name) '
                  'DO UPDATE SET payload=excluded.payload, updated=CURRENT_TIMESTAMP', (actor, name, json.dumps(q)))
    return name


def saved(home, actor):
    with closing(datastore.connect(home, 'pool', readonly=True)) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='saved_lookup'").fetchone():
            return []
        return [dict(name=r[0], definition=json.loads(r[1]), updated=r[2])
                for r in c.execute('SELECT name, payload, updated FROM saved_lookup WHERE actor=? ORDER BY name', (actor,))]


def forget(home, actor, name):
    with closing(datastore.connect(home, 'pool')) as c, c:
        _saved_schema(c)
        if not c.execute('DELETE FROM saved_lookup WHERE actor=? AND name=?', (actor, str(name or ''))).rowcount:
            raise ValueError('That saved setup no longer exists.')
    return name
