"""New lines in the Exception Pool that total zero, and taking them back."""
import json
import unittest
from contextlib import closing

import new_lines
import of_gap
import offsets
import split
from testkit import App, Home

ANA = 'ana'


class Lines(Home):
    def setUp(self):
        super().setUp(); self.scope('M164')

    def add(self, *rows, **q):
        return new_lines.add(self.home, dict(dict(sub='M164', reason='to the right ticket', rows=json.dumps([dict(zip(('doc', 'aed', 'tag', 'ccy', 'fc', 'comment', 'remarks', 'order'), r)) for r in rows])), **q), ANA)

    def rows(self):
        with closing(offsets.connect(self.home)) as c: return [tuple(r) for r in c.execute("SELECT doc,ccy,fc,aed,tag,period,branch,state FROM item ORDER BY id")]

    def test_two_lines_and_the_pool_agrees_as_before(self):
        self.item('2858000001', '100.00', period='2026-08'); gap = lambda: of_gap.listing(self.home); before = gap()
        r = self.add(('2858000001', '-100.00', 'refund'), ('176-2999999999', '100', 'Sale', 'usd', '27.23', 'moved', 'Reviewed and cleared in Dec', 'ORD1')); self.assertEqual((r['count'], r['moved'], gap()), (2, '100.00', before))
        self.assertEqual(self.rows()[1:], [('2858000001', 'AED', '-100.00', '-100.00', 'Refund', r['period'], 'Spreadsheet', 'open'), ('176-2999999999', 'USD', '27.23', '100.00', 'Sale', r['period'], 'Spreadsheet', 'open')])
        x = new_lines.listing(self.home); self.assertEqual((x['rows'][0][1:5], x['live'], x['rows'][0][7]), (['M164', r['period'], 2, '100.00'], [True], 'In the pool'))
        new_lines.undo(self.home, r['set'], 'wrong', ANA); self.assertEqual((len(self.rows()), new_lines.listing(self.home)['rows'][0][7]), (1, 'Taken back'))
        with self.assertRaisesRegex(ValueError, 'taken back already'): new_lines.undo(self.home, r['set'], 'x', ANA)
        with closing(offsets.connect(self.home)) as c: self.assertEqual(c.execute('SELECT count(*) FROM order_code').fetchone()[0], 0)

    def test_what_is_refused(self):
        for rows, why in (((('A', '10'), ('B', '-9.99')), 'total 0.01'), ((('A', '10'),), '2 to 2,000'), ((('', '10'), ('B', '-10')), 'Line 1: enter a document'), ((('A', '0'), ('B', '0')), 'cannot be zero'), ((('A', '1.001'), ('B', '-1')), 'at most 2 decimals'),
                          ((('A', '10', '', 'US'), ('B', '-10')), 'three letters'), ((('A', '10', '', 'USD', '-3'), ('B', '-10')), 'different signs'), ((('A', '10', '', 'AED', '3'), ('B', '-10')), 'one amount'), ((('A', '10', 'x'), ('B', '-10')), 'Sale, Refund'), ((('A', '', ''), ('B', '-10')), 'Line 1')):
            with self.assertRaisesRegex(ValueError, why): self.add(*rows)
        with self.assertRaisesRegex(ValueError, 'released up to'): self.add(('A', '1'), ('B', '-1'), period='2031-01')
        with self.assertRaisesRegex(ValueError, 'listed sources'): self.add(('A', '1'), ('B', '-1'), branch='Exchange Impact')
        with self.assertRaisesRegex(ValueError, 'outside'): new_lines.add(self.home, dict(sub='M164', reason='x', rows='[]'), ANA, {'M205'})
        self.assertEqual(self.rows(), [])

    def test_not_taken_back_while_used(self):
        r = self.add(('A', '10.00'), ('B', '-10.00')); done = split.split(self.home, r['lines'][0], [dict(aed='4'), dict(aed='6')], 'x', ANA)
        with self.assertRaisesRegex(ValueError, 'offset or split'): new_lines.undo(self.home, r['set'], 'x', ANA)
        self.assertEqual(new_lines.listing(self.home, 'M164')['live'], [False]); split.undo(self.home, done['parts'][0], 'x', ANA); self.assertEqual(new_lines.undo(self.home, r['set'], 'x', ANA)['count'], 2)


class Screen(App):
    def test_through_the_app(self):
        self.scope('M164'); r = self.op('new-lines-add', sub='M164', reason='x', rows=json.dumps([dict(doc='A', aed='5'), dict(doc='B', aed='-5')])); self.assertEqual(self.op('new-lines')['ids'], [r['set']]); self.assertEqual(self.op('new-lines-undo', set=r['set'], reason='y')['count'], 2)


if __name__ == '__main__':
    unittest.main()
