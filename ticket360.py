"""LG and RAF registers: their lines, account codes and uploads. The 360 view is in view360.py."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import json
import re
import engine as e
import datastore
import offsets
import tickets
import wildcard

DEFAULT={'LG':('41008-135','41008-148'),'RAF':('41061',)}
REF_HEAD=('Ticket','Carrier','Coupon','Period','Account Code','Currency','Amount','Default AED','Source file','Source line','Other Reference','Reference No','JV Source')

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

def add_lines(c,ident,path,role,codes):
    """Add the lines of an SLP3209 file to upload ident. Returns (rows read, added, already registered, added without a ticket)."""
    total=accepted=unlinked=0
    for n,r in e.rows(path,'SLP'):
        total+=1;code=r['Account Code'];ccy=r['Currency Code'].upper();ref=r['Other Reference']
        if code not in codes:raise ValueError(f'{role} line {n}: account {code or "(blank)"} is not allowed. Check the file or update {role} settings before retrying. Nothing imported.')
        try:fc=e.money(r['Amount']);aed=e.money(r['Amount in Default Currency'])
        except ValueError as ex:raise ValueError(f'{role} line {n}: {ex}') from ex
        if not re.fullmatch(r'[A-Z]{3}',ccy):raise ValueError(f'{role} line {n}: missing or invalid Currency Code.')
        m=re.fullmatch(r'([0-9]{3})\s*-\s*([0-9]{10})(?:\s*-\s*([0-9]*))?',ref)
        carrier,doc,coupon=(m[1],m[2],m[3] or '') if m else ('','','')
        raw=json.dumps(r,sort_keys=True,ensure_ascii=False,separators=(',',':'))
        count=c.execute(LINE_INSERT+' ON CONFLICT(sig) DO NOTHING',(ident,n,signature(role,sha256(raw.encode()).digest()),doc,carrier,coupon,code,ccy,str(fc),str(aed),r['Reference No'],r['JV Source'],other_of(ref,carrier,doc,coupon))).rowcount
        accepted+=count;unlinked+=bool(count and not doc)
    return total,accepted,total-accepted,unlinked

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
        sha=h.hexdigest()
        need(home,role)  # duplicates are found against every earlier upload of this role
        with closing(e.db(home)) as c,c:
            schema(c);c.execute('BEGIN IMMEDIATE');codes=get_codes(c,role)
            if c.execute('SELECT 1 FROM ref_upload WHERE role=? AND sha=?',(role,sha)).fetchone():raise ValueError(f'{role}: this exact file has already been uploaded.')
            f=c.execute('INSERT INTO ref_upload(role,period,name,sha,actor,codes) VALUES(?,?,?,?,?,?)',(role,period,path.name,sha,actor,json.dumps(codes))).lastrowid
            total,accepted,dups,unlinked=add_lines(c,f,tmp,role,codes)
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

def matching(doc='',period=''):
    """(conditions, arguments, month) of the LG or RAF lines for a ticket and a month, each optional."""
    args=[]; filt=''
    doc=wildcard.clean(doc)
    if wildcard.used(doc):
        code,number=wildcard.split(doc) or ('',doc)
        if code:found=[wildcard.match('l.doc',number),wildcard.match('l.carrier',code)];filt=' AND '+' AND '.join(x for x,_ in found);args=[a for _,part in found for a in part]
        else:both,args=wildcard.either(wildcard.match('l.doc',number),(f"l.carrier<>'' AND l.carrier||l.doc LIKE ? ESCAPE '\\'",[wildcard.like(number)]));filt=' AND '+both
    elif doc:
        t=tickets.ticket(doc)
        if not t:raise ValueError('Enter a 10-digit or carrier-prefixed ticket, or part of one with %.')
        filt+=' AND l.doc=?';args.append(t[-10:])
        if len(t)==13:filt+=' AND l.carrier=?';args.append(t[:3])
    period=e.period_key(period) if period else ''
    if period:filt+=' AND f.period=?';args.append(period)
    return filt,args,period

def reference(home,role,doc='',period='',page=0,size=25):
    rolekey(role);filt,args,period=matching(doc,period)
    page,size=offsets.paging(page,size)
    if doc.strip():need(home,role,period)
    else:total,rows=browse(home,role,period,page,size)
    with closing(e.db(home)) as c:
        schema(c);c.execute('BEGIN')
        if doc.strip():
            total=c.execute('SELECT count(*) FROM ref_line l JOIN ref_upload f ON f.id=l.file WHERE f.role=?'+filt,(role,*args)).fetchone()[0]
            rows=list(reader(c,role,filt,(*args,size,page*size),'LIMIT ? OFFSET ?'))
        return dict(headers=REF_HEAD,rows=rows,total=total,page=page)
