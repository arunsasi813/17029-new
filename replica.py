"""Phase 4 of the multi-user architecture plan: one workspace shared by several PCs.

A database file must never be opened in place on a network share: SQLite's write-ahead log does
not work across PCs, and its locks can fail on network file systems. So the shared folder only
holds files that are written once and never changed, and each PC works on its own private copy
of the databases (its replica) in its local application folder.

Shared folder
  17029-shared.json                          what this folder holds; written last when sharing starts
  coord/                                     write locks and presence (coord.py)
  objects/  exception-runs/  receivables-input/  saved-reports/
                                             uploaded originals, generation runs, receivables files
  log/<dataset>/<shard>/<version>.chg.gz     change files 1, 2, 3, ... of each database
  snap/<dataset>/<version>.json + parts/     full copies a PC starts from (checkpoints), compressed
  lines/<table>/<sha256>.parquet             register lines, the files of linefiles.py as they are

No file the app writes there is larger than PART (32 MB): full copies and the rare large change
file are cut into parts named by their SHA-256, each checked when it is read, so a dropped
connection costs one part, not the whole copy, and parts that did not change are not copied again.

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

Register lines are in files that are written once (linefiles.py), so they do not travel in change
files or full copies. The PC that saves an upload copies its files to lines/ first; the change file
then only carries their names (table line_file). Another PC copies a file when a screen first needs
it (load_files, called through datastore.need_files), and drops it again when it was not used for
LINE_IDLE days, or beyond LINE_CACHE bytes (trim_files): it is copied again when needed.

Shared data of an earlier version is brought to this layout once, by shared_mode.convert().
"""
import base64
import getpass
import gzip
import hashlib
import io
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
import zlib
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from itertools import accumulate
from pathlib import Path

import coord
import datastore
import linefiles
import people
import segments

FORMAT = 1
APP = 'p17029-data-10'  # data rules of this app version: copies made by another version do not mix
# Versions that keep their data as this one does, so that nothing is converted. They do not know what is switched off for somebody and what
# is in the archive (features.py, archive.py), or, for versions 6 and 7, of financial years, order codes and the short entry IDs, or, for version 8, of an opening as one line
# (opening_parts.py) and of the values of other subnominals (other_subs.py), or, for version 9, of maintenance, during which nobody else may save
# (maintenance.py), and of published versions (updates.py): the first administrator who starts this version
# marks the shared folder (mark()), and they are refused there.
SAME_APPS = ('p17029-data-6', 'p17029-data-7', 'p17029-data-8', 'p17029-data-9')
# Earlier versions, brought to this one by shared_mode.convert(). 2: whole files, lines inside the databases; 3: files in parts, but
# the tables of before compact.py; 4 and 5: lines in the databases of each PC (segments.py). Those two used each other's files.
PREVIOUS_APPS = ('p17029-data-2', 'p17029-data-3', 'p17029-data-4', 'p17029-data-5')
MARKER = '17029-shared.json'
AREAS = datastore.AREAS
DATASETS = ('access', 'inputs', 'pool')
STATE, CHANGES, TRIGGER = '_replica_state', '_replica_change', '_rc_'
SHARD = 1000
CHECKPOINT_EVERY = 300   # versions between full copies, so a joining PC applies few change files
KEEP_SNAPSHOTS = 2
RETRY_FOR = 90.0         # seconds an operation keeps retrying after other PCs saved first
WAIT_FOR_SAVE = 30.0     # seconds a save waits while another PC's long job holds the 'save' lock
_ROW_BATCH = 2000
SMALL = 2048               # a change file of fewer bytes is not worth writing again when lines were deleted
PART = 32 * 1024 * 1024  # largest file the app writes to the shared folder
LINE_CACHE = 1024 * 1024 * 1024  # bytes of line files a PC keeps before dropping the least recently used
LINE_IDLE = 30 * 86400           # seconds after which a line file not used is dropped from a PC
LINE_IN_USE = 86400              # files used within this many seconds are never dropped (a screen may be reading them)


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


