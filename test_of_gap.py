"""The difference between OF and the pool: its parts, the Exchange Impact line that closes it, and taking it back."""
import unittest

import close_tools
import of_gap
import offsets
import operations
import pool
import reopen
import reports
from testkit import App, Home


class Gap(Home):
    def setUp(self):
        super().setUp()
        self.scope('M692', 'M164')
        self.item('1', '100.05', 'M692'); self.item('1', '-100', 'M692', branch='SLP')
        self.item('2', '20', 'M692'); self.item('2', '-19.97', 'M692')
        a, b = self.item('7', '5', 'M692'), self.item('8', '-4.99', 'M692')
        self.item('9', '40', 'M692')
        self.save("INSERT INTO variance_release(sub,period,run,mode,residual,reason,actor) VALUES('M692','2026-08','r','no-line','0.09','Rate','x'),('M692','2026-09','r','no-line','-0.02','Rate','x')")
        self.save("UPDATE scope SET balance='40.36' WHERE sub='M692'")  # 40.09 open, 0.07 of the months, 0.20 unexplained
        offsets.generate(self.home, 'M692', '0.05', 'no-line')
        seen = operations.check(self.home, 'M692', [a, b], tol='0.05')
        operations.check(self.home, 'M692', [a, b], token=seen['proof'], reason='Same case', tol='0.05')

    def gap(self):
        x = of_gap.read(self.home, 'M692')
        return dict(zip(x['keys'], (r[2] for r in x['rows'])))

    def test_parts_then_a_line_for_each(self):
        self.assertEqual(self.gap(), {'monthly': '0.07', 'offset': '0.08', 'waiting': '0.01', 'unexplained': '0.20'})
        x = of_gap.read(self.home, 'm692')
        self.assertEqual((x['gap'], x['rows'][0]), ('0.36', ['Accepted without a line when a month was released', 2, '0.07', 'Aug 2026 0.09, Sep 2026 -0.02']))
        self.assertEqual(of_gap.listing(self.home)['rows'], [['M692', 'Sep 2026', '40.36', '40.00', '0.36', '0.20']])
        self.assertEqual(of_gap.listing(self.home, {'M164'})['rows'], [])
        with self.assertRaisesRegex(ValueError, 'changed since'):
            of_gap.post(self.home, 'M692', ['monthly'], 'Close', 'me', proof='x')
        done = of_gap.post(self.home, 'M692', list(of_gap.KINDS), 'Month end', 'me', proof=x['proof'])
        self.assertEqual((done['total'], done['lines'], [r[:2] for r in done['rows']]), ('0.36', 4, [['monthly', '0.07'], ['offset', '0.08'], ['waiting', '0.01'], ['unexplained', '0.20']]))
        self.assertEqual((self.gap(), of_gap.listing(self.home)['rows']), ({}, []))
        self.assertEqual(reports.summary(self.home, 'M692')['summary'][0][6:], ['0.00'] * 4)
        self.assertEqual(self.sql("SELECT aed,comment,state FROM item WHERE branch='Exchange Impact' AND filename='Difference with OF' ORDER BY id"),
                         [('0.07', 'Monthly differences with OF: Aug 2026 0.09, Sep 2026 -0.02', 'open'), ('0.08', 'Differences of reconciliations: 2 documents offset without a line', 'open'), ('0.20', 'Difference between OF and the pool', 'open')])

    def test_reopening_a_covered_case_takes_its_share_back(self):
        of_gap.post(self.home, 'M692', ['offset'], 'Month end', 'me', proof=of_gap.read(self.home, 'M692')['proof'])
        code = self.sql("SELECT code FROM offset_group_number n JOIN offset_group g ON g.id=n.child WHERE g.doc='1'")[0][0]
        self.assertEqual(self.sql('SELECT impact,unrepresented FROM offset_batch WHERE id=?', code), [('0.08', '0')])
        proof = reopen.reopen(self.home, code + '/G001', 'me')
        self.assertEqual(proof['impact'], '-0.05')
        reopen.reopen(self.home, code + '/G001', 'me', proof=proof['proof'], reason='Look again')
        self.assertEqual(self.gap(), {'monthly': '0.07', 'waiting': '0.01', 'unexplained': '0.20'})
        with self.assertRaisesRegex(ValueError, 'reopened since'):
            of_gap.take_back(self.home, 1, 'Wrong', 'me')

    def test_taking_a_line_back(self):
        before = self.gap()
        of_gap.post(self.home, 'M692', ['monthly', 'offset', 'unexplained'], 'Month end', 'me', proof=of_gap.read(self.home, 'M692')['proof'])
        for i in (1, 2, 3):
            of_gap.take_back(self.home, i, 'Found the reason', 'me')
        self.assertEqual(self.gap(), before)
        self.assertEqual(of_gap.read(self.home, 'M692')['posted'][0][-1], 'Taken back: Found the reason')
        with self.assertRaisesRegex(ValueError, 'taken back already'):
            of_gap.take_back(self.home, 1, 'Again', 'me')

    def test_large_unexplained_part_needs_an_administrator(self):
        self.save("UPDATE scope SET balance='90' WHERE sub='M692'")
        proof = of_gap.read(self.home, 'M692')['proof']
        with self.assertRaisesRegex(ValueError, 'more than AED 10.00. An administrator'):
            of_gap.post(self.home, 'M692', ['unexplained'], 'Close', 'me', proof=proof)
        self.assertEqual(of_gap.post(self.home, 'M692', ['unexplained'], 'Close', 'me', admin=True, proof=proof)['total'], '49.84')


