"""LG and RAF registers: their lines, account codes and uploads. The 360 view is in view360.py.

The lines are in files (linefiles.py, table ref_line): only the columns a screen or report uses, with a
signature that finds a repeated line. The whole uploaded file stays in objects.
"""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import json
import re
import archive
import engine as e
import datastore
import linefiles
import offsets
import originals
import tickets
import wildcard

DEFAULT={'LG':('41008-135','41008-148'),'RAF':('41061',)}
REF_HEAD=('Ticket','Carrier','Coupon','Period','Account Code','Currency','Amount','Default AED','Source file','Source line','Other Reference','Reference No','JV Source')

REFERENCE=re.compile(r'([0-9]{3})\s*-\s*([0-9]{10})(?:\s*-\s*([0-9]*))?').fullmatch
CURRENCY=re.compile(r'[A-Z]{3}').fullmatch

def rolekey(role):
    if role not in DEFAULT:raise ValueError('Choose LG or RAF.')
    return role

def schema(c):
    c.execute('CREATE TABLE IF NOT EXISTS ref_settings(role TEXT PRIMARY KEY, codes TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS ref_audit(role,before,after,reason,actor,at DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE TABLE IF NOT EXISTS ref_upload(id INTEGER PRIMARY KEY,role TEXT,period TEXT,name TEXT,sha TEXT,actor TEXT,codes TEXT,accepted INTEGER,duplicates INTEGER,unlinked INTEGER,at DEFAULT CURRENT_TIMESTAMP,UNIQUE(role,sha))')
    linefiles.schema(c)

# other is the Other Reference when it is not simply carrier-ticket-coupon.
OTHER="coalesce(l.other,l.carrier||'-'||l.doc||'-'||l.coupon)"

def uploads(c,role,period='',archives=False):
    """The uploads of a register, in the order they were loaded, without those in the archive."""
    found=[r[0] for r in c.execute("SELECT id FROM ref_upload WHERE role=? AND (?='' OR period=?) ORDER BY id",(role,period,period))]
    return found if archives else linefiles.used(c,'ref_line',found)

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

def read_lines(path,role,codes):
    """The lines of an SLP3209 file as linefiles.py stores them, each with its signature."""
    for n,r in e.rows(path,'SLP'):
        code=r['Account Code'];ccy=r['Currency Code'].upper();ref=r['Other Reference']
        if code not in codes:raise ValueError(f'{role} line {n}: account {code or "(blank)"} is not allowed. Check the file or update {role} settings before retrying. Nothing imported.')
        try:fc=e.money(r['Amount']);aed=e.money(r['Amount in Default Currency'])
        except ValueError as ex:raise ValueError(f'{role} line {n}: {ex}') from ex
        if not CURRENCY(ccy):raise ValueError(f'{role} line {n}: missing or invalid Currency Code.')
        m=REFERENCE(ref)
        carrier,doc,coupon=(m[1],m[2],m[3] or '') if m else ('','','')
        yield n,doc,carrier,coupon,code,ccy,fc,aed,r['Reference No'],r['JV Source'],other_of(ref,carrier,doc,coupon),linefiles.signature(sha256(e.record(r).encode()).digest())

def add_lines(home,c,ident,path,role,codes):
    """Store the lines of an SLP3209 file for upload ident, except those another upload of the register has. Returns (added, already registered, added without a ticket)."""
    with linefiles.Lines(home,inputs=c) as files:
        found=files.write('ref_line',ident,read_lines(path,role,codes),[x for x in uploads(c,role,archives=True) if x!=ident],"doc=''")
    return found['rows'],found['repeated'],found['tally']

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
        with closing(e.db(home)) as c,c:
            schema(c);c.commit()
            linefiles.ready(home,c,'ref_sig',uploads(c,role,archives=True))  # duplicates are found against every earlier upload of this role
            c.execute('BEGIN IMMEDIATE');codes=get_codes(c,role);archive.refuse(c,role,period)
            if c.execute('SELECT 1 FROM ref_upload WHERE role=? AND sha=?',(role,sha)).fetchone():raise ValueError(f'{role}: this exact file has already been uploaded.')
            f=c.execute('INSERT INTO ref_upload(role,period,name,sha,actor,codes) VALUES(?,?,?,?,?,?)',(role,period,path.name,sha,actor,json.dumps(codes))).lastrowid
            accepted,dups,unlinked=add_lines(home,c,f,tmp,role,codes)
            if not accepted+dups:raise ValueError('No SLP data rows found.')
            c.execute('UPDATE ref_upload SET accepted=?,duplicates=?,unlinked=? WHERE id=?',(accepted,dups,unlinked,f))
            originals.keep(c,home,tmp,role,f,actor,path.name)
            dest=objects/sha
            if not dest.exists():datastore.keep(tmp,dest)
        return dict(file=f,inserted=accepted,duplicates=dups,unlinked=unlinked)
    finally:
        if tmp:tmp.unlink(missing_ok=True)

COLUMNS=('l.doc','l.carrier','l.coupon','f.period','l.account','l.ccy','l.fc','l.aed','f.name','l.line',OTHER,'l.refno','l.jv')
FROM=' FROM ref_line l JOIN ref_upload f ON f.id=l.file WHERE f.role=?'
READ='SELECT '+','.join(COLUMNS)+FROM
ORDER=' ORDER BY l.file,l.line'

def reader(c,role,where='',args=(),tail=''):
    """Lines of a register. c: what linefiles.search() gives, or a connection whose temporary table ref_line holds the lines."""
    for r in c.execute(f'{READ} {where}{ORDER} {tail}',(role,*args)):yield list(r)

def matching(doc='',period=''):
    """(conditions, arguments, month) of the LG or RAF lines for a ticket and a month, each optional."""
    args=[]; filt=''
    doc=wildcard.clean(doc)
    if wildcard.used(doc):
        code,number=wildcard.split(doc) or ('',doc)
        if code:found=[wildcard.match('l.doc',number),wildcard.match('l.carrier',code)];filt=' AND l.near AND '+' AND '.join(x for x,_ in found);args=[a for _,part in found for a in part]
        else:both,args=wildcard.either(wildcard.match('l.doc',number),("l.carrier<>'' AND l.carrier||l.doc LIKE ? ESCAPE '\\'",[wildcard.like(number)]));filt=' AND l.near AND '+both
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
    page,size=offsets.paging(page,size);doc=wildcard.clean(doc)
    with closing(e.db(home)) as c:
        schema(c);c.execute('BEGIN');files=uploads(c,role,period)
        if doc:
            with linefiles.search(home,c,'ref_line',('doc',),doc,files) as found:
                total=found.execute('SELECT count(*) FROM ref_line l JOIN ref_upload f ON f.id=l.file WHERE f.role=?'+filt,(role,*args)).fetchone()[0]
                rows=list(reader(found,role,filt,(*args,size,page*size),'LIMIT ? OFFSET ?'))
        else:  # only the uploads the page shows are read
            count=linefiles.counts(c,'ref_line');total=sum(count.get(x,0) for x in files);rows=[]
            parts=linefiles.pages([(x,count.get(x,0)) for x in files],page,size)
            with linefiles.Lines(home,inputs=c) as lines:
                if parts:lines.register(c,'ref_line',[x for x,_,_ in parts])
                for ident,start,take in parts:rows+=reader(lines,role,f" AND l.file=? AND l.line IN ({lines.page('ref_line',ident,start,take)})",(ident,))
        return dict(headers=REF_HEAD,rows=rows,total=total,page=page,note=archive.note(c,role,period))
