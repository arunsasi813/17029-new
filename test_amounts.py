import json, sqlite3, tempfile, unittest
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import amounts
import engine as e
import offsets
import pool


class RoundingTest(unittest.TestCase):
    def test_half_up_and_no_negative_zero(self):
        self.assertEqual(str(e.round2('2.345')), '2.35')
        self.assertEqual(str(e.round2('-2.345')), '-2.35')
        self.assertEqual(str(e.round2('-0.004')), '0.00')
        self.assertEqual(str(e.money('1,234.5')), '1234.50')
        with self.assertRaisesRegex(ValueError, 'at most 2 decimals'):
            e.typed_money('1.005', 'tolerance')
        self.assertEqual(str(e.typed_money('1.5')), '1.50')

    def test_new_pool_lines_are_stored_with_two_decimals(self):
        with tempfile.TemporaryDirectory() as d, closing(pool.db(Path(d))) as c, c:
            c.execute('INSERT INTO scope VALUES(?,?,?,?)', ('M164', '2026-09', 1, '0'))
            pool.insert(c, 'M164', '2026-09', 'SLP', 'D', '', 'I', 'USD', '10.005', '36.7449', 'f', 1, 'open', '')
            self.assertEqual(c.execute('SELECT fc,aed FROM item').fetchone()[:], ('10.01', '36.74'))


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.home = Path(self.tmp.name)
        with closing(offsets.connect(self.home)) as c, c:
            c.execute('INSERT INTO scope VALUES(?,?,?,?)', ('M164', '2026-09', 1, '0'))
            for doc, aed in [('A', '100'), ('A', '-99'), ('B', '5')]:
                pool.insert(c, 'M164', '2026-09', 'SLP', doc, '', '', 'AED', aed, aed, 'x', 1, 'open', tag='Sale')
            rows = list(c.execute("SELECT * FROM item WHERE doc='A' ORDER BY id"))
            self.group = offsets.move(c, 'M164', 'A', rows, Decimal('1'), Decimal('1'), 'exchange', 'Test', False, '2026-09')
            # What an older version stored: long decimals everywhere.
            c.execute("UPDATE item SET aed='100.005',fc='100.005' WHERE doc='A' AND aed='100.00'")
            c.execute("UPDATE item SET aed='-99.994',fc='-99.994' WHERE doc='A' AND aed='-99.00'")
            c.execute("UPDATE item SET aed='5.12345678' WHERE doc='B'")
            c.execute("UPDATE offset_group SET residual='1.011',impact='1.011' WHERE id=?", (self.group,))
            c.execute("UPDATE item SET aed='1.011' WHERE branch='Exchange Impact'")
            c.execute("UPDATE scope SET balance='106.1234'")

    def tearDown(self):
        self.tmp.cleanup()

    def test_rounds_once_after_backup_and_reports(self):
        self.assertTrue(amounts.needed(self.home))
        message = amounts.migrate(self.home, now=datetime(2026, 12, 1, 9, 30))
        self.assertIn('2 decimals', message)
        backup = self.home / 'backups' / 'before-2-decimals-20261201-093000' / 'exception_pool.sqlite'
        with closing(sqlite3.connect(backup)) as old:  # the backup keeps the old values
            self.assertEqual(old.execute("SELECT aed FROM item WHERE doc='B'").fetchone()[0], '5.12345678')
        with closing(pool.db(self.home)) as c:
            self.assertEqual(sorted(r[0] for r in c.execute("SELECT aed FROM item WHERE branch='SLP'")), ['-99.99', '100.01', '5.12'])
            # The group's difference is the sum of its rounded lines, and so is its open impact line.
            self.assertEqual(c.execute('SELECT residual,impact FROM offset_group WHERE id=?', (self.group,)).fetchone()[:], ('0.02', '0.02'))
            self.assertEqual(c.execute("SELECT aed FROM item WHERE branch='Exchange Impact'").fetchone()[0], '0.02')
            self.assertEqual(c.execute('SELECT balance FROM scope').fetchone()[0], '106.12')
        report = self.home / '17029-two-decimals-20261201-093000.txt'
        text = report.read_text(encoding='utf-8')
        self.assertIn('item.aed: 4', text); self.assertIn('M164', text); self.assertIn(str(backup.parent), text)
        detail = json.loads(report.with_suffix('.json').read_text(encoding='utf-8'))
        self.assertEqual(detail['derived']['groups'], 1); self.assertEqual(detail['derived']['impact_lines'], 1)
        self.assertIn('M164', detail['before'])
        self.assertFalse(amounts.needed(self.home))
        self.assertIsNone(amounts.migrate(self.home))  # once only

    def test_nothing_to_round_only_marks(self):
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET aed='1.00',fc='1.00'"); c.execute("UPDATE offset_group SET residual='0.00',impact='0.00'")
            c.execute("UPDATE scope SET balance='0'")
        self.assertIsNone(amounts.migrate(self.home))
        self.assertFalse((self.home / 'backups').exists())
        self.assertFalse(amounts.needed(self.home))

    def test_empty_folder(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(amounts.needed(d)); self.assertIsNone(amounts.migrate(d))


if __name__ == '__main__':
    unittest.main()
