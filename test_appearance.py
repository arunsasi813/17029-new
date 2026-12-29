"""The page put together, the themes, this PC's saved look, and the Overview figures."""
import json
import re
import tempfile
import unittest
import unittest.mock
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
        for part in ('<style id="ui-css">/*', '<script id="ui-shell">', '<script id="ui-cases">', '<script id="ui-entries">', '<script id="coord-ui">'):
            self.assertEqual(html.count(part), 1, part)
        self.assertNotIn(appearance.SLOT, html); self.assertLess(len(html.encode()), 1_900_000)  # WebView2 takes a page of up to 2 MB
        self.assertEqual(set(build_windows.PAGE_FILES), set(appearance.FILES))
        for name in build_windows.PAGE_FILES:
            self.assertTrue((appearance.FOLDER / name).is_file())

    def test_every_id_used_by_the_scripts_exists(self):
        html = (appearance.FOLDER / 'index.html').read_text(encoding='utf-8'); js = ''.join((appearance.FOLDER / n).read_text(encoding='utf-8') for n in ('ui.js', 'cases_ui.js', 'entry_ui.js'))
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

    def test_page_styles_and_motion(self):
        css = (appearance.FOLDER / 'ui.css').read_text(encoding='utf-8')
        for key in set(appearance.SHAPES) - {'soft'}:
            self.assertIn(f'html[data-shape={key}]{{', css)
        for key in set(appearance.MOTIONS) - {'none'}:
            self.assertIn(f'[data-motion={key}]', css)
        self.ok('save-appearance', {'shape': 'ledger', 'motion': 'slide'}); saved = desktop.read_preferences(self.b._prefs_path)
        self.assertIn('data-shape="ledger" data-motion="slide"', appearance.dress(appearance.page(), saved))
        self.assertFalse(self.b.call('save-appearance', {'shape': 'round'})['ok'])
        r = self.ok('appearance'); self.assertEqual(([x[0] for x in r['shapes']], [x[0] for x in r['motions']]), (list(appearance.SHAPES), list(appearance.MOTIONS)))

    def test_document_numbers_are_numbers_or_text(self):
        """The option of this PC: on at first, kept, and used for the next Excel file at once."""
        import report_style
        self.addCleanup(report_style.numbers, 'documents'); self.assertEqual([x[0] for x in self.ok('appearance')['numbers']], ['documents', 'invoices', 'off']); self.assertEqual(self.ok('preferences')['document_numbers'], 'documents')
        for key, places in (('off', set()), ('invoices', {0, 1}), ('documents', {0})):
            self.ok('save-appearance', {'document_numbers': key}); self.assertEqual(report_style.documents(['Document', 'Invoice']), places); self.assertEqual(desktop.read_preferences(self.b._prefs_path)['document_numbers'], key)
        self.assertFalse(self.b.call('save-appearance', {'document_numbers': 'some'})['ok'])
        page = appearance.page(); self.assertIn('id="numbers-row"', page)

    def test_a_pc_that_used_a_metal_theme_gets_another(self):
        path = self.home / 'p.json'
        for was, now in appearance.GONE.items():
            path.write_text(json.dumps({'theme': was})); self.assertEqual(desktop.read_preferences(path)['theme'], now); self.assertIn(now, appearance.THEMES); self.assertNotIn(was, appearance.THEMES)
        self.assertNotIn('sheen', (appearance.FOLDER / 'ui.css').read_text(encoding='utf-8'))

    def test_damaged_preferences_fall_back(self):
        path = self.home / 'p.json'
        path.write_text(json.dumps({'theme': 'neon', 'dash_kind': 3, 'density': 'comfortable', 'report_style': ['gold'], 'rail': '1'}))
        p = desktop.read_preferences(path)
        self.assertEqual([p.get(k) for k in ('theme', 'dash_kind', 'density', 'report_style', 'rail')], ['system', 'glance', None, 'executive', '1'])

    def test_overview_of_an_empty_and_a_used_folder(self):
        r = self.ok('overview')
        self.assertEqual((r['open'], r['released'], r['rates'], r['registers']['LG']), (0, '', [0, ''], [0, '']))
        import rates
        f = self.home / 'rates.csv'; f.write_text('Currency,Rate\nUSD,3.6725\nINR,0.0437\n')
        rates.upload(self.b._data, f, '2026-10', 'me')
        self.assertEqual(self.ok('overview')['rates'], [2, '2026-10'])

    def test_overview_of_the_pool(self):
        import pool
        from contextlib import closing
        f = self.home / 'opening.csv'
        for sub, last, lines in (('M164', '2026-09', ('100.10', '-40.05', '7.00')), ('M205', '2026-07', ('5.55',))):
            f.write_text(','.join(pool.OPEN) + '\n' + ''.join(f'{i:06d},,OF{i},AED,{v},{v},SLP\n' for i, v in enumerate(lines)))
            pool.opening(self.b._data, sub, last, f'{sum(round(float(v) * 100) for v in lines) / 100:.2f}', f)
        with closing(pool.db(self.b._data)) as c, c:
            c.execute("UPDATE item SET period='2025-01' WHERE aed='7.00'")
            c.execute("UPDATE item SET period='2026-08',state='pending' WHERE aed='-40.05'")
        r = self.ok('overview')
        self.assertEqual((r['open'], r['pending']), (3, 1))
        self.assertEqual(r['ageing'], [['2025-01', 1, '7.00'], ['2026-07', 1, '5.55'], ['2026-08', 1, '-40.05'], ['2026-09', 1, '100.10']])
        one = dict(sub='M164', last='2026-09', active=True, open=2, pending=1, net='67.05', oldest='2025-01', proposals=0, waiting=0, gap='0.00')
        self.assertEqual(r['close'], [one, dict(sub='M205', last='2026-07', active=True, open=1, pending=0, net='5.55', oldest='2026-07', proposals=0, waiting=0, gap='0.00')])
        with closing(pool.db(self.b._data)) as c, c:
            c.execute("UPDATE scope SET balance='6' WHERE sub='M205'")
        r = self.ok('overview'); self.assertEqual((r['close'][1]['gap'], r['todo']['gaps'], r['todo']['new']), ('0.45', [['M205', '0.45']], 0))
        with unittest.mock.patch('overview.MONTHS', 2):
            self.assertEqual(self.ok('overview')['ageing'][0], ['Earlier', 2, '12.55'])


