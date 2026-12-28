"""Input File Review: amounts of the input files of a subnominal and month compared with each other. Read-only: nothing is posted or marked processed.

A comparison is two formulas as in Excel (review_formula.py), one for the left and one for the right side, over the lines of the files that
are ticked. CHECKS lists those the app comes with; they are formulas like any other. A workspace can change them, hide them and add its own,
for everybody (table review_check of the inputs, which holds only what differs from CHECKS). Besides its totals a comparison can match the
lines of both sides by columns, such as invoice and currency, and compare each of them.

Which lines a formula sees is fixed, and SCOPE says it for each file. Several SLP, CCD and Exchange IT files can be ticked, also several CCD
files of one month, because items can be split across files. A line that is in more than one of them counts once. A CCD file comes with the
differences loaded on it.

The files are read once: Desk keeps their lines as Parquet files in a folder of this run of the app, those of each file and those of the last
choice of files that the formulas see. So a changed formula is worked out in a moment.
"""
import difflib
import hashlib
import json
import re
import shutil
import time
import uuid
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import ccd_diff
import datastore
import engine as e
import generation
import headings
import intake
import linefiles
import loaded
import replica
import report_style
import review_formula as rf

ROLES = {'OF': 'OF', 'SLP': 'SLP', 'CCD': 'CCD', 'Exchange IT': 'EXCHANGE'}  # role of a file: its name in formulas
SCOPE = {
    'OF': 'The postings of Nominal 17029 and the subnominal in the month.',
    'SLP': 'The lines of the account of the subnominal, for M164 it is 17029-164.',
    'CCD': 'The lines whose invoice OF booked for the subnominal in the month (Batch Source Receivables, without CCe), together with the CCD differences loaded on the files.',
    'EXCHANGE': 'The lines with the account of the subnominal in ACCCOD and an FTNDAT in the month.',
}
# What the app works out for each line besides the columns of the file: (name, whether it is a number, what it is).
MORE = {
    'OF': (('Invoice key', False, 'Invoice Number as OF and CCD both write it: 395099/26-27 is 3950992627R'),),
    'SLP': (('Reference key', False, 'Reference No without its leading zeros: the EXCFTNNUM of the Exchange IT file'),),
    'CCD': (('Invoice key', False, 'Invoice/Credit Note as OF writes it: 395099/26-27 is 3950992627R'), ('Signed amount', True, 'Billed Amount, negative for a Sale as in OF'),
            ('OF rate', True, 'The Currency Conv Rate of the invoice and currency in OF, empty when OF has none or several'), ('Signed AED', True, 'Signed amount x OF rate, the AED of the line as OF would book it')),
    'EXCHANGE': (('Signed amount', True, 'EXCAMT, negative where PROTYP is R'), ('Reference key', False, 'EXCFTNNUM without leading zeros: the Reference No of SLP'), ('FTN month', False, 'The month of FTNDAT, for example 2026-09')),
}
USUAL = {  # columns the files have besides those that are always there
    'OF': ('Invoice Number', 'Invoice Date', 'Document Number', 'Document Seq Name', 'GL Date', 'Currency Conv Rate'), 'SLP': (),
    'CCD': ('Charge Amount', 'Charge Currency', 'Payment Reference Number', 'Payment Method', 'Transaction Date', 'Acquirer Account'),
    'EXCHANGE': (*generation.EXCHANGE, 'CARNUMCOD', 'EXCFTNNUM', 'EXCFINYER', 'FTNNUM', 'FINYER', 'FILSEQNUM'),
}
SHOWN = {  # columns of the source lines, besides those a comparison uses
    'OF': ('Document Number', 'Document Seq Name', 'Batch Source', 'Invoice Number', 'Currency', 'Entered Value', 'Accounted Value'),
    'SLP': ('Reference No', 'JV Source', 'Other Reference', 'Currency Code', 'Amount', 'Amount in Default Currency'),
    'CCD': ('Document Number', 'Invoice/Credit Note', 'Billing Currency', 'Sale/Refund', 'Billed Amount', 'OF rate', 'Signed AED'),
    'EXCHANGE': ('PROTYP', 'DOCNUM', 'EXCAMT', 'ACCCOD', 'FTNDAT'),
}
FX = 'PGE Exchange Rate JV'
_of = lambda *more: f"=SUMIFS(OF[Accounted Value], {', '.join(f'OF[{c}], {json.dumps(v)}' for c, v in more)})"
_slp = lambda v: f'=SUMIFS(SLP[Amount in Default Currency], SLP[JV Source], {json.dumps(v)})'
BOOKED = (('Batch Source', 'Receivables'), ('Document Seq Name', '<>CCe*'))
ITEMS = (  # what a side can start from: (key, file, name, formula)
    ('of-rapid', 'OF', 'OF RAPID', _of(('Batch Source', 'RAPID'))),
    ('of-receivables', 'OF', 'OF Receivables', _of(*BOOKED)),
    ('of-entered', 'OF', 'OF Receivables, entered value', _of(*BOOKED).replace('Accounted', 'Entered')),
    ('of-cce', 'OF', 'OF Receivables CCe', _of(('Batch Source', 'Receivables'), ('Document Seq Name', 'CCe*'))),
    ('of-spreadsheet', 'OF', 'OF Spreadsheet', _of(('Batch Source', 'Spreadsheet'))),
    ('of-other', 'OF', 'OF CCe, Spreadsheet and other', _of(('Batch Source', 'Receivables'), ('Document Seq Name', 'CCe*')) + ' + ' + _of(('Batch Source', '<>RAPID'), ('Batch Source', '<>Receivables'))[1:]),
    ('of-all', 'OF', 'OF, every posting', '=SUM(OF[Accounted Value])'),
    ('slp-invoice', 'SLP', 'SLP PGE Invoice', _slp('PGE Invoice')),
    ('slp-fx', 'SLP', 'SLP ' + FX, _slp(FX)),
    ('slp-other', 'SLP', 'SLP without ' + FX, _slp('<>' + FX)),
    ('slp-all', 'SLP', 'SLP, every line', '=SUM(SLP[Amount in Default Currency])'),
    ('ccd-aed', 'CCD', 'CCD at the OF rate', '=SUM(CCD[Signed AED])'),
    ('ccd-billed', 'CCD', 'CCD billed, in its currency', '=SUM(CCD[Signed amount])'),
    ('exchange-all', 'EXCHANGE', 'Exchange breakup', '=SUM(Exchange[Signed amount])'),
)
_item = {k: f for k, _, _, f in ITEMS}
CHECKS = (
    dict(key='rapid', name='SLP vs OF RAPID', left=_item['slp-other'], right=_item['of-rapid']),
    dict(key='receivables', name='SLP vs OF Receivables', left=_item['slp-fx'], right=_item['of-receivables']),
    dict(key='exchange', name='Exchange vs SLP', left=_item['exchange-all'], right=_item['slp-invoice'], by_left='Exchange[Reference key]', by_right='SLP[Reference key]'),
    dict(key='ccd', name='CCD vs SLP FX JV', left=_item['ccd-aed'], right=_item['slp-fx']),
    dict(key='invoices', name='OF vs CCD invoices', left=_item['of-receivables'], right=_item['ccd-aed'], by_left='OF[Invoice key], OF[Currency]', by_right='CCD[Invoice key], CCD[Billing Currency]',
         left2=_item['of-entered'], right2=_item['ccd-billed'], tolerance='0.01'),
    dict(key='excluded', name='OF excluded and other', left=_item['of-other'], right=''),
)
FORMULAS = ('left', 'right', 'by_left', 'by_right', 'left2', 'right2')
FIELDS = ('name', *FORMULAS, 'tolerance', 'note')
MOST = 60  # comparisons
SUMMARY = ('Comparison', 'Left', 'Left amount', 'Right', 'Right amount', 'Difference', 'Left lines', 'Right lines', 'Result')
FILES = ('File type', 'File ID', 'File', 'Month', 'Kind', 'Status', 'Lines used', 'Also in another file', 'SHA-256')
BASIS = 'Amounts come from the files as they were loaded. CCD lines are those of the invoices OF booked, at the rate OF used. A line that is in more than one of the ticked files counts once. For review only: nothing is posted, and a difference does not stop a release.'
TIED = 'Tied'
KEEP = 2 * 2**30  # bytes of lines kept for this run of the app


