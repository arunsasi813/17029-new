"""Versioned opening amendments. Reopening of offset groups is in reopen.py; its tables are made here."""
from contextlib import closing
from decimal import Decimal
import hashlib
import json

import closed
import engine as e
import gl_dates
import holding
import offsets
import pool
import sides
import opening_workbook as ow
import originals
import workspace


CARRIED='The opening of this year is the closing of the year before. It changes only when that year is closed again.'

def prepare(c):
 c.execute("CREATE TABLE IF NOT EXISTS group_reversal(child TEXT PRIMARY KEY,code TEXT,sub TEXT,day TEXT,actor TEXT,reason TEXT,impact TEXT,line_uid TEXT,member_count INTEGER)")
 c.execute("CREATE TABLE IF NOT EXISTS group_reversal_item(child TEXT NOT NULL REFERENCES group_reversal(child),line_uid TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(child,line_uid))")
 c.execute('CREATE INDEX IF NOT EXISTS group_reversal_line ON group_reversal_item(line_uid)')
 c.execute('DROP INDEX IF EXISTS opening_lookup')  # of earlier versions: item_reco_scope finds the lines of a subnominal as well


def info(c,sub,tokens=False):
 s=c.execute('SELECT * FROM scope WHERE sub=?',(sub,)).fetchone()
 if not s:raise ValueError('No opening registered for this subnominal.')
 h=c.execute("SELECT * FROM opening_history WHERE sub=? AND action IN ('register','replace-result','amend','carried') ORDER BY id DESC LIMIT 1",(sub,)).fetchone()
 over=bool(h and h['action']=='carried')  # from the closing of the year before: its lines kept their months
 released=c.execute('SELECT count(*) FROM release WHERE sub=?',(sub,)).fetchone()[0]
 if h and not (released==0 and h['action']=='register'):period,control=h['period'],h['balance']
 elif not released:period,control=s['last'],s['balance']
 else:raise ValueError('Opening provenance is unavailable for this legacy release. Do not assume the latest closing is the opening.')
 roots=[];locked=0;protected=Decimal(0);actual=Decimal(0);digest=hashlib.sha256(str((sub,period,control,h['id'] if h else None,released,s['active'])).encode())
 at='period<=?' if over else 'period=?';where=f" FROM item WHERE sub=? AND {at} AND parent IS NULL AND state<>'opening-retired' AND branch<>'Exchange Impact' AND coalesce(reco_group,'') NOT LIKE 'REV-%'"
 files,cases,fils=closed.month(c,sub,period,over);aed=e.cents('aed')  # closed lines in files: each is offset, and none is a part of another
 if not tokens:  # the list of openings needs the totals only
  free=f"state IN ('open','pending') AND NOT coalesce(split,0) AND NOT {holding.busy(c)}"
  total,locked,held=c.execute(f'SELECT sum({aed}),sum(NOT ({free})),sum(CASE WHEN {free} THEN 0 ELSE {aed} END)'+where,(sub,period)).fetchone()
  actual,locked,protected=e.from_cents((total or 0)+fils),(locked or 0)+files,e.from_cents((held or 0)+fils)
 else:  # of the offset lines only their number and total: they cannot be amended
  n,total=c.execute(f"SELECT count(*),coalesce(sum({aed}),0){where} AND state='offset'",(sub,period)).fetchone()
  locked,actual=n+files,e.from_cents(total+fils);protected=actual;digest.update(str((locked,total+fils)).encode())
 held={u for (u,) in c.execute(f"SELECT line_uid FROM item WHERE sub=? AND state IN ('open','pending') AND {holding.busy(c)}",(sub,))} if tokens else ()  # in an entry or kept for one: not to be amended
 for r in c.execute('SELECT *'+where+" AND state<>'offset' ORDER BY id",(sub,period)) if tokens else ():
  can=r['state'] in ('open','pending') and not r['split'] and r['line_uid'] not in held;actual+=Decimal(r['aed'])
  digest.update(json.dumps(dict(r),sort_keys=True).encode())
  if not can:locked+=1;protected+=Decimal(r['aed'])
  else:roots.append(r)
 stats=c.execute("SELECT count(*),count(DISTINCT nullif(reco_group,'')) FROM item WHERE sub=? AND "+at+" AND state='offset' AND branch<>'Exchange Impact'",(sub,period)).fetchone()
 count=c.execute("SELECT count(*) FROM item WHERE sub=? AND "+at+" AND parent IS NULL AND state<>'opening-retired' AND branch<>'Exchange Impact'",(sub,period)).fetchone()[0]
 count+=files
 return dict(sub=sub,period=period,closing=control,rows=count,editable=0 if over else count-locked,carried=over,protected=locked,protected_aed=str(protected),cleared=stats[0]+files,cleared_cases=stats[1]+cases,difference=str(actual-Decimal(control)),released=released,active=bool(s['active']),revision=digest.hexdigest() if tokens else ''),roots


