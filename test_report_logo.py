"""The logo on the reports: what is kept, and that Excel and PDF files show it."""
import base64
import struct
import unittest
import zlib
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

import branding
import offsets
import pdf
import report_logo
import report_style
import workspace
from testkit import App


def png(w, h, rows, form=6, how=0):
    """A PNG of these rows of bytes, each with the filter how."""
    n = {0: 1, 2: 3, 4: 2, 6: 4}[form]
    raw, above = b'', bytes(w * n)
    for row in rows:
        left = [bytes(n) + row[:-n], above, bytes(n) + above[:-n]]
        if how == 4:
            guess = []
            for a, b, c in zip(*left):
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                guess.append(a if pa <= pb and pa <= pc else b if pb <= pc else c)
        else:
            guess = [0] * (w * n) if not how else left[0] if how == 1 else above if how == 2 else [(a + b) // 2 for a, b in zip(left[0], above)]
        raw += bytes([how]) + bytes((v - g) & 255 for v, g in zip(row, guess))
        above = row
    part = lambda name, data: struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))
    return b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, form, 0, 0, 0)) + part(b'IDAT', zlib.compress(raw)) + part(b'IEND', b'')


def url(data):
    return 'data:image/png;base64,' + base64.b64encode(data).decode()


class Logo(App):
    rows = [bytes((x * 7 + y * 31 + k * 60) % 256 if k < 3 else (255 if x % 3 else 128) for x in range(9) for k in range(4)) for y in range(6)]

    def setUp(self):
        super().setUp()
        self.addCleanup(report_style.logo_from, lambda: None)
        self.addCleanup(report_style.use, report_style.current())
        self.picture = png(9, 6, self.rows)

    def test_every_filter_gives_the_same_pixels(self):
        want = bytes((v * a + 255 * (255 - a)) // 255 for row in self.rows for i in range(0, 36, 4) for a in [row[i + 3]] for v in row[i:i + 3])
        for how in range(5):
            self.assertEqual(report_logo.pixels(png(9, 6, self.rows, how=how)), (9, 6, want), how)
        grey = [bytes(range(y, y + 9)) for y in range(6)]
        self.assertEqual(report_logo.pixels(png(9, 6, grey, 0, 4))[2], bytes(v for row in grey for v in row for _ in range(3)))
        w, h, colours = report_logo.pixels(branding.LOGO.read_bytes())
        self.assertEqual((w, h, len(colours)), (128, 128, 128 * 128 * 3))
        for bad in (b'', b'GIF89a', self.picture[:60], self.picture.replace(b'\x08\x06\x00\x00\x00', b'\x10\x06\x00\x00\x00')):
            with self.assertRaises(ValueError):
                report_logo.pixels(bad)

    def test_an_administrator_chooses_it(self):
        self.assertEqual((self.op('report-logo')['kind'], report_style.logo()), ('none', None))
        self.refused('picture first', 'report-logo-save', kind='own')
        self.refused('listed', 'report-logo-save', kind='other')
        self.refused('cannot|not a picture', 'report-logo-save', kind='own', data='data:image/png;base64,AAAA')
        r = self.op('report-logo-save', kind='own', name='company.png', data=url(self.picture))
        self.assertEqual((r['kind'], r['own']['name'], r['own']['url']), ('own', 'company.png', url(self.picture)))
        self.assertEqual(report_style.logo(), self.picture)
        self.op('report-logo-save', kind='app')
        self.assertEqual(report_style.logo(), branding.LOGO.read_bytes())
        self.op('report-logo-save', kind='none')
        self.assertIsNone(report_style.logo())
        self.op('report-logo-save', kind='own')  # the picture of before is still there
        self.assertEqual(report_style.logo(), self.picture)
        self.op('report-logo-save', kind='own', name='new.png', data=url(png(9, 6, self.rows, how=1)))
        with closing(offsets.connect(self.home)) as c:
            self.assertEqual(c.execute('SELECT count(*),count(data) FROM report_logo').fetchone()[:], (5, 1))  # one picture is kept
        self.assertLessEqual({'report-logo-save', 'report-logo-pick'}, workspace.ADMIN)

    def test_a_picture_is_picked(self):
        path = self.home / 'logo.jpg'
        path.write_bytes(b'\xff\xd8\xff\xe0' + bytes(50))
        self.picks(path)
        r = self.op('report-logo-pick')
        self.assertEqual((r['name'], r['url'][:23]), ('logo.jpg', 'data:image/jpeg;base64,'))
        path.write_bytes(b'MZ not a picture')
        self.refused('not a picture', 'report-logo-pick')

    def book(self, name, **more):
        dest = Path(self.home.parent) / f'{self.home.name}-{name}.xlsx'
        self.addCleanup(dest.unlink, missing_ok=True)
        with report_style.Book(dest, 'Test', [('A', 'B')], **more) as b:
            b.sheet('Lines', ('Document', 'AED'), [('1', Decimal('2.00'))] * 400, (1,))
        with ZipFile(dest) as z:
            self.assertIsNone(z.testzip())
            return dest, [n for n in z.namelist() if 'media' in n]

    def test_on_excel_files(self):
        plain, none = self.book('without')
        self.assertEqual(none, [])
        self.op('report-logo-save', kind='own', name='c.png', data=url(self.picture))
        dest, found = self.book('with')
        self.assertEqual(found, ['xl/media/image1.png'])
        with ZipFile(dest) as z:
            self.assertEqual(z.read(found[0]), self.picture)
            # The first page has a drawing, the drawing has the picture, and no other sheet has one.
            rels = {n: z.read(n).decode() for n in z.namelist() if n.endswith('.rels')}
            self.assertEqual([n for n, text in rels.items() if '/drawing' in text], ['xl/worksheets/_rels/sheet1.xml.rels'])
            self.assertIn('../media/image1.png', rels['xl/drawings/_rels/drawing1.xml.rels'])
            self.assertIn('<drawing ', z.read('xl/worksheets/sheet1.xml').decode())
        w, before = load_workbook(dest), load_workbook(plain)
        self.assertEqual(w.sheetnames, ['Report', 'Lines'])
        cells = lambda s: [[c.value for c in row if not str(c.value).startswith('28 ')] for row in s.iter_rows()]
        self.assertEqual([[v for v in row if ':' not in str(v)] for row in cells(w['Report'])], [[v for v in row if ':' not in str(v)] for row in cells(before['Report'])])  # everything else stands where it stood
        self.assertEqual(self.book('template', cover=False)[1], [])
        self.assertEqual(self.book('plain', style='plain')[1], [])

    def test_on_a_pdf(self):
        look = report_style.STYLES['executive']
        for picture in (None, self.picture, branding.LOGO.read_bytes()):
            r = pdf.Report('360 report', 'Ticket 1', look, 'Ana', picture)
            r.lines(['One line'] * 90)
            dest = self.home / 'r.pdf'
            r.save(dest)
            data = dest.read_bytes()
            self.assertEqual(data.count(b'/Subtype /Image'), bool(picture))
            at = [int(x.split()[0]) for x in data[data.rindex(b'xref'):].split(b'\n')[3:] if x.endswith(b'n ') or x.endswith(b'n')]
            self.assertTrue(all(data[p:p + 12].split()[1:3] == [b'0', b'obj'] for p in at))  # the table of the file still fits

    def test_a_report_comes_without_it_when_it_cannot_be_read(self):
        report_style.logo_from(lambda: report_logo.current(self.home / 'nowhere'))
        self.assertIsNone(report_style.logo())
        self.assertFalse((self.home / 'nowhere').exists())


if __name__ == '__main__':
    unittest.main()
