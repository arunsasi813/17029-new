"""Local operational reporting and exception annotations."""
from calendar import monthrange
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
import getpass
import json
import re

import accounts
import closed
import common_id
import engine as e
import more_notes
import offsets
import order_codes
import pool
import report_style
import review
import wildcard

META=('comment','remarks','notes')
WRITE=('Comment','Final remarks','Notes',*more_notes.NAMES,'Order code')
WIDE=(42,34,34,34,34,22)  # their columns in the template
TEMPLATE=('Line ID','Revision',common_id.NAME,'Subnominal','Period','Document','Invoice','Accounted AED','Current comment','Current final remarks','Current notes',*WRITE[:3],*(f'Current {n.lower()}' for n in more_notes.NAMES),*WRITE[3:5],'Current order code',WRITE[5])
HOW=((', '.join(WRITE),'Fill in the yellow cells you want to change. An empty cell leaves the text as it is, [CLEAR] removes it. Final remarks takes a text of its list. A new one can be written too: the app then asks, when the file is loaded, whether to add it to the list.'),
 ('Line ID, Revision','Say which line it is. Do not change them: the revision prevents overwriting what somebody else entered meanwhile.'),
 (common_id.NAME,'S, R or O and the document: all Sale, all Refund or all other lines of a document. To write something for all of them, clear the Line ID and the Revision of a row. The text then goes to every open line of the subnominal with this ID, in every month. Or choose, when the file is loaded, that each row is for every line with its Common Line ID; the template can also be downloaded with one row for each.'),
 ('The other columns','Show what the line is and what it holds now. They are not read.'),
 ('A list of your own','In place of the Line ID a Common Line ID, Document, Invoice or OF DOC will do. The text then goes to every open line that has it; a Subnominal and a Period narrow it down.'),
 ('Loading it','Exception Pool > Comments and notes > Many lines. The check shows what would change before anything is saved.'))
BUCKETS=('Up to 3 months','Over 3 to 6 months','Over 6 to 12 months','Over 1 year','Future date','Date unavailable')
AGE_HEAD=('Subnominal','Ageing bucket','Open lines','Open AED','Period fallback lines')
SUMMARY_HEAD=('Subnominal','OF closing AED','Open lines','Open pool AED','Offset lines','Offset groups','Monthly no-line (OF minus pool) AED','Offset no-line (OF minus pool) AED','Manual reco impact waiting (OF minus pool) AED','Unexplained (OF minus pool) AED')


def writable(c,uid):
 if not re.fullmatch(r'(?:[0-9]{10}|L[0-9A-Z]{9}|L-[0-9A-F]{32})',uid):raise ValueError('Invalid Line ID.')
 r=c.execute('SELECT i.*,s.active FROM item i JOIN scope s USING(sub) WHERE line_uid=?',(uid,)).fetchone()
 if not r and not closed.was(c,uid):raise ValueError('Line ID was not found.')
 if not r or not r['active'] or r['state'] not in ('open','pending'):raise ValueError('Line is no longer editable (inactive or not open).')
 return r


def read_line(home,uid):
 with closing(pool.db(home)) as c:
  r=writable(c,uid)
  rules=review.Rules(c)
  return {**{k:r[k] for k in ('line_uid','sub','doc','ccy','aed','annotation_version',*META)},'order':order_codes.of(c,[uid]).get(uid,''),**more_notes.of(c,[uid]).get(uid,more_notes.NONE),'review':rules.text(r['remarks']),'reviews':review.pairs(c,rules)}


def update(c,uid,version,fields,source,apply=True,allowed=None):
 r=writable(c,uid)
 if allowed is not None and r['sub'] not in allowed:raise ValueError('Line is outside your assigned subnominals.')
 if str(r['annotation_version'])!=str(version):raise ValueError('This line changed since it was loaded. Refresh or download a new template.')
 if set(fields)-set(META) or any(not isinstance(v,str) or len(v)>2000 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]',v) for v in fields.values()):raise ValueError('Use plain text, at most 2,000 characters per field.')
 if fields.get('remarks') and fields['remarks']!=r['remarks']:fields={**fields,'remarks':accounts.canonical(c,fields['remarks'])}
 old={k:r[k] for k in META};new={**old,**fields}
 if new==old:return 0
 if not apply:return 1
 c.execute('UPDATE item SET comment=?,remarks=?,notes=?,annotation_version=annotation_version+1 WHERE line_uid=?',(*(new[k] for k in META),uid))
 c.execute('INSERT INTO annotation_audit(line_uid,actor,source,before_json,after_json) VALUES(?,?,?,?,?)',(uid,getpass.getuser(),source,json.dumps(old),json.dumps(new)))
 return 1


