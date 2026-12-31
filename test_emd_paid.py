"""The EMD file and the Paid Seat file as they come: what is stored of them, their month, and what stands beside the exceptions."""
import json
import re
import zipfile
from contextlib import closing
from datetime import datetime

from openpyxl import Workbook, load_workbook

import emd
import engine as e
import linefiles
import lookup
import report_builder as rb
import view360
from testkit import App

EMD = ('Airline', 'Document', 'Coupon No', 'Gross prorate value', 'Prorate currency', 'RFIC', 'RFIS', 'Month of Uplift', 'Ticket type')
PAID = ('Request No', 'Requested Refund Document', 'Refund currency', 'OST Amount', 'OCH Amount', 'Tax Amount', 'CRE Amount', 'POS Amount', 'HO CCD Amount', 'Local CCD Amount', 'CSH Amount', 'Total Refund in LCL', 'Refund status', 'Agent')
A, B, C = '1768200000001', '1768200000002', '1762858000003'


class Files(App):
    def book(self, name, *rows):
        path = self.home.parent / f'{self.home.name}-{name}'; w = Workbook()
        for r in rows:
            w.active.append(list(r))
        w.save(path); self.addCleanup(path.unlink, missing_ok=True); return path

    def pick(self, role, *paths):
        self.picks(list(paths)); return self.op('files-pick', role=role)['files']

    def load(self, role, path, period=None, **more):
        listed, = self.pick(role, path)
        out = self.op('files-load', role=role, items=json.dumps([dict(id=listed['id'], role=listed.get('role') or role, period=listed['period'] if period is None else period, **more)]))['files'][0]
        return out['text'] if out['ok'] else 'REFUSED ' + out['text']

    def refund(self, doc, ost, status='Accepted', ccy='USD', **more):
        cells = dict.fromkeys(PAID, None) | {'Request No': 'R1', 'Requested Refund Document': doc, 'Refund currency': ccy, 'OST Amount': ost, 'Refund status': status, 'Agent': 'x'} | {k.replace('_', ' '): v for k, v in more.items()}
        return [cells[k] for k in PAID]

    def beside(self, *docs, ccy='USD', sub='M164'):
        self.op('values-run'); r = self.op('values-page', lines=json.dumps([[sub, d, ccy] for d in docs]))['rows']
        return [{k: v for k, v in x.items() if k not in ('at', 'months')} for x in r]


