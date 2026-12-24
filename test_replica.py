"""Shared workspace engine (replica.py): copies on several PCs stay identical through one shared folder."""
import gzip
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import datastore
import linefiles
import replica
from testkit import held_lines


def setup_local(home):
    """A small workspace with the kinds of tables the app has."""
    with closing(datastore.connect(home, 'pool')) as c, c:
        c.executescript('''
        CREATE TABLE scope(sub TEXT PRIMARY KEY, active INTEGER NOT NULL);
        CREATE TABLE item(id INTEGER PRIMARY KEY, sub TEXT REFERENCES scope(sub), aed TEXT, line_uid TEXT NOT NULL DEFAULT '');
        CREATE UNIQUE INDEX item_uid ON item(line_uid) WHERE line_uid<>'';
        CREATE TABLE id_registry(kind TEXT PRIMARY KEY, last INTEGER NOT NULL);
        INSERT INTO id_registry VALUES('line', 0);
        CREATE TRIGGER item_serial AFTER INSERT ON item WHEN NEW.line_uid='' BEGIN
          UPDATE id_registry SET last=last+1 WHERE kind='line';
          UPDATE item SET line_uid='L'||(SELECT last FROM id_registry WHERE kind='line') WHERE id=NEW.id;
        END;
        CREATE TABLE seen(doc TEXT, line INTEGER, note TEXT, PRIMARY KEY(doc, line)) WITHOUT ROWID;
        CREATE TABLE loose(name TEXT, value TEXT);
        ''')
        c.execute("INSERT INTO scope VALUES('M164', 1)")
        c.execute("INSERT INTO item(sub, aed) VALUES('M164', '10.00')")
    with closing(datastore.connect(home, 'access')) as c, c:
        c.execute('CREATE TABLE access_user(account TEXT PRIMARY KEY, grp TEXT)')
        c.execute("INSERT INTO access_user VALUES('admin', 'Administrators')")
    with closing(datastore.connect(home, 'inputs')) as c, c:
        c.execute('CREATE TABLE files(id INTEGER PRIMARY KEY, name TEXT)')
        c.execute('CREATE TABLE gen_ccd(file INTEGER, line INTEGER, PRIMARY KEY(file, line))')
        c.execute("INSERT INTO gen_ccd VALUES(1, 1)")


def fingerprints(home):
    out = {}
    for ds in replica.DATASETS:
        with closing(datastore.connect(home, ds, readonly=True)) as c:
            out[ds] = replica.fingerprint(c)
    return out


