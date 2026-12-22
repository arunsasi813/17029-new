import json, unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import coord, coord_ops, shared_root


class SharedRootTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root = Path(tmp.name).resolve()
        self.share = self.root / 'share'; self.share.mkdir(); self.profile = self.root / 'profile' / 'shared-folder.json'

    def test_check_proves_what_locks_need(self):
        report = shared_root.check(str(self.share))
        self.assertIn('works for locks', report['text']); self.assertFalse(report['network'])
        self.assertEqual(set(report['steps']), {'create folder', 'create file', 'write file', 'replace file', 'read file', 'list folder', 'delete file'})
        self.assertEqual(list((self.share / 'coord' / 'probe').iterdir()), [])  # probes cleaned up
        for bad in ('', 'relative\\folder', str(self.share / 'missing'), 'x' * 500):
            with self.assertRaises(ValueError): shared_root.check(bad)

    def test_setting_round_trip_and_precedence(self):
        data = self.root / 'data'
        self.assertEqual(shared_root.location(data, profile=self.profile), (data / 'coord', 'data folder'))
        self.assertIn('Saved for this PC', shared_root.save(f'"{self.share}"', self.profile))
        self.assertEqual(shared_root.configured(self.profile), self.share)
        self.assertEqual(shared_root.location(data, profile=self.profile)[0], self.share / 'coord')
        self.assertEqual(shared_root.location(data, self.root / 'other', self.profile), (self.root / 'other' / 'coord', 'launch option'))
        self.assertIn('Removed', shared_root.clear(self.profile)); self.assertIsNone(shared_root.configured(self.profile))
        self.assertIn('already', shared_root.clear(self.profile))
        self.profile.write_text('{broken', encoding='utf-8')
        with self.assertRaises(ValueError): shared_root.configured(self.profile)
        self.assertTrue(shared_root.is_network('\\\\server\\share\\Project17029'))

    def test_two_data_folders_share_locks_through_the_shared_folder(self):
        import desktop
        locks = self.share / 'coord'
        a = desktop.Bridge(self.root / 'pc-a', lock_folder=locks, lock_source="this PC's setting", shared_profile=self.profile)
        self.addCleanup(a._close)
        b = desktop.Bridge(self.root / 'pc-b', lock_folder=locks, lock_source="this PC's setting", shared_profile=self.profile)
        self.addCleanup(b._close)
        a._coord.acquire([coord.sub_scope('M164')], 'Manual reconciliation'); a._coord.finish(['sub-M164'], keep=True)
        r = b.call('subnominal-save', {'sub': 'M164', 'active': '0', 'reason': 'test'})
        self.assertFalse(r['ok']); self.assertIn('is in use by', r['error'])
        status = b.call('coord-status', {})['value']
        self.assertEqual(status['folder'], dict(path=str(locks), source="this PC's setting", network=False))
        self.assertIn('works for locks', b.call('coord-shared-test', {'path': str(self.share)})['value'])
        self.assertTrue(b.call('coord-shared-save', {'path': str(self.share)})['ok'])
        self.assertEqual(json.loads(self.profile.read_text(encoding='utf-8')), {'shared_dir': str(self.share)})
        self.assertFalse(b.call('coord-shared-save', {'path': str(self.share / 'missing')})['ok'])
        with self.assertRaises(ValueError):
            coord_ops.panel(b, 'coord-shared-test', {'path': str(self.share)}, {'level': 'operator'})


if __name__ == '__main__':
    unittest.main()


class HeldFiles(unittest.TestCase):
    """Antivirus or backup software on a file server holds new files for a moment; Windows reports access denied."""

    def setUp(self):
        d = TemporaryDirectory(); self.addCleanup(d.cleanup); self.root = Path(d.name)

    def flaky(self, real, times, error):
        calls = {'n': 0}

        def fn(*a, **k):
            calls['n'] += 1
            if calls['n'] <= times:
                raise error
            return real(*a, **k)
        return fn, calls

    def test_a_briefly_held_file_is_waited_for(self):
        from unittest import mock
        import os
        fn, calls = self.flaky(os.replace, 3, PermissionError(13, 'Access is denied'))
        with mock.patch.object(shared_root.os, 'replace', fn):
            report = shared_root.check(str(self.root))
        self.assertEqual(calls['n'], 4)
        self.assertIn('held for about', report['text'])
        self.assertIn('works for locks and shared data', report['text'])

    def test_a_step_that_stays_refused_is_named(self):
        from unittest import mock
        fn, _ = self.flaky(Path.unlink, 10 ** 6, PermissionError(13, 'Access is denied'))
        with mock.patch.object(shared_root, 'PATIENCE', 0.3), mock.patch.object(Path, 'unlink', fn):
            with self.assertRaisesRegex(ValueError, r'failed the step "delete file" \(Access is denied.*still refused after waiting.*Delete'):
                shared_root.check(str(self.root))

    def test_second_create_answering_access_denied_counts_as_refused(self):
        from unittest import mock
        import os
        real = os.open
        seen = {'n': 0}

        def fn(path, flags, *a):
            if flags & os.O_EXCL:
                seen['n'] += 1
                if seen['n'] == 2:
                    raise PermissionError(13, 'Access is denied')
            return real(path, flags, *a)
        with mock.patch.object(shared_root.os, 'open', fn):
            self.assertIn('works for locks', shared_root.check(str(self.root))['text'])
