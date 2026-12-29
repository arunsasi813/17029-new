"""Two PCs on one shared workspace, through the desktop bridge: what one uploads and processes, the other sees."""
import json
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import datastore
import desktop
import engine as e
import linefiles
import pool
import register_values
import replica
import shared_mode
import workspace
from test_register_values import slp_text
from test_replica import fingerprints


def table(role, values):
    sep, required = e.SPECS[role]
    cols = sorted(set(required) | {k for row in values for k in row})
    return '\n'.join([sep.join(cols)] + [sep.join(row.get(k, '') for k in cols) for row in values]).encode()


class TwoPCs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / 'share'
        self.root.mkdir()
        local = base / 'local'
        b = desktop.Bridge(local, lock_folder=self.root / 'coord', lock_source="this PC's setting")
        b._close()
        self.app = base / 'appdata'
        patcher = mock.patch.object(shared_mode, 'base', lambda: self.app)
        patcher.start()
        self.addCleanup(patcher.stop)
        # An administrator shares the data folder of PC A from the Users & locks panel.
        b = desktop.Bridge(local, lock_folder=self.root / 'coord', lock_source="this PC's setting")
        self.assertTrue(b.call('coord-status', {'data': '1'})['value']['data']['can_share'])
        r = b.call('coord-data-share', {})
        self.assertTrue(r['ok'], r)
        b._close()
        self.addCleanup(datastore.share_with, None)
        self.a = self.open_pc('PC-A')
        plan = shared_mode.detect(self.root)
        self.assertFalse(plan['need_join'])  # PC A kept the copies it made
        self.b = self.open_pc('PC-B', home=base / 'pc-b')

    def open_pc(self, pc, home=None):
        plan = shared_mode.detect(self.root)
        if home is not None:  # a second PC: its own application folder
            plan['home'], plan['need_join'] = home, True
        sharing = shared_mode.open_shared(plan, account=workspace.account())
        sharing.pc = pc
        bridge = desktop.Bridge(plan['home'], lock_folder=self.root / 'coord', lock_source='shared workspace')
        bridge._coord.pc = pc
        bridge._share(sharing)
        self.addCleanup(bridge._close)
        return bridge

    def load(self, b, role, *files):
        """Pick register files and load each for its month, as the upload screens do."""
        with mock.patch.object(desktop.Bridge, '_dialog', lambda *a, **k: [f for f, _ in files]):
            picked = self.run_op(b, 'files-pick', {'role': role})['files']
        items = [dict(id=x['id'], period=m) for x, (_, m) in zip(picked, files)]
        done = self.run_op(b, 'files-load', {'role': role, 'items': json.dumps(items)})
        self.assertEqual(done['failed'], 0, done)
        return [r['text'] for r in done['files']]

    def run_op(self, b, op, q):
        r = b.call(op, q)
        self.assertTrue(r['ok'], r)
        v = r['value']
        if isinstance(v, dict) and set(v) == {'id'}:
            for _ in range(600):
                j = b.call('job', {'id': v['id']})
                self.assertTrue(j['ok'], j)
                if j['value']['state'] != 'running':
                    return j['value']['result']
                time.sleep(0.05)
            self.fail('job did not finish')
        return v

    def upload(self, b, role, period, data, name, **scope):
        path = Path(self.tmp.name) / name
        path.write_bytes(data)
        b._files[role] = [path]
        return self.run_op(b, 'upload', {'role': role, 'kind': 'official', 'period': period, **scope})

    def test_what_is_switched_off_on_one_pc_is_refused_on_the_other(self):
        me = workspace.account()
        self.run_op(self.a, 'settings-group-save', dict(name='Clerks', level='reviewer', upload='1'))
        self.run_op(self.a, 'feature-save', dict(scope='group', name='Clerks', changes='{"entries.view": false, "reco.conjunction": false}'))
        self.run_op(self.a, 'settings-user-save', dict(account='corp\\clerk', group_name='Clerks', enabled='1'))
        self.b._sharing.sync()
        self.b._actor = 'corp\\clerk'
        self.assertIn('switched off for the group Clerks', self.b.call('entry-list', {})['error'])
        token = self.b.call('coord-status', {'page': 'page-home'})['value']['rights']
        self.run_op(self.a, 'feature-save', dict(scope='person', name='corp\\clerk', changes='{"entries.view": true}'))
        self.b._sharing.sync()
        self.assertTrue(self.b.call('entry-list', {})['ok'])
        self.assertNotEqual(self.b.call('coord-status', {'page': 'page-home'})['value']['rights'], token)  # the open page asks again
        self.b._actor = me
        self.run_op(self.b, 'feature-save', dict(scope='everyone', name='', changes='{"lg.view": false}'))
        self.a._sharing.sync()
        self.assertIn('switched off for everyone', self.a.call('ref-search', dict(role='LG'))['error'])
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))

    def test_months_archived_on_one_pc_are_out_of_use_on_the_other(self):
        head = sorted(e.SPECS['SLP'][1])
        base = {'Reference No': '0101', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Account Code': '41008-135', 'Currency Code': 'USD', 'Amount': '2', 'Amount in Default Currency': '7.32'}
        for n, month in ((1, '2026-01'), (5, '2026-02')):
            p = Path(self.tmp.name) / f'LG {month}.txt'
            p.write_text('|'.join(head) + '\n' + '|'.join((base | {'Other Reference': f'176-285826365{n}-1'}).get(k, '') for k in head))
            self.load(self.a, 'LG', (p, month))
        self.b._sharing.sync()
        r = self.run_op(self.b, 'archive-put', dict(picks='{"LG": ["2026-01"], "Offset Pool": ["2026-01"]}', reason='Closed'))
        self.assertEqual([x['ok'] for x in r['done']], [True, False])  # each kind is a save of its own
        self.a._sharing.sync()
        found = self.run_op(self.a, 'ref-search', dict(role='LG'))
        self.assertEqual((found['total'], found['note']), (1, 'Not searched: LG of 2026-01, in the archive.'))
        self.assertEqual(self.run_op(self.a, '360-search', dict(doc='2858263651'))['sections'], [])
        self.assertEqual([s['key'] for s in self.run_op(self.a, '360-search', dict(doc='2858263651', archives='1'))['sections']], ['lg'])
        self.run_op(self.a, 'archive-back', dict(picks='{"LG": ["2026-01"]}', reason='Needed'))
        self.b._sharing.sync()
        self.assertEqual(self.run_op(self.b, 'ref-search', dict(role='LG'))['total'], 2)
        for b in (self.a, self.b):  # a table a PC made when it first looked reaches the other one with its next save
            self.run_op(b, 'gap-limit-save', dict(maximum='12', reason='Test'))
        self.a._sharing.sync()
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))

    def test_a_folder_of_the_version_before_is_marked_by_an_administrator(self):
        """Nothing is converted. An earlier version, which does not know what is switched off, is refused from then on."""
        marker, last = self.root / replica.MARKER, replica.SAME_APPS[-1]
        info = json.loads(marker.read_text(encoding='utf-8'))
        self.assertEqual(info['app'], replica.APP)
        marker.write_text(json.dumps(dict(info, app=last)), encoding='utf-8')
        for home in (self.a._data, self.b._data):
            for dataset in replica.DATASETS:
                with closing(datastore.connect(home, dataset, publish=False)) as c, c:
                    c.execute(f'UPDATE {replica.STATE} SET app=?', (last,))
        before = fingerprints(self.a._data)
        plan = shared_mode.detect(self.root)
        self.assertTrue(plan['mark'] and not plan['need_join'] and 'marked for this version' in plan['notice'])
        with self.assertRaisesRegex(replica.Unshared, 'Ask an administrator to start this version first'):
            shared_mode.open_shared(dict(plan), account='corp\\nobody')
        self.assertEqual(replica.marker(self.root)['app'], last)
        shared_mode.open_shared(plan, account=workspace.account())
        now = replica.marker(self.root)
        self.assertEqual({k: v for k, v in now.items() if k not in ('app', 'marked')}, {k: v for k, v in info.items() if k != 'app'})
        self.assertEqual((now['app'], fingerprints(self.a._data)), (replica.APP, before))
        with mock.patch.object(replica, 'APP', last), mock.patch.object(replica, 'SAME_APPS', ()):  # the earlier version
            with self.assertRaisesRegex(replica.Unshared, 'another version of the app'):
                shared_mode.detect(self.root)
            self.assertFalse(replica.ready(self.a._data, now['id']))  # nor from this PC's copy, while the folder is away
        self.assertFalse(shared_mode.detect(self.root)['mark'])

    def test_upload_on_one_pc_is_seen_and_processed_on_the_other(self):
        p = '2026-09'
        of = [{'Nominal': '17029', 'Sub Nominal': 'M692', 'Financial Period': p, 'Currency': 'USD', 'Cost Center': '50000',
               'Source Module': 'GL', 'Category': 'Test', 'Reconciliation Code': '7777777777', 'Invoice Number': '',
               'Invoice Date': p + '-01', 'Document Number': '000111', 'Document Seq Name': 'X', 'Batch Source': 'Manual',
               'GL Date': '09/18/2026', 'Currency Conv Rate': '1', 'Accounted Value': '5', 'Entered Value': '5'}]
        slp = [{'Account Code': '17029-692', 'JV Source': 'PAX Level2', 'Other Reference': '176-0000000001-', 'Currency Code': 'USD',
                'Amount': '10', 'Amount in Default Currency': '20'}]
        done = self.upload(self.a, 'OF', p, table('OF', of), 'OF_SEP26.tsv')
        self.assertNotIn('error', done[0], done)
        done = self.upload(self.b, 'SLP', p, table('SLP', slp), 'SLP_SEP26.txt', scope_mode='include', scope_subs='M692')
        self.assertNotIn('error', done[0], done)
        # PC A sees PC B's upload as soon as it looks (a read op shows the background copy, so catch up first).
        self.a._sharing.sync()
        names = sorted(f['name'] for f in self.run_op(self.a, 'files', {}))
        self.assertEqual(names, ['OF_SEP26.tsv', 'SLP_SEP26.txt'])
        # The originals are in the shared folder, not in either PC's own folder.
        with closing(e.db(self.a._data)) as c:
            shas = {r[0] for r in c.execute('SELECT sha FROM files')}
        self.assertEqual(len(shas), 2)
        self.assertTrue(all((self.root / 'objects' / s).is_file() for s in shas))
        self.assertFalse((self.a._data / 'objects').exists() and any((self.a._data / 'objects').iterdir()))
        # PC B generates from files uploaded on both PCs; PC A then opens the run's files.
        gen = self.run_op(self.b, 'generate', {'subs': 'M692', 'periods': p})
        self.assertIn('run', gen)
        self.assertTrue((self.root / 'exception-runs' / gen['run'] / 'summary.json').is_file())
        self.a._sharing.sync()
        options = self.run_op(self.a, 'release-options', {'run': gen['run']})
        self.assertIsInstance(options, (list, dict))
        self.b._sharing.sync()
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))

    def test_lines_uploaded_on_one_pc_load_on_the_other_only_when_needed(self):
        import ticket360
        p = '2026-10'
        ccd = [{'Invoice/Credit Note': '100/10-26', 'Carrier Numeric Code': '176', 'Document Number': f'{i:010d}', 'Billing Currency': 'AED',
                'Billed Amount': '1.25', 'Sale/Refund': 'SALE', 'Process Date': '2026-10-10', 'File Name': 'fixture'} for i in range(1, 51)]
        done = self.upload(self.a, 'CCD', p, table('CCD', ccd), 'CCD4009_OCT26.dlt', scope_mode='all', scope_subs='')
        self.assertNotIn('error', done[0], done)
        head = sorted(e.SPECS['SLP'][1] | {'Level2 JV Remark'})
        base = {'Reference No': '0101', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Other Reference': '176-2858263650-1',
                'Account Code': '41008-135', 'Currency Code': 'USD', 'Amount': '2', 'Amount in Default Currency': '7.32'}
        lg = Path(self.tmp.name) / 'LG_OCT26.TXT'
        lg.write_text('Report preamble\n' + '|'.join(head) + '\n' + '\n'.join('|'.join((base | r).get(k, '') for k in head)
                      for r in ({}, {'Other Reference': '176-2858263651-1'})))
        self.assertEqual(self.load(self.a, 'LG', (lg, p)), ['2 lines added, 0 already registered, 0 without a ticket.'])
        # The lines are in the shared folder as small files, not in a change file or a full copy.
        self.assertEqual(len(list((self.root / 'lines' / 'ccd').glob('*.parquet'))), 1)
        self.assertEqual(len(list((self.root / 'lines' / 'ref_line').glob('*.parquet'))), 1)
        self.b._sharing.sync()
        self.assertEqual(linefiles.present(self.b._data), [])
        # PC B's screens load what they need when they need it.
        found = self.run_op(self.b, 'ref-search', {'role': 'LG', 'doc': '2858263651'})
        self.assertEqual(found['total'], 1)
        tie = self.run_op(self.b, 'ccd', {'invoice': '100/10-26', 'currency': 'AED', 'period': p, 'expected': '-62.50'})
        self.assertEqual(tie['status'], 'STANDALONE_FILE_TIE', tie)
        self.assertEqual({t for t, *_ in linefiles.present(self.b._data)}, {'ccd', 'ref_line'})
        self.assertEqual({k: self.b._sharing.lines_info()[k] for k in ('loaded', 'shared')}, dict(loaded=2, shared=3))  # not the signatures: only an upload needs them
        # A duplicate LG line uploaded on PC B is still found, against the lines PC A uploaded.
        again = Path(self.tmp.name) / 'LG_OCT26_again.TXT'
        again.write_text(lg.read_text() + '\n' + '|'.join((base | {'Other Reference': '176-2858263652-1'}).get(k, '') for k in head))
        self.assertEqual(self.load(self.b, 'LG', (again, '2026-11')), ['1 lines added, 2 already registered, 0 without a ticket.'])
        self.a._sharing.sync()
        self.assertEqual(ticket360.reference(self.a._data, 'LG')['total'], 3)

    def test_a_ccd_difference_loaded_on_one_pc_is_read_and_removed_on_the_other(self):
        p = '2026-10'
        line = lambda n, amount: {'Invoice/Credit Note': '100/10-26', 'Carrier Numeric Code': '176', 'Document Number': f'{n:010d}', 'Billing Currency': 'AED', 'Billed Amount': amount,
                                  'Sale/Refund': 'SALE', 'Process Date': '2026-10-10', 'File Name': 'fixture'}
        self.upload(self.a, 'CCD', p, table('CCD', [line(1, '1.25'), line(2, '2.25'), line(3, '3.25')]), 'CCD4009_OCT26.dlt', scope_mode='all', scope_subs='')
        newer = Path(self.tmp.name) / 'CCD4009_OCT26_v2.dlt'
        ties = lambda b, expected: self.run_op(b, 'ccd', {'invoice': '100/10-26', 'currency': 'AED', 'period': p, 'expected': expected})['status']

        def difference(b, rows, gone):
            newer.write_bytes(table('CCD', rows))
            with mock.patch.object(desktop.Bridge, '_dialog', lambda *a, **k: newer):
                found = self.run_op(b, 'ccd-diff-pick', {'month': p})
            return found, self.run_op(b, 'ccd-diff-load', {'proof': found['proof'], 'reason': 'newer file', 'gone': gone})
        # PC B holds no CCD line yet: it fetches those of the month to compare.
        self.b._sharing.sync()
        found, done = difference(self.b, [line(1, '1.25'), line(2, '9.00'), line(4, '4.00')], '0')
        self.assertEqual([found[k] for k in ('same', 'added', 'changed', 'gone')], [1, 1, 1, 1])
        self.a._sharing.sync()
        self.assertEqual(ties(self.a, '-17.50'), 'STANDALONE_FILE_TIE')
        # A difference that only takes a line out has no lines of its own.
        found, last = difference(self.a, [line(1, '1.25'), line(2, '9.00'), line(4, '4.00')], '1')
        self.assertEqual([found[k] for k in ('same', 'added', 'changed', 'gone')], [3, 0, 0, 1])
        self.b._sharing.sync()
        self.assertEqual(ties(self.b, '-14.25'), 'STANDALONE_FILE_TIE')
        self.assertIn('Remove that first', self.job_error(self.b, 'source-remove', {'id': str(done['id']), 'reason': 'wrong'}))
        self.run_op(self.b, 'source-remove', {'id': str(last['id']), 'reason': 'not complete'})
        self.a._sharing.sync()
        self.assertEqual(ties(self.a, '-17.50'), 'STANDALONE_FILE_TIE')
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))

    def job_error(self, b, op, q):
        """What a job that must fail says."""
        job = b.call(op, q)['value']
        while (r := b.call('job', job))['ok']:
            self.assertEqual(r['value']['state'], 'running', r)
            time.sleep(0.05)
        return r['error']

    def test_registers_loaded_on_one_pc_are_on_the_other(self):
        base = Path(self.tmp.name)
        def put(name, text):
            (base / name).write_text(text); return base / name
        emds = [(put(f'EMD {m}.csv', f'EMD Number,Associated Ticket,Currency,Amount\n176-820000000{i},176-240000000{i},EUR,1{i}.5\n'), p)
                for i, (m, p) in enumerate((('SEP-26', '2026-09'), ('OCT-26', '2026-10')))]
        self.assertEqual(len(self.load(self.a, 'EMD', *emds)), 2)
        self.load(self.a, 'Exchange rates', (put('fx.csv', 'Currency,Month,Rate\nEUR,2026-09,4.3\n'), ''))
        self.assertEqual(len(list((self.root / 'lines' / 'emd_row').glob('*.parquet'))), 2)
        self.b._sharing.sync()
        self.assertEqual(self.run_op(self.b, 'rates-search', {'ccy': 'EUR'})['rows'][0][:3], ['2026-09', 'EUR', '4.3'])
        found = self.run_op(self.b, 'emd-search', {'doc': '176-2400000001'})
        self.assertEqual([[r[0], *r[4:7], r[9]] for r in found['rows']], [['1768200000001', '2026-10', 'EUR', '11.50', '1762400000001']])
        self.load(self.b, 'EMD', (put('late.csv', 'EMD Number,Associated Ticket,Currency,Amount\n176-8200000000,176-2400000000,EUR,10.5\n176-8200000009,,EUR,1\n'), '2026-11'))
        self.a._sharing.sync()
        self.assertEqual(self.run_op(self.a, 'emd-search', {})['total'], 3)

    def test_register_values_on_two_pcs(self):
        """One PC loads the registers and the reissues, the other computes the values, and both see them."""
        docs, base = [f'28582000{i:02d}' for i in range(7)], Path(self.tmp.name)
        (base / 'lg.txt').write_text(slp_text('LG', [(d, '-5.00') for d in docs[:3]]))
        (base / 'emd.csv').write_text('EMD Number,Coupon,Associated Ticket,Currency,Amount\n' + f'1768200000001,1,{docs[0]},USD,10\n1768200000001,2,{docs[0]},USD,20\n')
        (base / 'reissue.csv').write_text(f'ORIGINAL TICKET,REISSUED TICKET\n{docs[0]},{docs[6]}\n')

        def lines():
            with closing(pool.db(self.a._data)) as c, c:
                c.execute("INSERT INTO scope(sub,last,active,balance) VALUES('M164','2026-09',1,'35')")
                for d in docs:
                    pool.insert(c, 'M164', '2026-09', 'SLP', d, '', '', 'AED', '5.00', '5.00', 'x', 1, 'open', gl_date='09/18/2026', tag='Sale')
        self.a._sharing.run('Lines for the test', lines)
        self.load(self.a, 'LG', (base / 'lg.txt', '2026-09')); self.load(self.a, 'EMD', (base / 'emd.csv', '2026-09')); self.load(self.a, 'Reissue', (base / 'reissue.csv', '2026-09'))
        self.b._sharing.sync()
        plain = lambda r: {k: v for k, v in r.items() if k != 'at'}
        values = lambda b: [plain(r) for r in self.run_op(b, 'values-page', {'lines': json.dumps([['M164', d, 'AED'] for d in (docs[0], docs[6])])})['rows']]
        self.assertEqual((values(self.a), values(self.b)), ([{}, {}], [{}, {}]))
        want = [dict(lg='-5.00', c1='USD 10.00', c2='USD 20.00', emd='USD 30.00'), dict(lg_r='-5.00', c1_r='USD 10.00', c2_r='USD 20.00', emd_r='USD 30.00')]
        self.assertEqual(self.run_op(self.b, 'values-run', {})['documents'], 7)
        self.a._sharing.sync()
        # The other PC copies the file with the values when it first needs it.
        here = linefiles.folder(self.a._data, register_values.TABLE)
        self.assertEqual(list(here.glob('*.parquet')) if here.is_dir() else [], [])
        self.assertEqual((values(self.b), values(self.a)), (want, want))
        self.assertEqual(len(list(here.glob('*.parquet'))), 1)
        self.assertEqual(self.run_op(self.a, 'values-summary', {}), self.run_op(self.b, 'values-summary', {}))
        self.assertEqual(self.run_op(self.a, 'pool-list', {})['values']['actor'], self.b._actor)
        self.assertEqual(fingerprints(self.a._data)['pool'], fingerprints(self.b._data)['pool'])
        # What is loaded later changes nothing on either PC until one of them computes again.
        (base / 'more.txt').write_text(slp_text('LG', [(d, '-1.00') for d in docs[:3]]))
        self.load(self.a, 'LG', (base / 'more.txt', '2026-10')); self.b._sharing.sync()
        self.assertEqual((values(self.b), values(self.a), self.run_op(self.b, 'pool-list', {})['values']['changed']), (want, want, ['LG']))
        # Another PC saves while one computes: the values are kept all the same, without working them out twice.
        real, runs = register_values.conjunctions, []

        def meanwhile(db):
            runs.append(1)
            self.a._sharing.run('For the test', lambda: note(self.a))
            return real(db)

        def note(b):
            with closing(pool.db(b._data)) as c, c:
                c.execute("UPDATE item SET comment='Seen' WHERE doc=?", (docs[1],))
        with mock.patch.object(register_values, 'conjunctions', meanwhile):
            self.assertEqual(self.run_op(self.b, 'values-run', {})['documents'], 7)
        self.a._sharing.sync()
        want[0]['lg'] = want[1]['lg_r'] = '-6.00'
        self.assertEqual((values(self.a), values(self.b), len(runs)), (want, want, 1))
        with closing(pool.db(self.b._data)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM item WHERE comment=?', ('Seen',)).fetchone()[0], 1)
        # Coupons of a file that an earlier version loaded: one PC reads them, the other has them with the next change.
        def forget():
            with closing(e.db(self.a._data)) as c, c:
                c.execute('DELETE FROM emd_coupon')
        self.a._sharing.run('For the test', forget)
        self.b._sharing.sync()
        self.assertEqual(self.run_op(self.b, 'values-options', {})['unread'], 1)
        self.assertEqual(self.run_op(self.b, 'emd-coupons', {}), dict(files=1, lost=[]))
        self.a._sharing.sync()
        self.assertEqual((self.run_op(self.a, 'values-options', {})['unread'], values(self.a), values(self.b)), (0, want, want))
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))

    def test_who_loaded_a_file_on_two_pcs(self):
        """Both PCs show who loaded a file. For one without a user the history of the locks on the shared folder is looked up."""
        of = lambda p: table('OF', [{'Nominal': '17029', 'Sub Nominal': 'M692', 'Financial Period': p, 'Currency': 'AED', 'Batch Source': 'RAPID', 'Accounted Value': '5', 'Entered Value': '5'}])
        self.a._actor = 'corp\\ana'; self.a._coord.account = 'corp\\ana'; self.b._actor = 'corp\\ben'; self.b._coord.account = 'corp\\ben'
        for who in ('corp\\ana', 'corp\\ben'):
            self.a._actor = workspace.account(); self.run_op(self.a, 'settings-user-save', dict(account=who, group_name='Administrators', enabled='1', name=''))
        self.b._sharing.sync()
        self.a._actor = 'corp\\ana'
        time.sleep(1.1)  # the history counts in seconds
        self.upload(self.a, 'OF', '2026-09', of('2026-09'), 'OF_SEP26.tsv')
        time.sleep(1.1)
        self.upload(self.b, 'OF', '2026-10', of('2026-10'), 'OF_OCT26.tsv')
        self.a._sharing.sync()
        board = lambda b: self.run_op(b, 'files-board', {})
        who = lambda b: {f['name']: f['by'] for f in board(b)['files']}
        want = {'OF_SEP26.tsv': 'corp\\ana', 'OF_OCT26.tsv': 'corp\\ben'}
        self.assertEqual((who(self.a), who(self.b)), (want, want))

        def forget():  # as the version before left them
            with closing(e.db(self.a._data)) as c, c:
                c.execute('DELETE FROM source_audit')
        self.a._sharing.run('For the test', forget)
        self.b._sharing.sync()
        self.assertEqual((board(self.b)['unknown'], who(self.b)), (2, dict.fromkeys(want)))
        self.assertEqual(list(self.run_op(self.b, 'files-who', {})), [2, 0])
        self.a._sharing.sync()
        self.assertEqual((who(self.a), board(self.a)['unknown'], fingerprints(self.a._data)['inputs'] == fingerprints(self.b._data)['inputs']), (want, 0, True))

    def test_file_review_and_its_comparisons_on_two_pcs(self):
        """Files loaded on one PC are reviewed on the other, and what is changed on the comparisons is the same for both."""
        p = '2026-09'
        of = [{'Nominal': '17029', 'Sub Nominal': 'M692', 'Financial Period': p, 'Currency': 'AED', 'Batch Source': 'RAPID', 'Accounted Value': v, 'Entered Value': v} for v in ('20', '5.50')]
        slp = [{'Account Code': '17029-692', 'JV Source': 'PAX Level2', 'Other Reference': '176-0000000001-', 'Currency Code': 'AED', 'Amount': '20', 'Amount in Default Currency': '20'}]
        self.upload(self.a, 'OF', p, table('OF', of), 'OF_SEP26.tsv')
        self.upload(self.a, 'SLP', p, table('SLP', slp), 'SLP_SEP26.txt', scope_mode='include', scope_subs='M692')
        self.b._sharing.sync()
        ids = {f['role']: str(f['id']) for f in self.run_op(self.b, 'input-review-files', {})}
        ask = dict(sub='M692', period=p, of=ids['OF'], slp=ids['SLP'])
        rapid = lambda b: next(tuple(x['amounts']) + (x['result'],) for x in self.run_op(b, 'input-review-run', ask)['results'] if x['key'] == 'rapid')
        self.assertEqual(rapid(self.b), ('20.00', '25.50', '-5.50', 'Difference'))
        self.assertEqual(list((self.root / 'objects').glob('*.copy')), [])
        names = lambda b: [c['name'] for c in self.run_op(b, 'input-review-setup', {})['checks'] if c['active']]
        first = names(self.a)
        self.assertEqual((names(self.b), 'Exchange vs SLP' in first), (first, True))
        self.run_op(self.a, 'input-review-save', dict(key='rapid', name='SLP vs OF RAPID', left='=SUM(SLP[Amount in Default Currency])', right='=SUMIFS(OF[Accounted Value], OF[Batch Source], "RAPID")', tolerance='6'))
        # The other PC saves before it has seen that. It gets it first, so nothing is lost.
        self.run_op(self.b, 'input-review-save', dict(name='SLP lines', left='=COUNTA(SLP[JV Source])'))
        self.a._sharing.sync()
        self.assertEqual((names(self.a), names(self.b)), ([*first, 'SLP lines'],) * 2)
        self.assertEqual((rapid(self.a), rapid(self.b)), (('20.00', '25.50', '-5.50', 'Tied'),) * 2)
        self.assertEqual(self.run_op(self.a, 'input-review-changes', {}), self.run_op(self.b, 'input-review-changes', {}))
        self.run_op(self.b, 'input-review-change', dict(key='rapid', what='restore'))
        self.a._sharing.sync()
        self.assertEqual(rapid(self.a)[-1], 'Difference')
        self.assertEqual(fingerprints(self.a._data)['inputs'], fingerprints(self.b._data)['inputs'])

    def test_a_register_file_removed_on_one_pc_leaves_the_other(self):
        base = Path(self.tmp.name)

        def emds(name, *numbers):
            (base / name).write_text('EMD Number,Associated Ticket,Currency,Amount\n' + ''.join(f'176-{n:010d},,EUR,{n}\n' for n in numbers))
            return base / name

        def seen(b):
            b._sharing.sync()
            return sorted((r[0][3:].lstrip('0'), r[4], r[7]) for r in self.run_op(b, 'emd-search', {'size': 100})['rows'])
        self.load(self.a, 'EMD', (emds('one.csv', 1, 2, 3), '2026-08'), (emds('two.csv', 3, 4), '2026-09'), (emds('three.csv', 5), '2026-10'))
        first = [('1', '2026-08', 'one.csv'), ('2', '2026-08', 'one.csv'), ('3', '2026-08', 'one.csv'), ('4', '2026-09', 'two.csv'), ('5', '2026-10', 'three.csv')]
        self.assertEqual(seen(self.b), first)  # PC B now holds the lines of all three
        ids = {f['name']: f['id'] for f in self.run_op(self.b, 'register-files', {'role': 'EMD'})['files']}
        # PC A removes the first file: number 3 stays, with the file that also has it.
        self.run_op(self.a, 'register-remove', {'role': 'EMD', 'id': str(ids['one.csv']), 'reason': 'wrong month'})
        after = [('3', '2026-09', 'two.csv'), ('4', '2026-09', 'two.csv'), ('5', '2026-10', 'three.csv')]
        self.assertEqual(seen(self.a), after)
        self.assertEqual(seen(self.b), after)
        # The last file is removed and another takes its ID: PC B must not show the old lines for it.
        self.run_op(self.b, 'register-remove', {'role': 'EMD', 'id': str(ids['three.csv']), 'reason': 'wrong file'})
        self.load(self.b, 'EMD', (emds('four.csv', 6, 7), '2026-11'))
        self.assertEqual({f['name']: f['id'] for f in self.run_op(self.b, 'register-files', {'role': 'EMD'})['files']}['four.csv'], ids['three.csv'])
        self.run_op(self.a, 'register-month', {'role': 'EMD', 'id': str(ids['two.csv']), 'period': '2026-07', 'reason': 'typed wrong'})
        last = [('3', '2026-07', 'two.csv'), ('4', '2026-07', 'two.csv'), ('6', '2026-11', 'four.csv'), ('7', '2026-11', 'four.csv')]
        self.assertEqual(seen(self.a), last)
        self.assertEqual(seen(self.b), last)
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))
        # A PC that joins now downloads the same register.
        c = self.open_pc('PC-C', home=base / 'pc-c' / 'copy')
        self.assertEqual(seen(c), last)

    def test_admin_changes_and_access_are_shared(self):
        self.run_op(self.a, 'settings-group-save', {'name': 'Auditors', 'level': 'viewer', 'subs': '', 'release': '0', 'upload': '0'})
        self.b._sharing.sync()
        groups = {g['name'] for g in self.run_op(self.b, 'settings-users', {})['groups']}
        self.assertIn('Auditors', groups)
        status = self.run_op(self.b, 'coord-status', {'data': '1'})['data']
        self.assertEqual(status['mode'], 'shared')
        self.assertEqual(status['versions']['access'], 1)
        self.assertIn('PC-A', status['last_from'])
        # The data folder cannot be switched while a PC works on the shared workspace.
        r = self.b.call('settings-folder-save', {'folder': 'x'})
        self.assertIn('shared workspace', r['error'])
        self.assertFalse(self.run_op(self.b, 'settings-status', {})['can_switch'])

    def test_same_moment_saves_from_two_pcs(self):
        """Both PCs save settings at the same time; each save lands once and both copies agree."""
        errors = []

        def worker(b, tag):
            for i in range(8):
                for _ in range(400):  # like a user, wait while the other PC holds the Settings lock
                    r = b.call('settings-group-save', {'name': f'G {tag} {i}', 'level': 'viewer', 'subs': '', 'release': '0', 'upload': '0'})
                    if r['ok'] or 'is in use by' not in r['error']:
                        break
                    time.sleep(0.02)
                if not r['ok']:
                    errors.append(r['error'])
        threads = [threading.Thread(target=worker, args=(self.a, 'a')), threading.Thread(target=worker, args=(self.b, 'b'))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.a._sharing.sync()
        self.b._sharing.sync()
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))
        groups = {g['name'] for g in self.run_op(self.a, 'settings-users', {})['groups']}
        self.assertEqual(len([x for x in groups if x.startswith('G ')]), 16)

    def test_long_job_on_one_pc_holds_back_saves_on_the_other(self):
        actor = workspace.account()
        group = lambda name: {'name': name, 'level': 'viewer', 'subs': '', 'release': '0', 'upload': '0'}
        saved_once, finish = threading.Event(), threading.Event()

        def job():  # a background job that saves twice, like generation over several scopes
            workspace.save_group(self.a._data, actor, group('Job 1'))
            saved_once.set()
            finish.wait(90)
            workspace.save_group(self.a._data, actor, group('Job 2'))
            return 'done'
        t = threading.Thread(target=lambda: self.a._sharing.run('generate', job, long=True))
        t.start()
        self.assertTrue(saved_once.wait(90))
        with mock.patch.object(replica, 'WAIT_FOR_SAVE', 0.5):
            r = self.b.call('settings-group-save', group('From B'))
        self.assertFalse(r['ok'])
        self.assertIn('is saving a large change (generate)', r['error'])
        finish.set()
        t.join(90)
        self.run_op(self.b, 'settings-group-save', group('From B'))
        self.a._sharing.sync()
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))
        names = [g['name'] for g in self.run_op(self.a, 'settings-users', {})['groups']]
        self.assertTrue({'Job 1', 'Job 2', 'From B'} <= set(names))

    def test_offline_share_pauses_changes_and_keeps_viewing(self):
        s = self.a._sharing
        real = s.root
        blocker = Path(self.tmp.name) / 'unreachable'
        blocker.write_text('')
        s.root = blocker / 'share'  # every file operation in it fails, as on a dropped network share
        try:
            r = self.a.call('settings-group-save', {'name': 'Offline', 'level': 'viewer', 'subs': '', 'release': '0', 'upload': '0'})
            self.assertFalse(r['ok'])
            self.assertIn('cannot be reached', r['error'])
            self.assertTrue(self.a.call('files', {})['ok'])
        finally:
            s.root = real
        self.run_op(self.a, 'settings-group-save', {'name': 'Back', 'level': 'viewer', 'subs': '', 'release': '0', 'upload': '0'})
        # At the next start, an unreachable shared folder opens this PC's copy, not its old local data.
        gone = Path(self.tmp.name) / 'gone' / 'share'
        shared_mode.remember(gone, s.ident)
        plan = shared_mode.detect(gone)
        self.assertEqual((plan['online'], plan['need_join'], plan['home']), (False, False, self.a._data))
        self.assertIn('cannot be reached', plan['notice'])

    def test_backup_of_shared_workspace_restores_as_local(self):
        import zipfile
        dest = Path(self.tmp.name) / 'backup.zip'
        import close_tools
        close_tools.backup(self.a._data, dest)
        with zipfile.ZipFile(dest) as z:
            out = Path(self.tmp.name) / 'restored'
            z.extractall(out)
        with closing(datastore.scratch(out / 'exception_pool.sqlite')) as c:
            self.assertIsNone(replica.state(c))
            self.assertEqual(c.execute("SELECT count(*) FROM sqlite_master WHERE name LIKE '\\_rc\\_%' ESCAPE '\\'").fetchone()[0], 0)



