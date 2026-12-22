import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook
import close_tools, offsets, pool, reports, tickets, workspace

class ReissueGroupTest(unittest.TestCase):
 def setUp(self):
  self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.home=Path(self.tmp.name)
  with closing(pool.db(self.home)) as c,c:
   c.execute('INSERT INTO scope VALUES(?,?,?,?)',('M164','2026-09',1,'0'))
   c.execute('INSERT INTO scope VALUES(?,?,?,?)',('M692','2026-09',0,'0'))
 def items(self,sub,doc,amounts,period='2026-09'):
  with closing(pool.db(self.home)) as c,c:
   for amount in amounts:pool.insert(c,sub,period,'SLP',doc,'','','AED',None,amount,'fixture',1,'open',tag='Sale')
 def offset(self):
  self.items('M164','0000000001',[100,'-99.99']);self.items('M164','0000000002',[50,'-49.99'])
  return offsets.generate(self.home,'M164','0.01','exchange')['code']
 def test_batch_groups_and_export(self):
  code=self.offset();both=close_tools.transactions(self.home,'',key=code)
  self.assertEqual(both['total'],4);self.assertEqual({r[-1] for r in both['rows']},{'G001','G002'})
  selected=close_tools.transactions(self.home,'',key=code+'/G002')
  self.assertEqual(selected['total'],2);self.assertEqual({r[3] for r in selected['rows']},{'0000000002'})
  self.assertEqual(close_tools.transactions(self.home,'',key=code+'/G003')['total'],0)
  out=self.home/'detail.xlsx';close_tools.workbook(self.home,out,key=code+'/G002')
  with closing(load_workbook(out,read_only=True)) as w:
   self.assertEqual([r[-1] for r in w['Reconciled lines'].values],['Group ID','G002','G002'])
  out=self.home/'offset.xlsx';offsets.export_data(self.home,'offsets','','',out)
  with closing(load_workbook(out,read_only=True)) as w:
   self.assertEqual({r[-2] for r in list(w['Offset Items'].values)[1:]},{'G001','G002'})
  with closing(pool.db(self.home)) as c:
   self.assertEqual([tuple(r) for r in c.execute("SELECT aed,reco_group FROM item WHERE branch='Exchange Impact'")],[('0.02',code)])
 def test_upgrade_numbering_is_stable(self):
  code=self.offset()
  with closing(offsets.connect(self.home)) as c,c:c.execute('DROP TABLE offset_group_number')
  first=close_tools.transactions(self.home,'',key=code)['rows']
  self.assertEqual(first,close_tools.transactions(self.home,'',key=code)['rows'])
  self.assertEqual({r[-1] for r in first},{'G001','G002'})
 def test_reissue_search_refresh_scoped_and_idempotent(self):
  f=self.home/'links.csv';f.write_text('ORIGINAL TICKET,REISSUED TICKET\n0000000001,0000000002\n0000000002,0000000003\n')
  tickets.upload(self.home,f,'2026-09');self.assertEqual(tickets.search(self.home,'0000000003')['total'],2)
  self.items('M164','0000000003',[15]);self.items('M692','0000000003',[20]);self.items('M164','0000000003',[30],'2026-08')
  r=tickets.recalculate(self.home,'M164','2026-09',{'M164'},'tester');self.assertEqual((r['checked'],r['matched'],r['changed']),(1,1,1))
  self.assertEqual(tickets.recalculate(self.home,'M164','2026-09',{'M164'},'tester')['changed'],0)
  with self.assertRaises(ValueError):tickets.recalculate(self.home,'M692','',None,'tester')
  with self.assertRaises(ValueError):tickets.recalculate(self.home,'M164','',{'M692'},'tester')
  rows=pool.list_rows(self.home,pending=False,include_original=True)['rows'];self.assertEqual([r[-1] for r in rows],['0000000001','',''])
  self.assertEqual([r[9] for r in rows],['15.00','20.00','30.00'])
 def test_exception_search_and_report_workbooks(self):
  self.offset();self.items('M692','0000000001',[5]);self.items('M164','0000000001',[10]);
  self.assertEqual(reports.scan(self.home,'0000000001',0,25,'exception')['total'],2)
  with self.assertRaisesRegex(ValueError,'under development'):reports.scan(self.home,'0000000001',0,25,'360')
  out=self.home/'doc.xlsx';reports.export(self.home,'document','','','0000000001',out,scope='exception')
  with closing(load_workbook(out,read_only=True)) as w:self.assertEqual({r[0] for r in list(w['Document Scan'].values)[1:]},{'Exception Pool'})
  out=self.home/'remarks.xlsx';reports.export(self.home,'report','','','',out,view='remarks')
  with closing(load_workbook(out,read_only=True)) as w:self.assertEqual(w.sheetnames,['Report','Monthly by Remarks','Report Basis'])
