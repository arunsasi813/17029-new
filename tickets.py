"""Append-only original/reissued ticket register.

The links are in files (linefiles.py, table ticket_link). load() puts those of some documents into a
temporary table of that name; root(), resolve() and what builds on them read it.
"""
import csv
import json
import re
import getpass
from array import array
from bisect import bisect_left
from pathlib import Path
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from itertools import islice
import archive
import datastore
import headings
import linefiles
import originals as uploaded_files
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


CIRCLE='Circular reissue chain is not permitted.'
TEN=10**10  # the ten digits of a ticket without its airline code
_number=lambda name:f'{name}_n+CASE length({name}_c) WHEN 0 THEN {TEN} WHEN 3 THEN (1000+CAST({name}_c AS BIGINT))*{TEN} END'
_SPACE=''.join(ch for ch in map(chr,range(0x3001)) if ch.isspace())  # what str.strip() takes off


def climb(lines,either=False,exact=False):
 """For the tickets in the table asked(k) of lines.db: the table top(k,t), what resolve() says on each, without those it says nothing on.

 A ticket is the number its digits make with a 1 before them. The register is read once for each step up the chains, however many tickets there are.
 either: as in resolve(). exact: they are reissued tickets as the register has them, of which root() is wanted."""
 db=lines.db;source=lines.source('ticket_link');db.execute('CREATE OR REPLACE TABLE top(k BIGINT,t BIGINT)')
 if not source:return
 above=f"SELECT {_number('reissued')} AS reissued,{_number('original')} AS original FROM {source} WHERE reissued_n IN (SELECT n FROM {{}})"
 db.execute(f'CREATE OR REPLACE TEMP TABLE seen AS SELECT DISTINCT k%{TEN} AS n FROM asked')
 db.execute('CREATE OR REPLACE TEMP TABLE link AS '+above.format('seen'))
 if exact:db.execute('CREATE OR REPLACE TEMP TABLE walk AS SELECT DISTINCT k,k AS up,CAST(0 AS BIGINT) AS mark FROM asked')
 else:  # the tickets of the register that end in the ten digits: as resolve() chooses among them
  db.execute(f"""CREATE OR REPLACE TEMP TABLE walk AS WITH name AS (SELECT reissued AS t FROM link UNION SELECT {_number('original')} FROM {source} WHERE original_n IN (SELECT n FROM seen)),
   one AS (SELECT t%{TEN} AS n,count(*) AS many,min(t) AS t FROM name GROUP BY 1)
   SELECT k,up,CAST(0 AS BIGINT) AS mark FROM (SELECT a.k,CASE WHEN a.k>={1000*TEN} AND name.t IS NOT NULL THEN a.k WHEN one.many=1 AND (a.k<{1000*TEN}{f' OR one.t<{1000*TEN}' if either else ''}) THEN one.t END AS up
    FROM (SELECT DISTINCT k FROM asked) a JOIN one ON one.n=a.k%{TEN} LEFT JOIN name ON name.t=a.k) WHERE up IS NOT NULL""")
 step=0
 while True:
  db.execute('INSERT INTO top SELECT k,up FROM walk WHERE up NOT IN (SELECT reissued FROM link)')
  if not db.execute('CREATE OR REPLACE TEMP TABLE walk AS SELECT w.k,l.original AS up,w.mark FROM walk w JOIN link l ON l.reissued=w.up').fetchone()[0]:break
  if db.execute('SELECT 1 FROM walk WHERE up=mark LIMIT 1').fetchone():raise ValueError(CIRCLE)
  step+=1
  if not step&(step-1):db.execute('UPDATE walk SET mark=up')  # in a ring a later step comes back to one of these
  if db.execute(f'CREATE OR REPLACE TEMP TABLE more AS SELECT DISTINCT up%{TEN} AS n FROM walk WHERE up%{TEN} NOT IN (SELECT n FROM seen)').fetchone()[0]:
   db.execute('INSERT INTO link '+above.format('more'));db.execute('INSERT INTO seen SELECT n FROM more')
 for name in ('seen','link','walk','more'):db.execute(f'DROP TABLE IF EXISTS {name}')


