"""Versioned opening amendments and audited group reversal."""
from contextlib import closing
from datetime import date
from decimal import Decimal
import hashlib
import json
import re

import engine as e
import offsets
import pool
import opening_workbook as ow
import workspace


def prepare(c):
 c.execute("CREATE TABLE IF NOT EXISTS group_reversal(child TEXT PRIMARY KEY,code TEXT,sub TEXT,day TEXT,actor TEXT,reason TEXT,impact TEXT,line_uid TEXT,member_count INTEGER)")
 c.execute("CREATE TABLE IF NOT EXISTS group_reversal_item(child TEXT NOT NULL REFERENCES group_reversal(child),line_uid TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(child,line_uid))")
 c.execute('CREATE INDEX IF NOT EXISTS opening_lookup ON item(sub,period,parent,state)')


def info(c,sub,tokens=False):
 s=c.execute('SELECT * FROM scope WHERE sub=?',(sub,)).fetchone()
 if not s:raise ValueError('No opening registered for this subnominal.')
 h=c.execute("SELECT * FROM opening_history WHERE sub=? AND action IN ('register','replace-result','amend') ORDER BY id DESC LIMIT 1",(sub,)).fetchone()
 released=c.execute('SELECT count(*) FROM release WHERE sub=?',(sub,)).fetchone()[0]
 if h and not (released==0 and h['action']=='register'):period,control=h['period'],h['balance']
 elif not released:period,control=s['last'],s['balance']
 else:raise ValueError('Opening provenance is unavailable for this legacy release. Do not assume the latest closing is the opening.')
 roots=[];locked=0;protected=Decimal(0);actual=Decimal(0);digest=hashlib.sha256(str((sub,period,control,h['id'] if h else None,released,s['active'])).encode())
 where=" FROM item WHERE sub=? AND period=? AND parent IS NULL AND state<>'opening-retired' AND branch<>'Exchange Impact' AND coalesce(reco_group,'') NOT LIKE 'REV-%'"
 if not tokens:  # the list of openings needs the totals only
  free="state IN ('open','pending') AND NOT coalesce(split,0)";aed=e.cents('aed')
  total,locked,held=c.execute(f'SELECT sum({aed}),sum(NOT ({free})),sum(CASE WHEN {free} THEN 0 ELSE {aed} END)'+where,(sub,period)).fetchone()
  actual,locked,protected=e.from_cents(total),locked or 0,e.from_cents(held)
 for r in c.execute('SELECT *'+where+' ORDER BY id',(sub,period)) if tokens else ():
  can=r['state'] in ('open','pending') and not r['split'];actual+=Decimal(r['aed'])
  digest.update(json.dumps(dict(r),sort_keys=True).encode())
  if not can:locked+=1;protected+=Decimal(r['aed'])
  else:roots.append(r)
 stats=c.execute("SELECT count(*),count(DISTINCT nullif(reco_group,'')) FROM item WHERE sub=? AND period=? AND state='offset' AND branch<>'Exchange Impact'",(sub,period)).fetchone()
 count=c.execute("SELECT count(*) FROM item WHERE sub=? AND period=? AND parent IS NULL AND state<>'opening-retired' AND branch<>'Exchange Impact'",(sub,period)).fetchone()[0]
 return dict(sub=sub,period=period,closing=control,rows=count,editable=count-locked,protected=locked,protected_aed=str(protected),cleared=stats[0],cleared_cases=stats[1],difference=str(actual-Decimal(control)),released=released,active=bool(s['active']),revision=digest.hexdigest() if tokens else ''),roots


def dashboard(home):
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN');result=[]
  for (sub,) in c.execute('SELECT sub FROM scope ORDER BY sub'):
   try:r,_=info(c,sub);result.append(r)
   except ValueError as ex:result.append(dict(sub=sub,error=str(ex)))
  return result


