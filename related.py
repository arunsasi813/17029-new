"""Whether the open lines are in the files of the next month, and the Paid Seat register.

tag() looks for each open document of a subnominal in the CCD and the SLP of a month: next_period and next_source of a line say so. For the
linked tickets, the original and the reissued ones of the same chain in the Reissue Pool, it says which of them are there: LINKED, a column of
its own. Those of a document are kept in next_linked, and next_linked_run names the run of next_run they belong to: an earlier version that
tags a subnominal anew says nothing of them, and then they are not shown any more.
"""
import hashlib
import json
import re
import shutil
import tempfile
from contextlib import closing
from pathlib import Path

import archive
import engine as e
import intake
import linefiles
import computed
import pool
import datastore
import operations
import originals
import tickets
import wildcard

class NoFile(ValueError):
    """A file of the month is not loaded yet. Nothing is wrong: the tagging waits for it."""


def prepare_tags(c):
    cols = {r[1] for r in c.execute('PRAGMA table_info(item)')}
    for name in ('next_period', 'next_source'):
        if name not in cols:
            c.execute(f"ALTER TABLE item ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
    c.execute("CREATE TABLE IF NOT EXISTS next_run(id INTEGER PRIMARY KEY,sub TEXT,period TEXT,actor TEXT,evidence TEXT,checked INTEGER,matched INTEGER,at TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.execute('CREATE INDEX IF NOT EXISTS next_run_scope ON next_run(sub,period)')
    c.execute('CREATE TABLE IF NOT EXISTS next_linked(sub TEXT NOT NULL,doc TEXT NOT NULL,said TEXT NOT NULL,PRIMARY KEY(sub,doc)) WITHOUT ROWID')
    c.execute('CREATE TABLE IF NOT EXISTS next_linked_run(sub TEXT PRIMARY KEY,run INTEGER NOT NULL,period TEXT NOT NULL,found INTEGER NOT NULL) WITHOUT ROWID')


# SQL of what is said of the linked tickets of a line, NULL when none is in the next month: "1762858000009 in CCD". {0}: how the line is named, with its point.
LINKED = ("(SELECT l.said FROM next_linked l JOIN next_linked_run r ON r.sub=l.sub WHERE l.sub={0}sub AND l.doc={0}doc AND {0}period<r.period AND {0}state IN ('open','pending') "
          "AND r.run=(SELECT max(n.id) FROM next_run n WHERE n.sub=l.sub))")
LINKED_NAME = 'Next month linked ticket'
NAMED = 6  # tickets that are named for a document at most


def sources(c, sub, month):
    result = {}
    for role in ('CCD', 'SLP'):
        available = []
        for r in intake.records(c, role):
            months, mode, subs = intake.record(r)
            if r['removed'] or month not in months:
                continue
            if role == 'SLP' and not (mode == 'include' and subs == [sub]):
                continue
            available.append((r['id'], r['kind'], r['sha']))
        official = [r for r in available if r[1] == 'official']
        result[role] = official or [r for r in available if r[1] == 'interim']
        if not result[role]:
            raise NoFile(archive.missing(c, role, month) or f'No {role} file of {month} is loaded for {sub}.')
        if role == 'CCD':
            if len(result[role]) != 1:
                raise ValueError('Multiple CCD versions are registered for this coverage month. Resolve the overlap first.')
            result[role] += [(r['id'], r['kind'], r['sha']) for r in intake.differences(c, result[role][0][0])]
    return result


def _linked(files, c, eligible, args):
    """{document: what is said of its linked tickets that are in next_seen}, for the open lines eligible says. files: line files of the pool on c."""
    db = files.db
    found = files.listed('d', (r[0] for r in c.execute(f'SELECT DISTINCT doc FROM item WHERE {eligible}', args)))
    if not found:
        return {}
    db.execute(f"CREATE TEMP TABLE mine AS SELECT d AS doc,CAST('1'||replace(trim(d),'-','') AS BIGINT) AS k FROM {found} WHERE regexp_full_match(trim(d),'([0-9]{{3}}-?)?[0-9]{{10}}')")
    db.execute('CREATE OR REPLACE TEMP TABLE asked AS SELECT DISTINCT k FROM mine')
    tickets.climb(files, either=True)
    tickets.below(files)
    # Which tickets of the chains the files of the month have. SQLite holds the files, so the tickets go there.
    c.execute('CREATE TEMP TABLE next_asked(m INTEGER PRIMARY KEY)')
    cur = db.execute('SELECT DISTINCT m FROM family WHERE t IN (SELECT t FROM family GROUP BY t HAVING count(*)>1)')
    while batch := cur.fetchmany(20000):
        c.executemany('INSERT INTO next_asked VALUES(?)', batch)
    hits = c.execute('SELECT a.m,s.flags FROM next_asked a JOIN next_seen s ON s.doc=substr(a.m,2)').fetchall()
    c.execute('DROP TABLE next_asked')
    if not hits:
        return {}
    db.execute('CREATE TEMP TABLE hit AS SELECT unnest(?::BIGINT[]) AS m,unnest(?::INTEGER[]) AS flags', [[r[0] for r in hits], [r[1] for r in hits]])
    ten, words = tickets.TEN, "CASE flags WHEN 1 THEN 'CCD' WHEN 2 THEN 'SLP' ELSE 'CCD + SLP' END"
    # Of a chain the first ones that are there are enough: a wrong file can make one of very many tickets.
    db.execute(f"""CREATE TEMP TABLE there AS SELECT t,n,substr(CAST(m AS VARCHAR),2)||' in '||{words} AS said,row_number() OVER (PARTITION BY t ORDER BY n) AS i,count(*) OVER (PARTITION BY t) AS many
        FROM (SELECT f.t,f.m%{ten} AS n,max(f.m) AS m,bit_or(h.flags) AS flags FROM family f JOIN hit h ON h.m=f.m GROUP BY 1,2)""")
    return dict(db.execute(f"""SELECT doc,array_to_string(list(said ORDER BY n)[1:{NAMED}],'; ')||CASE WHEN any_value(others)>{NAMED} THEN ' and '||(any_value(others)-{NAMED})||' more' ELSE '' END
        FROM (SELECT d.doc,h.n,h.said,h.many-CASE WHEN o.n IS NULL THEN 0 ELSE 1 END AS others FROM mine d JOIN top p ON p.k=d.k JOIN there h ON h.t=p.t AND h.i<={NAMED + 1} AND h.n<>d.k%{ten}
            LEFT JOIN there o ON o.t=p.t AND o.n=d.k%{ten}) GROUP BY doc""").fetchall())


def tag(home, sub, month, actor, more='', say=lambda text: None):
    """Look for the open lines of a subnominal in the files of a month. more: months of earlier financial years whose reissues are read as well."""
    import years
    with years.reading(home, more) as said:
        out = _tag(home, sub, month, actor, say)
    import auto_remarks
    remarks = auto_remarks.after_tagging(home, e.normalize_sub(sub), actor)  # while it is switched on
    return dict(out, note=' '.join(filter(None, (said, out['note'], remarks))))


def _tag(home, sub, month, actor, say):
    import workspace
    sub, month = e.normalize_sub(sub), e.period_key(month)
    def guard(c):
        workspace.authorize(workspace.permissions(home, actor), 'next-tag', {'sub': sub})
        if not operations.enabled(c, sub) or not c.execute('SELECT 1 FROM scope WHERE sub=? AND active=1', (sub,)).fetchone():
            raise ValueError('Register an opening for an active subnominal before tagging.')
    with closing(pool.db(home)) as c, c:
        with closing(e.db(home)):
            pass
        datastore.attach(c, home, 'inputs', 'feed')
        guard(c)
        feeds = sources(c, sub, month)
        ccd = linefiles.Lines(home)
        c.execute('CREATE TEMP TABLE next_seen(doc TEXT PRIMARY KEY,flags INTEGER NOT NULL) WITHOUT ROWID')
        def tokens():
            for role, batch in feeds.items():
                for ident, kind, digest in batch:
                    path = datastore.stored(home, 'objects', digest)
                    if not path.is_file():
                        raise ValueError(f'Archived {role} file {ident} is missing.')
                    if role == 'CCD':
                        replaced = {r[0] for r in c.execute('SELECT old_line FROM ccd_replaced WHERE old_file=?', (ident,))}  # by a difference
                        for line,doc,carrier in ccd.view('ccd', uploads=[ident]).execute('SELECT line,doc,carrier FROM ccd'):
                            if doc and line not in replaced:
                                yield doc, 1
                                if re.fullmatch(r'[0-9]{10}',doc) and re.fullmatch(r'[0-9]{3}',carrier or ''):
                                    yield carrier+doc, 1
                                    yield carrier+'-'+doc, 1
                    else:
                        for _, row in e.rows(path, 'SLP'):
                            if row['Account Code'] != '17029-' + sub[1:]:
                                continue
                            hit = re.fullmatch(r'([0-9]{3})-([0-9]{10})-.*', row['Other Reference'])
                            if hit:
                                yield hit[2], 2
                                yield hit[1]+hit[2], 2
                                yield hit[1]+'-'+hit[2], 2
        with ccd:
            c.executemany('INSERT INTO next_seen VALUES (?,?) ON CONFLICT(doc) DO UPDATE SET flags=flags|excluded.flags', tokens())
        c.commit()
        # Preserve closed and unreleased detail. The next feed can contain older carry-forward items.
        eligible = "sub=? AND period<? AND state IN ('open','pending') AND doc<>''"
        say('Following the reissue links')
        with linefiles.Lines(home, pool=c) as files:
            linked = _linked(files, c, eligible, (sub, month))
        note, chains = archive.note(c, 'Reissue'), tickets.used(c)
        c.commit()
        c.execute('BEGIN IMMEDIATE')
        guard(c)
        if sources(c, sub, month) != feeds:
            raise ValueError('The registered feeds changed. Rerun tagging.')
        latest = c.execute('SELECT max(period) FROM next_run WHERE sub=?', (sub,)).fetchone()[0]
        if latest and month < latest:
            raise ValueError(f'A newer tagging month ({latest}) is already recorded.')
        checked = c.execute('SELECT count(*) FROM item WHERE '+eligible, (sub,month)).fetchone()[0]
        c.execute("UPDATE item SET next_period='',next_source='' WHERE sub=? AND state IN ('open','pending') AND next_source<>''", (sub,))
        matches = c.execute("UPDATE item SET next_period=?,next_source=CASE (SELECT flags FROM next_seen WHERE doc=item.doc) WHEN 1 THEN 'CCD' WHEN 2 THEN 'SLP' ELSE 'CCD + SLP' END WHERE "+eligible+" AND doc IN (SELECT doc FROM next_seen)", (month,sub,month)).rowcount
        run = c.execute('INSERT INTO next_run(sub,period,actor,evidence,checked,matched) VALUES (?,?,?,?,?,?)', (sub,month,actor,json.dumps(feeds),checked,matches)).lastrowid
        held = dict(c.execute('SELECT doc,said FROM next_linked WHERE sub=?', (sub,)).fetchall())
        c.executemany('DELETE FROM next_linked WHERE sub=? AND doc=?', [(sub, d) for d in held if d not in linked])
        c.executemany('INSERT OR REPLACE INTO next_linked VALUES(?,?,?)', [(sub, d, x) for d, x in linked.items() if held.get(d) != x])
        c.execute('INSERT OR REPLACE INTO next_linked_run VALUES(?,?,?,?)', (sub, run, month, len(linked)))
        beside = c.execute(f"SELECT count(*) FROM item WHERE {eligible} AND next_source='' AND EXISTS(SELECT 1 FROM next_linked l WHERE l.sub=item.sub AND l.doc=item.doc)", (sub, month)).fetchone()[0]
        more = f', {beside:,} more by a linked ticket' if beside else ''
        computed.note(c, 'next', sub, actor, f'{matches:,} of {checked:,} open lines are in the files of {month}{more}', month, {**{k: [r[0] for r in v] for k, v in feeds.items()}, 'reissue': chains})
    return dict(sub=sub, period=month, checked=checked, matched=matches, linked=beside, more=more, note=note, run=run, sources={k:[f'{r[0]} ({r[1]})' for r in v] for k,v in feeds.items()})


def paid_schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS paid_file(id INTEGER PRIMARY KEY,period TEXT,sha TEXT UNIQUE,name TEXT,actor TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE INDEX IF NOT EXISTS paid_period ON paid_file(period,id)')
    linefiles.schema(c)  # the rows are in files, table paid_row


# The columns of a Paid Seat file: field -> its headings without capitals, signs and spaces. The file of refund requests has all of them, one
# row for each request; an older one only tickets and amounts. The OST amount is the paid seat amount in FC that the reconciliation uses.
PAID={'ticket':('requested refund document','requested refund document number','tickets'),'fc':('ost amount','paid seat fc'),'ccy':('refund currency','refund currency code'),
      'status':('refund status',),'och':('och amount',),'tax':('tax amount',),'cre':('cre amount',),'pos':('pos amount',),'ho':('ho ccd amount',),'loc':('local ccd amount',),
      'csh':('csh amount',),'lcl':('total refund in lcl','total refund lcl')}
PAID_NAMES={'och':'och_amount','tax':'tax_amount','cre':'cre_amount','pos':'pos_amount','ho':'ho_ccd_amount','loc':'local_ccd_amount','csh':'csh_amount','lcl':'total_refund_lcl'}  # in custom reports and the lookup
PAID_TITLES=dict(zip(PAID_NAMES,('OCH Amount','Tax Amount','CRE Amount','POS Amount','HO CCD Amount','Local CCD Amount','CSH Amount','Total Refund in LCL')))
PAID_MORE=tuple(PAID_NAMES)
ACCEPTED="(r.status IS NULL OR lower(trim(r.status))='accepted')"  # what the values beside the exceptions use: every row of a file without a status


def paid_heads(row):
    """{field: place} when a row holds the headings of a Paid Seat file, else None."""
    import emd
    names=[emd._plain(x) for x in row]
    found={k:next((names.index(n) for n in some if n in names),None) for k,some in PAID.items()}
    if found['ticket'] is None:return None
    request=names[found['ticket']]!='tickets'
    if found['fc'] is None and not (request and found['status'] is not None):return None
    if request and (lost:=[title for k,title in (('fc','OST Amount'),('ccy','Refund currency'),('status','Refund status')) if found[k] is None]):
        raise ValueError(f'The Paid Seat file lacks the column{"s" if len(lost)>1 else ""} {", ".join(lost)}.')
    for k in ('ticket','fc','ccy','status'):
        if found[k] is not None and names.count(names[found[k]])>1:raise ValueError(f'The column "{str(row[found[k]]).strip()}" is there twice. Keep the right one and load the file again.')
    return {k:v for k,v in found.items() if v is not None and (request or k in ('ticket','fc'))}


def _paid_tables(path):
    """The tables of a file, each as (rows of (line, cells)): the sheets of a workbook, or the one of a text file."""
    if path.suffix.lower()!='.xlsx':
        import emd
        with closing(emd._records(path)) as rows:yield rows
        return
    from openpyxl import load_workbook
    book=load_workbook(path,read_only=True,data_only=False)
    try:
        for sheet in book.worksheets:
            sheet.reset_dimensions()
            with closing(sheet.iter_rows(values_only=True)) as rows:yield enumerate(rows,1)
    finally:book.close()


def _paid_rows(tables,told):
    """The rows of a Paid Seat file (_paid_tables) as they are stored. told gets how many there are of each status, and what was left out."""
    import emd
    for rows in tables:
        at=None
        for line,row in rows:
            at=paid_heads(row)
            if at or line>=15:break
        if not at:continue
        request=len(at)>2
        get=lambda k:row[at[k]] if k in at and at[k]<len(row) else None
        def amount(k):
            value=emd._cell(get(k))
            if value in ('','-') and request:return None
            try:return e.money(value)
            except ValueError as ex:raise ValueError(f'Row {line}: enter a signed Paid Seat (FC) value, not a formula.' if not request else f'Row {line}: {title[k]} is a formula. Paste it as a value.' if value[:1]=='=' else f'Row {line}: {title[k]} is not an amount ({value[:40]}).') from ex
        title={'fc':'OST Amount',**PAID_TITLES}
        for line,row in rows:
            raw=get('ticket')
            if raw is None and get('fc') is None:continue
            doc=emd._cell(raw)
            if not request:
                if not re.fullmatch(r'(?:[0-9]{10}|[0-9]{13}|[0-9]{3}-[0-9]{10})',doc):raise ValueError(f'Row {line}: use a 10- or 13-digit ticket; store IDs with leading zeros as text.')
                told['rows']+=1
                yield line,doc.replace('-',''),amount('fc'),*[None]*(2+len(PAID_MORE))
                continue
            ticket=emd.number(doc) if doc else ''
            if not ticket:  # a total or a note, or a request without a document
                told['left']+=1
                if doc:told['wrong']+=1;told['first']=told['first'] or f'{doc[:30]} in row {line}'
                continue
            status=' '.join(emd._cell(get('status')).split())[:40]
            told['rows']+=1;told['status'][status or 'no status']+=1
            yield line,ticket,amount('fc'),emd._cell(get('ccy')).upper()[:3],status,*(amount(k) for k in PAID_MORE)
        return
    raise ValueError('The headings of a Paid Seat file were not found: Requested Refund Document, OST Amount, Refund currency and Refund status, or Tickets and Paid Seat (FC).')


def paid_upload(home, path, month, actor):
    import workspace
    from collections import Counter
    path, month = Path(path), e.period_key(month)
    if path.suffix.lower() not in ('.xlsx','.csv','.txt','.tsv'):
        raise ValueError('Choose an .xlsx workbook or a CSV or text file.')
    datastore.fits(home,path)
    told=dict(rows=0,left=0,wrong=0,first='',status=Counter())
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        copy=Path(tmp,'input'+path.suffix.lower())
        shutil.copyfile(path,copy)
        with copy.open('rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(f.read()).hexdigest()
        with closing(e.db(home)) as c, c, linefiles.Lines(home, inputs=c) as files:
            paid_schema(c)
            with closing(_paid_tables(copy)) as tables,closing(_paid_rows(tables,told)) as rows:staged=files.stage(rows)
            if not staged:raise ValueError('The file contains no Paid Seat rows.'+(f' {told["first"]} is not a 10- or 13-digit document.' if told['first'] else ''))
            if told['wrong']>told['rows']:raise ValueError(f'Most documents are no 10- or 13-digit numbers, for example {told["first"]}. Nothing was imported from this file.')
            c.commit();c.execute('BEGIN IMMEDIATE')
            workspace.authorize(workspace.permissions(home,actor),'files-load',{})
            prior=c.execute('SELECT period FROM paid_file WHERE sha=?',(digest,)).fetchone()
            if prior:raise ValueError(f'This {"workbook" if copy.suffix==".xlsx" else "file"} is already registered for {prior[0]}.')
            archive.refuse(c,'Paid Seat',month)
            ident=c.execute('INSERT INTO paid_file(period,sha,name,actor) VALUES (?,?,?,?)',(month,digest,path.name,actor)).lastrowid
            count=files.write('paid_row',ident,staged)['rows']
            dest=datastore.area(home,'objects')/digest;dest.parent.mkdir(parents=True,exist_ok=True)
            originals.keep(c,home,copy,'Paid Seat',ident,actor,path.name)
            if not dest.exists():datastore.keep(copy,dest)
    return dict(rows=count,month=month,left=told['left'],first=told['first'],status=dict(told['status'].most_common()))


def paid_said(r):
    """What a load says beside the number of rows: how many requests are accepted and which others there are, and what was left out."""
    accepted=sum(n for s,n in r['status'].items() if s.casefold()=='accepted');others=[f'{s}: {n:,}' for s,n in r['status'].items() if s.casefold()!='accepted']
    return ((f'; {accepted:,} with the refund status Accepted, which the Exception Pool shows'+(f' ({", ".join(others[:4])}{" and others" if len(others)>4 else ""} are only stored)' if others else '') if r['status'] else '')
            +(f'; {r["left"]:,} without a document number left out'+(f', the first is {r["first"]}' if r['first'] else '') if r['left'] else ''))


def paid_matching(ticket='',month=''):
    """(FROM and WHERE, arguments) of the Paid Seat rows for a ticket and a month, each optional."""
    month=e.period_key(month) if month.strip() else ''
    ticket=wildcard.clean(ticket);many=wildcard.used(ticket)
    if not many:ticket=ticket.replace('-','')
    if ticket and not many and not re.fullmatch(r'(?:[0-9]{10}|[0-9]{13})',ticket):raise ValueError('Enter the full ticket number, including leading zeros, or part of it with %.')
    filters=[];args=[]
    if month:filters.append('f.period=?');args.append(month)
    if many:found,extra=wildcard.ticket('r.ticket',ticket);filters+=['r.near',found];args+=extra
    elif ticket:filters.append('r.ticket=?');args.append(ticket)
    return ' FROM paid_row r JOIN paid_file f ON f.id=r.file'+(' WHERE '+' AND '.join(filters) if filters else ''),args


PAID_HEAD=('Month','Document','Currency','Paid Seat FC (OST Amount)','Refund status',*PAID_TITLES.values(),'Source file','Source line')
PAID_COLUMNS=('f.period','r.ticket','r.ccy','r.fc','r.status',*('r.'+k for k in PAID_MORE),'f.name','r.line')
PAID_MONEY=(3,*range(5,13))
PAID_SELECT,PAID_ORDER='SELECT '+','.join(PAID_COLUMNS),' ORDER BY f.period DESC,f.id DESC,r.line'


def paid_uploads(c,month=''):
    return linefiles.used(c,'paid_row',[r[0] for r in c.execute("SELECT id FROM paid_file WHERE (?='' OR period=?) ORDER BY period DESC,id DESC",(month,month))])


def paid_opened(home,c,ticket='',month=''):
    """Where the SQL of paid_matching() runs: linefiles.search() for a ticket, a part of one, or all rows of a month."""
    return linefiles.search(home,c,'paid_row',('ticket',),wildcard.clean(ticket),paid_uploads(c,e.period_key(month) if month.strip() else ''))


def paid_search(home,ticket='',month='',page=0,size=25):
    joined,args=paid_matching(ticket,month)
    page,size=max(0,int(page)),int(size)
    if size not in (10,25,50,100):raise ValueError('Invalid page size.')
    with closing(e.db(home)) as c,c:
        paid_schema(c);c.execute('BEGIN')
        if wildcard.clean(ticket):
            with paid_opened(home,c,ticket,month) as found:
                total=found.execute('SELECT count(*)'+joined,args).fetchone()[0]
                page=min(page,max(0,(total-1)//size))
                rows=[list(r) for r in found.execute(PAID_SELECT+joined+PAID_ORDER+' LIMIT ? OFFSET ?',(*args,size,page*size))]
        else:  # only the uploads the page shows are read
            count=linefiles.counts(c,'paid_row');files=[(x,count.get(x,0)) for x in paid_uploads(c,e.period_key(month) if month.strip() else '')]
            total=sum(n for _,n in files);page=min(page,max(0,(total-1)//size));rows=[]
            parts=linefiles.pages(files,page,size)
            with linefiles.Lines(home,inputs=c) as lines:
                if parts:lines.register(c,'paid_row',[x for x,_,_ in parts])
                for ident,start,take in parts:
                    rows+=[list(r) for r in lines.execute(PAID_SELECT+f" FROM paid_row r JOIN paid_file f ON f.id=r.file WHERE r.file=? AND r.line IN ({lines.page('paid_row',ident,start,take)}) ORDER BY r.line",(ident,))]
        return dict(headers=PAID_HEAD,total=total,page=page,rows=rows,note=archive.note(c,'Paid Seat',e.period_key(month) if month.strip() else ''))
