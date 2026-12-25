import json, getpass
from contextlib import closing
import archive
import engine as e
import datastore

def prepare(c):
 for sql in (
 'CREATE TABLE IF NOT EXISTS intake(file INTEGER PRIMARY KEY, months TEXT, mode TEXT, subs TEXT, removed INTEGER DEFAULT 0)',
 'CREATE TABLE IF NOT EXISTS source_use(file INTEGER,run TEXT,PRIMARY KEY(file,run))',
 'CREATE TABLE IF NOT EXISTS source_audit(file INTEGER, action TEXT, reason TEXT, actor TEXT, stamped TEXT DEFAULT CURRENT_TIMESTAMP)',
 'CREATE TABLE IF NOT EXISTS active_generation_input(role TEXT,period TEXT,file INTEGER REFERENCES files(id),PRIMARY KEY(role,period))',
 # A CCD difference (ccd_diff.py): an upload of kind 'difference' that belongs to the CCD file base of its month.
 # full_name, sha and full_rows are of the file it was taken from; kept: loaded lines that file does not have.
 'CREATE TABLE IF NOT EXISTS ccd_difference(file INTEGER PRIMARY KEY,base INTEGER NOT NULL,full_name TEXT NOT NULL,sha TEXT NOT NULL,full_rows INTEGER NOT NULL,same INTEGER NOT NULL,added INTEGER NOT NULL,changed INTEGER NOT NULL,gone INTEGER NOT NULL,kept INTEGER NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)',
 # The loaded lines a difference takes the place of; line is 0 when nothing takes it.
 'CREATE TABLE IF NOT EXISTS ccd_replaced(old_file INTEGER NOT NULL,old_line INTEGER NOT NULL,file INTEGER NOT NULL,line INTEGER NOT NULL,PRIMARY KEY(old_file,old_line)) WITHOUT ROWID',
 'CREATE INDEX IF NOT EXISTS ccd_replaced_by ON ccd_replaced(file,line)',
 # The files in the archive (archive.py): nothing uses them until they are brought back.
 'CREATE TABLE IF NOT EXISTS intake_archive(file INTEGER PRIMARY KEY)'):
  c.execute(sql)

CCD_CURRENT='NOT EXISTS(SELECT 1 FROM {db}ccd_replaced _r WHERE _r.old_file={t}.file_id AND _r.old_line={t}.line)'  # lines of the ccd table t that no difference replaced

def differences(c,base=None):
 """The CCD differences in use, oldest first; base: only those of this CCD file."""
 return c.execute('SELECT f.*,d.base FROM ccd_difference d JOIN files f ON f.id=d.file LEFT JOIN intake i ON i.file=f.id WHERE coalesce(i.removed,0)=0 AND (? IS NULL OR d.base=?) ORDER BY f.id',(base,base)).fetchall()

def config(role,coverage,options):
 months=sorted({e.period_key(x) for x in coverage.split(',')}); mode=options.get('mode','all');subs=sorted({e.normalize_sub(x) for x in options.get('subs','').split(',') if x.strip()})
 if not 1<=len(months)<=60:raise ValueError('Select 1 to 60 periods.')
 if mode not in ('all','include','exclude') or (mode=='all')==bool(subs):raise ValueError('All uses no codes; Include and Exclude require codes.')
 if role=='CCD' and (mode!='all' or len(months)!=1):raise ValueError('CCD is shared by all subnominals. Register each official coverage month separately; Process Date does not define coverage.')
 if role=='SLP' and (mode!='include' or len(subs)!=1 or len(months)!=1):raise ValueError('SLP requires one specific subnominal and one coverage month; its feed has no validated row-level period.')
 return months,mode,subs

def matches(mode,subs,sub):
 return mode=='all' or (sub in subs if mode=='include' else sub not in subs)

def overlap(a,b):
 m,x=a;n,y=b;x=set(x);y=set(y)
 if 'all' in (m,n):return True
 if m==n:return bool(x&y) if m=='include' else True
 return bool(x-y) if m=='include' else bool(y-x)

def record(r):
 return (json.loads(r['months']) if r['months'] else [r['coverage']],r['mode'] or 'all',json.loads(r['subs']) if r['subs'] else [])

IN_USE='NOT EXISTS(SELECT 1 FROM {db}intake_archive _a WHERE _a.file={t}.id)'  # files of the table files t that are not in the archive