# ---- the files that can be reviewed ------------------------------------------------------------------

def catalog(home):
    with closing(e.db(home)) as c:
        used, came = {r[0] for r in c.execute('SELECT DISTINCT file FROM source_use')}, loaded.came(c)
        return [dict(id=r['id'], at=came[r['id']][0], by=came[r['id']][1] or '', role=r['role'], name=r['name'], months=months, mode=mode, subs=subs, kind=r['kind'], lines=r['row_count'],
                     status='Replaced' if r['removed'] else 'Processed' if r['id'] in used else 'Not processed yet')
                for r in intake.records(c) for months, mode, subs in (intake.record(r),) if r['role'] in ROLES and r['kind'] != ccd_diff.KIND]


def _ids(text, role):
    parts = [x.strip() for x in str(text or '').split(',') if x.strip()]
    if len(parts) > 120 or any(not re.fullmatch('[0-9]{1,12}', x) for x in parts) or len(set(parts)) != len(parts):
        raise ValueError(f'Tick the {role} files again.')
    return set(map(int, parts))


def _chosen(home, q):
    """(subnominal, month, files with their status, lines of CCD files that a difference replaced) of a request, checked."""
    sub, month = e.normalize_sub(str(q.get('sub') or '')), e.period_key(str(q.get('period') or ''))
    wanted = {role: _ids(q.get(name.lower()), role) for role, name in ROLES.items()}
    if not any(wanted.values()):
        raise ValueError('Tick the files to review.')
    with closing(e.db(home)) as c:
        c.execute('BEGIN')
        every = intake.records(c).fetchall()
        files = [r for r in every if r['role'] in ROLES and r['id'] in wanted[r['role']] and r['kind'] != ccd_diff.KIND]
        if len(files) != sum(map(len, wanted.values())):
            raise ValueError('A ticked file is not registered any more. Load the list of files again.')
        used = {r[0] for r in c.execute('SELECT DISTINCT file FROM source_use')}
        extra = {d['id'] for f in files if f['role'] == 'CCD' and not f['removed'] for d in intake.differences(c, f['id'])}
        files += [r for r in every if r['id'] in extra]
        replaced = sorted(tuple(r) for r in c.execute(f"SELECT old_file,old_line FROM ccd_replaced WHERE file IN ({','.join(map(str, sorted(extra))) or 'NULL'})"))
    if len(wanted['OF']) > 1:
        raise ValueError('Tick one OF file: each holds all postings of its month.')
    kinds = {f['kind'] for f in files if f['role'] == 'SLP'}
    if len(kinds) > 1:
        raise ValueError('Tick official or interim SLP files, not both: they hold the same lines.')
    out = []
    for f in sorted(files, key=lambda f: (list(ROLES).index(f['role']), f['id'])):
        months, mode, subs = intake.record(f)
        if f['role'] != 'CCD' and (month not in months or not intake.matches(mode, subs, sub)):
            raise ValueError(f"{f['role']} file #{f['id']} is not for {sub} in {month}.")
        if not (datastore.stored(home, 'objects', f['sha'])).is_file():
            raise ValueError(f"The stored original of file #{f['id']}, {f['name']}, is missing.")
        out.append(dict(id=f['id'], role=f['role'], table=ROLES[f['role']], name=f['name'], sha=f['sha'], months=', '.join(months), kind=f['kind'], lines=f['row_count'],
                        status='Replaced' if f['removed'] else 'Processed' if f['id'] in used else 'Not processed yet'))
    return sub, month, out, replaced


# ---- the lines ---------------------------------------------------------------------------------------

BLANKS = ''.join(map(chr, (*range(9, 14), *range(28, 33), 133, 160, 5760, *range(8192, 8203), 8232, 8233, 8239, 8287, 12288)))  # what strip() takes off
Q = lambda name: '"' + name.replace('"', '""') + '"'


def _cell(value):
    """A cell of a workbook as text."""
    if value is None:
        return ''
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d') if not (value.hour or value.minute or value.second) else value.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return format(Decimal(repr(value)).normalize(), 'f')
    return str(value).strip()


def _sheet(path):
    """(columns, rows of (line, texts)) of an Exchange IT workbook, with every column that has a heading and the month of FTNDAT."""
    from openpyxl import load_workbook
    needed = generation.AUX['Exchange IT']
    with datastore.read_original(path) as stream:
        book = load_workbook(stream, read_only=True, data_only=True)
        try:
            ws, top, places = headings.sheet(book, needed, prefer=('Select slpmoptrn',))
            lines = ws.iter_rows(min_row=top, values_only=True)
            first, own = [str(x or '').strip() for x in next(lines, ())], {i: h for h, i in places.items()}
            first = [own.get(i, h) for i, h in enumerate(first)]
            at = {h: i for i, h in reversed([*enumerate(first)]) if h}
            heads = [h for h in dict.fromkeys(first) if h]

            def month(value):
                try:
                    return generation.month(value)
                except ValueError:
                    return ''
            rows = [(n, *(_cell(r[at[h]]) if at[h] < len(r) else '' for h in heads), month(r[at['FTNDAT']] if at['FTNDAT'] < len(r) else None)) for n, r in enumerate(lines, top + 1) if any(x is not None for x in r)]
        finally:
            book.close()
    return [*heads, 'FTN month'], rows


