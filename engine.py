import hashlib, json, re, tempfile
from collections import Counter
from datetime import date
from contextlib import closing
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from json.encoder import encode_basestring as quoted
from pathlib import Path
import datastore
import headings
import linefiles
import stopping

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

@lru_cache(4096)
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

_AMOUNT=re.compile(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:[.][0-9]+)?').fullmatch
_USUAL=re.compile(r'[+-]?[0-9]{1,15}[.][0-9]{2}').fullmatch  # how nearly every amount in the files is written

def val(s):
 s=s.strip()
 if '.' in s[:2]: s=re.sub(r'^([+-]?)(?=\.)',r'\g<1>0',s)
 if not _AMOUNT(s): raise ValueError('Invalid or missing amount')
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
 s=s.strip()
 if _USUAL(s): return Decimal(s) or CENT-CENT  # nothing to round; a million lines have two million amounts
 return round2(val(s))

def cents(column):
 """SQL for an amount column as whole fils: sums of stored amounts (always 2 decimals) stay exact and need no Python loop."""
 return f'CAST(round({column}*100) AS INTEGER)'

def from_cents(n):
 return round2(Decimal(n or 0)/100)

def typed_money(s,what='amount'):
 """An amount a user types: refused, not rounded, when it has more than 2 decimals."""
 d=val(str(s))
 if d!=round2(d): raise ValueError(f'Enter the {what} with at most 2 decimals.')
 return round2(d)

def texts(values):
 """json.dumps(values, ensure_ascii=False, separators=(',',':')) of a list of texts, several times faster."""
 return '['+','.join(map(quoted,values))+']'

def line(values):
 """json.dumps(values, ensure_ascii=False) of a list, several times faster when most of it is text."""
 return '['+', '.join([quoted(v) if v.__class__ is str else 'null' if v is None else json.dumps(v,ensure_ascii=False) for v in values])+']'

@lru_cache(64)
def _keys(names):
 return [(k,quoted(k)+':') for k in sorted(names)]

def record(r):
 """json.dumps(r, sort_keys=True, ensure_ascii=False, separators=(',',':')) of a line of rows(), several times faster."""
 return '{'+','.join([head+quoted(r[k]) for k,head in _keys(tuple(r))])+'}'

_CANON={role:{headings.plain(k):k for k in needed} for role,(_,needed) in SPECS.items()}


def heading(cols,role):
 """(names of the columns that are read, their places, how many the line has, place of the last one needed) when a line of a text file holds
 the headings, else None. Columns without a name, or with one that was there before, are left out (headings.py)."""
 needed=SPECS[role][1]
 if not needed.issubset(cols):
  cols=[_CANON[role].get(headings.plain(c),c) for c in cols]
  if not needed.issubset(cols): return None
 for k in needed:
  if cols.count(k)>1: raise ValueError(f'{role}: the column "{k}" is there twice. Keep the right one and load the file again.')
 keep=[i for i,c in enumerate(cols) if c and cols.index(c)==i]
 return [cols[i] for i in keep],keep,len(cols),max(map(cols.index,needed))


def rows(path,role):
 """(line number, {heading: value}) of a text file. Columns that are not needed do not matter: see heading()."""
 sep,required=SPECS[role]; header=None; one=min(required)
 with datastore.open_text(path) as f:
  for n,raw in enumerate(stopping.checked(f),1):
   line=raw.strip('\r\n')
   if line[:1] in '\ufeff\\': line=line.removeprefix('\ufeff').removeprefix('\\uFEFF')
   if not line or line.isspace(): continue
   cols=[c.strip() for c in line.split(sep)]
   if header is None:
    if found:=heading(cols,role):
     header,keep,width,last=found; keep=None if len(keep)==width else keep
    elif n>=30: raise ValueError(f'{role}: required header not found. The file needs the columns '+', '.join(sorted(required)))
    continue
   if len(cols)!=width:
    if len(cols)>width and not any(cols[width:]): cols=cols[:width]
    elif width>len(cols)>last+(raw[-1:]!='\n'): cols+=['']*(width-len(cols))  # the empty cells at the end were left out; not a file that was cut off
    else: raise ValueError(f'{role}: invalid column count at line {n}: {len(cols)} values for {width} headings')
   if one in cols and required.issubset(cols): raise ValueError(f'{role}: repeated header at line {n}')
   yield n,dict(zip(header,cols if keep is None else [cols[i] for i in keep]))
 if header is None: raise ValueError(f'{role}: required header not found. The file needs the columns '+', '.join(sorted(required)))

