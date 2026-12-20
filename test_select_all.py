import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import offsets, pool

class SelectAll(unittest.TestCase):
 def setUp(self):
  t=TemporaryDirectory();self.addCleanup(t.cleanup);self.home=Path(t.name)
  with closing(pool.db(self.home)) as c,c:
   c.executemany('INSERT INTO scope VALUES(?,?,?,?)',[(s,'2026-09',1,'0') for s in ('M164','M692')])
   for sub,count in [('M164',105),('M692',1)]:
    for i in range(count):
     for branch,value,tag in [('SLP','100','Sale'),('Spreadsheet','-99.99','Others')]:
      pool.insert(c,sub,'2026-09',branch,f'D{i}','','','AED',value,value,'x',1,'open',tag=tag)
  for sub in ('M164','M692'):offsets.generate(self.home,sub,'0.01','exchange')
 def test_all_pages_and_single_impact(self):
  v=offsets.preview_all(self.home,'M164',{'M164'});self.assertEqual((v['count'],v['difference']),(105,'1.05'))
  with self.assertRaises(ValueError):offsets.approve(self.home,None,'exchange','Test',{'M692'},'M164',v['proof'])
  msg=offsets.approve(self.home,None,'exchange','Reviewed',{'M164'},'M164',v['proof'])
  with closing(offsets.connect(self.home)) as c:
   self.assertEqual(tuple(c.execute("SELECT COUNT(*),MIN(aed) FROM item WHERE branch='Exchange Impact'").fetchone()),(1,'1.05'))
  self.assertIn('moved 210 items',msg);self.assertEqual(offsets.listing(self.home,'proposals','M692',0,10)['total'],1)
  with self.assertRaises(ValueError):offsets.approve(self.home,None,'exchange','Retry',{'M164'},'M164',v['proof'])
 def test_regenerated_queue_blocks_entire_batch(self):
  v=offsets.preview_all(self.home,'M164');offsets.generate(self.home,'M164','0.01','exchange')
  with self.assertRaisesRegex(ValueError,'changed'):offsets.approve(self.home,None,'no-line','Reviewed',None,'M164',v['proof'])
  self.assertEqual(offsets.listing(self.home,'proposals','M164',0,10)['total'],105)
  self.assertEqual(offsets.listing(self.home,'offsets','M164',0,10)['total'],0)
