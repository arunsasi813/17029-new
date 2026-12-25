"""Going back to a backup: the same rows as when it was made, files that are missing put back, the state before saved, also on two PCs."""
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

import amounts
import close_tools
import datastore
import engine as e
import linefiles
import operations
import originals
import pool
import replica
import restore
import uploads
import workspace
from test_replica import fingerprints
from test_shared_app import TwoPCs
from testkit import App

ME = workspace.account()


def held(home, *, access=False):
    """What the databases hold, without what a restore only adds to."""
    out = {}
    for name in ('inputs', 'pool', *(['access'] if access else [])):
        with closing(datastore.connect(home, name)) as c:
            for t in replica._tables(c):
                if t not in restore.KEPT:
                    out[name, t] = [tuple(r) for r in c.execute(f'SELECT * FROM "{t}" ORDER BY 1')]
    return {k: v for k, v in out.items() if v}  # a table made since is empty again


class Local(App):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def lines(self, *amounts, doc='2858000001'):
        with closing(pool.db(self.home)) as c, c:
            for i, a in enumerate(amounts):
                pool.insert(c, 'M164', '2026-09', 'SLP', doc, '', '', 'AED', a, a, 'x', i, 'open')

    def work(self):
        """A workspace with lines, a reconciliation, a register and an input file."""
        self.scope('M164')
        self.table('SLP', '2026-08', [self.slp('0100', '5')])
        amounts.migrate(self.home)  # as every start of the app does
        self.lines('5.00', '-5.00', '7.00')
        ids = operations.search(self.home, dict(sub='M164', selection='all-filtered'))['ids']
        p = operations.check(self.home, 'M164', ids[:2])
        operations.check(self.home, 'M164', ids[:2], token=p['proof'], reason='both')
        self.table('SLP', '2026-09', [self.slp('0101', '5')])
        path = self.out / 'emd.csv'
        path.write_text('EMD,Currency,Amount\n1762858000009,AED,5\n')
        uploads.load(self.home, 'EMD', path, '2026-09', 'ana')

    def prints(self, **more):
        return held(self.home, **more)

    def test_back_and_forth(self):
        self.work()
        dest = self.out / 'b.zip'
        self.picks(dest)
        self.op('workspace-backup')
        then = self.prints()
        # Afterwards: another reconciliation, a new subnominal, a file more and one gone, a line changed.
        self.lines('1.00', '-1.00', doc='2858000002')
        ids = operations.search(self.home, dict(sub='M164', doc='2858000002', selection='all-filtered'))['ids']
        operations.check(self.home, 'M164', ids, token=operations.check(self.home, 'M164', ids)['proof'], reason='more')
        self.scope('M692')
        self.table('SLP', '2026-10', [self.slp('0102', '6', sub='M164')])
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET comment='new',aed='8.00' WHERE aed='7.00'")
            c.execute("DELETE FROM item WHERE aed='5.00'")
        now = self.prints()
        for p in datastore.area(self.home, 'objects').iterdir():
            p.unlink()
        self.assertNotEqual(now, then)
        found = self.op('restore-pick')
        self.assertEqual(found['rows'], [['M164', '2026-09', '2026-09', 1, 1, '8.00', '7.00'], ['M692', '2026-09', '', 0, 0, '0.00', '0.00']])
        self.assertEqual((found['files'], found['access'], found['originals']), ([4, 3], True, True))
        self.refused('type RESTORE', 'restore-apply', reason='x')
        self.refused('reason', 'restore-apply', confirm='RESTORE')
        done = self.op('restore-apply', confirm='RESTORE', reason='wrong month')
        self.assertEqual(self.prints(), then)
        self.assertEqual(done['files'], 3)  # the objects that were lost and belong to the backup
        self.refused('Choose the backup', 'restore-apply', confirm='RESTORE', reason='x')
        # The files uploaded after the backup are still there to download, without a register.
        self.assertEqual([(f['kind'], f['ref']) for f in self.op('originals')], [('SLP', ''), ('EMD', '1'), ('SLP', '2'), ('SLP', '1')])
        row = self.op('settings-history')['rows'][0]
        self.assertEqual(row[2:4], ['Backup restored', 'Workspace'])
        self.assertIn('wrong month', row[4])
        # The state before the restore was saved, and restoring that one brings it back.
        self.picks(Path(done['before']))
        self.op('restore-pick')
        self.op('restore-apply', confirm='RESTORE', reason='it was right')
        self.assertEqual(self.prints(), now)
        self.lines('3.00')  # the pool still works, with its numbers going on

    def test_into_an_empty_workspace(self):
        self.work()
        workspace.save_group(self.home, ME, {'name': 'Desk', 'level': 'viewer', 'subs': '', 'release': '0', 'upload': '0'})
        dest = self.out / 'b.zip'
        close_tools.backup(self.home, dest)
        then = self.prints(access=True)
        old, self.home = self.home, self.out / 'new'
        import desktop
        self.bridge = desktop.Bridge(self.home)
        self.addCleanup(self.bridge._close)
        self.picks(dest)
        self.assertEqual(self.op('restore-pick')['rows'], [['M164', '', '2026-09', 0, 1, '0.00', '7.00']])
        self.op('restore-apply', confirm='RESTORE', reason='new PC', access='1')
        self.assertEqual(self.prints(access=True), then)
        for table, name in linefiles.named(old):
            self.assertTrue((linefiles.folder(self.home, table) / name).is_file())
        for area in datastore.AREAS:
            self.assertEqual({p.relative_to(old).as_posix() for p in (old / area).rglob('*') if p.is_file()}, {p.relative_to(self.home).as_posix() for p in (self.home / area).rglob('*') if p.is_file()})
        q = dict(sub='M164', size='25')
        self.assertEqual(self.op('pool-list', **q)['total'], 1)

    def test_cleared_originals_are_back(self):
        self.work()
        dest = self.out / 'b.zip'
        close_tools.backup(self.home, dest)
        month, count, _ = originals.months(self.home)[0]
        originals.clear(self.home, month, count, 'ana')
        self.assertEqual(self.op('originals'), [])
        self.picks(dest)
        self.op('restore-pick')
        self.assertEqual(self.op('restore-apply', confirm='RESTORE', reason='x')['files'], count)
        self.assertEqual(len(self.op('originals')), count)
        self.assertEqual(self.op('original-save', role='EMD', id='1')['name'], 'emd.csv')

    def test_without_the_originals(self):
        self.work()
        dest = self.out / 'b.zip'
        self.picks(dest)
        self.op('workspace-backup', originals='0')
        with ZipFile(dest) as z:
            self.assertFalse([n for n in z.namelist() if n.startswith(originals.FOLDER)])
        self.assertFalse(self.op('restore-pick')['originals'])

    def test_what_is_refused(self):
        self.work()
        dest = self.out / 'b.zip'
        close_tools.backup(self.home, dest)
        before = self.prints()
        def changed(name, change):
            path = self.out / name
            with ZipFile(dest) as a, ZipFile(path, 'w') as b:
                change({n: a.read(n) for n in a.namelist()}, b)
            self.picks(path)
        def every(names, b, skip=lambda n: False, more={}):
            for n, data in {**names, **more}.items():
                if not skip(n):
                    b.writestr(n, data)
        self.picks(Path(__file__))
        self.refused('cannot be read as a ZIP', 'restore-pick')
        changed('1.zip', lambda names, b: b.writestr('reports/x.xlsx', b'x'))
        self.refused('not a workspace backup', 'restore-pick')
        changed('2.zip', lambda names, b: every(names, b, more={'../out.txt': b'x'}))
        self.refused('lead out of its folder', 'restore-pick')
        changed('3.zip', lambda names, b: every(names, b, skip=lambda n: n.startswith(linefiles.FOLDER + '/')))
        self.refused('not complete', 'restore-pick')
        changed('4.zip', lambda names, b: every({**names, 'exception_pool.sqlite': b'SQLite format 3\0' + b'x' * 5000}, b))
        self.refused('backup is damaged', 'restore-pick')
        self.refused('Choose the backup', 'restore-apply', confirm='RESTORE', reason='x')
        self.assertEqual(self.prints(), before)

    def test_not_locked_out_by_the_staff_of_a_backup(self):
        self.work()
        with closing(workspace.connect(self.home)) as c, c:
            c.execute("INSERT INTO access_user VALUES('other','Administrators',1)")
            c.execute('UPDATE access_user SET enabled=0 WHERE account=?', (ME,))
        dest = self.out / 'b.zip'
        close_tools.backup(self.home, dest)
        with closing(workspace.connect(self.home)) as c, c:
            c.execute('UPDATE access_user SET enabled=1 WHERE account=?', (ME,))
        self.picks(dest)
        self.assertEqual({k: v for k, v in self.op('restore-pick').items() if k in ('access', 'staff')}, dict(access=False, staff=True))
        self.refused('lock you out', 'restore-apply', confirm='RESTORE', reason='x', access='1')
        self.op('restore-apply', confirm='RESTORE', reason='x')
        self.assertEqual(self.op('settings-status')['level'], 'admin')


