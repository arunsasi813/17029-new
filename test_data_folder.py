import json, sys, tempfile, types, unittest
from pathlib import Path
from unittest import mock

import workspace


def windows(drive_type):
    """Run as on Windows, with every drive reporting drive_type (3 fixed, 4 network, 2 removable)."""
    fake = types.SimpleNamespace(windll=types.SimpleNamespace(kernel32=types.SimpleNamespace(GetDriveTypeW=lambda root: drive_type)))
    return mock.patch.multiple(workspace.sys, platform='win32'), mock.patch.dict(sys.modules, {'ctypes': fake})


class LocalPath(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root = Path(tmp.name)

    def check(self, drive_type, folder):
        a, b = windows(drive_type)
        with a, b, mock.patch.dict(workspace.os.environ, {}, clear=False):
            for key in ('OneDrive', 'OneDriveCommercial', 'OneDriveConsumer'):
                workspace.os.environ.pop(key, None)
            return workspace.local_path(folder)

    def test_message_names_folder_and_drive(self):
        self.assertEqual(self.check(3, self.root), self.root.resolve())
        with self.assertRaisesRegex(ValueError, r'is on a network drive\. This build keeps its databases on a fixed local drive') as cm:
            self.check(4, self.root)
        self.assertIn(str(self.root), str(cm.exception)); self.assertIn('share the data there', str(cm.exception))
        with self.assertRaisesRegex(ValueError, 'is on a removable drive'):
            self.check(2, self.root)

    def test_link_names_where_it_leads(self):
        target = self.root / 'real'; target.mkdir(); link = self.root / 'link'
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest('symbolic links are not allowed here')
        with self.assertRaisesRegex(ValueError, 'which leads to'):
            self.check(4, link)


class StartupFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root = Path(tmp.name)
        self.profile = self.root / 'profile' / 'workspace-location.json'; self.default = self.root / 'default'

    def save(self, folder):
        workspace.save_location(self.profile, folder)

    def test_saved_folder_used_when_local(self):
        good = self.root / 'good'; good.mkdir(); self.save(good)
        self.assertEqual(workspace.startup_folder(None, self.profile, self.default), (good.resolve(), ''))

    def test_no_setting_opens_default(self):
        self.assertEqual(workspace.startup_folder(None, self.profile, self.default), (self.default.resolve(), ''))

    def test_missing_saved_folder_falls_back_with_warning(self):
        self.save(self.root / 'gone')
        path, warning = workspace.startup_folder(None, self.profile, self.default)
        self.assertEqual(path, self.default.resolve())
        self.assertIn('gone does not exist or cannot be reached', warning)
        self.assertIn('Settings > Data folder', warning)

    def test_unreadable_setting_falls_back(self):
        self.profile.parent.mkdir(parents=True); self.profile.write_text('{not json')
        path, warning = workspace.startup_folder(None, self.profile, self.default)
        self.assertEqual(path, self.default.resolve()); self.assertIn('unreadable', warning)

    def test_network_saved_folder_falls_back(self):
        share = self.root / 'share'; share.mkdir(); self.save(share)
        calls = []
        def drive(root):
            calls.append(root); return 4 if len(calls) == 1 else 3  # the saved folder, then the default
        fake = types.SimpleNamespace(windll=types.SimpleNamespace(kernel32=types.SimpleNamespace(GetDriveTypeW=drive)))
        with mock.patch.multiple(workspace.sys, platform='win32'), mock.patch.dict(sys.modules, {'ctypes': fake}):
            path, warning = workspace.startup_folder(None, self.profile, self.default)
        self.assertEqual(path, self.default.resolve()); self.assertIn('network drive', warning)
        self.assertEqual(json.loads(self.profile.read_text())['data_dir'], str(share))  # the setting is kept

    def test_explicit_folder_is_not_replaced(self):
        a, b = windows(4)
        with a, b, self.assertRaisesRegex(ValueError, 'network drive'):
            workspace.startup_folder(self.root / 'explicit', self.profile, self.default)


class MessagePage(unittest.TestCase):
    def test_page_escapes_folder_text(self):
        import desktop
        page = desktop.message_page('This data folder cannot be used', r'\\server\share<x> is on a network drive.')
        self.assertIn('&lt;x&gt;', page); self.assertNotIn('<x>', page); self.assertIn("default-src 'none'", page)


if __name__ == '__main__':
    unittest.main()
