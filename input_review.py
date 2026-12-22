"""Read-only, file-version-specific controls; results are session-local evidence."""
from collections import defaultdict
from contextlib import closing
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import json
import os
import re
import sqlite3
import engine as e
import datastore
import intake

JV = 'pge exchange rate jv'
ROLES = ('OF', 'SLP', 'CCD')
CHECKS = ('SLP vs OF RAPID', 'SLP vs OF Receivables', 'CCD vs SLP FX JV', 'OF vs CCD invoices', 'OF excluded and other')
SUMMARY = ('Check', 'Left AED', 'Right AED', 'Left minus right AED', 'Left rows', 'Right rows', 'Result')
INVOICE = ('Invoice key', 'Currency', 'OF entered', 'CCD billed', 'Entered minus billed', 'OF AED', 'CCD AED', 'OF minus CCD AED', 'OF rows', 'CCD rows', 'Result')
DETAIL = ('Source', 'File ID', 'File', 'Source line', 'Coverage', 'Group', 'Document or feeder', 'Raw invoice', 'Invoice key', 'Currency', 'Raw amount', 'Signed entered or billed', 'AED', 'OF rate', 'Observation')
FILES = ('Role', 'File ID', 'File', 'Coverage', 'Kind', 'Status', 'SHA-256')
BASIS = 'SLP uses Amount in Default Currency for AED. CCD is restricted to eligible OF invoice keys in selected files and uses signed Billed Amount x the matched OF rate. No automatic archive fallback. Review only; exact differences do not change release eligibility.'

class Total:
    def __init__(self): self.value, self.seen = Decimal(0), False
    def step(self, text):
        if text is not None:
            self.value += Decimal(text)
            self.seen = True
    def finalize(self): return format(self.value, 'f') if self.seen else None

def ids(text):
    parts = str(text).split(',')
    if not 1 <= len(parts) <= 120 or any(not re.fullmatch(r'[0-9]{1,12}', x.strip()) for x in parts):
        raise ValueError('Select registered OF, SLP and CCD files.')
    result = set(map(int, parts))
    if len(result) != len(parts): raise ValueError('Do not select a file twice.')
    return result

def catalog(home):
    with closing(e.db(home)) as c:
        used = {r[0] for r in c.execute('SELECT DISTINCT file FROM source_use')}
        return [dict(id=r['id'], role=r['role'], name=r['name'], months=months, mode=mode, subs=subs, kind=r['kind'], status='Archived' if r['removed'] else 'Processed' if r['id'] in used else 'Not marked processed')
                for r in intake.records(c) for months,mode,subs in (intake.record(r),) if r['role'] in ROLES]

def key(value):
    text = value.strip().upper()
    return e.ccd_ref(text) if re.fullmatch(r'\d+/\d{2}-\d{2}', text) else text

def rate(raw, ccy):
    try:
        val = Decimal(1) if ccy == 'AED' and not raw else e.val(raw)
        return val if ccy and val > 0 and (ccy != 'AED' or val == 1) else None
    except ValueError: return None

def run(home, target, q):
    with localcontext() as ctx:
        ctx.prec = 50
        try: return _run(home, target, q)
        except Exception:
            target.unlink(missing_ok=True)
            raise

