import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import load_workbook
import desktop
import opening_workbook as ow
import pool


class OpeningWorkbook(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name);self.xlsx=self.home/'opening.xlsx'
        self.q={'sub':'M164','period':'2026-08','closing':'80.25'}

    def add_items(self):
        with self.xlsx.open('rb') as f:w=load_workbook(f)
        d=w['Opening Items'];d.append(['0000000123',None,'00042','AED','100.25','100.25','SLP','2026-08-18'])
        d.append([None,'000042','00043','AED',-20,-20,'Receivables',None]);w.save(self.xlsx);w.close()

    def test_bridge_round_trip_and_duplicate_protection(self):
        b=desktop.Bridge(self.home/'data');self.addCleanup(b._pool.shutdown)
        with patch.object(b,'_dialog',return_value=self.xlsx):
            self.assertTrue(b.call('opening-template',self.q)['ok']);self.add_items()
            job=b.call('opening-preview',{})['value']['id'];p=b._jobs[job].result()
            self.assertEqual(p['setup'],self.q);self.assertEqual((p['rows'],p['total'],p['difference']),(2,'80.25','0.00'))
            self.assertFalse((b._data/'exception_pool.sqlite').exists())
            job=b.call('pool-opening',self.q)['value']['id'];self.assertIn('2 open item',b._jobs[job].result())
            results=pool.list_rows(b._data,'M164',pending=False)['rows']
            self.assertEqual((results[0][4],results[0][-1]),('0000000123','2026-08-18'))
            self.assertEqual(pool.list_rows(b._data)['rows'][0][3],'000042')
            job=b.call('pool-opening',self.q)['value']['id']
            with self.assertRaisesRegex(ValueError,'already registered'):b._jobs[job].result()

    def test_a_file_of_an_earlier_version(self):
        """Its column of the final remarks was called Remarks."""
        ow.save(self.xlsx,self.q);self.add_items()
        with self.xlsx.open('rb') as f:w=load_workbook(f)
        d=w['Opening Items'];at=[c.value for c in d[1]].index('Final remarks')+1;d.cell(1,at).value='Remarks';d.cell(2,at).value='Seen';w.save(self.xlsx);w.close()
        p=pool.preview_opening(self.xlsx);pool.opening(self.home,'M164','2026-08','80.25',self.xlsx,p['sha'])
        self.assertIn('Seen',pool.list_rows(self.home,'M164',pending=False)['rows'][0])

    def test_mismatch_and_changed_preview_are_blocked(self):
        ow.save(self.xlsx,self.q|{'closing':'80.26'});self.add_items()
        p=pool.preview_opening(self.xlsx);self.assertEqual(p['difference'],'-0.01')
        with self.assertRaisesRegex(ValueError,'Opening lines total'):
            pool.opening(self.home,'M164','2026-08','80.26',self.xlsx,p['sha'])
        self.assertEqual(pool.list_rows(self.home,pending=False)['total'],0)
        ow.save(self.xlsx,self.q);self.add_items()
        with self.assertRaisesRegex(ValueError,'changed'):
            pool.opening(self.home,'M164','2026-08','80.25',self.xlsx,p['sha'])

    def test_blank_and_zero_opening(self):
        ow.save(self.xlsx,{'sub':'M164','period':'','closing':''})
        with self.assertRaisesRegex(ValueError,'Cutover month'):pool.preview_opening(self.xlsx)
        ow.save(self.xlsx,self.q|{'closing':'0'});p=pool.preview_opening(self.xlsx)
        self.assertEqual(p['rows'],0);self.assertEqual(p['difference'],'0.00')
        self.assertIn('0 open item',pool.opening(self.home,'M164','2026-08','0',self.xlsx,p['sha']))
