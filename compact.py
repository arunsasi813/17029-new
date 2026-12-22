"""One-time upgrade of a data folder to this version's storage format.

What changes, and why nothing a screen or report shows is lost:

  ccd             one table instead of two (gen_ccd repeated every line); the payment identity is a
                  16-byte fingerprint; the unused File Name column is gone
  ref_line        LG/RAF lines keep the columns the app uses; the copy of all source columns that
                  every line carried is gone (the original file is archived)
  soc_line        Short/Over lines likewise; replaced snapshots keep only the lines the archive shows
  paid_row        stored once instead of table plus key index
  ticket_link     month, file, user and time once per upload instead of on every link
  opening_history the lines before an opening change as one compressed copy per change
  objects, runs   uploaded text files and generation run files are stored compressed

The databases are copied (compressed) to backups/before-compact-<time>/ first. Each database is
changed in one transaction, so an interrupted upgrade leaves it as it was and runs again at the
next start. A shared workspace is upgraded by shared_mode.convert(), with the same functions.
"""
import gzip
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import datastore
import engine as e

RUN_FILES = ('detail.jsonl', 'issues.jsonl', 'ccd-unmatched.jsonl', 'differences.jsonl')
TEMP = '_upgrade_'


def _tables(c):
    return {r[0]: r[1] or '' for r in c.execute("SELECT name, sql FROM main.sqlite_master WHERE type='table'")}


def _cols(c, table):
    return {r[1] for r in c.execute(f'PRAGMA main.table_info("{table}")')}


def _todo(c, name):
    """The parts of database name that are still in the old format."""
    have = _tables(c)
    old = lambda table, col: table in have and col in _cols(c, table)
    if name == 'inputs':
        return [k for k, v in dict(
            ccd=('ccd' in have and 'identity' not in _cols(c, 'ccd')) or 'gen_ccd' in have or 'ccd_lines_done' in have,
            ref_line=old('ref_line', 'raw'), soc_line=old('soc_line', 'raw'),
            paid_row='paid_row' in have and 'WITHOUT ROWID' not in have['paid_row'].upper()).items() if v]
    if name == 'pool':
        index = c.execute("SELECT 1 FROM main.sqlite_master WHERE type='index' AND name='ticket_item_doc'").fetchone()
        return [k for k, v in dict(ticket_link=old('ticket_link', 'source'), ticket_item_doc=bool(index),
                                   opening_history='opening_history_item' in have and 'lines' not in _cols(c, 'opening_history_item')).items() if v]
    return []


def needed(home):
    """Quick check, before the window opens: True when this data folder is still in the old format."""
    home = Path(home)
    if not datastore.is_workspace(home):
        return False
    for name in ('inputs', 'pool'):
        if datastore.exists(home, name):
            try:
                with closing(datastore.connect(home, name, readonly=True)) as c:
                    if _todo(c, name):
                        return True
            except sqlite3.Error:
                return True  # let migrate() report the problem with the window open
    return False


# ---- databases ------------------------------------------------------------------------------------

def _aside(c, table):
    c.execute(f'ALTER TABLE main.{table} RENAME TO {TEMP}{table}')
    return TEMP + table


