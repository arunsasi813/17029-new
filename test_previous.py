"""Data of every earlier version, made by those versions themselves (testdata/make.py), opens in this one and shows the same."""
import gzip
import json
import os
import shutil
import tarfile
import tempfile
import threading
import time
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest import mock

import amounts
import close_tools
import compact
import datastore
import emd
import gl_dates
import linefiles
import offsets
import related
import replica
import restore
import segments
import shared_mode
import short_over
import ticket360
import tickets
import view360
import workspace
from testkit import held_lines, pool_sql

VERSIONS = {n: f'p17029-data-{n}' for n in (2, 3, 4, 5)}
LATEST = max(VERSIONS)


CALLED = {'Remarks': 'Final remarks', 'Changes of comments, remarks and notes': 'Changes of comments, final remarks and notes'}  # what has another name since


def alike(value):
    """Without what versions 2 and 3 showed besides: every source column of a line, as JSON text."""
    if isinstance(value, list):
        return [alike(v) for v in value if not (isinstance(v, str) and v.startswith('{"'))]
    return value


def named(value):
    """With the names of today."""
    if isinstance(value, dict):
        return {k: named(v) for k, v in value.items()}
    return [named(v) for v in value] if isinstance(value, list) else CALLED.get(value, value) if isinstance(value, str) else value


EMD = ('EMD number', 'Linked ticket', 'Period', 'Currency', 'Amount FC', 'Amount AED', 'Source file', 'Source line')  # as the earlier versions showed them


def with_coupons(found, expected):
    """Both answers without what changed for EMD and Paid Seat since: EMD has the coupon, RFIC and RFIS and its linked ticket at the end, Paid
    Seat a currency, a status and more amounts, and both are added up in FC."""
    order = lambda row, places: [row[i] for i in places]
    found['Paid Seat'] = [order(r, (0, 1, 3, 13, 14)) for r in found['Paid Seat']]
    for view in found['360'].values():
        for s in view['sections']:
            while s['headers'][-1:] and s['headers'][-1] in ('Order code', 'Additional comments', 'Additional notes'):  # they came later
                s.update(headers=s['headers'][:-1], rows=[r[:-1] for r in s['rows']])
            if s['key'] == 'emd':
                blank, names = {'Linked ticket': ''}, ['Ticket', *EMD]
                s.update(headers=names, rows=[[dict(blank, **dict(zip(s['headers'], r))).get(n) for n in names] for r in s['rows']], money=[5, 6])
            if s['key'] == 'paid':
                s['headers'] = [h.removesuffix(' (OST Amount)') for h in s['headers']]
    for view in (*found['360'].values(), *expected.get('360', {}).values()):
        for s in view['sections']:
            if s['key'] in view360.IN_FC:
                s.pop('aed', None), s.pop('fc', None)
        for m in view['members']:
            m['pools'].update({k: v[:1] for k, v in m['pools'].items() if k in view360.IN_FC})


def without_common(found):
    """The Common Line ID is new: what it is, is in test_common_id. Here the other columns are compared."""
    for view in found['360'].values():
        for s in view['sections']:
            if 'Common Line ID' in s['headers']:
                at = s['headers'].index('Common Line ID')
                s['headers'].pop(at)
                for r in s['rows']:
                    r.pop(at)


def dates_as_now(expected):
    """The OF GL Date is shown as MM/DD/YY now, and a line without one has the last day of its month (gl_dates.py)."""
    for view in expected.get('360', {}).values():
        for s in view['sections']:
            if 'OF GL Date' in s['headers']:
                at, period = s['headers'].index('OF GL Date'), s['headers'].index('Period')
                for r in s['rows']:
                    r[at] = gl_dates.text(r[at], r[period])


