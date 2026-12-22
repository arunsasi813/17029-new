import csv, codecs, hashlib, json, re, sqlite3, tempfile
from collections import defaultdict, Counter
from datetime import date
from contextlib import closing
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import datastore

SPECS={
 'OF': ('\t', {'Nominal','Sub Nominal','Financial Period','Financial Year','Accounted Value','Entered Value','Currency','Cost Center','Reconciliation Code','Feeder Ref No.','Source Module','Category','Batch Source'}),
 'SLP': ('|', {'Reference No','Fin. Year','JV Source','Other Reference','Account Code','Cost Centre','Reco. Code','Currency Code','Amount','Amount in Default Currency'}),
 'CCD': ('|', {'Invoice/Credit Note','Carrier Numeric Code','Document Number','Billing Currency','Billed Amount','Sale/Refund','Process Date','File Name'})}
MAX_BYTES=150*1024*1024
ZERO=Decimal(0)
CENT=Decimal('0.01')  # every amount is stored and shown with 2 decimals
MONTHS='JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split()

def period_key(v):
 v=v.strip().upper()
 m=re.fullmatch(r'([A-Z]{3})-(\d{2}|\d{4})',v)
 if m and m[1] in MONTHS:
  year=int(m[2])+(2000 if len(m[2])==2 else 0)
  return f'{year:04}-{MONTHS.index(m[1])+1:02}'
 if re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])',v): return v
 raise ValueError('Use an accounting month such as 2026-09 or SEP-26.')

def ccd_process_date(value):
 v=value.strip().upper()
 iso=re.fullmatch(r'(20[0-9]{2})-([0-9]{2})-([0-9]{2})',v)
 named=re.fullmatch(r'([0-9]{1,2})-([A-Z]{3})-([0-9]{2}|20[0-9]{2})',v)
 try:
  if iso: return date(*map(int,iso.groups())).isoformat()
  if named and named[2] in MONTHS:
   y=int(named[3])+(2000 if len(named[3])==2 else 0)
   return date(y,MONTHS.index(named[2])+1,int(named[1])).isoformat()
 except ValueError: pass
 raise ValueError(f'Invalid CCD Process Date {value[:30]!r}')

def normalize_sub(value):
 sub=value.strip().upper()
 if not re.fullmatch(r'M[0-9]{1,6}',sub): raise ValueError('Enter the OF subnominal, for example M692 or M164.')
 return sub

def val(s):
 s=s.strip()
 s=re.sub(r'^([+-]?)(?=\.)',r'\g<1>0',s)
 if not re.fullmatch(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:[.][0-9]+)?',s): raise ValueError('Invalid or missing amount')
 try: d=Decimal(s.replace(',',''))
 except InvalidOperation as exc: raise ValueError('Invalid amount') from exc
 if len(d.as_tuple().digits)>20 or d.as_tuple().exponent < -8: raise ValueError('Amount exceeds pilot precision')
 return d

def round2(d):
 """An amount at 2 decimals, rounded half up: 0.125 -> 0.13, -0.125 -> -0.13 (never -0.00)."""
 d=Decimal(d).quantize(CENT,rounding=ROUND_HALF_UP)
 return d if d else CENT-CENT

def money(s):
 """An amount from an uploaded file: read like val(), then rounded to 2 decimals (half up).
 Exchange rates are not amounts: read them with val() so they keep every decimal."""
 return round2(val(s))

def typed_money(s,what='amount'):
 """An amount a user types: refused, not rounded, when it has more than 2 decimals."""
 d=val(str(s))
 if d!=round2(d): raise ValueError(f'Enter the {what} with at most 2 decimals.')
 return round2(d)