class Desk:
    """The lines of files in Parquet files, in a folder of this run of the app: files/<sha>.parquet with every line and column of a file, as
    text, and scope-<…>/<file>.parquet with the lines the formulas see for one subnominal, month and choice of files."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def whole(self, db, home, f, say):
        """(columns, path) of a file, read now unless it was before."""
        base = self.folder / 'files' / f['sha']
        path, told = base.with_suffix('.parquet'), base.with_suffix('.json')
        if told.is_file() and path.is_file():
            told.touch()
            return json.loads(told.read_text(encoding='utf-8')), path
        say(f"Reading {f['name']}")
        base.parent.mkdir(exist_ok=True)
        source, made, copy = datastore.stored(home, 'objects', f['sha']), base.with_suffix('.tmp'), base.with_suffix('.copy')
        quick, heads = f['role'] in e.SPECS and f['kind'] != ccd_diff.KIND, None
        try:
            if quick and datastore.sharing(home):  # it is read more than once: over the network only one time
                shutil.copyfile(source, copy)
                source = copy
            heads = self._quick(db, source, f, made) if quick else None
            if heads is None:
                heads = self._slow(db, home, source, f, made)
        finally:
            copy.unlink(missing_ok=True)
        replica._retry(lambda: made.replace(path))  # a virus scanner can hold a new file for a moment
        told.write_text(json.dumps(heads), encoding='utf-8')
        return heads, path

    @staticmethod
    def _quick(db, source, f, target):
        """A text file read by DuckDB, about ten times as quick. None when it cannot be sure to read the same as engine.rows() did when the
        file was loaded: another number of lines, or empty lines between them."""
        import duckdb
        sep, start, found = e.SPECS[f['role']][0], 0, None
        rows = e.rows(source, f['role'])
        first = next(rows, None)
        rows.close()
        if first is None:
            return None
        start = first[0]
        with datastore.open_text(source) as text:
            for line in text:
                if found := e.heading([c.strip() for c in line.strip('\r\n').removeprefix('\ufeff').removeprefix('\\uFEFF').split(sep)], f['role']):
                    break
        if not found:
            return None
        heads, keep, width, _ = found
        with datastore.read_original(source) as stream:  # the line ends of the whole file
            ends, last = 0, b''
            while block := stream.read(4 << 20):
                ends, last = ends + block.count(b'\n'), block[-1:]
        if ends + (last != b'\n') - (start - 1) != f['lines']:
            return None
        # Taking off a list of characters is slow, and hardly any cell has one of them at an end.
        cells = ','.join(f"CASE WHEN regexp_matches(c{i},'^[\\x09-\\x0d\\x1c-\\x20]|[\\x09-\\x0d\\x1c-\\x20]$|[^\\x00-\\x7f]') THEN trim(c{i},{linefiles.lit(BLANKS)}) ELSE c{i} END AS c{j}" for j, i in enumerate(keep))
        reader = (f"read_csv({linefiles.lit(source)}, header=false, skip={start - 1}, delim='{e.SPECS[f['role']][0]}', quote='', escape='', columns={{{','.join(f'c{i}: {chr(39)}VARCHAR{chr(39)}' for i in range(width))}}}, "
                  f"auto_detect=false, strict_mode=true, null_padding=false, nullstr='\\x00\\x00', compression='{'gzip' if datastore.is_packed(source) else 'none'}', max_line_size=2000000)")
        try:
            db.execute(f"COPY (SELECT row_number() OVER ()+{start - 1} AS line,{cells} FROM {reader}) TO {linefiles.lit(target)} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 30000)")
        except duckdb.Error:
            return None
        n, bad = db.execute(f'SELECT count(*),count(*) FILTER (c0 IS NULL OR c{len(heads) - 1} IS NULL) FROM read_parquet({linefiles.lit(target)})').fetchone()
        return heads if n == f['lines'] and not bad else None

    @staticmethod
    def _slow(db, home, source, f, target):
        if f['role'] in e.SPECS:
            heads, lines = [], iter(ccd_diff.rows(home, f) if f['role'] == 'CCD' else e.rows(source, f['role']))
            first = next(lines, None)
            heads = [*first[1]] if first else sorted(e.SPECS[f['role']][1])

            def rows():
                if first:
                    yield (first[0], *first[1].values())
                for n, r in lines:
                    yield (n, *r.values())
        else:
            heads, found = _sheet(source)
            rows = lambda: found
        names = [f'c{i}' for i in range(len(heads))]
        import csv, os, tempfile
        fd, text = tempfile.mkstemp(dir=target.parent, suffix='.csv')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='') as out:
                csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator='\n').writerows(rows())
            kinds = ','.join(["line: 'BIGINT'", *(f"{n}: 'VARCHAR'" for n in names)])
            lines = (f"read_csv({linefiles.lit(text)}, header=false, delim=',', quote='\"', escape='\"', columns={{{kinds}}}, auto_detect=false, strict_mode=true, parallel=false, new_line='\\n', nullstr='\\x00\\x00', max_line_size=2000000)"
                     if os.path.getsize(text) else f"(SELECT CAST(NULL AS BIGINT) AS line,{','.join(f'CAST(NULL AS VARCHAR) AS {n}' for n in names)} WHERE false)")
            db.execute(f'COPY (SELECT * FROM {lines}) TO {linefiles.lit(target)} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 30000)')
        finally:
            os.unlink(text)
        return heads

    def tidy(self, keep=()):
        """Drop the lines that were not used for the longest time once there are too many."""
        found = sorted((p for p in self.folder.glob('files/*.parquet')), key=lambda p: p.with_suffix('.json').stat().st_mtime if p.with_suffix('.json').is_file() else 0, reverse=True)
        size = 0
        for p in found:
            size += p.stat().st_size
            if size > KEEP and p.stem not in keep:
                for x in (p.with_suffix('.json'), p):
                    try:
                        x.unlink(missing_ok=True)
                    except OSError:
                        pass  # in use


class Scope:
    """The lines the formulas see for one choice: a folder with a Parquet file for each kind of file. info: subnominal, month, files, and
    for each kind its columns as [name, column in the Parquet file, whether it is a number]."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.info = json.loads((self.folder / 'info.json').read_text(encoding='utf-8'))
        self.columns = rf.Columns({t: {n: (c, number) for n, c, number in x} for t, x in self.info['columns'].items()}, away=True)
        self.words = dict(SUB=self.info['sub'], ACCOUNT='17029-' + self.info['sub'][1:], PERIOD=self.info['period'])

    def source(self, table):
        return f"read_parquet({linefiles.lit(self.folder / (table + '.parquet'))})"


def scope(home, desk, q, say=lambda text: None, make=True):
    """The Scope of a request; it is put together unless it was for the same files before. make=False: None instead."""
    sub, month, files, replaced = _chosen(home, q)
    told = [sub, month, [[f['id'], f['sha'], f['status']] for f in files], hashlib.sha256(json.dumps(replaced).encode()).hexdigest()]
    folder = desk.folder / ('scope-' + hashlib.sha256(json.dumps(told).encode()).hexdigest()[:20])
    if not (folder / 'info.json').is_file():
        if not make:
            return None
        shutil.rmtree(folder, ignore_errors=True)
        work = desk.folder / ('work-' + uuid.uuid4().hex)
        work.mkdir()
        try:
            with closing(datastore.duck(work / 'spill')) as db:
                for m in rf.MACROS:
                    db.execute(m)
                _build(home, desk, db, work, sub, month, files, replaced, say)
            shutil.rmtree(work / 'spill', ignore_errors=True)
            work.rename(folder)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        for old in desk.folder.glob('scope-*'):  # those of other choices; the files themselves stay
            if old != folder:
                shutil.rmtree(old, ignore_errors=True)
        desk.tidy({f['sha'] for f in files})
    return Scope(folder)


