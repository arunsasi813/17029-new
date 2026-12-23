"""% and * in every document search, and what Document 360 takes."""
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

import desktop
import emd
import engine as e
import offsets
import operations
import pool
import registers
import related
import reopen
import reports
import short_over
import split
import ticket360
import tickets
import view360
import wildcard
from testkit import Home, MONTH


class Rules(Home):
    def test_patterns(self):
        import sqlite3
        c = sqlite3.connect(':memory:'); self.addCleanup(c.close)
        c.execute('CREATE TABLE t(x TEXT)')
        values = ['2858212345', '1762858212345', '176-2858212345', '2858212399', '1762858212399', '9992858000000', 'INV_1', 'INVX1', 'a\\b', '100%', '']
        c.executemany('INSERT INTO t VALUES(?)', [(v,) for v in values])
        both = {'2858212345', '1762858212345', '176-2858212345'}
        for text, want in (('28582123%', {*both, '2858212399', '1762858212399'}), ('%345', both), ('285821234*', both), ('28582123**', {*both, '2858212399', '1762858212399'}), ('1762858212345%', both - {'2858212345'}),
                           ('176285821234*', both), ('176-285821234*', both), ('176-28582123%', {*both, '2858212399', '1762858212399'}), ('17*2858212345', both), ('inv_%', {'INV_1'}), ('INV*1', {'INV_1', 'INVX1'}),
                           ('a\\%', {'a\\b'}), ('%', set(values)), ('%%', set(values)), ('2858*', set()), ('%858212%', {v for v in values if '858212' in v})):
            sql, args = wildcard.ticket('x', text)
            with self.subTest(text):
                self.assertEqual({r[0] for r in c.execute('SELECT x FROM t WHERE ' + sql, args)}, want)
                self.assertEqual({v for v in values if wildcard.fits(text, v)}, want)

    def test_an_index_is_used_for_a_number_that_starts_with_digits(self):
        self.scope('M164'); self.item('2858212345', '1')
        sql, args = wildcard.match('doc', '28582%')
        self.assertIn('USING INDEX item_doc_lookup', ' '.join(str(r) for r in self.sql('EXPLAIN QUERY PLAN SELECT line_uid FROM item WHERE ' + sql, *args)))

    def test_document_360_takes_two_stars_and_no_percent(self):
        self.assertFalse(wildcard.single('2858212345'))
        for text in ('285821234*', '28582123**', '2*5821234*', 'L0000*0001'):
            self.assertTrue(wildcard.single(text))
        for text, message in (('28582%', 'does not search with %'), ('%', 'does not search with %'), ('2858212***', 'at most 2'), ('*', 'at least 4'), ('285**', 'at least 4'), ('x' * 151, '150')):
            with self.subTest(text), self.assertRaisesRegex(ValueError, message):
                wildcard.single(text)


