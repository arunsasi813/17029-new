from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openpyxl import load_workbook
import pool
import reports as r
import offsets

class Reports(unittest.TestCase):
 def setUp(self):
  tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.home=Path(tmp.name)
  with closing(pool.db(self.home)) as c,c:
   c.executemany('INSERT INTO scope VALUES(?,?,?,?)',[('M164','2026-09',1,'10'),('M692','2026-09',1,'5')])
   for sub,amt,tag,doc in [('M164','11','Sale','00001'),('M164','-10','Sale','00001'),('M164','9','Refund','00002'),('M692','5','Sale','00001')]:
    pool.insert(c,sub,'2026-09','SLP',doc,'','','AED',amt,amt,'source',1,'open',gl_date='09/30/2026',tag=tag)
   self.ids=[x[0] for x in c.execute('SELECT line_uid FROM item ORDER BY id')]
 def workbook(self):
  p=self.home/'bulk.xlsx';r.export(self.home,'template','M164','2026-09','',p);return p
 def test_line_uid_and_document_scan(self):
  self.assertEqual(len(set(self.ids)),4)
  r.save_line(self.home,self.ids[0],0,{'comment':'Check','notes':'=literal'})
  offsets.generate(self.home,'M164','1','no-line')
  data=r.scan(self.home,'00001',0,25)
  self.assertEqual(data['subnominals'],['M164','M692']);self.assertEqual(data['total'],3)
  self.assertEqual(data['rows'][0][0:3],['Offset Pool','M164',self.ids[0]])
  self.assertEqual(data['rows'][0][15],'Check')
  self.assertEqual(r.scan(self.home,'1',0,25)['total'],0)
  with self.assertRaisesRegex(ValueError,'no longer editable'):r.save_line(self.home,self.ids[0],1,{'comment':'No'})
  p=self.home/'document.xlsx';r.export(self.home,'document','','','00001',p);w=load_workbook(p);ws=w['Document Scan']
  self.assertNotEqual(ws['A2'].fill.fgColor.rgb,ws['A4'].fill.fgColor.rgb);self.assertEqual(ws['R2'].data_type,'s');w.close()
  data=r.summary(self.home,'M164')['summary'][0];self.assertEqual(data[2:6],[1,'9.00',2,1]);self.assertEqual(data[7:],['1.00','0.00','0.00'])
 def test_bulk_preview_apply_clear_and_stale(self):
  r.save_line(self.home,self.ids[0],0,{'comment':'Old','notes':'Retain'})
  p=self.workbook();w=load_workbook(p);ws=w['Annotations'];ws['B2']='[CLEAR]';ws['C2']='Bulk remark';w.save(p);w.close()
  preview=r.bulk(self.home,p);self.assertEqual(preview['changed'],1);self.assertEqual(r.read_line(self.home,self.ids[0])['comment'],'Old')
  r.bulk(self.home,p,preview['sha']);saved=r.read_line(self.home,self.ids[0]);self.assertEqual((saved['comment'],saved['remarks'],saved['notes']),('','Bulk remark','Retain'))
  with self.assertRaisesRegex(ValueError,'changed since'):r.bulk(self.home,p,preview['sha'])
  with closing(pool.db(self.home)) as c:self.assertEqual(c.execute('SELECT count(*) FROM annotation_audit').fetchone()[0],2)
 def test_invalid_bulk_is_atomic(self):
  p=self.workbook();w=load_workbook(p);ws=w['Annotations'];ws['B2']='Valid';ws['A3']='L-'+'F'*32;ws['B3']='Missing';w.save(p);w.close()
  with self.assertRaisesRegex(ValueError,'not found'):r.bulk(self.home,p,r.digest(p))
  self.assertEqual(r.read_line(self.home,self.ids[0])['comment'],'')
 def test_age_boundaries_and_workbook(self):
  for day,idx in [('2026-04-30',0),('2026-05-01',1),('2026-07-31',1),('2026-08-01',2),('2027-01-31',2),('2027-02-01',3),('2026-01-30',4)]:
   self.assertEqual(r.bucket('2026-01-31','',date.fromisoformat(day))[0],r.BUCKETS[idx])
  self.assertEqual(r.bucket('','2026-09',date(2026,12,29))[1:],(date(2026,9,30),True))
  p=self.home/'report.xlsx';r.export(self.home,'report','M164','','',p);w=load_workbook(p,read_only=True);self.assertEqual(w.sheetnames,['Report','Monthly by Remarks','Reconciliation Summary','Ageing Summary','Open Items','Report Basis']);self.assertEqual(next(w['Open Items'].values)[0],'Line ID');w.close()
 def test_existing_database_migration(self):
  import sqlite3
  home=self.home/'legacy';home.mkdir();c=sqlite3.connect(home/'exception_pool.sqlite')
  with c:
   c.executescript("CREATE TABLE scope(sub TEXT PRIMARY KEY,last TEXT,active INTEGER,balance TEXT); INSERT INTO scope VALUES('M164','2026-09',1,'0'); CREATE TABLE item(id INTEGER PRIMARY KEY,sub TEXT,period TEXT,branch TEXT,doc TEXT,ofdoc TEXT,inv TEXT,ccy TEXT,fc TEXT,aed TEXT,filename TEXT,line TEXT,state TEXT,reason TEXT,parent INTEGER,split TEXT); INSERT INTO item(id,sub,period,doc,state,aed) VALUES(1,'M164','2026-09','A','open','0');")
  c.close()
  with closing(pool.db(home)) as c:uid=c.execute('SELECT line_uid FROM item').fetchone()[0]
  with closing(pool.db(home)) as c:self.assertEqual(c.execute('SELECT line_uid FROM item').fetchone()[0],uid)
  self.assertRegex(uid,r'^L-[0-9A-F]{32}$')