def _run(home, target, q):
    sub, month = e.normalize_sub(q.get('sub','')), e.period_key(q.get('period',''))
    requested = {role: ids(q.get(role.lower(),'')) for role in ROLES}
    if len(requested['OF']) != 1: raise ValueError('Select one OF file version.')
    with closing(e.db(home)) as conn:
        conn.execute('BEGIN')
        sources = [r for r in intake.records(conn) if r['role'] in ROLES and r['id'] in requested[r['role']]]
        used = {r[0] for r in conn.execute('SELECT DISTINCT file FROM source_use')}
    if len(sources) != sum(map(len, requested.values())): raise ValueError('A selected file does not exist or has the wrong role.')
    sources.sort(key=lambda r:(ROLES.index(r['role']), r['id']))
    ccd_months = set(); slp_kind = set(); files = []
    for f in sources:
        role = f['role']; months,mode,subs = intake.record(f)
        if role != 'CCD' and (month not in months or not intake.matches(mode,subs,sub)):
            raise ValueError(f"{role} file #{f['id']} does not cover {sub} / {month}.")
        if role == 'CCD':
            if ccd_months.intersection(months): raise ValueError('Select only one CCD version per coverage month.')
            ccd_months.update(months)
        if role == 'SLP': slp_kind.add(f['kind'])
        if not (datastore.area(home,'objects')/f['sha']).is_file(): raise ValueError(f"Archived original missing for file #{f['id']}.")
        files.append([role,f['id'],f['name'],', '.join(months),f['kind'],'Archived' if f['removed'] else 'Processed' if f['id'] in used else 'Not marked processed',f['sha']])
    if len(slp_kind)>1: raise ValueError('Do not combine official and interim SLP extracts for one scope.')
    rates = defaultdict(set); invs = set(); ofcount = 0; skipped = 0
    summary = []
    with closing(datastore.scratch(target)) as c,c:
        c.create_aggregate('exact',1,Total)
        c.executescript('''CREATE TABLE detail(role, file, name, line, coverage, grp, doc, rawinv, inv, ccy, raw, fc, aed, rate, note);
        CREATE TABLE inv(inv,ccy,of_fc,ccd_fc,fc_delta,of_aed,ccd_aed,aed_delta,of_n,ccd_n,status);
        CREATE TABLE seen(role, digest, file, PRIMARY KEY(role,digest)) WITHOUT ROWID;
        CREATE TABLE meta(data);''')
        def add(f,n,grp,doc='',rawinv='',inv='',ccy='',raw='',fc=None,aed=None,conv=None,note=''):
            c.execute('INSERT INTO detail VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(f['role'],f['id'],f['name'],n,', '.join(intake.record(f)[0]),grp,doc,rawinv,inv,ccy,raw,None if fc is None else str(fc),None if aed is None else str(aed),None if conv is None else str(conv),note))
        def repeated(f,r,omit=()):
            digest = sha256(json.dumps(sorted((k,v) for k,v in r.items() if k not in omit),ensure_ascii=False).encode()).digest()
            prev = c.execute('SELECT file FROM seen WHERE role=? AND digest=?',(f['role'],digest)).fetchone()
            if prev is None:c.execute('INSERT INTO seen VALUES(?,?,?)',(f['role'],digest,f['id']))
            return prev is not None and prev[0]!=f['id']
        for f in sources:
            role=f['role']
            for n,r in e.rows(datastore.area(home,'objects')/f['sha'], role):
                if role=='OF':
                    if r['Nominal']!='17029' or r['Sub Nominal'].upper()!=sub or e.period_key(r['Financial Period'])!=month:continue
                    ofcount += 1
                    src=r['Batch Source']; seq=r['Document Seq Name']; rawinv=r['Invoice Number']; currency=r['Currency'].upper()
                    grp='RAPID' if src.casefold()=='rapid' else 'Receivables' if src.casefold()=='receivables' and not seq.casefold().startswith('cce') else 'Excluded CCe' if src.casefold()=='receivables' else 'Spreadsheet' if src.casefold()=='spreadsheet' else 'Other OF'
                    inv=key(rawinv); raw=r['Accounted Value']; conv=rate(r.get('Currency Conv Rate',''),currency) if grp=='Receivables' else None
                    if grp=='Receivables':
                        if inv: invs.add(inv)
                        rates[inv,currency].add(conv)
                    add(f,n,grp,r['Document Number']+' | '+seq+' | '+src,rawinv,inv,currency,raw,e.money(r['Entered Value']) if grp=='Receivables' else None,e.money(raw),conv,'Missing invoice or currency' if grp=='Receivables' and not (inv and currency) else '')
                elif role=='SLP':
                    if r['Account Code']!='17029-'+sub[1:]: continue
                    grp='FX JV' if r['JV Source'].casefold()==JV else 'Non-FX JV'
                    dup=repeated(f,r)
                    add(f,n,grp,r['Reference No']+' | '+r['JV Source']+' | '+r['Other Reference'],ccy=r['Currency Code'],raw=r['Amount'],aed=None if dup else e.money(r['Amount in Default Currency']),note='Repeated across selected SLP parts; excluded' if dup else '')
                else:
                    rawinv=r['Invoice/Credit Note']; inv=key(rawinv)
                    if inv not in invs: skipped+=1;continue
                    currency=r['Billing Currency'].upper();raw=r['Billed Amount']; tag=r['Sale/Refund'].upper()
                    if tag not in ('SALE','REFUND'): raise ValueError(f'Invalid CCD sale/refund at file #{f["id"]}, line {n}.')
                    signed=e.money(raw)*(-1 if tag=='SALE' else 1)
                    choices=rates.get((inv,currency),set()); conv=next(iter(choices)) if len(choices)==1 else None
                    dup=repeated(f,r,('File Name','Process Date'))
                    note='Repeated across selected CCD files; excluded' if dup else 'Currency not present on eligible OF invoice' if not choices else 'Missing or conflicting OF rate' if conv is None else ''
                    add(f,n,'CCD',r['Document Number']+' | '+tag,rawinv,inv,currency,raw,None if dup else signed,None if dup or conv is None else signed*conv,conv,note)
        c.executescript('CREATE INDEX detail_group ON detail(grp,inv,ccy); CREATE INDEX detail_invoice ON detail(inv,ccy,grp);')
        groups={}
        for grp,inv,ccy,fc,aed,n,missing,notes in c.execute("SELECT grp,inv,ccy,exact(fc),exact(aed),count(*),count(*)-count(aed),sum(note<>'') FROM detail WHERE grp IN ('Receivables','CCD') GROUP BY grp,inv,ccy"):
            groups.setdefault((inv,ccy),{})[grp]=(fc,aed,n,missing,notes)
        bad=0
        for (inv,ccy), parts in sorted(groups.items()):
            a,aa,an,am,aw=parts.get('Receivables',(None,None,0,0,0));b,ba,bn,bm,bw=parts.get('CCD',(None,None,0,0,0))
            fc_delta=str(Decimal(a)-Decimal(b)) if a is not None and b is not None else None
            aed_delta=str(Decimal(aa)-Decimal(ba)) if aa is not None and ba is not None and not (am or bm) else None
            status='Missing OF invoice or currency' if not inv or not ccy else 'CCD currency has no OF match' if not an else 'Missing in selected CCD' if not bn else 'Incomplete or repeated source data' if aw or bw or bm else 'Difference' if Decimal(fc_delta or '0') or Decimal(aed_delta or '0') else 'Tied'
            bad+=status!='Tied'
            c.execute('INSERT INTO inv VALUES(?,?,?,?,?,?,?,?,?,?,?)',(inv,ccy,a,b,fc_delta,aa,ba,aed_delta,an,bn,status))
        def agg(grps):
            marks=','.join('?' for _ in grps)
            return c.execute(f'SELECT exact(aed),count(*),count(*)-count(aed) FROM detail WHERE grp IN ({marks})',grps).fetchone()
        for i,(left,right) in enumerate(((('Non-FX JV',),('RAPID',)),(('FX JV',),('Receivables',)),(('CCD',),('FX JV',)),(('Receivables',),('CCD',)),(('Excluded CCe','Spreadsheet','Other OF'),()))):
            a,an,am=agg(left);b,bn,bm=agg(right) if right else (None,0,0)
            delta=str(Decimal(a)-Decimal(b)) if a is not None and b is not None and not (am or bm) else None
            status='Not compared' if not right else 'Incomplete evidence' if am or bm else 'No rows on one or both sides' if delta is None else 'Invoice discrepancies' if i in (2,3) and bad else 'Difference' if Decimal(delta) else 'Tied'
            summary.append([CHECKS[i],a,b,delta,an,bn,status])
        result=dict(summary=summary,headers=SUMMARY,files=files,file_headers=FILES,period=month,sub=sub,of_rows=ofcount,skipped_ccd=skipped,invoice_issues=bad,basis=BASIS)
        c.execute('INSERT INTO meta VALUES(?)',(json.dumps(result),))
    return result

GROUPS=(('Non-FX JV','RAPID'),('FX JV','Receivables'),('CCD','FX JV'),('Receivables','CCD'),('Excluded CCe','Spreadsheet','Other OF'))

def connect(path):
    if not path.is_file():raise ValueError('Run Input File Review first.')
    return datastore.scratch(path,readonly=True)

def select(q):
    try: check=int(q.get('check',0))
    except (ValueError,TypeError):raise ValueError('Invalid check.') from None
    if not 0<=check<len(CHECKS):raise ValueError('Invalid check.')
    if check==3 and 'inv' not in q:
        return INVOICE, ' FROM inv '+("WHERE status<>'Tied' " if q.get('issues') else '')+'ORDER BY inv,ccy', ()
    groups=GROUPS[check]; args=groups
    where=' WHERE grp IN ('+','.join('?' for _ in groups)+')'
    if check==3 and 'inv' in q:where+=' AND inv=? AND ccy=?';args+=q['inv'],q.get('ccy','')
    return DETAIL,' FROM detail'+where+' ORDER BY grp, rowid',args

def detail(path,q):
    headers,sql,args=select(q);page=max(0,min(10000000,int(q.get('page',0)))); size=max(1,min(100,int(q.get('size',25))))
    with closing(connect(path)) as c:
        total=c.execute('SELECT count(*)'+sql,args).fetchone()[0]
        rows=c.execute('SELECT *'+sql+' LIMIT ? OFFSET ?',(*args,size,page*size)).fetchall()
    return dict(headers=headers,rows=rows,total=total,page=page)

def export(path,dest):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    w=Workbook(write_only=True); temp=None
    def sheet(name,heads,rows, numeric=()):
        def begin(i):
            ws=w.create_sheet(name if i==0 else f'{name} {i+1}');ws.freeze_panes='A2'
            line=[]
            for text in heads:
                cell=WriteOnlyCell(ws,value=text);cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='193B55');line.append(cell)
            ws.append(line);return ws
        ws=begin(0)
        for i,row in enumerate(rows):
            if i and i%1048575==0:ws=begin(i//1048575)
            entries=[]
            for j,v in enumerate(row):
                if j in numeric and v is not None:
                    d=Decimal(v)
                    if len(d.normalize().as_tuple().digits)<=15:v=d
                cell=WriteOnlyCell(ws,value=v)
                if isinstance(v,str):cell.data_type='s'
                if isinstance(v,Decimal):cell.number_format='0.00########' if 'rate' in heads[j].lower() else '#,##0.00;[Red](#,##0.00);0.00'
                entries.append(cell)
            ws.append(entries)
    try:
        with closing(connect(path)) as c:
            m=json.loads(c.execute('SELECT data FROM meta').fetchone()[0]);sheet('Review basis',('Field','Value'),[('Scope',m['sub']+' / '+m['period']),('Basis',BASIS),('OF rows',m['of_rows']),('Out-of-scope CCD rows',m['skipped_ccd']),('Invoice discrepancies',m['invoice_issues'])]);sheet('Selected files',FILES,m['files']);sheet('Control summary',SUMMARY,m['summary'],(1,2,3));sheet('Invoice comparison',INVOICE,c.execute('SELECT * FROM inv ORDER BY inv,ccy'),range(2,8))
            for role in ROLES:sheet(role+' source details',DETAIL,c.execute('SELECT * FROM detail WHERE role=? ORDER BY rowid',(role,)),(11,12,13))
        with NamedTemporaryFile(dir=Path(dest).parent,suffix='.xlsx',delete=False) as f:temp=Path(f.name)
        w.save(temp);os.replace(temp,dest)
    finally:
        w.close()
        if temp:temp.unlink(missing_ok=True)
    return Path(dest).name
