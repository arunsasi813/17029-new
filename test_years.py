"""Workspaces whose financial year an earlier version closed: what they have, the closed year refusing changes, and taking the closing back."""
import json
import sqlite3
import unittest
from contextlib import closing

from openpyxl import Workbook

import archive
import datastore
import engine as e
import linefiles
import offsets
import order_codes
import pool
import report_builder
import testkit_years as kit
import tickets
import years
from testkit import Home

END = '2027-03'


class Calendar(unittest.TestCase):
    def test_from_april_to_march(self):
        self.assertEqual([years.of_month(m) for m in ('2026-04', '2026-12', '2027-01', '2027-03', '2027-04')], [2026, 2026, 2026, 2026, 2027])
        self.assertEqual((years.label(2026), years.label(2099), years.first(2026), years.last(2026)), ('2026-27', '2099-00', '2026-04', '2027-03'))
        self.assertEqual((years.parse('FY 2026-27'), kit.back('2027-03', 0), kit.back('2027-03', 11), kit.back('2027-03', 3)), (2026, '2027-03', '2026-04', '2026-12'))
        for wrong in ('2026-28', '2026', '', 'x'):
            self.assertRaises(ValueError, years.parse, wrong)


class Year(Home):
    """A workspace at the end of March 2027 with something of everything."""
    def setUp(self):
        super().setUp()
        self.addCleanup(datastore._earlier.clear)
        self.scope('M164', 'M205', last=END)
        self.a = self.item('2858000001', '100', period='2026-05', inv='A1')
        self.b = self.item('2858000002', '-30', period=END)
        self.done = [self.item('2858000003', x, period='2026-06') for x in ('50', '-50')]
        self.c = self.item('2858000009', '7.25', 'M205', period='2026-04')
        self.wait = self.item('', '40', 'M205', 'pending', 'Receivables', inv='INV9', period='2026-08')
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET comment='seen',remarks='LG' WHERE line_uid=?", (self.a,))
            order_codes.put(c, {self.a: 'OC1', self.done[0]: 'GONE'}, 'ana', 'x')
        offsets.generate(self.home, 'M164', '0', 'no-line')
        self.links = {}
        for month, (old, new) in {'2026-04': ('2858000100', '2858000101'), '2027-02': ('2858000200', '2858000001')}.items():
            f = self.home / f'r{month}.csv'
            f.write_text(f'ORIGINAL TICKET,REISSUED TICKET\n{old},{new}\n')
            tickets.upload(self.home, f, month, 'ana')
        for month in ('2026-04', '2026-12', '2027-01', '2027-03', '2027-04'):
            f = self.home / f'p{month}.csv'
            f.write_text(f'Ticket,Amount\n2859{month.replace("-", "")},5\n')
        self.table('CCD', '2026-06', [self.ccd_line('2858600001', '30.00', period='2026-06')])
        self.table('CCD', '2027-03', [self.ccd_line('2858600002', '25.50', inv='395100/26-27', period='2027-03')])
        self.table('OF', '2027-02', [self.of('Spreadsheet', '1', '2027-02')])
        self.table('OF', '2027-04', [self.of('Spreadsheet', '9', '2027-04')])

    def ready(self, **values):
        kit.set_up(self.home, '2026-27', 'start', 'boss')
        kit.balance(self.home, {'M164': '70', 'M205': '47.25', **values}, END)

    def close(self, given=None, **q):
        entry = kit.close(self.home, self.home, json.dumps(given or {}), 'CLOSE 2026-27', 'audited', 'boss', **q)
        self.new = years.place(self.home, entry)
        found = years.read(self.home)
        datastore.follow(self.new, years.before(self.home, found, found[-1]))
        return entry

    def rows(self, home, query, *args):
        with closing(pool.db(home)) as c:
            return [tuple(r) for r in c.execute(query, args)]


