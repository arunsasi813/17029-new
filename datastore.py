"""The one data-access layer: every workspace database is opened here.

Phase 1 of the multi-user architecture plan. Storage is still one SQLite file per dataset in
the local data folder; what changes is that file names, connection settings, attachments,
read-only snapshots and private scratch databases all live in this module. Later phases
replace a dataset's storage here (Parquet with a catalog, or a database server) without
hunting for connection code across the modules. test_datastore.py fails if any other module
opens or attaches a SQLite file directly.

Datasets:
  inputs  pilot.sqlite             registered input files, CCD lines, intake scopes, Paid Seat, references
  pool    exception_pool.sqlite    pool lines, releases, reconciliations, IDs, saved reports, audit
  access  workspace-access.sqlite  groups, users and the access audit
  inputs/ (folder)                 Parquet copies of OF, SLP and CCD lines, read through DuckDB (inputs.py)

File areas beside the databases (uploaded originals, generation runs, receivables files) are
reached through area(). On a shared workspace (phase 4, replica.py) they live in the shared
folder, and the databases are this PC's private copy whose commits are published there.
"""
import ctypes
import errno
import functools
import gc
import gzip
import hashlib
import io
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from contextlib import contextmanager, nullcontext
from pathlib import Path

import stopping

# name -> (file name, seconds to wait for a busy file, write-ahead log)
DATASETS = {
    'inputs': ('pilot.sqlite', 10, True),
    'pool': ('exception_pool.sqlite', 15, True),
    'access': ('workspace-access.sqlite', 15, False),
}
FILES = tuple(v[0] for v in DATASETS.values())
LINES = 'inputs'  # Parquet copies of input lines (phase 2), see inputs.py

_counts = Counter()
_saves = Counter()  # (home, dataset): saves since the app started
_counts_lock = threading.Lock()


_fence = threading.local()
_sharings = []  # replica.Sharing objects: the shared workspaces this process works on (tests use two)
_staff = {}  # workspace of a closed year -> that of the current one, see staff_of()
_earlier = {}  # workspace -> folders of the years before it, see follow()
AREAS = ('objects', 'exception-runs', 'receivables-input', 'saved-reports', 'uploaded-files', 'attachments')


def share_with(sharing):
    """Publish commits of the workspace copy sharing covers (a replica.Sharing); None stops all."""
    if sharing is None:
        _sharings.clear()
    elif sharing not in _sharings:
        _sharings.append(sharing)


def unshare(sharing):
    if sharing in _sharings:
        _sharings.remove(sharing)


def sharing(home):
    """The replica.Sharing that covers the workspace at home, or None for a local workspace."""
    for s in list(_sharings):
        if s.covers(home):
            return s
    return None


def need_files(home, table, names):
    """Before reading line files (linefiles.py): on a shared workspace, copy those this PC does not hold yet
    from the shared folder. A local workspace holds them all already."""
    s = sharing(home)
    if s is not None:
        s.load_files(table, names)


def area(home, name):
    """Folder of file area name: in the shared folder on a shared workspace, else in home."""
    if name not in AREAS:
        raise ValueError(f'Unknown file area {name!r}.')
    s = sharing(home)
    return s.area(name) if s else Path(home) / name


def follow(home, folders):
    """The workspace at home goes on from earlier ones (years.py): what it names and does not hold itself is read in these folders,
    the latest year first. Each has the file areas and lines/ as a workspace or a shared folder has them."""
    _earlier[_key(home)] = [Path(f) for f in folders]


def staff_of(home, now):
    """Who may do what in the workspace at home is what the workspace of the current year, now, says."""
    if _key(home) == _key(now):
        _staff.pop(_key(home), None)
    else:
        _staff[_key(home)] = Path(now)


def earlier(home):
    """The folders of the earlier years of a workspace."""
    return _earlier.get(_key(home), [])


def _key(home):
    """One text for a folder, however it is written: a mapped drive, a short 8.3 name and a link lead to the same folder."""
    return _real(os.path.abspath(home))


@functools.lru_cache(maxsize=256)
def _real(path):
    return os.path.normcase(os.path.realpath(path))


def stored(home, name, file):
    """Where a file of an area is: of this workspace, or of an earlier year it goes on from. Its own place when it is nowhere."""
    own = area(home, name) / file
    if not own.is_file():
        for folder in earlier(home):
            if (folder / name / file).is_file():
                return folder / name / file
    return own


def place(src, dst):
    """Move the finished file src to dst, also onto another drive such as the shared folder.

    Others never see a half-copied file: across drives the copy goes to a temporary name in
    dst's folder first and is renamed when complete.
    """
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(src, dst)
        return dst
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, 'winerror', None) != 17:  # 17: not the same device
            raise
    tmp = dst.with_name(f'.{dst.name}.{uuid.uuid4().hex[:8]}.part')
    try:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    src.unlink(missing_ok=True)
    return dst