def below(lines):
 """After climb(): the table family(t,m) of lines.db, with every ticket m the register leads back to an original t of top, and t itself."""
 db=lines.db;source=lines.source('ticket_link')
 db.execute('CREATE OR REPLACE TABLE family AS SELECT DISTINCT t,t AS m FROM top')
 db.execute('CREATE OR REPLACE TEMP TABLE step AS SELECT t,m FROM family')
 while source and db.execute(f"""CREATE OR REPLACE TEMP TABLE step AS SELECT DISTINCT s.t,l.reissued AS m FROM step s JOIN (SELECT {_number('reissued')} AS reissued,{_number('original')} AS original FROM {source}
   WHERE original_n IN (SELECT m%{TEN} FROM step)) l ON l.original=s.m WHERE NOT EXISTS(SELECT 1 FROM family f WHERE f.t=s.t AND f.m=l.reissued)""").fetchone()[0]:
  db.execute('INSERT INTO family SELECT t,m FROM step')
 db.execute('DROP TABLE step')


def _key(sql):
 """SQL: the number the digits of a document make with a 1 before them, NULL when it is no ticket(). sql: the document."""
 text=f"CASE WHEN length({sql})<15 AND right({sql},1) BETWEEN '0' AND '9' AND left({sql},1) BETWEEN '0' AND '9' THEN {sql} ELSE trim({sql},'{_SPACE}') END"
 return f"CASE WHEN regexp_full_match({text},'([0-9]{{3}}-?)?[0-9]{{10}}') THEN CAST('1'||replace({text},'-','') AS BIGINT) END"


def with_original(sql):
 """(join, column): SQL for the original ticket of the document sql, '' without one, from the table top that climb() and among() leave."""
 return f'LEFT JOIN top ON top.k={_key(sql)}',"coalesce(substr(CAST(top.t AS VARCHAR),2),'')"


class Originals:
 """What resolve() says on any number of documents. One that has an original takes 16 bytes here.

 lines: open line files of the pool. docs: the documents, or texts with many of them on a line each. found, args: SQL as for lines.execute() that gives more.
 either, exact: as for climb(), whose table top stays for with_original()."""
 def __init__(self,lines,docs=(),found='',args=(),either=False,exact=False):
  self.tickets,self.roots=array('q'),array('q')
  db=lines.db;db.execute('CREATE OR REPLACE TEMP TABLE asked(k BIGINT)')
  if not lines.source('ticket_link'):climb(lines);return
  text=lines.listed('d',docs)
  for sql,more in ([(f'SELECT d FROM {text}',())] if text else [])+([(lines.dialect(found,args),args)] if found else []):
   db.execute(f"INSERT INTO asked SELECT DISTINCT k FROM (SELECT {_key('d')} AS k FROM ({sql}) x(d)) WHERE k IS NOT NULL",list(more))
  climb(lines,either,exact)
  cur=db.execute('SELECT k,t FROM top ORDER BY k')
  while batch:=cur.fetchmany(50000):
   for held,values in zip((self.tickets,self.roots),zip(*batch)):held.extend(values)
  db.execute('DROP TABLE asked')

 def items(self):
  """(ticket as a number, its original) for the documents that have one."""
  return ((k,str(root)[1:]) for k,root in zip(self.tickets,self.roots))

 def __call__(self,doc):
  """The original ticket of one of the documents, or ''."""
  t=ticket(doc)
  if not t:return ''
  k=int('1'+t);i=bisect_left(self.tickets,k)
  return str(self.roots[i])[1:] if i<len(self.tickets) and self.tickets[i]==k else ''


def among(lines,count,docs=(),found='',args=()):
 """A function that gives the original ticket of one of some documents, or '', and the table top for with_original(). count: how many they are: for a
 few the register is searched, for many it is read once. docs, found, args: as for Originals."""
 if count>2000:return Originals(lines,docs,found,args)
 docs={*docs,*(r[0] for r in lines.execute(found,args))} if found else set(docs)
 links=Known(lines.chains(docs));of={d:t for d in docs if d and (t:=resolve(links,d))}
 (k,ks),(t,ts)=(linefiles.many(('1'+x for x in found),'BIGINT') for found in (zip(*{ticket(d):o for d,o in of.items()}.items()) if of else ((),())))
 lines.db.execute(f'CREATE OR REPLACE TABLE top AS SELECT {k} AS k,{t} AS t',[ks,ts])
 return lambda doc:of.get(doc,'')