class Tabs(unittest.TestCase):
    """Debit and Credit are the same page; the other one is opened anew, with the lines to show there."""
    def test_the_page_says_which_tab_it_is(self):
        look = desktop.read_preferences(Path('none'))
        page = appearance.page()
        self.assertIn('data-tab="dash" data-side="debit" data-go=""', appearance.dress(page, look))
        self.assertIn('data-tab="credit" data-side="credit" data-go="{&quot;doc&quot;: &quot;&lt;b&gt;&quot;}"', appearance.dress(page, look, 'credit', {'doc': '<b>'}))

    def test_open_tab(self):
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as tmp:
            b = desktop.Bridge(Path(tmp))
            shown = []
            b._window = type('Window', (), {'load_html': lambda self, html: shown.append(html)})()
            try:
                self.assertEqual(b.call('open-tab', dict(tab='credit', go='{"sub": "M900", "page": "pool"}')), {'ok': True, 'value': None})
                for q in (dict(tab='dash'), dict(tab='credit', go='[1]'), dict(tab='credit', go='{"x": "1"}'), dict(tab='credit', go='{"sub": 1}')):
                    self.assertIn('Choose Debit or Credit', b.call('open-tab', q)['error'])
                for _ in range(100):
                    if shown:
                        break
                    time.sleep(.02)
                self.assertEqual(len(shown), 1)
                self.assertIn('data-side="credit" data-go="{&quot;sub&quot;: &quot;M900&quot;', shown[0])
            finally:
                b._close()


if __name__ == '__main__':
    unittest.main()
