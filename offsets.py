"""Transactional, document-scoped offset and review workflow for the local pool."""
from contextlib import closing
from datetime import date
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from uuid import uuid4
import getpass
from hashlib import sha256
import json
import re

import engine as e
import datastore
import pool
import report_style
import tickets
import wildcard

TAGS={'Sale','Refund'}
OTHER={'others','spreadsheet','receivables','manual','manual invoice'}
SAFE_BRANCH={'slp','ccd','exch docs-it'}
ITEM_KEYS=('id','sub','period','doc','tag','branch','ofdoc','inv','ccy','fc','aed','gl_date','state','filename','line')
ITEM_HEAD=('Item ID','Subnominal','Period','Document','Sale / Refund','Branch','OF DOC','Invoice','Currency','Entered Value','Accounted AED','OF GL Date','State','Source file','Source line')
GROUP_HEAD=('Reconciliation ID','Subnominal','Document','Actual offset date','Treatment','Difference AED','Exchange Impact AED','Unrepresented AED','Tolerance AED','Reason','Local account')


def prepare(c):
 c.executescript('''CREATE TABLE IF NOT EXISTS offset_group(id TEXT PRIMARY KEY, sub TEXT NOT NULL, doc TEXT NOT NULL, day TEXT NOT NULL, mode TEXT NOT NULL, residual TEXT NOT NULL, impact TEXT NOT NULL, unrepresented TEXT NOT NULL, tolerance TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL);
 CREATE INDEX IF NOT EXISTS offset_group_scope ON offset_group(sub,day,id);
 CREATE TABLE IF NOT EXISTS offset_proposal(id TEXT PRIMARY KEY,sub TEXT NOT NULL, doc TEXT NOT NULL, residual TEXT NOT NULL,tolerance TEXT NOT NULL,members TEXT NOT NULL,state TEXT NOT NULL);
 CREATE INDEX IF NOT EXISTS offset_proposal_scope ON offset_proposal(sub,state,id);
 CREATE INDEX IF NOT EXISTS item_reco_scope ON item(sub,state,doc,id);
 CREATE TABLE IF NOT EXISTS offset_batch_member(child TEXT PRIMARY KEY,code TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS offset_batch(id TEXT PRIMARY KEY,sub TEXT,doc TEXT,day TEXT,mode TEXT,residual TEXT,impact TEXT,unrepresented TEXT,tolerance TEXT,reason TEXT,actor TEXT);
 CREATE INDEX IF NOT EXISTS offset_batch_code ON offset_batch_member(code);
 CREATE TABLE IF NOT EXISTS offset_group_number(child TEXT PRIMARY KEY,code TEXT NOT NULL,n INTEGER NOT NULL CHECK(n>0),UNIQUE(code,n));
 CREATE TABLE IF NOT EXISTS proposal_ticket(id TEXT PRIMARY KEY);
 CREATE INDEX IF NOT EXISTS item_reco_group ON item(reco_group);''')


def ensure_group_numbers(c):
 # Backfill prior batches once, in their stored commit order. The assigned number is then immutable.
 if c.execute('SELECT 1 FROM offset_batch_member m WHERE NOT EXISTS (SELECT 1 FROM offset_group_number n WHERE n.child=m.child) LIMIT 1').fetchone():
  with c:
   c.execute('BEGIN IMMEDIATE')
   c.execute("""INSERT INTO offset_group_number SELECT child,code,row_number() OVER (PARTITION BY code ORDER BY rowid)+coalesce((SELECT max(n) FROM offset_group_number WHERE code=m.code),0) FROM offset_batch_member m WHERE NOT EXISTS (SELECT 1 FROM offset_group_number n WHERE n.child=m.child)""")


def group_ref(child):
 # Standalone historical groups have one member group; batch impact rows have none.
 return f"coalesce((SELECT printf('G%03d',n) FROM offset_group_number WHERE child={child}), (SELECT 'G001' FROM offset_group WHERE id={child}), '')"


def connect(home):
 c=pool.db(home)
 try:prepare(c);tickets.prepare(c);ensure_group_numbers(c)
 except Exception:c.close();raise
 return c