def rows(path,role):
 sep,required=SPECS[role]; header=None
 with open(path,'r',encoding='utf-8-sig',newline='') as f:
  for n,raw in enumerate(f,1):
   line=raw.strip('\r\n'); line=line.removeprefix('\ufeff').removeprefix('\\uFEFF')
   if not line.strip(): continue
   cols=[c.strip() for c in next(csv.reader([line],delimiter=sep,quoting=csv.QUOTE_NONE))]
   if header is None:
    if required.issubset(cols):
     if len(cols)!=len(set(cols)): raise ValueError(f'{role}: repeated column header')
     header=cols
    elif n>=30: raise ValueError(f'{role}: required header not found')
    continue
   if len(cols)!=len(header): raise ValueError(f'{role}: invalid column count at line {n}')
   if required.issubset(cols): raise ValueError(f'{role}: repeated header at line {n}')
   yield n,dict(zip(header,cols))
 if header is None: raise ValueError(f'{role}: required header not found')

def db(home):
 return datastore.prepared(home,'inputs',_schema)

def _schema(c):
 c.executescript('CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, role TEXT NOT NULL, coverage TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, sha TEXT NOT NULL, row_count INTEGER NOT NULL, uploaded TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(role,coverage,kind,sha));\nCREATE TABLE IF NOT EXISTS ccd(file_id INTEGER NOT NULL REFERENCES files(id), line INTEGER NOT NULL, invoice TEXT NOT NULL, currency TEXT NOT NULL, amount TEXT NOT NULL, carrier TEXT, doc TEXT, batch TEXT, PRIMARY KEY(file_id,line));\nCREATE INDEX IF NOT EXISTS ccd_invoice ON ccd(invoice,currency,file_id);')
 c.execute('CREATE TABLE IF NOT EXISTS ccd_file_audit(file_id INTEGER PRIMARY KEY REFERENCES files(id), process_audit TEXT NOT NULL)')
 from intake import prepare
 prepare(c)
 return c

def ccd_ref(s):
 if not re.fullmatch(r'\d+/\d{2}-\d{2}',s): raise ValueError('Invalid CCD invoice reference')
 return s.replace('/','').replace('-','')+'R'

