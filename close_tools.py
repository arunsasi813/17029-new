"""Read-only period evidence, reconciled lines, and local backup utilities."""
import json, os, re, shutil
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from heapq import merge
from pathlib import Path
from tempfile import TemporaryDirectory, NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

import archive
import closed
import common_id
import engine as e
import more_notes
import order_codes
import intake
import offsets as o
import pool
import datastore
import linefiles
import report_style
import tickets


def period_range(start,end):
 start,end=e.period_key(start),e.period_key(end)
 y,m=map(int,start.split('-')); yy,mm=map(int,end.split('-'))
 a,b=y*12+m-1,yy*12+mm-1
 if b<a or b-a>=120:raise ValueError('Choose an inclusive range of 1 to 120 months, with From before or equal to To.')
 return ','.join(f'{k//12:04}-{k%12+1:02}' for k in range(a,b+1))


def release_options(home,summary,allowed):
 import limits
 with closing(pool.db(home)) as c:
  states={r['sub']:(r['active'],r['last']) for r in c.execute('SELECT * FROM scope')}
  # A draft whose only problem is a difference with OF can be released within the limit an administrator set.
  summary=[[*r[:2],'VARIANCE REVIEW',*r[3:]] if r[2]=='BLOCKED' and len(r)>8 and r[8]==1 and r[7] and 0<abs(Decimal(r[7]))<=limits.most(c,'release',r[4]) else r for r in summary]
 result=[]
 for sub,period,state,*_ in summary:
  if allowed is not None and sub not in allowed:continue
  scope=states.get(sub)
  if not scope or not scope[0] or state not in ('TIED TO OF (draft)','VARIANCE REVIEW'):continue
  y,m=map(int,scope[1].split('-'));n=y*12+m
  if period==f'{n//12:04}-{n%12+1:02}':result.append([sub,period,state])
 return result

def release_table(home,summary,allowed,run=''):
 """What can be added to the pool from a draft, in the order it has to be: for each subnominal the next month, then the ones after it. Each with
 the balance before, the movement in OF, what the balance should be, and the balance loaded under OF Balances."""
 import balances,limits
 with closing(pool.db(home)) as c:
  scopes={r['sub']:r for r in c.execute('SELECT * FROM scope')};have=balances.held(c);tops={(r[0],r[1]):limits.most(c,'release',r[4] or 0) for r in summary}
  asked={(r['sub'],r['mark'].split(' ')[-1]):r for r in c.execute("SELECT * FROM limit_case WHERE kind='release' AND state IN ('waiting','approved','refused') ORDER BY id") if run and r['mark'].startswith(run)}
 drafts={}
 for r in summary:drafts.setdefault(r[0],{})[r[1]]=r
 result=[]
 for sub in sorted(drafts,key=lambda s:(len(s),s)):
  scope=scopes.get(sub)
  if allowed is not None and sub not in allowed or not scope or not scope['active']:continue
  period,before=pool.next_month(scope['last']),Decimal(scope['balance'])
  while (r:=drafts[sub].get(period)) is not None:
   gap=Decimal(r[7]) if r[7] else 0;review=r[2]=='VARIANCE REVIEW' or r[2]=='BLOCKED' and len(r)>8 and r[8]==1 and 0<abs(gap)
   most,case=tops[sub,period],asked.get((sub,period));over=review and abs(gap)>most and not (case is not None and case['state']=='approved' and abs(Decimal(case['amount']))==abs(gap))
   if r[2]!='TIED TO OF (draft)' and not review or r[5] is None:break
   net=Decimal(r[5]);x=have.get((sub,period));expected=before+net;off=None if x is None else Decimal(x['aed'])-expected
   result.append(dict(sub=sub,period=period,before=str(before),net=str(net),expected=str(expected),balance=None if x is None else x['aed'],off=None if off is None else str(off),variance=str(-gap) if review else '',
                      state='balance' if x is None else 'differs' if off else 'over' if over else 'variance' if review else 'ready',
                      lines=r[4],limit=str(most) if review else '',case=None if case is None or not review else [case['id'],case['state'],case['answer']]))
   if off or x is None or over:break  # the months after it have to wait
   before,period=expected,pool.next_month(period)
 return result

COMMON="coalesce((SELECT code FROM offset_batch_member WHERE child=item.reco_group),reco_group)"
HEAD=o.ITEM_HEAD+('Reconciliation ID','Line ID',common_id.NAME,'Comment','Final remarks','Notes','Original Document','Actual offset date','Group ID','Order code',*more_notes.NAMES)


