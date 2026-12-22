"""Phase 4 of the multi-user architecture plan: one workspace shared by several PCs.

A database file must never be opened in place on a network share: SQLite's write-ahead log does
not work across PCs, and its locks can fail on network file systems. So the shared folder only
holds files that are written once and never changed, and each PC works on its own private copy
of the databases (its replica) in its local application folder.

Shared folder
  17029-shared.json                          what this folder holds; written last when sharing starts
  coord/                                     write locks and presence (coord.py)
  objects/  exception-runs/  receivables-input/
                                             uploaded originals, generation runs, receivables files
  log/<dataset>/<shard>/<version>.chg.gz     change files 1, 2, 3, ... of each database
  snap/<dataset>/<version>.json + .sqlite    full copies a PC starts from (checkpoints)

How a save travels
  1. Triggers in the replica note every row a transaction adds, changes or deletes.
  2. Just before the transaction commits, the rows' final values are written to a new file in
     the shared folder, which is then renamed to the next version number. The rename refuses to
     replace an existing file (the file server decides, so two PCs can never both win), so when
     another PC published that number first, the save is rolled back (Conflict) and the
     operation runs again on the latest data. Nothing of a refused save is kept anywhere.
  3. Every PC applies the change files in number order, each in one transaction, with the app's
     own triggers set aside. All copies therefore pass through the same states, row for row and
     ID for ID; fingerprint() proves it in the tests.
  A save published but not yet committed locally (the PC stopped in between) is not lost: the
  PC applies its own change file at the next catch-up.

Tables that are caches each PC builds from the originals (LOCAL_TABLES) are not shared.
"""
import base64
import getpass
import gzip
import hashlib
import json
import os
import random
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import datastore

FORMAT = 1
APP = 'p17029-data-2'  # data rules of this app version: copies made by another version do not mix
MARKER = '17029-shared.json'
AREAS = datastore.AREAS
DATASETS = ('access', 'inputs', 'pool')
LOCAL_TABLES = frozenset({'gen_ccd', 'gen_ccd_done'})  # caches rebuilt from the originals on each PC
STATE, CHANGES, TRIGGER = '_replica_state', '_replica_change', '_rc_'
SHARD = 1000
CHECKPOINT_EVERY = 300   # versions between full copies, so a joining PC applies few change files
KEEP_SNAPSHOTS = 2
RETRY_FOR = 90.0         # seconds an operation keeps retrying after other PCs saved first
WAIT_FOR_SAVE = 30.0     # seconds a save waits while another PC's long job holds the 'save' lock
_ROW_BATCH = 2000


class Conflict(Exception):
    """Another PC published the next version first; nothing of this save was kept.

    Not a ValueError, so code that reports per-item errors does not swallow it.
    """


class Unshared(ValueError):
    """The shared folder or this PC's copy cannot be used."""


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


# ---- files in the shared folder ------------------------------------------------------
def _retry(fn, seconds=10.0):
    """Retry briefly while antivirus or backup holds a file (sharing violations)."""
    end = time.monotonic() + seconds
    pause = 0.05
    while True:
        try:
            return fn()
        except (FileExistsError, FileNotFoundError, IsADirectoryError, NotADirectoryError):
            raise
        except OSError as exc:
            transient = isinstance(exc, PermissionError) or getattr(exc, 'winerror', None) in (32, 33)
            if not transient or time.monotonic() >= end:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.5)


def publish_file(tmp, dst):
    """Give tmp the name dst only if dst does not exist yet, in one step (FileExistsError if it does).

    Windows refuses a rename onto an existing name, also on a network share where the file
    server decides; elsewhere a hard link does the same.
    """
    tmp, dst = Path(tmp), Path(dst)
    if os.name == 'nt':
        _retry(lambda: os.rename(tmp, dst))
    else:
        _retry(lambda: os.link(tmp, dst))
        tmp.unlink()


def _exists(path):
    try:
        _retry(lambda: os.stat(path))
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False


def _tmp_name(folder, suffix):
    return Path(folder) / f'.{uuid.uuid4().hex}.{suffix}.part'


