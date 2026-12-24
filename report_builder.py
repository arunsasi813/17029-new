"""Constrained local semantic report builder. No user SQL or dynamic Python evaluation."""
import ast
from contextlib import closing, contextmanager
from decimal import Decimal, DecimalException
import json
import re
import time

import accounts
import engine as e
import offsets
import related
import datastore
import emd
import intake
import linefiles
import rates
import report_style
import wildcard

OPEN_FILTER="i.state IN ('open','pending')"
ITEM_FIELDS='line_uid sub period doc inv ofdoc ccy fc aed state branch tag gl_date comment remarks notes original_ticket next_source next_period reco_group filename line'
ITEM_EXTRAS={k:'i.'+k for k in ITEM_FIELDS.split()}
ITEM_EXTRAS['next_month']="CASE WHEN i.next_source='' THEN '' ELSE 'Yes' END"
# The account of a line and the entry it is in (tagging.py, entries.py).
ACCOUNT_NAME="coalesce((SELECT name FROM account WHERE key=x.account),CASE x.account "+' '.join(f"WHEN '{a['key']}' THEN '{a['name']}'" for a in accounts.DEFAULTS)+" ELSE x.account END)||CASE WHEN x.to_sub='' THEN '' ELSE ' '||x.to_sub END"
ITEM_EXTRAS['account']=f"coalesce((SELECT {ACCOUNT_NAME} FROM item_account x WHERE x.line_uid=i.line_uid),'')"
ITEM_EXTRAS['entry']="coalesce((SELECT x.entry FROM item_account x WHERE x.line_uid=i.line_uid),'')"
ITEM_EXTRAS['entry_ref']="coalesce((SELECT n.ref FROM item_account x JOIN entry n ON n.id=x.entry WHERE x.line_uid=i.line_uid),'')"
MODELS={
 'exception':('Exception Pool','item i',OPEN_FILTER,ITEM_EXTRAS,'fc aed'),
 'offset':('Offset Pool','item i',"i.state='offset'",ITEM_EXTRAS,'fc aed'),
 'opening_lines':('Opening breakup','item i',"i.parent IS NULL AND i.branch<>'Exchange Impact' AND i.state<>'opening-retired' AND i.period=(SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM release z WHERE z.sub=i.sub) THEN (SELECT last FROM scope WHERE sub=i.sub) ELSE (SELECT period FROM opening_history h WHERE h.sub=i.sub AND h.action IN ('register','replace-result','amend') ORDER BY id DESC LIMIT 1) END)",ITEM_EXTRAS,'fc aed'),
 'opening_log':('Opening controls and amendments','opening_history i','1=1',{k:'i.'+k for k in 'id sub period action balance reason actor at'.split()},'balance'),
 'offset_groups':('Reconciliation groups','offset_group i','1=1',{**{k:'i.'+k for k in 'id sub doc day mode residual impact unrepresented tolerance reason actor'.split()},'code':"coalesce((SELECT code FROM offset_batch_member WHERE child=i.id),i.id)",'group_id':offsets.group_ref('i.id'),'reversed':"CASE WHEN EXISTS (SELECT 1 FROM group_reversal WHERE child=i.id) THEN 'Yes' ELSE '' END"},'residual impact unrepresented tolerance'),
 'reversals':('Group reversals','group_reversal i','1=1',{k:'i.'+k for k in 'child code sub day actor reason impact line_uid member_count'.split()},'impact member_count'),
 'reversal_members':('Reversed group member snapshots','group_reversal_item i JOIN group_reversal r ON r.child=i.child','1=1',{'child':'i.child','code':'r.code','sub':'r.sub','line_uid':'i.line_uid',**{k:"json_extract(i.payload,'$."+k+"')" for k in 'doc aed fc ccy period comment remarks notes'.split()}},'aed fc'),
 'entries':('Entries','entry i','1=1',{'entry':'i.id','sub':'i.sub','month':'i.month','docs':'i.docs','lines':'i.lines','debit':'i.debit','entry_ref':'i.ref','state':'i.state','remarks':'i.remark','comment':'i.comment','actor':'i.actor','at':'i.at'},'docs lines debit'),
 'transfers':('Transfers between subnominals','entry_transfer i JOIN entry n ON n.id=i.entry','1=1',{'entry':'i.entry','from_sub':'n.sub','to_sub':'i.sub','doc':'i.doc','aed':'i.aed','month':'n.month','entry_ref':'n.ref','state':'n.state'},'aed'),
 'scope':('Subnominals and current OF control','scope i','1=1',{k:'i.'+k for k in 'sub last active balance'.split()},'balance'),
 'release':('Monthly releases','release i','1=1',{k:'i.'+k for k in 'sub period run net closing at'.split()},'net closing'),
 'input':('Registered source files','feeds.files i LEFT JOIN feeds.intake t ON t.file=i.id','1=1',{**{k:'i.'+k for k in 'id role coverage kind name row_count uploaded'.split()},'scope_mode':'t.mode','subnominals':'t.subs','removed':'coalesce(t.removed,0)'},'row_count'),
 'ccd':('CCD indexed invoice lines','ccd i',intake.CCD_CURRENT.format(db='feeds.',t='i'),{k:'i.'+k for k in 'file_id line invoice currency amount carrier doc charge charge_ccy tag'.split()},'amount charge'),
 'reissue':('Reissue register','ticket_link i JOIN ticket_file t ON t.id=i.file','1=1',{'reissued':'i.reissued','original':'i.original','period':'t.period','source':'t.name','uploaded':'t.at'},''),
 'paid':('Paid Seat reference rows','paid_row i','1=1',{k:'i.'+k for k in 'file line ticket fc'.split()},'fc'),
 'emd':('EMD register rows','emd_row i JOIN feeds.emd_file f ON f.id=i.file','1=1',{'emd':'i.emd','ticket':'i.ticket','period':'f.period','ccy':'i.ccy','fc':'i.fc','aed':'i.aed','source_file':'f.name','source_line':'i.line'},'fc aed'),
 'rates':('Exchange rates to AED','feeds.fx_rate i','i.file=(SELECT max(file) FROM feeds.fx_rate x WHERE x.ccy=i.ccy AND x.period=i.period)',{'ccy':'i.ccy','period':'i.period','rate':'i.rate'},''),
 'paid_files':('Paid Seat file register','feeds.paid_file i','1=1',{k:'i.'+k for k in 'id period name at'.split()},''),
}
LINES={'ccd':'ccd','reissue':'ticket_link','paid':'paid_row','emd':'emd_row'}  # models whose lines are in files (linefiles.py)
DOCUMENTS={'doc','inv','ofdoc','original_ticket','ticket','reissued','original','emd','code'}  # Equals takes % and * in these
LABEL={'account':'Account','entry':'Entry','entry_ref':'OF reference','month':'Accounting month','docs':'Documents','lines':'Lines','debit':'Debit AED','from_sub':'From subnominal','to_sub':'To subnominal','sub':'Subnominal','doc':'Document','inv':'Invoice','ofdoc':'OF DOC','aed':'Accounted AED','ccy':'Currency','fc':'Entered / billed FC','line_uid':'Line ID','period':'Accounting period','gl_date':'OF GL Date','ref.original':'Original ticket (join)','ref.last':'Latest released month','ref.name':'Source workbook','original_ticket':'Original ticket (stored)'}
TRANSFORMS={'value':'value','trim':'TRIM(value)','upper_trim':'UPPER(TRIM(value))','ticket':'REPLACE(TRIM(value), "-", "")','suffix10':'RIGHT(REPLACE(TRIM(value), "-", ""),10)','month':'LEFT(TRIM(value),7)'}
REL={
 'opening_scope':('opening_lines','scope','sub','sub'), 'open_scope':('exception','scope','sub','sub'),
 'offset_scope':('offset','scope','sub','sub'),'open_reissue':('exception','reissue','doc','reissued'),
 'offset_reissue':('offset','reissue','doc','reissued'),'opening_reissue':('opening_lines','reissue','doc','reissued'),
 'ccd_source':('ccd','input','file_id','id'),'paid_source':('paid','paid_files','file','id'),
 'group_scope':('offset_groups','scope','sub','sub'),'release_scope':('release','scope','sub','sub'),
}
LINEAGE=[
 ['OF to SLP','OF feeder reference / FY / cost centre / currency / RC = SLP reference / FY / cost centre / currency / RC, within declared subnominal and period','Production rule; read-only'],
 ['OF RAP to CCD','Replace / and - in CCD Invoice/Credit Note, append R; match OF Invoice Number and currency. Match signed billed total to entered value; AED = signed CCD billed amount times OF Currency Conv Rate.','Production rule; read-only'],
 ['SLP to document','Document = second hyphen-delimited segment of Other Reference; account code = 17029- plus subnominal digits.','Production rule; read-only'],
 ['Monthly release','Opening control plus sequential OF movements = independently checked OF closing. Releases link to generation run ID.','Production rule; read-only'],
 ['Exception and Offset','One durable Line ID with state open, pending or offset; offset group child key joins to common code and group number. Reversal preserves original snapshot.','Production rule; read-only'],
 ['Next month','Document presence in the selected coverage month CCD or SLP; apply scope and official precedence.','Production rule; read-only'],
 ['Paid Seat and Reissue','Reference data; no posting. Report joins are separate from original-ticket reconciliation.','Report joins editable below'],
 ['Raw OF, SLP, Exchange IT and other archive inputs','Source register is reportable; full raw tables are not indexed into this report builder. RAF, LG and Short / Over lines are available in Bulk Lookup and Ticket 360.','Catalog only'],
]

