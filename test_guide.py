"""The user manual: it fits the app (every screen has its guide, every button it names is there), the page gets it, and the PDF holds all of it."""
import html
import re
import unittest
import zlib
from pathlib import Path

import appearance
import build_windows
import guide
import look
import pdf
from testkit import App

HERE = Path(__file__).parent
# Bold words that are no words of the screen: what a sentence stresses, and names with their own ending there.
OWN = {'subnominal', 'open line', 'Load', 'Generate', 'Release', 'Reconcile', 'Follow up', 'the open lines of a subnominal total its closing balance in OF', 'i', 'F1', 'Ctrl K', 'Lists', 'Dates', 'Amounts', 'Searching a document',
       'A document number', 'A Line ID', 'A Reconciliation ID', 'Administrators', 'Only one person at a time can change a subnominal', 'If the shared folder cannot be reached', 'Updates', 'Load the files', 'Compare the files', 'Enter the closing balances',
       'Generate the exceptions', 'Release the month', 'Reconcile by document number', 'Run the computations', 'Match by hand', 'Break up the receivables', 'Write final remarks', 'Generate the entries', 'Check the result', 'Ageing by final remarks', 'Ageing by impact',
       'First card', 'Interim files', 'A CCD file was issued again', 'Run for ... subnominals', 'Who did what...', 'If a posting is not found', 'Who is told about it', 'Leave the reconciliation codes and the amounts as they are', 'Lock', 'Debit or credit',
       'Enter the nominals before the first entry', 'where it stands', 'Hand out a new version'}


def spoken():
    """Everything the app can show, as one text without the codes around it."""
    page = re.sub(r'<[^>]*>', ' ', (HERE / 'index.html').read_text(encoding='utf-8').split('<script')[0])
    text = ' '.join((HERE / f).read_text(encoding='utf-8') for f in ('index.html', *appearance.SCRIPTS.values(), 'coord_ui.js') if f != 'guide_ui.js')
    names = ' '.join((HERE / f).read_text(encoding='utf-8') for f in ('dashboard.py', 'features.py', 'limits.py', 'computations.py', 'issue_work.py', 'review_rules.py', 'reco_steps.py') if (HERE / f).is_file())
    return ' '.join(html.unescape(page + text + names).replace('\\', '').split()).casefold()


class Text(unittest.TestCase):
    def setUp(self):
        self.book = guide.book(); self.sections = [s for c in self.book for s in c['sections']]; self.names = [x for s in self.sections for x in s['ids']]

    def pieces(self):
        for s in self.sections:
            for b in s['blocks']:
                for some in ([b['x']] if isinstance(b.get('x'), list) else []) + b.get('items', []) + ([c for r in [b['head'], *b['rows']] for c in r] if b['t'] == 'table' else []):
                    yield from ((s, x) for x in some)

    def test_every_screen_has_its_guide(self):
        pages = [x for x in re.findall(r'<section class="page" id="page-([a-z0-9-]+)"', (HERE / 'index.html').read_text(encoding='utf-8')) if x != 'guide']
        self.assertEqual(sorted(set(pages) - set(self.names)), []); self.assertEqual(len(self.names), len(set(self.names))); self.assertGreater(len(pages), 40)
        for s in self.sections: self.assertTrue([b for b in s['blocks'] if b['t'] != 'img'], s['title'])

    def test_every_link_leads_somewhere(self):
        self.assertEqual(sorted({x[2] for _, x in self.pieces() if x[0] == 'a'} - set(self.names)), [])

    def test_the_buttons_it_names_are_in_the_app(self):
        app = spoken(); strange = sorted({(x[1].strip(' .,:'), s['title']) for s, x in self.pieces() if x[0] == 'b' and x[1].strip(' .,:').casefold() not in app and x[1].strip(' .,:') not in OWN})
        self.assertEqual(strange, [])

    def test_plain_text(self):
        """Only characters the PDF has, and no mark that was left open."""
        text = guide.FILE.read_text(encoding='utf-8'); text.encode('cp1252')
        for s, x in self.pieces(): self.assertNotRegex(x[1] if x[0] != 'c' else '', r'\*\*|`|\]\(', s['title'])
        self.assertRaises(ValueError, guide.parse, '# A\n\n## Without a name\n\ntext')

    def test_pictures(self):
        used = {b['name'] for s in self.sections for b in s['blocks'] if b['t'] == 'img'}; self.assertEqual(used, {p.stem for p in guide.PICTURES.glob('*.png')})
        self.assertLess(sum(p.stat().st_size for p in guide.PICTURES.glob('*')), 900_000)
        for name in used: pdf._png(guide.picture(name))
        for name in ('../x', 'nothing', '', None): self.assertRaises(ValueError, guide.picture, name)

    def test_it_is_in_the_program(self):
        made = (HERE / 'build_windows.py').read_text(encoding='utf-8'); self.assertIn('guide_ui.js', build_windows.PAGE_FILES); self.assertIn('ROOT / "USER_MANUAL.md"}{os.pathsep}.', made); self.assertIn('ROOT / "guide"}{os.pathsep}guide', made)


class Screen(App):
    def test_for_everyone_and_as_a_pdf(self):
        look.save(self.home, dict(title='Team 17029', subtitle='Our desk', app='Team'), 'x') if hasattr(look, 'save') else None
        r = self.op('guide-read'); self.assertEqual(r['chapters'][0]['sections'][0]['ids'], ['start']); self.assertTrue(self.op('guide-picture', name='pool')['url'].startswith('data:image/png;base64,'))
        self.picks(self.home / 'manual'); self.assertEqual(self.op('guide-save'), 'manual.pdf'); data = (self.home / 'manual.pdf').read_bytes()
        pages = [zlib.decompress(x) for x in re.findall(rb'/Length \d+ /Filter /FlateDecode >>\nstream\n(.*?)\nendstream', data, re.S) if x[:1] == b'x' and b'BT' in zlib.decompress(x)[:4000]]
        text = [b' '.join(re.findall(rb'\((.*?)\) Tj', p)).replace(b'\\(', b'(').replace(b'\\)', b')').decode('cp1252') for p in pages]
        self.assertEqual(len(text), data.count(b'/Type /Page ')); self.assertIn('Team 17029', text[0]) if hasattr(look, 'save') else None
        first = {s['title']: int(n) for s in [s for c in r['chapters'] for s in c['sections']] for n in re.findall(re.escape(s['title']) + r' (\d+)', text[0])[:1]}
        self.assertEqual(len(first), sum(len(c['sections']) for c in r['chapters']))  # the contents fit on the first page
        for title, n in first.items(): self.assertIn(title, text[n - 1], title)  # and every number is the right one
        self.assertGreater(data.count(b'/Subtype /Link'), 100); self.assertEqual(data.count(b'/Subtype /Image'), len(list(guide.PICTURES.glob('*.png'))))


if __name__ == '__main__':
    unittest.main()
