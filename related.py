"""Presence-only tagging and Paid Seat reference intake for the local workspace."""
import hashlib
import json
import re
import shutil
import tempfile
from contextlib import closing
from pathlib import Path

import engine as e
import intake
import pool
import datastore
import operations
import wildcard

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
            raise ValueError(f'No {role} file for {month} / {sub}. Register both feeds before refreshing tags.')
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
        datastore.need_lines(home, 'ccd', [ident for ident, _, _ in feeds['CCD']])
        c.execute('CREATE TEMP TABLE next_seen(doc TEXT PRIMARY KEY,flags INTEGER NOT NULL) WITHOUT ROWID')
        def tokens():
            for role, batch in feeds.items():
                for ident, kind, digest in batch:
                    path = datastore.area(home, 'objects') / digest
                    if not path.is_file():
                        raise ValueError(f'Archived {role} file {ident} is missing.')
                    if role == 'CCD':
                        for doc,carrier in c.execute('SELECT doc,carrier FROM ccd WHERE file_id=? AND '+intake.CCD_CURRENT.format(db='',t='ccd'), (ident,)):
                            if doc:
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
    return dict(sub=sub, period=month, checked=checked, matched=matches, run=run, sources={k:[f'{r[0]} ({r[1]})' for r in v] for k,v in feeds.items()})


def paid_schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS paid_file(id INTEGER PRIMARY KEY,period TEXT,sha TEXT UNIQUE,name TEXT,actor TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE TABLE IF NOT EXISTS paid_row(file INTEGER REFERENCES paid_file(id),line INTEGER,ticket TEXT,fc TEXT,PRIMARY KEY(file,line)) WITHOUT ROWID')
    c.execute('CREATE INDEX IF NOT EXISTS paid_ticket ON paid_row(ticket)')
    c.execute('CREATE INDEX IF NOT EXISTS paid_period ON paid_file(period,id)')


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
        with closing(e.db(home)) as c, c:
            paid_schema(c)
            c.execute('CREATE TEMP TABLE paid_stage(line INTEGER PRIMARY KEY,ticket TEXT,fc TEXT)')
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
                        yield n,ticket.strip().replace('-',''),str(value)
                count=c.executemany('INSERT INTO paid_stage VALUES (?,?,?)',parsed()).rowcount
            finally:book.close()
            if not count:raise ValueError('The workbook contains no Paid Seat rows.')
            c.commit();c.execute('BEGIN IMMEDIATE')
            workspace.authorize(workspace.permissions(home,actor),'files-load',{})
            prior=c.execute('SELECT period FROM paid_file WHERE sha=?',(digest,)).fetchone()
            if prior:raise ValueError(f'This workbook is already registered for {prior[0]}.')
            ident=c.execute('INSERT INTO paid_file(period,sha,name,actor) VALUES (?,?,?,?)',(month,digest,path.name,actor)).lastrowid
            c.execute('INSERT INTO paid_row SELECT ?,line,ticket,fc FROM paid_stage',(ident,))
            dest=datastore.area(home,'objects')/digest;dest.parent.mkdir(parents=True,exist_ok=True)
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
    if many:found,extra=wildcard.ticket('r.ticket',ticket);filters.append(found);args+=extra
    elif ticket:filters.append('r.ticket=?');args.append(ticket)
    return ' FROM paid_row r JOIN paid_file f ON f.id=r.file'+(' WHERE '+' AND '.join(filters) if filters else ''),args


PAID_HEAD=('Month','Ticket','Paid Seat (FC)','Source file','Source line')
PAID_SELECT,PAID_ORDER='SELECT f.period,r.ticket,r.fc,f.name,r.line',' ORDER BY f.period DESC,f.id DESC,r.line'


def paid_search(home,ticket='',month='',page=0,size=25):
    joined,args=paid_matching(ticket,month)
    page,size=max(0,int(page)),int(size)
    if size not in (10,25,50,100):raise ValueError('Invalid page size.')
    with closing(e.db(home)) as c,c:
        paid_schema(c);c.execute('BEGIN')
        total=c.execute('SELECT count(*)'+joined,args).fetchone()[0]
        page=min(page,max(0,(total-1)//size))
        data=c.execute(PAID_SELECT+joined+PAID_ORDER+' LIMIT ? OFFSET ?',(*args,size,page*size))
        return dict(total=total,page=page,rows=[list(r) for r in data])
