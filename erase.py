"""Deleting what the app has on a subnominal: all of it, or parts, so that the subnominal can be started again (Opening & Subnominals, administrators).

What can be ticked is in WHAT. It is shown first, with how much it is and what stays (look()), and deleted only with the proof of that check and
the subnominal typed again (erase()). Both databases are changed in a save of their own; the files go once their rows are gone. On a shared
workspace the older change files and full copies on the shared folder are then written again without it (replica.Sharing.forget), so that it
does not take space there either.

Only what belongs to this subnominal alone goes. A file that also has lines of others stays, and so do the CCD files, the registers, rates and
accounts, which are for all. A generated run of several subnominals is written again without this one. test_erase.py fails when a table of the
databases is in none of the lists below.
"""
import hashlib
import json
import os
import re
import shutil
from contextlib import closing
from pathlib import Path

import attachments
import closed
import compact
import datastore
import engine as e
import generation
import inputs as line_store
import linefiles
import offsets
import originals
import pool

WHAT = {
    'pools': ('Exception Pool, Offset Pool and months', 'Its opening, released months, open and offset lines, entries, splits, comments and generated runs. The subnominal then waits for a new opening.'),
    'offsets': ('Only the Offset Pool', 'Completed reconciliations with their lines. The open lines and months stay, so the pool still agrees with OF. They cannot be reopened any more.'),
    'drafts': ('Drafts of Generate Exceptions', 'Generated runs of this subnominal that no released month uses.'),
    'values': ('Computed values', 'Register values, other subnominals, reissues and next month tagging. They can be computed again.'),
    'balances': ('OF balances', 'The balances entered for its months.'),
    'files': ('Uploaded files', 'OF, SLP and Exchange IT files with lines of this subnominal only, its opening and breakup workbooks, and the copies kept for downloading.'),
    'reports': ('Saved reports', 'Reports saved as on a date for this subnominal alone.'),
    'self': ('The subnominal itself', 'Its name, its link between debit and credit, its status and its switches.'),
}
# Tables of the pool by the column sub, for each part; what hangs on them is in _pool().
BY_SUB = {
    'pools': ('reco_run', 'offset_proposal', 'offset_batch', 'offset_group', 'group_reversal', 'item_split', 'manual_impact', 'manual_impact_post', 'gap_post', 'opening_history', 'opening_part', 'release', 'variance_release',
              'closed_sum', 'closed_code', 'auto_remark_run', 'next_run', 'next_linked', 'next_linked_run', 'reissue_refresh', 'entry', 'shared_tag', 'shared_tag_seen', 'issue_link', 'attachment', 'manual_invoice_line', 'limit_case', 'zero_set', 'action_log', 'scope'),
    'offsets': ('closed_sum', 'closed_code'),
    'values': ('computed', 'value_set', 'other_set', 'next_run', 'next_linked', 'next_linked_run', 'reissue_refresh'),
    'balances': ('of_balance',),
    'reports': ('report_copy',),
    'self': ('sub_credit', 'sub_credit_log', 'subnominal_status', 'subnominal_audit', 'account_sub', 'sub_off'),
}
HANG = ('item', 'offset_batch_member', 'offset_group_number', 'proposal_ticket', 'group_reversal_item', 'opening_history_item', 'entry_transfer', 'entry_seen', 'entry_kept', 'entry_kept_choice', 'allocation', 'input_used', 'closed_out', 'closed_shelf', 'closed_pack',
        'line_file', 'line_archive', 'annotation_audit', 'item_account', 'order_code', 'line_more', 'ar_given', 'original_file')
GENERAL = ('sale_word', 'action_time', 'issue_lock', 'pool_layout', 'pool_layout_use', 'reco_order', 'limit_step', 'workspace_look', 'issue_group', 'issue_note', 'account', 'review_link', 'workspace_switch', 'prepared_switch', 'closing_day', 'report_logo', 'account_audit', 'entry_column', 'gap_limit', 'id_registry', 'remark', 'manual_tolerance', 'value_run', 'ticket_file', 'fiscal', 'fiscal_log', 'register_audit', 'report_relationship',
           'report_relationship_audit', 'saved_report', 'saved_lookup', 'archive_log', 'rounded_to_2_decimals', 'year_closed', 'erased')
