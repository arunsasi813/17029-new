"""The kind Impact of the Dashboard: every open document in one class only, against the same rules worked out here one document after another."""
import io
import itertools
import random
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from unittest.mock import patch

from openpyxl import load_workbook

import dashboard
import engine as e
import impact
import other_subs
import register_values as rv
import related
from test_register_values import USER, Registers
from testkit import App

D = Decimal
Q = dict(kind='impact')


class Base(Registers, App):
    def setUp(self):
        with patch('workspace.account', return_value=USER):
            super().setUp()
        self.owner = self.bridge
        self.scope('M164', 'M205')

    def next(self, *docs, subs=('M164', 'M205'), month='2026-10'):
        """The files of the next month: these tickets in CCD, and an SLP with a ticket of its own for each subnominal."""
        self.table('CCD', month, [self.ccd_line(d, '1.00', period=month) for d in (*docs, '9999999999')])
        for s in subs:
            cols = sorted(e.SPECS['SLP'][1]); row = {**dict.fromkeys(cols, 'X'), **self.slp_row(s)}
            raw = ('|'.join(cols) + '\n' + '|'.join(row[c] for c in cols) + '\n').encode()
            e.upload(self.home, 'SLP', 'official', month, f'{s}.txt', io.BytesIO(raw), len(raw), dict(mode='include', subs=s))
        for s in subs:
            related.tag(self.home, s, month, USER)

    @staticmethod
    def slp_row(sub):
        return {'Other Reference': '176-9999999998-A', 'Account Code': f'17029-{sub[1:]}', 'Amount': '1', 'Amount in Default Currency': '1'}

    def compute(self, *subs):
        rv.compute(self.home, {}, USER)
        for s in subs or ('M164', 'M205'):
            other_subs.compute(self.home, s, USER)

    def read(self, **q):
        return dashboard.read(self.home, dict(Q, **q))

    def classes(self, **q):
        """{(subnominal, document): (class, part, compared with, variance)}"""
        with dashboard._impact(self.home, dict(Q, **q), ()) as (files, *_):
            return {(r[0], r[1]): r[2:] for r in files.db.execute(f'SELECT sub,k,cat,part,{impact._FOUND},{impact._VARY} FROM doc_class').fetchall()}


