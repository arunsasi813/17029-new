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


class Documents(unittest.TestCase):
    """Document numbers as numbers, each line by itself."""
    NUMBERS = ['1', '2858212345', '1762858212345', '999999999999999', '100000000000000']
    TEXTS = ['0', '0002858212', '1000000000000000', '9999999999999999', '395090/26-27', '3950992627R', '2858 212345', '176-2858212345', '2858212345,2858212346', '2,858,212,345', '2858.5', '-2858212345', '+28', '1E5', '=1+1', '\u0662\u0668',
             '\u00b2', '2858212345a', 'USD122926692', 'a|2', "2858'", '<28>', ' 2858212345', '2858212345 ', '28\n58']
    HEAD = ('Subnominal', 'Document', 'Invoice', 'OF DOC', 'Accounted AED')

    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.home = Path(t.name); self.addCleanup(rs.numbers, 'documents')

    def cells(self, rows, headers=HEAD, **kw):
        """{(row, column): (value, number format)} of the sheet in Excel."""
        with rs.Book(self.home / 'd.xlsx', 'T') as b:
            b.sheet('S', headers, rows, (4,) if headers is self.HEAD else (), **kw)
        w = load_workbook(self.home / 'd.xlsx')
        try:
            return {(c.row, c.column): (unescape(c.value) if isinstance(c.value, str) else c.value, c.number_format) for r in w['S'].iter_rows(min_row=2) for c in r if c.value is not None}
        finally:
            w.close()

    def ways(self, values):
        """The rows written by Python, put together by SQLite and by DuckDB, each before and after the first rows that set the widths."""
        import sqlite3
        import duckdb
        fill = [('M1', '7', '', '', '1.00')] * rs.SAMPLE
        rows = [*(('M1', v, v, v, '1.00') for v in values), *fill, *(('M1', v, v, v, '1.00') for v in values)]
        lite, duck, names = sqlite3.connect(':memory:'), duckdb.connect(), ('sub', 'doc', 'inv', 'ofdoc', 'aed')
        for c in (lite, duck):
            c.execute('CREATE TABLE t(id INTEGER,sub TEXT,doc TEXT,inv TEXT,ofdoc TEXT,aed TEXT)'); c.executemany('INSERT INTO t VALUES(?,?,?,?,?,?)', [(n, *r) for n, r in enumerate(rows)])
        out = [self.cells(iter(rows)), self.cells(lambda cells: cells.rows(lite, names, 'FROM t ORDER BY id')), self.cells(lambda cells: cells.rows(duck, names, 'FROM t ORDER BY id'))]
        lite.close(); duck.close(); return out

    def test_every_way_of_writing_gives_the_same(self):
        values = self.NUMBERS + self.TEXTS; last = len(values) + rs.SAMPLE
        for key, columns in (('documents', (2, 4)), ('invoices', (2, 3, 4)), ('off', ())):
            rs.numbers(key); one, *others = self.ways(values)
            for other in others:
                self.assertEqual({k: (one.get(k), other.get(k)) for k in {*one, *other} if one.get(k) != other.get(k)}, {}, key)
            for start in (2, last + 2):
                for j in (2, 3, 4):
                    got = [one[start + i, j] for i in range(len(values))]
                    want = [(int(v), '0') if j in columns and v in self.NUMBERS else (v, 'General') for v in values]
                    self.assertEqual(got, want, (key, start, j))

    def test_cells_made_beforehand(self):
        """The columns of the registers come in portions made by DuckDB (register_values.ready)."""
        import duckdb
        head = ('Subnominal', 'Conjunction ticket', 'Conjunction AED'); db = duckdb.connect(); some = self.NUMBERS + [v for v in self.TEXTS if v.isprintable() and v == v.strip()]
        db.execute('CREATE TABLE t(n INTEGER,x TEXT,y TEXT)'); db.executemany('INSERT INTO t VALUES(?,?,?)', [(n, v, '1.50') for n, v in enumerate(some)])
        for key in ('documents', 'off'):
            rs.numbers(key); got = self.cells(lambda cells: ((rs.READY, f'<c r="A{rs.ROW}" t="inlineStr"><is><t>M1</t></is></c>' + r[0], 0) for r in db.execute(f"SELECT {cells.made(1, [('x', False), ('y', True)])} FROM t ORDER BY n").fetchall()), head)
            self.assertEqual([got[n, 2] for n in range(2, len(some) + 2)], [(int(v), '0') if key == 'documents' and v in self.NUMBERS else (v, 'General') for v in some], key)
        db.close()

    def test_the_file_opens_without_exponents_or_separators(self):
        got = self.cells([('M1', 1762858212345, None, 2858212345, D('5.00')), ('M1', '1762858212345', None, None, None)]); self.assertEqual([got[2, 2], got[2, 4], got[3, 2]], [(1762858212345, '0'), (2858212345, '0'), (1762858212345, '0')])
        with zipfile.ZipFile(self.home / 'd.xlsx') as z:
            self.assertIn('<v>1762858212345</v>', z.read('xl/worksheets/sheet2.xml').decode())
            wide = [float(x) for x in re.findall(r'<col min="2" max="2" width="([\d.]+)"', z.read('xl/worksheets/sheet2.xml').decode())]
        self.assertTrue(15 <= wide[0] < 20, wide)  # wide enough for all digits: a number that does not fit is shown as ####

    def test_which_columns(self):
        yes = ['Document', 'Document Number', 'Doc', 'doc', 'Doc No.', 'Document no', 'Ticket', 'ticket', 'Ticket Number', 'Original Document', 'Original ticket', 'original_ticket', 'Original Ticket', 'Root Original Ticket', 'Direct original', 'Reissued Ticket',
               'Linked ticket', 'Next ticket', 'Stored ticket', 'Conjunction ticket', 'EMD', 'EMD number', 'emd', 'OF DOC', 'ofdoc', 'OF document', 'OF document number', 'OF reference', 'DOCNUM', 'reissued', 'original', 'ref.doc', 'Requested Refund Document']
        no = ['Documents', 'Reconciliation ID', 'Common code', 'Reconciliation Code', 'Reference No', 'Other Reference', 'Line ID', 'Common Line ID', 'Ticket AED', 'Ticket FC', 'EMD FC', 'EMD rows', 'EMD doc total FC', 'LG doc AED', 'Document Seq Name', 'Original ticket open in',
              'Related documents', 'Conjunction tickets', 'Next month linked ticket', 'Order code', 'Nominal', 'Account Code', 'Period', 'Source line', 'Month', 'Item ID', 'Credit documents', 'Without documents AED', 'Value', 'Matched text']
        invoices = ['Invoice', 'Invoice Number', 'Invoice / Credit Note', 'Invoice/Credit Note', 'inv', 'invoice', 'PGE Invoice', 'Part invoice']; every = [*yes, *no, *invoices, 'Invoice key', 'Invoices', 'Invoice Date']
        named = lambda: [every[j] for j in sorted(rs.documents(every))]
        self.assertEqual(named(), yes); rs.numbers('invoices'); self.assertEqual(named(), yes + invoices); rs.numbers('off'); self.assertEqual(named(), []); self.assertRaises(ValueError, rs.numbers, 'x')

    def test_columns_that_are_named(self):
        """In the file of an entry the document can stand under any heading."""
        for key, want in (('documents', 2858212345), ('off', '2858212345')):
            rs.numbers(key); got = self.cells([('2858212345', '2858212345')], ('Code', 'Text'), docs=[0]); self.assertEqual((got[2, 1][0], got[2, 2][0]), (want, '2858212345'))


if __name__ == '__main__':
    unittest.main()
