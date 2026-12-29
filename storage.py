"""Settings > Storage: what takes space, compressing stored files, and removing old drafts and upgrade backups.

A generated draft that was never released is only a working copy: the same inputs give it again.
Drafts used by a monthly release are never offered. The backups are the copies the app made by itself
before a one-time upgrade; other files in the backups folder are left alone. Nothing is removed without an administrator
confirming the count shown on the screen.
"""
import re
import shutil
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import attachments
import closed
import compact
import dashboard
import datastore
import linefiles
import originals
import other_subs
import pool
import prepared
import register_values

RUN = re.compile(r'[0-9a-f]{32}')
BACKUP = re.compile(r'before-(?:2-decimals|compact|restore|delete-FY[0-9]{4}-[0-9]{2})-([0-9]{8}-[0-9]{6})(?:\.zip)?')  # made by amounts.py, compact.py and restore.py
KEEP_DAYS = 30


def _size(path):
    path = Path(path)
    if path.is_file():
        return 1, path.stat().st_size
    count = total = 0
    for p in path.rglob('*') if path.is_dir() else ():
        try:
            if p.is_file():
                count, total = count + 1, total + p.stat().st_size
        except OSError:
            continue
    return count, total


def _drafts(home, days):
    """(folder, bytes) of generated runs older than days that no monthly release used."""
    with closing(pool.db(home)) as c:
        used = {r[0] for r in c.execute('SELECT run FROM release UNION SELECT run FROM variance_release')}
    before, out = time.time() - days * 86400, []
    folder = datastore.area(home, 'exception-runs')
    for p in sorted(folder.iterdir()) if folder.is_dir() else ():
        if not RUN.fullmatch(p.name) or p.name in used or not p.is_dir():
            continue
        made = p / 'summary.json'  # never rewritten; the folder's own time changes when its files are compressed
        if (made if made.is_file() else p).stat().st_mtime < before:
            out.append((p, _size(p)[1]))
    return out


def _backups(home, days):
    """(folder or ZIP, bytes) of the copies made before one-time upgrades and before a restore that are older than days."""
    folder, out = Path(home) / 'backups', []
    before = (datetime.now() - timedelta(days=days)).strftime('%Y%m%d-%H%M%S')  # the name says when it was made
    for p in sorted(folder.iterdir()) if folder.is_dir() else ():
        found = BACKUP.fullmatch(p.name)
        if found and not p.is_symlink() and p.is_dir() != (p.suffix == '.zip') and found[1] < before:
            out.append((p, _size(p)[1]))
    return out


def _archived(home):
    """(files, bytes) of the line files that nothing reads because their month is in the archive (archive.py)."""
    found = []
    for dataset in ('inputs', 'pool'):
        if datastore.exists(home, dataset):
            with closing(datastore.connect(home, dataset, readonly=True)) as c:
                found += linefiles.rows_of(c, f'SELECT count(*),coalesce(sum(f.bytes),0) FROM main.{linefiles.CATALOG} f JOIN main.{linefiles.ARCHIVE} a ON a.tbl=f.tbl AND a.file=f.file', ())
    return sum(r[0] for r in found), sum(r[1] for r in found)


def status(home, days=KEEP_DAYS, earlier=()):
    """earlier: where closed years have what was prepared for Document 360."""
    home, days = Path(home), _days(days)
    shared = bool(datastore.sharing(home))
    where = 'shared folder' if shared else 'data folder'
    rows = []
    for title, note, paths in (
        ('Databases', 'data folder', [datastore.path(home, n) for n in ('inputs', 'pool', 'access') if datastore.exists(home, n)]),
        ('Uploaded files, untouched for downloading', where, [datastore.area(home, originals.FOLDER)]),
        ('Uploaded files the app works with', where, [datastore.area(home, 'objects'), datastore.area(home, 'receivables-input')]),
        ('Generated runs', where, [datastore.area(home, 'exception-runs')]),
        ('Reports saved as on a date', where, [datastore.area(home, 'saved-reports')]),
        ('Attachments of issue groups, lines and documents', where, [datastore.area(home, 'attachments')]),
        ('Register lines (LG, RAF, EMD, Paid Seat, Reissue, CCD)', 'data folder', [linefiles.folder(home, t) for t in linefiles.TABLES if t not in (closed.TABLE, register_values.TABLE, other_subs.TABLE)]),
        ('Computed register values', 'data folder', [linefiles.folder(home, t) for t in (register_values.TABLE, other_subs.TABLE)]),
        ('Closed lines of the Offset Pool', 'data folder', [linefiles.folder(home, closed.TABLE)]),
        ('Input line files', 'data folder', [home / 'inputs']),
        ('Open lines kept for the Dashboard', 'data folder', [home / dashboard.FOLDER]),
        ('Backups made before upgrades and restores', 'data folder', [home / 'backups']),
    ):
        found = [_size(p) for p in paths]
        rows.append([title, note, sum(f[0] for f in found), sum(f[1] for f in found)])
    made = prepared.size(home, earlier)
    if made[0]:
        rows.append(['Document 360, prepared in advance', where, *made])
    away = _archived(home)
    if away[0]:
        rows.append(['Of these: line files in the archive', 'counted above', *away])
    loose = compact.loose(datastore.area(home, 'objects'), datastore.area(home, 'exception-runs'))
    drafts, backups = _drafts(home, days), _backups(home, days)
    return dict(rows=rows, total=sum(r[3] for r in rows if r[1] != 'counted above'), days=days,
                loose=len(loose), loose_bytes=sum(p.stat().st_size for p, _, _ in loose),
                originals=originals.months(home), drafts=len(drafts), drafts_bytes=sum(n for _, n in drafts),
                prepared=dict(files=made[0], bytes=made[1], on=prepared.on(home)), backups=len(backups), backups_bytes=sum(n for _, n in backups))


def _days(value):
    if not str(value).isdigit() or not 1 <= int(value) <= 3650:
        raise ValueError('Enter a number of days from 1 to 3650.')
    return int(value)


def pack(home, say=lambda text: None):
    count, before, after = compact.pack_files(datastore.area(home, 'objects'), datastore.area(home, 'exception-runs'), say)
    return dict(files=count, before=before, after=after)


def clean(home, days, expected, say=lambda text: None, what='drafts'):
    """Remove the unreleased drafts, or the upgrade backups, older than days; expected is the count the administrator confirmed."""
    if what not in ('drafts', 'backups'):
        raise ValueError('Choose drafts or backups.')
    found = (_drafts if what == 'drafts' else _backups)(home, _days(days))
    if len(found) != int(expected):
        raise ValueError(f'The list of old {what} changed. Check the storage again before removing.')
    freed = 0
    for i, (folder, size) in enumerate(found, 1):
        say(f'Removing {what[:-1]} {i} of {len(found)}')
        folder.unlink() if folder.is_file() else shutil.rmtree(folder)
        freed += size
    freed += attachments.tidy(home)[1]  # files nothing is attached to any more
    return dict(removed=len(found), freed=freed)