class Month(Home):
    """A month whose draft differs from OF by more than AED 10.00."""
    def test_released_with_a_line_within_the_limit_of_the_administrator(self):
        self.scope('M164', last='2026-08')
        self.table('OF', '2026-09', [self.of('RAPID', '125.40', feeder='0101012627')]); self.table('SLP', '2026-09', [self.slp('010101', '100')]); self.exchange()
        run = self.generate(); row = run['summary'][0]
        self.assertEqual((row[2], row[7], row[8]), ('BLOCKED', '-25.40', 1))
        self.assertEqual(close_tools.release_options(self.home, run['summary'], None), [])
        with self.assertRaisesRegex(ValueError, 'up to AED 10.00'):
            pool.release(self.home, run['run'], 'M164', '2026-09', '125.40', 'exchange', 'Rate')
        with self.assertRaisesRegex(ValueError, 'from 0.00'):
            of_gap.save_limit(self.home, '-1', 'x', 'boss')
        self.assertEqual(of_gap.save_limit(self.home, '50', 'Rate differences of the year end', 'boss')['maximum'], '50.00')
        self.assertEqual(close_tools.release_options(self.home, run['summary'], None), [['M164', '2026-09', 'VARIANCE REVIEW']])
        self.assertIn('Exchange line +25.40 AED added', pool.release(self.home, run['run'], 'M164', '2026-09', '125.40', 'exchange', 'Rate'))
        self.assertEqual(of_gap.listing(self.home)['rows'], [])


class Screen(App):
    def test_through_the_app(self):
        self.scope('M692'); self.save("UPDATE scope SET balance='3.10' WHERE sub='M692'")
        x = self.op('gap-read', sub='M692'); self.assertEqual(x['keys'], ['unexplained'])
        self.assertEqual(self.op('gap-list')['rows'][0][0], 'M692')
        self.refused('Choose what', 'gap-post', sub='M692', kinds='', reason='Close', proof=x['proof'])
        self.assertEqual(self.op('gap-post', sub='M692', kinds='unexplained', reason='Close', proof=x['proof'])['lines'], 1)
        self.assertEqual(self.op('gap-back', id=1, reason='Not yet')['amount'], '3.10')
        self.assertEqual(self.op('gap-limit')['maximum'], '10.00'); self.assertEqual(self.op('gap-limit-save', maximum='20', reason='Year end')['maximum'], '20.00')


if __name__ == '__main__':
    unittest.main()
