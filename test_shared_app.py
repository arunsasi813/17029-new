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


if __name__ == '__main__':
    unittest.main()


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
