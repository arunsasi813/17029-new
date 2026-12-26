"""PAX Manual lines of SLP as manual items: they wait for their documents like receivables, and are given them on the screen or by a list."""
import json
from contextlib import closing
from decimal import Decimal

from openpyxl import Workbook, load_workbook

import manual_items
import pool
import years
from testkit import App

D = Decimal


class Manual(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', last='2026-08')

    def files(self, *slp, total=None):
        """One OF posting for each reference, and these SLP lines: (reference, amount, ticket, JV source)."""
        by = {}
        for ref, amount, *_ in slp:
            by[ref] = by.get(ref, D(0)) + D(amount)
        self.table('OF', '2026-09', [self.of('RAPID', str(v), feeder=ref, seq='SLPSEQ', doc='4401') for ref, v in by.items()])
        self.table('SLP', '2026-09', [self.slp(ref, amount, ticket=ticket, source=source) for ref, amount, ticket, source in slp])
        self.exchange('2026-09')
        return str(total or sum(by.values()))

    LINES = (('0101', '100.00', '2858000001', 'PAX Level2'), ('0102', '250.00', '', 'PAX Manual'), ('0103', '-40.00', '', 'pax manual '), ('0104', '7.50', '2858000009', 'PAX Manual'))

    def month(self, *slp):
        control = self.files(*(slp or self.LINES))
        r = self.generate()
        self.assertEqual((r['summary'][0][2], r['summary'][0][8]), ('TIED TO OF (draft)', 0), r['issues'][:3])  # nothing blocks it
        pool.release(self.home, r['run'], 'M164', '2026-09', control)
        return control

    def rows(self, more=''):
        return self.sql(f"SELECT doc,inv,ofdoc,aed,state,reason,tag FROM item WHERE state IN ('open','pending'){more} ORDER BY id")

    def total(self):
        return self.sql("SELECT printf('%.2f',sum(aed)) FROM item WHERE state IN ('open','pending')")[0][0]

    def waiting(self, **q):
        return self.op('ar-pending', **dict(dict(sub='M164', size='25', kind='manual'), **q))

    def test_from_the_file_to_the_screen(self):
        control = self.month()
        self.assertEqual(self.rows(), [('2858000001', '', '', '100.00', 'open', '', 'Sale'), ('', '0102/26-27', 'none', '250.00', 'pending', 'Awaiting breakup', 'Others'),
                                       ('', '0103/26-27', 'none', '-40.00', 'pending', 'Awaiting breakup', 'Others'), ('2858000009', '0104/26-27', '', '7.50', 'open', 'PAX Manual', 'Others')])
        self.assertEqual(self.total(), str(D(control)))
        r = self.waiting()
        self.assertEqual((r['total'], r['docs'], list(r['manual'])), (2, ['', ''], [2, '210.00']))
        self.assertEqual(self.waiting(kind='manual-all')['docs'], ['', '', '2858000009'])
        self.assertEqual((self.op('ar-pending', sub='M164', size='25')['total'], self.waiting(doc='0103%')['total']), (0, 1))

    def test_a_missing_ticket_of_another_source_still_blocks(self):
        self.files(('0101', '100.00', '', 'PAX Level2'), ('0102', '5.00', '', 'PAX Manual'))
        r = self.generate()
        self.assertEqual([x[2] for x in r['issues']], ['MISSING_DOCUMENT'])

    def test_split_on_the_screen_and_undone(self):
        self.month(); self.item('2858000777', '60', tag='Others')
        before, uid = self.total(), self.waiting()['uids'][0]
        r = self.op('ar-split', uid=uid, parts=json.dumps([dict(doc='2858000501', aed='100', tag='Sale'), dict(doc='2858000009', aed='20')]), reason='x')
        self.assertEqual((r['count'], r['left'], self.total()), (2, '130.00', before))  # 2858000009 is there with another amount: that is no duplicate
        rest, = [u for u, inv in zip(self.waiting()['uids'], (x[3] for x in self.waiting()['rows'])) if inv == '0102/26-27']
        self.assertEqual(self.op('ar-read', uid=rest)['done'], 2)
        again = self.op('ar-split', uid=rest, parts=json.dumps([dict(doc='2858000777', aed='60')]), reason='x')
        self.assertEqual((again['count'], again['duplicates'][0][1]), (1, 'Open'))
        self.op('ar-split', uid=rest, parts=json.dumps([dict(doc='2858000777', aed='130')]), reason='x')
        self.assertEqual((self.waiting()['total'], self.total()), (1, before))
        part, = self.sql("SELECT line_uid FROM item WHERE doc='2858000777' AND aed='130.00'")[0]
        self.op('line-join', uid=part, reason='x')
        self.assertEqual((self.waiting()['total'], self.sql("SELECT state,reason FROM item WHERE line_uid=?", rest)), (2, [('pending', 'Awaiting breakup')]))

    def test_by_an_excel_list(self):
        self.month(); before = self.total(); path = self.home / 'list.xlsx'
        self.picks(path); self.assertEqual(self.op('split-template', sub='M164', manual='1', times='2')['lines'], 2)
        w = load_workbook(path); ws = w['Split']; head = {c.value: c.column for c in ws[1]}
        at = {}
        for i in range(2, 6):
            at.setdefault(ws.cell(i, head['Invoice']).value, []).append(i)
        fill = lambda i, doc, aed: (ws.cell(i, head['Part document'], doc), ws.cell(i, head['Part AED'], aed))
        fill(at['0102/26-27'][0], '2858000601', 200); fill(at['0102/26-27'][1], '2858000602', None); fill(at['0103/26-27'][0], '2858000603', 30); w.save(path); w.close()
        self.op('split-file'); r = self.op('split-check')
        self.assertEqual((r['lines'], r['problems']), (1, 1)); self.assertIn('the rest is kept', str(r['not_used']))
        r = self.op('split-check', keep='1'); self.assertEqual((r['lines'], r['problems'], r['rest'], r['flipped']), (2, 0, 1, 1))
        self.op('split-apply', proof=r['proof'], reason='x')
        self.assertEqual(self.rows(" AND line IN ('3','4')"), [('2858000601', '0102/26-27', 'none', '200.00', 'open', 'Part of a split line', 'Others'), ('2858000602', '0102/26-27', 'none', '50.00', 'open', 'Part of a split line', 'Others'),
                                                               ('2858000603', '0103/26-27', 'none', '-30.00', 'open', 'Part of a split line', 'Others'), ('', '0103/26-27', 'none', '-10.00', 'pending', 'Rest of the invoice, awaiting breakup', 'Others')])
        self.assertEqual((self.total(), self.waiting()['total']), (before, 1))
        # One document for the whole of a line, found by its reference.
        self.op('split-paste', text='Invoice\tPart document\tPart AED\n0103/26-27\t2858000604\t-10\n'); r = self.op('split-check')
        self.assertEqual((r['lines'], r['parts']), (1, 1)); self.op('split-apply', proof=r['proof'], reason='x')
        self.assertEqual((self.total(), self.waiting()['total']), (before, 0))

    def test_the_receivables_file_leaves_them_alone(self):
        self.month(); w = Workbook(); w.active.append(['Invoice/Credit Note', 'Billing Currency', 'Document Number', 'Billed Amount', 'Accounted Value (AED)']); w.active.append(['0102/26-27', 'USD', '2858000001', 250, 250]); p = self.home / 'b.xlsx'; w.save(p)
        self.assertEqual({k: v for k, v in pool.clear(self.home, p, 'M164').items() if k in ('split', 'pending')}, dict(split=0, pending=0))
        self.assertEqual(self.waiting()['total'], 2)

    def test_months_released_before(self):
        self.month()
        # As an earlier version left them: open lines without a document, nothing says what they are.
        self.save("UPDATE item SET state='open',reason='SLP document missing',inv='',ofdoc='' WHERE branch='SLP' AND doc=''"); self.save("UPDATE item SET reason='',inv='' WHERE doc='2858000009'")
        lost = self.item('', '9', tag='Others')  # not in any file
        before = self.total(); self.assertEqual(self.waiting()['total'], 0)
        r = self.op('manual-take', sub='M164')
        self.assertEqual((r['waiting'], r['marked'], r['aed'], r['subs'], self.total()), (2, 1, '210.00', ['M164'], before))
        self.assertEqual(self.waiting(kind='manual-all')['docs'], ['', '', '2858000009'])
        self.assertEqual(self.sql('SELECT state FROM item WHERE line_uid=?', lost), [('open',)])
        self.assertEqual([self.op('manual-take', sub='')[k] for k in ('waiting', 'marked')], [0, 0])

    def test_into_the_next_year(self):
        self.scope('M205', last='2027-03')
        self.month(); uid = self.waiting()['uids'][0]
        self.op('ar-split', uid=uid, parts=json.dumps([dict(doc='2858000501', aed='100')]), reason='x')
        self.save("UPDATE scope SET last='2027-03'"); self.save("UPDATE scope SET balance=? WHERE sub='M164'", self.total())
        self.op('year-setup', year='2026-27', reason='x'); self.op('balance-paste', kind='year', text=f'M164\t{self.total()}\nM205\t0')
        self.op('year-close', confirm='CLOSE 2026-27', reason='x', registers='{}')
        old, self.home = self.home, self.bridge._home; self.addCleanup(setattr, self, 'home', old)
        r = self.waiting()
        self.assertEqual((r['total'], list(r['manual'])), (2, [2, '110.00']))
        uid, = [u for u, x in zip(r['uids'], r['rows']) if x[3] == '0102/26-27']
        self.assertEqual(self.op('ar-read', uid=uid)['done'], 1)  # what was split off before is still known
        self.assertEqual(self.op('ar-split', uid=uid, parts=json.dumps([dict(doc='2858000502', aed='150')]), reason='x')['count'], 1)


if __name__ == '__main__':
    import unittest
    unittest.main()
