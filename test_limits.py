"""Limits that grow with the number of lines, and a single case above the limit that an administrator allows."""
import json
import unittest
from contextlib import closing
from decimal import Decimal as D

import close_tools
import limits
import offsets
import operations
import pool
import suggest
from testkit import App, Home

ANA, BOSS = 'ana', 'boss'


class Steps(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164')

    def steps(self, kind='manual', *rows):
        return limits.save(self.home, kind, [list(map(str, r)) for r in rows], 'agreed', BOSS)

    def lines(self, n, gap, first=0):
        """n lines that net to gap."""
        out = [self.item(f'28590{first + i:05}', '10.00', period='2026-08') for i in range(n - 1)]
        return [*out, self.item(f'28590{first + n:05}', str(D(gap) - 10 * (n - 1)), period='2026-08')]

    def test_the_limit_by_the_number_of_lines(self):
        self.steps('manual', (50, '5.00'), (10, '2.50'), ('', ''))
        with closing(offsets.connect(self.home)) as c:
            self.assertEqual([str(limits.most(c, 'manual', n)) for n in (2, 9, 10, 49, 50, 900)], ['1.00', '1.00', '2.50', '2.50', '5.00', '5.00']); self.assertEqual((str(limits.highest(c, 'manual')), str(limits.most(c, 'release', 900))), ('5.00', '10.00'))
        for rows, why in ((((10, '0.50'),), 'more than the one before'), (((10, '2'), (10, '3')), 'same number'), ((('x', '2'),), 'number of lines'), (((10, '2'), (20, '1.5')), 'more than the one before')):
            with self.assertRaisesRegex(ValueError, why): self.steps('manual', *rows)
        self.assertEqual(limits.read(self.home)['manual']['history'][0][0], 'from 10 lines AED 2.50, from 50 lines AED 5.00')

    def test_manual_reco_uses_them(self):
        self.steps('manual', (4, '3.00')); few, many = self.lines(3, '2.00'), self.lines(4, '2.00', 100)
        r = operations.check(self.home, 'M164', few, tol='1'); self.assertEqual((r['over'], r['net'], r['maximum'], r['count']), (True, '2.00', '1.00', 3))
        with self.assertRaisesRegex(ValueError, 'at most AED 3.00'): operations.check(self.home, 'M164', many, tol='3.01')
        with self.assertRaisesRegex(ValueError, 'at most AED 0.01'): operations.check(self.home, 'M164', many)
        r = operations.check(self.home, 'M164', many, tol='2'); done = operations.check(self.home, 'M164', many, token=r['proof'], reason='x', tol='2'); self.assertEqual((r['maximum'], done['net']), ('3.00', '2.00'))

    def test_suggested_matches_use_them(self):
        self.steps('manual', (3, '3.00'))
        for doc, parts in (('2858000001', ('10.00', '-8.00')), ('2858000002', ('10.00', '-4.00', '-4.00')), ('2858000003', ('5.00', '-4.50'))):
            for v in parts: self.item(doc, v, period='2026-08')
        found = suggest.find(self.home, 'M164', '3', 'doc')
        self.addCleanup(found.close)
        with closing(found.open()) as k: self.assertEqual(sorted((r[0], r[1]) for r in k.execute('SELECT doc,lines FROM grp')), [('2858000002', 3), ('2858000003', 2)])


class Cases(Steps):
    def ask(self, ids, who=ANA, admin=False, reason='bank fee'):
        return limits.ask(self.home, dict(kind='manual', sub='M164', ids=json.dumps(ids), reason=reason), who, admin)

    def test_asked_allowed_and_used_once(self):
        ids = self.lines(3, '7.30'); r = self.ask(ids); self.assertEqual((r['state'], self.ask(ids)['case']), ('waiting', r['case']))
        self.assertTrue(operations.check(self.home, 'M164', ids)['over']); limits.decide(self.home, r['case'], True, 'agreed', BOSS)
        with closing(offsets.connect(self.home)) as c: t = limits.todo(c, ANA, False); self.assertEqual(([x[0] for x in t['approved']], t['decide']), ([r['case']], [])); self.assertEqual(limits.todo(c, BOSS, True)['approved'], [])
        with self.assertRaisesRegex(ValueError, 'does not wait'): limits.decide(self.home, r['case'], False, 'late', BOSS)
        p = operations.check(self.home, 'M164', list(reversed(ids))); self.assertEqual((p['case'], p['limit'], p['net']), (r['case'], '7.30', '7.30'))
        self.assertTrue(operations.check(self.home, 'M164', ids[1:]).get('over')); done = operations.check(self.home, 'M164', list(reversed(ids)), token=p['proof'], reason='allowed')
        x = limits.cases(self.home, ANA, False); self.assertEqual((x['states'], x['rows'][0][-1], x['rows'][0][12]), (['used'], done['code'], 'agreed'))
        offsets.reverse(self.home, done['code'], 'again') if hasattr(offsets, 'reverse') else None

    def test_refused_withdrawn_and_by_an_administrator(self):
        ids = self.lines(3, '-7.30'); r = self.ask(ids); limits.decide(self.home, r['case'], False, 'no', BOSS); self.assertTrue(operations.check(self.home, 'M164', ids)['over'])
        with closing(offsets.connect(self.home)) as c: self.assertEqual(limits.todo(c, ANA, False)['refused'][0][7], 'no')
        with self.assertRaisesRegex(ValueError, 'Only who asked'): limits.withdraw(self.home, r['case'], 'other', False)
        limits.withdraw(self.home, r['case'], ANA, False); again = self.ask(ids, BOSS, True); self.assertEqual((again['state'], operations.check(self.home, 'M164', ids)['case']), ('approved', again['case']))
        with self.assertRaisesRegex(ValueError, 'within the limit'): self.ask(self.lines(3, '0.40', 100))
        with self.assertRaisesRegex(ValueError, 'outside'): limits.ask(self.home, dict(kind='manual', sub='M164', ids='[]', reason='x'), ANA, False, {'M205'})
        third = self.lines(2, '4.00', 200); self.assertEqual(self.ask(third)['state'], 'waiting'); self.assertEqual(self.ask(third, BOSS, True)['state'], 'approved')

    def test_a_changed_line_needs_a_new_case(self):
        ids = self.lines(3, '7.30'); limits.decide(self.home, self.ask(ids)['case'], True, 'ok', BOSS)
        with closing(offsets.connect(self.home)) as c, c: c.execute("UPDATE item SET aed='11.00' WHERE line_uid=?", (ids[0],))
        self.assertTrue(operations.check(self.home, 'M164', ids)['over'])


class Month(Home):
    def test_a_month_with_a_case(self):
        self.scope('M164', last='2026-08'); self.table('OF', '2026-09', [self.of('RAPID', '125.40', feeder='0101012627')]); self.table('SLP', '2026-09', [self.slp('010101', '100')]); self.exchange()
        run = self.generate(); table = lambda: close_tools.release_table(self.home, run['summary'], None, run['run'])[0]; q = dict(kind='release', sub='M164', period='2026-09', run=run['run'], reason='rates')
        go = lambda: pool.release(self.home, run['run'], 'M164', '2026-09', '125.40', 'exchange', 'Rate')
        with closing(offsets.connect(self.home)) as c, c: c.execute("INSERT INTO of_balance(sub,period,aed,actor) VALUES('M164','2026-09','125.40','x')") if [r[1] for r in c.execute('PRAGMA table_info(of_balance)')][:3] == ['sub', 'period', 'aed'] else None
        with self.assertRaisesRegex(ValueError, 'up to AED 10.00'): go()
        n = limits.ask(self.home, q, ANA, False)['case']
        with self.assertRaisesRegex(ValueError, 'up to AED 10.00'): go()
        limits.decide(self.home, n, True, 'ok', BOSS); x = table(); self.assertIn(x['state'], ('variance', 'balance')); self.assertEqual((x['case'][:2], x['limit'], x['lines']), ([n, 'approved'], '10.00', 1))
        self.assertIn('Exchange line +25.40 AED added', go()); self.assertEqual(limits.cases(self.home, ANA, False)['rows'][0][-1], run['run'])

    def test_a_month_with_many_lines(self):
        self.scope('M164', last='2026-08'); self.table('OF', '2026-09', [self.of('RAPID', '125.40', feeder='0101012627')]); self.table('SLP', '2026-09', [self.slp('010101', '40'), self.slp('010101', '60')]); self.exchange(); run = self.generate()
        limits.save(self.home, 'release', [['3', '30']], 'x', BOSS); self.assertEqual(close_tools.release_options(self.home, run['summary'], None), []); limits.save(self.home, 'release', [['2', '30']], 'x', BOSS)
        self.assertEqual(close_tools.release_options(self.home, run['summary'], None), [['M164', '2026-09', 'VARIANCE REVIEW']]); self.assertIn('Exchange line', pool.release(self.home, run['run'], 'M164', '2026-09', '125.40', 'exchange', 'Rate'))


class Screen(App):
    def preview(self, *ids):
        r = self.bridge.call('manual-preview', dict(sub='M164', ids=list(ids), tolerance='')); self.assertTrue(r['ok'], r); return r['value']

    def test_through_the_app(self):
        self.scope('M164'); a, b = self.item('1', '10.00', period='2026-08'), self.item('2', '-3.00', period='2026-08')
        r = self.preview(a, b); self.assertTrue(r['over']); r = self.op('limit-ask', kind='manual', sub='M164', ids=json.dumps([a, b]), reason='x'); self.assertEqual(r['state'], 'approved')
        self.assertEqual(self.preview(a, b)['case'], r['case']); self.assertEqual((self.op('limit-cases')['waiting'], self.op('limit-lines', case=r['case'])['ids']), (0, [a, b]))
        self.assertEqual([x[0] for x in self.op('overview')['todo']['limits']['approved']], [r['case']]); self.assertEqual(self.op('limit-steps-save', kind='release', steps='[["100","20"]]', reason='x')['release']['steps'], [[100, '20.00']]); self.op('limit-withdraw', case=r['case'])


if __name__ == '__main__':
    unittest.main()
