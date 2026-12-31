import hashlib,json,getpass
from datetime import date
from contextlib import closing
from decimal import Decimal
import closed
import engine as e
import gl_dates
import holding
import offsets as o
import pool
import wildcard
from tickets import ticket

def prepare(c):
 c.execute('CREATE TABLE IF NOT EXISTS subnominal_status(sub TEXT PRIMARY KEY,active INTEGER NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS subnominal_audit(sub TEXT,active INTEGER,actor TEXT,reason TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP)')
 # Manual Reco tolerance: the maximum a user may choose, set by an administrator (latest row wins).
 c.execute('CREATE TABLE IF NOT EXISTS manual_tolerance(id INTEGER PRIMARY KEY,maximum TEXT NOT NULL,actor TEXT NOT NULL,reason TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')
 # Differences of manual reconciliations wait here until a user posts them, all or selected,
 # as one Exchange Impact line (state waiting -> posted, or cancelled by a reversal).
 c.execute("CREATE TABLE IF NOT EXISTS manual_impact(code TEXT PRIMARY KEY,sub TEXT NOT NULL,period TEXT NOT NULL,amount TEXT NOT NULL,tolerance TEXT NOT NULL,lines INTEGER NOT NULL,actor TEXT NOT NULL,reason TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP,state TEXT NOT NULL DEFAULT 'waiting',settled_by TEXT NOT NULL DEFAULT '')")
 c.execute('CREATE INDEX IF NOT EXISTS manual_impact_state ON manual_impact(sub,state)')
 c.execute('CREATE TABLE IF NOT EXISTS manual_impact_post(code TEXT PRIMARY KEY,sub TEXT NOT NULL,period TEXT NOT NULL,amount TEXT NOT NULL,count INTEGER NOT NULL,line_uid TEXT NOT NULL,actor TEXT NOT NULL,reason TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')

def enabled(c,sub):
 r=c.execute('SELECT active FROM subnominal_status WHERE sub=? UNION ALL SELECT active FROM scope WHERE sub=? LIMIT 1',(sub,sub)).fetchone()
 return r is None or bool(r[0])

def registry(home):
 import sides
 with closing(pool.db(home)) as c:
  some=sides.mine(c)
  return [list(r) for r in c.execute('SELECT s.sub,coalesce(r.active,s.active),s.last FROM scope s LEFT JOIN subnominal_status r USING(sub) UNION ALL SELECT sub,active,NULL FROM subnominal_status r WHERE NOT EXISTS(SELECT 1 FROM scope s WHERE s.sub=r.sub) ORDER BY 1') if some is None or r[0] in some]

def status(home,sub,active,reason):
 from intake import reason_text
 sub=e.normalize_sub(sub);reason=reason_text(reason)
 if active not in ('0','1'):raise ValueError('Select Active or Inactive.')
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');c.execute('INSERT OR REPLACE INTO subnominal_status VALUES(?,?)',(sub,int(active)));c.execute('UPDATE scope SET active=? WHERE sub=?',(int(active),sub));c.execute('INSERT INTO subnominal_audit(sub,active,actor,reason) VALUES(?,?,?,?)',(sub,int(active),getpass.getuser(),reason))
 return f'{sub} saved as '+('Active' if active=='1' else 'Inactive')

FIELDS=('period','doc','tag','branch','ofdoc','inv','ccy','remarks')
HEAD=('Line ID','Period','Document','Sale / Refund','Branch','OF DOC','Invoice','Currency','Final remarks','Accounted AED','Entered Value')
LIMIT=Decimal('0.01')  # tolerance used when the user leaves it blank
MAXIMUM=Decimal('1.00')  # maximum tolerance until an administrator sets one
IMPACT_HEAD=('Reconciliation ID','Period','Date','Lines','Tolerance AED','Difference AED','Local account','Reason')
POST_HEAD=('Impact ID','Period','Date','Differences (count)','Exchange Impact AED','Line ID','Local account','Reason')


def maximum(c):
 r=c.execute('SELECT maximum FROM manual_tolerance ORDER BY id DESC LIMIT 1').fetchone()
 return Decimal(r[0]) if r else MAXIMUM