def split_key(key):
 key=key.strip().upper()
 code,sep,group=key.partition('/')
 if sep and (not code or not re.fullmatch(r'G[0-9]{3,12}',group) or int(group[1:])<1):raise ValueError('Enter a group reference such as 000001/G002.')
 return code,group


def row_query(period='',sub='',key='',state='all'):
 key,group=split_key(key)
 args=[];where=[]
 if period:where.append('item.period=?');args.append(e.period_key(period))
 if sub.strip():where.append('item.sub=?');args.append(e.normalize_sub(sub))
 if key:
  key=key.strip().upper()
  if not re.fullmatch(r'(?:[A-Z0-9]{6}|(?:MAN|AUTO)-[A-Z0-9]{1,40})',key):raise ValueError('Enter a six-character reconciliation code or a full legacy code.')
  where.extend(["item.state='offset'",'item.reco_group IN (SELECT child FROM offset_batch_member WHERE code=? UNION SELECT ?)']);args.extend((key,key))
  if group:where.append(f"{o.group_ref('item.reco_group')}=?");args.append(group)
 if state!='all':
  if state not in ('open','pending','offset','superseded','deleted'):raise ValueError('Invalid status filter.')
  where.append('item.state=?');args.append(state)
 return (' AND '.join(where) or '1=1',args)


def search(c,period,sub,key,state):
 """row_query() and closed_query(), without the subnominals of the other tab (sides.py)."""
 import sides
 (mine,args),(found,more)=row_query(period,sub,key,state),closed_query(period,sub,key,state)
 if not sub.strip():mine,found=mine+sides.only(c,'item.sub'),found and found+sides.only(c)
 return mine,args,found,more


def closed_query(period='',sub='',key='',state='all'):
 """row_query() for the closed lines in files, or None for the condition when none can fit."""
 key,group=split_key(key)
 found=[(sql,value) for sql,value in (('period=?',period and e.period_key(period)),('sub=?',e.normalize_sub(sub) if sub.strip() else ''),('g_n=?',int(group[1:]) if group else 0)) if value]
 if key:found.append((f'? IN (g_code,{closed.CHILD})',key))
 return (' AND '.join(sql for sql,_ in found) or 'true',[value for _,value in found]) if state in ('all','offset') else (None,[])


LINE=(*o.item_sql('item.'),COMMON,'line_uid',common_id.sql('item.'),'comment','remarks','notes');DAY='(SELECT day FROM offset_group WHERE id=item.reco_group)'


def values(home,c,where,args,archives=False,of=None,raw=False):
 """The lines that where holds for, as HEAD lists them, by ID. archives: with originals the archive has too. of: what gives the original ticket
 of a document, when the links are at hand. raw: the OF GL Date as it is stored."""
 rows=c.execute(f'SELECT {",".join((*("item."+k for k in o.ITEM_KEYS),*LINE[len(o.ITEM_KEYS):]) if raw else LINE)},{",".join(more_notes.sql("item.line_uid"))},{order_codes.SQL.format("item.line_uid")},{DAY},{o.group_ref("item.reco_group")} FROM item WHERE {where} ORDER BY item.id',args)
 for r,original in tickets.originals(home,c,rows,archives=archives) if of is None else ((r,of(r[3]) if r[3] else '') for r in rows):
  yield [*r[:-5],original,r[-2] or '',r[-1] or '',r[-3],*r[-5:-3]]


def ready(c,x,cells,where,args,found,more):
 """values() for a sheet of any length. where, args: about main.item; found, more: the same about the closed lines in files x, None when none can fit."""
 count=c.execute(f'SELECT count(*) FROM main.item AS item WHERE {where}',args).fetchone()[0];spans=list(x.spans(found,more)) if x.any and found is not None else []
 if spans:count+=x.ask(f'SELECT count(*) FROM closed WHERE {found}',more).fetchone()[0]
 c.create_function('original_of',1,x.originals(count,(r[0] for r in c.execute(f'SELECT item.doc FROM main.item AS item WHERE {where}',args)),found,more))
 mine=cells.rows(c,(*LINE,'original_of(item.doc)',DAY,o.group_ref('item.reco_group'),order_codes.SQL.format('item.line_uid'),*more_notes.sql('item.line_uid')),f'FROM main.item AS item WHERE {where} ORDER BY item.id',args,whole=[0],keys=['item.id'])
 join,original=tickets.with_original('doc');theirs=(*("'offset'" if k=='state' else k for k in o.item_sql()),'g_code','line_uid',common_id.sql(),'comment','remarks','notes',original,'g_day',"printf('G%03d',g_n)",order_codes.FILED.format('closed.line_uid'),*more_notes.in_files('closed.line_uid'))
 if spans:order_codes.filed(c,x.lines);more_notes.filed(c,x.lines)
 return report_style.merged(mine,(r for low,high in spans for r in cells.rows(x.lines,theirs,f'FROM closed {join} WHERE id BETWEEN ? AND ? AND ({found}) ORDER BY id',(low,high,*more),whole=[0],keys=['id'])))


