"""Files with more columns than are read: in any order, without a heading or with one that comes again, and on a sheet of any name."""
import csv
import io
import unittest

from openpyxl import Workbook, load_workbook

import engine as e
import generation as g
import headings
import opening_workbook as ow
import pool
import recognise
import short_over
from testkit import MONTH, App

EXTRA = ('My note', '', '', 'Amount in USD', 'My note')


def book(rows, title='Results', before=0, more=()):
    """An .xlsx with these rows on one sheet, some lines above the headings, and other sheets (title, rows)."""
    w = Workbook(); w.active.title = title
    for _ in range(before):
        w.active.append(['Printed on 01/10/2026'])
    for r in rows:
        w.active.append(list(r))
    for name, lines in more:
        ws = w.create_sheet(name, 0)
        for r in lines:
            ws.append(list(r))
    out = io.BytesIO(); w.save(out); return out.getvalue()


class Rules(unittest.TestCase):
    def test_places(self):
        self.assertEqual(headings.places(['', 'b ', 'X', ' a  A', 'x'], ('A a', 'B')), {'A a': 3, 'B': 1})
        self.assertIsNone(headings.places(['a'], ('A', 'B'))); self.assertEqual(headings.lacking(['a'], ('A', 'B')), ['B'])
        with self.assertRaisesRegex(ValueError, 'the column "A" twice'):
            headings.places(['a', 'A'], ('A',))
        self.assertEqual(headings.places(['a', 'c', 'C'], ('A',), ('C', 'D')), {'A': 0, 'C': 1})