OF_FILE = {'files': 'id', 'ccd_file_audit': 'file_id', 'intake': 'file', 'intake_archive': 'file', 'source_use': 'file', 'source_audit': 'file', 'active_generation_input': 'file', 'of_entry': 'file', 'of_entry_code': 'file', 'of_movement': 'file'}
INPUTS_GENERAL = ('ccd_difference', 'ccd_replaced', 'emd_coupon', 'emd_file', 'emd_month', 'emd_read', 'emd_layout', 'fx_file', 'fx_rate', 'line_archive', 'line_file', 'original_file', 'paid_file', 'ref_audit', 'ref_settings', 'ref_upload', 'register_audit',
                  'soc_account', 'soc_archive', 'soc_audit', 'soc_batch', 'soc_line', 'review_layout', 'rounded_to_2_decimals', 'archive_log', 'year_closed')
SOURCES = ('OF', 'SLP', 'Exchange IT')
RUN = re.compile(r'[0-9a-f]{32}')
PACKS = {'value_set': 'register_value', 'other_set': 'other_value'}
PLAIN = "(mode='exchange' OR CAST(residual AS REAL)=0) AND CAST(unrepresented AS REAL)=0"


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS erased(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,what TEXT NOT NULL,detail TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def _tables(c):
    return {r[0] for r in c.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}


def _asked(what):
    what = [k for k in WHAT if k in {x for x in str(what).split(',') if x}]
    if not what:
        raise ValueError('Tick what is to be deleted.')
    if 'pools' in what:
        what = [k for k in WHAT if k in {*what, 'values', 'drafts'} - {'offsets'}]  # they are about the lines that go
    if 'self' in what and 'pools' not in what:
        raise ValueError('The subnominal itself can only go together with its pools.')
    return what


# ---- what there is -----------------------------------------------------------------------------------

def _runs(home, sub):
    """[(folder, whether the run is of this subnominal alone)] of the generated runs with it."""
    area, out = datastore.area(home, 'exception-runs'), []
    for p in sorted(area.iterdir()) if area.is_dir() else ():
        try:
            subs = {r[0] for r in json.loads((p / 'summary.json').read_text(encoding='utf-8'))} if RUN.fullmatch(p.name) else set()
        except (OSError, ValueError, IndexError, TypeError):
            continue
        if sub in subs:
            out.append((p, subs == {sub}))
    return out


def _files(home, c, sub, say):
    """[row of files] of the OF, SLP and Exchange IT files with lines of this subnominal only."""
    out = []
    for r in c.execute(f"SELECT f.id,f.role,f.name,f.sha,f.coverage,i.mode,i.subs FROM files f LEFT JOIN intake i ON i.file=f.id WHERE f.role IN ({','.join('?' * len(SOURCES))}) ORDER BY f.id", SOURCES).fetchall():
        alone = r['mode'] == 'include' and json.loads(r['subs'] or '[]') == [sub]
        if not alone and r['role'] == 'OF':
            alone = {x[0] for x in c.execute('SELECT DISTINCT sub FROM of_movement WHERE file=?', (r['id'],))} == {sub}
        elif not alone and r['role'] == 'Exchange IT' and (r['mode'] or 'all') != 'include':
            say(f"Reading {r['name']}")
            path = datastore.stored(home, 'objects', r['sha'])
            try:
                alone = path.is_file() and {str(x['ACCCOD']).strip() for _, x in generation.excel_rows(path, generation.AUX['Exchange IT'])} == {f'17029-{sub[1:]}'}
            except (ValueError, OSError):
                alone = False
        if alone:
            out.append(dict(r))
    return out


def _size(path):
    try:
        path = Path(path)
        return path.stat().st_size if path.is_file() else sum(p.stat().st_size for p in path.rglob('*') if p.is_file())
    except OSError:
        return 0


def _shas(c, but=()):
    """Every content that a registered file of the inputs still names, without the files in but."""
    have, out = _tables(c), set()
    for table in ('files', 'ref_upload', 'emd_file', 'paid_file', 'fx_file', 'soc_batch', 'ccd_difference'):
        if table in have:
            out |= {r[0] for r in c.execute(f'SELECT sha FROM {table}' + (f" WHERE id NOT IN ({','.join(map(str, but))})" if table == 'files' and but else ''))}
    return out


def _copies(home, sub, files, breakups):
    """[(dataset, row)] of the untouched copies that belong to this subnominal alone."""
    ids = {(f['role'], str(f['id'])) for f in files}
    return [(dataset, r) for dataset, r in originals._rows(home) if (r['kind'], r['ref']) in ids or r['kind'] == 'Opening' and r['ref'] == sub
            or r['kind'] == _manual() and str(r['ref']).split(' ')[0] == sub or r['kind'] == 'Receivables breakup' and r['sha'] in breakups]


def _manual():
    import manual_month
    return manual_month.KIND


def _breakups(c, sub):
    """Contents of the breakup workbooks that were used for this subnominal alone."""
    return {r[0] for r in c.execute('SELECT a.sha FROM allocation a JOIN item i ON i.id=a.parent GROUP BY a.sha HAVING min(i.sub)=? AND max(i.sub)=?', (sub, sub))}


def _groups(c, sub):
    """SQL and values of the reconciliations in the database whose lines can go while the months stay: those that explain a difference with OF stay."""
    return f"SELECT id FROM offset_group WHERE sub=? AND {PLAIN} AND id NOT IN (SELECT m.child FROM offset_batch_member m JOIN manual_impact x ON x.code=m.code WHERE x.state='waiting')", (sub,)


def look(home, sub, what, say=lambda text: None):
    """What would go: rows (what, how many, bytes), what stays, and the proof erase() asks for."""
    sub, what = e.normalize_sub(sub), _asked(what)
    rows, stay = [], []

    def row(name, count, size=None):
        if count:
            rows.append([name, count, size])
    with closing(offsets.connect(home)) as c, closing(e.db(home)) as f:
        c.execute('BEGIN')
        have = _tables(c)
        one = lambda sql, *args: c.execute(sql, args or (sub,)).fetchone()[0]
        scope = c.execute('SELECT last,balance,active FROM scope WHERE sub=?', (sub,)).fetchone()
        packed = closed.by_sub(c, sub).get(sub, (0, 0))
        runs = _runs(home, sub)
        used = {r[0] for r in c.execute('SELECT run FROM release UNION SELECT run FROM variance_release')}
        files = _files(home, f, sub, say) if 'files' in what else []
        breakups = _breakups(c, sub) if 'files' in what else set()
        if 'pools' in what:
            row('Open lines', one("SELECT count(*) FROM item WHERE sub=? AND state IN ('open','pending')"))
            row('Offset lines', one("SELECT count(*) FROM item WHERE sub=? AND state='offset'") + packed[0])
            row('Earlier lines (split, broken up, replaced)', one("SELECT count(*) FROM item WHERE sub=? AND state NOT IN ('open','pending','offset')"))
            row('Released months', one('SELECT count(*) FROM release WHERE sub=?'))
            row('Entries', one('SELECT count(*) FROM entry WHERE sub=?') if 'entry' in have else 0)
            others = c.execute("SELECT count(DISTINCT t.entry) FROM entry_transfer t JOIN entry x ON x.id=t.entry WHERE t.sub=? AND x.sub<>? AND x.state='waiting'", (sub, sub)).fetchone()[0] if 'entry_transfer' in have else 0
            if others:
                stay.append(f'{others:,} entr{"y" if others == 1 else "ies"} of other subnominals transfer an amount to {sub}. They stay as they are.')
            if scope and c.execute("SELECT 1 FROM opening_history WHERE sub=? AND action='carried' LIMIT 1", (sub,)).fetchone():
                stay.append('Its opening came from the closing of the year before. That year is closed and keeps its lines.')
        if 'offsets' in what:
            sql, args = _groups(c, sub)
            row('Offset lines', c.execute(f"SELECT count(*) FROM item WHERE sub=? AND state='offset' AND reco_group IN ({sql})", (sub, *args)).fetchone()[0] + packed[0])
            kept = c.execute(f'SELECT count(*) FROM offset_group WHERE sub=? AND id NOT IN ({sql})', (sub, *args)).fetchone()[0]
            if kept:
                stay.append(f'{kept:,} reconciliation{"" if kept == 1 else "s"} with a difference that explains the pool against OF.')
        if 'drafts' in what:
            mine = [(p, alone) for p, alone in runs if 'pools' in what or p.name not in used]
            row('Generated runs', sum(alone for _, alone in mine), sum(_size(p) for p, alone in mine if alone))
            row('Generated runs with other subnominals, written again without this one', sum(not alone for _, alone in mine))
        if 'values' in what:
            row('Sets of computed values', sum(one(f'SELECT count(*) FROM {t} WHERE sub=?') for t in PACKS if t in have))
        if 'balances' in what:
            row('OF balances', one('SELECT count(*) FROM of_balance WHERE sub=?') if 'of_balance' in have else 0)
        if 'reports' in what:
            row('Saved reports', one('SELECT count(*) FROM report_copy WHERE sub=?') if 'report_copy' in have else 0)
        if 'files' in what:
            keep, copies = _shas(f, [x['id'] for x in files]), _copies(home, sub, files, breakups)
            for role in SOURCES:
                some = [x for x in files if x['role'] == role]
                row(f'{role} files', len(some), sum(_size(datastore.area(home, 'objects') / x['sha']) for x in some if x['sha'] not in keep))
            row('Breakup workbooks', len(breakups), sum(_size(datastore.area(home, 'receivables-input') / f'{s}.xlsx') for s in breakups))
            row('Untouched copies of uploaded files', len(copies), sum(r['bytes'] for _, r in copies))
            shared = f.execute(f"SELECT count(DISTINCT m.file) FROM of_movement m WHERE m.sub=? AND m.file NOT IN ({','.join(str(x['id']) for x in files) or '0'})", (sub,)).fetchone()[0]
            if shared:
                stay.append(f'{shared:,} OF file{"" if shared == 1 else "s"} with lines of other subnominals too.')
            stay.append('CCD files, registers and exchange rates: they are for every subnominal.')
            if 'pools' not in what and any(f.execute('SELECT 1 FROM source_use WHERE file=? LIMIT 1', (x['id'],)).fetchone() for x in files):
                stay.append('Some of these files were used for months that are in the pool. The lines stay, but the months cannot be generated or checked against these files again.')
        if 'self' in what:
            row('Name, status, switches and link', sum(one(f'SELECT count(*) FROM {t} WHERE sub=?') for t in ('sub_credit', 'subnominal_status', 'account_sub', 'sub_off') if t in have))
            linked = [r[0] for r in c.execute('SELECT sub FROM sub_credit WHERE debit=?', (sub,))] if 'sub_credit' in have else []
            if linked:
                stay.append(f'{", ".join(linked)}: the credit subnominal stays, without a link.')
        marks = [one(f'SELECT count(*)||\' \'||coalesce(max(rowid),0) FROM {t} WHERE sub=?') for t in ('item', 'release', 'offset_batch')]
        c.rollback()
    proof = hashlib.sha256(json.dumps([sub, what, rows, marks, sorted(x['id'] for x in files)]).encode()).hexdigest()
    return dict(sub=sub, what=what, rows=rows, stay=stay, proof=proof, bytes=sum(r[2] or 0 for r in rows), known=bool(scope), headers=('What goes', 'How many', 'Size'))


# ---- deleting it -------------------------------------------------------------------------------------

def _packs(home, c, sub, say):
    """Within a save: take the closed lines of a subnominal out of the files. Their Line IDs go to temp.gone."""
    codes = [r[0] for r in c.execute('SELECT code FROM closed_code WHERE sub=?', (sub,))]
    if codes:
        with linefiles.Lines(home, pool=c, archives=True) as files:
            found = files.view(closed.TABLE).db.execute(f'SELECT line_uid FROM {closed.TABLE} WHERE g_code IN (SELECT unnest(?))', [codes])
            while some := found.fetchmany(20000):
                c.executemany('INSERT OR IGNORE INTO temp.gone VALUES(?)', some)
            for pack in closed._apart(c, files, codes, say, gone=True):
                linefiles.drop(c, closed.TABLE, pack)
                c.execute(f'DELETE FROM main.{linefiles.ARCHIVE} WHERE tbl=? AND file=?', (closed.TABLE, pack))
                c.execute('DELETE FROM closed_pack WHERE id=?', (pack,))
    c.executemany('DELETE FROM closed_out WHERE code=?', [(x,) for x in codes])
    c.executemany('DELETE FROM closed_shelf WHERE code=?', [(x,) for x in codes])


def _pool(home, c, sub, what, breakups, say):
    """Within a save of the pool: delete the parts. Returns the files of saved reports that go."""
    have, files = _tables(c), []
    drop = lambda table, where, *args: c.execute(f'DELETE FROM main.{table} WHERE {where}', args) if table in have else None
    c.execute('PRAGMA defer_foreign_keys=ON')
    c.execute('CREATE TEMP TABLE gone(uid TEXT PRIMARY KEY) WITHOUT ROWID')
    c.execute('CREATE TEMP TABLE left_out(id TEXT PRIMARY KEY) WITHOUT ROWID')
    last = c.execute('SELECT coalesce(max(id),0) FROM item').fetchone()[0]
    if {'pools', 'offsets'} & set(what):
        c.execute("INSERT INTO id_registry VALUES('closed',?) ON CONFLICT(kind) DO UPDATE SET last=max(last,excluded.last)", (last,))  # a number that was used is not used again
        say(f'Deleting the closed lines of {sub}')
        _packs(home, c, sub, say)
        sql, args = ('SELECT id FROM offset_group WHERE sub=?', (sub,)) if 'pools' in what else _groups(c, sub)
        c.execute('INSERT INTO temp.left_out ' + sql, args)
        c.execute('INSERT OR IGNORE INTO temp.gone SELECT line_uid FROM item WHERE sub=?' + ('' if 'pools' in what else " AND state='offset' AND reco_group IN (SELECT id FROM temp.left_out)"), (sub,))
        say(f'Deleting the lines of {sub}')
        drop('input_used', 'split IN (SELECT a.id FROM allocation a JOIN item i ON i.id=a.parent WHERE i.line_uid IN (SELECT uid FROM temp.gone))')
        drop('allocation', 'parent IN (SELECT id FROM item WHERE line_uid IN (SELECT uid FROM temp.gone))')
        for table in ('annotation_audit', 'item_account', 'entry_kept', 'order_code', 'line_more', 'ar_given'):
            drop(table, 'line_uid IN (SELECT uid FROM temp.gone)')
        drop('proposal_ticket', 'id IN (SELECT id FROM offset_proposal WHERE sub=?)', sub)
        for table in ('group_reversal_item', 'offset_batch_member', 'offset_group_number'):
            drop(table, 'child IN (SELECT id FROM temp.left_out)')
        c.execute('DELETE FROM main.item WHERE line_uid IN (SELECT uid FROM temp.gone)')
        if 'offsets' in what:
            drop('group_reversal', 'child IN (SELECT id FROM temp.left_out)')
            drop('offset_group', 'id IN (SELECT id FROM temp.left_out)')
            c.execute('DELETE FROM main.offset_batch WHERE sub=? AND NOT EXISTS(SELECT 1 FROM offset_batch_member m WHERE m.code=offset_batch.id) AND id NOT IN (SELECT code FROM manual_impact) AND CAST(unrepresented AS REAL)=0', (sub,))
        else:
            drop('group_reversal_item', 'child IN (SELECT child FROM group_reversal WHERE sub=?)', sub)
            drop('opening_history_item', 'event IN (SELECT id FROM opening_history WHERE sub=?)', sub)
            for table in ('entry_transfer', 'entry_seen', 'entry_kept', 'entry_kept_choice'):
                drop(table, 'entry IN (SELECT id FROM entry WHERE sub=?)', sub)
        c.execute("UPDATE id_registry SET last=min(last,(SELECT count(*) FROM item WHERE state='offset')) WHERE kind='unpacked'")
    if 'values' in what:
        for table, lines in PACKS.items():
            if table in have:
                for (pack,) in c.execute(f'SELECT pack FROM {table} WHERE sub=? AND pack NOT IN (SELECT pack FROM {table} WHERE sub<>?)', (sub, sub)).fetchall():
                    linefiles.drop(c, lines, pack)
    if 'reports' in what and 'report_copy' in have:
        files = [name for (text,) in c.execute('SELECT files FROM report_copy WHERE sub=?', (sub,)) for name, *_ in json.loads(text or '[]')]
    for part in what:
        for table in BY_SUB.get(part, ()):
            drop(table, 'sub=?', sub)
    if 'self' in what:
        if 'sub_credit' in have:
            c.execute("UPDATE sub_credit SET debit='' WHERE debit=?", (sub,))
    for table in ('gone', 'left_out'):
        c.execute(f'DROP TABLE temp.{table}')
    return files


def _without(folder, sub):
    """Write the files of a generated run again without the rows of a subnominal."""
    for p in folder.iterdir():
        name = p.name.removesuffix('.gz')
        if name in ('summary.json', 'ccd.json'):
            data = json.loads(p.read_text(encoding='utf-8'))
            stay = lambda rows: [r for r in rows if r[0] != sub]
            tmp = p.with_name(f'.{p.name}.part')
            tmp.write_text(json.dumps(stay(data) if name == 'summary.json' else dict(data, totals=stay(data.get('totals', [])))), encoding='utf-8')
            os.replace(tmp, p)
        elif name.endswith('.jsonl'):
            tmp, count = p.with_name(f'.{p.name}.part'), 0
            begin = '["' + sub + '"'
            with datastore.open_text(p, 'utf-8') as a, (datastore.gzip.open(tmp, 'wt', compresslevel=4, encoding='utf-8', newline='\n') if p.name.endswith('.gz') else tmp.open('w', encoding='utf-8', newline='\n')) as b:
                for line in a:
                    if line.startswith(begin):
                        count += 1
                    else:
                        b.write(line)
            os.replace(tmp, p) if count else tmp.unlink()


def erase(home, sub, what, reason, confirm, proof, actor, save=lambda label, fn: fn(), sharing=None, say=lambda text: None):
    """Delete the parts of a subnominal that look() showed. save wraps the save of each database (replica.Sharing.run)."""
    from intake import reason_text
    sub, what, reason = e.normalize_sub(sub), _asked(what), reason_text(reason)
    if str(confirm or '').strip().upper() != sub:
        raise ValueError(f'Type {sub} to confirm.')
    seen = look(home, sub, ','.join(what), say)
    if seen['proof'] != proof:
        raise ValueError('Something changed since the check. Nothing was deleted; check again.')
    label, before = f'Deleting data of {sub}', {d: v for d, v in sharing.info()['versions'].items() if d in ('pool', 'inputs')} if sharing else {}
    detail = '; '.join(f'{name}: {count:,}' for name, count, _ in seen['rows']) or 'Nothing was there'
    names = lambda: linefiles.named(home)
    lines = names()
    with closing(offsets.connect(home)) as c, closing(e.db(home)) as f:
        files = _files(home, f, sub, say) if 'files' in what else []
        breakups = _breakups(c, sub) if 'files' in what else set()
        loose = {r[0] for r in c.execute('SELECT sha FROM allocation a JOIN item i ON i.id=a.parent WHERE i.sub=?', (sub,))} if 'pools' in what else set()
        used = {r[0] for r in c.execute('SELECT run FROM release UNION SELECT run FROM variance_release')}
    copies = _copies(home, sub, files, breakups) if 'files' in what else []
    runs = [(p, alone) for p, alone in _runs(home, sub) if 'pools' in what or p.name not in used] if 'drafts' in what else []
    ids, reports, clips = [x['id'] for x in files], [], []

    def the_pool():
        reports.clear()
        with closing(offsets.connect(home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            prepare(c)
            clips[:] = attachments.paths_of(c, sub) if 'pools' in what else ()
            reports.extend(_pool(home, c, sub, what, breakups, say))
            originals._schema(c)
            c.executemany(f'DELETE FROM {originals.TABLE} WHERE id=?', [(r['id'],) for dataset, r in copies if dataset == 'pool'])
            c.execute('INSERT INTO erased(sub,what,detail,reason,actor) VALUES(?,?,?,?,?)', (sub, ', '.join(WHAT[k][0] for k in what), detail, reason, actor))

    def the_inputs():
        with closing(e.db(home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('PRAGMA defer_foreign_keys=ON')
            have = _tables(c)
            c.executemany('DELETE FROM source_use WHERE run=?', [(p.name,) for p, alone in runs if alone])
            for table, column in OF_FILE.items():
                if table in have:
                    c.executemany(f'DELETE FROM {table} WHERE {column}=?', [(i,) for i in ids])
            originals._schema(c)
            c.executemany(f'DELETE FROM {originals.TABLE} WHERE id=?', [(r['id'],) for dataset, r in copies if dataset == 'inputs'])
    save(label, the_pool)
    if ids or runs or copies:
        save(label, the_inputs)
    # From here on the rows are gone: what follows only gives the space back, and what is in use at this moment stays behind.
    left, freed = [], 0

    def remove(path):
        nonlocal freed
        size = _size(path)
        try:
            shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
            freed += size
        except OSError:
            left.append(path)
    say(f'Deleting the files of {sub}')
    for p, alone in runs:
        if alone:
            remove(p)
        else:
            try:
                _without(p, sub)
            except (OSError, ValueError, KeyError):
                left.append(p)
    with closing(offsets.connect(home)) as c, closing(e.db(home)) as f:
        named = _shas(f)
        still = {r[0] for r in c.execute('SELECT sha FROM allocation')}
    for x in files:
        if x['sha'] not in named:
            remove(datastore.area(home, 'objects') / x['sha'])
            line_store.forget(home, x['role'], x['sha'])
    for s in (breakups | loose) - still:
        remove(datastore.area(home, 'receivables-input') / f'{s}.xlsx')
    for name in reports:
        remove(datastore.area(home, 'saved-reports') / name)
    freed += attachments.tidy(home, clips)[1]
    there = {r['path'] for _, r in originals._rows(home)}
    for path in {r['path'] for _, r in copies} - there:
        p = datastore.area(home, originals.FOLDER) / path
        remove(p)
        try:
            p.parent.rmdir()
        except OSError:  # another file is in it
            pass
    for table, name in lines - names():
        remove(linefiles.folder(home, table) / name)
        if sharing:
            remove(sharing._shared_line(table, name))
    if sharing:
        freed += sharing.forget(before, say)
    say('Giving back the space in the databases')
    for name in ('pool', 'inputs'):
        try:
            size = _size(datastore.path(home, name))
            compact.vacuum(home, name)
            freed += max(0, size - _size(datastore.path(home, name)))
        except Exception:  # in use: the app does it later by itself
            pass
    return dict(sub=sub, detail=detail, freed=freed, left=len(left), text=f'{sub}: deleted. {detail}.' + (f' {len(left)} file(s) were in use and stay until they are removed under Storage.' if left else ''))


def history(home):
    with closing(pool.db(home)) as c:
        prepare(c)
        return dict(headers=('Deleted (UTC)', 'Subnominal', 'What', 'How much', 'Reason', 'By'), rows=[list(r) for r in c.execute('SELECT substr(at,1,16),sub,what,detail,reason,actor FROM erased ORDER BY id DESC LIMIT 50')])
