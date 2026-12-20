import hashlib,json,getpass
from contextlib import closing
from decimal import Decimal
from uuid import uuid4
import engine as e
import offsets as o
import pool

def prepare(c):
 c.execute('CREATE TABLE IF NOT EXISTS subnominal_status(sub TEXT PRIMARY KEY,active INTEGER NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS subnominal_audit(sub TEXT,active INTEGER,actor TEXT,reason TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP)')

def enabled(c,sub):
 r=c.execute('SELECT active FROM subnominal_status WHERE sub=? UNION ALL SELECT active FROM scope WHERE sub=? LIMIT 1',(sub,sub)).fetchone()
 return r is None or bool(r[0])

def registry(home):
 with closing(pool.db(home)) as c:
  return [list(r) for r in c.execute('SELECT s.sub,coalesce(r.active,s.active),s.last FROM scope s LEFT JOIN subnominal_status r USING(sub) UNION ALL SELECT sub,active,NULL FROM subnominal_status r WHERE NOT EXISTS(SELECT 1 FROM scope s WHERE s.sub=r.sub) ORDER BY 1')]

def status(home,sub,active,reason):
 from intake import reason_text
 sub=e.normalize_sub(sub);reason=reason_text(reason)
 if active not in ('0','1'):raise ValueError('Select Active or Inactive.')
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');c.execute('INSERT OR REPLACE INTO subnominal_status VALUES(?,?)',(sub,int(active)));c.execute('UPDATE scope SET active=? WHERE sub=?',(int(active),sub));c.execute('INSERT INTO subnominal_audit(sub,active,actor,reason) VALUES(?,?,?,?)',(sub,int(active),getpass.getuser(),reason))
 return f'{sub} saved as '+('Active' if active=='1' else 'Inactive')

FIELDS=('period','doc','tag','branch','ofdoc','inv','ccy','remarks')
HEAD=('Line ID','Period','Document','Sale / Refund','Branch','OF DOC','Invoice','Currency','Remarks','Accounted AED')
LIMIT=Decimal('0.01')

def search(home,q,allowed=None):
 sub=e.normalize_sub(q.get('sub',''));page,size=o.paging(q.get('page',0),q.get('size',25));where="sub=? AND state='open' AND branch<>'Exchange Impact'";args=[sub]
 if allowed is not None and sub not in allowed:raise ValueError('Subnominal is outside your assignments.')
 for field in FIELDS:
  value=str(q.get(field,'')).strip()
  if len(value)>500:raise ValueError('Filter too long.')
  if value:where+=' AND '+field+'=? COLLATE NOCASE';args.append(e.period_key(value) if field=='period' else value)
 with closing(o.connect(home)) as c,c:
  c.execute('BEGIN');o.active(c,sub)
  total=c.execute('SELECT count(*) FROM item WHERE '+where,args).fetchone()[0]
  page=min(page,max(0,(total-1)//size))
  select='SELECT line_uid,'+','.join(FIELDS)+',aed FROM item WHERE '+where+' ORDER BY id'
  if q.get('selection')=='all-filtered':
   if total>500:raise ValueError(f'{total:,} lines match. Narrow the filters to 500 or fewer; nothing was selected.')
   return dict(rows=[list(r) for r in c.execute(select,args)],total=total)
  rows=[list(r) for r in c.execute(select+' LIMIT ? OFFSET ?',(*args,size,page*size))]
 return dict(rows=rows,headers=HEAD,total=total,page=page,limit=str(LIMIT))

def check(home,sub,ids,allowed=None,token=None,reason=''):
 sub=e.normalize_sub(sub)
 if allowed is not None and sub not in allowed:raise ValueError('Subnominal is outside your assignments.')
 if not isinstance(ids,list) or not 2<=len(ids)<=500 or not all(isinstance(x,str) and 1<=len(x)<=100 for x in ids) or len(set(ids))!=len(ids):raise ValueError('Select 2 to 500 distinct lines.')
 with closing(o.connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE' if token is not None else 'BEGIN');period=o.active(c,sub)
  rows=list(c.execute("SELECT * FROM item WHERE sub=? AND state='open' AND branch<>'Exchange Impact' AND line_uid IN ("+','.join('?' for _ in ids)+') ORDER BY id',(sub,*ids)))
  if len(rows)!=len(ids):raise ValueError('Some selected lines are no longer open and eligible. Refresh your selection.')
  net=o.eligible(rows,LIMIT)
  if net is None:raise ValueError('Select both positive and negative lines with absolute difference no more than AED 0.01.')
  proof=hashlib.sha256(json.dumps([(r['line_uid'],r['row_token'],r['aed'],r['annotation_version']) for r in rows]).encode()).hexdigest()
  if token is None:return dict(proof=proof,net=str(net),count=len(rows),limit=str(LIMIT))
  if token!=proof:raise ValueError('Selection changed. Preview again.')
  from intake import reason_text
  code=o.next_code(c);o.move(c,sub,'Manual selection',rows,net,LIMIT,'exchange',reason_text(reason),False,period,code);o.post_batch(c,code,sub,period,'exchange',net)
  return dict(code=code,net=str(net),count=len(rows))