def tolerance(c,value,top=None):
 """The tolerance chosen for one manual reconciliation: at most the administrator's maximum, or top where another one counts (limits.py)."""
 top=maximum(c) if top is None else top
 tol=min(LIMIT,top) if value in (None,'') else e.typed_money(value,'tolerance')
 if tol<0:raise ValueError('Enter a tolerance of zero or more.')
 if tol>top:raise ValueError(f'The tolerance can be at most AED {top}, the maximum set by an administrator in the Admin panel under Limits.')
 return tol


def tolerance_info(home):
 with closing(pool.db(home)) as c:
  top=maximum(c)
  history=[list(r) for r in c.execute('SELECT at,maximum,actor,reason FROM manual_tolerance ORDER BY id DESC LIMIT 20')]
 return dict(maximum=str(top),default=str(min(LIMIT,top)),history=history,headers=['Changed','Maximum AED','Local account','Reason'])


def save_maximum(home,value,reason,actor):
 from intake import reason_text
 top=e.typed_money(value,'maximum tolerance');reason=reason_text(reason)
 if top<0:raise ValueError('Enter a maximum of zero or more.')
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');c.execute('INSERT INTO manual_tolerance(maximum,actor,reason) VALUES(?,?,?)',(str(top),actor,reason))
 return f'Manual Reco tolerance can now be up to AED {top}.'

def written(doc,near=False):
 """The ways a ticket is written in the pool; near adds the numbers just before and after it, which may be its conjunction tickets."""
 t=ticket(doc)
 if not t:raise ValueError('Enter a 10- or 13-digit ticket to include its conjunction tickets.')
 n=int(t[-10:]);out=[]
 for k in (n-1,n,n+1) if near else (n,):
  if 0<=k<10**10:
   out.append(f'{k:010d}')
   if len(t)==13:out+=[t[:3]+f'{k:010d}',t[:3]+'-'+f'{k:010d}']
 return out


# What the list of Manual Reco can show beside HEAD, in this order: key -> heading. The page chooses among all of them.
MORE=dict(review='Review comment',comment='Comment',notes='Notes',comment2='Additional comments',notes2='Additional notes',order='Order code',gl='OF GL Date',common='Common Line ID',next='Next month',source='Next month source',
 original='Original ticket',account='Account',entry='Entry',shared='Tag of other subnominals')
KEYS=('uid',*FIELDS,'aed','fc',*MORE)


class Shown:
 """The columns somebody chose for the list, as one text: their keys with | between them."""
 def __contains__(self,text):
  return bool(text) and set(text.split('|'))<=set(KEYS[1:])


def columns(c):
 """{key of the list: its SQL on item i}."""
 import common_id,more_notes,order_codes,report_builder,review,shared_tags
 review.attach(c);extra=more_notes.sql('i.line_uid')
 return {'uid':'i.line_uid',**{k:'i.'+k for k in FIELDS},'aed':'i.aed','fc':'i.fc','review':'review_text(i.remarks)','comment':'i.comment','notes':'i.notes','comment2':extra[0],'notes2':extra[1],'order':order_codes.SQL.format('i.line_uid'),
  'gl':gl_dates.sql('i.'),'common':common_id.sql('i.'),'next':'i.next_period','source':'i.next_source','original':'i.original_ticket','account':report_builder.ITEM_EXTRAS['account'],'entry':report_builder.ITEM_EXTRAS['entry'],'shared':shared_tags.sql(c,'i.') or "''"}


def _filter(field,column,value,near):
 """(SQL, arguments) of the lines whose column holds the text as a part of it. A whole ticket is found however it is written; % and * are those of wildcard.py."""
 if wildcard.used(value):
  if field=='doc' and near:raise ValueError('Conjunction tickets need a whole ticket number. Remove the wildcard, or untick the option.')
  return (wildcard.ticket if field=='doc' else wildcard.match)(column,value)
 if field in ('aed','fc'):value=value.replace(',','')
 if field=='gl':value=gl_dates.sought(value)
 if field=='period':
  try:return column+'=?',[e.period_key(value)]
  except ValueError:pass  # a part of it
 part,args=f"instr(upper(coalesce({column},'')),upper(?))>0",[value]
 if field=='doc' and (near or ticket(value)):
  ways=written(value,near);marks=','.join('?'*len(ways));part=f'({part} OR {column} IN ({marks})';args+=ways
  if len(ticket(value))==10:part+=f' OR length({column})>=13 AND substr({column},-10) IN ({marks})';args+=ways
  part+=')'
 return part,args


