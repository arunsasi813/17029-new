"""A newer CCD4009 file of a month that has one already: only what differs is loaded.

An invoice OF booked can be in the CCD file of its month, of the next one or of an earlier one, and
those files are issued again with corrections. A file a run has used cannot be replaced. So the newer
file is compared line by line with what the month holds, and only its new and changed lines are
registered, as a separate upload of the month (kind 'difference'). A changed line takes the place of
the loaded one, which stays in its file as evidence (table ccd_replaced). generation.ccd_files()
gives a month's file and its differences as one, and everything that reads CCD lines goes by that.

Lines are compared by every value the app stores of them. What is left on both sides is paired: the
same payment on the same invoice, the same payment, then the same ticket on the same invoice. A pair
is a changed line. Loaded lines the newer file does not have stay, unless the user takes them out.
"""
import hashlib
import json
import os
import re
import tempfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import archive
import datastore
import engine as e
import generation as g
import intake
import linefiles
import originals
import report_style

KIND = 'difference'
LINE = 'Line in the full file'  # the column the archived difference has beside those of the file it was taken from
KEYS = ('invoice', 'currency', 'amount', 'carrier', 'doc', 'charge', 'charge_ccy', 'tag', 'identity')
SHOWN = 200
INVOICES = ('Invoice', 'Currency', 'Lines', 'Billed now', 'Billed with the difference', 'Difference', 'Billed without the missing', 'OF entered', 'After loading')
LINES = ('What', 'Invoice', 'Document', 'Carrier', 'Sale / Refund', 'Currency', 'Billed amount', 'Charge currency', 'Charge amount', 'Line in the new file', 'Before', 'Loaded as')
LOADED = ('File ID', 'Month', 'File', 'New lines', 'Changed lines', 'Taken out', 'Missing lines kept', 'Compared with', 'Reason', 'By', 'Loaded UTC', 'State')
# How a loaded line and a new one that differ are recognised as the same: strictest first.
PAIRS = (('identity', 'invoice', 'currency'), ('identity',), ('invoice', 'currency', 'carrier', 'doc', 'tag'), ('invoice', 'currency', 'carrier', 'doc', 'amount'))


def holding(c, month):
    """The CCD of a month: its official file, else its interim one, with the differences on it; None without a file."""
    files = [f for f in g.ccd_files(c, interim=True) if f['coverage'] == month]
    if len(files) > 1:
        raise ValueError(f'{len(files)} CCD files are registered for {month} ({", ".join(str(f["id"]) for f in files)}). Remove the wrong one, or choose the active one, in the Input Centre first.')
    return files[0] if files else None


def rows(home, f):
    """(line number, values) of an archived CCD upload. A difference gives the numbers of the file it was taken from."""
    for n, r in e.rows(datastore.stored(home, 'objects', f['sha']), 'CCD'):
        yield int(r.pop(LINE)) if f['kind'] == KIND else n, r


def _count(n, one):
    return f'{n:,} {one}' + ('' if n == 1 else 's')


