"""Splitting an open line, undoing it, and breaking up Pending AR from CCD files."""
from decimal import Decimal

import offsets
import pool
import reopen
import split
from testkit import Home, MONTH


class Split(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')

    def total(self):
        return sum(Decimal(x[0]) for x in self.sql("SELECT aed FROM item WHERE state IN ('open','pending','offset')"))

    def test_parts_must_total_the_line(self):
        uid = self.item('0000000001', '100', ccy='USD', fc='27.23')
        for parts, text in (([dict(aed='60'), dict(aed='30')], 'Still to allot: 10.00'), ([dict(aed='60'), dict(aed='50')], 'Allotted too much: 10.00'), ([dict(aed='100')], '2 to 2,000'),
                            ([dict(aed='100'), dict(aed='0')], 'cannot be zero'), ([dict(aed='60', fc='1'), dict(aed='40')], 'every part, or of none'), ([dict(aed='60', fc='1'), dict(aed='40', fc='2')], 'must total 27.23')):
            with self.assertRaisesRegex(ValueError, text):
                split.split(self.home, uid, parts, 'why', 'me')
        with self.assertRaisesRegex(ValueError, 'reason'):
            split.split(self.home, uid, [dict(aed='60'), dict(aed='40')], '', 'me')
        with self.assertRaisesRegex(ValueError, 'outside'):
            split.split(self.home, uid, [dict(aed='60'), dict(aed='40')], 'why', 'me', {'M692'})
        self.assertEqual(self.sql("SELECT count(*) FROM item"), [(1,)])

    def test_split_reconcile_reopen_and_undo(self):
        uid = self.item('0000000001', '100', ccy='USD', fc='27.23'); self.item('0000000002', '-60', branch='CCD')
        r = split.split(self.home, uid.lower(), [dict(doc='0000000002', aed='60', comment='half'), dict(aed='40')], 'Two tickets on one line', 'me')
        self.assertEqual((r['count'], self.total()), (2, Decimal(40)))
        rows = self.sql("SELECT doc,fc,aed,state,comment,gl_date,line_uid FROM item WHERE parent IS NOT NULL ORDER BY id")
        self.assertEqual([x[:6] for x in rows], [('0000000002', '16.34', '60.00', 'open', 'half', '09/18/2026'), ('0000000001', '10.89', '40.00', 'open', '', '09/18/2026')])
        self.assertEqual(split.read(self.home, rows[0][6])['split']['line_uid'], uid)
        self.assertEqual(split.history(self.home, 'M164')['rows'][0][2:6], [uid, '0000000001', '100.00', 2])
        with self.assertRaisesRegex(ValueError, 'Only an open line'):
            split.split(self.home, uid, [dict(aed='60'), dict(aed='40')], 'why', 'me')
        code = offsets.generate(self.home, 'M164', '0', 'no-line')['code']
        with self.assertRaisesRegex(ValueError, 'no longer open'):
            split.undo(self.home, rows[1][6], 'mistake', 'me')
        check = reopen.reopen(self.home, code, 'me')
        reopen.reopen(self.home, code, 'me', None, check['proof'], 'Undo the split')
        r = split.undo(self.home, rows[1][6], 'mistake', 'me')
        self.assertEqual((r['line_uid'], r['parts'], self.total()), (uid, 2, Decimal(40)))
        self.assertEqual(self.sql("SELECT state,split FROM item WHERE line_uid=?", uid), [('open', None)])
        with self.assertRaisesRegex(ValueError, 'not a part'):
            split.undo(self.home, uid, 'again', 'me')
        self.assertEqual(pool.list_rows(self.home, 'M164', pending=False)['total'], 2)

    def test_a_part_that_is_split_again(self):
        uid = self.item('0000000001', '100')
        first, other = split.split(self.home, uid, [dict(aed='60'), dict(aed='40')], 'why', 'me')['parts']
        inner = split.split(self.home, first, [dict(aed='25'), dict(aed='35')], 'why', 'me')['parts']
        with self.assertRaisesRegex(ValueError, '1 part\\(s\\) are no longer open \\(' + first):  # not while a part of it is split
            split.undo(self.home, other, 'mistake', 'me')
        self.assertEqual((self.total(), split.read(self.home, inner[0])['split']['line_uid'], split.read(self.home, first)['split']['parts'][0][0]), (Decimal(100), first, inner[0]))
        self.assertEqual(split.undo(self.home, inner[1], 'mistake', 'me')['line_uid'], first)
        self.assertEqual([p[0] for p in split.read(self.home, first)['split']['parts']], [first, other])  # a part of the first split again
        self.assertEqual(split.undo(self.home, first, 'mistake', 'me')['line_uid'], uid)
        self.assertEqual((self.total(), self.sql('SELECT line_uid,state,split FROM item')), (Decimal(100), [(uid, 'open', None)]))

    def test_a_pending_invoice_split_by_hand(self):
        uid = self.item('', '-200', state='pending', branch='Receivables', ccy='USD', fc='-100', inv='777R')
        with self.assertRaisesRegex(ValueError, 'waits for its documents'):
            split.split(self.home, uid, [dict(aed='-150'), dict(aed='-50')], 'why', 'me')
        r = split.split(self.home, uid, [dict(doc='0000000001', aed='-150'), dict(doc='0000000002', aed='-50')], 'why', 'me')
        self.assertEqual(self.sql("SELECT fc,aed,inv,state FROM item WHERE parent IS NOT NULL ORDER BY id"), [('-75.00', '-150.00', '777R', 'open'), ('-25.00', '-50.00', '777R', 'open')])
        split.undo(self.home, r['parts'][0], 'mistake', 'me')
        self.assertEqual(self.sql("SELECT state,reason FROM item"), [('pending', 'Awaiting breakup')])

    def test_pending_lines_are_broken_up_from_ccd(self):
        kw = dict(state='pending', branch='Receivables', ccy='USD')
        uid = self.item('', '-200.01', fc='-100', inv='3950992627R', ofdoc='900', **kw)
        self.item('', '-10', fc='-5', inv='4440002627R', **kw); self.item('', '-1', fc='-1', inv='ABC', **kw)
        self.table('CCD', '2026-10', [self.ccd_line('0000000007', '60', period='2026-10'), self.ccd_line('0000000008', '40', period='2026-10')])
        with self.assertRaisesRegex(ValueError, 'outside'):
            split.from_ccd(self.home, 'M164', 'me', {'M692'})
        r = split.from_ccd(self.home, 'm164', 'me')
        self.assertEqual((r['checked'], r['done'], r['tickets'], r['left_count']), (2, 1, 2, 1))
        self.assertIn('No CCD match', r['left'][0][-1])
        self.assertEqual(self.sql("SELECT doc,fc,aed,ofdoc,tag,state FROM item WHERE parent IS NOT NULL ORDER BY aed"),
                         [('0000000007', '-60.00', '-120.01', '900', 'Sale', 'open'), ('0000000008', '-40.00', '-80.00', '900', 'Sale', 'open')])
        self.assertEqual(split.from_ccd(self.home, 'M164', 'me')['done'], 0)
        part = self.sql("SELECT line_uid FROM item WHERE doc='0000000007'")[0][0]
        self.assertEqual(split.undo(self.home, part, 'wrong file', 'me')['line_uid'], uid)
