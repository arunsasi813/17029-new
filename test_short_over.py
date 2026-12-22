import tempfile
import unittest
from pathlib import Path
from decimal import Decimal
import short_over as so
import view360

class ShortOverTests(unittest.TestCase):
    def test_scoped_replacement_archive_and_360(self):
        with tempfile.TemporaryDirectory() as folder:
            home=Path(folder); path=home/'snapshot.csv'
            base=dict(nominal='16064',subnom='00000',active='1',reason='Complete extract fixture',complete='1',aed='1')
            other=dict(base,subnom='M142')
            for q in (base,other): so.configure(home,q,'tester')
            header=','.join(so.REQUIRED)+'\n'
            line='16064,00000,001,0012345678,-0.77\n'
            sibling='16064,M142,001,0012345678,2\n'
            path.write_text(header+line+sibling)
            for q in (base,other):
                q['day']='2026-01-01'
                preview=so.replace(home,path,q,'tester')
                so.replace(home,path,q,'tester',preview['proof'])
            rows=[r[1:] for s in view360.collect(home,'0012345678')['sections'] if s['key']=='short' for r in s['rows']]
            self.assertEqual({(r[1],Decimal(r[5])) for r in rows},{('00000',Decimal('-.77')),('M142',Decimal('2'))})
            path.write_text(header+'16064,00000,002,0012345680,1\n'+sibling)
            nextq=dict(base,day='2026-02-01')
            preview=so.replace(home,path,nextq,'tester')
            path.write_text(header+line+sibling)
            with self.assertRaises(ValueError): so.replace(home,path,nextq,'tester',preview['proof'])
            path.write_text(header+'16064,00000,002,0012345680,1\n'+sibling)
            so.replace(home,path,nextq,'tester',preview['proof'])
            self.assertEqual(so.listing(home,dict(view='archive'))['rows'][0][2],'001')
            rows=[r[1:] for s in view360.collect(home,'0012345678')['sections'] if s['key']=='short' for r in s['rows']]
            self.assertEqual([r[1] for r in rows],['M142'])
            self.assertEqual({r[2] for r in rows},{'001'})
            dest=home/'test_export.xlsx'; view360.excel(view360.collect(home,'0012345678'),dest)
            from openpyxl import load_workbook
            w=load_workbook(dest,read_only=True); self.assertIn('Short Over Collection',w.sheetnames); w.close()

    def test_duplicate_and_empty_control(self):
        with tempfile.TemporaryDirectory() as folder:
            home=Path(folder); path=home/'snapshot.csv'; header=','.join(so.REQUIRED)+'\n'
            q=dict(nominal='16064',subnom='00000',active='1',day='2026-01-01',reason='Complete extract fixture',complete='1',aed='1')
            so.configure(home,q,'tester'); line='16064,00000,001,0012345678,1\n'
            path.write_text(header+line+line)
            with self.assertRaises(ValueError): so.replace(home,path,q,'tester')
            path.write_text(header); preview=so.replace(home,path,q,'tester')
            with self.assertRaises(ValueError): so.replace(home,path,q,'tester',preview['proof'])
            so.replace(home,path,dict(q,empty='1'),'tester',preview['proof'])
            self.assertEqual(so.listing(home,dict(view='history'))['total'],1)
