"""Who did what and when, across the whole workspace, with the ID of each thing.

Nearly everything the app saves already says who saved it: a reconciliation, a split, an entry, a comment, an uploaded file, a setting. This module
reads those records as one list, so nothing is stored twice and everything that was done before this version is in it too. Only what had no record of
its own gets one: action_log holds the releases of months and the breakups by workbook, and action_time the time of a reconciliation,
which otherwise has only its date. Times are UTC; a reconciliation of an earlier version shows its date alone.

SOURCES: one SELECT for each kind of record, giving at, actor, what, sub, ref (the ID), kind of ref, detail. kind of ref says what the ID opens on the screen:
case (Offset Pool), line, entry, issue, or '' for one that is only shown.
"""
import re
from contextlib import closing
from pathlib import Path

import datastore
import engine as e
import offsets
import sides

HEAD = ('When (UTC)', 'Who', 'What', 'Subnominal', 'ID', 'Details')
AREAS = {'reco': 'Reconciliations', 'months': 'Months', 'lines': 'Lines', 'notes': 'Comments and remarks', 'entries': 'Entries and accounts', 'files': 'Files', 'issues': 'Issue groups and attachments', 'limits': 'Limits and cases', 'setup': 'Settings and staff'}
SIZE = 200  # most rows of one page

