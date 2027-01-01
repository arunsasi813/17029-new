"""Local monthly pool with exact controls and transactional Receivables allocation."""
import csv, getpass, itertools, json, re, hashlib, os, tempfile, zlib
from contextlib import closing, contextmanager
from collections import defaultdict
from pathlib import Path
from decimal import Decimal
from uuid import uuid4
import closed
import engine as e
import datastore
import generation as g
import gl_dates
import headings
import holding
import manual_items
import opening_workbook as ow
import originals
import rates
import wildcard

FIELDS=('Invoice/Credit Note','Billing Currency','Document Number','Billed Amount')
AED='Accounted Value (AED)'
PENDING=('ID','Subnominal','Period','Invoice / Credit Note','OF DOC','Currency','Entered Value','Accounted Value (AED)','Reason','Source file','Source line(s)')
OPEN=('Document Number','Invoice Number','OF DOC','Currency','Entered Value','Accounted Value (AED)','Branch')

# The pool lines before each opening change: one compressed copy per change (see keep_lines).
HISTORY_LINES='CREATE TABLE IF NOT EXISTS opening_history_item(event INTEGER PRIMARY KEY REFERENCES opening_history(id),lines INTEGER NOT NULL,payload BLOB NOT NULL)'

def db(home):
 return datastore.prepared(home,'pool',_schema)

# The indexes of item. SQLite keeps the ID of the line in each of them, so it is named only where another column follows it.
INDEXES=dict(item_state='(state,sub,period,id,aed)',  # pages in the order of the IDs, and totals without reading the lines
 item_reco_scope='(sub,state,doc)',item_doc_lookup='(doc,sub,period)',item_invoice='(inv,state)',item_reco_group='(reco_group)',item_parent='(parent) WHERE parent IS NOT NULL',
 item_long='(substr(doc,-10)) WHERE length(doc)>=13',  # tickets with their airline code, by their number
 item_remark="(trim(remarks) COLLATE NOCASE,state,sub,period,aed) WHERE trim(remarks)<>''")  # lines with a remark, see accounts.carries()

def in_order(sub='',period=''):
 # The open lines of an export: those of one subnominal by document, others by subnominal, month and ID. An index gives both.
 return ' ORDER BY state,doc,id' if sub and not period else ' ORDER BY state,sub,period,id'

def _index(c):
 # Those of an earlier version are made anew, once: about 3 seconds for a million open lines.
 def lack():
  have=dict(c.execute("SELECT name,sql FROM main.sqlite_master WHERE type='index' AND tbl_name='item'").fetchall())
  return [(k,k in have,f'CREATE INDEX {k} ON item{v}') for k,v in INDEXES.items() if have.get(k)!=f'CREATE INDEX {k} ON item{v}']
 if lack():
  with c:
   if not c.in_transaction:c.execute('BEGIN IMMEDIATE')
   for name,old,sql in lack():
    if old:c.execute(f'DROP INDEX main.{name}')
    c.execute(sql)