def active(c,sub):
 r=c.execute('SELECT active,last FROM scope WHERE sub=?',(sub,)).fetchone()
 if not r or not r['active']:raise ValueError('Select a registered, active subnominal.')
 return r['last']


def category(r):
 tag=(r['tag'] or '').strip().title(); branch=r['branch'].strip().casefold()
 if branch in OTHER or tag.casefold() in OTHER:return 'Other'
 if branch in SAFE_BRANCH and tag in TAGS:return tag
 return ''  # Unknown is not evidence of either a Sale or Refund.


def eligible(rows,tol):
 amounts=[Decimal(r['aed']) for r in rows]
 net=sum(amounts,e.ZERO)
 return net if amounts and min(amounts)<0<max(amounts) and abs(net)<=tol else None


def move(c,sub,doc,rows,net,tol,mode,reason,auto,period,batch=None):
 if mode not in ('exchange','no-line'):raise ValueError('Select an Exchange Impact treatment.')
 ident=('AUTO-' if auto else 'MAN-')+uuid4().hex[:16].upper();day=date.today().isoformat()
 impact=net if mode=='exchange' else e.ZERO; not_represented=net-impact
 c.execute('INSERT INTO offset_group VALUES(?,?,?,?,?,?,?,?,?,?,?)',(ident,sub,doc,day,mode,str(net),str(impact),str(not_represented) if not_represented else '0',str(tol),reason,getpass.getuser()))
 updates=c.executemany("UPDATE item SET state='offset',reco_group=? WHERE id=? AND state='open' AND sub=? AND doc=?",((ident,r['id'],sub,r['doc']) for r in rows))
 if updates.rowcount!=len(rows):raise ValueError('Items changed. Regenerate reconciliation candidates.')
 if batch is not None:
  c.execute('INSERT INTO offset_batch_member VALUES(?,?)',(ident,batch))
  c.execute('INSERT INTO offset_group_number SELECT ?,?,coalesce(max(n),0)+1 FROM offset_group_number WHERE code=?',(ident,batch,batch))
 elif impact:
  pool.insert(c,sub,period,'Exchange Impact','','','','AED',None,impact,'Offset '+ident,'','open',reco_group=ident)
 return ident


BASE36='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def next_code(c):
 # Every caller already holds BEGIN IMMEDIATE; the counter and posting commit together.
 if not c.in_transaction:raise RuntimeError('Reconciliation ID needs a write transaction.')
 changed=c.execute("UPDATE id_registry SET last=last+1 WHERE kind='reco' AND last<?",(36**6-1,))
 if changed.rowcount!=1:raise ValueError('Reconciliation ID registry missing or exhausted.')
 n=c.execute("SELECT last FROM id_registry WHERE kind='reco'").fetchone()[0]
 digits=[]
 for _ in range(6):
  n,d=divmod(n,36);digits.append(BASE36[d])
 return ''.join(reversed(digits))


def post_batch(c,code,sub,period,mode,net,line=True,note='See match details'):
 # line=False: Manual Reco keeps the difference waiting in manual_impact instead of a line now.
 if not code:return
 impact=net if mode=='exchange' else e.ZERO
 n=c.execute('SELECT count(*) FROM offset_batch_member WHERE code=?',(code,)).fetchone()[0]
 c.execute('INSERT INTO offset_batch VALUES(?,?,?,?,?,?,?,?,?,?,?)',(code,sub,f'{n} group(s)',date.today().isoformat(),mode,str(net),str(impact),str(net-impact),'',note,getpass.getuser()))
 if impact and line:
  pool.insert(c,sub,period,'Exchange Impact','','','','AED',None,net,'Offset '+code,'','open',gl_date=date.today().isoformat(),reco_group=code)