def _build(home, desk, db, work, sub, month, files, replaced, say):
    columns, lit = {}, linefiles.lit
    account, when = '17029-' + sub[1:], date(int(month[:4]), int(month[5:]), 1)
    name = e.MONTHS[when.month - 1]
    for role, table in ROLES.items():
        some = [f for f in files if f['role'] == role]
        parts, names = [], []
        for f in some:
            heads, path = desk.whole(db, home, f, say)
            names += [h for h in heads if h not in names]
            parts.append((f, heads, path))
        say(f'Selecting the lines of {sub} in {role}' if some else 'Selecting the lines')
        if not parts:
            continue
        at = {n: f'h{i}' for i, n in enumerate(names)}
        old = f" WHERE line NOT IN (SELECT unnest([{{}}]))"  # lines of a CCD file that a difference replaced
        gone = {f['id']: ','.join(str(n) for file, n in replaced if file == f['id']) for f, _, _ in parts}
        one = lambda rank, f, heads, path: f"SELECT {f['id']} AS f,{rank} AS r,line,{','.join(f'c{heads.index(n)} AS {at[n]}' if n in heads else f'CAST(NULL AS VARCHAR) AS {at[n]}' for n in names)} FROM read_parquet({lit(path)})" + (old.format(gone[f['id']]) if gone[f['id']] else '')
        source = ' UNION ALL '.join(one(rank, *p) for rank, p in enumerate(parts))
        text = lambda n: at.get(n, "''")
        key = lambda n: f"(CASE WHEN regexp_full_match(upper({text(n)}),'[0-9]+/[0-9]{{2}}-[0-9]{{2}}') THEN replace(replace({text(n)},'/',''),'-','')||'R' ELSE upper({text(n)}) END)"
        ref = lambda n: f"ltrim(upper({text(n)}),'0')"
        if table == 'OF':
            mine = f"{text('Nominal')}='17029' AND upper({text('Sub Nominal')})={lit(sub)} AND upper({text('Financial Period')}) IN ({lit(month)},{lit(f'{name}-{when:%y}')},{lit(f'{name}-{when:%Y}')})"
            more, note = [key('Invoice Number')], "''"
        elif table == 'SLP':
            mine, more, note = f"{text('Account Code')}={lit(account)}", [ref('Reference No')], "''"
        elif table == 'EXCHANGE':
            mine = f"{text('ACCCOD')}={lit(account)} AND {text('FTN month')}={lit(month)}"
            more = [f"round(num({text('EXCAMT')}),2)*CASE upper({text('PROTYP')}) WHEN 'R' THEN -1 WHEN 'S' THEN 1 END", ref(generation.EXCHANGE_REF)]
            note = f"CASE WHEN upper({text('PROTYP')}) NOT IN ('R','S') THEN 'PROTYP is neither S nor R' WHEN num({text('EXCAMT')}) IS NULL THEN 'No amount' ELSE '' END"
        else:
            db.execute('CREATE OR REPLACE TEMP TABLE rate(inv VARCHAR,ccy VARCHAR,rate DECIMAL(28,8))')
            if 'OF' in columns:
                o = {n: c for n, c, _ in columns['OF']}
                of = lambda n: o.get(n, "''")
                db.execute(f"""INSERT INTO rate SELECT inv,ccy,CASE WHEN count(DISTINCT coalesce(v,-1))=1 THEN nullif(max(coalesce(v,-1)),-1) END FROM (
                    SELECT {o['Invoice key']} AS inv,upper({of('Currency')}) AS ccy,CASE WHEN {of('Currency')}='' THEN NULL WHEN upper({of('Currency')})='AED' THEN CASE WHEN {of('Currency Conv Rate')}='' OR num({of('Currency Conv Rate')})=1 THEN 1 END
                        WHEN num({of('Currency Conv Rate')})>0 THEN num({of('Currency Conv Rate')}) END AS v
                    FROM read_parquet({lit(work / 'OF.parquet')}) WHERE lower({of('Batch Source')})='receivables' AND NOT starts_with(lower({of('Document Seq Name')}),'cce')) GROUP BY inv,ccy""")
            tag = f"upper({text('Sale/Refund')})"
            signed = f"round(num({text('Billed Amount')}),2)*CASE {tag} WHEN 'SALE' THEN -1 WHEN 'REFUND' THEN 1 END"
            source = f"SELECT s.*,t.rate AS t_rate,t.inv IS NULL AS t_none FROM (SELECT *,{key('Invoice/Credit Note')} AS t_key FROM ({source})) s LEFT JOIN rate t ON t.inv=s.t_key AND t.ccy=upper(s.{text('Billing Currency')})"
            mine = "t_key IN (SELECT inv FROM rate WHERE inv<>'')"
            more = ['t_key', signed, 't_rate', f'try_cast(({signed})*t_rate AS DECIMAL(28,8))']
            note = f"CASE WHEN {tag} NOT IN ('SALE','REFUND') THEN 'Sale/Refund is empty' WHEN t_none THEN 'OF has the invoice in another currency' WHEN t_rate IS NULL THEN 'OF has no rate for the invoice, or several' ELSE '' END"
        extra = [m for m in MORE[table] if m[0] != 'FTN month']  # that was read with the file
        values = ','.join(f'CAST({sql} AS {rf.NUM if number else "VARCHAR"}) AS m{i}' for i, ((_, number, _), sql) in enumerate(zip(extra, more)))
        same = [at[n] for n in names if not (table == 'CCD' and n in ('File Name', 'Process Date'))]
        twice, more = 'false', ''
        if len(parts) > 1:  # the lines that more than one file has, by a number made from the whole line, and the first of these files
            whole = f"md5_number(concat_ws(chr(31),{','.join(f'coalesce({x},chr(1))' for x in same)}))"
            db.execute(f'CREATE OR REPLACE TEMP TABLE seen AS SELECT {whole} AS h,min(r) AS first FROM ({source}) WHERE {mine} GROUP BY h HAVING max(r)>min(r)')
            twice, more = 'coalesce(seen.first<r,false)', f' LEFT JOIN seen ON seen.h={whole}'
        db.execute(f"COPY (SELECT f,line,{twice} AS twice,{note} AS note,{','.join(at.values())}{',' + values if values else ''} FROM ({source}) {more} WHERE {mine}) TO {lit(work / (table + '.parquet'))} (FORMAT PARQUET, COMPRESSION LZ4, ROW_GROUP_SIZE 60000)")
        columns[table] = [[n, at[n], False] for n in names] + [[n, f'm{i}', number] for i, (n, number, _) in enumerate(extra)]
        found = {r[0]: r[1:] for r in db.execute(f"SELECT f,count(*) FILTER (NOT twice),count(*) FILTER (twice) FROM read_parquet({lit(work / (table + '.parquet'))}) GROUP BY f").fetchall()}
        for f in some:
            f['used'], f['twice'] = found.get(f['id'], (0, 0))
    (work / 'info.json').write_text(json.dumps(dict(sub=sub, period=month, files=files, columns=columns)), encoding='utf-8')


# ---- one comparison ----------------------------------------------------------------------------------

LABELS = dict(left='Left', right='Right', by_left='Match the left side by', by_right='Match the right side by', left2='Second amount, left', right2='Second amount, right')


class Comparison:
    """A comparison with its formulas read. problems: [(which formula, what is wrong, at which character)]."""

    def __init__(self, d, columns, words):
        self.d, self.problems, self.totals, self.keys = d, [], {}, {}
        for k in FORMULAS:
            text = str(d.get(k) or '').strip()
            if not text or text == '=':
                continue
            try:
                if k.startswith('by_'):
                    self.keys[k[3:]] = rf.Keys(text, columns, words)
                else:
                    self.totals[k] = rf.Total(text, columns, words)
            except rf.Wrong as exc:
                self.problems.append((k, str(exc), exc.at))
        self.tolerance = Decimal(d.get('tolerance') or 0)
        if self.problems:
            return
        wrong = lambda k, text: self.problems.append((k, text, 0))
        if 'left' not in self.totals:
            wrong('left', 'Enter a formula for the left side.')
        if len(self.keys) == 1:
            wrong('by_right' if 'left' in self.keys else 'by_left', 'Name the columns to match by for both sides, or for none.')
        if self.keys and 'right' not in self.totals:
            wrong('right', 'Lines can only be matched when there is a right side.')
        if bool(self.totals.get('left2')) != bool(self.totals.get('right2')):
            wrong('right2' if 'left2' in self.totals else 'left2', 'Enter the second amount for both sides, or for none.')
        if len(self.keys) == 2 and not self.problems:
            if len(self.keys['left'].cells) != len(self.keys['right'].cells):
                wrong('by_right', f"The left side is matched by {len(self.keys['left'].cells)} column(s), the right side by {len(self.keys['right'].cells)}.")
            for side in ('left', 'right'):
                for k in (side, side + '2'):
                    if k in self.totals and self.totals[k].tables != [self.keys[side].table]:
                        wrong(k, f"To match lines by {rf.TABLES[self.keys[side].table]}, this formula can read {rf.TABLES[self.keys[side].table]} only.")

    @property
    def tables(self):
        return [t for t in rf.TABLES if any(t in x.tables for x in self.totals.values())]

    def sums(self, side, table=None):
        return [s for k in (side, side + '2') if k in self.totals for s in self.totals[k].sums if table in (None, s.table)]

    def main(self, side, table):
        return [s for s in self.totals[side].sums if s.table == table] if side in self.totals else []


def _any(texts):
    return '(' + ' OR '.join(texts) + ')' if texts else 'false'


def _sums(db, sc, some):
    """What comparisons add up, with one pass over the lines of each kind of file: {Sum: its amount, (comparison, side, 'lines' or 'lost'):
    how many lines}."""
    asked = {}
    for c in some:
        for side in ('left', 'right'):
            for t in c.totals[side].tables if side in c.totals else ():
                mine = c.main(side, t)
                asked.setdefault(t, []).extend([*((s, s.sql()) for s in mine), *(((c, side, how), f'count(*) FILTER (WHERE {_any([getattr(s, how)() for s in mine])})') for how in ('lines', 'lost'))])
    out = {}
    for t, wishes in asked.items():
        found = db.execute(f"SELECT {','.join(sql for _, sql in wishes)} FROM {sc.source(t)} WHERE NOT twice").fetchone()
        for (key, _), v in zip(wishes, found):
            out[key] = out.get(key, 0) + v
    return out


