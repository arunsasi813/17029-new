"""The uploaded files as they came, for downloading them again and for nothing else.

Every upload that was saved leaves a copy, byte for byte and with its own name, in the file area uploaded-files, in a folder for the month
it was uploaded in: uploaded-files/2026-12/<first 16 of its SHA-256>/<name>. The app never reads these copies for its work; it has its own
in objects. So an administrator can clear a month at any time to make room (Settings > Storage).

The table original_file says what they are. It is in the database the upload was saved in, so that the copy and the upload are saved together
or not at all. ref: the ID of the file in its register, '' for a list or a workbook that is in none.
"""
import getpass
import hashlib
import os
import shutil
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

import datastore

FOLDER = 'uploaded-files'
TABLE = 'original_file'
LONGEST = 120  # characters of a name in the folder; the whole name is in the table
# Where the app's own copy of a registered file is found when there is no untouched one: it gives back the same bytes.
OWN = {**dict.fromkeys(('OF', 'SLP', 'CCD', 'Exchange IT'), ('files', 'role')), **dict.fromkeys(('LG', 'RAF'), ('ref_upload', 'role')), 'EMD': ('emd_file', ''), 'Paid Seat': ('paid_file', '')}
CHUNK = 1024 * 1024


def _schema(c):
    c.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY, month TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL DEFAULT '', name TEXT NOT NULL,
        path TEXT NOT NULL, bytes INTEGER NOT NULL, sha TEXT NOT NULL, actor TEXT NOT NULL, at TEXT DEFAULT CURRENT_TIMESTAMP, cleared TEXT)""")


def _short(name):
    """A name that fits into a path of Windows, with its ending."""
    stem, ext = os.path.splitext(name)
    return name if len(name) <= LONGEST else stem[:LONGEST - len(ext[:12])] + ext[:12]


def keep(c, home, path, kind, ref='', actor='', name=''):
    """Within the save of an upload (c is its transaction): keep the file as it is."""
    path = Path(path)
    name = (name or path.name).replace('\\', '/').split('/')[-1]
    now = datetime.now()
    area = datastore.area(home, FOLDER)
    folder = area / now.strftime('%Y-%m')
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f'.{uuid.uuid4().hex[:12]}.part'
    digest, size = hashlib.sha256(), 0
    try:
        with open(path, 'rb') as a, open(tmp, 'wb') as b:
            while block := a.read(CHUNK):
                digest.update(block)
                size += len(block)
                b.write(block)
        sha = digest.hexdigest()
        own = folder / sha[:16]
        there = [p for p in own.iterdir() if p.is_file() and p.stat().st_size == size] if own.is_dir() else []
        if there:
            target = there[0]  # the same file came before in this month
        else:
            own.mkdir(exist_ok=True)
            target = own / _short(name)
            os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    _schema(c)
    c.execute(f'INSERT INTO {TABLE}(month,kind,ref,name,path,bytes,sha,actor) VALUES(?,?,?,?,?,?,?,?)',
              (folder.name, kind, str(ref), name, target.relative_to(area).as_posix(), size, sha, actor or getpass.getuser()))


def _rows(home):
    """[(dataset, row)] of every copy that was not cleared."""
    for dataset in ('inputs', 'pool'):
        if datastore.exists(home, dataset):
            with closing(datastore.connect(home, dataset, readonly=True)) as c:
                if c.execute('SELECT 1 FROM sqlite_master WHERE name=?', (TABLE,)).fetchone():
                    yield from ((dataset, r) for r in c.execute(f'SELECT * FROM {TABLE} WHERE cleared IS NULL ORDER BY id').fetchall())


def listing(home, off=()):
    """Every copy, latest first: [dict(key, month (of the upload), kind, ref, name, bytes, at (UTC), by)]. off: parts that are switched off."""
    from features import ROLES
    out = [dict(key=f'{dataset}:{r["id"]}', month=r['month'], kind=r['kind'], ref=r['ref'], name=r['name'], bytes=r['bytes'], at=str(r['at'])[:16].replace('T', ' '), by=r['actor'])
           for dataset, r in _rows(home) if ROLES.get(r['kind'], 'inputs') + '.view' not in off]
    return sorted(out, key=lambda x: (x['at'], x['key']), reverse=True)


def offered(role, kind, ident, kept):
    """Whether a registered file can be downloaded. kept: {(kind, ref)} of the copies."""
    return (role, str(ident)) in kept or role in OWN and kind != 'difference'


def find(home, q, off=()):
    """(name, path, SHA-256, whether it is packed) of the file q names: key of listing(), or role and id of a registered file."""
    from features import ROLES
    gone = ValueError('This file is not available any more. It may have been cleared to make room.')
    key, role, ident = (str(q.get(k) or '') for k in ('key', 'role', 'id'))
    row = None
    for dataset, r in _rows(home):
        if key == f'{dataset}:{r["id"]}' if key else (r['kind'], r['ref']) == (role, ident):
            row = r  # the latest one
    if row is None and (key or role not in OWN or not ident.isdigit()):
        raise gone
    if ROLES.get(row['kind'] if row else role, 'inputs') + '.view' in off:
        raise ValueError('This register is switched off for you.')
    if row is not None:
        path = datastore.area(home, FOLDER) / row['path']
        if path.is_file():
            return row['name'], path, row['sha'], False
        if key or row['kind'] not in OWN:
            raise gone
    table, column = OWN[role]
    with closing(datastore.connect(home, 'inputs', readonly=True)) as c:
        r = c.execute(f'SELECT name,sha FROM {table} WHERE id=?' + (' AND role=?' if column else ''), (int(ident), *([role] if column else []))).fetchone()
    path = datastore.area(home, 'objects') / (r['sha'] if r and r['sha'] else 'none')
    if not path.is_file():
        raise gone
    return r['name'], path, r['sha'], datastore.is_packed(path)


def save(home, q, dest, off=()):
    """Write the file q names to dest, byte for byte as it was uploaded."""
    name, path, sha, packed = find(home, q, off)
    dest = Path(dest)
    for root in {Path(home), datastore.area(home, FOLDER).parent}:
        if dest.resolve().is_relative_to(root.resolve()):
            raise ValueError('Save the file outside the data folder of the app.')
    tmp = dest.with_name(f'.{dest.name[:60]}.{uuid.uuid4().hex[:8]}.part')
    digest = hashlib.sha256()
    try:
        with (datastore.read_original(path) if packed else open(path, 'rb')) as a, open(tmp, 'wb') as b:
            while block := a.read(CHUNK):
                digest.update(block)
                b.write(block)
        if digest.hexdigest() != sha:
            raise ValueError(f'{name} was changed in the folder after it was uploaded, so it is not the original any more. Nothing was saved.')
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(name=name, bytes=dest.stat().st_size)


# ---- making room -------------------------------------------------------------------------------------

def _month(text):
    return len(text) == 7 and text[4] == '-' and (text[:4] + text[5:]).isdigit()


def months(home):
    """[[month of upload, files, bytes]], latest first, as they are in the folder."""
    area, out = datastore.area(home, FOLDER), []
    for m in sorted((p for p in area.iterdir() if p.is_dir() and _month(p.name)), reverse=True) if area.is_dir() else ():
        files = [f.stat().st_size for one in os.scandir(m) if one.is_dir(follow_symlinks=False) for f in os.scandir(one.path) if f.is_file(follow_symlinks=False)]
        if files:
            out.append([m.name, len(files), sum(files)])
    return out


def clear(home, month, expected, actor):
    """Remove the copies of the files uploaded in a month. expected: how many the administrator saw. The app's own work is not touched."""
    month = str(month)
    if not _month(month):
        raise ValueError('Choose a month of the list.')
    found = {m: (n, size) for m, n, size in months(home)}.get(month)
    if not found or str(found[0]) != str(expected):
        raise ValueError('The files of this month changed meanwhile. Check the storage again.')
    for dataset in ('inputs', 'pool'):
        if datastore.exists(home, dataset):
            with closing(datastore.connect(home, dataset)) as c, c:
                if c.execute('SELECT 1 FROM sqlite_master WHERE name=?', (TABLE,)).fetchone():
                    c.execute('BEGIN IMMEDIATE')
                    c.execute(f"UPDATE {TABLE} SET cleared=? WHERE month=? AND cleared IS NULL", (f'{datetime.now():%Y-%m-%d %H:%M} {actor}', month))
    left = []
    shutil.rmtree(datastore.area(home, FOLDER) / month, onerror=lambda fn, path, info: left.append(path))
    rest = {m: (n, size) for m, n, size in months(home)}.get(month, (0, 0))
    return dict(month=month, removed=found[0] - rest[0], freed=found[1] - rest[1], left=rest[0])
