"""Versioned account snapshots. Reference only; no posting or clearing of 17029 items."""
import csv
import io
import json
import re
import os
from contextlib import closing
from datetime import date
from decimal import Decimal
from hashlib import sha256
from tempfile import NamedTemporaryFile
from pathlib import Path
import datastore
import engine
import tickets
import offsets
from intake import reason_text

POOL = 'Short / Over Collection'
REQUIRED = ('Nominal','Sub Nom','System Ref No','Primary Reco Code','Base Amount')
HEAD = ('Nominal','Sub Nom','System Ref No','Primary Reco Code','Document','Accounted AED','Extract date','Source file','Source line')


def schema(c):
    for sql in (
        'CREATE TABLE IF NOT EXISTS soc_account(n TEXT,s TEXT,active INTEGER NOT NULL,rev INTEGER NOT NULL,latest INTEGER,PRIMARY KEY(n,s))',
        'CREATE TABLE IF NOT EXISTS soc_audit(n,s,active,actor,reason,at DEFAULT CURRENT_TIMESTAMP)',
        'CREATE TABLE IF NOT EXISTS soc_batch(id INTEGER PRIMARY KEY,n TEXT,s TEXT,day TEXT,name TEXT,sha TEXT,actor TEXT,reason TEXT,retained INTEGER,added INTEGER,absent INTEGER,unlinked INTEGER,prior INTEGER,at DEFAULT CURRENT_TIMESTAMP,UNIQUE(n,s,day),UNIQUE(n,s,sha))',
        'CREATE TABLE IF NOT EXISTS soc_line(batch INTEGER,ref TEXT,code TEXT,doc TEXT,aed TEXT,line INTEGER,PRIMARY KEY(batch,ref)) WITHOUT ROWID',
        'CREATE INDEX IF NOT EXISTS soc_doc ON soc_line(doc,batch)',
        'CREATE TABLE IF NOT EXISTS soc_archive(batch INTEGER,old INTEGER,ref TEXT,PRIMARY KEY(batch,ref)) WITHOUT ROWID',
    ): c.execute(sql)


def account(n,s):
    n,s=str(n).strip(),str(s).strip().upper()
    if not re.fullmatch(r'[0-9]{5}',n) or not re.fullmatch(r'[A-Z0-9]{1,12}',s):
        raise ValueError('Enter a five-digit Nominal and an exact Sub Nom, for example 16064 / 00000.')
    return n,s


def configure(home,q,actor):
    n,s=account(q.get('nominal',''),q.get('subnom','')); active=q.get('active')
    if active not in ('0','1'):raise ValueError('Select Active or Inactive.')
    reason=reason_text(q.get('reason',''))
    with closing(engine.db(home)) as c,c:
        schema(c);c.execute('BEGIN IMMEDIATE')
        c.execute('INSERT INTO soc_account VALUES(?,?,?,1,NULL) ON CONFLICT(n,s) DO UPDATE SET active=excluded.active,rev=rev+1',(n,s,int(active)))
        c.execute('INSERT INTO soc_audit(n,s,active,actor,reason) VALUES(?,?,?,?,?)',(n,s,int(active),actor,reason))
    return 'Account setting saved.'