def recover_tags(c,home,sub):
 # Old builds did not persist the source tag. Restore only exact, unambiguous provenance.
 periods=list(c.execute("SELECT period,run FROM release WHERE sub=? AND EXISTS (SELECT 1 FROM item WHERE item.sub=release.sub AND item.period=release.period AND tag='' AND state='open' AND branch IN ('SLP','CCD','Exch docs-IT'))",(sub,)))
 if not periods:return
 c.execute('CREATE TEMP TABLE tag_source(period,branch,doc,ofdoc,inv,ccy,aed,filename,line,gl_date,tag)')
 for period,run in periods:
  if not run or not re.fullmatch('[a-f0-9]{32}',run):continue
  path=datastore.run_file(datastore.area(home,'exception-runs')/run,'detail.jsonl')
  if not path.is_file():continue
  def values(f):
   for line in f:
    r=json.loads(line)
    if len(r)>=16 and r[:2]==[sub,period] and r[3] in ('SLP','CCD','Exch docs-IT'):
     yield (period,r[3],r[4],r[5],(r[6] or '').upper(),(r[8] or '').upper(),str(e.round2(r[11])),r[12],str(r[14]),r[15],r[7] or '')
  with datastore.open_text(path,'utf-8') as f:c.executemany('INSERT INTO tag_source VALUES(?,?,?,?,?,?,?,?,?,?,?)',values(f))
 c.execute('CREATE INDEX tag_source_lookup ON tag_source(period,branch,doc,filename,line)')
 c.execute("""UPDATE item AS i SET tag=COALESCE((SELECT CASE WHEN COUNT(DISTINCT t.tag)=1 THEN MIN(t.tag) END FROM tag_source t WHERE t.period=i.period AND t.branch=i.branch AND t.doc=i.doc AND t.ofdoc=i.ofdoc AND t.inv=i.inv AND t.ccy=i.ccy AND t.aed=i.aed AND t.filename=i.filename AND t.line=i.line AND t.gl_date=i.gl_date),'') WHERE i.sub=? AND i.tag='' AND i.state='open' AND i.branch IN ('SLP','CCD','Exch docs-IT')""",(sub,))


def propose(c,sub,doc,rows,net,tol):
 key='P-'+uuid4().hex[:16].upper();members=[]
 for r in rows:
  token=r['row_token'] or uuid4().hex
  if not r['row_token']:c.execute('UPDATE item SET row_token=? WHERE id=?',(token,r['id']))
  members.append((r['id'],token))
 c.execute('INSERT INTO offset_proposal VALUES(?,?,?,?,?,?,?)',(key,sub,doc,str(net),str(tol),json.dumps(members),'pending'))
 return key


PAIR=' + '  # joins the two tickets in the document of a conjunction proposal


def paired(doc):
 return tuple(doc.split(PAIR)) if PAIR in doc else ()


def one_kind(rows):
 # Lines whose type is not known, and a Sale next to a Refund, are never matched.
 kinds={category(r) for r in rows}
 return '' not in kinds and not {'Sale','Refund'}<=kinds


def conjunctions(c,sub,tol):
 # A ticket and the one with the next number share an exception: neither is within the tolerance
 # alone, together they are. Consecutive numbers can also be two travellers, so a pair is only proposed.
 from open_checks import follows,number
 lines={}
 for r in c.execute('SELECT * FROM scan ORDER BY id'):lines.setdefault(r['doc'],[]).append(r)
 by={}
 for doc in lines:
  n=number(doc)
  if n is not None:by.setdefault(n,[]).append(doc)
 count=mixed=0;used=set()
 for n in sorted(by):
  for a in by[n]:
   for b in by.get(n+1,()):
    if a in used or b in used or not follows(a,b):continue
    rows=lines[a]+lines[b];net=eligible(rows,tol)
    if net is None or any(abs(sum((Decimal(r['aed']) for r in lines[x]),e.ZERO))<=tol for x in (a,b)):continue
    if not one_kind(rows):mixed+=1;continue
    propose(c,sub,a+PAIR+b,rows,net,tol);used.update((a,b));count+=1
 return count,mixed