class Files(App):
    def setUp(self):
        super().setUp()
        self.scope('M164')

    def file(self, name, raw):
        path = self.home.parent / f'{self.home.name}-{name}'; path.write_bytes(raw); self.addCleanup(path.unlink, missing_ok=True); return path

    def text(self, role, rows, extra=EXTRA, order=1):
        """A source file as text: the needed columns in another order, with others between them. rows: dicts."""
        sep, needed = e.SPECS[role]; needed = sorted(needed)[::order]
        heads = [needed[0], *extra[:2], *needed[1:], *extra[2:]]
        lines = [sep.join(heads)]
        for r in rows:
            lines.append(sep.join([r.get(needed[0], ''), 'x', 'y', *(r.get(k, '') for k in needed[1:]), 'z', '12', '']))
        return ('\n'.join(lines) + '\n').encode()

    def test_text_files(self):
        row = {'Nominal': '17029', 'Sub Nominal': 'M164', 'Financial Period': 'SEP-26', 'Accounted Value': '10.00', 'Entered Value': '10.00', 'Currency': 'AED', 'Category': 'Spreadsheet', 'Feeder Ref No.': 'R1'}
        for order in (1, -1):
            raw = self.text('OF', [row], order=order); path = self.file(f'of{order}.tsv', raw)
            (n, r), = e.rows(path, 'OF'); self.assertEqual((n, {k: r[k] for k in row}), (2, row)); self.assertEqual((r['My note'], r['Amount in USD'], '' in r), ('z' if False else r['My note'], '12' if order else '', False))
            self.assertEqual(recognise.identify(self.home, path)[0], 'OF')
        upper = self.file('upper.tsv', raw.replace(b'Accounted Value', b'ACCOUNTED  value')); self.assertEqual([r['Accounted Value'] for _, r in e.rows(upper, 'OF')], ['10.00'])
        short = self.file('short.tsv', raw.replace(b'\tz\t12\t\n', b'\n')); self.assertEqual(len([*e.rows(short, 'OF')]), 1)
        cut = self.file('cut.tsv', raw.replace(b'\t12\t\n', b'\t12\t\nAED\tx\ty\n'))
        with self.assertRaisesRegex(ValueError, 'invalid column count at line 3: 3 values for'):
            [*e.rows(cut, 'OF')]
        twice = self.file('twice.tsv', raw.replace(b'Amount in USD', b'Accounted Value'))
        with self.assertRaisesRegex(ValueError, 'the column "Accounted Value" is there twice'):
            [*e.rows(twice, 'OF')]

    def test_an_exchange_workbook_with_any_sheet_name(self):
        head, line = ['FTNDAT', 'Note', *g.EXCHANGE[:4], None, 'Note', 'EXCFTNNUM'], ['15/09/2026', 'x', 'I', '395099/26', '5.00', '17029-164', None, 'y', '77']
        for raw in (book([head, line]), book([head, line], 'Select slpmoptrn'), book([head, line], 'Data', 3), book([head, line], 'Data', more=[('SQL', [['select * from x']]), ('Empty', [head])])):
            path = self.file('x.xlsx', raw)
            (_, r), = g.excel_rows(path, g.EXCHANGE, ('EXCFTNNUM', 'NOT THERE')); self.assertEqual((r['EXCAMT'], r['ACCCOD'], r['EXCFTNNUM'], r['NOT THERE']), ('5.00', '17029-164', '77', None))
            self.assertEqual(recognise.identify(self.home, path)[0], 'Exchange IT')
        with self.assertRaisesRegex(ValueError, 'The sheets B, A have the same columns'):
            [*g.excel_rows(self.file('y.xlsx', book([head, line], 'A', more=[('B', [head, line])])), g.EXCHANGE)]
        with self.assertRaisesRegex(ValueError, 'The sheet A lacks the column ACCCOD'):
            [*g.excel_rows(self.file('z.xlsx', book([head[:5]], 'A')), g.EXCHANGE)]
        self.put('Exchange IT', MONTH, book([head, line], 'Data'), '.xlsx')

    def test_receivables(self):
        head = ['Row', 'Billed Amount', None, 'Document Number', 'Remark', 'Invoice/Credit Note', 'Billing Currency', 'Remark']
        for raw in (book([head, [1, 5, 'x', '2858000001', '', '26-1', 'AED', 'y']], 'Any'), book([head, [1, 5, 'x', '2858000001', '', '26-1', 'AED']], 'Any', 2)):
            _, groups = pool.store(self.home, self.file('r.xlsx', raw)); (n, r), = groups['26-1']
            self.assertEqual((r['Billed Amount'], r['Document Number'], r['Billing Currency']), (5, '2858000001', 'AED'))

    def test_opening_csv_and_short_over(self):
        out = io.StringIO(); w = csv.writer(out); heads = ['Note', *pool.OPEN[::-1], '', '']; w.writerow(heads); w.writerow(['n', *('SLP', '10.00', '10.00', 'AED', 'OF1', 'INV1', '2858000001'), 'x', 'y'])
        with pool.opening_source(self.file('o.csv', out.getvalue().encode())) as (_, rows):
            self.assertEqual([*rows], [(2, ('2858000001', 'INV1', 'OF1', 'AED', '10.00', '10.00', 'SLP', ''))])
        head = ['', *short_over.REQUIRED[::-1], 'My note', 'My note']; values = dict(zip(short_over.REQUIRED, ('17029', '164', 'REF1', '2858000001', '5.00')))
        raw = '\n'.join(','.join(x) for x in (head, ['', *(values[k] for k in short_over.REQUIRED[::-1]), 'a', 'b'])).encode()
        found = {r[0]: r for r in short_over.parse(self.file('s.csv', raw), '17029', '164', {})}; self.assertEqual(found['REF1'][3], '5.00')

    def test_registers(self):
        reissue = self.file('reissue.xlsx', book([['My note', 'Document', '', 'Original Ticket', 'My note'], ['x', '2858000002', 1, '2858000001', 'y']], 'Sheet7', 2, [('Cover', [['Reissues of a month']])]))
        self.assertEqual(recognise.identify(self.home, reissue)[0], 'Reissue')
        import tickets
        self.assertEqual(tickets.upload(self.home, reissue, MONTH, 'me')['added'], 1)
        rates = self.file('rates.csv', b'Note,Currency Name,Exchange Rate,Currency,Rate,Month,Note\nx,Euro,9,EUR,4.10,2026-09,y\n')
        import rates as r
        self.assertEqual({k: str(v) for k, v in r.read(rates).items()}, {('EUR', '2026-09'): '4.1'})
        import emd
        path = self.file('emd.csv', b'EMD Number,Note,Note,Ticket Number,Amount\n1762858000009,a,b,1762858000001,5\n')
        self.assertEqual(emd.inspect(self.home, path)['headers'], ['EMD Number', 'Note', 'Note (2)', 'Ticket Number', 'Amount'])

    def test_templates_with_more_columns(self):
        dest = self.home.parent / f'{self.home.name}-t.xlsx'; self.addCleanup(dest.unlink, missing_ok=True)
        ow.save(dest, dict(sub='M205', period='2026-08', closing='10')); w = load_workbook(dest)
        ws = w['Opening Items']; ws.insert_cols(3); ws.cell(1, 3, 'My column'); ws.title = 'Items'; w['Setup'].title = 'Start'
        for col, v in {1: '2858000001', 3: '=1+1', 7: 10, 6: 10, 8: 'SLP', 5: 'AED'}.items():
            ws.cell(2, col, v)
        w.save(dest)
        with ow.read(dest) as (q, rows):
            (_, r), = rows; self.assertIn('not read: My column', q['unread']); self.assertEqual((q['sub'], r[0], r[3], r[5], r[6]), ('M205', '2858000001', 'AED', '10', 'SLP'))


if __name__ == '__main__':
    unittest.main()
