"""Transactional, document-scoped offset and review workflow for the local pool.

Closed lines may be in files (closed.py). What reads offset lines here asks both: the database and the files.
"""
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

import archive
import closed
import common_id
import engine as e
import gl_dates
import holding
import more_notes
import order_codes
import datastore
import linefiles
import pool
import report_style
import tickets
import wildcard
import sides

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
 CREATE TABLE IF NOT EXISTS offset_batch_member(child TEXT PRIMARY KEY,code TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS offset_batch(id TEXT PRIMARY KEY,sub TEXT,doc TEXT,day TEXT,mode TEXT,residual TEXT,impact TEXT,unrepresented TEXT,tolerance TEXT,reason TEXT,actor TEXT);
 CREATE INDEX IF NOT EXISTS offset_batch_code ON offset_batch_member(code);
 CREATE TABLE IF NOT EXISTS proposal_ticket(id TEXT PRIMARY KEY);''')
 numbered="SELECT 1 FROM sqlite_master WHERE type='table' AND name='offset_group_number'"
 if not c.execute(numbered).fetchone():
  with c:  # the groups of an earlier version get their number once, in the order they were saved
   c.execute('BEGIN IMMEDIATE')
   if not c.execute(numbered).fetchone():
    c.execute('CREATE TABLE offset_group_number(child TEXT PRIMARY KEY,code TEXT NOT NULL,n INTEGER NOT NULL CHECK(n>0),UNIQUE(code,n))')
    c.execute('INSERT INTO offset_group_number SELECT child,code,row_number() OVER (PARTITION BY code ORDER BY rowid) FROM offset_batch_member')


def group_ref(child):
 # Standalone historical groups have one member group; batch impact rows have none.
 return f"coalesce((SELECT printf('G%03d',n) FROM offset_group_number WHERE child={child}), (SELECT 'G001' FROM offset_group WHERE id={child}), '')"


def connect(home):
 return pool.db(home)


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


# The columns of a line as they are listed. at: the table with its point, for example i. or none.
def item_sql(at=''):
 return tuple(gl_dates.sql(at) if k=='gl_date' else at+k for k in ITEM_KEYS)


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
  pool.insert(c,sub,period,'Exchange Impact','','','','AED',None,impact,'Offset '+ident,'','open',gl_date=day,reco_group=ident)
 return ident


def take_up(c,rows):
 """Before move(): lines that wait for their documents are cleared like any other. Their reason stays, by which reopen.py puts them back where they waited."""
 import manual_items,split
 c.executemany("UPDATE item SET state='open',reason=CASE WHEN reason=? THEN reason ELSE ? END WHERE id=? AND state='pending'",((split.REST,manual_items.WAITS,r['id']) for r in rows if r['state']=='pending'))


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


def post_batch(c,code,sub,period,mode,net,line=True,note='See match details',groups=None):
 # line=False: Manual Reco keeps the difference waiting in manual_impact instead of a line now. groups: how many, when they are not all in the database.
 if not code:return
 import actions
 actions.stamp(c,code)
 impact=net if mode=='exchange' else e.ZERO
 n=c.execute('SELECT count(*) FROM offset_batch_member WHERE code=?',(code,)).fetchone()[0] if groups is None else groups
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


def propose(c,sub,tol,lines,by_ticket=False):
 """A proposal of each document in lines: (document, net in fils, line, its token), those of one document together. Returns how many."""
 new=[];made=[]
 for (doc,net),rows in groupby(lines,key=lambda r:(r[0],r[1])):
  members=[]
  for _,_,ident,token in rows:
   if not token:token=uuid4().hex;new.append((token,ident))
   members.append((ident,token))
  made.append(('P-'+uuid4().hex[:16].upper(),sub,doc,str(e.from_cents(net)),str(tol),json.dumps(members),'pending'))
 c.executemany('UPDATE item SET row_token=? WHERE id=?',new)
 c.executemany('INSERT INTO offset_proposal VALUES(?,?,?,?,?,?,?)',made)
 if by_ticket:c.executemany('INSERT INTO proposal_ticket VALUES(?)',[r[:1] for r in made])
 return len(made)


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
 c.execute('CREATE TEMP TABLE ticket_net(doc TEXT,number INTEGER,first INTEGER,net INTEGER,lo INTEGER,hi INTEGER)')
 nets=c.execute('SELECT key,min(id),sum(v),min(v),max(v) FROM temp.scan GROUP BY key')
 c.executemany('INSERT INTO temp.ticket_net VALUES(?,?,?,?,?,?)',((r[0],n,*r[1:]) for r in nets if (n:=number(r[0])) is not None))
 c.execute('CREATE INDEX temp.ticket_number ON ticket_net(number)')
 fils=int(tol*100);count=mixed=0;used=set();found=[]
 for a,b,net in c.execute('''SELECT a.doc,b.doc,a.net+b.net FROM temp.ticket_net a JOIN temp.ticket_net b ON b.number=a.number+1
   WHERE abs(a.net)>? AND abs(b.net)>? AND abs(a.net+b.net)<=? AND min(a.lo,b.lo)<0 AND max(a.hi,b.hi)>0 ORDER BY a.number,a.first,b.first''',(fils,)*3).fetchall():
  if a in used or b in used or not follows(a,b):continue
  kinds={r[0] for r in c.execute('SELECT DISTINCT kind FROM temp.scan WHERE key IN (?,?)',(a,b))}
  if '' in kinds or {'Sale','Refund'}<=kinds:mixed+=1;continue
  for doc in (a,b):found.extend((a+PAIR+b,net,*r) for r in c.execute('SELECT i.id,i.row_token FROM temp.scan s CROSS JOIN item i ON i.id=s.id WHERE s.key=? ORDER BY s.id',(doc,)))
  used.update((a,b));count+=1
 propose(c,sub,tol,found)
 return count,mixed


TEN="CASE WHEN length({0}) IN (13,14) AND substr({0},-10) NOT GLOB '*[^0-9]*' AND replace(substr({0},1,length({0})-10),'-','') GLOB '[0-9][0-9][0-9]' THEN substr({0},-10) ELSE {0} END"


def ten(doc):
 """A ticket without its airline code, any other document as it is: TEN in Python."""
 m=re.fullmatch(r'[0-9]{3}-?([0-9]{10})',doc or '')
 return m[1] if m else doc


def scan(c,home,sub,basis):
 import issue_work
 # temp.scan: the open lines to match, without those that are kept for an entry or locked in an issue group, with what they are matched by (key), their type and AED in fils. A snapshot, so changing their state does not disturb it.
 c.execute(f"""CREATE TEMP TABLE found AS SELECT id,doc,tag,branch,{e.cents('aed')} AS v FROM item WHERE sub=? AND state='open' AND trim(doc)<>'' AND branch<>'Exchange Impact'
  AND NOT {issue_work.kept(c)}""",(sub,))
 c.execute('CREATE TEMP TABLE kinds(tag TEXT,branch TEXT,kind TEXT)')
 c.executemany('INSERT INTO temp.kinds VALUES(?,?,?)',[(r['tag'],r['branch'],category(r)) for r in c.execute('SELECT DISTINCT tag,branch FROM temp.found')])
 # A ticket is the same with and without its airline code, unless the subnominal has it open of two airlines.
 c.execute(f"CREATE TEMP TABLE ticket AS SELECT DISTINCT doc,{TEN.format('doc')} AS ten FROM temp.found")
 c.execute('CREATE TEMP TABLE named(doc TEXT PRIMARY KEY,key TEXT NOT NULL) WITHOUT ROWID')
 c.execute("""INSERT INTO temp.named SELECT t.doc,CASE WHEN t.ten IN (SELECT ten FROM temp.ticket WHERE doc<>ten GROUP BY ten HAVING count(DISTINCT substr(doc,1,3))>1) THEN t.doc ELSE t.ten END FROM temp.ticket t""")
 key,roots='n.key',' JOIN temp.named n ON n.doc=f.doc'
 if basis=='original':
  c.execute('CREATE TEMP TABLE roots(doc TEXT PRIMARY KEY,root TEXT NOT NULL) WITHOUT ROWID')
  c.executemany('INSERT INTO temp.roots VALUES(?,?)',((d,original) for (d,),original in tickets.originals(home,c,c.execute('SELECT DISTINCT doc FROM temp.found'),0,
   lambda lines:tickets.Originals(lines,(r[0] for r in c.execute('SELECT doc FROM temp.found')))) if original))
  key,roots='r.root',' JOIN temp.roots r ON r.doc=f.doc'
 c.execute('CREATE TEMP TABLE scan(id INTEGER PRIMARY KEY,key TEXT NOT NULL,kind TEXT NOT NULL,v INTEGER NOT NULL)')
 c.execute(f'INSERT INTO temp.scan SELECT f.id,{key},k.kind,f.v FROM temp.found f JOIN temp.kinds k ON k.tag IS f.tag AND k.branch IS f.branch{roots} ORDER BY f.id')
 c.execute('DROP TABLE temp.found')
 c.execute('CREATE INDEX temp.scan_key ON scan(key,kind,v)')


# What is offset without a proposal: every document whose lines of one type net within the tolerance, only those that net to 0.00, or none.
AT_ONCE=dict(all='1',exact='net=0',none='0')


def plan(c,tol,at_once='all',others=False):
 """Within a save, over temp.scan: what is matched. temp.fits: the Sale lines and the Refund lines of each document that net within the
 tolerance and are offset without a question. at_once: a key of AT_ONCE; those that are not offset for it are in temp.waits. temp.pairs: what
 can be matched with other lines. others: also the lines that are neither Sale nor Refund, among themselves; what nets only with lines whose
 type is not known is in temp.loose."""
 alone="kind IN ('Sale','Refund','Other')" if others else "kind IN ('Sale','Refund')"
 fits='lo<0 AND hi>0 AND abs(net)<=:tol';fils=dict(tol=int(tol*100))
 c.execute('CREATE TEMP TABLE sums AS SELECT key,kind,count(*) AS lines,sum(v) AS net,min(v) AS lo,max(v) AS hi FROM temp.scan GROUP BY key,kind')
 c.execute('CREATE INDEX temp.sums_key ON sums(key)')
 c.execute(f"CREATE TEMP TABLE fits AS SELECT row_number() OVER (ORDER BY key,kind DESC) AS n,key,kind,lines,net FROM temp.sums WHERE {alone} AND {fits} AND {AT_ONCE[at_once]} ORDER BY 1",fils)
 c.execute(f"CREATE TEMP TABLE waits AS SELECT key,kind,net FROM temp.sums WHERE {alone} AND {fits} AND NOT ({AT_ONCE[at_once]}) ORDER BY key",fils)
 # One of Sale and Refund is left with other lines, and the type of every line is known: do not choose among competing components or unknown rows.
 c.execute(f"""CREATE TEMP TABLE pairs AS WITH rest AS (SELECT * FROM temp.sums WHERE NOT ({alone} AND {fits}))
  SELECT o.key,s.kind,s.net+o.net AS net FROM rest o CROSS JOIN rest s ON s.key=o.key AND s.kind IN ('Sale','Refund')
  WHERE o.kind='Other' AND NOT EXISTS(SELECT 1 FROM rest x WHERE x.key=o.key AND x.kind NOT IN ('Other',s.kind))
  AND min(s.lo,o.lo)<0 AND max(s.hi,o.hi)>0 AND abs(s.net+o.net)<=:tol ORDER BY o.key""",fils)
 # A line without a type can be a Sale or a Refund. So it is never offset at once, and not proposed beside one of these that is left.
 c.execute(f"""CREATE TEMP TABLE loose AS WITH rest AS (SELECT * FROM temp.sums WHERE NOT ({alone} AND {fits})),
  found AS (SELECT key,sum(net) AS total FROM rest GROUP BY key HAVING max(kind='') AND NOT max(kind IN ('Sale','Refund')) AND min(lo)<0 AND max(hi)>0 AND abs(sum(net))<=:tol)
  SELECT r.key,r.kind,f.total AS net FROM found f JOIN rest r ON r.key=f.key WHERE {int(others)} ORDER BY r.key""",fils)


def offset(c,home,sub,tol,mode,reason,members=''):
 """Within a save, after plan(): offset temp.fits. Returns (reconciliation ID, groups, lines, net AED). members: a table (n, id) with the lines of each; without it they are those of its document and kind."""
 groups,moved,net=c.execute('SELECT count(*),coalesce(sum(lines),0),coalesce(sum(net),0) FROM temp.fits').fetchone()
 if not groups:return '',0,0,e.ZERO
 code=next_code(c);child=f"'AUTO-{code}'||printf('G%03d',f.n)";money="printf('%.2f',f.net/100.0)"
 c.execute(f'CREATE TEMP TABLE made({",".join(k+" TEXT" for k in closed.GROUP)},n INTEGER,PRIMARY KEY(id)) WITHOUT ROWID')
 c.execute(f"INSERT INTO temp.made SELECT {child},?,f.key,?,?,{money},{money if mode=='exchange' else repr('0')},{repr('0') if mode=='exchange' else f'CASE f.net WHEN 0 THEN 0 ELSE {money} END'},?,?||CASE f.kind WHEN 'Other' THEN 'Others' ELSE f.kind END,?,f.n FROM temp.fits f",
           (sub,date.today().isoformat(),mode,str(tol),reason,getpass.getuser()))
 c.execute('CREATE TEMP TABLE moved(child TEXT,id INTEGER,PRIMARY KEY(child,id)) WITHOUT ROWID')
 c.execute(f'INSERT INTO temp.moved SELECT {child},m.id FROM temp.fits f JOIN {members} m ON m.n=f.n' if members else f'INSERT INTO temp.moved SELECT {child},s.id FROM temp.fits f CROSS JOIN temp.scan s ON s.key=f.key AND s.kind=f.kind')
 count=closed.keep(c,home,code)  # a large one goes straight to files
 c.execute(f'INSERT INTO offset_group SELECT {",".join(closed.GROUP)} FROM temp.made ORDER BY n')
 c.execute('INSERT INTO offset_batch_member SELECT id,? FROM temp.made ORDER BY n',(code,))
 c.execute('INSERT INTO offset_group_number SELECT id,?,n FROM temp.made ORDER BY n',(code,))
 count+=c.execute("UPDATE item SET state='offset',reco_group=v.child FROM temp.moved v WHERE item.id=v.id AND item.state='open' AND item.sub=?",(sub,)).rowcount
 if count!=moved:raise ValueError('Items changed. Regenerate reconciliation candidates.')
 return code,groups,moved,e.from_cents(net)


def proof(c,sub,*asked):
 """What a run would offset and propose, as a short text: the same again only when nothing changed. After plan() and the proposals."""
 digest=sha256(json.dumps([sub,*map(str,asked)]).encode())
 for r in c.execute("SELECT f.key,f.kind,f.lines,f.net,sum(s.id) FROM temp.fits f CROSS JOIN temp.scan s ON s.key=f.key AND s.kind=f.kind GROUP BY f.n ORDER BY f.n") if asked[2]!='conjunction' else ():digest.update(repr(tuple(r)).encode())
 for r in c.execute("SELECT p.doc,p.residual,sum(json_extract(m.value,'$[0]')) FROM offset_proposal p,json_each(p.members) m WHERE p.sub=? AND p.state='pending' GROUP BY p.id ORDER BY p.doc,p.residual,3",(sub,)):digest.update(repr(tuple(r)).encode())
 return digest.hexdigest()


def arrived(c,sub,period,tol):
 """Within a save, before the open lines are matched: lines in an entry wait for its posting. Those whose posting arrived are offset, the others are left alone."""
 import allocations,entries,operations
 allocations.settle(c,sub);entries.from_pool(c,sub)
 done=entries.clear_all(c,sub,period,min(tol,operations.maximum(c)));came=allocations.clear_in(c,sub,period,min(tol,operations.maximum(c)))
 done={k:done[k]+came[k] for k in done}
 return dict(entries=done['entries'],entry_docs=done['docs'],entry_codes=', '.join(done['codes']),entry_lines=done['lines'],entry_difference=done['difference'])


def generate(home,sub,tolerance,mode,basis='document',at_once='all',others=False,checked=None,look=None):
 """Match the open lines of a subnominal. Lines of one type, all Sale or all Refund, of a document are offset at once as far as at_once
 says (AT_ONCE); the other matches become proposals: those left out by at_once, and a Sale or Refund that nets only together with a
 receivable, spreadsheet or manual line. others: these lines are also matched among themselves, in the same way as those of one type.
 checked: the proof() of the check the user confirmed; when something changed since, nothing is done. look: a function that is given
 (connection, result, proof) once everything is worked out; then nothing is saved, and what it returns is the result (reco_check.py)."""
 sub=e.normalize_sub(sub);tol=e.typed_money(tolerance,'tolerance')
 if tol<0 or mode not in ('exchange','no-line'):raise ValueError('Use a nonnegative AED tolerance and select a treatment.')
 if basis not in ('document','original','conjunction'):raise ValueError('Invalid reconciliation basis.')
 if at_once not in AT_ONCE:raise ValueError('Choose what is offset without approval.')
 asked=(tol,mode,basis,at_once,others)
 out=dict(auto=0,proposed=0,waiting=0,others=0,left=0,mixed=0,moved=0,unclassified=0,difference=e.ZERO,unrepresented=e.ZERO,code='')
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');period=active(c,sub);sides.refuse(c,sub,'reco');recover_tags(c,home,sub)
  c.execute('DELETE FROM proposal_ticket WHERE id IN (SELECT id FROM offset_proposal WHERE sub=?)',(sub,))
  c.execute('DELETE FROM offset_proposal WHERE sub=?',(sub,))  # this run makes new ones
  out.update(arrived(c,sub,period,tol))
  scan(c,home,sub,basis)
  if basis=='conjunction':out['proposed'],out['mixed']=conjunctions(c,sub,tol)
  else:
   plan(c,tol,at_once,others)
   out['unclassified']=c.execute("SELECT count(*) FROM temp.scan s WHERE kind='' AND NOT EXISTS(SELECT 1 FROM temp.loose l WHERE l.key=s.key)").fetchone()[0]
   if others:out['others']=c.execute("SELECT count(*) FROM temp.fits WHERE kind='Other'").fetchone()[0]
   else:out['left']=c.execute("SELECT count(*) FROM temp.sums WHERE kind='Other' AND lo<0 AND hi>0 AND abs(net)<=?",(int(tol*100),)).fetchone()[0]
   for kind in ('Sale','Refund','Other') if at_once!='all' else ():  # one after the other: a document can have a proposal for each
    out['waiting']+=propose(c,sub,tol,c.execute('''SELECT w.key,w.net,i.id,i.row_token FROM temp.waits w CROSS JOIN temp.scan s ON s.key=w.key AND s.kind=w.kind
      CROSS JOIN item i ON i.id=s.id WHERE w.kind=? ORDER BY w.rowid,s.id''',(kind,)),basis=='original')
   out['proposed']=out['waiting']+propose(c,sub,tol,c.execute("""SELECT p.key,p.net,i.id,i.row_token FROM temp.pairs p CROSS JOIN temp.scan s ON s.key=p.key AND s.kind IN (p.kind,'Other')
     CROSS JOIN item i ON i.id=s.id ORDER BY p.rowid,s.kind='Other',s.id"""),basis=='original')
   out['proposed']+=propose(c,sub,tol,c.execute('''SELECT l.key,l.net,i.id,i.row_token FROM temp.loose l CROSS JOIN temp.scan s ON s.key=l.key AND s.kind=l.kind
     CROSS JOIN item i ON i.id=s.id ORDER BY l.key,s.id'''),basis=='original')
  out['note']=archive.note(c,'Reissue') if basis=='original' else ''
  if look or checked is not None:
   now=proof(c,sub,*asked)
   if look:
    try:return look(c,out,now)
    finally:c.rollback()
   if now!=checked:raise ValueError('The open lines or the choices changed since the check. Nothing was offset; check again.')
  if basis!='conjunction':
   code,out['auto'],out['moved'],net=offset(c,home,sub,tol,mode,'Same original ticket and ' if basis=='original' else 'Same document and ')
   if code:out['code'],out['difference'],out['unrepresented']=code,net,net if mode=='no-line' else e.ZERO
   post_batch(c,code,sub,period,mode,net,groups=out['auto'])
  if basis=='document':
   import reco_month
   reco_month.note(c,sub,period,out['auto'],out['proposed'],getpass.getuser())
  closed.sweep(c,home)
 return {k:str(v) if isinstance(v,Decimal) else v for k,v in out.items()}


def proposal(c,key,links=None):
 r=c.execute('SELECT * FROM offset_proposal WHERE id=? AND state=?',(key,'pending')).fetchone()
 if not r:raise ValueError('Proposal is no longer pending. Refresh or regenerate the list.')
 by_ticket=c.execute('SELECT 1 FROM proposal_ticket WHERE id=?',(key,)).fetchone() is not None
 rows=[]
 for ident,token in json.loads(r['members']):
  item=c.execute("SELECT * FROM item WHERE id=? AND row_token=? AND state='open' AND sub=?",(ident,token,r['sub'])).fetchone()
  if not item or (item['doc'] not in paired(r['doc']) if paired(r['doc']) else (tickets.resolve(links or c,item['doc'])!=r['doc'] if by_ticket else ten(item['doc'])!=ten(r['doc']))):raise ValueError('Proposal items changed. Regenerate the list before approval.')
  if holding.of(c,item['line_uid'])[0] and c.execute(f'SELECT 1 FROM item WHERE id=? AND {holding.sql(c)}',(ident,)).fetchone():raise ValueError('A line of the proposal is kept for an entry now. Regenerate the list before approval.')
  rows.append(item)
 import issue_work
 if (locked:=issue_work.lines(c)) and any(r_['id'] in locked for r_ in rows):raise ValueError('A line of the proposal is locked in an issue group now. Regenerate the list before approval.')
 return r,rows


def load_links(home,c,where,args):
 # What the reissue register says on the lines of the pending proposals that were matched by their original ticket: for proposal().
 docs=[r[0] for r in c.execute("SELECT DISTINCT i.doc FROM offset_proposal p JOIN proposal_ticket t ON t.id=p.id JOIN json_each(p.members) m JOIN item i ON i.id=json_extract(m.value,'$[0]') WHERE p.state='pending' AND "+where,args)]
 return tickets.known(home,c,docs) if docs else None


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
   links=load_links(home,c,'p.sub=?',(scope,))
  else:links=load_links(home,c,f"p.id IN ({','.join('?'*len(keys))})",keys)
  for proposal_key in keys:
   r,rows=proposal(c,proposal_key,links)
   if allowed is not None and r['sub'] not in allowed:raise ValueError('Proposal is outside your assigned subnominals.')
   if sub and sub!=r['sub']:raise ValueError('Select proposals for one subnominal only.')
   sub=r['sub'];period=active(c,sub);tol=Decimal(r['tolerance']);net=eligible(rows,tol)
   types={category(x) for x in rows}
   if (not (types<={'Other',''} or types in ({'Sale','Other'},{'Refund','Other'},{'Sale'},{'Refund'})) if not paired(r['doc']) else not one_kind(rows)) or net is None or net!=Decimal(r['residual']):raise ValueError('Proposal no longer qualifies. Regenerate the list.')
   move(c,sub,r['doc'],rows,net,tol,mode,reason.strip(),False,period,batch)
   c.execute('DELETE FROM offset_proposal WHERE id=?',(proposal_key,));c.execute('DELETE FROM proposal_ticket WHERE id=?',(proposal_key,));count+=len(rows);total+=net  # the group has it all
  post_batch(c,batch,sub,period,mode,total)
  closed.sweep(c,home)
 return f'{batch}: moved {count} items. Difference AED {total:+.2f}; Exchange Impact AED {(total if mode=="exchange" else e.ZERO):+.2f}.'


def detail(home,key,page,size):
 page,size=paging(page,size)
 with closing(connect(home)) as c,c:
  c.execute('BEGIN');r,rows=proposal(c,key,load_links(home,c,'p.id=?',(key,)));start=page*size
  return dict(key=key,sub=r['sub'],doc=r['doc'],difference=r['residual'],tolerance=r['tolerance'],rows=[[gl_dates.text(x[k],x['period']) if k=='gl_date' else x[k] for k in ITEM_KEYS] for x in rows[start:start+size]],total=len(rows),page=page)


def paging(page,size):
 page=max(0,int(page));size=int(size)
 if size not in (10,25,50,100):raise ValueError('Invalid page size.')
 return page,size


def find_document(x,text):
 # temp.doc_found: the groups with a line of this document, also those whose lines were reopened since, with their reconciliation and
 # number in it. Of those a search with a wildcard finds in the files, the first four of each reconciliation: more are not shown.
 c=x.c;common=common_id.parse(text);items,a=wildcard.pool(text,'i.');groups,b=('0',[]) if common else wildcard.document('g.doc',text)  # a group has no kind
 plain=common[1] if common else text
 if not wildcard.used(text):x.document(plain)
 c.execute(f"""CREATE TEMP TABLE doc_found AS SELECT coalesce(m.code,x.child) AS code,x.child AS child,x.doc AS doc,n.n AS n FROM
  (SELECT i.reco_group AS child,coalesce(nullif(i.doc,''),i.inv) AS doc FROM item i WHERE i.state='offset' AND {items} UNION SELECT g.id,g.doc FROM offset_group g WHERE {groups}) x
  LEFT JOIN offset_batch_member m ON m.child=x.child LEFT JOIN offset_group_number n ON n.child=x.child""",(*a,*b))
 if x.any and wildcard.used(text):
  items,a=wildcard.pool(text);groups,b=('false',[]) if common else wildcard.document('g_doc',text);x.make(wanted=[('doc',plain),('g_doc',plain),*wildcard.others(plain)])
  c.executemany('INSERT INTO temp.doc_found VALUES(?,?,?,?)',x.ask(f"""SELECT * FROM (SELECT g_code,reco_group,coalesce(nullif(doc,''),inv) AS doc,g_n FROM closed WHERE near AND {items}
   UNION SELECT g_code,reco_group,g_doc,g_n FROM closed WHERE near AND {groups}) QUALIFY row_number() OVER (PARTITION BY g_code ORDER BY g_n,doc)<=4""",(*a,*b)))


def find_month(x,period):
 # temp.month_group: the groups with a line of this accounting month, those of the database, also reopened ones; month_group in x.lines.db: those in the files. temp.month_code: their reconciliations.
 c=x.c
 c.execute('''CREATE TEMP TABLE month_group AS SELECT m.child AS child,coalesce(b.code,m.child) AS code FROM (SELECT reco_group AS child FROM main.item WHERE state='offset' AND period=:period
  UNION SELECT child FROM group_reversal_item WHERE json_extract(payload,'$.period')=:period) m LEFT JOIN main.offset_batch_member b ON b.child=m.child''',dict(period=period))
 c.execute('CREATE TEMP TABLE month_code(code TEXT PRIMARY KEY) WITHOUT ROWID')
 c.execute('INSERT OR IGNORE INTO temp.month_code SELECT code FROM temp.month_group')
 if x.any:
  x.make();x.lines.db.execute('CREATE TABLE month_group AS SELECT DISTINCT g_code AS code,g_n AS n FROM closed WHERE period=?',[period])
  c.executemany('INSERT OR IGNORE INTO temp.month_code VALUES(?)',x.ask('SELECT DISTINCT code FROM month_group'))


def listing(home,kind,sub,page,size,doc='',period=''):
 page,size=paging(page,size);doc=wildcard.clean(doc);sub=e.normalize_sub(sub) if sub.strip() else '';period=e.period_key(period) if period.strip() else ''
 sql={'proposals':"SELECT id,sub,doc,residual,tolerance FROM offset_proposal WHERE state='pending'",'offsets':f'SELECT * FROM (SELECT * FROM offset_batch WHERE NOT {closed.SHELVED.format("id")} UNION ALL SELECT * FROM main.offset_group g WHERE NOT EXISTS (SELECT 1 FROM main.offset_batch_member m WHERE m.child=g.id)) WHERE 1=1'}[kind]
 if sub:sql+=' AND sub=?'
 args=(sub,) if sub else ()
 doc=doc if kind=='offsets' and doc.strip('%') else ''
 if doc:sql+=' AND id IN (SELECT code FROM temp.doc_found)'
 if period:sql+=' AND id IN (SELECT code FROM temp.month_code)'
 with closing(connect(home)) as c,closed.Closed(home,c) as x,c:
  c.execute('BEGIN')
  if not sub:sql+=sides.only(c)
  if doc:find_document(x,doc)
  if period:find_month(x,period)
  total=c.execute('SELECT count(*) FROM ('+sql+')',args).fetchone()[0];page=min(page,max(0,(total-1)//size))
  rows=[list(r) for r in c.execute(sql+' ORDER BY '+('day DESC,id' if kind=='offsets' else 'doc,id')+' LIMIT ? OFFSET ?',(*args,size,page*size))]
  if kind=='offsets':  # say what was reopened: a whole reconciliation, some of its groups, or nothing
   for r in rows:
    n,of=c.execute("""SELECT count(v.child),count(*)+coalesce((SELECT cases FROM closed_code WHERE code=?),0) FROM (SELECT child FROM main.offset_batch_member WHERE code=?
     UNION SELECT id FROM main.offset_group WHERE id=?) g LEFT JOIN group_reversal v ON v.child=g.child""",(r[0],)*3).fetchone()
    r.append('' if not n else 'Reopened' if n==of else f'{n} of {of} groups')
   if doc:in_groups(c,rows)
  note=archive.note(c,archive.OFFSETS) if kind=='offsets' else ''
 return dict(total=total,page=page,rows=rows,note=note)


def in_groups(c,rows):
 # Show the groups that hold the document searched in place of 'Several', for example 'G002: 2858212345'.
 held={}
 for code,ref,doc in c.execute(f"""SELECT code,CASE WHEN n IS NULL THEN {group_ref('x.child')} ELSE printf('G%03d',n) END,doc FROM (SELECT f.*,row_number() OVER (PARTITION BY f.code ORDER BY f.n,f.doc) AS place
  FROM temp.doc_found f WHERE f.code IN ({','.join('?'*len(rows))})) x WHERE place<=4 ORDER BY code,place""",[r[0] for r in rows]):
  held.setdefault(code,[]).append(f'{ref}: {doc}' if ref else doc)
 for r in rows:
  found=held.get(r[0],[]);r[2]=', '.join(found[:3])+(', …' if len(found)>3 else '') if found else r[2]


def export_data(home,kind,sub,period,dest,doc='',remark='',account='',hide=None,layout=None,filters=None,order_code=''):
 # hide: for the pool, what is left out of the columns with the values of the registers (register_values.columns); None: without these columns.
 # layout: for the pool, dict(name, spec) of layouts.py, None for the columns as delivered. filters: {column: text}, order_code: further filters of the pool.
 import allocations,issue_groups,other_subs,register_values,related,shared_tags,tagging
 hide=other_subs.hidden(home,hide);doc=wildcard.clean(doc)
 with closing(connect(home)) as c:more,extra=tagging.condition(remark,account,c=c)
 if doc and kind=='pool':part,args=wildcard.pool(doc);more+=' AND '+part;extra+=args
 sub=e.normalize_sub(sub) if sub.strip() else '';period=e.period_key(period) if period.strip() else ''
 if kind not in ('pool','offsets'):raise ValueError('Invalid pool export.')
 if kind=='pool':
  import layouts
  part,args=order_codes.condition(order_code);more+=part;extra+=args
  with closing(connect(home)) as c:part,args=layouts.where(c,filters);more+=part;extra+=args
 money={'Exception Pool':(9,10),'Offset Items':(9,10),'Offset Groups':(5,6,7,8),'Offset No-Line Differences':(5,6,7,8),'Reconciliation Batches':(5,6,7,8),'Group Reversals':(5,),'Monthly No-Line Variances':(2,)}
 def query(c,sql,clauses,first=()):
  params=[*first]
  for col,value in clauses:
   if value:sql+=' AND '+col+'=?';params.append(value)
  return c.execute(sql+('' if sub else sides.only(c)),params)
 with report_style.Book(dest,'Exception Pool' if kind=='pool' else 'Offset Pool',[*([('Important',layouts.WARNING)] if kind=='pool' else []),('Subnominal',sub or 'All subnominals'),('Period',period or 'All periods'),*([('Layout',layout['name'])] if layout else []),*([('Document',doc)] if doc else []),*([('Final remarks',remark if not remark.startswith(tagging.BY_REVIEW) else 'Several, as filtered on the screen')] if more and remark.strip() else []),*([('Archive',archive.notes(home,archive.OFFSETS))] if kind=='offsets' else [('Register values',register_values.told(register_values.standing(home,sub,hide)))] if hide is not None else [])]) as b:
  sheet=lambda name,headers,rows:b.sheet(name,headers,rows,money[name])
  with closing(connect(home)) as c,closed.Closed(home,c) as x,c:
   c.execute('BEGIN')
   if kind=='pool':
    given=tagging.labels(c,sub);none=('','');params=[*extra];where=f"FROM item WHERE state IN ('open','pending'){more}"+('' if sub else sides.only(c))
    for col,value in (('sub',sub),('period',period)):
     if value:where+=f' AND {col}=?';params.append(value)
    c.create_function('original_of',1,tickets.among(x.lines,c.execute('SELECT count(*) '+where,params).fetchone()[0],(r[0] for r in c.execute('SELECT doc '+where,params))))
    c.create_function('label_of',2,lambda uid,i:given.get(uid,none)[i])
    told=shared_tags.sql(c);taken=allocations.sql(c);groups=issue_groups.sql(c);tail=where+pool.in_order(sub,period)
    # Each column by its key in layouts.py: the SQL of what it holds.
    holds=dict(zip(('id','sub','period','doc','tag','branch','ofdoc','inv','ccy','fc','aed','gl','state','filename','line'),item_sql()),case='reco_group',uid='line_uid',common=common_id.sql(),comment='comment',remarks='remarks',notes='notes',original='original_of(doc)',
     nextflag="CASE WHEN next_source<>'' THEN 'Yes' ELSE '' END",next='next_period',source='next_source',linked=f"coalesce({related.LINKED.format('item.')},'')",account='label_of(line_uid,0)' if given else "''",entry='label_of(line_uid,1)' if given else "''",
     order=order_codes.SQL.format('item.line_uid'),**dict(zip(('comment2','notes2'),more_notes.sql('item.line_uid'))),shared=told or "''",taken=taken or "''",issue=groups or "''",age='age_of(gl_date,period)')
    spec=layout['spec'] if layout else dict(columns=[[k,''] for k in layouts.USUAL if k not in layouts.MAYBE or dict(shared=told,taken=taken,issue=groups)[k]],registers='beside',values=None)
    order=layouts.ordered(spec);keys=[f'{x[0]}{i}' if len(x)==3 else x[0] for i,x in enumerate(order)]  # text3: a fixed text in the fourth column
    holds.update({k:"'"+x[2].replace("'","''")+"'" for k,x in zip(keys,order) if len(x)==3})
    if 'age' in keys:
     import reports,years
     today=years.age_day(c);ages={}
     def age(gl,p):
      if (gl,p) not in ages:ages[gl,p]=reports.bucket(gl,p,today,True)[0]
      return ages[gl,p]
     c.create_function('age_of',2,age,deterministic=True)
    names=dict(layouts.registers(hide)) if hide is not None else {};where_to=spec['registers'] if names else 'none'
    values=[[k,h] for k,h in (spec['values'] if spec['values'] is not None else [[k,''] for k in names]) if k in names];only=[k for k,_ in values]
    def write(title,keys,shown,beside):
     # shown: the headings; beside: whether the values of the registers follow
     heads=[layouts.COLUMNS[k][0] if k in layouts.COLUMNS else 'Text' for k in keys]  # what a column holds; a fixed text is a text whatever it is called
     b.sheet(title,[*heads,*(names[k] for k in only)] if beside else heads,lambda cells:cells.rows(c,[holds[k] for k in keys],tail,params,whole=[i for i,k in enumerate(keys) if k=='id'],more=register_values.ready(home,c,cells,len(keys),tail,params,hide,only=only) if beside else None),
      [*(i for i,k in enumerate(keys) if k in ('fc','aed')),*(len(keys)+i for i,k in enumerate(only) if beside and names[k].endswith((' AED',' FC')))],shown=shown,banner=layouts.WARNING)
    own=[x[1] or layouts.COLUMNS[x[0]][0] for x in order];theirs=[h or names[k] for k,h in values]
    write('Exception Pool',keys,own+theirs if where_to=='beside' and only else own,where_to=='beside' and bool(only))
    if where_to=='sheet' and only:
     with_=[('sub','Subnominal'),('doc','Document'),('uid','Line ID'),('aed','Accounted AED')];called={x[0]:x[1] for x in spec['columns']};write('Registers and conjunction',[k for k,_ in with_],[called.get(k) or h for k,h in with_]+theirs,True)
    if more:return Path(dest).name  # the other sheets are about whole subnominals
    sheet('Monthly No-Line Variances',('Subnominal','Period','OF minus generated AED','Reason','Local account'),query(c,"SELECT sub,period,residual,reason,actor FROM variance_release WHERE mode='no-line'",(('sub',sub),('period',period))))
    sheet('Offset No-Line Differences',GROUP_HEAD,query(c,"SELECT * FROM offset_group WHERE mode='no-line' AND unrepresented<>'0' AND NOT EXISTS (SELECT 1 FROM group_reversal WHERE child=offset_group.id)",(('sub',sub),)))
   else:
    # Whole groups: of the reconciliations that hold the document, and with a line of the month.
    here=[]
    if doc:find_document(x,doc);here.append('IN (SELECT code FROM temp.doc_found)')
    if period:find_month(x,period);here.append('IN (SELECT code FROM temp.month_code)')
    some=lambda code:''.join(f' AND {code} {found}' for found in here)
    ours=lambda child:f' AND {child} IN (SELECT child FROM temp.month_group)' if period else ''
    theirs=' AND (g_code,g_n) IN (SELECT code,n FROM month_group)' if period else '';only=some('code')[5:]
    codes=x.codes(sub,only)
    def both(cells,mine,tail,columns,more,by,whole=()):
     # What the database and the files hold, by subnominal, reconciliation, group and ID. by: SQL of these on both sides; more: what comes after closed in the SQL on the files.
     here=cells.rows(c,mine,f"{tail} AND ? IN ('',{by[0][0]}){'' if sub else sides.only(c,by[0][0])} ORDER BY {','.join(by[0])}",(sub,),whole,by[0])
     return report_style.merged(here,(r for batch in (x.batches(codes) if x.any else ()) for r in cells.rows(x.lines,columns,f"FROM closed {more} AND {batch}{theirs} ORDER BY {','.join(by[1])}",(),whole,by[1])))
    held=lambda child:(f'LEFT JOIN main.offset_batch_member m ON m.child={child} LEFT JOIN main.offset_group_number n ON n.child={child}',f'coalesce(m.code,{child})')
    sheet('Reconciliation Batches',GROUP_HEAD,c.execute(f"SELECT * FROM offset_batch WHERE ? IN ('',sub){'' if sub else sides.only(c)} AND NOT {closed.SHELVED.format('id')}{some('id')}",(sub,)))
    if c.execute('SELECT 1 FROM group_reversal LIMIT 1').fetchone():
     sheet('Group Reversals',('Group ID','Subnominal','Reversed on','Actor','Reason','Reversal AED','Impact Line ID','Reopened lines'),c.execute(
      f"SELECT code,sub,day,actor,reason,impact,line_uid,member_count FROM group_reversal r WHERE ? IN ('',sub){'' if sub else sides.only(c)}{some('coalesce((SELECT code FROM main.offset_batch_member WHERE child=r.child),r.child)')}{ours('r.child')}",(sub,)))
    joined,code=held('g.id');users=[r[0] for r in c.execute('SELECT DISTINCT actor FROM main.offset_group')]+[r[0] for r in (x.ask('SELECT DISTINCT g_actor FROM closed') if x.any else ())]
    sheet('Offset Groups',GROUP_HEAD+('Common code','Group ID'),lambda cells:both(cells,(*(cells.person('g.'+k,users) if k=='actor' else 'g.'+k for k in closed.GROUP),code,group_ref('g.id')),
     f"FROM main.offset_group g {joined} WHERE 1=1{some(code)}{ours('g.id')}",(*(cells.person(k,users) if k=='g_actor' else k for k in closed.GROUP.values()),'g_code',"printf('G%03d',g_n)"),'WHERE g_first=1',
     (('g.sub',code,'coalesce(n.n,0)','g.id'),('sub','g_code','g_n','reco_group'))))
    joined,code=held('i.reco_group');more=('comment','remarks','notes');lines=f"FROM main.item i {joined} WHERE i.state='offset'{some(code)}{ours('i.reco_group')}{'' if sub else sides.only(c,'i.sub')}"
    count=c.execute(f"SELECT count(*) {lines} AND ? IN ('',i.sub)",(sub,)).fetchone()[0]+sum(n for _,n in codes);listed,given=linefiles.many(code for code,_ in codes)
    c.create_function('original_of',1,x.originals(count,(r[0] for r in c.execute(f"SELECT i.doc {lines} AND ? IN ('',i.sub)",(sub,))),f'g_code IN (SELECT {listed})'+theirs if codes else None,[given]))
    join,original=tickets.with_original('doc')
    if codes:order_codes.filed(c,x.lines);more_notes.filed(c,x.lines)
    sheet('Offset Items',ITEM_HEAD+('Reconciliation ID','Line ID',common_id.NAME,'Comment','Final remarks','Notes','Group ID','Original Document','Order code',*more_notes.NAMES),lambda cells:both(cells,(*item_sql('i.'),code,'i.line_uid',common_id.sql('i.'),*('i.'+k for k in more),group_ref('i.reco_group'),'original_of(i.doc)',order_codes.SQL.format('i.line_uid'),*more_notes.sql('i.line_uid')),lines,
     (*("'offset'" if k=='state' else k for k in item_sql()),'g_code','line_uid',common_id.sql(),*more,"printf('G%03d',g_n)",original,order_codes.FILED.format('closed.line_uid'),*more_notes.in_files('closed.line_uid')),join+' WHERE true',(('i.sub',code,'coalesce(n.n,0)','i.id'),('sub','g_code','g_n','id')),whole=[0]))
 return Path(dest).name
