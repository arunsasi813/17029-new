"""Several register files at once with a month each, the EMD register, and the storage panel."""
import json
import os
import tempfile
import time
import unittest
from contextlib import closing
from datetime import date
from hashlib import sha256
from pathlib import Path
from unittest import mock

from openpyxl import Workbook, load_workbook

import desktop
import emd
import view360
import engine as e
import linefiles
import lookup
import registers
import storage
import ticket360
import uploads
import workspace
from testkit import held_lines


class Months(unittest.TestCase):
    def test_month_in_a_file_name(self):
        for name, month in {'LG_SEP-26.txt': '2026-09', 'raf 2026-09.dlt': '2026-09', 'Paid092026.xlsx': '2026-09', 'SLP3209_20260930.txt': '2026-09', 'RAF September 2026.txt': '2026-09',
                            "Oct'26 LG.txt": '2026-10', '2026 OCT raf.txt': '2026-10', 'reissue_30-09-2026.csv': '2026-09', 'LG 26-27.txt': '', 'Mayor list.xlsx': '',
                            'SEP-26 to OCT-26.txt': '', 'list 202613.csv': '', 'file.txt': '', 'LG_202609_part2.txt': '2026-09'}.items():
            self.assertEqual(uploads.month_in(name)[0], month, name)
        self.assertEqual(uploads.month_in('LG Nov.txt', date(2026, 10, 5))[0], '2025-11')
        self.assertEqual(uploads.month_in('LG Sep.txt', date(2026, 10, 5)), ('2026-09', 'from the file name, year assumed'))


