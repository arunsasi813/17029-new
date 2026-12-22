"""Settings > Storage: what takes space, compressing stored files, and removing old drafts.

A generated draft that was never released is only a working copy: the same inputs give it again.
Drafts used by a monthly release are never offered. Nothing is removed without an administrator
confirming the count shown on the screen.
"""
import re
import shutil
import time
from contextlib import closing
from pathlib import Path

import compact
import datastore
import pool

RUN = re.compile(r'[0-9a-f]{32}')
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


def status(home, days=KEEP_DAYS):
    home, days = Path(home), _days(days)
    shared = bool(datastore.sharing(home))
    where = 'shared folder' if shared else 'data folder'
    rows = []
    for title, note, paths in (
        ('Databases', 'data folder', [datastore.path(home, n) for n in ('inputs', 'pool', 'access') if datastore.exists(home, n)]),
        ('Uploaded files (archive)', where, [datastore.area(home, 'objects'), datastore.area(home, 'receivables-input')]),
        ('Generated runs', where, [datastore.area(home, 'exception-runs')]),
        ('Input line files', 'data folder', [home / 'inputs']),
        ('Backups made before upgrades', 'data folder', [home / 'backups']),
    ):
        found = [_size(p) for p in paths]
        rows.append([title, note, sum(f[0] for f in found), sum(f[1] for f in found)])
    loose = compact.loose(datastore.area(home, 'objects'), datastore.area(home, 'exception-runs'))
    drafts = _drafts(home, days)
    return dict(rows=rows, total=sum(r[3] for r in rows), days=days,
                loose=len(loose), loose_bytes=sum(p.stat().st_size for p, _, _ in loose),
                drafts=len(drafts), drafts_bytes=sum(n for _, n in drafts))


def _days(value):
    if not str(value).isdigit() or not 1 <= int(value) <= 3650:
        raise ValueError('Enter a number of days from 1 to 3650.')
    return int(value)


def pack(home, say=lambda text: None):
    count, before, after = compact.pack_files(datastore.area(home, 'objects'), datastore.area(home, 'exception-runs'), say)
    return dict(files=count, before=before, after=after)


def clean(home, days, expected, say=lambda text: None):
    """Remove the unreleased drafts older than days; expected is the count the administrator confirmed."""
    drafts = _drafts(home, _days(days))
    if len(drafts) != int(expected):
        raise ValueError('The list of old drafts changed. Check the storage again before removing.')
    freed = 0
    for i, (folder, size) in enumerate(drafts, 1):
        say(f'Removing draft {i} of {len(drafts)}')
        shutil.rmtree(folder)
        freed += size
    return dict(removed=len(drafts), freed=freed)
