"""Presence-only tagging and Paid Seat reference intake for the local workspace."""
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


def tag(home, sub, month, actor):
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
        c.execute('BEGIN IMMEDIATE')
        guard(c)
        if sources(c, sub, month) != feeds:
            raise ValueError('The registered feeds changed. Rerun tagging.')
        latest = c.execute('SELECT max(period) FROM next_run WHERE sub=?', (sub,)).fetchone()[0]
        if latest and month < latest:
            raise ValueError(f'A newer tagging month ({latest}) is already recorded.')
        # Preserve closed and unreleased detail. The next feed can contain older carry-forward items.
        eligible = "sub=? AND period<? AND state IN ('open','pending') AND doc<>''"
        checked = c.execute('SELECT count(*) FROM item WHERE '+eligible, (sub,month)).fetchone()[0]
        c.execute("UPDATE item SET next_period='',next_source='' WHERE sub=? AND state IN ('open','pending') AND next_source<>''", (sub,))
        matches = c.execute("UPDATE item SET next_period=?,next_source=CASE (SELECT flags FROM next_seen WHERE doc=item.doc) WHEN 1 THEN 'CCD' WHEN 2 THEN 'SLP' ELSE 'CCD + SLP' END WHERE "+eligible+" AND doc IN (SELECT doc FROM next_seen)", (month,sub,month)).rowcount
        run = c.execute('INSERT INTO next_run(sub,period,actor,evidence,checked,matched) VALUES (?,?,?,?,?,?)', (sub,month,actor,json.dumps(feeds),checked,matches)).lastrowid
        computed.note(c, 'next', sub, actor, f'{matches:,} of {checked:,} open lines are in the files of {month}', month, {k: [r[0] for r in v] for k, v in feeds.items()})
    return dict(sub=sub, period=month, checked=checked, matched=matches, run=run, sources={k:[f'{r[0]} ({r[1]})' for r in v] for k,v in feeds.items()})


def paid_schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS paid_file(id INTEGER PRIMARY KEY,period TEXT,sha TEXT UNIQUE,name TEXT,actor TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE INDEX IF NOT EXISTS paid_period ON paid_file(period,id)')
    linefiles.schema(c)  # the rows are in files, table paid_row


def paid_upload(home, path, month, actor):
    import workspace
    from openpyxl import load_workbook
    path, month = Path(path), e.period_key(month)
    if path.suffix.lower() != '.xlsx' or not 0 < path.stat().st_size <= e.MAX_BYTES:
        raise ValueError('Choose an .xlsx workbook up to 150 MiB.')
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        copy=Path(tmp,'input.xlsx')
        shutil.copyfile(path,copy)
        with copy.open('rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(f.read()).hexdigest()
        with closing(e.db(home)) as c, c, linefiles.Lines(home, inputs=c) as files:
            paid_schema(c)
            book = load_workbook(copy, read_only=True, data_only=False)
            try:
                candidates = []
                for sheet in book.worksheets:
                    for i, row in enumerate(sheet.iter_rows(max_row=15,values_only=True),1):
                        names=[str(x or '').strip().lower() for x in row]
                        if 'tickets' in names and 'paid seat (fc)' in names:
                            if names.count('tickets') != 1 or names.count('paid seat (fc)') != 1:
                                raise ValueError('Duplicate Paid Seat headers.')
                            candidates.append((sheet,i,names.index('tickets'),names.index('paid seat (fc)')))
                            break
                if len(candidates)!=1:
                    raise ValueError('Use one worksheet with Tickets and Paid Seat (FC) headers.')
                sheet,i,t,a=candidates[0]
                def parsed():
                    for n,row in enumerate(sheet.iter_rows(min_row=i+1,max_col=max(t,a)+1,values_only=True),i+1):
                        ticket,amount=row[t],row[a]
                        if ticket is None and amount is None:continue
                        if isinstance(ticket,(int,float)) and not isinstance(ticket,bool) and ticket==int(ticket) and 10**9<=ticket<10**13:ticket=str(int(ticket))
                        if not isinstance(ticket,str) or not re.fullmatch(r'(?:[0-9]{10}|[0-9]{13}|[0-9]{3}-[0-9]{10})',ticket.strip()):
                            raise ValueError(f'Row {n}: use a 10- or 13-digit ticket; store IDs with leading zeros as text.')
                        try: value=e.money(str(amount))
                        except ValueError as ex:raise ValueError(f'Row {n}: enter a signed Paid Seat (FC) value, not a formula.') from ex
                        yield n,ticket.strip().replace('-',''),value
                staged=files.stage(parsed())
            finally:book.close()
            if not staged:raise ValueError('The workbook contains no Paid Seat rows.')
            c.commit();c.execute('BEGIN IMMEDIATE')
            workspace.authorize(workspace.permissions(home,actor),'files-load',{})
            prior=c.execute('SELECT period FROM paid_file WHERE sha=?',(digest,)).fetchone()
            if prior:raise ValueError(f'This workbook is already registered for {prior[0]}.')
            archive.refuse(c,'Paid Seat',month)
            ident=c.execute('INSERT INTO paid_file(period,sha,name,actor) VALUES (?,?,?,?)',(month,digest,path.name,actor)).lastrowid
            count=files.write('paid_row',ident,staged)['rows']
            dest=datastore.area(home,'objects')/digest;dest.parent.mkdir(parents=True,exist_ok=True)
            originals.keep(c,home,copy,'Paid Seat',ident,actor,path.name)
            if not dest.exists():datastore.keep(copy,dest)
    return dict(rows=count,month=month)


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


PAID_HEAD=('Month','Ticket','Paid Seat (FC)','Source file','Source line')
PAID_COLUMNS=('f.period','r.ticket','r.fc','f.name','r.line')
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
        return dict(total=total,page=page,rows=rows,note=archive.note(c,'Paid Seat',e.period_key(month) if month.strip() else ''))
