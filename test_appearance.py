"""The page put together, the themes, this PC's saved look, and the Overview figures."""
import json
import re
import tempfile
import unittest
from pathlib import Path

import appearance
import build_windows
import desktop
import report_style


class Look(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.home = Path(t.name); self.addCleanup(report_style.use, report_style.DEFAULT)
        self.b = desktop.Bridge(self.home / 'data'); self.addCleanup(self.b._close)

    def ok(self, op, q=None):
        r = self.b.call(op, q or {}); self.assertTrue(r['ok'], r); return r['value']

    def test_page_holds_every_file(self):
        html = appearance.page()
        for part in ('<style id="ui-css">/*', '<script id="ui-shell">', '<script id="coord-ui">'):
            self.assertEqual(html.count(part), 1, part)
        self.assertNotIn(appearance.SLOT, html); self.assertLess(len(html.encode()), 1_900_000)  # WebView2 takes a page of up to 2 MB
        self.assertEqual(set(build_windows.PAGE_FILES), set(appearance.FILES))
        for name in build_windows.PAGE_FILES:
            self.assertTrue((appearance.FOLDER / name).is_file())

    def test_every_id_used_by_the_scripts_exists(self):
        html = (appearance.FOLDER / 'index.html').read_text(encoding='utf-8'); js = (appearance.FOLDER / 'ui.js').read_text(encoding='utf-8')
        ids = re.findall(r'\bid="([^"]+)"', html); self.assertEqual(len(ids), len(set(ids)))
        used = set(re.findall(r"\bel\('([\w-]+)'\)", html + js))
        self.assertEqual(used - set(ids), set())
        for page in re.findall(r'data-(?:page|open)="([\w-]+)"', html):
            self.assertIn('page-' + page, ids)

    def test_each_theme_sets_every_colour(self):
        css = (appearance.FOLDER / 'ui.css').read_text(encoding='utf-8')
        names = lambda key: set(re.findall(r'(--[\w-]+):', re.search(r'\[data-theme="%s"\]\{(.*?)\n\}' % key, css, re.S)[1]))
        for key in appearance.THEMES:
            self.assertEqual(names('light') - names(key), set(), key)

    def test_saved_look(self):
        self.assertEqual(self.ok('preferences')['theme'], 'system')
        self.ok('save-appearance', {'theme': 'glass', 'rail': '1', 'report_style': 'gold'})
        self.assertEqual(report_style.current(), 'gold')
        for bad in ({'theme': 'neon'}, {'theme': ['glass']}, {'width': 5}, {}):
            self.assertFalse(self.b.call('save-appearance', bad)['ok'], bad)
        saved = desktop.read_preferences(self.b._prefs_path)
        self.assertEqual([saved[k] for k in ('theme', 'rail', 'effects', 'report_style')], ['glass', '1', 'on', 'gold'])
        self.assertIn('data-wanted="glass" data-theme="glass" data-density="compact" data-rail="1"', appearance.dress(appearance.page(), saved))
        listed = self.ok('appearance')
        self.assertEqual([t[0] for t in listed['themes']], list(appearance.THEMES)); self.assertEqual(listed['styles'][0]['key'], 'executive')

    def test_damaged_preferences_fall_back(self):
        path = self.home / 'p.json'
        path.write_text(json.dumps({'theme': 'neon', 'density': 3, 'report_style': ['gold'], 'rail': '1'}))
        p = desktop.read_preferences(path)
        self.assertEqual([p[k] for k in ('theme', 'density', 'report_style', 'rail')], ['system', 'compact', 'executive', '1'])

    def test_overview_of_an_empty_and_a_used_folder(self):
        r = self.ok('overview')
        self.assertEqual((r['open'], r['released'], r['rates'], r['registers']['LG']), (0, '', [0, ''], [0, '']))
        import rates
        f = self.home / 'rates.csv'; f.write_text('Currency,Rate\nUSD,3.6725\nINR,0.0437\n')
        rates.upload(self.b._data, f, '2026-10', 'me')
        self.assertEqual(self.ok('overview')['rates'], [2, '2026-10'])


if __name__ == '__main__':
    unittest.main()