def generate(home,sub,tolerance,mode,basis='document'):
 sub=e.normalize_sub(sub);tol=e.typed_money(tolerance,'tolerance')
 if tol<0 or mode not in ('exchange','no-line'):raise ValueError('Use a nonnegative AED tolerance and select a treatment.')
 out=dict(auto=0,proposed=0,mixed=0,moved=0,unclassified=0,difference=e.ZERO,unrepresented=e.ZERO)
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');period=active(c,sub);recover_tags(c,home,sub)
  c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'",(sub,))
  # Snapshot eligible rows before updates so changing state cannot disturb the scan.
  # Lines in an entry wait for its posting: those that arrived are offset first, the others are left alone.
  import entries,operations
  done=entries.clear_all(c,sub,period,min(tol,operations.maximum(c)))
  c.execute("CREATE TEMP TABLE scan AS SELECT id,sub,doc,tag,branch,aed,row_token FROM item WHERE sub=? AND state='open' AND trim(doc)<>'' AND branch<>'Exchange Impact' AND NOT EXISTS(SELECT 1 FROM item_account a WHERE a.line_uid=item.line_uid AND a.entry<>'')",(sub,))
  if basis not in ('document','original','conjunction'):raise ValueError('Invalid reconciliation basis.')
  if basis=='original':
   c.execute('CREATE TEMP TABLE roots(doc TEXT PRIMARY KEY,root TEXT NOT NULL)')
   c.executemany('INSERT INTO roots VALUES(?,?)',((d,original) for (d,),original in tickets.originals(home,c,c.execute('SELECT DISTINCT doc FROM scan'),0) if original))
   items=c.execute('SELECT scan.*, roots.root AS match_key FROM scan JOIN roots USING(doc) ORDER BY match_key,id')
  elif basis=='conjunction':items=()
  else:items=c.execute('SELECT scan.*,doc AS match_key FROM scan ORDER BY match_key,id')
  batch=''
  for doc,bucket in groupby(items,key=lambda r:r['match_key']):
   parts={k:[] for k in ('Sale','Refund','Other','')}
   for r in bucket:parts[category(r)].append(r)
   out['unclassified']+=len(parts[''])
   for kind in ('Sale','Refund'):
    rows=parts[kind];net=eligible(rows,tol)
    if net is None:continue
    batch=batch or next_code(c)
    move(c,sub,doc,rows,net,tol,mode,('Same original ticket and ' if basis=='original' else 'Same document and ')+kind,True,period,batch)
    out['auto']+=1;out['moved']+=len(rows);out['difference']+=net
    if mode=='no-line':out['unrepresented']+=net
    parts[kind]=[]
   # Do not choose among competing Sale/Refund components or unknown rows.
   if bool(parts['Sale'])==bool(parts['Refund']) or not parts['Other'] or parts['']:continue
   rows=parts['Sale']+parts['Refund']+parts['Other'];net=eligible(rows,tol)
   if net is None:continue
   key=propose(c,sub,doc,rows,net,tol);out['proposed']+=1
   if basis=='original':c.execute('INSERT INTO proposal_ticket VALUES(?)',(key,))
  if basis=='conjunction':out['proposed'],out['mixed']=conjunctions(c,sub,tol)
  post_batch(c,batch,sub,period,mode,out['difference'])
  out['code']=batch;out['entries']=done['entries'];out['entry_docs']=done['docs'];out['entry_codes']=', '.join(done['codes'])
 return {k:str(v) if isinstance(v,Decimal) else v for k,v in out.items()}


def proposal(c,key):
 r=c.execute('SELECT * FROM offset_proposal WHERE id=? AND state=?',(key,'pending')).fetchone()
 if not r:raise ValueError('Proposal is no longer pending. Refresh or regenerate the list.')
 by_ticket=c.execute('SELECT 1 FROM proposal_ticket WHERE id=?',(key,)).fetchone() is not None
 rows=[]
 for ident,token in json.loads(r['members']):
  item=c.execute("SELECT * FROM item WHERE id=? AND row_token=? AND state='open' AND sub=?",(ident,token,r['sub'])).fetchone()
  if not item or (item['doc'] not in paired(r['doc']) if paired(r['doc']) else (tickets.resolve(c,item['doc']) if by_ticket else item['doc'])!=r['doc']):raise ValueError('Proposal items changed. Regenerate the list before approval.')
  rows.append(item)
 return r,rows