def schema(c):
 c.execute('CREATE TABLE IF NOT EXISTS report_relationship(name TEXT PRIMARY KEY,payload TEXT NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS report_relationship_audit(id INTEGER PRIMARY KEY, name TEXT, actor TEXT, reason TEXT, old_payload TEXT, new_payload TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP)')
 c.execute('CREATE TABLE IF NOT EXISTS saved_report(actor TEXT,name TEXT,payload TEXT,updated TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(actor,name))')


def connection(home):
 c=offsets.connect(home);schema(c)
 with closing(e.db(home)) as inputs:related.paid_schema(inputs);emd.schema(inputs);rates.schema(inputs)
 datastore.attach(c,home,'inputs','feeds')
 return c


def settings(c,key):
 if key not in REL:raise ValueError('Choose a listed report relationship.')
 a,b,f,g=REL[key];r=c.execute('SELECT payload FROM report_relationship WHERE name=?',(key,)).fetchone()
 return json.loads(r[0]) if r else dict(left=f,right=g,left_transform='ticket' if b=='reissue' else 'value',right_transform='ticket' if b=='reissue' else 'value')


def catalog(home):
 with closing(connection(home)) as c:
  return dict(models={k:dict(label=v[0],fields=list(v[3]),numeric=v[4].split()) for k,v in MODELS.items()},relationships={k:dict(base=v[0],target=v[1],**settings(c,k)) for k,v in REL.items()},transforms=TRANSFORMS,lineage=LINEAGE,labels=LABEL)


