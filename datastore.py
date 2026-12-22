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
"""
import sqlite3
import threading
from collections import Counter
from pathlib import Path

# name -> (file name, seconds to wait for a busy file, write-ahead log)
DATASETS = {
    'inputs': ('pilot.sqlite', 10, True),
    'pool': ('exception_pool.sqlite', 15, True),
    'access': ('workspace-access.sqlite', 15, False),
}
FILES = tuple(v[0] for v in DATASETS.values())

_counts = Counter()
_counts_lock = threading.Lock()


def _count(key):
    with _counts_lock:
        _counts[key] += 1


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


def is_workspace(folder):
    """True when folder holds at least one Project 17029 database."""
    return any((Path(folder) / f).is_file() for f in FILES)


def connect(home, name, *, readonly=False):
    """Open dataset name of the workspace at home, with the app's standard settings.

    Rows come back as sqlite3.Row and foreign keys are enforced. readonly=True opens an
    existing file without the ability to change it, which is what reports, measurement
    and backups use.
    """
    file, timeout, wal = _spec(name)
    target = Path(home) / file
    if readonly:
        if not target.is_file():
            raise ValueError(f'{file} was not found in {home}.')
        c = sqlite3.connect(target.resolve().as_uri() + '?mode=ro', uri=True, timeout=timeout)
    else:
        Path(home).mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(target, timeout=timeout)
    _count((name, 'read' if readonly else 'write'))
    try:
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        if readonly:
            c.execute('PRAGMA query_only=ON')
        elif wal:
            c.execute('PRAGMA journal_mode=WAL')
        return c
    except Exception:
        c.close()
        raise


def attach(c, home, name, alias):
    """Attach dataset name of the same workspace to connection c under alias."""
    if not alias.isidentifier():
        raise ValueError('Invalid attachment name.')
    c.execute(f'ATTACH DATABASE ? AS {alias}', (str(path(home, name)),))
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


def scratch(file, *, readonly=False):
    """A private working database outside the workspace (session results, staging). Never shared."""
    file = Path(file)
    _count(('scratch', 'read' if readonly else 'write'))
    if readonly:
        return sqlite3.connect(file.resolve().as_uri() + '?mode=ro', uri=True)
    return sqlite3.connect(file)


class _closing:
    def __init__(self, c):
        self.c = c

    def __enter__(self):
        return self.c

    def __exit__(self, *exc):
        self.c.close()
