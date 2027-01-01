"""Local Windows-account access control and workspace selection.

A person belongs to one group. The group has an access level, for an operator the subnominals to work on, and the rights to release
a month and to load files. features.py says which parts of the app are switched off for everyone, for a group or for a person."""
import getpass
import json
import os
import re
import subprocess
import sys
from collections import OrderedDict
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

import engine
import datastore
import features
import people

ROLES=('viewer','operator','reviewer','admin')
READ=set('reco-steps guide-read guide-picture guide-save line-origin line-origin-export pool-layout-list pool-layout-save pool-layout-use pool-layout-remove issue-sets actions actions-export action-case action-line new-lines limit-steps limit-cases limit-lines input-versions look overview-documents dashboard-comments mi-list mi-invoice mi-words mi-kept mi-kept-lines issue-list issue-names issue-read issue-about issue-export attach-list attach-open attach-save entry-allocations entry-allocation entry-options switch-list share-list manual-suggest-page manual-suggest-lines manual-suggest-export sub-overview sub-movement report-logo reco-due closing-day month-lines month-lines-export ar-export prepared-state prepared-progress sub-parts reco-ready reco-check-export reco-approve-check manual-check update-start update-state update-save service-seen open-tab part-list compute-list jobs-now jobs-all job-stop year-list year-open year-follow year-periods balance-list balance-template dashboard dashboard-items dashboard-export side-list ar-read ar-suggest originals original-save files-board values-options values-summary values-list values-export values-page archive-months dated-list dated-read dated-export dated-compare dated-changes dated-changes-export accounts-lists accounts-read tag-template tag-count tag-read tag-summary entry-preview entry-list entry-list-export entry-detail entry-export entry-incoming entry-incoming-detail entry-todo gap-list gap-read gap-limit ccd-diff-list ccd-diff-export register-files register-export lookup-catalog lookup-file lookup-paste lookup-sheet lookup-run lookup-export lookup-list lookup-save lookup-delete manual-impact-list manual-tolerance coord-status coord-leave coord-request coord-reply short-list short-export ref-codes ref-search emd-search rates-search 360-search 360-export input-review-files input-review-setup input-review-check input-review-values input-review-changes input-review-run input-review-detail input-review-export opening-dashboard custom-catalog custom-run custom-export custom-list custom-save relation-preview paid-search ticket-search release-options period-transactions period-export reconciled-detail reconciled-export appearance save-appearance overview subnominals preferences save-preferences job files ccd pool-list ar-pending annotation-read report-summary report-export reco-detail reco-proposals reco-offsets export-pool run-issues export-offsets opening-status export names name-save open-check open-check-export 360-files 360-pdf split-read split-list'.split())
ADMIN=set('limit-steps-save limit-decide look-save review-save switch-save report-logo-pick report-logo-save closing-day-save prepared-switch prepared-clear erase-look erase-history erase-apply sub-parts-save service-detail maintenance-save maintenance-extend maintenance-say maintenance-end maintenance-through release-pick release-own release-publish release-withdraw year-lost year-delete year-mend restore-pick restore-apply originals-clear archive-list archive-check archive-put archive-back feature-list feature-save settings-group-remove settings-user-remove settings-staff-add settings-history dated-remove account-save account-remove remark-save remark-add remark-remove sub-add sub-remove sub-from-of layout-save gap-limit-save manual-tolerance-save coord-data-share coord-data-copy coord-force coord-shared-test coord-shared-save coord-shared-clear short-configure ref-configure opening-amend-template opening-amend-preview opening-amend relation-save period-pack workspace-backup storage-status storage-compact storage-clean subnominal-save settings-users settings-group-save settings-user-save settings-folder-pick settings-folder-save settings-folder-open opening-delete opening-current opening-template opening-preview pool-opening opening-total'.split())
WRITE=set('reco-steps-save reco-steps-check reco-steps-run issue-lock issue-take issue-text new-lines-add new-lines-undo limit-ask limit-withdraw mi-file mi-read mi-word-save mi-take mi-take-all mi-forget issue-save issue-state issue-say issue-unsay issue-add issue-drop attach-add attach-paste attach-remove entry-allocate entry-allocation-free entry-allocation-none entry-allocation-clear entry-option-save notes-remarks auto-remarks-look auto-remarks-save share-look share-save share-back share-seen manual-suggest manual-suggest-take compute-start compute-stop part-template part-file part-add part-back side-save balance-file balance-paste balance-save entry-find ar-split files-who input-review-save input-review-change values-run emd-coupons dated-save tag-file tag-paste tag-check tag-apply tag-give entry-generate entry-ref entry-clear entry-cancel entry-seen gap-post gap-back ccd-diff-pick ccd-diff-load manual-impact-post short-preview short-commit files-pick files-load register-month register-remove next-tag ticket-recalculate source-remove manual-search manual-preview manual-commit annotation-save reco-generate reco-check reco-approve reco-all-preview reco-all-approve ar-clear pool-release generate upload activate line-split line-join split-template split-file split-paste split-check split-apply split-back ar-ccd manual-take reopen-check reopen-apply notes-template notes-file notes-paste notes-check notes-apply manual-template manual-load manual-add'.split())
UPLOADS=set('files-who upload activate ccd-diff-pick ccd-diff-load files-pick files-load register-month register-remove short-preview short-commit source-remove'.split())  # of WRITE: they need the right to load files
LEVELS=dict(viewer='Viewer',operator='Operator',reviewer='Reviewer',admin='Administrator')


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
   c.execute(features.TABLE)  # by itself, not as a save: a PC whose shared folder cannot be reached still starts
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
 """What a person may do: level, subnominals, release and upload of the group, and off, the parts of the app switched off (features.py)."""
 r=c.execute('SELECT g.*,u.enabled FROM access_user u JOIN access_group g ON g.name=u.group_name WHERE u.account=?',(who,)).fetchone()
 if not r or not r['enabled']:return dict(level='denied',subs='',release=0,upload=0,name='',off={})
 return dict(r,off=features.switched_off(features.rules(c),r['name'],who,r['level']=='admin'))