def transform(sql,key):
 if key=='value':return f'CAST({sql} AS TEXT)'
 if key=='trim':return f'TRIM(CAST({sql} AS TEXT))'
 if key=='upper_trim':return f'UPPER(TRIM(CAST({sql} AS TEXT)))'
 if key=='ticket':return f"REPLACE(TRIM(CAST({sql} AS TEXT)), '-', '')"
 if key=='suffix10':return f"substr(REPLACE(TRIM(CAST({sql} AS TEXT)), '-', ''),-10)"
 if key=='month':return f"substr(TRIM(CAST({sql} AS TEXT)),1,7)"
 raise ValueError('Unknown equation. Choose an approved transform.')


def link_parts(key,r):
 a,b,*_=REL[key];lf,rf=MODELS[a][3],MODELS[b][3]
 if r['left'] not in lf or r['right'] not in rf:raise ValueError('Relationship keys must be fields on the selected tables.')
 left=transform(lf[r['left']],r['left_transform'])
 right=transform(rf[r['right']],r['right_transform'])
 return left,right,MODELS[b]


def assert_unique(c,target,right):
 if c.execute(f"SELECT 1 FROM {target[1]} WHERE ({target[2]}) AND {right} IS NOT NULL AND {right}<>'' GROUP BY {right} HAVING count(*)>1 LIMIT 1").fetchone():
  raise ValueError('The target key has duplicates after transformation. A many-to-one join would duplicate amounts; choose another key or equation.')