class Emd(Files):
    ROWS = (('176', A, 1, 120.5, 'USD', 'A', '0B5', '2026-09', 'EMD'), ('176', A, 2, '80.25', 'USD', 'A', '0B5', '2026-09', 'EMD'), ('176', '176-8200000002', '3', -15, 'EUR', 'C', '0GO', '2026-09', 'EMD'))

    def test_its_columns_and_month(self):
        path = self.book('uplift.xlsx', ('Uplift report',), EMD, *self.ROWS, ('Total', None, None, 185.75))
        listed, = self.pick('Any', path); self.assertEqual((listed['role'], listed['optional'], listed['period'], listed['problem']), ('EMD', True, '', ''))
        self.assertEqual(listed['columns'], dict(emd='Document', coupon='Coupon No', ccy='Prorate currency', fc='Gross prorate value', rfic='RFIC', rfis='RFIS', month='Month of Uplift'))
        self.assertEqual([f[0] for f in listed['fields']], ['emd', 'coupon', 'ccy', 'fc', 'rfic', 'rfis', 'month'])  # no linked ticket and no AED are asked for
        self.assertEqual(self.load('Any', path), '3 rows added, 0 already registered, 1 without an EMD number left out; 2026-09: 3 rows.')
        r = self.op('emd-search', period='2026-09'); self.assertEqual(r['headers'], ['EMD number', 'Coupon', 'RFIC', 'RFIS', 'Period', 'Currency', 'Amount FC', 'Source file', 'Source line'])
        self.assertEqual([x[:7] for x in r['rows']], [[A, '1', 'A', '0B5', '2026-09', 'USD', '120.50'], [A, '2', 'A', '0B5', '2026-09', 'USD', '80.25'], [B, '3', 'C', '0GO', '2026-09', 'EUR', '-15.00']])
        # The EMD number is the document number of the exception: its coupons and their total stand beside it.
        self.scope('M164'); self.item(A, '50', ccy='USD'); self.item(B[3:], '50', ccy='USD')
        self.assertEqual(self.beside(A, B[3:]), [{'c1': '120.50', 'c2': '80.25', 'emd': '200.75'}, {'c3': 'EUR -15.00', 'emd': 'EUR -15.00'}])
        out = self.home.parent / f'{self.home.name}-out.xlsx'; self.addCleanup(out.unlink, missing_ok=True); self.picks(out); self.op('register-export', role='EMD')
        rows = [r for r in load_workbook(out).worksheets[-1].iter_rows(values_only=True)]; self.assertEqual((list(rows[0]), rows[1][:7]), (r['headers'], (int(A), '1', 'A', '0B5', '2026-09', 'USD', 120.5)))
        view = view360.collect(self.home, A); s = next(s for s in view['sections'] if s['key'] == 'emd'); self.assertEqual((s['headers'][:5], s['fc'], s['count']), (['Ticket', 'EMD number', 'Coupon', 'RFIC', 'RFIS'], 'USD 200.75', 2))
        found = rb.execute(self.home, json.dumps(dict(model='emd', rows=['emd', 'coupon', 'rfic', 'rfis', 'period', 'ccy'], values=[dict(field='fc', op='sum')]))); self.assertIn([A, '1', 'A', '0B5', '2026-09', 'USD', '120.50'], [list(map(str, x[:7])) for x in found['rows']])

    def test_a_file_with_several_months(self):
        rows = [('176', f'17682000001{i:02d}', 1, i, 'USD', 'A', 'X', m, '') for i, m in enumerate(('JUN-26', '202608', datetime(2026, 8, 1), '09/2026', '', 'August 2026'), 10)]
        path = self.book('EMD.xlsx', EMD, *rows); self.assertEqual(self.load('EMD', path), '6 rows added, 0 already registered, 0 without an EMD number left out; 2026-06: 1, 2026-08: 3, 2026-09: 2 rows.')
        by = lambda m, **q: [r[0][-2:] for r in self.op('emd-search', period=m, **q)['rows']]
        self.assertEqual([by('2026-06'), by('2026-08'), by('2026-09'), by('2026-07'), by('')], [['10'], ['11', '12', '15'], ['13', '14'], [], ['10', '11', '12', '13', '14', '15']])  # a row without a month takes that of the file
        self.assertEqual(self.op('emd-search', period='2026-08', size='10', page='0')['total'], 3); self.assertEqual(by('2026-08', doc='%12'), ['12'])
        self.assertEqual(self.op('register-files', role='EMD')['files'][0]['period'], '2026-06 to 2026-09')
        self.refused('comes from the column Month of Uplift', 'register-month', role='EMD', id='1', period='2026-10', reason='x')
        out = self.home.parent / f'{self.home.name}-m.xlsx'; self.addCleanup(out.unlink, missing_ok=True); self.picks(out); self.op('register-export', role='EMD', period='2026-08'); self.assertEqual(load_workbook(out).worksheets[-1].max_row, 4)
        self.scope('M164'); self.assertEqual({m for f in self.op('files-board')['files'] if f['role'] == 'EMD' for m in f['months']}, {'2026-06', '2026-08', '2026-09'})
        # The next file repeats a row: it is not added twice. When the first one is removed the row stays with the second.
        again = self.book('EMD2.xlsx', ('Run date', *EMD), ('02/11', *rows[1][:7], 'Aug 2026', 'other'), ('02/11', '176', '1768200000200', 1, 5, 'USD', '', '', '2026-10', '')); self.assertIn('1 rows added, 1 already registered', self.load('EMD', again))
        self.op('register-remove', role='EMD', id='1', reason='x'); self.assertEqual((by('2026-08'), by('2026-10'), by('2026-06')), (['11'], ['00'], []))
        with closing(e.db(self.home)) as c:
            self.assertEqual([tuple(r) for r in c.execute('SELECT * FROM emd_month')], [(2, '2026-08'), (2, '2026-10')])
            # The version before removes the file on another PC, without a word on the months, and the next one gets its number.
            c.execute("UPDATE line_file SET name='another' WHERE tbl='emd_row'"); c.execute("UPDATE emd_file SET period='2026-12'")
            self.assertEqual((emd.months(c), emd.uploads(c, '2026-08'), emd.uploads(c, '2026-12'), emd.uploads(c)), ({}, [], [2], [2]))

    def test_a_workbook_that_states_a_wrong_size(self):
        """Some report programs write A1 as the size of the sheet."""
        for name, rows, role in (('emd.xlsx', (EMD, *self.ROWS), 'EMD'), ('paid.xlsx', (PAID, self.refund(A, 1)), 'Paid Seat')):
            path = self.book(name, *rows); held = {}
            with zipfile.ZipFile(path) as z:
                held = {n: re.sub(rb'<dimension ref="[^"]*"', b'<dimension ref="A1"', z.read(n)) for n in z.namelist()}
            with zipfile.ZipFile(path, 'w') as z:
                for n, data in held.items():
                    z.writestr(n, data)
            with self.subTest(role):
                self.assertEqual(self.pick('Any', path)[0]['role'], role); self.assertIn(f'{len(rows) - 1} rows added', self.load('Any', path, None if role == 'EMD' else '2026-09'))

    def test_months_that_are_none_and_numbers_that_are_none(self):
        self.assertEqual([emd._month(x, 1) for x in ('2026-9', '2026/09/30', '2026-09-01 00:00:00', '09-2026', '30.09.2026', 'sep 2026', 'SEP-26', '')], ['2026-09'] * 7 + [''])
        for bad in ('September', '13/2026', 'x1'):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, f'Row 4: "{bad}" is not a month'):
                emd._month(bad, 4)
        path = self.book('bad.xlsx', EMD, (*self.ROWS[0][:7], 'May', '')); listed, = self.pick('EMD', path); self.assertFalse(listed['optional']); self.assertIn('"May" is not a month with its year', self.load('EMD', path, '2026-05'))
        self.assertIn('1 rows added', self.load('EMD', path, '2026-05', columns=dict(listed['columns'], month=''))); self.assertEqual(self.op('emd-search')['rows'][0][4], '2026-05')
        # The choice above stays for files with the same headings; others start afresh.
        self.assertNotIn('month', self.pick('EMD', path)[0]['columns']); full = lambda *rows: [(*r, 'x') for r in rows]
        path = self.book('odd.xlsx', (*EMD, 'Remarks'), *full(*self.ROWS[1:], ('57', 578200000009, 1, 1, 'USD', '', '', '2026-09', ''), ('176', 'NO DOC', 1, 1, 'USD', '', '', '2026-09', '')))
        self.assertIn('3 rows added, 0 already registered, 1 without an EMD number left out (the first is NO DOC in row 5)', self.load('EMD', path)); self.assertIn('0578200000009', [r[0] for r in self.op('emd-search')['rows']])  # Excel had taken the zero away
        path = self.book('wrong.xlsx', (*EMD, 'Remarks'), *full(*[('176', f'X{i}', 1, 1, 'USD', '', '', '2026-09', '') for i in range(3)])); self.assertIn('The column Document has no EMD numbers: X0 in row 2', self.load('EMD', path))

    def test_files_of_the_version_before_are_read_again(self):
        """They were loaded with the amount and currency chosen or not, without RFIC, RFIS and the month of each row."""
        path = self.book('uplift.xlsx', EMD, *self.ROWS[:2], (*self.ROWS[2][:7], '2026-08', '')); self.load('EMD', path)
        with closing(e.db(self.home)) as c, c:
            c.execute('DELETE FROM emd_read'); c.execute('DELETE FROM emd_month'); c.execute("UPDATE emd_file SET period='2026-12'")
            kept = json.loads(c.execute('SELECT columns FROM emd_layout').fetchone()[0]); self.assertEqual(set(kept), {'emd', 'ccy', 'fc', 'also', 'more'})
            c.execute('UPDATE emd_layout SET columns=?', (json.dumps(dict(emd='Document', also=kept['also'])),))  # it did not know the headings with prorate
            linefiles.drop(c, 'emd_row', 1); emd.linefiles.Lines(self.home, inputs=c).write('emd_row', 1, [(n, x, '', '', None, None, *[None] * 7, n) for n, x in ((2, A), (3, A), (4, B))]); c.execute('DELETE FROM emd_coupon')
        self.assertEqual(self.op('emd-search')['rows'][0][1:7], ['', None, None, '2026-12', '', None])
        self.assertEqual(self.op('values-options')['unread'], 1); self.assertEqual(self.op('emd-coupons'), dict(files=1, lost=[])); self.assertEqual(self.op('values-options')['unread'], 0)
        self.assertEqual([r[:7] for r in self.op('emd-search')['rows']], [[A, '1', 'A', '0B5', '2026-09', 'USD', '120.50'], [A, '2', 'A', '0B5', '2026-09', 'USD', '80.25'], [B, '3', 'C', '0GO', '2026-08', 'EUR', '-15.00']])
        self.assertEqual(self.op('register-files', role='EMD')['files'][0]['period'], '2026-08 to 2026-09')

    def test_a_coupon_in_an_old_and_a_new_file(self):
        """The version before kept the whole row to tell rows apart. Read again, the coupon stays with the later file, and comes back when that one goes."""
        self.load('EMD', self.book('one.xlsx', EMD, *self.ROWS[:2]))
        with closing(e.db(self.home)) as c, c:
            linefiles.drop(c, 'emd_row', 1); emd.linefiles.Lines(self.home, inputs=c).write('emd_row', 1, [(n, A, '', 'USD', v, None, *[None] * 7, n) for n, v in ((2, '120.50'), (3, '80.25'))]); c.execute('DELETE FROM emd_read'); c.execute('DELETE FROM emd_month')
        self.load('EMD', self.book('two.xlsx', (*EMD, 'Run'), (*self.ROWS[1], 'x'), (*self.ROWS[2], 'x')))
        rows = lambda: sorted((r[0][-1], r[1], r[6], r[7][-8:]) for r in self.op('emd-search')['rows']); self.assertEqual(len(rows()), 4)
        self.assertEqual(self.op('emd-coupons'), dict(files=1, lost=[])); self.assertEqual(rows(), [('1', '1', '120.50', 'one.xlsx'), ('1', '2', '80.25', 'two.xlsx'), ('2', '3', '-15.00', 'two.xlsx')])
        self.assertEqual([(f['rows'], f['repeated']) for f in self.op('register-files', role='EMD')['files']], [(2, 0), (1, 1)])
        self.op('register-remove', role='EMD', id='2', reason='x'); self.assertEqual(rows(), [('1', '1', '120.50', 'one.xlsx'), ('1', '2', '80.25', 'one.xlsx')])


