"""Read-only period evidence, reconciled lines, and local backup utilities."""
import json, os, re, shutil, sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory, NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

import engine as e
import generation as gen
import intake
import offsets as o
import pool
import datastore
import tickets


def period_range(start,end):
 start,end=e.period_key(start),e.period_key(end)
 y,m=map(int,start.split('-')); yy,mm=map(int,end.split('-'))
 a,b=y*12+m-1,yy*12+mm-1
 if b<a or b-a>=120:raise ValueError('Choose an inclusive range of 1 to 120 months, with From before or equal to To.')
 return ','.join(f'{k//12:04}-{k%12+1:02}' for k in range(a,b+1))


def release_options(home,summary,allowed):
 with closing(pool.db(home)) as c:
  states={r['sub']:(r['active'],r['last']) for r in c.execute('SELECT * FROM scope')}
 result=[]
 for sub,period,state,*_ in summary:
  if allowed is not None and sub not in allowed:continue
  scope=states.get(sub)
  if not scope or not scope[0] or state not in ('TIED TO OF (draft)','VARIANCE REVIEW'):continue
  y,m=map(int,scope[1].split('-'));n=y*12+m
  if period==f'{n//12:04}-{n%12+1:02}':result.append([sub,period,state])
 return result

COMMON="coalesce((SELECT code FROM offset_batch_member WHERE child=item.reco_group),reco_group)"
HEAD=o.ITEM_HEAD+('Reconciliation ID','Line ID','Comment','Remarks','Notes','Original Document','Actual offset date','Group ID')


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
  where.extend(["item.state='offset'",f'({COMMON}=? OR item.reco_group=?)']);args.extend((key,key))
  if group:where.append(f"{o.group_ref('item.reco_group')}=?");args.append(group)
 if state!='all':
  if state not in ('open','pending','offset','superseded','deleted'):raise ValueError('Invalid status filter.')
  where.append('item.state=?');args.append(state)
 return (' AND '.join(where) or '1=1',args)


def values(c,where,args,tail='',extra=()):
 keys=','.join('item.'+k for k in o.ITEM_KEYS)
 sql=f'SELECT {keys},{COMMON},line_uid,comment,remarks,notes,(SELECT day FROM offset_group WHERE id=item.reco_group) ,{o.group_ref("item.reco_group")} FROM item WHERE {where} ORDER BY item.id {tail}'
 from functools import lru_cache
 resolve=lru_cache(maxsize=8192)(lambda doc:tickets.resolve(c,doc) if doc else '')
 for r in c.execute(sql,(*args,*extra)):
  yield [*r[:-2],resolve(r[3]) or '',r[-2] or '',r[-1] or '']


