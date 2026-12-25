"""Bring a workspace back to the state of a backup ZIP, from the app and while it runs, also on a shared workspace.

check() unpacks the databases of the backup into a folder of their own, brings them to the rules of this version when an earlier one made
the backup, and says what is in them beside what the workspace has now. apply() then saves the present state as a backup and changes the
workspace row by row until it is the same as the backup. Only rows that differ are written, in one transaction for each database: on a
shared workspace that is an ordinary save, which every PC picks up. Files of the backup that are missing are put back; none is removed.
"""
import json
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

import amounts
import close_tools
import compact
import datastore
import engine as e
import linefiles
import originals
import pool
import replica
import workspace
import years

FOLDER = 'backups'
KEPT = (originals.TABLE, 'access_audit', 'fiscal', 'fiscal_log')  # only added to: what they tell stays true
NAMES = {'inputs': 'the uploaded files and registers', 'pool': 'the pools', 'access': 'staff, groups and features'}


# ---- looking into a backup ---------------------------------------------------------------------------

def _entries(z):
    """The files of a backup by name, refused when a name leads out of the folder."""
    out = {}
    for x in z.infolist():
        if x.is_dir():
            continue
        parts = PurePosixPath(x.filename.replace('\\', '/')).parts
        if not parts or parts[0] in ('/', '..') or ':' in parts[0] or '..' in parts:
            raise ValueError('This ZIP holds names that lead out of its folder. It is not a backup of this app.')
        out['/'.join(parts)] = x
    return out