def _copy(src, folder, suffix, packed=False):
    """Copy src into folder under a temporary name, unpacked if it is packed; returns (temporary path, sha256 of what was written)."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    tmp = _tmp_name(folder, suffix)
    h = hashlib.sha256()
    try:
        with open(src, 'rb', buffering=1024 * 1024) as f, open(tmp, 'wb') as b:
            a = gzip.GzipFile(fileobj=f) if packed else f
            for block in iter(lambda: a.read(4 * 1024 * 1024), b''):
                h.update(block)
                b.write(block)
            b.flush()
            os.fsync(b.fileno())
    except (EOFError, zlib.error, gzip.BadGzipFile):
        tmp.unlink(missing_ok=True)
        return tmp, ''  # not what was saved: the checksum the caller compares says so
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp, h.hexdigest()


def _part_name(part):
    return part['sha256'] + ('.gz' if part.get('packed') else '.part')


def _put_parts(src, folder, pack=False):
    """Copy the local file src into folder as parts of at most PART bytes, named by the SHA-256 of their content (pack: compressed).

    A part that is there already is not copied again. Returns (parts, sha256 of the whole file, size).
    """
    folder = Path(folder)
    _retry(lambda: folder.mkdir(parents=True, exist_ok=True))
    parts, whole, size = [], hashlib.sha256(), 0
    with open(src, 'rb') as f:
        while True:
            block = f.read(PART)
            if not block and parts:
                break
            whole.update(block)
            size += len(block)
            part = dict(sha256=hashlib.sha256(block).hexdigest(), size=len(block), **(dict(packed=True) if pack else {}))
            parts.append(part)
            put_file(folder / _part_name(part), lambda: gzip.compress(block, 4, mtime=0) if pack else block)
            if len(block) < PART:
                break
    return parts, whole.hexdigest(), size


def put_file(dst, content):
    """Write a file named by its content to the shared folder, once. content: a path, or a function that gives the bytes."""
    if _exists(dst):
        try:  # reused: a fresh time keeps another PC's tidy-up (files not named, an hour unused) away from it
            _retry(lambda: os.utime(dst))
        except OSError:
            pass
        return
    if callable(content):
        _retry(lambda: dst.parent.mkdir(parents=True, exist_ok=True))
        tmp = _tmp_name(dst.parent, 'part')
        try:
            with open(tmp, 'wb') as out:
                out.write(content())
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    else:
        tmp, _ = _copy(content, dst.parent, 'file')
    try:
        publish_file(tmp, dst)
    except FileExistsError:
        pass  # another PC wrote the same bytes
    finally:
        tmp.unlink(missing_ok=True)


def _get(src, folder, suffix, sha, packed=False):
    """Copy a file named by its content from the shared folder into folder, checked. Returns its temporary path."""
    last = None
    for attempt in range(3):  # a connection that drops mid-copy costs this file only
        try:
            tmp, digest = _retry(lambda: _copy(src, folder, suffix, packed))
        except FileNotFoundError:
            raise Unshared(f'{src.name} is missing from the shared folder ({src.parent}).') from None
        except OSError as exc:
            last = exc
            time.sleep(1 + attempt)
            continue
        if digest == sha:
            return tmp
        tmp.unlink(missing_ok=True)
        last = Unshared(f'{src.name} in the shared folder is damaged (its checksum differs).')
    raise last


def _get_part(folder, part, stage):
    """The part as a verified local file in stage (kept there, so an interrupted download resumes)."""
    stage = Path(stage)
    local = stage / f'{part["sha256"]}.part'
    if not (local.is_file() and local.stat().st_size == part['size']):
        stage.mkdir(parents=True, exist_ok=True)
        os.replace(_get(Path(folder) / _part_name(part), stage, 'get', part['sha256'], part.get('packed')), local)
    return local


def _join_parts(folder, parts, dest, stage, say=None, label=''):
    """Assemble verified parts from folder into dest; returns the SHA-256 of the result."""
    whole = hashlib.sha256()
    with open(dest, 'wb') as out:
        for i, part in enumerate(parts, 1):
            if say and len(parts) > 1:
                say(f'{label} (part {i} of {len(parts)})')
            local = _get_part(folder, part, stage)
            with open(local, 'rb') as f:
                for block in iter(lambda: f.read(4 * 1024 * 1024), b''):
                    whole.update(block)
                    out.write(block)
        out.flush()
        os.fsync(out.fileno())
    return whole.hexdigest()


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


def fits(app, wanted=None):
    """Whether shared data of version app can be used: by this version, or (wanted) as a copy of that earlier one before it is converted."""
    app = str(app).removesuffix('+drops')  # version 5 marked saves that removed lines
    both = PREVIOUS_APPS[2:]
    return app in (APP, *SAME_APPS) if wanted is None else app == wanted or (app in both and wanted in both)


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


def mark(root):
    """Say in root that its shared workspace is used with this version from now on (from one of SAME_APPS)."""
    info = marker(root)
    if info is None or info.get('app') not in SAME_APPS:
        return
    side = _tmp_name(root, 'json')
    side.write_text(json.dumps(dict(info, app=APP, marked=now()), indent=1), encoding='utf-8')
    try:
        _retry(lambda: os.replace(side, Path(root) / MARKER))
    finally:
        side.unlink(missing_ok=True)


def adopt(home):
    """This PC's copy belongs to this version from now on, so that an earlier one does not open it, also not while the shared folder is away."""
    for dataset in DATASETS:
        c = datastore.connect(home, dataset, publish=False)
        try:
            if (state(c) or {}).get('app') in SAME_APPS:
                c.execute(f'UPDATE main.{STATE} SET app=? WHERE id=1', (APP,))
                c.commit()
        finally:
            c.close()


# ---- tables, triggers and state of a replica ----------------------------------------
def _q(name):
    return '"' + name.replace('"', '""') + '"'


def _lit(text):
    return "'" + text.replace("'", "''") + "'"


def shared_table(name):
    return not (name.startswith('sqlite_') or name.startswith('_replica') or name in segments.TABLES)


