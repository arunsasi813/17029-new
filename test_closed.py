"""Closed offset lines in files: put back they are what they were, every screen shows the same, and other PCs get them."""
import json
import random
import shutil
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

import amounts
import closed
import compact
import datastore
import engine as e
import linefiles
import offsets
import operations
import pool
import reopen
import split
import tickets
from testkit import App, Home

TABLES = {'item': 'id', 'offset_group': 'id', 'offset_batch_member': 'code,child', 'offset_group_number': 'code,n', 'offset_batch': 'id', 'group_reversal': 'child'}


def dump(c):
    """Every line and group the database on c holds."""
    return {t: [tuple(r) for r in c.execute(f'SELECT * FROM main.{t} ORDER BY {order}')] for t, order in TABLES.items()}


def fill(home, seed=5, documents=160):
    """A pool of two subnominals and three months: reconciled by document, by original ticket and by hand, a case reopened,
    a split line, a line with an account, differences posted and not posted. Nothing is in files yet."""
    r = random.Random(seed)
    name = lambda n: f'{2858212300 + n:010d}'
    with closing(offsets.connect(home)) as c, c:
        c.executemany("INSERT INTO scope(sub,last,active,balance) VALUES(?,'2026-10',1,'0')", [('M164',), ('M692',)])
        for n in range(documents):
            sub, doc = r.choice(('M164', 'M164', 'M692')), r.choice((name(n), name(n), '176' + name(n), '176-' + name(n), f'AR/{n}'))
            value, off = r.choice((100, 25.5, 3.33, 1000)), r.choice((0, 0, 0, .01, -.01))
            branch, tag = r.choice(('SLP', 'CCD')), r.choice(('Sale', 'Refund'))
            for v in (value, -value + off) if r.random() < .85 else (value,):
                pool.insert(c, sub, r.choice(('2026-08', '2026-09', '2026-10')), branch, doc, r.choice(('', '900')), r.choice(('', '3950992627R')), r.choice(('AED', 'USD')),
                            round(v / 3.67, 2), v, r.choice(('a.txt', 'é b.dlt')), n + 2, 'open', tag=tag, gl_date=r.choice(('', '09/18/2026', '2026-10-01')))
                if r.random() < .3:  # a line of another kind that joins the others of its document
                    branch, tag = 'Spreadsheet', ''
        for n in (3, 9):  # the original on one side, the reissued ticket on the other
            for doc, v in ((name(100 + n), 40), (name(200 + n), -40)):
                pool.insert(c, 'M164', '2026-10', 'SLP', doc, '', '', 'AED', v, v, 'a.txt', n, 'open', tag='Sale')
    links = home / 'links.csv'
    links.write_text('ORIGINAL TICKET,Document\n' + ''.join(f'176{name(100 + n)},176{name(200 + n)}\n' for n in (3, 9)))
    tickets.upload(home, links, '2026-10')
    with closing(offsets.connect(home)) as c:
        uid = lambda doc, v: c.execute('SELECT line_uid FROM item WHERE doc=? AND aed=?', (doc, v)).fetchone()[0]
        with c:
            pool.insert(c, 'M164', '2026-10', 'SLP', 'PART', '', '', 'AED', 90, 90, 'a.txt', 1, 'open', tag='Sale')
            pool.insert(c, 'M164', '2026-10', 'SLP', 'PART', '', '', 'AED', -60, -60, 'a.txt', 2, 'open', tag='Sale')
            for v in (70, -70):
                pool.insert(c, 'M164', '2026-10', 'SLP', 'CODED', '', '', 'AED', v, v, 'a.txt', 3, 'open', tag='Sale')
            for v in (55, -54.99):
                pool.insert(c, 'M692', '2026-10', 'SLP', 'BY HAND', '', '', 'AED', v, v, 'a.txt', 3, 'open', tag='Others')
        whole, coded = uid('PART', '90.00'), uid('CODED', '70.00')
        by_hand = [x[0] for x in c.execute("SELECT line_uid FROM item WHERE doc='BY HAND' ORDER BY id")]
    split.split(home, whole, [dict(aed='60'), dict(aed='30', doc='OTHER')], 'Two tickets', 'me')
    with closing(offsets.connect(home)) as c, c:
        c.execute("INSERT INTO item_account(line_uid,account,actor) VALUES(?,'AR','me')", (coded,))
        c.execute("UPDATE item SET next_source='CCD',remarks='Agreed',comment='note é',notes='=1+1' WHERE doc LIKE '%5%'")
    codes = [offsets.generate(home, sub, tol, mode, basis)['code'] for sub, tol, mode, basis in
             (('M164', '0', 'exchange', 'document'), ('M164', '0.01', 'exchange', 'original'), ('M692', '0.01', 'no-line', 'document'))]
    seen = operations.check(home, 'M692', by_hand)
    operations.check(home, 'M692', by_hand, token=seen['proof'], reason='Reviewed')
    key = f'{codes[0]}/G002'
    reopen.reopen(home, key, 'me', None, reopen.reopen(home, key, 'me')['proof'], 'Wrong match')
    return codes