def _ccd(c, objects, say, notes):
    """ccd and gen_ccd become one table. Lines gen_ccd lacks are read again from the archived file."""
    have = _tables(c)
    old = _aside(c, 'ccd')
    create, index = (s for s in e.CCD_TABLE.split(';') if s.strip())
    c.execute(create)
    c.create_function('ident16', 1, lambda t: None if t is None else e.ccd_identity(t), deterministic=True)
    done = {r[0] for r in c.execute('SELECT file FROM gen_ccd_done')} if {'gen_ccd', 'gen_ccd_done'} <= set(have) else set()
    files = {r[0]: (r[1], r[2], r[3]) for r in c.execute("SELECT id, sha, name, kind FROM files WHERE role='CCD'")}
    uploads = [r[0] for r in c.execute(f'SELECT DISTINCT file_id FROM {old} ORDER BY file_id')]
    for i, file in enumerate(uploads, 1):
        sha, name, kind = files.get(file, ('', f'file {file}', 'official'))
        say(f'CCD lines, file {i} of {len(uploads)}')
        count = c.execute(f'SELECT count(*) FROM {old} WHERE file_id=?', (file,)).fetchone()[0]
        if file in done:
            n = c.execute(f'''INSERT INTO ccd(file_id,line,invoice,currency,amount,carrier,doc,charge,charge_ccy,tag,identity)
                SELECT o.file_id,o.line,o.invoice,o.currency,o.amount,o.carrier,o.doc,g.charge,g.charge_ccy,g.tag,ident16(g.identity)
                FROM {old} o JOIN gen_ccd g ON g.file=o.file_id AND g.line=o.line WHERE o.file_id=? ORDER BY o.line''', (file,)).rowcount
            if n == count:
                continue
            c.execute('DELETE FROM ccd WHERE file_id=?', (file,))
        problem = ''
        try:
            if not sha or not (Path(objects) / sha).is_file():
                raise ValueError('its archived original is missing')
            n = c.executemany(e.CCD_INSERT, ((file, line, *e.ccd_row(r)) for line, r in e.rows(Path(objects) / sha, 'CCD'))).rowcount
            if n != count:
                problem = f'its archived original has {n:,} lines, the table {count:,}'
            elif c.execute('SELECT 1 FROM ccd WHERE file_id=? AND identity IS NULL LIMIT 1', (file,)).fetchone():
                notes.append(f'CCD file {name}: some lines have no payment identity or charge amount; generation says so when an invoice needs one.')
        except (ValueError, KeyError, OSError, sqlite3.IntegrityError) as exc:
            problem = str(exc)
        if problem:
            c.execute('DELETE FROM ccd WHERE file_id=?', (file,))
            c.execute(f'''INSERT INTO ccd(file_id,line,invoice,currency,amount,carrier,doc)
                SELECT file_id,line,invoice,currency,amount,carrier,doc FROM {old} WHERE file_id=? ORDER BY line''', (file,))
            notes.append(f'CCD file {name}: {problem}. Its lines were kept without payment identity; upload the file again before generating from it.')
    for table in (old, 'gen_ccd', 'gen_ccd_done', 'ccd_lines_done'):
        c.execute(f'DROP TABLE IF EXISTS main.{table}')
    c.execute(index)


def _ref_line(c, say):
    import ticket360 as t
    say('LG and RAF lines')
    old = _aside(c, 'ref_line')
    c.create_function('sig16', 2, lambda role, digest: t.signature(role, bytes.fromhex(digest)), deterministic=True)
    c.create_function('otherref', 4, t.other_of, deterministic=True)
    for name in ('ref_doc', 'ref_file'):
        c.execute(f'DROP INDEX IF EXISTS main.{name}')
    t.schema(c)
    field = lambda k: f"""json_extract(raw,'$."{k}"')"""
    c.execute(f'''INSERT INTO ref_line(file,line,sig,doc,carrier,coupon,account,ccy,fc,aed,refno,jv,other)
        SELECT file,line,sig16(role,digest),doc,carrier,coupon,account,ccy,fc,aed,{field('Reference No')},{field('JV Source')},
        otherref({field('Other Reference')},carrier,doc,coupon) FROM {old} ORDER BY file,line''')
    c.execute(f'DROP TABLE main.{old}')


def _soc_line(c, say):
    import short_over as so
    say('Short / Over lines')
    old = _aside(c, 'soc_line')
    c.execute('DROP INDEX IF EXISTS main.soc_doc')
    so.schema(c)
    c.execute(f'INSERT INTO soc_line(batch,ref,code,doc,aed,line) SELECT batch,ref,code,doc,aed,line FROM {old} ORDER BY batch,ref')
    c.execute(f'DROP TABLE main.{old}')
    for batch, prior in c.execute('SELECT id, prior FROM soc_batch WHERE prior IS NOT NULL ORDER BY id').fetchall():
        c.execute(so.SUPERSEDED, (prior, batch))


def _paid_row(c, say):
    import related
    say('Paid Seat rows')
    old = _aside(c, 'paid_row')
    c.execute('DROP INDEX IF EXISTS main.paid_ticket')
    related.paid_schema(c)
    c.execute(f'INSERT INTO paid_row(file,line,ticket,fc) SELECT file,line,ticket,fc FROM {old} ORDER BY file,line')
    c.execute(f'DROP TABLE main.{old}')