def upload(home,role,kind,coverage,name,stream,length,options=None):
 from generation import AUX, excel_rows
 if role not in SPECS and role not in AUX: raise ValueError('Unknown file role')
 if role=='CCD' and Path(name).suffix.lower()!='.dlt': raise ValueError('Select the original CCD4009 .dlt file.')
 if role in AUX and Path(name).suffix.lower()!='.xlsx': raise ValueError('Select an .xlsx workbook.')
 if kind not in {'official','interim'} or (kind=='interim' and role not in {'CCD','SLP'}):
  raise ValueError('Interim uploads are supported for CCD and SLP only.')
 import intake
 if kind=='interim' and role=='SLP' and options is None:raise ValueError('Register interim SLP for one specified subnominal.')
 spec=intake.config(role,coverage,options) if options is not None else None
 coverage=spec[0][0] if spec else period_key(coverage)
 if not 0<length<=MAX_BYTES: raise ValueError('Upload must be between 1 byte and 150 MiB')
 base=Path(home); inbox=datastore.area(home,'objects'); inbox.mkdir(parents=True,exist_ok=True)
 name=name.replace('\\','/').split('/')[-1][:180] or 'upload'
 with tempfile.NamedTemporaryFile(dir=base,delete=False) as t:
  temp=Path(t.name); h=hashlib.sha256()
  try:
   left=length
   while left:
    b=stream.read(min(left,1024*1024))
    if not b: raise ValueError('Upload ended early')
    h.update(b); t.write(b); left-=len(b)
  except BaseException:
   t.close(); temp.unlink(missing_ok=True); raise
 sha=h.hexdigest(); dst=inbox/sha
 try:
  with closing(db(home)) as c, c:
   c.execute('BEGIN IMMEDIATE')
   hit=c.execute('SELECT id,row_count FROM files WHERE role=? AND coverage=? AND kind=? AND sha=?',(role,coverage,kind,sha)).fetchone()
   prior_meta=c.execute('SELECT * FROM intake WHERE file=?',(hit['id'],)).fetchone() if hit else None
   if hit and prior_meta and prior_meta['removed']:
    if not spec:raise ValueError('This file was removed; use scoped registration to re-upload it.')
    intake.register(c,home,hit['id'],role,kind,sha,spec,options)
    return dict(hit)|{'duplicate':False,'ccd_audit':None}
   if hit:
    if spec and (not prior_meta or (json.loads(prior_meta['months']),prior_meta['mode'],json.loads(prior_meta['subs']))!=spec):raise ValueError('Identical archive with different scope. Remove the unprocessed prior registration first.')
    if not dst.exists(): raise ValueError('Archived original missing; restore the data folder before reusing this upload')
    audit=c.execute('SELECT process_audit FROM ccd_file_audit WHERE file_id=?',(hit['id'],)).fetchone() if role=='CCD' else None
    return dict(hit)|{'duplicate':True,'ccd_audit':json.loads(audit[0]) if audit else None}
   if role=='CCD' and kind=='official':
    prior=c.execute("SELECT coverage FROM files WHERE role='CCD' AND kind='official' AND sha=? ORDER BY id LIMIT 1",(sha,)).fetchone()
    if prior: raise ValueError(f'Identical official CCD bytes already registered for {prior[0]}; do not assign to two lookup months.')
   ident=c.execute('INSERT INTO files(role,coverage,kind,name,sha,row_count) VALUES(?,?,?,?,?,0)',(role,coverage,kind,name,sha)).lastrowid
   count=0; buf=[]; of_in_coverage=False;observed=set();accounts=set()
   months=Counter(); outside=0; examples=[]; blank_class=0; class_examples=[]; audit=None
   for n,r in (excel_rows(temp,*AUX[role]) if role in AUX else rows(temp,role)):
    count+=1
    try:
     if role=='CCD':
      proc=ccd_process_date(r['Process Date']); months[proc[:7]]+=1
      if proc[:7]!=coverage:
       outside+=1
       if len(examples)<5: examples.append({'line':n,'process_date':proc})
      b=money(r['Billed Amount']); cls=r['Sale/Refund'].upper()
      if not cls:
       blank_class+=1
       if len(class_examples)<5: class_examples.append(n)
      elif cls not in {'SALE','REFUND'}: raise ValueError('Unknown CCD Sale/Refund')
      if not all(r[k] for k in ('Billing Currency','Carrier Numeric Code','Document Number')): raise ValueError('Missing CCD identity or billing currency')
      buf.append((ident,n,ccd_ref(r['Invoice/Credit Note']),r['Billing Currency'].upper(),str(-b if cls=='SALE' else b),r['Carrier Numeric Code'],r['Document Number'],r['File Name']))
      if len(buf)==2500: c.executemany('INSERT INTO ccd VALUES(?,?,?,?,?,?,?,?)',buf); buf=[]
     elif role=='OF':
      money(r['Entered Value']); money(r['Accounted Value']); observed.add(period_key(r['Financial Period'])); of_in_coverage|=(coverage in observed)
     elif role=='SLP': accounts.add(r['Account Code']);money(r['Amount']); money(r['Amount in Default Currency'])
    except (ValueError,IndexError) as exc: raise ValueError(f'{role} line {n}: {exc}') from exc
   if not count and role not in AUX: raise ValueError(f'{role}: no data rows')
   if role=='OF' and not of_in_coverage: raise ValueError('OF has no rows for the declared period')
   if buf: c.executemany('INSERT INTO ccd VALUES(?,?,?,?,?,?,?,?)',buf)
   if spec:
    if role=='OF' and not set(spec[0])<=observed:raise ValueError('OF does not contain all declared accounting periods.')
    if role=='SLP' and accounts!={'17029-'+spec[2][0][1:]}:raise ValueError('SLP Account Code does not match the selected single subnominal.')
    intake.register(c,home,ident,role,kind,sha,spec,options)
   if not dst.exists(): datastore.place(temp,dst)
   c.execute('UPDATE files SET row_count=? WHERE id=?',(count,ident))
   if role=='CCD':
    audit={'coverage':coverage,'outside':outside,'process_months':dict(sorted(months.items())),'examples':examples,'blank_sale_refund':blank_class,'blank_sale_refund_lines':class_examples}
    c.execute('INSERT INTO ccd_file_audit VALUES(?,?)',(ident,json.dumps(audit)))
  return {'id':ident,'row_count':count,'duplicate':False,'ccd_audit':audit}
 finally: temp.unlink(missing_ok=True)