def permissions(home,who):
 with closing(connect(home)) as c:return get(c,who)


def admin(c,actor):
 if get(c,actor)['level']!='admin':raise ValueError('Only workspace administrators can change Settings.')


def access_list(home,actor):
 """Groups with how many people are in them, people with their names, and for both how many parts of the app are switched off."""
 with closing(connect(home)) as c,c:
  c.execute('BEGIN');admin(c,actor)
  found=features.rules(c);names=people.load(home);groups=[];users=[]
  members={r[0].casefold():r[1] for r in c.execute('SELECT group_name,count(*) FROM access_user GROUP BY group_name')}
  for r in c.execute('SELECT * FROM access_group ORDER BY name'):
   groups.append(dict(r,members=members.get(r['name'].casefold(),0),off=sum(x!='given' for x in features.switched_off(found,r['name']).values())))
  for r in c.execute('SELECT u.*,g.level FROM access_user u JOIN access_group g ON g.name=u.group_name ORDER BY u.account'):
   users.append(dict(r,name=names.get(people.key(r['account']),''),off=sum(x!='given' for x in features.switched_off(found,r['group_name'],r['account']).values()),own=sum(k[:2]==('person',r['account'].casefold()) for k in found)))
  return dict(groups=groups,users=users,me=actor)


def ensure_admin(c,actor):
 if not c.execute("SELECT 1 FROM access_user u JOIN access_group g ON g.name=u.group_name WHERE u.enabled=1 AND g.level='admin' LIMIT 1").fetchone():raise ValueError('Keep at least one enabled administrator.')
 if get(c,actor)['level']!='admin':raise ValueError('You cannot remove your own administrator access.')


