"""Deleting a subnominal: nothing of another one changes, it can be started again with the same files, and no trace takes space on the shared folder."""
import gzip
import io
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest import mock

import closed
import datastore
import engine as e
import erase
import inputs as line_store
import linefiles
import pool
import replica
import sides
import test_shared_app
from testkit import MONTH, App, Home

SUBS = ('M164', 'M205')


def content(home, sub, dataset='pool'):
    """Every row of a database that names this subnominal or one of its lines, for a comparison."""
    out = {}
    with closing(datastore.connect(home, dataset, readonly=True)) as c:
        uids = {r[0] for r in c.execute('SELECT line_uid FROM item WHERE sub=?', (sub,))} if dataset == 'pool' else set()
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '_replica%' ORDER BY 1").fetchall():
            cols = [r[1] for r in c.execute(f'PRAGMA table_info("{t}")')]
            at = cols.index('sub') if 'sub' in cols else None; line = cols.index('line_uid') if 'line_uid' in cols else None
            rows = sorted(repr(tuple(r)) for r in c.execute(f'SELECT * FROM "{t}"') if at is not None and r[at] == sub or line is not None and r[line] in uids)
            if rows and t not in ('erased', 'closed_pack', 'line_file'):
                out[t] = rows
    return out


def packed(home, sub):
    with closing(pool.db(home)) as c, linefiles.Lines(home, pool=c, archives=True) as files:
        return sorted(map(repr, files.view('closed').db.execute('SELECT * EXCLUDE (pack) FROM closed WHERE sub=? ORDER BY id', [sub]).fetchall()))


class Scene:
    """Two subnominals with files of their own and one file for both, a released month, closed and open lines."""

    def send(self, home, role, sub, rows, name=None, mode='include', period=MONTH):
        sep, need = e.SPECS[role]; cols = sorted(need | {k for r in rows for k in r})
        data = '\n'.join([sep.join(cols)] + [sep.join(r.get(k, '') for k in cols) for r in rows]).encode()
        return e.upload(home, role, 'official', period, name or f'{role} {sub} {period}{dict(OF=".tsv", SLP=".txt", CCD=".dlt")[role]}', io.BytesIO(data), len(data), dict(mode=mode, subs=sub if mode == 'include' else ''))

    def sources(self, home, sub):
        n = sub[1:]
        self.send(home, 'OF', sub, [self.of('Spreadsheet', a, sub=sub, feeder=f, ccy='AED', inv=f'INV{n}{f}') for a, f in (('10.00', 'R1'), ('-10.00', 'R2'), ('7.00', 'R3'))])
        self.send(home, 'SLP', sub, [self.slp('0101', '5.00', ticket=f'2858{n}001', sub=sub), self.slp('0102', '-5.00', ticket=f'2858{n}001', sub=sub), self.slp('0103', '3.00', ticket=f'2858{n}003', sub=sub), self.slp('0104', '-3.00', ticket=f'2858{n}004', sub=sub)])