def _compared(db, sc, c, target, sums):
    """The result of a comparison over a Scope. The lines it matches go to the Parquet file target. sums: from _sums()."""
    d, out = c.d, dict(key=c.d['key'], name=c.d['name'], by=None)
    out.update({k: _said(d, k) for k in ('left', 'right')}, amounts=[None] * 3, lines=[None, None], lost=0)
    if c.problems:
        k, text, _ = c.problems[0]
        return dict(out, state='error', result=f'{LABELS[k]}: {text}')
    lack = [t for t in c.tables if t not in sc.info['columns']]
    if lack:
        return dict(out, state='wait', result='No ' + ' and no '.join({v: k for k, v in ROLES.items()}[t] + ' file' for t in lack) + ' is ticked')
    import duckdb
    try:
        return _worked(db, sc, c, target, sums if sums is not None else _sums(db, sc, [c]), out)  # another comparison may be the one that cannot be worked out
    except duckdb.Error:
        return dict(out, state='error', result='An amount cannot be worked out: too large a number')


def _worked(db, sc, c, target, sums, out):
    amount = lambda k: f"CAST(round({c.totals[k].sql(lambda s: f'CAST({linefiles.lit(sums[s])} AS {rf.NUM})')},2) AS DECIMAL(28,2))" if k in c.totals else 'NULL'
    a, b = db.execute(f"SELECT {amount('left')},{amount('right')}").fetchone()
    na, nb, xa, xb = (sums.get((c, side, how), 0) for how in ('lines', 'lost') for side in ('left', 'right'))
    lost, gap = xa + xb, None if a is None or b is None else a - b
    out.update(amounts=[None if v is None else str(v) for v in (a, b, gap)], lines=[na, nb if 'right' in c.totals else None], lost=lost)
    bad = 0
    empty = [side for side in ('left', 'right') if c.keys and (na if side == 'left' else nb) and not db.execute(f"SELECT 1 FROM {sc.source(c.keys[side].table)} WHERE NOT twice AND ({_any([s.lines() for s in c.sums(side)])}) AND ({_any([f"{sql}<>''" for _, sql in c.keys[side].cells])}) LIMIT 1").fetchone()]
    if c.keys and not empty:
        out['by'] = by = _matched(db, sc, c, target)
        bad = by['bad']
    if 'right' not in c.totals:
        state, said = 'only', 'Not compared'
    elif a is None or b is None:
        state, said = 'error', 'An amount cannot be worked out: a division by zero, or too large a number'
    elif lost:
        state, said = 'bad', f"Incomplete: {lost:,} line{'' if lost == 1 else 's'} without an amount"
    elif not na or not nb:
        state, said = 'wait' if not (na or nb) else 'bad', 'No lines on ' + ('either side' if not (na or nb) else 'the left side' if not na else 'the right side')
    elif bad:
        state, said = 'bad', f"{bad:,} of {out['by']['total']:,} differ"
    else:
        state, said = ('good', TIED) if abs(gap) <= c.tolerance else ('bad', 'Difference')
        if empty:
            said += f": only the totals are compared, {rf.TABLES[c.keys[empty[0]].table]} has no {generation.EXCHANGE_REF if c.keys[empty[0]].table == 'EXCHANGE' and c.keys[empty[0]].cells[0][0] == 'Reference key' else ' and no '.join(h for h, _ in c.keys[empty[0]].cells)}"
    return dict(out, state=state, result=said)


def _matched(db, sc, c, target):
    """Compare both sides for each of the keys. Writes them to target, those that differ first."""
    n, second, sides = len(c.keys['left'].cells), 'left2' in c.totals, []
    for side in ('left', 'right'):
        keys, table = c.keys[side], c.keys[side].table
        amount = lambda k: f'CAST(round({c.totals[k].sql(lambda s: s.sql())},2) AS DECIMAL(28,2))'
        sides.append(f"SELECT {','.join(f'{sql} AS k{i}' for i, (_, sql) in enumerate(keys.cells))},{amount(side)} AS a,{amount(side + '2') if second else 'NULL'} AS a2,count(*) FILTER (WHERE {_any([s.lines() for s in c.sums(side)])}) AS n,"
                     f"count(*) FILTER (WHERE {_any([s.lost() for s in c.sums(side)])}) AS x FROM {sc.source(table)} WHERE NOT twice GROUP BY {','.join(str(i + 1) for i in range(n))} HAVING n>0 OR x>0")
    near = lambda x, y: f'abs({x}-{y})<={c.tolerance}'
    ks = [f'coalesce(l.k{i},r.k{i}) AS k{i}' for i in range(n)]
    empty = ' OR '.join(f"coalesce(l.k{i},r.k{i})=''" for i in range(n))
    say = {t: rf.TABLES[c.keys[t].table] for t in ('left', 'right')}
    only = [f'Only in {say[s]}' if say['left'] != say['right'] else f'Only on the {s} side' for s in ('left', 'right')]
    db.execute(f"""COPY (SELECT * FROM (SELECT {','.join(ks)},l.a AS a,r.a AS b,l.a-r.a AS d,l.a2 AS a2,r.a2 AS b2,l.a2-r.a2 AS d2,coalesce(l.n,0) AS n,coalesce(r.n,0) AS m,
        CASE WHEN {empty} THEN 'Nothing to match by' WHEN r.k0 IS NULL THEN {rf.lit(only[0])} WHEN l.k0 IS NULL THEN {rf.lit(only[1])} WHEN coalesce(l.x,0)+coalesce(r.x,0)>0 THEN 'Amount missing'
            WHEN {near('l.a', 'r.a')}{f" AND {near('l.a2', 'r.a2')}" if second else ''} THEN '{TIED}' ELSE 'Difference' END AS s
        FROM ({sides[0]}) l FULL JOIN ({sides[1]}) r ON {' AND '.join(f'l.k{i}=r.k{i}' for i in range(n))}) ORDER BY s='{TIED}',abs(coalesce(d,a,b)) DESC,{','.join(f'k{i}' for i in range(n))}) TO {linefiles.lit(target)} (FORMAT PARQUET)""")
    total, bad = db.execute(f"SELECT count(*),count(*) FILTER (s<>'{TIED}') FROM read_parquet({linefiles.lit(target)})").fetchone()
    names = [h if h.casefold() == g.casefold() else f'{h} / {g}' for (h, _), (g, _) in zip(c.keys['left'].cells, c.keys['right'].cells)]
    heads = [*names, 'Left amount', 'Right amount', 'Difference', *(['Second left amount', 'Second right amount', 'Second difference'] if second else []), 'Left lines', 'Right lines', 'Result']
    return dict(heads=heads, keys=n, second=second, total=total, bad=bad)


def _said(d, side):
    """A side in words: the name of the item its formula is, or the formula."""
    text = str(d.get(side) or '').strip()
    return next((name for _, _, name, f in ITEMS if _plain(f) == _plain(text)), text)


def _plain(text):
    return re.sub(r'\s+', '', str(text or '')).lstrip('=').casefold()


# ---- a review ----------------------------------------------------------------------------------------