def audit(c,actor,event,before,after):
 c.execute('INSERT INTO access_audit(actor,event,detail) VALUES(?,?,?)',(actor,event,json.dumps({'before':before,'after':after},ensure_ascii=False)))


def save_group(home,actor,q):
 """Save a group; q['was']: the name it had, to rename it."""
 name=group_name(q['name']);level=q['level'];was=group_name(q['was']) if q.get('was','').strip() else name
 if level not in ROLES:raise ValueError('Select a valid access level.')
 raw=q.get('subs','').strip()
 subs=','.join(sorted({engine.normalize_sub(v) for v in raw.split(',') if v.strip()})) if level=='operator' else '*' if level in ('reviewer','admin') else ''
 if level=='operator' and not subs:raise ValueError('Assign at least one subnominal to an Operator group.')
 release=int(level=='admin' or (level in ('operator','reviewer') and q.get('release')=='1'))
 upload=int(level=='admin' or (level=='reviewer' and q.get('upload')=='1'))
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');admin(c,actor)
  before=_group(c,was)
  if was.casefold()!=name.casefold():
   if not before:raise ValueError('This group is no longer in the list. Refresh it.')
   if _group(c,name):raise ValueError(f'There is a group {name} already.')
  if before and before['name']!=name:  # a new name: its people and its features go with it
   if was.casefold()==name.casefold():c.execute('PRAGMA defer_foreign_keys=ON');c.execute('UPDATE access_group SET name=? WHERE name=?',(name,was))
   else:c.execute('INSERT INTO access_group VALUES(?,?,?,?,?)',(name,level,subs,release,upload))
   c.execute('UPDATE access_user SET group_name=? WHERE group_name=? COLLATE NOCASE',(name,was));c.execute("UPDATE access_feature SET name=? WHERE scope='group' AND name=?",(name,was))
   if was.casefold()!=name.casefold():c.execute('DELETE FROM access_group WHERE name=?',(was,))
  c.execute('INSERT INTO access_group VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET level=excluded.level,subs=excluded.subs,release=excluded.release,upload=excluded.upload',(name,level,subs,release,upload));ensure_admin(c,actor)
  audit(c,actor,'group saved',before,_group(c,name))
 return 'Group settings saved.'


def _group(c,name):
 r=c.execute('SELECT * FROM access_group WHERE name=?',(name,)).fetchone()
 return dict(r) if r else None


def remove_group(home,actor,name):
 name=group_name(name)
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');admin(c,actor);before=_group(c,name)
  if not before:raise ValueError('This group is no longer in the list. Refresh it.')
  held=c.execute('SELECT count(*) FROM access_user WHERE group_name=? COLLATE NOCASE',(name,)).fetchone()[0]
  if held:raise ValueError(f'{before["name"]} still has {held} {"person" if held==1 else "people"}. Move them to another group first.')
  c.execute('DELETE FROM access_group WHERE name=?',(name,));features.forget(c,'group',name)
  audit(c,actor,'group removed',before,None)
 return f'{before["name"]} was removed.'


def _put_user(c,actor,who,name,enabled,shown=''):
 """Within a save: a person with a group. shown: the name colleagues see; left as it is when blank."""
 group=_group(c,name)
 if not group:raise ValueError('Choose an existing group.')
 before=c.execute('SELECT * FROM access_user WHERE account=?',(who,)).fetchone()
 c.execute('INSERT INTO access_user VALUES(?,?,?) ON CONFLICT(account) DO UPDATE SET group_name=excluded.group_name,enabled=excluded.enabled',(who,group['name'],enabled))
 if shown:people.put(c,who,shown)
 audit(c,actor,'user saved',dict(before) if before else None,dict(c.execute('SELECT * FROM access_user WHERE account=?',(who,)).fetchone(),**(dict(name=shown) if shown else {})))
 return before is None


def save_user(home,actor,q):
 who=username(q['account']);name=group_name(q['group_name']);enabled=int(q.get('enabled')=='1');shown=people.clean(q['name']) if q.get('name','').strip() else ''
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');admin(c,actor)
  _put_user(c,actor,who,name,enabled,shown);ensure_admin(c,actor)
 people.load(home)
 return 'User settings saved.'


