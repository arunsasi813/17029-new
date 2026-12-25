"""Reports saved as on a date: what a copy keeps, opening it, comparing it, and removing it."""
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

import accounts
import dated
import datastore
import offsets
import reports
import split
import tagging
from testkit import App, Home


class Saved(Home):
    def setUp(self):
        super().setUp()
        self.scope('M692', 'M164')
        self.save("UPDATE scope SET balance='69.50' WHERE sub='M692'")
        accounts.add_remarks(self.home, ['Pending with bank', 'With RAF'], 'boss')
        self.a, self.b, self.c = self.item('2858212345', '110', 'M692', ccy='USD', fc='29.95'), self.item('2858212346', '-40.50', 'M692', inv='395099/26-27'), self.item('0000000009', '7', 'M164')
        reports.save_line(self.home, self.a, 0, {'comment': 'Asked, "bank"\nsecond line, with comma', 'remarks': 'Pending with bank'})
        self.box = tempfile.TemporaryDirectory(); self.addCleanup(self.box.cleanup)

    def keep(self, **q):
        return dated.save(self.home, q, 'tester')['id']

    def read(self, q):
        return dated.read(self.home, q, self.box.name)

    def differences(self, then, now=dated.NOW, **q):
        found = dated.compare(self.home, then, now, self.box.name)
        return found, {k: dated.changes(self.home, self.box.name, dict(q, kind=k))['rows'] for k in dated.CHANGE}

    def test_a_copy_does_not_change_with_the_pool(self):
        done = dated.save(self.home, dict(day='2026-11-30', title='Month end  November', note='Signed off'), r'CORP\x')
        self.assertEqual((done['id'], done['title'], done['lines'], done['aed']), ('R00001', 'Month end November', 3, '76.50'))
        reports.save_line(self.home, self.a, 1, {'comment': 'Now other', 'remarks': 'With RAF'}); self.item('5', '1', 'M692')
        x = self.read(dict(id='r00001', view='lines', sub='m692', size=10))
        self.assertEqual((x['total'], x['shown_aed'], x['day'], x['headers'][:5]), (2, '69.50', '2026-11-30', ('Line ID', 'Subnominal', 'Period', 'Document', 'Invoice')))
        row = dict(zip(x['headers'], x['rows'][0]))
        self.assertEqual([row[k] for k in ('Line ID', 'Accounted AED', 'Comment', 'Final remarks', 'Currency', 'Entered Value', 'Ageing bucket', 'State')],
                         [self.a, '110.00', 'Asked, "bank"\nsecond line, with comma', 'Pending with bank', 'USD', '29.95', 'Up to 3 months', 'open'])
        self.assertEqual(self.read(dict(id='R00001'))['rows'][0][:4], ['M164', '0.00', 1, '7.00'])
        self.assertEqual(self.read(dict(id='R00001', view='remarks'))['rows'], [['M164', '2026-09', '(Blank)', 1, '7.00'], ['M692', '2026-09', '(Blank)', 1, '-40.50'], ['M692', '2026-09', 'Pending with bank', 1, '110.00']])
        for q, n in ((dict(doc='176-2858212345'), 1), (dict(doc='28582%'), 2), (dict(doc='395099/%'), 1), (dict(remark='pending with BANK'), 1), (dict(remark='(Blank)'), 2), (dict(bucket='Up to 3 months'), 3), (dict(doc='77'), 0)):
            self.assertEqual(self.read(dict(q, id='R00001', view='lines'))['total'], n, q)
        self.assertEqual(dated.listing(self.home)['rows'][0][:6], ['R00001', '2026-11-30', 'Month end November', 'All', 3, '76.50'])

    def test_ageing_is_as_on_the_date(self):
        self.keep(day='2027-01-31', age_mode='detailed'); self.keep(day='2026-10-01', sub='M692')
        self.assertEqual([r[1:3] for r in self.read(dict(id='R00001', view='ageing'))['rows']], [['Over 3 to 6 months', 1], ['Over 3 to 6 months', 2]])
        self.assertEqual([r[:2] for r in self.read(dict(id='R00002', view='ageing'))['rows']], [['M692', 'Up to 3 months']])
        for q, why in ((dict(day='30/11/2026'), 'YYYY-MM-DD'), (dict(sub='M1'), 'no Exception Pool'), (dict(title='x' * 81), 'at most 80')):
            with self.assertRaisesRegex(ValueError, why):
                self.keep(**q)
        self.assertEqual(self.sql('SELECT count(*) FROM report_copy'), [(2,)]); self.assertEqual(len(list((self.home / dated.AREA).iterdir())), 2)

    def test_what_changed_since(self):
        one = self.keep(day='2026-11-30')
        new = self.item('2858212346', '40.50', 'M692'); offsets.generate(self.home, 'M692', '0', 'exchange')
        reports.save_line(self.home, self.a, 1, {'remarks': 'With RAF'}); tagging.give(self.home, [self.c], dict(account='RAF'), 'tester')
        late = self.item('2858212399', '3', 'M164')
        found, rows = self.differences(one)
        self.assertEqual(found['rows'], [['M164', 1, '7.00', 0, '0.00', 1, '3.00', 0, '0.00', 2, '10.00', 1], ['M692', 2, '69.50', 1, '-40.50', 0, '0.00', 0, '0.00', 1, '110.00', 1], ['Total', 3, '76.50', 1, '-40.50', 1, '3.00', 0, '0.00', 3, '120.00', 2]])
        self.assertEqual(found['remark_rows'], [['(Blank)', 2, '-33.50', 1, '3.00', '36.50'], ['Pending with bank', 1, '110.00', 0, '0.00', '-110.00'], ['Reviewed entry to be generated', 0, '0.00', 1, '7.00', '7.00'], ['With RAF', 0, '0.00', 1, '110.00', '110.00']])
        self.assertEqual([r[0] for r in rows['new']], [late])
        self.assertEqual([(r[0], r[5]) for r in rows['cleared']], [(self.b, '-40.50')]); self.assertRegex(rows['cleared'][0][-1], r'^Offset 000001 on \d{4}-\d\d-\d\d$')
        self.assertEqual([(r[0], r[6], r[7], r[11]) for r in rows['changed']], [(self.c, '', 'Reviewed entry to be generated', 'RAF'), (self.a, 'Pending with bank', 'With RAF', '')])
        # The same against a second copy, given in any order; a line that came and went in between is in neither.
        two = self.keep(day='2026-12-31')
        split.split(self.home, self.a, [dict(aed='100'), dict(aed='10')], 'Two cases', 'tester')
        again, _ = self.differences(two, one); self.assertEqual((again['rows'], again['then']['id']), (found['rows'], one)); self.assertNotIn(new, str(again))
        self.assertEqual(self.differences(two)[1]['cleared'][0][-1], 'Split into parts')
        with self.assertRaisesRegex(ValueError, 'two different'):
            dated.compare(self.home, one, one, self.box.name)
        path = self.home / 'changes.xlsx'; found = dated.compare(self.home, one, two, self.box.name); dated.export_changes(self.home, self.box.name, found, path)
        self.assertEqual(load_workbook(path)['Changed lines'].max_row, 3)

    def test_excel_file_and_removal(self):
        one = self.keep(day='2026-11-30', title='Month end')
        path = self.home / 'copy.xlsx'; self.assertEqual(dated.export(self.home, one, path, self.box.name), 'copy.xlsx')
        wb = load_workbook(path)
        self.assertEqual(set(wb.sheetnames) - {'Summary', 'Cover', 'Contents'} >= {'Monthly by Final remarks', 'Reconciliation Summary', 'Ageing Summary', 'Open Items', 'Report Basis'}, True, wb.sheetnames)
        self.assertEqual([c.value for c in wb['Open Items'][3]][:2], [self.a, 'M692']); self.assertEqual(wb['Open Items']['J3'].value, 110)
        dated.remove(self.home, one, 'Saved twice', 'boss')
        self.assertEqual((dated.listing(self.home)['rows'], list((self.home / dated.AREA).iterdir())), ([], []))
        with self.assertRaisesRegex(ValueError, 'was removed: Saved twice'):
            self.read(dict(id=one))

    def test_files_of_an_earlier_version_are_put_in_order(self):
        # Each file is in order, but the documents of one can lie between those of another.
        line = lambda uid, sub, doc: tuple({'uid': uid, 'sub': sub, 'doc': doc, 'aed': Decimal('1.00')}.get(k, '') if k not in ('fc', 'gl', 'later_period') else None for k, _ in dated.COLUMNS)
        paths = [dated.write_lines(iter(rows), Path(self.box.name, name))[0][0][0] for name, rows in (
            ('a', [line('L3', 'M164', '10'), line('L1', 'M692', '1'), line('L2', 'M692', '3')]), ('b', [line('L5', 'M164', '09'), line('L4', 'M692', '1'), line('L6', 'M692', 'é')])) if not Path(self.box.name, name).mkdir()]
        with datastore.duck() as db:
            self.assertEqual([r[0] for r in dated._in_order(db, paths)], ['L5', 'L3', 'L1', 'L4', 'L2', 'L6'])

    def test_an_empty_pool_and_files_in_parts(self):
        self.save("DELETE FROM item"); self.keep(); self.assertEqual(self.read(dict(id='R00001', view='lines'))['total'], 0)
        for n in range(7):
            self.item(str(n), '1', 'M692')
        part, dated.PART = dated.PART, 3; self.addCleanup(setattr, dated, 'PART', part)
        self.keep(); self.assertEqual(self.sql("SELECT json_array_length(files),lines FROM report_copy WHERE id='R00002'"), [(3, 7)])
        self.assertEqual(self.differences('R00001', 'R00002')[0]['count'], dict(new=7, cleared=0, changed=0))
        name = next((self.home / dated.AREA).glob('*-2.parquet')); name.unlink()
        with self.assertRaisesRegex(ValueError, 'cannot be read'):
            self.read(dict(id='R00002', view='lines'))


