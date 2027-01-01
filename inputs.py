"""Input lines in Parquet, read through DuckDB (phase 2 of the multi-user architecture plan).

Each OF and SLP original is converted once into a Parquet file of its lines,
named by the original's SHA-256, in the workspace's inputs folder:

    inputs/of_lines/<sha>.json + <sha>-v1-o.parquet   every column, as text, with filter keys
    inputs/slp_lines/...                                every column, as text, with filter keys

Generation then reads only the lines a scope needs instead of re-reading whole files. CCD lines are
not converted: both routes read them from the ccd table, which already holds them.
The converter rules keep the generated output identical to the SQLite version:
  - rows come from the same parser (engine.rows) and amounts stay as the exact source text;
  - every file is read back after writing and checked, row by row, against the parse;
  - a file that cannot be converted or checked is read from its original as before;
  - the filter keys only narrow what is read: generation still applies its own checks to every
    line it receives, so a key may let extra lines through but must never hold back a line
    generation would use (test_inputs.py checks both).

The SQLite route stays the default until the comparison (compare.py) passes on real data.
Set PROJECT17029_INPUTS=parquet, or start the app with --inputs parquet, to use this one.
"""
import csv
import hashlib
import json
import os
import re
import tempfile
import time
from contextlib import closing
from pathlib import Path

import datastore
import engine as e

VERSION = 2  # 2: an invoice number written with a slash names its owner too
SETTING = 'PROJECT17029_INPUTS'
FOLDERS = {'OF': 'of_lines', 'SLP': 'slp_lines'}
KEYS = {
    'OF': ('k_month', 'k_sub', 'k_owner'),
    'SLP': ('k_take',),
}
ORDER = {'OF': 'k_month, k_sub, line', 'SLP': 'k_take, line'}
LIGHT = ('Nominal', 'Financial Period', 'Invoice Number', 'Currency', 'Sub Nominal')
PGE = ('PGE Invoice', 'PGE Exchange Rate JV')
# Errors that depend only on a file's bytes, so a fallback decision can be remembered.
SETTLED = (ValueError, KeyError, IndexError, TypeError, AttributeError)
CHUNK = 5000


def mode():
    return 'parquet' if os.environ.get(SETTING, '').strip().lower() == 'parquet' else 'sqlite'


def set_mode(value):
    value = value.strip().lower()
    if value not in ('sqlite', 'parquet'):
        raise ValueError('Choose sqlite or parquet for input lines.')
    os.environ[SETTING] = value


def enabled():
    return mode() == 'parquet'


class RowError(ValueError):
    def __init__(self, line, message):
        super().__init__(message)
        self.line = line


def _canon(row):
    return (json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')


def _lit(text):
    return "'" + text.replace("'", "''") + "'"


def _sha(path):
    name = Path(path).name
    return name if re.fullmatch(r'[0-9a-f]{64}', name) else None


def _write_json(path, data):
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix='.tmp-', suffix='.json')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _of_records(path):
    from generation import invoice_key, month
    for n, r in e.rows(path, 'OF'):
        k_month = month(r['Financial Period']) if r['Nominal'] == '17029' else None
        if k_month is None:
            yield n, (None, None, None), tuple(r.values()), r
            continue
        inv = invoice_key(r.get('Invoice Number', ''))
        yield n, (k_month, r['Sub Nominal'].upper(), inv if re.fullmatch(r'\d+R', inv) else None), tuple(r.values()), r


def _slp_records(path):
    for n, r in e.rows(path, 'SLP'):
        take = r['Account Code'] if r['JV Source'] not in PGE else None
        yield n, (take,), tuple(r.values()), r


def forget(home, role, sha):
    """Remove this PC's converted copy of a source file that is deleted."""
    if role in FOLDERS:
        for p in (datastore.lines_folder(home) / FOLDERS[role]).glob(f'{sha}*'):
            p.unlink(missing_ok=True)


def tidy(home):
    """Remove the converted copies of source files that another PC deleted. Returns how many."""
    with closing(e.db(home)) as c:
        have, count = {r[0] for r in c.execute('SELECT sha FROM files')}, 0
    for folder in {datastore.lines_folder(home) / x for x in FOLDERS.values()}:
        for p in folder.glob('*') if folder.is_dir() else ():
            if re.fullmatch('[0-9a-f]{64}', p.name[:64]) and p.name[:64] not in have and p.stat().st_mtime < time.time() - 86400:
                p.unlink(missing_ok=True)
                count += 1
    return count


