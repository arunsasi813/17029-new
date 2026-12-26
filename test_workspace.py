from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import desktop
import lookup
import notes
import pool
import reports
import offsets
import workspace as w

class Workspace(unittest.TestCase):
 def setUp(self):
  tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name).resolve();self.home=self.base/'local';self.home.mkdir()
  self.owner='corp\\owner';self.operator='corp\\reconciler';self.viewer='corp\\viewer'
  with closing(w.connect(self.home,self.owner)):pass
  w.save_group(self.home,self.owner,dict(name='M164 group',level='operator',subs='M164'))
  w.save_user(self.home,self.owner,dict(account=self.operator,group_name='M164 group',enabled='1'))
  w.save_user(self.home,self.owner,dict(account=self.viewer,group_name='Viewers',enabled='1'))
 def bridge(self,actor):
  with patch('workspace.account',return_value=actor):b=desktop.Bridge(self.home,self.base/'profile.json')
  self.addCleanup(b._pool.shutdown);return b
 def test_gates_at_desktop_boundary(self):
  b=self.bridge(self.operator);v=self.bridge(self.viewer);d=self.bridge('corp\\not-enrolled')
  self.assertTrue(v.call('files',{})['ok']);self.assertFalse(d.call('files',{})['ok']);self.assertEqual(d.call('settings-status',{})['value']['level'],'denied')
  self.assertIn('read-only',v.call('reco-generate',{})['error']);self.assertIn('administrator',b.call('settings-folder-open',{})['error'])
  self.assertIn('assigned',b.call('reco-generate',{'sub':'M692'})['error']);self.assertIn('assigned',b.call('ar-clear',{})['error'])
  self.assertIn('assigned',b.call('generate',dict(subs='M164,M692',periods='2026-09'))['error'])
  self.assertIn('disabled',b.call('pool-release',{'sub':'M164','period':'2026-09'})['error']);self.assertIn('cannot upload',b.call('activate',{})['error'])
  w.save_group(self.home,self.owner,dict(name='M164 group',level='operator',subs='M164',release='1'))
  w.authorize(w.permissions(self.home,self.operator),'pool-release',{'sub':'M164','period':'2026-09'})
  self.assertIn('assigned',b.call('pool-release',{'sub':'M692','period':'2026-09'})['error'])
 def test_admin_protection_and_disable(self):
  with self.assertRaisesRegex(ValueError,'at least one'):w.save_user(self.home,self.owner,dict(account=self.owner,group_name='Administrators'))
  with self.assertRaisesRegex(ValueError,'at least one'):w.save_group(self.home,self.owner,dict(name='Administrators',level='viewer'))
  w.save_user(self.home,self.owner,dict(account=self.viewer,group_name='Viewers'))
  self.assertEqual(w.permissions(self.home,self.viewer)['level'],'denied')
  self.assertEqual(w.permissions(self.home,self.owner)['level'],'admin')
 def test_folder_persistence_no_copy_and_no_unowned_switch(self):
  b=self.bridge(self.owner);target=self.base/'new';target.mkdir();(self.home/'keep.txt').write_text('original')
  b._selected_folder=target
  self.assertFalse(b.call('settings-folder-save',dict(folder=str(target),new='0'))['ok'])
  self.assertTrue(b.call('settings-folder-save',dict(folder=str(target),new='1'))['ok'])
  self.assertEqual(w.configured(b._profile),target); self.assertEqual(b._data,self.home);self.assertFalse((target/'keep.txt').exists());self.assertTrue((self.home/'keep.txt').exists())
  other=self.base/'other';other.mkdir()
  with closing(w.connect(other,'corp\\other')):pass
  with self.assertRaisesRegex(ValueError,'already be an administrator'):w.choose_folder(self.home,other,self.owner,b._profile)
  self.assertEqual(w.configured(b._profile),target)
 def test_proposal_and_bulk_resolve_authority_from_saved_rows(self):
  with closing(pool.db(self.home)) as c,c:
   c.execute('INSERT INTO scope VALUES(?,?,?,?)',('M692','2026-09',1,'0'))
   pool.insert(c,'M692','2026-09','SLP','D','','','AED','20','20','test',1,'open',tag='Sale')
   pool.insert(c,'M692','2026-09','Spreadsheet','D','','','AED','-20','-20','test',2,'open')
   uid=c.execute('SELECT line_uid FROM item ORDER BY id').fetchone()[0]
  allowed=w.scope_set(w.permissions(self.home,self.operator))
  with self.assertRaisesRegex(ValueError,'outside'):reports.save_line(self.home,uid,0,dict(comment='No'),allowed)
  from openpyxl import load_workbook
  x=self.base/'notes.xlsx';reports.export(self.home,'template','M692','',x);b=load_workbook(x);b['Annotations']['L2']='No';b.save(x);b.close()
  data=dict(lookup.read_file(x,'Annotations'),named=True);found=notes.check(self.home,data,notes.described(data)['columns'],'replace',allowed);self.assertEqual(found['lines'],0);self.assertIn('Outside',str(found['not_used']))
  offsets.generate(self.home,'M692','0.01','exchange');key=offsets.listing(self.home,'proposals','M692',0,10)['rows'][0][0]
  with self.assertRaisesRegex(ValueError,'outside'):offsets.approve(self.home,key,'exchange','Test',allowed)
  self.assertEqual(offsets.listing(self.home,'offsets','M692',0,10)['total'],0)
