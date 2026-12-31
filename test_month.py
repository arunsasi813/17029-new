"""What goes by the month: reconciling first, the closing day of a month, the lines of a range of months, and what is pending as Excel."""
import random
import unittest
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

import closing_day
import dashboard
import engine as e
import month_lines
import offsets
import pool
import prepared
import reco_month
import workspace
from testkit import MONTH, App

D = Decimal


class ReconcileFirst(App):
    def month(self, sub, period, at='2026-10-05 08:00:00'):
        """Add a month to the pool, as a release does for this."""
        with closing(pool.db(self.home)) as c, c:
            c.execute('INSERT INTO release(sub,period,run,net,closing,at) VALUES(?,?,?,?,?,?)', (sub, period, 'r', '0.00', '0.00', at))
            c.execute('UPDATE scope SET last=? WHERE sub=?', (period, sub))

    def due(self, **q):
        return {r['sub']: (r['month'], r['ready']) for r in self.op('reco-due', **q)['rows']}

    def reconcile(self, sub='M164', basis='document', tolerance='0'):
        return offsets.generate(self.home, sub, tolerance, 'exchange', basis)

    def test_a_new_month_asks_for_it(self):
        self.scope('M164', 'M205')
        self.assertEqual(self.due(), {})  # only the opening: nothing was added
        self.item('2858000001', '5', tag='Sale'); self.item('2858000001', '-5', tag='Sale')
        self.month('M164', '2026-09'); self.month('M205', '2026-09')
        self.assertEqual(self.due(), {'M164': ('2026-09', 1)})  # nothing in M205 nets to 0.00
        self.reconcile(basis='original', tolerance='0')
        self.item('2858000002', '7', tag='Refund'); self.item('2858000002', '-7', tag='Refund')
        self.assertEqual(self.due(), {'M164': ('2026-09', 2)})  # another kind of run is not the one by document
        self.reconcile()
        self.assertEqual(self.due(), {})
        self.item('2858000003', '7', tag='Sale'); self.item('2858000003', '-7', tag='Sale')
        self.assertEqual(self.due(), {})  # lines alone, without a month
        self.month('M164', '2026-10')
        self.assertEqual(self.due(), {'M164': ('2026-10', 1)})
        with closing(offsets.connect(self.home)) as c:
            x = reco_month.listing(c, ['M164', 'M205'])
        self.assertEqual([(x[s]['month'], x[s]['done'], x[s]['later']) for s in ('M164', 'M205')], [('2026-10', '2026-09', True), ('2026-09', '', True)])

    def test_later_and_go_on_without(self):
        self.scope('M164')
        self.item('2858000001', '5', tag='Sale'); self.item('2858000001', '-5', tag='Sale'); self.month('M164', '2026-09')
        r = self.op('reco-due')
        self.assertEqual((r['later'], r['rows'][0]['passed'], r['rows'][0]['side']), (False, False, 'debit'))
        self.assertTrue(self.op('reco-due', later='1')['later'])
        self.assertTrue(self.op('reco-due', **{'pass': 'M164 2026-09'})['rows'][0]['passed'])
        self.month('M164', '2026-10')  # another month asks again
        r = self.op('reco-due')
        self.assertEqual((r['later'], r['rows'][0]['passed']), (False, False))

    def test_a_check_is_not_a_run_and_runs_of_before_count(self):
        self.scope('M164')
        self.item('2858000001', '5', tag='Sale'); self.item('2858000001', '-5', tag='Sale'); self.month('M164', '2026-09')
        self.op('reco-check', sub='M164', tolerance='0', mode='exchange', basis='document')
        self.assertEqual(len(self.due()), 1)
        with closing(offsets.connect(self.home)) as c, c:  # a version that did not note the runs
            c.execute("INSERT INTO offset_batch VALUES('b1','M164','1 group(s)','2026-10-04','exchange','0.00','0.00','0.00','','x','ana')")
        self.assertEqual(len(self.due()), 1)
        with closing(offsets.connect(self.home)) as c, c:
            c.execute("INSERT INTO offset_batch VALUES('b2','M164','1 group(s)','2026-10-05','exchange','0.00','0.00','0.00','','x','ana')")
        self.assertEqual(self.due(), {})

    def test_who_is_asked(self):
        self.scope('M164')
        self.item('2858000001', '5', tag='Sale'); self.item('2858000001', '-5', tag='Sale'); self.month('M164', '2026-09')
        real = workspace.permissions
        for change, n in (({}, 1), (dict(off=['reco.document']), 0), (dict(level='viewer'), 0), (dict(subs='M205'), 0)):
            with mock.patch.object(workspace, 'permissions', lambda *a: {**real(*a), **change}):
                self.assertEqual(len(self.op('reco-due')['rows']), n, change)

    def test_the_dashboard_says_it(self):
        self.scope('M164', 'M205')
        self.item('2858000001', '5', tag='Sale'); self.item('2858000001', '-5', tag='Sale'); self.month('M164', '2026-09'); self.month('M205', '2026-08')
        card = lambda: next(x for x in dashboard.read(self.home, {})['cards'] if x['name'] == 'Reconciliation month')
        x = card()
        self.assertEqual((x['month'], x['n'], x['unit'], x['tone'], x['note']), ('2026-09', 0, 'of 1 subnominals reconciled', 'wait', 'Reconcile first: M164'))
        self.reconcile()
        x = card()
        self.assertEqual((x['n'], x['tone'], x['note'][:12]), (1, 'good', 'Last run on '))
        with closing(offsets.connect(self.home)) as c, c:  # a new year: only the breakup that was carried
            c.execute('SAVEPOINT s'); c.execute('DELETE FROM release'); c.execute('DELETE FROM reco_run'); c.execute('DELETE FROM offset_batch')
            self.assertEqual(reco_month.listing(c, ['M164'])['M164'], dict(month='2026-09', added='', done='', at='', by='', later=False))
            c.execute('ROLLBACK TO s')
        rows = {r[0]: r for r in dashboard.items(self.home, x['items'])['rows']}
        self.assertEqual([(rows[s][1], rows[s][3], rows[s][7]) for s in ('M164', 'M205')], [('2026-09', '2026-09', 'Done'), ('2026-08', '', 'Nothing to reconcile')])
        t = dashboard.read(self.home, dict(kind='close'))['table']
        self.assertEqual([dict(zip(t['headers'], r))['Reconciled to'] for r in t['rows']], ['2026-09', ''])

    def test_tickets_of_the_next_month_are_not_prepared(self):
        self.scope('M164')
        for doc, tagged in (('2858000001', 1), ('2858000002', 0), ('2858000003', 1), ('2858000003', 0), ('1762858000004', 1), ('2858000004', 0), ('1762858000005', 1)):
            uid = self.item(doc, '5')
            if tagged:
                with closing(pool.db(self.home)) as c, c:
                    c.execute("UPDATE item SET next_source='CCD',next_period='2026-10' WHERE line_uid=?", (uid,))
        prepared.switch(self.home, True, 'ana')
        prepared.bring(self.home)
        there = sorted(p.name[:-8] for p in prepared.folder(self.home).glob('docs/*/*/*.json.gz'))
        self.assertEqual(there, ['2858000002', '2858000003', '2858000004'])  # another line of it is not tagged
        got = prepared.progress(self.home)
        self.assertEqual((got['open'], got['ready'], got['left']), (3, 3, 2))
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET next_source='SLP' WHERE doc='2858000002'")
        self.assertEqual(prepared.bring(self.home).removed, 1)