def load_links(home,c,where,args):
 # What the reissue register says on the lines of the pending proposals that were matched by their original ticket.
 docs=[r[0] for r in c.execute("SELECT DISTINCT i.doc FROM offset_proposal p JOIN proposal_ticket t ON t.id=p.id JOIN json_each(p.members) m JOIN item i ON i.id=json_extract(m.value,'$[0]') WHERE p.state='pending' AND "+where,args)]
 if docs:tickets.load(home,c,docs)


def pending_snapshot(c, sub):
 digest=sha256();keys=[];total=e.ZERO
 for row in c.execute("SELECT id,doc,members,residual,tolerance FROM offset_proposal WHERE state='pending' AND sub=? ORDER BY id",(sub,)):
  digest.update(json.dumps(tuple(row),separators=(',',':')).encode()+b'\n')
  keys.append(row['id']);total+=Decimal(row['residual'])
 return keys,digest.hexdigest(),total


def preview_all(home,sub,allowed=None):
 sub=e.normalize_sub(sub)
 if allowed is not None and sub not in allowed:raise ValueError('Subnominal is outside your assignments.')
 with closing(connect(home)) as c,c:
  c.execute('BEGIN');active(c,sub);keys,proof,total=pending_snapshot(c,sub)
 if not keys:raise ValueError('No pending proposals for this subnominal.')
 return dict(sub=sub,count=len(keys),proof=proof,difference=str(total))


def approve(home,key,mode,reason,allowed=None,all_sub=None,proof=None):
 if not 1<=len(reason.strip())<=500:raise ValueError('Provide an approval reason (1 to 500 characters).')
 keys=[key] if isinstance(key,str) else key
 if all_sub is None and (not isinstance(keys,list) or not 1<=len(keys)<=100 or len(set(keys))!=len(keys)):raise ValueError('Select 1 to 100 distinct proposals.')
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');batch=next_code(c);sub='';count=0;total=e.ZERO
  if all_sub is not None:
   scope=e.normalize_sub(all_sub)
   if allowed is not None and scope not in allowed:raise ValueError('Subnominal is outside your assignments.')
   active(c,scope);keys,current,_=pending_snapshot(c,scope)
   if not keys or current!=proof:raise ValueError('Pending proposals changed. Select all again; nothing was moved.')
   load_links(home,c,'p.sub=?',(scope,))
  else:load_links(home,c,f"p.id IN ({','.join('?'*len(keys))})",keys)
  for proposal_key in keys:
   r,rows=proposal(c,proposal_key)
   if allowed is not None and r['sub'] not in allowed:raise ValueError('Proposal is outside your assigned subnominals.')
   if sub and sub!=r['sub']:raise ValueError('Select proposals for one subnominal only.')
   sub=r['sub'];period=active(c,sub);tol=Decimal(r['tolerance']);net=eligible(rows,tol)
   types={category(x) for x in rows}
   if (types not in ({'Sale','Other'},{'Refund','Other'}) if not paired(r['doc']) else not one_kind(rows)) or net is None or net!=Decimal(r['residual']):raise ValueError('Proposal no longer qualifies. Regenerate the list.')
   move(c,sub,r['doc'],rows,net,tol,mode,reason.strip(),False,period,batch)
   c.execute("UPDATE offset_proposal SET state='accepted' WHERE id=?",(proposal_key,));count+=len(rows);total+=net
  post_batch(c,batch,sub,period,mode,total)
 return f'{batch}: moved {count} items. Difference AED {total:+.2f}; Exchange Impact AED {(total if mode=="exchange" else e.ZERO):+.2f}.'


def detail(home,key,page,size):
 page,size=paging(page,size)
 with closing(connect(home)) as c,c:
  c.execute('BEGIN');load_links(home,c,'p.id=?',(key,));r,rows=proposal(c,key);start=page*size
  return dict(key=key,sub=r['sub'],doc=r['doc'],difference=r['residual'],tolerance=r['tolerance'],rows=[[x[k] for k in ITEM_KEYS] for x in rows[start:start+size]],total=len(rows),page=page)


def paging(page,size):
 page=max(0,int(page));size=int(size)
 if size not in (10,25,50,100):raise ValueError('Invalid page size.')
 return page,size