def strip(c, dataset, always=False):
    """Give back the space a full copy on c does not use. Not for a little: parts another copy has are then not copied again.
    always: after a deletion, for what was deleted is still in the unused pages."""
    free, pages = (c.execute(f'PRAGMA {x}').fetchone()[0] for x in ('freelist_count', 'page_count'))
    if free * 5 > pages or always and free:
        c.commit()
        c.execute('VACUUM')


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
    for table in (STATE, CHANGES):
        c.execute(f'DROP TABLE IF EXISTS main.{table}')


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


def _lines(root, table):
    return Path(root) / 'lines' / table


# ---- one PC's copy of a shared workspace ------------------------------------------------
class Sharing:
    """This PC's copy (home) of the shared workspace in root."""

    def __init__(self, root, home, ident, *, account=None, pc=None, coordinator=None, app=None):
        self.app = app  # one of PREVIOUS_APPS only to catch up an old copy before converting it (None: this version)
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
        self.paused = ''  # why the shared folder is left alone (maintenance.py)
        self._next_checkpoint = 0.0
        self._lines_lock = threading.Lock()
        self._loose = {}  # line files of the shared folder no upload names -> when this was first seen

    def covers(self, home):
        try:
            return Path(home).resolve() == self.home
        except OSError:
            return False

    def _here(self):
        if self.paused:
            raise Unshared(self.paused)

    def pause(self, text):
        """Neither read nor write the shared folder until resume(). text: what somebody is told who needs it."""
        with self._apply_lock:  # not in the middle of a change that is being applied
            self.paused = text

    def resume(self):
        """Use the shared folder again. Tables that were made meanwhile, for lists that were only looked at, come from there now."""
        with self._apply_lock:
            for dataset in DATASETS:
                if not datastore.exists(self.home, dataset):
                    continue
                with closing(datastore.connect(self.home, dataset, publish=False)) as c, c:
                    c.execute('PRAGMA foreign_keys=OFF')
                    for table in _untracked(c):
                        c.execute(f'DROP TABLE main.{_q(table)}')
            self.paused = ''

    def area(self, name):
        self._here()
        return self.root / name

    def _shared_line(self, table, name):
        """Where the shared folder has a line file: with this workspace, or with an earlier year it goes on from."""
        self._here()
        for root in (self.root, *datastore.earlier(self.home)):
            if _exists(_lines(root, table) / name):
                return _lines(root, table) / name
        return _lines(self.root, table) / name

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
        if self.paused:
            # A list that is opened for the first time makes its tables: they stay on this PC, and resume() takes them away again.
            if c.execute(f'SELECT 1 FROM main.{CHANGES} LIMIT 1').fetchone():
                raise Unshared(self.paused)
            return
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
                raise coord.Later('Another PC saved at the same moment. Nothing was changed. Try again.') from None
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
        self._publish_lines(c, new_tables)
        n = st['version'] + 1
        target = self.version_path(dataset, n)
        with tempfile.TemporaryDirectory() as tmpdir:
            local = Path(tmpdir) / 'changes.gz'
            self._write_changes(c, local, dataset, st['version'], n, new_tables, op)
            if local.stat().st_size > PART:
                # Cut a large change file into parts; the version file then only lists them.
                parts, digest, size = _put_parts(local, self.root / 'log' / dataset / 'parts')
                header = dict(format=FORMAT, app=APP, shared=self.ident, dataset=dataset, version=n, base=st['version'],
                              account=self.account, pc=self.pc, at=now(), parts=parts, sha256=digest, size=size)
                with gzip.open(local, 'wt', encoding='utf-8') as f:
                    f.write(json.dumps(header) + '\n')
            tmp, _ = _copy(local, target.parent, 'chg')
        try:
            publish_file(tmp, target)
        except FileExistsError:
            raise Conflict(f'Another PC saved {dataset} changes at the same moment.') from None
        finally:
            tmp.unlink(missing_ok=True)

    def _publish_lines(self, c, new_tables):
        """Copy the line files this save lists to the shared folder, before the change file that names them."""
        table = linefiles.CATALOG
        if table in new_tables:
            rows = c.execute(f'SELECT tbl, name FROM main.{table}').fetchall()
        elif c.execute(f'SELECT 1 FROM main.{CHANGES} WHERE tbl=? LIMIT 1', (table,)).fetchone():
            rows = c.execute(f"""SELECT f.tbl, f.name FROM (SELECT DISTINCT k FROM main.{CHANGES} WHERE tbl=?) x JOIN main.{table} f
                ON f.tbl=json_extract(x.k,'$[0]') AND f.file=json_extract(x.k,'$[1]') AND f.part=json_extract(x.k,'$[2]')""", (table,)).fetchall()
        else:
            rows = ()
        for kind, name in rows:
            if (linefiles.folder(self.home, kind) / name).is_file() or not _exists(self._shared_line(kind, name)):  # else it is one of an earlier year
                put_file(_lines(self.root, kind) / name, linefiles.folder(self.home, kind) / name)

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
            raise ValueError(f"{people.show(lease.get('account')) or 'Another user'} on {lease.get('pc') or 'another PC'} is saving a large "
                             f"change ({lease.get('activity') or 'a background job'}). Nothing was changed here. "
                             'Try again when it has finished; Users & locks shows when.')

    def _take_save_lock(self, label, wait=RETRY_FOR):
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
                      account=self.account, pc=self.pc, at=now(), activity=op['label'], schema=_schema(c),
                      noted=c.execute(f'SELECT count(*) FROM main.{CHANGES}').fetchone()[0])
        count = 0
        with gzip.open(tmp, 'wt', encoding='utf-8', compresslevel=4) as f:
            f.write(json.dumps(header, ensure_ascii=False) + '\n')
            for table in new_tables:
                count += self._write_table(c, f, table, True)
            whole = set(new_tables)
            for (table,) in c.execute(f'SELECT tbl FROM main.{CHANGES} GROUP BY tbl ORDER BY min(seq)').fetchall():
                if table not in whole:
                    count += self._write_table(c, f, table, False)
            f.write(json.dumps(['end', count]) + '\n')
        return count

    @staticmethod
    def _write_table(c, f, table, whole):
        """Write the rows of a table that this save changed (whole: all rows), and the keys of those it removed. Returns how many."""
        if not c.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return 0  # created and dropped within this save
        meta = _meta(c, table)
        rowid = not meta['alias'] and not meta['without']
        f.write(json.dumps(['c', table, (['_rowid'] if rowid else []) + meta['cols'], meta['pk'] if meta['without'] else None], ensure_ascii=False) + '\n')
        cur = c.cursor()
        cur.row_factory = None
        select = 't.rowid, t.*' if rowid else 't.*'
        if whole:
            cur.execute(f'SELECT 0, 0, {select} FROM main.{_q(table)} t')
        else:
            on, key = ('t.rowid=x.k', 't.rowid') if not meta['without'] else (
                ' AND '.join(f"t.{_q(k)} IS json_extract(x.k,'$[{i}]')" for i, k in enumerate(meta['pk'])), f't.{_q(meta["pk"][0])}')
            cur.execute(f'SELECT x.k, {key} IS NULL, {select} FROM (SELECT DISTINCT k FROM main.{CHANGES} WHERE tbl=?) x '
                        f'LEFT JOIN main.{_q(table)} t ON {on} ORDER BY x.k', (table,))
        count = 0
        while batch := cur.fetchmany(500):
            count += len(batch)
            rows, gone = [r[2:] for r in batch if not r[1]], [r[0] for r in batch if r[1]]
            if rows:
                try:
                    text = json.dumps(['r', rows], ensure_ascii=False)
                except TypeError:  # a blob
                    text = json.dumps(['b', [[_encode(v) for v in r] for r in rows]], ensure_ascii=False)
                f.write(text + '\n')
            if gone:  # row numbers as their distance to the one before, which takes almost no space
                f.write(json.dumps(['x', [json.loads(k) for k in gone] if meta['without'] else [gone[0], *(b - a for a, b in zip(gone, gone[1:]))]], ensure_ascii=False) + '\n')
        return count

    # ---- catching up ------------------------------------------------------------------------
    def sync(self, datasets=DATASETS):
        """Apply every change file published since this copy's version. Returns the number applied."""
        if self.paused:
            return 0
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

    @contextmanager
    def _changes(self, dataset, n):
        """The header of change file n and its records, one at a time: a large change is never in memory as a whole."""
        path = self.version_path(dataset, n)

        def bad(exc):
            return Unshared(f'Change file {path} cannot be read ({exc}). Changes are paused; contact support.')

        def records(f):
            while True:
                try:
                    line = f.readline()
                    rec = json.loads(line) if line else None
                except (OSError, EOFError, ValueError, zlib.error) as exc:
                    raise bad(exc) from exc
                if rec is None:
                    return
                yield rec
        with tempfile.TemporaryDirectory() as tmpdir:
            f = None
            try:
                try:
                    f = gzip.open(io.BytesIO(_retry(path.read_bytes)), 'rt', encoding='utf-8')
                    header = json.loads(f.readline())
                    if header.get('parts'):
                        f.close()
                        whole = Path(tmpdir) / 'changes.gz'
                        if _join_parts(self.root / 'log' / dataset / 'parts', header['parts'], whole, Path(tmpdir) / 'parts') != header['sha256']:
                            raise ValueError('its parts do not add up to the file that was saved')
                        f = gzip.open(whole, 'rt', encoding='utf-8')
                        header = json.loads(f.readline())
                except (OSError, EOFError, ValueError, zlib.error) as exc:
                    raise bad(exc) from exc
                yield header, records(f)
            finally:
                if f is not None:
                    f.close()

    def _apply(self, c, dataset, n):
        path = self.version_path(dataset, n)
        with self._changes(dataset, n) as (header, records):
            if header.get('format') != FORMAT or header.get('shared') != self.ident or header.get('dataset') != dataset \
                    or header.get('version') != n or header.get('base') != n - 1:
                raise Unshared(f'Change file {path} does not belong to this shared workspace.')
            if not fits(header.get('app'), self.app):
                raise Unshared(f"Version {n} of the shared {dataset} data was saved by another version of the app "
                               f"({header.get('account')} on {header.get('pc')}). Use the same version of the app on every PC.")
            if header.get('noted', 0) > 50000:
                c.execute('PRAGMA cache_size=-131072')  # up to 128 MB while adding many rows: index updates stay in memory
            c.execute('BEGIN IMMEDIATE')
            try:
                triggers = c.execute("SELECT name, sql FROM main.sqlite_master WHERE type='trigger'").fetchall()
                for name, _ in triggers:
                    c.execute(f'DROP TRIGGER main.{_q(name)}')
                _ensure_schema(c, header['schema'])
                self._apply_rows(c, records, path)
                segments.dropped(c, header)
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

    @staticmethod
    def _apply_rows(c, records, path):
        upsert = delete = pk = end = None
        count = 0
        for kind, *rec in records:
            if kind == 'c':
                table, cols, pk = rec
                names = ', '.join('rowid' if x == '_rowid' else _q(x) for x in cols)
                upsert = f'INSERT OR REPLACE INTO main.{_q(table)}({names}) VALUES({", ".join("?" * len(cols))})'
                delete = f'DELETE FROM main.{_q(table)} WHERE ' + (' AND '.join(f'{_q(k)} IS ?' for k in pk) if pk else 'rowid=?')
            elif kind == 'r':
                c.executemany(upsert, rec[0])
                count += len(rec[0])
            elif kind == 'b':
                c.executemany(upsert, ([_decode(v) for v in r] for r in rec[0]))
                count += len(rec[0])
            elif kind == 'x':
                c.executemany(delete, rec[0] if pk else zip(accumulate(rec[0])))
                count += len(rec[0])
            elif kind == 'end':
                end = rec[0]
            elif kind == 'u':  # one row at a time: an earlier version's
                c.execute(upsert, [_decode(v) for v in rec[0]])
                count += 1
            elif kind == 'd':
                c.execute(delete, rec[0] if isinstance(rec[0], list) else (rec[0],))
                count += 1
        if end != count:
            raise Unshared(f'Change file {path} is incomplete.')

    # ---- line files on demand -----------------------------------------------------------------
    def load_files(self, table, names):
        """Copy the line files of names that this PC lacks from the shared folder. Returns how many.

        Files are never dropped here, so a screen that is reading cannot lose them: trim_files() does that later."""
        folder, missing = linefiles.folder(self.home, table), []
        for name in names:
            try:
                if (folder / name).stat().st_mtime < time.time() - 3600:
                    os.utime(folder / name)  # its time says when it was last used
            except FileNotFoundError:
                missing.append(name)
            except OSError:
                pass  # it is there
        done = 0
        with self._lines_lock if missing else nullcontext():
            for name in missing:
                if (folder / name).is_file():
                    continue  # another screen copied it meanwhile
                try:
                    tmp = _get(self._shared_line(table, name), folder, 'get', name.split('.')[0])
                except (OSError, Unshared) as exc:
                    raise Unshared(f'Lines needed here cannot be read from the shared folder {self.root} ({getattr(exc, "strerror", None) or exc}). '
                                   'Try again when the folder can be reached.') from exc
                linefiles.place(tmp, folder / name)
                done += 1
        return done

    def trim_files(self):
        """Drop line files not used for LINE_IDLE days from this PC, then the least recently used beyond LINE_CACHE. Those of uploads in
        the archive go after a day.

        Runs in the background. A file used within LINE_IN_USE is kept, so a screen reading it never loses it, and so is
        one the shared folder does not have. Returns how many were dropped."""
        with self._lines_lock:
            dropped = linefiles.tidy(self.home)[0]
            files, now_, aside = sorted(linefiles.present(self.home), key=lambda f: f[3]), time.time(), linefiles.set_aside(self.home)
            total = sum(f[2] for f in files)
            for table, path, size, used in files:
                keep = used >= now_ - LINE_IDLE and total <= LINE_CACHE and (table, path.name) not in aside
                if used > now_ - LINE_IN_USE or keep or not _exists(self._shared_line(table, path.name)):
                    continue
                try:
                    path.unlink()
                except OSError:  # in use after all
                    continue
                total -= size
                dropped += 1
        return dropped

    def lines_info(self):
        """What this PC holds of the register lines: files here and their size, out of how many shared."""
        named = linefiles.named(self.home)
        here = [f[2] for f in linefiles.present(self.home) if (f[0], f[1].name) in named]
        return dict(loaded=len(here), shared=len(named), mb=round(sum(here) / 1048576), limit_mb=LINE_CACHE // 1048576)

    def line_file(self, table, name):
        """Where a line file can be read without loading it here, for a backup."""
        path = linefiles.folder(self.home, table) / name
        return path if path.is_file() else self._shared_line(table, name)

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
        self._here()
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
                    raise coord.Later('Other PCs kept saving at the same moment. Nothing was changed. Try again.')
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
        self._next_trim = time.monotonic() + 60

        def loop():
            pause = interval
            while not self._stop.wait(pause):
                if self.paused:
                    continue
                try:
                    if self.sync():
                        datastore.give_back()  # a large change of another PC takes memory while it is applied
                    self._maybe_checkpoint()
                    if time.monotonic() >= self._next_trim:
                        self._next_trim = time.monotonic() + 3600
                        self.trim_files()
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

    # ---- forgetting what was deleted ----------------------------------------------------------
    @staticmethod
    def _gone(records):
        """{table: keys} of the rows that a change file deletes. A key is a row number, or the values of the key."""
        out, now_, pk = {}, None, None
        for kind, *rec in records:
            if kind == 'c':
                (now_, _, pk) = rec
            elif kind == 'x':
                out.setdefault(now_, set()).update(map(tuple, rec[0]) if pk else accumulate(rec[0]))
            elif kind == 'd':
                out.setdefault(now_, set()).add(tuple(rec[0]) if isinstance(rec[0], list) else rec[0])
        return out

    def _thin(self, dataset, n, gone, alias):
        """Write change file n again without the rows of gone, which a later one deletes: a PC that still has to apply it ends the same.
        Returns the bytes freed."""
        target, count, left = self.version_path(dataset, n), 0, 0
        with tempfile.TemporaryDirectory() as tmpdir, self._changes(dataset, n) as (header, records):
            local = Path(tmpdir) / 'changes.gz'
            with gzip.open(local, 'wt', encoding='utf-8', compresslevel=6) as f:
                f.write(json.dumps(header, ensure_ascii=False) + '\n')
                keys, key = (), None
                for kind, *rec in records:
                    if kind == 'c':
                        table, cols, pk = rec
                        keys, places = gone.get(table, ()), [cols.index(k) for k in pk] if pk else None
                        name = '_rowid' if '_rowid' in cols else alias.get(table)
                        key = (lambda r, at=places: tuple(r[i] for i in at)) if places else (lambda r, at=cols.index(name): r[at]) if name in cols else None
                    elif kind in ('r', 'b') and keys and key:
                        stay = [r for r in rec[0] if key(r) not in keys]
                        left, rec = left + len(rec[0]) - len(stay), [stay]
                        if not stay:
                            continue
                    elif kind == 'u' and keys and key and key(rec[0]) in keys:
                        left += 1
                        continue
                    if kind == 'end':
                        rec = [count]
                    count += len(rec[0]) if kind in ('r', 'b', 'x') else kind in ('u', 'd')
                    f.write(json.dumps([kind, *rec], ensure_ascii=False) + '\n')
            if not left:
                return 0
            log = self.root / 'log' / dataset / 'parts'
            with gzip.open(io.BytesIO(_retry(target.read_bytes)), 'rt', encoding='utf-8') as f:
                old = json.loads(f.readline()).get('parts') or []
            before = target.stat().st_size + sum((log / _part_name(p)).stat().st_size for p in old)
            new = []
            if local.stat().st_size > PART:
                new, digest, size = _put_parts(local, log)
                with gzip.open(local, 'wt', encoding='utf-8') as f:
                    f.write(json.dumps(dict(header, parts=new, sha256=digest, size=size)) + '\n')
            tmp, _ = _copy(local, target.parent, 'chg')
            try:
                _retry(lambda: os.replace(tmp, target))
            finally:
                tmp.unlink(missing_ok=True)
            names = set(map(_part_name, new))
            for p in old:
                if _part_name(p) not in names:
                    (log / _part_name(p)).unlink(missing_ok=True)
            return max(0, before - target.stat().st_size - sum((log / name).stat().st_size for name in names))

    def forget(self, before, say=lambda text: None):
        """After a deletion: take what it deleted out of the older change files and full copies on the shared folder, where it would stay for good.
        before: {dataset: version} from before it. Returns the bytes freed. What cannot be reached now is left as it is: nothing depends on it."""
        freed = 0
        for dataset, first in before.items():
            with self._lock:
                last = self._info['versions'].get(dataset, first)
            gone = {}
            for n in range(first + 1, last + 1):
                with self._changes(dataset, n) as (_, records):
                    for table, keys in self._gone(records).items():
                        gone.setdefault(table, set()).update(keys)
            if not gone:
                continue
            with closing(datastore.connect(self.home, dataset, readonly=True)) as c:
                alias = {t: _meta(c, t)['alias'] for t in gone if c.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()}
            folder, some = self.root / 'log' / dataset, []
            cut = any(os.scandir(folder / 'parts')) if (folder / 'parts').is_dir() else False
            for shard in sorted(p for p in folder.iterdir() if p.is_dir() and p.name.isdigit()):
                some += [int(x.name[:10]) for x in os.scandir(shard) if re.fullmatch(r'[0-9]{10}\.chg\.gz', x.name) and int(x.name[:10]) <= first and (cut or x.stat().st_size >= SMALL)]
            for i, n in enumerate(sorted(some), 1):
                if not i % 20 or i == 1:
                    say(f'Freeing space on the shared folder: {dataset}, file {i:,} of {len(some):,}')
                try:
                    freed += self._thin(dataset, n, gone, alias)
                except (OSError, Unshared):
                    continue
            say(f'Saving a full copy of the {dataset} data')
            self.checkpoint(dataset, clean=True)
            freed += _drop_copies(self.root / 'snap' / dataset)
        return freed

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
        """Remove files that were never finished (an app stopped while saving) after an hour."""
        cutoff = time.time() - 3600
        folders = [_lines(self.root, t) for t in linefiles.TABLES]
        for dataset in DATASETS:
            with self._lock:
                n = self._info['versions'].get(dataset, 0)
            folders += [self.version_path(dataset, n).parent, self.root / 'log' / dataset / 'parts']
        for folder in folders:
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for name in names:
                if name.startswith('.') and name.endswith('.part'):
                    try:
                        if (folder / name).stat().st_mtime < cutoff:
                            (folder / name).unlink()
                    except OSError:
                        pass
        self._tidy_lines()

    def _tidy_lines(self):
        """Remove line files from the shared folder that no upload names any more: a day old, and seen so for an hour."""
        named, now_, loose = linefiles.named(self.home), time.time(), {}
        for table in linefiles.TABLES:
            try:
                names = os.listdir(_lines(self.root, table))
            except OSError:
                continue
            for name in names:
                if name.endswith('.parquet') and (table, name) not in named:
                    first = loose[table, name] = self._loose.get((table, name), now_)
                    try:
                        path = _lines(self.root, table) / name
                        if first < now_ - 3600 and path.stat().st_mtime < now_ - 86400:
                            path.unlink()
                    except OSError:
                        pass
        self._loose = loose

    def checkpoint(self, dataset, clean=False):
        """Save this PC's copy of dataset to the shared folder, so joining PCs start from it."""
        with tempfile.TemporaryDirectory() as tmpdir:
            local = Path(tmpdir) / f'{dataset}.sqlite'
            with self._apply_lock:
                datastore.snapshot(self.home, dataset, local)
            with closing(datastore.scratch(local)) as c:
                n = state(c)['version']
                strip(c, dataset, clean)
            upload_snapshot(self.root, dataset, local, n, self.ident, self.account, self.pc)
        with self._lock:
            self._info['checkpoint'] = f'{dataset} version {n}, {now()}'
        return n


def _drop_copies(folder):
    """Remove every full copy but the newest one, with the parts only they use. Returns the bytes freed."""
    freed, have = 0, snapshots(folder.parent.parent, folder.name)
    if len(have) < 2:
        return 0
    parts = lambda n: set(map(_part_name, json.loads((folder / f'{n:010d}.json').read_text(encoding='utf-8')).get('parts', ())))
    try:
        keep = parts(have[-1])
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    for n in have[:-1]:
        try:
            for name in parts(n) - keep:
                p = folder / 'parts' / name
                size = p.stat().st_size if p.is_file() else 0
                p.unlink(missing_ok=True)
                freed += size
            (folder / f'{n:010d}.json').unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError):  # in use: _prune() takes it later
            continue
    return freed


