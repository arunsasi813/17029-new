"""One look for every Excel workbook the app saves.

    with report_style.Book(dest, 'Exception Pool', facts=[('Subnominal', 'M164')]) as b:
        b.sheet('Exception Pool', headers, rows, money=(9, 10))

The workbook opens on a Report page: title, what it covers, and each sheet with its rows and AED
total. Data sheets keep the column names in row 1 with nothing above them, so filters, pivots and
other tools work as before. The chosen style is a preference of this PC (Settings > Appearance).

Document numbers are numbers in the workbook, without separators and decimals, so that they can be looked up and sorted against other
files. Each line by itself: 395090/26-27, a number with a space, one with leading zeros and one longer than Excel keeps stay text.

Rows are streamed: memory stays flat however long a sheet is, and shading is one rule per sheet
instead of a format on every cell, so it adds nothing to the size of the file. They are compressed
in threads as they come (_Rows): the text of a long sheet, ten times the size of the workbook, is
never on the disk, and nothing is left to compress when the last row is written.
"""
import getpass
import itertools
import json
import os
import re
import shutil
import sqlite3
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import partial, reduce
from heapq import merge
from io import BytesIO
from math import isfinite
from operator import itemgetter
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from zipfile import ZIP64_LIMIT, ZIP_DEFLATED, ZipFile, ZipInfo

import gl_dates
import people
import stopping

ROWS = 1_048_575  # data rows an Excel sheet holds below its headings
MONEY = '#,##0.00;[Red](#,##0.00);0.00'
RATE = '0.00########'
SAMPLE = 300      # rows looked at for the column widths
# head/ink: heading row; band: shaded rows; title/title_ink: title of the Report page; line: accent.
STYLES = {
    'executive': dict(name='Executive Navy', head='1F3A5F', ink='FFFFFF', band='F2F5FA', title='14263F', title_ink='FFFFFF', line='C9A24B'),
    'indigo': dict(name='Pearl Indigo', head='4338CA', ink='FFFFFF', band='F5F4FE', title='2E2690', title_ink='FFFFFF', line='14B8A6'),
    'titanium': dict(name='Titanium', head='4B5763', ink='FFFFFF', band='F3F5F7', title='2B343D', title_ink='F4F6F8', line='5B86A6'),
    'gold': dict(name='Graphite & Gold', head='26282C', ink='F0D791', band='FAF7EE', title='17181B', title_ink='F0D791', line='D9B45B'),
    'emerald': dict(name='Emerald', head='0F5C4A', ink='FFFFFF', band='F0F8F5', title='0A4235', title_ink='FFFFFF', line='6CC3A0'),
    'copper': dict(name='Rose Copper', head='8F4122', ink='FFFFFF', band='FCF5F0', title='5A2914', title_ink='FFE9DA', line='D98D65'),
    'plain': dict(name='Plain', head='', ink='', band='', title='', title_ink='', line=''),
}
DEFAULT = 'executive'
REPORT, APP = 'Report', 'Project 17029 reconciliation'  # the first page, and the line that marks it
TOTAL = re.compile(r'(?i)^(accounted aed|accounted value \(aed\)|amount in default currency|default aed|amount aed|generated aed|aed|open aed|offset aed|difference aed|open pool aed)$')
RATES = re.compile(r'(?i)\brate\b(?! source)')
# Text that cannot go into the sheet as it is: markup, control characters, outer spaces, very long text.
ODD = re.compile(r'[&<>\x00-\x1f\ufffe\uffff]|_x|\A\s|\s\Z|.{32767}', re.S)
USUAL = re.compile(r'-?(?!0\.00)(?:0|[1-9][0-9]{0,11})\.[0-9]{2}').fullmatch  # an amount as it is stored, other than zero
KNOWN = 5000      # different texts of a sheet kept ready to write
# Which columns hold document numbers, by their headings: those of the app, of the source files, and the field names of custom reports.
DOCUMENT = re.compile(r'''(?ix)(?:ref\.)?(?:
    (?:(?:of|original|root\ original|direct|reissued|linked|next|stored|matched|conjunction|requested\ refund)[ _])?(?:doc(?:ument)?|ticket|emd)(?:[ _]?(?:no\.?|num|number))?
    |ofdoc|of\ reference|entry_ref|direct\ original|original|reissued)''')
