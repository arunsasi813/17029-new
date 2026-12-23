"""Local Windows-account access control and workspace selection."""
import getpass
import json
import os
import re
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

import engine
import datastore

ROLES=('viewer','operator','reviewer','admin')
READ=set('dated-list dated-read dated-export dated-compare dated-changes dated-changes-export accounts-lists accounts-read tag-template tag-count tag-read tag-summary entry-preview entry-list entry-list-export entry-detail entry-export entry-incoming entry-incoming-detail entry-todo gap-list gap-read gap-limit ccd-diff-list ccd-diff-export register-files register-export lookup-catalog lookup-file lookup-paste lookup-sheet lookup-run lookup-export lookup-list lookup-save lookup-delete manual-impact-list manual-tolerance coord-status coord-leave coord-request coord-reply short-list short-export ref-codes ref-search emd-search rates-search 360-search 360-export input-review-files input-review-run input-review-detail input-review-export opening-dashboard custom-catalog custom-run custom-export custom-list custom-save relation-preview paid-search ticket-search release-options period-transactions period-export reconciled-detail reconciled-export appearance save-appearance overview subnominals preferences save-preferences job files ccd pool-list ar-pending annotation-read report-summary report-export reco-detail reco-proposals reco-offsets export-pool export-offsets opening-status export names name-save open-check open-check-export 360-files 360-pdf split-read split-list'.split())
ADMIN=set('dated-remove account-save account-remove remark-save remark-add remark-remove sub-add sub-remove sub-from-of layout-save gap-limit-save manual-tolerance-save coord-data-share coord-data-copy coord-force coord-shared-test coord-shared-save coord-shared-clear short-configure ref-configure opening-amend-template opening-amend-preview opening-amend relation-save period-pack workspace-backup storage-status storage-compact storage-clean subnominal-save settings-users settings-group-save settings-user-save settings-folder-pick settings-folder-save settings-folder-open opening-delete opening-current opening-template opening-preview pool-opening'.split())
WRITE=set('dated-save tag-file tag-paste tag-check tag-apply tag-give entry-generate entry-ref entry-clear entry-cancel entry-seen gap-post gap-back ccd-diff-pick ccd-diff-load manual-impact-post short-preview short-commit files-pick files-load register-month register-remove next-tag ticket-recalculate source-remove manual-search manual-preview manual-commit annotation-save reco-generate reco-approve reco-all-preview reco-all-approve ar-clear pool-release generate upload activate line-split line-join ar-ccd reopen-check reopen-apply notes-template notes-file notes-paste notes-check notes-apply manual-template manual-load manual-add'.split())


def account():
 if sys.platform=='win32':
  import ctypes
  buf=ctypes.create_unicode_buffer(32768)
  if not ctypes.windll.kernel32.GetSystemDirectoryW(buf,len(buf)):raise RuntimeError('Cannot locate Windows account tools.')
  proc=subprocess.run([str(Path(buf.value)/'whoami.exe')],check=True,capture_output=True,text=True,errors='strict',timeout=8,creationflags=subprocess.CREATE_NO_WINDOW)
  return username(proc.stdout.strip())
 return username(getpass.getuser())


def username(s):
 s=s.strip().casefold()
 if not s or len(s)>180 or any(ord(ch)<32 for ch in s) or '/' in s:raise ValueError('Enter the account exactly as shown in Settings (DOMAIN\\username on Windows).')
 if sys.platform=='win32' and (s.count('\\')!=1 or any(not part for part in s.split('\\'))):raise ValueError('Use DOMAIN\\username or COMPUTER\\username as shown by Windows whoami.')
 return s


def group_name(name):
 name=name.strip()
 if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _.-]{0,47}',name):raise ValueError('Use a group name of 1 to 48 letters, digits, spaces, dots, underscores or hyphens.')
 return name


def connect(home,bootstrap=None):
 if not datastore.exists(home,'access') and bootstrap is None:raise ValueError('Workspace access is not configured.')
 c=datastore.connect(home,'access')
 try:
  if bootstrap is not None:
   with c:
    c.execute('BEGIN IMMEDIATE')
    c.execute('CREATE TABLE IF NOT EXISTS access_group(name TEXT PRIMARY KEY COLLATE NOCASE,level TEXT NOT NULL,subs TEXT NOT NULL,release INTEGER NOT NULL,upload INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS access_user(account TEXT PRIMARY KEY,group_name TEXT NOT NULL REFERENCES access_group(name),enabled INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS access_audit(id INTEGER PRIMARY KEY,actor TEXT NOT NULL,event TEXT NOT NULL,detail TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')
    if not c.execute('SELECT 1 FROM access_group LIMIT 1').fetchone():
     c.executemany('INSERT INTO access_group VALUES(?,?,?,?,?)',[('Administrators','admin','*',1,1),('Reviewers','reviewer','*',0,0),('Viewers','viewer','',0,0)])
     c.execute('INSERT INTO access_user VALUES(?,?,1)',(bootstrap,'Administrators'))
     c.execute('INSERT INTO access_audit(actor,event,detail) VALUES(?,?,?)',(bootstrap,'initialize','First local account enrolled'))
  return c
 except Exception:
  c.close();raise