def snapshots(root, dataset):
    """Versions of dataset that have a complete full copy in the shared folder, oldest first."""
    try:
        names = os.listdir(Path(root) / 'snap' / dataset)
    except FileNotFoundError:
        return []
    return sorted(int(m[1]) for m in (re.fullmatch(r'([0-9]{10})\.json', x) for x in names) if m)


def upload_snapshot(root, dataset, local, n, ident, account, pc):
    """Publish the full copy local of dataset at version n (the first PC to publish n wins).

    The copy is saved as parts of at most PART bytes in snap/<dataset>/parts/, named by their
    SHA-256 (a part another full copy already has is not copied again), and the version file
    <n>.json listing them is written last.
    """
    folder = Path(root) / 'snap' / dataset
    if _exists(folder / f'{n:010d}.json'):
        return n
    parts, digest, size = _put_parts(local, folder / 'parts', pack=True)
    info = dict(format=FORMAT, app=APP, shared=ident, dataset=dataset, version=n, parts=parts, sha256=digest,
                size=size, account=account, pc=pc, at=now())
    side = _tmp_name(folder, 'json')
    side.write_text(json.dumps(info), encoding='utf-8')
    try:
        publish_file(side, folder / f'{n:010d}.json')
    except FileExistsError:
        pass  # another PC published version n first; its parts are listed there
    finally:
        side.unlink(missing_ok=True)
    _prune(folder)
    return n


