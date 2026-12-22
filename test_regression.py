import csv,io,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import engine,append_preview as a
class Changes(unittest.TestCase):
 def setUp(self):
  t=TemporaryDirectory(); self.addCleanup(t.cleanup); self.p=Path(t.name)
 def ccd(self, dates, coverage='2026-10', kind='official', cls='Sale'):
  f=io.StringIO(); w=csv.DictWriter(f,sorted(engine.SPECS['CCD'][1]),delimiter='|',lineterminator='\n'); w.writeheader()
  for date in dates: w.writerow({'Invoice/Credit Note':'395099/26-27','Carrier Numeric Code':'176','Document Number':'001','Billing Currency':'JPY','Billed Amount':'10','Sale/Refund':cls,'Process Date':date,'File Name':'test'})
  b=f.getvalue().encode(); return engine.upload(self.p,'CCD',kind,coverage,'CCD4009_OCT26.dlt',io.BytesIO(b),len(b))
 def test_registered_coverage_not_process_date(self):
  dates=['30-SEP-26','2026-10-01','01-Nov-2026']; r=self.ccd(dates)
  audit=r['ccd_audit']; self.assertEqual(audit['outside'],2); self.assertEqual(audit['examples'][0],{'line':2,'process_date':'2026-09-30'})
  self.assertEqual(engine.inventory(self.p)[0]['ccd_audit'],audit)
  self.assertEqual(engine.inventory(self.p)[0]['name'],'CCD4009_OCT26.dlt')
  c=engine.ccd_lookup(self.p,'395099/26-27','JPY','2026-10','-30'); self.assertEqual(c['status'],'STANDALONE_FILE_TIE')
  self.assertTrue(self.ccd(dates)['duplicate'])
  with self.assertRaisesRegex(ValueError,'already registered'): self.ccd(dates,'2026-09')
 def test_invalid_and_interim(self):
  with self.assertRaisesRegex(ValueError,'line 3: Invalid CCD Process Date'): self.ccd(['1-Oct-26','31-Sep-26'])
  self.assertEqual(engine.inventory(self.p),[])
  self.ccd(['30-SEP-26'],kind='interim'); self.assertEqual(engine.ccd_lookup(self.p,'395099/26-27','JPY','2026-10','-10')['status'],'NO_UNAMBIGUOUS_SINGLE_FILE_TIE')
 def test_control_changes_with_subnominal(self):
  paths={r:self.p/(str(i)+'.csv') for i,r in enumerate(a.ROLES)}
  for path,cols in zip(paths.values(),a.REQUIRED): path.write_text(','.join(cols)+'\n')
  of=self.p/'base.tsv'; out=self.p/'out.csv'
  with of.open('w',newline='') as f:
   w=csv.DictWriter(f,sorted(engine.SPECS['OF'][1]),delimiter='\t'); w.writeheader(); b={'Nominal':'17029','Financial Period':'SEP-26','Sub Nominal':'M164','Accounted Value':'12.25'}
   w.writerow(b); w.writerow(b|{'Sub Nominal':'M692','Accounted Value':'15'}); w.writerow(b|{'Financial Period':'AUG-26','Accounted Value':'90'})
  self.assertEqual(a.run(paths,of,'SEP-26','m164','legacy-five-prepared',out)['of_aed'],'12.25')
  self.assertEqual(a.run(paths,of,'SEP-26','M692','legacy-five-prepared',out)['of_aed'],'15.00')
  with self.assertRaisesRegex(ValueError,'profile'): a.run(paths,of,'SEP-26','M164','other',out)

 def test_native_file_picker_filter(self):
  import sys
  from unittest.mock import Mock, patch
  from desktop import Bridge
  b=Bridge(self.p); self.addCleanup(b._pool.shutdown)
  b._window=Mock(); path=self.p/'CCD4009_OCT26.dlt'; b._window.create_file_dialog.return_value=(str(path),)
  with patch.dict(sys.modules,{'webview':Mock()}):
   self.assertEqual(b.pick('CCD'),{'ok':True,'value':path.name})
   self.assertIn('*.dlt',b._window.create_file_dialog.call_args.kwargs['file_types'][0])

 def test_blank_class_audited_unsigned_by_rule(self):
  result=self.ccd(['22-Oct-26'],cls='')
  self.assertEqual(result['ccd_audit']['blank_sale_refund_lines'],[2])
  self.assertEqual(engine.ccd_lookup(self.p,'395099/26-27','JPY','2026-10','10')['status'],'STANDALONE_FILE_TIE')