def _unpack(z, x, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with z.open(x) as a, open(target, 'wb') as b:
        shutil.copyfileobj(a, b, 1024 * 1024)


def _open(home, dataset):
    """A connection to a dataset with the tables of this version."""
    return {'inputs': e.db, 'pool': pool.db}[dataset](home) if dataset != 'access' else datastore.connect(home, 'access')


def state(home):
    """What a workspace holds: the subnominals with their last released month, open lines and AED, and how many files."""
    out = dict(subs={}, files=0)
    if datastore.exists(home, 'pool'):
        with closing(datastore.connect(home, 'pool', readonly=True)) as c:
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='scope'").fetchone():
                out['subs'] = {r[0]: [r[1], 0, '0.00'] for r in c.execute('SELECT sub,last FROM scope ORDER BY sub')}
                for sub, n, v in c.execute(f"SELECT sub,count(*),sum({e.cents('aed')}) FROM item WHERE state IN ('open','pending') GROUP BY sub"):
                    out['subs'].setdefault(sub, ['', 0, '0.00'])[1:] = [n, str(e.from_cents(v))]
    if datastore.exists(home, 'inputs'):
        with closing(datastore.connect(home, 'inputs', readonly=True)) as c:
            for table in ('files', 'ref_upload', 'emd_file', 'paid_file', 'fx_file'):
                if c.execute('SELECT 1 FROM sqlite_master WHERE name=?', (table,)).fetchone():
                    out['files'] += c.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
    return out


def _admin_there(work, actor):
    """Whether the backup holds staff, and whether actor is an administrator in it."""
    if not datastore.exists(work, 'access'):
        return False, False
    try:
        return True, workspace.permissions(work, actor)['level'] == 'admin'
    except (ValueError, sqlite3.Error):
        return True, False


HEAD = ('Subnominal', 'Released to', 'Released to in the backup', 'Open lines', 'Open lines in the backup', 'Open AED', 'Open AED in the backup')


def check(home, path, work, actor, say=lambda text: None):
    """Unpack the databases of the backup at path into the empty folder work, ready for apply(). Returns what the screen shows."""
    path, work = Path(path), Path(work)
    files = {datastore.path('.', name).name: name for name in datastore.DATASETS}
    try:
        with ZipFile(path) as z:
            names = _entries(z)
            if not any(n in names for n, dataset in files.items() if dataset != 'access'):
                raise ValueError('This ZIP is not a workspace backup of this app. Choose one made with Create workspace backup.')
            info = json.loads(z.read(names['BACKUP_INFO.json'])) if 'BACKUP_INFO.json' in names else {}
            say('Unpacking the databases')
            for name, x in names.items():
                if name in files or name.split('/')[0] not in datastore.AREAS and name.count('/'):
                    _unpack(z, x, work / name)
            if amounts.needed(work) or compact.needed(work):  # made by an earlier version, which needs its own files for the upgrade
                say('Bringing the backup of an earlier version to this one')
                for name, x in names.items():
                    if name.split('/')[0] in ('objects', 'exception-runs'):
                        _unpack(z, x, work / name)
                amounts.migrate(work)
                compact.migrate(work, say)
    except sqlite3.DatabaseError as exc:
        raise ValueError(f'The backup is damaged: a database in it cannot be opened ({exc}). Nothing was changed.') from None
    except (BadZipFile, EOFError) as exc:
        raise ValueError(f'{path.name} cannot be read as a ZIP file ({exc}).') from None
    there = [name for name in datastore.DATASETS if datastore.exists(work, name)]
    for name in there:
        say(f'Checking {NAMES[name]}')
        try:
            with closing(_open(work, name)) as c:
                fine = c.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        except sqlite3.DatabaseError:
            fine = False
        if not fine:
            raise ValueError(f'The backup is damaged: {NAMES[name]} did not pass the check. Nothing was changed.')
    now, then = years.said(home), years.said(work)
    if then != now and (then or years.began(home)):
        raise ValueError(f'The backup is one of FY {then or "an earlier year"}, and this workspace is in {"FY " + now if now else "no financial year yet"}. Nothing was changed.')
    if any(not (linefiles.folder(work, table) / file).is_file() for table, file in linefiles.named(work) - linefiles.set_aside(work)):
        raise ValueError('The backup is not complete: lines of a register or of the Offset Pool are missing in it. Nothing was changed.')
    now, then = state(home), state(work)
    blank = ['', 0, '0.00']
    rows = [[s, *(x for pair in zip(now['subs'].get(s, blank), then['subs'].get(s, blank)) for x in pair)] for s in sorted({*now['subs'], *then['subs']})]
    has, admin = _admin_there(work, actor)
    return dict(name=path.name, made=str(info.get('created_utc') or '')[:16].replace('T', ' '), headers=HEAD, rows=rows, files=[now['files'], then['files']], access=has and admin, staff=has,
                originals=any(n.startswith(originals.FOLDER + '/') for n in names))


# ---- going back to it --------------------------------------------------------------------------------

def _same(meta):
    return ' OR '.join(f'x.{replica._q(k)} IS NOT m.{replica._q(k)} COLLATE BINARY' for k in meta['cols'])


def _there_again(home, c):
    """The uploaded originals that were cleared since the backup and are back from it can be downloaded again."""
    table, area = originals.TABLE, datastore.area(home, originals.FOLDER)
    rows = c.execute(f'SELECT m.id,m.path FROM main.{table} m JOIN b.{table} x ON x.id=m.id AND x.path=m.path WHERE m.cleared IS NOT NULL AND x.cleared IS NULL').fetchall()
    return c.executemany(f'UPDATE main.{table} SET cleared=NULL WHERE id=?', [(r[0],) for r in rows if (area / r[1]).is_file()]).rowcount if rows else 0


def _table(c, table):
    """Make a table the same as that of the attached backup b. Returns how many rows changed."""
    q, meta = replica._q(table), replica._meta(c, table)
    keys = [replica._q(k) for k in meta['pk']] if meta['without'] else [replica._q(meta['alias']) if meta['alias'] else 'rowid']
    on = lambda a, b: ' AND '.join(f'{a}.{k}={b}.{k}' for k in keys)
    rest = [replica._q(k) for k in meta['cols'] if replica._q(k) not in keys]
    cols = [*keys, *rest]
    differs = f"FROM b.{q} x LEFT JOIN main.{q} m ON {on('x', 'm')} WHERE m.{keys[0]} IS NULL OR {_same(meta)}"
    if table in KEPT:
        # The originals uploaded after the backup are still there, but belong to no register any more.
        gone = 0 if table != originals.TABLE else c.execute(f"UPDATE main.{q} SET ref='' WHERE ref<>'' AND NOT EXISTS(SELECT 1 FROM b.{q} x WHERE x.id={q}.id AND x.path={q}.path)").rowcount
        return gone + c.execute(f"INSERT OR IGNORE INTO main.{q}({','.join(cols)}) SELECT {','.join('x.' + k for k in cols)} FROM b.{q} x").rowcount
    count = c.execute(f'DELETE FROM main.{q} WHERE NOT EXISTS(SELECT 1 FROM b.{q} x WHERE {on("x", q)})').rowcount
    count += c.execute(f"INSERT OR REPLACE INTO main.{q}({','.join(cols)}) SELECT {','.join('x.' + k for k in cols)} {differs}").rowcount
    left = c.execute(f'SELECT (SELECT count(*) FROM main.{q})-(SELECT count(*) FROM b.{q}),(SELECT count(*) {differs})').fetchone()
    if tuple(left) != (0, 0):
        raise ValueError(f'The table {table} could not be brought back. Nothing was changed.')
    return count


def _dataset(home, work, dataset):
    """Make a database the same as that of the backup, in one transaction. Returns how many rows changed."""
    with closing(_open(work, dataset)) as b, closing(_open(home, dataset)) as c:
        with b:
            replica._ensure_schema(b, replica._schema(c))  # both have every table and column then
        c.commit()
        c.execute('PRAGMA foreign_keys=OFF')  # a parent may change before its lines do; checked below
        datastore.attach(c, work, dataset, 'b')
        changed = 0
        with c:
            c.execute('BEGIN IMMEDIATE')
            replica._ensure_schema(c, replica._schema(b))
            own = [r for r in c.execute("SELECT name,sql FROM main.sqlite_master WHERE type='trigger'").fetchall() if not r[0].startswith(replica.TRIGGER)]
            for name, _ in own:
                c.execute(f'DROP TRIGGER main.{replica._q(name)}')
            for table in replica._tables(c):
                changed += _table(c, table)
                if table == originals.TABLE:
                    changed += _there_again(home, c)
            for _, sql in own:
                c.execute(sql)
            wrong = lambda schema: c.execute(f'PRAGMA {schema}.foreign_key_check').fetchone()
            if wrong('main') and not wrong('b'):
                raise ValueError('The restored lines do not fit together. Nothing was changed.')
        c.execute('DETACH DATABASE b')
    return changed


def _files(home, path, work, say):
    """Put back the files of the backup that are missing. Returns how many."""
    done = 0
    for table, name in sorted(linefiles.named(work)):
        target = linefiles.folder(home, table) / name
        if not linefiles.where(home, table, name).is_file() and (linefiles.folder(work, table) / name).is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f'.{name}.part')
            shutil.copyfile(linefiles.folder(work, table) / name, tmp)
            linefiles.place(tmp, target)
            done += 1
    with ZipFile(path) as z:
        names = {n: x for n, x in _entries(z).items() if n.split('/')[0] in datastore.AREAS}
        for i, (name, x) in enumerate(names.items(), 1):
            area, _, rest = name.partition('/')
            target = datastore.area(home, area) / rest
            if i % 25 == 1:
                say(f'Putting back missing files, {i:,} of {len(names):,}')
            if not datastore.stored(home, area, rest).exists() and not target.with_name(target.name + '.gz').exists():
                tmp = work / 'file.part'
                _unpack(z, x, tmp)
                datastore.place(tmp, target)
                done += 1
    return done