class Screens(App):
    def setUp(self):
        super().setUp()
        self.scope('M692'); self.a = self.item('2858212345', '110', 'M692')

    def test_the_operations(self):
        done = self.op('dated-save', day='2026-11-30', title='Month end'); self.assertEqual((done['id'], done['lines']), ('R00001', 1))
        self.assertEqual(self.op('dated-list')['rows'][0][0], 'R00001')
        self.assertEqual(self.op('dated-read', id='R00001', view='lines')['total'], 1)
        self.picks(self.home / 'copy.xlsx'); self.assertEqual(self.op('dated-export', id='R00001'), 'copy.xlsx')
        self.refused('Compare the two reports', 'dated-changes', kind='new')
        self.item('7', '1', 'M692'); self.assertEqual(self.op('dated-compare', then='R00001')['count']['new'], 1)
        self.assertEqual(self.op('dated-changes', kind='new')['rows'][0][3], '7')
        self.picks(self.home / 'changes.xlsx'); self.assertEqual(self.op('dated-changes-export'), 'changes.xlsx')
        self.refused('reason', 'dated-remove', id='R00001'); self.assertEqual(self.op('dated-remove', id='R00001', reason='Saved twice')['id'], 'R00001')
        self.refused('was removed', 'dated-compare', then='R00001')


if __name__ == '__main__':
    unittest.main()