class Paid(Files):
    def test_everything_is_stored_and_only_accepted_refunds_count(self):
        path = self.book('Refunds SEP-26.xlsx', PAID, self.refund(A, 45.5, OCH_Amount=1, Tax_Amount=2, CRE_Amount=3, POS_Amount=4, HO_CCD_Amount=5, Local_CCD_Amount=6, CSH_Amount=7, Total_Refund_in_LCL=167.1),
                         self.refund(A, '30', ' ACCEPTED '), self.refund(A, 999, 'Rejected'), self.refund('176-8200000002', 12, 'Pending', 'EUR'), self.refund(C, 8, 'Accepted', 'EUR'), self.refund(None, 5), ['Total', None, None, 1])
        listed, = self.pick('Any', path); self.assertEqual((listed['role'], listed['period']), ('Paid Seat', '2026-09'))
        self.assertEqual(self.load('Any', path), '5 rows added; 3 with the refund status Accepted, which the Exception Pool shows (Rejected: 1, Pending: 1 are only stored); 2 without a document number left out.')
        r = self.op('paid-search'); self.assertEqual(r['rows'][0], ['2026-09', A, 'USD', '45.50', 'Accepted', '1.00', '2.00', '3.00', '4.00', '5.00', '6.00', '7.00', '167.10', path.name, 2]); self.assertEqual(len(r['headers']), 15)
        self.scope('M164')
        for d in (A, B, C):
            self.item(d, '50', ccy='USD')
        self.assertEqual(self.beside(A, B, C), [{'paid': '75.50'}, {}, {'paid': 'EUR 8.00'}])  # its currency is named when it is another one than that of the exception
        self.assertEqual(self.op('values-page', lines=json.dumps([['M164', C, 'EUR']]))['rows'][0]['paid'], '8.00')
        got = {x[1]: x for x in self.op('values-list', sub='M164')['rows']}; self.assertIn('EUR 8.00', got[C]); self.assertEqual(self.op('values-summary', sub='M164')['held'][-1]['doc'], 2)
        view = view360.collect(self.home, A); s = next(s for s in view['sections'] if s['key'] == 'paid'); self.assertEqual((s['fc'], s['count'], s['apart']), ('USD 75.50', 3, 1)); self.assertIn('Paid Seat: 3 lines, FC USD 75.50 (1 not accepted, not counted).', view['facts']); self.assertEqual(view360.counted(s), '3 lines, FC USD 75.50 (1 not accepted, not counted); 1 more of the next or previous number')
        view = view360.collect(self.home, B); self.assertIn('Paid Seat: 1 line, not accepted, so not counted.', view['facts']); self.assertEqual([m['pools']['paid'] for m in view['members'] if m['ticket'] == B], [[1, '']])
        out = self.home.parent / f'{self.home.name}-p.xlsx'; self.addCleanup(out.unlink, missing_ok=True); self.picks(out); self.op('register-export', role='Paid Seat')
        rows = list(load_workbook(out).worksheets[-1].iter_rows(values_only=True)); self.assertEqual((list(rows[0]), rows[1][3], rows[1][12]), (list(r['headers']), 45.5, 167.1))
        result = lookup.run(self.home, lookup.read_text(f'Doc\n{A}\n', True, 'auto'), json.dumps(dict(table='paid', rules=[[dict(field='ticket', how='ticket', input='Doc')]], columns=['ccy', 'fc', 'refund_status', 'total_refund_lcl'])))
        self.assertIn(['USD', '45.50', 'Accepted', '167.10'], [x[-4:] for x in result['rows']])
        report = lambda **q: rb.execute(self.home, json.dumps(dict(model='paid', values=[dict(field='fc', op='sum')], **q)))['rows']
        self.assertIn(['EUR', 'Accepted', '8.00'], [list(map(str, x)) for x in report(rows=['ccy', 'refund_status'])])
        with self.assertRaisesRegex(ValueError, 'only within one currency'):
            report(rows=['ticket'])
        self.picks(out); self.op('export-pool', sub='M164'); _, heads, *lines = [r for w in load_workbook(out).worksheets for r in w.iter_rows(values_only=True) if len(r) > 20]
        at, doc = heads.index('Paid Seat doc FC'), heads.index('Document'); self.assertEqual({str(r[doc]): r[at] for r in lines if str(r[doc]) in (A, B, C)}, {A: 75.5, B: None, C: 'EUR 8.00'})

    def test_a_request_in_several_files_counts_once(self):
        one = (PAID, self.refund(A, 10), self.refund(A, 10), self.refund(A, 7, 'Pending'), self.refund(B, 3)); two = (PAID, self.refund(A, 10), self.refund(A, 10), self.refund(A, 7), self.refund(B, 4), self.refund(C, 1, ccy='EUR'), self.refund(C, 2))
        for name, rows, m in (('a.xlsx', one, '2026-08'), ('b.xlsx', two, '2026-09')):
            self.load('Paid Seat', self.book(name, *rows), m)
        self.scope('M164')
        for d in (A, B, C):
            self.item(d, '50', ccy='USD')
        self.assertEqual(self.beside(A, B, C), [{'paid': '27.00'}, {'paid': '7.00'}, {'paid': 'EUR 1.00 + USD 2.00'}])
        self.assertEqual(self.op('paid-search')['total'], 10)

    def test_related_tickets_and_older_files(self):
        import tickets
        path = self.home.parent / f'{self.home.name}-r.csv'; path.write_text(f'ORIGINAL TICKET,Document\n{A},{C}\n'); self.addCleanup(path.unlink, missing_ok=True); tickets.upload(self.home, path, '2026-09')
        self.load('Paid Seat', self.book('old.xlsx', ('Tickets', 'Paid Seat (FC)'), (A, 5), (C, 6)), '2026-07'); self.load('Paid Seat', self.book('old2.xlsx', ('Tickets', 'Paid Seat (FC)'), (A, 5)), '2026-08')
        self.scope('M164'); self.item(A, '50', ccy='USD'); self.item(C, '50', ccy='USD')
        self.assertEqual(self.beside(A, C), [{'paid': '10.00', 'paid_r': '6.00'}, {'paid': '6.00', 'paid_r': '10.00'}])  # each row of a file without a status counts, as before
        self.load('Paid Seat', self.book('new.xlsx', PAID, self.refund(A, 2), self.refund(C, 3, 'Rejected')), '2026-09')
        self.assertEqual(self.beside(A, C), [{'paid': '10.00 + USD 2.00', 'paid_r': '6.00'}, {'paid': '6.00', 'paid_r': '10.00 + USD 2.00'}])

    def test_what_an_earlier_version_computed(self):
        """It kept the amount without a currency."""
        self.load('Paid Seat', self.book('new.xlsx', PAID, self.refund(A, 2)), '2026-09'); self.scope('M164'); self.item(A, '50', ccy='USD'); self.assertEqual(self.beside(A), [{'paid': '2.00'}])
        with closing(e.db(self.home)), closing(__import__('pool').db(self.home)) as p, p, linefiles.Lines(self.home, pool=p) as files:
            pack, = p.execute('SELECT pack FROM value_set').fetchone(); made = self.home / 'old.parquet'
            files.db.execute(f"COPY (SELECT * EXCLUDE (pay,pay_r,pay_ccy,pay_ccy_r) FROM {files.source('register_value', [pack])}) TO {linefiles.lit(made)} (FORMAT PARQUET)"); linefiles.place(made, linefiles.folder(self.home, 'register_value') / 'old.parquet')
            p.execute("UPDATE line_file SET name='old.parquet' WHERE tbl='register_value'")
        r = self.op('values-page', lines=json.dumps([['M164', A, 'USD']]))['rows'][0]; self.assertEqual(r['paid'], '2.00'); self.assertIn('2.00', self.op('values-list', sub='M164')['rows'][0])

    def test_what_is_refused(self):
        less = [i for i, h in enumerate(PAID) if h != 'Refund status']; path = self.book('x.xlsx', [PAID[i] for i in less], [self.refund(A, 1)[i] for i in less])
        self.assertIn('lacks the column Refund status', self.load('Paid Seat', path, '2026-09'))
        self.assertIn('Row 2: OST Amount is a formula. Paste it as a value.', self.load('Paid Seat', self.book('f.xlsx', PAID, self.refund(A, '=1+1')), '2026-09'))
        self.assertIn('Row 2: OST Amount is not an amount (abc)', self.load('Paid Seat', self.book('y.xlsx', PAID, self.refund(A, 'abc')), '2026-09'))
        self.assertIn('headings of a Paid Seat file were not found', self.load('Paid Seat', self.book('z.xlsx', ('a', 'b'), (1, 2)), '2026-09'))
        self.assertIn('Most documents are no 10- or 13-digit numbers, for example a1 in row 2', self.load('Paid Seat', self.book('v.xlsx', PAID, self.refund('a1', 1), self.refund('a2', 1), self.refund(A, 1)), '2026-09'))
        self.assertIn('no Paid Seat rows', self.load('Paid Seat', self.book('w.xlsx', PAID, self.refund('none', 1)), '2026-09'))
        csv = self.home.parent / f'{self.home.name}-c.csv'; csv.write_text('Refund status,OST Amount,Requested Refund Document,Refund currency\nAccepted,"1,234.50",1768200000001,usd\n'); self.addCleanup(csv.unlink, missing_ok=True)
        self.assertEqual(self.load('Paid Seat', csv, '2026-09'), '1 rows added; 1 with the refund status Accepted, which the Exception Pool shows.'); self.assertEqual(self.op('paid-search')['rows'][0][1:5], [A, 'USD', '1234.50', 'Accepted'])


if __name__ == '__main__':
    import unittest
    unittest.main()
