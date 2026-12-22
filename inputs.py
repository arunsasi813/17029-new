"""Input lines in Parquet, read through DuckDB (phase 2 of the multi-user architecture plan).

Each official OF, SLP and CCD original is converted once into a Parquet file of its lines,
named by the original's SHA-256, in the workspace's inputs folder:

    inputs/of_lines/<sha>.json + <sha>-v1-o.parquet   every column, as text, with filter keys
    inputs/slp_lines/...                                every column, as text, with filter keys
    inputs/ccd_lines/...                                the generation index (one row per CCD line)

Generation then reads only the lines a scope needs instead of re-reading whole files.
The converter rules keep the generated output identical to the SQLite version:
  - rows come from the same parser (engine.rows) and amounts stay as the exact source text;
  - every file is read back after writing and checked, row by row, against the parse;
  - a file that cannot be converted or checked is read from its original as before;
  - a CCD file the SQLite index (gen_ccd) already holds is copied from that index, so the
    lines generation matches are exactly the lines it matched before;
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
from collections import defaultdict
from pathlib import Path

import datastore
import engine as e

VERSION = 1
SETTING = 'PROJECT17029_INPUTS'
FOLDERS = {'OF': 'of_lines', 'SLP': 'slp_lines', 'CCD': 'ccd_lines'}
KEYS = {
    'OF': ('k_month', 'k_sub', 'k_owner'),
    'SLP': ('k_take',),
    'CCD': ('inv', 'ccy', 'doc', 'charge', 'billed', 'tag', 'charge_ccy', 'identity'),
}
ORDER = {'OF': 'k_month, k_sub, line', 'SLP': 'k_take, line', 'CCD': 'inv, ccy, line'}
LIGHT = ('Nominal', 'Financial Period', 'Invoice Number', 'Currency', 'Sub Nominal')
PGE = ('PGE Invoice', 'PGE Exchange Rate JV')
CCD_IDENTITY = ('Carrier Numeric Code', 'Document Number', 'Payment Reference Number',
                'Order Number (Acquirer Name/Credit Card Company/Order No)', 'Payment Method',
                'Transaction Date', 'Acquirer Account')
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
    from generation import month
    for n, r in e.rows(path, 'OF'):
        k_month = month(r['Financial Period']) if r['Nominal'] == '17029' else None
        if k_month is None:
            yield n, (None, None, None), tuple(r.values()), r
            continue
        inv = r.get('Invoice Number', '').upper()
        yield n, (k_month, r['Sub Nominal'].upper(), inv if re.fullmatch(r'\d+R', inv) else None), tuple(r.values()), r


def _slp_records(path):
    for n, r in e.rows(path, 'SLP'):
        take = r['Account Code'] if r['JV Source'] not in PGE else None
        yield n, (take,), tuple(r.values()), r


def _ccd_records(path):
    """The generation index, built exactly as generation.prepare_ccd builds gen_ccd."""
    for n, r in e.rows(path, 'CCD'):
        try:
            tag = r['Sale/Refund'].title(); sign = -1 if tag == 'Sale' else 1
            if any(k not in r for k in (*CCD_IDENTITY, 'Charge Amount', 'Charge Currency')):
                raise ValueError('Native CCD4009 transaction identity and charge columns required.')
            identity = json.dumps([r[k] for k in CCD_IDENTITY], ensure_ascii=False, separators=(',', ':'))
            row = (e.ccd_ref(r['Invoice/Credit Note']), r['Billing Currency'].upper(), r['Document Number'],
                   str(sign * e.money(r['Charge Amount'])), str(sign * e.money(r['Billed Amount'])), tag, r['Charge Currency'], identity)
        except ValueError as err:
            raise RowError(n, str(err)) from err
        yield n, row, (), None


class Lines:
    """Parquet line files of one workspace, used for one generation batch. Not shared between threads."""

    def __init__(self, home, store=None):
        self.home = Path(home)
        self.store = Path(store) if store else datastore.lines_folder(home)
        self._db = None
        self._ccd = {}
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

    def slp_rows(self, path, sub):
        m = self._lines('SLP', path, _slp_records)
        if m is None:
            return None
        return self._rows(m, 'SLP', 'k_take=?', ['17029-' + sub[1:]])

    def prepare_ccd(self, c, home, files, archive):
        """Same contract as generation.prepare_ccd: raises the message the SQLite index would give."""
        old = set()
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='gen_ccd_done'").fetchone():
            old = {r[0] for r in c.execute('SELECT file FROM gen_ccd_done')}
        c.execute('CREATE TABLE IF NOT EXISTS ccd_lines_done(file INTEGER PRIMARY KEY, sha TEXT NOT NULL)')
        done = {r[0] for r in c.execute('SELECT file FROM ccd_lines_done')}
        for f in files:
            fresh = f['id'] not in old and f['id'] not in done
            if fresh:
                archive(c, home, f)
            m = self._manifest('CCD', f['sha'])
            saved = f['id'] in old
            if m is None or (saved and m['source'] != 'saved index'):
                m = self._build_ccd(c, home, f, saved)
            else:
                self.events.append(('CCD', f['sha'], 'reused', m['source']))
            if m['error']:
                err = m['error']
                raise ValueError(err['message'] if err['line'] is None else f"{f['name']} line {err['line']}: {err['message']}")
            if fresh:
                c.execute('INSERT OR IGNORE INTO ccd_lines_done VALUES(?,?)', (f['id'], f['sha']))
            self._ccd[f['id']] = m

    def _build_ccd(self, c, home, f, saved):
        sha = f['sha']
        if saved:
            def records():
                for r in c.execute('SELECT line,inv,ccy,doc,charge,billed,tag,charge_ccy,identity FROM gen_ccd WHERE file=? ORDER BY line', (f['id'],)):
                    yield r[0], tuple(r[1:]), (), None
            return self._write('CCD', sha, 'saved index', records())
        path = datastore.area(home, 'objects') / sha
        if not path.is_file():
            raise ValueError(f"Archived original missing: {f['name']}")
        try:
            return self._write('CCD', sha, 'original', _ccd_records(path))
        except RowError as err:
            if err.line is None and str(err) == 'read-back check failed':
                raise ValueError(f"{f['name']}: Parquet read-back check failed") from err
            return self._save('CCD', sha, dict(source='original', parquet=None, fallback=None, error=dict(line=err.line, message=str(err))))
        except ValueError as err:  # the parser itself: same message as the SQLite index
            return self._save('CCD', sha, dict(source='original', parquet=None, fallback=None, error=dict(line=None, message=str(err))))

    def ccd_finder(self, files, pairs):
        """Load the CCD lines of every target invoice at once; returns find(inv, ccy, file) like gen_ccd."""
        invs = [p[0] for p in pairs]; ccys = [p[1] for p in pairs]
        found = defaultdict(list)
        columns = ('line', *KEYS['CCD'])
        for f in files:
            m = self._ccd.get(f['id'])
            if m is None or not invs:
                continue
            cur = self.db().cursor()
            try:
                cur.execute(f"SELECT {', '.join('p.' + x for x in columns)} FROM read_parquet(?) p "
                            "SEMI JOIN (SELECT unnest(?::VARCHAR[]) AS inv, unnest(?::VARCHAR[]) AS ccy) w ON p.inv=w.inv AND p.ccy=w.ccy "
                            "ORDER BY p.inv, p.ccy, p.line", [str(self.store / FOLDERS['CCD'] / m['parquet']), invs, ccys])
                while batch := cur.fetchmany(CHUNK):
                    for row in batch:
                        r = dict(zip(columns, row)); r['file'] = f['id']
                        found[f['id'], r['inv'], r['ccy']].append(r)
            finally:
                cur.close()
        return lambda inv, ccy, f: found.get((f['id'], inv, ccy), [])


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