class Shared(TwoPCs):
    def test_every_pc_goes_back(self):
        home = self.a._data
        with closing(pool.db(home)) as c, c:
            c.execute("INSERT INTO scope VALUES('M164','2026-08',1,'0')")
            for i in range(50):
                pool.insert(c, 'M164', '2026-08', 'SLP', f'{2858000000 + i}', '', '', 'AED', '1', '1.00', 'x', i, 'open')
        self.a._sharing.run('start', lambda: amounts.migrate(home))
        dest = Path(self.tmp.name) / 'b.zip'
        self.a._dialog = lambda **k: dest
        self.run_op(self.a, 'workspace-backup', {})
        self.b._sharing.sync()
        then = held(self.b._data)
        with closing(pool.db(self.b._data)) as c, c:
            c.execute("UPDATE item SET aed='2.00' WHERE id<20")
            c.execute('DELETE FROM item WHERE id>40')
            c.execute("INSERT INTO scope VALUES('M692','2026-08',1,'0')")
        self.a._sharing.sync()
        self.assertEqual([r[:3] for r in self.run_op(self.a, 'restore-pick', {})['rows']], [['M164', '2026-08', '2026-08'], ['M692', '2026-08', '']])
        done = self.run_op(self.a, 'restore-apply', dict(confirm='RESTORE', reason='test'))
        self.assertEqual(done['rows'], 19 + 10 + 1)
        self.b._sharing.sync()
        self.assertEqual(fingerprints(self.a._data), fingerprints(self.b._data))
        self.assertEqual((held(self.a._data), held(self.b._data)), (then, then))
        self.assertEqual(self.run_op(self.b, 'pool-list', dict(sub='M164', size='25'))['total'], 50)


del TwoPCs

if __name__ == '__main__':
    unittest.main()
