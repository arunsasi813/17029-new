"""Reports saved as on a date: the summary, the ageing, the final remarks, and every open line with its comment.

save() keeps the Exception Pool as it is now under a date and a title. The tables of the report go
to one row of report_copy; the open lines go to Parquet files in the file area saved-reports, which
is in the shared folder on a shared workspace. The ageing is worked out for the date given. A copy
never changes, and its lines are read only when somebody opens, exports or compares it.

compare() sets a copy beside a later one, or beside the pool of today: lines that are new, lines
that were cleared, and lines whose amount, remark, comment, notes or account changed.
"""
import csv
import json
import os
import re
import shutil
import tempfile
import zlib
from contextlib import closing
from datetime import date
from decimal import Decimal
from heapq import merge
from itertools import islice
from operator import itemgetter
from pathlib import Path
from uuid import uuid4

import closed
import datastore
import engine as e
import gl_dates
import more_notes
import offsets
import pool
import report_style
import reports
import sides
import wildcard

AREA = 'saved-reports'
PART = 300_000  # lines in one file, about 10 MB
NOW = 'now'  # the pool of today, in place of a saved copy
MORE = ('branch', 'tag', 'ofdoc', 'ccy', 'fc', 'state')
MONEY, TEXT = 'DECIMAL(18,2)', 'VARCHAR'
COLUMNS = (('uid', TEXT), ('sub', TEXT), ('period', TEXT), ('doc', TEXT), ('inv', TEXT), ('gl', TEXT), ('basis', TEXT), ('basis_is', TEXT), ('bucket', TEXT), ('aed', MONEY),
           ('comment', TEXT), ('remarks', TEXT), ('notes', TEXT), ('later', TEXT), ('later_period', TEXT), ('later_source', TEXT), ('account', TEXT), ('entry', TEXT),
           ('branch', TEXT), ('tag', TEXT), ('ofdoc', TEXT), ('ccy', TEXT), ('fc', MONEY), ('state', TEXT), *((k, TEXT) for k in more_notes.FIELDS))
SHOWN = ', '.join({'gl': gl_dates.sql(gl='gl'), 'basis': gl_dates.sql(gl='basis', period="''")}.get(k, k) for k, _ in COLUMNS)  # of a saved report, also one an earlier version saved
LINE_HEAD = (*reports.OPEN_HEAD[:-2], 'Branch', 'Sale / Refund', 'OF DOC', 'Currency', 'Entered Value', 'State', *more_notes.NAMES)
LIST_HEAD = ('Copy', 'As on', 'Title', 'Subnominal', 'Open lines', 'Open AED', 'Saved', 'By', 'Note')
VIEWS = ('summary', 'ageing', 'remarks', 'lines')
CHANGE = {'new': 'New lines', 'cleared': 'Cleared lines', 'changed': 'Changed lines'}
TOTAL_HEAD = ('Subnominal', 'Lines then', 'AED then', 'Lines cleared', 'Cleared AED', 'Lines new', 'New AED', 'Lines with another amount', 'Amount change AED', 'Lines now', 'AED now', 'Lines with other notes')
REMARK_HEAD = ('Final remarks', 'Lines then', 'AED then', 'Lines now', 'AED now', 'Change AED')
DIFF_HEAD = {
    'new': ('Line ID', 'Subnominal', 'Period', 'Document', 'Invoice', 'Accounted AED', 'Final remarks', 'Comment', 'Account'),
    'cleared': ('Line ID', 'Subnominal', 'Period', 'Document', 'Invoice', 'Accounted AED', 'Final remarks', 'Comment', 'Account', 'What became of it'),
    'changed': ('Line ID', 'Subnominal', 'Period', 'Document', 'Accounted AED then', 'Accounted AED now', 'Final remarks then', 'Final remarks now', 'Comment then', 'Comment now', 'Account then', 'Account now', 'Notes now'),
}
NOTED = ('remarks', 'comment', 'notes', 'account')