class Searches(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        self.a = self.item('2858212345', '100', inv='3950992627R', ofdoc='900')
        self.b = self.item('1762858212346', '-40.50', 'M692')
        self.c = self.item('2858999999', '7', branch='CCD', inv='88R')
        self.d = self.item('', '9', inv='1234567', branch='Receivables', state='pending', ofdoc='OF77')

    def docs(self, **q):
        r = pool.list_rows(self.home, '', '', 0, 100, include_original=True, include_next=True, pending=False, **q)
        return sorted(x[4] for x in r['rows']), r

    def found(self, text):
        return self.docs(doc=text)[0]

    def test_exception_pool(self):
        self.assertEqual(self.found('28582%'), ['1762858212346', '2858212345'])
        self.assertEqual(self.found('%999'), ['2858999999'])
        self.assertEqual(self.found('285821234*'), ['1762858212346', '2858212345'])
        self.assertEqual(len(self.found('%')), len(self.docs()[0]))
        for text in ('2858212345', '176-2858212345', '3950992627r', '395099/26-27', '39509*/26-27', '900', '39509%'):
            with self.subTest(text):
                self.assertEqual(self.found(text), ['2858212345'])
        self.assertEqual(self.found('2858212346'), ['1762858212346'])
        self.assertEqual(self.found('nothing'), [])
        self.assertEqual(self.docs(doc='28582%')[1]['aed'], '59.50')
        self.assertNotIn('aed', self.docs()[1])

    def test_receivables_pending(self):
        look = lambda text: pool.list_rows(self.home, '', '', 0, 100, doc=text)['total']
        self.assertEqual([look(x) for x in ('', '1234%', '1234567', 'OF7*', 'of%', '9%')], [1, 1, 1, 1, 1, 0])

    def test_offset_pool_and_exports(self):
        for n in (1, 2):
            self.item(f'000000000{n}', '100'); self.item(f'000000000{n}', '-100', branch='CCD')
        self.item('0000000003', '100', 'M692'); self.item('0000000003', '-100', 'M692', branch='CCD')
        one, two = (offsets.generate(self.home, s, '0', 'exchange')['code'] for s in ('M164', 'M692'))
        look = lambda text, sub='': [(r[0], r[2]) for r in offsets.listing(self.home, 'offsets', sub, 0, 10, text)['rows']]
        self.assertEqual(look('0000000002'), [(one, 'G002: 0000000002')])
        self.assertEqual(sorted(look('00000%')), sorted([(one, 'G001: 0000000001, G002: 0000000002'), (two, 'G001: 0000000003')]))
        self.assertEqual(look('000000000*', 'M692'), [(two, 'G001: 0000000003')])
        self.assertEqual(look('5%'), [])
        r = reopen.reopen(self.home, f'{one}/G002', 'me'); reopen.reopen(self.home, f'{one}/G002', 'me', None, r['proof'], 'Wrong match')
        self.assertEqual(look('0000000002'), [(one, 'G002: 0000000002')])  # a reopened case is still found
        def sheets(kind, doc):
            dest = self.home / 'x.xlsx'; offsets.export_data(self.home, kind, '', '', dest, doc)
            w = load_workbook(dest); out = {s.title: s.max_row - 1 for s in w}; w.close(); return out
        self.assertEqual(sheets('pool', '28582%')['Exception Pool'], 2)
        got = sheets('offsets', '0000000003')
        self.assertEqual((got['Reconciliation Batches'], got['Offset Items']), (1, 2))
        self.assertGreater(sheets('offsets', '')['Offset Items'], 2)

    def test_manual_reco(self):
        look = lambda **q: [r[2] for r in operations.search(self.home, dict(sub='M164', **q))['rows']]
        self.assertEqual(look(doc='2858%'), ['2858212345', '2858999999'])
        self.assertEqual(look(doc='2858%', branch='cc*'), ['2858999999'])
        self.assertEqual(look(inv='%2627R'), ['2858212345'])
        self.assertEqual(look(period='2026-%', ofdoc='9**'), ['2858212345'])
        with self.assertRaisesRegex(ValueError, 'whole ticket number'):
            look(doc='2858%', conjunction='1')

    def test_registers(self):
        path = lambda name, text: (self.home / name).write_text(text) and self.home / name
        tickets.upload(self.home, path('r.csv', 'ORIGINAL TICKET,REISSUED TICKET\n1762858212345,1762858212501\n1762858212501,1762858212502\n1769990000001,1769990000002\n'), MONTH)
        self.assertEqual([tickets.search(self.home, x)['total'] for x in ('', '285821%', '285821234*', '%502', '1762858212345', '5%')], [3, 2, 1, 1, 2, 0])
        emd.upload(self.home, path('e.csv', 'EMD Number,Associated Ticket,Currency,Amount\n176-0000000007,176-2858212345,EUR,1\n176-0000000018,,EUR,2\n'), MONTH, 'u')
        self.assertEqual([emd.search(self.home, doc=x)['total'] for x in ('', '%', '00000%', '%18', '28582%', '000000000*', '9%')], [2, 2, 2, 1, 1, 1, 0])
        with closing(e.db(self.home)) as c, c:
            related.paid_schema(c)
            c.execute("INSERT INTO paid_file(period,sha,name,actor) VALUES('2026-09','x','p.xlsx','u')")
            c.executemany('INSERT INTO paid_row VALUES(1,?,?,?)', [(2, '0000000123', '5.00'), (3, '1762858212345', '6.00')])
        self.assertEqual([related.paid_search(self.home, x)['total'] for x in ('', '%', '00000%', '28582%', '285821234*', '176-2858%')], [2, 2, 1, 1, 1, 1])
        registers.export(self.home, 'Paid Seat', {'doc': '28582%'}, self.home / 'p.xlsx')
        w = load_workbook(self.home / 'p.xlsx'); self.assertEqual(w.worksheets[1].max_row, 2); w.close()

    def test_lg_and_short_over(self):
        head = sorted(e.SPECS['SLP'][1] | {'Level2 JV Remark'})
        base = {'Reference No': '0101', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Account Code': '41008-135', 'Currency Code': 'USD', 'Amount': '2', 'Amount in Default Currency': '7.32'}
        p = self.home / 'lg.txt'
        p.write_text('\n'.join(['|'.join(head)] + ['|'.join((base | {'Other Reference': t}).get(k, '') for k in head) for t in ('176-2858212345-1', '235-2858212399-1', 'no ticket')]))
        ticket360.upload(self.home, 'LG', p, MONTH, 'u')
        self.assertEqual([ticket360.reference(self.home, 'LG', doc=x)['total'] for x in ('', '%', '28582%', '285821234*', '1762858%', '176-28582123**', '17*2858212345', '2858212345', '%99')], [3, 3, 2, 1, 1, 1, 1, 1, 1])
        q = dict(nominal='16064', subnom='00000', active='1', reason='Complete extract fixture', complete='1', aed='1', day='2026-01-01')
        short_over.configure(self.home, q, 'u')
        s = self.home / 's.csv'; s.write_text(','.join(short_over.REQUIRED) + '\n16064,00000,001,0012345678,-0.77\n16064,00000,002,AB12345680,2\n')
        short_over.replace(self.home, s, q, 'u', short_over.replace(self.home, s, q, 'u')['proof'])
        self.assertEqual([short_over.listing(self.home, dict(doc=x))['total'] for x in ('', '%', '00123%', '001234567*', 'ab%80', '0012345678', 'zz%')], [2, 2, 1, 1, 1, 1, 0])

    def test_notes_template_follows_the_filter(self):
        dest = self.home / 't.xlsx'
        reports.export(self.home, 'template', '', '', dest, doc='28582%')
        w = load_workbook(dest); self.assertEqual({r[0] for r in w['Annotations'].iter_rows(min_row=2, values_only=True)}, {self.a, self.b}); w.close()

    def test_a_split_line_shows_its_split_from_the_line_and_from_a_part(self):
        parts = split.split(self.home, self.a, [dict(doc='1', aed='60'), dict(doc='2', aed='40')], 'Two tickets', 'me')['parts']
        for uid in (self.a, parts[1]):
            r = split.read(self.home, uid)
            self.assertEqual((r['split']['line_uid'], [x[0] for x in r['split']['parts']]), (self.a, parts))
        split.undo(self.home, parts[0], 'Wrong', 'me')
        self.assertNotIn('split', split.read(self.home, self.a))


class Document360(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        self.item('2858212345', '100', inv='3950992627R'); self.item('1762858212345', '-40', 'M692'); self.item('2858212346', '5')
        self.item('2858212347', '5', state='offset')
        p = self.home / 'r.csv'; p.write_text('ORIGINAL TICKET,REISSUED TICKET\n1762858212345,1762858212348\n'); tickets.upload(self.home, p, MONTH)

    def test_list_of_matches(self):
        r = view360.find(self.home, '285821234*')
        self.assertEqual([(m[0], m[2], m[3], m[4]) for m in r['matches']], [('2858212345', 'Exception Pool, Reissue Pool', 2, '60.00'), ('2858212346', 'Exception Pool', 1, '5.00'), ('2858212347', 'Offset Pool', 0, '0.00'), ('2858212348', 'Reissue Pool', 0, '0.00')])
        self.assertEqual(view360.find(self.home, '39509*/26-27')['matches'][0][:2], ['3950992627R', 'Invoice'])
        self.assertEqual(view360.find(self.home, '99999999**')['total'], 0)
        with patch.object(view360, 'MAX_MATCHES', 2):
            r = view360.find(self.home, '285821234*'); self.assertEqual((len(r['matches']), r['total']), (2, 4))

    def done(self, b, r):
        while True:
            j = b.call('job', {'id': r['value']['id']})['value']
            if j['state'] == 'done':
                return j['result']

    def test_the_bridge(self):
        b = desktop.Bridge(self.home); self.addCleanup(b._close)
        ask = lambda doc: b.call('360-search', {'doc': doc})
        self.assertRegex(ask('28582%')['error'], 'does not search with %')
        self.assertRegex(ask('285821***5')['error'], 'at most 2')
        self.assertEqual(self.done(b, ask('285821234*'))['total'], 4)
        self.assertEqual(self.done(b, ask('*858212346'))['searched'], '2858212346')  # the only one: opened at once


if __name__ == '__main__':
    import unittest
    unittest.main()