def get(c,who):
 r=c.execute('SELECT g.*,u.enabled FROM access_user u JOIN access_group g ON g.name=u.group_name WHERE u.account=?',(who,)).fetchone()
 if not r or not r['enabled']:return dict(level='denied',subs='',release=0,upload=0,name='')
 return dict(r)


def permissions(home,who):
 with closing(connect(home)) as c:return get(c,who)


def admin(c,actor):
 if get(c,actor)['level']!='admin':raise ValueError('Only workspace administrators can change Settings.')


def access_list(home,actor):
 with closing(connect(home)) as c,c:
  c.execute('BEGIN');admin(c,actor)
  return dict(groups=[dict(r) for r in c.execute('SELECT * FROM access_group ORDER BY name')],users=[dict(r) for r in c.execute('SELECT * FROM access_user ORDER BY account')])


def ensure_admin(c):
 if not c.execute("SELECT 1 FROM access_user u JOIN access_group g ON g.name=u.group_name WHERE u.enabled=1 AND g.level='admin' LIMIT 1").fetchone():raise ValueError('Keep at least one enabled administrator.')


def audit(c,actor,event,before,after):
 c.execute('INSERT INTO access_audit(actor,event,detail) VALUES(?,?,?)',(actor,event,json.dumps({'before':before,'after':after},ensure_ascii=False)))


def save_group(home,actor,q):
 name=group_name(q['name']);level=q['level']
 if level not in ROLES:raise ValueError('Select a valid access level.')
 raw=q.get('subs','').strip()
 subs=','.join(sorted({engine.normalize_sub(v) for v in raw.split(',') if v.strip()})) if level=='operator' else '*' if level in ('reviewer','admin') else ''
 if level=='operator' and not subs:raise ValueError('Assign at least one subnominal to an Operator group.')
 release=int(level=='admin' or (level in ('operator','reviewer') and q.get('release')=='1'))
 upload=int(level=='admin' or (level=='reviewer' and q.get('upload')=='1'))
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');admin(c,actor)
  before=c.execute('SELECT * FROM access_group WHERE name=?',(name,)).fetchone()
  c.execute('INSERT INTO access_group VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET level=excluded.level,subs=excluded.subs,release=excluded.release,upload=excluded.upload',(name,level,subs,release,upload));ensure_admin(c)
  if get(c,actor)['level']!='admin':raise ValueError('You cannot remove your own administrator access.')
  audit(c,actor,'group saved',dict(before) if before else None,dict(c.execute('SELECT * FROM access_group WHERE name=?',(name,)).fetchone()))
 return 'Group settings saved.'


def save_user(home,actor,q):
 who=username(q['account']);name=group_name(q['group_name']);enabled=int(q.get('enabled')=='1')
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');admin(c,actor)
  group=c.execute('SELECT name FROM access_group WHERE name=?',(name,)).fetchone()
  if not group:raise ValueError('Choose an existing group.')
  before=c.execute('SELECT * FROM access_user WHERE account=?',(who,)).fetchone()
  c.execute('INSERT INTO access_user VALUES(?,?,?) ON CONFLICT(account) DO UPDATE SET group_name=excluded.group_name,enabled=excluded.enabled',(who,group[0],enabled));ensure_admin(c)
  if get(c,actor)['level']!='admin':raise ValueError('You cannot remove your own administrator access.')
  audit(c,actor,'user saved',dict(before) if before else None,dict(c.execute('SELECT * FROM access_user WHERE account=?',(who,)).fetchone()))
 return 'User settings saved.'


def scope_set(p):return None if p['subs']=='*' else frozenset(p['subs'].split(','))


def require_scope(p,sub):
 allowed=scope_set(p)
 if allowed is not None and (not sub.strip() or engine.normalize_sub(sub) not in allowed):raise ValueError('Choose a subnominal assigned to your user group for this action.')


def authorize(p,op,q):
 if op=='settings-status':return
 if p['level']=='denied':raise ValueError('This Windows account is not enabled in this workspace. Contact a workspace administrator.')
 if op in READ:return
 if op in ADMIN:
  if p['level']!='admin':raise ValueError('This action requires a workspace administrator.')
  return
 if op not in WRITE:raise ValueError('Unknown operation.')
 if p['level']=='viewer':raise ValueError('Viewer access is read-only.')
 if op in ('upload','activate','ccd-diff-pick','ccd-diff-load','files-pick','files-load','register-month','register-remove','short-preview','short-commit','source-remove') and not p['upload']:raise ValueError('Your group cannot upload or activate workspace-wide inputs.')
 if op=='pool-release' and not p['release']:raise ValueError('Monthly release is disabled for your group.')
 if op in ('next-tag','ticket-recalculate','reco-generate','reco-all-preview','reco-all-approve','ar-clear','ar-ccd','pool-release','manual-impact-post','entry-generate','gap-post'):require_scope(p,q.get('sub',''))


