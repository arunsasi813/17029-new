"""Append-only original/reissued ticket register.

The links are in files (linefiles.py, table ticket_link). load() puts those of some documents into a
temporary table of that name; root(), resolve() and what builds on them read it.
"""
import csv
import re
import getpass
from pathlib import Path
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from itertools import islice
import linefiles
import pool


def prepare(c):
 # Month, file name, user and time are kept once per upload, not on every link.
 c.execute('CREATE TABLE IF NOT EXISTS ticket_file(id INTEGER PRIMARY KEY, period TEXT NOT NULL, name TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL)')
 linefiles.schema(c)


def load(home,c,docs,whole=False):
 """Put the links that resolve() follows for docs into temp.ticket_link of c; whole: their complete families."""
 with linefiles.Lines(home,pool=c) as lines:lines.links(c,docs,whole)


class Asked:
 """What temp.ticket_link says, one question at a time."""
 def __init__(self,c):self.c=c
 def above(self,value):
  """The ticket this one was issued for, or None."""
  row=self.c.execute('SELECT original FROM ticket_link WHERE reissued=?',(value,)).fetchone()
  return row and row[0]
 def named(self,short):
  """The tickets of the register that end in these ten digits; two at most are of interest."""
  return {r[0] for r in self.c.execute('SELECT reissued FROM ticket_link WHERE reissued=? UNION SELECT original FROM ticket_link WHERE original=? UNION SELECT reissued FROM ticket_link WHERE length(reissued)=13 AND substr(reissued,4)=? UNION SELECT original FROM ticket_link WHERE length(original)=13 AND substr(original,4)=?',(short,)*4)}


class Known(Asked):
 """The same from links {reissued: original}, for many documents: a question to the table takes far longer."""
 def __init__(self,links):
  self.up=links;self.ends=defaultdict(set)
  for link in self.up.items():
   for t in link:self.ends[t[-10:]].add(t)
 def above(self,value):return self.up.get(value)
 def named(self,short):return self.ends.get(short,())


def known(home,c,docs):
 """What the register says on docs, for resolve()."""
 with linefiles.Lines(home,pool=c) as lines:return Known(lines.chains(docs))


def linked(home,c,docs,block=50000):
 """(document, what the register says on it, for resolve()) for each of docs. The links of a block of them are looked up at a time, so that any number takes little memory."""
 docs=iter(docs)
 with linefiles.Lines(home,pool=c) as lines:
  while batch:=list(islice(docs,block)):
   links=Known(lines.chains(batch))
   for doc in batch:yield doc,links


def originals(home,c,rows,at=3,block=20000):
 """(row, its original ticket or '') for rows of c with their document in column at. The links of a block of rows are looked up at a time."""
 rows=iter(rows)
 with linefiles.Lines(home,pool=c) as lines:
  while batch:=list(islice(rows,block)):
   docs={r[at] for r in batch if r[at]};links=Known(lines.chains(docs))
   found={d:resolve(links,d) for d in docs}
   for r in batch:yield r,found.get(r[at],'')


_ticket=re.compile(r'[0-9]{10}|[0-9]{13}|[0-9]{3}-[0-9]{10}').fullmatch

def ticket(value):
 s=str(value if value is not None else '').strip()
 return s.replace('-', '') if _ticket(s) else ''


def root(c, value, more={}):
 """The first ticket of a chain. c: a connection with the links loaded, or Known. more: links {reissued: original} that are not in the table yet."""
 links=c if isinstance(c,Asked) else Asked(c);seen=set()
 while value not in seen:
  seen.add(value)
  above=more.get(value) or links.above(value)
  if above is None:return value
  value=above
 raise ValueError('Circular reissue chain is not permitted.')


def resolve(c,doc,either=False):
 """The original ticket of a document, '' when the register does not say. A ticket without its airline code is found by its ten digits when only one
 ends in them. either: a ticket with its airline code also when the register holds it only without one. c: as for root()."""
 key=ticket(doc)
 if not key:return ''
 links=c if isinstance(c,Asked) else Asked(c);named=links.named(key[-10:])
 if key not in named or len(key)==10:
  if len(named)!=1 or len(key)==13 and not (either and key[3:] in named):return ''
  key,=named
 return root(links,key)