def prepare(c):
    # files: [[name, lines, bytes], …]; payload: the tables of the report, compressed.
    c.execute("CREATE TABLE IF NOT EXISTS report_copy(id TEXT PRIMARY KEY,day TEXT NOT NULL,title TEXT NOT NULL,note TEXT NOT NULL,sub TEXT NOT NULL,detailed INTEGER NOT NULL,later INTEGER NOT NULL,"
              "lines INTEGER NOT NULL,aed TEXT NOT NULL,files TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,removed_by TEXT NOT NULL DEFAULT '',removed_at TEXT NOT NULL DEFAULT '',"
              "removed_reason TEXT NOT NULL DEFAULT '',payload BLOB NOT NULL)")


def _lit(text):
    return "'" + str(text).replace("'", "''") + "'"


def _plain(rows):
    return [[str(v) if isinstance(v, Decimal) else v for v in r] for r in rows]


# ---- saving ------------------------------------------------------------------------------------------

def _day(text):
    text = str(text or '').strip()
    try:
        day = date.fromisoformat(text) if text else date.today()
    except ValueError:
        raise ValueError('Choose the date as YYYY-MM-DD.') from None
    if not 2000 <= day.year <= 2100:
        raise ValueError('Choose a date between 2000 and 2100.')
    return day


def _words(value, what, most):
    value = ' '.join(str(value or '').split())
    if len(value) > most or re.search(r'[\x00-\x1f\ud800-\udfff]', value):
        raise ValueError(f'{what}: use plain text of at most {most} characters.')
    return value


def write_lines(rows, folder):
    """Write rows, with COLUMNS from left to right and by subnominal, document and Line ID, to Parquet files in folder; returns
    [(path, lines)] and the AED total. They come in that order from the pool, as sorting here takes hundreds of MB."""
    rows, out, total = iter(rows), [], e.ZERO
    folder = Path(folder)
    columns = '{' + ', '.join(f'{_lit(k)}: {_lit(t)}' for k, t in COLUMNS) + '}'
    names = ', '.join(k for k, _ in COLUMNS)
    with closing(datastore.duck(folder / 'tmp')) as db:
        db.execute('SET threads=1')
        while True:
            text, count = folder / 'lines.csv', 0
            with open(text, 'w', encoding='utf-8', newline='') as f:
                w = csv.writer(f, quoting=csv.QUOTE_NOTNULL, lineterminator='\n')
                for r in islice(rows, PART):
                    w.writerow(r); count += 1; total += r[9]
            if not count and out:
                break
            path = folder / f'{len(out)}.parquet'
            db.execute(f"COPY (SELECT {names} FROM read_csv({_lit(text)}, header=false, delim=',', quote='\"', escape='\"', columns={columns}, auto_detect=false, strict_mode=true, "
                       f"parallel=false, new_line='\\n', allow_quoted_nulls=false, max_line_size=1000000)) TO {_lit(path)} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 50000)")
            if db.execute(f'SELECT count(*) FROM read_parquet({_lit(path)})').fetchone()[0] != count:
                raise RuntimeError('The saved lines could not be read back.')
            out.append((path, count))
            if count < PART:
                break
        kept = db.execute(f"SELECT coalesce(sum(aed),0) FROM {_reader([p for p, _ in out])}").fetchone()[0]
    text.unlink(missing_ok=True)
    if kept != total:
        raise RuntimeError('The saved lines do not add up to the pool.')
    return out, total


def _reader(paths, db=None):
    """These files as a table. db: they are of a saved report, whose files may lack the columns that came later."""
    source = 'read_parquet([' + ', '.join(_lit(p) for p in paths) + '])'
    have = {r[0] for r in db.execute(f'DESCRIBE SELECT * FROM {source}').fetchall()} if db else None
    late = [k for k in more_notes.FIELDS if have and k not in have]
    return f"(SELECT *,{','.join(f"'' AS {k}" for k in late)} FROM {source})" if late else source


def _pool_lines(c, sub, day, detailed, later):
    return reports.open_lines(c, sub, day, detailed, later, ''.join(',' + k for k in MORE), ' ORDER BY sub,doc,line_uid')