def template(home,sub,path):
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN');r,editable=info(c,e.normalize_sub(sub),True)
  if not r['active']:raise ValueError('Inactive subnominal is read-only.')
  if len(editable)>1048575:raise ValueError('Editable opening exceeds one workbook.')
  keys=('doc','inv','ofdoc','ccy','fc','aed','branch','gl_date','tag','comment','remarks','notes','line_uid')
  return ow.save(path,r,([x[k] for k in keys] for x in editable))


def amend(home,path,actor,apply=False,reason='',expected=None):
 digest=ow.digest(path)
 if apply and digest!=expected:raise ValueError('Workbook changed. Preview the file again.')
 with closing(offsets.connect(home)) as c,c,ow.read(path) as (q,rows):
  c.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
  if apply:workspace.authorize(workspace.permissions(home,actor),'opening-amend',{})
  r,editable=info(c,q['sub'],True)
  if not r['active'] or q.get('revision')!=r['revision'] or q['period']!=r['period']:raise ValueError('Opening changed, or its cutover was changed. Download a fresh amendment workbook.')
  old={row['line_uid']:row for row in editable};seen=set();total=Decimal(r['protected_aed']);loaded=[]
  for n,row in rows:
   uid=row[12];vals=pool.opening_row(n,row);total+=vals[5];note=pool.opening_annotations(n,row)
   if vals[6].casefold()=='exchange impact':raise ValueError(f'Row {n}: Exchange Impact is reserved for the app.')
   if uid and (uid not in old or uid in seen):raise ValueError(f'Row {n}: the Line ID is repeated or is not editable.')
   if uid:seen.add(uid)
   loaded.append((n,uid,vals,note))
  control=Decimal(q['closing']);prior=Decimal(r['closing'])
  if r['released'] and control!=prior:raise ValueError('A monthly release depends on the opening control. The breakup may change, but the opening control must stay unchanged.')
  dropped=old.keys()-seen
  result=dict(sub=r['sub'],closing=str(control),protected=r['protected'],protected_aed=r['protected_aed'],updated=len(seen),added=len(loaded)-len(seen),retired=len(dropped),difference=str(total-control),sha=digest)
  if ow.digest(path)!=digest:raise ValueError('Workbook changed during validation.')
  if not apply:return result
  if not 1<=len(reason.strip())<=500 or total!=control:raise ValueError('Enter a reason and tie the revised opening exactly, including protected lines.')
  event=c.execute("INSERT INTO opening_history(sub,action,period,balance,reason,actor) VALUES (?,'amend',?,?,?,?)",(r['sub'],r['period'],str(control),reason.strip(),actor)).lastrowid
  pool.keep_lines(c,event,editable)
  for uid in dropped:c.execute("UPDATE item SET state='opening-retired',reason='Retired by opening amendment' WHERE id=?",(old[uid]['id'],))
  for n,uid,(doc,inv,ofdoc,ccy,fc,av,branch,gl,pending,tag),note in loaded:
   state='pending' if pending else 'open';why='Awaiting breakup' if pending else ''
   if uid:
    ident=old[uid]['id'];c.execute("UPDATE item SET doc=?,inv=?,ofdoc=?,ccy=?,fc=?,aed=?,branch=?,gl_date=?,state=?,tag=?,reason=?,original_ticket='',next_source='',next_period='',annotation_version=annotation_version+1 WHERE id=?",(doc,inv,ofdoc,ccy.upper(),None if fc is None else str(fc),str(av),branch,gl,state,tag,why,ident))
   else:ident=pool.insert(c,r['sub'],r['period'],branch,doc,ofdoc,inv,ccy,fc,av,path.name,n,state,why,gl_date=gl,tag=tag)
   c.execute('UPDATE item SET comment=?,remarks=?,notes=? WHERE id=?',(*note,ident))
  if not r['released']:c.execute('UPDATE scope SET balance=? WHERE sub=?',(str(control),r['sub']))
  c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'",(r['sub'],))
 return result