class Files(Home):
    """Two copies of one pool: self.home as before, self.packed with the closed lines in files."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.made = Path(tmp.name) / 'made'
        cls.made.mkdir()
        with mock.patch.object(closed, 'LEAST', 10**9), mock.patch.object(closed, 'SWEEP', 10**9):
            cls.codes = fill(cls.made)

    def setUp(self):
        super().setUp()
        for name in ('LEAST', 'SWEEP'):
            p = mock.patch.object(closed, name, 10**9)
            p.start()
            self.addCleanup(p.stop)
        base = self.home
        self.home, self.packed = base / 'plain', base / 'packed'
        for to in (self.home, self.packed):
            shutil.copytree(self.made, to)

    def pack(self, home=None, least=1):
        with closing(offsets.connect(home or self.packed)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            return closed.sweep(c, home or self.packed, least)

    def held(self, home):
        with closing(offsets.connect(home)) as c:
            return dump(c)

    def seen(self, home):
        """All of it, wherever it is."""
        with closing(offsets.connect(home)) as c, closed.Closed(home, c) as files:
            files.find()
            return {t: [tuple(r) for r in c.execute(f"SELECT {','.join(x[1] for x in c.execute(f'PRAGMA main.table_info({t})'))} FROM {t} ORDER BY {order}")] for t, order in TABLES.items()}


class Packing(Files):
    def test_put_back_a_line_is_what_it_was(self):
        before = self.held(self.home)
        count = self.pack()
        after = self.held(self.packed)
        self.assertGreater(count, 60)
        self.assertEqual(len(before['item']) - len(after['item']), count)
        self.assertEqual(self.seen(self.packed), before)
        with closing(offsets.connect(self.packed)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            groups = c.execute('SELECT sum(cases) FROM closed_code').fetchone()[0]
            codes = [r[0] for r in c.execute('SELECT code FROM closed_code')]
            self.assertEqual(closed.back(c, self.packed, *((code, None) for code in codes)), groups)
            self.assertEqual([c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('closed_sum', 'closed_code', 'closed_out')], [0, 0, groups])
            self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(), [])
        self.assertEqual(self.held(self.packed), before)
        self.assertEqual(self.seen(self.packed), before)
        self.assertEqual(self.pack(), 0)  # what was taken out of the files once stays in the database

    def test_the_totals_are_those_of_the_lines(self):
        self.pack()
        with closing(offsets.connect(self.packed)) as c, closed.Closed(self.packed, c) as files:
            files.find()
            for table, key in (('closed_sum', 'sub,period'), ('closed_code', 'g_code')):
                self.assertEqual([tuple(r) for r in c.execute(f"SELECT {'code' if key == 'g_code' else key},lines,cases,cents FROM {table} ORDER BY {'code' if key == 'g_code' else key}")],
                                 [tuple(r) for r in c.execute(f"SELECT {key},count(*),count(DISTINCT reco_group),sum({e.cents('aed')}) FROM temp.closed GROUP BY {key} ORDER BY {key}")])
            total = lambda source: tuple(c.execute(f"SELECT count(*),sum({e.cents('aed')}) FROM {source}").fetchone())
            packed, left = total('temp.closed'), tuple(c.execute(f"SELECT count(*),sum({e.cents('aed')}) FROM main.item").fetchone())
        with closing(offsets.connect(self.home)) as c:
            self.assertEqual((packed[0] + left[0], packed[1] + left[1]), tuple(c.execute(f"SELECT count(*),sum({e.cents('aed')}) FROM item").fetchone()))

    def test_lines_something_refers_to_stay_in_the_database(self):
        self.pack()
        with closing(offsets.connect(self.packed)) as c:
            stay = [tuple(r) for r in c.execute("SELECT doc,aed FROM item WHERE state='offset' AND branch<>'Exchange Impact' ORDER BY doc,id")]
            self.assertEqual([r for r in stay if r[0] in ('PART', 'CODED', 'BY HAND')], [('CODED', '70.00'), ('CODED', '-70.00'), ('PART', '-60.00'), ('PART', '60.00')])
            self.assertTrue(c.execute("SELECT 1 FROM item WHERE branch='Exchange Impact'").fetchone())
            self.assertEqual(closed.waiting(c), 0)  # they do not start the packing again
        self.assertEqual(self.pack(), 0)

    def test_a_large_reconciliation_goes_straight_to_files(self):
        """The same as when it is packed later, and the next reconciliation goes on with the numbers."""
        with closing(offsets.connect(self.home)) as c, c:
            for i in range(40):
                for v in (10 + i, -10 - i + (.01 if i % 7 == 0 else 0)):
                    pool.insert(c, 'M164', '2026-10', 'SLP', f'{i:010d}', '', '', 'AED', v, v, 'a.txt', i, 'open', tag='Sale')
        shutil.rmtree(self.packed)
        shutil.copytree(self.home, self.packed)
        lines, codes = [], []
        for home, least in ((self.home, 10**9), (self.packed, 1)):
            with mock.patch.object(closed, 'LEAST', least):
                codes.append(offsets.generate(home, 'M164', '0.01', 'exchange')['code'])
            with closing(offsets.connect(home)) as c:
                lines.append(c.execute("SELECT count(*) FROM main.item WHERE state='offset' AND doc GLOB '000000*'").fetchone()[0])
        self.assertEqual(lines, [80, 0])
        self.assertEqual(codes[0], codes[1])
        plain, packed = self.seen(self.home), self.seen(self.packed)
        steady = lambda rows: [r for r in rows if len(str(r)) and True]
        # Group IDs, times and the tokens of changed lines are new in every run; everything else is the same.
        with closing(offsets.connect(self.home)) as c:
            at = {x[1]: i for i, x in enumerate(c.execute('PRAGMA table_info(item)'))}
        strip = lambda rows: [tuple(v for k, v in zip(at, r) if k != 'row_token') for r in steady(rows)]
        self.assertEqual(strip(packed['item']), strip(plain['item']))
        self.assertEqual(packed['offset_group_number'], plain['offset_group_number'])
        key = f'{codes[1]}/G005'
        for home in (self.home, self.packed):
            reopen.reopen(home, key, 'me', None, reopen.reopen(home, key, 'me')['proof'], 'Wrong match')
        self.assertEqual(strip(self.seen(self.packed)['item']), strip(self.seen(self.home)['item']))

    def test_a_failure_leaves_the_lines_where_they_were(self):
        before = self.held(self.packed)
        with mock.patch.object(closed, '_moved', side_effect=RuntimeError('stopped')):
            with self.assertRaisesRegex(RuntimeError, 'stopped'):
                self.pack()
        self.assertEqual(self.held(self.packed), before)
        left = linefiles.present(self.packed)
        self.assertTrue([x for x in left if x[0] == 'closed'])  # written, but nothing names it: removed later
        import time
        linefiles.tidy(self.packed, time.time() + 10 * 86400)
        self.assertFalse([x for x in linefiles.present(self.packed) if x[0] == 'closed'])
        self.assertGreater(self.pack(), 0)
        self.assertEqual(self.seen(self.packed), before)

    def test_a_column_of_a_later_version_is_not_lost(self):
        with closing(offsets.connect(self.packed)) as c, c:
            c.execute("ALTER TABLE item ADD COLUMN later TEXT")
        with self.assertRaisesRegex(RuntimeError, 'cannot pack: later'):
            self.pack()

    def test_existing_data_is_converted_once(self):
        amounts.migrate(self.packed)
        self.assertFalse(compact.needed(self.packed))  # few lines: they stay
        before = self.held(self.packed)
        with mock.patch.object(closed, 'SWEEP', 50):
            self.assertTrue(compact.needed(self.packed))
            self.assertIn('Storage was reduced once', compact.migrate(self.packed))
            self.assertFalse(compact.needed(self.packed))
        self.assertEqual(self.seen(self.packed), before)
        self.assertEqual(len(before['item']) - len(self.held(self.packed)['item']), self.pack(self.home))
        with closing(datastore.connect(self.packed, 'pool', readonly=True)) as c, closing(datastore.connect(self.home, 'pool', readonly=True)) as was:
            index = lambda x: sorted(r[0] for r in x.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"))
            self.assertEqual(set(index(was)) - set(index(c)), set())  # made again
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        self.assertTrue(list((self.packed / 'backups').glob('before-compact-*/exception_pool.sqlite.gz')))

    def test_the_conversion_goes_on_after_an_interruption(self):
        amounts.migrate(self.packed)
        before = self.held(self.packed)
        with mock.patch.object(closed, 'SWEEP', 50):
            with mock.patch.object(closed, 'sweep', side_effect=RuntimeError('stopped')):
                with self.assertRaisesRegex(RuntimeError, 'stopped'):
                    compact.migrate(self.packed)
            self.assertEqual(self.held(self.packed), before)
            self.assertTrue(compact.needed(self.packed))
            compact.migrate(self.packed)
        self.assertEqual(self.seen(self.packed), before)

    def test_space_is_given_back_when_much_is_free(self):
        with closing(offsets.connect(self.packed)) as c, c:
            c.executemany("INSERT INTO annotation_audit(line_uid,actor,source,before_json) VALUES('x','me','x',?)", [('x' * 900,) for i in range(3000)])
        with closing(offsets.connect(self.packed)) as c, c:
            c.execute("DELETE FROM annotation_audit WHERE line_uid='x'")
        self.pack()
        self.assertEqual(compact.shrink(self.packed), 0)  # too little to be worth it
        with closing(datastore.connect(self.packed, 'pool')) as c:
            c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()
        file = datastore.path(self.packed, 'pool')
        size = file.stat().st_size
        self.assertGreater(compact.shrink(self.packed, least=1), 0)
        self.assertLess(file.stat().st_size, size)
        self.assertEqual(self.seen(self.packed), self.held(self.home))


class Screens(Files):
    """Each screen, search, report and export gives the same answer when the closed lines are in files."""

    def ask(self, home, asked):
        app = App()
        app.home = home
        import desktop
        app.bridge = desktop.Bridge(home)
        try:
            out = []
            for op, q in asked:
                dest = home / 'out.xlsx'
                app.bridge._dialog = lambda *a, **k: dest
                r = app.answer(op, q)
                r.pop('seconds', None)
                if dest.exists():
                    book = load_workbook(dest)
                    r = {ws.title: [[str(v) for v in row] for row in ws.iter_rows(values_only=True) if row[1:2] != ('Saved',)] for ws in book}  # without the time it was saved
                    book.close()
                    dest.unlink()
                out.append(r)
            return out
        finally:
            app.bridge._close()

    def test_every_screen_shows_the_same(self):
        pack = self.pack()
        self.assertGreater(pack, 60)
        with closing(offsets.connect(self.home)) as c:
            one = lambda sql: [r[0] for r in c.execute(sql)]
            closed_docs = one("SELECT DISTINCT doc FROM item WHERE state='offset' AND doc<>'' ORDER BY id")
            open_docs = one("SELECT DISTINCT doc FROM item WHERE state='open' AND doc<>'' ORDER BY id")
            uids = one("SELECT line_uid FROM item WHERE state='offset' ORDER BY id")
            keys = one('SELECT id FROM offset_batch ORDER BY id') + one("SELECT code||'/G'||printf('%03d',n) FROM offset_group_number ORDER BY code,n")
        docs = closed_docs[:7] + ['176' + closed_docs[0][-10:], '3950992627R', '395099/26-27', '900', closed_docs[1][-10:-2] + '%', '%' + closed_docs[2][-5:], closed_docs[3][:-1] + '*', 'nothing', '']
        asked = [('overview', {}), ('report-summary', {}), ('report-summary', dict(sub='M692')), ('gap-list', {}), ('gap-read', dict(sub='M164')), ('reco-proposals', {}), ('pool-list', {})]
        asked += [('reco-offsets', dict(doc=d, sub=s)) for d in docs for s in ('', 'M164')] + [('reco-offsets', dict(page=1, size=2))]
        asked += [('reco-offsets', dict(period=p, sub=s, doc=d)) for p in ('2026-08', '2026-10', '2027-01') for s in ('', 'M692') for d in ('', closed_docs[0], '%2')]
        some = keys[:4] + keys[4::6]
        asked += [('reconciled-detail', dict(key=k)) for k in some] + [('reopen-check', dict(keys=k)) for k in some]
        asked += [('period-transactions', dict(period=p, sub=s, page=n)) for p in ('2026-08', '2026-09', '2026-10') for s in ('', 'M692') for n in (0, 1)]
        asked += [('360-search', dict(doc=d)) for d in [x for x in docs if '%' not in x] + uids[:3] + open_docs[:3] + keys[-2:]]
        asked += [('ticket-search', dict(doc=closed_docs[0])), ('open-check', dict(kind='inter')), ('open-check', dict(kind='conjunction')), ('entry-list', {})]
        cond = lambda field, how: dict(field=field, how=how, input='Value')
        for table, rules, columns in (('offset', [[cond('doc', 'same')]], ['doc', 'aed', 'reco_group', 'period']), ('offset', [[cond('doc', 'ticket')], [cond('inv', 'same')]], ['line_uid', 'aed']),
                                      ('all_items', [[cond('doc', 'contains')]], ['doc', 'state', 'aed']), ('offset_groups', [[cond('doc', 'same')]], ['doc', 'residual', 'actor'])):
            asked += [('lookup-paste', dict(text='\n'.join(['Value'] + docs + closed_docs[7:20]), header='1', sep='none')),
                      ('lookup-run', dict(definition=json.dumps(dict(table=table, rules=rules, columns=columns, keep=['Value'], mode='all', missing=True))))]
        asked += [('export-offsets', q) for q in ({}, dict(sub='M164'), dict(period='2026-09'), dict(doc=closed_docs[0]), dict(period='2026-08', doc='%1', sub='M164'))] + [('export-pool', {}), ('report-export', dict(kind='report')), ('reconciled-export', dict(key=keys[0])),
                                                                                                             ('period-export', dict(period='2026-09'))]
        plain, packed = self.ask(self.home, asked), self.ask(self.packed, asked)
        good = 0
        for q, a, b in zip(asked, plain, packed):
            with self.subTest(q):
                a, b = (json.loads(json.dumps(x, default=str)) for x in (a, b))
                for x in (a, b):  # how long it took
                    if isinstance(x.get('value'), dict) and isinstance(x['value'].get('summary'), dict):
                        x['value']['summary'].pop('seconds', None)
                self.assertEqual(b, a)
                good += a.get('ok', True)
        self.assertGreater(good, len(asked) * .9, [(q, a) for q, a in zip(asked, plain) if not a.get('ok', True)][:6])


    def test_the_offset_pool_of_a_month(self):
        """A reconciliation belongs to a month when one of its groups has a line of it, also a group reopened since. The export has
        those groups whole."""
        self.pack()
        with closing(offsets.connect(self.home)) as c:
            lines = c.execute("SELECT m.code,i.reco_group,i.period,i.sub,i.line_uid FROM item i JOIN offset_batch_member m ON m.child=i.reco_group WHERE i.state='offset'").fetchall()
            back = [(c.execute('SELECT code FROM offset_batch_member WHERE child=?', (r[0],)).fetchone()[0], r[0], json.loads(r[1])['period'], json.loads(r[1])['sub'], None) for r in c.execute('SELECT child,payload FROM group_reversal_item')]
        lines = [tuple(r) for r in lines]
        self.assertTrue(back)
        part = spanning = 0
        for period in ('2026-08', '2026-09', '2026-10', '2025-01'):
            for sub in ('', 'M692'):
                codes = {x[0] for x in lines + back if x[2] == period and sub in ('', x[3])}
                groups, gone = ({x[1] for x in some if x[2] == period and sub in ('', x[3])} for some in (lines, back))
                uids = {x[4] for x in lines if x[1] in groups}
                spanning += len({x[2] for x in lines if x[1] in groups}) > 1
                for home in (self.home, self.packed):
                    q = dict(period=period, sub=sub)
                    found, book = self.ask(home, [('reco-offsets', q), ('export-offsets', q)])
                    self.assertEqual({r[0] for r in found['value']['rows']}, codes, (home.name, q))
                    self.assertEqual({r[15] for r in book['Offset Items'][1:]} | {r[16] for r in book['Offset Items'][1:]}, {x[0] for x in lines if x[4] in uids} | uids, (home.name, q))
                    self.assertEqual((len(book['Offset Items']) - 1, len(book['Offset Groups']) - 1, {r[0] for r in book['Reconciliation Batches'][1:]}), (len(uids), len(groups | gone), codes), (home.name, q))
                    self.assertEqual(len(book.get('Group Reversals', [''])) - 1, len(gone), (home.name, q))
                part += 0 < len(uids) < len(lines)
        self.assertGreater(part, 3)
        self.assertGreater(spanning, 2)
        self.assertIn('accounting month', self.ask(self.home, [('reco-offsets', dict(period='2026-13'))])[0]['error'])


if __name__ == '__main__':
    unittest.main()
