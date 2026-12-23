"""Two PCs on one shared workspace, through the desktop bridge: what one uploads and processes, the other sees."""
import io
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
import generation as g
import pool
import replica
import shared_mode
import workspace
from test_compact import downgrade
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
        self.assertEqual(len(list((self.root / 'lines' / 'ccd').glob('*.gz'))), 1)
        self.assertEqual(len(list((self.root / 'lines' / 'ref_line').glob('*.gz'))), 1)
        self.b._sharing.sync()
        with closing(e.db(self.b._data)) as c:  # (the LG table itself is made on PC B when a screen first needs it)
            self.assertEqual(c.execute('SELECT count(*) FROM ccd').fetchone()[0], 0)
            self.assertFalse(c.execute("SELECT 1 FROM sqlite_master WHERE name='ref_line'").fetchone())
        # PC B's screens load what they need when they need it.
        found = self.run_op(self.b, 'ref-search', {'role': 'LG', 'doc': '2858263651'})
        self.assertEqual(found['total'], 1)
        tie = self.run_op(self.b, 'ccd', {'invoice': '100/10-26', 'currency': 'AED', 'period': p, 'expected': '-62.50'})
        self.assertEqual(tie['status'], 'STANDALONE_FILE_TIE', tie)
        with closing(e.db(self.b._data)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM ccd').fetchone()[0], 50)
        self.assertEqual(self.b._sharing.lines_info()['loaded'], 2)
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
        self.assertEqual(len(list((self.root / 'lines' / 'emd_row').glob('*.gz'))), 2)
        self.b._sharing.sync()
        self.assertEqual(self.run_op(self.b, 'rates-search', {'ccy': 'EUR'})['rows'][0][:3], ['2026-09', 'EUR', '4.3'])
        found = self.run_op(self.b, 'emd-search', {'doc': '176-2400000001'})
        self.assertEqual([r[:6] for r in found['rows']], [['1768200000001', '1762400000001', '2026-10', 'EUR', '11.50', None]])
        self.load(self.b, 'EMD', (put('late.csv', 'EMD Number,Associated Ticket,Currency,Amount\n176-8200000000,176-2400000000,EUR,10.5\n176-8200000009,,EUR,1\n'), '2026-11'))
        self.a._sharing.sync()
        self.assertEqual(self.run_op(self.a, 'emd-search', {})['total'], 3)

    def test_a_register_file_removed_on_one_pc_leaves_the_other(self):
        base = Path(self.tmp.name)

        def emds(name, *numbers):
            (base / name).write_text('EMD Number,Associated Ticket,Currency,Amount\n' + ''.join(f'176-{n:010d},,EUR,{n}\n' for n in numbers))
            return base / name

        def seen(b):
            b._sharing.sync()
            return sorted((r[0][3:].lstrip('0'), r[2], r[6]) for r in self.run_op(b, 'emd-search', {'size': 100})['rows'])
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
            finish.wait(10)
            workspace.save_group(self.a._data, actor, group('Job 2'))
            return 'done'
        t = threading.Thread(target=lambda: self.a._sharing.run('generate', job, long=True))
        t.start()
        self.assertTrue(saved_once.wait(10))
        with mock.patch.object(replica, 'WAIT_FOR_SAVE', 0.5):
            r = self.b.call('settings-group-save', group('From B'))
        self.assertFalse(r['ok'])
        self.assertIn('is saving a large change (generate)', r['error'])
        finish.set()
        t.join(10)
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


def _old_snapshot(root, dataset, local, n, ident, account, pc):
    """A full copy the way the previous version saved it: one file, listed in <n>.json."""
    import hashlib, shutil
    folder = Path(root) / 'snap' / dataset
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(Path(local).read_bytes()).hexdigest()
    shutil.copyfile(local, folder / f'{n:010d}-{digest[:16]}.sqlite')
    (folder / f'{n:010d}.json').write_text(json.dumps(dict(format=1, app=replica.PREVIOUS_APPS[0], shared=ident, dataset=dataset, version=n,
                                                           file=f'{n:010d}-{digest[:16]}.sqlite', sha256=digest)), encoding='utf-8')
    return n


class EarlierBuild(unittest.TestCase):
    """A folder shared by an earlier build with the same files: used as it is, and closed to that build from then on."""
    OLD = replica.SAME_FILES[-1]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.addCleanup(datastore.share_with, None)
        base = Path(self.tmp.name); self.root, self.app, local = base / 'share', base / 'appdata', base / 'local'; self.root.mkdir()
        p = mock.patch.object(shared_mode, 'base', lambda: self.app); p.start(); self.addCleanup(p.stop)
        desktop.Bridge(local)._close()  # this account is its administrator
        with self.old_build():
            self.ident = replica.share(local, self.root, replica_base=self.app, account=workspace.account())
            self.running = replica.Sharing(self.root, base / 'pc-old', self.ident); replica.join(self.root, base / 'pc-old', self.ident)
            self.running.run('scope', lambda: self.save(self.running.home, 'M692'))
        datastore.share_with(None)

    def old_build(self):
        return mock.patch.multiple(replica, APP=self.OLD, SAME_FILES=())

    def save(self, home, sub):
        datastore.share_with(self.running)
        with closing(pool.db(home)) as c, c:
            c.execute("INSERT INTO scope VALUES(?,'2026-11',1,'0')", (sub,))

    def subs(self, home):
        with closing(pool.db(home)) as c:
            return [r[0] for r in c.execute('SELECT sub FROM scope ORDER BY sub')]

    def test_an_administrator_opens_it_once(self):
        plan = shared_mode.detect(self.root)
        self.assertEqual((plan['claim'], plan['need_join'], plan['id']), (True, False, self.ident))
        shared_mode.open_shared(plan, account=workspace.account())
        self.assertEqual(self.subs(plan['home']), ['M692'])  # with what the earlier build saved
        self.assertIn('is now used with this version', plan['notice'])
        info = replica.marker(self.root)
        self.assertEqual((info['app'], info['id'], info['updated_by']), (replica.APP, self.ident, workspace.account()))
        self.assertFalse([p for p in self.root.iterdir() if p.name.startswith('.previous-version-')])  # nothing was copied
        again = shared_mode.detect(self.root); self.assertEqual((again['claim'], again['need_join']), (False, False))
        # The earlier build does not start on it any more, and one that is still open stops at the first save of this version.
        with closing(pool.db(plan['home'])) as c, c:
            c.execute("INSERT INTO scope VALUES('M164','2026-11',1,'0')")
        with self.old_build():
            with self.assertRaisesRegex(replica.Unshared, 'set up by another version'):
                shared_mode.detect(self.root)
            with self.assertRaisesRegex(replica.Unshared, 'saved by another version of the app'):
                self.running.sync()
        # A new PC starts from the full copy the earlier build made.
        other = Path(self.tmp.name) / 'pc-new'; replica.join(self.root, other, self.ident); s = replica.Sharing(self.root, other, self.ident); s.sync(); datastore.share_with(s)
        self.assertEqual(self.subs(other), ['M164', 'M692'])

    def test_refused_until_an_administrator_has_opened_it(self):
        plan = shared_mode.detect(self.root)
        with mock.patch.object(workspace, 'permissions', lambda home, who: dict(level='operator')):
            with self.assertRaisesRegex(replica.Unshared, 'An administrator must start this version there once'):
                shared_mode.open_shared(plan, account='someone')
        self.assertEqual(replica.marker(self.root)['app'], self.OLD)
        with self.old_build():
            self.assertFalse(shared_mode.detect(self.root)['need_join'])  # the others go on working


class PreviousVersion(unittest.TestCase):
    """A shared folder saved by an earlier version is converted once, keeping every line and change."""
    OLD = replica.PREVIOUS_APPS[0]  # whole files, input lines inside the databases and the change files
    LAYOUT = dict(SEGMENTED={}, upload_snapshot=_old_snapshot, install_lines=lambda c: None, seal_lines=lambda *a: 0)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(datastore.share_with, None)
        base = Path(self.tmp.name)
        self.root, self.app = base / 'share', base / 'appdata'
        self.root.mkdir()
        for target, name, value in ((shared_mode, 'base', lambda: self.app),):
            p = mock.patch.object(target, name, value); p.start(); self.addCleanup(p.stop)
        local = base / 'local'
        desktop.Bridge(local)._close()  # a real workspace: this account is its administrator
        downgrade(local)
        with closing(e.db(local)) as c, c:
            for f, n in ((1, 30), (2, 20)):
                c.execute("INSERT INTO files(id, role, coverage, kind, name, sha, row_count) VALUES(?, 'CCD', ?, 'official', ?, ?, ?)",
                          (f, f'2026-0{f}', f'ccd{f}.dlt', str(f) * 64, n))
                c.executemany('INSERT INTO ccd VALUES(?,?,?,?,?,?,?,?)', [(f, i, f'{i}2627R', 'AED', '-1.00', '176', f'{i:010d}', 'b') for i in range(1, n + 1)])
        (local / 'objects').mkdir(exist_ok=True)
        (local / 'objects' / 'original').write_bytes(b'an uploaded original')
        with mock.patch.multiple(replica, APP=self.OLD, **self.LAYOUT):
            self.old = replica.share(local, self.root, replica_base=self.app, account=workspace.account())
            home = replica.replica_home(self.app, self.old)
            s = replica.Sharing(self.root, home, self.old)
            datastore.share_with(s)

            def later():  # work saved after sharing, only in a change file
                with closing(e.db(home)) as c, c:
                    c.execute("INSERT INTO files(id, role, coverage, kind, name, sha, row_count) VALUES(3, 'CCD', '2026-03', 'official', 'ccd3.dlt', ?, 5)", ('3' * 64,))
                    c.executemany('INSERT INTO ccd VALUES(3,?,?,?,?,?,?,?)', [(i, f'{i}2627R', 'AED', '-2.00', '176', f'{i:010d}', 'b') for i in range(1, 6)])
            s.run('upload', later)
            datastore.share_with(None)
        self.expected = [(f, i) for f, n in ((1, 30), (2, 20), (3, 5)) for i in range(1, n + 1)]

    def lines(self, home):
        with closing(e.db(home)) as c:
            return [tuple(r) for r in c.execute('SELECT file_id, line FROM ccd ORDER BY file_id, line')]

    def convert(self):
        plan = shared_mode.detect(self.root)
        self.assertTrue(plan['convert'])
        sharing = shared_mode.open_shared(plan, account=workspace.account())
        return plan, sharing

    def check_converted(self, plan):
        info = replica.marker(self.root)
        self.assertEqual((info['app'], info['id']), (replica.APP, plan['id']))
        aside = [p for p in self.root.iterdir() if p.name.startswith('.previous-version-')]
        self.assertEqual(len(aside), 1)
        self.assertTrue((aside[0] / replica.MARKER).is_file() and (aside[0] / 'log').is_dir())
        with closing(e.db(plan['home'])) as c:
            self.assertIn('identity', [r[1] for r in c.execute('PRAGMA table_info(ccd)')])
        self.assertEqual((self.root / 'objects' / 'original').read_bytes(), b'an uploaded original')
        self.assertEqual(self.lines(plan['home']), self.expected)  # this PC keeps every line it had
        # Another PC joins the converted data and loads the lines when it needs them.
        other = Path(self.tmp.name) / 'pc-b'
        replica.join(self.root, other, plan['id'])
        datastore.share_with(replica.Sharing(self.root, other, plan['id']))
        self.assertEqual(self.lines(other), [])
        datastore.need_lines(other, 'ccd')
        self.assertEqual(self.lines(other), self.expected)
        biggest = max(p.stat().st_size for p in self.root.rglob('*') if p.is_file() and '.previous-version-' not in str(p))
        self.assertLessEqual(biggest, replica.PART)

    def test_converted_on_the_pc_that_has_a_copy(self):
        plan, sharing = self.convert()
        self.assertIn('converted', plan['notice'])
        self.check_converted(plan)
        self.assertFalse(replica.replica_home(self.app, self.old).exists(), 'the old copy is removed')

    def test_converted_on_a_pc_without_a_copy(self):
        import shutil
        shutil.rmtree(replica.replica_home(self.app, self.old))
        plan, sharing = self.convert()
        self.check_converted(plan)

    def test_refused_while_another_pc_has_the_app_open(self):
        with mock.patch.object(shared_mode, '_others_active', lambda root, account: [dict(account='bob', pc='PC-B')]):
            with self.assertRaisesRegex(replica.Unshared, 'Close the app on the other PCs first \\(bob on PC-B\\)'):
                self.convert()
        self.assertEqual(replica.marker(self.root)['app'], self.OLD)  # nothing was changed

    def test_refused_for_a_user_who_is_not_an_administrator(self):
        with mock.patch.object(workspace, 'permissions', lambda home, who: dict(level='viewer')):
            with self.assertRaisesRegex(replica.Unshared, 'by an administrator'):
                self.convert()
        self.assertEqual(replica.marker(self.root)['app'], self.OLD)

    def test_a_failed_conversion_puts_the_old_files_back(self):
        with mock.patch.object(replica, 'share', side_effect=OSError(53, 'The network path was not found')):
            with self.assertRaises(OSError):
                self.convert()
        self.assertEqual(replica.marker(self.root)['app'], self.OLD)
        self.assertTrue((self.root / 'log').is_dir() and (self.root / 'snap').is_dir())
        self.assertFalse([p for p in self.root.iterdir() if p.name.startswith('.previous-version-')])

    def test_running_sessions_are_seen_by_their_heartbeat(self):
        folder = self.root / 'coord' / 'presence'
        folder.mkdir(parents=True, exist_ok=True)
        live, gone = folder / 'live.json', folder / 'gone.json'
        gone.write_text(json.dumps(dict(account='cy', pc='PC-C', pid=1, counter=7)))
        stop = threading.Event()

        def beat():
            n = 0
            while not stop.is_set():
                n += 1
                live.write_text(json.dumps(dict(account='bob', pc='PC-B', pid=2, counter=n)))
                time.sleep(0.05)
        t = threading.Thread(target=beat)
        t.start()
        try:
            time.sleep(0.2)
            found = shared_mode._others_active(self.root, workspace.account(), wait=0.5)
        finally:
            stop.set(); t.join()
        self.assertEqual([o['pc'] for o in found], ['PC-B'])


class PreviousVersionWithSegments(PreviousVersion):
    """The version before this one: files of at most 32 MB and line segments, with the older tables."""
    OLD = replica.PREVIOUS_APPS[1]
    LAYOUT = {}


if __name__ == '__main__':
    unittest.main()