def originals(home,c,rows,at=3,every=None,block=2000,archives=False):
 """(row, its original ticket or '') for rows of c with their document in column at. every: a function that gives, with line files open for it, the
 Originals of the documents of all the rows. It is asked when there are more than a block of them; otherwise a block of them is looked up at a time.
 archives: also by links in the archive."""
 rows=iter(rows);of=None
 with linefiles.Lines(home,pool=c,archives=archives) as lines:
  while batch:=list(islice(rows,block)):
   if of is None and every and len(batch)==block:of=every(lines)
   if of is not None:
    for r in batch:yield r,of(r[at])
    continue
   docs={r[at] for r in batch if r[at]};links=Known(lines.chains(docs))
   found={d:resolve(links,d) for d in docs}
   for r in batch:yield r,found.get(r[at],'')


_ticket=re.compile(r'[0-9]{10}|[0-9]{13}|[0-9]{3}-[0-9]{10}').fullmatch

def ticket(value):
 if type(value) is float and value.is_integer():value=int(value)  # Excel can keep 1762858000001 as 1.762858000001E12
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
 raise ValueError(CIRCLE)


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


def target(row):
 """The places of the original and of the reissued ticket in a row of headings, or None."""
 heads=[headings.plain(x) for x in row];new=[k for k in ('document','reissued ticket','reissued document') if k in heads]
 if not new or 'original ticket' not in heads:return None
 if len(new)>1 or heads.count(new[0])!=1 or heads.count('original ticket')!=1:raise ValueError('The reissued ticket is there in two columns. Use ORIGINAL TICKET and Document (legacy reissued header is also accepted, but not both).')
 return heads.index('original ticket'),heads.index(new[0])


def pairs(path):
 """The number of the row with the headings, then that row and those below it."""
 if path.suffix.lower()=='.xlsx':
  from openpyxl import load_workbook
  w=load_workbook(path,read_only=True,data_only=False)
  try:
   for ws in w.worksheets:  # the sheet with the headings, whatever it is called and wherever they stand
    ws.reset_dimensions();heads=next((n for n,r in enumerate(ws.iter_rows(max_row=15,values_only=True),1) if target(r)),None)
    if heads:yield heads;yield from ws.iter_rows(min_row=heads,values_only=True);return
   yield 1;yield ()
  finally:w.close()
 elif path.suffix.lower()=='.csv':
  with path.open(encoding='utf-8-sig',newline='') as f:yield 1;yield from csv.reader(f)
 else:raise ValueError('Select a CSV or XLSX file.')


def upload(home,path,period,actor=''):
 import engine
 path=Path(path);period=engine.period_key(period);datastore.fits(home,path);stamp=datetime.now(timezone.utc).isoformat()
 with closing(pool.db(home)) as c,c,linefiles.Lines(home,pool=c,archives=True) as lines,closing(pairs(path)) as data:  # a link in the archive is not added again
  prepare(c)
  top=next(data);found=target(next(data,()))
  if not found:raise ValueError('Use ORIGINAL TICKET and Document (legacy reissued header is also accepted, but not both).')
  (a,b),wrong=found,''
  def read():
   nonlocal wrong
   for line,row in enumerate(data,top+1):
    if not any(row) and all(x is None or x=='' for x in row):continue
    orig=ticket(row[a]) if a<len(row) else ''; re=ticket(row[b]) if b<len(row) else ''
    if not orig or not re or orig==re:wrong=f'Line {line}: enter two distinct valid ticket numbers as text.';return  # told once the lines above it are checked
    yield line,'1'+re,'1'+orig
  listed=lines.stage(read())
  linefiles.ready(home,c,'ticket_link');c.execute('BEGIN IMMEDIATE');archive.refuse(c,'Reissue',period)
  added,skipped=new_links(lines,listed) if listed else (0,0)
  if wrong:raise ValueError(wrong)
  if added:
   ident=c.execute('INSERT INTO ticket_file(period,name,actor,at) VALUES(?,?,?,?)',(period,path.name,actor or getpass.getuser(),stamp)).lastrowid
   lines.write('ticket_link',ident,'SELECT substr(CAST(reissued AS VARCHAR),2) AS reissued,substr(CAST(original AS VARCHAR),2) AS original FROM fresh')
   uploaded_files.keep(c,home,path,'Reissue',ident,actor)
  total=sum(linefiles.counts(c,'ticket_link').values())
 return dict(added=added,duplicates=skipped,total=total)


