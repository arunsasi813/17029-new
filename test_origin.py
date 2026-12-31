"""Where an Exchange Impact line comes from: the reconciliations, the released month, the reopened case, and what it was cleared in."""
import unittest
from contextlib import closing
from decimal import Decimal

from openpyxl import load_workbook

import closed
import of_gap
import offsets
import operations as op
import origin
import reopen
from testkit import App, Home


class Origin(Home):
    def setUp(self):
        super().setUp(); self.scope('M164')

    def impact(self, doc='2858000001', aed=('10.00', '-9.40')):
        """Two lines matched by hand with a difference, posted: (reconciliation, Line ID of the Exchange Impact line, their Line IDs)."""
        ids = [self.item(doc, x) for x in aed]; done = op.check(self.home, 'M164', ids, token=op.check(self.home, 'M164', ids, tol='1')['proof'], reason='Rate', tol='1')
        return done['code'], op.post_impacts(self.home, 'M164', None, 'Post it')['line'], ids

    def lines(self, x, part='lines'): return {r[1] for r in x[part]['rows']}

    def test_of_manual_reconciliations(self):
        a = [self.item('1', '5.00'), self.item('2', '-4.80')]; op.check(self.home, 'M164', a, token=op.check(self.home, 'M164', a, tol='1')['proof'], reason='Other', tol='1')
        code, uid, ids = self.impact(); x = origin.read(self.home, uid.lower()); self.assertEqual((x['impact'], x['kind'], x['aed'], x['state'], x['groups']['total'], x['total'], self.lines(x)), (True, 'offset', '0.80', 'open', 2, '0.80', {*a, *ids}))
        self.assertEqual({g[3] for g in x['groups']['rows']}, {'2858000001', '2 documents'}); self.assertIn('2 manual reconciliations', x['words']); self.assertIn(f'{code}/G001', [g[0] for g in x['groups']['rows']]); self.assertNotIn('cleared', x)
        with self.assertRaisesRegex(ValueError, 'not found'): origin.read(self.home, 'L99')

    def test_of_a_run_only_the_groups_with_a_difference(self):
        for doc, some in (('1', ('5', '-5')), ('2', ('5', '-4.99')), ('3', ('7', '-7.01')), ('4', ('9', '-8.99'))):
            for v in some: self.item(doc, v)
        with closing(offsets.connect(self.home)) as c, c:
            c.execute('BEGIN IMMEDIATE'); code = offsets.next_code(c)
            for doc in '1234':
                rows = c.execute("SELECT * FROM item WHERE doc=? AND state='open'", (doc,)).fetchall(); net = sum(Decimal(r['aed']) for r in rows); offsets.move(c, 'M164', doc, rows, net, 1, 'exchange', 'Run', True, '2026-08', code)
            offsets.post_batch(c, code, 'M164', '2026-08', 'exchange', Decimal('0.01')); uid = c.execute("SELECT line_uid FROM item WHERE branch='Exchange Impact'").fetchone()[0]
        for least in (None, 1):  # in the database, then in the files
            if least:
                with closing(offsets.connect(self.home)) as c, c: closed.sweep(c, self.home, least)
            x = origin.read(self.home, uid); self.assertEqual((sorted(g[3] for g in x['groups']['rows']), x['total'], x['lines']['total']), (['2', '3', '4'], '0.01', 6))

    def test_a_reopened_case_and_its_reversal(self):
        code, uid, ids = self.impact(); proof = reopen.reopen(self.home, [code], 'me')['proof']; reopen.reopen(self.home, [code], 'me', proof=proof, reason='Wrong one')
        with closing(offsets.connect(self.home)) as c: back = c.execute("SELECT line_uid FROM item WHERE filename LIKE 'Reversal%'").fetchone()[0]
        for line, kind in ((uid, 'offset'), (back, 'reopened')):
            x = origin.read(self.home, line); self.assertEqual((x['kind'], x['groups']['total'], self.lines(x)), (kind, 1, set(ids))); self.assertTrue(x['groups']['rows'][0][-1])
        self.assertIn('Wrong one', origin.read(self.home, back)['words'])
        both = [uid, back]; done = op.check(self.home, 'M164', both, token=op.check(self.home, 'M164', both)['proof'], reason='Net to zero'); x = origin.read(self.home, uid)  # and once they are cleared against each other
        self.assertEqual((x['state'], x['kind'], x['groups']['total'], x['cleared']['code'], self.lines(x['cleared'])), ('offset', 'offset', 1, done['code'] + '/G001', set(both)))

    def test_of_a_released_month_and_of_the_difference_with_of(self):
        with closing(offsets.connect(self.home)) as c, c:
            for run, period, mode in (('r1abcdefghij', '2026-07', 'exchange'), ('r2abcdefghij', '2026-08', 'none')):
                c.execute('INSERT INTO variance_release(sub,period,run,mode,residual,reason,actor) VALUES(?,?,?,?,?,?,?)', ('M164', period, run, mode, '0.30', 'Rounding', 'me')); c.execute('INSERT INTO release(sub,period,run,net,closing) VALUES(?,?,?,?,?)', ('M164', period, run, '5', '500.00'))
        uid = self.item('', '0.30', branch='Exchange Impact'); gap = self.item('', '0.30', branch='Exchange Impact')
        with closing(offsets.connect(self.home)) as c, c:
            c.execute("UPDATE item SET filename='Monthly variance r1abcdefghij' WHERE line_uid=?", (uid,)); c.execute("UPDATE item SET filename='Difference with OF' WHERE line_uid=?", (gap,))
            c.execute('INSERT INTO gap_post(sub,kind,period,amount,line_uid,detail,actor,reason) VALUES(?,?,?,?,?,?,?,?)', ('M164', 'monthly', '2026-08', '0.30', gap, of_gap._pack(['2026-08']), 'me', 'Agreed'))
        x = origin.read(self.home, uid); self.assertEqual((x['kind'], [r[0] for r in x['months']['rows']], x['months']['rows'][0][4:]), ('release', ['2026-07'], ['0.30', '500.00', 'Rounding']))
        x = origin.read(self.home, gap); self.assertEqual((x['kind'], [r[0] for r in x['months']['rows']]), ('gap', ['2026-08'])); self.assertIn('Agreed', x['words'])

    def test_a_line_with_a_document_and_one_without(self):
        x = origin.read(self.home, self.item('2858000009', '1')); self.assertEqual((x['doc'], x['impact'], x['words']), ('2858000009', False, '')); x = origin.read(self.home, self.item('', '1', inv='F9')); self.assertEqual((x['doc'], x['inv'], x['groups']['total']), ('', 'F9', 0))


class Screen(App):
    def test_through_the_app(self):
        self.scope('M164'); ids = [self.item('1', '10.00'), self.item('1', '-9.40')]; op.check(self.home, 'M164', ids, token=op.check(self.home, 'M164', ids, tol='1')['proof'], reason='Rate', tol='1'); uid = op.post_impacts(self.home, 'M164', None, 'Post it')['line']
        self.assertEqual(self.op('line-origin', uid=uid)['groups']['total'], 1); self.picks(self.home / 'l.xlsx'); self.assertEqual(self.op('line-origin-export', uid=uid), 'l.xlsx'); w = load_workbook(self.home / 'l.xlsx'); self.assertEqual((w.sheetnames, w['Their lines'].max_row), (['Report', 'Reconciliations behind it', 'Their lines'], 3))


if __name__ == '__main__':
    unittest.main()