@contextmanager
def runner(home,c,base,key='',r=None):
 """What the SQL of a report runs on, with the join of relationship key as r defines it (link_parts) checked: DuckDB for a
 base table in line files, else c, with the reissue links the base table can join put beside it."""
 left,right,target=link_parts(key,r) if key else (None,None,None);other=REL[key][1] if key else ''
 with linefiles.Lines(home,pool=c) as lines:
  for model in {base,other}&set(LINES):
   if model=='reissue':lines.register(c,'ticket_link')
   else:
    lines.view(LINES[model])
    if model=='ccd':lines.give(c,'ccd_replaced','old_file#,old_line#')
    if model=='emd':lines.give(c,'emd_file','id,period,name')
  if base in LINES:
   if other=='input':lines.give(c,'files','id,role,coverage,kind,name,row_count#,uploaded').give(c,'intake','file#,mode,subs,removed#')
   if other=='paid_files':lines.give(c,'paid_file','id,period,name,at')
   if key:assert_unique(lines,target,right)
   yield lines
   return
  if key:assert_unique(lines if other in LINES else c,target,right)
  if other in LINES:
   wanted=[x[0] for x in c.execute(f"SELECT DISTINCT {left} FROM {MODELS[base][1]} WHERE {MODELS[base][2]}") if x[0]]
   lines.pull(c,LINES[other],f"SELECT i.* FROM {target[1]} WHERE {right} IN (SELECT unnest(?::VARCHAR[]))",[wanted])
  yield c


def relation_preview(home,key,change=None):
 with closing(connection(home)) as c,c:
  c.execute('BEGIN');r=change or settings(c,key);left,right,target=link_parts(key,r)
  base=MODELS[REL[key][0]]
  q=f"SELECT count(*), count(d.k) FROM (SELECT {left} AS k FROM {base[1]} WHERE {base[2]}) s LEFT JOIN (SELECT {right} AS k FROM {target[1]} WHERE {target[2]}) d ON s.k=d.k AND s.k<>''"
  with runner(home,c,REL[key][0],key,r) as run:count,matched=run.execute(q).fetchone()
  return dict(rows=count,matched=matched,unmatched=count-matched,left=left,right=right)