def _digest(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else hashlib.sha256(f.read()).hexdigest()


# ---- comparing ----------------------------------------------------------------------------------
def _stage(lines, path, sha, keep=None):
    """Give lines.db a view fresh with every line of the picked file, checked like an upload; returns how many. keep: a folder that
    holds on to what was read, so that loading or exporting what was just compared does not read the file again."""
    done = Path(keep or lines.temp, f'{sha}.parquet')

    def checked():
        for n, r in e.rows(path, 'CCD'):
            try:
                process, values = e.ccd_checked(r)
            except (ValueError, IndexError) as exc:
                raise ValueError(f'CCD line {n}: {exc}') from exc
            yield (n, *values, process)
    if not done.is_file():
        text = lines.stage(checked())
        if text is None:
            raise ValueError('The file has no lines.')
        part = done.with_name(f'{done.name}.{os.getpid()}.part')
        kinds = [('line', 'BIGINT'), *((k, 'BIGINT' if k == 'identity' else 'VARCHAR') for k in KEYS), ('process', 'VARCHAR')]
        lines.db.execute(f'COPY (SELECT * FROM {lines._text(text, kinds)}) TO {linefiles.lit(part)} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 50000)')
        text.unlink()
        os.replace(part, done)
        for other in Path(keep).glob('*.parquet') if keep else ():
            try:
                other == done or other.unlink()
            except OSError:  # still open: it goes with the folder
                pass
    lines.db.execute(f'CREATE OR REPLACE VIEW fresh AS SELECT * FROM read_parquet({linefiles.lit(done)})')
    return lines.db.execute('SELECT count(*) FROM fresh').fetchone()[0]


def _differing(c, lines, ids):
    """temp.fresh and temp.ccd: the lines of the new file and of the month without an equal line on the other side, and the lines equal
    to those. Nearly every line is in both files as often: they are told by a digest and need no table. Returns how many the month has."""
    keys = ','.join(KEYS)
    lines.view('ccd', uploads=ids).give(c, 'ccd_replaced', 'old_file#,old_line#,file#')
    current = intake.CCD_CURRENT.format(db='', t='ccd')
    lines.db.execute(f"""CREATE OR REPLACE TABLE uneven AS WITH a AS (
        SELECT side,file,line,md5_number(concat_ws('|',{','.join(f'coalesce(CAST({k} AS VARCHAR),chr(1))' for k in KEYS)})) AS code
        FROM (SELECT 1 AS side,0 AS file,line,{keys} FROM fresh UNION ALL SELECT 0,file_id,line,{keys} FROM ccd WHERE {current}))
        SELECT side,file,line FROM a SEMI JOIN (SELECT code FROM a GROUP BY code HAVING sum(side)*2<>count(*)) u USING(code)""")
    c.execute(f'CREATE TEMP TABLE fresh(line INTEGER PRIMARY KEY,{keys},process)')
    found = lines.db.execute(f'SELECT line,{keys},process FROM fresh WHERE line IN (SELECT line FROM uneven WHERE side=1) ORDER BY line')
    while batch := found.fetchmany(5000):
        c.executemany(f'INSERT INTO fresh VALUES({",".join("?" * (len(KEYS) + 2))})', batch)
    lines.pull(c, 'ccd', 'SELECT * FROM ccd SEMI JOIN uneven u ON u.side=0 AND u.file=ccd.file_id AND u.line=ccd.line')
    return lines.db.execute(f'SELECT count(*) FROM ccd WHERE {current}').fetchone()[0]


def _compare(c, ids):
    """temp.rest: lines of only one side (side 1: the new file); temp.pair: the loaded lines that changed. What differs is in temp.fresh and temp.ccd."""
    keys = ','.join(KEYS)
    loaded = f"SELECT 0 AS side,file_id AS file,line,{keys} FROM ccd WHERE file_id IN ({','.join('?' * len(ids))}) AND " + intake.CCD_CURRENT.format(db='main.', t='ccd')
    # Equal lines go in pairs, one from each side; a line without its partner is left.
    c.execute(f'''CREATE TEMP TABLE rest AS SELECT max(side) AS side,max(file) AS file,max(line) AS line,{keys} FROM (
        SELECT *,row_number() OVER (PARTITION BY side,{keys} ORDER BY file,line) AS n FROM (SELECT 1 AS side,0 AS file,line,{keys} FROM fresh UNION ALL {loaded}))
        GROUP BY {keys},n HAVING count(*)=1''', ids)
    c.execute('CREATE TEMP TABLE pair(old_file INTEGER,old_line INTEGER,line INTEGER UNIQUE,PRIMARY KEY(old_file,old_line))')
    c.execute('CREATE INDEX temp.rest_line ON rest(side,file,line)')
    for cols in PAIRS:
        by = ','.join(cols)
        c.execute(f'''INSERT INTO pair SELECT max(CASE side WHEN 0 THEN file END),max(CASE side WHEN 0 THEN line END),max(CASE side WHEN 1 THEN line END) FROM (
            SELECT side,file,line,{by},row_number() OVER (PARTITION BY side,{by} ORDER BY file,line) AS n FROM rest WHERE {cols[0]} IS NOT NULL) GROUP BY {by},n HAVING count(*)=2''')
        c.execute('DELETE FROM rest WHERE side=1 AND line IN (SELECT line FROM pair)')
        c.execute('DELETE FROM rest WHERE side=0 AND EXISTS(SELECT 1 FROM pair p WHERE p.old_file=rest.file AND p.old_line=rest.line)')
    one = lambda sql: c.execute(sql).fetchone()[0]
    return dict(added=one('SELECT count(*) FROM rest WHERE side=1'), gone=one('SELECT count(*) FROM rest WHERE side=0'), changed=one('SELECT count(*) FROM pair'))


def _open(home, c, month, path, say, keep=None):
    """Check what was picked, then compare it with the month: (the month's file, the plan). keep: as for _stage()."""
    month, path = e.period_key(month), Path(path)
    if path.suffix.lower() != '.dlt':
        raise ValueError('Select the original CCD4009 .dlt file.')
    if not 0 < path.stat().st_size <= e.MAX_BYTES:
        raise ValueError('Choose a file up to 150 MiB.')
    file = holding(c, month)
    if file is None:
        raise ValueError(archive.missing(c, 'CCD', month) or f'No CCD file is loaded for {month} yet. Load this one as the CCD4009 file of the month.')
    sha = _digest(path)
    other = c.execute("SELECT f.id,f.coverage FROM files f LEFT JOIN intake i ON i.file=f.id WHERE f.role='CCD' AND f.sha=? AND f.coverage<>? AND coalesce(i.removed,0)=0", (sha, month)).fetchone()
    if other:
        raise ValueError(f'This is the CCD file loaded for {other[1]} (file {other[0]}), not a newer file of {month}.')
    ids = [p['id'] for p in file['parts']]
    c.commit()
    say('Reading the new file')
    with linefiles.Lines(home, inputs=c) as lines:
        lines.db.execute('SET threads=1')  # with four it takes twice the memory and saves half a second
        total = _stage(lines, path, sha, keep)
        say(f'Comparing {total:,} lines with the CCD of {month}')
        held = _differing(c, lines, ids)
        found = _compare(c, ids)
        _touched(c)
        lines.fetch(c, 'ccd', uploads=ids, **dict(zip(('where', 'args'), linefiles.TABLES['ccd'].among('invoice', [r[0] for r in c.execute('SELECT DISTINCT invoice FROM touched')]))))
    c.commit()
    plan = dict(month=month, name=path.name, sha=sha, rows=total, ids=ids, held=held, same=total - found['added'] - found['changed'], **found)
    plan['proof'] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return file, plan


# The lines of a difference, before it is loaded (temp tables) and after (ccd and ccd_replaced): the same columns.
_AFTER = 'n.invoice,n.doc,n.carrier,n.tag,n.currency,n.amount,n.charge_ccy,n.charge,n.line'
_BEFORE = 'o.invoice,o.doc,o.carrier,o.tag,o.currency,o.amount,o.charge_ccy,o.charge,o.identity'


def _pending(c):
    """New, changed and missing lines of the compared file, as (what, new values, identity, old values, old file, old line)."""
    none = ','.join(['NULL'] * 9)
    yield from c.execute(f"SELECT 'New',{_AFTER},n.identity,{none},NULL,NULL FROM rest n WHERE side=1 ORDER BY n.line")
    yield from c.execute(f"SELECT 'Changed',{_AFTER},n.identity,{_BEFORE},p.old_file,p.old_line FROM pair p JOIN fresh n ON n.line=p.line JOIN ccd o ON o.file_id=p.old_file AND o.line=p.old_line ORDER BY n.line")
    yield from c.execute(f"SELECT 'Not in the new file',{none},NULL,{_BEFORE},o.file,o.line FROM rest o WHERE side=0 ORDER BY o.file,o.line")


def _stored(c, ident):
    none = ','.join(['NULL'] * 9)
    yield from c.execute(f"SELECT CASE WHEN x.line IS NULL THEN 'New' ELSE 'Changed' END,{_AFTER},n.identity,{_BEFORE},x.old_file,x.old_line FROM ccd n LEFT JOIN ccd_replaced x ON x.file=n.file_id AND x.line=n.line "
                         'LEFT JOIN ccd o ON o.file_id=x.old_file AND o.line=x.old_line WHERE n.file_id=? ORDER BY n.line', (ident,))
    yield from c.execute(f"SELECT 'Taken out',{none},NULL,{_BEFORE},x.old_file,x.old_line FROM ccd_replaced x JOIN ccd o ON o.file_id=x.old_file AND o.line=x.old_line WHERE x.file=? AND x.line=0 ORDER BY x.old_file,x.old_line", (ident,))


WORDS = ('invoice', 'document', 'carrier', 'Sale / Refund', 'currency', 'billed', 'charge currency', 'charge')


def _shown(r):
    """One LINES row."""
    what, new, old, file, line = r[0], r[1:10], r[11:19], r[20], r[21]
    if what == 'New':
        return [what, *new, '', '']
    where = f'file {file}, line {line:,}'
    if what != 'Changed':
        return [what, *old, None, '', where]
    was = [f'{w} {b if b not in (None, "") else "blank"}' for w, a, b in zip(WORDS, new, old) if a != b]
    return [what, *new, ', '.join(was) or 'another payment reference', where]


# ---- what a difference would do -----------------------------------------------------------------
def _blocked(home, run):
    """{(invoice, currency): (signed OF entered, OF periods)} of the invoices a run could not match with CCD."""
    out = {}
    if not re.fullmatch(r'[0-9a-f]{32}', run or ''):
        return out
    path = datastore.run_file(datastore.area(home, 'exception-runs') / run, 'ccd-unmatched.jsonl')
    if path.is_file():
        with datastore.open_text(path, 'utf-8') as f:
            for r in map(json.loads, f):
                if r[11] not in (None, ''):
                    out.setdefault((r[2], r[7]), (r[11], r[1]))
    return out


def _would_match(home, c, ccd, month, files, blocked, gone):
    """The invoices of blocked that match OF once the difference is loaded: {(invoice, currency): '' or why not}."""
    changed = {tuple(r) for r in c.execute('SELECT old_file,old_line FROM pair')}
    out_too = {tuple(r) for r in c.execute('SELECT file,line FROM rest WHERE side=0')} if gone else set()

    def find(inv, ccy, f):
        found = [r for r in ccd.find(inv, ccy, f) if f['coverage'] != month or (r['file_id'], r['line']) not in changed and (r['file_id'], r['line']) not in out_too]
        if f['coverage'] == month:
            found += [dict(r) for r in c.execute('SELECT 0 AS file_id,line,doc,amount AS billed,charge,tag,charge_ccy,identity FROM fresh WHERE invoice=? AND currency=? AND (line IN (SELECT line FROM rest WHERE side=1) OR line IN (SELECT line FROM pair))', (inv, ccy))]
            if any(r['identity'] is None for r in found):
                raise ValueError('a line has no payment identity')
        return found
    by_month = defaultdict(list)
    for f in files:
        by_month[f['coverage']].append(f)
    out = {}
    for (inv, ccy), (expected, period) in blocked.items():
        try:
            g.picked_ccd(find, by_month, g.ordered(period, files), inv, ccy, e.round2(expected))
            out[inv, ccy] = ''
        except ValueError as exc:
            out[inv, ccy] = str(exc)
    return out


def _touched(c):
    """temp.touched: the invoices the difference is about."""
    c.execute('CREATE TEMP TABLE touched AS SELECT invoice,currency FROM rest UNION SELECT n.invoice,n.currency FROM pair p JOIN fresh n ON n.line=p.line '
              'UNION SELECT o.invoice,o.currency FROM pair p JOIN ccd o ON o.file_id=p.old_file AND o.line=p.old_line')


def _totals(c, ids):
    """temp.sums: for each invoice the difference touches, the billed total now, with the difference, and without the missing lines too."""
    marks = ','.join('?' * len(ids))
    c.execute(f'''CREATE TEMP TABLE sums AS SELECT t.invoice,t.currency,count(d.line) AS n,coalesce(sum({e.cents('d.amount')}),0) AS now,0 AS plus,0 AS gone
        FROM touched t LEFT JOIN ccd d INDEXED BY tmp_ccd_0 ON d.invoice=t.invoice AND d.currency=t.currency AND d.file_id IN ({marks}) AND {intake.CCD_CURRENT.format(db='main.', t='d')} GROUP BY t.invoice,t.currency''', ids)
    c.execute('CREATE UNIQUE INDEX temp.sums_key ON sums(invoice,currency)')
    cents = e.cents('amount')
    for sql in (f'SELECT invoice,currency,sum({cents}),0 FROM rest WHERE side=1 GROUP BY 1,2', f'SELECT invoice,currency,0,sum({cents}) FROM rest WHERE side=0 GROUP BY 1,2',
                f'SELECT n.invoice,n.currency,sum({e.cents("n.amount")}),0 FROM pair p JOIN fresh n ON n.line=p.line GROUP BY 1,2',
                f'SELECT o.invoice,o.currency,-sum({e.cents("o.amount")}),0 FROM pair p JOIN ccd o ON o.file_id=p.old_file AND o.line=p.old_line GROUP BY 1,2'):
        c.execute(f'INSERT INTO sums(invoice,currency,n,now,plus,gone) SELECT a,b,0,0,p,q FROM (SELECT 1 AS a,1 AS b,0 AS p,0 AS q WHERE 0 UNION ALL {sql}) WHERE 1 ON CONFLICT(invoice,currency) DO UPDATE SET plus=plus+excluded.plus,gone=gone+excluded.gone')


def _money(cents):
    return str(e.from_cents(cents))


def _invoice_rows(c, blocked, after, without, limit=None):
    """INVOICES rows, those a run could not match first, then by the size of the change."""
    out = []
    for r in c.execute('SELECT * FROM sums ORDER BY abs(plus) DESC,abs(gone) DESC,invoice,currency'):
        key = r['invoice'], r['currency']
        of = blocked.get(key)
        if of is None and limit is not None and len(out) >= limit + len(blocked):
            continue
        said = ''
        if of:
            said = 'Matches OF' if not after[key] else 'Matches OF only without the missing lines' if without.get(key) == '' else 'Still does not match OF'
        out.append([r['invoice'], r['currency'], r['n'], _money(r['now']), _money(r['now'] + r['plus']), _money(r['plus']), _money(r['now'] + r['plus'] - r['gone']) if r['gone'] else None, of and str(e.round2(of[0])), said])
    out.sort(key=lambda r: (not r[8].startswith('Matches'), not r[8]))
    return out if limit is None else out[:limit]


def _facts(home, c, plan, run):
    """What the plan does to the invoices, and to those the run could not match."""
    _totals(c, plan['ids'])
    blocked = {k: v for k, v in _blocked(home, run).items() if c.execute('SELECT 1 FROM sums WHERE invoice=? AND currency=?', k).fetchone()}
    after = without = {}
    if blocked:
        files = g.ccd_files(c, interim=holding(c, plan['month'])['kind'] == 'interim')
        with g.CcdLines(home) as ccd:
            ccd.expect(blocked)
            after = _would_match(home, c, ccd, plan['month'], files, blocked, False)
            if plan['gone']:
                without = _would_match(home, c, ccd, plan['month'], files, blocked, True)
    return blocked, after, without


def check(home, month, path, run='', say=lambda text: None, keep=None):
    """Compare a newer CCD file with what the month holds. Nothing is saved. keep: a folder for what was read, for load() and export()."""
    with closing(e.db(home)) as c:
        try:
            file, plan = _open(home, c, month, path, say, keep)
            say('Adding up the invoices')
            blocked, after, without = _facts(home, c, plan, run)
            shown = []
            for r in _pending(c):
                if len(shown) == SHOWN:
                    break
                shown.append(_shown(tuple(r)))
            touched = c.execute('SELECT count(*) FROM sums').fetchone()[0]
            invoices = _invoice_rows(c, blocked, after, without, SHOWN)
            known = plan['same'] + plan['changed']
            few = min(plan['held'], plan['rows'])
            warning = f'Only {known:,} of the {few:,} lines are in both files. Check that this is the CCD file of {plan["month"]}.' if few and known * 2 < few else ''
        finally:
            c.rollback()
    return dict({k: plan[k] for k in ('month', 'name', 'rows', 'held', 'same', 'added', 'changed', 'gone', 'proof')}, warning=warning, base=dict(id=file['id'], name=file['name'], kind=file['kind'], differences=len(file['parts']) - 1),
                headers=INVOICES, invoices=invoices, touched=touched, line_headers=LINES, lines=shown, matched=sum(v == '' for v in after.values()), matched_without=sum(v == '' for v in without.values()), blocked=len(blocked))


# ---- loading ------------------------------------------------------------------------------------
def _extract(c, path, dest, note):
    """dest: a note, the headings and the new and changed lines of path, each with its number there."""
    wanted = (r[0] for r in c.execute('SELECT line FROM rest WHERE side=1 UNION ALL SELECT line FROM pair ORDER BY 1'))
    want, head, required = next(wanted, None), False, e.SPECS['CCD'][1]
    with datastore.open_text(path) as f, open(dest, 'w', encoding='utf-8', newline='') as out:
        out.write(note + '\n')
        for n, raw in enumerate(f, 1):
            text = raw.strip('\r\n').removeprefix('\ufeff').removeprefix('\\uFEFF')
            if not head:
                head = required.issubset({x.strip() for x in text.split('|')})
                if head:
                    out.write(f'{text}|{LINE}\n')
            elif n == want:
                out.write(f'{text}|{n}\n')
                want = next(wanted, None)
            elif want is None:
                break
    if want is not None:
        raise ValueError('The file changed while it was read. Choose it again.')


def load(home, month, path, actor, reason, gone=False, proof=None, say=lambda text: None, keep=None):
    """Register the new and changed lines of a newer CCD file as a difference of the month.

    gone: also take out the loaded lines the newer file does not have. proof: of the check() the user saw."""
    reason = intake.reason_text(reason)
    path = Path(path)
    with closing(e.db(home)) as c:
        file, plan = _open(home, c, month, path, say, keep)
        if proof is not None and plan['proof'] != proof:
            raise ValueError('The file or the CCD of the month changed since it was compared. Compare it again.')
        result = dict({k: plan[k] for k in ('month', 'name', 'rows', 'same', 'added', 'changed', 'gone')}, id=None, kept=0 if gone else plan['gone'], taken=plan['gone'] if gone else 0)
        if not plan['added'] + plan['changed'] + result['taken']:
            return result
        say('Saving the difference')
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            small = Path(tmp, 'difference.dlt')
            _extract(c, path, small, f'CCD4009 difference of {plan["month"]} from {plan["name"]} (SHA-256 {plan["sha"]}), compared with file {", ".join(map(str, plan["ids"]))}: {plan["added"]} new, {plan["changed"]} changed, {result["taken"]} taken out')
            sha = _digest(small)
            with c:
                c.execute('BEGIN IMMEDIATE')
                now = holding(c, plan['month'])
                if now is None or [p['id'] for p in now['parts']] != plan['ids']:
                    raise ValueError(f'The CCD of {plan["month"]} changed meanwhile. Compare the file again.')
                count = plan['added'] + plan['changed']
                old = c.execute('SELECT id FROM files WHERE role=? AND coverage=? AND kind=? AND sha=?', ('CCD', plan['month'], KIND, sha)).fetchone()
                if old:  # the same difference was loaded before and removed: its lines are still there
                    ident = old[0]
                    c.execute('UPDATE intake SET removed=0 WHERE file=?', (ident,))
                    c.execute('DELETE FROM ccd_difference WHERE file=?', (ident,))
                else:
                    ident = c.execute('INSERT INTO files(role,coverage,kind,name,sha,row_count) VALUES(?,?,?,?,?,?)', ('CCD', plan['month'], KIND, plan['name'], sha, count)).lastrowid
                    with linefiles.Lines(home, inputs=c) as lines:
                        lines.write('ccd', ident, (tuple(r) for r in c.execute(f'SELECT line,{",".join(KEYS)} FROM fresh WHERE line IN (SELECT line FROM rest WHERE side=1 UNION ALL SELECT line FROM pair) ORDER BY line')))
                    c.execute('INSERT INTO intake(file,months,mode,subs) VALUES(?,?,?,?)', (ident, json.dumps([plan['month']]), 'all', '[]'))
                    dates = e.CcdAudit(plan['month'])
                    for n, process, tag in c.execute('SELECT line,process,tag FROM fresh WHERE line IN (SELECT line FROM rest WHERE side=1 UNION ALL SELECT line FROM pair) ORDER BY line'):
                        dates.add(n, process, tag)
                    c.execute('INSERT INTO ccd_file_audit VALUES(?,?)', (ident, json.dumps(dates.result())))
                c.execute('INSERT INTO ccd_replaced SELECT old_file,old_line,?,line FROM pair', (ident,))
                if gone:
                    c.execute('INSERT INTO ccd_replaced SELECT file,line,?,0 FROM rest WHERE side=0', (ident,))
                c.execute('INSERT INTO ccd_difference(file,base,full_name,sha,full_rows,same,added,changed,gone,kept,reason,actor) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                          (ident, file['id'], plan['name'], plan['sha'], plan['rows'], plan['same'], plan['added'], plan['changed'], result['taken'], result['kept'], reason, actor))
                c.execute('INSERT INTO source_audit(file,action,reason,actor) VALUES(?,?,?,?)', (ident, 'CCD difference', reason, actor))
                originals.keep(c, home, path, 'CCD', ident, actor)
                target = datastore.area(home, 'objects') / sha
                if not target.exists():
                    datastore.keep(small, target)
    return dict(result, id=ident)


def wording(r):
    """One sentence on what load() did."""
    if r['id'] is None:
        text = f'Nothing to load: every line of this file is loaded for {r["month"]} already'
    else:
        parts = [f'{r[k]:,} {w}' for k, w in (('added', 'new'), ('changed', 'changed')) if r[k]]
        text = f'Stored as file {r["id"]}: ' + (' and '.join(parts) + f' line{"" if r["added"] + r["changed"] == 1 else "s"} of {r["month"]} added' if parts else f'no new or changed line of {r["month"]}')
        text += f'; {_count(r["taken"], "loaded line")} taken out' if r['taken'] else ''
        text += f'; {r["same"]:,} were there already'
    return text + (f'. {_count(r["kept"], "loaded line")} {"is" if r["kept"] == 1 else "are"} not in this file and stay{"s" if r["kept"] == 1 else ""}' if r['kept'] else '') + '.'


# ---- what is loaded -----------------------------------------------------------------------------
def listing(home, month=''):
    """What a month holds (without one: the latest that has a CCD file), and every difference loaded, latest first."""
    month = e.period_key(month) if month.strip() else ''
    with closing(e.db(home)) as c:
        found = [[r['id'], r['coverage'], r['full_name'], r['added'], r['changed'], r['gone'], r['kept'], f'file {r["base"]}', r['reason'], r['actor'], r['at'], 'Removed' if r['removed'] else 'In the archive' if r['archived'] else 'Used by a run' if r['used'] else 'Official file counts' if r['over'] else 'Active']
                 for r in c.execute('SELECT d.*,f.id,f.coverage,coalesce(i.removed,0) AS removed,EXISTS(SELECT 1 FROM intake_archive a WHERE a.file=f.id) AS archived,EXISTS(SELECT 1 FROM source_use u WHERE u.file=f.id) AS used,'
                                    "b.kind='interim' AND EXISTS(SELECT 1 FROM files o LEFT JOIN intake j ON j.file=o.id WHERE o.role='CCD' AND o.kind='official' AND o.coverage=f.coverage AND coalesce(j.removed,0)=0) AS over "
                                    'FROM ccd_difference d JOIN files f ON f.id=d.file JOIN files b ON b.id=d.base LEFT JOIN intake i ON i.file=f.id ORDER BY f.id DESC LIMIT 500')]
        months = sorted({f['coverage'] for f in g.ccd_files(c, interim=True)}, reverse=True)
        month = month or (months[0] if months else '')
        file = holding(c, month) if month else None
        held = file and dict(id=file['id'], name=file['name'], kind=file['kind'], rows=file['row_count'], differences=[dict(id=p['id'], name=p['name'], rows=p['row_count']) for p in file['parts'][1:]])
    return dict(headers=LOADED, rows=found, months=months, month=month, file=held)


def export(home, dest, ident=None, month='', path='', run='', say=lambda text: None, keep=None):
    """The lines of a loaded difference (ident), or of a compared file that is not loaded yet, as an Excel workbook."""
    with closing(e.db(home)) as c:
        if ident:
            r = c.execute('SELECT d.*,f.coverage FROM ccd_difference d JOIN files f ON f.id=d.file WHERE f.id=?', (int(ident),)).fetchone()
            if r is None:
                raise ValueError('Choose a listed CCD difference.')
            c.commit()
            with linefiles.Lines(home, inputs=c) as files:
                files.fetch(c, 'ccd', uploads=[int(ident), *{x[0] for x in c.execute('SELECT DISTINCT old_file FROM ccd_replaced WHERE file=?', (int(ident),))}])
            facts = [('Month', r['coverage']), ('New file', r['full_name']), ('Compared with', f'file {r["base"]}'), ('New lines', r['added']), ('Changed lines', r['changed']), ('Taken out', r['gone']), ('Missing lines kept', r['kept']), ('Reason', r['reason']), ('Loaded as', f'file {ident}')]
            invoices, lines = None, _stored(c, int(ident))
        else:
            _, plan = _open(home, c, month, path, say, keep)
            invoices = _invoice_rows(c, *_facts(home, c, plan, run))
            facts = [('Month', plan['month']), ('New file', plan['name']), ('Lines in the new file', plan['rows']), ('Loaded already', plan['same']), ('New lines', plan['added']), ('Changed lines', plan['changed']), ('Loaded lines not in the new file', plan['gone']), ('Saved', 'No: this is a comparison only')]
            lines = _pending(c)
        say('Writing the workbook')
        with report_style.Book(dest, 'CCD Difference', facts) as b:
            if invoices is not None:
                b.sheet('Invoices', INVOICES, invoices, (3, 4, 5, 6, 7))
            b.sheet('Lines', LINES, (_shown(tuple(r)) for r in lines), (6, 8))
        c.rollback()
    return Path(dest).name