def transactions(home,period,sub='',state='all',page=0,size=25,key=''):
 if not key:e.period_key(period)
 page,size=o.paging(page,size)
 with closing(o.connect(home)) as c,closed.Closed(home,c) as x,c:
  c.execute('BEGIN');total,page,ids=x.page(*search(c,period,sub,key,state),page,size)
  rows=list(values(home,c,f"item.id IN ({','.join(map(str,ids))})",()))
  if key and not total:shelved(c,key)
  note=archive.note(c,'Offset Pool') if state in ('all','offset') and not key else ''
 return dict(headers=HEAD,total=total,page=page,rows=rows,note=note)


def shelved(c,key):
 # Say so when the reconciliation asked for is in the archive.
 month=closed.shelved(c,split_key(key)[0])
 if month:raise ValueError(f'{key.strip().upper()}: this reconciliation of {month} is in the archive. {archive.BACK}')


def workbook(home,dest,period='',sub='',state='all',key=''):
 import sides
 if not key:e.period_key(period)
 row_query(period,sub,key,state)  # says what is wrong before the file is made
 facts=[('Subnominal',sub or 'All subnominals'),('Accounting period',period or 'All member periods'),('Reconciliation code',key),('Status',state)]
 with report_style.Book(dest,'Reconciled Detail' if key else 'Period Transactions',facts) as b:
  def add(name,headers,rows):b.sheet(name,headers,rows,(9,10) if name in ('Pool transactions','Reconciled lines') else [i for i,h in enumerate(headers) if h.endswith('AED')],listed=name!='Report basis')
  with closing(o.connect(home)) as c,closed.Closed(home,c) as x,c:
   c.execute('BEGIN');asked=search(c,period,sub,key,state)
   if key and not x.page(*asked,0,1)[0]:shelved(c,key);raise ValueError('No reconciled lines found for that code.')
   add('Report basis',('Field','Value'),[*facts,('Basis','Current stored state; not a historical closing snapshot. Original Document is resolved against the current ticket register.')])
   if key:
    code,group=split_key(key)
    if not group:add('Reconciliation',o.GROUP_HEAD,c.execute('SELECT * FROM offset_batch WHERE id=? UNION ALL SELECT * FROM offset_group WHERE id=?',(code,code)))
    mine=c.execute(f"""SELECT {','.join('g.'+k for k in closed.GROUP)},{o.group_ref('g.id')} AS ref,n.n FROM main.offset_group g LEFT JOIN main.offset_group_number n ON n.child=g.id
     WHERE g.id IN (SELECT child FROM main.offset_batch_member WHERE code=? UNION SELECT ?) AND ? IN ('',ref) ORDER BY n.n""",(code,code,group))
    theirs=x.ask(f"SELECT {','.join(closed.GROUP.values())},printf('G%03d',g_n),g_n FROM closed WHERE g_first=1 AND {asked[2]} ORDER BY g_n",asked[3]) if x.any else ()
    add('Groups',o.GROUP_HEAD+('Group ID',),(tuple(r)[:-1] for r in merge(mine,theirs,key=lambda r:r[-1] or 0)))
   else:
    add('Period releases',('Subnominal','Period','Run','Net OF AED','Independent closing AED','Released at'),c.execute('SELECT * FROM release WHERE period=? AND (? = \'\' OR sub=?)'+('' if sub else sides.only(c))+' ORDER BY sub',(period,sub,sub)))
   add('Reconciled lines' if key else 'Pool transactions',HEAD,lambda cells:ready(c,x,cells,*asked))
 return Path(dest).name


def location(home,dest):
 home=Path(home).resolve();dest=Path(dest).resolve()
 if dest.is_relative_to(home):raise ValueError('Save this file outside the live workspace folder.')
 return home,dest


def zip_output(dest,write):
 tmp=None
 try:
  with NamedTemporaryFile(dir=dest.parent,suffix='.partial',delete=False) as f:tmp=Path(f.name)
  with ZipFile(tmp,'w',ZIP_DEFLATED,compresslevel=3) as z:write(z)
  os.replace(tmp,dest)
 finally:
  if tmp:tmp.unlink(missing_ok=True)
 return dest.name