def save_line(home,uid,version,fields,allowed=None):
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');order=fields.pop('order',None);more={k:fields.pop(k) for k in more_notes.FIELDS if k in fields};update(c,uid,version,fields,'Individual',allowed=allowed)
  if order is not None:order_codes.put(c,{uid:order},source='Individual')
  if more:more_notes.put(c,{uid:more},source='Individual')
 return 'Line annotations saved.'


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
 import sides
 f=' AND sub=?' if sub else sides.only(c);args=(sub,) if sub else ();net=f"count(*),sum({e.cents('aed')}) FROM item";where="WHERE state IN ('open','pending')"+f
 # The lines that have a remark by the index of them, and all lines of a month from an index alone. The rest have none.
 out={tuple(r[:3]):r[3:] for r in c.execute(f"SELECT sub,period,trim(remarks) t,{net} INDEXED BY item_remark {where} AND trim(remarks)<>'' GROUP BY sub,period,t",args)};named=defaultdict(lambda:[0,0])
 for (k,p,_),(n,v) in out.items():named[k,p][0]+=n;named[k,p][1]+=v
 for k,p,n,v in c.execute(f'SELECT sub,period,{net} {where} GROUP BY sub,period',args):
  if n>named[k,p][0]:out[k,p,'']=[n-named[k,p][0],v-named[k,p][1]]
 return [[k,p,t or '(Blank)',n,e.from_cents(v)] for (k,p,t),(n,v) in sorted(out.items())]

REMARKS_HEAD=('Subnominal','Accounting period','Final remarks','Open lines','AED')


def clip(sub):return e.normalize_sub(sub) if sub.strip() else ''


def snapshot(c,sub,today,detailed=False,next_status=False):
 import sides
 args=(sub,) if sub else ();f=' AND sub=?' if sub else sides.only(c)
 scopes={r[0]:Decimal(r[1]) for r in c.execute('SELECT sub,balance FROM scope WHERE 1=1'+f,args)}
 ageing=defaultdict(lambda:[0,e.ZERO,0]);out=defaultdict(lambda:[0,e.ZERO,0,0,e.ZERO,e.ZERO])
 for k,n in c.execute("SELECT sub,count(*) FROM item WHERE state='offset'"+f+' GROUP BY sub',args):out[k][2]=n
 for k,(n,cases) in closed.by_sub(c,sub).items():out[k][2]+=n;out[k][3]+=cases  # in files; no difference without a line among them
 # One row for each date, not for each line: the database adds the amounts up.
 aed=e.cents('aed')
 for k,p,gl,later,n,net in c.execute(f"SELECT sub,period,gl_date,coalesce(next_source,'')<>'' later,count(*),sum({aed}) FROM item WHERE state IN ('open','pending')"+f+' GROUP BY sub,period,gl_date,later',args):
  x=out[k];net=e.from_cents(net);x[0]+=n;x[1]+=net;label,_,fallback=bucket(gl,p,today,detailed);label='Next month' if next_status and later else label;a=ageing[k,label];a[0]+=n;a[1]+=net;a[2]+=n*fallback
 for k,v in c.execute("SELECT sub,residual FROM variance_release WHERE mode='no-line'"+f,args):out[k][4]+=Decimal(v)
 for k,n,v in c.execute(f"SELECT sub,count(*),sum({e.cents('unrepresented')}) FROM offset_group WHERE NOT EXISTS (SELECT 1 FROM group_reversal WHERE child=offset_group.id)"+f+' GROUP BY sub',args):out[k][3]+=n;out[k][5]+=e.from_cents(v)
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


def _today(c):
 import years
 return years.as_at(c)


def summary(home,sub,detailed=False,next_status=False):
 with closing(offsets.connect(home)) as c,c:
  c.execute('BEGIN');today=_today(c);s,a=snapshot(c,clip(sub),today,detailed,next_status);m=remarks_month(c,clip(sub))
 return dict(monthly=[[str(v) if isinstance(v,Decimal) else v for v in r] for r in m],day=today.isoformat(),summary=[[str(v) if isinstance(v,Decimal) else v for v in r] for r in s],ageing=[[str(v) if isinstance(v,Decimal) else v for v in r] for r in a])


OPEN_HEAD=('Line ID','Subnominal','Period','Document','Invoice','OF GL Date','Age basis date','Date basis','Ageing bucket','Accounted AED','Comment','Final remarks','Notes','Next month','Next month coverage','Next month source','Account','Entry',*more_notes.NAMES)


