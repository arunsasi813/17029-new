"""Several register files at once with a month each, the EMD register, and the storage panel."""
import json
import os
import tempfile
import time
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest import mock

from openpyxl import Workbook, load_workbook

import datastore
import desktop
import emd
import engine as e
import lookup
import storage
import ticket360
import uploads
import workspace


class Months(unittest.TestCase):
    def test_month_in_a_file_name(self):
        for name, month in {'LG_SEP-26.txt': '2026-09', 'raf 2026-09.dlt': '2026-09', 'Paid092026.xlsx': '2026-09', 'SLP3209_20260930.txt': '2026-09', 'RAF September 2026.txt': '2026-09',
                            "Oct'26 LG.txt": '2026-10', '2026 OCT raf.txt': '2026-10', 'reissue_30-09-2026.csv': '2026-09', 'LG 26-27.txt': '', 'Mayor list.xlsx': '',
                            'SEP-26 to OCT-26.txt': '', 'list 202613.csv': '', 'file.txt': '', 'LG_202609_part2.txt': '2026-09'}.items():
            self.assertEqual(uploads.month_in(name)[0], month, name)
        self.assertEqual(uploads.month_in('LG Nov.txt', date(2026, 10, 5))[0], '2025-11')
        self.assertEqual(uploads.month_in('LG Sep.txt', date(2026, 10, 5)), ('2026-09', 'from the file name, year assumed'))


class Files(unittest.TestCase):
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
            for _ in range(500):
                j = self.b.call('job', v); self.assertTrue(j['ok'], j)
                if j['value']['state'] == 'done': return j['value']['result']
                time.sleep(.01)
        return v

    def pick(self, role, *paths):
        with mock.patch.object(desktop.Bridge, '_dialog', lambda *a, **k: list(paths)):
            return self.op('files-pick', role=role)['files']

    def slp(self, name, *tickets):
        head = sorted(e.SPECS['SLP'][1] | {'Level2 JV Remark'})
        base = {'Reference No': '0101', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Account Code': '41008-135', 'Currency Code': 'USD', 'Amount': '2', 'Amount in Default Currency': '7.32'}
        return self.put(name, '\n'.join(['|'.join(head)] + ['|'.join((base | {'Other Reference': f'176-{t}-1'}).get(k, '') for k in head) for t in tickets]))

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
        self.assertEqual(found['total'], 2); self.assertEqual({r[0] for r in found['files']}, {'2026-09', '2026-10'})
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
        self.assertIn('Row 5: Total is not a 10- or 13-digit EMD number', done['files'][0]['text'])
        path = self.book('EMD SEP-26.xlsx', *rows[:4], (None, None, None, 5))
        listed = self.pick('EMD', path)[0]
        done = self.op('files-load', role='EMD', items=json.dumps([dict(id=listed['id'], period='2026-09')]))
        self.assertEqual(done['files'][0]['text'], '2 rows added, 0 already registered, 1 without an EMD number left out.')
        found = self.op('emd-search', doc='8200000001')
        self.assertEqual([r[:6] for r in found['rows']], [['1768200000001', '1762400000001', '2026-09', 'USD', '10.01', '36.74']])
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
        view = ticket360.lookup(self.home, '1762400000001', 'EMD', '1762400000001')
        self.assertEqual([r[1] for r in view['rows']], ['1768200000001', '1768200000009'])
        out = self.base / '360.xlsx'; ticket360.export(self.home, '1762400000001', out)
        with closing(load_workbook(out)) as w: self.assertEqual(w['EMD'].max_row, 3)
        with closing(datastore.connect(self.home, 'inputs')) as c:
            self.assertEqual({r[1] for r in c.execute('PRAGMA table_info(emd_row)')}, {'file', 'line', 'sig', 'emd', 'ticket', 'ccy', 'fc', 'aed'})
        data = lookup.read_text('EMD number\n1768200000010\n1768200000099\n', True, 'auto')
        result = lookup.run(self.home, data, json.dumps(dict(table='emd', rules=[[dict(field='emd', how='ticket', input='EMD number')]], columns=['emd', 'fc', 'period'])))
        self.assertEqual([r[-3:] for r in result['rows']], [['1768200000010', '8.00', '2026-10'], ['', '', '']], result)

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
        self.assertEqual((found['drafts'], found['loose']), (1, 3)); self.assertEqual(found['rows'][2][:3], ['Generated runs', 'data folder', 3])
        packed = self.op('storage-compact')
        self.assertEqual(packed['files'], 3); self.assertLess(packed['after'], packed['before'])
        for name, days in (('a' * 32, 60), ('b' * 32, 60)): os.utime(runs / name, (time.time() - days * 86400,) * 2)
        with self.assertRaisesRegex(ValueError, 'list of old drafts changed'): storage.clean(self.home, '30', '3')
        self.assertEqual(self.op('storage-clean', days='30', count='1')['removed'], 1)
        self.assertEqual(sorted(p.name[0] for p in runs.iterdir()), ['b', 'c'])


if __name__ == '__main__':
    unittest.main()
