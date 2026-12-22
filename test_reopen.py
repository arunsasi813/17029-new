"""Reopening offset cases: one, several, or a whole reconciliation."""
from decimal import Decimal

import offsets
import reopen
from testkit import Home, MONTH


class Reopen(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        for n, sub in ((1, 'M164'), (2, 'M164'), (3, 'M164'), (4, 'M692')):
            self.item(f'000000000{n}', '100', sub); self.item(f'000000000{n}', '-99.99', sub, branch='CCD')
        self.code = offsets.generate(self.home, 'M164', '0.01', 'exchange')['code']
        self.other = offsets.generate(self.home, 'M692', '0.01', 'exchange')['code']

    def go(self, keys, allowed=None, reason='Wrong match'):
        r = reopen.reopen(self.home, keys, 'me', allowed)
        return r, reopen.reopen(self.home, keys, 'me', allowed, r['proof'], reason)

    def open_docs(self):
        return [x[0] for x in self.sql("SELECT doc FROM item WHERE state='open' AND doc<>'' GROUP BY doc ORDER BY doc")]

    def test_several_cases_at_once(self):
        self.assertEqual(self.open_docs(), [])
        seen, done = self.go(f'{self.code}/G001, {self.code}/G003;{self.other}/G001')
        self.assertEqual((seen['groups'], seen['lines'], seen['subs'], Decimal(seen['impact'])), (3, 6, ['M164', 'M692'], Decimal('-0.03')))
        self.assertEqual(done['groups'], 3)
        self.assertEqual(self.open_docs(), ['0000000001', '0000000003', '0000000004'])
        # The Exchange Impact of the reopened cases is reversed: what is open is their difference and the impact still posted.
        left = lambda sub: sum(Decimal(x[0]) for x in self.sql("SELECT aed FROM item WHERE sub=? AND state='open' AND branch='Exchange Impact'", sub))
        self.assertEqual((left('M164'), left('M692')), (Decimal('0.01'), 0))
        again = offsets.generate(self.home, 'M164', '0.01', 'exchange')
        self.assertEqual(again['auto'], 2)

    def test_a_whole_reconciliation_and_what_is_left_of_it(self):
        listed = lambda: {r[0]: r[-1] for r in offsets.listing(self.home, 'offsets', '', 0, 10)['rows']}
        self.assertEqual(listed(), {self.code: '', self.other: ''})
        self.go(f'{self.code}/G002')
        self.assertEqual(listed()[self.code], '1 of 3 groups')
        seen, _ = self.go(self.code)
        self.assertEqual((seen['groups'], listed()), (2, {self.code: 'Reopened', self.other: ''}))
        with self.assertRaisesRegex(ValueError, 'already reopened'):
            reopen.reopen(self.home, self.code, 'me')

    def test_checks(self):
        for keys, text in (('', 'Select the offset cases'), ('??', 'enter the reconciliation'), ('999999/G001', 'not found'), (f'{self.code}/G001,{self.code}', 'listed twice')):
            with self.assertRaisesRegex(ValueError, text):
                reopen.reopen(self.home, keys, 'me')
        with self.assertRaisesRegex(ValueError, 'outside'):
            reopen.reopen(self.home, f'{self.other}/G001', 'me', {'M164'})
        r = reopen.reopen(self.home, f'{self.code}/G001', 'me')
        with self.assertRaisesRegex(ValueError, 'reason'):
            reopen.reopen(self.home, f'{self.code}/G001', 'me', None, r['proof'], '')
        self.go(f'{self.code}/G001')
        with self.assertRaisesRegex(ValueError, 'already reopened'):
            reopen.reopen(self.home, f'{self.code}/G001', 'me', None, r['proof'], 'late')
        self.assertEqual(reopen.subs(self.home, f'{self.code}/G002,{self.other}/G001'), ['M164', 'M692'])
