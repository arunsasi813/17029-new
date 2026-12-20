from contextlib import closing
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openpyxl import load_workbook
import offsets as o
import pool

class Offsets(unittest.TestCase):
 def setUp(self):
  tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.home=Path(tmp.name)
  with closing(pool.db(self.home)) as c,c:
   c.executemany('INSERT INTO scope VALUES (?, ?, ?, ?)', [('M164','2026-09',1,'0'),('M692','2026-09',1,'0'),('M695','2026-09',0,'0')])
 def row(self,doc,tag,aed,branch='SLP',sub='M164',state='open'):
  with closing(pool.db(self.home)) as c,c:pool.insert(c,sub,'2026-09',branch,doc,'','','AED',aed,aed,'sample',1,state,tag=tag)
 def rows(self,sql,args=()):
  with closing(o.connect(self.home)) as c:return [tuple(r) for r in c.execute(sql,args)]
 def test_rules_and_two_treatments(self):
  for doc,tag,x,branch in [('00001','Sale','100','SLP'),('00001','Sale','-99.99','CCD'),('00002','Refund','-50','SLP'),('00002','Refund','49.99','CCD'),('CROSS','Sale','10','SLP'),('CROSS','Refund','-10','SLP'),('OUT','Sale','100','SLP'),('OUT','Sale','-99.98','SLP'),('MIX','Sale','50','SLP'),('MIX','Sale','-49.99','Spreadsheet'),('RAP','Refund','-60','CCD'),('RAP','','60','Receivables'),('UNKNOWN','Sale','100','SLP'),('UNKNOWN','','-100','CCD')]:self.row(doc,tag,x,branch)
  self.row('OUT','Sale','-100',sub='M692')
  r=o.generate(self.home,'M164','0.01','exchange');self.assertEqual((r['auto'],r['proposed'],r['moved'],r['unclassified']),(2,2,4,1))
  self.assertTrue(all(r[0].startswith('AUTO-') for r in self.rows('SELECT id FROM offset_group')))
  self.assertEqual(self.rows("SELECT aed FROM item WHERE branch='Exchange Impact' ORDER BY aed"),[])
  keys={r[2]:r[0] for r in o.listing(self.home,'proposals','M164',0,10)['rows']}
  self.assertEqual(o.detail(self.home,keys['MIX'],0,10)['total'],2)
  self.assertEqual(self.rows("SELECT count(*) FROM item WHERE doc='MIX' AND state='open'"),[(2,)])
  self.assertRegex(o.approve(self.home,keys['MIX'],'no-line','Approve Spreadsheet'),r'^[0-9A-Z]{6}\b')
  with self.assertRaisesRegex(ValueError,'no longer pending'):o.approve(self.home,keys['MIX'],'exchange','Repeat')
  o.approve(self.home,keys['RAP'],'exchange','Approve Receivables')
  self.assertEqual(self.rows("SELECT residual,impact,unrepresented,day FROM offset_group WHERE doc='MIX'"),[('0.01','0','0.01',date.today().isoformat())])
  self.assertEqual(self.rows("SELECT count(*) FROM item WHERE doc IN ('CROSS','OUT','UNKNOWN') AND state='offset'"),[(0,)])
  path=self.home/'pool.xlsx';o.export_data(self.home,'pool','M164','2026-09',path)
  w=load_workbook(path,read_only=True);data=list(w['Offset No-Line Differences'].values);self.assertEqual(data[1][7],0.01);w.close()
  path=self.home/'offsets.xlsx';o.export_data(self.home,'offsets','M164','',path)
  w=load_workbook(path,read_only=True);lines=list(w['Offset Items'].values);self.assertEqual(len(lines),9);self.assertIn('00001',[r[3] for r in lines]);w.close()
 def test_inactive_and_stale(self):
  with self.assertRaisesRegex(ValueError,'active'):o.generate(self.home,'M695','0.01','exchange')
  self.row('X','Sale','100');self.row('X','','-100','Manual invoice');o.generate(self.home,'M164','0.01','exchange')
  key=o.listing(self.home,'proposals','M164',0,10)['rows'][0][0]
  with closing(pool.db(self.home)) as c,c:c.execute("UPDATE item SET row_token='new-version' WHERE branch='Manual invoice'")
  with self.assertRaisesRegex(ValueError,'changed'):o.approve(self.home,key,'exchange','Review')
  self.assertEqual(self.rows('SELECT count(*) FROM offset_group'),[(0,)])
 def test_old_release_recovers_only_identical_source(self):
  self.row('00004','','2');self.row('00004','','-2','CCD')
  run='a'*32;folder=self.home/'exception-runs'/run;folder.mkdir(parents=True)
  rows=[['M164','2026-09','SLP',branch,'00004','','','Refund','AED',None,None,amt,'sample','2026-09','1','','',None] for branch,amt in [('SLP','2'),('CCD','-2')]]
  (folder/'detail.jsonl').write_text('\n'.join(map(json.dumps,rows)))
  with closing(pool.db(self.home)) as c,c:c.execute('INSERT INTO release(sub,period,run) VALUES (?,?,?)',('M164','2026-09',run))
  self.assertEqual(o.generate(self.home,'M164','0','no-line')['auto'],1)
 def test_opening_tag_round_trip(self):
  import opening_workbook as ow
  path=self.home/'opening.xlsx';ow.save(path,dict(sub='M693',period='2026-08',closing='0'),[('D','','','AED',None,'2','SLP','','Sale'),('D','','','AED',None,'-2','CCD','','Sale')]);preview=pool.preview_opening(path)
  pool.opening(self.home,'M693','2026-08','0',path,preview['sha']);self.assertEqual(o.generate(self.home,'M693','0','no-line')['auto'],1)
