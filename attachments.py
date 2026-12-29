"""Files attached to an issue group, a line or a document: a mail, a scan, a picture, a workbook.

The file itself is kept byte for byte in the file area attachments, once however often it is attached: attachments/<first 2 of its SHA-256>/<first 32>/
<name>. On a shared workspace that is on the shared folder, and nothing of it stays on a PC. The table attachment says where each belongs. Taking one
out keeps who did it and when; the file goes once nothing is attached to it any more (tidy()).

A line keeps the files of the line it was split from. The files of a document are those of its number without the airline code, in every subnominal.
"""
import base64
import hashlib
import json
import logging
import os
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path

import datastore
import offsets
import originals
import pool

FOLDER = 'attachments'
KINDS = {'group': 'the group', 'line': 'the line', 'doc': 'the document'}
NOTE = 300
PASTED = 40 * 1024 * 1024   # a picture or file that comes through the page; any size can be chosen as a file
# Programs and scripts: nobody should be able to start one from here by a click on "Open".
PROGRAMS = set('ade adp app application appref-ms appx bat chm cmd com cpl diagcab dll dmg exe gadget hta img inf ins iso isp jar jnlp js jse lib library-ms lnk mde msc msi msix msp mst nsh pif pl ps1 ps1xml psc1 psd1 psm1 '
               'py pyc pyw pyz rb reg scr sct search-ms settingcontent-ms sh shb sys url vb vbe vbs vhd vhdx vxd website ws wsc wsf wsh xbap xll'.split())
JUST = 60   # seconds in which a file that was attached once more is not deleted: another PC may not know yet that it is


def prepare(c):
    c.execute("""CREATE TABLE IF NOT EXISTS attachment(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,key TEXT NOT NULL,sub TEXT NOT NULL DEFAULT '',name TEXT NOT NULL,path TEXT NOT NULL,bytes INTEGER NOT NULL,sha TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,gone_by TEXT,gone_at TEXT)""")
    c.execute('CREATE INDEX IF NOT EXISTS attachment_key ON attachment(kind,key)')


# ---- what a file belongs to --------------------------------------------------------------------------