class Rules(Base):
    def test_each_rule_once(self):
        t = lambda n: f'2858000{n:03d}'
        self.links((t(2), t(90)))
        for n, aed, more in ((1, '100', {}), (2, '100', {}), (3, '100', {}), (4, '-100', {}), (5, '100', {}), (6, '100', {}), (7, '100', {}), (8, '367.25', dict(ccy='USD', fc='100')), (9, '100', {}), (10, '100', {}), (11, '100', {}),
                             (12, '100', {}), (13, '400', dict(ccy='USD', fc='109')), (14, '100', {}), (15, '100', {}), (16, '100', {}), (17, '100', {})):
            self.item(t(n), aed, **more)
        self.item(t(16), '-100', tag='Refund'); self.item(t(10), '-101', sub='M205'); self.item(t(11), '100', sub='M205'); self.item('INV 7', '55'); self.item('', '5', inv='A1', state='pending', branch='Receivables')
        self.slp('RAF', (t(1), '100'), (t(3), '-95'), (t(5), '60'), (t(6), '89.99'), (t(12), '104'), (t(17), '70'))
        self.slp('LG', (t(4), '-110'), (t(5), '38'), (t(12), '99'), (t(17), '20'), (t(16), '100'))
        self.short((t(7), '90'), (t(17), '9'))
        self.emd((f'176{t(8)}', 1, '', 'USD', 60), (f'176{t(8)}', 2, '', 'USD', 45), (f'176{t(13)}', 1, '', 'USD', 50), (t(14), 1, '', 'JPY', 1000))
        self.paid((t(9), '3.50'), (t(13), '109'), (t(1), '100'))
        self.next(t(1), t(90)); self.compute(); self.item(t(99), '12')
        got = self.classes(); own = {k[1]: v for k, v in got.items() if k[0] == 'M164'}
        self.assertEqual(own, {
            t(1): ('next', 'own', 'Next month', None),                    # the next month goes before RAF
            t(2): ('pl', 'none', '', None),                              # only its reissue is there, which was not asked for
            t(3): ('raf', '', 'RAF', '5.00'),                             # whatever the sign of the register
            t(4): ('lg', '', 'LG', '10.00'),                              # exactly 10 % is within
            t(5): ('both', '', 'RAF + LG', '2.00'),                       # neither alone, together
            t(6): ('pl', 'far', 'RAF', '10.01'),
            t(7): ('short', '', 'Short / Over', '10.00'),
            t(8): ('paid', 'emd', 'EMD', '5.00'),                         # 105 USD of 100 USD
            t(9): ('paid', 'file', 'Paid Seat', None),                    # whatever the amount
            t(10): ('others', '', 'Other subnominals', '1.00'),
            t(11): ('pl', 'none', '', None),                             # the same sign elsewhere: no transfer clears it
            t(12): ('lg', '', 'LG', '1.00'),                              # RAF 4 % off, LG 1 %
            t(13): ('pl', 'emdpaid', 'EMD', '54.13'),
            t(14): ('pl', 'far', '', None),                               # no rate for its currency
            t(15): ('pl', 'none', '', None),
            t(16): ('zero', '', '', None),
            t(17): ('both', '', 'RAF + LG + Short / Over', '1.00'),
            'INV 7': ('pl', 'noticket', '', None), 'A1': ('pl', 'noticket', '', None),
            t(99): ('open', '', '', None)})                              # it came after the computation
        self.assertEqual({k[1]: v[0] for k, v in got.items() if k[0] == 'M205'}, {t(10): 'others', t(11): 'pl'})
        # The choices: linked tickets, Paid Seat beside another EMD amount, another variance, and one for a register alone.
        self.assertEqual(self.classes(linked='1')['M164', t(2)], ('next', 'linked', 'Linked ticket', None)); self.assertEqual(self.classes(emdpaid='1')['M164', t(13)], ('paid', 'file', 'Paid Seat', None))
        wide = self.classes(pct='10.01'); self.assertEqual([wide['M164', t(6)][0], self.classes(pct='4.99')['M164', t(3)][0]], ['raf', 'pl'])
        some = self.classes(pcts='lg:0.5,emd:4'); self.assertEqual([some['M164', t(n)][:3] for n in (4, 8, 12, 5)], [('pl', 'far', 'LG'), ('pl', 'far', 'EMD'), ('raf', '', 'RAF'), ('pl', 'far', 'RAF + LG')])
        # An exchange rate makes the EMD in another currency comparable.
        with closing(e.db(self.home)) as c, c:
            import rates
            rates.schema(c); c.execute("INSERT INTO fx_file(id,name,sha,actor,added,changed) VALUES(1,'x','x','u',1,0)"); c.executemany("INSERT INTO fx_rate(ccy,period,file,rate) VALUES('JPY',?,1,?)", [('2026-08', '9'), ('2026-09', '0.095')])
        self.assertEqual(self.classes()['M164', t(14)], ('paid', 'emd', 'EMD', '5.00'))

    def test_what_the_page_gets(self):
        t = lambda n: f'2858000{n:03d}'
        for n, aed, period in ((1, '100', '2026-09'), (2, '-50', '2026-01'), (3, '70', '2025-01'), (4, '30', '2026-09')):
            self.item(t(n), aed, period=period)
        self.item(t(1), '20', period='2026-01'); self.item(t(4), '30', sub='M205'); self.save("UPDATE item SET gl_date=''"); self.slp('RAF', (t(1), '118')); self.paid((t(2), '1'))
        with patch('years.as_at', return_value=__import__('datetime').date(2026, 10, 15)):
            first = self.read(); x = first['impact']
            self.assertEqual((x['warning'], [s['never'] for s in x['states']]), (impact.WARNING, [['M164', 'M205']] * 3)); self.assertEqual(x['notes'], ['Not computed for M164, M205: Next month, Registers, Other subnominals.'])
            self.assertEqual([(r[0], r[2]) for r in x['rows'] if r[2][0]], [('Not computed yet', [5, '200.00'])])
            self.compute(); d = self.read(); x = d['impact']; rows = {r[0]: r for r in x['rows']}
            self.assertEqual({k: r[2] for k, r in rows.items()}, {'Next month': [0, '0.00'], 'RAF': [1, '120.00'], 'LG': [0, '0.00'], 'Other subnominals': [0, '0.00'], 'Short / Over': [0, '0.00'], 'Paid Seat': [1, '-50.00'], 'Possible P&L impact': [3, '130.00']})
            self.assertEqual((x['total'][1], d['total'], d['unit']), ([5, '200.00'], {'debit': [5, '200.00']}, 'documents')); self.assertEqual([s[2][''] for s in x['subs']], [[4, '170.00'], [1, '30.00']])
            ages = [a[0] for a in x['ages']]; at = lambda name, age: rows[name][1][ages.index(age)]
            self.assertEqual([at('RAF', '6-12 months'), at('Paid Seat', '6-12 months'), at('Possible P&L impact', 'Over 1 year'), at('Possible P&L impact', '0-1 month')], [[1, '120.00'], [1, '-50.00'], [1, '70.00'], [2, '60.00']])  # a document is as old as its oldest line
            self.assertEqual((rows['Paid Seat'][6], rows['Possible P&L impact'][6:]), ([['file', 'by the Paid Seat file', 1, '-50.00']], [[['none', 'in no register', 3, '130.00']], ['130.00', '0.00']]))
            # By line: each with its own age, and the class of its document. One subnominal, and the ages up to 3 months as one.
            y = self.read(by='line')['impact']; rows = {r[0]: r for r in y['rows']}; self.assertEqual((at('RAF', '6-12 months'), at('RAF', '0-1 month'), rows['RAF'][2]), ([1, '20.00'], [1, '100.00'], [2, '120.00']))
            y = self.read(pick='some', subs='M205', young='whole')['impact']; self.assertEqual(([a[0] for a in y['ages']][0], y['total'][1], [s[0] for s in y['subs']]), ('0-3 months', [1, '30.00'], ['M205']))
            # The documents behind a figure.
            got = self.op('dashboard-items', **Q, cat='pl', age='0-1 month'); self.assertEqual((got['total'], got['aed'], [r[:2] for r in got['rows']]), (2, '60.00', [[t(4), 'M164'], [t(4), 'M205']]))
            got = self.op('dashboard-items', **Q, cat='raf', of='M164'); self.assertEqual(dict(zip(got['headers'], got['rows'][0])), {'Document': t(1), 'Subnominal': 'M164', 'Oldest month': '2026-01', 'Age': '6-12 months', 'Lines': 2, 'AED': '120.00', 'Compared with': 'RAF', 'Its AED': '118.00', 'Variance %': '1.67', 'Final remarks': ''})
            self.assertEqual([self.op('dashboard-items', **Q, **q)['total'] for q in (dict(), dict(cat='paid', part='file'), dict(of='M205'))], [5, 1, 1])
            for q, why in ((dict(pct='abc'), 'Enter the variance'), (dict(pct='101'), 'from 0 to 100'), (dict(pct='1.234'), '2 decimals'), (dict(pcts='xx:1'), 'listed registers')):
                self.refused(why, 'dashboard', **Q, **q)
            self.refused('listed classes', 'dashboard-items', **Q, cat='x'); self.refused('one of the ages', 'dashboard-items', **Q, age='x')
            # As Excel: the classes, their ageing, by subnominal, and every document with what it was compared with.
            dest = self.home / 'impact.xlsx'; self.picks(dest); self.op('dashboard-export', **Q); w = load_workbook(dest)
            self.assertEqual(w.sheetnames, ['Report', 'Impact', 'Ageing, AED', 'Ageing, documents', 'By subnominal, AED', 'By subnominal, documents', 'Documents']); self.assertIn(impact.WARNING, [c for r in w['Report'].iter_rows(values_only=True) for c in r])
            table = {r[0]: r for r in w['Impact'].iter_rows(values_only=True)}; self.assertEqual((table['RAF'][1:6], table['Paid Seat'][8]), ((1, 20, 120, 120, 0), 'by the Paid Seat file: 1, AED -50.00'))
            head, *rows = w['Documents'].iter_rows(values_only=True); self.assertEqual(sorted((r[1], str(r[0]), r[2], float(r[6])) for r in rows if r[0] != 'Total'), sorted([('M164', t(1), 'RAF', 120), ('M164', t(2), 'Paid Seat', -50), ('M164', t(3), 'Possible P&L impact', 70), ('M164', t(4), 'Possible P&L impact', 30), ('M205', t(4), 'Possible P&L impact', 30)]))
            self.op('dashboard-export', **Q, items='1', cat='paid'); w = load_workbook(dest); self.assertEqual((w.sheetnames, w['Documents'].max_row), (['Report', 'Documents'], 3 if w['Documents'].cell(3, 1).value == 'Total' else 2))

    def test_what_is_switched_off(self):
        self.item('2858000001', '100'); self.slp('RAF', ('2858000001', '100')); self.compute()
        d = dashboard.read(self.home, Q, {'raf.view'}); self.assertEqual({r[0]: r[2][0] for r in d['impact']['rows'] if r[2][0]}, {'Possible P&L impact': 1}); self.assertIn('Not looked at, because it is switched off for you: RAF.', d['impact']['notes'])
        with self.assertRaisesRegex(ValueError, 'listed kinds'):
            dashboard.read(self.home, Q, {'reports.impact'})