def open_lines(c,sub,today,detailed=False,next_status=False,more='',order=''):
 """The open lines as OPEN_HEAD lists them. more: further columns of the item table, before the last two; order: an ORDER BY."""
 import sides,tagging
 given=tagging.labels(c,sub);none=('','');only=' AND sub=?' if sub else sides.only(c)
 for r in c.execute(f"SELECT line_uid,sub,period,doc,inv,gl_date,aed,comment,remarks,notes,next_source,next_period{more},{','.join(more_notes.sql('item.line_uid'))} FROM item WHERE state IN ('open','pending')"+only+order,(sub,) if sub else ()):
  b,d,fb=bucket(r[5],r[2],today,detailed);yield (*tuple(r)[:6],d.isoformat() if d else None,'Period end' if fb else 'GL date' if d else 'Unavailable','Next month' if next_status and r[10] else b,Decimal(r[6]),*tuple(r)[7:10],'Yes' if r[10] else '',r[11],r[10],*given.get(r[0],none),*tuple(r)[12:])


def open_cells(c,sub,today,detailed=False,next_status=False):
 """open_lines() for a sheet of any length."""
 import sides,tagging
 given=tagging.labels(c,sub);none=('','')
 @lru_cache(maxsize=65536)
 def aged(gl,period,i):
  b,d,fb=bucket(gl,period,today,detailed);return (d.isoformat() if d else None,'Period end' if fb else 'GL date' if d else 'Unavailable',b)[i]
 c.create_function('aged',3,aged);c.create_function('label_of',2,lambda uid,i:given.get(uid,none)[i])
 later="CASE WHEN next_source<>'' THEN '{}' ELSE {} END"
 return lambda cells:cells.rows(c,('line_uid','sub','period','doc','inv','gl_date','aged(gl_date,period,0)','aged(gl_date,period,1)',later.format('Next month','aged(gl_date,period,2)') if next_status else 'aged(gl_date,period,2)','aed','comment','remarks','notes',
  later.format('Yes',"''"),'next_period','next_source',*(('label_of(line_uid,0)','label_of(line_uid,1)') if given else ("''","''")),*more_notes.sql('item.line_uid')),"FROM item WHERE state IN ('open','pending')"+(' AND sub=?' if sub else sides.only(c))+pool.in_order(sub),(sub,) if sub else ())


def write_report(b,view,s,a,months,lines,detailed,basis,head=OPEN_HEAD):
 """The sheets of the report: s and a from snapshot(), months from remarks_month(), lines from open_lines() or open_cells()."""
 if view in ('all','remarks'):b.sheet('Monthly by Final remarks',REMARKS_HEAD,months)
 if view in ('all','summary'):b.sheet('Reconciliation Summary',SUMMARY_HEAD,s)
 if view in ('all','ageing'):
  if a:
   total=defaultdict(lambda:[0,e.ZERO])
   for r in a:
    for i in range(2):total[r[1]][i]+=r[i+2]
   order=('Next month',*age_labels(detailed));b.sheet('Ageing Totals',('Ageing bucket','Open lines','Open AED'),[[k,*total[k]] for k in order if k in total])
   b.chart('Open AED by age',names=0,values=2)
  b.sheet('Ageing Summary',AGE_HEAD,a)
  b.sheet('Open Items',head,lines,money=[head.index('Accounted AED')])
 b.sheet('Report Basis',('Field','Value'),listed=False,rows=basis)


COMMON=(common_id.NAME,'Subnominal','Lines','Months','Document','Accounted AED','Current comment','Current final remarks','Current notes',*WRITE)


def _write_cells(b,name,headers,write,last,allowed):
 """The yellow columns of a template, and the drop-down of the final remarks. What is typed beside the list is taken: the check says what it does not know."""
 ws=b.book.get_worksheet_by_name(name)
 for i,w in zip(write,WIDE):ws.set_column(i,i,w,b.format(bg_color='#FFFBEA',border=1,border_color='#E7E0C8',num_format='@'))
 i=headers.index('Final remarks');ws.data_validation(1,i,last,i,dict(validate='list',source=f'=Lists!$A$2:$A${len(allowed)+1}',show_error=False))