class Closing(Year):
    def test_no_month_waits_for_a_closing(self):
        """A workspace that was told its year by an earlier version takes the months after March like any other."""
        kit.set_up(self.home, '2026-27', 'x', 'boss')
        with closing(pool.db(self.home)) as c:
            self.assertEqual(years.year_of(c), 2026)
        import opening_parts
        opening_parts.register(self.home, 'M310', '2027-05', '12', 'ana')
        self.assertEqual(self.rows(self.home, "SELECT last FROM scope WHERE sub='M310'"), [('2027-05',)])

    def test_the_open_lines_go_over_as_they_are(self):
        self.ready()
        entry = self.close()
        self.assertEqual((entry['folder'], [y['folder'] for y in years.read(self.home)], years.current(self.home)), ('FY2027-28', ['', 'FY2027-28'], self.new))
        said = 'SELECT line_uid,sub,period,aed,state,comment,remarks FROM item ORDER BY id'
        self.assertEqual(self.rows(self.new, said), [(self.a, 'M164', '2026-05', '100.00', 'open', 'seen', 'LG'), (self.b, 'M164', END, '-30.00', 'open', '', ''), (self.c, 'M205', '2026-04', '7.25', 'open', '', ''),
                                                     (self.wait, 'M205', '2026-08', '40.00', 'pending', '', '')])
        self.assertEqual(self.rows(self.new, 'SELECT sub,last,active,balance FROM scope ORDER BY sub'), [('M164', END, 1, '70.00'), ('M205', END, 1, '47.25')])
        self.assertEqual(self.rows(self.new, 'SELECT line_uid,code FROM order_code'), [(self.a, 'OC1')])
        with closing(pool.db(self.new)) as c:
            self.assertEqual((years.year_of(c), years.is_closed(c), c.execute('PRAGMA foreign_key_check').fetchall()), (2027, False, []))
            for table in kit.EMPTY:
                if table != 'opening_history' and years._has(c, table):
                    self.assertEqual(c.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0, table)
            import of_gap
            self.assertTrue(all(x['closing'] == x['open'] and not x['unexplained'] for x in of_gap.figures(c).values()))
        # New lines are numbered after all that ever were.
        with closing(pool.db(self.new)) as c, c:
            i = pool.insert(c, 'M164', '2027-04', 'SLP', '1', '', '', 'AED', None, '1', 'x', 1, 'open')
            uid = c.execute('SELECT line_uid FROM item WHERE id=?', (i,)).fetchone()[0]
        self.assertGreater(uid, max(r[0] for r in self.rows(self.home, 'SELECT line_uid FROM item')))
        self.assertGreater(i, max(r[0] for r in self.rows(self.home, 'SELECT id FROM item')))
        import opening_control
        x = opening_control.dashboard(self.new)
        self.assertEqual([(r['sub'], r['rows'], r['difference'], r['editable'], r['carried']) for r in x], [('M164', 2, '0.00', 0, True), ('M205', 2, '0.00', 0, True)])
        self.assertIn('closing of the year before', pool.opening_status(self.new, 'M164')['reason'])
        with closing(report_builder.connection(self.new)) as c:
            _, frm, where, *_ = report_builder.MODELS['opening_lines']
            self.assertEqual(c.execute(f'SELECT count(*) FROM {frm} WHERE {where}').fetchone()[0], 4)

    def test_a_closed_year_refuses_every_change(self):
        self.ready()
        self.close()
        for home, what in ((self.home, "UPDATE item SET comment='x'"), (self.home, 'DELETE FROM scope'), (self.home, "INSERT INTO remark VALUES('x','x',1,1)")):
            with closing(pool.db(home)) as c, self.assertRaisesRegex(sqlite3.IntegrityError, 'FY 2026-27 is closed'):
                c.execute(what)
        with closing(e.db(self.home)) as c, self.assertRaisesRegex(sqlite3.IntegrityError, 'FY 2026-27 is closed'):
            c.execute('DELETE FROM files')
        import reports
        with self.assertRaises(sqlite3.IntegrityError):
            reports.save_line(self.home, self.a, 0, dict(comment='late'))
        with closing(pool.db(self.new)) as c, c:
            c.execute("UPDATE item SET comment='x'")
        # What it shows stays: the reconciliation is there with its lines.
        self.assertEqual(len(offsets.listing(self.home, 'offsets', '', 0, 25)['rows']), 1)
        self.assertEqual(offsets.listing(self.new, 'offsets', '', 0, 25)['rows'], [])

    def test_registers_of_the_chosen_months_are_read_where_they_are(self):
        self.ready()
        self.close({'Reissue': '2', 'CCD': 'all'})
        self.assertFalse((self.new / 'lines').exists())
        with closing(pool.db(self.new)) as c, linefiles.Lines(self.new, pool=c) as files:
            self.assertEqual(files.view('ticket_link').execute('SELECT original,reissued FROM ticket_link').fetchall(), [('2858000200', '2858000001')])
        with linefiles.Lines(self.new) as files:
            self.assertEqual(files.view('ccd').execute('SELECT doc FROM ccd ORDER BY doc').fetchall(), [('2858600001',), ('2858600002',)])
        with closing(e.db(self.new)) as c:
            import intake
            self.assertEqual({(r['role'], r['coverage']) for r in intake.records(c)}, {('CCD', '2026-06'), ('CCD', '2027-03'), ('OF', '2027-04')})
        self.assertEqual(archive.months(self.new), {'Reissue': ['2026-04'], 'OF': ['2027-02']})
        # For one run an earlier month is read as well.
        self.assertEqual(years.periods(self.new, ['Reissue', 'LG']), {'Reissue': [['2026-04', 1]]})
        with years.reading(self.new, '{"Reissue":["2026-04"]}') as said, linefiles.Lines(self.new) as files:
            self.assertEqual(files.view('ticket_link').execute('SELECT count(*) FROM ticket_link').fetchone()[0], 2)
            self.assertEqual(said, 'Read for this run too: Reissue Pool of 2026-04.')
        with linefiles.Lines(self.new) as files:
            self.assertEqual(files.view('ticket_link').execute('SELECT count(*) FROM ticket_link').fetchone()[0], 1)
        for wrong in ('{"Reissue":["2025-01"]}', '{"X":[]}', '[', '{"LG":["2026-04"]}'):
            with self.assertRaises(ValueError), years.reading(self.new, wrong):
                pass
        # Brought back for good, and a new file beside those of the year before.
        archive.move(self.new, {'Reissue': ['2026-04']}, 'needed', 'boss', False)
        f = self.home / 'n.csv'; f.write_text('ORIGINAL TICKET,REISSUED TICKET\n2858000300,2858000301\n')
        tickets.upload(self.new, f, '2027-04', 'ana')
        with linefiles.Lines(self.new) as files:
            self.assertEqual(files.view('ticket_link').execute('SELECT count(*) FROM ticket_link').fetchone()[0], 3)
        with linefiles.Lines(self.home) as files:
            self.assertEqual(files.view('ticket_link').execute('SELECT count(*) FROM ticket_link').fetchone()[0], 2)

    def test_an_interrupted_closing_is_opened_again(self):
        self.ready()
        kit._flag(self.home, 2026, 'boss', lambda label, fn: fn())
        with closing(pool.db(self.home)) as c, self.assertRaisesRegex(sqlite3.IntegrityError, 'is closed'):
            c.execute('DELETE FROM scope')
        years.mend(self.home, 'power cut', 'boss')
        with closing(pool.db(self.home)) as c:
            self.assertFalse(years.is_closed(c))
        self.assertRaises(ValueError, years.mend, self.home, 'again', 'boss')
        self.close()

    def test_deleted_and_closed_again(self):
        self.ready()
        self.close()
        with closing(pool.db(self.new)) as c, c:
            pool.insert(c, 'M164', '2027-04', 'SLP', '1', '', '', 'AED', None, '1', 'x', 1, 'open')
        self.assertEqual(years.lost(self.new), (2027, {'lines added to the pool': 1}))
        with self.assertRaisesRegex(ValueError, 'Type DELETE 2027-28'):
            years.undo(self.home, self.new, self.home, 'yes', 'x', 'boss')
        done = years.undo(self.home, self.new, self.home, 'DELETE 2027-28', 'one more item', 'boss')
        self.assertTrue((self.home / 'backups' / done['name']).is_file())
        import shutil
        shutil.rmtree(done['folder'])
        self.assertEqual((years.read(self.home), years.current(self.home)), ([], self.home))
        late = self.item('2858000077', '5', period=END)
        kit.balance(self.home, {'M164': '75'}, END)
        self.close()
        self.assertIn((late, '5.00'), self.rows(self.new, 'SELECT line_uid,aed FROM item'))
        self.assertEqual(self.rows(self.new, "SELECT balance FROM scope WHERE sub='M164'"), [('75.00',)])

    def test_two_closings_in_a_row(self):
        self.ready()
        self.close({'Reissue': '2'})  # April 2026 is set aside, and used again after the next closing, which goes back two years
        self.assertEqual(archive.months(self.new)['Reissue'], ['2026-04'])
        kit.balance(self.new, {'M164': '70', 'M205': '47.25'}, '2028-03')
        entry = kit.close(self.new, self.home, '{"Reissue":"24"}', 'CLOSE 2027-28', 'again', 'boss')
        found, third = years.read(self.home), self.home / 'FY2028-29'
        self.assertEqual((entry['folder'], [y['year'] for y in found]), ('FY2028-29', [2026, 2027, 2028]))
        datastore.follow(third, years.before(self.home, found, found[-1]))
        self.assertEqual(datastore.earlier(third), [self.home / 'FY2027-28', self.home])
        with linefiles.Lines(third) as files:
            self.assertEqual(files.view('ticket_link').execute('SELECT count(*) FROM ticket_link').fetchone()[0], 2)
        self.assertEqual(archive.months(third).get('Reissue'), None)
        self.assertEqual(len(self.rows(third, 'SELECT 1 FROM item')), 4)

    def test_ages_of_a_closed_year_are_those_of_its_last_day(self):
        from unittest import mock
        import dashboard, reports
        self.ready()
        self.close({})
        class Later(years.date):
            @classmethod
            def today(cls):
                return cls(2027, 11, 5)
        with mock.patch('years.date', Later):
            self.assertEqual((dashboard.read(self.home, {})['today'], dashboard.read(self.new, {})['today']), ('2027-03-31', '2027-11-05'))
            self.assertEqual((reports.summary(self.home, '')['day'], reports.summary(self.new, '')['day']), ('2027-03-31', '2027-11-05'))


class Lines(Year):
    def test_what_is_left_of_an_invoice_knows_its_documents(self):
        import receivables
        receivables.split_off(self.home, self.wait, [dict(doc='2858000061', aed='15')], 'x', '', 'ana')
        self.ready()
        self.close()
        rest = self.rows(self.new, "SELECT line_uid,aed,parent FROM item WHERE state='pending'")
        self.assertEqual(rest[0][1:], ('25.00', None))
        path = self.home / 'ar.xlsx'
        b = Workbook(); b.active.append(['Invoice/Credit Note', 'Billing Currency', 'Document Number', 'Billed Amount'])
        for doc, v in (('2858000061', 15), ('2858000062', 25)):
            b.active.append(['INV9', 'AED', doc, v])
        b.save(path)
        self.assertEqual(pool.clear(self.new, path)['split'], 1)
        self.assertEqual(self.rows(self.new, "SELECT doc,aed FROM item WHERE doc LIKE '28580000%' AND branch='Receivables' ORDER BY doc"), [('2858000061', '15.00'), ('2858000062', '25.00')])


if __name__ == '__main__':
    unittest.main()