def resolve_any(c,doc):
 """resolve(), and for a ticket with its airline code also when the register holds it without one. For views and checks."""
 return resolve(c,doc,True)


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
 path=Path(path);period=engine.period_key(period);stamp=datetime.now(timezone.utc).isoformat()
 with closing(pool.db(home)) as c,c,linefiles.Lines(home,pool=c) as lines,closing(pairs(path)) as data:
  prepare(c)
  headers=[str(x or '').strip().upper() for x in next(data,())]
  target=[k for k in ('DOCUMENT','REISSUED TICKET','REISSUED DOCUMENT') if k in headers]
  if len(target)!=1 or headers.count(target[0])!=1 or headers.count('ORIGINAL TICKET')!=1:raise ValueError('Use ORIGINAL TICKET and Document (legacy reissued header is also accepted, but not both).')
  a,b=headers.index('ORIGINAL TICKET'),headers.index(target[0]);wrong=''
  def read():
   nonlocal wrong
   for line,row in enumerate(data,2):
    if not any(row) and all(x is None or x=='' for x in row):continue
    orig=ticket(row[a]) if a<len(row) else ''; re=ticket(row[b]) if b<len(row) else ''
    if not orig or not re or orig==re:wrong=f'Line {line}: enter two distinct valid ticket numbers as text.';return  # told once the lines above it are checked
    yield line,'1'+re,'1'+orig
  listed=lines.stage(read())
  linefiles.ready(home,c,'ticket_link');c.execute('BEGIN IMMEDIATE')
  added,skipped=new_links(lines,listed) if listed else (0,0)
  if wrong:raise ValueError(wrong)
  if added:
   ident=c.execute('INSERT INTO ticket_file(period,name,actor,at) VALUES(?,?,?,?)',(period,path.name,actor or getpass.getuser(),stamp)).lastrowid
   lines.write('ticket_link',ident,'SELECT substr(CAST(reissued AS VARCHAR),2) AS reissued,substr(CAST(original AS VARCHAR),2) AS original FROM fresh')
  total=sum(linefiles.counts(c,'ticket_link').values())
 return dict(added=added,duplicates=skipped,total=total)


def new_links(lines,listed):
 """Put the links of an upload that the register lacks into the DuckDB table fresh. Returns (how many, how many it has already).
 Stops at the first line that gives a reissued ticket another original, or that closes a ring of tickets.
 A ticket is the number its digits make with a 1 before them, which takes a quarter of the memory of a text."""
 db=lines.staged('listed','line#,reissued#,original#',listed).db;source=lines.source('ticket_link')
 number=lambda name:f'{name}_n+CASE length({name}_c) WHEN 0 THEN 10000000000 WHEN 3 THEN (1000+CAST({name}_c AS BIGINT))*10000000000 END'
 held=f"SELECT {number('reissued')} AS reissued,{number('original')} AS original,0 AS line FROM {source}" if source else 'SELECT * FROM fresh WHERE false'
 db.execute('CREATE TEMP TABLE known(reissued BIGINT,original BIGINT)')
 if source:db.execute(f'INSERT INTO known SELECT reissued,original FROM ({held}) WHERE reissued IN (SELECT reissued FROM listed)')
 db.execute('CREATE TEMP TABLE fresh AS SELECT reissued,original,line FROM listed WHERE reissued NOT IN (SELECT reissued FROM known) QUALIFY row_number() OVER (PARTITION BY reissued ORDER BY line)=1')
 wrong=[(line,f'reissued ticket {str(re)[1:]} already has a different original') for line,re in db.execute(
  'SELECT l.line,l.reissued FROM listed l JOIN (SELECT reissued,original FROM known UNION ALL SELECT reissued,original FROM fresh) k ON k.reissued=l.reissued WHERE k.original<>l.original ORDER BY l.line LIMIT 1').fetchall()]
 # Follow each new link upwards, one ticket at a time. In a ring it comes back to itself; the last line of the ring closes it.
 db.execute('CREATE TEMP TABLE ring(start BIGINT,line BIGINT)');walk='(SELECT reissued AS start,original AS up,line FROM fresh)'
 while db.execute(f'CREATE OR REPLACE TEMP TABLE walk AS SELECT w.start,k.original AS up,greatest(w.line,k.line) AS line FROM {walk} w JOIN (SELECT * FROM fresh UNION ALL {held}) k ON k.reissued=w.up').fetchone()[0]:
  walk='walk';db.execute('INSERT INTO ring SELECT start,line FROM walk WHERE start=up')
  db.execute('DELETE FROM walk WHERE up IN (SELECT start FROM ring)')
 wrong+=[(line,'circular ticket chain') for (line,) in db.execute('SELECT line FROM ring ORDER BY line LIMIT 1').fetchall()]
 if wrong:raise ValueError('Line {}: {}. No rows imported.'.format(*min(wrong)))
 total,added=db.execute('SELECT (SELECT count(*) FROM listed),(SELECT count(*) FROM fresh)').fetchone()
 for name in ('listed','known','walk','ring'):db.execute('DROP TABLE '+name)
 return added,total-added