class Lines:
    """Parquet line files of one workspace, used for one generation batch. Not shared between threads."""

    def __init__(self, home, store=None):
        self.home = Path(home)
        self.store = Path(store) if store else datastore.lines_folder(home)
        self._db = None
        self.events = []  # (role, file, what, detail) for the comparison report

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None

    def db(self):
        if self._db is None:
            self._db = datastore.duck(self.store / 'tmp')
        return self._db

    # ---- manifests and conversion -------------------------------------------------------------

    def _folder(self, role):
        folder = self.store / FOLDERS[role]
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _manifest(self, role, sha):
        path = self._folder(role) / f'{sha}.json'
        try:
            m = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if m.get('version') != VERSION or m.get('role') != role or m.get('sha') != sha:
            return None
        if m.get('parquet'):
            target = path.parent / m['parquet']
            try:
                if target.stat().st_size != m['bytes']:
                    return None
            except OSError:
                return None
        return m

    def _save(self, role, sha, m):
        m = dict(version=VERSION, role=role, sha=sha, **m)
        _write_json(self._folder(role) / f'{sha}.json', m)
        return m

    def _write(self, role, sha, source, records):
        """Write records (line, keys, values, _) to Parquet, read it back and compare. Returns the manifest."""
        started = time.monotonic()
        folder = self._folder(role)
        temp = self.store / 'tmp'; temp.mkdir(parents=True, exist_ok=True)
        fd, text = tempfile.mkstemp(dir=temp, suffix='.csv')
        part = folder / f'{sha}-v{VERSION}-{source[0]}.parquet'
        staged = folder / f'.tmp-{os.getpid()}-{part.name}'
        header = None; digest = hashlib.sha256(); count = 0
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
                w = csv.writer(f, quoting=csv.QUOTE_NOTNULL, lineterminator='\n')
                for n, keys, values, r in records:
                    if header is None:
                        header = list(r) if r is not None else []
                    row = [n, *keys, *values]
                    w.writerow(row); digest.update(_canon(row)); count += 1
            header = header or []
            names = ['line', *KEYS[role], *[f'c{i}' for i in range(len(header))]]
            columns = '{' + ', '.join(f"{_lit(c)}: {_lit('BIGINT' if c == 'line' else 'VARCHAR')}" for c in names) + '}'
            reader = (f"read_csv({_lit(text)}, header=false, delim=',', quote='\"', escape='\"', columns={columns}, "
                      f"auto_detect=false, strict_mode=true, new_line='\\n', allow_quoted_nulls=false)")
            db = self.db()
            db.execute(f"COPY (SELECT * FROM {reader} ORDER BY {ORDER[role]}) TO {_lit(str(staged))} "
                       f"(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 50000)")
            check = hashlib.sha256(); seen = 0
            cur = db.cursor()
            cur.execute(f"SELECT {', '.join(names)} FROM read_parquet(?) ORDER BY line", [str(staged)])
            while batch := cur.fetchmany(CHUNK):
                for row in batch:
                    check.update(_canon(list(row))); seen += 1
            cur.close()
            if seen != count or check.hexdigest() != digest.hexdigest():
                raise RowError(None, 'read-back check failed')
            try:
                os.replace(staged, part)
                for old in folder.glob(f'{sha}-v*.parquet'):  # of an earlier version of the app
                    if not old.name.startswith(f'{sha}-v{VERSION}-'):
                        old.unlink(missing_ok=True)
            except OSError:
                if not part.is_file():
                    raise
        finally:
            Path(text).unlink(missing_ok=True)
            staged.unlink(missing_ok=True)
        m = self._save(role, sha, dict(source=source, header=header, rows=count, digest=digest.hexdigest(),
                                       parquet=part.name, bytes=part.stat().st_size, error=None, fallback=None))
        self.events.append((role, sha, 'converted', f'{count:,} lines from {source} in {time.monotonic() - started:.1f} s'))
        return m

    def _lines(self, role, path, records):
        """Manifest of an OF or SLP original, converting it if needed; None means read the original."""
        sha = _sha(path)
        if sha is None:
            return None
        m = self._manifest(role, sha)
        if m is None:
            try:
                m = self._write(role, sha, 'original', records(path))
            except SETTLED as err:
                reason = str(err) or type(err).__name__
                m = self._save(role, sha, dict(source='original', parquet=None, error=None, fallback=reason[:300]))
                self.events.append((role, sha, 'read from original', reason[:300]))
            except Exception as err:  # disk, engine: try again next time
                self.events.append((role, sha, 'read from original', f'{type(err).__name__}: {err}'[:300]))
                return None
        else:
            self.events.append((role, sha, 'reused' if m['parquet'] else 'read from original', m.get('fallback') or ''))
        return m if m.get('parquet') else None

    def _rows(self, m, role, where, params, names=None):
        header = m['header']
        wanted = list(range(len(header))) if names is None else [header.index(h) for h in names if h in header]
        keys = [header[i] for i in wanted]
        select = ', '.join(['line'] + [f'c{i}' for i in wanted])
        cur = self.db().cursor()
        try:
            cur.execute(f"SELECT {select} FROM read_parquet(?) WHERE {where} ORDER BY line",
                        [str(self.store / FOLDERS[role] / m['parquet']), *params])
            while batch := cur.fetchmany(CHUNK):
                for row in batch:
                    yield row[0], dict(zip(keys, row[1:]))
        finally:
            cur.close()

    # ---- what generation calls -----------------------------------------------------------------

    def of_rows(self, path, period, sub):
        """OF lines generation would not skip at once: other subnominals' invoice owners, then this scope.

        Rows of other subnominals only feed the invoice-owner check, so they carry its five columns.
        Returns None when the original must be read instead.
        """
        m = self._lines('OF', path, _of_records)
        if m is None:
            return None

        def rows():
            yield from self._rows(m, 'OF', 'k_month=? AND k_sub<>? AND k_owner IS NOT NULL', [period, sub], LIGHT)
            yield from self._rows(m, 'OF', 'k_month=? AND k_sub=?', [period, sub])
        return rows()

    def of_codes(self, path, codes):
        """The Spreadsheet postings of an OF file with one of these reconciliation codes (the last ten signs of a ticket), or None when the original must be read."""
        m = self._lines('OF', path, _of_records)
        if m is None:
            return None
        at = m['header'].index
        code = f"upper(trim(c{at('Reconciliation Code')}))"
        return self._rows(m, 'OF', f"lower(trim(c{at('Batch Source')}))='spreadsheet' AND (CASE WHEN length({code})>=13 THEN right({code},10) ELSE {code} END) IN (SELECT unnest(?))", [sorted(codes)],
                          ('Nominal', 'Sub Nominal', 'Financial Period', 'Accounted Value', 'Reconciliation Code', 'Batch Source', 'Document Number'))

    def slp_rows(self, path, sub):
        m = self._lines('SLP', path, _slp_records)
        if m is None:
            return None
        return self._rows(m, 'SLP', 'k_take=?', ['17029-' + sub[1:]])

    def slp_invoices(self, path, sub):
        """The SLP lines slp_rows() leaves out because the Exchange IT file has their documents."""
        m = self._lines('SLP', path, _slp_records)
        if m is None:
            return None
        at = m['header'].index
        return self._rows(m, 'SLP', f"k_take IS NULL AND c{at('Account Code')}=? AND c{at('JV Source')}=?", ['17029-' + sub[1:], PGE[0]])


