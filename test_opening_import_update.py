import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from contextlib import closing
import pool
import opening_workbook as ow

class OpeningImportUpdate(unittest.TestCase):
    def test_exact_xlsx_registration_with_missing_currency(self):
        with tempfile.TemporaryDirectory() as temp:
            home=Path(temp); path=home/'opening.xlsx'
            q=dict(sub='M164',period='2026-08',closing='125.50')
            ow.save(path,q,[('123','','','','','100.12345678901234','Others',''),('456','','','','','25.37654321098766','Others','')])
            preview=pool.preview_opening(path)
            self.assertEqual(Decimal(preview['difference']),0)
            pool.opening(home,'M164','2026-08','125.50',path,preview['sha'])
            with closing(pool.db(home)) as c:
                rows=c.execute('SELECT ccy,fc,aed FROM item ORDER BY id').fetchall()
                self.assertEqual([tuple(r) for r in rows],[('',None,'100.12345678901234'),('',None,'25.37654321098766')])

    def test_no_rounding_or_guessed_currency(self):
        row=('123','','','','','1.0000000000000000','Others','')
        self.assertEqual(pool.opening_row(2,row)[5],Decimal(1))
        with self.assertRaisesRegex(ValueError,'Opening row 2, Accounted Value'):
            pool.opening_row(2,row[:5]+('1.00000000000000001',)+row[6:])
        with self.assertRaisesRegex(ValueError,'Currency must be blank'):
            pool.opening_row(2,row[:3]+('US',)+row[4:])
