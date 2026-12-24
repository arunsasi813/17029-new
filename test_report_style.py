"""Every exported workbook: values exactly as stored, one look, and the Report page."""
import re
import tempfile
import unittest
import zipfile
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook
from openpyxl.utils.escape import unescape

import report_style as rs

HEAD = ('Subnominal', 'Document', 'Accounted AED', 'Exchange Rate', 'Rate source', 'State', 'Source line')
ROWS = [('M164', '00012', '-367.25', '3.6725', 'OF', 'open', 7), ('M164', '=1+1', '10.5', None, '', 'pending', 8), ('M692', 'x\x01y', '1234567890123456.78', '1', 'OF', 'open', None)]


class Styles(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.home = Path(t.name); self.addCleanup(rs.use, rs.DEFAULT)

    def save(self, name='a.xlsx', rows=ROWS, **kw):
        with rs.Book(self.home / name, 'Exception Pool', [('Subnominal', 'M164'), ('Period', '')]) as b:
            b.sheet('Items', HEAD, rows, (2, 3), **kw)
        w = load_workbook(self.home / name); self.addCleanup(w.close); return w

    def test_values_are_literal_and_amounts_are_numbers(self):
        ws = self.save()['Items']
        self.assertEqual([c.value for c in ws[1]], list(HEAD))
        self.assertEqual([ws['B2'].value, ws['C2'].value, ws['D2'].value, ws['G2'].value], ['00012', -367.25, 3.6725, 7])
        self.assertEqual((ws['B3'].value, ws['B3'].data_type), ('=1+1', 's'))  # text, never a formula
        self.assertEqual((ws['C4'].value, ws['C4'].data_type), ('1234567890123456.78', 's'))  # more digits than Excel keeps
        self.assertIsNone(ws['D3'].value)
        self.assertEqual((ws['C2'].number_format, ws['D2'].number_format), (rs.MONEY, rs.RATE))
        self.assertEqual((ws.freeze_panes, ws.auto_filter.ref), ('B2', 'A1:G4'))

    def test_awkward_text_and_numbers(self):
        odd = ['<b>&"x"</b>', ' lead', 'trail ', 'a\nb\tc', '_x0041_', 'x\x01y', 'été 漢字 😀', "'quoted", '00012', '1E5', '#N/A', 'z' * 32767]
        numbers = [D('0.00'), D('-0.00'), D('-1234567890123.45'), D('1E+3'), 7, 2.5, -3, True, float('inf'), D('0.0437')]
        with rs.Book(self.home / 'o.xlsx', 'T') as b:
            b.sheet('S', ('Text', 'Value'), [(t, None) for t in odd] + [(None, v) for v in numbers] + [('z' * 40000, None)])
        w = load_workbook(self.home / 'o.xlsx'); self.addCleanup(w.close); ws = w['S']
        self.assertEqual([unescape(ws.cell(i, 1).value) for i in range(2, 14)], odd)
        self.assertTrue(all(ws.cell(i, 1).data_type in 's' for i in range(2, 14)))
        self.assertEqual([ws.cell(i, 2).value for i in range(14, 24)], [0, 0, -1234567890123.45, 1000, 7, 2.5, -3, 'True', 'inf', 0.0437])
        self.assertEqual(len(ws.cell(24, 1).value), 32767)

    def test_rows_past_the_sample_are_written_the_same(self):
        """Further down a sheet, rows take a shorter way: the same values must give the same cells."""
        texts = ['00012', '', None, 'A-1', ' lead', '<b>&', 'z' * 32767, 'z' * 40000, 'a\nb', '_x0041_', 'x\x01y', 'Total', '1E5', 'é漢', '٣', '²', 'trail ', "'q"]
        amounts = ['0.00', '-0.00', '0', '0.01', '-0.01', '-367.25', '10.5', '10', '1234567890123456.78', '12345678901.00', '123456789012.34', '1234567890123.45', '000.50', '01.50', '-07.25', '1e3',
                   'n/a', 'NaN', 'Infinity', '', None, ' 5.00', '5.00 ', '٣.٢٥', '5.00\n', D('1.10'), D('0.00'), 7, 2.5, True, '-', '.50', '5.']
        block = [(t, 'x', a, None, t, 'open', i) for i, t in enumerate(texts) for a in ('1.00', '')] + [('M164', a, a, a, a, 'open', a) for a in amounts]
        self.assertLess(len(block), rs.SAMPLE)
        with rs.Book(self.home / 'o.xlsx', 'T') as b:
            b.sheet('S', HEAD, block + [('fill',)] * rs.SAMPLE + block, (2, 3), colors=lambda r: 'FFEEAA' if r[-1] == 7 else None)
        with zipfile.ZipFile(self.home / 'o.xlsx') as z:
            rows = re.findall(r'<row r="(\d+)">(.*?)</row>', z.read('xl/worksheets/sheet2.xml').decode(), re.S)
        cells = [re.sub(rf'(<c r="[A-Z]+){n}"', r'\1"', row) for n, row in rows]
        self.assertEqual((len(cells), cells[:len(block)]), (2 * len(block) + rs.SAMPLE, cells[-len(block):]))

    def test_every_style(self):
        for key, look in rs.STYLES.items():
            rs.use(key); w = self.save(key + '.xlsx')
            self.assertEqual(w.sheetnames, ['Report', 'Items'] if look['head'] else ['Items'])
            if look['head']:
                self.assertEqual(w['Items']['A1'].fill.fgColor.rgb, 'FF' + look['head'])
                self.assertEqual(w['Report']['B2'].value, 'Exception Pool')
        with self.assertRaisesRegex(ValueError, 'listed export style'):
            rs.use('neon')

    def test_report_page_lists_sheets_and_totals(self):
        ws = self.save(rows=[('M164', str(i), '0.10', '1', 'OF', 'open', i) for i in range(7)], capacity=3)['Report']
        cells = [[c.value for c in r][1:4] for r in ws.iter_rows()]
        self.assertIn(['Items (and 2 more)', 7, 0.7], cells); self.assertIn(['Subnominal', 'M164', None], cells)
        self.assertFalse(any(r[0] == 'Period' for r in cells))  # a fact without a value is left out

    def test_a_total_row_is_not_added_again_and_generated_is_not_a_rate(self):
        with rs.Book(self.home / 't.xlsx', 'T', [('A', 'b')]) as b:
            b.sheet('S', ('Subnominal', 'Generated AED', 'Accounted AED'), [('M164', '5', '1.5'), ('M692', '6', '2'), ('Total', '11', '3.5')], (1, 2))
        w = load_workbook(self.home / 't.xlsx'); self.addCleanup(w.close)
        self.assertIn(['S', 2, 11], [[c.value for c in r][1:4] for r in w['Report'].iter_rows()])
        self.assertEqual(w['S']['B2'].number_format, rs.MONEY); self.assertTrue(w['S']['C4'].font.bold)
        for cell in ('B2', 'C2', 'E2', 'E3'):  # the title bar runs the whole width
            self.assertEqual(w['Report'][cell].fill.fgColor.rgb, 'FF' + rs.STYLES[rs.DEFAULT]['title'])

    def test_long_sheets_continue(self):
        w = self.save(rows=[('M164', str(i), '1', '1', 'OF', 'open', i) for i in range(7)], capacity=3)
        self.assertEqual(w.sheetnames, ['Report', 'Items', 'Items 2', 'Items 3'])
        self.assertEqual([w[n].max_row for n in w.sheetnames[1:]], [4, 4, 2])
        self.assertEqual(self.save('e.xlsx', rows=[])['Items'].max_row, 1)

    def test_a_failed_export_leaves_nothing_behind(self):
        (self.home / 'a.xlsx').write_text('old')
        def rows():
            yield ROWS[0]
            raise ValueError('stop')
        with self.assertRaisesRegex(ValueError, 'stop'):
            self.save(rows=rows())
        self.assertEqual([p.name for p in self.home.iterdir()], ['a.xlsx']); self.assertEqual((self.home / 'a.xlsx').read_text(), 'old')
        with mock.patch.object(rs.os, 'replace', side_effect=PermissionError), self.assertRaisesRegex(ValueError, 'open in Excel'):
            self.save()
        self.assertEqual([p.name for p in self.home.iterdir()], ['a.xlsx'])

    def test_money_without_a_listed_column(self):
        with rs.Book(self.home / 'd.xlsx', 'T') as b:
            b.sheet('S', ('A', 'B'), [('x', D('1.5'))])
        self.assertEqual(load_workbook(self.home / 'd.xlsx')['S']['B2'].value, 1.5)


if __name__ == '__main__':
    unittest.main()
