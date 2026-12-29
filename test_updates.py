"""New versions: what an EXE says about itself, publishing, and a program that replaces itself with the published one.

The programs here are small scripts that say their version in their first lines and run the same steps as the EXE (updates.check). The real EXE
goes through them in build_windows.py."""
import json
import os
import re
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import service
import updates
import version
from testkit import App

SCRIPT = '''# PRODUCT={product}
# VERSION={version}
import re, sys
from pathlib import Path
sys.path.insert(0, {here!r})
import updates, version
def of(path):
    text = Path(path).read_text(encoding='utf-8')
    said = lambda k: (re.search(f'^# {{k}}=(.*)$', text, re.M) or ['', ''])[1]
    return dict(product=said('PRODUCT'), version=said('VERSION'), notes=['Better'])
version.of, version.current = of, lambda: {version!r}
updates.own = lambda: Path(__file__)
updates.command = lambda path: [sys.executable, str(path)]
args = sys.argv[1:]
{more}
base = args[args.index('--update-test') + 1]
sys.exit(updates.check(base, args[args.index('--updated') + 1] if '--updated' in args else None))
'''
HERE = str(Path(__file__).resolve().parent)


def of(path):
    text = Path(path).read_text(encoding='utf-8')
    said = lambda k: (re.search(f'^# {k}=(.*)$', text, re.M) or ['', ''])[1]
    return dict(product=said('PRODUCT'), version=said('VERSION'), notes=['Better'])


def program(path, number, product=version.PRODUCT, more=''):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(SCRIPT.format(product=product, version=number, here=HERE, more=more), encoding='utf-8')
    return path


class Said(unittest.TestCase):
    def test_versions(self):
        self.assertTrue(version.newer('2026.12.10', '2026.12.9')); self.assertTrue(version.newer('2027.1', '2026.12.9')); self.assertFalse(version.newer('2026.12.1', '2026.12.1'))
        for bad in ('', 'x', '2026', '1.2.3.4.5', '2026.12.1 beta', None):
            with self.assertRaises(ValueError):
                version.parse(bad)
        version.parse(version.NUMBER)

    def test_what_a_program_file_says(self):
        """As the resource of a Windows program holds it: a name, padding, the value, each in UTF-16."""
        def text(name, value, pad):
            return b'\x34\x00\x05\x00\x01\x00' + name.encode('utf-16-le') + b'\0\0' + b'\0\0' * pad + value.encode('utf-16-le') + b'\0\0'
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'a.exe'
            path.write_bytes(b'MZ' + b'\x90' * 5000 + text('Comments', 'One – dash\nTwo', 1) + text('ProductName', version.PRODUCT, 0) + text('ProductVersion', '2027.1.12', 1) + b'\xff' * 100)
            self.assertEqual(version.of(path), dict(product=version.PRODUCT, version='2027.1.12', notes=['One – dash', 'Two']))
            path.write_bytes(b'MZ' * 100)
            self.assertEqual(version.of(path), dict(product='', version='', notes=[]))

    def test_the_resource_for_the_build(self):
        names = {}
        class Kind:
            def __init__(self, *a, **k): self.a, self.k = a, k
        space = {n: type(n, (Kind,), {}) for n in ('VSVersionInfo', 'FixedFileInfo', 'StringFileInfo', 'StringTable', 'StringStruct', 'VarFileInfo', 'VarStruct')}
        got = eval(version.resource(), space)
        for s in got.k['kids'][0].a[0][0].a[1]:
            names[s.a[0]] = s.a[1]
        self.assertEqual((names['ProductName'], names['ProductVersion'], names['Comments'].splitlines()), (version.PRODUCT, version.NUMBER, list(version.NOTES)))
        self.assertLessEqual(len(updates._notes(list(version.NOTES))), updates.NOTE_LINES)