def db(home):
 return datastore.prepared(home,'inputs',_schema)

def _schema(c):
 c.executescript('CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, role TEXT NOT NULL, coverage TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, sha TEXT NOT NULL, row_count INTEGER NOT NULL, uploaded TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(role,coverage,kind,sha));')
 linefiles.schema(c)
 c.execute('CREATE TABLE IF NOT EXISTS ccd_file_audit(file_id INTEGER PRIMARY KEY REFERENCES files(id), process_audit TEXT NOT NULL)')
 import intake,of_feed
 intake.prepare(c)
 of_feed.prepare(c)
 return c

# The CCD lines are in files (linefiles.py, table ccd): signed amounts, the charge and the payment identity generation
# matches on. identity is a fingerprint of the columns in CCD_IDENTITY, NULL when the line lacks them.
CCD_IDENTITY=('Carrier Numeric Code','Document Number','Payment Reference Number','Order Number (Acquirer Name/Credit Card Company/Order No)','Payment Method','Transaction Date','Acquirer Account')
CCD_CHARGE={*CCD_IDENTITY,'Charge Amount','Charge Currency'}

def ccd_identity(text):
 """Fingerprint of a payment identity (the JSON list of its columns): equal only when every column is equal."""
 return linefiles.signature(hashlib.sha256(text.encode()).digest())

def ccd_row(r):
 """The stored values of a CCD line after file and line number. Without a valid charge amount and
 the identity columns, charge and identity stay NULL; generation reports it when an invoice needs the line."""
 cls=r['Sale/Refund'].title(); signed=(lambda v:-money(v)) if cls=='Sale' else money; charge=ccy=identity=None
 if CCD_CHARGE<=r.keys():
  try: charge=str(signed(r['Charge Amount'])); ccy=r['Charge Currency']; identity=ccd_identity(texts([r[k] for k in CCD_IDENTITY]))
  except ValueError: pass
 return (ccd_ref(r['Invoice/Credit Note']),r['Billing Currency'].upper(),str(signed(r['Billed Amount'])),r['Carrier Numeric Code'],r['Document Number'],charge,ccy,cls,identity)

def ccd_checked(r):
 """(Process Date, stored values) of a CCD line; raises when the line cannot be used."""
 proc=ccd_process_date(r['Process Date'])
 if r['Sale/Refund'].upper() not in {'','SALE','REFUND'}: raise ValueError('Unknown CCD Sale/Refund')
 if not (r['Billing Currency'] and r['Carrier Numeric Code'] and r['Document Number']): raise ValueError('Missing CCD identity or billing currency')
 return proc,ccd_row(r)

class CcdAudit:
 """What the inventory says about the lines of a CCD upload: Process Dates outside its month, lines without Sale/Refund."""
 def __init__(self,coverage): self.coverage=coverage; self.months=Counter(); self.outside=self.blank=0; self.examples=[]; self.lines=[]
 def add(self,n,proc,tag):
  self.months[proc[:7]]+=1
  if proc[:7]!=self.coverage:
   self.outside+=1
   if len(self.examples)<5: self.examples.append({'line':n,'process_date':proc})
  if not tag:
   self.blank+=1
   if len(self.lines)<5: self.lines.append(n)
 def result(self): return {'coverage':self.coverage,'outside':self.outside,'process_months':dict(sorted(self.months.items())),'examples':self.examples,'blank_sale_refund':self.blank,'blank_sale_refund_lines':self.lines}

def ccd_ref(s):
 if not re.fullmatch(r'\d+/\d{2}-\d{2}',s): raise ValueError('Invalid CCD invoice reference')
 return s.replace('/','').replace('-','')+'R'