INVOICE = re.compile(r'(?ix)(?:ref\.)?(?:(?:part|pge)\ )?(?:inv|invoice(?:[ _]?(?:no\.?|number))?|invoice\ ?/\ ?credit\ note|credit\ note)')
NUMBERS = {
    'documents': ('As numbers', 'Documents, tickets, EMDs and OF documents are numbers without separators and decimals. A line with other characters, such as 395090/26-27, stays text'),
    'invoices': ('As numbers, invoices too', 'The same, also for invoice numbers that have digits only'),
    'off': ('As text', 'Every document number is text, as in earlier versions'),
}
WHOLE = re.compile(r'[1-9][0-9]{0,14}').fullmatch  # a document number Excel keeps as it is: no leading zero, and at most 15 digits
STATUS = re.compile(r'(?i)^(status|state|result)$')
_current = DEFAULT
_numbers = 'documents'
_logo = lambda: None  # gives the PNG for the first page of a report, or None (report_logo.py)


def use(key):
    """Set the style for the workbooks saved from now on."""
    global _current
    _current = check(key)


def current():
    return _current


def numbers(key):
    """Which document numbers are numbers in the workbooks saved from now on: one of NUMBERS."""
    global _numbers
    if key not in NUMBERS:
        raise ValueError('Choose a listed option.')
    _numbers = key


def dates(headers):
    """The places of the columns with a GL date: its text, as gl_dates gives it, is written as a date of Excel."""
    return {j for j, h in enumerate(headers) if gl_dates.HEAD.fullmatch(h.strip())}


def documents(headers):
    """The places of the columns whose document numbers are written as numbers."""
    if _numbers == 'off':
        return set()
    return {j for j, h in enumerate(headers) if DOCUMENT.fullmatch(h.strip()) or _numbers == 'invoices' and INVOICE.fullmatch(h.strip())}


def logo_from(ask):
    """Where the logo of the reports comes from: asked for each report, because somebody can change it on another PC."""
    global _logo
    _logo = ask


def logo():
    return _logo()


def check(key):
    if key not in STYLES:
        raise ValueError('Choose a listed export style.')
    return key


def _named(rows, columns):
    """The rows with the name of each user beside the Windows account."""
    for row in rows:
        if row[0] is READY:
            yield row
            continue
        row = list(row)
        for i in columns:
            if i < len(row) and row[i]:
                row[i] = people.show(row[i])
        yield row


EFFORT = 5        # of the compression: one step below the usual, a third less time for files 1% larger
PIECE = 1 << 20   # characters of rows compressed at a time


