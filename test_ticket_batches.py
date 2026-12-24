import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path
from decimal import Decimal
import pool, offsets, tickets, view360
from testkit import held_lines

class TicketBatches(unittest.TestCase):
 def setUp(self):
  temp=TemporaryDirectory();self.addCleanup(temp.cleanup);self.home=Path(temp.name)
  with closing(pool.db(self.home)) as c,c:
   c.executemany('INSERT INTO scope VALUES (?,?,?,?)',[(s,'2026-09',1,'0') for s in ('M164','M692')])
 def sql(self,q):
  with closing(offsets.connect(self.home)) as c:return [tuple(r) for r in c.execute(q)]
 def upload(self,data,month='2026-09'):
  p=self.home/'upload.csv';p.write_text('ORIGINAL TICKET,REISSUED TICKET\n'+data)
  return tickets.upload(self.home,p,month)
 def row(self,doc,val,tag='Sale',branch='SLP',sub='M164'):
  with closing(pool.db(self.home)) as c,c:pool.insert(c,sub,'2026-09',branch,doc,'','','AED',val,val,'x',1,'open',tag=tag)
 def test_append_chain_dedupe_and_atomic_conflict(self):
  self.assertEqual(self.upload('1760000000001,1760000000002\n')['added'],1)
  self.assertEqual(self.upload('1760000000001,1760000000002\n1760000000002,1760000000003\n','2026-10')['duplicates'],1)
  with self.assertRaisesRegex(ValueError,'different original'):
   self.upload('1760000000001,1760000000004\n1760000000004,1760000000002\n')
  self.assertEqual(held_lines(self.home,'ticket_link'),[('1760000000002','1760000000001',1),('1760000000003','1760000000002',2)])
  with self.assertRaisesRegex(ValueError,'circular'):self.upload('1760000000003,1760000000001\n')
  with closing(offsets.connect(self.home)) as c:tickets.load(self.home,c,['0000000003']);self.assertEqual(tickets.resolve(c,'0000000003'),'1760000000001')
 def test_original_reconciliation_and_family_search(self):
  self.upload('1760000000001,1760000000002\n1760000000001,1760000000003\n')
  self.row('0000000001','100');self.row('176-0000000002','-99.99');self.row('1760000000003','2',sub='M692')
  result=offsets.generate(self.home,'M164','0.01','exchange','original');self.assertEqual(result['auto'],1)
  self.assertEqual(self.sql("SELECT aed,reco_group FROM item WHERE branch='Exchange Impact'"),[('0.01',result['code'])])
  found=view360.collect(self.home,'176-0000000003');parts={s['key']:s for s in found['sections']};self.assertEqual(found['original'],'1760000000001')
  self.assertEqual((parts['open']['count'],parts['offset']['count'],[p[0] for p in found['position']]),(1,2,['M164','M692']))
  self.assertTrue(all(result['code'] in r for r in parts['offset']['rows']))
  dest=self.home/'family.xlsx';view360.excel(view360.collect(self.home,'1760000000002'),dest)
  from openpyxl import load_workbook
  w=load_workbook(dest,read_only=True);self.assertEqual([len(list(w[s].values)) for s in w.sheetnames[-4:]],[2,3,2,3],w.sheetnames);w.close()
 def test_batch_automatic_and_review(self):
  for doc in ('D1','D2'):
   self.row(doc,'100');self.row(doc,'-99.99')
  r=offsets.generate(self.home,'M164','0.01','exchange');self.assertEqual(r['auto'],2)
  self.assertEqual(self.sql("SELECT aed,reco_group FROM item WHERE branch='Exchange Impact'"),[('0.02',r['code'])])
  self.assertEqual(offsets.listing(self.home,'offsets','M164',0,10)['total'],1)
  for doc in ('D3','D4'):
   self.row(doc,'50');self.row(doc,'-49.99',branch='Spreadsheet')
  offsets.generate(self.home,'M164','0.01','exchange');keys=[x[0] for x in offsets.listing(self.home,'proposals','M164',0,10)['rows']]
  with self.assertRaisesRegex(ValueError,'no longer pending'):offsets.approve(self.home,[keys[0],'invalid'],'exchange','Test rollback')
  self.assertEqual(offsets.listing(self.home,'proposals','M164',0,10)['total'],2)
  msg=offsets.approve(self.home,keys,'exchange','Reviewed');self.assertRegex(msg,r'^[0-9A-Z]{6}\b')
  impact=self.sql("SELECT aed FROM item WHERE branch='Exchange Impact'");self.assertEqual(impact,[('0.02',),('0.02',)])
 def test_original_proposal_across_reissues(self):
  self.upload('1760000000001,1760000000002\n'); self.row('1760000000001','20'); self.row('1760000000002','-20',branch='Spreadsheet')
  r=offsets.generate(self.home,'M164','0.01','no-line','original');self.assertEqual((r['auto'],r['proposed']),(0,1))
  key=offsets.listing(self.home,'proposals','M164',0,10)['rows'][0][0]
  self.assertEqual(offsets.detail(self.home,key,0,10)['total'],2)
  offsets.approve(self.home,key,'no-line','Reviewed');self.assertEqual(self.sql("SELECT count(*) FROM item WHERE state='offset'"),[(2,)])
