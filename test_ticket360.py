import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from openpyxl import load_workbook
import engine as e
import ticket360 as t
import tickets
import offsets
import related
import view360
import workspace
from testkit import put_lines

class Ticket360Test(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.home=Path(d.name)
    def file(self,name,rows):
        head=sorted(e.SPECS['SLP'][1]|{'Level2 JV Remark'})
        base={'Reference No':'0101','Fin. Year':'26-27','JV Source':'PAX Level2','Other Reference':'176-2858263650-1','Account Code':'41008-135','Currency Code':'USD','Amount':'2','Amount in Default Currency':'7.32'}
        path=self.home/(name+'.TXT'); path.write_text('Report preamble\n'+'|'.join(head)+'\n'+'\n'.join('|'.join((base|r).get(k,'') for k in head) for r in rows));return path
    def test_validates_all_accounts_and_deduplicates_all_columns(self):
        f=self.file('bad',[{}, {'Account Code':'41008-149'}]);
        with self.assertRaisesRegex(ValueError,'41008-149'):t.upload(self.home,'LG',f,'2026-09','tester')
        self.assertEqual(t.reference(self.home,'LG')['total'],0)
        t.configure(self.home,'LG','41008-135,41008-148,41008-149','New account','admin');self.assertEqual(t.upload(self.home,'LG',f,'2026-09','tester')['inserted'],2)
        r=t.upload(self.home,'LG',self.file('lg2',[{}, {'Level2 JV Remark':'Valid distinct line'}, {'Other Reference':'Unallocated'}]),'2026-10','tester')
        self.assertEqual((r['inserted'],r['duplicates'],r['unlinked']),(2,1,1))
        self.assertEqual(t.reference(self.home,'LG','2858263650')['rows'][0][:3],['2858263650','176','1'])
        with self.assertRaisesRegex(ValueError,'already'):t.upload(self.home,'LG',f,'2026-11','tester')
    def test_360_family_and_export(self):
        a,b,c='1762858263649','1762858263650','1762858263651'
        rf=self.home/'register.csv';rf.write_text(f'ORIGINAL TICKET,Document\n{a},{b}\n{a},{c}\n');tickets.upload(self.home,rf,'2026-09')
        t.upload(self.home,'LG',self.file('lg',[{}, {'Account Code':'41008-148','Amount in Default Currency':'-1.32'}, {'Other Reference':'999-2858263650-3'}]),'2026-09','tester')
        t.upload(self.home,'RAF',self.file('raf',[{'Account Code':'41061','Other Reference':'176-2858263651-','Amount in Default Currency':'-3.75'}]),'2026-09','tester')
        with closing(e.db(self.home)) as db,db:
            related.paid_schema(db);f=db.execute("INSERT INTO paid_file(period,sha,name,actor) VALUES('2026-09','hash','paid.xlsx','tester')").lastrowid
        put_lines(self.home,'paid_row',f,[(2,a,'20')])
        with closing(offsets.connect(self.home)) as db,db:
            db.execute("INSERT INTO scope(sub,last,active,balance) VALUES('M164','2026-08',1,'5')")
            for i,doc in enumerate((a[3:],c),1):db.execute("INSERT INTO item(sub,period,doc,state,ccy,fc,aed,line_uid) VALUES ('M164','2026-09',?,?,?,?,?,?)",(doc,'open' if i==1 else 'offset','AED','5','5',f'L00000000{i}'))
        view=view360.collect(self.home,b[3:]);self.assertEqual(view['original'],a)
        self.assertEqual({m['ticket']:m['relationship'] for m in view['members']},{b:'Searched',a:'Original',c:'Reissued'})
        parts={x['key']:x for x in view['sections']};self.assertEqual(set(parts),{'open','offset','lg','raf','paid','reissue'})
        self.assertEqual((parts['lg']['count'],parts['lg']['aed']),(2,'6.00'))
        self.assertEqual(parts['raf']['count'],1);self.assertEqual(parts['raf']['rows'][0][3],'')
        self.assertEqual(view['position'],[['M164',1,'5',1,'5']])
        dest=self.home/'360.xlsx';view360.excel(view,dest);w=load_workbook(dest,read_only=True)
        try:
            self.assertEqual(w.sheetnames[:4],['Report','Summary','Documents','By subnominal']);self.assertEqual(len(list(w['LG pool'].values)),3);self.assertEqual(len(list(w['Documents'].values)),4)
            self.assertEqual(list(w['LG pool'].values)[1][0],int(b))
        finally:w.close()
    def test_no_links_and_permissions(self):
        view=view360.collect(self.home,'0000000001');self.assertEqual([m['ticket'] for m in view['members']],['0000000001']);self.assertEqual((view['sections'],view['facts']),([],['Nothing in the Exception Pool or the Offset Pool.']))
        self.assertIn('files-load',workspace.WRITE);self.assertIn('ref-configure',workspace.ADMIN);self.assertIn('360-export',workspace.READ)
