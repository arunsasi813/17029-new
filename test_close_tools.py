import json
import zipfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openpyxl import load_workbook
import close_tools as close
import pool, offsets, tickets


class CloseToolsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'workspace'
        self.home.mkdir()
        with closing(pool.db(self.home)) as c, c:
            c.executemany('INSERT INTO scope VALUES (?,?,?,?)', [('M164','2026-08',1,'0'),('M692','2026-08',0,'0')])

    def test_month_range_and_release_scope(self):
        self.assertEqual(close.period_range('2026-11','2027-01'),'2026-11,2026-12,2027-01')
        with self.assertRaises(ValueError):close.period_range('2027-01','2026-11')
        rows = [['M164','2026-09','VARIANCE REVIEW'],['M164','2026-10','TIED TO OF (draft)'],['M692','2026-09','TIED TO OF (draft)']]
        self.assertEqual(close.release_options(self.home,rows,None),rows[:1])
        self.assertEqual(close.release_options(self.home,rows,{'M692'}),[])

    def test_cross_scope_and_reconciled_document_export(self):
        ticket_file = self.root / 'tickets.csv'
        ticket_file.write_text('ORIGINAL TICKET,REISSUED TICKET\n1760000000001,1760000000002\n')
        tickets.upload(self.home,ticket_file,'2026-09')
        with closing(pool.db(self.home)) as c, c:
            for sub,doc,amount in [('M164','1760000000002','10'),('M164','1760000000001','-10'),('M692','1760000000002','1')]:
                pool.insert(c,sub,'2026-09','SLP',doc,'','','AED',amount,amount,'SLP file',1,'open',tag='Sale')
        code = offsets.generate(self.home,'M164','0.01','exchange','original')['code']
        tx = close.transactions(self.home,'2026-09')
        self.assertEqual(tx['total'],3)
        self.assertEqual(close.transactions(self.home,'2026-09','M692')['total'],1)
        detail=close.transactions(self.home,'',key=code)
        self.assertEqual(detail['total'],2)
        self.assertTrue(all(r[detail['headers'].index('Original Document')]=='1760000000001' and r[detail['headers'].index('Actual offset date')] and r[-1]=='G001' for r in detail['rows']))
        target=self.root/'detail.xlsx'
        close.workbook(self.home,target,key=code)
        w=load_workbook(target,read_only=True)
        try:
            ws=next(ws for ws in w.worksheets if 'Original Document' in next(ws.values, ()))
            values=list(ws.values)
            self.assertIn('Original Document',values[0])
            self.assertEqual(len(values),3)
        finally:w.close()

    def test_period_pack_and_backup(self):
        run='a'*32
        directory=self.home/'exception-runs'/run
        directory.mkdir(parents=True)
        (directory/'summary.json').write_text(json.dumps([['M164','2026-09','TIED TO OF (draft)'],['M164','2026-10','BLOCKED']]))
        (directory/'detail.jsonl').write_bytes(b'["M164","2026-09"]\n["M164","2026-10"]\n')
        dest=self.root/'period.zip'
        close.period_pack(self.home,'2026-09',dest)
        with zipfile.ZipFile(dest) as z:
            self.assertIsNone(z.testzip())
            self.assertIn('reports/Transactions.xlsx',z.namelist())
            self.assertEqual(z.read(f'runs/{run}/detail.jsonl'),b'["M164","2026-09"]\n')
        with self.assertRaises(ValueError):close.backup(self.home,self.home/'unsafe.zip')
        target=self.root/'backup.zip';close.backup(self.home,target)
        restored=self.root/'offline';restored.mkdir()
        with zipfile.ZipFile(target) as z:z.extractall(restored)
        self.assertEqual(close.release_options(restored,[['M164','2026-09','VARIANCE REVIEW']],None),[['M164','2026-09','VARIANCE REVIEW']])
