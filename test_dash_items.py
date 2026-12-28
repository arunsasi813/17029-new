"""What is behind a figure of the Dashboard adds up to that figure: for every kind of information, every row, both sides, by document and by
line, and for the cards."""
import unittest
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import dash_items
import dashboard
import pool
import test_dashboard

D = Decimal
FIELD = {'subs': 'of', 'months': 'month', 'remarks': 'remark', 'accounts': 'account', 'sources': 'source', 'ageing': 'age'}


class Behind(test_dashboard.Figures):
    """The workspace of test_dashboard: 700 lines in five subnominals of both sides."""
    def items(self, *subs, **q):  # of the app here; the lines of the test are in self.lines
        return super().items(*subs) if subs else dashboard.items(self.home, q)

    def told(self, **q):
        r = self.items(**q)
        self.assertEqual(len(r['rows']), min(r['total'], dash_items.SHOWN))
        return [r['total'], r['aed']]

    def test_every_row_and_side(self):
        for by in ('doc', 'line'):
            for kind, field in FIELD.items():
                rows = self.read(kind=kind, by=by)['rows']
                for name, sides_, *_ in rows:
                    with self.subTest(kind=kind, by=by, name=name):
                        for side, cell in sides_.items():
                            self.assertEqual(self.told(kind=kind, by=by, half=side, **{field: name}), cell)
                        both = self.told(kind=kind, by=by, **{field: name})
                        self.assertEqual(both, [sum(x[0] for x in sides_.values()), str(sum(D(x[1]) for x in sides_.values()))])

    def test_what_is_put_together_as_one_row(self):
        with closing(pool.db(self.home)) as c, c:
            for n, (ident,) in enumerate(c.execute("SELECT id FROM item WHERE state='open' ORDER BY id LIMIT 90").fetchall()):
                c.execute('UPDATE item SET remarks=?,period=? WHERE id=?', ('Others' if n % 30 == 0 else f'Remark {n % 30}', f'20{10 + n % 15}-0{1 + n % 9}', ident))
        for by in ('doc', 'line'):
            ages = self.read(kind='remark_age', by=by)['ages']
            names = [r[0] for r in ages['rows']]
            self.assertEqual(names[-1], dashboard.REST)
            but = names[:-1]
            self.assertEqual(self.told(by=by, remark=names[-1], but=but), ages['rows'][-1][2])
            for (age, *_), cell in zip(ages['ages'], ages['rows'][-1][1]):
                self.assertEqual(self.told(by=by, remark=names[-1], but=but, age=age), cell)
            self.assertEqual(sum(r[2][0] for r in ages['rows']), ages['total'][1][0])
            for kind, field in (('remarks', 'remark'), ('months', 'month')):
                rows = self.read(kind=kind, by=by)['rows']
                [last] = [r for r in rows if r[0] in ('Earlier', dashboard.REST)]
                for side, cell in last[1].items():
                    self.assertEqual(self.told(by=by, half=side, but=[r[0] for r in rows if r is not last], **{field: last[0]}), cell)

    def test_debit_with_credit(self):
        r = self.read(kind='pairs')
        for (name, sides_, go), row in zip(r['rows'], r['table']['rows']):
            q = dict(kind='pairs', of=go['sub'], partner='1')
            for side, cell in sides_.items():
                self.assertEqual(self.told(half=side, **q), cell)
            got = self.items(what='both', **q)
            self.assertEqual((got['total'], got['aed']), (row[5], row[6]))
            self.assertEqual(sum((D(x[1]) + D(x[2]) for x in got['rows']), D('0.00')), D(row[6]))

    def test_the_cards(self):
        with closing(pool.db(self.home)) as c, c:
            for n, (doc, aed, tag, branch) in enumerate((('2858099991', '50', 'Sale', 'SLP'), ('2858099991', '-50', 'Sale', 'CCD'), ('2858099992', '7', 'Others', 'SLP'), ('2858099992', '-7', 'Others', 'SLP'), ('2858099993', '9', 'Refund', 'SLP'), ('2858099993', '-9', 'Others', 'SLP'))):
                pool.insert(c, 'M205', '2026-09', branch, doc, '', '', 'AED', aed, aed, 'x', 9000 + n, 'open', tag=tag)
            c.execute("INSERT INTO offset_proposal VALUES('p1','M205','2858000001','0.50','1','[]','pending')")
            for n, day in enumerate(('2026-08-03', '2026-08-09', '2026-09-01')):
                c.execute('INSERT INTO offset_batch VALUES(?,?,?,?,?,?,?,?,?,?,?)', (f'b{n}', 'M205', f'{n} group(s)', day, 'exact', '0.00', '0.00', '0.00', '', 'why', 'ana'))
        for by in ('doc', 'line'):
            cards = self.read(by=by)['cards']
            self.assertLessEqual({'Open balance', 'Older than 3 months', 'Receivables pending', 'Manual items', 'Ready to be reconciled', 'Differ from OF', 'OF balance missing'}, {x['name'] for x in cards})
            for card in cards:
                with self.subTest(by=by, card=card['name']):
                    got = self.items(by=by, **card['items'])
                    if 'month' in card:  # these list every subnominal, and count those that are done
                        released = card['name'] == 'Last released month'
                        self.assertEqual(sum(r[2] == card['month'] if released else r[1] == card['month'] and r[3] >= r[1] for r in got['rows']), card['n'])
                        continue
                    self.assertEqual(got['total'], card['n'])
                    if card['aed'] is not None:
                        self.assertEqual(D(got['aed']), D(card['aed']))
        ready = self.items(what='ready')
        self.assertLessEqual({('2858099991', dash_items.READY['one']), ('2858099992', dash_items.READY['others']), ('2858099993', dash_items.READY['pairs'])}, {(r[0], r[2]) for r in ready['rows']})
        self.assertTrue(all(D(r[4]) == -D(r[5]) and r[6] == '0.00' for r in ready['rows']))
        self.assertEqual(self.items(what='proposals')['rows'], [['2858000001', 'M205', '0.50']])
        months = self.read(kind='matched')['rows']
        self.assertEqual([(r[0], self.items(what='matched', month=r[0])['total']) for r in months], [(r[0], r[1]['debit'][0]) for r in months])
        self.assertEqual((self.items(what='matched')['total'], self.items(what='matched', month='Earlier', but=['2026-09'])['total']), (3, 2))
        close = {r[0]: r for r in self.read(kind='close')['table']['rows']}
        for sub in ('M164', 'M205', 'M900'):
            [row] = self.items(what='gap', of=sub)['rows']
            self.assertEqual((row[0], D(row[4])), (sub, D(close[sub][8])))
        self.assertEqual(self.items(what='proposals', of='M164')['total'], 0)

    def test_through_the_app(self):
        from openpyxl import load_workbook
        for q, why in ((dict(what='x'), 'listed figures'), (dict(age='Old'), 'one of the ages'), (dict(kind='x'), 'listed kinds')):
            self.refused(why, 'dashboard-items', **q)
        for part, what in (('ar.view', 'waiting'), ('pool.gap', 'gap'), ('entries.view', 'entries'), ('generate.balances', 'balances'), ('offsets.view', 'matched')):
            with self.assertRaisesRegex(ValueError, 'listed figures'):
                dashboard.items(self.home, dict(what=what), {part})
        self.assertEqual(self.op('dashboard-items', by='line', month='2026-03', half='credit')['total'], sum(r['period'] == '2026-03' and r['sub'] in self.credit for r in self.lines))  # not the side of the tab
        for q, sheet, n in ((dict(by='line', month='2026-03'), 'Open items', sum(r['period'] == '2026-03' for r in self.lines)), (dict(what='waiting'), 'Details', sum(r['state'] == 'pending' and r['branch'] != 'SLP' for r in self.lines)), (dict(what='entries'), 'Details', 0)):
            dest = Path(self.home.parent) / f'{self.home.name}-behind.xlsx'
            self.addCleanup(dest.unlink, missing_ok=True)
            self.picks(dest)
            self.op('dashboard-export', items='1', title='A figure', **q)
            book = load_workbook(dest)
            self.assertEqual(sum(1 for row in book[sheet].iter_rows(min_row=2, values_only=True) if row[1]), n)
            book.close()


for name in [x for x in dir(Behind) if x.startswith('test_') and x not in Behind.__dict__]:
    setattr(Behind, name, None)  # those of test_dashboard run there


if __name__ == '__main__':
    unittest.main()
