"""One-time upgrade of a data folder to this version's storage format.

What changes, and why nothing a screen or report shows is lost:

  registers       LG, RAF, EMD, Paid Seat, Reissue and CCD lines move from database tables to files,
                  each upload's lines once (linefiles.py): about 12 bytes a line instead of 160
  offset lines    when there are many closed lines in the Offset Pool, they move to such files too, with
                  their reconciliation groups (closed.py): about 20 bytes a line instead of 550
  of versions before the first storage upgrade, on the way there:
  ccd             the second copy of each line (gen_ccd) and the unused File Name column are gone; the
                  payment identity is a fingerprint
  ref_line        LG/RAF lines keep the columns the app uses; the copy of all source columns that
                  every line carried is gone (the original file is archived)
  soc_line        Short/Over lines likewise; replaced snapshots keep only the lines the archive shows
  ticket_link     month, file, user and time once per upload instead of on every link
  opening_history the lines before an opening change as one compressed copy per change
  objects, runs   uploaded text files and generation run files are stored compressed

The databases are copied (compressed) to backups/before-compact-<time>/ first. Each step changes a
database in one transaction, so an interrupted upgrade leaves it as it was and goes on at the next
start. A shared workspace is upgraded by shared_mode.convert(), with the same functions.

shrink() is no upgrade: it gives back the space a database no longer needs, after a month was closed.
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

import closed
import datastore
import engine as e
import linefiles

RUN_FILES = ('detail.jsonl', 'issues.jsonl', 'ccd-unmatched.jsonl', 'differences.jsonl', 'exchange.jsonl')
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
            ref_line=old('ref_line', 'raw'), soc_line=old('soc_line', 'raw'), lines=bool(linefiles.old_tables(c))).items() if v]
    if name == 'pool':
        index = c.execute("SELECT 1 FROM main.sqlite_master WHERE type='index' AND name='ticket_item_doc'").fetchone()
        return [k for k, v in dict(ticket_link=old('ticket_link', 'source'), lines=bool(linefiles.old_tables(c)), ticket_item_doc=bool(index),
                                   opening_history='opening_history_item' in have and 'lines' not in _cols(c, 'opening_history_item'),
                                   closed=_many_closed(c, have)).items() if v]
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


def _ccd(c, home, objects, say, notes):
    """The lines of ccd with what gen_ccd added to them, to files. Those gen_ccd lacks are read again from the archived file."""
    have = _tables(c)
    linefiles.schema(c)
    done = {r[0] for r in c.execute('SELECT file FROM gen_ccd_done')} if {'gen_ccd', 'gen_ccd_done'} <= set(have) else set()
    full = 'identity' in _cols(c, 'ccd')  # the lines were changed by an earlier upgrade, only the other tables are left
    files = {r[0]: (r[1], r[2], r[3]) for r in c.execute("SELECT id, sha, name, kind FROM files WHERE role='CCD'")}
    uploads = [r[0] for r in c.execute('SELECT DISTINCT file_id FROM main.ccd ORDER BY file_id')]
    mark = lambda t: None if t is None else e.ccd_identity(t)
    if not full:
        with linefiles.Lines(home, inputs=c) as lines:
            for i, file in enumerate(uploads, 1):
                sha, name, kind = files.get(file, ('', f'file {file}', 'official'))
                say(f'CCD lines, file {i} of {len(uploads)}')
                count = c.execute('SELECT count(*) FROM main.ccd WHERE file_id=?', (file,)).fetchone()[0]
                if file in done:
                    n = lines.write('ccd', file, ((*r[:-1], mark(r[-1])) for r in c.execute('''SELECT o.line,o.invoice,o.currency,o.amount,o.carrier,o.doc,g.charge,g.charge_ccy,g.tag,g.identity
                        FROM main.ccd o JOIN gen_ccd g ON g.file=o.file_id AND g.line=o.line WHERE o.file_id=? ORDER BY o.line''', (file,))))['rows']
                    if n == count:
                        continue
                    linefiles.drop(c, 'ccd', file)
                problem = ''
                try:
                    if not sha or not (Path(objects) / sha).is_file():
                        raise ValueError('its stored original is missing')
                    found = lines.write('ccd', file, ((line, *e.ccd_row(r)) for line, r in e.rows(Path(objects) / sha, 'CCD')), tally='identity IS NULL')
                    if found['rows'] != count:
                        problem = f'its stored original has {found["rows"]:,} lines, the table {count:,}'
                    elif found['tally']:
                        notes.append(f'CCD file {name}: some lines have no payment identity or charge amount; generation says so when an invoice needs one.')
                except (ValueError, KeyError, OSError) as exc:
                    problem = str(exc)
                if problem:
                    linefiles.drop(c, 'ccd', file)
                    lines.write('ccd', file, map(tuple, c.execute('SELECT line,invoice,currency,amount,carrier,doc,NULL,NULL,NULL,NULL FROM main.ccd WHERE file_id=? ORDER BY line', (file,))))
                    notes.append(f'CCD file {name}: {problem}. Its lines were kept without payment identity; upload the file again before generating from it.')
        c.execute('DROP TABLE main.ccd')
    for table in ('gen_ccd', 'gen_ccd_done', 'ccd_lines_done'):
        c.execute(f'DROP TABLE IF EXISTS main.{table}')


def _ref_line(c, home, say):
    import ticket360 as t
    linefiles.schema(c)
    field = lambda k: f"""json_extract(raw,'$."{k}"')"""
    c.create_function('otherref', 4, t.other_of, deterministic=True)
    uploads = [r[0] for r in c.execute('SELECT DISTINCT file FROM main.ref_line ORDER BY file')]
    with linefiles.Lines(home, inputs=c) as lines:
        for i, file in enumerate(uploads, 1):
            say(f'LG and RAF lines, file {i} of {len(uploads)}')
            rows = c.execute(f"""SELECT line,doc,carrier,coupon,account,ccy,fc,aed,{field('Reference No')},{field('JV Source')},otherref({field('Other Reference')},carrier,doc,coupon),digest
                FROM main.ref_line WHERE file=? ORDER BY line""", (file,))
            linefiles.whole('LG and RAF lines', lines.write('ref_line', file, ((*r[:-1], linefiles.signature(bytes.fromhex(r[-1]))) for r in rows), against=()),
                            c.execute('SELECT count(*) FROM main.ref_line WHERE file=?', (file,)).fetchone()[0])
    c.execute('DROP TABLE main.ref_line')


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


def _ticket_link(c, home, say):
    import tickets
    say('Reissue register')
    c.execute('DROP INDEX IF EXISTS main.ticket_item_doc')
    tickets.prepare(c)
    c.execute('INSERT INTO ticket_file(period,name,actor,at) SELECT period,source,actor,uploaded FROM main.ticket_link GROUP BY period,source,actor,uploaded ORDER BY min(rowid)')
    with linefiles.Lines(home, pool=c) as lines:
        for file, *key in c.execute('SELECT id,period,name,actor,at FROM ticket_file ORDER BY id').fetchall():
            where = 'main.ticket_link WHERE period=? AND source=? AND actor=? AND uploaded=?'
            linefiles.whole('Reissue links', lines.write('ticket_link', file, map(tuple, c.execute(f'SELECT reissued,original FROM {where}', key))),
                            c.execute(f'SELECT count(*) FROM {where}', key).fetchone()[0])
    c.execute('DROP TABLE main.ticket_link')


def _opening_history(c, say):
    import pool
    say('Opening history')
    old = _aside(c, 'opening_history_item')
    c.execute(pool.HISTORY_LINES)
    for (event,) in c.execute(f'SELECT DISTINCT event FROM {old} ORDER BY event').fetchall():
        rows = [json.loads(r[0]) for r in c.execute(f'SELECT payload FROM {old} WHERE event=? ORDER BY rowid', (event,))]
        pool.keep_lines(c, event, rows)
    c.execute(f'DROP TABLE main.{old}')


def upgrade(c, home, name, objects, say=lambda text: None):
    """Bring database name of workspace home, on connection c, to the current format inside the caller's transaction. Returns notes."""
    notes = []
    todo = _todo(c, name)
    if 'ccd' in todo:
        _ccd(c, home, objects, say, notes)
    if 'ref_line' in todo:
        _ref_line(c, home, say)
    if 'soc_line' in todo:
        _soc_line(c, say)
    if 'ticket_link' in todo:
        _ticket_link(c, home, say)
    if 'ticket_item_doc' in todo:
        c.execute('DROP INDEX IF EXISTS main.ticket_item_doc')
    if 'opening_history' in todo:
        _opening_history(c, say)
    linefiles.move_in(c, home, say)
    return notes