class Publishing(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory(); self.addCleanup(t.cleanup); self.base = Path(t.name) / 'share'; self.base.mkdir(); self.top = Path(t.name)
        for p in (patch.object(version, 'of', of), patch.object(version, 'current', lambda: '2026.12.1')):
            p.start(); self.addCleanup(p.stop)

    def put(self, number, required=False, notes='- Faster\n\n• Better  still', **k):
        return updates.publish(self.base, program(self.top / 'given' / f'{number}.exe', number, **k), 'January version', notes, required, 'corp\\boss')

    def test_published_and_offered(self):
        self.assertEqual((updates.latest(self.base), updates.wanted(self.base)), ({}, {}))
        r = self.put('2027.1.1')
        self.assertEqual((r['notes'], r['required'], updates.wanted(self.base)['version']), (['Faster', 'Better still'], False, '2027.1.1'))
        # The same one again says something else about it; an older one is refused; a newer one takes its place.
        self.assertEqual((self.put('2027.1.1', required=True)['required'], updates.latest(self.base)['before']), (True, []))
        with self.assertRaisesRegex(ValueError, 'newer than 2026.12.5'):
            self.put('2026.12.5')
        r = self.put('2027.1.2')
        self.assertEqual(([x['version'] for x in r['before']], sorted(x.name for x in updates.folder(self.base).iterdir() if x.is_dir())), (['2027.1.1'], ['2027.1.2']))
        with patch.object(version, 'current', lambda: '2027.1.2'):
            self.assertEqual(updates.wanted(self.base), {})
        updates.withdraw(self.base)
        self.assertEqual((updates.latest(self.base), [x for x in updates.folder(self.base).iterdir()]), ({}, []))
        with self.assertRaisesRegex(ValueError, 'No version'):
            updates.withdraw(self.base)

    def test_what_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'not a version of this app'):
            self.put('2027.1.1', product='Something else')
        with self.assertRaisesRegex(ValueError, 'one improvement per line'):
            self.put('2027.1.1', notes=' \n ')
        with self.assertRaisesRegex(ValueError, 'an .exe file'):
            updates.publish(self.base, self.top / 'x.zip', '', 'x', False, 'boss')
        self.put('2027.1.1')
        path = updates.folder(self.base) / updates.FILE; r = json.loads(path.read_text())
        for change in (dict(file='../x.exe'), dict(sha256='1'), dict(version='x'), dict(size='7')):
            path.write_text(json.dumps(dict(r, **change)))
            with self.assertRaises(OSError):
                updates.latest(self.base)


class Installing(unittest.TestCase):
    """Real processes: the old program starts the new one, which takes its place."""
    def setUp(self):
        t = TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup); self.base = Path(t.name) / 'share'; self.pc = Path(t.name) / 'pc'; self.pc.mkdir(); self.base.mkdir()
        self.app = program(self.pc / 'Project.exe', '2026.12.1')
        p = patch.object(version, 'of', of); p.start(); self.addCleanup(p.stop)

    def publish(self, number='2027.1.1', **k):
        return updates.publish(self.base, program(self.base.parent / 'given' / 'new.exe', number, **k), '', 'Better', True, 'boss')

    def run_(self, path=None):
        import subprocess
        code = subprocess.run([sys.executable, str(path or self.app), '--update-test', str(self.base)], timeout=180).returncode
        end = time.monotonic() + 90
        while not (self.base / 'result.json').is_file() and time.monotonic() < end:
            time.sleep(.05)
        said = json.loads((self.base / 'result.json').read_text()); (self.base / 'result.json').unlink()
        return code, said

    def test_it_replaces_itself(self):
        self.publish()
        self.assertEqual(self.run_(), (0, dict(ran='2027.1.1', before='2026.12.1', replaced=True)))
        self.assertEqual((of(self.app)['version'], sorted(p.name for p in self.pc.iterdir())), ('2027.1.1', ['Project 2027.1.1.exe', 'Project.exe']))
        # At its next start the copy it was started from goes.
        self.assertEqual(self.run_(), (0, dict(ran='2027.1.1', tidied=True)))
        self.assertEqual([p.name for p in self.pc.iterdir()], ['Project.exe'])

    def test_twice_without_a_new_start(self):
        self.publish(); self.run_()
        self.publish('2027.2.1')
        self.assertEqual(self.run_(self.pc / 'Project 2027.1.1.exe'), (0, dict(ran='2027.2.1', before='2027.1.1', replaced=True)))
        self.assertEqual(sorted(p.name for p in self.pc.iterdir()), ['Project 2027.1.1.exe', 'Project 2027.2.1.exe', 'Project.exe'])
        self.assertEqual(self.run_(), (0, dict(ran='2027.2.1', tidied=True)))
        self.assertEqual([p.name for p in self.pc.iterdir()], ['Project.exe'])

    def test_a_version_that_does_not_start(self):
        self.publish(more='sys.exit(3)')
        code, said = self.run_()
        self.assertEqual((code, said['ran']), (1, '2026.12.1')); self.assertIn('did not start', said['error'])
        self.assertEqual((of(self.app)['version'], [p.name for p in self.pc.iterdir()]), ('2026.12.1', ['Project.exe']))

    def test_a_copy_that_was_changed(self):
        r = self.publish()
        (updates.folder(self.base) / r['version'] / r['file']).write_text('something else')
        code, said = self.run_()
        self.assertEqual(code, 1); self.assertIn('not what was published', said['error'])
        self.assertEqual([p.name for p in self.pc.iterdir()], ['Project.exe'])

    @unittest.skipIf(os.name == 'nt' or not hasattr(os, 'geteuid') or os.geteuid() == 0, 'needs an account without rights in the folder')
    def test_a_folder_that_is_read_only(self):
        self.publish(); self.pc.chmod(0o500); self.addCleanup(self.pc.chmod, 0o700)
        self.assertIn('cannot write in', self.run_()[1]['error'])