PACKED = b'\x1f\x8b'  # the first bytes of a gzip file; no text input or .xlsx starts with them


def keep(src, dst):
    """Archive the finished upload src as dst: text files compressed (about a tenth of the size), others as they are.

    dst is named by the SHA-256 of the original bytes, which open_text() and read_original() give back.
    """
    src, dst = Path(src), Path(dst)
    with open(src, 'rb') as f:
        head = f.read(2)
    if head in (PACKED, b'PK'):
        return place(src, dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f'.{dst.name}.{uuid.uuid4().hex[:8]}.part')
    try:
        with open(src, 'rb') as a, open(tmp, 'wb') as out, gzip.GzipFile('', 'wb', 4, out, 0) as b:
            shutil.copyfileobj(a, b, 1024 * 1024)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    src.unlink(missing_ok=True)
    return dst


def _size(n):
    return f'{n / 1048576:,.0f} MB' if n >= 1048576 else 'less than 1 MB'


def fits(home, path, size=None):
    """The size of a file that is to be loaded. There is no limit to it. Refused is an empty file, and one the drives have no room for:
    at the least a work copy is written in the data folder and the untouched original where the originals are kept."""
    path = Path(path)
    size, need = path.stat().st_size if size is None else size, {}
    if not size:
        raise ValueError(f'{path.name} is empty.')
    for folder in (Path(home), area(home, 'uploaded-files')):
        try:
            while not folder.is_dir() and folder != folder.parent:
                folder = folder.parent
            drive, free = os.stat(folder).st_dev, shutil.disk_usage(folder).free
        except OSError:  # nobody can say: then the load itself does
            continue
        need[drive] = need.get(drive, 0) + size
        if free < need[drive]:
            raise ValueError(f'{path.name} has {_size(size)}. Loading it needs at least {_size(need[drive])} free on the drive of {folder}, and {_size(free)} is free. Nothing was loaded.')
    return size


def full(exc):
    """What to say when a step ended because the drive or the memory was full, else ''."""
    text = str(exc).casefold()
    if isinstance(exc, MemoryError) or type(exc).__name__ == 'OutOfMemoryException' and 'temp_directory' not in text and 'disk' not in text:
        return 'This PC ran out of memory, so nothing was saved. Close other programs and try again.'
    if (isinstance(exc, OSError) and (exc.errno == errno.ENOSPC or getattr(exc, 'winerror', None) in (39, 112)) or getattr(exc, 'sqlite_errorcode', None) == sqlite3.SQLITE_FULL
            or type(exc).__module__.startswith(('duckdb', '_duckdb')) and any(x in text for x in ('no space left', 'not enough space', 'max_temp_directory_size'))):
        return 'The drive is full, so nothing was saved. Make room on the drive with the data folder, and on the one with the shared folder, and try again.'
    return ''


def is_packed(path):
    with open(path, 'rb') as f:
        return f.read(2) == PACKED


def read_original(path):
    """The original bytes of an archived file as a binary stream, whether it is stored compressed or not."""
    return gzip.open(path, 'rb') if is_packed(path) else open(path, 'rb')


def open_text(path, encoding='utf-8-sig', newline=''):
    """An archived original or a run file as text, whether it is stored compressed or not."""
    return io.TextIOWrapper(io.BufferedReader(read_original(path), 1024 * 1024), encoding=encoding, newline=newline)


def run_file(folder, name):
    """A file of a generation run: compressed (name.gz) as this version writes it, or plain from an older one."""
    packed = Path(folder) / (name + '.gz')
    return packed if packed.is_file() else Path(folder) / name


def write_run(folder, name):
    """Open a run file for writing lines of text, compressed."""
    return gzip.open(Path(folder) / (name + '.gz'), 'wt', compresslevel=4, encoding='utf-8', newline='\n')


@contextmanager
def fenced(check):
    """While active, every commit on this thread first calls check(), which raises to refuse it.

    coord_ops uses this so a write made under a lock is saved only if the lock is still held at
    the moment of saving (the fencing check of the architecture plan). The refused transaction is
    rolled back.
    """
    before = getattr(_fence, 'checks', ())
    _fence.checks = (*before, check)
    try:
        yield
    finally:
        _fence.checks = before


def _before_commit():
    for check in getattr(_fence, 'checks', ()):
        check()


