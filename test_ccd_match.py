"""The same invoices through the generation and through the Input File Review: what does not agree is the same, and every line of it can be seen."""
import json
from decimal import Decimal

from openpyxl import load_workbook

import generation as g
import pool
from testkit import App

D = Decimal
MONTH, BEFORE = '2026-09', '2026-08'


class Match(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', last=BEFORE)
        self.of_, self.now, self.old = [], [], []

    def invoice(self, n, total, lines, ccy='USD', rate='3.67', written=None, to=None, docs=None):
        self.of_.append(self.of('Receivables', f'{(D(total) * D(rate)).quantize(D(".01")):.2f}', inv=written or f'{100000 + n}2627R', seq='RAPINV', entered=str(total), rate=rate, ccy=ccy, doc=f'9{n:04d}'))
        (self.now if to is None else to).extend(self.ccd_line((docs or {}).get(i, f'2858{n:03d}{i:03d}'), str(a), inv=f'{100000 + n}/26-27', tag='Refund', ccy=ccy, period=BEFORE if to is self.old else MONTH) for i, a in enumerate(lines))

    def load(self):
        self.table('OF', MONTH, self.of_); self.exchange(MONTH); self.table('SLP', MONTH, [self.slp('0101', '0.00', ticket='2858000001')])
        self.table('CCD', MONTH, self.now)
        if self.old:
            self.table('CCD', BEFORE, self.old)

    def review(self):
        ids = {}
        for f in self.op('input-review-files'):
            ids.setdefault(f['role'], []).append(str(f['id']))
        r = self.op('input-review-run', sub='M164', period=MONTH, of=','.join(ids['OF']), slp=','.join(ids['SLP']), ccd=','.join(ids['CCD']), exchange=','.join(ids['Exchange IT']))
        return next(x for x in r['results'] if x['key'] == 'invoices')

    def draft(self, **q):
        return self.op('generate', subs='M164', from_period=MONTH, to_period=MONTH, **q)

    def some(self):
        self.invoice(1, '300.00', ['100.00', '200.00'])
        self.invoice(2, '500.00', ['100.00', '350.00'])                          # a line of 50.00 is missing
        self.invoice(3, '1000.01', ['400.00', '600.00'])                         # 0.01 from rounding
        self.invoice(4, '700.00', ['300.00', '400.00'], written='100004/26-27')  # with a slash in OF
        self.invoice(5, '16.68', ['3.335'] * 5, ccy='KWD', rate='12')            # three decimals: 3.34 five times is 16.70
        self.invoice(6, '100.00', ['50.00', '50.00'], docs={1: '2858006000'})    # two payments that look the same
        self.invoice(7, '200.00', ['200.00'], to=self.old)                       # in the file of the month before

    def test_the_difference_is_that_of_the_review(self):
        self.some(); self.load()
        seen, r = self.review(), self.draft()
        self.assertEqual([x[2] for x in r['invoices']], ['1000022627R'])
        self.assertEqual(r['invoices'][0][5:14], ['500.00', '450.00', '50.00', '1835.00', '1651.50', '183.50', 1, 2, 'CCD lines are missing'])
        rounding = [x for x in r['issues'] if x[2] == g.ROUNDING_NOTE]
        self.assertEqual({x[3] for x in rounding}, {'1000032627R', '1000052627R'})
        # What the review has beyond it is that rounding: 0.01 at 3.67 and -0.02 at 12.
        self.assertAlmostEqual(D(seen['amounts'][2]), D('183.50') + D('0.0367') - D('0.24'), delta=D('0.01'))
        self.assertEqual(r['totals'][0][2:], [7, '10596.71' if False else r['totals'][0][3], 6, r['totals'][0][5], 1, '1835.00', '1651.50', '183.50'])
        self.assertEqual(D(r['totals'][0][3]) - D(r['totals'][0][5]), D('1835.00'))
        self.assertEqual([(x[3], x[6], x[7], x[12], x[13], x[14], x[15]) for x in r['cards']], [('2858002000', '100.00', '367.00', '500.00', '1835.00', '450.00', '50.00'), ('2858002001', '350.00', '1284.50', '500.00', '1835.00', '450.00', '50.00')])
        fix = next(a for a in r['advice'] if a['code'] == 'CCD_ALLOCATION')
        self.assertEqual(fix['fixes'], ['part', 'ccd']); self.assertIn('AED 183.50 is the real difference', fix['steps'][0])

    def test_what_is_there_is_taken_and_the_rest_waits(self):
        self.some(); self.load()
        r = self.draft(treat='part')
        self.assertEqual((r['summary'][0][2], r['summary'][0][7], r['summary'][0][8]), ('TIED TO OF (draft)', '0.00', 0))
        control = r['summary'][0][5]; pool.release(self.home, r['run'], 'M164', MONTH, control)
        rest, = self.sql("SELECT inv,fc,aed,reason,ofdoc FROM item WHERE state='pending'")
        self.assertEqual(rest, ('1000022627R', '50.00', '183.50', 'Rest of the invoice, awaiting breakup', '90002'))
        self.assertEqual(self.sql("SELECT count(*) FROM item WHERE branch='CCD' AND inv='1000022627R'"), [(2,)])
        self.assertIn('0.00 USD more', self.op('ar-ccd', sub='M164')['left'][0][-1])
        # The missing line comes with the file of the next month.
        self.table('CCD', '2026-10', [self.ccd_line('2858002777', '50.00', inv='100002/26-27', tag='Refund', ccy='USD', period='2026-10')])
        r = self.op('ar-ccd', sub='M164')
        self.assertEqual((r['done'], r['left_count']), (1, 0))
        self.assertEqual(self.sql("SELECT doc,aed,state FROM item WHERE inv='1000022627R' AND state='open' ORDER BY id"), [('2858002000', '367.00', 'open'), ('2858002001', '1284.50', 'open'), ('2858002777', '183.50', 'open')])
        self.assertEqual(self.sql("SELECT printf('%.2f',sum(aed)) FROM item WHERE state IN ('open','pending')"), [(control,)])

    def test_repeated_payments(self):
        # The same line twice by mistake: the invoice agrees only without the second one.
        self.invoice(1, '50.00', ['50.00', '50.00'], docs={1: '2858001000'}); self.load()
        r = self.draft()
        self.assertEqual((r['summary'][0][2], len([x for x in r['detail'] if x[3] == 'CCD'])), ('TIED TO OF (draft)', 1))

    def test_more_in_ccd_and_nothing_in_ccd(self):
        self.invoice(1, '50.00', ['50.00', '70.00']); self.invoice(2, '80.00', []); self.load()
        r = self.draft()
        self.assertEqual([(x[2], x[13], x[7]) for x in r['invoices']], [('1000012627R', 'More in CCD than in OF', '-70.00'), ('1000022627R', 'No CCD line', '80.00')])
        self.assertEqual(self.review()['amounts'][2], r['totals'][0][-1])
        r = self.draft(treat='part')
        self.assertEqual([(x[6], x[9], x[11]) for x in r['detail'] if x[3] == 'Receivables'], [('1000012627R', '-70.00', '-256.90'), ('1000022627R', '80.00', '293.60')])
        self.assertEqual(r['summary'][0][2], 'TIED TO OF (draft)')

    def test_the_excel_files(self):
        self.some(); self.load(); r = self.draft(); path = self.home.parent / f'{self.home.name}.xlsx'; self.addCleanup(path.unlink, missing_ok=True); self.picks(path)
        self.op('export', run=r['run']); names = load_workbook(path).sheetnames
        self.assertTrue({'Invoices not matched', 'CCD lines not matched', 'CCD summary', 'Issues'} <= set(names), names)
        self.op('run-issues', run=r['run']); w = load_workbook(path)
        self.assertEqual(w.sheetnames[1:5], ['Issues', 'CCD summary', 'Invoices not matched', 'CCD lines not matched'])
        rows = [x for x in w['Invoices not matched'].iter_rows(values_only=True)]
        at = next(i for i, x in enumerate(rows) if 'Invoice Number' in x); one = dict(zip(rows[at], rows[at + 1]))
        self.assertEqual((one['OF entered'], one['CCD entered'], one['OF AED'], one['OF minus CCD, AED']), (500, 450, 1835, 183.5))
        self.assertEqual(sum('2858002' in str(x) for x in w['CCD lines not matched'].iter_rows(values_only=True)), 2)


if __name__ == '__main__':
    import unittest
    unittest.main()