def _prune(folder):
    """Keep the newest KEEP_SNAPSHOTS full copies and the parts they use; tidy unfinished files after an hour."""
    keep = snapshots(folder.parent.parent, folder.name)[-KEEP_SNAPSHOTS:]
    if not keep:
        return
    wanted = set()
    for n in keep:
        try:
            info = json.loads((folder / f'{n:010d}.json').read_text(encoding='utf-8'))
            wanted.update(map(_part_name, info['parts']))
        except (OSError, ValueError, KeyError, TypeError):
            return
    cutoff = time.time() - 3600
    for where in (folder, folder / 'parts'):
        try:
            names = os.listdir(where)
        except OSError:
            continue
        for name in names:
            p = where / name
            m = re.fullmatch(r'([0-9]{10})\.json', name)
            try:
                if where == folder and m and int(m[1]) < keep[0]:
                    p.unlink()
                elif where != folder and not name.startswith('.') and name not in wanted \
                        and p.stat().st_mtime < cutoff:
                    p.unlink()  # a part no kept copy uses (an hour old, so not one being saved now)
                elif name.startswith('.') and name.endswith('.part') and p.stat().st_mtime < cutoff:
                    p.unlink()
            except OSError:
                pass


def download(root, ident, home, dataset, *, app=None, progress=None):
    """Copy the latest full copy of dataset from the shared folder into home. Returns its version.

    Parts already fetched by an interrupted download are kept in home and not fetched again."""
    folder = Path(root) / 'snap' / dataset
    versions = snapshots(root, dataset)
    if not versions:
        raise Unshared(f'The shared folder has no full copy of the {dataset} data.')
    n = versions[-1]
    info = json.loads(_retry(lambda: (folder / f'{n:010d}.json').read_text(encoding='utf-8')))
    if info.get('shared') != ident or not fits(info.get('app'), app):
        raise Unshared(f'The full copy of the {dataset} data in the shared folder was made by another version of the app. '
                       'Use the same version of the app on every PC.')
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    stage = home / f'.download-{dataset}'
    if info.get('parts'):
        tmp = _tmp_name(home, dataset)
        digest = _join_parts(folder / 'parts', info['parts'], tmp, stage, progress, f'Downloading the {dataset} data')
    else:  # a full copy in one file (made by the previous version, read when converting)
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
        shutil.rmtree(stage, ignore_errors=True)
    finally:
        tmp.unlink(missing_ok=True)
    return n