def remove_user(home,actor,account):
 who=username(account)
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');admin(c,actor)
  before=c.execute('SELECT * FROM access_user WHERE account=?',(who,)).fetchone()
  if not before:raise ValueError('This person is no longer in the list. Refresh it.')
  c.execute('DELETE FROM access_user WHERE account=?',(who,));features.forget(c,'person',who);ensure_admin(c,actor)
  audit(c,actor,'user removed',dict(before),None)
 return f'{people.show(who)} was removed. What they did keeps their name.'


MOST=500  # people added at a time


def add_staff(home,actor,text,group):
 """Add or change people from a list: a line for each with the account, then the name and the group where they are given, separated by a
 tab, a comma or a semicolon. group: for lines without one. Nothing is saved when a line is wrong."""
 lines=[(n,[x.strip() for x in re.split(r'[\t;,]',line)]) for n,line in enumerate(str(text or '').splitlines(),1) if line.strip(' \t,;')]
 if lines and lines[0][1][0].casefold() in ('account','windows account','user','username'):lines=lines[1:]
 if not lines:raise ValueError('Enter a line for each person: the Windows account, and if you like the name and the group.')
 if len(lines)>MOST:raise ValueError(f'Add at most {MOST} people at a time.')
 wrong=[];todo=OrderedDict()
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');admin(c,actor)
  for n,cells in lines:
   try:
    who=username(cells[0]);shown=people.clean(cells[1]) if len(cells)>1 and cells[1] else '';into=group_name(cells[2] if len(cells)>2 and cells[2] else group or '')
    if not _group(c,into):raise ValueError(f'there is no group {into}.')
    if who in todo:raise ValueError('the account is listed twice.')
    todo[who]=(into,shown)
   except ValueError as exc:wrong.append(f'Line {n}: {exc}')
  if wrong:raise ValueError('Nothing was saved. '+' '.join(wrong[:5])+(f' And {len(wrong)-5} more.' if len(wrong)>5 else ''))
  added=sum(_put_user(c,actor,who,into,1,shown) for who,(into,shown) in todo.items());ensure_admin(c,actor)
 people.load(home)
 return dict(added=added,changed=len(todo)-added)


def feature_list(home,actor):
 """What the Features screen shows: every feature, what is switched off for whom, and the groups and people it can be set for."""
 out=access_list(home,actor)
 with closing(connect(home)) as c:
  return dict(features=features.catalog(),rules=features.listing(c),groups=out['groups'],users=out['users'])


def feature_save(home,actor,scope,name,changes):
 """Switch parts of the app off or on for everyone, a group or a person."""
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');admin(c,actor)
  if scope=='group':
   found=_group(c,group_name(name))
   if not found:raise ValueError('Choose an existing group.')
   name=found['name']
  elif scope=='person':
   name=username(name)
   if not c.execute('SELECT 1 FROM access_user WHERE account=?',(name,)).fetchone():raise ValueError('Choose a person in the list.')
  done=features.change(c,scope,name,changes)
  if done:audit(c,actor,'features changed',dict(scope=scope,name=name,parts={k:b for k,(b,_) in done.items()}),dict(scope=scope,name=name,parts={k:a for k,(_,a) in done.items()}))
 return dict(changed=len(done))


HISTORY=('When (UTC)','By','What','For','Change')
_said=dict(level='Access level',subs='Subnominals',release='Monthly release',upload='Loading files',group_name='Group',enabled='Enabled',name='Name')


def _words(key,value):
 if value is None:return 'none'
 if key in ('release','upload','enabled'):return 'yes' if value else 'no'
 return LEVELS.get(value,value) if key=='level' else 'all' if key=='subs' and value=='*' else str(value) or 'none'