def _by_common(b,c,where,args,empty,name):
 """The template with one row for each Common Line ID of a subnominal, in the place of one for each line."""
 one=lambda k:f"CASE WHEN min(coalesce({k},''))=max(coalesce({k},'')) THEN max(coalesce({k},'')) ELSE '(several)' END"
 where+=" AND doc<>''";key=common_id.sql()
 n=c.execute(f'SELECT count(*) FROM (SELECT 1 {where} GROUP BY sub,{key})',args).fetchone()[0]
 if not n and not empty:raise ValueError('No open line with a document fits this choice.')
 if n>1048575:raise ValueError('Filter by subnominal and period until the template fits one Excel sheet.')
 rows=((*tuple(r)[:3],r[3] if r[3]==r[4] else f'{r[3]} to {r[4]}',r[5],e.from_cents(r[6]),*tuple(r)[7:],*[None]*len(WRITE)) for r in c.execute(f"SELECT {key} k,sub,count(*),min(period),max(period),min(doc),sum({e.cents('aed')}),{one('comment')},{one('remarks')},{one('notes')} {where} GROUP BY sub,k ORDER BY sub,min(period),k",args))
 write=[COMMON.index(h) for h in WRITE];allowed=[*accounts.choices(c),'[CLEAR]']
 b.sheet('Annotations',COMMON,rows,widths={0:15,2:8,3:20,4:16,5:16,6:28,7:28,8:24,**dict(zip(write,WIDE))},text=write,freeze=1)
 _write_cells(b,'Annotations',COMMON,write,n+1000,allowed)
 b.sheet('How to fill',('Column','What to enter'),(HOW[0],(common_id.NAME,'S, R or O and the document: all Sale, all Refund or all other lines of a document. What you write goes to every open line of the subnominal with this ID, in every month. Do not change it.'),
  ('Current ...','What the lines hold now, "(several)" when they differ. Not read, like the other columns.')),widths={0:30,1:112},listed=False)
 b.sheet('Lists',('Final remarks',),[(x,) for x in allowed],listed=False)
 return name


def export(home,kind,sub,period,dest,detailed=False,view='all',next_status=False,doc='',empty=False,common=False):
 doc=wildcard.clean(doc)
 sub=clip(sub);period=e.period_key(period) if period.strip() else ''
 with closing(offsets.connect(home)) as c:today=_today(c)
 titles=dict(template='Comments, final remarks and notes',report={'summary':'Reconciliation Summary','ageing':'Open-item Ageing','remarks':'Monthly by Final remarks'}.get(view,'Reconciliation & Ageing'))
 if kind not in titles:raise ValueError('Unknown export.')
 facts=[('Subnominal',sub or 'All subnominals'),('Period',period),('Ageing date',today.isoformat() if kind=='report' else '')]
 with report_style.Book(dest,titles[kind],facts,cover=kind!='template') as b, closing(offsets.connect(home)) as c,c:
  c.execute('BEGIN');args=[];f=''
  for col,val in (('sub',sub),('period',period)):
   if val:f+=f' AND {col}=?';args.append(val)
  if kind=='template':
   if doc:more,extra=wildcard.pool(doc);f+=' AND '+more;args+=extra
   if empty:f+=' AND 0'
   f="FROM item JOIN scope USING(sub) WHERE state IN ('open','pending') AND active=1"+f
   if common:return _by_common(b,c,f,args,empty,Path(dest).name)
   n=c.execute('SELECT count(*) '+f,args).fetchone()[0]
   if not n and not empty:raise ValueError('No open line fits this choice.')
   if n>1048575:raise ValueError('Filter by subnominal and period until the template fits one Excel sheet.')
   at={h:i for i,h in enumerate(TEMPLATE)};write=[at[h] for h in WRITE]
   rows=((*tuple(r)[:7],Decimal(r['aed']),*tuple(r)[8:11],None,None,None,r[12],r[13],None,None,r[11],None) for r in c.execute(f'SELECT line_uid,annotation_version,{common_id.sql()},sub,period,doc,inv,aed,comment,remarks,notes,{order_codes.SQL.format("item.line_uid")},{",".join(more_notes.sql("item.line_uid"))} '+f+' ORDER BY item.id',args))
   b.sheet('Annotations',TEMPLATE,rows,widths={0:13,1:9,2:15,5:16,6:16,7:15,8:28,9:28,10:24,14:24,15:24,18:18,**dict(zip(write,WIDE))},text=write,freeze=1)
   allowed=[*accounts.choices(c),'[CLEAR]'];_write_cells(b,'Annotations',TEMPLATE,write,n+1000,allowed)
   b.sheet('How to fill',('Column','What to enter'),HOW,widths={0:30,1:112},listed=False)
   b.sheet('Lists',('Final remarks',),[(x,) for x in allowed],listed=False)
  elif kind=='report':
   if view not in ('all','summary','ageing','remarks'):raise ValueError('Choose a supported report.')
   s,a=snapshot(c,sub,today,detailed,next_status) if view!='remarks' else ([],[])
   write_report(b,view,s,a,remarks_month(c,sub),open_cells(c,sub,today,detailed,next_status),detailed,
    [('Ageing date',today.isoformat()),('Scope',sub or 'All subnominals'),('Population','Current local pool snapshot, not a historical as-of reconstruction. Reports > Save as on a date keeps one.'),('Ageing','Single valid OF GL Date; else period-end (flagged).')])
 return Path(dest).name