def _ticket_link(c, say):
    import tickets
    say('Reissue register')
    old = _aside(c, 'ticket_link')
    for name in ('ticket_reissued_suffix', 'ticket_original_suffix', 'ticket_parent'):
        c.execute(f'DROP INDEX IF EXISTS main.{name}')
    c.execute('DROP INDEX IF EXISTS main.ticket_item_doc')
    tickets.prepare(c)
    c.execute(f'INSERT INTO ticket_file(period,name,actor,at) SELECT period,source,actor,uploaded FROM {old} '
              'GROUP BY period,source,actor,uploaded ORDER BY min(rowid)')
    c.execute('CREATE TEMP TABLE upgrade_file AS SELECT id,period,name,actor,at FROM main.ticket_file')
    c.execute('CREATE UNIQUE INDEX temp.upgrade_file_key ON upgrade_file(period,name,actor,at)')
    c.execute(f'''INSERT INTO ticket_link(reissued,original,file) SELECT o.reissued,o.original,f.id FROM {old} o
        JOIN temp.upgrade_file f ON f.period=o.period AND f.name=o.source AND f.actor=o.actor AND f.at=o.uploaded ORDER BY o.reissued''')
    before, after = (c.execute(f'SELECT count(*) FROM main.{t}').fetchone()[0] for t in (old, 'ticket_link'))
    if before != after:
        raise RuntimeError(f'Reissue register: {after:,} of {before:,} links were carried over.')
    c.execute('DROP TABLE temp.upgrade_file')
    c.execute(f'DROP TABLE main.{old}')


def _opening_history(c, say):
    import pool
    say('Opening history')
    old = _aside(c, 'opening_history_item')
    c.execute(pool.HISTORY_LINES)
    for (event,) in c.execute(f'SELECT DISTINCT event FROM {old} ORDER BY event').fetchall():
        rows = [json.loads(r[0]) for r in c.execute(f'SELECT payload FROM {old} WHERE event=? ORDER BY rowid', (event,))]
        pool.keep_lines(c, event, rows)
    c.execute(f'DROP TABLE main.{old}')


def upgrade(c, name, objects, say=lambda text: None):
    """Bring database name on connection c to the current format, inside the caller's transaction. Returns notes."""
    notes = []
    todo = _todo(c, name)
    if 'ccd' in todo:
        _ccd(c, objects, say, notes)
    if 'ref_line' in todo:
        _ref_line(c, say)
    if 'soc_line' in todo:
        _soc_line(c, say)
    if 'paid_row' in todo:
        _paid_row(c, say)
    if 'ticket_link' in todo:
        _ticket_link(c, say)
    if 'ticket_item_doc' in todo:
        c.execute('DROP INDEX IF EXISTS main.ticket_item_doc')
    if 'opening_history' in todo:
        _opening_history(c, say)
    return notes


# ---- files -------------------------------------------------------------------------------------------

def _pack(src, dst, sha=None):
    """Compress src to dst (checked against sha when given), then remove src if it has another name. False: left as it is."""
    src, dst = Path(src), Path(dst)
    tmp = dst.with_name(f'.{dst.name}.{os.getpid()}.part')
    h = sha256()
    try:
        with open(src, 'rb') as a, open(tmp, 'wb') as out, gzip.GzipFile('', 'wb', 4, out, 0) as z:
            while block := a.read(1024 * 1024):
                h.update(block)
                z.write(block)
        if sha and h.hexdigest() != sha:
            return False  # damaged or not an archived original: leave it alone
        os.replace(tmp, dst)
        if src != dst:
            src.unlink()
        return True
    finally:
        tmp.unlink(missing_ok=True)


def loose(objects, runs):
    """Archived text files and run files that are still stored uncompressed: (path, compressed path, sha)."""
    out = []
    if Path(objects).is_dir():
        for p in sorted(Path(objects).iterdir()):
            if re.fullmatch(r'[0-9a-f]{64}', p.name) and p.is_file():
                with open(p, 'rb') as f:
                    if f.read(2) not in (datastore.PACKED, b'PK', b''):
                        out.append((p, p, p.name))
    if Path(runs).is_dir():
        for folder in sorted(Path(runs).iterdir()):
            if re.fullmatch(r'[0-9a-f]{32}', folder.name):
                out += [(folder / n, folder / (n + '.gz'), None) for n in RUN_FILES if (folder / n).is_file()]
    return out