def profile_file():
 return Path(os.environ.get('LOCALAPPDATA') or str(Path.home()/'.local'/'share'))/'Project17029'/'workspace-location.json'


DRIVES={0:'a drive of unknown type',1:'a location without a drive letter',2:'a removable drive',4:'a network drive',5:'a CD or DVD drive',6:'a RAM disk'}


def local_path(path):
 given=Path(path).expanduser();path=given.resolve(strict=True)
 if not path.is_dir():raise ValueError(f'{given} is not a folder. Select an existing data folder.')
 if sys.platform=='win32':
  import ctypes
  kind=ctypes.windll.kernel32.GetDriveTypeW(path.anchor) if path.anchor else 1
  if kind!=3:
   # A mapped drive letter or a link can lead to a network share: name where it leads.
   where=str(given) if os.path.normcase(str(given))==os.path.normcase(str(path)) else f'{given} (which leads to {path})'
   raise ValueError(f'{where} is on {DRIVES.get(kind,"an unsupported drive")}. The app does not open its databases there, '
                    'because database files on a network or removable drive can be damaged when the connection drops or two PCs write at once. '
                    'To share data through a network folder, an administrator chooses it in Settings > Data folder: '
                    'the app keeps the shared data there in a safe form and each PC works on its own local copy.')
  for key in ('OneDrive','OneDriveCommercial','OneDriveConsumer'):
   root=os.environ.get(key)
   if root and path.is_relative_to(Path(root).resolve()):raise ValueError('Select a folder outside OneDrive sync.')
 return path


def startup_folder(explicit,profile,default):
 """The data folder to open at launch, and a warning when the saved one cannot be used.

 A saved folder that is refused (network or removable drive, missing, unreadable setting) must
 not stop the app from opening: it opens the default local folder instead and says why, so an
 administrator can choose another folder in Settings. An explicit --data-dir is not replaced."""
 if explicit:
  explicit.mkdir(parents=True,exist_ok=True)
  return local_path(explicit),''
 try:selected=configured(profile) if profile else None
 except ValueError as exc:selected,reason=None,str(exc)
 else:
  if selected is None:
   default.mkdir(parents=True,exist_ok=True)
   return local_path(default),''
  try:return local_path(selected),''
  except ValueError as exc:reason=str(exc)
  except OSError:reason=f'{selected} does not exist or cannot be reached.'
 default.mkdir(parents=True,exist_ok=True);fallback=local_path(default)
 return fallback,(f'The saved data folder could not be used. {reason} The app opened the local folder {fallback} instead: '
                  'check that you are in the right workspace before making changes. An administrator can choose another local folder in Settings > Data folder.')


def configured(profile):
 if not profile.exists():return None
 try:
  obj=json.loads(profile.read_text(encoding='utf-8'));p=obj['data_dir']
  if not isinstance(p,str):raise ValueError('Invalid folder setting.')
  return Path(p)
 except (OSError,ValueError,KeyError,TypeError) as exc:raise ValueError('The saved data folder setting is unreadable. Restore it or launch with an explicit local data folder.') from exc


def save_location(profile,target):
 profile.parent.mkdir(parents=True,exist_ok=True);tmp=None
 try:
  with NamedTemporaryFile(mode='w',encoding='utf-8',dir=profile.parent,delete=False) as f:
   tmp=Path(f.name);json.dump({'data_dir':str(target)},f)
  os.replace(tmp,profile)
 finally:
  if tmp:tmp.unlink(missing_ok=True)


def choose_folder(current,target,who,profile,new=False):
 with closing(connect(current)) as c:admin(c,who)
 if not profile:raise ValueError('This launch uses an explicit data directory. Use the normal launcher to save a folder change.')
 try:target=local_path(target)
 except OSError as exc:raise ValueError('The selected folder is not accessible.') from exc
 if target==current.resolve():
  save_location(profile,target);return 'Current folder retained. Any pending folder change was cancelled.'
 if new:
  if any(target.iterdir()):raise ValueError('A new workspace needs an empty folder. No data was moved.')
  with closing(connect(target,who)):pass
 else:
  if not datastore.is_workspace(target):raise ValueError('No Project 17029 workspace found in this folder. For an empty folder, select New workspace.')
  if datastore.exists(target,'access'):
   if permissions(target,who)['level']!='admin':raise ValueError('Your account must already be an administrator in the target workspace.')
  else:
   # Legacy local workspaces have no access registry until initialized by the owner.
   with closing(connect(target,who)):pass
 save_location(profile,target)
 return 'Saved. Close and reopen the app to use the selected folder. No existing files were moved.'