class _Connection(sqlite3.Connection):
    """A connection whose commits pass the fencing checks of the current thread."""

    def commit(self):
        with self._saving():
            if self.in_transaction:
                self._checked()
            super().commit()
        self._saved()

    def executescript(self, script):
        with self._saving():
            if self.in_transaction:  # executescript commits a pending transaction first
                self._checked()
            return super().executescript(script)

    def __exit__(self, kind, value, tb):
        try:
            with self._saving() if kind is None else nullcontext():
                if kind is None and self.in_transaction:
                    self._checked()
                out = super().__exit__(kind, value, tb)
        except stopping.Stopped:
            self.rollback()
            raise
        self._saved(kind is None)
        return out

    def _saving(self):
        """A save of a job that is to stop is refused, and one that has begun is not cut in half (stopping.py)."""
        return stopping.commit() if self.in_transaction and not self._applying else nullcontext()

    _seen = 0

    def _saved(self, kept=True):
        """Count the saves of this app, for version()."""
        if self._dataset and self.total_changes != self._seen:
            self._seen = self.total_changes
            if kept:  # not taken back
                stopping.saved()
            with _counts_lock:
                _saves[self._home, self._dataset] += 1

    _home = None
    _replica = None
    _dataset = None
    _applying = False  # applying other PCs' changes (replica.py): not this thread's write, so not fenced

    def _checked(self):
        try:
            if not self._applying:
                _before_commit()
            if self._replica is not None:
                self._replica.before_commit(self, self._dataset)
        except BaseException:
            self.rollback()
            raise


def _count(key):
    with _counts_lock:
        _counts[key] += 1


def engines():
    """How many DuckDB engines were opened so far."""
    return _counts['lines', 'engine']


def counts():
    """How often each dataset was opened, by mode, since the app started (for measurement)."""
    with _counts_lock:
        return dict(_counts)


def _spec(name):
    try:
        return DATASETS[name]
    except KeyError:
        raise ValueError(f'Unknown dataset {name!r}.') from None


def path(home, name):
    return Path(home) / _spec(name)[0]


def exists(home, name):
    return path(home, name).is_file()


def lines_folder(home):
    """Folder holding the Parquet line files of a workspace."""
    return Path(home) / LINES


def _quarter_of_memory():
    try:
        if os.name == 'nt':
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong), ('total', ctypes.c_ulonglong),
                            ('free', ctypes.c_ulonglong), ('page_total', ctypes.c_ulonglong), ('page_free', ctypes.c_ulonglong),
                            ('virtual_total', ctypes.c_ulonglong), ('virtual_free', ctypes.c_ulonglong), ('extended', ctypes.c_ulonglong)]
            status = Status(); status.length = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            total = status.total
        else:
            total = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
        return max(512, total // 4 // 1048576)
    except (AttributeError, OSError, ValueError):
        return 2048


def duck(temp=None):
    """A private DuckDB engine for reading and writing Parquet. Never downloads extensions.

    Memory is capped at a quarter of the PC's RAM; larger sorts spill to temp. What it reads from files it does not keep:
    the system caches files anyway, and a second copy took hundreds of megabytes.
    """
    import duckdb
    config = {'autoinstall_known_extensions': False, 'autoload_known_extensions': False, 'enable_external_file_cache': False,
              'threads': max(1, min(4, os.cpu_count() or 1)), 'memory_limit': f'{_quarter_of_memory()}MB'}
    if temp:
        Path(temp).mkdir(parents=True, exist_ok=True)
        config['temp_directory'] = str(temp)
    _count(('lines', 'engine'))
    return stopping.watch(duckdb.connect(':memory:', config=config))


OWN = 'project17029-run-'  # begins the names of the temporary folders of a run of the app


def own_folder(name):
    """A temporary folder for as long as the app runs. A run that is ended by force leaves its folders behind: they go once nothing was
    written to them for three days."""
    for old in Path(tempfile.gettempdir()).glob(OWN + '*'):
        try:
            if old.stat().st_mtime < time.time() - 3 * 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:  # gone meanwhile
            pass
    return tempfile.TemporaryDirectory(prefix=f'{OWN}{name}-', ignore_cleanup_errors=True)


def give_back():
    """Hand memory that is free again back to the system. Without this, Python and the C library keep much of what a step with many
    lines took for the next one, and the PC lacks it for other programs. Takes a few hundredths of a second; the app does it when idle."""
    # DuckDB's binding looks up names it makes anew each time. Python's attribute cache holds on to them, and each one,
    # made while a step used much memory, keeps a whole block of 1 MB from being returned.
    clear = getattr(sys, '_clear_internal_caches', None) or getattr(sys, '_clear_type_cache', None)  # from Python 3.13; before
    if clear:
        clear()
    gc.collect()
    try:
        if os.name == 'nt':
            k = ctypes.WinDLL('kernel32')
            k.HeapSetInformation.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t)
            k.GetProcessHeap.restype = ctypes.c_void_p
            k.HeapCompact.argtypes, k.HeapCompact.restype = (ctypes.c_void_p, ctypes.c_uint32), ctypes.c_size_t
            optimize = (ctypes.c_uint32 * 2)(1, 0)  # HEAP_OPTIMIZE_RESOURCES_INFORMATION: version, flags
            k.HeapSetInformation(None, 3, optimize, ctypes.sizeof(optimize))  # of every heap in the process
            k.HeapCompact(k.GetProcessHeap(), 0)
        else:
            ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):  # another C library: it keeps what it keeps
        pass