def _many_closed(c, have):
    """Whether the closed lines in the database are to go to files: they are many, and rounded (amounts.py), for groups in files are not
    worked out again. have: the names of its tables."""
    import amounts
    return {'item', 'id_registry', 'offset_batch_member', amounts.MARK} <= set(have) and closed.waiting(c) >= closed.SWEEP


def pack_closed(home, say=lambda text: None):
    """The closed lines of the Offset Pool to files, when there are many. After upgrade(): it takes the tables of this version.
    Returns how many lines."""
    import offsets
    with closing(offsets.connect(home)) as c:
        if not _many_closed(c, [n for (n,) in c.execute("SELECT name FROM main.sqlite_master WHERE type='table'")]):
            return 0
        c.execute('PRAGMA foreign_keys=OFF')
        c.execute('BEGIN IMMEDIATE')
        try:  # nearly every line goes, so the indexes are made anew for those that stay
            again = [tuple(r) for r in c.execute("SELECT name,sql FROM main.sqlite_master WHERE type='index' AND sql IS NOT NULL AND name<>'item_reco_group' "
                                                 "AND tbl_name IN ('item','offset_group','offset_batch_member','offset_group_number')")]
            for name, _ in again:
                c.execute(f'DROP INDEX main."{name}"')
            count = closed.sweep(c, home, 1, say)
            for _, sql in again:
                c.execute(sql)
            c.commit()
        except BaseException:
            c.rollback()
            raise
    return count