def open_lines(home):
    """The Parquet route for a generation batch, or None for the SQLite route."""
    return Lines(home) if enabled() else None


def self_check(folder):
    """Convert a two-line OF file and read it back; proves the bundled DuckDB works. Returns the rows read."""
    import hashlib as _h
    sep, required = e.SPECS['OF']
    cols = sorted(required | {'Invoice Number'})
    rows = [dict.fromkeys(cols, '1') | {'Nominal': '17029', 'Sub Nominal': 'M164', 'Financial Period': '2026-10',
                                        'Invoice Number': '123R', 'Accounted Value': '1.25', 'Entered Value': '1.25'},
            dict.fromkeys(cols, '1') | {'Nominal': '17029', 'Sub Nominal': 'M692', 'Financial Period': '2026-10', 'Invoice Number': '456R'}]
    blob = '\n'.join([sep.join(cols)] + [sep.join(r[k] for k in cols) for r in rows]).encode()
    objects = Path(folder) / 'objects'; objects.mkdir(parents=True, exist_ok=True)
    path = objects / _h.sha256(blob).hexdigest(); path.write_bytes(blob)
    with Lines(folder) as lines:
        got = list(lines.of_rows(path, '2026-10', 'M164') or [])
    if [(n, r.get('Sub Nominal'), r.get('Invoice Number')) for n, r in got] != [(3, 'M692', '456R'), (2, 'M164', '123R')]:
        raise RuntimeError(f'Parquet input check failed: {got!r}')
    return got