class Shared(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.local, self.root = base / 'local', base / 'share'
        self.local.mkdir()
        self.root.mkdir()
        setup_local(self.local)
        self.ident = replica.share(self.local, self.root, replica_base=base / 'pc-a', account='ann', pc='PC-A')
        self.a_home = replica.replica_home(base / 'pc-a', self.ident)
        self.b_home = base / 'pc-b'
        replica.join(self.root, self.b_home, self.ident)
        self.a = replica.Sharing(self.root, self.a_home, self.ident, account='ann', pc='PC-A')
        self.b = replica.Sharing(self.root, self.b_home, self.ident, account='bob', pc='PC-B')
        datastore.share_with(self.a)
        datastore.share_with(self.b)

    def tearDown(self):
        datastore.share_with(None)
        self.tmp.cleanup()

    def write(self, home, sql, *args):
        with closing(datastore.connect(home, 'pool')) as c, c:
            c.execute(sql, args)

    def save(self, s, home, sql, *args):
        """A save the way the app makes one: catch up first, repeat when another PC was first."""
        s.run('test', lambda: self.write(home, sql, *args))

    def rows(self, home, sql, *args):
        with closing(datastore.connect(home, 'pool', readonly=True)) as c:
            return [tuple(r) for r in c.execute(sql, args)]

    def test_share_marks_folder_and_copies_are_equal(self):
        info = replica.marker(self.root)
        self.assertEqual(info['id'], self.ident)
        self.assertTrue(replica.ready(self.a_home, self.ident) and replica.ready(self.b_home, self.ident))
        self.assertEqual(fingerprints(self.a_home), fingerprints(self.b_home))
        # The original local workspace is left as it was (no sharing tables).
        with closing(sqlite3.connect(self.local / 'exception_pool.sqlite')) as c:
            self.assertIsNone(replica.state(c))
        with self.assertRaises(replica.Unshared):
            replica.share(self.local, self.root)

    def test_changes_travel_with_ids_and_app_triggers(self):
        self.write(self.a_home, "INSERT INTO item(sub, aed) VALUES('M164', '5.00')")
        self.write(self.a_home, "UPDATE item SET aed='11.00' WHERE id=1")
        self.write(self.a_home, "INSERT INTO seen VALUES('D1', 1, 'x'), ('D1', 2, 'y')")
        self.write(self.a_home, "DELETE FROM seen WHERE line=1")
        self.write(self.a_home, "UPDATE seen SET line=3 WHERE line=2")  # a key change
        self.write(self.a_home, "INSERT INTO loose VALUES('a', '1'), ('b', '2')")
        self.write(self.a_home, "DELETE FROM loose WHERE name='a'")
        self.assertEqual(self.b.sync(), 7)
        self.assertEqual(self.rows(self.b_home, 'SELECT id, aed, line_uid FROM item ORDER BY id'),
                         [(1, '11.00', 'L1'), (2, '5.00', 'L2')])
        self.assertEqual(self.rows(self.b_home, 'SELECT last FROM id_registry'), [(2,)])  # the trigger did not fire twice
        self.assertEqual(self.rows(self.b_home, 'SELECT doc, line, note FROM seen'), [('D1', 3, 'y')])
        self.assertEqual(fingerprints(self.a_home), fingerprints(self.b_home))
        # B's own trigger still works after applying.
        self.write(self.b_home, "INSERT INTO item(sub, aed) VALUES('M164', '1.00')")
        self.assertEqual(self.rows(self.b_home, 'SELECT line_uid FROM item WHERE id=3'), [('L3',)])
        self.a.sync()
        self.assertEqual(fingerprints(self.a_home), fingerprints(self.b_home))

    def test_line_tables_of_earlier_versions_stay_local(self):
        with closing(datastore.connect(self.a_home, 'inputs')) as c, c:
            c.execute('INSERT INTO gen_ccd VALUES(2, 2)')
        self.assertFalse(self.a.version_path('inputs', 1).exists())
        self.assertEqual(self.b.sync(), 0)

    def test_conflict_rolls_back_and_run_retries(self):
        self.write(self.a_home, "INSERT INTO item(sub, aed) VALUES('M164', '2.00')")
        # B has not caught up: its save is refused and nothing of it is kept.
        with self.assertRaises(ValueError):
            self.write(self.b_home, "INSERT INTO item(sub, aed) VALUES('M164', '3.00')")
        self.assertEqual(self.rows(self.b_home, 'SELECT count(*) FROM item'), [(1,)])
        # Through run() the operation is repeated on the latest data.
        self.save(self.a, self.a_home, "INSERT INTO item(sub, aed) VALUES('M164', '4.00')")
        calls = []

        def op():
            calls.append(1)
            self.write(self.b_home, "INSERT INTO item(sub, aed) VALUES('M164', '3.00')")
            return 'done'
        self.assertEqual(self.b.run('test', op), 'done')
        self.assertEqual(len(calls), 1)  # run() caught up first, so no conflict
        self.save(self.a, self.a_home, "INSERT INTO item(sub, aed) VALUES('M164', '6.00')")
        b_conflicts = []

        def stale():
            b_conflicts.append(1)
            if len(b_conflicts) == 1:  # A saves meanwhile
                self.save(self.a, self.a_home, "INSERT INTO item(sub, aed) VALUES('M164', '7.00')")
            self.write(self.b_home, "INSERT INTO item(sub, aed) VALUES('M164', '8.00')")
        self.b.run('test', stale)
        self.assertEqual(len(b_conflicts), 2)
        self.a.sync()
        self.assertEqual(fingerprints(self.a_home), fingerprints(self.b_home))
        ids = self.rows(self.a_home, 'SELECT id, aed, line_uid FROM item ORDER BY id')
        self.assertEqual([r[1] for r in ids], ['10.00', '2.00', '4.00', '3.00', '6.00', '7.00', '8.00'])
        self.assertEqual(len({r[2] for r in ids}), len(ids))

    def test_conflict_after_partial_save_is_reported(self):
        def two_saves():
            self.write(self.b_home, "INSERT INTO loose VALUES('first', '1')")
            self.save(self.a, self.a_home, "INSERT INTO loose VALUES('other', '1')")
            self.write(self.b_home, "INSERT INTO loose VALUES('second', '1')")
        with self.assertRaisesRegex(ValueError, 'part of this change'):
            self.b.run('test', two_saves)
        self.b.sync()
        self.a.sync()
        self.assertEqual(fingerprints(self.a_home), fingerprints(self.b_home))
        self.assertEqual(self.rows(self.a_home, 'SELECT name FROM loose ORDER BY rowid'), [('first',), ('other',)])

    def test_swallowed_conflict_is_still_retried(self):
        self.write(self.a_home, "INSERT INTO loose VALUES('a', '1')")
        seen = []

        def careless():
            seen.append(1)
            try:
                self.write(self.b_home, "INSERT INTO loose VALUES('b', '1')")
            except Exception as exc:  # code that reports errors per item
                return f'failed: {exc}'
            return 'ok'
        self.b._local.op = None
        # Prevent run()'s first catch-up so the first attempt conflicts.
        original = self.b.sync
        self.b.sync = lambda *a, **k: 0 if not seen else original(*a, **k)
        self.assertEqual(self.b.run('test', careless), 'ok')
        self.assertEqual(len(seen), 2)

    def test_new_tables_and_columns_reach_other_copies(self):
        with closing(datastore.connect(self.a_home, 'pool')) as c:
            c.execute('CREATE TABLE IF NOT EXISTS later(id INTEGER PRIMARY KEY, v TEXT)')  # DDL outside a transaction
            c.execute("ALTER TABLE item ADD COLUMN note TEXT NOT NULL DEFAULT ''")
            c.execute('CREATE INDEX later_v ON later(v)')
            with c:
                c.execute("INSERT INTO later(v) VALUES('x')")
            with c:
                c.execute("UPDATE item SET note='hello' WHERE id=1")
        self.b.sync()
        self.assertEqual(self.rows(self.b_home, 'SELECT v FROM later'), [('x',)])
        self.assertEqual(self.rows(self.b_home, 'SELECT note FROM item'), [('hello',)])
        with closing(datastore.connect(self.b_home, 'pool', readonly=True)) as c:
            info = {r[1]: (r[3], r[4]) for r in c.execute('PRAGMA table_info(item)')}
            self.assertEqual(info['note'], (1, "''"))
            self.assertTrue(c.execute("SELECT 1 FROM sqlite_master WHERE name='later_v'").fetchone())
        # B's own app code creating the same table again changes nothing; B's rows travel back.
        with closing(datastore.connect(self.b_home, 'pool')) as c:
            c.execute('CREATE TABLE IF NOT EXISTS later(id INTEGER PRIMARY KEY, v TEXT)')
            with c:
                c.execute("INSERT INTO later(v) VALUES('y')")
        self.a.sync()
        self.assertEqual(self.rows(self.a_home, 'SELECT v FROM later ORDER BY id'), [('x',), ('y',)])
        self.assertEqual(fingerprints(self.a_home), fingerprints(self.b_home))

    def test_table_created_on_both_before_any_rows(self):
        for home in (self.a_home, self.b_home):
            with closing(datastore.connect(home, 'pool')) as c:
                c.execute('CREATE TABLE IF NOT EXISTS both_(id INTEGER PRIMARY KEY, v TEXT)')
        self.write(self.a_home, "INSERT INTO both_(v) VALUES('a')")
        self.b.run('t', lambda: self.write(self.b_home, "INSERT INTO both_(v) VALUES('b')"))
        self.a.sync()
        self.assertEqual(self.rows(self.a_home, 'SELECT id, v FROM both_ ORDER BY id'), [(1, 'a'), (2, 'b')])
        self.assertEqual(fingerprints(self.a_home), fingerprints(self.b_home))

    def test_change_file_is_readable_record(self):
        self.write(self.a_home, "INSERT INTO loose VALUES('a', '1')")
        lines = gzip.decompress(self.a.version_path('pool', 1).read_bytes()).decode().splitlines()
        header = json.loads(lines[0])
        self.assertEqual((header['account'], header['pc'], header['version'], header['base']), ('ann', 'PC-A', 1, 0))
        self.assertEqual(json.loads(lines[-1]), ['end', 1])

    def test_published_but_not_committed_is_recovered(self):
        class Stop(Exception):
            pass
        original = datastore._Connection._checked

        def crash_after_publish(conn):
            original(conn)
            raise Stop  # the PC stopped after publishing, before its own commit
        datastore._Connection._checked = crash_after_publish
        try:
            with self.assertRaises(Stop):
                self.write(self.a_home, "INSERT INTO loose VALUES('kept', '1')")
        finally:
            datastore._Connection._checked = original
        self.assertEqual(self.rows(self.a_home, 'SELECT count(*) FROM loose'), [(0,)])
        self.a.sync()
        self.assertEqual(self.rows(self.a_home, 'SELECT name FROM loose'), [('kept',)])

    def test_checkpoint_lets_a_new_pc_start_late(self):
        for i in range(5):
            self.write(self.a_home, "INSERT INTO loose VALUES(?, '1')", f'n{i}')
        self.assertEqual(self.a.checkpoint('pool'), 5)
        self.write(self.a_home, "INSERT INTO loose VALUES('after', '1')")
        c_home = Path(self.tmp.name) / 'pc-c'
        replica.join(self.root, c_home, self.ident)
        with closing(sqlite3.connect(c_home / 'exception_pool.sqlite')) as c:
            self.assertEqual(replica.state(c)['version'], 5)
        third = replica.Sharing(self.root, c_home, self.ident, account='cy', pc='PC-C')
        datastore.share_with(third)
        third.sync()
        self.assertEqual(fingerprints(c_home), fingerprints(self.a_home))
        # Only the newest copies are kept.
        self.a.checkpoint('pool')
        self.write(self.a_home, "INSERT INTO loose VALUES('later', '1')")
        self.a.checkpoint('pool')
        self.assertEqual(replica.snapshots(self.root, 'pool'), [6, 7])
        self.assertEqual(len(list((self.root / 'snap' / 'pool').glob('*.json'))), 2)

    def test_other_app_version_is_refused(self):
        self.write(self.a_home, "INSERT INTO loose VALUES('a', '1')")
        old = replica.APP
        replica.APP = 'p17029-data-old'
        try:
            with self.assertRaisesRegex(replica.Unshared, 'another version of the app'):
                self.b.sync()
        finally:
            replica.APP = old

    def test_many_saves_from_two_pcs_at_once(self):
        """Stress: both PCs save as fast as they can; every save lands once and the copies agree."""
        errors = []

        def worker(s, home, tag):
            try:
                for i in range(25):
                    def op():
                        with closing(datastore.connect(home, 'pool')) as c, c:
                            c.execute('BEGIN IMMEDIATE')
                            c.execute("INSERT INTO item(sub, aed) VALUES('M164', ?)", (f'{tag}{i}',))
                            c.execute("UPDATE scope SET active=active+1 WHERE sub='M164'")
                    s.run('stress', op)
            except Exception as exc:  # pragma: no cover - reported below
                errors.append(repr(exc))
        threads = [threading.Thread(target=worker, args=(self.a, self.a_home, 'a')),
                   threading.Thread(target=worker, args=(self.b, self.b_home, 'b'))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.a.sync()
        self.b.sync()
        self.assertEqual(fingerprints(self.a_home), fingerprints(self.b_home))
        self.assertEqual(self.rows(self.a_home, "SELECT active FROM scope"), [(51,)])
        uids = self.rows(self.a_home, 'SELECT line_uid FROM item')
        self.assertEqual(len(uids), 51)
        self.assertEqual(len(set(uids)), 51)


class Files(unittest.TestCase):
    def test_place_moves_across_drives_without_half_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, 'a.bin')
            src.write_bytes(b'data')
            dst = Path(tmp, 'sub', 'b.bin')
            datastore.place(src, dst)
            self.assertEqual(dst.read_bytes(), b'data')
            self.assertFalse(src.exists())

    def test_area_is_local_without_sharing(self):
        self.assertEqual(datastore.area('/x', 'objects'), Path('/x') / 'objects')
        with self.assertRaises(ValueError):
            datastore.area('/x', 'other')

    def test_probe_accepts_a_normal_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            replica.probe(tmp)
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == '__main__':
    unittest.main()


def setup_lines(home, uploads=((1, 3), (2, 2))):
    """CCD and LG lines the way the app stores them, for uploads (id, number of lines)."""
    with closing(datastore.connect(home, 'inputs')) as c, c, linefiles.Lines(home, inputs=c) as files:
        c.execute('CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, name TEXT)')
        linefiles.schema(c)
        for ident, n in uploads:
            c.execute('INSERT INTO files(id, name) VALUES(?, ?)', (ident, f'ccd{ident}.dlt'))
            files.write('ccd', ident, [(i, f'INV{ident}-{i}', 'USD', f'{i}.50', '176', f'{i:010d}', None, None, 'Sale', None) for i in range(1, n + 1)])
            files.write('ref_line', ident, [(i, f'{i:010d}', '176', '1', '41061', 'USD', '1.00', '3.67', '', 'PAX', '', ident * 1000 + i) for i in range(1, n + 1)], against=[])


def lines_of(home, where='true'):
    return held_lines(home, 'ccd', 'file_id, line, invoice, amount', where, 'file_id, line')


class SharedLines(unittest.TestCase):
    """Register lines are shared in one file per upload, which a PC copies only when it needs it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.local, self.root = base / 'local', base / 'share'
        self.local.mkdir()
        self.root.mkdir()
        setup_local(self.local)
        setup_lines(self.local)
        self.ident = replica.share(self.local, self.root, replica_base=base / 'pc-a', account='ann', pc='PC-A')
        self.a_home = replica.replica_home(base / 'pc-a', self.ident)
        self.b_home = base / 'pc-b'
        replica.join(self.root, self.b_home, self.ident)
        self.a = replica.Sharing(self.root, self.a_home, self.ident, account='ann', pc='PC-A')
        self.b = replica.Sharing(self.root, self.b_home, self.ident, account='bob', pc='PC-B')
        datastore.share_with(self.a)
        datastore.share_with(self.b)

    def tearDown(self):
        datastore.share_with(None)
        self.tmp.cleanup()

    def shared(self, table):
        return sorted(p.name for p in (self.root / 'lines' / table).glob('*'))

    def here(self, home):
        return sorted((t, p.name) for t, p, _, _ in linefiles.present(home))

    def upload(self, s, ident, n):
        s.run('upload', lambda: setup_lines(s.home, ((ident, n),)))

    def test_lines_are_not_in_full_copies_and_come_when_needed(self):
        self.assertEqual(self.here(self.b_home), [])  # a joining PC copies no lines at first
        self.assertEqual({t: len(self.shared(t)) for t in linefiles.TABLES if self.shared(t)}, dict(ccd=2, ref_line=2, ref_sig=2))
        self.assertEqual(self.b.lines_info(), dict(loaded=0, shared=6, mb=0, limit_mb=replica.LINE_CACHE // 1048576))
        with linefiles.Lines(self.b_home) as files:  # only the files of the upload asked for
            self.assertEqual(files.view('ccd', uploads=[2]).execute('SELECT count(*) FROM ccd').fetchone(), (2,))
        self.assertEqual(len(self.here(self.b_home)), 1)
        self.assertEqual(lines_of(self.b_home), lines_of(self.a_home))
        self.assertEqual(held_lines(self.b_home, 'ref_line'), held_lines(self.a_home, 'ref_line'))
        self.assertEqual(self.b.lines_info()['loaded'], 4)
        self.assertEqual(self.b.load_files('ccd', self.shared('ccd')), 0)  # nothing left to copy
        # Copying lines is not a change of the shared data.
        self.assertEqual(self.b.sync(), 0)
        self.assertFalse(self.b.version_path('inputs', 1).exists())

    def test_an_upload_publishes_its_lines_once(self):
        self.upload(self.a, 3, 1000)
        change = gzip.decompress(self.a.version_path('inputs', 1).read_bytes()).decode()
        self.assertNotIn('INV3-1', change)  # the lines travel in lines/, the change file only names their file
        self.assertIn('line_file', change)
        self.assertEqual(len(self.shared('ccd')), 3)
        self.b.sync()
        self.assertEqual(self.here(self.b_home), [])
        self.assertEqual(lines_of(self.b_home, 'file_id=3'), lines_of(self.a_home, 'file_id=3'))
        self.assertEqual(len(lines_of(self.b_home, 'file_id=3')), 1000)

    def test_a_save_that_fails_or_is_repeated_leaves_no_wrong_file(self):
        first = self.b.version_path('inputs', 1)
        self.upload(self.a, 3, 10)
        before = first.read_bytes()
        original, seen = self.b.sync, []
        self.b.sync = lambda *a, **k: 0 if not seen else original(*a, **k)  # PC B does not notice that A was first

        def late():
            seen.append(1)
            setup_lines(self.b_home, ((4, 20),))
        self.b.run('upload', late)
        self.b.sync = original
        self.assertEqual(len(seen), 2)
        self.assertEqual(first.read_bytes(), before)
        self.a.sync()
        self.assertEqual(lines_of(self.a_home), lines_of(self.b_home))
        self.assertEqual(len(lines_of(self.a_home)), 35)
        self.assertEqual(len(self.shared('ccd')), 4)  # the repeated save made the same file again

    def test_changes_pause_when_the_lines_cannot_be_shared(self):
        with mock.patch.object(replica, 'put_file', side_effect=OSError(53, 'The network path was not found')):
            with self.assertRaisesRegex(ValueError, 'cannot be reached, so changes are paused. Nothing was saved'):
                self.upload(self.a, 3, 10)
        self.assertEqual(len(lines_of(self.a_home)), 5)
        self.upload(self.a, 3, 10)
        self.b.sync()
        self.assertEqual(len(lines_of(self.b_home)), 15)

    def test_unused_files_are_dropped_and_come_back(self):
        self.upload(self.a, 9, 5000)
        self.b.sync()
        big, all_ = self.shared('ccd'), lines_of(self.b_home)
        self.assertEqual(self.b.trim_files(), 0, 'files used in the last day are kept')
        paths = {p.stat().st_size: p for _, p, _, _ in linefiles.present(self.b_home)}
        big = paths[max(paths)]
        now = time.time()
        for p in paths.values():
            os.utime(p, (now - 3 * 86400,) * 2)
        os.utime(big, (now - 4 * 86400,) * 2)
        limit = replica.LINE_CACHE
        replica.LINE_CACHE = sum(paths) - 1
        try:
            self.assertEqual(self.b.trim_files(), 1)  # over the limit: the one not used for longest
        finally:
            replica.LINE_CACHE = limit
        self.assertFalse(big.exists())
        os.utime(paths[min(paths)], (now - replica.LINE_IDLE - 10,) * 2)
        self.assertEqual(self.b.trim_files(), 1)  # not used for a month
        self.assertEqual(lines_of(self.b_home), all_)  # copied again when needed
        # A file the shared folder does not have is never dropped, and one no upload names goes after an hour.
        name = big.name
        (self.root / 'lines' / 'ccd' / name).unlink()
        os.utime(big, (now - 2 * replica.LINE_IDLE,) * 2)
        self.assertEqual(self.b.trim_files(), 0)
        loose = big.with_name('0' * 64 + '.parquet'); loose.write_bytes(b'x'); os.utime(loose, (now - 7200,) * 2)
        self.assertEqual(self.b.trim_files(), 1)
        self.assertFalse(loose.exists())

    def test_a_damaged_or_missing_shared_file_is_reported(self):
        file = self.root / 'lines' / 'ccd' / self.shared('ccd')[0]
        data = file.read_bytes()
        file.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with mock.patch.object(replica.time, 'sleep', lambda s: None):
            with self.assertRaisesRegex(ValueError, 'Lines needed here cannot be read from the shared folder.*damaged'):
                lines_of(self.b_home)
            file.unlink()
            with self.assertRaisesRegex(ValueError, 'is missing from the shared folder.*Try again'):
                lines_of(self.b_home)
        self.assertFalse([p for p in linefiles.folder(self.b_home, 'ccd').iterdir() if p.name.startswith('.')])
        file.write_bytes(data)
        self.assertEqual(lines_of(self.b_home), lines_of(self.a_home))

    def test_lines_no_upload_names_leave_the_shared_folder_after_a_day(self):
        name = held_name = self.shared('ccd')
        with closing(datastore.connect(self.a_home, 'inputs')) as c, c:
            held_name = c.execute("SELECT name FROM line_file WHERE tbl='ccd' AND file=1").fetchone()[0]
            linefiles.drop(c, 'ccd', 1)
        old = self.root / 'lines' / 'ccd' / held_name
        self.a._tidy_lines()
        self.assertTrue(old.exists())  # another PC may still read it
        os.utime(old, (time.time() - 90000,) * 2)
        self.a._tidy_lines()
        self.assertTrue(old.exists())  # noticed for the first time a moment ago
        self.a._loose = {k: v - 7200 for k, v in self.a._loose.items()}
        self.a._tidy_lines()
        self.assertEqual(self.shared('ccd'), [n for n in name if n != held_name])

    def test_backup_of_a_shared_copy_holds_every_line(self):
        import close_tools, zipfile
        dest = Path(self.tmp.name) / 'backup.zip'
        close_tools.backup(self.b_home, dest)
        out = Path(self.tmp.name) / 'restored'
        with zipfile.ZipFile(dest) as z:
            z.extractall(out)
        self.assertEqual(self.here(self.b_home), [], 'the backup did not copy the lines to this PC')
        self.assertEqual(lines_of(out), lines_of(self.a_home))
        with closing(sqlite3.connect(out / 'pilot.sqlite')) as c:
            self.assertIsNone(replica.state(c))

    def test_catalog_created_in_the_same_save(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            local, root = base / 'l', base / 's'
            local.mkdir(); root.mkdir()
            setup_local(local)  # no register lines yet
            ident = replica.share(local, root, replica_base=base / 'a')
            home = replica.replica_home(base / 'a', ident)
            s = replica.Sharing(root, home, ident)
            datastore.share_with(s)
            s.run('first upload', lambda: setup_lines(home, ((5, 4),)))
            other = base / 'b'
            replica.join(root, other, ident)
            t = replica.Sharing(root, other, ident)
            datastore.share_with(t)
            t.sync()
            self.assertEqual(lines_of(other), lines_of(home))
            self.assertEqual(len(lines_of(other)), 4)


def uuid_like(i):
    import hashlib
    return hashlib.sha256(str(i).encode()).hexdigest()


class Parts(unittest.TestCase):
    """No file in the shared folder is larger than PART; downloads check and resume part by part."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(datastore.share_with, None)
        self.old = replica.PART
        replica.PART = 64 * 1024
        self.addCleanup(setattr, replica, 'PART', self.old)
        base = Path(self.tmp.name)
        self.local, self.root = base / 'local', base / 'share'
        self.local.mkdir(); self.root.mkdir()
        setup_local(self.local)
        with closing(datastore.connect(self.local, 'pool')) as c, c:
            c.executemany("INSERT INTO loose VALUES(?, ?)", [(f'n{i}', uuid_like(i) * 4) for i in range(3000)])
        self.ident = replica.share(self.local, self.root, replica_base=base / 'pc-a')
        self.a_home = replica.replica_home(base / 'pc-a', self.ident)
        self.a = replica.Sharing(self.root, self.a_home, self.ident)
        datastore.share_with(self.a)

    def biggest(self):
        return max(p.stat().st_size for p in self.root.rglob('*') if p.is_file())

    def test_full_copies_and_change_files_are_cut_into_parts(self):
        self.assertLessEqual(self.biggest(), replica.PART)
        self.assertGreater(len(list((self.root / 'snap' / 'pool' / 'parts').glob('*.gz'))), 3)
        def big():
            with closing(datastore.connect(self.a_home, 'pool')) as c, c:
                c.executemany("INSERT INTO loose VALUES(?, ?)", [(f'm{i}', uuid_like(-i) * 4) for i in range(3000)])
        self.a.run('big change', big)
        self.assertLessEqual(self.biggest(), replica.PART)
        self.assertTrue((self.root / 'log' / 'pool' / 'parts').is_dir())
        b_home = Path(self.tmp.name) / 'pc-b'
        replica.join(self.root, b_home, self.ident)
        b = replica.Sharing(self.root, b_home, self.ident)
        datastore.share_with(b)
        self.assertEqual(b.sync(), 1)
        self.assertEqual(fingerprints(b_home), fingerprints(self.a_home))
        # A new full copy reuses the parts that did not change.
        self.a.checkpoint('pool')
        before = set((self.root / 'snap' / 'pool' / 'parts').glob('*.gz'))
        self.a.run('small change', lambda: self.write_pool("UPDATE loose SET value='x' WHERE name='n5'"))
        self.a.checkpoint('pool')
        after = set((self.root / 'snap' / 'pool' / 'parts').glob('*.gz'))
        self.assertLessEqual(len(after - before), 3, 'only the parts holding changed pages are new')
        self.assertGreater(len(before), 20)

    def write_pool(self, sql):
        with closing(datastore.connect(self.a_home, 'pool')) as c, c:
            c.execute(sql)

    def test_interrupted_download_resumes_and_damage_is_found(self):
        b_home = Path(self.tmp.name) / 'pc-b'
        real = replica._copy
        calls = {'n': 0}

        def flaky(src, folder, suffix, packed=False):
            calls['n'] += 1
            if calls['n'] == 3:
                raise ConnectionResetError(104, 'The network connection was lost')
            return real(src, folder, suffix, packed)
        with mock.patch.object(replica, '_copy', flaky), mock.patch.object(replica.time, 'sleep', lambda s: None):
            replica.join(self.root, b_home, self.ident)  # the dropped part is fetched again
        self.assertEqual(fingerprints(b_home), fingerprints(self.a_home))
        part = sorted((self.root / 'snap' / 'pool' / 'parts').glob('*.gz'))[0]
        part.write_bytes(b'damaged' + part.read_bytes()[7:])
        with self.assertRaisesRegex(replica.Unshared, 'damaged'):
            replica.download(self.root, self.ident, Path(self.tmp.name) / 'pc-c', 'pool')