def shown(home):
    """What the screens show, in the form testdata/make.py keeps it."""
    def pages(search, *args):
        first = search(home, *args, page=0, size=100)
        return first['rows'] + [r for page in range(1, -(-first['total'] // 100)) for r in search(home, *args, page=page, size=100)['rows']]
    out = {role: pages(ticket360.reference, role) for role in ('LG', 'RAF')}
    out['Reissue'] = pages(tickets.search)
    out['Paid Seat'] = pages(related.paid_search)
    out['EMD'] = [[dict(zip(first['headers'], r)).get(n) or ('' if n == 'Linked ticket' else None) for n in EMD] for first in [emd.search(home, page=0, size=100)] for r in pages(emd.search)]
    out['Short'] = [short_over.listing(home, dict(view=v))['rows'] for v in ('open', 'archive')]
    out['CCD'] = [list(r) for r in held_lines(home, 'ccd', 'file_id,line,invoice,currency,amount,carrier,doc', order='file_id,line')]
    out['Pool'] = [list(r) for r in pool_sql(home, 'SELECT id,line_uid,sub,period,doc,state,aed FROM item ORDER BY id')]
    out['Offsets'] = offsets.listing(home, 'offsets', '', 0, 50)['rows']
    out['360'] = {d: {k: v for k, v in view360.collect(home, d).items() if k in ('original', 'members', 'position', 'sections')} for d in ('2858263802', '1762858263605', '1768200000004', '100001/26-27')}
    return json.loads(json.dumps(out, default=str))


class Earlier(unittest.TestCase):
    maxDiff = 3000

    def setUp(self):
        self.addCleanup(datastore.share_with, None)

    def unpack(self, n):
        """The folders the earlier version left, in a new place: (folder, what its screens showed)."""
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        with tarfile.open(Path(__file__).with_name('testdata') / f'data-{n}.tar.xz') as t:
            t.extractall(base, filter='data')
        expected = json.loads((base / 'expected.json').read_text(encoding='utf-8'))
        self.assertEqual(expected['app'], VERSIONS[n])
        return base, expected

    def compare(self, home, expected):
        found, expected = shown(home), json.loads(json.dumps(expected))
        with_coupons(found, expected)
        without_common(found)
        dates_as_now(expected)
        for part, rows in expected.items():
            if part == 'Offsets':  # later versions say when a case was reopened
                self.assertEqual([r[:11] for r in found[part]], [r[:11] for r in rows], part)
            else:
                self.assertEqual(found[part], alike(named(rows)), part)
        self.assertGreaterEqual(min(len(found[k]) for k in ('LG', 'RAF', 'Reissue', 'Paid Seat', 'CCD')), 10)


class Local(Earlier):
    def test_a_data_folder_opens_and_shows_the_same(self):
        for n in VERSIONS:
            with self.subTest(version=n):
                base, expected = self.unpack(n)
                home = base / 'local'
                amounts.migrate(home)
                self.assertTrue(compact.needed(home))
                self.assertIn('Storage was reduced once', compact.migrate(home))
                self.assertFalse(compact.needed(home))
                self.compare(home, expected['local'])
                for name in ('inputs', 'pool'):
                    with closing(datastore.connect(home, name, readonly=True)) as c:
                        self.assertEqual(linefiles.old_tables(c), [])
                        self.assertEqual(c.execute('PRAGMA quick_check').fetchone()[0], 'ok')
                self.assertEqual(linefiles.named(home), {(t, p.name) for t, p, _, _ in linefiles.present(home)})


class Folder(Earlier):
    """A shared folder of an earlier version is converted once, by an administrator, keeping every line and change."""

    def start(self, n, copy=True):
        """The folder as a PC of this version finds it. copy: this PC worked on it with the earlier version."""
        self.base, self.expected = self.unpack(n)
        self.root, self.app = self.base / 'share', self.base / 'pc'
        if not copy:
            shutil.rmtree(self.app)
        p = mock.patch.object(shared_mode, 'base', lambda: self.app); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(workspace, 'account', lambda: 'TESTER'); p.start(); self.addCleanup(p.stop)
        self.old = replica.marker(self.root)

    def convert(self, account='TESTER'):
        plan = shared_mode.detect(self.root)
        self.assertTrue(plan['convert'])
        shared_mode.open_shared(plan, account=account)
        return plan

    def check(self, plan):
        info = replica.marker(self.root)
        self.assertEqual((info['app'], info['id']), (replica.APP, plan['id']))
        self.assertIn('converted', plan['notice'])
        aside = [p for p in self.root.iterdir() if p.name.startswith('.previous-version-')]
        self.assertEqual(len(aside), 1)
        self.assertTrue((aside[0] / replica.MARKER).is_file() and (aside[0] / 'log').is_dir())
        self.compare(plan['home'], self.expected['share'])
        # Another PC joins the converted data; it copies the line files when a screen needs them.
        other = self.base / 'another'
        replica.join(self.root, other, plan['id'])
        s = replica.Sharing(self.root, other, plan['id']); datastore.share_with(s); s.sync()
        self.assertEqual(linefiles.present(other), [])
        self.compare(other, self.expected['share'])
        self.assertTrue(linefiles.present(other))
        with closing(datastore.connect(other, 'inputs', readonly=True)) as c:
            names = {r[0] for r in c.execute('SELECT name FROM sqlite_master')}
        self.assertFalse(names & {*segments.TABLES, segments.SEGMENTS, segments.LOADED, segments.PENDING})
        self.assertFalse([p for p in (self.root / 'lines').rglob('*') if p.is_file() and p.suffix != '.parquet'])

    def test_converted_on_the_pc_that_has_a_copy(self):
        for n in VERSIONS:
            with self.subTest(version=n):
                self.start(n)
                plan = self.convert()
                self.check(plan)
                self.assertFalse(replica.replica_home(self.app, self.old['id']).exists(), 'the old copy is removed')

    def test_converted_on_a_pc_without_a_copy(self):
        for n in VERSIONS:
            with self.subTest(version=n):
                self.start(n, copy=False)
                self.check(self.convert())

    def test_refused_while_another_pc_has_the_app_open(self):
        self.start(LATEST)
        with mock.patch.object(shared_mode, '_others_active', lambda root, account: [dict(account='bob', pc='PC-B')]):
            with self.assertRaisesRegex(replica.Unshared, 'Close the app on the other PCs first \\(bob on PC-B\\)'):
                self.convert()
        self.assertEqual(replica.marker(self.root), self.old)  # nothing was changed

    def test_refused_for_a_user_who_is_not_an_administrator(self):
        self.start(LATEST)
        with mock.patch.object(workspace, 'permissions', lambda home, who: dict(level='viewer')):
            with self.assertRaisesRegex(replica.Unshared, 'by an administrator'):
                self.convert('someone')
        self.assertEqual(replica.marker(self.root), self.old)

    def test_a_failed_conversion_puts_the_old_files_back(self):
        self.start(LATEST)
        before = {p.relative_to(self.root): p.stat().st_size for p in self.root.rglob('*') if p.is_file()}
        with mock.patch.object(replica, 'share', side_effect=OSError(53, 'The network path was not found')):
            with self.assertRaises(OSError):
                self.convert()
        self.assertEqual(replica.marker(self.root), self.old)
        after = {p.relative_to(self.root): p.stat().st_size for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)
        self.assertFalse([p for p in self.root.iterdir() if p.name.startswith('.previous-version-')])
        self.check(self.convert())  # and it can be converted after all

    def test_refused_when_the_drive_of_this_pc_has_no_room(self):
        self.start(LATEST)
        with mock.patch('shutil.disk_usage', lambda folder: mock.Mock(free=5)):
            with self.assertRaisesRegex(ValueError, 'free on the drive of'):
                self.convert()
        self.assertEqual(replica.marker(self.root), self.old)
        self.check(self.convert())

    def test_a_line_file_is_read_as_it_was_written(self):
        folder = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, folder)
        rows = [[1, 'a\u2028b\x85c\r\nd', None], [2, {'$b': 'AAE='}, 'é'], [3, '', '1.00']]
        head = dict(shared='x', table='ref_line', file=7, cols=['line', 'doc', 'aed'])

        def written(*lines):
            data = gzip.compress(('\n'.join(json.dumps(x, ensure_ascii=False) for x in lines) + '\n').encode())
            path = folder / f'{sha256(data).hexdigest()}.gz'; path.write_bytes(data)
            return path
        cols, got = segments.read(written(head, rows[:2], rows[2:], ['end', 3]), 'x', 'ref_line', 7)
        self.assertEqual((cols, list(got)), (head['cols'], [rows[0], [2, b'\0\1', 'é'], rows[2]]))
        self.assertEqual(list(segments.read(written(head, ['end', 0]), 'x', 'ref_line', 7)[1]), [])
        for lines in ((head, rows), (head,)):  # its end is missing
            with self.assertRaisesRegex(ValueError, 'does not hold the ref_line lines of upload 7'):
                list(segments.read(written(*lines), 'x', 'ref_line', 7)[1])
        for ident, table, file in (('y', 'ref_line', 7), ('x', 'ccd', 7), ('x', 'ref_line', 8)):
            with self.assertRaisesRegex(ValueError, 'does not hold'):
                segments.read(written(head, rows, ['end', 3]), ident, table, file)

    def test_a_damaged_line_file_stops_the_conversion(self):
        self.start(LATEST, copy=False)
        file = next((self.root / 'lines' / 'ref_line').glob('*.gz'))
        file.write_bytes(file.read_bytes()[:-20])
        with self.assertRaisesRegex(ValueError, 'is damaged'):
            self.convert()
        self.assertEqual(replica.marker(self.root), self.old)

    def test_a_backup_of_the_converted_data_opens_anywhere(self):
        self.start(LATEST, copy=False)
        plan = self.convert()
        other = self.base / 'another'
        replica.join(self.root, other, plan['id'])
        s = replica.Sharing(self.root, other, plan['id']); datastore.share_with(s); s.sync()
        close_tools.backup(other, self.base / 'backup.zip')
        self.assertEqual(linefiles.present(other), [])  # read from the shared folder, not kept here
        datastore.share_with(None)
        shutil.unpack_archive(self.base / 'backup.zip', self.base / 'restored')
        self.compare(self.base / 'restored', self.expected['share'])

    def test_a_backup_of_each_earlier_version_is_restored(self):
        for n in VERSIONS:
            with self.subTest(version=n):
                base, expected = self.unpack(n)
                old, new, work = base / 'local', base / 'new', base / 'work'
                shutil.make_archive(base / 'backup', 'zip', old)  # what its backup held: the folder as it is
                with closing(workspace.connect(new, workspace.account())):
                    pass
                found = restore.check(new, base / 'backup.zip', work, workspace.account())
                self.assertEqual({r[0]: (r[1], r[3]) for r in found['rows']}, {r[0]: ('', 0) for r in found['rows']})
                self.assertTrue(found['rows'])
                restore.apply(new, base / 'backup.zip', work, False, 'back to it', workspace.account())
                self.compare(new, expected['local'])
                self.assertFalse(amounts.needed(new) or compact.needed(new))

    def test_running_sessions_are_seen_by_their_heartbeat(self):
        self.start(LATEST)
        folder = self.root / 'coord' / 'presence'
        folder.mkdir(parents=True, exist_ok=True)
        live, gone = folder / 'live.json', folder / 'gone.json'
        gone.write_text(json.dumps(dict(account='cy', pc='PC-C', pid=1, counter=7)))
        stop = threading.Event()

        def beat():
            n = 0
            while not stop.is_set():
                n += 1
                tmp = folder / 'live.tmp'
                tmp.write_text(json.dumps(dict(account='bob', pc='PC-B', pid=2, counter=n)))
                os.replace(tmp, live)
                time.sleep(0.05)
        t = threading.Thread(target=beat); t.start()
        try:
            time.sleep(0.2)
            self.assertEqual([s['account'] for s in shared_mode._others_active(self.root, 'ann', wait=0.6)], ['bob'])
        finally:
            stop.set(); t.join()


if __name__ == '__main__':
    unittest.main()
