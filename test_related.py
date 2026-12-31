import io
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from openpyxl import Workbook, load_workbook
import engine, pool, reports, offsets, related, workspace


class RelatedTests(unittest.TestCase):
 def setUp(self):
  tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup);self.home=Path(tmp.name);self.actor='corp\\tagger'
  with closing(workspace.connect(self.home,self.actor)):pass
  with closing(pool.db(self.home)) as c,c:
   c.executemany("INSERT INTO scope VALUES (?, '2026-09', 1, '4')", [('M164',),('M692',)])
   for sub,period,state,doc in [('M164','2026-09','open','0000000001'),('M164','2026-09','open','0000000002'),('M164','2026-08','open','0000000003'),('M164','2026-09','open','0000000004'),('M164','2026-10','open','0000000001'),('M692','2026-09','open','0000000001'),('M164','2026-09','offset','0000000001')]:
    pool.insert(c,sub,period,'Sale',doc,'','','AED','1','1','fixture',1,state)
 def upload(self,role,kind,month,docs):
  cols=sorted(engine.SPECS[role][1]);data=[]
  for doc in docs:
   if role=='CCD':d={'Invoice/Credit Note':'100/10-26','Carrier Numeric Code':'176','Document Number':doc,'Billing Currency':'AED','Billed Amount':'1','Sale/Refund':'SALE','Process Date':'2026-10-10','File Name':'fixture'}
   else:d={'Other Reference':f'176-{doc}-A','Account Code':'17029-164','Amount':'1','Amount in Default Currency':'1','Reference No':'12345','Fin. Year':'2026'}
   data.append('|'.join(d.get(k,'X') for k in cols))
  raw=('|'.join(cols)+'\n'+'\n'.join(data)+'\n').encode()
  return engine.upload(self.home,role,kind,month,role+'.dlt',io.BytesIO(raw),len(raw),dict(mode='all' if role=='CCD' else 'include',subs='' if role=='CCD' else 'M164'))
 def test_tag_export_age_and_refresh(self):
  self.upload('CCD','interim','2026-10',['0000000001','0000000003'])
  with self.assertRaisesRegex(ValueError,'No SLP'):related.tag(self.home,'M164','2026-10',self.actor)
  self.upload('SLP','interim','2026-10',['0000000002','0000000003'])
  result=related.tag(self.home,'M164','2026-10',self.actor)
  self.assertEqual((result['checked'],result['matched']),(4,3))
  with closing(pool.db(self.home)) as c:
   self.assertEqual([r[0] for r in c.execute('SELECT next_source FROM item ORDER BY id')], ['CCD','SLP','CCD + SLP','','','',''])
   self.assertEqual([tuple(r) for r in c.execute('SELECT DISTINCT fc,aed FROM item')],[('1.00','1.00')])
  self.assertEqual(pool.list_rows(self.home,'M164','2026-09',pending=False,include_next=True)['rows'][0][-3:],['Yes','2026-10','CCD'])
  self.assertEqual(reports.summary(self.home,'M164',next_status=True)['ageing'][0][:3],['M164','Next month',3])
  self.assertNotIn('Next month',[r[1] for r in reports.summary(self.home,'M164')['ageing']])
  dest=self.home/'pool.xlsx';offsets.export_data(self.home,'pool','M164','2026-09',dest)
  w=load_workbook(dest,read_only=True);rows=list(w['Exception Pool'].values)[1:];w.close()
  self.assertEqual(rows[0][-9:],('Next month','Next month coverage','Next month source','Next month linked ticket','Account','Entry','Order code','Additional comments','Additional notes'));self.assertEqual(rows[1][-9:-5],('Yes','2026-10','CCD',None))
  dest=self.home/'ageing.xlsx';reports.export(self.home,'report','M164','',dest,view='ageing',next_status=True)
  w=load_workbook(dest,read_only=True);self.assertIn('Next month',[r[8] for r in w['Open Items'].values]);w.close()
  self.upload('CCD','official','2026-10',['0000000004'])
  r=related.tag(self.home,'M164','2026-10',self.actor);self.assertEqual(r['matched'],3);self.assertIn('(official)',r['sources']['CCD'][0])
  with closing(pool.db(self.home)) as c:self.assertEqual([r[0] for r in c.execute('SELECT next_source FROM item ORDER BY id')],['','SLP','SLP','CCD','','',''])
 def test_linked_tickets_in_the_next_month(self):
  """The original and the reissued tickets of a document are looked for as well, in a column of its own."""
  import json,lookup,report_builder as rb,tickets
  links=self.home/'links.csv';ask=lambda doc:next((x for i,x in enumerate(out.get('linked',[])) if out['rows'][i][4]==doc),None)
  said=lambda text:(links.write_text('ORIGINAL TICKET,Document\n'+text),tickets.upload(self.home,links,'2026-09'))
  said('1760000000002,1760000000012\n1760000000012,1760000000022\n1760000000004,1760000000014\n1760000000001,1760000000011\n2350000000003,2350000000013\n')
  # 2 is there itself and by one it was reissued to, 4 only by a linked one; 3 is another airline's; 1 has a reissue that is not there.
  self.upload('CCD','interim','2026-10',['0000000002','0000000022','0000000014']);self.upload('SLP','interim','2026-10',['0000000014','0000000099'])
  r=related.tag(self.home,'M164','2026-10',self.actor);self.assertEqual((r['checked'],r['matched'],r['linked'],r['more']),(4,1,1,', 1 more by a linked ticket'))
  out=pool.list_rows(self.home,'M164','2026-09',pending=False,include_next=True);self.assertEqual([ask(d) for d in ('0000000001','0000000002','0000000004')],['','1760000000022 in CCD','1760000000014 in CCD + SLP'])
  self.assertNotIn('linked',pool.list_rows(self.home,'M164','2026-10',pending=False,include_next=True))  # a line of that month is not looked for
  dest=self.home/'pool.xlsx';offsets.export_data(self.home,'pool','M164','2026-09',dest);w=load_workbook(dest,read_only=True);rows=list(w['Exception Pool'].values)[1:];w.close();at=rows[0].index('Next month linked ticket')
  at_doc=rows[0].index('Document');self.assertEqual({r[at_doc]:r[at] for r in rows[1:4]},{'0000000001':None,'0000000002':'1760000000022 in CCD','0000000004':'1760000000014 in CCD + SLP'})
  got=rb.execute(self.home,json.dumps(dict(model='exception',rows=['doc','next_linked'],filters=[dict(field='next_linked',op='contains',value='SLP')])));self.assertEqual([list(x)[:2] for x in got['rows']],[['0000000004','1760000000014 in CCD + SLP']])
  got=lookup.run(self.home,lookup.read_text('Doc\n0000000002\n',True,'auto'),json.dumps(dict(table='exception',rules=[[dict(field='doc',how='ticket',input='Doc')]],columns=['next_linked'])));self.assertEqual(got['rows'][0][-1],'1760000000022 in CCD')
  # Many tickets of one chain: six are named. What does not hold any more goes with the next run.
  said(''.join(f'1760000000004,17600000001{i:02d}\n' for i in range(10)));self.upload('CCD','official','2026-10',[f'00000001{i:02d}' for i in range(9)])
  r=related.tag(self.home,'M164','2026-10',self.actor);out=pool.list_rows(self.home,'M164','2026-09',pending=False,include_next=True)
  self.assertEqual((ask('0000000002'),ask('0000000004')),('','1760000000014 in SLP; '+'; '.join(f'17600000001{i:02d} in CCD' for i in range(5))+' and 4 more'))
  # An earlier version on another PC tags anew, without a word on the linked tickets: then nothing is said of them.
  with closing(pool.db(self.home)) as c,c:c.execute("INSERT INTO next_run(sub,period,actor,evidence,checked,matched) VALUES('M164','2026-10','x','{}',4,1)")
  self.assertNotIn('linked',pool.list_rows(self.home,'M164','2026-09',pending=False,include_next=True))
 def test_paid_search_and_duplicate(self):
  path=self.home/'paid.xlsx';w=Workbook();w.active.append(['Tickets','Paid Seat (FC)']);w.active.append(['0000000123','-12.34']);w.active.append([1760000000124,25]);w.save(path);w.close()
  self.assertEqual(related.paid_upload(self.home,path,'2026-10',self.actor)['rows'],2)
  self.assertEqual(related.paid_search(self.home,'0000000123','2026-10')['rows'][0][:5],['2026-10','0000000123',None,'-12.34',None])
  with self.assertRaisesRegex(ValueError,'already registered'):related.paid_upload(self.home,path,'2026-11',self.actor)
  self.assertEqual(related.paid_search(self.home)['total'],2)
