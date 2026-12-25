"""Tickets open in several subnominals, conjunction tickets, and conjunction proposals in reconciliation."""
from contextlib import closing

from openpyxl import load_workbook

import offsets
import open_checks
import operations
import pool
import reopen
import tickets
from testkit import Home, MONTH


class Checks(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692', 'M200')

    def rows(self, kind, sub=''):
        return open_checks.run(self.home, kind, sub)['rows']

    def test_only_open_lines_of_several_subnominals(self):
        self.item('0000000001', '50'); self.item('176-0000000001', '-50', 'M692')  # nets to zero
        self.item('0000000002', '50'); self.item('0000000002', '-20', 'M692', 'pending')
        self.item('0000000003', '50'); self.item('0000000003', '-50', 'M692', 'offset')  # one side is offset
        self.item('ABC', '1'); self.item('ABC', '-0.50', 'M200')
        self.assertEqual([(r[0], r[1], r[4], r[5]) for r in self.rows('inter')], [('0000000001', 'M164, M692', '0.00', 'Nets to zero'), ('ABC', 'M164, M200', '0.50', 'Within AED 1.00'), ('0000000002', 'M164, M692', '30.00', 'Open balance')])
        self.assertEqual([r[0] for r in self.rows('inter', 'm200')], ['ABC'])

    def test_reissued_tickets_count_as_one(self):
        path = self.home / 'r.csv'; path.write_text('ORIGINAL TICKET,REISSUED TICKET\n1760000000001,1760000000501\n')
        tickets.upload(self.home, path, MONTH)
        self.item('0000000001', '50'); self.item('1760000000501', '-50', 'M692')
        self.assertEqual([(r[0], r[2], r[4]) for r in self.rows('inter')], [('1760000000001', 2, '0.00')])

    def test_register_without_airline_codes(self):
        path = self.home / 'r.csv'; path.write_text('ORIGINAL TICKET,REISSUED TICKET\n2850000001,2850000501\n')
        tickets.upload(self.home, path, MONTH)
        self.item('2850000001', '50'); self.item('1762850000501', '-50', 'M692')
        self.assertEqual([(r[0], r[2], r[4]) for r in self.rows('inter')], [('2850000001', 2, '0.00')])
        self.assertEqual([r[2] for r in operations.search(self.home, dict(sub='M692', doc='2850000501'))['rows']], ['1762850000501'])

    def test_a_ticket_is_the_same_however_it_is_written(self):
        """Among many lines the tickets are compared as numbers; one with a space or a line break around it is still found."""
        for i, (a, b) in enumerate((('0000000001', ' 0000000001'), ('176-0000000002', '1760000000002 '), ('0000000003', '\t235-0000000003\n'), ('A 1', 'A 1'), ('28-2100000004', '2821000000 04'), ('two\nlines', 'two\nlines'), ('two', 'lines'))):
            self.item(a, '7.10'); self.item(b, '-7.10', 'M692')
        self.assertEqual(sorted(r[0] for r in self.rows('inter')), ['0000000001', '0000000002', '0000000003', 'A 1', 'two\nlines'])
        self.item(' 0000000051', '3'); self.item('235-0000000052\n', '-3'); self.item('1760000000053', '3')
        self.assertEqual([(r[0], r[1]) for r in self.rows('conjunction') if '000005' in r[0]], [(' 0000000051', '235-0000000052\n')])
        self.item('0000000001', '1', branch='Exchange Impact'); self.item('0000000061', '1', branch='Exchange Impact'); self.item('0000000061', '1', 'M692')
        self.assertEqual(sorted(r[0] for r in self.rows('inter')), ['0000000001', '0000000002', '0000000003', 'A 1', 'two\nlines'])

    def test_conjunction_pairs(self):
        self.item('1760000000001', '80'); self.item('0000000002', '-80', branch='CCD')
        self.item('1760000000011', '80'); self.item('2350000000012', '-80')  # other airline
        self.item('0000000021', '80'); self.item('0000000022', '80')  # same sign
        self.item('0000000031', '80'); self.item('0000000032', '-79.50', 'M692')
        got = self.rows('conjunction')
        self.assertEqual([(r[0], r[1], r[2], r[6], r[11]) for r in got], [('1760000000001', '0000000002', 'M164', '0.00', 'Nets to zero'), ('0000000031', '0000000032', 'M164 and M692', '0.50', 'Within AED 1.00, different subnominals')])
        self.item('0000000041', '7'); self.item('0000000042', '-7', tag='Refund')
        self.assertEqual(self.rows('conjunction')[0][11], 'Nets to zero, a Sale with a Refund')
        self.assertEqual(open_checks.run(self.home, 'conjunction', '', 0, 10)['ready'], 1)
        out = self.home / 'c.xlsx'; open_checks.export(self.home, '', out)
        w = load_workbook(out); self.assertEqual(w['Lines - conjunction'].max_row, 7); w.close()
        with self.assertRaisesRegex(ValueError, 'listed check'):
            open_checks.run(self.home, 'other')

    def test_conjunction_pairs_with_their_fc(self):
        self.item('0000000001', '367.25', ccy='USD', fc='100.00'); self.item('0000000002', '-300.00', ccy='USD', fc='-81.69'); self.item('0000000002', '-60.00', ccy='usd ', fc='-16.34')
        self.item('0000000011', '400.00', ccy='EUR', fc='100.00'); self.item('0000000012', '-300.00', ccy='EUR', fc='-75.00'); self.item('0000000012', '-20.00', ccy='USD', fc='-5.45')
        self.item('0000000021', '1500.00', ccy='EUR', fc='1375.00'); self.item('0000000022', '-1000.00', ccy='AED', fc='-1000.00')
        self.item('0000000031', '5000.00', ccy='USD', fc=''); self.item('0000000032', '-1.00', ccy='USD', fc='-0.27')
        money = lambda rows: [tuple(r[4:11]) for r in rows]
        want = [('367.25', '-360.00', '7.25', 'USD', '100.00', '-98.03', '1.97'), ('400.00', '-320.00', '80.00', 'EUR, USD', 'EUR 100.00', 'EUR -75.00 + USD -5.45', ''),
                ('1500.00', '-1000.00', '500.00', 'AED, EUR', 'EUR 1,375.00', 'AED -1,000.00', ''), ('5000.00', '-1.00', '4999.00', 'USD', '', '-0.27', '')]
        self.assertEqual(money(self.rows('conjunction')), want)
        out = self.home / 'c.xlsx'; open_checks.export(self.home, '', out, ('conjunction',))
        w = load_workbook(out)
        shown = [r[4:11] for r in w['Conjunction tickets'].iter_rows(min_row=2, max_row=5, values_only=True)]
        self.assertEqual(shown[0], (367.25, -360, 7.25, 'USD', 100, -98.03, 1.97)); self.assertEqual(shown[1], (400, -320, 80, 'EUR, USD', 'EUR 100.00', 'EUR -75.00 + USD -5.45', None))
        self.assertEqual([r[9:12] for r in w['Lines - conjunction'].iter_rows(min_row=1, max_row=3, values_only=True)], [('Currency', 'Entered value', 'Accounted AED'), ('USD', 100, 367.25), ('USD', -81.69, -300)]); w.close()

    def test_conjunction_proposals_are_approved_and_reopened(self):
        self.item('0000000001', '80'); self.item('0000000002', '-79.99', branch='CCD')
        self.item('0000000004', '10'); self.item('0000000005', '-10', branch='CCD', tag='Refund')  # a sale and a refund
        self.item('0000000007', '9'); self.item('0000000007', '-9', branch='CCD'); self.item('0000000008', '-9', branch='CCD')  # nets alone
        r = offsets.generate(self.home, 'M164', '0.01', 'exchange', 'conjunction')
        self.assertEqual((r['auto'], r['proposed'], r['mixed']), (0, 1, 1))
        row = offsets.listing(self.home, 'proposals', 'M164', 0, 10)['rows'][0]
        self.assertIn('0000000001 + 0000000002', row)
        self.assertEqual(offsets.detail(self.home, row[0], 0, 10)['total'], 2)
        offsets.approve(self.home, row[0], 'exchange', 'Conjunction ticket', {'M164'})
        self.assertEqual(self.sql("SELECT doc FROM item WHERE state='offset' ORDER BY id"), [('0000000001',), ('0000000002',)])
        self.assertEqual(self.sql("SELECT aed FROM item WHERE branch='Exchange Impact'"), [('0.01',)])
        case = offsets.listing(self.home, 'offsets', 'M164', 0, 10)['rows'][0]
        key = next(x for x in case if '/G' in str(x)) if any('/G' in str(x) for x in case) else case[0]
        seen = reopen.reopen(self.home, key, 'me'); reopen.reopen(self.home, key, 'me', None, seen['proof'], 'No pair')
        self.assertEqual(self.sql("SELECT count(*) FROM item WHERE state='offset'"), [(0,)])

    def test_a_changed_pair_is_not_approved(self):
        self.item('0000000001', '80'); uid = self.item('0000000002', '-80', branch='CCD')
        offsets.generate(self.home, 'M164', '0', 'no-line', 'conjunction')
        key = offsets.listing(self.home, 'proposals', 'M164', 0, 10)['rows'][0][0]
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET doc='0000000099' WHERE line_uid=?", (uid,))
        with self.assertRaisesRegex(ValueError, 'changed'):
            offsets.approve(self.home, key, 'no-line', 'x', None)

    def test_manual_search_with_conjunction_tickets(self):
        for doc in ('0000000001', '1760000000002', '0000000003', '0000000005'):
            self.item(doc, '1')
        q = dict(sub='M164', doc='176-0000000002')
        self.assertEqual(len(operations.search(self.home, q)['rows']), 1)
        self.assertEqual(len(operations.search(self.home, q | dict(conjunction='1'))['rows']), 3)
        with self.assertRaisesRegex(ValueError, '10- or 13-digit'):
            operations.search(self.home, dict(sub='M164', doc='ABC', conjunction='1'))