def run(home, desk, q, checks, say=lambda text: None, tried=False):
    """Compare the ticked files. checks: the comparisons, or one that is only tried. Returns what the screen shows; the lines stay in the desk
    for detail() and export(), under the ID in review."""
    import duckdb
    sc = scope(home, desk, q, say)
    ident = uuid.uuid4().hex
    folder = desk.folder / ('review-' + ident)
    folder.mkdir()
    with closing(datastore.duck()) as db:
        for m in rf.MACROS:
            db.execute(m)
        say('Comparing')
        some = [Comparison(d, sc.columns, sc.words) for d in checks]
        try:
            sums = _sums(db, sc, [c for c in some if not c.problems and all(t in sc.info['columns'] for t in c.tables)])
        except duckdb.Error:  # one of them has too large a number: then one by one
            sums = None
        done = [_compared(db, sc, c, folder / f'by-{i}.parquet', sums) for i, c in enumerate(some)]
    info = sc.info
    result = dict(review=ident, sub=info['sub'], period=info['period'], results=done, file_headers=FILES, basis=BASIS,
                  files=[[f['role'], f['id'], f['name'], f['months'], 'CCD difference' if f['kind'] == ccd_diff.KIND else f['kind'].capitalize(), f['status'], f['used'], f['twice'], f['sha']] for f in info['files']])
    (folder / 'review.json').write_text(json.dumps(dict(result, checks=[dict(d) for d in checks], scope=sc.folder.name)), encoding='utf-8')
    (folder / ('tried' if tried else 'whole')).touch()
    for old in desk.folder.glob('review-*'):  # the last one can be looked at, and the last one that was tried
        if old != folder and (not tried or (old / 'tried').exists()):
            shutil.rmtree(old, ignore_errors=True)
    return result


def known(desk, ident):
    """Whether a review can still be looked at; else ValueError."""
    _review(desk, ident)


def _review(desk, ident):
    path = desk.folder / f'review-{ident}' / 'review.json'
    if not re.fullmatch('[0-9a-f]{32}', str(ident or '')) or not path.is_file():
        raise ValueError('Run the review again.')
    r = json.loads(path.read_text(encoding='utf-8'))
    return r, Scope(desk.folder / r['scope']), path.parent


def _shown(sc, c, table):
    """The columns of the source lines of a file, as [(heading, SQL)]: the usual ones, then those the comparison uses."""
    have, out = {n: (x, number) for n, x, number in sc.info['columns'][table]}, []
    used = [n for x in (*c.totals.values(), *c.keys.values()) for t, n in x.used if t == table]
    for n in dict.fromkeys((*SHOWN[table], *used)):
        if n in have:
            x, number = have[n]
            out.append((n, x if not number else f"regexp_replace(CAST({x} AS VARCHAR),'[.]?0+$','')" if n == 'OF rate' else f'CAST(CAST({x} AS DECIMAL(28,2)) AS VARCHAR)'))
    return out


def _counts(sums):
    """SQL: the amount a line counts with in a total. Where the formula does more than add and subtract, the amount before that."""
    plain = all(s.times is not None for s in sums)
    parts = [f"CASE WHEN {s.where} THEN {'1' if s.count else f'coalesce({s.value},0)'}*CAST({format(s.times if plain else Decimal(1), 'f')} AS DOUBLE) ELSE 0 END" for s in sums]
    return f"CASE WHEN {_any([s.lost() for s in sums])} THEN NULL ELSE CAST(CAST({'+'.join(parts)} AS DECIMAL(28,2)) AS VARCHAR) END"


def views(sc, c, by):
    """What can be looked at for a comparison: [(key, name)]. by: whether its lines were matched."""
    out = [('by', 'Matched')] if by else []
    names = {side: c.totals[side].tables if side in c.totals else [] for side in ('left', 'right')}
    return out + [(f'{side}:{t}', f"{side.capitalize()}: {rf.TABLES[t]} lines") for side, some in names.items() for t in some if t in sc.info['columns']]


def _lines(sc, c, view, keys):
    """(headings, SQL of the cells, FROM …, ORDER BY …, arguments) of the source lines of one side."""
    side, _, table = str(view).partition(':')
    if side not in ('left', 'right') or table not in sc.info['columns'] or not c.main(side, table):
        raise ValueError('Choose what to look at.')
    sums, shown, args = c.main(side, table), _shown(sc, c, table), []
    where = f"NOT twice AND ({_any([s.lines() for s in sums])} OR {_any([s.lost() for s in sums])})"
    if keys is not None and c.keys and c.keys[side].table == table:
        where += ''.join(f' AND {sql}=?' for _, sql in c.keys[side].cells)
        args = [str(k) for k in keys][:len(c.keys[side].cells)]
        if len(args) != len(c.keys[side].cells):
            raise ValueError('Choose the line again.')
    names = {f['id']: f['name'] for f in sc.info['files']}
    file = 'CASE f ' + ' '.join(f'WHEN {i} THEN {rf.lit(n)}' for i, n in names.items()) + ' END'
    return ['File', 'Line in the file', *(n for n, _ in shown), 'Counted amount', 'Observation'], [file, 'line', *(x for _, x in shown), _counts(sums), 'note'], f'FROM {sc.source(table)} WHERE {where}', ' ORDER BY f,line', args