# What the list says apart of a line that is not simply open: those the Exception Pool shows are all here, so that nobody has to look for one.
KINDS={'free':'Open lines','entry':'In an entry','locked':'Locked in an issue group','waiting':'Waiting for documents','impact':'Exchange Impact'}
_KIND="CASE WHEN {} THEN 'entry' WHEN {} THEN 'locked' WHEN i.state='pending' THEN 'waiting' WHEN i.branch='Exchange Impact' THEN 'impact' ELSE 'free' END"


def _marks(c,ids,locked=None):
 """[(kind, words, entry)] or None for each of these lines, by their numbers."""
 out={}
 for n,uid,state,branch in c.execute(f"SELECT id,line_uid,state,branch FROM item WHERE id IN ({','.join(map(str,ids)) or 'NULL'})").fetchall():
  ident,kept=holding.of(c,uid)
  if not ident and locked and n in locked:
   import issue_groups
   where=issue_groups.name(locked[n][0]);out[n]=('locked',f'Locked in {where}',where);continue
  out[n]=('entry',f'Kept for {ident}' if kept else f'In entry {ident}',ident) if ident else ('waiting','Waits for its documents','') if state=='pending' else ('impact','Exchange Impact','') if branch=='Exchange Impact' else None
 return [out[n] for n in ids]


# The parts of a split line are found by its Line ID as well, and by that of the line it was split from itself.
_PART=("i.parent IS NOT NULL AND EXISTS(WITH RECURSIVE up(id) AS (SELECT i.parent UNION ALL SELECT p.parent FROM up JOIN main.item p ON p.id=up.id WHERE p.parent IS NOT NULL) "
 "SELECT 1 FROM up JOIN main.item p ON p.id=up.id WHERE {})")


