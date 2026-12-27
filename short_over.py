"""Versioned account snapshots. Reference only; no posting or clearing of 17029 items."""
import codecs
import csv
import json
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal
from hashlib import sha256
from tempfile import NamedTemporaryFile
from pathlib import Path
import datastore
import engine
import headings
import tickets
import offsets
import originals
import report_style
import stopping
import wildcard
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
        'CREATE INDEX IF NOT EXISTS soc_long ON soc_line(substr(doc,-10)) WHERE length(doc)=13',  # tickets with their airline code, by their number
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


def digest(path):
    """(SHA-256, encoding) of a CSV, read a piece at a time."""
    if path.suffix.lower()!='.csv':raise ValueError('Select the original CSV extract.')
    found,text,code=sha256(),codecs.getincrementaldecoder('utf-8')(),'utf-8-sig'
    try:
        with path.open('rb') as f:
            while block:=f.read(1024*1024):
                found.update(block)
                try:
                    if code=='utf-8-sig':text.decode(block)
                except UnicodeDecodeError:code='cp1252'
    except OSError as ex:raise ValueError('The selected CSV is no longer readable.') from ex
    try:text.decode(b'',code=='utf-8-sig')
    except UnicodeDecodeError:code='cp1252'
    return found.hexdigest(),code


def parse(path,n,s,told,code='utf-8-sig'):
    """The lines of an account in a CSV: (reference, code, document, AED, line). told gets the line that is read and how many belong to other
    accounts."""
    told.update(line=0,other=0)
    with path.open(encoding=code,newline='') as f:
        r=csv.reader(f,strict=True)
        try:
            head=[x.strip() for x in next(r,[])]
            at=headings.places(head,REQUIRED,what='The CSV')
            if at is None:raise ValueError('The CSV lacks the column '+', '.join(headings.lacking(head,REQUIRED))+'.')
            cols=[at[x] for x in REQUIRED]
            for row in stopping.checked(r):
                line=told['line']=r.line_num
                if not row or not any(x.strip() for x in row):continue
                if len(row)<=max(cols) or any(x.strip() for x in row[len(head):]):raise ValueError(f'CSV line {line}: wrong number of columns.')
                an,sub,ref,code_,amount=[row[i].strip() for i in cols]
                if account(an,sub)!=(n,s):told['other']+=1;continue
                if not ref or len(ref)>160:raise ValueError(REFERENCE.format(line))
                if not re.fullmatch(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?|[+-]?\.[0-9]+',amount) or len(amount)>32:
                    raise ValueError(f'CSV line {line}: invalid Base Amount.')
                aed=str(engine.round2(Decimal(amount.replace(',',''))))  # stored with 2 decimals, half up
                doc=tickets.ticket(code_) or ''
                yield ref,code_,code_ if doc==code_ else doc,aed,line
        except csv.Error as ex:raise ValueError(f'Invalid CSV near line {r.line_num}: {ex}') from ex


def _sha(path):
    found=sha256()
    with open(path,'rb') as f:
        while block:=f.read(1024*1024):found.update(block)
    return found.hexdigest()


REFERENCE='CSV line {}: missing, overlong or duplicate System Ref No.'


def replace(home,path,q,actor,expected=None):
    n,s=account(q.get('nominal',''),q.get('subnom','')); day=q.get('day','')
    try:
        if date.fromisoformat(day).isoformat()!=day:raise ValueError()
    except (ValueError,TypeError):raise ValueError('Enter the extract date as YYYY-MM-DD.') from None
    datastore.fits(home,path)
    sha,code=digest(path);told={}
    with closing(engine.db(home)) as c,c:
        schema(c)
        c.execute('CREATE TEMP TABLE soc_new(ref TEXT PRIMARY KEY,code TEXT,doc TEXT,aed TEXT,line INTEGER) WITHOUT ROWID')
        c.execute('PRAGMA temp.cache_size=-64000')
        try:
            with closing(parse(path,n,s,told,code)) as rows:c.executemany('INSERT INTO soc_new VALUES(?,?,?,?,?)',rows)
        except sqlite3.IntegrityError:raise ValueError(REFERENCE.format(told['line'])) from None
        c.commit();c.execute('BEGIN IMMEDIATE' if expected is not None else 'BEGIN')
        a=c.execute('SELECT active,latest,rev FROM soc_account WHERE n=? AND s=?',(n,s)).fetchone()
        if not a or not a[0]:raise ValueError('Activate this exact account pair in Short / Over settings first.')
        previous,rev=a[1:]; proof=sha256(json.dumps([n,s,day,sha,previous,rev]).encode()).hexdigest()
        if expected is not None and proof!=expected:raise ValueError('The file, account setting or current snapshot changed. Preview again.')
        old=c.execute('SELECT day FROM soc_batch WHERE id=?',(previous,)).fetchone()
        if old and day<=old[0]:raise ValueError('The extract date must be later than the current snapshot.')
        if c.execute('SELECT 1 FROM soc_batch WHERE n=? AND s=? AND sha=?',(n,s,sha)).fetchone():raise ValueError('This exact file was already confirmed for the selected account.')
        count,unlinked=c.execute("SELECT count(*),count(*) FILTER(WHERE doc='') FROM soc_new").fetchone()
        before,retained=c.execute('SELECT count(*),count(n.ref) FROM soc_line l LEFT JOIN soc_new n ON n.ref=l.ref WHERE l.batch=?',(previous,)).fetchone()
        absent,added=before-retained,count-retained
        result=dict(filename=path.name,nominal=n,subnom=s,day=day,previous=old[0] if old else '',retained=retained,added=added,absent=absent,other=told['other'],unlinked=unlinked,count=count,proof=proof)
        if expected is None:return result
        if q.get('complete')!='1' or q.get('aed')!='1':raise ValueError('Confirm a complete unfiltered extract and Base Amount in AED.')
        if not count and (q.get('empty')!='1' or told['other']):raise ValueError('For zero open lines, use a header-only extract and explicitly confirm zero.')
        reason=reason_text(q.get('reason',''))
        batch=c.execute('INSERT INTO soc_batch(n,s,day,name,sha,actor,reason,retained,added,absent,unlinked,prior) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(n,s,day,path.name,sha,actor,reason,retained,added,absent,unlinked,previous)).lastrowid
        c.execute('INSERT INTO soc_archive SELECT ?,batch,ref FROM soc_line WHERE batch=? AND ref NOT IN (SELECT ref FROM soc_new)',(batch,previous))
        c.execute('INSERT INTO soc_line(batch,ref,code,doc,aed,line) SELECT ?,ref,code,doc,aed,line FROM soc_new',(batch,))
        # Of the replaced snapshot only the lines missing from the new one are still shown (archive view).
        c.execute(SUPERSEDED,(previous,batch))
        c.execute('UPDATE soc_account SET latest=? WHERE n=? AND s=?',(batch,n,s))
        originals.keep(c,home,path,'Short / Over',batch,actor)
        objects=datastore.area(home,'objects');objects.mkdir(parents=True,exist_ok=True)
        if not (objects/sha).exists():
            with NamedTemporaryFile(dir=objects,delete=False) as f:
                with path.open('rb') as a:shutil.copyfileobj(a,f,1024*1024)
            if _sha(f.name)!=sha:
                Path(f.name).unlink();raise ValueError('The CSV changed while it was loaded. Preview it again.')
            datastore.keep(f.name,objects/sha)
    return dict(result,batch=batch)


FIELDS='b.n,b.s,l.ref,l.code,l.doc,l.aed,b.day,b.name,l.line'
SUPERSEDED='DELETE FROM soc_line WHERE batch=? AND NOT EXISTS(SELECT 1 FROM soc_archive x WHERE x.batch=? AND x.ref=soc_line.ref)'
OPEN=' FROM soc_account a JOIN soc_batch b ON b.id=a.latest JOIN soc_line l ON l.batch=b.id WHERE a.active=1'
ARCHIVE=' FROM soc_archive x JOIN soc_batch b ON b.id=x.old JOIN soc_line l ON l.batch=x.old AND l.ref=x.ref JOIN soc_batch z ON z.id=x.batch WHERE 1=1'


def matched(c):
    return c.execute('SELECT k.ticket,'+FIELDS+' FROM family_lookup k CROSS JOIN soc_line l ON l.doc=k.raw JOIN soc_batch b ON b.id=l.batch JOIN soc_account a ON a.n=b.n AND a.s=b.s AND a.latest=b.id WHERE a.active=1 ORDER BY k.ticket,b.n,b.s,l.ref')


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
            doc=wildcard.clean(q.get('doc',''))
            if wildcard.used(doc):
                found,extra=wildcard.either(wildcard.match('l.code',doc),wildcard.ticket('l.doc',doc));sql+=' AND '+found;args.extend(extra)
            elif doc:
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
    with report_style.Book(dest,'Short / Over Collection') as b:
        b.sheet('Short Over',head,rows,[i for i,h in enumerate(head) if h=='Accounted AED'])
    return Path(dest).name
