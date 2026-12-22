import tempfile
import unittest
from contextlib import closing
from pathlib import Path
import pool
from openpyxl import load_workbook

class OpeningManagement(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name);self.source=self.home/'opening.csv'
        self.source.write_text(','.join(pool.OPEN)+'\n000123,,OF123,AED,20,20,SLP\n')
        for sub in ('M164','M692'):
            pool.opening(self.home,sub,'2026-08','20',self.source)
    def status(self,sub='M164'):
        return pool.opening_status(self.home,sub)
    def test_export_and_replacement(self):
        rev=self.status()['revision'];file=self.home/'current.xlsx'
        pool.export_opening(self.home,'M164',rev,file)
        w=load_workbook(file);self.assertEqual(w['Opening Items']['A2'].value,'000123');w['Opening Items']['A2']='000124';w.save(file);w.close()
        preview=pool.preview_opening(file)
        pool.opening(self.home,'M164','2026-08','20',file,preview['sha'],rev,'Correct document')
        with closing(pool.db(self.home)) as c:
            self.assertEqual(c.execute("SELECT doc FROM item WHERE sub='M164'").fetchone()[0],'000124')
            kept=c.execute('SELECT lines,payload FROM opening_history_item').fetchone()
            self.assertEqual((kept[0],[r['doc'] for r in pool.kept_lines(kept[1])]),(1,['000123']))
        with self.assertRaisesRegex(ValueError,'changed'):
            pool.delete_opening(self.home,'M164',rev,'Old action','M164')
    def test_bad_replacement_rolls_back(self):
        old=self.status()
        with self.assertRaisesRegex(ValueError,'Opening lines total'):
            pool.opening(self.home,'M164','2026-08','21',self.source,revision=old['revision'],reason='Correction')
        self.assertEqual(old,self.status())
        with closing(pool.db(self.home)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM opening_history_item').fetchone()[0],0)
    def test_delete_scoped_and_reregister(self):
        rev=self.status()['revision']
        with self.assertRaisesRegex(ValueError,'confirm'):
            pool.delete_opening(self.home,'M164',rev,'Wrong opening','M692')
        pool.delete_opening(self.home,'M164',rev,'Wrong opening','M164')
        self.assertEqual(self.status('M692')['rows'],1)
        with self.assertRaisesRegex(ValueError,'No opening'):
            self.status()
        pool.opening(self.home,'M164','2026-08','20',self.source)
        self.assertNotEqual(self.status()['revision'],rev)
    def test_dependency_guards(self):
        r1=self.status()['revision'];r2=self.status('M692')['revision']
        with closing(pool.db(self.home)) as c,c:
            c.execute("INSERT INTO release(sub,period) VALUES('M164','2026-09')")
            c.execute("UPDATE item SET state='split' WHERE sub='M692'")
        with self.assertRaisesRegex(ValueError,'monthly release'):
            pool.delete_opening(self.home,'M164',r1,'Cannot delete','M164')
        with self.assertRaisesRegex(ValueError,'Reconciliation activity'):
            pool.opening(self.home,'M692','2026-08','20',self.source,revision=r2,reason='Cannot replace')
        with closing(pool.db(self.home)) as c,c:
            c.execute("UPDATE scope SET active=0 WHERE sub='M692'")
        self.assertIn('read-only',self.status('M692')['reason'])
