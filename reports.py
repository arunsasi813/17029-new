"""Local operational reporting and exception annotations."""
from calendar import monthrange
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
from functools import lru_cache
from hashlib import file_digest
from pathlib import Path
from tempfile import NamedTemporaryFile
import getpass
import json
import os
import re

import engine as e
import offsets
import tickets
import pool

META=('comment','remarks','notes')
BULK=('Line ID','Comment','Remarks','Notes','Revision')
BUCKETS=('Up to 3 months','Over 3 to 6 months','Over 6 to 12 months','Over 1 year','Future date','Date unavailable')
AGE_HEAD=('Subnominal','Ageing bucket','Open lines','Signed open AED','Gross open AED','Period fallback lines')
SUMMARY_HEAD=('Subnominal','OF closing AED','Open lines','Open pool AED','Offset lines','Offset groups','Monthly no-line (OF minus pool) AED','Offset no-line (OF minus pool) AED','Manual reco impact waiting (OF minus pool) AED','Unexplained (OF minus pool) AED')
SCAN_HEAD=('Pool','Subnominal','Line ID','Document','Period','Sale / Refund','Branch','OF DOC','Invoice','Currency','Entered Value','Accounted AED','OF GL Date','Reconciliation ID','Offset date','Comment','Remarks','Notes')
SCAN_SQL="""SELECT CASE WHEN i.state='offset' THEN 'Offset Pool' ELSE 'Exception Pool' END,i.sub,i.line_uid,i.doc,i.period,i.tag,i.branch,i.ofdoc,i.inv,i.ccy,i.fc,i.aed,i.gl_date,coalesce(m.code,i.reco_group),g.day,i.comment,i.remarks,i.notes FROM item i LEFT JOIN offset_group g ON g.id=i.reco_group LEFT JOIN offset_batch_member m ON m.child=i.reco_group WHERE i.doc=? AND i.state IN ('open','pending','offset')"""


def writable(c,uid):
 if not re.fullmatch(r'(?:[0-9]{10}|L[0-9A-Z]{9}|L-[0-9A-F]{32})',uid):raise ValueError('Invalid Line ID.')
 r=c.execute('SELECT i.*,s.active FROM item i JOIN scope s USING(sub) WHERE line_uid=?',(uid,)).fetchone()
 if not r:raise ValueError('Line ID was not found.')
 if not r['active'] or r['state'] not in ('open','pending'):raise ValueError('Line is no longer editable (inactive or not open).')
 return r


def read_line(home,uid):
 with closing(pool.db(home)) as c:
  r=writable(c,uid)
  return {k:r[k] for k in ('line_uid','sub','doc','annotation_version',*META)}


def update(c,uid,version,fields,source,apply=True,allowed=None):
 r=writable(c,uid)
 if allowed is not None and r['sub'] not in allowed:raise ValueError('Line is outside your assigned subnominals.')
 if str(r['annotation_version'])!=str(version):raise ValueError('This line changed since it was loaded. Refresh or download a new template.')
 if set(fields)-set(META) or any(not isinstance(v,str) or len(v)>2000 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]',v) for v in fields.values()):raise ValueError('Use plain text, at most 2,000 characters per field.')
 old={k:r[k] for k in META};new={**old,**fields}
 if new==old:return 0
 if not apply:return 1
 c.execute('UPDATE item SET comment=?,remarks=?,notes=?,annotation_version=annotation_version+1 WHERE line_uid=?',(*(new[k] for k in META),uid))
 c.execute('INSERT INTO annotation_audit(line_uid,actor,source,before_json,after_json) VALUES(?,?,?,?,?)',(uid,getpass.getuser(),source,json.dumps(old),json.dumps(new)))
 return 1


def save_line(home,uid,version,fields,allowed=None):
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');update(c,uid,version,fields,'Individual',allowed=allowed)
 return 'Line annotations saved.'