def period_pack(home,period,dest):
 period=e.period_key(period);home,dest=location(home,dest)
 with TemporaryDirectory() as td:
  work=Path(td)/'Transactions.xlsx';workbook(home,work,period)
  def write(z):
   z.write(work,'reports/Transactions.xlsx',compress_type=ZIP_STORED)
   with closing(e.db(home)) as c,c:
    c.execute('BEGIN');files=[]
    for row in intake.records(c,archives=True):
     months,mode,subs=intake.record(row)
     if period not in months:continue
     obj=datastore.stored(home,'objects', row['sha']);name=re.sub(r'[^\w. -]','_',row['name'])[:150].strip(' .') or 'input'
     arc=f"inputs/{row['id']}-{name}";exists=obj.is_file()
     files.append(dict(id=row['id'],role=row['role'],name=row['name'],coverage=months,scope=mode,subnominals=subs,sha256=row['sha'],removed=bool(row['removed']),archived=bool(row['archived']),kind=row['kind'],archive=arc if exists else None))
     if exists:
      with datastore.read_original(obj) as src,z.open(arc,'w',force_zip64=True) as target:shutil.copyfileobj(src,target,1024*1024)
   runs=[]
   for directory in sorted(datastore.area(home,'exception-runs').glob('*')):
    if not re.fullmatch('[a-f0-9]{32}',directory.name) or not (directory/'summary.json').is_file():continue
    with (directory/'summary.json').open(encoding='utf-8') as f:rows=[r for r in json.load(f) if r[1]==period]
    if not rows:continue
    # The period pack never includes other periods from a multi-period draft.
    for n in ('detail.jsonl','issues.jsonl','ccd-unmatched.jsonl','differences.jsonl','exchange.jsonl'):
     path=datastore.run_file(directory,n)
     if path.is_file():
      with datastore.open_text(path,'utf-8') as src,z.open(f'runs/{directory.name}/{n}','w',force_zip64=True) as target:
       for line in src:
        if json.loads(line)[1]==period:target.write(line.encode())
    z.writestr(f'runs/{directory.name}/summary.json',json.dumps(rows));runs.append(directory.name)
   z.writestr('Manifest.json',json.dumps(dict(period=period,files=files,runs=runs,basis='Declared source coverage. Whole original files may include other periods or subnominals. All registered coverage versions are listed, including removed versions. Missing archived objects are listed with no archive entry. Transaction workbook is current state by originating period.'),indent=2))
  return zip_output(dest,write)


def backup(home,dest,areas=datastore.AREAS):
 """A ZIP of the whole workspace. areas: the file areas in it."""
 home,dest=location(home,dest)
 return zip_output(dest,lambda z:backup_into(home,z,areas))


def backup_into(home,z,areas=datastore.AREAS):
 with TemporaryDirectory() as td:
  for dataset in datastore.DATASETS:
   if not datastore.exists(home,dataset):continue
   name=datastore.path(home,dataset).name
   copy=datastore.snapshot(home,dataset,Path(td)/name)
   if datastore.sharing(home):
    # A backup of a shared workspace restores as a plain local workspace.
    import replica
    with closing(datastore.scratch(copy)) as c:replica.detach(c);c.commit()
   z.write(copy,name)
  import years
  lent=dict(years.borrowed(home));aside=linefiles.set_aside(td) if datastore.earlier(home) else ()
  for table,name in sorted(linefiles.named(td)):
   # On a shared workspace, those this PC does not hold are read from the shared folder. Those of an earlier year are only in the backup of this one when it uses them.
   s=datastore.sharing(home);arc=f'{linefiles.FOLDER}/{table}/{name}';path=s.line_file(table,name) if s else linefiles.folder(home,table)/name
   if arc not in lent and ((table,name) not in aside or path.is_file()):z.write(path,arc,compress_type=ZIP_STORED)
  for arc,path in lent.items():z.write(path,arc,compress_type=ZIP_STORED)
  for name in (*areas,'display-preferences.json','exception-profiles.json'):
   # On a shared workspace the file areas are in the shared folder.
   top=datastore.area(home,name) if name in datastore.AREAS else home/name;base=top.parent
   if top.is_symlink():raise ValueError('Linked workspace paths cannot be backed up.')
   for f in ([top] if top.is_file() else sorted(top.rglob('*'))):
    if f.is_symlink() or not f.resolve().is_relative_to(base.resolve()):raise ValueError('Linked workspace paths cannot be backed up.')
    if f.is_file() and not f.name.endswith('.part'):z.write(f,f.relative_to(base).as_posix())
  z.writestr('BACKUP_INFO.json',json.dumps({'created_utc':datetime.now(timezone.utc).isoformat(),'areas':list(areas),'year':years.said(home),'restore':'In the app: Settings > Backup and restore, as an administrator.'}))