def _change(event,before,after):
 """(for whom, what changed) of a row of the audit, in words."""
 if event=='features changed':
  whom={'everyone':'Everyone','group':f'Group {after["name"]}','person':people.show(after['name'])}[after['scope']]
  named=lambda value:[features.NAMES.get(k,k) for k,v in after['parts'].items() if v is value]
  on=[k for k in after['parts'] if after['parts'][k] or after['parts'][k] is None and after['scope']!='person'];same=named(None) if after['scope']=='person' else []
  found=[('Switched off: ',named(False)),('Allowed: ',[features.NAMES.get(k,k) for k in on]),('As the group: ',same)]
  return whom,'. '.join(head+'; '.join(x) for head,x in found if x)
 if after and 'workspace' in after:return 'Workspace',after['workspace']
 one=after or before or {};whom=people.show(one['account']) if 'account' in one else 'Group '+str(one.get('name',''))
 if not after:return whom,'Removed'
 keys=[k for k in _said if k in after and (before is None or before.get(k)!=after[k]) and not (k=='name' and 'account' not in after and before is None)]
 return whom,('New. ' if before is None else '')+'; '.join(f'{_said[k]}: '+(f'{_words(k,before.get(k))} to ' if before else '')+_words(k,after[k]) for k in keys) or 'No change'


def note(home,actor,event,said):
 """Add something that concerns the whole workspace to the history of the staff and features."""
 with closing(connect(home)) as c,c:
  c.execute('BEGIN IMMEDIATE');audit(c,actor,event,None,dict(workspace=said))


EVENTS={'initialize':'First start','user saved':'Person saved','user removed':'Person removed'}  # others by their own name


def history(home,actor,limit=300):
 """The changes to staff, groups and features, latest first."""
 with closing(connect(home)) as c:
  admin(c,actor);rows=[]
  for r in c.execute('SELECT * FROM access_audit ORDER BY id DESC LIMIT ?',(limit,)):
   try:d=json.loads(r['detail']);whom,said=_change(r['event'],d['before'],d['after'])
   except (ValueError,KeyError,TypeError):whom,said='',r['detail']
   rows.append([r['at'],r['actor'],EVENTS.get(r['event'],r['event'].capitalize()),whom,said])
 return dict(headers=HISTORY,rows=rows)


def scope_set(p):return None if p['subs']=='*' else frozenset(p['subs'].split(','))


def require_scope(p,sub):
 allowed=scope_set(p)
 if allowed is not None and (not sub.strip() or engine.normalize_sub(sub) not in allowed):raise ValueError('Choose a subnominal assigned to your user group for this action.')


def authorize(p,op,q,part=''):
 """Refuse what a person may not do: by the access level first, then by the features switched off. part: the operation whose features
 count, when it is another one."""
 if op=='settings-status':return
 if p['level']=='denied':raise ValueError('This Windows account is not enabled in this workspace. Contact a workspace administrator.')
 if op in ADMIN:
  if p['level']!='admin':raise ValueError('This action requires a workspace administrator.')
 elif op not in READ:
  if op not in WRITE:raise ValueError('Unknown operation.')
  if p['level']=='viewer':raise ValueError('Viewer access is read-only.')
  if op in UPLOADS and not p['upload']:raise ValueError('Your group cannot upload or activate workspace-wide inputs.')
  if op=='pool-release' and not p['release']:raise ValueError('Monthly release is disabled for your group.')
  if op in ('next-tag','ticket-recalculate','reco-generate','reco-check','reco-steps-check','reco-steps-run','reco-all-preview','reco-all-approve','ar-clear','ar-ccd','manual-take','manual-impact-post','manual-suggest','manual-suggest-take','entry-generate','gap-post','entry-allocate','entry-allocation-free','entry-allocation-none','entry-allocation-clear'):require_scope(p,q.get('sub',''))
  if op=='pool-release':
   import coord_ops
   for sub,_ in coord_ops.scopes_of(q):require_scope(p,sub)
 features.check(p,part or op,q)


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
