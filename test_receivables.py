"""Receivables that wait for their documents, split on the screen: whole, in part, with the rest broken up later, and with duplicates."""
import json
from contextlib import closing
from decimal import Decimal

import operations
import pool
import receivables
import split
from testkit import App, Home


class Invoices(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164')

    def pending(self, aed='100.00', fc=None, ccy='AED', inv='INV1', doc='', state='pending', sub='M164', period='2026-09'):
        with closing(pool.db(self.home)) as c, c:
            i = pool.insert(c, sub, period, 'Receivables', doc, '9', inv, ccy, fc or aed, aed, 'of.tsv', 7, state, 'Awaiting breakup')
            return c.execute('SELECT line_uid FROM item WHERE id=?', (i,)).fetchone()[0]

    def rows(self, state=''):
        with closing(pool.db(self.home)) as c:
            return [tuple(r) for r in c.execute("SELECT doc,fc,aed,state FROM item WHERE state<>'superseded' AND ? IN ('',state) ORDER BY id", (state,))]

    def go(self, uid, *parts, accept='', reason='breakup by hand'):
        return receivables.split_off(self.home, uid, [dict(zip(('doc', 'aed', 'fc', 'comment'), p)) for p in parts], reason, accept, 'ana')

    def test_whole_and_in_part(self):
        uid = self.pending()
        r = self.go(uid, ('2858000001', '30'), ('176-2858000002', '25.50'))
        self.assertEqual((r['count'], r['left']), (2, '44.50'))
        self.assertEqual(self.rows(), [('2858000001', '30.00', '30.00', 'open'), ('176-2858000002', '25.50', '25.50', 'open'), ('', '44.50', '44.50', 'pending')])
        shown = pool.list_rows(self.home, 'M164')
        self.assertEqual((shown['uids'], shown['rows'][0][8]), ([r['rest']], split.REST))
        self.assertEqual({k: receivables.read(self.home, r['rest'])[k] for k in ('done', 'whole', 'aed')}, dict(done=2, whole='100.00', aed='44.50'))
        # The rest again in part, and then what is left goes to one document.
        r2 = self.go(r['rest'], ('2858000003', '-5.50'))
        self.assertEqual(r2['left'], '50.00')
        r3 = self.go(r2['rest'], ('2858000004', '50'))
        self.assertEqual((r3['count'], r3['left'], r3['rest']), (1, '', ''))
        self.assertEqual((self.rows('pending'), sum(float(x[2]) for x in self.rows())), ([], 100.0))
        # Taken back step by step, the last one first.
        with self.assertRaisesRegex(ValueError, 'undo their own split first'):
            split.undo(self.home, r['rest'], 'x', 'ana')
        for x in (r3, r2, r):
            with closing(pool.db(self.home)) as c:
                part = c.execute('SELECT line_uid FROM item WHERE parent=(SELECT id FROM item WHERE line_uid=?) LIMIT 1', (x['line_uid'],)).fetchone()[0]
            split.undo(self.home, part, 'wrong', 'ana')
        self.assertEqual(self.rows(), [('', '100.00', '100.00', 'pending')])

    def test_foreign_amounts(self):
        uid = self.pending('367.25', '100.00', 'USD')
        r = self.go(uid, ('2858000001', '73.45'), ('2858000002', '100'))  # shared as the AED
        self.assertEqual(self.rows(), [('2858000001', '20.00', '73.45', 'open'), ('2858000002', '27.23', '100.00', 'open'), ('', '52.77', '193.80', 'pending')])
        self.go(r['rest'], ('2858000003', '93.80', '25.77'))
        self.assertEqual(self.rows('pending'), [('', '27.00', '100.00', 'pending')])

    def test_the_aed_follows_the_entered_value(self):
        uid = self.pending('367.25', '100.00', 'USD'); r = self.go(uid, ('2858000001', '', '20'), ('2858000002', '', '30.01'), ('2858000003', '5.00', '1.36'))
        self.assertEqual((self.rows(), r['left']), ([('2858000001', '20.00', '73.45', 'open'), ('2858000002', '30.01', '110.21', 'open'), ('2858000003', '1.36', '5.00', 'open'), ('', '48.63', '178.59', 'pending')], '178.59'))
        self.go(r['rest'], ('2858000004', '', '16.21'), ('2858000005', '', '32.42')); self.assertEqual([x[1:] for x in self.rows()[3:]], [('16.21', '59.53', 'open'), ('32.42', '119.06', 'open')])
        # The largest takes what rounding leaves, so a complete invoice is complete in AED as well.
        other = self.pending('100.00', '3.00', 'KWD'); self.go(other, *((f'285800001{n}', '', '1') for n in range(3))); self.assertEqual([x[2] for x in self.rows()[5:]], ['33.34', '33.33', '33.33'])
        third = self.pending('0.50', '100.00', 'IRR')
        for part, why in ((('2858000021', '', '0.50'), 'less than 0.01 AED'), (('2858000021', '', ''), 'or the entered value in IRR')):
            with self.assertRaisesRegex(ValueError, why):
                self.go(third, part)

    def test_at_random_the_rate_is_that_of_the_line(self):
        import random
        rnd, D = random.Random(5), Decimal
        for _ in range(60):
            n, sign = rnd.randint(1, 9), rnd.choice((1, -1)); fcs = [D(rnd.randint(100, 99999)) / 100 * sign for _ in range(n)]; rate = D(rnd.randint(5, 900)) / 100; whole = sum(fcs); aed = split.e.round2(whole * rate) + D(rnd.randint(-3, 3)) / 100
            got = split.check(dict(aed=str(aed), fc=str(whole), ccy='USD', state='pending', branch='Receivables', doc='', inv='A1', tag=''), [dict(doc=str(2858000000 + k), fc=str(v)) for k, v in enumerate(fcs)], rest=True)
            self.assertEqual((len(got), sum(p[3] for p in got), sum(p[2] for p in got)), (n, aed, whole)); off = [abs(p[3] - p[2] * aed / whole) for p in got]; self.assertLessEqual(sorted(off)[:-1], [D('0.0051')] * (n - 1))

    def test_what_is_refused(self):
        uid = self.pending('367.25', '100.00', 'USD')
        for parts, said in (([], '1 to 2,000 parts'), ([('', '5')], 'enter the document'), ([('1', '')], 'enter the AED'), ([('1', '0')], 'cannot be zero'),
                            ([('1', '100', '30'), ('2', '100')], 'every part, or of none'), ([('1', '367.25', '99')], 'must total 100.00 USD')):
            with self.assertRaisesRegex(ValueError, said):
                self.go(uid, *parts)
        with self.assertRaisesRegex(ValueError, 'reason'):
            self.go(uid, ('1', '5'), reason=' ')
        with self.assertRaisesRegex(ValueError, 'does not wait'):
            self.go(self.pending(doc='2858000009', state='open'), ('1', '5'))
        self.assertEqual(self.rows('pending'), [('', '100.00', '367.25', 'pending')])

    def test_duplicates_need_a_reason(self):
        self.pending('40.00', doc='2858000001', state='open', inv='INV0', period='2026-08')
        self.pending('-40.00', doc='2858000002', state='open', inv='INV0')  # a refund: not the same thing twice
        done = self.pending('12.00', doc='2858000003', state='open', inv='INV1')
        back = self.pending('-12.00', doc='2858000003', state='open', inv='CN1')
        p = operations.check(self.home, 'M164', [done, back])
        operations.check(self.home, 'M164', [done, back], token=p['proof'], reason='both')
        uid, before = self.pending(), self.rows()
        parts = (('176-2858000001', '10'), ('2858000002', '20'), ('2858000003', '12'), ('2858000004', '5'), ('2858000004', '6', '', 'second coupon'))
        r = self.go(uid, *parts)
        self.assertEqual([x[:6] for x in r['duplicates']], [['2858000004', 'Typed on parts 4, 5', '', '', 'INV1', '6.00'], ['2858000001', 'Open', 'M164', '2026-08', 'INV0', '40.00'],
                                                            ['2858000003', 'Reconciled, same invoice', 'M164', '2026-09', 'INV1', '12.00']])
        self.assertEqual(self.rows(), before)
        r = self.go(uid, *parts, accept='two coupons were billed')
        self.assertEqual((r['count'], r['left']), (5, '47.00'))
        with closing(pool.db(self.home)) as c:
            said = {(d, a): t for d, a, t in c.execute("SELECT doc,aed,comment FROM item WHERE parent IS NOT NULL")}
            self.assertEqual(said, {('176-2858000001', '10.00'): 'Duplicate accepted: two coupons were billed', ('2858000002', '20.00'): '', ('2858000003', '12.00'): 'Duplicate accepted: two coupons were billed',
                                    ('2858000004', '5.00'): 'Duplicate accepted: two coupons were billed', ('2858000004', '6.00'): 'second coupon | Duplicate accepted: two coupons were billed', ('', '47.00'): ''})
            self.assertIn('Duplicates accepted (2858000001, 2858000003, 2858000004): two coupons were billed', c.execute('SELECT reason FROM item_split').fetchone()[0])

    def ccd(self, *rows):
        self.table('CCD', '2026-09', [self.ccd_line(doc, amount) for doc, amount in rows])

    def test_the_rest_from_the_ccd_file_or_a_workbook(self):
        self.ccd(('2858000001', '30.00'), ('2858000002', '25.50'), ('2858000003', '44.50'))
        uid = self.pending('-367.25', '-100.00', 'USD', self.invoice_of_the_file())
        s = receivables.suggest(self.home, uid)
        tickets = [('2858000001', '-30.00', '-110.18'), ('2858000002', '-25.50', '-93.65'), ('2858000003', '-44.50', '-163.42')]  # the largest takes the rounding
        self.assertEqual((sorted(tuple(p[:3]) for p in s['parts']), s['complete']), (tickets, True))
        r = self.go(uid, ('2858000001', '-110.18'))
        s = receivables.suggest(self.home, r['rest'])
        self.assertEqual((sorted(p[0] for p in s['parts']), s['complete']), (['2858000002', '2858000003'], True))
        done = split.from_ccd(self.home, 'M164', 'ana')
        self.assertEqual((done['done'], done['tickets'], done['left']), (1, 2, []))
        self.assertEqual(sorted(self.rows()), [(*t, 'open') for t in tickets])

    def invoice_of_the_file(self):
        import linefiles
        import engine as e
        with closing(e.db(self.home)) as c, linefiles.Lines(self.home, inputs=c) as lines:
            return lines.execute(f"SELECT invoice FROM {lines.source('ccd')} LIMIT 1").fetchone()[0]

    def test_a_document_that_is_not_in_the_file_leaves_the_rest(self):
        self.ccd(('2858000001', '30.00'), ('2858000002', '70.00'))
        r = self.go(self.pending('-367.25', '-100.00', 'USD', self.invoice_of_the_file()), ('2858000009', '-110.18'))
        done = split.from_ccd(self.home, 'M164', 'ana')
        self.assertEqual((done['done'], done['left'][0][0]), (0, r['rest']))
        self.assertIn('not those of the CCD file', done['left'][0][-1])

    def test_a_workbook_for_the_rest(self):
        from openpyxl import Workbook
        self.go(self.pending(), ('2858000001', '30'))
        w = Workbook(); w.active.title = 'Sheet1'; w.active.append([*pool.FIELDS, pool.AED])
        for doc, amount in (('2858000001', 30), ('2858000002', 45), ('2858000003', 25)):
            w.active.append(['INV1', 'AED', doc, amount, amount])
        path = self.home / 'b.xlsx'; w.save(path)
        done = pool.clear(self.home, path, 'M164')
        self.assertEqual({k: done[k] for k in ('split', 'document_rows', 'pending')}, dict(split=1, document_rows=2, pending=0))
        self.assertEqual(sorted(self.rows()), [('2858000001', '30.00', '30.00', 'open'), ('2858000002', '45.00', '45.00', 'open'), ('2858000003', '25.00', '25.00', 'open')])


class Screen(App):
    def test_through_the_app(self):
        self.scope('M164')
        with closing(pool.db(self.home)) as c, c:
            pool.insert(c, 'M164', '2026-09', 'Receivables', '', '9', 'INV1', 'AED', '100.00', '100.00', 'of.tsv', 7, 'pending', 'Awaiting breakup')
        uid = self.op('ar-pending', sub='M164', size='25')['uids'][0]
        self.assertEqual(self.op('ar-read', uid=uid)['aed'], '100.00')
        twice = json.dumps([dict(doc='1', aed='5'), dict(doc='1', aed='6')])
        self.assertEqual(self.op('ar-split', uid=uid, parts=twice, reason='x')['count'], 1)
        r = self.op('ar-split', uid=uid, parts=twice, reason='x', accept='so billed')
        self.assertEqual((r['count'], r['left']), (2, '89.00'))
        self.assertEqual(self.op('line-join', uid=r['rest'], reason='no')['parts'], 3)
        self.assertEqual(self.op('ar-pending', sub='M164', size='25')['uids'], [uid])


if __name__ == '__main__':
    import unittest
    unittest.main()