def _squeeze(data, before):
    """A piece of a deflate stream. before: what stood in front of it, which it can refer to."""
    c = zlib.compressobj(EFFORT, zlib.DEFLATED, -15, zdict=before) if before else zlib.compressobj(EFFORT, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush(zlib.Z_SYNC_FLUSH)


def _joined(first, second, size):
    """The CRC-32 of two parts from the CRC of each. size: bytes of the second."""
    times = lambda m, v: reduce(lambda a, i: a ^ m[i] if v >> i & 1 else a, range(32), 0)
    step = [0xEDB88320] + [1 << i for i in range(31)]  # what one more zero bit makes of a CRC
    bits = size * 8
    while bits:
        if bits & 1:
            first = times(step, first)
        step, bits = [times(step, x) for x in step], bits >> 1
    return first ^ second


class _Rows:
    """The rows of one sheet, compressed in threads while they are written. The sheet of the library holds their mark instead."""
    marked = {}

    def __init__(self, threads):
        self.threads, self.file = threads, TemporaryFile()
        self.held, self.length, self.work, self.before = [], 0, deque(), b''
        self.size = self.packed = self.crc = 0
        self.mark = f'<!--rows {id(self)}-->'
        self.marked[self.mark.encode()] = self

    def write(self, text):
        self.held.append(text)
        self.length += len(text)
        if self.length >= PIECE:
            self._pass_on()

    def _pass_on(self):
        data = ''.join(self.held).encode('utf-8')
        self.held.clear()
        self.length = 0
        self.work.append((data, self.threads.submit(_squeeze, data, self.before)))
        self.before = data[-32768:]
        if len(self.work) > 6:
            self._take()

    def _take(self):
        data, piece = self.work.popleft()
        piece = piece.result()
        self.file.write(piece)
        self.size, self.packed, self.crc = self.size + len(data), self.packed + len(piece), zlib.crc32(data, self.crc)

    def finish(self):
        if self.held:
            self._pass_on()
        while self.work:
            self._take()

    def close(self):
        self.marked.pop(self.mark.encode(), None)
        self.file.close()


class _Zip(ZipFile):
    """The container of a workbook. In a sheet, the compressed rows go where their mark is."""

    def write(self, filename, arcname=None, *args, **kwargs):
        if not str(arcname).startswith('xl/worksheets/sheet'):
            return super().write(filename, arcname, *args, **kwargs)
        data = Path(filename).read_bytes()
        at = data.find(b'<!--rows ')
        if at < 0:
            return super().write(filename, arcname, *args, **kwargs)
        mark = data[at:data.index(b'-->', at) + 3]
        rows, head, tail = _Rows.marked[mark], data[:at], data[at + len(mark):]
        start, last = _squeeze(head, b''), zlib.compressobj(EFFORT, zlib.DEFLATED, -15)
        end = last.compress(tail) + last.flush()
        info = ZipInfo.from_file(filename, arcname)
        info.compress_type, info.CRC = ZIP_DEFLATED, zlib.crc32(tail, _joined(zlib.crc32(head), rows.crc, rows.size))
        info.file_size, info.compress_size = len(head) + rows.size + len(tail), len(start) + rows.packed + len(end)
        self.fp.seek(self.start_dir)
        info.header_offset = self.fp.tell()
        if max(info.file_size, info.header_offset + info.compress_size) > ZIP64_LIMIT:
            self.close()
            raise ValueError('A sheet of this export holds more text than an Excel file takes (2 GB). Export fewer lines at a time: filter by subnominal, month or document.')
        self._writecheck(info)
        self._didModify = True
        self.fp.write(info.FileHeader(False))
        self.fp.write(start)
        rows.file.seek(0)
        shutil.copyfileobj(rows.file, self.fp, PIECE)
        self.fp.write(end)
        self.filelist.append(info)
        self.NameToInfo[info.filename] = info
        self.start_dir = self.fp.tell()


ROW = '\x02'      # in cells a database put together: the number of their row
READY = object()  # begins a row of such cells: (READY, cells, what it adds to the total in fils)


class Ready(str):
    """Such cells at the end of a row that comes as its values."""


_EDGE = r'[ \x{85}\x{a0}\x{1680}\x{2000}-\x{200a}\x{2028}\x{2029}\x{202f}\x{205f}\x{3000}]'
# Whether Python has to look at a row: at its texts with | between them, and at its amounts with | after each.
ODD_DUCK = rf'[&<>\x00-\x1f\x{{fffe}}\x{{ffff}}]|_x|(^|\|){_EDGE}|{_EDGE}(\||$)'
ODD_TEXTS = re.compile(r'[&<>\x00-\x1f\ufffe\uffff]|_x|(?:\A|\|)\s|\s(?:\||\Z)').search
USUAL_AMOUNTS = re.compile(r'(?:(?:0|0\.00|-?(?!0\.00)(?:0|[1-9][0-9]{0,11})\.[0-9]{2})?\|)*').fullmatch
USUAL_DUCK = "regexp_full_match({0},'-?(0|[1-9][0-9]{{0,11}})\\.[0-9]{{2}}')"
WHOLE_DUCK = "regexp_full_match(CAST({0} AS VARCHAR),'[1-9][0-9]{{0,14}}')"  # WHOLE in either database
WHOLE_LITE = "{0} GLOB '[1-9]*' AND {0} NOT GLOB '*[^0-9]*' AND length({0})<16"
_looks = itertools.count()
JOINS = sqlite3.sqlite_version_info >= (3, 44)  # SQLite has concat(), which takes half the time of ||


def _odd(texts, amounts):
    usual = (texts.isascii() and texts.isprintable() and not ('&' in texts or '<' in texts or '>' in texts or '_x' in texts or '| ' in texts or ' |' in texts)
             and texts[:1] != ' ' and texts[-1:] != ' ') or not ODD_TEXTS(texts)  # nearly every row passes the first, which is quicker
    return not usual or len(texts) > 32766 or texts[:6] == 'Total|' or not USUAL_AMOUNTS(amounts + '|')


class Cells:
    """Rows for Book.sheet() that the database puts together as the sheet holds them, several times faster than Python does it from
    their values. sheet() makes it for rows that are given as a function of it."""

    def __init__(self, columns, amounts, paid, total, docs=(), days=()):
        self.columns, self.amounts, self.paid, self.total, self.docs, self.days = columns, amounts, paid, total if total in paid else None, docs, days

    def rows(self, run, columns, rest, args=(), whole=(), keys=(), more=None):
        """The rows of SELECT columns + rest, in its order. run: line files (linefiles.Lines) or a SQLite connection that executes it.
        columns: SQL of each cell, a text, an amount as text or, at the places in whole, a whole number. keys: SQL of what comes with
        each row, as (its keys, the row), for merged(). more: the cells of further columns for each row, as made() puts them together.

        A row Python has to look at comes as its values: the first ones, which set the widths, and those with a text to escape or an
        amount in another form."""
        duck, x = not isinstance(run, sqlite3.Connection), [f'c{j}' for j in range(len(columns))]
        inner = ', '.join([*(f'{sql} AS {name}' for sql, name in zip(columns, x)), *(f'{sql} AS k{i}' for i, sql in enumerate(keys))])
        texts, paid = [c for j, c in enumerate(x) if j not in self.paid and j not in whole], [c for j, c in enumerate(x) if j in self.paid]
        cells = [self._cell(j, c, j in whole, duck) for j, c in enumerate(x)]
        fils, given = 'NULL' if self.total is None else f"CASE WHEN NOT odd THEN CAST(CAST(nullif({x[self.total]}, '') AS DECIMAL(18,2))*100 AS BIGINT) END" if duck else f'CAST(round({x[self.total]}*100) AS INTEGER)', ''.join(f', k{i}' for i in range(len(keys)))
        if duck:
            joined = f"concat_ws('|', {', '.join(texts)})"
            odd = [f'n<={SAMPLE}', f"regexp_matches({joined}, '{ODD_DUCK}')", f'length({joined})>32766', *(["c0='Total'"] if texts[:1] == ['c0'] else []),
                   *(f"NOT ({c} IN ('', '0') OR {c}<>'-0.00' AND regexp_full_match({c}, '-?(0|[1-9][0-9]{{0,11}})\\.[0-9]{{2}}'))" for c in paid)]
            cur = run.execute(f"SELECT CASE WHEN NOT odd THEN concat({', '.join(cells)}) END, {fils}, CASE WHEN odd THEN [{', '.join(f'CAST({c} AS VARCHAR)' for c in x)}] END{given} "
                              f"FROM (SELECT *, coalesce({' OR '.join(odd)}, false) AS odd FROM (SELECT row_number() OVER () AS n, * FROM (SELECT {inner} {rest})))", args)
            value = lambda raw: [int(v) if j in whole and v is not None else v for j, v in enumerate(raw)]
        else:
            first, look = iter(range(SAMPLE)), f'odd_row_{next(_looks)}'  # a name of its own: one in use cannot be given anew
            if self.days:
                gl_dates.functions(run)
            run.create_function(look, 2, lambda texts, amounts: next(first, None) is not None or _odd(texts, amounts))
            joined = lambda some: "''" if not some else f"concat_ws('|', {', '.join(some)})" if JOINS else "||'|'||".join(f"coalesce({c}, '')" for c in some)
            # The condition at the end keeps the inner query apart, so that a value it works out is not worked out again for each use.
            cur = run.execute(f"SELECT CASE WHEN {look}({joined(texts)}, {joined(paid)}) THEN json_array({', '.join(x)}) ELSE {f'concat({chr(44).join(cells)})' if JOINS else '||'.join(cells)} END, {fils}, 0{given} "
                              f'FROM (SELECT {inner} {rest} LIMIT -1) WHERE 1', args)
            value = json.loads
        more = None if more is None else iter(more)
        while batch := cur.fetchmany(2000):
            for cells, total, raw, *key in batch:
                if not duck and cells[:1] == '[':
                    raw, cells = cells, None
                row = (READY, cells, total) if cells is not None else value(raw)
                if more is not None:
                    row = (READY, cells + next(more), total) if cells is not None else [*row, Ready(next(more))]
                yield (key, row) if keys else row
        if more is not None and next(more, None) is not None:
            raise RuntimeError('The columns of this file do not belong to the same lines. Nothing was saved.')

    def made(self, start, columns):
        """SQL for DuckDB of the cells from place start on in one text, for rows(more). columns: [(name of a column of texts, whether it holds
        amounts: True, False, or None when only a look at the text tells)]."""
        out = []
        for j, (c, paid) in enumerate(columns, start):
            place = f'<c r="{self.columns[j]}{ROW}"'
            safe = f"replace(replace(replace(regexp_replace({c}, '[\\x00-\\x1f]', ' ', 'g'), '&', '&amp;'), '<', '&lt;'), '>', '&gt;')"
            amount, text = f"'{place}{self.amounts[j]}><v>'||{c}||'</v></c>'", f"'{place} t=\"inlineStr\"><is><t>'||{safe}||'</t></is></c>'"
            if paid is False and j in self.docs:
                text = f'CASE WHEN {WHOLE_DUCK.format(c)} THEN {amount} ELSE {text} END'
            out.append(f"CASE WHEN {c}<>'' THEN {amount if paid else text if paid is False else f'CASE WHEN {USUAL_DUCK.format(c)} THEN {amount} ELSE {text} END'} ELSE '' END")
        return f"concat({', '.join(out)})"

    @staticmethod
    def person(sql, accounts):
        """SQL that shows the users in a column with their names. accounts: those it can hold."""
        lit = lambda text: "'" + text.replace("'", "''") + "'"
        named = ' '.join(f'WHEN {lit(a)} THEN {lit(people.show(a))}' for a in accounts if a and people.show(a) != a)
        return f'CASE {sql} {named} ELSE {sql} END' if named else sql

    def _cell(self, j, c, whole, duck):
        start = f'<c r="{self.columns[j]}{ROW}"'
        if whole:
            return f"CASE WHEN {c} IS NULL THEN '' ELSE '{start}><v>'||{c}||'</v></c>' END"
        if j in self.paid:
            start += self.amounts[j] + '><v>'
            return f"CASE WHEN {c} IS NULL OR {c}='' THEN '' WHEN {c} IN ('0', '0.00') THEN '{start}0</v></c>' ELSE '{start}'||{c}||'</v></c>' END"
        text = f"'{start} t=\"inlineStr\"><is><t>'||{c}||'</t></is></c>'"
        if j in self.days:
            return f"coalesce('{start}{self.amounts[j]}><v>'||{gl_dates.number(c, duck)}||'</v></c>', CASE WHEN {c}<>'' THEN {text} ELSE '' END)"
        if j in self.docs:
            return f"CASE WHEN {(WHOLE_DUCK if duck else WHOLE_LITE).format(c)} THEN '{start}{self.amounts[j]}><v>'||{c}||'</v></c>' WHEN {c}<>'' THEN {text} ELSE '' END"
        return f"CASE WHEN {c}<>'' THEN {text} ELSE '' END"


def merged(*sources):
    """One list of rows from several that rows() of Cells gave with keys, each in the order of the keys."""
    return (row for _, row in merge(*sources, key=itemgetter(0)))


class Book:
    """A workbook written to dest when the with block ends without an error."""

    def __init__(self, dest, title, facts=(), cover=True, style=None):
        import xlsxwriter.workbook
        xlsxwriter.workbook.ZipFile = partial(_Zip, compresslevel=EFFORT)
        self.dest, self.title, self.facts = Path(dest), title, list(facts)
        self.look = STYLES[check(style or _current)]
        self.coloured = bool(self.look['head'])
        with NamedTemporaryFile(dir=self.dest.parent, suffix='.xlsx', delete=False) as f:
            self.temp = Path(f.name)
        self.book = xlsxwriter.Workbook(str(self.temp), {'constant_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False, 'strings_to_numbers': False})
        self.book.set_properties({'title': title, 'comments': 'Saved by Project 17029'})
        self.book.set_calc_mode('auto')
        self.formats = {}
        self.sheets, self.rows, self.threads = [], [], ThreadPoolExecutor(min(2, os.cpu_count() or 1), 'compress')
        self.cover = self.book.add_worksheet(REPORT) if cover and self.coloured else None

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        try:
            if kind is None:
                if self.cover:
                    self._cover()
                self.book.close()
                try:
                    os.replace(self.temp, self.dest)
                except PermissionError as exc:
                    raise ValueError(f'{self.dest.name} cannot be replaced. If it is open in Excel, close it and export again.') from exc
            else:
                for sheet in self.book.worksheets():  # let go of the files the rows are streamed through
                    if getattr(sheet, 'row_data_fh', None):
                        sheet.row_data_fh.close()
                        Path(sheet.row_data_filename).unlink(missing_ok=True)
                self.book.fileclosed = 1
        finally:
            self.threads.shutdown(cancel_futures=True)
            for rows in self.rows:
                rows.close()
            self.temp.unlink(missing_ok=True)

    def format(self, **props):
        key = tuple(sorted(props.items()))
        if key not in self.formats:
            self.formats[key] = self.book.add_format(props)
        return self.formats[key]

    def sheet(self, name, headers, rows, money=(), colors=None, widths=None, freeze=1, capacity=ROWS, listed=True, text=(), docs=(), shown=None, banner=''):
        """Write rows below headers, continued on '<name> 2' and so on when a sheet is full.

        rows: an iterable, or a function of a Cells that gives one.
        money: columns holding amounts (or rates, by their heading) as text; Decimals are always numbers.
        colors: a function giving the fill of a row, or None.  text: columns formatted as text for typing in.
        docs: columns with document numbers beside those whose heading says so.  shown: other headings to write; headers still say what a column holds.
        banner: a line that stands out above the headings.
        """
        from xlsxwriter.utility import xl_col_to_name
        headers, money = [str(h) for h in headers], set(money)
        docs, days = (documents(headers) | set(docs if _numbers != 'off' else ())) - money, dates(headers) - money - set(text)
        kinds = ['0' if j in docs else gl_dates.FORMAT if j in days else RATE if RATES.search(h) else MONEY for j, h in enumerate(headers)]
        total = next((i for i, h in enumerate(headers) if TOTAL.match(h)), None)
        who = [i for i, h in enumerate(headers) if people.ACCOUNT_HEAD.match(h)]
        if callable(rows):
            rows = rows(Cells([xl_col_to_name(j) for j in range(len(headers))], self._row_looks(None, False, kinds, len(headers))[1], money, total, docs, days))
        if who:
            rows = _named(rows, who)
        rows, part, count, aed, fils = stopping.checked(rows), 0, 0, Decimal(0), 0
        first = next(rows, None)
        columns = [xl_col_to_name(j) for j in range(max(len(headers), len(first or ())))]
        figures = {j for j, v in enumerate(first or ()) if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)}
        while part == 0 or first is not None:
            part += 1
            title = name if part == 1 else f'{name} {part}'
            ws = self.book.add_worksheet(title[:31])
            top = 1 if banner else 0
            if banner:
                self._banner(ws, banner, len(headers))
            self._head(ws, shown or headers, money | figures | docs | days, top)
            sized, n, row = [0] * len(headers), 0, first
            # Whole rows are put together here, about three times faster than a call of the library (pinned
            # version) for each cell; it does everything else.
            ws._write_single_row(1 + top)
            packed = _Rows(self.threads)
            self.rows.append(packed)
            put, looks, ready = packed.write, {}, {}

            def inline(v):
                """A text as the sheet holds it. Those that come again and again are kept."""
                out = ready.get(v)
                if out is None:
                    out = f'<t xml:space="preserve">{ws._escape_data(ws._escape_control_characters(v[:32767]))}</t>' if ODD.search(v) else f'<t>{v}</t>'
                    if len(ready) < KNOWN and len(v) < 200:
                        ready[v] = out
                return out
            paid, number_too, dated = [j in money for j in range(len(columns))], [j in docs for j in range(len(columns))], [j in days for j in range(len(columns))]
            while row is not None and n < capacity:
                n += 1
                if row[0] is READY:
                    put(f'<row r="{n + 1 + top}">{row[1].replace(ROW, str(n + 1 + top))}</row>')
                    fils += row[2] or 0
                    count += 1
                    row = next(rows, None)
                    continue
                closing = row[0] == 'Total'  # a total the sheet itself ends with: bold, and not added again
                key = (colors(row) if colors else None, closing)
                if key not in looks:
                    looks[key] = self._row_looks(*key, kinds, len(columns))
                plain, amounts = looks[key]
                line = n + 1 + top
                out = [f'<row r="{line}">']
                for j, v in enumerate(row):
                    if v is None or v == '':
                        continue
                    if v.__class__ is Ready:
                        out.append(v.replace(ROW, str(line)))
                        continue
                    if dated[j] and (day := gl_dates.serial(v if v.__class__ is str else str(v))) is not None:
                        if n <= SAMPLE and j < len(sized):
                            sized[j] = max(sized[j], 8)
                        out.append(f'<c r="{columns[j]}{line}"{amounts[j]}><v>{day}</v></c>')
                        continue
                    if v.__class__ is str and n > SAMPLE:  # nearly every cell: the same as below in fewer steps
                        if not paid[j]:
                            if number_too[j] and WHOLE(v):
                                out.append(f'<c r="{columns[j]}{line}"{amounts[j]}><v>{v}</v></c>')
                                continue
                            shown = f'<t>{v}</t>' if v.isalnum() and len(v) < 32767 else inline(v)
                            out.append(f'<c r="{columns[j]}{line}"{plain} t="inlineStr"><is>{shown}</is></c>')
                            continue
                        if USUAL(v):
                            if j == total and not closing:
                                aed += Decimal(v)
                            out.append(f'<c r="{columns[j]}{line}"{amounts[j]}><v>{v}</v></c>')
                            continue
                    if paid[j] and not isinstance(v, Decimal):
                        v = _number(v)
                    look, number, wide = plain, False, 0
                    if isinstance(v, Decimal):
                        if j == total and not closing:
                            aed += v
                        v = str(v) if v else '0'
                        # More digits than Excel keeps stay text.
                        if len(v) > 15 and len(Decimal(v).normalize().as_tuple().digits) > 15:
                            v = format(Decimal(v), 'f')
                        else:
                            look, number, wide = amounts[j], True, len(v) // 4  # room for the separators
                    elif number_too[j] and WHOLE(str(v)):  # one that is a number already would be shown as 1.76E+12
                        v, look, number = str(v), amounts[j], True
                    elif isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v):
                        v, number = repr(v), True
                        wide = len(v) // 4
                    elif not isinstance(v, str):
                        v = str(v)
                    if n <= SAMPLE and j < len(sized):
                        sized[j] = max(sized[j], len(v) + wide)
                    if number:
                        out.append(f'<c r="{columns[j]}{line}"{look}><v>{v}</v></c>')
                    else:
                        out.append(f'<c r="{columns[j]}{line}"{look} t="inlineStr"><is>{inline(v)}</is></c>')
                out.append('</row>')
                put(''.join(out))
                count += not closing
                row = next(rows, None)
            first = row
            packed.finish()
            ws.row_data_fh.write(packed.mark)
            if n:
                ws.previous_row, ws.dim_rowmax, ws.dim_colmax = n + 1 + top, n + top, max(ws.dim_colmax, len(columns) - 1)
            self._finish(ws, headers, n, sized, widths, freeze, text, bool(colors), top)
        if listed:
            self.sheets.append((name, count, aed + Decimal(fils) / 100 if total is not None and count else None, part))
        return count

    def chart(self, title, names, values):
        """A column chart beside the sheet just written: column values by the texts in column names. Coloured styles only."""
        name, count, _, parts = self.sheets[-1]
        if not self.coloured or parts > 1 or not 1 < count <= 40:
            return
        ws, look = self.book.get_worksheet_by_name(name[:31]), self.look
        text = dict(size=9, color='#5B6472')
        chart = self.book.add_chart({'type': 'column'})
        chart.add_series(dict(categories=[ws.name, 1, names, count, names], values=[ws.name, 1, values, count, values], gap=70, fill={'color': '#' + look['line']}, border={'none': True}))
        chart.set_title(dict(name=title, name_font=dict(size=12, bold=True, color='#1F2933'), overlay=False))
        chart.set_legend({'none': True})
        chart.set_x_axis(dict(num_font=text, line={'color': '#BFC6D1'}, major_tick_mark='none'))
        chart.set_y_axis(dict(num_font=text, num_format='#,##0', line={'none': True}, major_gridlines={'visible': True, 'line': {'color': '#E6E9EF', 'width': .75}}))
        chart.set_chartarea({'border': {'color': '#D9DEE7'}})
        chart.set_size({'width': 640, 'height': 330})
        ws.insert_chart(1, max(names, values) + 2, chart, {'description': title})

    def _row_looks(self, fill, closing, kinds, width):
        """The style attribute of a row's plain cells, and of its amounts by column."""
        props = {**({'bg_color': '#' + fill} if fill else {}), **({'bold': True, 'top': 1} if closing else {})}
        mark = lambda f: f' s="{f._get_xf_index()}"'
        return (mark(self.format(**props)) if props else '',
                [mark(self.format(num_format=kinds[j] if j < len(kinds) else MONEY, **props)) for j in range(width)])

    def _banner(self, ws, words, width):
        look = self.format(bold=True, font_size=12, font_color='#7A1F12', bg_color='#FFE2A8', valign='vcenter')
        ws.set_row(0, 24)
        ws.write_string(0, 0, words, look)
        for j in range(1, max(width, 8)):  # the text runs on over the empty cells beside it
            ws.write_blank(0, j, None, look)

    def _head(self, ws, headers, money, top=0):
        props = dict(bold=True, valign='vcenter', text_wrap=True)
        if self.coloured:
            props.update(font_color='#' + self.look['ink'], bg_color='#' + self.look['head'], bottom=2, bottom_color='#' + self.look['line'])
        else:
            props.update(bottom=1)
        lines = max(-(-len(h) // 17) for h in headers)  # headings wrap in columns of about 20 characters
        ws.set_row(top, max(30 if self.coloured else 15, min(4, lines) * 15))
        for j, h in enumerate(headers):
            ws.write_string(top, j, h, self.format(**props, **({'align': 'right'} if j in money else {})))

    def _finish(self, ws, headers, n, sized, widths, freeze, text, filled, top=0):
        last = len(headers) - 1
        for j, h in enumerate(headers):
            words = max((len(w) for w in h.split()), default=0)
            width = (widths or {}).get(j) or min(48, max(10, words + 4, min(len(h) + 3, 20), sized[j] + 2))
            ws.set_column(j, j, width, self.format(num_format='@') if j in text else None)
        ws.freeze_panes(1 + top, freeze if len(headers) > 5 and not top else 0)  # a frozen column would cut the line above
        ws.autofilter(top, 0, max(n, 1) + top, last)
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(0, top)
        ws.set_footer('&L' + self.title.replace('&', '&&') + '&R&P / &N')
        if not self.coloured:
            return
        ws.hide_gridlines(2)
        ws.set_tab_color('#' + self.look['head'])
        if not n:
            return
        for j, h in enumerate(headers):
            if STATUS.match(h):
                for words, ink in ((('VARIANCE', 'BLOCK', 'DIFFER', 'ERROR', 'Not found'), 'B3261E'), (('TIED', 'Tied', 'Found', 'open'), '0B6B4F'), (('pending', 'Pending'), '96590A')):
                    for word in words:
                        ws.conditional_format(1 + top, j, n + top, j, dict(type='text', criteria='begins with', value=word, format=self.format(font_color='#' + ink, bold=True)))
        if not filled:
            ws.conditional_format(1 + top, 0, n + top, last, dict(type='formula', criteria=f'=MOD(ROW(),2)={1 - top}', format=self.format(bg_color='#' + self.look['band'])))

    def _cover(self):
        ws, look = self.cover, self.look
        ws.hide_gridlines(2)
        ws.set_tab_color('#' + look['line'])
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
        for col, width in ((0, 3), (1, 34), (2, 16), (3, 22), (4, 46)):
            ws.set_column(col, col, width)
        if picture := logo():
            import report_logo
            w, h = report_logo.size(picture)
            wide, high = report_logo.fit(picture, 230, 46)  # in pixels of the screen, above the title
            ws.set_row(0, 46)
            ws.write_blank(0, 0, None)
            ws.insert_image(0, 1, 'logo.png', dict(image_data=BytesIO(picture), x_scale=wide / w, y_scale=high / h, y_offset=7, object_position=3, description='Logo'))
        bar = dict(bg_color='#' + look['title'], font_color='#' + look['title_ink'], valign='vcenter', indent=1)
        rule = self.format(bg_color='#' + look['line'])
        plain, label = self.format(valign='top', text_wrap=True), self.format(font_color='#5B6472', valign='top')
        for r, height, text, font in ((1, 38, self.title, dict(bold=True, font_size=18)), (2, 20, APP, dict(font_size=10.5))):
            ws.set_row(r, height)  # each row in turn: a row already streamed cannot be added to
            ws.write_string(r, 1, text, self.format(**font, **bar))
            for col in (2, 3, 4):
                ws.write_blank(r, col, None, self.format(**bar))
        ws.set_row(3, 3)
        for col in (1, 2, 3, 4):
            ws.write_blank(3, col, None, rule)
        row = 5
        for k, v in [*self.facts, ('Saved', datetime.now().strftime('%d %b %Y, %H:%M')), ('Saved by', people.show(getpass.getuser()))]:
            if v in (None, ''):
                continue
            ws.write_string(row, 1, str(k), label)
            ws.merge_range(row, 2, row, 4, str(v)[:2000], plain)
            if len(str(v)) > 80:
                ws.set_row(row, 15 * (1 + len(str(v)) // 80))
            row += 1
        row += 1
        head = dict(bold=True, font_color='#' + look['ink'], bg_color='#' + look['head'], valign='vcenter')
        ws.set_row(row, 22)
        for col, text in ((1, 'Sheet'), (2, 'Rows'), (3, 'Total AED')):
            ws.write_string(row, col, text, self.format(**head, **({'align': 'right'} if col > 1 else {'indent': 1})))
        for i, (name, count, aed, parts) in enumerate(self.sheets):
            row += 1
            shade = {'bg_color': '#' + look['band']} if i % 2 else {}
            ws.write_url(row, 1, "internal:'" + name[:31].replace("'", "''") + "'!A1", self.format(font_color='#' + look['head'], underline=1, indent=1, **shade), name + (f' (and {parts - 1} more)' if parts > 1 else ''))
            ws.write_number(row, 2, count, self.format(num_format='#,##0', **shade))
            if aed is None:
                ws.write_blank(row, 3, None, self.format(**shade))
            else:
                ws.write_number(row, 3, aed, self.format(num_format=MONEY, **shade))
        ws.activate()


def data_sheet(book):
    """The name of the first sheet with data in an open workbook: past the Report page of an export of this app."""
    names = book.sheetnames
    if names[0] == REPORT and len(names) > 1 and book[REPORT]['B3'].value == APP:
        return names[1]
    return names[0]


def _number(value):
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else value
    except InvalidOperation:
        return value


def grid(rows):
    """Field and value pairs as rows of text, for basis sheets."""
    return [(str(k), v if isinstance(v, (int, Decimal)) or v is None else str(v)) for k, v in rows]