def inventory(home):
 with closing(db(home)) as c:
  result=[]
  for r in c.execute('SELECT f.id,f.role,f.kind,f.coverage,f.name,f.row_count,f.uploaded,a.process_audit,i.months,i.mode,i.subs,coalesce(i.removed,0) AS removed, EXISTS(SELECT 1 FROM source_use u WHERE u.file=f.id) AS used FROM files f LEFT JOIN ccd_file_audit a ON a.file_id=f.id LEFT JOIN intake i ON i.file=f.id ORDER BY f.id DESC LIMIT 250'):
   item=dict(r);item['used']=bool(item['used'] or (not item['months'] and any(datastore.area(home,'exception-runs').glob('*/summary.json')))); audit=item.pop('process_audit'); item['ccd_audit']=json.loads(audit) if audit else None; result.append(item)
  return result

def source(c,home,id,role):
 r=c.execute("SELECT * FROM files WHERE id=? AND role=? AND kind='official' AND NOT EXISTS(SELECT 1 FROM intake WHERE file=files.id AND removed=1)",(id,role)).fetchone()
 if not r: raise ValueError(f'Select an official {role} file')
 return r,datastore.area(home,'objects')/r['sha']

def dry_run(home,of_id,slp_id,period,sub):
 period=period_key(period); sub=sub.strip().upper()
 if not re.fullmatch(r'M[0-9]{1,6}',sub): raise ValueError('Use an OF subnominal such as M164')
 with closing(db(home)) as c: of,op=source(c,home,of_id,'OF'); slp,sp=source(c,home,slp_id,'SLP')
 if of['coverage']!=period or slp['coverage']!=period: raise ValueError('Select OF and SLP files declared for the selected period')
 total=ZERO; pax_total=ZERO; selected=0; pax=defaultdict(list); statuses=defaultdict(int); detail=[]; all_lines=[]
 for n,r in rows(op,'OF'):
  if r['Nominal']!='17029' or r['Sub Nominal'].upper()!=sub or period_key(r['Financial Period'])!=period: continue
  selected+=1
  if selected>200000: raise ValueError('Pilot diagnostic is limited to 200,000 selected OF rows')
  total+=money(r['Accounted Value'])
  if r['Source Module']=='GL' and r['Category']=='RAPPSJ' and r['Batch Source']=='RAPID' and r.get('Description','').upper().startswith('PAX DXB L2'):
   ref=re.fullmatch(r'(\d{6})(\d{2})(\d{2})',r['Feeder Ref No.']); key=None
   if ref and r['Financial Year'].isdigit() and int(ref[3])==int(r['Financial Year'])%100 and (int(ref[2])+1)%100==int(ref[3]):
    key=(ref[1],ref[2]+'-'+ref[3],r['Cost Center'],r['Currency'],r['Reconciliation Code'])
   entry=(n,r,key); all_lines.append(entry)
   if key: pax[key].append(entry)
   pax_total+=money(r['Accounted Value'])
 if not selected: raise ValueError('No OF postings for selected nominal, period and subnominal; not a zero balance')
 if selected>200000: raise ValueError('Pilot diagnostic is limited to 200,000 selected OF rows')
 agg={}; account_seen=False
 for n,r in rows(sp,'SLP'):
  if r['Account Code']!='17029-'+sub[1:]: continue
  account_seen=True
  if r['JV Source']!='PAX Level2': continue
  key=(r['Reference No'],r['Fin. Year'],r['Cost Centre'],r['Currency Code'],r['Reco. Code'])
  if key not in pax: continue
  a=agg.setdefault(key,[0,ZERO,ZERO,0,[]]); a[0]+=1; a[1]+=money(r['Amount']); a[2]+=money(r['Amount in Default Currency'])
  doc=re.fullmatch(r'(\d{3})-(\d{10})-.*',r['Other Reference']); a[3]+=int(doc is None)
  if len(a[4])<5: a[4].append({'slp_line':n,'document':doc[1]+'-'+doc[2] if doc else None,'entered':r['Amount'],'default':r['Amount in Default Currency']})
 if not account_seen: raise ValueError('Selected SLP file has no rows for this subnominal')
 for n,r,k in all_lines:
  e=money(r['Entered Value']); av=money(r['Accounted Value']); a=agg.get(k); de=da=None
  if not k: status='INVALID_FEEDER'
  elif len(pax[k])!=1: status='AMBIGUOUS_OF_KEY'
  elif not a: status='NO_SLP_DETAIL'
  else:
   de=e-a[1]; da=av-a[2]
   status='MISSING_DOCUMENT' if a[3] else ('ENTERED_VARIANCE' if de else ('RAW_AED_VARIANCE' if da else 'EXACT_RAW_TIE'))
  statuses[status]+=1
  if len(detail)<200: detail.append(dict(of_line=n,feeder=r['Feeder Ref No.'],rc=r['Reconciliation Code'],currency=r['Currency'],of_entered=str(e),of_aed=str(av),slp_count=a[0] if a else 0,entered_delta=None if de is None else str(de),raw_aed_delta=None if da is None else str(da),status=status,examples=a[4] if a else []))
 return dict(period=period,subnominal=sub,of_rows=selected,net_of_aed=str(total),diagnostic_of_rows=len(all_lines),diagnostic_of_aed=str(pax_total),out_of_diagnostic_aed=str(total-pax_total),statuses=dict(statuses),preview=detail,preview_limit=200,release_enabled=False,mode='M164-style feeder diagnostic only. Not the M692 Append or full monthly tie-out.')