def search(home,q,allowed=None):
 """The lines of a subnominal for Manual Reco: every one the Exception Pool lists. Each field of q that is one of KEYS filters by a part of what
 the column shows. show: only one of KINDS. Lines of an entry are listed, but a selection of all leaves them to its posting unless show asks for them."""
 sub=e.normalize_sub(q.get('sub',''));page,size=o.paging(q.get('page',0),q.get('size',25));where="i.sub=? AND i.state IN ('open','pending')";args=[sub];show=str(q.get('show') or '')
 if show and show not in KINDS:raise ValueError('Choose one of the listed kinds of lines.')
 if allowed is not None and sub not in allowed:raise ValueError('Subnominal is outside your assignments.')
 with closing(o.connect(home)) as c,c:
  c.execute('BEGIN');o.active(c,sub);cols=columns(c);held=holding.sql(c,'i.')
  import issue_work
  inside=issue_work.number(c,q.get('issue'));locks=issue_work.lines(c,('all',),inside);lock=issue_work.sql(c,'i.',('all',),inside)
  if q.get('issue'):  # only the lines of an issue group
   import issue_groups
   where+=' AND i.id IN (SELECT value FROM json_each(?))';args.append(json.dumps(issue_groups.lines_of(c,q['issue'],sub)))
  for field in KEYS:
   value=str(q.get(field,'')).strip()
   if len(value)>500:raise ValueError('Filter too long.')
   if not value:continue
   near=field=='doc' and q.get('conjunction')=='1';found,extra=_filter(field,cols[field],value,near)
   if field=='doc' and not near:  # a line without a document shows its invoice there, and is found by it as in the Exception Pool
    more,also=_filter('inv',cols['inv'],value,False);found=f"({found} OR trim(coalesce(i.doc,''))='' AND {more})";extra=[*extra,*also]
   if field=='uid':more,also=_filter(field,'p.line_uid',value,False);found=f'({found} OR {_PART.format(more)})';extra=[*extra,*also]
   where+=' AND '+found;args+=extra
  kind=_KIND.format(held,lock);counts=dict(c.execute(f'SELECT {kind} AS kind,count(*) FROM item i WHERE {where} GROUP BY 1',args).fetchall())
  if show:where+=f' AND {kind}=?';args.append(show)
  total=counts.get(show,0) if show else sum(counts.values());newest=c.execute('SELECT coalesce(max(id),0) FROM item WHERE sub=?',(sub,)).fetchone()[0]
  page=min(page,max(0,(total-1)//size))
  if q.get('selection')=='all-filtered':
   # Only what the selection needs of each line: with many thousands the rest would take long to hand over.
   if show!='entry' and counts.get('entry'):where+=f' AND NOT {held}'
   if show!='locked' and counts.get('locked'):where+=f' AND NOT {lock}'
   rows=c.execute('SELECT i.line_uid,i.aed FROM item i WHERE '+where+' ORDER BY i.id',args).fetchall()
   return dict(ids=[r[0] for r in rows],aed=[r[1] for r in rows],total=total,left=total-len(rows))
  ids=[r[0] for r in c.execute('SELECT i.id FROM item i WHERE '+where+' ORDER BY i.id LIMIT ? OFFSET ?',(*args,size,page*size))]
  rows=[list(r) for r in c.execute(f"SELECT {','.join(cols[k] for k in KEYS)} FROM item i WHERE i.id IN ({','.join(map(str,ids)) or 'NULL'}) ORDER BY i.id")];marks=_marks(c,ids,locks)
 return dict(rows=rows,marks=marks,keys=KEYS,headers=(*HEAD,*MORE.values()),total=total,page=page,limit=str(LIMIT),kinds=[[k,name,counts[k]] for k,name in KINDS.items() if counts.get(k)],every=sum(counts.values()),newest=newest)

def check(home,sub,ids,allowed=None,token=None,reason='',tol=None,issue=0):
 sub=e.normalize_sub(sub)
 if allowed is not None and sub not in allowed:raise ValueError('Subnominal is outside your assignments.')
 if not isinstance(ids,list) or len(ids)<2 or not all(isinstance(x,str) and 1<=len(x)<=100 for x in ids) or len(set(ids))!=len(ids):raise ValueError('Select at least two distinct lines.')
 with closing(o.connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE' if token is not None else 'BEGIN');period=o.active(c,sub)
  import sides
  sides.refuse(c,sub,'reco')
  rows=list(c.execute("SELECT * FROM item WHERE sub=? AND state IN ('open','pending') AND line_uid IN (SELECT value FROM json_each(?)) ORDER BY id",(sub,json.dumps(ids))))
  if len(rows)!=len(ids):raise ValueError('Some selected lines are no longer open. Refresh your selection.')
  import issue_work
  issue_work.refuse(c,rows,issue_work.number(c,issue))  # issue: the group the selection is made in
  import limits
  amounts=[Decimal(r['aed']) for r in rows];net=sum(amounts,e.ZERO);most=limits.most(c,'manual',len(rows));case=None
  if min(amounts)<0<max(amounts) and abs(net)>most:
   case=limits.approved(c,'manual',sub,limits.mark(rows))
   # Above the limit: nothing is offset. The page then offers to ask an administrator for this case.
   if case is None and token is None:return dict(over=True,net=str(net),count=len(rows),maximum=str(most))
   if case is None:raise ValueError(f'The difference of AED {net:,.2f} is above the limit of AED {most:,.2f} for {len(rows):,} lines. An administrator can allow this case.')
  tol=abs(net) if case is not None else tolerance(c,tol,most);net=o.eligible(rows,tol)
  if net is None:raise ValueError(f'Select both positive and negative lines whose net difference is at most AED {tol}.')
  proof=hashlib.sha256(json.dumps([[(r['line_uid'],r['row_token'],r['aed'],r['annotation_version']) for r in rows],str(tol)]).encode()).hexdigest()
  # Lines waiting for the posting of an entry may be matched by hand: they then count as cleared there.
  held=sorted({x for u in ids if (x:=holding.of(c,u)[0])})
  if token is None:return dict(proof=proof,net=str(net),count=len(rows),limit=str(tol),maximum=str(max(most,tol)),case=case['id'] if case is not None else None,entries=held,waiting=sum(r['state']=='pending' for r in rows))
  if token!=proof:raise ValueError('Selection or tolerance changed. Preview again.')
  from intake import reason_text
  reason=reason_text(reason)
  o.take_up(c,rows);code=o.next_code(c);o.move(c,sub,'Manual selection',rows,net,tol,'exchange',reason,False,period,code)
  # No line per reconciliation: the difference waits to be posted with others as one line.
  o.post_batch(c,code,sub,period,'exchange',net,line=False,note='Exchange Impact waits in the manual reco impact pool' if net else 'See match details')
  limits.used(c,case,code)
  if net:c.execute('INSERT INTO manual_impact(code,sub,period,amount,tolerance,lines,actor,reason) VALUES(?,?,?,?,?,?,?,?)',(code,sub,period,str(net),str(tol),len(rows),getpass.getuser(),reason))
  closed.sweep(c,home)
  return dict(code=code,net=str(net),count=len(rows),waiting=bool(net))


def waiting(c,sub=''):
 """Total of manual reco differences not yet posted (for one subnominal, or by subnominal)."""
 import sides
 q="SELECT sub,amount FROM manual_impact WHERE state='waiting'"+(' AND sub=?' if sub else sides.only(c))
 out={}
 for k,v in c.execute(q,(sub,) if sub else ()):out[k]=out.get(k,e.ZERO)+Decimal(v)
 return out


def impacts(home,sub):
 sub=e.normalize_sub(sub)
 with closing(o.connect(home)) as c:
  rows=[[r['code'],r['period'],r['at'][:10],r['lines'],r['tolerance'],r['amount'],r['actor'],r['reason']] for r in c.execute("SELECT * FROM manual_impact WHERE sub=? AND state='waiting' ORDER BY rowid",(sub,))]
  posted=[list(r) for r in c.execute('SELECT code,period,substr(at,1,10),count,amount,line_uid,actor,reason FROM manual_impact_post WHERE sub=? ORDER BY rowid DESC LIMIT 20',(sub,))]
 total=sum((Decimal(r[5]) for r in rows),e.ZERO)
 return dict(sub=sub,rows=rows,total=str(total),headers=IMPACT_HEAD,posted=posted,post_headers=POST_HEAD)


def post_impacts(home,sub,codes,reason,allowed=None):
 """Post waiting differences (all when codes is None) as one Exchange Impact line."""
 from intake import reason_text
 sub=e.normalize_sub(sub);reason=reason_text(reason)
 if allowed is not None and sub not in allowed:raise ValueError('Subnominal is outside your assignments.')
 if codes is not None and (not isinstance(codes,list) or not 1<=len(codes)<=5000 or len(set(codes))!=len(codes) or not all(isinstance(x,str) and 1<=len(x)<=40 for x in codes)):
  raise ValueError('Select 1 to 5,000 waiting differences.')
 with closing(o.connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');return settle(c,sub,codes,reason)


def settle(c,sub,codes,reason):
 """post_impacts() within the caller's transaction."""
 period=o.active(c,sub)
 rows=list(c.execute("SELECT * FROM manual_impact WHERE sub=? AND state='waiting' ORDER BY rowid",(sub,)))
 if codes is not None:
  wanted=set(codes);rows=[r for r in rows if r['code'] in wanted]
  if len(rows)!=len(wanted):raise ValueError('Some selected differences were already posted or reversed. Refresh the list.')
 if not rows:raise ValueError('No manual reco differences are waiting for this subnominal.')
 total=sum((Decimal(r['amount']) for r in rows),e.ZERO);code=o.next_code(c);uid=''
 if total:
  # As of the reconciliation the difference comes from, of several the last one.
  day=c.execute('SELECT max(day) FROM offset_batch WHERE id IN (SELECT value FROM json_each(?))',(json.dumps([r['code'] for r in rows]),)).fetchone()[0] or date.today().isoformat()
  i=pool.insert(c,sub,period,'Exchange Impact','','','','AED',None,total,'Manual impact '+code,'','open',reason,gl_date=day,reco_group=code)
  uid=c.execute('SELECT line_uid FROM item WHERE id=?',(i,)).fetchone()[0]
 c.execute('INSERT INTO manual_impact_post(code,sub,period,amount,count,line_uid,actor,reason) VALUES(?,?,?,?,?,?,?,?)',(code,sub,period,str(total),len(rows),uid,getpass.getuser(),reason))
 c.executemany("UPDATE manual_impact SET state='posted',settled_by=? WHERE code=? AND state='waiting'",((code,r['code']) for r in rows))
 c.executemany('UPDATE offset_batch SET reason=? WHERE id=?',((f'Exchange Impact posted in {code}',r['code']) for r in rows))
 return dict(code=code,count=len(rows),amount=str(total),line=uid)