def find_document(c,text):
 # temp.doc_found: the groups with a line of this document, also those whose lines were reopened since, and the reconciliation of each.
 items,a=wildcard.pool(text,'i.');groups,b=wildcard.document('g.doc',text)
 c.execute(f"""CREATE TEMP TABLE doc_found AS SELECT coalesce(m.code,x.child) AS code,x.child AS child,x.doc AS doc FROM
  (SELECT i.reco_group AS child,coalesce(nullif(i.doc,''),i.inv) AS doc FROM item i WHERE i.state='offset' AND {items} UNION SELECT g.id,g.doc FROM offset_group g WHERE {groups}) x
  LEFT JOIN offset_batch_member m ON m.child=x.child""",(*a,*b))


def listing(home,kind,sub,page,size,doc=''):
 page,size=paging(page,size);doc=wildcard.clean(doc);sub=e.normalize_sub(sub) if sub.strip() else ''
 sql={'proposals':"SELECT id,sub,doc,residual,tolerance FROM offset_proposal WHERE state='pending'",'offsets':'SELECT * FROM (SELECT * FROM offset_batch UNION ALL SELECT * FROM offset_group WHERE NOT EXISTS (SELECT 1 FROM offset_batch_member m WHERE m.child=offset_group.id)) WHERE 1=1'}[kind]
 if sub:sql+=' AND sub=?'
 args=(sub,) if sub else ()
 doc=doc if kind=='offsets' and doc.strip('%') else ''
 if doc:sql+=' AND id IN (SELECT code FROM temp.doc_found)'
 with closing(connect(home)) as c,c:
  c.execute('BEGIN')
  if doc:find_document(c,doc)
  total=c.execute('SELECT count(*) FROM ('+sql+')',args).fetchone()[0];page=min(page,max(0,(total-1)//size))
  rows=[list(r) for r in c.execute(sql+' ORDER BY '+('day DESC,id' if kind=='offsets' else 'doc,id')+' LIMIT ? OFFSET ?',(*args,size,page*size))]
  if kind=='offsets':  # say what was reopened: a whole reconciliation, some of its groups, or nothing
   for r in rows:
    n,of=c.execute('SELECT count(v.child),count(*) FROM (SELECT child FROM offset_batch_member WHERE code=? UNION SELECT id FROM offset_group WHERE id=?) g LEFT JOIN group_reversal v ON v.child=g.child',(r[0],r[0])).fetchone()
    r.append('' if not n else 'Reopened' if n==of else f'{n} of {of} groups')
   if doc:in_groups(c,rows)
 return dict(total=total,page=page,rows=rows)


def in_groups(c,rows):
 # Show the groups that hold the document searched in place of 'Several', for example 'G002: 2858212345'.
 held={}
 for code,ref,doc in c.execute(f"""SELECT code,{group_ref('x.child')},doc FROM (SELECT f.*,row_number() OVER (PARTITION BY f.code ORDER BY n.n,f.doc) AS place FROM temp.doc_found f
  LEFT JOIN offset_group_number n ON n.child=f.child WHERE f.code IN ({','.join('?'*len(rows))})) x WHERE place<=4 ORDER BY code,place""",[r[0] for r in rows]):
  held.setdefault(code,[]).append(f'{ref}: {doc}' if ref else doc)
 for r in rows:
  found=held.get(r[0],[]);r[2]=', '.join(found[:3])+(', …' if len(found)>3 else '') if found else r[2]


def export_data(home,kind,sub,period,dest,doc='',remark='',account=''):
 import tagging
 doc=wildcard.clean(doc);more,extra=tagging.condition(remark,account)
 if doc and kind=='pool':part,args=wildcard.pool(doc);more+=' AND '+part;extra+=args
 sub=e.normalize_sub(sub) if sub.strip() else '';period=e.period_key(period) if period.strip() else ''
 if kind not in ('pool','offsets'):raise ValueError('Invalid pool export.')
 money={'Exception Pool':(9,10),'Offset Items':(9,10),'Offset Groups':(5,6,7,8),'Offset No-Line Differences':(5,6,7,8),'Reconciliation Batches':(5,6,7,8),'Group Reversals':(5,),'Monthly No-Line Variances':(2,)}
 def with_original(c,rows,next_fields=False):
  for r,original in tickets.originals(home,c,rows):
   if next_fields:yield (*tuple(r)[:-3],original,*tuple(r)[-3:])
   else:yield (*r,original)
 def query(c,sql,clauses,found=None,first=()):
  params=[*first]
  for col,value in clauses:
   if value:sql+=' AND '+col+'=?';params.append(value)
  if found:sql+=' AND '+found[0];params+=found[1]
  return c.execute(sql,params)
 with report_style.Book(dest,'Exception Pool' if kind=='pool' else 'Offset Pool',[('Subnominal',sub or 'All subnominals'),('Period',period or 'All periods'),*([('Document',doc)] if doc else []),*([('Remarks',remark)] if more and remark.strip() else [])]) as b:
  sheet=lambda name,headers,rows:b.sheet(name,headers,rows,money[name])
  with closing(connect(home)) as c,c:
   c.execute('BEGIN')
   if kind=='pool':
    keys=','.join(ITEM_KEYS);given=tagging.labels(c,sub);none=('','')
    sheet('Exception Pool',ITEM_HEAD+('Reconciliation ID','Line ID','Comment','Remarks','Notes','Original Document','Next month','Next month coverage','Next month source','Account','Entry'),((*r,*given.get(r[16],none)) for r in with_original(c,query(c,f"SELECT {keys},reco_group,line_uid,comment,remarks,notes,CASE WHEN next_source<>'' THEN 'Yes' ELSE '' END,next_period,next_source FROM item WHERE state IN ('open','pending'){more}",(('sub',sub),('period',period)),first=extra),True)))
    if more:return Path(dest).name  # the other sheets are about whole subnominals
    sheet('Monthly No-Line Variances',('Subnominal','Period','OF minus generated AED','Reason','Local account'),query(c,"SELECT sub,period,residual,reason,actor FROM variance_release WHERE mode='no-line'",(('sub',sub),('period',period))))
    sheet('Offset No-Line Differences',GROUP_HEAD,query(c,"SELECT * FROM offset_group WHERE mode='no-line' AND unrepresented<>'0' AND NOT EXISTS (SELECT 1 FROM group_reversal WHERE child=offset_group.id)",(('sub',sub),)))
   else:
    if doc:find_document(c,doc)
    code="coalesce((SELECT code FROM offset_batch_member WHERE child=%s),%s)"
    within=lambda child:doc and (code%(child,child)+' IN (SELECT code FROM temp.doc_found)',[])
    sheet('Reconciliation Batches',GROUP_HEAD,query(c,'SELECT * FROM offset_batch WHERE 1=1',(('sub',sub),),within('offset_batch.id')))
    if c.execute('SELECT 1 FROM group_reversal LIMIT 1').fetchone():
     sheet('Group Reversals',('Group ID','Subnominal','Reversed on','Actor','Reason','Reversal AED','Impact Line ID','Reopened lines'),query(c,'SELECT code,sub,day,actor,reason,impact,line_uid,member_count FROM group_reversal WHERE 1=1',(('sub',sub),),within('group_reversal.child')))
    sheet('Offset Groups',GROUP_HEAD+('Common code','Group ID'),query(c,f"SELECT g.*,coalesce(m.code,g.id),{group_ref('g.id')} FROM offset_group g LEFT JOIN offset_batch_member m ON m.child=g.id WHERE 1=1",(('sub',sub),),within('g.id')))
    keys=','.join(ITEM_KEYS)
    sheet('Offset Items',ITEM_HEAD+('Reconciliation ID','Line ID','Comment','Remarks','Notes','Group ID','Original Document'),with_original(c,query(c,f"SELECT {keys},coalesce((SELECT code FROM offset_batch_member WHERE child=item.reco_group),reco_group),line_uid,comment,remarks,notes,{group_ref('item.reco_group')} FROM item WHERE state='offset'",(('sub',sub),),within('item.reco_group'))))
 return Path(dest).name
