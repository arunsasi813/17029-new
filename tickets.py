"""Append-only original/reissued ticket register."""
import csv
import re
import getpass
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
import pool


def prepare(c):
 # Month, file name, user and time are kept once per upload, not on every link.
 c.execute('CREATE TABLE IF NOT EXISTS ticket_file(id INTEGER PRIMARY KEY, period TEXT NOT NULL, name TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS ticket_link(reissued TEXT PRIMARY KEY, original TEXT NOT NULL, file INTEGER NOT NULL REFERENCES ticket_file(id)) WITHOUT ROWID')
 c.execute('CREATE INDEX IF NOT EXISTS ticket_reissued_suffix ON ticket_link(substr(reissued,4)) WHERE length(reissued)=13')
 c.execute('CREATE INDEX IF NOT EXISTS ticket_original_suffix ON ticket_link(substr(original,4)) WHERE length(original)=13')
 c.execute('CREATE INDEX IF NOT EXISTS ticket_parent ON ticket_link(original)')


def ticket(value):
 s=str(value if value is not None else '').strip()
 return s.replace('-', '') if re.fullmatch(r'[0-9]{10}|[0-9]{13}|[0-9]{3}-[0-9]{10}',s) else ''


def root(c, value):
 seen=set()
 while value not in seen:
  seen.add(value)
  row=c.execute('SELECT original FROM ticket_link WHERE reissued=?',(value,)).fetchone()
  if row is None:return value
  value=row[0]
 raise ValueError('Circular reissue chain is not permitted.')


def resolve(c,doc):
 key=ticket(doc)
 if not key:return ''
 if len(key)==10:
  candidates=[r[0] for r in c.execute('SELECT reissued FROM ticket_link WHERE reissued=? UNION SELECT original FROM ticket_link WHERE original=? UNION SELECT reissued FROM ticket_link WHERE length(reissued)=13 AND substr(reissued,4)=? UNION SELECT original FROM ticket_link WHERE length(original)=13 AND substr(original,4)=? LIMIT 2',(key,key,key,key))]
  if len(candidates)!=1:return ''
  key=candidates[0]
 if not c.execute('SELECT 1 FROM ticket_link WHERE reissued=? OR original=? LIMIT 1',(key,key)).fetchone():return ''
 return root(c,key)


def resolve_any(c,doc):
 """resolve(), and for a ticket with its airline code also when the register holds it without one. For views and checks."""
 key=ticket(doc);found=resolve(c,key) if key else ''
 if found or not key or len(key)!=13:return found
 short=key[3:]
 if c.execute('SELECT 1 FROM ticket_link WHERE length(reissued)=13 AND substr(reissued,4)=? UNION ALL SELECT 1 FROM ticket_link WHERE length(original)=13 AND substr(original,4)=? LIMIT 1',(short,short)).fetchone():return ''
 return resolve(c,short)


def family_filter(c, doc):
 key=resolve(c,doc)
 if not key:return 'i.doc=?',(doc,),''
 c.execute('CREATE TEMP TABLE IF NOT EXISTS scan_ticket(doc TEXT PRIMARY KEY)')
 c.execute('DELETE FROM scan_ticket')
 family=[r[0] for r in c.execute('WITH RECURSIVE f(t) AS (VALUES(?) UNION SELECT l.reissued FROM ticket_link l JOIN f ON l.original=f.t) SELECT t FROM f',(key,))]
 variants={doc,*family}
 for t in family:
  if len(t)==13:
   variants.add(t[:3]+'-'+t[3:])
   if resolve(c,t[3:])==key:variants.add(t[3:])
 c.executemany('INSERT INTO scan_ticket VALUES(?)',((x,) for x in variants))
 return 'i.doc IN (SELECT doc FROM scan_ticket)',(),key


def pairs(path):
 if path.suffix.lower()=='.xlsx':
  from openpyxl import load_workbook
  w=load_workbook(path,read_only=True,data_only=False)
  try:yield from w.active.iter_rows(values_only=True)
  finally:w.close()
 elif path.suffix.lower()=='.csv':
  with path.open(encoding='utf-8-sig',newline='') as f:yield from csv.reader(f)
 else:raise ValueError('Select a CSV or XLSX file.')


