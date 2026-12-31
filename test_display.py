import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from desktop import Bridge

class DisplayPreferences(unittest.TestCase):
 def test_persist_both_preferences(self):
  with TemporaryDirectory() as root:
   p=Path(root); b=Bridge(p); self.addCleanup(b._pool.shutdown)
   self.assertEqual(b.call('preferences',{})['value']['page_size'],25)
   self.assertTrue(b.call('save-preferences',{'size':'50'})['ok'])
   b._window=SimpleNamespace(width=905,height=655); b._save_size_on_close()
   reopened=Bridge(p); self.addCleanup(reopened._pool.shutdown)
   self.assertEqual(reopened.call('preferences',{})['value'],{'width':905,'height':655,'page_size':50,'theme':'system','shape':'soft','motion':'rise','rail':'0','effects':'on','report_style':'executive','document_numbers':'documents','dash_kind':'glance','dash_move':'moved','dash_style':'chart','dash_by':'doc','dash_group':'review','manual_columns':'period|doc|tag|branch|remarks|ccy|fc|aed','dash_show':'aed','dash_pick':'all','dash_young':'split','dash_asat':'month','home_chart':'columns','dash_off':'','dash_age_style':'table','dash_pct':'10','dash_pcts':'','dash_linked':'0','dash_emdpaid':'0','reco_once':'all','reco_others':'1','reco_mode':'exchange','gen_rates':'differ','dash_cards':'1','dash_hide':'','gen_interim':'0','gen_part':'0'})
   self.assertFalse(reopened.call('save-preferences',{'size':'500'})['ok'])
 def test_corrupt_defaults_and_removed_module(self):
  with TemporaryDirectory() as root:
   p=Path(root); (p/'display-preferences.json').write_text('bad')
   b=Bridge(p); self.addCleanup(b._pool.shutdown)
   self.assertEqual(b.call('preferences',{})['value']['width'],1180)
   self.assertFalse(b.call('ledger-dashboard',{})['ok'])