def transactions(home,period,sub='',state='all',page=0,size=25,key=''):
 if not key:e.period_key(period)
 page,size=o.paging(page,size);where,args=row_query(period,sub,key,state)
 with closing(o.connect(home)) as c,c:
  c.execute('BEGIN');total=c.execute('SELECT count(*) FROM item WHERE '+where,args).fetchone()[0]
  page=min(page,max(0,(total-1)//size));rows=list(values(c,where,args,'LIMIT ? OFFSET ?',(size,page*size)))
 return dict(headers=HEAD,total=total,page=page,rows=rows)


def workbook(home,dest,period='',sub='',state='all',key=''):
 from openpyxl import Workbook
 from openpyxl.cell import WriteOnlyCell
 from openpyxl.styles import Font, PatternFill
 from decimal import Decimal
 if not key:e.period_key(period)
 where,args=row_query(period,sub,key,state);w=Workbook(write_only=True);tmp=None
 def add(name,headers,rows):
  def start(i):
   ws=w.create_sheet(name if i==0 else f'{name} {i+1}');ws.freeze_panes='A2'
   cells=[]
   for text in headers:
    c=WriteOnlyCell(ws,value=text);c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='193B55');cells.append(c)
   ws.append(cells);return ws
  ws=start(0)
  for i,row in enumerate(rows):
   if i and i%1048575==0:ws=start(i//1048575)
   cells=[]
   for n,v in enumerate(row):
    if name in ('Pool transactions','Reconciled lines') and n in (9,10) and v not in ('',None):
     d=Decimal(v)
     if len(d.normalize().as_tuple().digits)<=15:v=d
    cell=WriteOnlyCell(ws,value=v)
    if isinstance(v,str):cell.data_type='s'
    if isinstance(v,Decimal):cell.number_format='#,##0.00;[Red](#,##0.00);0.00'
    cells.append(cell)
   ws.append(cells)
 try:
  with closing(o.connect(home)) as c,c:
   c.execute('BEGIN')
   if key and c.execute('SELECT 1 FROM item WHERE '+where+' LIMIT 1',args).fetchone() is None:raise ValueError('No reconciled lines found for that code.')
   add('Report basis',('Field','Value'),[('Scope',sub or 'All subnominals'),('Accounting period',period or 'All member periods'),('Reconciliation code',key),('Status',state),('Basis','Current stored state; not a historical closing snapshot. Original Document is resolved against the current ticket register.')])
   if key:
    code,group=split_key(key)
    if not group:add('Reconciliation',o.GROUP_HEAD,c.execute('SELECT * FROM offset_batch WHERE id=? UNION ALL SELECT * FROM offset_group WHERE id=?',(code,code)))
    sql=f"SELECT g.*,{o.group_ref('g.id')} FROM offset_group g LEFT JOIN offset_batch_member m ON m.child=g.id WHERE (m.code=? OR g.id=?)"
    args2=(code,code)
    if group:sql+=f" AND {o.group_ref('g.id')}=?";args2+=(group,)
    add('Groups',o.GROUP_HEAD+('Group ID',),c.execute(sql+' ORDER BY g.rowid',args2))
   else:
    add('Period releases',('Subnominal','Period','Run','Net OF AED','Independent closing AED','Released at'),c.execute('SELECT * FROM release WHERE period=? AND (? = \'\' OR sub=?) ORDER BY sub',(period,sub,sub)))
   add('Reconciled lines' if key else 'Pool transactions',HEAD,values(c,where,args))
  with NamedTemporaryFile(dir=Path(dest).parent,suffix='.xlsx',delete=False) as f:tmp=Path(f.name)
  w.save(tmp);os.replace(tmp,dest)
 finally:
  w.close()
  if tmp:tmp.unlink(missing_ok=True)
 return Path(dest).name


def location(home,dest):
 home=Path(home).resolve();dest=Path(dest).resolve()
 if dest.is_relative_to(home):raise ValueError('Save this archive outside the live workspace folder.')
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
    for row in intake.records(c):
     months,mode,subs=intake.record(row)
     if period not in months:continue
     obj=datastore.area(home,'objects')/row['sha'];name=re.sub(r'[^\w. -]','_',row['name'])[:150].strip(' .') or 'input'
     arc=f"inputs/{row['id']}-{name}";exists=obj.is_file()
     files.append(dict(id=row['id'],role=row['role'],name=row['name'],coverage=months,scope=mode,subnominals=subs,sha256=row['sha'],removed=bool(row['removed']),kind=row['kind'],archive=arc if exists else None))
     if exists:
      with datastore.read_original(obj) as src,z.open(arc,'w',force_zip64=True) as target:shutil.copyfileobj(src,target,1024*1024)
   runs=[]
   for directory in sorted(datastore.area(home,'exception-runs').glob('*')):
    if not re.fullmatch('[a-f0-9]{32}',directory.name) or not (directory/'summary.json').is_file():continue
    with (directory/'summary.json').open(encoding='utf-8') as f:rows=[r for r in json.load(f) if r[1]==period]
    if not rows:continue
    # The period pack never includes other periods from a multi-period draft.
    for n in ('detail.jsonl','issues.jsonl','ccd-unmatched.jsonl'):
     path=datastore.run_file(directory,n)
     if path.is_file():
      with datastore.open_text(path,'utf-8') as src,z.open(f'runs/{directory.name}/{n}','w',force_zip64=True) as target:
       for line in src:
        if json.loads(line)[1]==period:target.write(line.encode())
    z.writestr(f'runs/{directory.name}/summary.json',json.dumps(rows));runs.append(directory.name)
   z.writestr('Manifest.json',json.dumps(dict(period=period,files=files,runs=runs,basis='Declared source coverage. Whole original files may include other periods or subnominals. All registered coverage versions are listed, including removed versions. Missing archived objects are listed with no archive entry. Transaction workbook is current state by originating period.'),indent=2))
  return zip_output(dest,write)


def backup(home,dest):
 home,dest=location(home,dest)
 def write(z):
  with TemporaryDirectory() as td:
   for dataset in datastore.DATASETS:
    if not datastore.exists(home,dataset):continue
    name=datastore.path(home,dataset).name
    copy=datastore.snapshot(home,dataset,Path(td)/name)
    if datastore.sharing(home):
     # A backup of a shared workspace restores as a plain local workspace.
     import replica
     # Input lines this PC has not loaded are added from the shared folder, so the backup is complete.
     with closing(datastore.scratch(copy)) as c:datastore.sharing(home).fill(c);replica.detach(c);c.commit()
    z.write(copy,name)
   for name in ('objects','exception-runs','receivables-input','display-preferences.json','exception-profiles.json'):
    # On a shared workspace the file areas are in the shared folder.
    top=datastore.area(home,name) if name in datastore.AREAS else home/name;base=top.parent
    if top.is_symlink():raise ValueError('Linked workspace paths cannot be backed up.')
    for f in ([top] if top.is_file() else sorted(top.rglob('*'))):
     if f.is_symlink() or not f.resolve().is_relative_to(base.resolve()):raise ValueError('Linked workspace paths cannot be backed up.')
     if f.is_file() and not f.name.endswith('.part'):z.write(f,f.relative_to(base).as_posix())
   z.writestr('BACKUP_INFO.json',json.dumps({'created_utc':datetime.now(timezone.utc).isoformat(),'restore':'Close all app instances. Extract into a new empty local folder and select it as an existing workspace. Do not overwrite a live workspace.'}))
 return zip_output(dest,write)