def reversal(home,key,actor,apply=False,reason='',proof=''):
 m=re.fullmatch(r'([A-Z0-9-]{6,30})/G([0-9]{3,9})',key.strip().upper())
 if not m:raise ValueError('Enter the full reconciliation and group, e.g. 000001/G002.')
 code,num=m[1],int(m[2])
 with closing(offsets.connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
  g=c.execute('SELECT g.* FROM offset_group_number n JOIN offset_group g ON g.id=n.child WHERE n.code=? AND n.n=?',(code,num)).fetchone()
  if g is None and num==1:g=c.execute('SELECT * FROM offset_group WHERE id=? AND NOT EXISTS (SELECT 1 FROM offset_batch_member WHERE child=?)',(code,code)).fetchone()
  if g is None:raise ValueError('Reconciliation group not found.')
  child,sub=g['id'],g['sub'];r,_=info(c,sub)
  if not r['active']:raise ValueError('Inactive subnominal is read-only.')
  if c.execute('SELECT 1 FROM group_reversal WHERE child=?',(child,)).fetchone():raise ValueError('This group has already been reversed.')
  members=list(c.execute("SELECT * FROM item WHERE reco_group=? AND sub=? AND state='offset' ORDER BY id",(child,sub)))
  if len(members)<2 or not any(x['period']==r['period'] and x['branch']!='Exchange Impact' for x in members):raise ValueError('This is not a committed group with opening lines.')
  if any(x['branch']=='Exchange Impact' for x in members):raise ValueError('A dependent exchange line needs separate review before reversing this group.')
  if sum((Decimal(x['aed']) for x in members),e.ZERO)!=Decimal(g['residual']):raise ValueError('Group no longer ties to the original reconciliation.')
  original_code=code if code!=child else child
  active_impact=list(c.execute("SELECT * FROM item WHERE (reco_group=? OR filename=?) AND branch='Exchange Impact' AND sub=?",(original_code,'Offset '+original_code,sub)))
  if any(x['state']!='open' for x in active_impact):raise ValueError('The original Exchange Impact is no longer open.')
  impact=-Decimal(g['impact']);link=f'{code}/G{num:03}'
  # A manual reconciliation whose difference still waits to be posted: cancel it instead of
  # posting a reversing line (once posted in a combined line, a reversing line is needed).
  waiting=c.execute("SELECT amount FROM manual_impact WHERE code=? AND sub=? AND state='waiting'",(original_code,sub)).fetchone()
  if waiting:impact=e.ZERO
  token=hashlib.sha256(json.dumps([dict(g),[dict(x) for x in members],[dict(x) for x in active_impact]],sort_keys=True).encode()).hexdigest()
  result=dict(group=link,sub=sub,lines=len(members),impact=str(impact),waiting_cancelled=waiting[0] if waiting else '',proof=token,headers=['Line ID','Accounting period','Document','Accounted AED'],rows=[[x['line_uid'],x['period'],x['doc'],x['aed']] for x in members[:100]])
  if not apply:return result
  workspace.authorize(workspace.permissions(home,actor),'opening-reverse',{})
  if token!=proof or not 1<=len(reason.strip())<=500:raise ValueError('Preview again and enter a reason (1 to 500 characters).')
  new_uid='';day=date.today().isoformat()
  if impact:
   i=pool.insert(c,sub,day[:7],'Exchange Impact','','','','AED',None,impact,'Reversal '+link,'','open',reason.strip(),gl_date=day,reco_group='REV-'+child)
   new_uid=c.execute('SELECT line_uid FROM item WHERE id=?',(i,)).fetchone()[0]
  if waiting:c.execute("UPDATE manual_impact SET state='cancelled',settled_by=? WHERE code=? AND state='waiting'",('Reversal '+link,original_code))
  c.execute('INSERT INTO group_reversal VALUES (?,?,?,?,?,?,?,?,?)',(child,link,sub,day,actor,reason.strip(),str(impact),new_uid,len(members)))
  c.executemany('INSERT INTO group_reversal_item VALUES (?,?,?)',((child,x['line_uid'],json.dumps(dict(x))) for x in members))
  c.execute("UPDATE item SET state='open',reco_group='',next_source='',next_period='' WHERE reco_group=? AND sub=? AND state='offset'",(child,sub))
  c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'",(sub,))
 return result
