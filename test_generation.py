import io, json, tempfile, unittest
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from openpyxl import Workbook, load_workbook
import engine as e
import generation as g
import pool

class RawGeneration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
    def put(self, role, period, data, suffix, kind='official'):
        return e.upload(self.home,role,kind,period,role+suffix,io.BytesIO(data),len(data))
    def table(self,role,period,values):
        sep,required=e.SPECS[role]; cols=sorted(set(required)|{k for row in values for k in row})
        blob='\n'.join([sep.join(cols)]+[sep.join(row.get(k,'') for k in cols) for row in values]).encode()
        return self.put(role,period,blob,{'OF':'.tsv','SLP':'.txt','CCD':'.dlt'}[role])
    def aux(self,role,period,values):
        b=Workbook(); ws=b.active;ws.title,head=g.AUX[role];ws.append(head)
        for r in values:ws.append(r)
        f=io.BytesIO(); b.save(f); self.put(role,period,f.getvalue(),'.xlsx')
    def ccd(self,period,doc,amount):
        return self.table('CCD',period,[{'Invoice/Credit Note':'395099/26-27','Carrier Numeric Code':'176','Document Number':doc,'Billing Currency':'USD','Billed Amount':amount,'Sale/Refund':'Sale','Process Date':period+'-01','File Name':'billing','Charge Currency':'USD','Charge Amount':amount,'Payment Reference Number':doc,'Order Number (Acquirer Name/Credit Card Company/Order No)':doc,'Payment Method':'CARD','Transaction Date':'2026-09-01','Acquirer Account':'TEST'}])
    def test_raw_batch_and_excel(self):
        (self.home/'exception-profiles.json').write_text(json.dumps({'M691':'legacy-append-v1'}))
        sep='2026-09'; octo='2026-10'
        for p in (sep,octo):
            values=[];slp=[]
            for s in ('M692','M691'):
                k={'Nominal':'17029','Sub Nominal':s,'Financial Period':p,'Currency':'USD','Cost Center':'50000','Source Module':'GL','Category':'Test','Reconciliation Code':'7777777777','Invoice Number':'','Invoice Date':p+'-01','Document Number':'000111','Document Seq Name':'OTHER','Batch Source':'RAPID','Accounted Value':'20','Entered Value':'20'}
                values.append(k)
                if p==sep and s=='M692':
                    values.append(k|{'Source Module':'AR','Invoice Number':'3950992627R','Document Seq Name':'RAPXYZ','Batch Source':'Receivables','GL Date':'09/18/2026','Currency Conv Rate':'2','Accounted Value':'-200','Entered Value':'-100'})
                    values.append(k|{'Document Number':'000222','Batch Source':'Manual','Accounted Value':'5','Entered Value':'2.5'})
                slp.append({'Account Code':'17029-'+s[1:],'JV Source':'PAX Level2','Other Reference':'176-0000000001-','Currency Code':'USD','Amount':'10','Amount in Default Currency':'20'})
            self.table('OF',p,values);self.table('SLP',p,slp);self.aux('Exchange IT',p,[])
        self.ccd(sep,'10001','60')
        before=g.batch(self.home,g.scopes('M692',sep),uuid4().hex)
        self.assertEqual(before['summary'][0][2],'BLOCKED')
        missing=before['unmatched'][0]
        self.assertEqual((missing[2],missing[5],missing[6]),('3950992627R','000111','09/18/2026'))
        self.assertEqual(missing[11:14],['-100.00','-60.00','-40.00'])
        self.assertIn('2026-10: not uploaded',missing[14])
        path=self.home/'missing.xlsx'; g.export(self.home,before['run'],path)
        book=load_workbook(path,read_only=True)
        try:self.assertEqual(list(book['OF lines not matched'].values)[1][13],-40)
        finally:book.close()
        self.ccd('2026-11','10002','40')
        result=g.batch(self.home,g.scopes('M692,M691','2026-10,2026-09'),uuid4().hex)
        self.assertEqual(len(result['summary']),4)
        self.assertEqual([(x[5],x[15]) for x in result['detail'] if x[3]=='CCD'],[('000111','09/18/2026')]*2)
        self.assertEqual(result['issues'],[])
        self.assertTrue(all(Decimal(x[7])==0 for x in result['summary']))
        self.assertEqual([(x[13],x[11]) for x in result['detail'] if x[3]=='CCD'],[(sep,'-120.00'),('2026-11','-80.00')])
        x=self.home/'report.xlsx';g.export(self.home,result['run'],x,capacity=3)
        book=load_workbook(x,read_only=True)
        try:
            self.assertIn('Exception Detail 2',book.sheetnames)
            self.assertIn('Issues',book.sheetnames)
            row=list(book['Exception Detail'].values)[1]
            self.assertEqual(row[4],'0000000001');self.assertEqual(row[11],20)
        finally:book.close()
    def test_missing_profiles_and_original_dlt_only(self):
        result=g.batch(self.home,g.scopes('M692,M999','2026-09'),uuid4().hex)
        self.assertTrue(all(x[2]=='BLOCKED' for x in result['summary']))
        self.assertTrue(all(x[9]==g.PROFILE for x in result['summary']))
        self.assertTrue(all('OF' in x[-1] for x in result['issues']))
        with self.assertRaisesRegex(ValueError,'original CCD4009'):
            self.put('CCD','2026-09',b'csv','.csv')
    def test_m164_is_distinct_and_runs_from_originals(self):
        p='2026-09'; self.home.joinpath('exception-profiles.json').write_text('{"M164":"legacy-append-v1"}')
        base={'Nominal':'17029','Sub Nominal':'M164','Financial Period':p,'Currency':'AED','Cost Center':'50000','Source Module':'AR','Category':'Test','Reconciliation Code':'7777777777','Invoice Date':p+'-01','Document Number':'000111','Document Seq Name':'OTHER','Batch Source':'Receivables','Accounted Value':'20','Entered Value':'20','Invoice Number':'00123'}
        self.table('OF',p,[base,base|{'Batch Source':'Spreadsheet','Accounted Value':'5','Entered Value':'5','Invoice Number':''}]); self.table('SLP',p,[{'Account Code':'17029-164','JV Source':'PGE Invoice','Other Reference':'176-0000000001-','Currency Code':'AED','Amount':'100','Amount in Default Currency':'100'}]);self.aux('Exchange IT',p,[])
        r=g.batch(self.home,g.scopes('M164',p),uuid4().hex)
        self.assertEqual(r['summary'][0][2],'TIED TO OF (draft)');self.assertEqual(r['summary'][0][9],g.PROFILE)
        ar=next(x for x in r['detail'] if x[3]=='Receivables')
        self.assertEqual(ar[4:7],['','000111','00123'])
        self.assertEqual(r['issues'],[])
        opening=self.home/'opening.csv';opening.write_text(','.join(pool.OPEN)+'\n')
        pool.opening(self.home,'M164','2026-08','0',opening)
        with self.assertRaisesRegex(ValueError,'closing balance'):pool.release(self.home,r['run'],'M164',p,'24')
        pool.release(self.home,r['run'],'M164',p,'25')
        with self.assertRaisesRegex(ValueError,'consecutive'):pool.release(self.home,r['run'],'M164',p,'25')
        before=pool.list_rows(self.home)['rows'][0]
        self.assertEqual(before[3:8],['00123','000111','AED','20.00','20.00'])
        def breakup(rows):
            path=self.home/'breakup.xlsx';b=Workbook();ws=b.active;ws.append(pool.FIELDS)
            for row in rows:ws.append(row)
            b.save(path);return path
        path=breakup([('00123','AED','0000000001',8)])
        self.assertEqual(pool.clear(self.home,path)['split'],0)
        self.assertEqual(pool.list_rows(self.home)['rows'][0][:8],before[:8])
        path=breakup([('00123','AED','0000000001 / 0000000002',20)])
        self.assertEqual(pool.clear(self.home,path)['split'],0)
        path=breakup([('00123','AED','0000000001',8),('00123','AED','0000000002',12)])
        self.assertEqual(pool.clear(self.home,path)['document_rows'],2)
        self.assertEqual(pool.list_rows(self.home)['total'],0)
        rows=pool.list_rows(self.home,pending=False)['rows']
        self.assertEqual([(x[4],x[9]) for x in rows if x[3]=='Receivables'],[('0000000001','8.00'),('0000000002','12.00')])
        self.assertEqual(pool.clear(self.home,path)['split'],0)

    def test_non_aed_requires_document_aed(self):
        parent=dict(inv='A123',fc='100',aed='367.25',ccy='USD')
        row=dict(zip(pool.FIELDS,['A123','USD','0000000001',100]))
        with self.assertRaisesRegex(ValueError,'Missing per-document'):pool.breakup(parent,[(2,row)])
        row[pool.AED]=367.26
        with self.assertRaisesRegex(ValueError,'AED total'):pool.breakup(parent,[(2,row)])
        row[pool.AED]=367.25
        self.assertEqual(len(pool.breakup(parent,[(2,row)])),1)

    def test_variance_release_options(self):
        for sub, mode in [('M164','exchange'),('M692','no-line')]:
            with self.subTest(mode=mode):
                run=uuid4().hex; period='2026-09'; directory=self.home/'exception-runs'/run; directory.mkdir(parents=True)
                directory.joinpath('summary.json').write_text(json.dumps([[sub,period,'VARIANCE REVIEW',1,1,'185150.56','185150.47','-0.09',1,g.PROFILE]]))
                directory.joinpath('issues.jsonl').write_text(json.dumps([sub,period,'OF_TIE_OUT',sub,'difference']))
                directory.joinpath('detail.jsonl').write_text(json.dumps([sub,period,'SLP','Spreadsheet','123','456','','Spreadsheet','AED','185150.47',None,'185150.47','OF','2026-09','2','09/18/2026']))
                opening=self.home/'opening.csv';opening.write_text(','.join(pool.OPEN)+'\n')
                pool.opening(self.home,sub,'2026-08','0',opening)
                with self.assertRaisesRegex(ValueError,'reason'):pool.release(self.home,run,sub,period,'185150.56',mode)
                with self.assertRaisesRegex(ValueError,'closing balance'):pool.release(self.home,run,sub,period,'185150.55',mode,'Reviewed')
                directory.joinpath('issues.jsonl').write_text(json.dumps([sub,period,'CCD_ALLOCATION',sub,'missing document']))
                with self.assertRaisesRegex(ValueError,'Other blocking'):pool.release(self.home,run,sub,period,'185150.56',mode,'Reviewed')
                directory.joinpath('issues.jsonl').write_text(json.dumps([sub,period,'OF_TIE_OUT',sub,'difference']))
                pool.release(self.home,run,sub,period,'185150.56',mode,'Reviewed')
                result=pool.list_rows(self.home,sub,pending=False)
                self.assertEqual(result['rows'][0][-1],'09/18/2026')
                self.assertEqual([r[9] for r in result['rows'] if r[3]=='Exchange Impact'],['0.09'] if mode=='exchange' else [])
                self.assertEqual(result['accepted_gap'],'0' if mode=='exchange' else '-0.09')

    def test_release_limit_inclusive_both_signs(self):
        from decimal import Decimal
        for i, (delta, allowed) in enumerate([('10.00',True),('-10.00',True),('10.01',False),('-10.01',False)]):
            with self.subTest(delta=delta):
                sub=f'M{310+i}'; run=uuid4().hex; period='2026-09'; directory=self.home/'exception-runs'/run; directory.mkdir(parents=True)
                generated=str(Decimal('100')+Decimal(delta))
                directory.joinpath('summary.json').write_text(json.dumps([[sub,period,'VARIANCE REVIEW',1,1,'100',generated,delta,1,g.PROFILE]]))
                directory.joinpath('issues.jsonl').write_text(json.dumps([sub,period,'OF_TIE_OUT',sub,'difference']))
                directory.joinpath('detail.jsonl').write_text(json.dumps([sub,period,'SLP','Spreadsheet','123','456','','Spreadsheet','AED',generated,None,generated,'OF',period,'2','09/18/2026']))
                opening=self.home/'opening.csv';opening.write_text(','.join(pool.OPEN)+'\n')
                pool.opening(self.home,sub,'2026-08','0',opening)
                if allowed:
                    pool.release(self.home,run,sub,period,'100','exchange','Reviewed')
                    rows=pool.list_rows(self.home,sub,pending=False)['rows']
                    self.assertEqual(sum(Decimal(r[9]) for r in rows),Decimal('100'))
                else:
                    with self.assertRaisesRegex(ValueError,'AED 10.00'):
                        pool.release(self.home,run,sub,period,'100','no-line','Reviewed')
                    self.assertEqual(pool.list_rows(self.home,sub,pending=False)['total'],0)
