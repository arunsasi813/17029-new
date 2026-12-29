import hashlib
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from openpyxl import Workbook, load_workbook

import datastore
import emd
import engine as e
import lookup
import offsets
import rates
import related
import ticket360
import tickets
import workspace
from testkit import put_lines


def digest(home):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(home).glob('*.sqlite'))}


class Reading(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.dir = Path(d.name)

    def test_pasted_cells_from_excel(self):
        data = lookup.read_text('Doc no\tAmount\n176-2858263650\t1,250.50\n\n  000123 \t(5.00)\n')
        self.assertEqual(data['headers'], ['Doc no', 'Amount'])
        self.assertEqual(data['rows'], [['176-2858263650', '1,250.50'], ['000123', '(5.00)']])
        one = lookup.read_text('A1\nA2\nA1\n', header=False)
        self.assertEqual((one['headers'], len(one['rows'])), (['Value'], 3))
        self.assertEqual(lookup.read_text('a;b\n1;2', sep='semicolon')['headers'], ['a', 'b'])
        dup = lookup.read_text('Doc\tDoc\t\n1\t2\t3')
        self.assertEqual(dup['headers'], ['Doc', 'Doc (2)', 'Column 3'])
        with self.assertRaisesRegex(ValueError, 'No values'):
            lookup.read_text('Doc\n')

    def test_workbook_numbers_dates_and_csv(self):
        p = self.dir / 'list.xlsx'; w = Workbook(); s = w.active; s.title = 'First'
        s.append(['Ticket', 'Amount', 'Date']); s.append([1762858263650, 12.5, __import__('datetime').date(2026, 9, 30)])
        s.append([None, None, None]); s.append(['=1+1', 0.1 + 0.2, None])
        w.create_sheet('Second').append(['Other']); w['Second'].append(['x']); w.save(p)
        data = lookup.read_file(p)
        self.assertEqual((data['sheet'], data['sheets']), ('First', ['First', 'Second']))
        # A formula reads as the value Excel saved with it (none here, as openpyxl never calculates).
        self.assertEqual(data['rows'], [['1762858263650', '12.5', '2026-09-30'], ['', '0.3', '']])
        self.assertEqual(lookup.read_file(p, 'Second')['rows'], [['x']])
        c = self.dir / 'list.csv'; c.write_text('Doc;Amt\n1;2\n', encoding='utf-8-sig')
        self.assertEqual(lookup.read_file(c)['headers'], ['Doc', 'Amt'])
        with self.assertRaisesRegex(ValueError, 'xlsx'):
            lookup.read_file(self.dir / 'old.xls')

    def test_amounts(self):
        self.assertEqual([lookup._cents(x) for x in ('1,250.505', '(5)', '-0.004', 'abc', '', None, 7, 2.5)],
                         [125051, -500, 0, None, None, None, 700, 250])
        self.assertEqual(lookup._compare('100', '20.00'), 1)
        self.assertEqual(lookup._compare('2026-01', '2026-02'), -1)


class Matching(unittest.TestCase):
    a, b, c = '1762858263649', '1762858263650', '1762858263651'

    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.home = Path(d.name)
        self.actor = workspace.account()
        with closing(workspace.connect(self.home, self.actor)):
            pass
        rf = self.home / 'register.csv'; rf.write_text(f'ORIGINAL TICKET,Document\n{self.a},{self.b}\n{self.a},{self.c}\n')
        tickets.upload(self.home, rf, '2026-09')
        ticket360.upload(self.home, 'LG', self.slp('lg', [{}, {'Account Code': '41008-148', 'Amount in Default Currency': '-1.32'},
                                                          {'Other Reference': '999-2858263650-3'}]), '2026-09', 'tester')
        ticket360.upload(self.home, 'RAF', self.slp('raf', [{'Account Code': '41061', 'Other Reference': '176-2858263651-',
                                                             'Amount in Default Currency': '-3.75'}]), '2026-09', 'tester')
        with closing(e.db(self.home)) as db, db:
            related.paid_schema(db); emd.schema(db); rates.schema(db)
            f = db.execute("INSERT INTO paid_file(period,sha,name,actor) VALUES('2026-09','hash','paid.xlsx','tester')").lastrowid
        put_lines(self.home, 'paid_row', f, [(2, self.a, '20')])
        with closing(offsets.connect(self.home)) as db, db:
            db.execute("INSERT INTO scope(sub,last,active,balance) VALUES('M164','2026-08',1,'5'),('M692','2026-08',1,'0')")
            rows = [('M164', '0002858263649', 'open', 'USD', '5', '18.36', 'L1'), ('M164', self.c, 'offset', 'AED', '5', '5.00', 'L2'),
                    ('M692', '2858263650', 'open', 'USD', '-5', '-18.36', 'L3'), ('M692', '2858263650', 'open', 'EUR', '1', '4.10', 'L4')]
            db.executemany("INSERT INTO item(sub,period,doc,state,ccy,fc,aed,line_uid,comment) VALUES (?,'2026-09',?,?,?,?,?,?,'Agent ABC')", rows)

    def slp(self, name, rows):
        head = sorted(e.SPECS['SLP'][1] | {'Level2 JV Remark'})
        base = {'Reference No': '0101', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Other Reference': '176-2858263650-1',
                'Account Code': '41008-135', 'Currency Code': 'USD', 'Amount': '2', 'Amount in Default Currency': '7.32'}
        path = self.home / (name + '.TXT')
        path.write_text('Report preamble\n' + '|'.join(head) + '\n' + '\n'.join('|'.join((base | r).get(k, '') for k in head) for r in rows))
        return path

    def run_lookup(self, text, q, **kw):
        return lookup.run(self.home, lookup.read_text(text), json.dumps(q), **kw)

    def test_ticket_match_every_line_not_found_and_blank(self):
        before = digest(self.home)
        q = dict(table='all_items', rules=[[dict(field='doc', how='ticket', input='Doc')]], columns=['line_uid', 'sub', 'aed'])
        r = self.run_lookup('Doc\tNote\n2858263649\tx\n28-5826-3650\ty\n999\tz\n\tblank\n', q)
        self.assertEqual(r['headers'], ['Input row', 'Doc', 'Note', 'Result', 'Matching lines', 'Line ID', 'Subnominal', 'Accounted AED'])
        self.assertEqual(r['rows'], [[1, '2858263649', 'x', 'Found', 1, 'L1', 'M164', '18.36'],
                                     [2, '28-5826-3650', 'y', 'Found', 2, 'L3', 'M692', '-18.36'],
                                     [2, '28-5826-3650', 'y', 'Found', 2, 'L4', 'M692', '4.10'],
                                     [3, '999', 'z', 'Not found', 0, '', '', ''],
                                     [4, '', 'blank', 'Blank value', 0, '', '', '']])
        self.assertEqual({k: r['summary'][k] for k in ('rows', 'found', 'not_found', 'blank', 'lines')},
                         dict(rows=4, found=2, not_found=1, blank=1, lines=3))
        self.assertEqual(digest(self.home), before, 'a lookup must not change the workspace')

    def test_and_or_rules_first_match_and_narrowing(self):
        text = 'Doc\tCcy\tAED\n2858263650\tusd\t18.36\n1762858263651\tAED\t6\n'
        q = dict(table='all_items', columns=['line_uid'], mode='first', missing=False,
                 rules=[[dict(field='doc', how='last', input='Doc', n=10), dict(field='ccy', how='same', input='Ccy'),
                         dict(field='aed', how='amount_abs', input='AED')],
                        [dict(field='doc', how='exact', input='Doc'), dict(field='state', how='same', value='offset')]])
        r = self.run_lookup(text, q)
        self.assertEqual([row[:7] for row in r['rows']], [[1, '2858263650', 'usd', '18.36', 'Found', 1, 'Rule 1'],
                                                          [2, '1762858263651', 'AED', '6', 'Found', 1, 'Rule 2']])
        self.assertEqual([row[-1] for row in r['rows']], ['L3', 'L2'])
        self.assertIn('Rule 1: Document ends with the same last 10 characters as column "Doc"', r['rules'][0])
        q['rules'] = [[dict(field='sub', how='same', value='M692'), dict(field='doc', how='same', input='Doc'),
                       dict(field='aed', how='within', input='AED', n='0.5'), dict(field='comment', how='contains', value='abc')]]
        r = self.run_lookup('Doc\tAED\n2858263650\t4.5\n2858263650\t-18\n2858263650\t100\n', q)
        self.assertEqual([(row[0], row[3], row[-1]) for row in r['rows']], [(1, 'Found', 'L4'), (2, 'Found', 'L3')])
        q['rules'] = [[dict(field='doc', how='same', input='Doc'), dict(field='aed', how='differs', input='AED')]]
        q['mode'] = 'all'
        r = self.run_lookup('Doc\tAED\n2858263650\t4.10\n', q)
        self.assertEqual([row[-1] for row in r['rows']], ['L3'])
        q['rules'] = [[dict(field='doc', how='same', input='Doc'), dict(field='period', how='from', value='2026-10')]]
        self.assertEqual(self.run_lookup('Doc\n2858263650\n', q)['rows'], [])

    def test_rule_checks(self):
        cases = [(dict(table='nope'), 'table'),
                 (dict(table='lg', rules=[[dict(field='ticket', how='contains', input='Doc')]], columns=['ticket']), 'at least one condition'),
                 (dict(table='lg', rules=[[dict(field='ticket', how='same', input='Missing')]], columns=['ticket']), 'no column'),
                 (dict(table='lg', rules=[[dict(field='ticket', how='same')]], columns=['ticket']), 'choose a column'),
                 (dict(table='lg', rules=[[dict(field='ticket', how='same', input='Doc'), dict(field='aed', how='within', input='Doc', n='0.001')]],
                       columns=['ticket']), 'tolerance'),
                 (dict(table='lg', rules=[[dict(field='i.raw; DROP', how='same', input='Doc')]], columns=['ticket']), 'field'),
                 (dict(table='lg', rules=[[dict(field='ticket', how='same', input='Doc')]], columns=[]), 'columns')]
        for q, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.run_lookup('Doc\n1\n', q)

    def test_typed_value_is_not_sql(self):
        q = dict(table='all_items', columns=['line_uid'], missing=False,
                 rules=[[dict(field='doc', how='same', input='Doc'), dict(field='comment', how='contains', value="x') OR 1=1 --")]])
        self.assertEqual(self.run_lookup('Doc\n2858263650\n', q)['rows'], [])

    def test_registers_lg_raf_reissue_paid(self):
        lg = self.run_lookup('Ticket\n2858263650\n', dict(table='lg', rules=[[dict(field='ticket', how='same', input='Ticket')]],
                                                          columns=['ticket', 'account', 'aed', 'other_reference', 'source_file']))
        self.assertEqual(sorted(r[-4:-1] for r in lg['rows']), [['41008-135', '7.32', '176-2858263650-1'], ['41008-135', '7.32', '999-2858263650-3'],
                                                                ['41008-148', '-1.32', '176-2858263650-1']])
        raf = self.run_lookup('T\n2858263651\n', dict(table='raf', rules=[[dict(field='ticket', how='ticket', input='T')]], columns=['aed']))
        self.assertEqual(raf['rows'][0][-1], '-3.75')
        re_ = self.run_lookup(f'T\n{self.b}\n{self.c}\n', dict(table='reissue', rules=[[dict(field='reissued', how='same', input='T')]],
                                                              columns=['original']))
        self.assertEqual([r[-1] for r in re_['rows']], [self.a, self.a])
        paid = self.run_lookup(f'T\n{self.a}\n', dict(table='paid', rules=[[dict(field='ticket', how='same', input='T')]],
                                                       columns=['fc', 'source_file', 'period']))
        self.assertEqual(paid['rows'][0][-3:], ['20.00', 'paid.xlsx', '2026-09'])

    def test_every_table_runs(self):
        import short_over
        with self.assertRaisesRegex(ValueError, 'Short / Over open lines has no data'):
            self.run_lookup('V\n1\n', dict(table='short_over', rules=[[dict(field='doc', how='same', input='V')]], columns=['doc']))
        with closing(e.db(self.home)) as db, db:
            short_over.schema(db)
        for t in lookup.catalog()['tables']:
            with self.subTest(table=t['key']):
                q = dict(table=t['key'], rules=[[dict(field=t['default'], how='same', input='V')]], columns=[f['key'] for f in t['fields']])
                r = self.run_lookup('V\nM164\n', q)
                self.assertEqual(r['summary']['rows'], 1)

    def test_export_and_limits(self):
        q = dict(table='all_items', rules=[[dict(field='doc', how='ticket', input='Doc')]], columns=['line_uid', 'aed'])
        dest = self.home / 'out' / 'lookup.xlsx'
        r = self.run_lookup('Doc\n2858263650\n=HYPERLINK("x")\n', q, dest=dest, actor='tester')
        self.assertEqual((r['file'], r['rows']), ('lookup.xlsx', 3))
        w = load_workbook(dest)
        try:
            self.assertEqual(w.sheetnames, ['Report', 'Lookup result', 'Not found', 'Lookup basis'])
            rows = list(w['Lookup result'].values)
            self.assertEqual(rows[1][-1], -18.36)
            self.assertEqual(rows[3][1], '=HYPERLINK("x")')
            self.assertEqual(w['Lookup result'].cell(4, 2).data_type, 's')
            self.assertEqual(list(w['Not found'].values)[1][:3], (2, '=HYPERLINK("x")', 'Not found'))
            basis = dict(r[:2] for r in w['Lookup basis'].values)
            again = lookup.read_file(dest)  # an export of the app used as the list: its Report page is passed over
            self.assertEqual((again['sheet'], again['headers'][0]), ('Lookup result', 'Input row'))
            self.assertEqual((basis['Looked in'], basis['Found'], basis['Run by']), ('Pool lines in any state', 1, 'tester'))
        finally:
            w.close()
        old = lookup.MAX_LINES, lookup.LINES_A_ROW; lookup.MAX_LINES = lookup.LINES_A_ROW = 1
        try:
            with self.assertRaisesRegex(ValueError, 'More than 1 lines'):
                self.run_lookup('Doc\n2858263650\n', q)
            q['mode'] = 'first'
            self.assertEqual(self.run_lookup('Doc\n2858263650\n', q)['rows'][0][2:4], ['Found', 2])
        finally:
            lookup.MAX_LINES, lookup.LINES_A_ROW = old

    def test_saved_setups_and_permissions(self):
        q = dict(table='lg', rules=[[dict(field='ticket', how='same', input='Ticket')]], columns=['ticket'], keep=['Ticket'])
        self.assertEqual(lookup.saved(self.home, 'me'), [])
        lookup.save(self.home, 'me', 'LG check', json.dumps(q))
        self.assertEqual([s['name'] for s in lookup.saved(self.home, 'me')], ['LG check'])
        self.assertEqual(lookup.saved(self.home, 'me')[0]['definition']['rules'][0][0]['input'], 'Ticket')
        self.assertEqual(lookup.saved(self.home, 'other'), [])
        lookup.forget(self.home, 'me', 'LG check')
        with self.assertRaisesRegex(ValueError, 'no longer'):
            lookup.forget(self.home, 'me', 'LG check')
        for op in ('lookup-catalog', 'lookup-run', 'lookup-export', 'lookup-list', 'lookup-save', 'lookup-delete',
                   'lookup-paste', 'lookup-file'):
            self.assertIn(op, workspace.READ)

    def test_large_list_against_large_table_is_quick(self):
        with closing(datastore.connect(self.home, 'pool')) as db, db:
            db.executemany("INSERT INTO item(sub,period,doc,state,ccy,fc,aed,line_uid) VALUES ('M164','2026-09',?,'open','USD','1','3.67',?)",
                           ((f'17600{n:08d}', f'X{n}') for n in range(200_000)))
        text = 'Doc\n' + '\n'.join(f'600{n:08d}' for n in range(0, 200_000, 20)) + '\n'
        import time
        t = time.monotonic()
        r = self.run_lookup(text, dict(table='all_items', rules=[[dict(field='doc', how='last', input='Doc', n=10)]], columns=['line_uid']))
        self.assertEqual(r['summary']['found'], 10_000)
        self.assertLess(time.monotonic() - t, 90)


if __name__ == '__main__':
    unittest.main()