def new_links(lines,listed):
 """Put the links of an upload that the register lacks into the DuckDB table fresh. Returns (how many, how many it has already).
 Stops at the first line that gives a reissued ticket another original, or that closes a ring of tickets.
 A ticket is the number its digits make with a 1 before them, which takes a quarter of the memory of a text."""
 db=lines.staged('listed','line#,reissued#,original#',listed).db;source=lines.source('ticket_link')
 held=f"SELECT {_number('reissued')} AS reissued,{_number('original')} AS original,0 AS line FROM {source}" if source else 'SELECT * FROM fresh WHERE false'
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
 """(WITH clause, FROM and WHERE, arguments, original ticket, what Lines.view() gets as wanted) of the links for a ticket and a month,
 each optional. The original is None when doc is in no link. For a whole ticket its family is loaded into c."""
 import engine
 import wildcard
 doc=wildcard.clean(doc);period=engine.period_key(period) if period.strip() else ''
 where=[];args=[];key='';wanted=[]
 if wildcard.used(doc):  # the links written like this; their families are not added
  wanted=[(col,doc) for col in ('reissued','original')];found,args=wildcard.either(*(wildcard.ticket('l.'+col,doc) for col,_ in wanted));where+=['l.near',found];doc=''
 elif doc:
  if not ticket(doc):raise ValueError('Enter a 10- or 13-digit ticket number, or part of one with %.')
  load(home,c,[doc],whole=True);key=resolve(c,doc)
  if not key:return '','',[],None,[]
  where.append('l.reissued IN (SELECT t FROM family)');args.append(key)
 if period:where.append('t.period=?');args.append(period)
 cte='WITH RECURSIVE family(t) AS (VALUES(?) UNION SELECT l.reissued FROM ticket_link l JOIN family f ON l.original=f.t) ' if doc else ''
 return cte,' FROM ticket_link l JOIN ticket_file t ON t.id=l.file'+(' WHERE '+' AND '.join(where) if where else ''),args,key,wanted


def links(home,c,found,limit=None,cells=None):
 """The register's rows for what matching() found, each with the first ticket of its chain. limit: (rows, rows before them). cells: that of
 report_style, for rows of a sheet."""
 cte,tail,args,key,wanted=found
 if key is None:return
 sql=cte+'SELECT l.original,l.reissued,t.period,t.name,t.actor,t.at'+tail+' ORDER BY l.reissued '+('LIMIT ? OFFSET ?' if limit else '');args=(*args,*(limit or ()))
 if cte:  # a family: its links are loaded
  for r in c.execute(sql,args):yield [r[0],r[1],root(c,r[1]),*r[2:]]
  return
 with linefiles.Lines(home,pool=c) as lines:
  lines.register(c,'ticket_link',wanted=wanted)
  if cells:
   Originals(lines,found='SELECT l.reissued'+tail,args=args,exact=True);join,top=with_original('l.reissued');on='t.id=l.file'
   actor=cells.person('t.actor',[r[0] for r in c.execute('SELECT DISTINCT actor FROM ticket_file')])
   yield from cells.rows(lines,('l.original','l.reissued',top,'t.period','t.name',actor,'t.at'),tail.replace(on,f'{on} {join}',1)+' ORDER BY l.reissued',args)
   return
  rows=lines.execute(sql,args).fetchall();links=Known(lines.chains(r[1] for r in rows))
  for r in rows:yield [r[0],r[1],root(links,r[1]),*r[2:]]