def _copy(src, folder, suffix):
    """Copy src into folder under a temporary name; returns (temporary path, sha256)."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    tmp = _tmp_name(folder, suffix)
    h = hashlib.sha256()
    try:
        with open(src, 'rb') as a, open(tmp, 'wb') as b:
            for block in iter(lambda: a.read(4 * 1024 * 1024), b''):
                h.update(block)
                b.write(block)
            b.flush()
            os.fsync(b.fileno())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp, h.hexdigest()


def probe(root):
    """Check that root refuses to replace a file on rename, which sharing depends on."""
    folder = Path(root) / '.probe'
    folder.mkdir(parents=True, exist_ok=True)
    name = folder / f'{uuid.uuid4().hex}.test'
    first, second = _tmp_name(folder, 'a'), _tmp_name(folder, 'b')
    try:
        _retry(lambda: first.write_bytes(b'first'))
        _retry(lambda: second.write_bytes(b'second'))
        publish_file(first, name)
        try:
            publish_file(second, name)
        except FileExistsError:
            pass
        else:
            raise Unshared(f'{root} replaced an existing file on rename. Saves from two PCs could overwrite each '
                           'other there, so it cannot hold shared data. Use a normal Windows file share.')
        if _retry(name.read_bytes) != b'first':
            raise Unshared(f'{root} changed a file that was already written. It cannot hold shared data.')
    finally:
        for p in (first, second, name):
            try:
                _retry(lambda: p.unlink(missing_ok=True))
            except OSError:
                pass
        try:
            folder.rmdir()
        except OSError:
            pass


def marker(root):
    """The shared workspace described in root, or None when root holds none. OSError when unreachable."""
    try:
        raw = _retry(lambda: (Path(root) / MARKER).read_text(encoding='utf-8'))
    except (FileNotFoundError, NotADirectoryError):
        return None
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise Unshared(f'{Path(root) / MARKER} is damaged.') from exc
    if not isinstance(data, dict) or data.get('format') != FORMAT or not re.fullmatch(r'[0-9a-f]{32}', str(data.get('id', ''))):
        raise Unshared(f'{root} holds a shared workspace of another format. Use the same version of the app on every PC.')
    return data


# ---- tables, triggers and state of a replica ----------------------------------------
def _q(name):
    return '"' + name.replace('"', '""') + '"'


def _lit(text):
    return "'" + text.replace("'", "''") + "'"


def shared_table(name):
    return not (name.startswith('sqlite_') or name.startswith('_replica') or name in LOCAL_TABLES)


def _tables(c):
    return [name for (name,) in c.execute("SELECT name FROM main.sqlite_master WHERE type='table' ORDER BY name") if shared_table(name)]


def _meta(c, table):
    info = list(c.execute(f'PRAGMA main.table_info({_q(table)})'))
    cols = [r[1] for r in info]
    pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
    row = c.execute("SELECT sql FROM main.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    without = bool(row and re.search(r'\bWITHOUT\s+ROWID\s*$', row[0] or '', re.I))
    alias = None
    if not without and len(pk) == 1 and (next(r[2] for r in info if r[1] == pk[0]) or '').strip().upper() == 'INTEGER':
        alias = pk[0]
    return dict(cols=cols, pk=pk, without=without, alias=alias)


def _key(meta, side):
    if meta['without']:
        return 'json_array(' + ', '.join(f'{side}.{_q(k)}' for k in meta['pk']) + ')'
    return f'{side}.rowid'


def _install_triggers(c, table):
    meta = _meta(c, table)
    t, name = _q(table), table.replace('"', '')
    new, old = _key(meta, 'NEW'), _key(meta, 'OLD')
    note = f'INSERT INTO {CHANGES}(tbl, k) VALUES({_lit(table)}, '
    c.execute(f'CREATE TRIGGER IF NOT EXISTS main.{_q(TRIGGER + "i_" + name)} AFTER INSERT ON {t} BEGIN {note}{new}); END')
    c.execute(f'CREATE TRIGGER IF NOT EXISTS main.{_q(TRIGGER + "u_" + name)} AFTER UPDATE ON {t} BEGIN {note}{old}); {note}{new}); END')
    c.execute(f'CREATE TRIGGER IF NOT EXISTS main.{_q(TRIGGER + "d_" + name)} AFTER DELETE ON {t} BEGIN {note}{old}); END')


def _untracked(c):
    """Shared tables without change triggers yet (created since the last save)."""
    have = {n for (n,) in c.execute("SELECT name FROM main.sqlite_master WHERE type='trigger'")}
    return [t for t in _tables(c) if TRIGGER + 'd_' + t.replace('"', '') not in have]


def install(c, ident, version=0):
    """Make the database on connection c a replica of shared workspace ident at version."""
    c.execute(f'CREATE TABLE IF NOT EXISTS main.{STATE}(id INTEGER PRIMARY KEY CHECK(id=1), shared TEXT NOT NULL, version INTEGER NOT NULL, app TEXT NOT NULL)')
    c.execute(f'CREATE TABLE IF NOT EXISTS main.{CHANGES}(seq INTEGER PRIMARY KEY, tbl TEXT NOT NULL, k NOT NULL)')
    c.execute(f'INSERT OR REPLACE INTO main.{STATE}(id, shared, version, app) VALUES(1, ?, ?, ?)', (ident, version, APP))
    c.execute(f'DELETE FROM main.{CHANGES}')
    for table in _tables(c):
        _install_triggers(c, table)


def detach(c):
    """Remove the sharing triggers and tables from a copy, e.g. a backup restored as a local workspace."""
    for (name,) in c.execute("SELECT name FROM main.sqlite_master WHERE type='trigger'").fetchall():
        if name.startswith(TRIGGER):
            c.execute(f'DROP TRIGGER main.{_q(name)}')
    c.execute(f'DROP TABLE IF EXISTS main.{STATE}')
    c.execute(f'DROP TABLE IF EXISTS main.{CHANGES}')


def state(c):
    try:
        row = c.execute(f'SELECT shared, version, app FROM main.{STATE} WHERE id=1').fetchone()
    except sqlite3.OperationalError:
        return None
    return dict(shared=row[0], version=row[1], app=row[2]) if row else None


def _schema(c):
    """Tables, indexes and the app's triggers, so a PC can create what it has not created yet."""
    order = {'table': 0, 'index': 1, 'view': 2, 'trigger': 3}
    out = []
    for kind, name, table, sql in c.execute('SELECT type, name, tbl_name, sql FROM main.sqlite_master WHERE sql IS NOT NULL'):
        if not shared_table(table) or name.startswith(TRIGGER) or name.startswith('sqlite_'):
            continue
        out.append([kind, name, table, sql])
    out.sort(key=lambda r: (order.get(r[0], 9), r[1]))
    return out