def ancestors(c, uids):
    """{line: [the lines it was split from, the nearest first]} for those of these lines that are parts."""
    out, at = {}, {}
    for uid, parent in c.execute('SELECT line_uid,parent FROM main.item WHERE line_uid IN (SELECT value FROM json_each(?)) AND parent IS NOT NULL', (json.dumps(list(uids)),)):
        at[uid] = parent
    while at:
        found = {i: (uid, up) for i, uid, up in c.execute('SELECT id,line_uid,parent FROM main.item WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(sorted(set(at.values()))),))}
        step = {}
        for uid, i in at.items():
            if i in found:
                out.setdefault(uid, []).append(found[i][0])
                if found[i][1] is not None:
                    step[uid] = found[i][1]
        at = step
    return out


def target(home, c, kind, key):
    """(kind, key, subnominal) as they are stored. Raises for something that is not there."""
    kind, key = str(kind or ''), str(key or '').strip()
    if kind == 'group':
        import issue_groups
        return kind, str(issue_groups.find(c, key)['id']), ''
    if kind == 'line':
        r = c.execute('SELECT sub FROM main.item WHERE line_uid=?', (key.upper(),)).fetchone()
        if not r:
            import closed
            with closed.Closed(home, c, archives=True) as x:
                x.ids([key.upper()])
                r = c.execute('SELECT sub FROM item WHERE line_uid=?', (key.upper(),)).fetchone()
        if not r:
            raise ValueError(f'Line {key[:30]} was not found.')
        return kind, key.upper(), r[0]
    if kind == 'doc' and 1 <= len(key) <= 150:
        return kind, offsets.ten(key), ''
    raise ValueError('Choose a group, a line or a document.')


def _live(c, kind, keys):
    keys = [str(k) for k in keys]
    return c.execute('SELECT * FROM attachment WHERE kind=? AND key IN (SELECT value FROM json_each(?)) AND gone_at IS NULL ORDER BY id', (kind, json.dumps(keys))).fetchall() if keys else []


def _shown(r, about=''):
    return dict(id=r['id'], kind=r['kind'], key=r['key'], name=r['name'], bytes=r['bytes'], note=r['note'], by=r['actor'], at=str(r['at'])[:16], about=about)


def of(home, c, kind, key, wide=True):
    """The files of one group, line or document. wide: for a line also those of the lines it was split from and of its document."""
    kind, key, _ = target(home, c, kind, key)
    out = [_shown(r) for r in _live(c, kind, [key])]
    if kind == 'line' and wide:
        for uid in ancestors(c, [key]).get(key, ()):
            out += [_shown(r, f'Line {uid}, which this one was split from') for r in _live(c, 'line', [uid])]
        doc = c.execute('SELECT doc FROM item WHERE line_uid=?', (key,)).fetchone()
        if doc and doc[0]:
            out += [_shown(r, f'Document {offsets.ten(doc[0])}') for r in _live(c, 'doc', [offsets.ten(doc[0])])]
    return out


def of_lines(c, rows):
    """The files of these lines, of those they were split from, and of their documents. rows: (Line ID, document)."""
    if not rows or not c.execute("SELECT 1 FROM attachment WHERE kind<>'group' AND gone_at IS NULL LIMIT 1").fetchone():
        return []
    above = ancestors(c, [uid for uid, _ in rows])
    return ([_shown(r, f'Line {r["key"]} in {r["sub"]}') for r in _live(c, 'line', {u for uid, _ in rows for u in (uid, *above.get(uid, ()))})]
            + [_shown(r, f'Document {r["key"]}') for r in _live(c, 'doc', {offsets.ten(d) for _, d in rows if d})])


def counts(c, rows):
    """How many files there are for each line of a list, given as (Line ID, document): its own, those of the lines it was split from, and of its document."""
    if not rows or not c.execute('SELECT 1 FROM attachment WHERE gone_at IS NULL LIMIT 1').fetchone():
        return [0] * len(rows)
    above = ancestors(c, [uid for uid, _ in rows])
    lines = {u for uid, _ in rows for u in (uid, *above.get(uid, ()))}
    n = {kind: dict(c.execute('SELECT key,count(*) FROM attachment WHERE kind=? AND gone_at IS NULL AND key IN (SELECT value FROM json_each(?)) GROUP BY key', (kind, json.dumps(sorted(keys)))))
         for kind, keys in (('line', lines), ('doc', {offsets.ten(d) for _, d in rows if d}))}
    return [sum(n['line'].get(u, 0) for u in (uid, *above.get(uid, ()))) + (n['doc'].get(offsets.ten(doc), 0) if doc else 0) for uid, doc in rows]


def listing(home, kind, key):
    with closing(pool.db(home)) as c:
        return dict(rows=of(home, c, kind, key))


# ---- attaching ---------------------------------------------------------------------------------------

def _name(text):
    name = ' '.join(str(text or '').replace('\\', '/').split('/')[-1].split()).strip('. ')
    name = ''.join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*')[:200]
    if not name:
        raise ValueError('The file has no name.')
    if name.rpartition('.')[2].casefold() in PROGRAMS:
        raise ValueError(f'{name[:80]} is a program or a script. Attach documents, pictures, mails or archives.')
    return name


def _store(home, source, name):
    """Keep the bytes of an open file. Returns (path in the area, size, SHA-256)."""
    area = datastore.area(home, FOLDER)
    area.mkdir(parents=True, exist_ok=True)
    tmp, digest, size = area / f'.{uuid.uuid4().hex}.part', hashlib.sha256(), 0
    try:
        with open(tmp, 'wb') as out:
            while block := source.read(originals.CHUNK):
                digest.update(block)
                size += len(block)
                out.write(block)
        if not size:
            raise ValueError(f'{name} is empty.')
        sha = digest.hexdigest()
        own = area / sha[:2] / sha[:32]
        there = [p for p in own.iterdir() if p.is_file() and not p.name.endswith('.part') and p.stat().st_size == size] if own.is_dir() else []
        if there:
            place = there[0]
            os.utime(place)  # see JUST
        else:
            own.mkdir(parents=True, exist_ok=True)
            place = own / originals._short(name)
            os.utime(tmp, (time.time() - 3600,) * 2)
            os.replace(tmp, place)
        return place.relative_to(area).as_posix(), size, sha
    finally:
        tmp.unlink(missing_ok=True)


def _note(value):
    value = ' '.join(str(value or '').split())
    if len(value) > NOTE:
        raise ValueError(f'What it is about: at most {NOTE} characters.')
    return value


def add(home, kind, key, files, actor, note='', say=lambda text: None):
    """Attach files, given as paths or as (name, bytes). Those that are attached there already are left out."""
    note, done, same = _note(note), [], []
    given = [(_name(f[0]), f[1]) if isinstance(f, tuple) else (_name(Path(f).name), Path(f)) for f in files]  # all names first: nothing is half done
    if not given:
        raise ValueError('Choose at least one file.')
    with closing(pool.db(home)) as c:
        target(home, c, kind, key)
    for _, f in given:
        if isinstance(f, Path):
            datastore.fits(home, f)
    import io
    stored = []
    for n, (name, f) in enumerate(given, 1):
        say(f'Attaching {n} of {len(given)}: {name}')
        with (open(f, 'rb') if isinstance(f, Path) else io.BytesIO(f)) as source:
            stored.append((name, *_store(home, source, name)))
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        kind, key, sub = target(home, c, kind, key)
        for name, path, size, sha in stored:
            if c.execute('SELECT 1 FROM attachment WHERE kind=? AND key=? AND sha=? AND gone_at IS NULL', (kind, key, sha)).fetchone():
                same.append(name)
                continue
            c.execute('INSERT INTO attachment(kind,key,sub,name,path,bytes,sha,note,actor) VALUES(?,?,?,?,?,?,?,?,?)', (kind, key, sub, name, path, size, sha, note, actor))
            done.append(name)
        if done and kind == 'group':
            import issue_groups
            issue_groups.log(c, int(key), f'Attached {", ".join(done[:5])}' + (f' and {len(done) - 5} more' if len(done) > 5 else ''), actor)
        rows = of(home, c, kind, key)
    return dict(added=len(done), same=same, rows=rows)


def paste(home, kind, key, name, data, actor, note=''):
    """Attach what was pasted into the page or dropped on it: a data URL."""
    head, _, body = str(data or '').partition(',')
    if not head.startswith('data:') or not head.endswith(';base64'):
        raise ValueError('This cannot be attached. Save it as a file and choose it.')
    if len(body) > PASTED * 4 // 3 + 4:
        raise ValueError(f'What is pasted or dropped can have {PASTED // 1024 // 1024} MB. Use "Attach files" for a larger file.')
    try:
        raw = base64.b64decode(body, validate=True)
    except ValueError:
        raise ValueError('This cannot be attached. Save it as a file and choose it.') from None
    return add(home, kind, key, [(name, raw)], actor, note)


def remove(home, ident, actor, admin=False):
    """Take a file out: who attached it, or an administrator."""
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = _row(c, ident)
        if r['actor'] != actor and not admin:
            raise ValueError('Only the person who attached a file, or an administrator, can take it out.')
        c.execute('UPDATE attachment SET gone_by=?,gone_at=CURRENT_TIMESTAMP WHERE id=?', (actor, r['id']))
        if r['kind'] == 'group':
            import issue_groups
            issue_groups.log(c, int(r['key']), f'Took out {r["name"]}', actor)
        rows = of(home, c, r['kind'], r['key'])
    tidy(home, [r['path']])
    return dict(name=r['name'], rows=rows)


def _row(c, ident):
    r = c.execute('SELECT * FROM attachment WHERE id=? AND gone_at IS NULL', (int(ident) if str(ident).isdigit() else -1,)).fetchone()
    if not r:
        raise ValueError('This file is not attached any more.')
    return r


# ---- giving it back ----------------------------------------------------------------------------------

def _copy(home, r, dest):
    """Write the file of a row to dest, compared with what was attached."""
    source = datastore.stored(home, FOLDER, r['path'])
    tmp, digest = dest.with_name(f'.{uuid.uuid4().hex}.part'), hashlib.sha256()
    try:
        try:
            source = open(source, 'rb')
        except FileNotFoundError:
            raise ValueError(f'{r["name"]} is not in the folder of the attachments any more.') from None
        with source, open(tmp, 'wb') as out:
            while block := source.read(originals.CHUNK):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != r['sha']:
            raise ValueError(f'{r["name"]} was changed in the folder after it was attached, so it is not the same file any more.')
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def name_of(home, ident):
    with closing(pool.db(home)) as c:
        return _row(c, ident)['name']


def save(home, ident, dest):
    dest = Path(dest)
    for root in {Path(home), datastore.area(home, FOLDER).parent}:
        if dest.resolve().is_relative_to(root.resolve()):
            raise ValueError('Save the file outside the data folder of the app.')
    with closing(pool.db(home)) as c:
        r = _row(c, ident)
    _copy(home, r, dest)
    return dict(name=dest.name)


def viewed():
    return Path(tempfile.gettempdir()) / 'Project17029-attachments'


def view(home, ident):
    """A copy to look at, in the temporary folder of this PC: what somebody changes there changes nothing here. Copies of earlier days go."""
    top = viewed()
    if top.is_dir():
        for d in top.iterdir():
            try:
                if time.time() - d.stat().st_mtime > 86400:
                    for p in d.iterdir():
                        p.unlink()
                    d.rmdir()
            except OSError:  # still open
                pass
    with closing(pool.db(home)) as c:
        r = _row(c, ident)
    if r['name'].rpartition('.')[2].casefold() in PROGRAMS:
        raise ValueError('Programs are not opened from here.')
    folder = top / uuid.uuid4().hex[:12]
    folder.mkdir(parents=True)
    return _copy(home, r, folder / originals._short(r['name']))


# ---- what goes with a line, and cleaning up ----------------------------------------------------------

def rejoin(c, parent, parts):
    """A split is undone: the files of the parts belong to the line again."""
    c.executemany("UPDATE attachment SET key=? WHERE kind='line' AND key=?", ((parent, p) for p in parts))


def paths_of(c, sub):
    """The files of the lines of a subnominal, before it is erased, for tidy()."""
    return [r[0] for r in c.execute('SELECT DISTINCT path FROM attachment WHERE sub=?', (sub,))]


def tidy(home, paths=None):
    """Delete files nothing is attached to: these, or all that are older than a day. Returns (files, bytes)."""
    area = datastore.area(home, FOLDER)
    try:
        some = [area / p for p in paths] if paths is not None else [p for p in area.rglob('*') if p.is_file() and time.time() - p.stat().st_mtime > 86400] if area.is_dir() else []
        with closing(pool.db(home)) as c:
            live = {r[0] for r in c.execute('SELECT DISTINCT path FROM attachment WHERE gone_at IS NULL')}
        n = size = 0
        for p in some:
            if p.relative_to(area).as_posix() in live or not p.is_file() or time.time() - p.stat().st_mtime < JUST:
                continue
            room = p.stat().st_size
            p.unlink()
            n, size = n + 1, size + room
            for d in (p.parent, p.parent.parent):
                if d != area and not any(d.iterdir()):
                    d.rmdir()
        return n, size
    except OSError:  # somebody reads it, or the folder is away: another time
        logging.info('Attachments could not be tidied up.', exc_info=True)
        return 0, 0