def upload(home,role,kind,coverage,name,stream,length,options=None,actor=''):
 from generation import AUX, excel_rows
 if role not in SPECS and role not in AUX: raise ValueError('Unknown file role')
 if role=='CCD' and Path(name).suffix.lower()!='.dlt': raise ValueError('Select the original CCD4009 .dlt file.')
 if role in AUX and Path(name).suffix.lower()!='.xlsx': raise ValueError('Select an .xlsx workbook.')
 if kind not in {'official','interim'} or (kind=='interim' and role not in {'CCD','SLP'}):
  raise ValueError('Interim uploads are supported for CCD and SLP only.')
 import intake,loaded,of_feed,originals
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
    intake.register(c,home,hit['id'],role,kind,sha,spec,options);loaded.note(c,hit['id'],actor);originals.keep(c,home,temp,role,hit['id'],actor,name)
    return dict(hit)|{'duplicate':False,'ccd_audit':None}
   if hit:
    if spec and (not prior_meta or (json.loads(prior_meta['months']),prior_meta['mode'],json.loads(prior_meta['subs']))!=spec):raise ValueError('Identical file with a different scope. Remove the unprocessed prior registration first.')
    if not datastore.stored(home,'objects',sha).is_file(): raise ValueError('Archived original missing; restore the data folder before reusing this upload')
    audit=c.execute('SELECT process_audit FROM ccd_file_audit WHERE file_id=?',(hit['id'],)).fetchone() if role=='CCD' else None
    return dict(hit)|{'duplicate':True,'ccd_audit':json.loads(audit[0]) if audit else None}
   if role=='CCD' and kind=='official':
    prior=c.execute("SELECT coverage FROM files WHERE role='CCD' AND kind='official' AND sha=? ORDER BY id LIMIT 1",(sha,)).fetchone()
    if prior: raise ValueError(f'Identical official CCD bytes already registered for {prior[0]}; do not assign to two lookup months.')
   ident=c.execute('INSERT INTO files(role,coverage,kind,name,sha,row_count) VALUES(?,?,?,?,?,0)',(role,coverage,kind,name,sha)).lastrowid
   count=0; of_in_coverage=False;observed=set();accounts=set()
   dates=CcdAudit(coverage); audit=None; feed=of_feed.Feed()
   def checked():
    nonlocal count,of_in_coverage
    for n,r in (excel_rows(temp,AUX[role]) if role in AUX else rows(temp,role)):
     count+=1
     try:
      if role=='CCD':
       proc,values=ccd_checked(r); dates.add(n,proc,r['Sale/Refund']); yield n,*values
      elif role=='OF':
       money(r['Entered Value']); money(r['Accounted Value']); observed.add(period_key(r['Financial Period'])); of_in_coverage|=(coverage in observed); feed.add(r)
      elif role=='SLP': accounts.add(r['Account Code']);money(r['Amount']); money(r['Amount in Default Currency'])
     except (ValueError,IndexError) as exc: raise ValueError(f'{role} line {n}: {exc}') from exc
   if role=='CCD':
    with linefiles.Lines(home,inputs=c) as lines: lines.write('ccd',ident,checked())
   else:
    for _ in checked(): pass
   if not count and role not in AUX: raise ValueError(f'{role}: no data rows')
   if role=='OF' and not of_in_coverage: raise ValueError('OF has no rows for the declared period')
   if spec:
    if role=='OF' and not set(spec[0])<=observed:raise ValueError('OF does not contain all declared accounting periods.')
    if role=='SLP' and accounts!={'17029-'+spec[2][0][1:]}:raise ValueError('SLP Account Code does not match the selected single subnominal.')
    intake.register(c,home,ident,role,kind,sha,spec,options)
   originals.keep(c,home,temp,role,ident,actor,name)  # before the next line, which moves the file
   if not dst.exists(): datastore.keep(temp,dst)
   c.execute('UPDATE files SET row_count=? WHERE id=?',(count,ident));loaded.note(c,ident,actor)
   if role=='OF': feed.save(c,ident)
   if role=='CCD':
    audit=dates.result()
    c.execute('INSERT INTO ccd_file_audit VALUES(?,?)',(ident,json.dumps(audit)))
  return {'id':ident,'row_count':count,'duplicate':False,'ccd_audit':audit}
 finally: temp.unlink(missing_ok=True)