def digest(path):
 if path.suffix.lower()!='.xlsx' or not 0<path.stat().st_size<=e.MAX_BYTES:raise ValueError('Choose an Excel .xlsx file within the file size limit.')
 with path.open('rb') as f:return file_digest(f,'sha256').hexdigest()


def bulk(home,path,expected=None,allowed=None):
 from openpyxl import load_workbook
 first=digest(path)
 if expected and expected!=first:raise ValueError('The workbook changed after preview. Preview it again.')
 with closing(pool.db(home)) as c:
  c.execute('BEGIN IMMEDIATE' if expected else 'BEGIN')
  c.execute('CREATE TEMP TABLE seen(uid TEXT PRIMARY KEY)')
  w=load_workbook(path,read_only=True,data_only=False,keep_links=False)
  try:
   if 'Annotations' not in w.sheetnames:raise ValueError('Keep the Annotations sheet from the template.')
   ws=w['Annotations'];ws.reset_dimensions();it=ws.iter_rows();h=next(it,())
   if tuple(v.value for v in h[:5])!=BULK or any(v.value is not None for v in h[5:]):raise ValueError('Keep the five template headers unchanged.')
   count=checked=0; problems=[]
   for number,cells in enumerate(it,2):
    if not any(v.value is not None for v in cells):continue
    if any(v.data_type in ('f','e') for v in cells) or any(v.value is not None for v in cells[5:]):raise ValueError(f'Excel row {number}: use values, not formulas or extra columns.')
    uid,comment,remarks,notes,version=([v.value for v in cells[:5]]+[None]*5)[:5]
    if not isinstance(uid,str):raise ValueError(f'Excel row {number}: Line ID must be text.')
    uid=uid.strip();fields={k:'' if str(v)=='[CLEAR]' else str(v) for k,v in zip(META,(comment,remarks,notes)) if v not in ('',None)}
    if not fields:continue
    checked+=1
    try:
     if not c.execute('INSERT OR IGNORE INTO seen VALUES(?)',(uid,)).rowcount:raise ValueError('Duplicate Line ID.')
     count+=update(c,uid,version,fields,'Excel',bool(expected),allowed)
    except ValueError as ex:
     problems.append(f'Row {number}: {ex}')
     if len(problems)>=10:break
   if problems:raise ValueError('No changes saved. '+'; '.join(problems))
   if not checked:raise ValueError('No annotation values to apply. Blank cells leave values unchanged.')
   if digest(path)!=first:raise ValueError('Workbook changed during processing. No changes saved.')
   if expected:c.commit()
   else:c.rollback()
   return dict(rows=checked,changed=count,sha=first)
  finally:w.close()


def shift(d,n):
 y,m=divmod(d.year*12+d.month-1+n,12)
 if y>9999:return date.max
 return date(y,m+1,min(d.day,monthrange(y,m+1)[1]))


@lru_cache(maxsize=8192)
def age_date(gl,period):
 if gl:
  try:return date.fromisoformat(gl),False
  except ValueError:pass
  m=re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{4})',gl)
  if m:
   try:return date(int(m[3]),int(m[1]),int(m[2])),False
   except ValueError:pass
 try:
  d=date.fromisoformat(period+'-01');return d.replace(day=monthrange(d.year,d.month)[1]),True
 except (ValueError,TypeError):return None,False


def age_labels(detailed=False):
 return ('Up to 1 month','Over 1 to 2 months','Over 2 to 3 months',*BUCKETS[1:]) if detailed else BUCKETS


def bucket(gl,period,today,detailed=False):
 basis,fallback=age_date(gl,period);labels=age_labels(detailed)
 if basis is None:return BUCKETS[5],basis,fallback
 if basis>today:return BUCKETS[4],basis,fallback
 for i,n in enumerate((1,2,3,6,12) if detailed else (3,6,12)):
  if today<=shift(basis,n):return labels[i],basis,fallback
 return BUCKETS[3],basis,fallback


