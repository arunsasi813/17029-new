import unittest, io
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from datetime import date
import engine as e, generation as g, pool, operations as op, reports, intake
from openpyxl import Workbook

class Operations(unittest.TestCase):
 def setUp(self):
  tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.home=Path(tmp.name)
 def test_scoped_exchange_and_replacement(self):
  def put(value,options):
   w=Workbook();header=g.AUX['Exchange IT'];w.active.append(header);w.active.append([value]);b=io.BytesIO();w.save(b);raw=b.getvalue()
   return e.upload(self.home,'Exchange IT','official','2026-09,2026-10','exchange.xlsx',io.BytesIO(raw),len(raw),options)
  opts=dict(mode='exclude',subs='M164');put('first',opts)
  with closing(e.db(self.home)) as c:
   first=g.required(c,'Exchange IT','2026-10','M692')[0]['id']
   self.assertEqual(g.required(c,'Exchange IT','2026-09','M164'),[])
  with self.assertRaises(ValueError):put('second',opts)
  with self.assertRaises(ValueError):put('second',opts|dict(replace=str(first)))
  with closing(e.db(self.home)) as c:self.assertEqual(g.required(c,'Exchange IT','2026-10','M692')[0]['id'],first)
  put('second',opts|dict(replace=str(first),reason='Corrected upload'))
  with closing(e.db(self.home)) as c,c:
   second=g.required(c,'Exchange IT','2026-10','M692')[0]['id'];self.assertNotEqual(first,second);c.execute('INSERT INTO source_use VALUES(?,?)',(second,'test-run'))
  with self.assertRaises(ValueError):intake.remove(self.home,second,'Test protection')
 def test_manual_commit_and_scope(self):
  with closing(pool.db(self.home)) as c,c:
   c.execute('INSERT INTO scope VALUES(?,?,?,?)',('M164','2026-09',1,'0'))
   for doc,val in [('A','100'),('B','-99.99')]:pool.insert(c,'M164','2026-09','SLP',doc,'','','AED',val,val,'x',1,'open',tag='Sale')
  ids=[r[0] for r in op.search(self.home,dict(sub='M164'))['rows']]
  self.assertEqual(len(op.search(self.home,dict(sub='M164',doc='A'))['rows']),1)
  with self.assertRaises(ValueError):op.check(self.home,'M164',ids,{'M692'})
  preview=op.check(self.home,'M164',ids)
  with self.assertRaises(ValueError):op.check(self.home,'M164',ids,token='stale',reason='Reviewed')
  r=op.check(self.home,'M164',ids,token=preview['proof'],reason='Reviewed')
  self.assertTrue(r['waiting'])
  with closing(pool.db(self.home)) as c:  # no line per reconciliation: the difference waits
   self.assertIsNone(c.execute("SELECT 1 FROM item WHERE branch='Exchange Impact'").fetchone())
  self.assertEqual([(x[0],x[5]) for x in op.impacts(self.home,'M164')['rows']],[(r['code'],'0.01')])
  posted=op.post_impacts(self.home,'M164',None,'Month-end impact')
  with closing(pool.db(self.home)) as c:
   self.assertEqual(tuple(c.execute("SELECT aed,reco_group FROM item WHERE branch='Exchange Impact'").fetchone()),('0.01',posted['code']))
  with self.assertRaises(ValueError):op.check(self.home,'M164',ids,token=preview['proof'],reason='Reviewed again')
  op.status(self.home,'M164','0','Freeze for review');self.assertEqual(op.registry(self.home)[0][1],0)
 def test_manual_select_all_filtered(self):
  with closing(pool.db(self.home)) as c,c:
   c.executemany('INSERT INTO scope VALUES(?,?,?,?)', [(sub,'2026-09',1,'0') for sub in ('M164','M692')])
   def add(sub,doc,i,branch='SLP',state='open'):
    pool.insert(c,sub,'2026-09',branch,doc,'','','AED','1','1','x',i,state,tag='Sale')
   for i in range(501):add('M164','TARGET' if i<32 else 'OTHER',i+1)
   add('M164','TARGET',502,state='cleared');add('M164','TARGET',503,branch='Exchange Impact');add('M692','TARGET',504)
  q=dict(sub='M164',doc='target',size=25)
  pages=[op.search(self.home,q|dict(page=i),{'M164'})['rows'] for i in range(2)]
  self.assertEqual([len(x) for x in pages],[25,8])  # the Exchange Impact line as well, not the one that was cleared
  selected=op.search(self.home,q|dict(page=99,selection='all-filtered'),{'M164'})
  self.assertEqual(selected,dict(total=33,ids=[r[0] for r in pages[0]+pages[1]],aed=[r[9] for r in pages[0]+pages[1]],left=0))
  # There is no limit to the number of lines.
  with closing(pool.db(self.home)) as c,c:
   for i in range(900):pool.insert(c,'M692','2026-09','SLP','MANY','','','AED','1','5.00' if i%2 else '-5.00','x',i,'open')
  many=op.search(self.home,dict(sub='M692',doc='MANY',selection='all-filtered'))['ids'];self.assertEqual(len(many),900)
  p=op.check(self.home,'M692',many);self.assertEqual((op.check(self.home,'M692',many,token=p['proof'],reason='All of them')['count'],op.search(self.home,dict(sub='M692',doc='MANY'))['total']),(900,0))
  with self.assertRaisesRegex(ValueError,'at least two'):op.check(self.home,'M692',many[:1])
  with self.assertRaisesRegex(ValueError,'outside'):op.search(self.home,q|dict(selection='all-filtered'),{'M692'})
 def test_detailed_calendar_boundaries(self):
  for stamp,index in [('2026-02-28',0),('2026-03-01',1),('2026-04-01',2),('2026-05-01',3),('2027-01-31',4),('2027-02-01',5)]:
   self.assertEqual(reports.bucket('2026-01-31','2026-01',date.fromisoformat(stamp),True)[0],reports.age_labels(True)[index])