class AtRandom(Base):
    """The rules once more in plain Python, on data with every kind of overlap."""
    def expected(self, open_, has, pct):
        """(class, what it was compared with) of a document. has: {register: fils}, others in 'others', paid a truth value."""
        v = open_
        if not v:
            return 'zero', None
        near = []
        some = [k for k in ('raf', 'lg', 'short', 'emd') if has.get(k)]
        for many in range(1, len(some) + 1):
            for ks in itertools.combinations(some, many):
                total = abs(sum(has[k] for k in ks if k != 'emd')) + (abs(has['emd']) if 'emd' in ks else 0)
                near.append((abs(abs(v) - total), many, [('raf', 'lg', 'short', 'emd').index(k) for k in ks], ks))
        if has.get('others') and (has['others'] > 0) != (v > 0):
            near.append((abs(abs(v) - abs(has['others'])), 1, [9], ('others',)))
        fits = [x for x in near if D(x[0]) * 100 <= D(str(pct)) * abs(v)]
        if fits:
            ks = min(fits, key=lambda x: (x[0], x[1], sum(2 ** i for i in x[2])))[3]
            return ('both' if len(ks) > 1 else 'paid' if ks == ('emd',) else ks[0]), ks
        return ('paid' if has.get('paid') and 'emd' not in has else 'pl'), None

    def test_against_plain_python(self):
        for seed in range(6):
            with self.subTest(seed):
                if seed:
                    self.setUp()
                rnd = random.Random(seed); docs = [f'{2858000000 + n}' for n in range(1, 71)]; held = {s: defaultdict(lambda: D(0)) for s in ('M164', 'M205')}
                for d in docs:
                    for s in ('M164', 'M205'):
                        for _ in range(rnd.choice((0, 1, 1, 2)) if s == 'M164' else rnd.choice((0, 0, 1))):
                            v = D(rnd.choice((10, 20, 50, 100, 100, 200))) * rnd.choice((1, 1, -1)); self.item(rnd.choice(('', '176')) + d, str(v), sub=s, tag='Sale' if v > 0 else 'Refund'); held[s][d] += v
                near = lambda: D(rnd.choice((10, 20, 50, 100, 200, 150, 30))) * D(rnd.choice(('1', '0.95', '1.1', '1.11', '0.4', '-1')))
                reg = {k: {d: near().quantize(D('0.01')) for d in docs if rnd.random() < p} for k, p in (('raf', .4), ('lg', .4), ('short', .25), ('emd', .25), ('paid', .3))}
                self.slp('RAF', *((d, str(v)) for d, v in reg['raf'].items())); self.slp('LG', *((d, str(v)) for d, v in reg['lg'].items())); self.short(*((d, str(v)) for d, v in reg['short'].items()))
                self.emd(*((f'176{d}', 1, '', 'AED', str(v)) for d, v in reg['emd'].items())); self.paid(*((d, str(v)) for d, v in reg['paid'].items()))
                self.compute(); pct = rnd.choice(('10', '5', '0', '25.5')); got, want = self.classes(pct=pct), {}
                for s, other in (('M164', 'M205'), ('M205', 'M164')):
                    for d, v in held[s].items():
                        has = {k: int(x[d] * 100) for k, x in reg.items() if d in x}
                        if d in held[other]:
                            has['others'] = int(held[other][d] * 100)
                        want[s, d] = self.expected(int(v * 100), has, pct)[0]
                self.assertEqual({k: v[0] for k, v in got.items()}, want)
                x = self.read(pct=pct)['impact']; self.assertEqual(x['total'][1], [sum(len(h) for h in held.values()), f'{sum(sum(h.values()) for h in held.values()):.2f}'])
                for by in ('doc', 'line'):  # every figure adds up in both directions
                    x = self.read(pct=pct, by=by)['impact']; money = lambda cells: [sum(c[0] for c in cells), sum(D(c[1]) for c in cells)]
                    self.assertEqual(money([r[2] for r in x['rows']]), money([x['total'][1]])); self.assertEqual(money(x['total'][0]), money([x['total'][1]])); self.assertEqual(money([s[2][''] for s in x['subs']]), money([x['total'][1]]))
                    for r in x['rows']:
                        self.assertEqual(money(r[1]), money([r[2]])); self.assertEqual(money([s[2].get(r[4], [0, '0']) for s in x['subs']]), money([r[2]]))
                    if seed < 2:  # and so does the list behind it
                        told = lambda **q: (lambda r: [r['total'], r['aed']])(dashboard.items(self.home, dict(Q, pct=pct, by=by, **q)))
                        for r in x['rows']:
                            self.assertEqual(told(cat=r[4]), r[2]); self.assertEqual([told(cat=r[4], age=a[0]) for a in x['ages']], r[1])
                            self.assertEqual([told(cat=r[4], **(dict(mask=p) if p.isdigit() else dict(part=p))) for p, *_ in r[6]], [y[2:] for y in r[6]])
                        for s, _, cells in x['subs']:
                            self.assertEqual({k: told(of=s, **(dict(cat=k) if k else {})) for k in cells}, cells)


if __name__ == '__main__':
    import unittest
    unittest.main()