def vacuum(home, name):
    with closing(datastore.connect(home, name, publish=False)) as c:
        c.execute('VACUUM')
        c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()


def shrink(home, least=64 << 20):
    """Give back the space in the databases that is no longer used, when it is much: the lines of a month go to files once they are
    offset. Takes a second or two, during which saves wait. Returns how many bytes."""
    out = 0
    for name in ('inputs', 'pool'):
        if datastore.exists(home, name):
            with closing(datastore.connect(home, name, readonly=True)) as c:
                page, free, pages = (c.execute(f'PRAGMA {x}').fetchone()[0] for x in ('page_size', 'freelist_count', 'page_count'))
            if free * page >= least and free * 4 >= pages:
                vacuum(home, name)
                out += free * page
    return out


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


def room(folder, size):
    """Refuse an upgrade that would fill the drive half way. size: that of the databases. At the worst moment the copy of one, the
    compressed backup and the new files took as much together."""
    need, free = size * 11 // 10, shutil.disk_usage(folder).free
    if free < need:
        raise ValueError(f'The one-time upgrade of the stored data needs about {_mb(need)} free on the drive of {folder}, and {_mb(free)} is free.')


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
    size = lambda name: datastore.path(home, name).stat().st_size
    room(home, sum(map(size, names)))
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S')
    folder = home / 'backups' / f'before-compact-{stamp}'
    folder.mkdir(parents=True, exist_ok=True)
    sizes, notes = {}, []
    files = lambda: sum(f[2] for f in linefiles.present(home))
    filed = files()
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
                notes += upgrade(c, home, name, objects, say)
                c.commit()
            except BaseException:
                c.rollback()
                raise
        if name == 'pool':
            pack_closed(home, say)
        say(f'Compacting the {name} data')
        vacuum(home, name)
        sizes[datastore.path(home, name).name] = (before, size(name))
    sizes['Lines in files'] = (filed, files())
    count, before, after = pack_files(objects, datastore.area(home, 'exception-runs'), say)
    if count:
        sizes[f'{count:,} uploaded and run files'] = (before, after)
    lines_folder = datastore.lines_folder(home) / 'ccd_lines'
    if lines_folder.is_dir():
        shutil.rmtree(lines_folder, ignore_errors=True)
    report = home / f'17029-storage-{stamp}.txt'
    total = [sum(v[i] for v in sizes.values()) for i in (0, 1)]
    lines = ['Project 17029: storage reduced, once', f'Data folder: {home}',
             f'Backup of the databases before the change (compressed): {folder}', '',
             f'{"Stored":<34}{"Before":>14}{"After":>14}']
    lines += [f'{k:<34}{_mb(a):>14}{_mb(b):>14}' for k, (a, b) in sizes.items()]
    lines += [f'{"Total":<34}{_mb(total[0]):>14}{_mb(total[1]):>14}', '',
              'LG, RAF, EMD, Paid Seat, Reissue and CCD lines are now in compact files in the lines folder, about 12 bytes a line,',
              'and no longer in the databases, where a line with its indexes took about 160. So are closed lines of the Offset Pool',
              'when there are many: about 20 bytes a line with its reconciliation group instead of 550.',
              'Removed from data of earlier versions: the copy of every source column on LG, RAF and Short/Over lines, the second',
              'copy of the CCD lines, the file details repeated on every reissue link, lines of replaced Short/Over snapshots that',
              'are in the next one, and one unused index. Uploaded files are kept complete, compressed, in the objects folder.']
    lines += ['', 'To review', *('  ' + n for n in notes)] if notes else []
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return (f'Storage was reduced once from {_mb(total[0])} to {_mb(total[1])}: register lines and closed offset lines are now in compact files. '
            f'A backup was saved first in {folder}. See {report.name} in the data folder.' + (f' {len(notes)} CCD file(s) need a look.' if notes else ''))