def _encode(v):
    return {'$b': base64.b64encode(v).decode('ascii')} if isinstance(v, (bytes, bytearray, memoryview)) else v


def _decode(v):
    return base64.b64decode(v['$b']) if isinstance(v, dict) else v


def fingerprint(c):
    """SHA-256 of every shared table's rows in key order (to check that copies are identical)."""
    h = hashlib.sha256()
    for table in _tables(c):
        meta = _meta(c, table)
        order = ', '.join(_q(k) for k in meta['pk']) if meta['without'] else 'rowid'
        select = '*' if (meta['alias'] or meta['without']) else 'rowid, *'
        h.update(b'\x00' + table.encode() + b'\x00')
        for row in c.execute(f'SELECT {select} FROM main.{_q(table)} ORDER BY {order}'):
            h.update(json.dumps([_encode(v) for v in row], ensure_ascii=False).encode('utf-8'))
    return h.hexdigest()


def _columns_of(sql):
    """Column definitions of a CREATE TABLE statement: name -> (type, notnull, default)."""
    with closing(datastore.scratch(':memory:')) as m:
        m.execute(sql)
        name = m.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone()[0]
        return {r[1]: (r[2], r[3], r[4]) for r in m.execute(f'PRAGMA table_info({_q(name)})')}


def _ensure_schema(c, schema):
    """Create the tables, columns and indexes another PC's app made and this copy lacks."""
    have = {(t, n): s for t, n, s in c.execute('SELECT type, name, sql FROM main.sqlite_master')}
    for kind, name, table, sql in schema:
        if kind != 'table' or have.get(('table', name)) == sql:
            continue
        if ('table', name) not in have:
            c.execute(sql)
            continue
        present = {r[1] for r in c.execute(f'PRAGMA main.table_info({_q(name)})')}
        try:
            spec = _columns_of(sql)
        except sqlite3.Error:
            continue
        for col, (kind_, notnull, default) in spec.items():
            if col in present:
                continue
            text = f'ALTER TABLE main.{_q(name)} ADD COLUMN {_q(col)} {kind_ or ""}'
            if default is not None:
                text += f' DEFAULT {default}'
                if notnull:
                    text += ' NOT NULL'
            c.execute(text)
    for kind, name, table, sql in schema:
        if kind in ('index', 'view') and (kind, name) not in have:
            c.execute(sql)


