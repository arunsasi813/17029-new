"""Register lines the way a shared folder of versions 3 to 5 kept them, read when it is converted (shared_mode.convert).

Those versions held the CCD, LG/RAF and EMD lines in tables of each PC's own database, left out of
change files and full copies. The shared folder had them once per upload, as gzip files of JSON lines:

  lines/<table>/<sha256>.gz   first line a header with the columns, then the rows in batches, then ['end', count]
  line_segment                shared table that names the files of each upload
  _replica_lines              each PC's list of the uploads it had loaded
"""
import base64
import gzip
import hashlib
import json
from contextlib import closing
from pathlib import Path

import datastore
import linefiles

UPLOAD = {'ccd': 'file_id', 'ref_line': 'file', 'emd_row': 'file'}  # the tables and their upload column
SEGMENTS, LOADED, PENDING, TRIGGER = 'line_segment', '_replica_lines', '_replica_pending', '_rs_'
TABLES = frozenset({*UPLOAD, 'gen_ccd', 'gen_ccd_done'})  # tables of a database that were never shared


def _has(c, table):
    return c.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def dropped(c, header):
    """Applying a change file: uploads whose lines were removed or changed are taken off this copy."""
    for table, file in header.get('dropped_lines', ()):
        if table in UPLOAD and c.execute(f'DELETE FROM main.{LOADED} WHERE tbl=? AND file=?', (table, file)).rowcount:
            c.execute(f'DELETE FROM main.{table} WHERE {UPLOAD[table]}=?', (file,))


def _value(v):
    return base64.b64decode(v['$b']) if isinstance(v, dict) else v


def read(path, ident, table, file):
    """(columns, rows) of one file, checked against what it should hold. Read as the rows are taken: the text of a long upload is hundreds of MB."""
    path = Path(path)
    with open(path, 'rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != path.name.split('.')[0]:
            raise ValueError(f'Line file {path.name} in the shared folder is damaged (its checksum differs).')
    wrong = ValueError(f'Line file {path.name} does not hold the {table} lines of upload {file}.')
    lines = gzip.open(path, 'rt', encoding='utf-8', newline='\n')
    head = json.loads(next(lines))
    if head.get('shared') != ident or head.get('table') != table or head.get('file') != file:
        lines.close()
        raise wrong

    def rows():
        with lines:
            held = next(lines, '[null]')
            for after in lines:
                for r in json.loads(held):
                    yield [_value(v) for v in r]
                held = after
            if json.loads(held)[0] != 'end':
                raise wrong
    return head['cols'], rows()


def lacking(c):
    """The uploads whose lines this copy of the old database lacks: [(table, upload, name of the file)]."""
    return c.execute(f'SELECT s.tbl,s.file,s.name FROM main.{SEGMENTS} s WHERE NOT EXISTS(SELECT 1 FROM main.{LOADED} l WHERE l.tbl=s.tbl AND l.file=s.file) '
                     'ORDER BY s.tbl,s.file,s.part').fetchall() if _has(c, SEGMENTS) else []


def size(home, root):
    """About how many bytes fill() will add to the copies of the databases at home."""
    total = 0
    for name in ('inputs', 'pool'):
        if datastore.exists(home, name):
            with closing(datastore.connect(home, name, readonly=True)) as c:
                total += sum((Path(root) / 'lines' / table / file).stat().st_size for table, _, file in lacking(c))
    return total * 5  # as rows, and once more in the journal until they are saved


def fill(c, root, ident, say=lambda text: None):
    """Add the lines of every shared upload this copy of the old database lacks."""
    if not _has(c, SEGMENTS):
        return
    for (index,) in c.execute(f"SELECT name FROM main.sqlite_master WHERE type='index' AND sql IS NOT NULL AND tbl_name IN ({','.join(map(linefiles.lit, UPLOAD))})").fetchall():
        c.execute(f'DROP INDEX main.{index}')  # the lines go on to files: only adding them has to be fast
    for trigger in UPLOAD:
        c.execute(f'DROP TRIGGER IF EXISTS main.{TRIGGER}{trigger}')
    parts = lacking(c)
    for i, (table, file, name) in enumerate(parts, 1):
        say(f'Collecting the input lines from the shared folder, file {i} of {len(parts)}')
        if not _has(c, table):
            c.execute(OLD[table])
        columns, rows = read(Path(root) / 'lines' / table / name, ident, table, file)
        c.executemany(f"INSERT INTO main.{table}({','.join(columns)}) VALUES({','.join('?' * len(columns))})", rows)


# A PC that never opened a screen of these lines has no table for them yet: only the columns compact.py reads.
OLD = {'ccd': 'CREATE TABLE ccd(file_id INTEGER,line INTEGER,invoice TEXT,currency TEXT,amount TEXT,carrier TEXT,doc TEXT,charge TEXT,charge_ccy TEXT,tag TEXT,identity BLOB,PRIMARY KEY(file_id,line)) WITHOUT ROWID',
       'ref_line': 'CREATE TABLE ref_line(file INTEGER,line INTEGER,sig BLOB,doc TEXT,carrier TEXT,coupon TEXT,account TEXT,ccy TEXT,fc TEXT,aed TEXT,refno TEXT,jv TEXT,other TEXT,PRIMARY KEY(file,line)) WITHOUT ROWID',
       'emd_row': 'CREATE TABLE emd_row(file INTEGER,line INTEGER,sig BLOB,emd TEXT,ticket TEXT,ccy TEXT,fc TEXT,aed TEXT,PRIMARY KEY(file,line)) WITHOUT ROWID'}


def detach(c):
    """Remove what only those versions used from a copy."""
    for table in UPLOAD:
        c.execute(f'DROP TRIGGER IF EXISTS main.{TRIGGER}{table}')
    for table in (LOADED, PENDING, SEGMENTS):
        c.execute(f'DROP TABLE IF EXISTS main.{table}')
