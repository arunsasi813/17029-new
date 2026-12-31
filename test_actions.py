"""The activity log: every kind of record in one list, who made an offset, and what was done with a line."""
import json
import unittest
from contextlib import closing
from unittest.mock import patch

import actions
import erase
import offsets
import operations
import pool
import receivables
import reopen
import sides
import split
import switches
from testkit import App, Home


class Log(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164')
        self.scope('M692')

    def read(self, **q):
        return actions.read(self.home, dict(q, size=200), None, True)

    def what(self, **q):
        return [(r[1], r[2], r[3], r[4]) for r in self.read(**q)['rows']]

    def test_every_source_can_be_read(self):
        """Each SELECT fits the tables as they are, also when nothing is in them."""
        self.assertEqual((self.read()['total'], self.read()['rows']), (0, []))
        for dataset, sources in actions.PLACES:
            c = actions._connect(self.home, dataset)
            if c is None:
                continue
            if dataset == 'pool':
                sides.prepare(c); erase.prepare(c)
            with closing(c):
                for some in sources.values():
                    for sql in some:
                        c.execute(f'WITH x(at,actor,what,sub,ref,opens,detail) AS ({sql}) SELECT * FROM x').fetchall()

    def offset(self):
        ids = [self.item('2858000001', '10.00', period='2026-08'), self.item('2858000002', '-9.50', period='2026-08')]
        with patch('getpass.getuser', return_value='priya'):
            p = operations.check(self.home, 'M164', ids, tol='1'); return ids, operations.check(self.home, 'M164', ids, token=p['proof'], reason='same ticket', tol='1')['code']

    def test_who_made_an_offset_and_who_reopened_it(self):
        ids, code = self.offset(); r = actions.of_case(self.home, code); self.assertEqual((r['by'], len(r['at']), r['back']), ('priya', 16, []))
        self.assertEqual(self.what(area='reco'), [('priya', 'Offset: 1 group(s)', 'M164', code)]); self.assertEqual(self.read(area='reco')['opens'], ['case'])
        found = reopen.reopen(self.home, code, 'DOMAIN\\omar', None); reopen.reopen(self.home, code, 'DOMAIN\\omar', None, found['proof'], 'wrong pair')
        self.assertEqual([x[0] for x in actions.of_case(self.home, code)['back']], ['DOMAIN\\omar']); self.assertEqual(self.what(area='reco', who='omar')[0][:2], ('DOMAIN\\omar', 'Reopened: 1 group(s)'))
        rows = actions.of_line(self.home, ids[0])['rows']; self.assertIn(('DOMAIN\\omar', 'Reopened'), [(x[1], x[2]) for x in rows])

    def test_the_history_of_a_line(self):
        uid = self.item('2858000003', '30.00', period='2026-08'); r = split.split(self.home, uid, [dict(aed='10'), dict(aed='20')], 'two coupons', 'ana')
        rows = actions.of_line(self.home, r['parts'][0])['rows']; self.assertIn(('ana', f'Part of the split line {uid}', 'two coupons'), [tuple(x[1:4]) for x in rows]); self.assertIn(('ana', 'Split into parts', 'two coupons'), [tuple(x[1:4]) for x in actions.of_line(self.home, uid)['rows']])
        ids, code = self.offset(); x = actions.of_line(self.home, ids[1])['rows']; self.assertEqual((x[0][1], x[0][2], x[0][4]), ('priya', 'Offset', code))
        with self.assertRaisesRegex(ValueError, 'not found'): actions.of_line(self.home, 'L000000ZZZ')

    def test_filters_and_pages(self):
        for n in range(5): split.split(self.home, self.item(f'285800001{n}', '30.00', sub='M164' if n % 2 else 'M692'), [dict(aed='10'), dict(aed='20')], f'reason {n}', 'DOMAIN\\Ana' if n < 3 else 'bob')
        switches.save(self.home, 'shared-tags', '0', 'boss')
        self.assertEqual((self.read()['total'], len(self.what(who='ana')), len(self.what(who='x\\BOB')), len(self.what(sub='M692')), len(self.what(text='REASON 4')), len(self.what(area='setup'))), (6, 3, 2, 3, 1, 1))
        self.assertEqual((len(self.what(first='2000-01-01', last='2001-01-01')), len(self.what(first='2000-01-01'))), (0, 6)); r = actions.read(self.home, dict(size=4, page=1), None, True); self.assertEqual((len(r['rows']), r['page'], r['people']), (2, 1, ['bob', 'DOMAIN\\Ana']))
        for q, why in ((dict(area='x'), 'listed kinds'), (dict(first='yesterday'), 'YYYY-MM-DD')):
            with self.assertRaisesRegex(ValueError, why): self.read(**q)

    def test_a_month_and_a_breakup_have_their_name(self):
        with closing(pool.db(self.home)) as c, c: actions.note(c, 'months', 'Month added to the pool: 2026-09', 'priya', 'M164', '2026-09', 'abcdef12', '5 lines'); c.execute("INSERT INTO release(sub,period,run,net,closing) VALUES('M164','2026-09','abcdef1234','1','2')"); c.execute("INSERT INTO release(sub,period,run,net,closing,at) VALUES('M692','2026-08','99','1','2','2026-08-31 10:00:00')")
        self.assertEqual(self.what(area='months'), [('priya', 'Month added to the pool: 2026-09', 'M164', 'abcdef12'), ('', 'Month added to the pool: 2026-08', 'M692', '99')])
        uid = self.item('', '30.00', branch='Receivables', state='pending', inv='I1', period='2026-09'); receivables.split_off(self.home, uid, [dict(doc='X1', aed='30')], 'x', '', 'ana'); self.assertIn(('priya', 'Added with the month 2026-09'), [(x[1], x[2]) for x in actions.of_line(self.home, uid)['rows']])


class Screen(App):
    def test_through_the_app(self):
        self.scope('M164'); uid = self.item('1', '10.00', period='2026-08'); self.op('line-split', uid=uid, parts=json.dumps([dict(aed='4'), dict(aed='6')]), reason='x')
        r = self.op('actions'); self.assertEqual((r['rows'][0][2:5], r['opens'][0]), (['Line split into 2 parts', 'M164', uid], 'line')); self.assertEqual(self.op('action-line', uid=uid)['rows'][0][2], 'Split into parts'); self.assertEqual(self.op('action-case', code='nothing')['by'], '')
        self.picks(self.home / 'log.xlsx'); self.assertEqual(self.op('actions-export', area='lines'), 'log.xlsx')
        from openpyxl import load_workbook
        self.assertEqual([c.value for c in load_workbook(self.home / 'log.xlsx')['Activity'][2]][2:5], ['Line split into 2 parts', 'M164', uid])


if __name__ == '__main__':
    unittest.main()