def records(c,role=None,kind=None,archives=False):
 """The registered files, also removed ones. archives: and those in the archive."""
 return c.execute(f"SELECT f.*,i.months,i.mode,i.subs,coalesce(i.removed,0) AS removed,NOT {IN_USE.format(db='',t='f')} AS archived FROM files f LEFT JOIN intake i ON i.file=f.id WHERE (? IS NULL OR f.role=?) AND (? IS NULL OR f.kind=?) AND (? OR {IN_USE.format(db='',t='f')}) ORDER BY f.id",(role,role,kind,kind,archives))

def protected(c,row,home):
 if c.execute('SELECT 1 FROM source_use WHERE file=? LIMIT 1',(row['id'],)).fetchone():return True
 return not row['months'] and any(datastore.area(home,'exception-runs').glob('*/summary.json'))

def reason_text(reason):
 reason=str(reason).strip()
 if not 1<=len(reason)<=500:raise ValueError('Enter a reason (1 to 500 characters).')
 return reason

def drop(c,home,row,reason,action):
 if row['removed']:raise ValueError('This file is already removed.')
 if row['archived']:raise ValueError('This file is in the archive. '+archive.BACK)
 if row['role']=='CCD':
  base=c.execute('SELECT base FROM ccd_difference WHERE file=?',(row['id'],)).fetchone() if row['kind']=='difference' else None
  later=[r['id'] for r in differences(c,base[0] if base else row['id']) if r['id']>row['id']]
  if later:raise ValueError(f'File {", ".join(map(str,later))} holds the CCD difference{"s" if len(later)>1 else ""} loaded after this one for {row["coverage"]}. Remove {"those" if len(later)>1 else "that"} first.')
 if protected(c,row,home):raise ValueError('A processed file or legacy file with uncertain run lineage cannot be removed. Historical evidence is retained.'+(' Load a CCD difference instead: it adds the new and changed lines of a newer file.' if row['role']=='CCD' else ''))
 c.execute('DELETE FROM ccd_replaced WHERE file=?',(row['id'],))
 c.execute('INSERT OR IGNORE INTO intake(file,months,mode,subs) VALUES(?,?,?,?)',(row['id'],json.dumps([row['coverage']]),'all','[]'))
 c.execute('UPDATE intake SET removed=1 WHERE file=?',(row['id'],));c.execute('DELETE FROM active_generation_input WHERE file=?',(row['id'],))
 c.execute('INSERT INTO source_audit(file,action,reason,actor) VALUES(?,?,?,?)',(row['id'],action,reason_text(reason),getpass.getuser()))

def remove(home,ident,reason):
 with closing(e.db(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');row=next((r for r in records(c,archives=True) if r['id']==ident),None)
  if row is None:raise ValueError('File ID not found.')
  drop(c,home,row,reason,'remove')
 return 'Removed from future input selection. Archive and audit retained.'

def register(c,home,ident,role,kind,sha,spec,options):
 months,mode,subs=spec;old=[]
 for month in months:archive.refuse(c,role,month)
 for row in records(c,role,kind,archives=True):
  if row['id']==ident or row['removed']:continue
  rm,rt,rs=record(row)
  if row['sha']==sha:raise ValueError(f'Identical bytes already registered as file {row["id"]}; do not register twice.')
  if set(months)&set(rm) and overlap((mode,subs),(rt,rs)):old.append(row)
 target=options.get('replace','').strip();override=options.get('override')=='yes'
 if target:
  if not target.isdigit():raise ValueError('Enter a numeric replacement file ID.')
  prior=next((r for r in old if r['id']==int(target)),None)
  if prior is None or record(prior)!=spec:raise ValueError('Replacement requires the same periods and scope. Remove a different-scope unprocessed file separately.')
  if len(old)!=1:raise ValueError('Other overlapping files also exist; resolve those before replacement.')
  drop(c,home,prior,options.get('reason',''),'replace')
 elif old:
  if role=='CCD' and kind=='official':raise ValueError(f'File {old[0]["id"]} is the CCD of {months[0]} already. Load this one as a CCD difference: only its new and changed lines are added.')
  if not override or role!='SLP':raise ValueError('Overlapping input scope with file ID(s) '+', '.join(str(r['id']) for r in old)+'. Replace the unprocessed version or choose nonoverlapping coverage.')
  c.execute('INSERT INTO source_audit(file,action,reason,actor) VALUES(?,?,?,?)',(ident,'distinct SLP split',reason_text(options.get('reason','')),getpass.getuser()))
 c.execute('INSERT INTO intake VALUES(?,?,?,?,0) ON CONFLICT(file) DO UPDATE SET months=excluded.months,mode=excluded.mode,subs=excluded.subs,removed=0',(ident,json.dumps(months),mode,json.dumps(subs)))
