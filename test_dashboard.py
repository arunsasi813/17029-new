"""The figures of the Dashboard against the same figures worked out line by line here, by document and by line, for every choice of subnominals."""
import json
import random
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path

import dashboard
import datastore
import pool
import reports
import sides
from testkit import App

D = Decimal


def name(r):
    if r['doc']:
        return r['doc'][-10:] if len(r['doc']) in (13, 14) and r['doc'][-10:].isdigit() else r['doc']
    return r['inv'] or r['ofdoc'] or r['line_uid']


class Figures(App):
    def setUp(self):
        super().setUp()
        rnd = random.Random(7)
        self.scope('M164', 'M205', 'M692', 'M900', 'M901', 'M902')
        for sub, debit in (('M900', 'M164'), ('M901', 'M164'), ('M902', '')):
            sides.save(self.home, sub, 'credit', debit, '', 'test', 'ana')
        docs = [f'28580{n:05d}' for n in range(30)]
        with closing(pool.db(self.home)) as c, c:
            for i in range(700):
                sub, doc = rnd.choice(('M164', 'M205', 'M900', 'M901', 'M902')), rnd.choice(docs)
                doc = rnd.choice((doc, doc, '176' + doc, '176-' + doc, 'ABC-' + doc[-3:], ''))
                aed = rnd.choice(('10.00', '-10.00', '0.01', f'{rnd.randrange(-99999, 99999) / 100:.2f}'))
                ident = pool.insert(c, sub, f'2026-{rnd.randrange(1, 13):02d}', rnd.choice(('SLP', 'CCD', '')), doc, 'OF1' if rnd.random() < .5 else '', rnd.choice(('', 'INV1', 'INV\n2')), 'AED', aed, aed, 'x', i,
                                    rnd.choice(('open', 'open', 'open', 'pending', 'offset')), gl_date=rnd.choice(('2026-03-04', '18-SEP-26', '')))
                if rnd.random() < .3:
                    c.execute('UPDATE item SET remarks=? WHERE id=?', (rnd.choice((' RAF ', 'LG', "Bob's")), ident))
                if rnd.random() < .2:
                    c.execute('INSERT INTO item_account(line_uid,account,to_sub,actor) SELECT line_uid,?,?,? FROM item WHERE id=?', (rnd.choice(('RAF', 'LG')), '', 'ana', ident))
        with closing(pool.db(self.home)) as c:
            self.lines = [dict(r) for r in c.execute("SELECT i.*,coalesce(a.account,'') AS account FROM item i LEFT JOIN item_account a USING(line_uid) WHERE state IN ('open','pending')")]
        self.credit = {'M900': 'M164', 'M901': 'M164', 'M902': ''}

    def items(self, subs, by_doc):
        """Lines, or documents, as dicts of their sub, period, gl, branch, remark, account and AED."""
        some = [dict(sub=r['sub'], k=name(r).replace('\n', ' '), period=r['period'], gl=r['gl_date'] or '', branch=r['branch'] or '', remark=(r['remarks'] or '').strip(), account=r['account'], v=D(r['aed'])) for r in self.lines if r['sub'] in subs]
        if not by_doc:
            return some
        out = defaultdict(list)
        for r in some:
            out[r['sub'], r['k']].append(r)
        return [dict(min(rows, key=lambda r: r['period']), v=sum(r['v'] for r in rows), remark=max(r['remark'] for r in rows), account=max(r['account'] for r in rows), branch=max(r['branch'] for r in rows)) for rows in out.values()]

    def added(self, items, key):
        out = defaultdict(lambda: defaultdict(lambda: [0, D('0.00')]))
        for r in items:
            x = out[key(r)]['credit' if r['sub'] in self.credit else 'debit']
            x[0] += 1; x[1] += r['v']
        return {k: {s: [n, str(v)] for s, (n, v) in by.items()} for k, by in out.items()}

    def read(self, **q):
        return dashboard.read(self.home, q)

    CHOICES = ((dict(pick='all'), {'M164', 'M205', 'M692', 'M900', 'M901', 'M902'}), (dict(pick='debit'), {'M164', 'M205', 'M692'}), (dict(pick='credit'), {'M900', 'M901', 'M902'}), (dict(pick='some', subs='M205,M901'), {'M205', 'M901'}),
               (dict(pick='pair', subs='M164'), {'M164', 'M900', 'M901'}), (dict(pick='pair', subs=['M900']), {'M164', 'M900'}), (dict(pick='pair', subs='M902'), {'M902'}))

    def test_every_kind_for_every_choice(self):
        today = date.today()
        names = {'RAF': 'RAF', 'LG': 'LG', '': 'No account yet'}
        kinds = dict(subs=lambda r: r['sub'], months=lambda r: r['period'], remarks=lambda r: r['remark'] or '(Blank)', sources=lambda r: r['branch'] or '(Blank)', accounts=lambda r: names[r['account']])
        for q, subs in self.CHOICES:
            for by in ('doc', 'line'):
                items = self.items(subs, by == 'doc')
                for kind, key in kinds.items():
                    with self.subTest(kind=kind, by=by, **q):
                        r = self.read(kind=kind, by=by, **q)
                        want = self.added(items, key)
                        got = {row[0]: row[1] for row in r['rows'] if kind != 'subs' or any(n for n, _ in row[1].values())}
                        self.assertEqual(got, want)
                        self.assertEqual({s: r['total'][s][0] for s in r['sides']}, {s: sum(x.get(s, (0,))[0] for x in want.values()) for s in r['sides']})
                        self.assertEqual(set(r['subs']), subs)
        # Ageing by line: the bucket of each. By document it goes by the date of its oldest line, of which there can be several.
        want = self.added(self.items(self.CHOICES[0][1], False), lambda r: reports.bucket(r['gl'], r['period'], today, True)[0])
        self.assertEqual({r[0]: r[1] for r in self.read(kind='ageing', by='line')['rows']}, want)
        self.assertEqual(sum(D(v) for r in self.read(kind='ageing')['rows'] for _, v in r[1].values()), sum(D(r['aed']) for r in self.lines))

    def test_summary_and_largest(self):
        subs = self.CHOICES[0][1]
        docs = self.items(subs, True)
        tiles = {t[1]: t[2] for t in self.read()['tiles']}
        self.assertEqual((tiles['Open balance'], tiles['Open documents'], tiles['Documents that net to 0.00'], tiles['Oldest open month'], tiles['Receivables pending']),
                         (str(sum(D(r['aed']) for r in self.lines)), len(docs), sum(not r['v'] for r in docs), min(r['period'] for r in self.lines), sum(r['state'] == 'pending' for r in self.lines)))
        r = self.read(kind='largest', by='doc', pick='debit')
        want = sorted((abs(x['v']) for x in self.items({'M164', 'M205', 'M692'}, True)), reverse=True)[:25]
        self.assertEqual([abs(D(x[5])) for x in r['table']['rows']], want)
        self.assertEqual(self.op('pool-list', side='debit', sub=r['rows'][0][2]['sub'], doc=r['rows'][0][2]['doc'], size='25')['aed'], r['table']['rows'][0][5])

    def test_debit_with_credit(self):
        r = self.read(kind='pairs')
        self.assertEqual([x[0] for x in r['rows']], ['M164 with M900, M901', 'M902, not linked yet'])
        by = {sub: defaultdict(lambda: D('0.00')) for sub in ('M164', 'credit')}
        for x in self.lines:
            if x['sub'] in ('M164', 'M900', 'M901') and x['state'] == 'open':
                by['M164' if x['sub'] == 'M164' else 'credit'][name(x).replace('\n', ' ')] += D(x['aed'])
        both = by['M164'].keys() & by['credit'].keys()
        t = r['table']['rows'][0]
        self.assertEqual((t[5], t[6]), (len(both), str(sum(by['M164'][k] + by['credit'][k] for k in both))))
        self.assertEqual(D(t[4]), sum(D(x['aed']) for x in self.lines if x['sub'] in ('M164', 'M900', 'M901')))
        self.assertEqual([x[0] for x in self.read(kind='pairs', pick='some', subs='M205')['rows']], [])

    def test_a_save_is_seen_and_the_file_is_kept_until_then(self):
        folder = self.home / dashboard.FOLDER
        self.read()
        first = list(folder.iterdir())
        self.read(kind='months'); self.op('pool-list', size='25')
        self.assertEqual(list(folder.iterdir()), first)
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET remarks='NEW ONE' WHERE id=(SELECT min(id) FROM item WHERE state='open')")
        self.assertIn('NEW ONE', [r[0] for r in self.read(kind='remarks', by='line')['rows']])
        self.assertEqual(len(list(folder.iterdir())), 1)

    def test_through_the_app(self):
        from openpyxl import load_workbook
        r = self.op('dashboard', kind='close', side='')
        self.assertEqual([x[:2] for x in r['table']['rows']], [['M164', 'Debit'], ['M205', 'Debit'], ['M692', 'Debit'], ['M900', 'Credit'], ['M901', 'Credit'], ['M902', 'Credit']])
        self.assertEqual(len(r['kinds']), len(dashboard.KINDS))
        for q, why in ((dict(kind='x'), 'listed kinds'), (dict(pick='some'), 'Choose a subnominal'), (dict(pick='some', subs='x'), 'OF subnominal'), (dict(by='page'), 'listed kinds')):
            self.refused(why, 'dashboard', **q)
        for kind in dashboard.KINDS:
            dest = Path(self.home.parent) / f'{self.home.name}-{kind}.xlsx'
            self.addCleanup(dest.unlink, missing_ok=True)
            self.picks(dest)
            self.op('dashboard-export', kind=kind)
            self.assertGreaterEqual(len(load_workbook(dest).sheetnames), 1)

    def test_parts_switched_off(self):
        got = dashboard.read(self.home, {}, ('reports.ageing', 'pool.view', 'ar.view', 'pool.gap', 'entries.view'))
        self.assertFalse({'ageing', 'largest'} & {k for k, _ in got['kinds']})
        self.assertFalse({'Receivables pending', 'Subnominals that differ from OF', 'Entries that wait for OF'} & {t[1] for t in got['tiles']})
        with self.assertRaisesRegex(ValueError, 'listed kinds'):
            dashboard.read(self.home, dict(kind='ageing'), ('reports.ageing',))

    def test_an_empty_workspace(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            for kind in dashboard.KINDS:
                r = dashboard.read(Path(tmp), dict(kind=kind))
                self.assertEqual((r['rows'], r['subs']), ([] if kind != 'ageing' else r['rows'], []))
            self.assertTrue(json.dumps(r))


if __name__ == '__main__':
    import unittest
    unittest.main()
