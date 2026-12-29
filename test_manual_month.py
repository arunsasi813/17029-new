"""Exceptions of a month loaded from Excel: the template, the checks, the release, and lines for a released month."""
from openpyxl import load_workbook

import generation as g
import manual_month as mm
import pool
from testkit import Home, MONTH

WHO = 'Priya (priya)'


class ManualMonth(Home):
    def book(self, rows, sub='M164', period=MONTH, net='', name='filled.xlsx'):
        path = self.home / name
        mm.template(self.home, path, sub, period)
        w = load_workbook(path)
        if net != '':
            w['Setup']['B6'] = net
        for r in rows:
            w['Exceptions'].append([r.get(k) for k in mm.HEADERS])
        w.save(path); w.close()
        return path

    def row(self, doc, aed, **more):
        return {'Document Number': doc, 'Accounted Value (AED)': aed, 'Currency': 'AED', 'Entered Value': aed} | more

    def test_a_month_ties_to_the_of_file_and_is_released(self):
        self.table('OF', MONTH, [self.of('RAPID', '20', feeder='0101012627'), self.of('RAPID', '5', sub='M692')])
        path = self.book([self.row('0000000001', 12.005, Comment='check', Notes='from mail'), self.row('', 7.99, **{'Invoice Number': '123r', 'Branch': 'receivables'})])
        self.assertEqual(mm.scope_of(path), ('M164', MONTH))
        r = mm.load(self.home, path, 'SLP file is late', WHO)
        self.assertEqual(r['summary'][0][2:8], ['TIED TO OF (draft)', 1, 2, '20.00', '20.00', '0.00'])
        self.assertIn('OF2026-09.tsv', r['issues'][0][4]); self.assertIn(WHO, r['issues'][0][4])
        self.scope('M164', last='2026-08')
        pool.release(self.home, r['run'], 'M164', MONTH, '20')
        self.assertEqual(self.sql('SELECT doc,inv,branch,aed,state,comment,notes FROM item ORDER BY id'),
                         [('0000000001', '', 'Manual', '12.01', 'open', 'check', 'from mail'), ('', '123R', 'Receivables', '7.99', 'pending', '', '')])
        out = self.home / 'run.xlsx'; g.export(self.home, r['run'], out)
        w = load_workbook(out); self.assertEqual([c.value for c in w['Exception Detail'][1]][-3:], ['Comment', 'Final remarks', 'Notes']); w.close()

    def test_without_an_of_file_the_typed_movement_is_used(self):
        path = self.book([self.row('0000000001', 10)])
        with self.assertRaisesRegex(ValueError, 'No OF file is loaded'):
            mm.load(self.home, path, 'x', WHO)
        r = mm.load(self.home, self.book([self.row('0000000001', 10)], net='8.5'), 'x', WHO)
        self.assertEqual((r['summary'][0][2], r['summary'][0][7]), ('VARIANCE REVIEW', '1.50'))
        r = mm.load(self.home, self.book([self.row('0000000001', 10)], net='80'), 'x', WHO)
        self.assertEqual(r['summary'][0][2], 'BLOCKED')
        self.assertIn('Correct the rows in Excel', r['advice'][0]['steps'][0])
        self.scope('M164', last='2026-08')
        with self.assertRaises(ValueError):
            pool.release(self.home, r['run'], 'M164', MONTH, '80')

    def test_a_file_of_an_earlier_version(self):
        """Its column was called Remarks."""
        path = self.book([self.row('0000000001', 10, **{'Final remarks': 'Seen'})], net='10')
        w = load_workbook(path); ws = w['Exceptions']
        at = mm.HEADERS.index('Final remarks') + 1; ws.cell(1, at).value = 'Remarks'; w.save(path); w.close()
        r = mm.load(self.home, path, 'x', WHO)
        self.scope('M164', last='2026-08'); pool.release(self.home, r['run'], 'M164', MONTH, '10')
        self.assertEqual(self.sql('SELECT doc,remarks FROM item'), [('0000000001', 'Seen')])
        w = load_workbook(path); w['Exceptions'].cell(1, at).value = 'Remark'; w.save(path); w.close()
        with self.assertRaisesRegex(ValueError, 'already released'):  # what it does not know is not read, and it says so
            mm.load(self.home, path, 'x', WHO)
        self.assertIn('Columns that were not read: Remark.', mm._read(path)[0]['unread'])

    def test_mistakes_are_named_with_their_row(self):
        path = self.book([self.row('', 1), self.row('1', 'abc'), self.row('1', 2, **{'Sale / Refund': 'both'}), self.row('1', 2, Branch='Exchange Impact')], net='1')
        with self.assertRaises(ValueError) as got:
            mm.load(self.home, path, 'x', WHO)
        for text in ('Row 2: enter a Document', 'Row 3: Entered Value: Invalid', 'Row 4: use Sale', 'Row 5: Exchange Impact'):
            self.assertIn(text, str(got.exception))
        with self.assertRaisesRegex(ValueError, 'Say why'):
            mm.load(self.home, path, ' ', WHO)
        self.table('OF', MONTH, [self.of('RAPID', '20')])
        with self.assertRaisesRegex(ValueError, 'the loaded OF file has 20.00'):
            mm.load(self.home, self.book([self.row('1', 20)], net='21'), 'x', WHO)

    def test_a_blocked_draft_is_corrected_in_excel(self):
        self.table('OF', MONTH, [self.of('RAPID', '20', feeder='0101012627'), self.of('Receivables', '-200', entered='-100', inv='3950992627R', seq='RAPXYZ', doc='900', rate='2')])
        self.table('SLP', MONTH, [self.slp('010101', '18')]); self.exchange()
        draft = self.generate()
        path = self.home / 'draft.xlsx'; mm.template(self.home, path, 'M164', MONTH, draft['run'])
        w = load_workbook(path)
        rows = [r[:7] for r in w['Exceptions'].iter_rows(min_row=2, values_only=True)]
        self.assertEqual([(r[0], r[1], r[5]) for r in rows], [('0000000001', None, 18), (None, '3950992627R', -200)])
        self.assertEqual(sum(r[8] for r in w['Differences'].iter_rows(min_row=2, values_only=True)), 198)
        self.assertEqual([(d.formula1, d.showErrorMessage or None) for d in w['Exceptions'].data_validations.dataValidation if str(d.sqref).startswith('K2:')], [('Lists!$A$2:$A$8', None)])
        w['Exceptions']['F2'] = 20
        w.save(path); w.close()
        r = mm.load(self.home, path, 'Reference 010101 corrected', WHO)
        self.assertEqual(r['summary'][0][2], 'TIED TO OF (draft)')

    def test_lines_for_a_released_month_must_total_zero(self):
        self.scope('M164')
        path = self.book([self.row('0000000001', 10), self.row('0000000002', -9)])
        with self.assertRaisesRegex(ValueError, 'already released'):
            mm.load(self.home, path, 'x', WHO)
        path = self.book([self.row('0000000001', 10), self.row('0000000002', -10)])
        r = mm.load(self.home, path, 'Reclass', WHO)
        self.assertEqual((r['extra'], r['rows']), (True, 2))
        with self.assertRaisesRegex(ValueError, 'changed'):
            mm.add_lines(self.home, path, 'stale', 'Reclass', WHO)
        mm.add_lines(self.home, path, r['sha'], 'Reclass', WHO)
        self.assertEqual(self.sql('SELECT doc,aed,state FROM item ORDER BY id'), [('0000000001', '10.00', 'open'), ('0000000002', '-10.00', 'open')])
        self.assertEqual(self.sql('SELECT action,reason FROM opening_history')[0][0], 'lines-added')