_person = "lower(replace(substr(actor,instr(actor,'\\')+1),'/',''))"
# area: [(dataset, SQL)]. Every SELECT gives the columns at, actor, what, sub, ref, opens, detail.
POOL = {
    'reco': (
        "SELECT coalesce((SELECT t.at FROM action_time t WHERE t.ref=b.id),b.day) at,b.actor,'Offset: '||CASE WHEN b.doc LIKE '%group(s)' THEN replace(b.doc,' group(s)','')||' group(s)' ELSE b.doc END what,b.sub,b.id ref,'case' opens,coalesce(b.reason,'') detail FROM offset_batch b",
        "SELECT coalesce((SELECT t.at FROM action_time t WHERE t.ref='back '||r.code),max(r.day)) at,r.actor,'Reopened: '||count(*)||' group(s)',r.sub,r.code,'case',coalesce(max(r.reason),'') FROM group_reversal r GROUP BY r.code,r.day,r.actor,r.sub",
        "SELECT at,actor,'Exchange Impact posted: AED '||amount,sub,code,'case',reason FROM manual_impact_post",
        "SELECT at,actor,'Reconciled by document for '||period,sub,'','','Documents '||documents||', proposals '||proposals FROM reco_run",
    ),
    'months': (
        "SELECT at,actor,what,sub,ref,'',detail FROM action_log WHERE area='months'",
        "SELECT r.at,coalesce(v.actor,''),'Month added to the pool: '||r.period,r.sub,substr(r.run,1,8),'','Closing balance AED '||r.closing FROM release r LEFT JOIN variance_release v ON v.sub=r.sub AND v.period=r.period WHERE NOT EXISTS(SELECT 1 FROM action_log a WHERE a.area='months' AND a.sub=r.sub AND a.mark=r.period)",
        "SELECT at,actor,'Opening: '||action,sub,'','',period||', AED '||coalesce(balance,'')||'. '||coalesce(reason,'') FROM opening_history",
        "SELECT at,actor,'OF balance entered: '||period,sub,'','','AED '||aed||', '||source FROM of_balance",
        "SELECT at,actor,'Next month tagging: '||period,sub,'','','Checked '||checked||', tagged '||matched FROM next_run",
        "SELECT at,actor,'Registers computed',sub,'','','Documents '||documents FROM value_run",
    ),
    'lines': (
        "SELECT at,actor,'Line split into '||json_array_length(parts)||' parts',sub,line_uid,'line',reason FROM item_split",
        "SELECT undone_at,undone_by,'Split undone',sub,line_uid,'line','' FROM item_split WHERE undone_at<>''",
        "SELECT at,actor,'New lines that total zero: '||json_array_length(uids),sub,json_extract(uids,'$[0]'),'line','AED '||plus||' moved. '||reason FROM zero_set",
        "SELECT undone_at,undone_by,'New lines taken back',sub,json_extract(uids,'$[0]'),'','' FROM zero_set WHERE undone_at<>''",
        "SELECT at,actor,'Difference with OF settled',sub,line_uid,'line','AED '||amount||'. '||reason FROM gap_post",
        "SELECT back_at,back_by,'Difference with OF taken back',sub,line_uid,'','' FROM gap_post WHERE coalesce(back_at,'')<>''",
        "SELECT at,actor,what,sub,ref,'',detail FROM action_log WHERE area='lines'",
        "SELECT max(at),actor,CASE state WHEN 'kept' THEN 'Manual invoice lines kept for cleaning: ' ELSE 'Manual invoice lines loaded: ' END||count(*),sub,inv,'',max(file) FROM manual_invoice_line GROUP BY actor,at,sub,inv,state",
    ),
    'notes': (
        "SELECT g.at,g.actor,'Comments, remarks or notes: '||g.n||CASE g.n WHEN 1 THEN ' line' ELSE ' lines' END,coalesce((SELECT i.sub FROM item i WHERE i.line_uid=g.uid),''),CASE g.n WHEN 1 THEN g.uid ELSE '' END,'line',g.source FROM (SELECT at,actor,source,count(*) n,min(line_uid) uid FROM annotation_audit GROUP BY at,actor,source) g",
        "SELECT at,actor,'Final remarks from the next month tag: '||month,sub,'','','Changed '||(under+sales+refunds) FROM auto_remark_run",
        "SELECT at,actor,'Tag shared',sub,doc,'',tag FROM shared_tag",
    ),
    'entries': (
        "SELECT at,actor,'Entry taken: '||month,sub,id,'entry','Documents '||docs||', debit AED '||debit||'. '||remark FROM entry",
        "SELECT ref_at,ref_by,'OF reference of an entry',sub,id,'entry',ref FROM entry WHERE ref_at<>''",
        "SELECT closed_at,closed_by,'Entry '||CASE state WHEN 'cancelled' THEN 'cancelled' ELSE 'cleared' END,sub,id,'entry',closed_reason FROM entry WHERE closed_at<>''",
        "SELECT max(at),actor,'Account given to '||count(*)||' line(s)','',CASE count(*) WHEN 1 THEN min(line_uid) ELSE '' END,'line',account FROM item_account GROUP BY actor,at,account",
    ),
    'issues': (
        "SELECT at,actor,'Issue group opened','',id,'issue',title FROM issue_group",
        "SELECT closed_at,closed_by,'Issue group closed','',id,'issue',title FROM issue_group WHERE coalesce(closed_at,'')<>''",
        "SELECT at,actor,'Added to an issue group: '||count(*),max(sub),issue,'issue','' FROM issue_link GROUP BY issue,actor,at",
        "SELECT at,actor,'Issue group: '||kind,'',issue,'issue',substr(text,1,200) FROM issue_note",
        "SELECT at,actor,'File attached to a '||CASE kind WHEN 'group' THEN 'group' WHEN 'line' THEN 'line' ELSE 'document' END,sub,key,CASE kind WHEN 'group' THEN 'issue' WHEN 'line' THEN 'line' ELSE '' END,name FROM attachment",
    ),
    'limits': (
        "SELECT at,actor,'Asked for a case above the limit',sub,id,'','AED '||amount||', '||lines||' line(s). '||reason FROM limit_case",
        "SELECT decided_at,decided_by,CASE state WHEN 'refused' THEN 'Case refused' ELSE 'Case allowed' END,sub,id,'',answer FROM limit_case WHERE decided_at<>''",
        "SELECT at,actor,'Steps of a limit changed','','','',kind||': '||reason FROM limit_step",
        "SELECT at,actor,'Manual Reco tolerance set to AED '||maximum,'','','',reason FROM manual_tolerance",
        "SELECT at,actor,'Largest difference with OF set to AED '||maximum,'','','',reason FROM gap_limit",
        "SELECT at,actor,'Closing day','','','',trim(month||' '||value)||'. '||reason FROM closing_day",
    ),
    'setup': (
        "SELECT at,actor,'Accounts and final remarks: '||what,'','','',detail FROM account_audit",
        "SELECT at,actor,'Option '||name||CASE active WHEN 1 THEN ' switched on' ELSE ' switched off' END,'','','','' FROM workspace_switch",
        "SELECT at,actor,'Subnominal '||CASE active WHEN 1 THEN 'active' ELSE 'inactive' END,sub,'','',reason FROM subnominal_audit",
        "SELECT at,actor,'Debit and credit',sub,'','',said||'. '||reason FROM sub_credit_log",
        "SELECT at,actor,'Data deleted: '||what,sub,'','',detail||'. '||reason FROM erased",
        "SELECT at,actor,'Name or Overview changed','','','',name||': '||value FROM workspace_look",
        "SELECT at,actor,'Logo of the reports','','','',kind FROM report_logo",
        "SELECT at,actor,'Report saved as on a date',sub,id,'',title FROM report_copy",
    ),
    'files': (
        "SELECT at,actor,'Reissue file loaded: '||period,'',id,'',name FROM ticket_file",
    ),
}
INPUTS = {'files': (
    "SELECT a.stamped at,a.actor,CASE lower(a.action) WHEN 'upload' THEN 'File loaded: ' ELSE a.action||': ' END||coalesce(f.role,'')||' '||coalesce(f.coverage,'') what,'' sub,a.file ref,'' opens,coalesce(f.name,'')||CASE WHEN coalesce(a.reason,'')<>'' THEN '. '||a.reason ELSE '' END detail FROM source_audit a LEFT JOIN files f ON f.id=a.file",
    "SELECT at,actor,role||' file loaded: '||period,'',id,'',name FROM ref_upload",
    "SELECT at,actor,'Paid Seat file loaded: '||period,'',id,'',name FROM paid_file",
    "SELECT at,actor,'EMD file loaded: '||period,'',id,'',name FROM emd_file",
    "SELECT at,actor,'Exchange rates loaded','',id,'',name FROM fx_file",
    "SELECT at,actor,'Short / Over loaded: '||day,'',id,'',name FROM soc_batch",
)}
ACCESS = {'setup': ("SELECT at,actor,'Staff and features: '||event what,'' sub,'' ref,'' opens,detail FROM access_audit",)}
PLACES = (('pool', POOL), ('inputs', INPUTS), ('access', ACCESS))