def save(home, q, actor, say=lambda text: None):
    """Keep the report and the open lines as they are now, as on the date given: of both tabs, each shows its own of it."""
    with sides.whole():
        return _save(home, q, actor, say)


def _save(home, q, actor, say):
    day, title, note = _day(q.get('day')), _words(q.get('title'), 'Title', 80), _words(q.get('note'), 'Note', 500)
    sub, detailed, later = reports.clip(str(q.get('sub') or '')), q.get('age_mode') == 'detailed', q.get('age_status') == 'next-month'
    title = title or f'Report as on {day:%d %b %Y}'
    placed, folder, key = [], datastore.area(home, AREA), uuid4().hex
    with tempfile.TemporaryDirectory(prefix='project17029-copy-') as tmp:
        with closing(offsets.connect(home)) as c, c:
            c.execute('BEGIN')
            if not c.execute('SELECT 1 FROM scope' + (' WHERE sub=?' if sub else '') + ' LIMIT 1', (sub,) if sub else ()).fetchone():
                raise ValueError(f'{sub or "The workspace"} has no Exception Pool yet.')
            say('Working out the report')
            summary, ageing = reports.snapshot(c, sub, day, detailed, later)
            tables = dict(summary=_plain(summary), ageing=_plain(ageing), remarks=_plain(reports.remarks_month(c, sub)))
            say('Saving the open lines with their comments and final remarks')
            files, total = write_lines(_pool_lines(c, sub, day, detailed, later), tmp)
        try:
            for i, (path, _) in enumerate(files):
                placed.append(folder / f'{key}-{i}.parquet')
                datastore.place(path, placed[-1])
            kept = [[p.name, n, p.stat().st_size] for p, (_, n) in zip(placed, files)]
            with closing(pool.db(home)) as c, c:
                c.execute('BEGIN IMMEDIATE')
                c.execute("INSERT OR IGNORE INTO id_registry VALUES('copy',0)")
                c.execute("UPDATE id_registry SET last=last+1 WHERE kind='copy'")
                ident = f"R{c.execute('SELECT last FROM id_registry WHERE kind=?', ('copy',)).fetchone()[0]:05d}"
                c.execute('INSERT INTO report_copy(id,day,title,note,sub,detailed,later,lines,aed,files,actor,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                          (ident, day.isoformat(), title, note, sub, int(detailed), int(later), sum(n for _, n in files), str(total), json.dumps(kept), actor, zlib.compress(json.dumps(tables, ensure_ascii=False).encode(), 9)))
        except BaseException:
            for p in placed:
                p.unlink(missing_ok=True)
            raise
    return dict(id=ident, day=day.isoformat(), title=title, lines=sum(n for _, n in files), aed=str(total), bytes=sum(k[2] for k in kept))


# ---- opening -----------------------------------------------------------------------------------------

def _copy(c, ident):
    ident = str(ident or '').strip().upper()
    r = c.execute('SELECT * FROM report_copy WHERE id=?', (ident,)).fetchone()
    if not r:
        raise ValueError('The saved report was not found.')
    if r['removed_at']:
        raise ValueError(f'{r["id"]} was removed: {r["removed_reason"]}')
    return r


def _paths(home, r, temp):
    """The files of a copy. On a shared workspace they are fetched to temp once, so turning pages needs no network."""
    folder, shared, out = datastore.area(home, AREA), datastore.sharing(home), []
    for name, _, size in json.loads(r['files']):
        path, near = folder / name, Path(temp) / name
        if shared and near.is_file():
            out.append(near)
            continue
        try:
            if path.stat().st_size != size:
                raise ValueError(f'The file of {r["id"]} is damaged: {path}')
            if shared:
                part = near.with_name(f'{name}.{uuid4().hex}.part')
                shutil.copyfile(path, part)
                os.replace(part, near)
        except OSError:
            raise ValueError(f'The file of {r["id"]} cannot be read: {path}. Check that the shared folder is connected.') from None
        out.append(near if shared else path)
    return out


def _facts(r):
    return dict({k: r[k] for k in ('id', 'day', 'title', 'note', 'sub', 'lines', 'aed', 'actor', 'at')}, detailed=bool(r['detailed']), later=bool(r['later']))


def listing(home):
    with closing(pool.db(home)) as c:
        rows = c.execute("SELECT id,day,title,sub,lines,aed,substr(at,1,16),actor,note,files FROM report_copy WHERE removed_at='' ORDER BY day DESC,id DESC LIMIT 500").fetchall()
    return dict(headers=LIST_HEAD, rows=[[*tuple(r)[:3], r[3] or 'All', *tuple(r)[4:9]] for r in rows], bytes=sum(f[2] for r in rows for f in json.loads(r['files'])))


def _where(q):
    """The filters of the lines of a copy: (SQL, arguments)."""
    sql, args = ' WHERE 1=1', []
    sub, doc, remark = reports.clip(str(q.get('sub') or '')), wildcard.clean(q.get('doc')), ' '.join(str(q.get('remark') or '').split())
    if sub:
        sql += ' AND sub=?'; args.append(sub)
    if doc:
        more, extra = wildcard.pool(doc)
        sql += ' AND ' + more.replace(' LIKE ', ' ILIKE '); args += extra
    if remark:
        sql += ' AND lower(trim(remarks))=lower(?)'; args.append('' if remark == '(Blank)' else remark)
    if str(q.get('bucket') or '').strip():
        sql += ' AND bucket=?'; args.append(q['bucket'].strip())
    return sql, args


def read(home, q, temp):
    """One copy: its facts, and one of its tables or a page of its lines. temp: a folder for files fetched from the share."""
    view = q.get('view') or 'summary'
    if view not in VIEWS:
        raise ValueError('Choose a table of the saved report.')
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    with closing(pool.db(home)) as c:
        r, beyond, some = _copy(c, q.get('id')), sides.only(c), sides.mine(c)
    out = dict(_facts(r), view=view)
    if view != 'lines':
        rows = _tables(r, some)[view]
        return dict(out, headers=dict(summary=reports.SUMMARY_HEAD, ageing=reports.AGE_HEAD, remarks=reports.REMARKS_HEAD)[view], rows=rows, total=len(rows), page=0)
    where, args = _where(q)
    where += '' if str(q.get('sub') or '').strip() else beyond
    with closing(datastore.duck()) as db:
        source = _reader(_paths(home, r, temp), db)
        total, aed = db.execute(f'SELECT count(*),coalesce(sum(aed),0) FROM {source}{where}', args).fetchone()
        page = min(page, max(0, (total - 1) // size))
        ids = db.execute(f'SELECT uid FROM {source}{where} ORDER BY sub,doc,uid LIMIT {size} OFFSET {page * size}', args).fetchall()  # sorting whole lines takes hundreds of MB
        rows = db.execute(f"SELECT {SHOWN} FROM {source} WHERE uid IN ({','.join(_lit(r[0]) for r in ids)}) ORDER BY sub,doc,uid").fetchall() if ids else []
    return dict(out, headers=LINE_HEAD, rows=_plain(rows), total=total, page=page, shown_aed=str(e.round2(aed)))


def _stream(db, sql, args=()):
    cur = db.cursor()
    try:
        cur.execute(sql, args)
        while batch := cur.fetchmany(5000):
            yield from batch
    finally:
        cur.close()


def _tables(r, some):
    """The tables of a copy, of the subnominals some (None: all of them), the summary with the total of these."""
    tables = json.loads(zlib.decompress(r['payload']))
    if some is None:
        return tables
    tables = {k: [x for x in rows if x[0] in some] for k, rows in tables.items()}
    if tables['summary']:
        columns = list(zip(*tables['summary']))[1:]
        tables['summary'].append(['Total', *(str(sum(map(Decimal, x), e.ZERO)) if isinstance(x[0], str) else sum(x) for x in columns)])
    return tables


def _in_order(db, paths, beyond=''):
    """The lines of a copy by subnominal, document and Line ID: each file has them in this order, so they only need merging."""
    return merge(*(_stream(db, f'SELECT {SHOWN} FROM {_reader([p], db)} WHERE 1=1{beyond}') for p in paths), key=itemgetter(1, 3, 0))


def _basis(r):
    return [('Saved report', r['id']), ('As on', r['day']), ('Title', r['title']), ('Note', r['note']), ('Saved at', f'{r["at"]} UTC'), ('Saved by', r['actor']), ('Scope', r['sub'] or 'All subnominals'),
            ('Population', 'The open lines at the time of saving, with the comments, final remarks and accounts they had then.'), ('Ageing', f'As on {r["day"]}. Single valid OF GL Date; else period-end (flagged).')]


def export(home, ident, dest, temp):
    """A saved report as the Excel workbook the report had on that day."""
    with closing(pool.db(home)) as c:
        r, beyond, some = _copy(c, ident), sides.only(c), sides.mine(c)
    tables = _tables(r, some)
    number = lambda rows, at: [[Decimal(v) if i in at and v not in (None, '') else v for i, v in enumerate(row)] for row in rows]
    facts = [('As on', r['day']), ('Subnominal', r['sub'] or 'All subnominals'), ('Saved report', r['id'])]
    with report_style.Book(dest, r['title'], facts) as b, closing(datastore.duck()) as db:
        db.execute('SET threads=1')
        lines = _in_order(db, _paths(home, r, temp), beyond)
        reports.write_report(b, 'all', number(tables['summary'], (1, 3, 6, 7, 8, 9)), number(tables['ageing'], (3,)), number(tables['remarks'], (4,)), lines, r['detailed'], _basis(r), LINE_HEAD)
    return Path(dest).name


def remove(home, ident, reason, actor):
    """Delete the files of a copy; what it was and why it went stays in the register."""
    from intake import reason_text
    reason = reason_text(reason)
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        r = _copy(c, ident)
        c.execute("UPDATE report_copy SET removed_by=?,removed_at=CURRENT_TIMESTAMP,removed_reason=?,files='[]',payload=? WHERE id=?", (actor, reason, b'', r['id']))
    for name, _, _ in json.loads(r['files']):
        try:
            (datastore.area(home, AREA) / name).unlink(missing_ok=True)
        except OSError:  # open on another PC: only its space stays in use
            pass
    return dict(id=r['id'], title=r['title'])


# ---- comparing ---------------------------------------------------------------------------------------

def compare(home, then, now, folder, say=lambda text: None):
    """Compare two saved copies, or a copy with the pool of today. The lines that differ go to folder/diff.parquet, for changes()."""
    folder = Path(folder)
    now = now or NOW
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        a = _copy(c, then)
        b = None if now == NOW else _copy(c, now)
        if b and b['id'] == a['id']:
            raise ValueError('Choose two different reports.')
        if b and (b['day'], b['id']) < (a['day'], a['id']):
            a, b = b, a
        sub, beyond = a['sub'] or (b['sub'] if b else ''), sides.only(c)
        if b and a['sub'] and b['sub'] and a['sub'] != b['sub']:
            raise ValueError(f'{a["id"]} is about {a["sub"]} and {b["id"]} about {b["sub"]}.')
        first = _paths(home, a, folder)
        if b:
            second = _paths(home, b, folder)
        else:
            say('Reading the pool of today')
            second = [p for p, _ in write_lines(_pool_lines(c, sub, date.today(), False, False), folder)[0]]
    say('Comparing the lines')
    only = f' WHERE sub={_lit(sub)}' if sub else ' WHERE 1=1' + beyond
    keep = ', '.join(('uid', 'sub', 'period', 'doc', 'inv', 'aed', *NOTED))
    part = folder / f'.{uuid4().hex}.parquet'
    with closing(datastore.duck(folder / 'tmp')) as db:
        for name, paths in (('a', first), ('b', second)):
            db.execute(f'CREATE VIEW {name} AS SELECT {keep} FROM {_reader(paths)}{only}')
        differs = ' OR '.join(f'a.{k} IS DISTINCT FROM b.{k}' for k in NOTED)
        db.execute(f"""COPY (SELECT CASE WHEN a.uid IS NULL THEN 'new' WHEN b.uid IS NULL THEN 'cleared' ELSE 'changed' END kind, coalesce(b.uid,a.uid) uid, coalesce(b.sub,a.sub) sub,
            coalesce(b.period,a.period) period, coalesce(b.doc,a.doc) doc, coalesce(b.inv,a.inv) inv, a.aed aed_then, b.aed aed_now, {', '.join(f'a.{k} {k}_then, b.{k} {k}_now' for k in NOTED)},
            a.uid IS NOT NULL AND b.uid IS NOT NULL AND ({differs}) noted
            FROM a FULL JOIN b ON a.uid=b.uid WHERE a.uid IS NULL OR b.uid IS NULL OR a.aed<>b.aed OR {differs} ORDER BY kind, sub, doc, uid) TO {_lit(part)} (FORMAT PARQUET, COMPRESSION ZSTD)""")
        diff = f'read_parquet({_lit(part)})'
        rows = db.execute(f"""SELECT s.sub, coalesce(x.n,0), coalesce(x.v,0), coalesce(d.gone,0), coalesce(d.gone_v,0), coalesce(d.come,0), coalesce(d.come_v,0), coalesce(d.other,0), coalesce(d.other_v,0), coalesce(y.n,0), coalesce(y.v,0), coalesce(d.noted,0)
            FROM (SELECT sub FROM a UNION SELECT sub FROM b) s LEFT JOIN (SELECT sub,count(*) n,sum(aed) v FROM a GROUP BY sub) x USING(sub) LEFT JOIN (SELECT sub,count(*) n,sum(aed) v FROM b GROUP BY sub) y USING(sub)
            LEFT JOIN (SELECT sub, count(*) FILTER (kind='cleared') gone, sum(aed_then) FILTER (kind='cleared') gone_v, count(*) FILTER (kind='new') come, sum(aed_now) FILTER (kind='new') come_v,
              count(*) FILTER (kind='changed' AND aed_then<>aed_now) other, sum(aed_now-aed_then) FILTER (kind='changed') other_v, count(*) FILTER (noted) noted FROM {diff} GROUP BY sub) d USING(sub) ORDER BY 1""").fetchall()
        marks = db.execute("""SELECT coalesce(x.r,y.r), coalesce(x.n,0), coalesce(x.v,0), coalesce(y.n,0), coalesce(y.v,0), coalesce(y.v,0)-coalesce(x.v,0) FROM (SELECT trim(remarks) r,count(*) n,sum(aed) v FROM a GROUP BY 1) x
            FULL JOIN (SELECT trim(remarks) r,count(*) n,sum(aed) v FROM b GROUP BY 1) y ON x.r=y.r ORDER BY 1""").fetchall()
        count = dict(db.execute(f'SELECT kind,count(*) FROM {diff} GROUP BY kind').fetchall())
    os.replace(part, folder / 'diff.parquet')
    tidy = lambda rows: [[str(e.round2(v)) if isinstance(v, Decimal) else int(v) if isinstance(v, int) else v for v in r] for r in rows]
    rows, marks = tidy(rows), tidy([[r[0] or '(Blank)', *r[1:]] for r in marks])
    if len(rows) > 1:
        rows.append(['Total', *(str(sum((Decimal(r[i]) for r in rows), e.ZERO)) if isinstance(rows[0][i], str) else sum(r[i] for r in rows) for i in range(1, len(TOTAL_HEAD)))])
    side = lambda r: dict(_facts(r)) if r else dict(id=NOW, day=date.today().isoformat(), title='Exception Pool now')
    return dict(then=side(a), now=side(b), sub=sub, headers=TOTAL_HEAD, rows=rows, remark_headers=REMARK_HEAD, remark_rows=marks, count={k: count.get(k, 0) for k in CHANGE})


def _became(files, uids):
    """What the pool says today about lines that are not in the later report. files: closed.Closed."""
    out, c = {}, files.c
    files.clear()
    files.ids(uids)
    for i in range(0, len(uids), 500):
        some = uids[i:i + 500]
        for uid, state, group, code in c.execute("SELECT i.line_uid,i.state,i.reco_group,coalesce((SELECT code FROM offset_batch_member WHERE child=i.reco_group),i.reco_group) FROM item i "
                                                 f"WHERE i.line_uid IN ({','.join('?' * len(some))})", some):
            day = c.execute('SELECT day FROM offset_group WHERE id=?', (group,)).fetchone() if state == 'offset' and group else None
            out[uid] = f'Offset {code}' + (f' on {day[0]}' if day else '') if state == 'offset' else {'superseded': 'Split into parts', 'open': 'Open again', 'pending': 'Open again'}.get(state, 'Taken out of the pool')
    return out


FIELDS = {
    'new': 'uid,sub,period,doc,inv,aed_now,remarks_now,comment_now,account_now',
    'cleared': 'uid,sub,period,doc,inv,aed_then,remarks_then,comment_then,account_then',
    'changed': 'uid,sub,period,doc,aed_then,aed_now,remarks_then,remarks_now,comment_then,comment_now,account_then,account_now,notes_now',
}


def _changes(home, db, folder, kind, sub, tail=''):
    """Rows of one kind of change, as DIFF_HEAD names their columns."""
    sql = f"SELECT {FIELDS[kind]} FROM read_parquet({_lit(Path(folder) / 'diff.parquet')}) WHERE kind=? AND (?='' OR sub=?) ORDER BY sub,doc,uid{tail}"
    rows = _stream(db, sql, (kind, sub, sub))
    if kind != 'cleared':
        yield from rows
        return
    with closing(offsets.connect(home)) as c, closed.Closed(home, c, archives=True) as files:
        while some := list(islice(rows, 5000)):
            now = _became(files, [r[0] for r in some])
            yield from ((*r, now.get(r[0], 'Not in the pool any more')) for r in some)


def changes(home, folder, q):
    """A page of the lines that differ, after compare()."""
    kind, sub = q.get('kind') or 'cleared', reports.clip(str(q.get('sub') or ''))
    if kind not in CHANGE:
        raise ValueError('Choose new, cleared or changed lines.')
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    with closing(datastore.duck()) as db:
        total = db.execute(f"SELECT count(*) FROM read_parquet({_lit(Path(folder) / 'diff.parquet')}) WHERE kind=? AND (?='' OR sub=?)", (kind, sub, sub)).fetchone()[0]
        page = min(page, max(0, (total - 1) // size))
        rows = _plain(_changes(home, db, folder, kind, sub, f' LIMIT {size} OFFSET {page * size}'))
    return dict(kind=kind, headers=DIFF_HEAD[kind], rows=rows, total=total, page=page)


def export_changes(home, folder, found, dest):
    """The comparison as an Excel workbook; found: what compare() returned."""
    name = lambda x: 'Exception Pool on ' + x['day'] if x['id'] == NOW else f'{x["id"]} {x["title"]} (as on {x["day"]})'
    facts = [('Then', name(found['then'])), ('Now', name(found['now'])), ('Subnominal', found['sub'] or 'All subnominals')]
    amounts = lambda rows, heads: [[Decimal(v) if 'AED' in h else v for v, h in zip(r, heads)] for r in rows]
    with report_style.Book(dest, 'Changes between two reports', facts) as b, closing(datastore.duck()) as db:
        b.sheet('By subnominal', TOTAL_HEAD, amounts(found['rows'], TOTAL_HEAD))
        b.sheet('By remark', REMARK_HEAD, amounts(found['remark_rows'], REMARK_HEAD))
        for kind, title in CHANGE.items():
            b.sheet(title, DIFF_HEAD[kind], _changes(home, db, folder, kind, ''))
    return Path(dest).name