def detail(desk, q):
    """A page of what is behind a comparison: the matched keys, or the source lines of a side."""
    r, sc, folder = _review(desk, q.get('review'))
    try:
        i, page, size = int(q.get('check', 0)), max(0, min(10**7, int(q.get('page', 0)))), max(1, min(100, int(q.get('size', 25))))
        keys = json.loads(q['keys']) if q.get('keys') else None
        d = r['checks'][i] if i >= 0 else None
    except (ValueError, TypeError, IndexError):
        d = None
    if d is None or keys is not None and not isinstance(keys, list):
        raise ValueError('Choose the comparison again.')
    c = Comparison(d, sc.columns, sc.words)
    if c.problems or any(t not in sc.info['columns'] for t in c.tables):
        raise ValueError(r['results'][i]['result'])
    choice = views(sc, c, r['results'][i]['by'])
    view = q.get('view') or choice[0][0]
    with closing(datastore.duck()) as db:
        for m in rf.MACROS:
            db.execute(m)
        if view == 'by' and r['results'][i]['by']:
            by = r['results'][i]['by']
            n = by['keys']
            heads = by['heads']
            cells = [*(f'k{j}' for j in range(n)), *(f'CAST({x} AS VARCHAR)' for x in ('a', 'b', 'd', *(('a2', 'b2', 'd2') if by['second'] else ()))), 'n', 'm', 's']
            rest, order, args = f"FROM read_parquet({linefiles.lit(folder / f'by-{i}.parquet')})" + (f" WHERE s<>'{TIED}'" if q.get('issues') else ''), '', []
        else:
            heads, cells, rest, order, args = _lines(sc, c, view, keys)
        total = db.execute('SELECT count(*) ' + rest, args).fetchone()[0]
        page = min(page, max(0, (total - 1) // size))
        rows = db.execute(f"SELECT {','.join(cells)} {rest}{order} LIMIT {size} OFFSET {page * size}", args).fetchall()
    return dict(headers=heads, rows=[list(x) for x in rows], total=total, page=page, view=view, views=choice, keys=c.keys and len(c.keys['left'].cells) or 0)


def export(desk, ident, dest):
    """The review as a workbook: the results with their formulas, what was matched, and every line of the files with the amount it counts with
    in each comparison."""
    r, sc, folder = _review(desk, ident)
    facts = [('Subnominal', r['sub']), ('Month', r['period']), ('Basis', BASIS), *((f'{role} lines', SCOPE[t]) for role, t in ROLES.items() if t in sc.info['columns'])]
    checks = [Comparison(d, sc.columns, sc.words) for d in r['checks']]
    ready = [c for c, x in zip(checks, r['results']) if not c.problems and x['state'] != 'wait' or x['lines'][0] is not None]
    with report_style.Book(dest, 'Input File Review', facts) as b, closing(datastore.duck()) as db:
        for m in rf.MACROS:
            db.execute(m)
        money = lambda row: [None if v is None else Decimal(v) for v in row]
        b.sheet('Comparisons', (*SUMMARY, 'Tolerance', 'Left formula', 'Right formula', 'Matched by, left', 'Matched by, right', 'Note'),
                ([x['name'], x['left'], money(x['amounts'])[0], x['right'], *money(x['amounts'])[1:], *x['lines'], x['result'], Decimal(d.get('tolerance') or 0), *(str(d.get(k) or '') for k in ('left', 'right', 'by_left', 'by_right', 'note'))]
                 for d, x in zip(r['checks'], r['results'])), (2, 4, 5), widths={0: 30, 1: 34, 3: 34, 8: 30, 10: 60, 11: 60, 12: 30, 13: 30, 14: 40})
        b.sheet('Files', FILES, r['files'], listed=False)
        taken = {'Comparisons', 'Files'}
        for i, x in enumerate(r['results']):
            if x['by']:
                by, cells = x['by'], [f'k{j}' for j in range(x['by']['keys'])]
                amounts = ('a', 'b', 'd', *(('a2', 'b2', 'd2') if by['second'] else ()))
                n = by['keys']
                b.sheet(_title(x['name'], taken), by['heads'], lambda s, i=i, cells=cells, amounts=amounts, n=n: s.rows(db.cursor(), [*cells, *(f'CAST({a} AS VARCHAR)' for a in amounts), 'n', 'm', 's'],
                        f"FROM read_parquet({linefiles.lit(folder / f'by-{i}.parquet')})", whole=[n + len(amounts), n + len(amounts) + 1]), range(n, n + len(amounts)))
        names = {f['id']: f['name'] for f in sc.info['files']}
        for role, table in ROLES.items():
            if table not in sc.info['columns']:
                continue
            file = 'CASE f ' + ' '.join(f'WHEN {i} THEN {rf.lit(n)}' for i, n in names.items()) + ' END'
            heads, cells = ['File', 'Line in the file'], [file, 'line']
            for n, sql in dict(x for c in checks if not c.problems for x in _shown(sc, c, table)).items():
                heads.append(n)
                cells.append(sql)
            first = len(heads)
            for c in ready:
                for side in ('left', 'right'):
                    if sums := c.main(side, table):
                        heads.append(f"{c.d['name']}, {side}")
                        cells.append(f"CASE WHEN twice THEN NULL WHEN {_any([s.lines() for s in sums])} THEN {_counts(sums)} END")
            heads.append('Observation')
            cells.append("CASE WHEN twice THEN 'Also in another of the ticked files, not counted here' ELSE note END")
            amounts = [j for j, h in enumerate(heads) if first <= j < len(heads) - 1 or h in ('Entered Value', 'Accounted Value', 'Amount', 'Amount in Default Currency', 'Billed Amount', 'EXCAMT', 'Signed AED', 'Signed amount')]
            b.sheet(_title(role + ' lines', taken), heads, lambda s, cells=cells, table=table: s.rows(db.cursor(), cells, f'FROM {sc.source(table)} ORDER BY f,line', whole=[1]), amounts)
    return Path(dest).name


def _title(name, taken):
    """A name for a sheet that is not taken."""
    base = re.sub(r"[\[\]:*?/\\']", ' ', name).strip()[:28] or 'Sheet'
    out, n = base, 1
    while out.casefold() in {t.casefold() for t in taken}:
        n += 1
        out = f'{base[:25]} {n}'
    taken.add(out)
    return out


# ---- the comparisons of a workspace ------------------------------------------------------------------

def prepare(c):
    """key: that of CHECKS, or U and a number. definition: its fields as JSON. active=0: hidden. review_audit: what was changed."""
    c.execute('CREATE TABLE IF NOT EXISTS review_check(key TEXT PRIMARY KEY,definition TEXT NOT NULL,active INTEGER NOT NULL,place INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT NOT NULL) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS review_audit(id INTEGER PRIMARY KEY,key TEXT NOT NULL,name TEXT NOT NULL,what TEXT NOT NULL,before TEXT NOT NULL,after TEXT NOT NULL,actor TEXT NOT NULL,at TEXT NOT NULL)')


def _own(d):
    return {k: str(d.get(k) or '') for k in FIELDS}


def checks(home, every=False):
    """The comparisons of the workspace in their order. every: also the hidden ones."""
    with closing(e.db(home)) as c:
        rows = {r['key']: r for r in linefiles.rows_of(c, 'SELECT * FROM review_check', ())}
    out = []
    for n, d in enumerate(CHECKS):
        r = rows.pop(d['key'], None)
        own = _own(json.loads(r['definition'])) if r else _own(d)
        out.append(dict(own, key=d['key'], active=bool(r['active']) if r else True, place=r['place'] if r else 10 * (n + 1), app=True, changed=own != _own(d), actor=r['actor'] if r else '', at=r['at'] if r else ''))
    out += [dict(_own(json.loads(r['definition'])), key=k, active=bool(r['active']), place=r['place'], app=False, changed=False, actor=r['actor'], at=r['at']) for k, r in rows.items()]
    return sorted((x for x in out if every or x['active']), key=lambda x: (x['place'], x['key']))


_known = {}


def known_columns(home, desk=None):
    """The columns a formula can name when it is typed: those every file has, the usual ones, those of the newest file of each kind, and those
    of the files that were looked at last. It is asked while somebody types, so the answer is kept."""
    with closing(e.db(home)) as c:
        newest = {r[0]: r[1] for r in c.execute('SELECT role,sha FROM files WHERE kind<>? ORDER BY id', (ccd_diff.KIND,))}
    last = max(desk.folder.glob('scope-*/info.json'), default=None, key=lambda p: p.stat().st_mtime) if desk else None
    asked = (str(home), tuple(sorted(newest.items())), str(last))
    if asked not in _known:
        _known.clear()
        _known[asked] = _columns(home, newest, json.loads(last.read_text(encoding='utf-8'))['columns'] if last else {})
    return _known[asked]


def _columns(home, newest, seen):
    out = {}
    for role, table in ROLES.items():
        names = [*sorted(e.SPECS[role][1])] if role in e.SPECS else []
        names += [n for n in USUAL[table] if n not in names]
        path = datastore.stored(home, 'objects', newest[role]) if role in newest else None
        names += [n for n, _, number in seen.get(table, ()) if not number and n not in names and n not in {m[0] for m in MORE[table]}]
        if path and path.is_file() and (role in e.SPECS or path.stat().st_size < 4 << 20):
            try:
                heads = _heads(path, role)
                names = heads + [n for n in names if n not in heads]
            except (ValueError, OSError):
                pass  # the usual ones will do
        out[table] = {**{n: (f'h{i}', False) for i, n in enumerate(names)}, **{n: (f'm{i}', number) for i, (n, number, _) in enumerate(MORE[table])}}
    return rf.Columns(out)


def _heads(path, role):
    if role in e.SPECS:
        rows = e.rows(path, role)
        first = next(rows, None)
        rows.close()
        return [*first[1]] if first else []
    from openpyxl import load_workbook
    with datastore.read_original(path) as stream:
        book = load_workbook(stream, read_only=True)
        try:
            ws, top, places = headings.sheet(book, generation.AUX[role], prefer=('Select slpmoptrn',))
            own = {i: h for h, i in places.items()}
            return [h for h in dict.fromkeys(own.get(i, str(x or '').strip()) for i, x in enumerate(next(ws.iter_rows(min_row=top, max_row=top, values_only=True), ()))) if h]
        finally:
            book.close()


def setup(home, desk=None):
    """What the screen needs to show and change the comparisons."""
    columns = known_columns(home, desk)
    return dict(checks=checks(home, True), items=[dict(key=k, table=t, name=n, formula=f) for k, t, n, f in ITEMS], functions=rf.FUNCTIONS, constants=list(rf.CONSTANTS.items()),
                files=[dict(role=role, table=t, name=rf.TABLES[t], scope=SCOPE[t], more=[[n, text] for n, _, text in MORE[t]], columns=[n for n in columns.names[t] if n not in {m[0] for m in MORE[t]}]) for role, t in ROLES.items()], headers=SUMMARY)


def values(home, desk, q):
    """What the columns of the ticked files hold, for choosing a condition: {file: {column: [most frequent values]}}, of those with few.
    Nothing before these files were compared: reading them can take a while, and somebody is typing."""
    sc, out = scope(home, desk, q, make=False), {}
    if sc is None:
        return dict(values={}, columns={})
    with closing(datastore.duck()) as db:
        for t, cols in sc.info['columns'].items():
            out[t] = {}
            for n, x, number in cols:
                if not number:
                    found = db.execute(f"SELECT {x},count(*) FROM {sc.source(t)} WHERE coalesce({x},'')<>'' GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 41").fetchall()
                    if 0 < len(found) <= 40:
                        out[t][n] = [v for v, _ in found[:20]]
    return dict(values=out, columns={t: [n for n, _, _ in cols] for t, cols in sc.info['columns'].items()})


def _definition(q):
    """A comparison from the screen, tidied; its texts are checked, not its formulas."""
    d = {k: str(q.get(k) or '').strip() for k in FIELDS}
    d['name'] = ' '.join(d['name'].split())
    if not 1 <= len(d['name']) <= 80:
        raise ValueError('Give the comparison a name of 1 to 80 characters.')
    if len(d['note']) > 500:
        raise ValueError('The note can have 500 characters at most.')
    for k in FORMULAS:
        d[k] = '' if d[k] == '=' else d[k]
        if d[k] and not d[k].startswith('=') and not k.startswith('by_'):
            d[k] = '=' + d[k]
    if d['tolerance'] and not re.fullmatch('[0-9]{1,7}([.][0-9]{1,2})?|[.][0-9]{1,2}', d['tolerance'].replace(',', '')):
        raise ValueError('Enter the tolerance as an amount from 0 to 1,000,000 with at most 2 decimals, for example 0.50.')
    tolerance = Decimal(d['tolerance'].replace(',', '') or 0).quantize(Decimal('0.01'))
    if tolerance > 1000000:
        raise ValueError('Enter a tolerance from 0 to 1,000,000.')
    d['tolerance'] = str(tolerance) if tolerance else ''
    return d


def typed(q):
    """A comparison as it is typed, to try it without saving it."""
    return dict(_definition(dict(q, name=str(q.get('name') or '').strip() or 'New comparison')), key='')


def problems(home, q, desk=None):
    """[(formula, what is wrong, at which character)] of a comparison as it is typed."""
    d = dict({k: str(q.get(k) or '') for k in FIELDS}, tolerance='', key='')
    return Comparison(d, known_columns(home, desk), dict(SUB='M164', ACCOUNT='17029-164', PERIOD='2026-09')).problems


def _note(c, key, name, what, before, after, actor):
    c.execute('INSERT INTO review_audit(key,name,what,before,after,actor,at) VALUES(?,?,?,?,?,?,?)', (key, name, what, before, after, actor, datetime.now().strftime('%Y-%m-%d %H:%M')))


def _put(c, key, d, active, place, actor):
    c.execute('INSERT INTO review_check VALUES(?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET definition=excluded.definition,active=excluded.active,place=excluded.place,actor=excluded.actor,at=excluded.at',
              (key, json.dumps(d, ensure_ascii=False), int(active), place, actor, datetime.now().strftime('%Y-%m-%d %H:%M')))


def save(home, q, actor):
    """Add a comparison, or change one (key)."""
    d = _definition(q)
    wrong = problems(home, d)
    if wrong:
        raise ValueError(f'{LABELS[wrong[0][0]]}: {wrong[0][1]}')
    with closing(e.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        prepare(c)
        have = {x['key']: x for x in _all(c)}
        key = str(q.get('key') or '')
        if key and key not in have:
            raise ValueError('This comparison was removed meanwhile. Save it as a new one.')
        if any(x['name'].casefold() == d['name'].casefold() and k != key for k, x in have.items() if x['active']):
            raise ValueError('Another comparison has this name.')
        if not key:
            if len(have) >= MOST:
                raise ValueError(f'At most {MOST} comparisons can be kept.')
            key = 'U' + str(1 + max((int(k[1:]) for k in [*have, *(r[0] for r in c.execute('SELECT key FROM review_audit'))] if re.fullmatch('U[0-9]+', k)), default=0))
            _note(c, key, d['name'], 'Added', '', json.dumps(d, ensure_ascii=False), actor)
            _put(c, key, d, True, 10 + max(x['place'] for x in have.values()), actor)
        else:
            _note(c, key, d['name'], 'Changed', json.dumps(_own(have[key]), ensure_ascii=False), json.dumps(d, ensure_ascii=False), actor)
            _put(c, key, d, True, have[key]['place'], actor)
    return dict(key=key)


def _all(c):
    rows = {r['key']: r for r in c.execute('SELECT * FROM review_check')}
    out = [dict(_own(json.loads(rows[d['key']]['definition']) if d['key'] in rows else d), key=d['key'], active=bool(rows[d['key']]['active']) if d['key'] in rows else True, place=rows[d['key']]['place'] if d['key'] in rows else 10 * (n + 1)) for n, d in enumerate(CHECKS)]
    return out + [dict(_own(json.loads(r['definition'])), key=k, active=bool(r['active']), place=r['place']) for k, r in rows.items() if k not in {d['key'] for d in CHECKS}]


def change(home, key, what, actor):
    """what: remove a comparison (one of the app is only hidden), show a hidden one again, restore one of the app as it came, or move it up
    or down."""
    with closing(e.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        prepare(c)
        have = sorted(_all(c), key=lambda x: (x['place'], x['key']))
        x = next((x for x in have if x['key'] == key), None)
        app = next((d for d in CHECKS if d['key'] == key), None)
        if x is None or what not in ('remove', 'show', 'restore', 'up', 'down') or what in ('show', 'restore') and not app:
            raise ValueError('This comparison was not found. Open the screen again.')
        own = _own(x)
        if what in ('up', 'down'):
            shown = [y for y in have if y['active']]
            i = next((i for i, y in enumerate(shown) if y['key'] == key), -1)
            j = i + (1 if what == 'down' else -1)
            if i < 0 or not 0 <= j < len(shown):
                return dict(key=key)
            shown[i], shown[j] = shown[j], shown[i]
            for n, y in enumerate([*shown, *(y for y in have if not y['active'])], 1):
                if y['place'] != 10 * n:
                    _put(c, y['key'], _own(y), y['active'], 10 * n, actor)
        elif what == 'remove' and not app:
            c.execute('DELETE FROM review_check WHERE key=?', (key,))
            _note(c, key, x['name'], 'Removed', json.dumps(own, ensure_ascii=False), '', actor)
        elif what == 'restore':
            _put(c, key, _own(app), True, x['place'], actor)
            _note(c, key, app['name'], 'Restored', json.dumps(own, ensure_ascii=False), json.dumps(_own(app), ensure_ascii=False), actor)
        else:
            _put(c, key, own, what == 'show', x['place'], actor)
            _note(c, key, x['name'], 'Shown again' if what == 'show' else 'Hidden', '', '', actor)
    return dict(key=key)


def history(home, limit=100):
    """What was changed on the comparisons, the latest first."""
    with closing(e.db(home)) as c:
        rows = linefiles.rows_of(c, 'SELECT * FROM review_audit ORDER BY id DESC LIMIT ?', (limit,))

    def told(r):
        before, after = (json.loads(r[k]) if r[k] else {} for k in ('before', 'after'))
        if not before or not after:
            return '; '.join(f'{LABELS[k]}: {v}' for k, v in (after or before).items() if v and k in ('left', 'right'))
        return '; '.join(f"{LABELS.get(k, k.capitalize())}: {before.get(k) or '(empty)'} → {after.get(k) or '(empty)'}" for k in FIELDS if before.get(k, '') != after.get(k, '')) or 'No difference'
    return dict(headers=('Changed', 'Comparison', 'What', 'By', 'Difference'), rows=[[r['at'], r['name'], r['what'], r['actor'], told(r)] for r in rows])