# ---- sharing and joining -----------------------------------------------------------------------
def replica_home(base, ident):
    return Path(base) / ident[:12]


def ready(home, ident, app=None):
    """True when home holds a complete copy of shared workspace ident this version can use (app: only of that earlier version)."""
    for dataset in DATASETS:
        p = datastore.path(home, dataset)
        if not p.is_file():
            return False
        try:
            with closing(datastore.scratch(p, readonly=True)) as c:
                st = state(c)
        except sqlite3.Error:
            return False
        if not st or st['shared'] != ident or not fits(st['app'], app):
            return False
    return True


def share(home, root, *, replica_base=None, account=None, pc=None, progress=None, ident=None, earlier=(), beside=()):
    """Make the local workspace at home the shared workspace in root (an empty folder, or one used only for locks).

    The local workspace is not changed: its databases are copied, prepared for sharing and saved
    to root as version 0 with the uploaded originals, generation runs and receivables files. When
    replica_base is given, the same copies become this PC's replica, so it need not download
    them again. The marker file is written last, so a half-prepared folder is never joined.
    Returns the shared workspace's id. earlier: folders of earlier years, whose line files are read there and not copied.
    beside: names that may be in root already.
    """
    home, root = Path(home), Path(root)
    account = account or getpass.getuser()
    pc = pc or socket.gethostname()
    say = progress or (lambda text: None)
    if not root.is_dir():
        raise Unshared(f'{root} does not exist or cannot be reached.')
    if marker(root) is not None:
        raise Unshared(f'{root} already holds a shared workspace.')
    left = [p.name for p in root.iterdir() if p.name not in ('coord', 'log', 'snap', 'lines', *AREAS, *beside) and not p.name.startswith('.')]
    if left:
        raise Unshared(f'{root} holds other files ({", ".join(sorted(left)[:3])}). Choose an empty folder, or one used only for locks.')
    for name in ('log', 'snap'):
        if any((root / name).rglob('*.json')) or any((root / name).rglob('*.gz')):
            raise Unshared(f'{root} holds an unfinished shared workspace ({name} folder). Remove the log and snap folders first.')
    probe(root)
    ident = ident or uuid.uuid4().hex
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
                    install(c, ident)
                strip(c, dataset)
                if c.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise Unshared(f'The copy of the {dataset} data failed its check. Nothing was shared.')
                files = [(t, x[2]) for t in linefiles.TABLES for x in linefiles.listed(c, t, archives=True)
                         if (linefiles.folder(home, t) / x[2]).is_file() or not any((Path(f) / linefiles.FOLDER / t / x[2]).is_file() for f in earlier)]
            for i, (table, name) in enumerate(files, 1):
                say(f'Saving the register lines to the shared folder, file {i} of {len(files)}')
                put_file(_lines(root, table) / name, linefiles.folder(home, table) / name)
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


def join(root, home, ident, *, progress=None, app=None):
    """Fill home with the latest full copies of shared workspace ident in root (line files come later, when needed)."""
    say = progress or (lambda text: None)
    for dataset in DATASETS:
        say(f'Downloading the {dataset} data')
        download(root, ident, home, dataset, app=app, progress=say)