class Erase(App, Scene):
    def setUp(self):
        super().setUp()
        for name in ('LEAST', 'SWEEP'):
            p = mock.patch.object(closed, name, 1); p.start(); self.addCleanup(p.stop)
        self.scope(*SUBS, last='2026-08')
        for s in SUBS:
            self.sources(self.home, s)
        self.table('CCD', MONTH, [self.ccd_line('2858000009', '1.00')]); self.exchange(MONTH)
        self.release(*SUBS)
        for s in SUBS:  # both in one pack of closed lines
            self.item(f'2859{s[1:]}001', '4.00', s, tag='Sale'); self.item(f'2859{s[1:]}001', '-4.00', s, tag='Sale')
        with mock.patch.object(closed, 'LEAST', 10 ** 9), mock.patch.object(closed, 'SWEEP', 10 ** 9):
            for s in SUBS:
                self.op('reco-generate', sub=s, tolerance='0', mode='no-line')
        with closing(pool.db(self.home)) as c, c:
            c.execute('BEGIN IMMEDIATE'); closed.sweep(c, self.home)
        for s in SUBS:
            self.op('reco-generate', sub=s, tolerance='0', mode='no-line', others='1')
            uid = self.item(f'2857{s[1:]}001', '9.00', s, inv='X'); d = self.op('annotation-read', uid=uid)
            self.op('annotation-save', uid=uid, version=d['annotation_version'], comment='seen', remarks='', notes='')

        self.op('compute-start', subs='M164,M205', kinds='others,reissue')

    def release(self, *subs):
        r = self.op('generate', subs=','.join(subs), from_period=MONTH, to_period=MONTH)
        self.assertEqual({x[2] for x in r['summary']}, {'TIED TO OF (draft)'}, r['issues'])
        for s in subs:
            with closing(pool.db(self.home)) as c:
                now = sum((e.Decimal(x[0]) for x in c.execute("SELECT aed FROM item WHERE sub=? AND state IN ('open','pending')", (s,))), e.ZERO)
            pool.release(self.home, r['run'], s, MONTH, str(now + 7))
        return r['run']

    def away(self, what, sub='M164'):
        r = self.op('erase-look', sub=sub, what=what)
        return r, self.op('erase-apply', sub=sub, what=what, proof=r['proof'], reason='Started again', confirm=sub)

    def test_everything_of_one_goes_and_nothing_of_the_other(self):
        before, lines = content(self.home, 'M205'), packed(self.home, 'M205'); self.assertTrue(lines); self.assertIn('annotation_audit', before)
        runs = [*datastore.area(self.home, 'exception-runs').iterdir()]
        r, done = self.away('pools,balances,files,reports,self')
        said = {x[0]: x[1] for x in r['rows']}; self.assertEqual((said['Released months'], said['OF files'], said['SLP files'], said['Untouched copies of uploaded files']), (1, 1, 1, 2)); self.assertEqual(done['left'], 0)
        self.assertEqual(content(self.home, 'M164'), {}); self.assertEqual(content(self.home, 'M205'), before)
        self.assertEqual(packed(self.home, 'M205'), lines); self.assertEqual(packed(self.home, 'M164'), [])
        with closing(e.db(self.home)) as c:
            self.assertEqual({r[0] for r in c.execute('SELECT name FROM files')}, {'OF M205 2026-09.tsv', 'SLP M205 2026-09.txt', 'CCD2026-09.dlt', 'Exchange IT2026-09.xlsx'})
            shas = {r[0] for r in c.execute('SELECT sha FROM files')}
        self.assertEqual({p.name for p in datastore.area(self.home, 'objects').iterdir()}, shas)
        # The run was of both: it is there without this one, and the other month can still be read from it.
        self.assertEqual([*datastore.area(self.home, 'exception-runs').iterdir()], runs); self.trace(self.home, b'164001', b'INV164')
        r = self.op('gap-list'); self.assertEqual([x for x in self.sql('SELECT count(*) FROM pragma_foreign_key_check')], [(0,)])
        self.assertEqual(self.op('erase-history')['rows'][0][1], 'M164')
        nothing = self.op('erase-look', sub='M164', what='pools,balances,files,reports,self'); self.assertEqual((nothing['rows'], nothing['known']), ([], False))

    def trace(self, folder, *words):
        """No file of the folder has one of these words, compressed or not."""
        for p in Path(folder).rglob('*'):
            if p.is_file() and p.suffix != '.parquet' and p.parent.name != 'dashboard':
                raw = p.read_bytes()
                try:
                    raw += gzip.decompress(raw)
                except (OSError, EOFError):
                    pass
                for w in words:
                    self.assertNotIn(w, raw, p)

    def test_start_again_with_the_same_files(self):
        month = lambda: self.sql("SELECT period,branch,doc,ofdoc,inv,ccy,fc,aed,filename,line,tag FROM item WHERE sub='M164' AND filename<>'x' ORDER BY doc,aed,line")
        first = month(); self.assertEqual(len(first), 7)
        self.away('pools'); self.assertEqual(self.sql("SELECT count(*) FROM scope WHERE sub='M164'"), [(0,)])
        self.scope('M164', last='2026-08'); self.release('M164')
        self.assertEqual(month(), first)
        self.away('pools,files'); self.sources(self.home, 'M164'); self.scope('M164', last='2026-08'); self.release('M164')
        self.assertEqual(month(), first)
        ids = [r[0] for r in self.sql("SELECT id FROM item WHERE sub='M164'")]; other = [r[0] for r in self.sql("SELECT id FROM item WHERE sub='M205'")]; self.assertGreater(min(ids), max(other))  # no number comes back

    def test_only_the_offset_pool(self):
        gap = lambda: [r for r in self.op('gap-list')['rows']]
        self.item('2857164007', '2.00', tag='Sale'); self.item('2857164007', '-1.95', tag='Sale')
        self.save("UPDATE scope SET balance=printf('%.2f',(SELECT sum(aed) FROM item WHERE sub='M164' AND state='open')) WHERE sub='M164'")
        self.op('reco-generate', sub='M164', tolerance='0.05', mode='no-line')  # a difference without a line explains the pool
        open_, before, tie = self.sql("SELECT * FROM item WHERE sub='M164' AND state='open'"), content(self.home, 'M205'), gap()
        r, _ = self.away('offsets'); self.assertIn('1 reconciliation with a difference that explains', r['stay'][0])
        self.assertEqual(self.sql("SELECT * FROM item WHERE sub='M164' AND state='open'"), open_); self.assertEqual(content(self.home, 'M205'), before); self.assertEqual(gap(), tie)
        self.assertEqual((packed(self.home, 'M164'), self.sql("SELECT count(*) FROM item WHERE sub='M164' AND state='offset'")), ([], [(2,)]))
        self.op('reco-offsets', sub='M164', page='0', size='25'); self.assertEqual(self.op('reco-generate', sub='M164', tolerance='0', mode='no-line')['auto'], 0)

    def test_only_the_files(self):
        before = content(self.home, 'M164'); r, _ = self.away('files'); self.assertTrue(any('were used for months' in x for x in r['stay']))
        now = content(self.home, 'M164'); self.assertEqual(now, before)
        self.assertEqual({r['role'] for r in self.op('input-review-files')}, {'OF', 'SLP', 'CCD', 'Exchange IT'})  # those of the other

    def test_drafts_values_and_balances(self):
        self.op('generate', subs='M164', from_period=MONTH, to_period=MONTH)
        self.op('balance-paste', text='Subnominal\tMonth\tOF balance (AED)\nM164\t2026-10\t5\nM205\t2026-10\t6', kind='month')
        r, _ = self.away('drafts,values,balances'); self.assertEqual({x[0]: x[1] for x in r['rows']}, {'Generated runs': 1, 'Sets of computed values': 1, 'OF balances': 1})
        self.assertEqual([x[0] for x in self.sql('SELECT sub FROM of_balance')], ['M205']); self.assertEqual(self.sql("SELECT count(*) FROM release WHERE sub='M164'"), [(1,)])

    def test_what_is_asked(self):
        r = self.op('erase-look', sub='M164', what='pools')
        self.refused('Type M164', 'erase-apply', sub='M164', what='pools', proof=r['proof'], reason='x', confirm='M205'); self.refused('Enter a reason', 'erase-apply', sub='M164', what='pools', proof=r['proof'], reason='', confirm='M164')
        self.item('2858999999', '1'); self.refused('changed since the check', 'erase-apply', sub='M164', what='pools', proof=r['proof'], reason='x', confirm='M164'); self.refused('Tick what', 'erase-look', sub='M164', what='')
        self.refused('only go together', 'erase-look', sub='M164', what='self')

    def test_every_table_is_placed(self):
        """A new table has to be put in one of the lists of erase.py, or a subnominal would leave rows behind."""
        lists = {t for some in erase.BY_SUB.values() for t in some} | set(erase.HANG) | set(erase.GENERAL)
        with closing(pool.db(self.home)) as c:
            self.assertEqual({r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%'")} - lists, set())
        with closing(e.db(self.home)) as c:
            self.assertEqual({r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%'")} - erase.OF_FILE.keys() - set(erase.INPUTS_GENERAL), set())
        import years
        self.assertEqual({*years.EMPTY, *years.OF_LINES, *years.OF_ENTRIES, *years.CARRIED, *years.KEPT} - lists, set())


class Switches(App):
    def test_left_out_where_it_is_switched_off(self):
        self.scope('M164', 'M205', 'M310')
        for s in ('M164', 'M205', 'M310'):
            self.item('2858000001', '5', s); self.item('2858000002', '3', s); self.item('2858000002', '-3', s)
        subs = lambda op, **q: [r[0] for r in self.op(op, **q)['rows']]
        off = lambda part, on='0', sub='M205': self.op('sub-parts-save', subs=sub, part=part, on=on)
        off('dash'); self.assertEqual(self.op('dashboard')['subs'], ['M164', 'M310']); self.assertEqual(self.op('reco-ready')['rows'][1]['sub'], 'M205')
        off('reco'); self.assertEqual([x['sub'] for x in self.op('reco-ready')['rows']], ['M164', 'M310']); self.refused('M205 is switched off for Reconciliation', 'reco-check', sub='M205', tolerance='0', mode='exchange')
        self.refused('switched off for Reconciliation', 'manual-search', sub='M205', page='0', size='25')
        off('home'); self.assertNotIn('M205', json.dumps(self.op('overview')['close'])); self.assertIn('M164', json.dumps(self.op('overview')['close']))
        off('reports'); self.assertNotIn('M205', json.dumps(self.op('report-summary'))); self.refused('M205 is switched off for Reports', 'report-summary', sub='M205')
        self.assertIn('M205', json.dumps(self.op('sub-parts')['rows']))
        self.assertEqual(next(r for r in self.op('sub-parts')['rows'] if r['sub'] == 'M205')['off'].keys(), {'dash', 'reco', 'home', 'reports'})
        for part in sides.SWITCHES:
            off(part, '1')
        self.assertEqual(self.op('dashboard')['subs'], ['M164', 'M205', 'M310']); self.assertEqual(self.op('reco-check', sub='M205', tolerance='0', mode='exchange')['done']['documents'], 1)
        self.refused('Choose a subnominal', 'sub-parts-save', subs='M164', part='x', on='0')


class Shared(test_shared_app.TwoPCs, Scene):
    of, slp = Home.of, Home.slp
    locals().update({name: None for name in dir(test_shared_app.TwoPCs) if name.startswith('test_')})  # they have run there

    def test_nothing_is_left_on_the_shared_folder(self):
        old = mock.patch.object(replica, 'SMALL', 1); old.start(); self.addCleanup(old.stop)
        a, b = self.a, self.b
        for s in SUBS:
            sep, need = e.SPECS['OF']
            row = self.of('Spreadsheet', '7.00', sub=s, feeder='R3', ccy='AED', inv=f'INV{s[1:]}Z'); cols = sorted(need | set(row))
            self.upload(a, 'OF', MONTH, '\n'.join(['\t'.join(cols), '\t'.join(row.get(k, '') for k in cols)]).encode(), f'OF {s}.tsv', mode='include', subs=s)

            def lines(s=s):
                with closing(pool.db(a._data)) as c, c:
                    c.execute("INSERT INTO scope(sub,last,active,balance) VALUES(?,'2026-08',1,'0')", (s,))
                    pool.insert_all(c, ((s, '2026-08', 'SLP', f'2858{s[1:]}{n:03d}', '', f'INV{s[1:]}Q', 'AED', '1', '1', 'x', n, 'open', '', '', 'Sale', '', '', '') for n in range(300)))
            a._sharing.run('lines', lines)
        self.run_op(a, 'coord-data-copy', {}); self.run_op(a, 'generate', dict(subs='M164', from_period=MONTH, to_period=MONTH))
        b._sharing.sync()
        third = Path(self.tmp.name) / 'pc-c'; replica.join(self.root, third, a._sharing.ident)  # behind: it still has to apply everything after the full copy
        with closing(datastore.scratch(datastore.path(third, 'pool'), readonly=True)) as c:
            version = replica.state(c)['version']
        r = self.run_op(a, 'erase-look', dict(sub='M164', what='pools,files,self')); done = self.run_op(a, 'erase-apply', dict(sub='M164', what='pools,files,self', proof=r['proof'], reason='x', confirm='M164'))
        self.assertEqual(done['left'], 0); self.assertGreater(done['freed'], 0)
        for p in self.root.rglob('*'):  # change files, full copies, uploaded files, runs
            if p.is_file():
                raw = p.read_bytes()
                try:
                    raw = gzip.decompress(raw)
                except (OSError, EOFError):
                    pass
                self.assertNotIn(b'INV164', raw, p); self.assertNotIn(b'2858164', raw, p)
        self.assertTrue(any(b'INV205' in gzip.decompress(p.read_bytes()) for p in (self.root / 'log' / 'pool').rglob('*.gz')))
        b._sharing.sync(); same = replica.fingerprint
        with closing(datastore.connect(a._data, 'pool', readonly=True)) as x, closing(datastore.connect(b._data, 'pool', readonly=True)) as y:
            self.assertEqual(same(x), same(y)); want = same(x)
        # A PC that was behind applies the change files as they are now, and ends the same.
        c_ = replica.Sharing(self.root, third, a._sharing.ident, account='x', pc='PC-C'); datastore.share_with(None)
        c_.sync(); self.assertGreater(c_.info()['versions']['pool'], version)
        with closing(datastore.scratch(datastore.path(third, 'pool'), readonly=True)) as x:
            x.row_factory = sqlite3.Row; self.assertEqual(replica.fingerprint(x), want)

    def test_the_converted_copies_of_other_pcs_go_later(self):
        home = self.b._data; folder = datastore.lines_folder(home) / 'of_lines'; folder.mkdir(parents=True, exist_ok=True); p = folder / ('a' * 64 + '-v2-s.parquet'); p.write_bytes(b'x')
        self.assertEqual(line_store.tidy(home), 0); import os; os.utime(p, (1, 1)); self.assertEqual(line_store.tidy(home), 1)


if __name__ == '__main__':
    import unittest
    unittest.main()
