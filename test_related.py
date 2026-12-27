import io
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from openpyxl import Workbook, load_workbook
import engine, pool, reports, offsets, related, workspace


class RelatedTests(unittest.TestCase):
 def setUp(self):
  tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup);self.home=Path(tmp.name);self.actor='corp\\tagger'
  with closing(workspace.connect(self.home,self.actor)):pass
  with closing(pool.db(self.home)) as c,c:
   c.executemany("INSERT INTO scope VALUES (?, '2026-09', 1, '4')", [('M164',),('M692',)])
   for sub,period,state,doc in [('M164','2026-09','open','0000000001'),('M164','2026-09','open','0000000002'),('M164','2026-08','open','0000000003'),('M164','2026-09','open','0000000004'),('M164','2026-10','open','0000000001'),('M692','2026-09','open','0000000001'),('M164','2026-09','offset','0000000001')]:
    pool.insert(c,sub,period,'Sale',doc,'','','AED','1','1','fixture',1,state)
 def upload(self,role,kind,month,docs):
  cols=sorted(engine.SPECS[role][1]);data=[]
  for doc in docs:
   if role=='CCD':d={'Invoice/Credit Note':'100/10-26','Carrier Numeric Code':'176','Document Number':doc,'Billing Currency':'AED','Billed Amount':'1','Sale/Refund':'SALE','Process Date':'2026-10-10','File Name':'fixture'}
   else:d={'Other Reference':f'176-{doc}-A','Account Code':'17029-164','Amount':'1','Amount in Default Currency':'1','Reference No':'12345','Fin. Year':'2026'}
   data.append('|'.join(d.get(k,'X') for k in cols))
  raw=('|'.join(cols)+'\n'+'\n'.join(data)+'\n').encode()
  return engine.upload(self.home,role,kind,month,role+'.dlt',io.BytesIO(raw),len(raw),dict(mode='all' if role=='CCD' else 'include',subs='' if role=='CCD' else 'M164'))
 def test_tag_export_age_and_refresh(self):
  self.upload('CCD','interim','2026-10',['0000000001','0000000003'])
  with self.assertRaisesRegex(ValueError,'No SLP'):related.tag(self.home,'M164','2026-10',self.actor)
  self.upload('SLP','interim','2026-10',['0000000002','0000000003'])
  result=related.tag(self.home,'M164','2026-10',self.actor)
  self.assertEqual((result['checked'],result['matched']),(4,3))
  with closing(pool.db(self.home)) as c:
   self.assertEqual([r[0] for r in c.execute('SELECT next_source FROM item ORDER BY id')], ['CCD','SLP','CCD + SLP','','','',''])
   self.assertEqual([tuple(r) for r in c.execute('SELECT DISTINCT fc,aed FROM item')],[('1.00','1.00')])
  self.assertEqual(pool.list_rows(self.home,'M164','2026-09',pending=False,include_next=True)['rows'][0][-3:],['Yes','2026-10','CCD'])
  self.assertEqual(reports.summary(self.home,'M164',next_status=True)['ageing'][0][:3],['M164','Next month',3])
  self.assertNotIn('Next month',[r[1] for r in reports.summary(self.home,'M164')['ageing']])
  dest=self.home/'pool.xlsx';offsets.export_data(self.home,'pool','M164','2026-09',dest)
  w=load_workbook(dest,read_only=True);rows=list(w['Exception Pool'].values);w.close()
  self.assertEqual(rows[0][-6:],('Next month','Next month coverage','Next month source','Account','Entry','Order code'));self.assertEqual(rows[1][-6:-3],('Yes','2026-10','CCD'))
  dest=self.home/'ageing.xlsx';reports.export(self.home,'report','M164','',dest,view='ageing',next_status=True)
  w=load_workbook(dest,read_only=True);self.assertIn('Next month',[r[8] for r in w['Open Items'].values]);w.close()
  self.upload('CCD','official','2026-10',['0000000004'])
  r=related.tag(self.home,'M164','2026-10',self.actor);self.assertEqual(r['matched'],3);self.assertIn('(official)',r['sources']['CCD'][0])
  with closing(pool.db(self.home)) as c:self.assertEqual([r[0] for r in c.execute('SELECT next_source FROM item ORDER BY id')],['','SLP','SLP','CCD','','',''])
 def test_paid_search_and_duplicate(self):
  path=self.home/'paid.xlsx';w=Workbook();w.active.append(['Tickets','Paid Seat (FC)']);w.active.append(['0000000123','-12.34']);w.active.append([1760000000124,25]);w.save(path);w.close()
  self.assertEqual(related.paid_upload(self.home,path,'2026-10',self.actor)['rows'],2)
  self.assertEqual(related.paid_search(self.home,'0000000123','2026-10')['rows'][0][:5],['2026-10','0000000123',None,'-12.34',None])
  with self.assertRaisesRegex(ValueError,'already registered'):related.paid_upload(self.home,path,'2026-11',self.actor)
  self.assertEqual(related.paid_search(self.home)['total'],2)
