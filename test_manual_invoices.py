"""The manual invoice file: reading it, matching the invoices that wait, loading and keeping its lines, and never taking a line twice."""
import json
import unittest
from contextlib import closing
from decimal import Decimal as D

from openpyxl import Workbook, load_workbook

import features
import manual_invoices as mi
import offsets
import pool
import receivables
import split
from testkit import App, Home

HEADS = ['Staff name', 'Sale/Refund', 'Billing Currency', 'Order code', 'Document Number', 'Sub Nominal', 'Billed Amount', 'Invoice/Credit Note', 'Remarks']


def line(inv, doc, amount, word='Invoice', ccy='USD', order='', sub='', said=''):
    return ['Anita', word, ccy, order, doc, sub, amount, inv, said]


class Base(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164')
        self.scope('M692')

    def waits(self, inv, fc, aed, ccy='USD', sub='M164', branch='Receivables'):
        with closing(offsets.connect(self.home)) as c, c:
            i = pool.insert(c, sub, '2026-08', branch, '', '7000001', inv, ccy, fc, aed, 'OF.tsv', 1, 'pending', 'Awaiting breakup')
            return c.execute('SELECT line_uid FROM item WHERE id=?', (i,)).fetchone()[0]

    def book(self, *rows, name='manual.xlsx', heads=HEADS, sheet='17029', before=0):
        w = Workbook()
        w.active.title = 'Summary'
        ws = w.create_sheet(sheet)
        for _ in range(before):
            ws.append(['Manual invoices'])
        ws.append(heads)
        for r in rows:
            ws.append(r)
        path = self.home / name
        w.save(path)
        return path

    def data(self, *rows, **q):
        return mi.read(self.home, self.book(*rows, **q), [q.get('sheet', '17029')])

    def look(self, data):
        r = mi.overview(self.home, data, {})
        return {k: (x[9], x[6], x[7], x[8]) for k, x in zip(r['keys'], r['rows'])}

    def take(self, data, uid, rows, mode='load', **q):
        return mi.take(self.home, data, dict(uid=uid, mode=mode, rows=json.dumps(rows), **q), 'ana')

    def fresh(self, data, key):
        return [dict(n=x['n'], doc=x['doc'], fc=x['fc'], tag=x['tag'], order=x['order']) for x in mi.invoice(self.home, data, key)['rows'] if not x['state']]

    def rows(self):
        with closing(offsets.connect(self.home)) as c:
            return [tuple(r) for r in c.execute("SELECT doc,fc,aed,tag,state FROM item WHERE state<>'superseded' ORDER BY id")]


class Files(Base):
    def test_the_sheet_is_chosen_and_the_headings_are_found(self):
        path = self.book(line('1/26-27', '2859000001', 5), before=3)
        self.assertEqual([(s['name'], s['ready'], s['chosen']) for s in mi.sheets(path)], [('Summary', False, False), ('17029', True, True)])
        other = self.book(line('1/26-27', '2859000001', 5), sheet='17029-WP R')
        self.assertEqual([s['name'] for s in mi.sheets(other) if s['chosen']], ['17029-WP R'])
        less = self.book(['2859000001', 5, '1/26-27'], heads=['Document Number', 'Billed Amount', 'Invoice/Credit Note'])
        self.assertEqual([s['lost'] for s in mi.sheets(less)][1], ['Billing Currency'])
        with self.assertRaisesRegex(ValueError, 'lacks the column Billing Currency'):
            mi.read(self.home, less, ['17029'])
        with self.assertRaisesRegex(ValueError, 'Choose the sheet'):
            mi.read(self.home, path, [])

    def test_only_what_waits_is_kept_and_the_rest_is_told(self):
        self.waits('395101/26-27', '100.00', '367.25')
        d = self.data(line('3951012627R', 1762859000001.0, 60, order='A-1'), line('395101/26-27', '176-2859000002', '40.005'), line('399999/26-27', 'x', 7), line('', '2859000003', 7), line('395101/26-27', '2859000004', 'n/a'))
        self.assertEqual(([(x['doc'], str(x['billed']), x['order']) for x in d['rows']], len(d['others']), d['bad']), ([('2859000001', '60.00', 'A-1'), ('2859000002', '40.01', '')], 1, 2))
        r = mi.overview(self.home, d, {})
        self.assertEqual((r['counts'], r['others'], [n[2] for n in r['notes']]), ({'small': 1}, [['399999/26-27', 'USD', 1, '7.00', 'Not among the invoices of the pool']], ['It names no invoice.', 'Its Billed Amount "n/a" is no number.']))

    def test_what_the_invoices_look_like(self):
        self.waits('1/26-27', '1000.00', '3672.50'); self.waits('2/26-27', '-300.00', '-1101.75'); self.waits('3/26-27', '500.00', '1836.25'); self.waits('4/26-27', '50.00', '183.63'); self.waits('5/26-27', '10.00', '43.00', 'EUR'); self.waits('6/26-27', '700.00', '2570.75')
        d = self.data(line('1/26-27', '2859000001', 1200), line('1/26-27', '2859000002', 200, 'Credit Memo'), line('2/26-27', '2859000003', 300, 'CM'), line('3/26-27', '2859000004', 350, 'INV'), line('4/26-27', '2859000005', 80), line('5/26-27', '2859000006', 10), line('6/26-27', '2859000007', 699.9))
        self.assertEqual(self.look(d), {'12627R': ('Complete', '0.00', 2, 0), '22627R': ('Complete', '0.00', 1, 0), '32627R': ('In part', '150.00', 1, 0), '42627R': ('More than the invoice', '-30.00', 1, 0), '52627R': ('Another currency', '0.00', 1, 0), '62627R': ('Small difference', '0.10', 1, 0)})
        self.assertEqual(mi.overview(self.home, d, dict(state='part'))['keys'], ['32627R'])

    def test_the_sign_of_refunds(self):
        self.waits('1/26-27', '100.00', '367.25'); self.waits('2/26-27', '80.00', '293.80'); self.waits('3/26-27', '-60.00', '-220.35')
        d = self.data(line('1/26-27', 'A1', 150), line('1/26-27', 'A2', -50, 'Refund'), line('2/26-27', 'B1', 50), line('2/26-27', 'B2', 30, 'Credit Memo'), line('3/26-27', 'C1', 60, 'Invoice'))
        # written with its minus; only complete as the file writes it; and turned as OF has it
        self.assertEqual({k: v[0] for k, v in self.look(d).items()}, {'12627R': 'Complete', '22627R': 'Complete', '32627R': 'Complete'})
        self.assertEqual([x['fc'] for x in mi.invoice(self.home, d, '32627R')['rows']], ['-60.00'])

    def test_words_nobody_knows_are_asked_for(self):
        self.waits('1/26-27', '70.00', '257.08')
        d = self.data(line('1/26-27', 'A1', 100), line('1/26-27', 'A2', 30, 'A.D.M'))
        r = mi.overview(self.home, d, {})
        self.assertEqual((r['words'], r['rows'][0][9]), ([['A.D.M', 1]], 'More than the invoice'))
        self.assertIn(['a d m', 'Refund', 'ana'], [x[:3] for x in mi.save_words(self.home, {'A.D.M': 'Refund'}, 'ana')['rows']])
        r = mi.overview(self.home, d, {})
        self.assertEqual((r['words'], r['rows'][0][9]), ([], 'Complete'))
        with self.assertRaisesRegex(ValueError, 'Sale, Refund or Others'):
            mi.save_words(self.home, {'x': 'Maybe'}, 'ana')


class Taking(Base):
    def test_a_complete_invoice_with_its_texts(self):
        uid = self.waits('1/26-27', '1000.00', '3672.51')
        d = self.data(line('1/26-27', '2859000001', 1200, order='ORD1'), line('1/26-27', '2859000002', 200, 'Credit Memo'))
        rows = self.fresh(d, '12627R'); rows[0].update(comment='from the bank', notes='n1', remarks='reviewed and cleared in Dec')
        r = self.take(d, uid, rows)
        self.assertEqual((r['count'], r['left'], self.rows()), (2, '', [('2859000001', '1200.00', '4407.01', 'Sale', 'open'), ('2859000002', '-200.00', '-734.50', 'Refund', 'open')]))
        with closing(offsets.connect(self.home)) as c:
            self.assertEqual(tuple(c.execute("SELECT comment,remarks,notes,(SELECT code FROM order_code o WHERE o.line_uid=item.line_uid) FROM item WHERE doc='2859000001'").fetchone()), ('from the bank', 'reviewed and cleared in Dec', 'n1', 'ORD1'))
        self.assertEqual((self.look(d), mi.overview(self.home, d, {})['total']), ({}, 0))

    def test_in_part_and_a_newer_file_brings_only_what_is_new(self):
        uid = self.waits('1/26-27', '500.00', '1836.25'); first = [line('1/26-27', '2859000001', 350), line('1/26-27', '2859000001', 350)]
        d = self.data(first[0]); rows = self.fresh(d, '12627R')
        with self.assertRaisesRegex(ValueError, 'make 350.00 of USD 500.00. Tick'):
            self.take(d, uid, rows)
        r = self.take(d, uid, rows, partial='1'); self.assertEqual((r['left_fc'], r['left']), ('150.00', '550.87'))
        with self.assertRaisesRegex(ValueError, 'does not wait|taken meanwhile'):
            self.take(d, uid, rows, partial='1')
        self.assertEqual(self.look(d), {'12627R': ('Nothing new', '150.00', 0, 1)})
        # The same document once more with the same amount is a new line; the first one is known, whatever its word says now.
        d = self.data(['', 'INV', *first[0][2:]], first[1], line('1/26-27', '2859000002', -200, 'CN'), name='newer.xlsx')
        self.assertEqual(self.look(d), {'12627R': ('Complete', '0.00', 2, 1)})
        r = self.take(d, r['rest'], self.fresh(d, '12627R')); self.assertEqual((r['duplicates'][0][0], r['twice']), ('2859000001', 1)); self.assertEqual(len(self.rows()), 2)
        with closing(offsets.connect(self.home)) as c: rest = c.execute("SELECT line_uid FROM item WHERE state='pending'").fetchone()[0]
        r = self.take(d, rest, self.fresh(d, '12627R'), accept='two coupons'); self.assertEqual((r['count'], r['left'], sum(D(x[2]) for x in self.rows())), (2, '', D('1836.25')))

    def test_a_document_split_off_by_hand_is_known(self):
        uid = self.waits('1/26-27', '500.00', '1836.25'); r = receivables.split_off(self.home, uid, [dict(doc='2859000001', fc='350')], 'by hand', '', 'ana')
        d = self.data(line('1/26-27', '176-2859000001', 350), line('1/26-27', '2859000002', 150))
        self.assertEqual((self.look(d), [x['state'] for x in mi.invoice(self.home, d, '12627R')['rows']]), ({'12627R': ('Complete', '0.00', 1, 1)}, ['pool', '']))
        self.take(d, r['rest'], self.fresh(d, '12627R')); self.assertEqual([x[4] for x in self.rows()], ['open', 'open'])

    def test_kept_for_cleaning_edited_and_loaded(self):
        uid = self.waits('1/26-27', '100.00', '367.25'); d = self.data(line('1/26-27', '', 60, said='ask'), line('1/26-27', '2859000002', 30))
        self.assertEqual(self.take(d, uid, self.fresh(d, '12627R'), 'keep')['kept'], 2)
        self.assertEqual((self.look(d), self.rows()), ({'12627R': ('Nothing new', '100.00', 0, 2)}, [('', '100.00', '367.25', '', 'pending')]))
        r = mi.kept(self.home, {}); self.assertEqual((r['roots'], r['rows'][0][4:9]), ([uid], ['100.00', '90.00', '10.00', 2, 1]))
        k = mi.kept_lines(self.home, uid); self.assertEqual((k['targets'][0]['uid'], [x['said'] for x in k['rows']]), (uid, ['ask', '']))
        a, b = k['rows']
        with self.assertRaisesRegex(ValueError, 'enter the document'):
            self.take(None, uid, [dict(a), dict(b)], partial='1')
        # The first one divided into two, a line added for the difference, the last one still waits.
        self.take(None, uid, [dict(a, doc='2859000001', fc='50'), dict(doc='2859000009', fc='10', tag='Sale'), dict(doc='1/26-27', fc='10', tag='Others', comment='difference'), dict(b, comment='later')], 'keep')
        k = mi.kept_lines(self.home, uid)['rows']; self.assertEqual([x['fc'] for x in k], ['50.00', '30.00', '10.00', '10.00'])
        r = self.take(None, uid, [dict(x, on=x['fc'] != '30.00') for x in k], partial='1'); self.assertEqual((r['count'], r['left_fc']), (3, '30.00'))
        r2 = mi.kept(self.home, {}); self.assertEqual((r2['roots'], r2['rows'][0][4:8]), ([uid], ['30.00', '30.00', '0.00', 1]))
        k = mi.kept_lines(self.home, uid); self.assertEqual(k['targets'][0]['uid'], r['rest'])
        self.take(None, r['rest'], k['rows']); self.assertEqual((mi.kept(self.home, {})['total'], sum(D(x[2]) for x in self.rows())), (0, D('367.25')))
        # Undone, the lines are kept again, with what they said in the pool, and the file still knows them.
        with closing(offsets.connect(self.home)) as c: part = c.execute("SELECT line_uid FROM item WHERE doc='2859000002'").fetchone()[0]
        split.undo(self.home, part, 'wrong', 'ana'); k = mi.kept_lines(self.home, uid); self.assertEqual([(x['doc'], x['fc'], x['comment']) for x in k['rows']], [('2859000002', '30.00', 'later')])
        self.waits('9/26-27', '1.00', '1.00'); self.assertEqual({x['state'] for x in mi.invoice(self.home, d, '12627R')['rows']}, {'loaded', 'kept'})
        self.take(None, r['rest'], [], 'keep', gone=json.dumps([k['rows'][0]['id']])); self.assertEqual(self.look(d)['12627R'][2:], (1, 1))

    def test_an_invoice_in_two_subnominals(self):
        a, b = self.waits('1/26-27', '800.00', '2938.00'), self.waits('1/26-27', '200.00', '734.50', sub='M692')
        d = self.data(line('1/26-27', '2859000001', 800, sub='17029-164'), line('1/26-27', '2859000002', 200, sub='17029-692')); r = mi.invoice(self.home, d, '12627R')
        self.assertEqual((r['state'], [t['sub'] for t in r['targets']], [x['to'] for x in r['rows']]), ('complete', ['M164', 'M692'], [a, b]))
        other = self.data(line('1/26-27', '2859000001', 800, sub='17029-692'), line('1/26-27', '2859000002', 200)); r = mi.invoice(self.home, other, '12627R'); self.assertEqual((r['state'], {x['to'] for x in r['rows']}), ('choose', {''}))
        rows = self.fresh(other, '12627R'); self.take(other, b, rows[1:]); self.assertEqual(mi.invoice(self.home, other, '12627R')['state'], 'complete'); self.take(other, a, rows[:1])
        with closing(offsets.connect(self.home)) as c: self.assertEqual([tuple(x) for x in c.execute("SELECT sub,doc,aed FROM item WHERE state='open' ORDER BY id")], [('M692', '2859000002', '734.50'), ('M164', '2859000001', '2938.00')])

    def test_all_that_are_complete_at_once(self):
        for n, fc in enumerate(('10.00', '20.00', '30.00', '40.00', '50.00'), 1): self.waits(f'{n}/26-27', fc, str(D(fc) * 4))
        self.waits('6/26-27', '15.00', '60.00'); self.waits('6/26-27', '5.00', '20.00', sub='M692')
        d = self.data(line('1/26-27', '2859000001', 10), line('2/26-27', '2859000002', 20), line('3/26-27', '2859000001', 30), line('4/26-27', '', 40), line('5/26-27', '2859000005', 50, 'ZZ'), line('6/26-27', '2859000006', 15, sub='M164'), line('6/26-27', '2859000007', 5, sub='692'))
        r = mi.take_all(self.home, d, dict(mode='load'), 'ana'); why = {x[0]: x[2] for x in r['left']}
        self.assertEqual((r['invoices'], r['lines'], sorted(why), r['subs']), (3, 3, ['1/26-27', '3/26-27', '4/26-27', '5/26-27'], ['M164', 'M692'])); self.assertRegex(why['5/26-27'], 'words'); self.assertRegex(why['4/26-27'], 'no document')
        r = mi.take_all(self.home, d, dict(mode='keep', keys=json.dumps(['42627R', '12627R'])), 'ana'); self.assertEqual((r['invoices'], mi.kept(self.home, {})['total']), (2, 2)); self.assertEqual(mi.forget(self.home, mi.kept(self.home, {})['roots'], 'ana'), dict(lines=2))

    def test_an_invoice_with_only_an_aed_amount(self):
        uid = self.waits('1/26-27', None, '100.00', 'AED'); d = self.data(line('1/26-27', '2859000001', 60, ccy='AED'), line('1/26-27', '2859000002', 40, ccy='AED'))
        self.assertEqual(self.look(d)['12627R'][0], 'Complete'); self.take(d, uid, self.fresh(d, '12627R')); self.assertEqual([x[2] for x in self.rows()], ['60.00', '40.00'])

    def test_the_excel_file_has_the_two_kinds_apart(self):
        self.waits('1/26-27', '500.00', '2000.00'); uid = self.waits('2/26-27', '100.00', '400.00'); third = self.waits('3/26-27', '100.00', '400.00')
        receivables.split_off(self.home, uid, [dict(doc='2859000001', fc='25')], 'x', '', 'ana'); d = self.data(line('3/26-27', '2859000005', 40)); self.take(d, third, self.fresh(d, '32627R'), 'keep')
        receivables.export(self.home, {}, self.home / 'x.xlsx'); w = load_workbook(self.home / 'x.xlsx'); rows = lambda name: [[c.value for c in r] for r in w[name].iter_rows(min_row=2)]
        self.assertEqual([r[2] for r in rows('Fully pending') if r[0]], ['1/26-27']); part = {r[2]: r[6:16] for r in rows('Part updated') if r[0]}
        self.assertEqual(part, {'2/26-27': [75, 300, 100, 400, 25, 100, 0, 75, 1, 0], '3/26-27': [100, 400, 100, 400, 0, 0, 40, 60, 0, 1]}); self.assertEqual([(r[2], r[3], r[5]) for r in rows('Documents of part updated') if r[0]], [('2/26-27', 'In the pool, open', 25), ('3/26-27', 'In cleaning', 40)])

    def test_a_large_invoice_is_quick(self):
        import time
        n = 6000; uid = self.waits('1/26-27', f'{n}.00', f'{n * 4}.00'); d = self.data(*(line('1/26-27', str(2859000000 + i), 1) for i in range(n))); t = time.time(); r = mi.take_all(self.home, d, dict(mode='load'), 'ana'); first = time.time() - t
        t = time.time(); self.waits('1/26-27', '5.00', '20.00'); self.assertEqual((r['lines'], self.look(d)['12627R']), (n, ('Nothing new', '5.00', 0, n))); self.assertLess((first < 30, time.time() - t), (True, 8)); self.assertTrue(uid)


class Screen(Base, App):
    def test_through_the_app(self):
        uid = self.waits('1/26-27', '500.00', '1836.25'); self.waits('2/26-27', '70.00', '257.08'); path = self.book(line('1/26-27', '2859000001', 350), line('2/26-27', '2859000002', 70)); self.picks(path)
        self.refused('Choose the manual invoice file first', 'mi-list'); r = self.op('mi-file'); self.assertEqual([s['name'] for s in r['sheets'] if s['chosen']], ['17029']); r = self.op('mi-read', sheets='["17029"]'); self.assertEqual(r['counts'], dict(complete=1, part=1))
        self.assertEqual(self.op('mi-take-all', mode='load')['lines'], 1); x = self.op('mi-invoice', key='12627R'); rows = json.dumps([dict(n=y['n'], doc=y['doc'], fc=y['fc']) for y in x['rows']]); self.assertEqual(self.op('mi-take', uid=uid, rows=rows, mode='keep', file='1')['kept'], 1)
        self.assertEqual((self.op('mi-kept')['total'], self.op('mi-kept-lines', root=uid)['rows'][0]['doc'], self.op('mi-list')['counts']), (1, '2859000001', dict(known=1))); self.assertEqual(self.op('mi-forget', roots=json.dumps([uid]))['lines'], 1); self.assertIn(['cm', 'Refund', '', ''], self.op('mi-words')['rows'])
        with closing(offsets.connect(self.home)) as c: self.assertEqual([tuple(r) for r in c.execute('SELECT kind,name FROM original_file')], [(mi.SOURCE, 'manual.xlsx')])
        self.assertEqual(features.wanted('mi-take', {}), ['ar.invoices'])


if __name__ == '__main__':
    unittest.main()