def inventory(home):
 with closing(db(home)) as c:
  result=[]
  for r in c.execute('SELECT f.id,f.role,f.kind,f.coverage,f.name,f.row_count,f.uploaded,a.process_audit,i.months,i.mode,i.subs,coalesce(i.removed,0) AS removed, EXISTS(SELECT 1 FROM intake_archive a WHERE a.file=f.id) AS archived, EXISTS(SELECT 1 FROM source_use u WHERE u.file=f.id) AS used FROM files f LEFT JOIN ccd_file_audit a ON a.file_id=f.id LEFT JOIN intake i ON i.file=f.id ORDER BY f.id DESC LIMIT 250'):
   item=dict(r);item['used']=bool(item['used'] or (not item['months'] and any(datastore.area(home,'exception-runs').glob('*/summary.json')))); audit=item.pop('process_audit'); item['ccd_audit']=json.loads(audit) if audit else None; result.append(item)
  return result

def ccd_lookup(home,invoice,currency,period,expected):
 invoice=invoice.strip().upper(); currency=currency.strip().upper(); period=period_key(period); expected=money(expected)
 if '/' in invoice: invoice=ccd_ref(invoice)
 if not re.fullmatch(r'\d{5,25}R',invoice) or not re.fullmatch('[A-Z]{3}',currency): raise ValueError('Enter a CCD-style invoice reference and three-letter currency')
 y,m=map(int,period.split('-')); i=y*12+m-1
 month=lambda j:f'{j//12:04}-{j%12+1:02}'
 near=[month(i),month(i-1),month(i+1)]; results=[]
 import intake
 # The lines of official files and of the differences loaded on them, which count as the file they belong to.
 lines="FROM ccd d JOIN files f ON f.id=d.file_id LEFT JOIN ccd_difference x ON x.file=f.id JOIN files b ON b.id=coalesce(x.base,f.id) WHERE b.kind='official' AND NOT EXISTS(SELECT 1 FROM intake WHERE file=f.id AND removed=1) AND "+intake.CCD_CURRENT.format(db='',t='d')+' AND d.invoice=? AND d.currency=?'
 with closing(db(home)) as c:
  with linefiles.Lines(home,inputs=c) as ccd: ccd.fetch(c,'ccd',where='invoice=? AND currency=?',args=(invoice,currency))
  old=[r[0] for r in c.execute(f'SELECT DISTINCT f.coverage {lines} AND f.coverage<? ORDER BY f.coverage DESC',(invoice,currency,near[1]))]
  for p in near+old:
   available=c.execute("SELECT COUNT(*) FROM files WHERE role='CCD' AND kind='official' AND NOT EXISTS(SELECT 1 FROM intake WHERE file=files.id AND removed=1) AND "+intake.IN_USE.format(db='',t='files')+' AND coverage=?',(p,)).fetchone()[0]
   totals={}
   for r in c.execute(f'SELECT d.*,b.id AS whole {lines} AND f.coverage=? ORDER BY d.file_id,d.line',(invoice,currency,p)):
    a=totals.setdefault(r['whole'],[0,ZERO,[]]); a[0]+=1; a[1]+=Decimal(r['amount']);
    if len(a[2])<5: a[2].append(dict(line=r['line'],document=r['doc'],carrier=r['carrier'],amount=r['amount']))
   results.append(dict(month=p,registered_official_files=available,candidates=[dict(file_id=f,rows=a[0],amount=str(a[1]),variance=str(expected-a[1]),examples=a[2]) for f,a in totals.items()]))
   if available==1 and len(totals)==1 and next(iter(totals.values()))[1]==expected:
    return dict(invoice=invoice,currency=currency,expected=str(expected),status='STANDALONE_FILE_TIE',attempts=results,financial_action=False)
 return dict(invoice=invoice,currency=currency,expected=str(expected),status='NO_UNAMBIGUOUS_SINGLE_FILE_TIE',attempts=results,financial_action=False)