def upload(home,path,period,actor=''):
 import engine
 path=Path(path);period=engine.period_key(period)
 added=skipped=0;ident=None;stamp=datetime.now(timezone.utc).isoformat()
 with closing(pool.db(home)) as c,c,closing(pairs(path)) as data:
  prepare(c); c.execute('BEGIN IMMEDIATE')
  headers=[str(x or '').strip().upper() for x in next(data,())]
  target=[k for k in ('DOCUMENT','REISSUED TICKET','REISSUED DOCUMENT') if k in headers]
  if len(target)!=1 or headers.count(target[0])!=1 or headers.count('ORIGINAL TICKET')!=1:raise ValueError('Use ORIGINAL TICKET and Document (legacy reissued header is also accepted, but not both).')
  a,b=headers.index('ORIGINAL TICKET'),headers.index(target[0])
  for line,row in enumerate(data,2):
   if all(x is None or x=='' for x in row):continue
   orig=ticket(row[a]) if a<len(row) else ''; re=ticket(row[b]) if b<len(row) else ''
   if not orig or not re or orig==re:raise ValueError(f'Line {line}: enter two distinct valid ticket numbers as text.')
   old=c.execute('SELECT original FROM ticket_link WHERE reissued=?',(re,)).fetchone()
   if old:
    if old[0]!=orig:raise ValueError(f'Line {line}: reissued ticket {re} already has a different original. No rows imported.')
    skipped+=1;continue
   if root(c,orig)==re:raise ValueError(f'Line {line}: circular ticket chain. No rows imported.')
   if ident is None:ident=c.execute('INSERT INTO ticket_file(period,name,actor,at) VALUES(?,?,?,?)',(period,path.name,actor or getpass.getuser(),stamp)).lastrowid
   c.execute('INSERT INTO ticket_link VALUES(?,?,?)',(re,orig,ident));added+=1
  total=c.execute('SELECT count(*) FROM ticket_link').fetchone()[0]
 return dict(added=added,duplicates=skipped,total=total)


REISSUE_HEAD=('Original Ticket','Reissued Ticket','Root Original Ticket','Coverage month','Source file','Uploaded by','Uploaded UTC')


def matching(c,doc='',period=''):
 """(WITH clause, FROM and WHERE, arguments, original ticket) of the links for a ticket and a month, each optional.
 The original is None when doc is in no link."""
 import engine
 import wildcard
 doc=wildcard.clean(doc);period=engine.period_key(period) if period.strip() else ''
 where=[];args=[];key=''
 if wildcard.used(doc):  # the links written like this; their families are not added
  found,args=wildcard.either(wildcard.ticket('l.reissued',doc),wildcard.ticket('l.original',doc));where.append(found);doc=''
 elif doc:
  if not ticket(doc):raise ValueError('Enter a 10- or 13-digit ticket number, or part of one with %.')
  key=resolve(c,doc)
  if not key:return '','',[],None
  where.append('l.reissued IN (SELECT t FROM family)');args.append(key)
 if period:where.append('t.period=?');args.append(period)
 cte='WITH RECURSIVE family(t) AS (VALUES(?) UNION SELECT l.reissued FROM ticket_link l JOIN family f ON l.original=f.t) ' if doc else ''
 return cte,' FROM ticket_link l JOIN ticket_file t ON t.id=l.file'+(' WHERE '+' AND '.join(where) if where else ''),args,key


def links(c,cte,tail,args,limit=''):
 for r in c.execute(cte+'SELECT l.original,l.reissued,t.period,t.name,t.actor,t.at'+tail+' ORDER BY l.reissued '+limit,args):yield [r[0],r[1],root(c,r[1]),*r[2:]]


def search(home,doc='',period='',page=0,size=25):
 import offsets
 page,size=offsets.paging(page,size)
 with closing(pool.db(home)) as c,c:
  prepare(c);c.execute('BEGIN')
  cte,tail,args,key=matching(c,doc,period)
  if key is None:return dict(headers=REISSUE_HEAD,total=0,page=0,rows=[],original='')
  total=c.execute(cte+'SELECT count(*)'+tail,args).fetchone()[0]
  page=min(page,max(0,(total-1)//size))
  rows=list(links(c,cte,tail,(*args,size,page*size),'LIMIT ? OFFSET ?'))
  return dict(headers=REISSUE_HEAD,total=total,page=page,rows=rows,original=key)


def recalculate(home,sub,period,allowed,actor):
 import engine, offsets
 sub=engine.normalize_sub(sub);period=engine.period_key(period) if period.strip() else ''
 if allowed is not None and sub not in allowed:raise ValueError('This subnominal is outside your write scope.')
 with closing(pool.db(home)) as c,c:
  prepare(c)
  c.execute('CREATE TABLE IF NOT EXISTS reissue_refresh(sub TEXT,period TEXT,actor TEXT,at TEXT,checked INTEGER,matched INTEGER,changed INTEGER)')
  c.execute('BEGIN IMMEDIATE');offsets.active(c,sub)
  checked=matched=changed=0
  query="sub=? AND state IN ('open','pending') AND doc<>''"+(' AND period=?' if period else '')
  args=(sub,period) if period else (sub,)
  for doc,n in c.execute('SELECT doc,count(*) FROM item WHERE '+query+' GROUP BY doc',args):
   original=resolve(c,doc);checked+=n;matched+=n if original else 0
   changed+=c.execute('UPDATE item SET original_ticket=? WHERE '+query+' AND doc=? AND original_ticket<>?',(original,*args,doc,original)).rowcount
  c.execute('INSERT INTO reissue_refresh VALUES(?,?,?,?,?,?,?)',(sub,period,actor,datetime.now(timezone.utc).isoformat(),checked,matched,changed))
  return dict(sub=sub,period=period,checked=checked,matched=matched,changed=changed)