def ccd_lookup(home,invoice,currency,period,expected):
 invoice=invoice.strip().upper(); currency=currency.strip().upper(); period=period_key(period); expected=money(expected)
 if '/' in invoice: invoice=ccd_ref(invoice)
 if not re.fullmatch(r'\d{5,25}R',invoice) or not re.fullmatch('[A-Z]{3}',currency): raise ValueError('Enter a CCD-style invoice reference and three-letter currency')
 y,m=map(int,period.split('-')); i=y*12+m-1
 month=lambda j:f'{j//12:04}-{j%12+1:02}'
 near=[month(i),month(i-1),month(i+1)]; results=[]
 datastore.need_lines(home,'ccd')
 with closing(db(home)) as c:
  old=[r[0] for r in c.execute("SELECT DISTINCT f.coverage FROM ccd d JOIN files f ON f.id=d.file_id WHERE f.kind='official' AND NOT EXISTS(SELECT 1 FROM intake WHERE file=f.id AND removed=1) AND d.invoice=? AND d.currency=? AND f.coverage<? ORDER BY f.coverage DESC",(invoice,currency,near[1]))]
  for p in near+old:
   available=c.execute("SELECT COUNT(*) FROM files WHERE role='CCD' AND kind='official' AND NOT EXISTS(SELECT 1 FROM intake WHERE file=files.id AND removed=1) AND coverage=?",(p,)).fetchone()[0]
   totals={}
   for r in c.execute("SELECT d.* FROM ccd d JOIN files f ON f.id=d.file_id WHERE f.kind='official' AND NOT EXISTS(SELECT 1 FROM intake WHERE file=f.id AND removed=1) AND f.coverage=? AND d.invoice=? AND d.currency=? ORDER BY d.file_id,d.line",(p,invoice,currency)):
    a=totals.setdefault(r['file_id'],[0,ZERO,[]]); a[0]+=1; a[1]+=Decimal(r['amount']);
    if len(a[2])<5: a[2].append(dict(line=r['line'],document=r['doc'],carrier=r['carrier'],amount=r['amount']))
   results.append(dict(month=p,registered_official_files=available,candidates=[dict(file_id=f,rows=a[0],amount=str(a[1]),variance=str(expected-a[1]),examples=a[2]) for f,a in totals.items()]))
   if available==1 and len(totals)==1 and next(iter(totals.values()))[1]==expected:
    return dict(invoice=invoice,currency=currency,expected=str(expected),status='STANDALONE_FILE_TIE',attempts=results,financial_action=False)
 return dict(invoice=invoice,currency=currency,expected=str(expected),status='NO_UNAMBIGUOUS_SINGLE_FILE_TIE',attempts=results,financial_action=False)