def prepare(c):
    c.execute("CREATE TABLE IF NOT EXISTS action_log(id INTEGER PRIMARY KEY,area TEXT NOT NULL,what TEXT NOT NULL,sub TEXT NOT NULL DEFAULT '',mark TEXT NOT NULL DEFAULT '',ref TEXT NOT NULL DEFAULT '',detail TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.execute('CREATE TABLE IF NOT EXISTS action_time(ref TEXT PRIMARY KEY,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID')


def note(c, area, what, actor, sub='', mark='', ref='', detail=''):
    """Within a save: something that has no record of its own."""
    c.execute('INSERT INTO action_log(area,what,sub,mark,ref,detail,actor) VALUES(?,?,?,?,?,?,?)', (area, what, sub, mark, ref, detail[:500], actor))


def stamp(c, ref):
    """Within a save: the time of a reconciliation, or 'back ' and the code of one that is reopened."""
    c.execute('INSERT OR IGNORE INTO action_time(ref) VALUES(?)', (ref,))


def _connect(home, dataset):
    if dataset == 'pool':
        return offsets.connect(home)
    if dataset == 'inputs':
        import emd
        import rates
        import related
        import short_over
        import ticket360
        c = e.db(home)
        for make in (related.paid_schema, ticket360.schema, emd.schema, rates.schema, short_over.schema):
            make(c)
        return c
    return datastore.connect(home, 'access') if datastore.exists(home, 'access') else None


def _there(c, some):
    """Those of some SELECTs whose tables are there: a few are only made when they are used first."""
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return [sql for sql in some if {t for t in re.findall(r'\b(?:FROM|JOIN) ([a-z_]+)', sql)} <= names]


def _asked(q):
    """(areas, SQL condition, arguments) of the filters: area, who, sub, ref, first, last (days), text."""
    area = q.get('area') or ''
    if area and area not in AREAS:
        raise ValueError('Choose one of the listed kinds of actions.')
    where, args = [], []
    if who := str(q.get('who') or '').strip():
        where.append(f'{_person}=?')
        args.append(who.replace('/', '\\').split('\\')[-1].lower())
    if sub := str(q.get('sub') or '').strip():
        where.append('sub=?')
        args.append(e.normalize_sub(sub))
    if ref := str(q.get('ref') or '').strip():
        where.append('(ref=? COLLATE NOCASE OR instr(lower(detail),lower(?))>0)')
        args += [ref, ref]
    for key, op in (('first', '>='), ('last', '<=')):
        if day := str(q.get(key) or '').strip():
            from datetime import date
            try:
                day = date.fromisoformat(day).isoformat()
            except ValueError:
                raise ValueError('Enter the days as YYYY-MM-DD.') from None
            where.append(f'substr(at,1,10){op}?')
            args.append(day)
    if text := str(q.get('text') or '').strip():
        where.append('instr(lower(what||char(10)||detail),lower(?))>0')
        args.append(text)
    return [area] if area else list(AREAS), ' AND '.join(where), args


def _rows(home, q, most, allowed=None, admin=True):
    """(the latest rows, how many there are). allowed: the subnominals of the reader; what names no subnominal is for everyone, staff only for administrators."""
    areas, where, args = _asked(q)
    out, total = [], 0
    for dataset, sources in PLACES:
        if dataset == 'access' and not admin or not any(a in sources for a in areas):
            continue
        c = _connect(home, dataset)
        if c is None:
            continue
        with closing(c):
            limits = [where] if where else []
            if dataset == 'pool' and (side := sides.only(c)):
                limits.append(f"(sub=''{side.replace(' AND ', ' OR ', 1)})")
            more = f" WHERE {' AND '.join(limits)}" if limits else ''
            for area in areas:
                for sql in _there(c, sources.get(area, ())):
                    named = f'WITH x(at,actor,what,sub,ref,opens,detail) AS ({sql}) '
                    n = c.execute(f'{named}SELECT count(*) FROM x{more}', args).fetchone()[0]
                    if n:
                        total += n
                        out += [(r[0] or '', r[1] or '', r[2] or '', r[3] or '', str(r[4] if r[4] is not None else ''), r[5], r[6] or '', area) for r in c.execute(f'{named}SELECT * FROM x{more} ORDER BY at DESC LIMIT {int(most)}', args)]
    if allowed is not None:
        out = [r for r in out if not r[3] or r[3] in allowed]
    return sorted(out, key=lambda r: r[0], reverse=True)[:most], total


def read(home, q, allowed=None, admin=False):
    size, page = max(1, min(int(q.get('size') or 25), SIZE)), max(0, int(q.get('page') or 0))
    rows, total = _rows(home, q, (page + 1) * size, None, admin)
    rows = rows[page * size:]
    return dict(headers=HEAD, rows=[[r[0][:16], r[1], r[2], r[3], r[4], r[6]] for r in rows], opens=[r[5] for r in rows], areas=[[k, v] for k, v in AREAS.items()], total=total, page=page, people=people_in(home))


def people_in(home):
    """The accounts that have done something that counts here: for the filter."""
    with closing(offsets.connect(home)) as c:
        found = {}
        for table in ('offset_batch', 'item_split', 'entry', 'opening_history', 'manual_impact_post', 'of_balance', 'action_log', 'zero_set', 'issue_group', 'account_audit'):
            for (name,) in c.execute(f'SELECT DISTINCT actor FROM {table}'):
                if name:
                    found.setdefault(name.replace('/', '\\').split('\\')[-1].lower(), name)
    return sorted(found.values(), key=str.lower)


def export(home, q, dest, admin=False):
    import people
    import report_style
    rows, total = _rows(home, q, 1_000_000, None, admin)
    facts = [('Kind', AREAS.get(q.get('area') or '', 'Everything')), ('Person', q.get('who') or 'Everyone'), ('Subnominal', q.get('sub') or 'All'), ('From', q.get('first') or ''), ('To', q.get('last') or ''), ('Actions', f'{total:,}')]
    with report_style.Book(dest, 'Activity log', facts) as b:
        b.sheet('Activity', (*HEAD, 'Kind'), ([r[0], people.show(r[1]) if r[1] else 'Not recorded', r[2], r[3], r[4], r[6], AREAS[r[7]]] for r in rows))
    return Path(dest).name


def of_case(home, code):
    """Who made a reconciliation and when, and who reopened it."""
    with closing(offsets.connect(home)) as c:
        r = c.execute('SELECT actor,day,reason,(SELECT at FROM action_time WHERE ref=offset_batch.id) at FROM offset_batch WHERE id=?', (code,)).fetchone()
        r = r or c.execute('SELECT actor,at AS day,reason,at FROM manual_impact_post WHERE code=?', (code,)).fetchone()
        back = c.execute("SELECT actor,max(day),count(*),(SELECT at FROM action_time WHERE ref='back '||code) FROM group_reversal WHERE code=? OR substr(code,1,length(?)+1)=?||'/' GROUP BY code,actor ORDER BY max(day)", (code, code, code)).fetchall()
    return dict(code=code, by=r['actor'] if r else '', at=(r['at'] or r['day'])[:16] if r else '', reason=r['reason'] if r else '', back=[[x[0], (x[3] or x[1] or '')[:16], x[2]] for x in back])


def of_line(home, uid):
    """Everything that was done with a line, the latest first: [when, who, what, details, reconciliation code]."""
    import closed
    out = []
    add = lambda at, who, what, detail='', code='': out.append([(at or '')[:16], who or '', what, detail or '', code or ''])
    with closing(offsets.connect(home)) as c:
        with closed.Closed(home, c, archives=True) as files:
            files.ids([uid])
            r = c.execute('SELECT * FROM item WHERE line_uid=?', (uid,)).fetchone()
            if r is None:
                raise ValueError('Line ID was not found.')
            r = dict(r)
            code = c.execute('SELECT code FROM offset_batch_member WHERE child=?', (r['reco_group'],)).fetchone() if r['reco_group'] else None
        month = c.execute("SELECT actor,at FROM action_log WHERE area='months' AND sub=? AND mark=?", (r['sub'], r['period'])).fetchone() or c.execute('SELECT \'\' actor,at FROM release WHERE sub=? AND period=?', (r['sub'], r['period'])).fetchone()
        if month and r['parent'] is None:
            add(month['at'], month['actor'], f"Added with the month {r['period']}", ' '.join(str(x) for x in (r['filename'], r['line']) if x))
        for x in c.execute("SELECT * FROM item_split WHERE line_uid=? OR id=? OR instr(parts,?)>0", (uid, r['split'] or '', f'"{uid}"')):
            add(x['at'], x['actor'], 'Split into parts' if x['line_uid'] == uid else f"Part of the split line {x['line_uid']}", x['reason'])
            if x['undone_at']:
                add(x['undone_at'], x['undone_by'], 'Split undone')
        for x in c.execute('SELECT * FROM zero_set WHERE instr(uids,?)>0', (f'"{uid}"',)):
            add(x['at'], x['actor'], 'Added as a new line that nets with others to zero', x['reason'])
        for x in c.execute('SELECT * FROM annotation_audit WHERE line_uid=?', (uid,)):
            add(x['at'], x['actor'], 'Comment, final remark or notes changed', x['source'])
        for x in c.execute('SELECT account,entry,actor,at FROM item_account WHERE line_uid=?', (uid,)):
            add(x['at'], x['actor'], f"Account {x['account']}", f"Entry {x['entry']}" if x['entry'] else '')
        for x in c.execute("SELECT l.*,g.title FROM issue_link l JOIN issue_group g ON g.id=l.issue WHERE l.kind='line' AND l.key=?", (uid,)):
            add(x['at'], x['actor'], f"Added to the issue group {x['issue']}", x['title'])
        for x in c.execute("SELECT * FROM attachment WHERE kind='line' AND key=?", (uid,)):
            add(x['at'], x['actor'], 'File attached', x['name'])
        for x in c.execute('SELECT r.code,r.actor,r.day,r.reason,(SELECT at FROM action_time WHERE ref=\'back \'||r.code) at FROM group_reversal r JOIN group_reversal_item i ON i.child=r.child WHERE i.line_uid=?', (uid,)):
            add(x['at'] or x['day'], x['actor'], 'Reopened', x['reason'], x['code'])
    if r['state'] == 'offset':
        x = of_case(home, code[0] if code else r['reco_group'])
        add(x['at'], x['by'], 'Offset', x['reason'], x['code'])
    return dict(uid=uid, sub=r['sub'], doc=r['doc'], headers=('When (UTC)', 'Who', 'What', 'Details', 'Reconciliation'), rows=sorted(out, key=lambda x: x[0], reverse=True))


OPS = {
    'action-line': lambda b, q, perms, allowed: of_line(b._data, q.get('uid', '').strip().upper()),
    'actions': lambda b, q, perms, allowed: read(b._data, q, allowed, perms['level'] == 'admin'),
    'actions-export': lambda b, q, perms, allowed: (lambda dest: b._start(export, b._data, q, b._xlsx_path(dest), perms['level'] == 'admin') if dest else None)(b._dialog(save=True, filename='17029_Activity_Log.xlsx')),
    'action-case': lambda b, q, perms, allowed: of_case(b._data, q.get('code', '')),
}