def pack_files(objects, runs, say=lambda text: None):
    """Compress every loose file. Returns (files, bytes before, bytes after); a file in use is skipped."""
    files = loose(objects, runs)
    count = before = after = 0
    for i, (src, dst, sha) in enumerate(files, 1):
        say(f'Compressing stored files, {i} of {len(files)}')
        try:
            size = src.stat().st_size
            if _pack(src, dst, sha):
                count += 1
                before += size
                after += dst.stat().st_size
        except OSError:
            continue
    return count, before, after


# ---- the upgrade ---------------------------------------------------------------------------------------

def _mb(n):
    return f'{n / 1048576:,.1f} MB'


def _backup(home, name, folder):
    copy = folder / (datastore.path(home, name).name + '.part')
    try:
        datastore.snapshot(home, name, copy)
        with open(copy, 'rb') as a, gzip.open(folder / (datastore.path(home, name).name + '.gz'), 'wb', compresslevel=3) as b:
            shutil.copyfileobj(a, b, 4 * 1024 * 1024)
    finally:
        copy.unlink(missing_ok=True)


def migrate(home, say=lambda text: None, now=None):
    """Upgrade a local data folder. Returns None when nothing had to change, else a short message."""
    home = Path(home)
    if not datastore.is_workspace(home) or datastore.sharing(home):
        return None
    names = []
    for name in ('inputs', 'pool'):
        if datastore.exists(home, name):
            with closing(datastore.connect(home, name)) as c:
                if _todo(c, name):
                    names.append(name)
    if not names:
        return None
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S')
    folder = home / 'backups' / f'before-compact-{stamp}'
    folder.mkdir(parents=True, exist_ok=True)
    sizes, notes = {}, []
    size = lambda name: datastore.path(home, name).stat().st_size
    for name in names:
        say(f'Saving a backup of the {name} data')
        _backup(home, name, folder)
    objects = datastore.area(home, 'objects')
    for name in names:
        before = size(name)
        with closing(datastore.connect(home, name)) as c:
            c.execute('PRAGMA foreign_keys=OFF')
            c.execute('BEGIN IMMEDIATE')
            try:
                notes += upgrade(c, name, objects, say)
                c.commit()
            except BaseException:
                c.rollback()
                raise
            say(f'Compacting the {name} data')
            c.execute('VACUUM')
            c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()
        sizes[datastore.path(home, name).name] = (before, size(name))
    count, before, after = pack_files(objects, datastore.area(home, 'exception-runs'), say)
    if count:
        sizes[f'{count:,} uploaded and run files'] = (before, after)
    lines_folder = datastore.lines_folder(home) / 'ccd_lines'
    if lines_folder.is_dir():
        shutil.rmtree(lines_folder, ignore_errors=True)
    report = home / f'17029-storage-{stamp}.txt'
    total = [sum(v[i] for v in sizes.values()) for i in (0, 1)]
    lines = ['Project 17029: storage reduced to the columns the app uses, once', f'Data folder: {home}',
             f'Backup of the databases before the change (compressed): {folder}', '',
             f'{"Stored":<34}{"Before":>14}{"After":>14}']
    lines += [f'{k:<34}{_mb(a):>14}{_mb(b):>14}' for k, (a, b) in sizes.items()]
    lines += [f'{"Total":<34}{_mb(total[0]):>14}{_mb(total[1]):>14}', '',
              'Removed: the copy of every source column on LG, RAF and Short/Over lines, the second copy of the CCD lines,',
              'the file details repeated on every reissue link, lines of replaced Short/Over snapshots that are in the next one,',
              'and one unused index. Uploaded files are kept complete, compressed, in the objects folder.']
    lines += ['', 'To review', *('  ' + n for n in notes)] if notes else []
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return (f'Storage was reduced once from {_mb(total[0])} to {_mb(total[1])}: the app now keeps only the columns it uses, and files are '
            f'compressed. A backup was saved first in {folder}. See {report.name} in the data folder.' + (f' {len(notes)} CCD file(s) need a look.' if notes else ''))
