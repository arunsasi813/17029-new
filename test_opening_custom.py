import json
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from decimal import Decimal
from openpyxl import load_workbook
import pool, offsets, reopen, workspace, opening_control as oc, report_builder as rb, tickets

class OpeningAndCustom(unittest.TestCase):
 def setUp(self):
  tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.home=Path(tmp.name);self.actor=workspace.account()
  with closing(workspace.connect(self.home,self.actor)):pass
  self.assertEqual(workspace.permissions(self.home,self.actor)['level'],'admin')
  import opening_workbook as ow
  p=self.home/"opening.xlsx"; ow.save(p,dict(sub="M164",period="2026-08",closing="20.02"),[(doc,"","OF"+str(i),"AED",v,v,"SLP","","","C" if i==0 else "","R" if i==0 else "","N" if i==0 else "","") for i,(doc,v) in enumerate(zip(("000123","000456","000456","000789","000789"),("20","100","-99.99","50","-49.99")))])
  pool.opening(self.home,'M164','2026-08','20.02',p,ow.digest(p))
 def rows(self,sql):
  with closing(offsets.connect(self.home)) as c:return [tuple(r) for r in c.execute(sql)]
 def offsets(self,mode='exchange'):
  with closing(pool.db(self.home)) as c,c:c.execute("UPDATE item SET tag='Sale' WHERE doc IN ('000456','000789')")
  return offsets.generate(self.home,'M164','0.01',mode)['code']
 def test_opening_preserves_cleared_and_exact_control(self):
  self.offsets();r=oc.dashboard(self.home)[0];self.assertEqual((r['cleared'],r['cleared_cases'],r['editable']),(4,2,1));self.assertEqual(Decimal(r['difference']),0)
  p=self.home/'editable.xlsx';oc.template(self.home,'M164',p)
  w=load_workbook(p);ws=w['Opening Items'];self.assertEqual([ws.cell(2,n).value for n in (10,11,12)],['C','R','N']);uid=ws['M2'].value;ws['K2']='Revised';ws['F2']=21;w.save(p);w.close()
  r=oc.amend(self.home,p,self.actor);self.assertEqual(Decimal(r['difference']),1)
  with self.assertRaises(ValueError):oc.amend(self.home,p,self.actor,True,'Test rejected difference',r['sha'])
  w=load_workbook(p);w['Opening Items']['F2']=20;w.save(p);w.close();r=oc.amend(self.home,p,self.actor)
  oc.amend(self.home,p,self.actor,True,'Correct wording',r['sha'])
  self.assertEqual(self.rows("SELECT line_uid,remarks FROM item WHERE doc='000123'"),[(uid,'Revised')]);self.assertEqual(self.rows("SELECT count(*) FROM item WHERE state='offset'"),[(4,)])
  with self.assertRaisesRegex(ValueError,'changed'):oc.amend(self.home,p,self.actor,True,'Stale template',r['sha'])
 def test_reopening_leaves_the_sibling_and_exchange_impact(self):
  code=self.offsets();k=f'{code}/G001';r=reopen.reopen(self.home,k,self.actor);self.assertEqual(Decimal(r['impact']),Decimal('-0.01'))
  with self.assertRaises(ValueError):reopen.reopen(self.home,k,self.actor,None,'stale','Incorrect proof')
  reopen.reopen(self.home,k,self.actor,None,r['proof'],'Undo selected group')
  self.assertEqual(self.rows("SELECT count(*) FROM item WHERE state='offset'"),[(2,)])
  self.assertEqual(sorted(Decimal(a) for a, in self.rows("SELECT aed FROM item WHERE branch='Exchange Impact'")),[Decimal('-0.01'),Decimal('0.02')])
  self.assertEqual(self.rows('SELECT count(*) FROM group_reversal_item'),[(2,)])
  with self.assertRaisesRegex(ValueError,'already'):reopen.reopen(self.home,k,self.actor)
 def test_report_join_calculation_export_and_saved_layout(self):
  p=self.home/'reissue.csv';p.write_text('ORIGINAL TICKET,Document\n9990000000,0000000123\n');tickets.upload(self.home,p,'2026-08')
  model=rb.catalog(self.home);self.assertIn('ccd',model['models'])
  k=next(k for k,v in model['relationships'].items() if v['base']=='exception' and v['target']=='scope')
  settings={f:v for f,v in model['relationships'][k].items() if f not in ('base','target')}
  self.assertEqual(rb.relation_preview(self.home,k,settings)['matched'],5)
  rb.save_relationship(self.home,k,dict(settings,left_transform='upper_trim'),self.actor,'Normalize subnominal',settings)
  q=json.dumps(dict(model='exception',relationship=k,rows=['ref.sub'],values=[dict(field='aed',op='sum'),dict(field='_formula',op='sum')],formula='aed',filters=[dict(field='sub',op='equals',value='M164')]))
  result=rb.execute(self.home,q);self.assertEqual(result['rows'][0],['M164','20.02','20.02']);rb.save_report(self.home,self.actor,'Control',q);self.assertEqual(rb.view_reports(self.home,self.actor)[0][0],'Control');self.assertEqual(rb.view_reports(self.home,'another'),[])
  x=self.home/'report.xlsx';rb.execute(self.home,q,x);w=load_workbook(x,read_only=True);self.assertEqual(w.sheetnames,['Report','Custom Report','Report Basis']);w.close()
  with self.assertRaises(ValueError):rb.equation('__import__("os")',{'aed'})
 def test_all_base_models_query(self):
  c=rb.catalog(self.home)
  for key in c['models']:
   with self.subTest(key=key):rb.execute(self.home,json.dumps(dict(model=key,values=[dict(field='_rows',op='count')])))