class NetworkDataFolder(unittest.TestCase):
    """Settings > Data folder with a network folder shares the data there, or joins what is already shared."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.net = self.base / 'server' / '17029data'
        self.net.mkdir(parents=True)
        import shared_root
        self.shared_root = shared_root
        self.patch(shared_mode, 'base', lambda: self.base / 'appdata-a')
        self.patch(shared_root, 'profile_file', lambda: self.base / 'setting-a.json')
        self.patch(shared_root, 'is_network', lambda p: str(p).startswith(str(self.base / 'server')))
        self.addCleanup(datastore.share_with, None)

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def bridge(self, folder):
        b = desktop.Bridge(folder)
        self.addCleanup(b._close)
        return b

    def save_folder(self, b, folder, new='0'):
        b._selected_folder = folder
        r = b.call('settings-folder-save', {'folder': str(folder), 'new': new})
        self.assertTrue(r['ok'], r)
        for _ in range(600):
            j = b.call('job', {'id': r['value']['id']})
            if j['ok'] and j['value']['state'] != 'running':
                return j['value']
            if not j['ok']:
                return j
            time.sleep(0.05)
        self.fail('job did not finish')

    def test_first_pc_shares_then_another_pc_joins(self):
        a = self.bridge(self.base / 'pc-a-data')
        workspace.save_group(a._data, a._actor, {'name': 'Team', 'level': 'viewer', 'subs': '', 'release': '0', 'upload': '0'})
        done = self.save_folder(a, self.net)
        self.assertIn("This PC's data is now shared in", done['result'])
        self.assertIsNotNone(replica.marker(self.net))
        self.assertEqual(self.shared_root.configured(), self.net)
        plan = shared_mode.detect(self.shared_root.configured())
        self.assertFalse(plan['need_join'])  # the sharing PC keeps the copies it made
        self.assertTrue(datastore.is_workspace(a._data), 'the local data folder is left as it was')
        # Another PC chooses the same folder in its own Settings.
        self.patch(shared_mode, 'base', lambda: self.base / 'appdata-b')
        self.patch(self.shared_root, 'profile_file', lambda: self.base / 'setting-b.json')
        b = self.bridge(self.base / 'pc-b-data')
        done = self.save_folder(b, self.net)
        self.assertIn('holds the shared workspace', done['result'])
        self.assertEqual(self.shared_root.configured(), self.net)
        plan = shared_mode.detect(self.net)
        self.assertTrue(plan['need_join'])
        shared_mode.open_shared(plan, account=workspace.account())
        self.assertIn('Team', {g['name'] for g in workspace.access_list(plan['home'], workspace.account())['groups']})

    def test_folder_with_other_files_gets_a_subfolder(self):
        (self.net / 'pilot.sqlite').write_bytes(b'copied by hand')
        a = self.bridge(self.base / 'pc-a-data')
        done = self.save_folder(a, self.net)
        sub = self.net / shared_mode.SUBFOLDER
        self.assertIn(shared_mode.SUBFOLDER, done['result'])
        self.assertIsNotNone(replica.marker(sub))
        self.assertEqual((self.net / 'pilot.sqlite').read_bytes(), b'copied by hand')
        self.assertEqual(self.shared_root.configured(), sub)
        self.patch(self.shared_root, 'profile_file', lambda: self.base / 'setting-b.json')
        b = self.bridge(self.base / 'pc-b-data')
        self.assertIn('holds the shared workspace', self.save_folder(b, self.net)['result'])
        self.assertEqual(self.shared_root.configured(), sub)

    def test_new_workspace_option_and_local_folders(self):
        a = self.bridge(self.base / 'pc-a-data')
        done = self.save_folder(a, self.net, new='1')
        self.assertFalse(done.get('ok', True) and 'result' in done and 'shared in' in str(done['result']))
        self.assertIn('Use an existing Project 17029 workspace', json.dumps(done))
        self.assertIsNone(replica.marker(self.net))
        self.assertIsNone(self.shared_root.configured())
        # A local folder still goes to the data folder setting (refused here: a test bridge has no saved setting).
        local = self.base / 'other-local'
        local.mkdir()
        a._selected_folder = local
        r = a.call('settings-folder-save', {'folder': str(local), 'new': '1'})
        self.assertIn('explicit data directory', r.get('error', ''))


class LocalTidy(unittest.TestCase):
    def test_only_the_current_working_copy_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            with mock.patch.object(shared_mode, 'base', lambda: base):
                old = base / ('a' * 12); old.mkdir(); (old / 'pilot.sqlite').write_bytes(b'x' * 2_000_000)
                cur = base / ('b' * 12); cur.mkdir(); (cur / 'pilot.sqlite').write_bytes(b'keep')
                (cur / '.123.inputs.part').write_bytes(b'unfinished download')
                other = base / 'notes'; other.mkdir()
                shared_mode.tidy('b' * 32)
                self.assertFalse(old.exists())
                self.assertEqual((cur / 'pilot.sqlite').read_bytes(), b'keep')
                self.assertEqual(list(cur.glob('.*.part')), [])
                self.assertTrue(other.exists(), 'only working copies are removed')


class NewScreens(TwoPCs):
    """What one PC uploads, declares and splits is there on the other, and its dashboard follows."""
    def test_originals_sides_and_dashboard(self):
        a, b = self.a, self.b
        folder = Path(self.tmp.name)
        given = folder / 'emd list.csv'
        given.write_bytes(b'EMD,Currency,Amount\r\n1762858000009,AED,5\r\n')
        a._dialog = lambda **k: [given] if k.get('multiple') else given
        listed = self.run_op(a, 'files-pick', {'role': 'EMD'})['files']
        self.run_op(a, 'files-load', {'role': 'EMD', 'items': json.dumps([dict(id=x['id'], role='EMD', period='2026-09', columns=x.get('columns')) for x in listed])})
        with closing(pool.db(a._data)) as c, c:
            c.executemany("INSERT INTO scope VALUES(?,'2026-08',1,'0')", [('M164',), ('M900',)])
            for i, sub in enumerate(('M164', 'M164', 'M900')):
                pool.insert(c, sub, '2026-08', 'SLP', f'285800000{i}', '', '', 'AED', '1', '10.00', 'x', i, 'open')
            pool.insert(c, 'M164', '2026-08', 'Receivables', '', '', 'INV1', 'AED', '100', '100.00', 'x', 9, 'pending', 'Awaiting breakup')
        b._sharing.sync()
        self.assertEqual(self.run_op(b, 'dashboard', {'kind': 'subs', 'by': 'line'})['total'], {'debit': [4, '130.00']})
        self.run_op(a, 'side-save', {'sub': 'M900', 'to': 'credit', 'debit': 'M164', 'reason': 'x'})
        uid = self.run_op(a, 'ar-pending', {'size': '25'})['uids'][0]
        self.assertEqual(self.run_op(a, 'ar-split', {'uid': uid, 'parts': json.dumps([dict(doc='2858000002', aed='40')]), 'reason': 'x'})['left'], '60.00')
        b._sharing.sync()
        r = self.run_op(b, 'dashboard', {'kind': 'pairs', 'by': 'doc'})
        self.assertEqual(r['table']['rows'], [['M164', 'M900', '120.00', '10.00', '130.00', 1, '50.00']])
        self.assertEqual([x['side'] for x in self.run_op(b, 'side-list', {})['rows']], ['debit', 'credit'])
        self.assertEqual(self.run_op(b, 'pool-list', {'side': 'credit', 'size': '25'})['total'], 1)
        # The file is in the shared folder, by its month, and comes back byte for byte.
        f, = self.run_op(b, 'originals', {})
        self.assertTrue(next((self.root / 'uploaded-files' / f['month']).rglob('emd list.csv')).is_file())
        out = folder / 'back.csv'
        b._dialog = lambda **k: out
        self.run_op(b, 'original-save', {'key': f['key']})
        self.assertEqual(out.read_bytes(), given.read_bytes())
        self.assertEqual(self.run_op(b, 'originals-clear', {'month': f['month'], 'count': '1'})['removed'], 1)
        a._sharing.sync()
        self.assertEqual(self.run_op(a, 'originals', {}), [])
        self.assertEqual(fingerprints(a._data), fingerprints(b._data))

    def test_a_group_with_its_files_is_followed_on_both(self):
        a, b = self.a, self.b
        folder = Path(self.tmp.name)
        given = folder / 'bank reply.msg'
        given.write_bytes(b'mail' * 1000)
        with closing(pool.db(a._data)) as c, c:
            c.execute("INSERT INTO scope VALUES('M164','2026-08',1,'0')")
            for i, aed in enumerate(('10.00', '20.00')):
                pool.insert(c, 'M164', '2026-08', 'SLP', f'285800000{i}', '', '', 'AED', '1', aed, 'x', i, 'open')
        b._sharing.sync()
        uids = [r[12] for r in self.run_op(b, 'pool-list', {'size': '25'})['rows']]
        n = self.run_op(a, 'issue-save', {'title': 'One matter'})['id']
        self.run_op(a, 'issue-add', {'id': n, 'uids': uids[0]})
        b._sharing.sync()
        b._dialog = lambda **k: [given]
        self.assertEqual(self.run_op(b, 'attach-add', {'kind': 'group', 'key': n, 'note': 'Reply'})['added'], 1)
        self.run_op(b, 'issue-add', {'id': n, 'uids': uids[1]})
        self.run_op(b, 'issue-say', {'id': n, 'text': 'Seen on the other PC'})
        a._sharing.sync()
        r = self.run_op(a, 'issue-read', {'id': n})
        self.assertEqual((r['open_aed'], [f['name'] for f in r['files']], r['notes'][0]['text']), ('30.00', [given.name], 'Seen on the other PC'))
        # The file is on the shared folder only, and comes back byte for byte.
        kept = [p for p in (self.root / 'attachments').rglob('*') if p.is_file()]
        self.assertEqual(len(kept), 1)
        self.assertFalse(any((Path(x._data) / 'attachments').exists() for x in (a, b)))
        out = folder / 'back.msg'
        a._dialog = lambda **k: out
        self.run_op(a, 'attach-save', {'id': str(r['files'][0]['id'])})
        self.assertEqual(out.read_bytes(), given.read_bytes())
        self.run_op(b, 'attach-remove', {'id': str(r['files'][0]['id'])})
        self.assertFalse(kept[0].exists())
        a._sharing.sync()
        self.assertEqual(self.run_op(a, 'attach-list', {'kind': 'group', 'key': n})['rows'], [])
        self.assertEqual(fingerprints(a._data)['pool'], fingerprints(b._data)['pool'])


if __name__ == '__main__':
    unittest.main()