def parse(path,n,s):
    if path.suffix.lower()!='.csv':raise ValueError('Select the original CSV extract.')
    try:
        with path.open('rb') as f:raw=f.read(128*1024*1024+1)
    except OSError as ex:raise ValueError('The selected CSV is no longer readable.') from ex
    if len(raw)>128*1024*1024:raise ValueError('CSV exceeds the 128 MiB desktop import limit.')
    try:text=raw.decode('utf-8-sig')
    except UnicodeDecodeError:text=raw.decode('cp1252')
    r=csv.reader(io.StringIO(text,newline=''),strict=True)
    result={};other=0
    try:
        head=[x.strip() for x in next(r,[])]; low=[x.casefold() for x in head]
        if not all(head) or len(set(low))!=len(low) or not set(x.casefold() for x in REQUIRED)<=set(low):
            raise ValueError('CSV must contain unique headers: '+', '.join(REQUIRED)+'.')
        cols=[low.index(x.casefold()) for x in REQUIRED]
        for row in r:
            line=r.line_num
            if not row or not any(x.strip() for x in row):continue
            if len(row)!=len(head):raise ValueError(f'CSV line {line}: wrong number of columns.')
            an,sub,ref,code,amount=[row[i].strip() for i in cols]
            if account(an,sub)!=(n,s):other+=1;continue
            if not ref or len(ref)>160 or ref in result:raise ValueError(f'CSV line {line}: missing, overlong or duplicate System Ref No.')
            if not re.fullmatch(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?|[+-]?\.[0-9]+',amount) or len(amount)>32:
                raise ValueError(f'CSV line {line}: invalid Base Amount.')
            aed=str(engine.round2(Decimal(amount.replace(',',''))))  # stored with 2 decimals, half up
            result[ref]=(ref,code,tickets.ticket(code) or '',aed,line)
    except csv.Error as ex:raise ValueError(f'Invalid CSV near line {r.line_num}: {ex}') from ex
    return sha256(raw).hexdigest(),result,other,raw


def replace(home,path,q,actor,expected=None):
    n,s=account(q.get('nominal',''),q.get('subnom','')); day=q.get('day','')
    try:
        if date.fromisoformat(day).isoformat()!=day:raise ValueError()
    except (ValueError,TypeError):raise ValueError('Enter the extract date as YYYY-MM-DD.') from None
    digest,rows,other,raw=parse(path,n,s)
    with closing(engine.db(home)) as c,c:
        schema(c);c.execute('BEGIN IMMEDIATE' if expected is not None else 'BEGIN')
        a=c.execute('SELECT active,latest,rev FROM soc_account WHERE n=? AND s=?',(n,s)).fetchone()
        if not a or not a[0]:raise ValueError('Activate this exact account pair in Short / Over settings first.')
        previous,rev=a[1:]; proof=sha256(json.dumps([n,s,day,digest,previous,rev]).encode()).hexdigest()
        if expected is not None and proof!=expected:raise ValueError('The file, account setting or current snapshot changed. Preview again.')
        old=c.execute('SELECT day FROM soc_batch WHERE id=?',(previous,)).fetchone()
        if old and day<=old[0]:raise ValueError('The extract date must be later than the current snapshot.')
        if c.execute('SELECT 1 FROM soc_batch WHERE n=? AND s=? AND sha=?',(n,s,digest)).fetchone():raise ValueError('This exact file was already confirmed for the selected account.')
        old_ids={r[0] for r in c.execute('SELECT ref FROM soc_line WHERE batch=?',(previous,))}
        absent=old_ids-rows.keys();retained=len(old_ids & rows.keys());added=len(rows)-retained
        result=dict(filename=path.name,nominal=n,subnom=s,day=day,previous=old[0] if old else '',retained=retained,added=added,absent=len(absent),other=other,unlinked=sum(not r[2] for r in rows.values()),count=len(rows),proof=proof)
        if expected is None:return result
        if q.get('complete')!='1' or q.get('aed')!='1':raise ValueError('Confirm a complete unfiltered extract and Base Amount in AED.')
        if not rows and (q.get('empty')!='1' or other):raise ValueError('For zero open lines, use a header-only extract and explicitly confirm zero.')
        reason=reason_text(q.get('reason',''))
        batch=c.execute('INSERT INTO soc_batch(n,s,day,name,sha,actor,reason,retained,added,absent,unlinked,prior) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(n,s,day,path.name,digest,actor,reason,retained,added,len(absent),result['unlinked'],previous)).lastrowid
        c.executemany('INSERT INTO soc_line(batch,ref,code,doc,aed,line) VALUES(?,?,?,?,?,?)',((batch,*r) for r in rows.values()))
        c.executemany('INSERT INTO soc_archive VALUES(?,?,?)',((batch,previous,ref) for ref in absent))
        # Of the replaced snapshot only the lines missing from the new one are still shown (archive view).
        c.execute(SUPERSEDED,(previous,batch))
        c.execute('UPDATE soc_account SET latest=? WHERE n=? AND s=?',(batch,n,s))
        objects=datastore.area(home,'objects');objects.mkdir(parents=True,exist_ok=True)
        if not (objects/digest).exists():
            with NamedTemporaryFile(dir=objects,delete=False) as f:f.write(raw)
            datastore.keep(f.name,objects/digest)
    return dict(result,batch=batch)


FIELDS='b.n,b.s,l.ref,l.code,l.doc,l.aed,b.day,b.name,l.line'
SUPERSEDED='DELETE FROM soc_line WHERE batch=? AND NOT EXISTS(SELECT 1 FROM soc_archive x WHERE x.batch=? AND x.ref=soc_line.ref)'
OPEN=' FROM soc_account a JOIN soc_batch b ON b.id=a.latest JOIN soc_line l ON l.batch=b.id WHERE a.active=1'
ARCHIVE=' FROM soc_archive x JOIN soc_batch b ON b.id=x.old JOIN soc_line l ON l.batch=x.old AND l.ref=x.ref JOIN soc_batch z ON z.id=x.batch WHERE 1=1'


def matched(c):
    return c.execute('SELECT k.ticket,'+FIELDS+' FROM family_lookup k JOIN soc_line l ON l.doc=k.raw JOIN soc_batch b ON b.id=l.batch JOIN soc_account a ON a.n=b.n AND a.s=b.s AND a.latest=b.id WHERE a.active=1 ORDER BY k.ticket,b.n,b.s,l.ref')


def listing(home,q,dest=None):
    view=q.get('view','open'); page,size=offsets.paging(q.get('page',0),q.get('size',25)); args=[]
    with closing(engine.db(home)) as c,c:
        schema(c);c.execute('BEGIN')
        if view=='accounts':
            return dict(headers=('Nominal','Sub Nom','Active','Latest extract','Open rows'),rows=[list(r) for r in c.execute('SELECT a.n,a.s,CASE a.active WHEN 1 THEN ? ELSE ? END,b.day,b.retained+b.added FROM soc_account a LEFT JOIN soc_batch b ON b.id=a.latest ORDER BY a.n,a.s',('Yes','No'))])
        if view=='history':
            head=('Snapshot','Nominal','Sub Nom','Extract date','File','Retained','New','Absent','Unlinked','By','Reason','Imported at')
            select='b.id,b.n,b.s,b.day,b.name,b.retained,b.added,b.absent,b.unlinked,b.actor,b.reason,b.at';sql=' FROM soc_batch b WHERE 1=1'; order=' ORDER BY b.id DESC'
        elif view in ('open','archive'):
            head=HEAD;select=FIELDS;sql=OPEN if view=='open' else ARCHIVE;order=' ORDER BY b.id DESC,l.ref'
            if view=='archive':head=(*HEAD,'First absent extract','Replacement file');select+=',z.day,z.name';order=' ORDER BY z.id DESC,l.ref'
            doc=q.get('doc','').strip()
            if doc:
                key=tickets.ticket(doc)
                sql+=' AND (l.code=? OR l.doc=?)';args.extend((doc,key or doc))
        else:raise ValueError('Invalid Short / Over view.')
        if q.get('nominal') or q.get('subnom'):
            sql+=' AND b.n=? AND b.s=?';args.extend(account(q.get('nominal',''),q.get('subnom','')))
        if view=='archive' and q.get('batch'):
            try:bid=int(q['batch'])
            except (ValueError,TypeError):raise ValueError('Enter a numeric replacement snapshot ID.') from None
            sql+=' AND z.id=?';args.append(bid)
        query='SELECT '+select+sql+order
        if dest:return _export(dest,head,c.execute(query,args))
        total=c.execute('SELECT count(*)'+sql,args).fetchone()[0];page=min(page,max(0,(total-1)//size))
        return dict(headers=head,rows=[list(r) for r in c.execute(query+' LIMIT ? OFFSET ?',(*args,size,page*size))],total=total,page=page)


def _export(dest,head,rows):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    w=Workbook(write_only=True); tmp=None
    try:
        for i,row in enumerate(rows,1):
            if i==1 or (i-1)%1048575==0:
                sheet=w.create_sheet('Short Over '+str(1+(i-1)//1048575));sheet.freeze_panes='A2';sheet.append(head)
            cells=[]
            for v in row:
                cell=WriteOnlyCell(sheet,value=v)
                if isinstance(v,str):cell.data_type='s'
                cells.append(cell)
            sheet.append(cells)
        if not w.worksheets:w.create_sheet('Short Over').append(head)
        with NamedTemporaryFile(dir=Path(dest).parent,suffix='.xlsx',delete=False) as f:tmp=Path(f.name)
        w.save(tmp);os.replace(tmp,dest)
    finally:
        w.close()
        if tmp:tmp.unlink(missing_ok=True)
    return Path(dest).name
