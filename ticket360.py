"""LG/RAF evidence registers and read-only ticket-family reporting."""
from collections import defaultdict
from contextlib import closing, contextmanager
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import json
import os
import re
import engine as e
import datastore
import close_tools as ct
import offsets
import related
import tickets
import short_over

DEFAULT={'LG':('41008-135','41008-148'),'RAF':('41061',)}
REF_HEAD=('Ticket','Carrier','Coupon','Period','Account Code','Currency','Amount','Default AED','Source file','Source line','Other Reference','Reference No','JV Source')
SUMMARY=('Ticket','Relationship','Pool','Scope','Lines','Signed AED','Currency or basis','Signed original amount')
POOLS=('Exception Pool','Offset Pool','LG','RAF','Paid Seat','Reissue',short_over.POOL)
BASIS='Current workspace evidence. Pool totals are separate, not an amount to post. Original amounts are grouped by currency; Paid Seat has no supplied currency.'

def rolekey(role):
    if role not in DEFAULT:raise ValueError('Choose LG or RAF.')
    return role

def schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS ref_settings(role TEXT PRIMARY KEY, codes TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS ref_audit(role,before,after,reason,actor,at DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE TABLE IF NOT EXISTS ref_upload(id INTEGER PRIMARY KEY,role TEXT,period TEXT,name TEXT,sha TEXT,actor TEXT,codes TEXT,accepted INTEGER,duplicates INTEGER,unlinked INTEGER,at DEFAULT CURRENT_TIMESTAMP,UNIQUE(role,sha))')
    # Only the columns a screen or report uses; the whole file stays in objects. sig finds a repeated line
    # (see signature). other is the Other Reference when it is not simply carrier-ticket-coupon.
    c.execute('CREATE TABLE IF NOT EXISTS ref_line(file INTEGER NOT NULL REFERENCES ref_upload(id),line INTEGER NOT NULL,sig BLOB NOT NULL,doc TEXT,carrier TEXT,coupon TEXT,account TEXT,ccy TEXT,fc TEXT,aed TEXT,refno TEXT,jv TEXT,other TEXT,PRIMARY KEY(file,line)) WITHOUT ROWID')
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS ref_sig ON ref_line(sig)')
    c.execute('CREATE INDEX IF NOT EXISTS ref_doc ON ref_line(doc,carrier)')

LINE_INSERT='INSERT INTO ref_line(file,line,sig,doc,carrier,coupon,account,ccy,fc,aed,refno,jv,other) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)'
OTHER="coalesce(l.other,l.carrier||'-'||l.doc||'-'||l.coupon)"

def signature(role,digest):
    """16 bytes that are equal only for the same line (every source column) of the same pool."""
    return role[:1].encode()+digest[:15]

def other_of(ref,carrier,doc,coupon):
    return None if ref==f'{carrier}-{doc}-{coupon}' else ref

def get_codes(c,role):
    row=c.execute('SELECT codes FROM ref_settings WHERE role=?',(rolekey(role),)).fetchone()
    return json.loads(row[0]) if row else list(DEFAULT[role])

def settings(home,role):
    with closing(e.db(home)) as c:schema(c);return get_codes(c,role)

def configure(home,role,text,reason,actor):
    codes=list(dict.fromkeys(x.strip() for x in re.split(r'[,\n]',text) if x.strip()))
    if not 1<=len(codes)<=100 or any(not re.fullmatch(r'[0-9]{5}(?:-[0-9]{3})?',x) for x in codes):raise ValueError('Enter exact account codes, separated by commas.')
    if not str(reason).strip() or len(reason)>500:raise ValueError('Enter a reason (up to 500 characters).')
    with closing(e.db(home)) as c,c:
        schema(c);c.execute('BEGIN IMMEDIATE');old=get_codes(c,role)
        c.execute('INSERT OR REPLACE INTO ref_settings VALUES(?,?)',(role,json.dumps(codes)))
        c.execute('INSERT INTO ref_audit(role,before,after,reason,actor) VALUES(?,?,?,?,?)',(role,json.dumps(old),json.dumps(codes),reason.strip(),actor))
    return codes

def upload(home,role,path,period,actor):
    rolekey(role); period=e.period_key(period); path=Path(path); objects=datastore.area(home,'objects');objects.mkdir(parents=True,exist_ok=True)
    if path.suffix.lower() not in ('.txt','.dlt'):raise ValueError('Select a native pipe-delimited SLP TXT or DLT file.')
    tmp=None
    try:
        with path.open('rb') as src, NamedTemporaryFile(dir=objects,delete=False) as out:
            tmp=Path(out.name); h=sha256(); size=0
            while chunk:=src.read(1024*1024):
                size+=len(chunk)
                if size>e.MAX_BYTES:raise ValueError('File exceeds the 150 MiB upload limit.')
                h.update(chunk);out.write(chunk)
        sha=h.hexdigest(); accepted=dups=unlinked=total=0
        need(home,role)  # duplicates are found against every earlier upload of this role
        with closing(e.db(home)) as c,c:
            schema(c);c.execute('BEGIN IMMEDIATE');codes=get_codes(c,role)
            if c.execute('SELECT 1 FROM ref_upload WHERE role=? AND sha=?',(role,sha)).fetchone():raise ValueError(f'{role}: this exact file has already been uploaded.')
            f=c.execute('INSERT INTO ref_upload(role,period,name,sha,actor,codes) VALUES(?,?,?,?,?,?)',(role,period,path.name,sha,actor,json.dumps(codes))).lastrowid
            for n,r in e.rows(tmp,'SLP'):
                total+=1;code=r['Account Code'];ccy=r['Currency Code'].upper();ref=r['Other Reference']
                if code not in codes:raise ValueError(f'{role} line {n}: account {code or "(blank)"} is not allowed. Check the file or update {role} settings before retrying. Nothing imported.')
                try:fc=e.money(r['Amount']);aed=e.money(r['Amount in Default Currency'])
                except ValueError as ex:raise ValueError(f'{role} line {n}: {ex}') from ex
                if not re.fullmatch(r'[A-Z]{3}',ccy):raise ValueError(f'{role} line {n}: missing or invalid Currency Code.')
                m=re.fullmatch(r'([0-9]{3})\s*-\s*([0-9]{10})(?:\s*-\s*([0-9]*))?',ref)
                carrier,doc,coupon=(m[1],m[2],m[3] or '') if m else ('','','')
                raw=json.dumps(r,sort_keys=True,ensure_ascii=False,separators=(',',':'))
                count=c.execute(LINE_INSERT+' ON CONFLICT(sig) DO NOTHING',(f,n,signature(role,sha256(raw.encode()).digest()),doc,carrier,coupon,code,ccy,str(fc),str(aed),r['Reference No'],r['JV Source'],other_of(ref,carrier,doc,coupon))).rowcount
                accepted+=count;dups+=1-count;unlinked+=bool(count and not doc)
            if not total:raise ValueError('No SLP data rows found.')
            c.execute('UPDATE ref_upload SET accepted=?,duplicates=?,unlinked=? WHERE id=?',(accepted,dups,unlinked,f))
            dest=objects/sha
            if not dest.exists():datastore.keep(tmp,dest)
        return dict(file=f,inserted=accepted,duplicates=dups,unlinked=unlinked)
    finally:
        if tmp:tmp.unlink(missing_ok=True)

def need(home,role=None,period=''):
    """On a shared workspace, load the LG/RAF lines of role (None: both) before reading or adding to them."""
    if not datastore.sharing(home):return
    with closing(e.db(home)) as c:
        schema(c)
        files=[r[0] for r in c.execute("SELECT id FROM ref_upload WHERE (?='' OR role=?) AND (?='' OR period=?)",(role or '',role or '',period,period))]
    datastore.need_lines(home,'ref_line',files)

def reader(c,role,where='',args=(),tail=''):
    sql='SELECT l.doc,l.carrier,l.coupon,f.period,l.account,l.ccy,l.fc,l.aed,f.name,l.line,'+OTHER+',l.refno,l.jv FROM ref_line l JOIN ref_upload f ON f.id=l.file WHERE f.role=? '+where+' ORDER BY l.file,l.line '+tail
    for r in c.execute(sql,(role,*args)):yield list(r)

def browse(home,role,period,page,size):
    """One page of a role's lines in file order. Only the uploads the page shows are read (and loaded, on a shared workspace)."""
    with closing(e.db(home)) as c:
        schema(c)
        files=c.execute("SELECT id,accepted FROM ref_upload WHERE role=? AND (?='' OR period=?) ORDER BY id",(role,period,period)).fetchall()
    total=sum(r[1] or 0 for r in files); start=page*size; wanted=[]
    for ident,count in files:
        count=count or 0
        if len(wanted)<size and start<count:
            take=min(size-len(wanted),count-start); wanted.extend([(ident,start+i) for i in range(take)]); start=0
        elif start>=count:start-=count
        else:break
    parts={}
    for ident,at in wanted:
        lo,hi=parts.get(ident,(at,at)); parts[ident]=(min(lo,at),max(hi,at))
    datastore.need_lines(home,'ref_line',list(parts)); rows=[]
    with closing(e.db(home)) as c:
        for ident,(lo,hi) in parts.items():rows+=reader(c,role,' AND l.file=?',(ident,hi-lo+1,lo),'LIMIT ? OFFSET ?')
    return total,rows

def reference(home,role,doc='',period='',page=0,size=25):
    rolekey(role);args=[]; filt=''
    if doc.strip():
        t=tickets.ticket(doc)
        if not t:raise ValueError('Enter a 10-digit or carrier-prefixed ticket.')
        filt+=' AND l.doc=?';args.append(t[-10:])
        if len(t)==13:filt+=' AND l.carrier=?';args.append(t[:3])
    period=e.period_key(period) if period else ''
    if period:filt+=' AND f.period=?';args.append(period)
    page,size=offsets.paging(page,size)
    if doc.strip():need(home,role,period)
    else:total,rows=browse(home,role,period,page,size)
    with closing(e.db(home)) as c:
        schema(c);c.execute('BEGIN')
        if doc.strip():
            total=c.execute('SELECT count(*) FROM ref_line l JOIN ref_upload f ON f.id=l.file WHERE f.role=?'+filt,(role,*args)).fetchone()[0]
            rows=list(reader(c,role,filt,(*args,size,page*size),'LIMIT ? OFFSET ?'))
        files=[list(r) for r in c.execute('SELECT period,name,accepted,duplicates,unlinked,at FROM ref_upload WHERE role=? ORDER BY id DESC LIMIT 20',(role,))]
        return dict(headers=REF_HEAD,rows=rows,total=total,page=page,files=files)

@contextmanager
def snapshot(home,doc):
    key=tickets.ticket(doc)
    if not key:raise ValueError('Enter a 10-digit or carrier-prefixed ticket.')
    need(home)
    with closing(offsets.connect(home)) as p, closing(e.db(home)) as c:
        tickets.prepare(p);related.paid_schema(c);schema(c);short_over.schema(c)
        p.execute('BEGIN');c.execute('BEGIN')
        root=tickets.resolve(p,key)
        if not root and len(key)==10:
            candidates=p.execute('SELECT reissued FROM ticket_link WHERE length(reissued)=13 AND substr(reissued,4)=? UNION SELECT original FROM ticket_link WHERE length(original)=13 AND substr(original,4)=? UNION SELECT reissued FROM ticket_link WHERE reissued=? UNION SELECT original FROM ticket_link WHERE original=? LIMIT 2',(key,key,key,key)).fetchall()
            if len(candidates)>1:raise ValueError('This short ticket has multiple register matches. Enter the full carrier-prefixed ticket.')
        family=[r[0] for r in p.execute('WITH RECURSIVE f(t) AS (VALUES(?) UNION SELECT l.reissued FROM ticket_link l JOIN f ON l.original=f.t) SELECT t FROM f ORDER BY t',(root,))] if root else [key]
        if len(key)==10 and root:
            selected=next((t for t in family if t.endswith(key) and (len(t)==10 or tickets.resolve(p,key)==root)),key)
        else:selected=key
        short=defaultdict(set)
        for t in family:short[t[-10:]].add(t)
        variants={}
        for t in family:
            variants[t]=t
            if len(t)==13:
                variants[t[:3]+'-'+t[3:]]=t
                if len(short[t[-10:]])==1 and (not root or tickets.resolve(p,t[-10:])==root):variants[t[-10:]]=t
        for db in (p,c):
            db.execute('CREATE TEMP TABLE family_lookup(raw TEXT PRIMARY KEY, ticket TEXT NOT NULL)')
            db.executemany('INSERT INTO family_lookup VALUES(?,?)',variants.items())
        c.execute('CREATE TEMP TABLE family_reference(doc,carrier,ticket,PRIMARY KEY(doc,carrier)) WITHOUT ROWID')
        for t in family:
            c.execute('INSERT INTO family_reference VALUES(?,?,?)',(t[-10:],t[:3] if len(t)==13 else '',t))
        yield p,c,root,selected,family,variants

def datasets(p,c,root,selected,family,variants):
    for name,state in [('Exception Pool',"IN ('open','pending')"),('Offset Pool',"='offset'")]:
        def finance(state=state):
            for r in ct.values(p,'item.state '+state+' AND item.doc IN (SELECT raw FROM family_lookup)',()):
                yield [variants[r[3]],*r]
        yield name,('Family ticket',*ct.HEAD),finance
    for role in DEFAULT:
        def refs(role=role):
            for r in reader(c,role," AND l.doc IN (SELECT doc FROM family_reference) AND EXISTS (SELECT 1 FROM family_reference k WHERE k.doc=l.doc AND k.carrier IN (l.carrier,''))"):
                full=r[1]+r[0]; matched=full if full in family else r[0]
                yield [matched,*r]
        yield role,('Family ticket',*REF_HEAD),refs
    def paid():
        for r in c.execute('SELECT k.ticket,r.ticket,f.period,r.fc,f.name,r.line FROM family_lookup k JOIN paid_row r ON r.ticket=k.raw JOIN paid_file f ON f.id=r.file ORDER BY r.file,r.line'):yield list(r)
    yield 'Paid Seat',('Family ticket','Stored ticket','Period','Paid Seat FC','Source file','Source line'),paid
    def reissues():
        yield from (list(r) for r in p.execute('SELECT l.reissued,l.original,t.period,t.name,t.actor,t.at FROM ticket_link l JOIN ticket_file t ON t.id=l.file JOIN family_lookup f ON l.reissued=f.raw WHERE f.ticket=l.reissued ORDER BY l.original,l.reissued'))
    yield 'Reissue',('Family ticket','Direct original','Period','Source file','Actor','Uploaded'),reissues

    def short_rows():
        yield from (list(r) for r in short_over.matched(c))
    yield short_over.POOL,('Family ticket',*short_over.HEAD),short_rows


def relationship(t,root,selected):
    if t==selected:return 'Searched / original' if t==root else 'Searched'
    return 'Original' if t==root else 'Reissued'

def summarize(ds,root,selected,family):
    totals={}
    with localcontext() as ctx:
        ctx.prec=50
        for name,header,rows in ds:
            for r in rows():
                if name in POOLS[:2]:scope,ccy,fc,aed=r[2],r[9],r[10],r[11]
                elif name in DEFAULT:scope,ccy,fc,aed=name,r[6],r[7],r[8]
                elif name==short_over.POOL:scope,ccy,fc,aed=r[1]+' / '+r[2],'AED (base)',None,r[6]
                elif name=='Paid Seat':scope,ccy,fc,aed=name,'Currency not supplied',r[3],None
                else:scope,ccy,fc,aed=name,'',None,None
                k=(r[0],name,scope,ccy or 'Not supplied')
                n,ad,fd=totals.get(k,(0,None,None))
                if aed not in ('',None):ad=(ad or Decimal(0))+Decimal(aed)
                if fc not in ('',None):fd=(fd or Decimal(0))+Decimal(fc)
                totals[k]=(n+1,ad,fd)
    out=[[t,relationship(t,root,selected),pool,scope,n,format(ad,'f') if ad is not None else None,ccy,format(fd,'f') if fd is not None else None] for (t,pool,scope,ccy),(n,ad,fd) in sorted(totals.items())]
    # Supply unduplicated ticket/pool AED totals even when the lines use multiple currencies.
    combined={}
    with localcontext() as ctx:
        ctx.prec=50
        for t,rel,pool,scope,n,ad,ccy,fd in out:
            n0,a0=combined.get((t,rel,pool,scope),(0,None))
            combined[t,rel,pool,scope]=(n0+n, (a0 or Decimal(0))+Decimal(ad) if ad is not None else a0)
    main=[[t,rel,pool,scope,n,format(a,'f') if a is not None else None] for (t,rel,pool,scope),(n,a) in combined.items()]
    return main,out

def lookup(home,doc,pool='',ticket='',scope='',page=0,size=25):
    with snapshot(home,doc) as snap:
        _,_,root,selected,family,_=snap;ds=list(datasets(*snap))
        if not pool:
            rows,by_currency=summarize(ds,root,selected,family)
            return dict(headers=SUMMARY[:6],rows=rows,original=root,selected=selected,family=family,basis=BASIS)
        if pool not in POOLS or ticket not in family:raise ValueError('Select a ticket and pool from the current 360 results.')
        page,size=offsets.paging(page,size)
        _,headers,data=next(x for x in ds if x[0]==pool);rows=[];total=0
        for r in data():
            if r[0]!=ticket or (pool in POOLS[:2] and scope and r[2]!=scope) or (pool==short_over.POOL and scope and r[1]+' / '+r[2]!=scope):continue
            if page*size<=total<(page+1)*size:rows.append(r)
            total+=1
        return dict(headers=headers,rows=rows,total=total,page=page)

def export(home,doc,dest):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    w=Workbook(write_only=True);tmp=None
    def write(name,headers,rows,numeric=()):
        def start(i):
            sh=w.create_sheet(name if not i else f'{name} {i+1}');sh.freeze_panes='A2'
            out=[]
            for h in headers:
                cell=WriteOnlyCell(sh,value=h);cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='193B55');out.append(cell)
            sh.append(out);return sh
        sh=start(0)
        for i,row in enumerate(rows):
            if i and i%1048575==0:sh=start(i//1048575)
            out=[]
            for j,x in enumerate(row):
                if j in numeric and x not in (None,''):
                    d=Decimal(x)
                    if len(d.normalize().as_tuple().digits)<=15:x=d
                cell=WriteOnlyCell(sh,value=x)
                if isinstance(x,str):cell.data_type='s'
                if isinstance(x,Decimal):cell.number_format='0.00########' if 'rate' in headers[j].lower() else '#,##0.00;[Red](#,##0.00);0.00'
                out.append(cell)
            sh.append(out)
    try:
        with snapshot(home,doc) as snap:
            _,_,root,selected,family,_=snap;ds=list(datasets(*snap));main,cur=summarize(ds,root,selected,family)
            write('Summary',SUMMARY[:6],main,(5,));write('Ticket family',('Ticket','Relationship'),((t,relationship(t,root,selected)) for t in family));write('Currency breakdown',SUMMARY,cur,(5,7));write('Report basis',('Field','Value'),[('Searched',selected),('Original',root),('Basis',BASIS),('Not available','EMD and Short / Over Collection are under development.')])
            for name,header,rows in ds:
                indices=(10,11) if name in POOLS[:2] else (7,8) if name in DEFAULT else (3,) if name=='Paid Seat' else (6,) if name==short_over.POOL else ()
                write('Short Over Collection' if name==short_over.POOL else name,header,rows(),indices)
        with NamedTemporaryFile(dir=Path(dest).parent,suffix='.xlsx',delete=False) as f:tmp=Path(f.name)
        w.save(tmp);os.replace(tmp,dest)
    finally:
        w.close()
        if tmp:tmp.unlink(missing_ok=True)
    return Path(dest).name
