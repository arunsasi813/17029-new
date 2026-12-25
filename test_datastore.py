import ast, io, os, sqlite3, time, unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import datastore, engine, measure, pool, workspace

ROOT = Path(__file__).parent


class LayerGateTest(unittest.TestCase):
    """Phase 1 gate: every workspace database is opened through datastore.py."""

    def test_no_module_opens_sqlite_directly(self):
        found = []
        for f in sorted(ROOT.glob('*.py')):
            if f.name.startswith('test_') or f.name in ('datastore.py', 'build_windows.py'):
                continue
            tree = ast.parse(f.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'connect' \
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == 'sqlite3':
                    found.append(f'{f.name}:{node.lineno} sqlite3.connect')
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if 'ATTACH DATABASE' in node.value.upper():
                        found.append(f'{f.name}:{node.lineno} ATTACH')
                    if any(name in node.value for name in datastore.FILES):
                        found.append(f'{f.name}:{node.lineno} file name {node.value!r}')
        self.assertEqual(found, [], 'Open workspace databases through datastore.py')


class DatastoreTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.home = Path(tmp.name).resolve() / 'data'

    def test_settings_match_each_dataset(self):
        for name, (file, timeout, wal) in datastore.DATASETS.items():
            with closing(datastore.connect(self.home, name)) as c:
                self.assertIs(c.row_factory, sqlite3.Row)
                self.assertEqual(c.execute('PRAGMA foreign_keys').fetchone()[0], 1)
                self.assertEqual(c.execute('PRAGMA journal_mode').fetchone()[0], 'wal' if wal else 'delete')
            self.assertTrue((self.home / file).is_file())
        self.assertTrue(datastore.is_workspace(self.home))
        with self.assertRaises(ValueError): datastore.connect(self.home, 'other')

    def test_readonly_refuses_changes_and_missing_files(self):
        with self.assertRaises(ValueError): datastore.connect(self.home, 'pool', readonly=True)
        with closing(pool.db(self.home)):
            pass
        with closing(datastore.connect(self.home, 'pool', readonly=True)) as c:
            self.assertGreater(c.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()[0], 0)
            with self.assertRaises(sqlite3.Error): c.execute('CREATE TABLE x(y)')

    def test_attach_snapshot_and_backup(self):
        with closing(engine.db(self.home)):
            pass
        with closing(pool.db(self.home)) as c:
            datastore.attach(c, self.home, 'inputs', 'feed')
            self.assertEqual(c.execute('SELECT COUNT(*) FROM feed.files').fetchone()[0], 0)
            with self.assertRaises(ValueError): datastore.attach(c, self.home, 'inputs', 'x; DROP')
        copy = datastore.snapshot(self.home, 'pool', self.home.parent / 'copy.sqlite')
        with closing(sqlite3.connect(copy)) as c:
            self.assertTrue(c.execute("SELECT 1 FROM sqlite_master WHERE name='item'").fetchone())
        self.assertGreater(datastore.counts().get(('pool', 'read'), 0), 0)

    def test_folders_of_a_run_that_was_ended_by_force_go_after_three_days(self):
        with TemporaryDirectory() as tmp, patch('tempfile.gettempdir', return_value=tmp), patch('tempfile.tempdir', tmp):
            old, late, other = (Path(tmp) / n for n in (datastore.OWN + 'review-a', datastore.OWN + 'ccd-b', 'something-else'))
            for p in (old, late, other):
                p.mkdir()
                (p / 'lines.parquet').write_bytes(b'x')
            for p, days in ((old, 4), (late, 2), (other, 40)):
                os.utime(p, (time.time() - days * 86400,) * 2)
            mine = datastore.own_folder('review')
            self.assertEqual({p.name for p in Path(tmp).iterdir()}, {late.name, other.name, Path(mine.name).name})
            mine.cleanup()
            self.assertFalse(Path(mine.name).exists())


class MeasureTest(unittest.TestCase):
    def test_reports_tables_partitions_and_precision(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            with closing(workspace.connect(home, 'me')):
                pass
            with closing(pool.db(home)) as c, c:
                c.execute("INSERT INTO scope VALUES('M164','2026-09',1,'0')")
                pool.insert(c, 'M164', '2026-09', 'SLP', 'D1', '', 'I1', 'USD', '10.5', '-38.5625', 'f', 1, 'open', '')
                # A value saved by an older version, before amounts were rounded to 2 decimals.
                c.execute("INSERT INTO item(sub,period,branch,doc,ofdoc,inv,ccy,fc,aed,filename,line,state,reason) "
                          "VALUES('M164','2026-09','SLP','D2','','I2','USD',NULL,'1.12345678901','f','2','open','')")
            report = measure.run(home)
            body = measure.text(report)
            self.assertIn('item', body); self.assertIn('M164', body)
            aed = next(a for a in report['datasets']['pool']['amounts'] if a['table'] == 'item' and a['column'] == 'aed')
            self.assertEqual((aed['numbers'], aed['max_scale'], aed['over']), (2, 11, 1))
            self.assertIn('exceed DECIMAL(38, 10): item.aed', body)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(measure.cli(home), 0)
                self.assertEqual(measure.cli(home / 'nothing'), 1)
            self.assertTrue(list(home.glob('17029-measure-*.txt')))


if __name__ == '__main__':
    unittest.main()