def remarks_month(c,sub):
 f=' AND sub=?' if sub else '';args=(sub,) if sub else ();groups=defaultdict(lambda:[0,e.ZERO,e.ZERO])
 for k,period,text,aed in c.execute("SELECT sub,period,trim(remarks),aed FROM item WHERE state IN ('open','pending')"+f,args):
  a=groups[k,period,text];n=Decimal(aed);a[0]+=1;a[1]+=n;a[2]+=abs(n)
 return [[k,p,t or '(Blank)',*v] for (k,p,t),v in sorted(groups.items())]

REMARKS_HEAD=('Subnominal','Accounting period','Remarks','Open lines','Signed AED','Gross AED')


def clip(sub):return e.normalize_sub(sub) if sub.strip() else ''


def snapshot(c,sub,today,detailed=False,next_status=False):
 args=(sub,) if sub else ();f=' AND sub=?' if sub else ''
 scopes={r[0]:Decimal(r[1]) for r in c.execute('SELECT sub,balance FROM scope WHERE 1=1'+f,args)}
 ageing=defaultdict(lambda:[0,e.ZERO,e.ZERO,0]);out=defaultdict(lambda:[0,e.ZERO,0,0,e.ZERO,e.ZERO])
 for r in c.execute("SELECT sub,state,period,gl_date,aed,next_source FROM item WHERE state IN ('open','pending','offset')"+f,args):
  k,state,p,gl,v,next_source=r;x=out[k]
  if state=='offset':x[2]+=1;continue
  v=Decimal(v);x[0]+=1;x[1]+=v;label,_,fallback=bucket(gl,p,today,detailed);label='Next month' if next_status and next_source else label;a=ageing[k,label];a[0]+=1;a[1]+=v;a[2]+=abs(v);a[3]+=fallback
 for k,v in c.execute("SELECT sub,residual FROM variance_release WHERE mode='no-line'"+f,args):out[k][4]+=Decimal(v)
 for k,v in c.execute('SELECT sub,unrepresented FROM offset_group WHERE NOT EXISTS (SELECT 1 FROM group_reversal WHERE child=offset_group.id)'+f,args):out[k][3]+=1;out[k][5]+=Decimal(v)
 import operations
 waits=operations.waiting(c,sub)
 summary=[];ages=[]
 for k,balance in sorted(scopes.items()):
  n,total,m,ng,monthly,offset=out[k];wait=waits.get(k,e.ZERO);r=e.round2
  summary.append([k,r(balance),n,r(total),m,ng,r(monthly),r(offset),r(wait),r(balance-total-monthly-offset-wait)])
  for label in (('Next month',) if next_status else ())+tuple(age_labels(detailed)):
   if (k,label) in ageing:ages.append([k,label,*ageing[k,label]])
 if summary:summary.append(['Total',*(sum(r[i] for r in summary) for i in range(1,len(SUMMARY_HEAD)))])
 return summary,ages


def summary(home,sub,detailed=False,next_status=False):
 with closing(offsets.connect(home)) as c,c:
  c.execute('BEGIN');today=date.today();s,a=snapshot(c,clip(sub),today,detailed,next_status);m=remarks_month(c,clip(sub))
 return dict(monthly=[[str(v) if isinstance(v,Decimal) else v for v in r] for r in m],day=today.isoformat(),summary=[[str(v) if isinstance(v,Decimal) else v for v in r] for r in s],ageing=[[str(v) if isinstance(v,Decimal) else v for v in r] for r in a])


def document(q):
 q=q.strip()
 if not q or len(q)>150:raise ValueError('Enter the full document number, including any leading zeros (maximum 150 characters).')
 return q


def scan_mode(scope):
 if scope=='360':raise ValueError('360 View is under development.')
 if scope not in ('exception','legacy-both'):raise ValueError('Choose Exception Pool.')
 return " AND i.state IN ('open','pending')" if scope=='exception' else ''