# ---- one PC's copy of a shared workspace ------------------------------------------------
class Sharing:
    """This PC's copy (home) of the shared workspace in root."""

    def __init__(self, root, home, ident, *, account=None, pc=None, coordinator=None):
        self.root = Path(root)
        self.home = Path(home).resolve()
        self.ident = ident
        self.account = account or getpass.getuser()
        self.pc = pc or socket.gethostname()
        self.coordinator = coordinator
        self._apply_lock = threading.Lock()
        self._local = threading.local()
        self._lock = threading.Lock()
        self._info = dict(versions={}, checked='', error='', applied=0, last_from='', checkpoint='')
        self._stop = threading.Event()
        self._thread = None
        self._next_checkpoint = 0.0

    def covers(self, home):
        try:
            return Path(home).resolve() == self.home
        except OSError:
            return False

    def area(self, name):
        return self.root / name

    def version_path(self, dataset, n):
        return self.root / 'log' / dataset / f'{n // SHARD:07d}' / f'{n:010d}.chg.gz'

    # ---- saving ---------------------------------------------------------------------------
    def _op(self):
        op = getattr(self._local, 'op', None)
        if op is None:  # a save outside run(): published at once, a conflict is reported as an error
            op = dict(label='', published=0, conflict=False, long=False, holding=False)
        return op

    def before_commit(self, c, dataset):
        """Publish what this transaction changed; raises Conflict when another PC was first."""
        st = state(c)
        if st is None or st['shared'] != self.ident:
            raise Unshared(f"This PC's copy of the {dataset} data is not part of this shared workspace. Restart the app.")
        for row in c.execute('PRAGMA database_list').fetchall():
            if row[1] not in ('main', 'temp'):
                try:
                    pending = c.execute(f'SELECT 1 FROM {_q(row[1])}.{CHANGES} LIMIT 1').fetchone()
                except sqlite3.OperationalError:
                    continue
                if pending:
                    raise Unshared('A change through an attached database cannot be shared. Nothing was saved.')
        new_tables = _untracked(c)
        for table in new_tables:
            _install_triggers(c, table)
        if not new_tables and not c.execute(f'SELECT 1 FROM main.{CHANGES} LIMIT 1').fetchone():
            return
        op = self._op()
        if op['conflict']:
            raise Conflict('Another PC saved first.')
        try:
            self._publish(c, dataset, st, new_tables, op)
        except Conflict:
            op['conflict'] = True
            if getattr(self._local, 'op', None) is None:
                raise ValueError('Another PC saved at the same moment. Nothing was changed. Try again.') from None
            raise
        except OSError as exc:
            raise Unshared(f'The shared folder {self.root} cannot be reached, so changes are paused. Nothing was saved. '
                           f'You can still view everything. ({exc.strerror or exc})') from exc
        c.execute(f'UPDATE main.{STATE} SET version=? WHERE id=1', (st['version'] + 1,))
        c.execute(f'DELETE FROM main.{CHANGES}')
        op['published'] += 1
        with self._lock:
            self._info['versions'][dataset] = st['version'] + 1

    def _publish(self, c, dataset, st, new_tables, op):
        """Write the change file and give it the next version number, or raise Conflict."""
        self._before_publish(op)
        n = st['version'] + 1
        target = self.version_path(dataset, n)
        _retry(lambda: target.parent.mkdir(parents=True, exist_ok=True))
        tmp = _tmp_name(target.parent, 'chg')
        try:
            self._write_changes(c, tmp, dataset, st['version'], n, new_tables, op)
            try:
                publish_file(tmp, target)
            except FileExistsError:
                raise Conflict(f'Another PC saved {dataset} changes at the same moment.') from None
        finally:
            tmp.unlink(missing_ok=True)

    def _before_publish(self, op):
        """Respect the 'save' lock: wait while another PC holds it; take it for long jobs."""
        co = self.coordinator
        if co is None or op['holding'] or co.holds('save'):
            return
        if op['long'] and self._take_save_lock(op['label']):
            op['holding'] = True
            return
        lease = co.held_by_other('save')
        if lease:
            # Another PC is in the middle of a long job: wait a little, then go round again on its result.
            end = time.monotonic() + WAIT_FOR_SAVE
            while time.monotonic() < end:
                time.sleep(0.5)
                if not co.held_by_other('save'):
                    raise Conflict('Another PC was saving a large change.')
            raise ValueError(f"{lease.get('account') or 'Another user'} on {lease.get('pc') or 'another PC'} is saving a large "
                             f"change ({lease.get('activity') or 'a background job'}). Nothing was changed here. "
                             'Try again when it has finished; Users & locks shows when.')

    def _take_save_lock(self, label, wait=RETRY_FOR):
        import coord
        end = time.monotonic() + wait
        while True:
            try:
                self.coordinator.acquire(['save'], label or 'Saving a large change')
                return True
            except (coord.LeaseBusy, ValueError):
                if time.monotonic() > end:
                    return False
                time.sleep(0.5)

    def _write_changes(self, c, tmp, dataset, base, n, new_tables, op):
        header = dict(format=FORMAT, app=APP, shared=self.ident, dataset=dataset, version=n, base=base,
                      account=self.account, pc=self.pc, at=now(), activity=op['label'], schema=_schema(c))
        count = 0
        with gzip.open(tmp, 'wt', encoding='utf-8', compresslevel=5) as f:
            f.write(json.dumps(header, ensure_ascii=False) + '\n')
            for table in new_tables:
                count += self._write_table(c, f, table, None)
            whole = set(new_tables)
            changed = [t for (t,) in c.execute(f'SELECT tbl FROM main.{CHANGES} GROUP BY tbl ORDER BY min(seq)') if t not in whole]
            for table in changed:
                keys = [k for (k,) in c.execute(f'SELECT DISTINCT k FROM main.{CHANGES} WHERE tbl=?', (table,))]
                count += self._write_table(c, f, table, keys)
            f.write(json.dumps(['end', count]) + '\n')
        return count

    @staticmethod
    def _write_table(c, f, table, keys):
        if not c.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return 0  # created and dropped within this save
        meta = _meta(c, table)
        rowid = not meta['alias'] and not meta['without']
        cols = (['_rowid'] if rowid else []) + meta['cols']
        select = 'rowid, *' if rowid else '*'
        t = f'main.{_q(table)}'
        f.write(json.dumps(['c', table, cols, meta['pk'] if meta['without'] else None], ensure_ascii=False) + '\n')

        def put(row):
            f.write(json.dumps(['u', [_encode(v) for v in row]], ensure_ascii=False) + '\n')
        count = 0
        if keys is None:
            for row in c.execute(f'SELECT {select} FROM {t}'):
                put(row)
                count += 1
            return count
        if meta['without']:
            where = ' AND '.join(f'{_q(k)} IS ?' for k in meta['pk'])
            for key in keys:
                values = json.loads(key)
                row = c.execute(f'SELECT * FROM {t} WHERE {where}', values).fetchone()
                if row:
                    put(row)
                else:
                    f.write(json.dumps(['d', values], ensure_ascii=False) + '\n')
                count += 1
            return count
        for i in range(0, len(keys), 500):
            part = keys[i:i + 500]
            found = set()
            for row in c.execute(f'SELECT rowid AS _k, {select} FROM {t} WHERE rowid IN ({",".join("?" * len(part))})', part):
                found.add(row[0])
                put(tuple(row)[1:])
                count += 1
            for key in part:
                if key not in found:
                    f.write(json.dumps(['d', key]) + '\n')
                    count += 1
        return count

    # ---- catching up ------------------------------------------------------------------------
    def sync(self, datasets=DATASETS):
        """Apply every change file published since this copy's version. Returns the number applied."""
        applied = 0
        with self._apply_lock:
            for dataset in datasets:
                if not datastore.exists(self.home, dataset):
                    continue
                c = datastore.connect(self.home, dataset, publish=False)
                try:
                    c.execute('PRAGMA foreign_keys=OFF')
                    st = state(c)
                    if st is None or st['shared'] != self.ident:
                        raise Unshared(f"This PC's copy of the {dataset} data is not part of this shared workspace.")
                    n = st['version']
                    while _exists(self.version_path(dataset, n + 1)):
                        self._apply(c, dataset, n + 1)
                        n += 1
                        applied += 1
                finally:
                    c.close()
                with self._lock:
                    self._info['versions'][dataset] = n
        with self._lock:
            self._info.update(checked=now(), error='')
            self._info['applied'] += applied
        return applied

    def _apply(self, c, dataset, n):
        path = self.version_path(dataset, n)
        try:
            raw = _retry(path.read_bytes)
            lines = gzip.decompress(raw).decode('utf-8').splitlines()
            header = json.loads(lines[0])
        except (OSError, EOFError, ValueError, IndexError, UnicodeError) as exc:
            raise Unshared(f'Change file {path} cannot be read ({exc}). Changes are paused; contact support.') from exc
        if header.get('format') != FORMAT or header.get('shared') != self.ident or header.get('dataset') != dataset \
                or header.get('version') != n or header.get('base') != n - 1:
            raise Unshared(f'Change file {path} does not belong to this shared workspace.')
        if header.get('app') != APP:
            raise Unshared(f"Version {n} of the shared {dataset} data was saved by another version of the app "
                           f"({header.get('account')} on {header.get('pc')}). Use the same version of the app on every PC.")
        c.execute('BEGIN IMMEDIATE')
        try:
            triggers = c.execute("SELECT name, sql FROM main.sqlite_master WHERE type='trigger'").fetchall()
            for name, _ in triggers:
                c.execute(f'DROP TRIGGER main.{_q(name)}')
            _ensure_schema(c, header['schema'])
            ups, dels = [], []
            upsert = delete = None

            def flush():
                if ups:
                    c.executemany(upsert, ups)
                    ups.clear()
                if dels:
                    c.executemany(delete, dels)
                    dels.clear()
            end = None
            for line in lines[1:]:
                rec = json.loads(line)
                if rec[0] == 'c':
                    flush()
                    table, cols, pk = rec[1], rec[2], rec[3]
                    names = ', '.join('rowid' if x == '_rowid' else _q(x) for x in cols)
                    upsert = f'INSERT OR REPLACE INTO main.{_q(table)}({names}) VALUES({", ".join("?" * len(cols))})'
                    delete = (f'DELETE FROM main.{_q(table)} WHERE ' + ' AND '.join(f'{_q(k)} IS ?' for k in pk)) if pk \
                        else f'DELETE FROM main.{_q(table)} WHERE rowid=?'
                elif rec[0] == 'u':
                    ups.append([_decode(v) for v in rec[1]])
                elif rec[0] == 'd':
                    dels.append(rec[1] if isinstance(rec[1], list) else (rec[1],))
                elif rec[0] == 'end':
                    end = rec[1]
                if len(ups) >= _ROW_BATCH or len(dels) >= _ROW_BATCH:
                    flush()
            flush()
            if end is None:
                raise Unshared(f'Change file {path} is incomplete.')
            for _, sql in triggers:
                c.execute(sql)
            have = {name for (name,) in c.execute("SELECT name FROM main.sqlite_master WHERE type='trigger'")}
            for kind, name, table, sql in header['schema']:
                if kind == 'trigger' and name not in have:
                    c.execute(sql)
            for table in _untracked(c):
                _install_triggers(c, table)
            c.execute(f'UPDATE main.{STATE} SET version=? WHERE id=1', (n,))
            c.execute(f'DELETE FROM main.{CHANGES}')
            c.commit()
        except BaseException:
            c.rollback()
            raise
        if (header.get('account'), header.get('pc')) != (self.account, self.pc):
            with self._lock:
                self._info['last_from'] = f"{header.get('account')} on {header.get('pc')}, {header.get('at')}"

    # ---- running operations --------------------------------------------------------------------
    def run(self, label, fn, *, long=False):
        """Run fn, a whole operation, on the latest shared data.

        When another PC published first, the refused save was rolled back: catch up and run fn
        again, as long as fn had saved nothing yet. From the second attempt the 'save' lock keeps
        other PCs' saves back while fn runs. long=True (background jobs that save several times)
        takes that lock at the first save, so a job is never cut in half by another PC.
        """
        if getattr(self._local, 'op', None) is not None:
            return fn()  # nested: the outer run() handles conflicts
        end = time.monotonic() + RETRY_FOR
        holding = False
        try:
            attempt = 0
            while True:
                attempt += 1
                try:
                    self.sync()
                except Unshared:
                    raise
                except (OSError, sqlite3.OperationalError):
                    pass  # unreachable share or a busy copy: the save itself decides
                op = self._local.op = dict(label=label, published=0, conflict=False, long=long, holding=holding)
                try:
                    result = fn()
                except Conflict:
                    op['conflict'] = True
                    result = None
                finally:
                    self._local.op = None
                    holding = holding or op['holding']
                if not op['conflict']:
                    return result
                if op['published']:
                    raise ValueError('Another PC saved at the same moment, after part of this change was already saved. '
                                     'Check the result, then repeat what is missing.')
                if time.monotonic() > end:
                    raise ValueError('Other PCs kept saving at the same moment. Nothing was changed. Try again.')
                if attempt >= 2 and self.coordinator is not None and not holding:
                    holding = self._take_save_lock(label, wait=max(1.0, end - time.monotonic()))
                time.sleep(random.uniform(0.01, min(0.5, 0.05 * attempt)))
        finally:
            self._local.op = None
            if holding:
                try:
                    self.coordinator.finish(['save'], False)
                except Exception:
                    pass

    # ---- background ----------------------------------------------------------------------------
    def start(self, interval=3.0):
        if self._thread:
            return

        def loop():
            pause = interval
            while not self._stop.wait(pause):
                try:
                    self.sync()
                    self._maybe_checkpoint()
                    pause = interval
                except Exception as exc:  # the share is unreachable, a copy is busy, or a file is damaged
                    with self._lock:
                        self._info.update(error=str(exc) or exc.__class__.__name__, checked=now())
                    pause = min(30.0, pause * 2)
        self._thread = threading.Thread(target=loop, name='replica-sync', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(10)

    def info(self):
        with self._lock:
            return dict(self._info, versions=dict(self._info['versions']), root=str(self.root), home=str(self.home), id=self.ident)

    # ---- full copies ----------------------------------------------------------------------------
    def _maybe_checkpoint(self):
        if time.monotonic() < self._next_checkpoint:
            return
        self._next_checkpoint = time.monotonic() + 600
        self._tidy()
        for dataset in DATASETS:
            have = snapshots(self.root, dataset)
            with self._lock:
                n = self._info['versions'].get(dataset, 0)
            if n - (have[-1] if have else 0) >= CHECKPOINT_EVERY:
                self.checkpoint(dataset)

    def _tidy(self):
        """Remove change files that were never finished (an app stopped while saving) after an hour."""
        cutoff = time.time() - 3600
        for dataset in DATASETS:
            with self._lock:
                n = self._info['versions'].get(dataset, 0)
            folder = self.version_path(dataset, n).parent
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for name in names:
                if name.endswith('.part'):
                    try:
                        if (folder / name).stat().st_mtime < cutoff:
                            (folder / name).unlink()
                    except OSError:
                        pass

    def checkpoint(self, dataset):
        """Save this PC's copy of dataset to the shared folder, so joining PCs start from it."""
        with tempfile.TemporaryDirectory() as tmpdir:
            local = Path(tmpdir) / f'{dataset}.sqlite'
            with self._apply_lock:
                datastore.snapshot(self.home, dataset, local)
            with closing(datastore.scratch(local)) as c:
                n = state(c)['version']
            upload_snapshot(self.root, dataset, local, n, self.ident, self.account, self.pc)
        with self._lock:
            self._info['checkpoint'] = f'{dataset} version {n}, {now()}'
        return n


def snapshots(root, dataset):
    """Versions of dataset that have a complete full copy in the shared folder, oldest first."""
    try:
        names = os.listdir(Path(root) / 'snap' / dataset)
    except FileNotFoundError:
        return []
    return sorted(int(m[1]) for m in (re.fullmatch(r'([0-9]{10})\.json', x) for x in names) if m)


def upload_snapshot(root, dataset, local, n, ident, account, pc):
    """Publish the full copy local of dataset at version n (the first PC to publish n wins)."""
    folder = Path(root) / 'snap' / dataset
    if _exists(folder / f'{n:010d}.json'):
        return n
    tmp, digest = _copy(local, folder, 'sqlite')
    data = folder / f'{n:010d}-{digest[:16]}.sqlite'
    try:
        try:
            publish_file(tmp, data)
        except FileExistsError:
            pass  # the same bytes are there already
    finally:
        tmp.unlink(missing_ok=True)
    info = dict(format=FORMAT, app=APP, shared=ident, dataset=dataset, version=n, file=data.name, sha256=digest,
                size=Path(local).stat().st_size, account=account, pc=pc, at=now())
    side = _tmp_name(folder, 'json')
    side.write_text(json.dumps(info), encoding='utf-8')
    try:
        publish_file(side, folder / f'{n:010d}.json')
    except FileExistsError:
        data.unlink(missing_ok=True)  # another PC published version n first; keep its copy
    finally:
        side.unlink(missing_ok=True)
    _prune(folder)
    return n


def _prune(folder):
    keep = snapshots(folder.parent.parent, folder.name)[-KEEP_SNAPSHOTS:]
    if not keep:
        return
    wanted = set()
    for n in keep:
        try:
            wanted.add(json.loads((folder / f'{n:010d}.json').read_text(encoding='utf-8'))['file'])
        except (OSError, ValueError, KeyError):
            return
    cutoff = time.time() - 3600
    for name in os.listdir(folder):
        p = folder / name
        m = re.fullmatch(r'([0-9]{10})(?:-[0-9a-f]{16}\.sqlite|\.json)', name)
        try:
            if m and int(m[1]) < keep[0] and name not in wanted:
                p.unlink()
            elif name.endswith('.part') and p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass


def download(root, ident, home, dataset):
    """Copy the latest full copy of dataset from the shared folder into home. Returns its version."""
    folder = Path(root) / 'snap' / dataset
    versions = snapshots(root, dataset)
    if not versions:
        raise Unshared(f'The shared folder has no full copy of the {dataset} data.')
    n = versions[-1]
    info = json.loads(_retry(lambda: (folder / f'{n:010d}.json').read_text(encoding='utf-8')))
    if info.get('shared') != ident or info.get('app') != APP:
        raise Unshared(f'The full copy of the {dataset} data in the shared folder was made by another version of the app. '
                       'Use the same version of the app on every PC.')
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    tmp, digest = _copy(folder / info['file'], home, dataset)
    try:
        if digest != info['sha256']:
            raise Unshared(f'The full copy of the {dataset} data in the shared folder is damaged (its checksum differs).')
        with closing(datastore.scratch(tmp)) as c:
            st = state(c)
            if c.execute('PRAGMA quick_check').fetchone()[0] != 'ok' or not st or st['shared'] != ident or st['version'] != n:
                raise Unshared(f'The full copy of the {dataset} data in the shared folder failed its check.')
        target = datastore.path(home, dataset)
        for extra in ('-wal', '-shm'):
            Path(str(target) + extra).unlink(missing_ok=True)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return n


# ---- sharing and joining -----------------------------------------------------------------------
def replica_home(base, ident):
    return Path(base) / ident[:12]


def ready(home, ident):
    """True when home holds a complete copy of shared workspace ident made by this app version."""
    for dataset in DATASETS:
        p = datastore.path(home, dataset)
        if not p.is_file():
            return False
        try:
            with closing(datastore.scratch(p, readonly=True)) as c:
                st = state(c)
        except sqlite3.Error:
            return False
        if not st or st['shared'] != ident or st['app'] != APP:
            return False
    return True


def share(home, root, *, replica_base=None, account=None, pc=None, progress=None):
    """Make the local workspace at home the shared workspace in root (an empty folder, or one used only for locks).

    The local workspace is not changed: its databases are copied, prepared for sharing and saved
    to root as version 0 with the uploaded originals, generation runs and receivables files. When
    replica_base is given, the same copies become this PC's replica, so it need not download
    them again. The marker file is written last, so a half-prepared folder is never joined.
    Returns the shared workspace's id.
    """
    home, root = Path(home), Path(root)
    account = account or getpass.getuser()
    pc = pc or socket.gethostname()
    say = progress or (lambda text: None)
    if not root.is_dir():
        raise Unshared(f'{root} does not exist or cannot be reached.')
    if marker(root) is not None:
        raise Unshared(f'{root} already holds a shared workspace.')
    left = [p.name for p in root.iterdir() if p.name not in ('coord', 'log', 'snap', *AREAS) and not p.name.startswith('.')]
    if left:
        raise Unshared(f'{root} holds other files ({", ".join(sorted(left)[:3])}). Choose an empty folder, or one used only for locks.')
    for name in ('log', 'snap'):
        if any((root / name).rglob('*.json')) or any((root / name).rglob('*.gz')):
            raise Unshared(f'{root} holds an unfinished shared workspace ({name} folder). Remove the log and snap folders first.')
    probe(root)
    ident = uuid.uuid4().hex
    mine = replica_home(replica_base, ident) if replica_base else None
    with tempfile.TemporaryDirectory() as tmpdir:
        for dataset in DATASETS:
            say(f'Copying the {dataset} data')
            local = Path(tmpdir) / datastore.path('.', dataset).name
            if datastore.exists(home, dataset):
                datastore.snapshot(home, dataset, local)
            with closing(datastore.scratch(local)) as c:
                c.execute('PRAGMA journal_mode=DELETE')
                with c:
                    install(c, ident, 0)
                if c.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise Unshared(f'The copy of the {dataset} data failed its check. Nothing was shared.')
            say(f'Saving the {dataset} data to the shared folder')
            upload_snapshot(root, dataset, local, 0, ident, account, pc)
            if mine:
                mine.mkdir(parents=True, exist_ok=True)
                shutil.move(str(local), str(datastore.path(mine, dataset)))  # the temp folder may be on another drive
    for name in AREAS:
        src = home / name
        if not src.is_dir():
            continue
        say(f'Copying {name}')
        for path in sorted(src.rglob('*')):
            if not path.is_file() or path.name.endswith('.part'):
                continue
            dst = root / name / path.relative_to(src)
            if dst.is_file() and dst.stat().st_size == path.stat().st_size:
                continue
            tmp, _ = _copy(path, dst.parent, 'file')
            try:
                os.replace(tmp, dst)
            finally:
                tmp.unlink(missing_ok=True)
    info = dict(format=FORMAT, id=ident, app=APP, created=now(), account=account, pc=pc, source=str(home))
    side = _tmp_name(root, 'json')
    side.write_text(json.dumps(info, indent=1), encoding='utf-8')
    try:
        publish_file(side, root / MARKER)
    except FileExistsError:
        raise Unshared(f'Another PC started a shared workspace in {root} at the same moment. Restart the app to use it.') from None
    finally:
        side.unlink(missing_ok=True)
    return ident


def join(root, home, ident, *, progress=None):
    """Fill home with the latest full copies of shared workspace ident in root."""
    say = progress or (lambda text: None)
    for dataset in DATASETS:
        say(f'Downloading the {dataset} data')
        download(root, ident, home, dataset)
