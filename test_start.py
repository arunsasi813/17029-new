"""The start of the app (desktop.main) with a stand-in for its window: on a shared workspace, during maintenance, and with a version that may not be
used any more."""
import json
import os
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import desktop
import maintenance
import replica
import service
import shared_mode
import test_shared_app
import updates
import version
import workspace


class Window:
    width, height = 1000, 700

    def __init__(self, title, html, api):
        self.title, self.html, self.api, self.loaded, self.steps, self.gone = title, html, api, [], [], False
        self.events = types.SimpleNamespace(closing=self)

    def __iadd__(self, handler):
        return self

    def evaluate_js(self, text):
        self.steps.append(text)

    def load_html(self, html):
        self.loaded.append(html)

    def destroy(self):
        self.gone = True


class Start(unittest.TestCase):
    def setUp(self):
        test_shared_app.TwoPCs.setUp(self)
        self.a._close(); self.b._close(); desktop.datastore.share_with(None)
        self.windows = []
        self.meanwhile = lambda w: None  # what happens while the window is open
        fake = types.SimpleNamespace(screens=[], SAVE_DIALOG=30, OPEN_DIALOG=10, create_window=self.window, start=self.start)
        for p in (mock.patch.dict(sys.modules, webview=fake), mock.patch.dict(os.environ, LOCALAPPDATA=str(Path(self.tmp.name) / 'appdata')), mock.patch.object(maintenance, 'LOOK', .2),
                  mock.patch.object(sys, 'argv', ['app', '--shared-folder', str(self.root), '--default-data-dir', str(Path(self.tmp.name) / 'own')])):
            p.start(); self.addCleanup(p.stop)

    open_pc = test_shared_app.TwoPCs.open_pc

    def window(self, title, html='', js_api=None, **k):
        self.windows.append(Window(title, html, js_api)); return self.windows[-1]

    def start(self, func=None, args=None, **k):
        if func:
            func(*(args if isinstance(args, tuple) else (args,) if args is not None else ()))
        self.meanwhile(self.windows[-1])

    def main(self):
        logs = []  # the app keeps its log open until it ends; here the folder is removed before
        with mock.patch('logging.basicConfig', lambda **k: logs.extend(k.get('handlers') or [])):
            code = desktop.main()
        for h in logs:
            h.close()
        return code, self.windows[-1]

    def status(self, w):
        r = w.api.call('coord-status', {})
        self.assertTrue(r['ok'], r)
        return r['value']['service']

    def test_a_usual_start(self):
        seen = {}
        self.meanwhile = lambda w: seen.update(self.status(w), list=w.api.call('pool-list', {'size': '25'}))
        _, w = self.main()
        self.assertEqual((seen['maintenance']['phase'], seen['release'], seen['came']['version'], seen['list']['ok']), ('', None, version.current(), True))
        # What is new is told once on a PC.
        self.main()
        self.assertIsNone(seen['came'])

    def test_opened_during_maintenance(self):
        self.main()
        maintenance.schedule(self.root, 'corp\\boss', 'PC-1', '', 30, 'Moving files')
        seen, before = {}, sorted(p for p in self.root.rglob('*') if p.is_file())
        def told(w):  # what the window says once it has looked at the folder, however long that takes
            self.status(w); w.api._desk._looking and w.api._desk._looking.join(); return self.status(w)['maintenance']
        self.meanwhile = lambda w: seen.update(told(w), list=w.api.call('pool-list', {'size': '25'}), save=w.api.call('remark-add', {'texts': '["x"]'}))
        _, w = self.main()
        self.assertEqual((seen['phase'], seen['away'], seen['list']['ok'], seen['save']['ok']), ('running', True, True, False))
        self.assertIn('Moving files. Your app is disconnected', seen['save']['error'])
        self.assertEqual(sorted(p for p in self.root.rglob('*') if p.is_file()), before)  # nothing was written there, not even that somebody is here
        # The administrator who does it is connected.
        maintenance.end(self.root, 'x'); maintenance.schedule(self.root, workspace.account(), 'PC-1', '', 30, 'Mine')
        self.main()
        self.assertEqual((seen['phase'], seen['away'], seen['save']['ok']), ('running', False, True))

    def test_a_new_pc_waits_until_it_is_over(self):
        maintenance.schedule(self.root, 'corp\\boss', 'PC-1', '', 30, 'Moving files')
        with mock.patch.object(shared_mode, 'base', lambda: Path(self.tmp.name) / 'new-pc'):
            t = threading.Timer(1.0, lambda: maintenance.end(self.root, 'corp\\boss')); t.start(); began = time.monotonic()
            _, w = self.main()
            self.assertGreater(time.monotonic() - began, .9)
        self.assertTrue(any('Maintenance is running' in s and 'Moving files' in s for s in w.steps), w.steps[:3]); self.assertEqual(len(w.loaded), 1); self.assertIn('id="ui-shell"', w.loaded[0])

    def offer(self, required):
        folder = updates.folder(self.root); folder.mkdir(exist_ok=True)
        (folder / updates.FILE).write_text(json.dumps(dict(version='2099.1.1', file=updates.NAME, sha256='0' * 64, size=1, details='', notes=['Better'], required=required, by='boss', at='')))

    def test_an_old_version_that_may_not_be_used(self):
        self.offer(True)
        with mock.patch.object(updates, 'own', lambda: Path(self.tmp.name) / 'Project.exe'), mock.patch.object(updates, 'install', lambda base, release, args, say: say('x', .5)):
            def click(w):
                w.api.update(); end = time.monotonic() + 10
                while not w.gone and time.monotonic() < end:
                    time.sleep(.05)
            self.meanwhile = click
            code, w = self.main()
        self.assertIsInstance(w.api, service.Gate); self.assertIn('2099.1.1', w.html); self.assertIn('Better', w.html)
        self.assertEqual((code, w.gone, w.api.state()['state'], w.api._updater.args), (0, True, 'done', sys.argv[1:]))
        # From the source files, as here, and when it is only offered, the app opens.
        self.meanwhile = lambda w: None
        self.assertIsInstance(self.main()[1].api, desktop.Bridge)
        self.offer(False)
        with mock.patch.object(updates, 'own', lambda: Path(self.tmp.name) / 'Project.exe'):
            self.assertIsInstance(self.main()[1].api, desktop.Bridge)

    def test_a_workspace_of_a_newer_version(self):
        info = json.loads((self.root / replica.MARKER).read_text()); info['app'] = 'p17029-data-99'; (self.root / replica.MARKER).write_text(json.dumps(info))
        code, w = self.main()
        self.assertEqual((code, w.api), (1, None)); self.assertIn('another version of the app', w.html)
        self.offer(False)
        with mock.patch.object(updates, 'own', lambda: Path(self.tmp.name) / 'Project.exe'):
            code, w = self.main()
        self.assertIsInstance(w.api, service.Gate); self.assertIn('needs it', w.html)


if __name__ == '__main__':
    unittest.main()
