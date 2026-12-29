"""Two PCs on one shared workspace: accounts, entries, the difference with OF and saved reports."""
import json
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import accounts
import desktop
import entries
import of_feed
import pool
import test_shared_app as shared
from test_replica import fingerprints

READY = 'Reviewed entry to be generated'


class TwoPCs(unittest.TestCase):
    setUp, open_pc, run_op, job_error = (getattr(shared.TwoPCs, k) for k in ('setUp', 'open_pc', 'run_op', 'job_error'))

    def write(self, b, work):
        """A change to the pool as a long job of the PC makes it, seen by both."""
        def job():
            with closing(pool.db(b._data)) as c, c:
                return work(c)
        out = b._sharing.run('generate', job, long=True)
        self.both()
        return out

    def both(self):
        self.a._sharing.sync(); self.b._sharing.sync()
        a, b = fingerprints(self.a._data), fingerprints(self.b._data)
        self.assertEqual((a['pool'], a['access']), (b['pool'], b['access']))  # (a PC makes the empty tables of the inputs when a screen first needs them)

    def seed(self, lines, last='2026-11'):
        def work(c):
            c.executemany('INSERT OR IGNORE INTO scope(sub,last,active,balance) VALUES(?,?,1,?)', [('M692', last, '0'), ('M164', last, '0')])
            return [c.execute('SELECT line_uid FROM item WHERE id=?', (pool.insert(c, sub, period, branch, doc, ofdoc, '', 'AED', aed, aed, 'x', 1, 'open', gl_date='11/18/2026', tag='Sale'),)).fetchone()[0]
                    for sub, period, branch, doc, ofdoc, aed in lines]
        return self.write(self.a, work)

    def test_an_entry_from_the_excel_list_to_the_clearing(self):
        self.seed([('M692', '2026-11', 'SLP', '11', '', '110'), ('M692', '2026-11', 'SLP', '12', '', '-25'), ('M164', '2026-11', 'SLP', '12', '', '25'), ('M692', '2026-11', 'SLP', '13', '', '7.77')])
        for key, name in (('RAF', 'RAF'), ('LG', 'LG')):
            self.run_op(self.a, 'account-save', dict(key=key, name=name, nominal='21150', active='1', single='0'))
        self.both()
        # PC B takes the list, fills it and loads it.
        path = Path(self.tmp.name) / 'list.xlsx'
        with mock.patch.object(desktop.Bridge, '_dialog', lambda *a, **k: path):
            self.assertEqual(self.run_op(self.b, 'tag-template', dict(sub='M692'))['lines'], 3)
            from openpyxl import load_workbook
            w = load_workbook(path); ws = w.worksheets[0]; head = {c.value: c.column for c in ws[1]}
            row = {str(ws.cell(r, head['Document']).value): r for r in range(2, 5)}
            for doc, column, value in (('11', 'RAF', 30), ('11', 'LG', 20), ('12', 'Transfer to', 'M164'), ('13', 'Entry', 'LG')):
                ws.cell(row[doc], head[column], value)
            w.save(path); w.close()
            self.assertEqual(self.run_op(self.b, 'tag-file', {})['rows'], 3)
        plan = self.run_op(self.b, 'tag-check', {})
        self.assertEqual((plan['whole'], plan['split'], plan['rest'], plan['problems']), (2, 1, [1, '60.00'], 0))
        self.run_op(self.b, 'tag-apply', dict(proof=plan['proof']))
        self.both()
        # PC A makes the entry, PC B sees the transfer and keeps the OF reference.
        q = dict(sub='M692', comment='Reviewed and cleared in <MONTH>')
        seen = self.run_op(self.a, 'entry-preview', q)
        self.assertEqual((seen['docs'], seen['lines'], seen['without'][0]), (3, 4, 0))
        done = self.run_op(self.a, 'entry-generate', dict(q, proof=seen['proof']))
        self.assertEqual((done['id'], done['to']), ('E2A2A', ['M164']))
        self.both()
        todo = self.run_op(self.b, 'overview', {})['todo']
        self.assertEqual((todo['reference'], todo['allocate'], self.run_op(self.b, 'entry-allocations', dict(show='kept'))['rows'][0][:9]), (['E2A2A'], 0, ['E2A2A', 'M692', 'M164', '12', '-25.00', 0, '0.00', '25.00', 'Kept for the entry (kept by the app)']))
        self.run_op(self.b, 'entry-seen', dict(id='E2A2A', sub='M164'))
        self.assertEqual(self.run_op(self.b, 'entry-ref', dict(id='E2A2A', ref='551'))['found'], 0)
        # The posting arrives; PC A clears the entry, both subnominals agree.
        self.seed([('M692', '2026-12', 'Spreadsheet', '11', '551', '-50'), ('M692', '2026-12', 'Spreadsheet', '12', '551', '25'), ('M692', '2026-12', 'Spreadsheet', '13', '551', '-7.77'), ('M164', '2026-12', 'Spreadsheet', '12', '551', '-25')])
        cleared = self.run_op(self.a, 'entry-clear', dict(id='E2A2A'))
        self.assertEqual((cleared['docs'], cleared['left'], float(cleared['difference'])), (3, 0, 0))
        self.both()
        self.assertEqual([(r[0], s['key']) for r, s in zip(*(self.run_op(self.b, 'entry-list', dict(show='all'))[k] for k in ('rows', 'states')))], [('E2A2A', 'cleared')])
        self.assertEqual([r[9] for r in self.run_op(self.b, 'pool-list', dict(sub='M692', page='0', size='25'))['rows']], ['60.00'])

    def test_entries_generated_on_both_pcs_at_the_same_moment(self):
        uids = self.seed([(sub, '2026-11', 'SLP', str(n), '', str(n)) for sub in ('M692', 'M164') for n in range(1, 13)])
        self.run_op(self.a, 'account-save', dict(key='RAF', name='RAF', nominal='21150', active='1', single='0'))
        for sub, b, mine in (('M692', self.a, uids[:12]), ('M164', self.b, uids[12:])):
            b._sharing.sync()
            self.run_op(b, 'tag-give', dict(uids=','.join(mine), account='RAF'))
        self.both()
        errors, made = [], []

        def worker(b, sub):
            try:
                for n in range(1, 13, 3):  # four entries of three documents each
                    q = dict(sub=sub, skip=json.dumps([str(d) for d in range(1, 13) if not n <= d < n + 3]))
                    seen = self.run_op(b, 'entry-preview', q)
                    made.append(self.run_op(b, 'entry-generate', dict(q, proof=seen['proof']))['id'])
            except BaseException as exc:
                errors.append(exc)
        threads = [threading.Thread(target=worker, args=x) for x in ((self.a, 'M692'), (self.b, 'M164'))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(sorted(made), sorted(of_feed.code(n) for n in range(1, 9)))
        self.both()
        with closing(pool.db(self.b._data)) as c:
            self.assertEqual(c.execute("SELECT count(*),count(DISTINCT entry) FROM item_account WHERE entry<>''").fetchone()[:], (24, 8))
            self.assertEqual({tuple(r) for r in c.execute('SELECT remarks,count(*) FROM item GROUP BY 1')}, {(accounts.remark(c, 'WAITING'), 24)})

    def test_line_ids_are_short_on_a_pc_that_joined_before_the_first_line(self):
        self.seed([('M692', '2026-11', 'SLP', '11', '', '1')])

        def line(c):
            return c.execute('SELECT line_uid FROM item WHERE id=?', (pool.insert(c, 'M692', '2026-11', 'SLP', '12', '', '', 'AED', '1', '1', 'x', 1, 'open'),)).fetchone()[0]
        self.assertEqual((self.write(self.b, line), self.write(self.a, line)), ('L000000002', 'L000000003'))
        # The rule of the first versions, which a PC could still hold, goes as soon as the pool is opened.
        self.write(self.b, lambda c: c.execute('CREATE TRIGGER item_new_uid AFTER INSERT ON item BEGIN SELECT 1; END') and None)
        with closing(pool.db(self.b._data)) as c:
            self.assertFalse(c.execute("SELECT 1 FROM sqlite_master WHERE name='item_new_uid'").fetchone())

    def test_saved_reports_and_the_difference_with_of(self):
        self.seed([('M692', '2026-11', 'SLP', str(n), '', '10.05') for n in range(1, 301)])
        self.write(self.a, lambda c: c.execute("UPDATE scope SET balance='3015.40' WHERE sub='M692'"))
        first = self.run_op(self.a, 'dated-save', dict(day='2026-11-30', title='November close'))
        self.assertEqual((first['id'], first['lines'], first['aed']), ('R00001', 300, '3015.00'))
        kept = [p for p in (self.root / 'saved-reports').rglob('*') if p.is_file()]
        self.assertTrue(kept)
        self.assertTrue(all(p.stat().st_size < 32 * 2 ** 20 for p in kept))
        self.both()
        # PC B reads the report from the share, closes the difference with OF, and compares.
        got = self.run_op(self.b, 'dated-read', dict(id='R00001', view='lines', doc='300'))
        self.assertEqual([(r[3], r[9]) for r in got['rows']], [('300', '10.05')])
        gap = self.run_op(self.b, 'gap-read', dict(sub='M692'))
        self.assertEqual((gap['gap'], gap['keys']), ('0.40', ['unexplained']))
        self.run_op(self.b, 'gap-post', dict(sub='M692', kinds='unexplained', reason='Month end', proof=gap['proof']))
        self.both()
        self.assertEqual(self.run_op(self.a, 'gap-list', {})['rows'], [])
        self.assertEqual(self.run_op(self.a, 'dated-compare', dict(then='R00001', now='now'))['count'], dict(new=1, cleared=0, changed=0))
        self.run_op(self.b, 'dated-remove', dict(id='R00001', reason='Test'))
        self.both()
        self.assertEqual(self.run_op(self.a, 'dated-list', {})['rows'], [])
        self.assertIn('R00001', self.a.call('dated-read', dict(id='R00001', view='summary'))['error'])


if __name__ == '__main__':
    unittest.main()
