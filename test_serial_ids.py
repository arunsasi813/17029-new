import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import close_tools
import offsets
import pool
import reports


def add(c,sub='M164'):
    pool.insert(c,sub,'2026-09','SLP','TEST','','','AED','1','1','fixture',1,'open')


class SerialIDs(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.home=Path(tmp.name)
        with closing(offsets.connect(self.home)) as c,c:
            c.executemany('INSERT INTO scope VALUES (?,?,?,?)', [(s,'2026-09',1,'0') for s in ('M164','M692')])

    def test_concurrent_writers_one_registry_across_subnominals(self):
        barrier=Barrier(8)
        def worker(i):
            with closing(offsets.connect(self.home)) as c:
                barrier.wait(timeout=10)
                for _ in range(20):
                    with c:
                        c.execute('BEGIN IMMEDIATE');add(c,'M164' if i%2 else 'M692')
                        offsets.post_batch(c,offsets.next_code(c),'M164','2026-09','no-line',offsets.e.ZERO)
        with ThreadPoolExecutor(max_workers=8) as executor:list(executor.map(worker,range(8)))
        with closing(offsets.connect(self.home)) as c:
            ids=[r[0] for r in c.execute('SELECT line_uid FROM item ORDER BY line_uid')]
            codes=[r[0] for r in c.execute('SELECT id FROM offset_batch ORDER BY id')]
        self.assertTrue(all(len(x)==10 and x.startswith('L') for x in ids))
        self.assertEqual([int(x[1:],36) for x in ids],list(range(1,161)))
        self.assertEqual([int(k,36) for k in codes],list(range(1,161)))
        self.assertTrue(all(len(k)==6 for k in codes))

    def test_atomic_rollback_and_no_wrap(self):
        with closing(offsets.connect(self.home)) as c:
            c.execute('BEGIN IMMEDIATE');add(c);self.assertEqual(offsets.next_code(c),'000001');c.rollback()
            with c:
                c.execute('BEGIN IMMEDIATE');add(c);self.assertEqual(offsets.next_code(c),'000001')
            self.assertEqual(c.execute('SELECT line_uid FROM item').fetchone()[0],'L000000001')
            with c:c.executemany('UPDATE id_registry SET last=? WHERE kind=?', [(36**9-1,'line'),(36**6-1,'reco')])
            with self.assertRaisesRegex(sqlite3.IntegrityError,'exhausted'):
                with c:add(c)
            with self.assertRaisesRegex(ValueError,'exhausted'):
                with c:c.execute('BEGIN IMMEDIATE');offsets.next_code(c)

    def test_legacy_id_kept_on_upgrade(self):
        legacy='L-'+'A'*32
        with closing(pool.db(self.home)) as c,c:
            add(c);c.execute('UPDATE item SET line_uid=?',(legacy,));c.execute('DROP TRIGGER item_serial_uid_v2');c.execute('DROP TABLE id_registry')
            c.execute("CREATE TRIGGER item_new_uid AFTER INSERT ON item WHEN NEW.line_uid='' BEGIN UPDATE item SET line_uid='L-'||hex(randomblob(16)) WHERE id=NEW.id; END")
        self.assertEqual(reports.read_line(self.home,legacy)['line_uid'],legacy)
        with closing(pool.db(self.home)) as c,c:add(c)
        self.assertEqual(reports.read_line(self.home,'L000000001')['line_uid'],'L000000001')
        self.assertEqual(close_tools.row_query(key='AUTO-123456')[1],['AUTO-123456']*2)

    def test_upgrade_keeps_numeric_ids_and_continues_counter(self):
        with closing(pool.db(self.home)) as c,c:
            add(c)
            c.execute("UPDATE item SET line_uid='0000000035'")
            c.execute("UPDATE id_registry SET last=35 WHERE kind='line'")
            c.execute('DROP TRIGGER item_serial_uid_v2')
            c.execute("CREATE TRIGGER item_serial_uid_v1 AFTER INSERT ON item WHEN NEW.line_uid='' BEGIN UPDATE item SET line_uid='0000000036' WHERE id=NEW.id; END")
        with closing(pool.db(self.home)) as c,c:add(c)
        self.assertEqual(reports.read_line(self.home,'0000000035')['line_uid'],'0000000035')
        self.assertEqual(reports.read_line(self.home,'L000000010')['line_uid'],'L000000010')