class ClosingDay(App):
    def on(self, day):
        return mock.patch.object(closing_day, 'today', lambda: date.fromisoformat(day))

    def ccd(self, name, *docs, period=MONTH):
        cols = sorted({k for d in docs for k in self.ccd_line(d, '1.00', period=period)} | set(e.SPECS['CCD'][1]))
        path = self.home / name
        path.write_text('\n'.join([e.SPECS['CCD'][0].join(cols)] + [e.SPECS['CCD'][0].join({**self.ccd_line(d, '1.00', period=period)}.get(k, '') for k in cols) for d in docs]), encoding='utf-8')
        return path

    def slp_file(self, name, ref):
        cols = sorted(e.SPECS['SLP'][1])
        path = self.home / name
        path.write_text('\n'.join(['|'.join(cols), '|'.join(self.slp(ref, '1.00').get(k, '') for k in cols)]), encoding='utf-8')
        return path

    def kinds(self, role):
        with closing(e.db(self.home)) as c:
            return [(r['kind'], r['coverage'], bool(r['removed'])) for r in c.execute('SELECT f.kind,f.coverage,coalesce(i.removed,0) AS removed FROM files f LEFT JOIN intake i ON i.file=f.id WHERE role=? ORDER BY f.id', (role,))]

    def load(self, role, path, period=MONTH, subs=''):
        import uploads
        return uploads.load(self.home, role, path, period, 'ana', subs=subs)

    def test_the_day(self):
        self.assertEqual([closing_day.final(m).isoformat() for m in ('2026-09', '2026-12')], ['2026-10-05', '2027-01-05'])
        with self.on('2026-10-04'):
            self.assertEqual(closing_day.early(self.home, 'CCD', 'official', '2026-09'), date(2026, 10, 5))
            self.assertIsNone(closing_day.early(self.home, 'CCD', 'official', '2026-08'))
            for role, kind in (('OF', 'official'), ('Exchange IT', 'official'), ('CCD', 'interim'), ('CCD', 'difference')):
                self.assertIsNone(closing_day.early(self.home, role, kind, '2026-09'))
        with self.on('2026-10-05'):
            self.assertIsNone(closing_day.early(self.home, 'CCD', 'official', '2026-09'))

    def test_an_administrator_sets_it(self):
        r = self.op('closing-day-save', value='8', reason='The closing takes longer')
        self.assertEqual((r['day'], r['months']), (8, {}))
        r = self.op('closing-day-save', month='2026-12', value='2027-01-12', reason='Year end')
        self.assertEqual(r['months'], {'2026-12': '2027-01-12'})
        with closing(offsets.connect(self.home)) as c:
            asked = closing_day.settings(c)
        self.assertEqual([closing_day.final(m, *asked).isoformat() for m in ('2026-11', '2026-12')], ['2026-12-08', '2027-01-12'])
        self.assertEqual(self.op('closing-day-save', month='2026-12', value='', reason='As usual')['months'], {})
        self.assertEqual(len(self.op('closing-day')['history']), 3)
        for why, q in (('1 to 28', dict(value='29', reason='x')), ('1 to 28', dict(value='', reason='x')), ('reason', dict(value='4', reason='')), ('four months', dict(month='2026-12', value='2028-01-01', reason='x')), ('Enter the date', dict(month='2026-12', value='soon', reason='x'))):
            self.refused(why, 'closing-day-save', **q)
        self.assertIn('closing-day-save', workspace.ADMIN)

    def test_a_file_that_comes_early_is_interim(self):
        self.scope('M164')
        with self.on('2026-09-28'):
            said = self.load('CCD', self.ccd('a.dlt', '2858000001'))
            self.assertIn('Sep 2026 is final from 5 Oct 2026', said)
            self.assertIn('interim only', said)
            said = self.load('CCD', self.ccd('b.dlt', '2858000001', '2858000002'))  # the next day another one
            self.assertIn('takes the place of interim file', said)
            self.assertIn('interim only', self.load('SLP', self.slp_file('s.txt', '1'), subs='M164'))
        self.assertEqual(self.kinds('CCD'), [('interim', MONTH, True), ('interim', MONTH, False)])
        self.assertEqual(self.kinds('SLP'), [('interim', MONTH, False)])
        with self.on('2026-10-05'):
            for role, path, subs in (('CCD', self.ccd('c.dlt', '2858000001', '2858000002', '2858000003'), ''), ('SLP', self.slp_file('t.txt', '2'), 'M164')):
                self.assertNotIn('interim', self.load(role, path, subs=subs))
                self.assertEqual(self.kinds(role)[-1], ('official', MONTH, False))
        with self.on('2026-10-02'):  # the month has its official file already, from before the date was moved: what comes is about that one
            with self.assertRaisesRegex(ValueError, 'CCD difference'):
                self.load('CCD', self.ccd('d.dlt', '2858000009'))

    def test_the_same_file_again_after_the_day(self):
        self.scope('M164')
        ccd, slp = self.ccd('a.dlt', '2858000001'), self.slp_file('s.txt', '1')
        with self.on('2026-10-04'):
            self.load('CCD', ccd); self.load('SLP', slp, subs='M164')
        with self.on('2026-10-05'):
            for role, path, subs in (('CCD', ccd, ''), ('SLP', slp, 'M164')):
                said = self.load(role, path, subs=subs)
                self.assertNotIn('interim', said)
                self.assertEqual(self.kinds(role)[-1], ('official', MONTH, False), said)

    def test_an_interim_file_a_generation_has_used_stays(self):
        with self.on('2026-09-28'):
            self.load('CCD', self.ccd('a.dlt', '2858000001'))
            with closing(e.db(self.home)) as c, c:
                c.execute("INSERT INTO source_use(run,file,sub,period) SELECT 'r',id,'M164',coverage FROM files") if 'sub' in {r[1] for r in c.execute('PRAGMA table_info(source_use)')} else c.execute('INSERT INTO source_use(run,file) SELECT ?,id FROM files', ('r',))
            self.assertIn('interim only', self.load('CCD', self.ccd('b.dlt', '2858000001', '2858000002')))
        self.assertEqual(self.kinds('CCD'), [('interim', MONTH, False), ('difference', MONTH, False)])

    def test_by_hand(self):
        path = self.ccd('a.dlt', '2858000001')
        self.bridge._files['CCD'] = [path]
        with self.on('2026-09-28'):
            r = self.op('upload', role='CCD', kind='official', period=MONTH, scope_mode='all')
        self.assertIn('interim only', r[0]['said'])
        self.assertEqual(self.kinds('CCD'), [('interim', MONTH, False)])