def dashboard(home):
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN');result=[]
  for (sub,) in c.execute('SELECT sub FROM scope WHERE 1=1'+sides.only(c)+' ORDER BY sub').fetchall():
   try:r,_=info(c,sub);result.append(r)
   except ValueError as ex:result.append(dict(sub=sub,error=str(ex)))
  return result


def template(home,sub,path):
 with closing(pool.db(home)) as c,c:
  c.execute('BEGIN');r,editable=info(c,e.normalize_sub(sub),True)
  if r['carried']:raise ValueError(CARRIED)
  if not r['active']:raise ValueError('Inactive subnominal is read-only.')
  if len(editable)>1048575:raise ValueError('Editable opening exceeds one workbook.')
  keys=('doc','inv','ofdoc','ccy','fc','aed','branch','gl_date','tag','comment','remarks','notes','line_uid')
  return ow.save(path,r,([gl_dates.text(x[k]) if k=='gl_date' else x[k] for k in keys] for x in editable))


def amend(home,path,actor,apply=False,reason='',expected=None):
 digest=ow.digest(path)
 if apply and digest!=expected:raise ValueError('Workbook changed. Preview the file again.')
 with closing(offsets.connect(home)) as c,c,ow.read(path) as (q,rows):
  c.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
  if apply:workspace.authorize(workspace.permissions(home,actor),'opening-amend',{})
  r,editable=info(c,q['sub'],True)
  if r['carried']:raise ValueError(CARRIED)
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
  for uid in dropped:c.execute("UPDATE item SET state='opening-retired',reason='Retired by opening amendment' WHERE id=?",(old[uid]['id'],));c.execute('DELETE FROM item_account WHERE line_uid=?',(uid,))
  for n,uid,(doc,inv,ofdoc,ccy,fc,av,branch,gl,pending,tag),note in loaded:
   state='pending' if pending else 'open';why='Awaiting breakup' if pending else ''
   if uid:
    ident=old[uid]['id'];c.execute("UPDATE item SET doc=?,inv=?,ofdoc=?,ccy=?,fc=?,aed=?,branch=?,gl_date=?,state=?,tag=?,reason=?,original_ticket='',next_source='',next_period='',annotation_version=annotation_version+1 WHERE id=?",(doc,inv,ofdoc,ccy.upper(),None if fc is None else str(fc),str(av),branch,gl,state,tag,why,ident))
   else:ident=pool.insert(c,r['sub'],r['period'],branch,doc,ofdoc,inv,ccy,fc,av,path.name,n,state,why,gl_date=gl,tag=tag)
   c.execute('UPDATE item SET comment=?,remarks=?,notes=? WHERE id=?',(*note,ident))
  if not r['released']:c.execute('UPDATE scope SET balance=? WHERE sub=?',(str(control),r['sub']))
  c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'",(r['sub'],))
  originals.keep(c,home,path,'Opening',r['sub'],actor)
 return result

