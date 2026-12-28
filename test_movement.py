"""The balance movement in OF, the last released month, and what Opening & Subnominals says of each subnominal."""
import random
import unittest
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

import balances
import dashboard
import movement
import offsets
import pool
from testkit import App

D = Decimal
after = pool.next_month


class Movement(App):
    def setUp(self):
        super().setUp()
        rnd, self.want = random.Random(11), {}
        self.scope('M164', 'M205', 'M310', 'M692', 'M900')
        plan = {'M164': ('2026-03', 6), 'M205': ('2026-03', 5), 'M310': ('2026-06', 3), 'M692': ('2026-09', 0), 'M900': ('2026-03', 6)}
        with closing(pool.db(self.home)) as c, c:
            for sub, (start, n) in plan.items():
                now, month = D(rnd.randrange(-999999, 999999)) / 100, start
                x = self.want[sub] = dict(start=start, opening=now, months=[])
                c.execute("INSERT INTO opening_history(sub,action,period,balance,reason,actor,at) VALUES(?,'register',?,?,'First','ana','2026-04-02 09:00:00')", (sub, start, str(now)))
                for _ in range(n):
                    moved, month = D(rnd.randrange(-99999, 99999)) / 100, after(month)
                    x['months'].append((month, now, moved, now + moved))
                    now += moved
                    c.execute('INSERT INTO release(sub,period,run,net,closing,at) VALUES(?,?,?,?,?,?)', (sub, month, 'r', str(moved), str(now), f'{after(month)}-07 08:00:00'))
                c.execute('UPDATE scope SET last=?,balance=? WHERE sub=?', (month, str(now), sub))
            c.execute("INSERT INTO variance_release(sub,period,run,mode,residual,reason,actor) VALUES('M164','2026-05','r','exchange','0.37','x','ana')")
            c.execute("INSERT INTO sub_credit(sub,debit,nominal,actor) VALUES('M900','M164','17029','ana')") if 'nominal' in {r[1] for r in c.execute('PRAGMA table_info(sub_credit)')} else None

    def load(self, sub, month, aed):
        balances.typed(self.home, [dict(sub=sub, period=month, aed=str(aed))], 'ana')

    def test_the_months(self):
        self.load('M164', '2026-10', '100.00')
        x = self.want['M164']
        x['months'].append(('2026-10', x['months'][-1][3], D('100.00') - x['months'][-1][3], D('100.00')))
        self.load('M205', '2026-10', '5.00')  # September is missing: the movement of October alone is not known
        with closing(offsets.connect(self.home)) as c:
            got = movement.series(c, list(self.want))
        for sub, w in self.want.items():
            g = got[sub]
            self.assertEqual((g['start'], g['balance']), (w['start'], int(w['opening'] * 100)), sub)
            self.assertEqual([(r['month'], r['opening'], r['moved'], r['closing']) for r in g['rows']], [(m, *(int(v * 100) for v in some)) for m, *some in w['months']])
        self.assertEqual([r['state'] for r in got['M164']['rows']], ['released'] * 6 + ['loaded'])
        self.assertEqual([r['accepted'] for r in got['M164']['rows']][:3], [0, 37, 0])

    def test_side_by_side(self):
        for subs in (list(self.want), ['M310', 'M692'], ['M692'], ['M205']):
            for most in (24, 3, 1):
                with closing(offsets.connect(self.home)) as c:
                    t = movement.table(c, subs, most)
                every = sorted({m for s in subs for m, *_ in self.want[s]['months']})[-most:]
                self.assertEqual(t['months'], every)
                for r in t['rows']:
                    self.assertEqual(D(r['opening']) + sum(D(k[0]) for k in r['cells'] if k), D(r['closing']))
                    self.assertEqual(D(r['closing']), (self.want[r['sub']]['months'] or [(0, 0, 0, self.want[r['sub']]['opening'])])[-1][3])
                self.assertEqual(D(t['closing']), sum(D(r['closing']) for r in t['rows']))
                self.assertEqual(D(t['opening']) + sum(D(x['moved']) for x in t['total']), D(t['closing']))
                before = None
                for x in t['total']:
                    self.assertEqual(D(x['opening']) + D(x['joined']) + D(x['moved']), D(x['closing']))
                    self.assertEqual(before is None or D(x['opening']) == before, True)
                    before = D(x['closing'])
                    known = [s for s in subs if self.want[s]['start'] <= x['month']]
                    self.assertEqual((x['of'], x['n']), (len(known), sum(any(m == x['month'] for m, *_ in self.want[s]['months']) for s in subs)))
                    self.assertEqual(before, sum(([m[3] for m in self.want[s]['months'] if m[0] <= x['month']] or [self.want[s]['opening']])[-1] for s in known))

    def test_the_slide_and_what_is_behind_it(self):
        d = dashboard.read(self.home, dict(kind='movement'))
        t = d['movement']
        at = t['months'].index('2026-08')
        for q, want in ((dict(month='2026-08'), D(t['total'][at]['moved'])), (dict(of='M205'), sum(D(k[0]) for k in next(r for r in t['rows'] if r['sub'] == 'M205')['cells'] if k)), (dict(), sum(D(x['moved']) for x in t['total'])),
                        (dict(of='M205', month='2026-05'), D(next(r for r in t['rows'] if r['sub'] == 'M205')['cells'][t['months'].index('2026-05')][0]))):
            got = dashboard.items(self.home, dict(what='moved', **q))
            self.assertEqual((D(got['aed']), got['unit']), (want, 'months'), q)
            self.assertEqual(sum(D(r[4]) for r in got['rows'] if r[4]), want)
            self.assertEqual(got['total'], sum(bool(r[4]) for r in got['rows']))
        rows = dashboard.items(self.home, dict(what='moved', of='M205'))['rows']  # the way to a balance: its opening is there as well
        self.assertEqual((rows[-1][2], D(rows[-1][5]), rows[-1][6]), ('2026-03', self.want['M205']['opening'], 'Opening'))
        self.assertEqual(D(rows[-1][5]) + sum(D(r[4]) for r in rows if r[4]), D(rows[0][5]))
        self.assertEqual(dashboard.items(self.home, dict(what='moved', since='2026-08'))['total'], 7)
        g = dashboard.read(self.home, dict(kind='glance'))
        self.assertEqual(g['panels']['movement']['total'], t['total'][-12:])

    def test_the_last_released_month(self):
        d = dashboard.read(self.home, dict(kind='subs'))
        self.assertEqual({k: d['released'][k] for k in ('month', 'n', 'of', 'opening')}, dict(month='2026-09', n=4, of=5, opening=False))
        self.assertEqual((d['released']['at'], d['released']['behind']), ('2026-10-07 08:00', [['M205', '2026-08']]))
        card = next(x for x in dashboard.read(self.home, {})['cards'] if x['name'] == 'Last released month')
        self.assertEqual((card['month'], card['n'], card['unit'], card['tone'], card['note']), ('2026-09', 4, 'of 5 subnominals', 'wait', 'Behind: M205 2026-08'))
        rows = dashboard.items(self.home, card['items'])['rows']
        self.assertEqual([r[0] for r in rows], ['M205', 'M164', 'M310', 'M692', 'M900'])
        self.assertEqual((rows[0][2], D(rows[0][5]), rows[0][6:]), ('2026-08', self.want['M205']['months'][-1][3], ['2026-09', 'Missing']))
        d = dashboard.read(self.home, dict(kind='subs', pick='some', subs='M692'))
        self.assertEqual((d['released']['month'], d['released']['opening']), ('2026-09', True))

    def test_as_excel(self):
        dest = Path(self.home.parent) / f'{self.home.name}-moved.xlsx'
        self.addCleanup(dest.unlink, missing_ok=True)
        dashboard.export(self.home, dict(kind='movement'), dest)
        w = load_workbook(dest)
        self.assertEqual(w.sheetnames, ['Report', 'Movement', 'Closing balances', 'By month'])
        rows = {r[0]: r for r in w['Movement'].iter_rows(min_row=2, values_only=True)}
        for r in rows.values():
            self.assertAlmostEqual(sum(v or 0 for v in r[2:-2]), r[-2], 2)
        self.assertAlmostEqual(rows['Total'][-2], sum(r[-2] for s, r in rows.items() if s != 'Total'), 2)
        w.close()

    def test_without_a_month(self):
        d = dashboard.read(self.home, dict(kind='movement', pick='some', subs='M692'))['movement']
        self.assertEqual((d['months'], d['total'], d['opening'], d['closing']), ([], [], *[f"{self.want['M692']['opening']:.2f}"] * 2))

    def test_the_subnominals(self):
        got = {r['sub']: r for r in movement.overview(self.home)['rows']}
        for sub, w in self.want.items():
            g = got[sub]
            self.assertEqual((D(g['opening']), g['start'], g['pool']), (w['opening'], w['start'], True))
            self.assertEqual(D(g['balance']), (w['months'] or [(0, 0, 0, w['opening'])])[-1][3])
            self.assertEqual(g['line'], [float(w['opening']), *(float(m[3]) for m in w['months'])])
            self.assertEqual(g['opened']['by'], 'ana')
        self.assertEqual((got['M205']['last'], got['M205']['next']), ('2026-08', '2026-09'))


if __name__ == '__main__':
    unittest.main()