class Home(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.home, self.base = Path(t.name) / 'data', Path(t.name)
        with mock.patch.object(workspace, 'account', lambda: 'tester'):
            self.b = desktop.Bridge(self.home)
        self.addCleanup(self.b._close)

    def put(self, name, text):
        (self.base / name).write_text(text); return self.base / name

    def book(self, name, *rows):
        w = Workbook()
        for r in rows: w.active.append(r)
        w.save(self.base / name); return self.base / name

    def op(self, op, **q):
        r = self.b.call(op, q); self.assertTrue(r['ok'], r); v = r['value']
        if isinstance(v, dict) and set(v) == {'id'}:
            end = time.monotonic() + 120  # a slow PC needs some time for its first files
            while time.monotonic() < end:
                j = self.b.call('job', v); self.assertTrue(j['ok'], j)
                if j['value']['state'] == 'done': return j['value']['result']
                time.sleep(.01)
            self.fail(f'{op}: the job did not finish')
        return v

    def pick(self, role, *paths):
        with mock.patch.object(desktop.Bridge, '_dialog', lambda *a, **k: list(paths)):
            return self.op('files-pick', role=role)['files']

    def slp(self, name, *tickets):
        head = sorted(e.SPECS['SLP'][1] | {'Level2 JV Remark'})
        base = {'Reference No': '0101', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Account Code': '41008-135', 'Currency Code': 'USD', 'Amount': '2', 'Amount in Default Currency': '7.32'}
        return self.put(name, '\n'.join(['|'.join(head)] + ['|'.join((base | {'Other Reference': f'176-{t}-1'}).get(k, '') for k in head) for t in tickets]))


class Files(Home):
    def test_many_files_each_with_its_month(self):
        a, b, bad = self.slp('LG_SEP-26.txt', '2858263650'), self.slp('LG one.txt', '2858263651', '2858263650'), self.put('LG_OCT-26.txt', 'nothing useful')
        listed = self.pick('LG', a, b, bad)
        self.assertEqual([(x['name'], x['period']) for x in listed], [('LG_SEP-26.txt', '2026-09'), ('LG one.txt', ''), ('LG_OCT-26.txt', '2026-10')])
        r = self.b.call('files-load', dict(role='LG', items=json.dumps([dict(id=listed[0]['id'], period='2026-13')])))
        self.assertFalse(r['ok'])
        done = self.op('files-load', role='LG', items=json.dumps([dict(id=x['id'], period=m) for x, m in zip(listed, ('2026-09', '2026-10', '2026-10'))]))
        self.assertEqual([r['ok'] for r in done['files']], [True, True, False]); self.assertEqual((done['loaded'], done['failed']), (2, 1))
        self.assertEqual(done['files'][1]['text'], '1 lines added, 1 already registered, 0 without a ticket.')
        found = ticket360.reference(self.home, 'LG')
        self.assertEqual(found['total'], 2); self.assertEqual({r['period'] for r in registers.files(self.home, 'LG')['files']}, {'2026-09', '2026-10'})
        missing = self.op('files-load', role='LG', items=json.dumps([dict(id=listed[2]['id'], period='')]))
        self.assertEqual(missing['files'][0]['text'], 'Choose the month.')
        self.assertIn('Pick the files again', self.b.call('files-load', dict(role='RAF', items=json.dumps([dict(id=listed[0]['id'])])))['error'])

    def test_paid_seat_reissue_and_rates(self):
        paid = [self.book(f'Paid {m}.xlsx', ('Tickets', 'Paid Seat (FC)'), (t, 5)) for m, t in (('SEP-26', '1762400000001'), ('OCT-26', '1762400000002'))]
        listed = self.pick('Paid Seat', *paid)
        done = self.op('files-load', role='Paid Seat', items=json.dumps([dict(id=x['id'], period=x['period']) for x in listed]))
        self.assertEqual([(r['period'], r['ok'], r['text']) for r in done['files']], [('2026-09', True, '1 rows added.'), ('2026-10', True, '1 rows added.')])
        fx = self.pick('Exchange rates', self.put('fx.csv', 'Currency,Month,Rate\nUSD,2026-09,3.6725\nUSD,2026-10,3.6725\n'), self.put('SEP-26.csv', 'Currency,Rate\nEUR,4.3\n'), self.put('no.csv', 'a,b\n1,2\n'))
        self.assertEqual((fx[0]['optional'], fx[0]['note']), (True, '2 rates for 2026-09 to 2026-10, months taken from the file'))
        self.assertEqual((fx[1]['optional'], fx[1]['period']), (False, '2026-09')); self.assertIn('No sheet has the headings', fx[2]['problem'])
        done = self.op('files-load', role='Exchange rates', items=json.dumps([dict(id=x['id'], period=x['period']) for x in fx[:2]]))
        self.assertEqual([r['text'] for r in done['files']], ['2 rates added, 0 changed, 0 unchanged.', '1 rates added, 0 changed, 0 unchanged.'])
        self.assertEqual(self.op('rates-search')['total'], 3)

    def test_emd_columns_are_recognised_or_chosen(self):
        rows = (('EMD report',), ('EMD No.', 'Issued in connection with', 'Curr', 'Amount FC', 'Amount AED', 'Remarks'),
                ('176-8200000001', '1762400000001', 'usd', 10.005, 36.74, 'x'), (8200000002, '', 'USD', '-5', None, ''), ('Total', None, None, 5, None, None))
        path = self.book('EMD SEP-26.xlsx', *rows)
        listed = self.pick('EMD', path)[0]
        self.assertEqual(listed['columns'], dict(emd='EMD No.', ticket='Issued in connection with', ccy='Curr', fc='Amount FC', aed='Amount AED'))
        done = self.op('files-load', role='EMD', items=json.dumps([dict(id=listed['id'], period='2026-09')]))
        self.assertEqual(done['files'][0]['text'], '2 rows added, 0 already registered, 1 without an EMD number left out (the first is Total in row 5).')
        ident = self.op('register-files', role='EMD')['files'][0]['id']; self.op('register-remove', role='EMD', id=ident, reason='again')
        path = self.book('EMD SEP-26.xlsx', *rows[:4], (None, None, None, 5))
        listed = self.pick('EMD', path)[0]
        done = self.op('files-load', role='EMD', items=json.dumps([dict(id=listed['id'], period='2026-09')]))
        self.assertEqual(done['files'][0]['text'], '2 rows added, 0 already registered, 1 without an EMD number left out.')
        found = self.op('emd-search', doc='8200000001')
        self.assertEqual([r[:7] + r[-2:] for r in found['rows']], [['1768200000001', '', None, None, '2026-09', 'USD', '10.01', '1762400000001', '36.74']])
        # Unknown headings: the user chooses, and the choice is offered for the next file like it.
        odd = self.put('odd.txt', 'Doc|Tkt|Val\n1768200000009|1762400000001|7\n')
        listed = self.pick('EMD', odd)[0]
        self.assertNotIn('fc', listed['columns'])
        picked = dict(emd='Doc', ticket='Tkt', fc='Val', ccy='', aed='')
        self.op('files-load', role='EMD', items=json.dumps([dict(id=listed['id'], period='2026-10', columns=picked)]))
        listed = self.pick('EMD', self.put('odd2.txt', 'Doc|Tkt|Val\n1768200000009|1762400000001|7\n1768200000010||8\n'))[0]
        self.assertEqual(listed['columns'], dict(emd='Doc', ticket='Tkt', fc='Val'))
        done = self.op('files-load', role='EMD', items=json.dumps([dict(id=listed['id'], period='2026-10')]))
        self.assertEqual(done['files'][0]['text'], '1 rows added, 1 already registered, 0 without an EMD number left out.')
        # Ticket 360 and Bulk Lookup find EMDs through the linked ticket.
        view = view360.collect(self.home, '1762400000001')
        self.assertEqual([r[1] for s in view['sections'] if s['key'] == 'emd' for r in s['rows']], ['1768200000001', '1768200000009'])
        out = self.base / '360.xlsx'; view360.excel(view, out)
        with closing(load_workbook(out)) as w: self.assertEqual(w['EMD'].max_row, 3)
        self.assertEqual(held_lines(self.home, 'emd_row', order='file,line')[0], (1, 3, '1768200000001', '1762400000001', 'USD', '10.01', '36.74', None, None, None, None, None, None, None))
        data = lookup.read_text('EMD number\n1768200000010\n1768200000099\n', True, 'auto')
        result = lookup.run(self.home, data, json.dumps(dict(table='emd', rules=[[dict(field='emd', how='ticket', input='EMD number')]], columns=['emd', 'fc', 'period'])))
        self.assertEqual([r[-3:] for r in result['rows']], [['1768200000010', '8.00', '2026-10'], ['', '', '']], result)

    def emds(self, name, text, month='2026-09', **q):
        listed = self.pick('EMD', self.put(name, text))[0]
        done = self.op('files-load', role='EMD', items=json.dumps([dict(id=listed['id'], period=month, **q)]))
        self.assertTrue(done['files'][0]['ok'], done)
        return listed['columns']

    def coupons(self, doc=''):
        return [(r[0][-2:], r[1], r[6]) for r in self.op('emd-search', doc=doc, size='100')['rows']]

    def test_emd_coupons_in_a_column_behind_the_number_or_in_a_column_each(self):
        got = self.emds('one.csv', 'EMD Number,Cpn No.,Associated Ticket,Currency,Amount\n176-8200000001,1,176-2400000001,USD,10\n176-8200000001,02,176-2400000001,USD,20\n176-8200000002,CPN 4,,USD,30\n'
                        '176-8200000003,5,,USD,40\n176-8200000003,,,USD,50\n176-8200000003,1/2,,USD,60\n')
        self.assertEqual(got, dict(emd='EMD Number', ticket='Associated Ticket', ccy='Currency', fc='Amount', coupon='Cpn No.'))
        self.assertEqual(self.coupons(), [('01', '1', '10.00'), ('01', '2', '20.00'), ('02', '4', '30.00'), ('03', '', '40.00'), ('03', '', '50.00'), ('03', '', '60.00')])
        self.emds('two.csv', 'EMD Number,Associated Ticket,Currency,Amount\n176-8200000011-3,176-2400000001-1,USD,10\n176-8200000012,176-2400000001-2,USD,20\n', '2026-10')
        self.assertEqual(self.coupons()[:2], [('11', '3', '10.00'), ('12', '2', '20.00')])  # that of the EMD goes before that of the ticket
        got = self.emds('three.csv', 'EMD Number,Currency,Coupon 1,Coupon 2,CPN 3,Coupon-4 Amount\n176-8200000021,USD,10,20.5,,\n176-8200000022,USD,,,,7\n176-8200000023,USD,,,,\n', '2026-11')
        self.assertEqual({k: v for k, v in got.items() if k[0] == 'c' and k != 'ccy'}, dict(c1='Coupon 1', c2='Coupon 2', c3='CPN 3', c4='Coupon-4 Amount'))
        self.assertEqual(self.coupons()[:3], [('21', '1, 2', '30.50'), ('22', '4', '7.00'), ('23', '', None)])
        self.assertEqual(held_lines(self.home, 'emd_row', 'emd,fc,c1,c2,c3,c4', "emd LIKE '%21' OR emd LIKE '%22'", 'emd'), [('1768200000021', '30.50', '10.00', '20.50', None, None), ('1768200000022', '7.00', None, None, None, '7.00')])
        view = view360.collect(self.home, '1762400000001')
        self.assertEqual([[r[1], r[10], r[2]] for s in view['sections'] if s['key'] == 'emd' for r in s['rows']], [['1768200000001', '1762400000001', '1'], ['1768200000001', '1762400000001', '2'], ['1768200000011', '1762400000001', '3'], ['1768200000012', '1762400000001', '2']])
        out = self.base / 'emd.xlsx'; self.b._dialog = lambda *a, **k: out; self.op('register-export', role='EMD')
        with closing(load_workbook(out)) as w: self.assertEqual([c.value for c in w.worksheets[-1][1]][:3], ['EMD number', 'Coupon', 'RFIC'])

    def test_a_choice_against_the_coupon_is_kept(self):
        text = 'EMD Number,Coupon,Currency,Amount\n176-820000000{},1,USD,10\n'
        self.emds('one.csv', text.format(1), columns=dict(emd='EMD Number', ccy='Currency', fc='Amount', coupon=''))
        self.assertNotIn('coupon', self.emds('two.csv', text.format(2)))
        self.assertEqual({c for _, c, _ in self.coupons()}, {''})

    def test_coupons_of_files_an_earlier_version_loaded(self):
        """Their lines are in files without these columns; the stored originals say the coupons."""
        def before(name, text, month):
            self.emds(name, text, month)
            with closing(e.db(self.home)) as c, c, linefiles.Lines(self.home, inputs=c) as files:
                ident = c.execute('SELECT max(id) FROM emd_file').fetchone()[0]
                made = self.base / 'old.parquet'
                files.db.execute(f"COPY (SELECT * EXCLUDE (c1,c2,c3,c4,rfic,rfis,uplift) FROM {files.source('emd_row', [ident])}) TO {linefiles.lit(made)} (FORMAT PARQUET)")
                name = sha256(made.read_bytes()).hexdigest() + '.parquet'
                linefiles.place(made, linefiles.folder(self.home, 'emd_row') / name)
                c.execute("UPDATE line_file SET name=? WHERE tbl='emd_row' AND file=?", (name, ident))
                c.execute('DELETE FROM emd_coupon WHERE file=?', (ident,)); c.execute('DELETE FROM emd_read WHERE file=?', (ident,))
                for heads, columns in c.execute('SELECT heads,columns FROM emd_layout').fetchall():
                    c.execute('UPDATE emd_layout SET columns=? WHERE heads=?', (json.dumps({k: v for k, v in json.loads(columns).items() if k not in ('also', 'more')}), heads))
        before('one.csv', 'EMD Number,Coupon,Currency,Amount\n176-8200000001,1,USD,10\n176-8200000001,2,USD,20\n', '2026-07')
        before('two.csv', 'EMD Number,Currency,Amount\n176-8200000002,USD,30\n', '2026-08')
        before('three.csv', 'EMD Number,Coupon,Currency,Amount\n176-8200000001,2,USD,20\n176-8200000003,3,USD,30\n', '2026-09')
        self.assertEqual([x[1:] for x in self.coupons()], [('', '30.00'), ('', '30.00'), ('', '10.00'), ('', '20.00')])
        self.emds('four.csv', 'EMD Number,Coupon,Currency,Amount\n176-8200000004,4,USD,40\n', '2026-10')
        with closing(e.db(self.home)) as c, c:
            c.execute('DELETE FROM emd_coupon WHERE file<4'); c.execute('DELETE FROM emd_read WHERE file<4')
            self.assertEqual([x[1] for x in emd.unread(c)], ['one.csv', 'two.csv', 'three.csv'])
            c.execute("UPDATE emd_file SET sha='gone' WHERE id=2")
        self.assertEqual(self.coupons()[0], ('04', '4', '40.00'))  # files with and without the columns are read together
        self.assertEqual(emd.read_coupons(self.home), (2, ['two.csv']))
        self.assertEqual(self.coupons(), [('04', '4', '40.00'), ('03', '3', '30.00'), ('02', '', '30.00'), ('01', '1', '10.00'), ('01', '2', '20.00')])
        with closing(e.db(self.home)) as c:
            self.assertEqual((emd.unread(c), [tuple(r) for r in c.execute('SELECT accepted,duplicates FROM emd_file')]), ([], [(2, 0), (1, 0), (1, 1), (1, 0)]))
        self.assertEqual(emd.read_coupons(self.home), (0, []))

    def test_the_version_before_beside_this_one(self):
        """On a shared folder it uses the remembered columns, writes lines anew, and gives the number of a removed file to the next one."""
        text = 'EMD Number,Coupon,Associated Ticket,Currency,Amount,Base Amount\n176-8200000001,1,2850000001,USD,10,36.73\n176-8200000001,2,2850000001,USD,20,73.45\n'
        self.emds('one.csv', text, columns=dict(emd='EMD Number', ticket='Associated Ticket', ccy='Currency', fc='Amount', aed='', coupon='Coupon'))
        with closing(e.db(self.home)) as c, c:
            heads, kept = c.execute('SELECT heads,columns FROM emd_layout').fetchone()
            # What the version before makes of it: the fields it knows, each with a heading of the file.
            self.assertEqual({k: v for k, v in json.loads(kept).items() if v in text.split('\n')[0].split(',')}, dict(emd='EMD Number', ticket='Associated Ticket', ccy='Currency', fc='Amount'))
            c.execute('UPDATE emd_layout SET columns=?', (json.dumps(dict(emd='EMD Number', fc='Amount')),))  # its own choice, without a word on coupons
            self.assertEqual(emd._columns(c, text.split('\n')[0].split(',')), dict(emd='EMD Number', fc='Amount', coupon='Coupon'))
            self.assertEqual(emd.unread(c), [])
            c.execute("UPDATE line_file SET name='another' WHERE tbl='emd_row'")  # it read the file again, after an earlier one was removed
            self.assertEqual([x[1] for x in emd.unread(c)], ['one.csv'])
            c.execute("DELETE FROM line_file WHERE tbl='emd_row'")
            c.execute("UPDATE emd_file SET name='two.csv',sha='another'")  # it removed this one and loaded the next
            self.assertEqual([x[1] for x in emd.unread(c)], ['two.csv'])

    def test_upload_right_is_needed(self):
        for op in ('files-pick', 'files-load'):
            with self.assertRaisesRegex(ValueError, 'cannot upload'):
                workspace.authorize(dict(level='operator', upload=0, release=1, subs='*'), op, {})

    def test_storage(self):
        runs = self.home / 'exception-runs'
        for name, days in (('a' * 32, 60), ('b' * 32, 60), ('c' * 32, 1)):
            (runs / name).mkdir(parents=True); (runs / name / 'detail.jsonl').write_text('[1]\n' * 500)
            os.utime(runs / name, (time.time() - days * 86400,) * 2)
        import pool
        with closing(pool.db(self.home)) as c, c:
            c.execute("INSERT INTO release(sub,period,run,net,closing) VALUES('M164','2026-09',?,'0','0')", ('b' * 32,))
        found = self.op('storage-status', days='30')
        self.assertEqual((found['drafts'], found['loose']), (1, 3)); self.assertEqual(found['rows'][3][:3], ['Generated runs', 'data folder', 3])
        packed = self.op('storage-compact')
        self.assertEqual(packed['files'], 3); self.assertLess(packed['after'], packed['before'])
        for name, days in (('a' * 32, 60), ('b' * 32, 60)): os.utime(runs / name, (time.time() - days * 86400,) * 2)
        with self.assertRaisesRegex(ValueError, 'list of old drafts changed'): storage.clean(self.home, '30', '3')
        self.assertEqual(self.op('storage-clean', days='30', count='1')['removed'], 1)
        self.assertEqual(sorted(p.name[0] for p in runs.iterdir()), ['b', 'c'])

    def test_old_upgrade_backups_can_be_removed(self):
        backups, recent = self.home / 'backups', time.strftime('%Y%m%d-%H%M%S')
        for name in ('before-compact-20260101-080000', 'before-2-decimals-20260102-080000', f'before-compact-{recent}', 'my own copy'):
            (backups / name).mkdir(parents=True); (backups / name / 'pool.gz').write_bytes(b'x' * 100)
        found = self.op('storage-status', days='30')
        self.assertEqual((found['backups'], found['backups_bytes']), (2, 200))
        with self.assertRaisesRegex(ValueError, 'list of old backups changed'): storage.clean(self.home, '30', '3', what='backups')
        with self.assertRaisesRegex(ValueError, 'Choose drafts or backups'): storage.clean(self.home, '30', '2', what='objects')
        self.assertEqual(self.op('storage-clean', days='30', count='2', what='backups'), dict(removed=2, freed=200))
        self.assertEqual(sorted(p.name for p in backups.iterdir()), [f'before-compact-{recent}', 'my own copy'])


class AnyKind(Home):
    """Files of every kind picked together: what each is, its month and subnominal, and loading them in one job."""

    def of(self, name, *lines):
        cols = sorted(e.SPECS['OF'][1])
        base = {'Nominal': '17029', 'Currency': 'AED', 'Accounted Value': '1', 'Entered Value': '1'}
        return self.put(name, 'Report title\n' + '\t'.join(cols) + '\n' + ''.join('\t'.join((base | {'Sub Nominal': s, 'Financial Period': p, 'Nominal': n}).get(k, '') for k in cols) + '\n' for s, p, n in lines))

    def source(self, name, account, *amounts):
        cols = sorted(e.SPECS['SLP'][1])
        return self.put(name, '|'.join(cols) + '\n' + ''.join('|'.join({'Account Code': a, 'Amount': '1', 'Amount in Default Currency': '1', 'Currency Code': 'AED'}.get(k, '') for k in cols) + '\n' for a in account.split()))

    def ccd(self, name, *days):
        cols = sorted(e.SPECS['CCD'][1])
        row = {'Invoice/Credit Note': '100/26-27', 'Carrier Numeric Code': '176', 'Document Number': '1', 'Billing Currency': 'AED', 'Billed Amount': '1', 'Sale/Refund': 'Sale'}
        return self.put(name, '|'.join(cols) + '\n' + ''.join('|'.join((row | {'Process Date': d}).get(k, '') for k in cols) + '\n' for d in days))

    def exchange(self, name, *days):
        import generation as g
        w = Workbook(); head = g.AUX['Exchange IT']; w.active.title = 'Anything'; w.active.append(head)
        for d in days: w.active.append(['X', '1', 5, '17029-164', d])
        w.save(self.base / name); return self.base / name

    def test_every_kind_is_recognised_and_loaded(self):
        files = [self.of('of.tsv', ('M164', '2026-10', '17029'), ('M692', 'OCT-26', '17029'), ('M9', '2026-07', '17030')), self.source('slp.txt', '17029-164 17029-164'),
                 self.ccd('CCD4009.dlt', '2026-10-01', '2026-10-02', '2026-11-01'), self.exchange('ex.xlsx', '2026-10-09'), self.slp('lines.txt', '2858263650'),
                 self.book('seats.xlsx', ['Tickets', 'Paid Seat (FC)'], ['0000000123', 5]), self.put('links.csv', 'ORIGINAL TICKET,Document\n1762858263649,1762858263650\n'),
                 self.put('table.csv', 'Currency,Month,Rate\nUSD,2026-10,3.6725\n'), self.put('b.csv', 'EMD Number,Associated Ticket\n176-8200000001,\n')]
        listed = self.pick('Any', *files)
        self.assertEqual([(x['role'], x['period'], x['subs'], x['problem']) for x in listed],
                         [('OF', '2026-10', '', ''), ('SLP', '2026-10', 'M164', ''), ('CCD', '2026-10', '', ''), ('Exchange IT', '2026-10', '', ''), ('LG', '2026-10', '', ''),
                          ('Paid Seat', '2026-10', '', ''), ('Reissue', '2026-10', '', ''), ('Exchange rates', '', '', ''), ('EMD', '2026-10', '', '')])
        self.assertEqual(listed[0]['note'], '2 lines, 2 subnominals'); self.assertEqual(listed[2]['note'], '3 lines, 66% processed in 2026-10')
        self.assertIn('month of the other files', listed[1]['note'])
        done = self.op('files-load', role='Any', items=json.dumps([dict(id=x['id'], role=x['role'], period=x['period'], subs=x['subs']) for x in listed]))
        self.assertEqual(done['failed'], 0, done)
        self.assertEqual(done['files'][0]['text'], 'Stored as file 1, 3 rows.'); self.assertEqual(done['files'][2]['text'], 'Stored as file 3, 3 rows; 1 lines have a Process Date outside 2026-10.')
        self.assertEqual({(f['role'], f['months'], f['mode'], f['subs']) for f in e.inventory(self.home)},
                         {('OF', '["2026-10"]', 'all', '[]'), ('SLP', '["2026-10"]', 'include', '["M164"]'), ('CCD', '["2026-10"]', 'all', '[]'), ('Exchange IT', '["2026-10"]', 'all', '[]')})
        self.assertEqual([len(registers.files(self.home, r)['files']) for r in registers.TABLES], [1, 0, 1, 1, 1, 1])
        again = self.op('files-load', role='Any', items=json.dumps([dict(id=listed[1]['id'], role='SLP', period='2026-10', subs='M164')]))
        self.assertEqual(again['files'][0]['text'], 'Already registered as file 2, 2 rows.')

    def test_what_cannot_be_decided_is_left_to_the_user(self):
        listed = self.pick('Any', self.of('a.tsv', ('M164', '2026-09', '17029'), ('M164', '2026-10', '17029')), self.source('two.txt', '17029-164 17029-692'), self.source('odd.txt', '99999-001'),
                           self.put('note.csv', 'Document,Thing\n1,2\n'), self.ccd('CCD.txt', '2026-10-01'), self.of('other.tsv', ('M1', '2026-09', '17030')), self.put('SLP_SEP-26.txt', 'nothing\n'))
        self.assertEqual([(x['role'], x['period'], x['subs']) for x in listed[:1]], [('OF', '2026-09, 2026-10', 'M164')])
        self.assertRegex(listed[1]['problem'], 'lines of 2 subnominals .M164, M692.*one file for each'); self.assertRegex(listed[2]['problem'], '99999-001')
        self.assertEqual((listed[3]['role'], listed[3]['problem']), ('', '')); self.assertIn('Choose what it is', listed[3]['note'])
        self.assertIn('original .dlt', listed[4]['problem']); self.assertIn('no lines for nominal 17029', listed[5]['problem']); self.assertEqual(listed[6]['role'], '')
        r = self.b.call('files-load', dict(role='Any', items=json.dumps([dict(id=listed[3]['id'], role='', period='2026-10')])))
        self.assertFalse(r['ok']); self.assertIn('Choose what note.csv is', r['error'])
        done = self.op('files-load', role='Any', items=json.dumps([dict(id=listed[0]['id'], role='OF', period='2026-09, 2026-10', subs='M164'), dict(id=listed[3]['id'], role='Reissue', period='2026-10')]))
        self.assertEqual([r['ok'] for r in done['files']], [True, False]); self.assertIn('ORIGINAL TICKET', done['files'][1]['text'])


if __name__ == '__main__':
    unittest.main()