class InTheApp(App):
    def setUp(self):
        super().setUp()
        p = patch.object(version, 'of', of); p.start(); self.addCleanup(p.stop)
        self.given = program(self.home / 'given' / 'Project.exe', '2099.1.1')

    def again(self):
        self.bridge._desk._at = 0.0

    def test_a_version_is_published_and_required(self):
        self.picks(self.given)
        r = self.op('release-pick')
        self.assertEqual((r['version'], r['notes'], r['published'], r['name']), ('2099.1.1', ['Better'], '', 'Project.exe'))
        self.refused('Choose the EXE', 'release-publish', version='2098.1.1', notes='x', required='0')
        self.assertEqual(self.op('release-publish', version='2099.1.1', notes='New\nBetter', details='January', required='0'), dict(version='2099.1.1', required=False))
        s = self.op('coord-status')['service']
        self.assertEqual((s['release']['version'], s['release']['required'], s['release']['notes'], s['installs']), ('2099.1.1', False, ['New', 'Better'], False))
        self.op('pool-list', size='25')
        self.bridge._desk.updater.state = dict(state='running', text='', part=0)  # nothing is begun that the closing window would cut off
        self.refused('is being installed', 'remark-add', texts='["x"]'); self.op('pool-list', size='25')
        self.bridge._desk.updater.state = dict(state='', text='', part=None)
        self.picks(self.given); self.op('release-pick'); self.op('release-publish', version='2099.1.1', notes='New', required='1')
        self.refused('Version 2099.1.1 of the app is required', 'pool-list', size='25')
        self.assertTrue(self.op('coord-status')['service']['release']['required'])
        self.op('update-start'); end = time.monotonic() + 90
        while self.bridge._desk.updater.state['state'] == 'running' and time.monotonic() < end:
            time.sleep(.02)
        self.assertIn('runs from its source', self.op('coord-status')['service']['update']['text'])
        d = self.op('release-withdraw')
        self.assertEqual((d['published'], d['release']), (None, None))
        self.op('pool-list', size='25')
        self.refused('No newer version', 'update-start')

    def test_the_window_in_place_of_the_app(self):
        page = service.page(dict(version='2099.1.1', required=True, details='<b>x</b>', notes=['a & b']), 'Old')
        self.assertIn('a &amp; b', page); self.assertIn('&lt;b&gt;x', page); self.assertIn('is required', page); self.assertIn("api().update()", page); self.assertNotIn('{{', page)

    def test_what_is_new_is_told_once(self):
        self.assertEqual(updates.news(self.home, {})['version'], version.current())
        self.assertEqual(updates.news(self.home, {}), {})
        (self.home / 'last-version.txt').write_text('2020.1')
        self.assertEqual(updates.news(self.home, dict(before='2026.1', notes=['x']))['notes'], ['x'])


if __name__ == '__main__':
    unittest.main()