class Lines(App):
    def fill(self):
        self.scope('M164', 'M205', 'M692')
        rnd, want = random.Random(3), []
        with closing(pool.db(self.home)) as c, c:
            c.execute("INSERT INTO opening_history(sub,action,period,balance,reason,actor,at) VALUES('M692','register','2026-05','0','x','ana','2026-06-02 09:00:00')")
            for sub in ('M164', 'M205'):
                for p in range(6, 10):
                    c.execute('INSERT INTO release(sub,period,run,net,closing,at) VALUES(?,?,?,?,?,?)', (sub, f'2026-{p:02d}', 'r', '0', '0', f'2026-{p + 1 + (sub == "M205"):02d}-07 08:00:00'))
            for n in range(300):
                sub, state = rnd.choice(('M164', 'M205', 'M692')), rnd.choice(('open', 'open', 'pending', 'offset', 'offset', 'superseded', 'deleted'))
                period, aed = f'2026-{rnd.randrange(6, 10) if sub != "M692" else rnd.randrange(1, 6):02d}', f'{rnd.randrange(-9999, 9999) / 100:.2f}'
                pool.insert(c, sub, period, 'SLP', f'{2858000000 + n}', '', '', 'AED', aed, aed, 'x', n, state, tag='Sale')
                added = '2026-06' if sub == 'M692' else f'2026-{int(period[5:]) + 1 + (sub == "M205"):02d}'
                if state not in ('superseded', 'deleted'):
                    want.append((f'{2858000000 + n}', sub, period, added, 'offset' if state == 'offset' else 'open', D(aed)))
        return want

    def test_every_range(self):
        want = self.fill()
        for first, last, subs, state, basis in (('2026-07', '2026-08', '', 'all', 'period'), ('2026-08', '2026-07', 'M164', 'open', 'period'), ('2026-01', '2026-12', 'M205,M692', 'offset', 'period'), ('2026-08', '2026-09', '', 'all', 'added'), ('2026-06', '2026-06', '', 'all', 'added'),
                                                ('2026-09', '2026-11', 'M205', 'offset', 'added'), ('2025-01', '2025-02', '', 'all', 'added')):
            with self.subTest(first=first, basis=basis, state=state, subs=subs):
                low, high = sorted((first, last))
                some = [x for x in want if low <= x[2 if basis == 'period' else 3] <= high and (not subs or x[1] in subs.split(',')) and state in ('all', x[4])]
                r = month_lines.listing(self.home, dict(first=first, last=last, subs=subs, state=state, basis=basis, size='100'))
                self.assertEqual(r['total'], len(some))
                at = r['headers'].index('Document')
                self.assertEqual([x[at] for x in r['rows']], [x[0] for x in some][:100])
                sums = defaultdict(lambda: [0, D(0), 0, D(0)])
                for _, sub, _, _, how, aed in some:
                    i = 0 if how == 'open' else 2
                    sums[sub][i] += 1; sums[sub][i + 1] += aed
                self.assertEqual({x[0]: [x[1], D(x[2]), x[3], D(x[4])] for x in r['sums']['rows']}, dict(sums))

    def test_through_the_app(self):
        want = self.fill()
        dest = Path(self.home.parent) / f'{self.home.name}-lines.xlsx'
        self.addCleanup(dest.unlink, missing_ok=True)
        self.picks(dest)
        self.op('month-lines-export', first='2026-06', last='2026-09', subs='M164,M205')
        some = [x for x in want if x[1] != 'M692']
        w = load_workbook(dest)
        self.assertEqual(w.sheetnames, ['Report', 'By subnominal', 'By month', 'Lines'])
        self.assertEqual((w['Lines'].max_row - 1, sum(r[5] for r in w['By subnominal'].iter_rows(min_row=2, values_only=True))), (len(some), len(some)))
        self.assertEqual(round(sum(D(str(r[7])) for r in w['By month'].iter_rows(min_row=2, values_only=True)), 2), sum(x[5] for x in some))
        w.close()
        for why, q in (('accounting month', dict(first='', last='')), ('at most', dict(first='2000-01', last='2026-01')), ('listed kinds', dict(first='2026-01', state='x')), ('subnominal', dict(first='2026-01', subs='x'))):
            self.refused(why, 'month-lines', **q)

    def test_what_is_pending(self):
        self.scope('M164', 'M205')
        for n, (sub, gl) in enumerate((('M164', '09/18/2026'), ('M164', '2026-08-31'), ('M205', ''))):
            uid = self.item('', '100', sub=sub, state='pending', branch='Receivables', inv=f'39509{n}/26-27')
            with closing(pool.db(self.home)) as c, c:
                c.execute('UPDATE item SET gl_date=? WHERE line_uid=?', (gl, uid))
        self.item('', '5', state='pending', branch='SLP', inv='M1')
        r = self.op('ar-pending', size='25')
        self.assertEqual([x[-1] for x in r['rows']], ['09/18/26', '08/31/26', '09/30/26'])
        self.assertEqual(self.op('ar-read', uid=r['uids'][0])['gl_date'], '09/18/26')
        dest = Path(self.home.parent) / f'{self.home.name}-ar.xlsx'
        self.addCleanup(dest.unlink, missing_ok=True)
        self.picks(dest)
        for q, n in ((dict(), 3), (dict(sub='M164'), 2), (dict(doc='395091/26-27'), 1), (dict(kind='manual'), 1), (dict(period='2026-01'), 0)):
            self.op('ar-export', **q)
            w = load_workbook(dest)
            rows = [x for x in w['Pending' if q.get('kind') else 'Fully pending'].iter_rows(min_row=2, values_only=True) if x[0]]
            self.assertEqual(len(rows), n, q)
            if not q:
                self.assertEqual([x[4].strftime('%m/%d/%y') for x in rows], ['09/18/26', '08/31/26', '09/30/26'])
            w.close()


if __name__ == '__main__':
    unittest.main()