def search(home,doc='',period='',page=0,size=25):
 import offsets
 page,size=offsets.paging(page,size)
 with closing(pool.db(home)) as c,c:
  prepare(c);c.execute('BEGIN')
  found=cte,tail,args,key,wanted=matching(home,c,doc,period)
  import engine
  note=archive.note(c,'Reissue',engine.period_key(period) if period.strip() else '')
  if key is None:return dict(headers=REISSUE_HEAD,total=0,page=0,rows=[],original='',note=note)
  if cte:total=c.execute(cte+'SELECT count(*)'+tail,args).fetchone()[0]
  elif wanted:
   with linefiles.Lines(home,pool=c) as lines:total=lines.register(c,'ticket_link',wanted=wanted).execute('SELECT count(*)'+tail,args).fetchone()[0]
  else:
   count=linefiles.counts(c,'ticket_link');total=sum(count.get(r[0],0) for r in c.execute("SELECT id FROM ticket_file t"+(' WHERE t.period=?' if args else ''),args))
  page=min(page,max(0,(total-1)//size))
  return dict(headers=REISSUE_HEAD,total=total,page=page,rows=list(links(home,c,found,(size,page*size))),original=key,note=note)


def recalculate(home,sub,period,allowed,actor,more='',save=lambda label,fn:fn(),say=lambda text:None):
 """Give the open lines of a subnominal their original ticket. more: months of earlier financial years to read as well, as years.also() has
 them. The register is read first; save(label, fn) runs the save, which takes a moment."""
 import years
 with years.reading(home,more) as said:
  done=_recalculate(home,sub,period,allowed,actor,save,say)
 return dict(done,note=' '.join(filter(None,(said,done['note']))))


def _recalculate(home,sub,period,allowed,actor,save,say):
 import computed, engine, offsets
 sub=engine.normalize_sub(sub);period=engine.period_key(period) if period.strip() else ''
 if allowed is not None and sub not in allowed:raise ValueError('This subnominal is outside your write scope.')
 query="sub=? AND state IN ('open','pending') AND doc<>''"+(' AND period=?' if period else '')
 args=(sub,period) if period else (sub,)
 with closing(pool.db(home)) as c,c:
  prepare(c)
  c.execute('CREATE TABLE IF NOT EXISTS reissue_refresh(sub TEXT,period TEXT,actor TEXT,at TEXT,checked INTEGER,matched INTEGER,changed INTEGER)')
  c.execute('BEGIN');offsets.active(c,sub);last=c.execute('SELECT coalesce(max(id),0) FROM item').fetchone()[0]
  checked=matched=kept=0;away=archive.aside(c,'Reissue');new=[]
  with linefiles.choosing():uses=used(c)  # what every run has
  say('Following the reissue links')
  every=lambda lines:Originals(lines,(r[0] for r in c.execute('SELECT DISTINCT doc FROM item WHERE '+query,args)))
  for (doc,n,low,high,has),original in originals(home,c,c.execute("SELECT doc,count(*),min(original_ticket),max(original_ticket),sum(original_ticket<>'') FROM item WHERE "+query+' GROUP BY doc',args),0,every):
   checked+=n;matched+=n if original else 0
   if away and not original:kept+=has;continue  # its link may be in the archive: what was found before stays
   if low!=original or high!=original:new.append((original,*args,doc,original))
  note=archive.note(c,'Reissue')
 def keep():
  with closing(pool.db(home)) as c,c:
   c.execute('BEGIN IMMEDIATE');offsets.active(c,sub)
   changed=c.executemany('UPDATE item SET original_ticket=? WHERE '+query+' AND doc=? AND original_ticket<>?',new).rowcount if new else 0
   c.execute('INSERT INTO reissue_refresh VALUES(?,?,?,?,?,?,?)',(sub,period,actor,datetime.now(timezone.utc).isoformat(),checked,matched,changed))
   computed.note(c,'reissue',sub,actor,f'{matched:,} of {checked:,} open lines have an original ticket',period,dict(reissue=uses),last)
   return changed
 say('Saving the original tickets')
 return dict(sub=sub,period=period,checked=checked,matched=matched,changed=save('Reissue recalculation',keep),kept=kept,note=note)


def used(c):
 """The uploads of the Reissue Pool in use, in short: kept with a computation, so that a screen can say whether they changed later."""
 ids=linefiles.used(c,'ticket_link',[r[0] for r in c.execute('SELECT id FROM ticket_file')])
 return sha256(json.dumps(sorted(x for x in ids if x is not None)).encode()).hexdigest()[:12] if ids else ''