def scan(home,doc,page,size,scope='legacy-both'):
 doc=document(doc);page,size=offsets.paging(page,size)
 with closing(offsets.connect(home)) as c,c:
  c.execute('BEGIN');cond,args,original=tickets.family_filter(c,doc)
  extra=scan_mode(scope);sql=SCAN_SQL.replace('i.doc=?',cond)+extra
  total,=c.execute('SELECT count(*) FROM ('+sql+')',args).fetchone()
  subs=[r[0] for r in c.execute("SELECT DISTINCT i.sub FROM item i WHERE "+cond+" AND i.state IN ('open','pending','offset') "+extra+" ORDER BY i.sub",args)]
  page=min(page,max(0,(total-1)//size));rows=[list(r) for r in c.execute(sql+' ORDER BY i.sub,i.period,i.id LIMIT ? OFFSET ?',(*args,size,page*size))]
 return dict(rows=rows,total=total,page=page,subnominals=subs,original=original)


def color(index):
 from colorsys import hls_to_rgb
 rgb=hls_to_rgb(((index*137.507764)%360)/360,.91,.53)
 return ''.join(f'{round(v*255):02X}' for v in rgb)


def export(home,kind,sub,period,doc,dest,detailed=False,scope='legacy-both',view='all',next_status=False):
 from openpyxl import Workbook
 from openpyxl.cell import WriteOnlyCell
 from openpyxl.styles import Font, PatternFill
 from openpyxl.utils import get_column_letter
 sub=clip(sub);period=e.period_key(period) if period.strip() else '';today=date.today();tmp=None
 w=Workbook(write_only=True)
 def sheet(name,headers,rows,colors=None):
  ws=None
  def start(part):
   ws=w.create_sheet(name if not part else f'{name} {part+1}');ws.freeze_panes='A2'
   for i,h in enumerate(headers,1):ws.column_dimensions[get_column_letter(i)].width=min(39,max(16,len(h)+3))
   cells=[]
   for h in headers:
    cell=WriteOnlyCell(ws,value=h);cell.fill=PatternFill('solid',fgColor='193B55');cell.font=Font(bold=True,color='FFFFFF');cells.append(cell)
   ws.append(cells);return ws
  for i,row in enumerate(rows):
   if i%1048575==0:ws=start(i//1048575)
   cells=[]
   for v in row:
    if isinstance(v,Decimal) and len(v.normalize().as_tuple().digits)>15:v=str(v)
    cell=WriteOnlyCell(ws,value=v)
    if isinstance(v,str):cell.data_type='s'
    if isinstance(v,Decimal):cell.number_format='#,##0.00;[Red](#,##0.00);0.00'
    if colors:cell.fill=colors[row[1]]
    cells.append(cell)
   ws.append(cells)
  if ws is None:start(0)
 with closing(offsets.connect(home)) as c,c:
  c.execute('BEGIN');args=[];f=''
  for col,val in (('sub',sub),('period',period)):
   if val:f+=f' AND {col}=?';args.append(val)
  if kind=='template':
   rows=c.execute("SELECT line_uid,NULL,NULL,NULL,annotation_version FROM item JOIN scope USING(sub) WHERE state IN ('open','pending') AND active=1"+f+' ORDER BY item.id',args)
   # Do not silently put rows on tabs that the import does not read.
   n=c.execute("SELECT count(*) FROM item JOIN scope USING(sub) WHERE state IN ('open','pending') AND active=1"+f,args).fetchone()[0]
   if n>1048575:raise ValueError('Filter by subnominal and period until the template fits one Excel sheet.')
   sheet('Annotations',BULK,rows)
   refs=c.execute("SELECT line_uid,sub,period,doc,inv,aed,comment,remarks,notes FROM item JOIN scope USING(sub) WHERE state IN ('open','pending') AND active=1"+f+' ORDER BY item.id',args)
   sheet('Line Reference',('Line ID','Subnominal','Period','Document','Invoice','Accounted AED','Current Comment','Current Remarks','Current Notes'),((*(tuple(ref)[:5]),Decimal(ref[5]),*(tuple(ref)[6:])) for ref in refs))
   sheet('Instructions',('Field','Instructions'),[('Line ID and Revision','Do not edit. The revision prevents overwriting a newer update.'),('Comment, Remarks, Notes','Blank leaves unchanged. Type [CLEAR] to clear an existing value.'),('Line Reference','Read-only context and current annotations. Only the Annotations sheet is imported.'),('Upload','Preview the workbook and confirm Apply. Any error blocks the whole upload.')])
  elif kind=='report':
   if view not in ('all','summary','ageing','remarks'):raise ValueError('Choose a supported report.')
   s,a=snapshot(c,sub,today,detailed,next_status) if view!='remarks' else ([],[])
   if view in ('all','remarks'):sheet('Monthly by Remarks',REMARKS_HEAD,remarks_month(c,sub))
   if view in ('all','summary'):sheet('Reconciliation Summary',SUMMARY_HEAD,s)
   if view in ('all','ageing'):sheet('Ageing Summary',AGE_HEAD,a)
   only=' AND sub=?' if sub else '';args=(sub,) if sub else ()
   def lines():
    for r in c.execute("SELECT line_uid,sub,period,doc,inv,gl_date,aed,comment,remarks,notes,next_source,next_period FROM item WHERE state IN ('open','pending')"+only,args):
     b,d,fb=bucket(r[5],r[2],today,detailed);yield (*tuple(r)[:6],d.isoformat() if d else None,'Period end' if fb else 'GL date' if d else 'Unavailable','Next month' if next_status and r[10] else b,Decimal(r[6]),*tuple(r)[7:10],'Yes' if r[10] else '',r[11],r[10])
   if view in ('all','ageing'):sheet('Open Items',('Line ID','Subnominal','Period','Document','Invoice','OF GL Date','Age basis date','Date basis','Ageing bucket','Accounted AED','Comment','Remarks','Notes','Next month','Next month coverage','Next month source'),lines())
   sheet('Report Basis',('Field','Value'),[('Ageing date',today.isoformat()),('Scope',sub or 'All subnominals'),('Population','Current local pool snapshot, not a historical as-of reconstruction.'),('Ageing','Single valid OF GL Date; else period-end (flagged). Net and gross values shown separately.')])
  elif kind=='document':
   doc=document(doc);cond,scan_args,original=tickets.family_filter(c,doc);extra=scan_mode(scope)
   subs=[r[0] for r in c.execute("SELECT DISTINCT i.sub FROM item i WHERE "+cond+" AND i.state IN ('open','pending','offset') "+extra+" ORDER BY i.sub",scan_args)]
   colors={k:PatternFill('solid',fgColor=color(i)) for i,k in enumerate(subs)} if len(subs)>1 else None
   def lines():
    for r in c.execute(SCAN_SQL.replace('i.doc=?',cond)+extra+' ORDER BY i.sub,i.period,i.id',scan_args):
     vals=list(r)
     for i in (10,11):
      if vals[i] is not None and vals[i]!='':vals[i]=Decimal(vals[i])
     yield vals
   sheet('Document Scan',SCAN_HEAD,lines(),colors)
   if original:sheet('Ticket Search',('Search reference','Original ticket'),[(doc,original)])
  else:raise ValueError('Unknown export.')
 try:
  with NamedTemporaryFile(dir=Path(dest).parent,suffix='.xlsx',delete=False) as f:tmp=Path(f.name)
  w.save(tmp);os.replace(tmp,dest)
 finally:
  w.close()
  if tmp:tmp.unlink(missing_ok=True)
 return Path(dest).name