REISSUE_HEAD=('Original Ticket','Reissued Ticket','Root Original Ticket','Coverage month','Source file','Uploaded by','Uploaded UTC')


def matching(home,c,doc='',period=''):
 """(WITH clause, FROM and WHERE, arguments, original ticket) of the links for a ticket and a month, each optional.
 The original is None when doc is in no link. For a whole ticket its family is loaded into c."""
 import engine
 import wildcard
 doc=wildcard.clean(doc);period=engine.period_key(period) if period.strip() else ''
 where=[];args=[];key=''
 if wildcard.used(doc):  # the links written like this; their families are not added
  found,args=wildcard.either(wildcard.ticket('l.reissued',doc),wildcard.ticket('l.original',doc));where.append(found);doc=''
 elif doc:
  if not ticket(doc):raise ValueError('Enter a 10- or 13-digit ticket number, or part of one with %.')
  load(home,c,[doc],whole=True);key=resolve(c,doc)
  if not key:return '','',[],None
  where.append('l.reissued IN (SELECT t FROM family)');args.append(key)
 if period:where.append('t.period=?');args.append(period)
 cte='WITH RECURSIVE family(t) AS (VALUES(?) UNION SELECT l.reissued FROM ticket_link l JOIN family f ON l.original=f.t) ' if doc else ''
 return cte,' FROM ticket_link l JOIN ticket_file t ON t.id=l.file'+(' WHERE '+' AND '.join(where) if where else ''),args,key


def links(home,c,found,limit=None):
 """The register's rows for what matching() found, each with the first ticket of its chain. limit: (rows, rows before them)."""
 cte,tail,args,key=found
 if key is None:return
 sql=cte+'SELECT l.original,l.reissued,t.period,t.name,t.actor,t.at'+tail+' ORDER BY l.reissued '+('LIMIT ? OFFSET ?' if limit else '');args=(*args,*(limit or ()))
 if cte:  # a family: its links are loaded
  for r in c.execute(sql,args):yield [r[0],r[1],root(c,r[1]),*r[2:]]
  return
 with linefiles.Lines(home,pool=c) as lines:
  rows=iter(lines.register(c,'ticket_link').execute(sql,args))
  while batch:=list(islice(rows,20000)):
   links=Known(lines.chains(r[1] for r in batch))
   for r in batch:yield [r[0],r[1],root(links,r[1]),*r[2:]]


def search(home,doc='',period='',page=0,size=25):
 import offsets
 page,size=offsets.paging(page,size)
 with closing(pool.db(home)) as c,c:
  prepare(c);c.execute('BEGIN')
  found=cte,tail,args,key=matching(home,c,doc,period)
  if key is None:return dict(headers=REISSUE_HEAD,total=0,page=0,rows=[],original='')
  if cte:total=c.execute(cte+'SELECT count(*)'+tail,args).fetchone()[0]
  elif 'l.' in tail.partition(' WHERE ')[2]:
   with linefiles.Lines(home,pool=c) as lines:total=lines.register(c,'ticket_link').execute('SELECT count(*)'+tail,args).fetchone()[0]
  else:
   count=linefiles.counts(c,'ticket_link');total=sum(count.get(r[0],0) for r in c.execute("SELECT id FROM ticket_file t"+(' WHERE t.period=?' if args else ''),args))
  page=min(page,max(0,(total-1)//size))
  return dict(headers=REISSUE_HEAD,total=total,page=page,rows=list(links(home,c,found,(size,page*size))),original=key)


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
  for (doc,n),original in originals(home,c,c.execute('SELECT doc,count(*) FROM item WHERE '+query+' GROUP BY doc',args),0):
   checked+=n;matched+=n if original else 0
   changed+=c.execute('UPDATE item SET original_ticket=? WHERE '+query+' AND doc=? AND original_ticket<>?',(original,*args,doc,original)).rowcount
  c.execute('INSERT INTO reissue_refresh VALUES(?,?,?,?,?,?,?)',(sub,period,actor,datetime.now(timezone.utc).isoformat(),checked,matched,changed))
  return dict(sub=sub,period=period,checked=checked,matched=matched,changed=changed)
