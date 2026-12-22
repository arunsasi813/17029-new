"""Shared workspace engine (replica.py): copies on several PCs stay identical through one shared folder."""
import gzip
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

import datastore
import replica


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

    def test_cache_tables_stay_local(self):
        with closing(datastore.connect(self.a_home, 'inputs')) as c, c:
            c.execute('INSERT INTO gen_ccd VALUES(2, 2)')
        self.assertFalse(self.a.version_path('inputs', 1).exists())
        self.b.sync()
        with closing(datastore.connect(self.b_home, 'inputs', readonly=True)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM gen_ccd').fetchone()[0], 1)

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
        self.assertEqual(len(list((self.root / 'snap' / 'pool').glob('*.sqlite'))), 2)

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
