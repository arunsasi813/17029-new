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
from pathlib import Path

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
    """(columns, rows) of one file, checked against what it should hold."""
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != Path(path).name.split('.')[0]:
        raise ValueError(f'Line file {Path(path).name} in the shared folder is damaged (its checksum differs).')
    lines = gzip.decompress(data).decode('utf-8').rstrip('\n').split('\n')
    head, end = json.loads(lines[0]), json.loads(lines[-1])
    if head.get('shared') != ident or head.get('table') != table or head.get('file') != file or end[0] != 'end':
        raise ValueError(f'Line file {Path(path).name} does not hold the {table} lines of upload {file}.')
    return head['cols'], ([_value(v) for v in r] for x in lines[1:-1] for r in json.loads(x))


def fill(c, root, ident, say=lambda text: None):
    """Add the lines of every shared upload this copy of the old database lacks."""
    if not _has(c, SEGMENTS):
        return
    for (index,) in c.execute(f"SELECT name FROM main.sqlite_master WHERE type='index' AND sql IS NOT NULL AND tbl_name IN ({','.join(map(linefiles.lit, UPLOAD))})").fetchall():
        c.execute(f'DROP INDEX main.{index}')  # the lines go on to files: only adding them has to be fast
    for trigger in UPLOAD:
        c.execute(f'DROP TRIGGER IF EXISTS main.{TRIGGER}{trigger}')
    parts = c.execute(f'SELECT s.tbl,s.file,s.name FROM main.{SEGMENTS} s WHERE NOT EXISTS(SELECT 1 FROM main.{LOADED} l WHERE l.tbl=s.tbl AND l.file=s.file) ORDER BY s.tbl,s.file,s.part').fetchall()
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