def version(home, name):
    """A name for the state of a database: another one after every save, by this app or by another window that has it open."""
    marks = []
    for file in (path(home, name), path(home, name).with_name(path(home, name).name + '-wal')):
        try:
            s = file.stat()
            marks.append((s.st_size, s.st_mtime_ns) if s.st_size else 0)
        except OSError:
            marks.append(0)
    with _counts_lock:
        marks.append(_saves[str(home), name])
    return hashlib.sha256(repr(marks).encode()).hexdigest()[:20]


def is_workspace(folder):
    """True when folder holds at least one Project 17029 database."""
    return any((Path(folder) / f).is_file() for f in FILES)


def connect(home, name, *, readonly=False, publish=True):
    """Open dataset name of the workspace at home, with the app's standard settings.

    Rows come back as sqlite3.Row and foreign keys are enforced. readonly=True opens an
    existing file without the ability to change it, which is what reports, measurement
    and backups use. On a shared workspace each commit is published to the shared folder
    first (publish=False is only for applying other PCs' changes, in replica.py).
    """
    file, timeout, wal = _spec(name)
    if name == 'access' and publish:  # sharing itself (publish=False) always means the copy it looks after
        home = _staff.get(_key(home), home)
    target = Path(home) / file
    if readonly:
        if not target.is_file():
            raise ValueError(f'{file} was not found in {home}.')
        c = sqlite3.connect(target.resolve().as_uri() + '?mode=ro', uri=True, timeout=timeout, factory=_Connection)
    else:
        Path(home).mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(target, timeout=timeout, factory=_Connection)
    _count((name, 'read' if readonly else 'write'))
    try:
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA cache_size=-16000')  # 16 MB at most: with SQLite's 2 MB, a save of many lines reads the indexes again and again
        if readonly:
            c.execute('PRAGMA query_only=ON')
        elif wal:
            c.execute('PRAGMA journal_mode=WAL')
        if not readonly and publish:
            c._replica, c._dataset = sharing(home), name
        elif not readonly:
            c._applying, c._dataset = True, name
        c._home = str(home)
        return stopping.watch(c) if publish else c
    except Exception:
        c.close()
        raise


def prepared(home, name, setup):
    """connect(), then setup(c) for schema and upgrades; if setup fails the connection is closed first.

    A connection that is never returned would stay open until garbage collection (sqlite3 holds a
    reference cycle with its statement cache), and on Windows an open file cannot be replaced.
    """
    c = connect(home, name)
    try:
        setup(c)
    except BaseException:
        c.close()
        raise
    return c


def attach(c, home, name, alias, *, readonly=False):
    """Attach dataset name of the same workspace to connection c under alias.

    readonly=True needs a connection opened with readonly=True (it reads URIs)."""
    if not alias.isidentifier():
        raise ValueError('Invalid attachment name.')
    target = path(home, name)
    if readonly:
        if not target.is_file():
            raise ValueError(f'{target.name} was not found in {home}.')
        c.execute(f'ATTACH DATABASE ? AS {alias}', (target.resolve().as_uri() + '?mode=ro',))
    else:
        c.execute(f'ATTACH DATABASE ? AS {alias}', (str(target),))
    _count((name, 'attach'))
    return c


def snapshot(home, name, dest):
    """Copy a consistent snapshot of dataset name to dest and check its integrity. Returns dest."""
    dest = Path(dest)
    with _closing(connect(home, name, readonly=True)) as origin, _closing(sqlite3.connect(dest)) as copy:
        origin.backup(copy)
        if copy.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('Backup database failed integrity validation.')
    return dest


class _Scratch(sqlite3.Connection):
    """Can be told to give up (stopping.py)."""


def scratch(file, *, readonly=False):
    """A private working database outside the workspace (session results, staging). Never shared."""
    file = Path(file)
    _count(('scratch', 'read' if readonly else 'write'))
    if readonly:
        return stopping.watch(sqlite3.connect(file.resolve().as_uri() + '?mode=ro', uri=True, factory=_Scratch))
    return stopping.watch(sqlite3.connect(file, factory=_Scratch))


class _closing:
    def __init__(self, c):
        self.c = c

    def __enter__(self):
        return self.c

    def __exit__(self, *exc):
        self.c.close()