def apply(home, path, work, access, reason, actor, save=lambda label, fn: fn(), say=lambda text: None):
    """Bring the workspace to the state of the backup that check() unpacked into work. access: staff, groups and features too.

    The present state is saved as a backup before: restoring that one undoes this. save wraps the saves (replica.Sharing.run)."""
    from intake import reason_text
    home, path, work, reason = Path(home), Path(path), Path(work), reason_text(reason)
    if access and not _admin_there(work, actor)[1]:
        raise ValueError('In the backup you are not an administrator, so its staff and features would lock you out. Restore without them.')
    say('Saving the present state')
    before = home / FOLDER / f'before-restore-{datetime.now():%Y%m%d-%H%M%S}.zip'
    before.parent.mkdir(parents=True, exist_ok=True)
    close_tools.zip_output(before, lambda z: close_tools.backup_into(home, z, ()))
    files = _files(home, path, work, say)
    sets = [name for name in ('inputs', 'pool', *(['access'] if access else [])) if datastore.exists(work, name)]

    def go():
        changed = 0
        for name in sets:
            say(f'Restoring {NAMES[name]}')
            changed += _dataset(home, work, name)
        workspace.note(home, actor, 'backup restored', f'{path.name}: {changed:,} rows changed. Before: {before.name}. Reason: {reason}')
        return changed
    return dict(rows=save('restore of a backup', go), files=files, before=str(before), access=bool(access))