def save_relationship(home,key,r,actor,reason,previous):
 import workspace
 if not 1<=len(reason.strip())<=500:raise ValueError('Enter a reason (1 to 500 characters).')
 with closing(connection(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');workspace.authorize(workspace.permissions(home,actor),'relation-save',{})
  old=settings(c,key)
  if old!=previous:raise ValueError('Relationship changed. Reload the model and preview again.')
  with runner(home,c,REL[key][0],key,r):pass  # checks the join
  new=json.dumps(r,sort_keys=True)
  c.execute('INSERT INTO report_relationship VALUES (?,?) ON CONFLICT(name) DO UPDATE SET payload=excluded.payload',(key,new))
  c.execute('INSERT INTO report_relationship_audit(name,actor,reason,old_payload,new_payload) VALUES (?,?,?,?,?)',(key,actor,reason.strip(),json.dumps(old,sort_keys=True),new))
 return r


def equation(text,numeric):
 if not isinstance(text,str) or not 1<=len(text)<=160:raise ValueError('Enter a calculation of 1 to 160 characters.')
 try:node=ast.parse(text,mode='eval').body
 except SyntaxError as ex:raise ValueError('Use numeric field names, constants, parentheses or + - * /.') from ex
 def build(n):
  if isinstance(n,ast.Name) and n.id in numeric:return lambda r:Decimal(str(r[n.id])) if r[n.id] not in ('',None) else None
  if isinstance(n,ast.Constant) and type(n.value) in (int,float):
   try:v=e.val(ast.get_source_segment(text,n));return lambda _:v
   except ValueError:pass
  if isinstance(n,ast.UnaryOp) and type(n.op) in (ast.UAdd,ast.USub):
   a=build(n.operand);return lambda r:None if (v:=a(r)) is None else -v if isinstance(n.op,ast.USub) else v
  import operator
  ops={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
  if isinstance(n,ast.BinOp) and type(n.op) in ops:
   a,b=build(n.left),build(n.right);op=ops[type(n.op)]
   def calc(r):
    x,y=a(r),b(r)
    if x is None or y is None:return None
    try:return op(x,y)
    except DecimalException:return None
   return calc
  raise ValueError('Calculation uses an unsupported function, field or operation.')
 return build(node)


def config(raw):
 if not isinstance(raw,str) or len(raw)>24000:raise ValueError('Invalid report definition.')
 q=json.loads(raw)
 if not isinstance(q,dict) or q.get('model') not in MODELS:raise ValueError('Select a base table.')
 for k,maxlen in [('rows',12),('values',8),('filters',12)]:
  v=q.setdefault(k,[])
  if not isinstance(v,list) or len(v)>maxlen:raise ValueError(f'Too many {k}; limit {maxlen}.')
 return q


def execute(home,raw,dest=None):
 q=config(raw);a=q['model'];base=MODELS[a];link=q.get('relationship','');headers=[]
 with closing(connection(home)) as c,c:
  c.execute('BEGIN');stop=time.monotonic()+60;c.set_progress_handler(lambda:int(time.monotonic()>stop),20000)
  fields=base[3].copy();number=set(base[4].split());src=base[1];basis={}
  if link:
   if link not in REL or REL[link][0]!=a:raise ValueError('Choose a relationship for this base table.')
   setup=settings(c,link);l,r,target=link_parts(link,setup)
   ts=', '.join(f'{v} AS "{k}"' for k,v in target[3].items())
   src+=f" LEFT JOIN (SELECT {r} AS join_key, {ts} FROM {target[1]} WHERE {target[2]}) d ON {l}=d.join_key AND {l}<>''"
   fields.update({f'ref.{k}':f'd."{k}"' for k in target[3]});number.update('ref.'+k for k in target[4].split());basis=setup
  rows=q['rows'];measures=[];selected=set()
  def field(k):
   if not isinstance(k,str) or k not in fields:raise ValueError('Select fields from the base or its approved relationship.')
   selected.add(k);return fields[k]
  for k in rows:field(k);headers.append(LABEL.get(k,k))
  if len(set(rows))!=len(rows):raise ValueError('Remove repeated row fields.')
  formula=q.get('formula','');expression=None
  if formula:
   expression=equation(formula,set(base[4].split()));selected.update(base[4].split())
  for v in q['values']:
   k,op=v.get('field'),v.get('op')
   if op not in ('sum','count'):raise ValueError('Select Sum or Count.')
   if k=='_rows':
    if op!='count':raise ValueError('Row count only supports Count.')
   elif k=='_formula':
    if not expression:raise ValueError('Enter the calculation equation first.')
   else:
    field(k)
    if op!='count' and k not in number:raise ValueError('Only numeric values can be summed.')
   measures.append((k,op));headers.append(f'{op.title()} {LABEL.get(k,k)}')
  if not headers:raise ValueError('Add at least one row field or value.')
  # Never silently add monetary values across currencies or sum a joined one-side financial value across detail rows.
  if link and any(k.startswith('ref.') and op!='count' for k,op in measures):raise ValueError('To sum a related table amount, use that table as the base to avoid counting amounts twice.')
  where=[base[2]];args=[];filtered=set()
  for v in q['filters']:
   k,op,needle=v.get('field'),v.get('op'),v.get('value','');sql=field(k)
   if not isinstance(needle,str) or len(needle)>500:raise ValueError('Filter value too long.')
   if op not in ('equals','contains','from','to','blank'):raise ValueError('Unknown filter operator.')
   if k in number and op in ('from','to'):raise ValueError('Range filters are available for dates and text; use Equals for amounts.')
   if op=='blank':where.append(f"coalesce(CAST({sql} AS TEXT),'')=''" );continue
   if op=='equals' and k.split('.')[-1] in DOCUMENTS and wildcard.used(needle):more,extra=wildcard.match(f'CAST({sql} AS TEXT)',needle);where.append(more);args+=extra;continue
   if op=='equals':filtered.add(k)
   where.append({'equals':f'CAST({sql} AS TEXT)=?', 'contains':f'instr(lower(CAST({sql} AS TEXT)),lower(?))>0','from':f'CAST({sql} AS TEXT)>=?', 'to':f'CAST({sql} AS TEXT)<=?'}[op]);args.append(needle)
  fc_sensitive=any(op!='count' and (k=='fc' or (k=='_formula' and re.search(r'\bfc\b',formula))) for k,op in measures)
  ccy='ccy' if 'ccy' in fields else 'currency' if 'currency' in fields else None
  if a=='ccd' and any((k=='amount' or (k=='_formula' and re.search(r'\bamount\b',formula))) and op!='count' for k,op in measures):fc_sensitive=True
  if fc_sensitive and (not ccy or ccy not in {*rows,*filtered}):raise ValueError('Combine FC only within one currency. Group or filter by currency; Paid Seat has no supplied currency.')
  if a=='paid' and any(k=='fc' and op!='count' for k,op in measures):raise ValueError('Paid Seat has no supplied currency; use detail and Count, not an FC sum.')
  ks=sorted(selected);query='SELECT '+(', '.join(fields[k] for k in ks) or '1')+' FROM '+src+' WHERE '+' AND '.join('('+x+')' for x in where)
  with runner(home,c,a,link,setup if link else None) as run:
   cur=run.execute(query,args);out=[];count=0
   if not measures:
    limit=250001 if dest else 201
    out=[tuple(dict(zip(ks,row))[k] for k in rows) for row in cur.fetchmany(limit)]
    if dest and len(out)==limit:raise ValueError('Export exceeds 250,000 detail rows; add filters.')
   else:
    acc={};count=0
    if not rows:acc[()]=[Decimal(0)]*len(measures)
    for rr in cur:
     count+=1
     if count>3_000_000 or time.monotonic()>stop:raise ValueError('Report limit reached; filter to a smaller accounting scope.')
     rr=dict(zip(ks,rr));key=tuple(rr[k] for k in rows)
     if key not in acc:
      if len(acc)>=50000:raise ValueError('Too many groups; narrow the filters or group by fewer fields.')
      acc[key]=[Decimal(0)]*len(measures)
     values=acc[key]
     for i,(k,op) in enumerate(measures):
      v=1 if k=='_rows' else expression(rr) if k=='_formula' else rr[k]
      if v is None or v=='':continue
      values[i]+=1 if op=='count' else Decimal(str(v))
    out=[(*k,*v) for k,v in sorted(acc.items(),key=lambda kv:tuple(str(x or '') for x in kv[0]))]
  if dest:
   return export(dest,headers,out,dict(definition=q,relationship=basis))
  return dict(headers=headers,rows=[[format(x,'f') if isinstance(x,Decimal) else x for x in row] for row in out[:200]],truncated=len(out)>200,detail=not measures)


def export(dest,headers,rows,basis):
 with report_style.Book(dest,'Custom Report',[('Base table',MODELS[basis['definition']['model']][0]),('Report',basis['definition'].get('name',''))]) as b:
  b.sheet('Custom Report',headers,rows)
  b.sheet('Report Basis',('Definition / applied model',),[(json.dumps(basis,ensure_ascii=False),)],widths={0:120},listed=False)
 return dest.name


def save_report(home,actor,name,raw):
 q=config(raw);name=name.strip()
 if not re.fullmatch(r'[\w .-]{1,80}',name):raise ValueError('Enter a report name, up to 80 characters.')
 with closing(connection(home)) as c,c:
  c.execute('INSERT INTO saved_report(actor,name,payload) VALUES (?,?,?) ON CONFLICT(actor,name) DO UPDATE SET payload=excluded.payload,updated=CURRENT_TIMESTAMP',(actor,name,json.dumps(q)))
 return name


def view_reports(home,actor):
 with closing(connection(home)) as c:out=[[r[0],json.loads(r[1])] for r in c.execute('SELECT name,payload FROM saved_report WHERE actor=? ORDER BY name',(actor,))]
 for _,q in out:
  for v in q.get('values') or ():
   if v.get('op')=='abs_sum':v['op']='sum'  # gross sums were dropped: a report saved with one opens as Sum
 return out