def _schema(c):
 c.executescript('''CREATE TABLE IF NOT EXISTS scope(sub TEXT PRIMARY KEY,last TEXT NOT NULL,active INTEGER NOT NULL,balance TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS release(sub TEXT,period TEXT,run TEXT,net TEXT,closing TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(sub,period));
 CREATE TABLE IF NOT EXISTS item(id INTEGER PRIMARY KEY,sub TEXT REFERENCES scope(sub),period TEXT,branch TEXT,doc TEXT,ofdoc TEXT,inv TEXT,ccy TEXT,fc TEXT,aed TEXT,filename TEXT,line TEXT,state TEXT,reason TEXT,parent INTEGER REFERENCES item(id),split TEXT);
 CREATE TABLE IF NOT EXISTS allocation(id TEXT PRIMARY KEY,parent INTEGER UNIQUE REFERENCES item(id),sha TEXT,filename TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);
 CREATE TABLE IF NOT EXISTS input_used(sha TEXT,line INTEGER,split TEXT REFERENCES allocation(id),PRIMARY KEY(sha,line));''')
 if 'gl_date' not in {r[1] for r in c.execute('PRAGMA table_info(item)')}:
  c.execute("ALTER TABLE item ADD COLUMN gl_date TEXT NOT NULL DEFAULT ''")
 for col in ('tag','row_token','reco_group','original_ticket'):
  if col not in {r[1] for r in c.execute('PRAGMA table_info(item)')}:
   c.execute(f"ALTER TABLE item ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
 c.execute("CREATE TABLE IF NOT EXISTS variance_release(sub TEXT, period TEXT, run TEXT, mode TEXT, residual TEXT, reason TEXT, actor TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(sub,period))")
 c.executescript("""CREATE TABLE IF NOT EXISTS opening_history(id INTEGER PRIMARY KEY,sub TEXT,action TEXT,period TEXT,balance TEXT,reason TEXT,actor TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);"""+HISTORY_LINES)
 if 'line_uid' not in {r[1] for r in c.execute('PRAGMA table_info(item)')}:
  with c:
   c.execute('BEGIN IMMEDIATE')
   if 'line_uid' not in {r[1] for r in c.execute('PRAGMA table_info(item)')}:
    for name in ('line_uid','comment','remarks','notes'):
     c.execute(f"ALTER TABLE item ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
    c.execute('ALTER TABLE item ADD COLUMN annotation_version INTEGER NOT NULL DEFAULT 0')
    c.execute("UPDATE item SET line_uid='L-'||hex(randomblob(16))")
    c.execute("CREATE UNIQUE INDEX item_uid ON item(line_uid)")
    c.execute('CREATE TABLE annotation_audit(id INTEGER PRIMARY KEY,line_uid TEXT,actor TEXT,source TEXT,before_json TEXT,after_json TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP)')
 # Install once, within the same database and transaction as the pool.
 if not c.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='item_serial_uid_v2'").fetchone():
  with c:
   c.execute('BEGIN IMMEDIATE')
   if not c.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='item_serial_uid_v2'").fetchone():
    c.execute("CREATE TABLE IF NOT EXISTS id_registry(kind TEXT PRIMARY KEY,last INTEGER NOT NULL CHECK(last>=0))")
    c.executemany("INSERT OR IGNORE INTO id_registry VALUES(?,0)", [('line',),('reco',)])
    c.execute('DROP TRIGGER IF EXISTS item_serial_uid_v1')
    serial=' || '.join(f"substr('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ', (last / {36**power}) % 36 + 1, 1)" for power in range(8,-1,-1))
    c.execute(f"""CREATE TRIGGER item_serial_uid_v2 AFTER INSERT ON item WHEN NEW.line_uid='' BEGIN
      UPDATE id_registry SET last=last+1 WHERE kind='line' AND last<{36**9-1};
      SELECT CASE WHEN changes()<>1 THEN RAISE(ABORT,'Line ID registry missing or exhausted.') END;
      UPDATE item SET line_uid=(SELECT 'L' || {serial} FROM id_registry WHERE kind='line') WHERE id=NEW.id;
    END""")
 c.execute('CREATE INDEX IF NOT EXISTS annotation_line ON annotation_audit(line_uid)')  # what was written on a line: Document 360
 c.execute('DROP TRIGGER IF EXISTS item_new_uid')  # long random IDs of the first versions; a PC could still get it from another one
 from operations import prepare
 from related import prepare_tags
 from opening_control import prepare as prepare_opening_control
 from split import prepare as prepare_split
 from accounts import prepare as prepare_accounts
 from tagging import prepare as prepare_tagging
 from entries import prepare as prepare_entries
 from of_gap import prepare as prepare_gap
 from dated import prepare as prepare_dated
 from closing_day import schema as prepare_closing
 from reco_month import schema as prepare_runs
 from report_logo import schema as prepare_logo
 from offsets import prepare as prepare_offsets
 from tickets import prepare as prepare_tickets
 from register_values import prepare as prepare_values
 from balances import prepare as prepare_balances
 from order_codes import prepare as prepare_orders
 from more_notes import prepare as prepare_more
 from review import prepare as prepare_review
 from switches import prepare as prepare_switches
 from shared_tags import prepare as prepare_shared
 from allocations import prepare as prepare_kept
 from auto_remarks import prepare as prepare_auto
 from years import prepare as prepare_years
 from computed import prepare as prepare_computed
 from other_subs import prepare as prepare_others
 from opening_parts import prepare as prepare_parts
 from issue_groups import prepare as prepare_issues
 from attachments import prepare as prepare_attachments
 from manual_invoices import prepare as prepare_invoices
 from look import prepare as prepare_look
 from limits import prepare as prepare_limits
 from new_lines import prepare as prepare_new
 from actions import prepare as prepare_actions
 from issue_work import prepare as prepare_locks
 from layouts import prepare as prepare_layouts
 from reco_steps import prepare as prepare_steps
 prepare(c)
 prepare_tags(c)
 prepare_opening_control(c)
 prepare_split(c)
 prepare_accounts(c)
 prepare_tagging(c)
 prepare_entries(c)
 prepare_gap(c)
 prepare_dated(c)
 prepare_closing(c)
 prepare_runs(c)
 prepare_logo(c)
 prepare_offsets(c)
 prepare_tickets(c)
 prepare_values(c)
 prepare_balances(c)
 prepare_orders(c)
 prepare_more(c)
 prepare_review(c)
 prepare_switches(c)
 prepare_shared(c)
 prepare_kept(c)
 prepare_auto(c)
 prepare_years(c)
 prepare_computed(c)
 prepare_others(c)
 prepare_parts(c)
 prepare_issues(c)
 prepare_invoices(c)
 prepare_look(c)
 prepare_limits(c)
 prepare_new(c)
 prepare_actions(c)
 prepare_locks(c)
 prepare_layouts(c)
 prepare_steps(c)
 prepare_attachments(c)
 c.execute('DROP TABLE IF EXISTS register_account')  # of the first form of Compute registers
 closed.prepare(c)
 _index(c)
 return c

def next_month(p):
 y,m=map(int,p.split('-'));return f'{y+(m==12):04d}-{m%12+1:02d}'

# Above every line there ever was, also those in files (closed.py).
NEXT_ID="(SELECT 1+max(coalesce((SELECT max(id) FROM item),0),coalesce((SELECT last FROM id_registry WHERE kind='closed'),0)))"

def insert(c,sub,p,branch,doc,ofdoc,inv,ccy,fc,aed,name,line,state,reason='',parent=None,split=None,gl_date='',tag='',reco_group=''):
 return c.execute(f'INSERT INTO item(id,sub,period,branch,doc,ofdoc,inv,ccy,fc,aed,filename,line,state,reason,parent,split,gl_date,tag,reco_group) VALUES({NEXT_ID},?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(sub,p,branch,doc,ofdoc,inv.upper(),ccy.upper(),None if fc is None or str(fc)=='' else str(e.round2(fc)),str(e.round2(aed)),name,str(line),state,reason,parent,split,gl_date,tag,reco_group)).lastrowid

# The columns of a line insert_all() takes, in this order.
LINE=('sub','period','branch','doc','ofdoc','inv','ccy','fc','aed','filename','line','state','reason','gl_date','tag','comment','remarks','notes')
_DIGITS='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
_three=[]  # every three of these digits
_amount=re.compile(r'(?!-0\.00$)-?(?:0|[1-9][0-9]*)\.[0-9]{2}').fullmatch  # as amounts are kept

def line_uid(n):
 """The nth Line ID, as the trigger item_serial_uid_v2 writes it."""
 if not _three:_three.extend(map(''.join,itertools.product(_DIGITS,repeat=3)))
 return 'L'+_three[n//46656**2]+_three[n//46656%46656]+_three[n%46656]

def insert_all(c,rows):
 """insert() for the many lines of one save, with the columns in LINE. They get the IDs and Line IDs that insert() would give them one by
 one, in a fraction of the time. Returns how many."""
 aed=lambda v:v if isinstance(v,str) and _amount(v) else str(e.round2(v))
 first=c.execute(f'SELECT {NEXT_ID}').fetchone()[0];last=c.execute("SELECT last FROM id_registry WHERE kind='line'").fetchone()[0];count=0
 def numbered():
  nonlocal count
  for sub,p,branch,doc,ofdoc,inv,ccy,fc,av,name,line,*rest in rows:
   count+=1
   if last+count>=36**9:raise ValueError('Line ID registry missing or exhausted.')
   yield (first+count-1,line_uid(last+count),sub,p,branch,doc,ofdoc,inv.upper(),ccy.upper(),None if fc is None or str(fc)=='' else aed(fc),aed(av),name,str(line),*rest)
 c.executemany(f"INSERT INTO item(id,line_uid,{','.join(LINE)}) VALUES(?,?{',?'*len(LINE)})",numbered())
 c.execute("UPDATE id_registry SET last=? WHERE kind='line'",(last+count,))
 return count

@contextmanager
def opening_source(path):
 if path.suffix.lower()=='.xlsx':
  with ow.read(path) as result:yield result
 elif path.suffix.lower()=='.csv':
  with path.open(encoding='utf-8-sig',newline='') as f:
   reader=csv.reader(f,strict=True);head=next(reader,[]);at=headings.places(head,OPEN)
   if at is None:raise ValueError('The opening CSV lacks the column '+', '.join(headings.lacking(head,OPEN))+'.')
   def records():
    for n,r in enumerate(reader,2):
     if len(r)<=max(at.values()) or any(len(r)>i>=len(head) and x.strip() for i,x in enumerate(r)):raise ValueError(f'Invalid opening line {n}.')
     yield n,tuple(r[at[k]].strip() for k in OPEN)+('',)
   yield {},records()
 else:raise ValueError('Choose an opening pool .xlsx workbook or legacy .csv file.')


def opening_row(n,row):
 doc,inv,ofdoc,ccy,fc,amount,branch,gl,*tags=row
 tag=tags[0].strip().title() if tags else ''
 if tag not in ('','Sale','Refund','Others'):raise ValueError(f'Opening row {n}: use Sale, Refund, Others or blank in Sale / Refund.')
 pending=branch.casefold()=='receivables' and not doc;rest=branch.casefold()=='opening balance' and not doc  # the part without documents, see opening_parts.py
 if not branch or (not doc and not pending and not rest) or (pending and not (inv or ofdoc)):raise ValueError(f'Opening row {n}: invalid reference or branch.')
 if ccy and not re.fullmatch('[A-Za-z]{3}',ccy):raise ValueError(f'Opening row {n}: Currency must be blank or a three-letter code.')
 try:entered=ow.opening_amount(fc) if fc else None
 except ValueError as err:raise ValueError(f'Opening row {n}, Entered Value: {err}') from err
 try:aed=ow.opening_amount(amount)
 except ValueError as err:raise ValueError(f'Opening row {n}, Accounted Value (AED): {err}') from err
 return doc,inv,ofdoc,ccy,entered,aed,'Receivables' if pending else 'Opening balance' if rest else branch,gl_dates.stored(gl),pending,tag


def opening_annotations(n,row):
 values=tuple((list(row)+['']*13)[9:12]);
 if any(len(x)>4000 for x in values):raise ValueError(f'Opening row {n}: each annotation is limited to 4,000 characters.')
 return values


def preview_opening(path):
 sha=ow.digest(path);total=e.ZERO;count=0
 with opening_source(path) as (q,rows):
  for n,row in rows:total+=opening_row(n,row)[5];opening_annotations(n,row);count+=1
 if ow.digest(path)!=sha:raise ValueError('Opening file changed while it was being read. Choose it again.')
 delta=total-ow.opening_amount(q['closing']) if q else None;unread=q.pop('unread','')
 return dict(setup=q,unread=unread,rows=count,total=str(total),difference=str(delta) if delta is not None else None,sha=sha)


def opening_management(c,sub):
 scope=c.execute('SELECT * FROM scope WHERE sub=?',(sub,)).fetchone()
 if not scope:raise ValueError('No opening pool registered for this subnominal.')
 latest=c.execute('SELECT max(id) FROM opening_history WHERE sub=?',(sub,)).fetchone()[0]
 reason=''
 if c.execute("SELECT 1 FROM opening_history WHERE sub=? AND action='carried'",(sub,)).fetchone():reason='It is the closing of the year before. It changes only when that year is closed again.'
 elif not scope['active']:reason='Inactive subnominal is read-only.'
 elif c.execute('SELECT 1 FROM release WHERE sub=? UNION ALL SELECT 1 FROM variance_release WHERE sub=? LIMIT 1',(sub,sub)).fetchone():reason='A monthly release already depends on this opening pool.'
 elif c.execute("""SELECT 1 FROM item i WHERE i.sub=? AND (i.period IS NOT ? OR i.state IS NULL OR i.state NOT IN ('open','pending') OR i.parent IS NOT NULL OR i.split IS NOT NULL OR EXISTS(SELECT 1 FROM allocation a WHERE a.parent=i.id)) LIMIT 1""",(sub,scope['last'])).fetchone() or closed.by_sub(c,sub):reason='Reconciliation activity already depends on this opening pool.'
 if not reason and c.execute(f"SELECT 1 FROM item WHERE sub=? AND {holding.busy(c)} LIMIT 1",(sub,)).fetchone():reason='An accounting entry already depends on this opening pool.'
 rows=c.execute('SELECT count(*) FROM item WHERE sub=?',(sub,)).fetchone()[0]+sum(n for n,_ in closed.by_sub(c,sub).values())
 return dict(sub=sub,period=scope['last'],closing=scope['balance'],reason=reason,revision=str(latest or 0),rows=rows)


def opening_status(home,sub):
 with closing(db(home)) as c,c:
  c.execute('BEGIN')
  return opening_management(c,e.normalize_sub(sub))


def pack_lines(rows):
 """Pool lines before an opening change, as one compressed copy (for recovery; no screen reads it)."""
 return zlib.compress(json.dumps(rows,ensure_ascii=False,separators=(',',':')).encode(),9)


def kept_lines(payload):
 return json.loads(zlib.decompress(payload))


def keep_lines(c,event,rows):
 rows=[dict(r) for r in rows]
 if rows:c.execute('INSERT INTO opening_history_item(event,lines,payload) VALUES(?,?,?)',(event,len(rows),pack_lines(rows)))


def opening_change(c,sub,revision,reason,action):
 status=opening_management(c,sub)
 if status['reason']:raise ValueError(status['reason'])
 if revision!=status['revision']:raise ValueError('Opening pool changed. Check the registered opening again.')
 if not 1<=len(reason.strip())<=500:raise ValueError('Enter a reason (1 to 500 characters).')
 event=c.execute('INSERT INTO opening_history(sub,action,period,balance,reason,actor) VALUES(?,?,?,?,?,?)',(sub,action,status['period'],status['closing'],reason.strip(),getpass.getuser())).lastrowid
 keep_lines(c,event,c.execute('SELECT * FROM item WHERE sub=?',(sub,)))
 for table in ('item_account','entry_kept'):c.execute(f'DELETE FROM {table} WHERE line_uid IN (SELECT line_uid FROM item WHERE sub=?)',(sub,))
 c.execute('DELETE FROM item WHERE sub=?',(sub,))
 return status


def delete_opening(home,sub,revision,reason,confirm):
 sub=e.normalize_sub(sub)
 if confirm!=sub:raise ValueError('Type the selected subnominal exactly to confirm deletion.')
 with closing(db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE')
  status=opening_change(c,sub,revision,reason,'delete')
  c.execute('DELETE FROM scope WHERE sub=?',(sub,))
 return f"{sub}: removed {status['rows']} opening item(s) from the active pool. Prior data retained in local history."


def export_opening(home,sub,revision,path):
 sub=e.normalize_sub(sub)
 with closing(db(home)) as c,c:
  c.execute('BEGIN')
  status=opening_management(c,sub)
  if status['reason']:raise ValueError(status['reason'])
  if revision!=status['revision']:raise ValueError('Opening pool changed. Check the registered opening again.')
  if status['rows']>1048575:raise ValueError('Opening rows exceed the Excel limit. Use a prepared opening CSV for replacement.')
  rows=([gl_dates.text(v) if k==7 else v for k,v in enumerate(r)] for r in c.execute('SELECT doc,inv,ofdoc,ccy,fc,aed,branch,gl_date,tag,comment,remarks,notes FROM item WHERE sub=? ORDER BY id',(sub,)))
  return ow.save(path,status,rows)


def opening(home,sub,p,control,path,expected_sha=None,revision=None,reason='',rest=False):
 """Register the opening of a subnominal from a file. rest: what the file lacks to the balance becomes one line without documents."""
 import opening_parts
 sub=e.normalize_sub(sub);p=e.period_key(p);control=ow.opening_amount(control);total=e.ZERO;count=0
 with closing(db(home)) as c,c,opening_source(path) as (q,rows):
  if path.suffix.lower()=='.xlsx' and not expected_sha:raise ValueError('Preview the opening workbook before registering it.')
  if expected_sha and ow.digest(path)!=expected_sha:raise ValueError('The opening file changed. Choose and preview it again.')
  if q and (q['sub']!=sub or q['period']!=p or ow.opening_amount(q['closing'])!=control):raise ValueError('Setup no longer matches the selected workbook. Edit the workbook and choose it again.')
  c.execute('BEGIN IMMEDIATE')
  if revision is not None:
   opening_change(c,sub,revision,reason,'replace')
   c.execute('UPDATE scope SET last=?,balance=? WHERE sub=?',(p,str(control),sub))
   c.execute("INSERT INTO opening_history(sub,action,period,balance,reason,actor) VALUES (?,'replace-result',?,?,?,?)",(sub,p,str(control),reason.strip(),getpass.getuser()))
  else:
   if c.execute('SELECT 1 FROM scope WHERE sub=?',(sub,)).fetchone():raise ValueError('Opening already registered for this subnominal.')
   from operations import enabled
   if not enabled(c,sub):raise ValueError('Inactive subnominal is read-only.')
   c.execute('INSERT INTO scope VALUES(?,?,1,?)',(sub,p,str(control)))
   c.execute('INSERT INTO opening_history(sub,action,period,balance,reason,actor) VALUES(?,?,?,?,?,?)',(sub,'register',p,str(control),'Initial opening',getpass.getuser()))
  def lines():
   nonlocal total
   for n,row in rows:
    annotations=opening_annotations(n,row)
    doc,inv,ofdoc,ccy,fc,av,branch,gl,pending,tag=opening_row(n,row);total+=av
    yield sub,p,branch,doc,ofdoc,inv,ccy,fc,av,path.name,n,'pending' if pending else 'open','Awaiting breakup' if pending else '',gl,tag,*annotations
  count=insert_all(c,lines())
  left=control-total
  if left and not rest:raise ValueError(f'Opening lines total {total}; independent OF closing is {control}.')
  if left:opening_parts.enter(c,sub,p,left)
  if expected_sha and ow.digest(path)!=expected_sha:raise ValueError('The opening file changed during registration. No rows were committed.')
  originals.keep(c,home,path,'Opening',sub)
 return f"{sub} opening {'replaced' if revision is not None else 'registered'} through {p}. {count} open item(s); AED {total}."+(f' AED {left:,.2f} without documents is one line; upload them later under Documents of an opening.' if left else '')

def release(home,run,sub,p,control=None,mode='exact',reason=''):
 """Add a month to the pool. control: its independent OF balance, by default the one loaded under OF Balances (balances.py)."""
 import split
 if not re.fullmatch('[a-f0-9]{32}',run): raise ValueError('Invalid generation run.')
 sub=e.normalize_sub(sub);p=e.period_key(p)
 if control is None:
  import balances
  with closing(db(home)) as c:control=balances.needed(c,sub,p)
 control=e.typed_money(control,'closing balance');folder=datastore.area(home,'exception-runs')/run
 if not (folder/'summary.json').is_file(): raise ValueError('Run not available.')
 rr=[r for r in json.loads((folder/'summary.json').read_text(encoding='utf-8')) if r[:2]==[sub,p]]
 if len(rr)!=1 or rr[0][9]!=g.PROFILE: raise ValueError('Regenerate this scope with the current rules before release.')
 summary=rr[0];net=Decimal(summary[5]) if summary[5] is not None else None
 if net is None: raise ValueError('No valid OF control.')
 generated=Decimal(summary[6]); residual=net-generated; total=e.ZERO;count=0;case=None
 if residual:
  import limits
  with closing(db(home)) as c:
   most=limits.most(c,'release',summary[4])
   if abs(residual)>most:
    case=limits.approved(c,'release',sub,f'{run} {p}')  # an administrator allowed this very difference
    if case is not None and Decimal(case['amount'])==residual:most=abs(residual)
    else:case=None
  if summary[2] not in ('VARIANCE REVIEW','BLOCKED') or summary[8]!=1 or abs(residual)>most: raise ValueError(f'Only an isolated OF tie-out difference of up to AED {most:,.2f} (inclusive, either direction) may be accepted. Resolve other blockers first, or ask an administrator to raise the limit under Settings.')
  with datastore.open_text(datastore.run_file(folder,'issues.jsonl'),'utf-8') as f:
   problems=[r for line in f if (r:=json.loads(line))[:2]==[sub,p] and r[2] not in g.NOTES]
  if len(problems)!=1 or problems[0][2]!='OF_TIE_OUT': raise ValueError('Other blocking issues must be resolved first.')
  if mode not in ('exchange','no-line') or not 1<=len(reason.strip())<=500: raise ValueError('Select a variance treatment and provide a reason (1 to 500 characters).')
 elif summary[2]!='TIED TO OF (draft)' or summary[8] or mode!='exact': raise ValueError('Use exact release for a tied scope without blockers.')
 with closing(e.db(home)) as i:fx=rates.current(i)
 with closing(db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE'); scope=c.execute('SELECT * FROM scope WHERE sub=?',(sub,)).fetchone()
  if not scope: raise ValueError('Register the opening pool first.')
  if not scope['active']: raise ValueError('Inactive subnominal is read-only.')
  if p!=next_month(scope['last']): raise ValueError('Release only the next consecutive month: '+next_month(scope['last']))
  if Decimal(scope['balance'])+net!=control: raise ValueError(f'{sub} / {p}: the balance before ({Decimal(scope["balance"]):,.2f}) plus the OF movement ({net:,.2f}) is {Decimal(scope["balance"])+net:,.2f}, and the OF balance loaded is {control:,.2f}. Opening/previous pool plus monthly OF movement does not tie to the independent closing balance.')
  head=json.dumps([sub,p],ensure_ascii=False)[:-1]+','  # how the lines of this scope begin: those of others are not read any further
  def lines(f):
   nonlocal total
   for line in f:
    if not line.startswith(head):continue
    r=json.loads(line);total+=Decimal(r[11]);manual=r[2]==manual_items.KIND;pending=(r[3]=='Receivables' or manual) and not r[4]
    if len(r)>18 and (r[18] or '').startswith(rates.SOURCE):
     month=r[18][len(rates.SOURCE):];now=fx.get((r[16],month))
     if now is None or now!=Decimal(r[17]):raise ValueError(f'The {r[16]} rate for {month} was {r[17]} when this draft was generated and is now '+(f'{now}' if now else 'no longer loaded')+'. Generate again before releasing.')
    slp_fallback=(r[2]==g.SLP_PLACEHOLDER_TYPE and r[3]=='SLP' and r[4]==g.SLP_PLACEHOLDER)
    notes=r[19:22] if len(r)>21 else ('','','')  # of a month loaded by hand
    yield sub,p,r[3],'' if slp_fallback else r[4],r[5],r[6],r[8],r[9],r[11],r[12],r[14],'pending' if pending else 'open',(split.REST if r[2]==g.CCD_REST else 'Awaiting breakup') if pending else f'SLP document missing: {g.SLP_PLACEHOLDER} display placeholder' if slp_fallback else manual_items.NAME if manual else '',r[15],r[7],*notes
  with datastore.open_text(datastore.run_file(folder,'detail.jsonl'),'utf-8') as f:count=insert_all(c,lines(f))
  if total!=generated or count!=summary[4]: raise ValueError('Stored detail does not tie to the run summary.')
  if residual:
   c.execute('INSERT INTO variance_release(sub,period,run,mode,residual,reason,actor) VALUES(?,?,?,?,?,?,?)',(sub,p,run,mode,str(residual),reason.strip(),getpass.getuser()))
   if case is not None:limits.used(c,case,run)
   if mode=='exchange': insert(c,sub,p,'Exchange Impact','','','','AED',None,residual,'Monthly variance '+run,'','open',gl_date=gl_dates.last_day(p).isoformat())
  c.execute('INSERT INTO release(sub,period,run,net,closing) VALUES(?,?,?,?,?)',(sub,p,run,str(net),str(control)))
  import actions
  actions.note(c,'months',f'Month added to the pool: {p}',getpass.getuser(),sub,p,run[:8],f'{count:,} lines, closing balance AED {control:,.2f}'+(f', difference with OF {residual:+,.2f}' if residual else ''))
  c.execute('UPDATE scope SET last=?,balance=? WHERE sub=?',(p,str(control),sub))
  import allocations,entries,manual_month
  entries.tell(c,sub);allocations.settle(c,sub);manual_month.released(c,home,folder,sub,p)
 return f'{sub} / {p}: {count:,} line{"" if count==1 else "s"} added to the Exception Pool.'+(f' Exchange line {residual:+f} AED added.' if residual and mode=='exchange' else f' No line added; generated minus OF: {-residual:+f} AED.' if residual else '')

def _listed(sub,p,pending,doc='',remark='',account='',order='',kind='',c=None,filters=None):
 """(condition, arguments, subnominal, month, document, whether lines were searched for) of a list of the pool or of what is pending, for the page and its Excel file."""
 import order_codes
 sub=e.normalize_sub(sub) if sub.strip() else '';p=e.period_key(p) if p.strip() else ''
 sql=(manual_items.ALL if kind=='manual-all' else manual_items.WAITING if kind=='manual' else "state='pending' AND "+manual_items.RECEIVABLE) if pending else "state IN ('pending','open')";args=[]
 if sub: sql+=' AND sub=?';args.append(sub)
 if p: sql+=' AND period=?';args.append(p)
 doc=wildcard.clean(doc)
 if doc: more,extra=wildcard.pool(doc);sql+=' AND '+more;args+=extra
 more,extra=order_codes.condition(order);sql+=more;args+=extra
 searched=bool(doc or remark.strip() or account.strip() or more)
 if filters:
  import layouts
  more,extra=layouts.where(c,filters);sql+=more;args+=extra;searched=searched or bool(more)
 if remark.strip() or account.strip():
  import tagging
  more,extra=tagging.condition(remark,account,c=c);sql+=more;args+=extra
 return sql,args,sub,p,doc,searched

def list_rows(home,sub='',p='',page=0,size=25,pending=True,include_original=False,include_next=False,doc='',remark='',account='',order='',kind='',filters=None):
 """kind: of the pending lines '' for the receivables, 'manual' for the manual items, 'manual-all' for these with those that have a ticket."""
 import order_codes
 import common_id
 import related
 page=max(0,int(page));size=int(size)
 if size not in (10,25,50,100): raise ValueError('Invalid page size.')
 with closing(db(home)) as c:
  import more_notes,review,shared_tags,sides
  sql,args,sub,p,doc,searched=_listed(sub,p,pending,doc,remark,account,order,kind,c,filters);listed=sub or p
  # A + before the state keeps SQLite from its index: a document is found by its own, and a page of all lines in the order of their IDs.
  count,rows=('+' if doc or searched and not listed and not pending else ''),('+' if doc or not listed and not pending else '')
  summed=f"coalesce(sum({e.cents('aed')}),0)" if searched else 'NULL'
  if not sub:sql+=sides.only(c)
  total,net=c.execute(f"SELECT count(*),{summed} FROM item WHERE {count}{sql}",args).fetchone();page=min(page,max(0,(total-1)//size))
  # The IDs of the page first: only those are sorted, not whole lines.
  rr=c.execute(f'SELECT * FROM item WHERE id IN (SELECT id FROM item WHERE {rows}{sql} ORDER BY id LIMIT ? OFFSET ?) ORDER BY id',(*args,size,page*size)).fetchall()
  keys=('id','sub','period','inv','ofdoc','ccy','fc','aed','reason','filename','line','gl_date') if pending else ('id','sub','period','branch','doc','inv','ofdoc','ccy','fc','aed','state','tag','line_uid','comment','remarks','notes','gl_date')
  rows=[[gl_dates.text(r[k],r['period']) if k=='gl_date' else r[k] for k in keys]+([r['original_ticket']] if include_original and not pending else [])+(['Yes' if r['next_source'] else '',r['next_period'],r['next_source']] if include_next and not pending else []) for r in rr]
  out=dict(rows=rows,total=total,page=page)
  if not pending:  # what each line is taken to, its entry, and a transfer from another subnominal
   out['common']=[common_id.of(r['tag'],r['doc']) for r in rr]
   linked=dict(c.execute(f"SELECT id,{related.LINKED.format('item.')} FROM item WHERE id IN ({','.join('?'*len(rr))})",[r['id'] for r in rr])) if include_next else {}
   if any(linked.values()):out['linked']=[linked[r['id']] or '' for r in rr]
   import entries
   said=entries.marks(c,[(r['line_uid'],r['sub'],r['doc']) for r in rr]);out['tags']=[said[r['line_uid']] for r in rr]
   import allocations
   if taken:=allocations.marks(c,[(r['line_uid'],r['sub'],r['doc']) for r in rr]):out['taken']=[taken.get(r['line_uid']) for r in rr]  # an entry of another subnominal takes the document
   rules=review.Rules(c);out['reviews']=[rules.text(r['remarks']) for r in rr]
   if any(told:=shared_tags.beside(c,[(r['sub'],r['doc']) for r in rr])):out['shared']=told
   import issue_groups,attachments
   if any(found:=issue_groups.marks(c,[(r['line_uid'],r['sub'],r['doc']) for r in rr]) or ()):out['issues']=found
   if any(files:=attachments.counts(c,[(r['line_uid'],r['doc']) for r in rr])):out['files']=files
  extra=more_notes.of(c,[r['line_uid'] for r in rr])
  if extra:out['extra']=[[extra.get(r['line_uid'],more_notes.NONE)[k] for k in more_notes.FIELDS] for r in rr]
  if pending:
   out['uids']=[r['line_uid'] for r in rr]
   if kind:out['docs']=[r['doc'] for r in rr]
   out['manual']=manual_items.count(c,(' AND sub=?' if sub else sides.only(c)),(sub,) if sub else ())
  codes=order_codes.of(c,[r['line_uid'] for r in rr])
  if codes:out['orders']=[codes.get(r['line_uid'],'') for r in rr]
  if searched: out['aed']=str(e.from_cents(net))
  elif not pending:  # differences of the whole subnominal, not of the documents searched
   q="SELECT residual FROM variance_release WHERE mode='no-line'"; bind=[]
   if sub: q+=' AND sub=?';bind.append(sub)
   else:q+=sides.only(c)
   if p: q+=' AND period=?';bind.append(p)
   out['accepted_gap']=str(-sum((Decimal(r[0]) for r in c.execute(q,bind)),e.ZERO))
   import operations
   out['manual_waiting']=str(sum(operations.waiting(c,sub).values(),e.ZERO))
  return out

def store(home,path):
 import order_codes
 from openpyxl import load_workbook
 if path.suffix.lower()!='.xlsx': raise ValueError('Choose a Receivables .xlsx file.')
 datastore.fits(home,path)
 folder=datastore.area(home,'receivables-input');folder.mkdir(parents=True,exist_ok=True);h=hashlib.sha256();temp=None
 try:
  with tempfile.NamedTemporaryFile(dir=folder,delete=False) as out,path.open('rb') as src:
   temp=Path(out.name)
   while block:=src.read(1024*1024):h.update(block);out.write(block)
  with temp.open('rb') as f:
   b=load_workbook(f,read_only=True,data_only=True)
   try:
    ws,top,idx=headings.sheet(b,FIELDS,(AED,),('Sheet1',b.active.title));groups=defaultdict(list)
    it=ws.iter_rows(min_row=top,values_only=True);orders=[i for i,k in enumerate(next(it,())) if order_codes.is_head(str(k or '').strip())]
    if orders:idx[order_codes.NAME]=orders[0]
    for n,row in enumerate(it,top+1):
     if not any(v is not None for v in row):continue
     vs={k:row[j] if j<len(row) else None for k,j in idx.items()};inv=str(vs[FIELDS[0]] or '').strip().upper()
     if not inv: raise ValueError(f'Invoice/Credit Note is missing on row {n}.')
     if orders:
      try:vs[order_codes.NAME]=order_codes.clean(vs[order_codes.NAME])
      except ValueError as err:raise ValueError(f'Row {n}: {err}') from None
     groups[inv].append((n,vs))
   finally:b.close()
  sha=h.hexdigest();os.replace(temp,folder/(sha+'.xlsx'))
  return sha,groups
 finally:
  if temp:temp.unlink(missing_ok=True)

def billed(x):
 try:return g.money(x)
 except (ValueError,ArithmeticError):return None  # told by breakup()


def breakup(parent,rows):
 if not parent['inv']:raise ValueError('Missing OF invoice reference')
 if not rows:raise ValueError('No invoice breakup in selected file')
 if parent['fc'] is None: raise ValueError('Missing OF Entered Value')
 children=[]; seen=set()
 for n,r in rows:
  if str(r[FIELDS[1]] or '').strip().upper()!=parent['ccy']: raise ValueError('Billing currency mismatch or mixed currencies')
  doc=str(r[FIELDS[2]] or '').strip()
  if not re.fullmatch(r'(?:\d{10}|\d{13}|\d{3}-\d{10})',doc): raise ValueError('Missing document or multiple documents without individual amounts')
  doc=doc[-10:]
  if doc in seen:raise ValueError('Repeated document in invoice breakup; consolidate and verify')
  seen.add(doc);fc=g.money(r[FIELDS[3]])
  if r.get(AED) is not None: av=g.money(r[AED])
  elif parent['ccy']=='AED': av=fc
  else:raise ValueError('Missing per-document Accounted Value (AED)')
  children.append((n,doc,fc,av))
 if sum((x[2] for x in children),e.ZERO)!=Decimal(parent['fc']):raise ValueError('Signed billed total does not match OF Entered Value')
 if sum((x[3] for x in children),e.ZERO)!=Decimal(parent['aed']):raise ValueError('Document AED total does not match OF Accounted Value')
 return children

def clear(home,path,sub='',p=''):
 sub=e.normalize_sub(sub) if sub.strip() else '';p=e.period_key(p) if p.strip() else ''
 import order_codes,receivables,sides,tagging
 sha,groups=store(home,path); result={'split':0,'document_rows':0,'pending':0,'inactive':0,'orders':0}
 code=lambda r:r.get(order_codes.NAME,'')
 with closing(db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');sql="SELECT i.*,s.active FROM item i JOIN scope s ON s.sub=i.sub WHERE i.state='pending' AND i."+manual_items.RECEIVABLE+" AND NOT EXISTS(SELECT 1 FROM item_account a WHERE a.line_uid=i.line_uid AND a.entry<>'')";args=[]
  if sub:sql+=' AND i.sub=?';args.append(sub)
  else:sql+=sides.only(c,'i.sub')
  if p:sql+=' AND i.period=?';args.append(p)
  # Keyset traversal is stable even as parents change state and new children are inserted.
  last=0
  while True:
   parents=c.execute(sql+' AND i.id>? ORDER BY i.id LIMIT 1000',(*args,last)).fetchall()
   if not parents:break
   last=parents[-1]['id']
   for parent in parents:
    id=parent['id']
    if not parent['active']:result['inactive']+=1;continue
    rows=groups.get(parent['inv'],[])
    if done:=receivables.given(c,parent):  # the rest of an invoice: without the documents split off on the screen
     rows=receivables.without(rows,done,lambda x:(receivables.key(x[1][FIELDS[2]]),billed(x[1][FIELDS[3]])))
    try:
     if rows and c.execute("SELECT COUNT(*) FROM item i WHERE i.inv=? AND (i.state='pending' OR i.state='superseded' AND EXISTS(SELECT 1 FROM allocation a WHERE a.parent=i.id))",(parent['inv'],)).fetchone()[0]!=1:raise ValueError('Invoice belongs to multiple pool postings; allocation is ambiguous')
     children=breakup(parent,rows)
     if any(c.execute('SELECT 1 FROM input_used WHERE sha=? AND line=?',(sha,n)).fetchone() for n,*_ in children):raise ValueError('Breakup source line already used')
    except ValueError as err:
     c.execute('UPDATE item SET reason=? WHERE id=?',(str(err),id));result['pending']+=1
     given={code(r) for _,r in rows}
     if len(given)==1 and '' not in given:result['orders']+=order_codes.put(c,{parent['line_uid']:given.pop()},source='Receivables breakup')  # it waits on, and has its code already
     continue
    key='AR-SPLIT-'+uuid4().hex;c.execute('INSERT INTO allocation(id,parent,sha,filename) VALUES(?,?,?,?)',(key,id,sha,path.name))
    for n,doc,fc,av in children:
     insert(c,parent['sub'],parent['period'],'Receivables',doc,parent['ofdoc'],parent['inv'],parent['ccy'],fc,av,path.name,n,'open',parent=id,split=key,gl_date=parent['gl_date'])
     c.execute('INSERT INTO input_used VALUES(?,?,?)',(sha,n,key))
    c.execute("UPDATE item SET state='superseded',reason='',split=? WHERE id=?",(key,id));result['split']+=1;result['document_rows']+=len(children)
    named={str(r[FIELDS[2]]).strip()[-10:]:code(r) for _,r in rows if code(r)};parts=c.execute('SELECT line_uid,doc FROM item WHERE split=? AND parent=?',(key,id)).fetchall()
    result['orders']+=order_codes.put(c,{u:named[doc] for u,doc in parts if doc in named},source='Receivables breakup')
    tagging.inherit(c,parent['line_uid'],[u for u,_ in parts])
  known={inv:{str(r[FIELDS[2]] or '').strip()[-10:]:code(r) for _,r in some if code(r)} for inv,some in groups.items()}
  result['later']=order_codes.later(home,c,{inv:x for inv,x in known.items() if x},sub,p)
  if result['split']:
   import actions
   actions.note(c,'lines',f"Receivables broken up by a workbook: {result['split']} invoice(s)",getpass.getuser(),sub,ref=Path(path).name[:60],detail=f"{result['document_rows']} documents")
  if result['split'] or result['orders'] or result['later']:originals.keep(c,home,path,'Receivables breakup')
 return result
