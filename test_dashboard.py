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
        for by in ('doc', 'line'):
            items = self.items(subs, by == 'doc')
            cards = {x['name']: x for x in self.read(by=by)['cards']}
            blank = [r for r in items if not r['remark']]
            waits, manual = ([D(r['aed']) for r in self.lines if r['state'] == 'pending' and (r['branch'] == 'SLP') == slp] for slp in (False, True))
            self.assertEqual([(cards[k]['n'], cards[k]['aed']) for k in ('Open balance', 'Without a final remark', 'Receivables pending', 'Manual items')],
                             [(len(items), str(sum(D(r['aed']) for r in self.lines))), (len(blank), str(sum(D(r['v']) for r in blank))), (len(waits), str(sum(waits, D('0.00')))), (len(manual), str(sum(manual)))])
            # What it says is what a reconciliation of these subnominals takes (test_reco_check has it with every kind of line).
            self.assertEqual(cards.get('Ready to be reconciled', {}).get('n', 0), sum(x[k] for x in dashboard.ready_list(self.home)['rows'] for k in ('one', 'others', 'pairs')))
            for name in ('Older than 3 months', 'Older than 6 months'):
                r = self.op('dashboard-items', by=by, age=name); self.assertEqual((r['total'], r['aed']), (cards[name]['n'], cards[name]['aed']))
            self.assertEqual(cards['Open balance']['note'], (f'{len(self.lines):,} lines' if by == 'doc' else f'{len(docs):,} documents') + f' from {min(r["period"] for r in self.lines)}')
            self.assertAlmostEqual(cards['Without a final remark']['share'], len(blank) / len(items))
        # They are there for every kind of information.
        for kind in dashboard.KINDS:
            self.assertEqual(self.read(kind=kind)['cards'], self.read()['cards'] if kind != 'impact' else None)
        r = self.read(kind='largest', by='doc', pick='debit')
        want = sorted((abs(x['v']) for x in self.items({'M164', 'M205', 'M692'}, True)), reverse=True)[:25]
        self.assertEqual([abs(D(x[5])) for x in r['table']['rows']], want)
        self.assertEqual(self.op('pool-list', side='debit', sub=r['rows'][0][2]['sub'], doc=r['rows'][0][2]['doc'], size='25')['aed'], r['table']['rows'][0][5])

    def test_ageing_by_final_remark_and_the_items_behind_a_figure(self):
        today, short = date.today(), dashboard.SHORT
        for q, subs in self.CHOICES[:4]:
            items = self.items(subs, False)
            for r in items:
                r['age'], r['remark'] = short[reports.bucket(r['gl'], r['period'], today, True)[0]], r['remark'] or '(Blank)'
            got = self.read(kind='remark_age', by='line', **q)['ages']
            heads = [a for a, *_ in got['ages']]
            want = {}
            for remark in {r['remark'] for r in items}:
                own = [r for r in items if r['remark'] == remark]
                cells = [[r['v'] for r in own if r['age'] == a] for a in heads]
                want[remark] = [[[len(x), str(sum(x, D('0.00')))] for x in cells], [len(own), str(sum(r['v'] for r in own))], min(r['period'] for r in own)]
            self.assertEqual({r[0]: r[1:4] for r in got['rows']}, want)
            self.assertEqual(got['total'][1], [len(items), str(sum((r['v'] for r in items), D('0.00')))])
            self.assertEqual([r[2][0] for r in got['rows']], sorted((r[2][0] for r in got['rows']), reverse=True))
            for remark, age in [('', ''), ('RAF', ''), ('(Blank)', heads[3]), ("Bob's", heads[4]), ('', 'Older than 6 months'), ('LG', 'Over 1 year')]:
                ages = {'Older than 6 months': ('6-12 months', 'Over 1 year')}.get(age, (age,) if age else heads)
                own = [r for r in items if (not remark or r['remark'] == remark) and r['age'] in ages]
                x = self.op('dashboard-items', by='line', remark=remark, age=age, **q)
                self.assertEqual((x['total'], x['aed'], len(x['rows'])), (len(own), str(sum((r['v'] for r in own), D('0.00'))), min(200, len(own))))
                self.assertEqual({(r[6], r[7]) for r in x['rows']} - {(r['remark'], r['age']) for r in own}, set())
            # By document: the same amounts, and as many as the documents there are.
            docs = self.read(kind='remark_age', by='doc', **q)['ages']
            self.assertEqual(docs['total'][1], [len(self.items(subs, True)), got['total'][1][1]])
            self.assertEqual(sum(self.op('dashboard-items', by='doc', age=a, **q)['total'] for a, *_ in docs['ages']), docs['total'][1][0])
        self.refused('one of the ages', 'dashboard-items', age='Old')

    def test_ages_up_to_three_months_as_one(self):
        with closing(pool.db(self.home)) as c, c:
            for n, (ident,) in enumerate(c.execute("SELECT id FROM item WHERE state='open' ORDER BY id LIMIT 90").fetchall()):
                day = reports.shift(date.today(), -(n % 3)).replace(day=1).isoformat() if n % 3 else date.today().isoformat()
                c.execute('UPDATE item SET gl_date=? WHERE id=?', (day, ident))
        read = lambda young: self.read(kind='remark_age', by='line', young=young)['ages']
        whole = read('split')
        for young, first in (('split', [['0-1 month', False, 1], ['1-2 months', False, 2], ['2-3 months', False, 3]]), ('half', [['0-1 month', False, 1], ['1-3 months', False, 3]]), ('whole', [['0-3 months', False, 3]])):
            got, n = read(young), len(first)
            self.assertEqual(got['ages'], first + [['3-6 months', False, 4], ['6-12 months', True, 5], ['Over 1 year', True, 6]] + [a for a in whole['ages'] if not a[2]])
            self.assertEqual((got['total'][1], sum(x[0] for x in got['total'][0][:n]), got['total'][0][n:]), (whole['total'][1], sum(x[0] for x in whole['total'][0][:3]), whole['total'][0][3:]))
            for (name, *_), (count, aed) in zip(got['ages'], got['total'][0]):
                x = dashboard.items(self.home, dict(by='line', young=young, age=name))
                self.assertEqual((x['total'], D(x['aed'])), (count, D(aed)))
                self.assertLessEqual({r[7] for r in x['rows']}, {name})
            rows = self.read(kind='ageing', by='line', young=young)['rows']
            self.assertEqual(sum(v[0] for r in rows for v in r[1].values()), whole['total'][1][0])
        self.assertIn('Up to 3 months', [r[0] for r in self.read(kind='ageing', by='line', young='whole')['rows']])
        self.refused('listed kinds', 'dashboard', young='x')

    def test_many_final_remarks_are_put_together(self):
        with closing(pool.db(self.home)) as c, c:
            for n, (ident,) in enumerate(c.execute("SELECT id FROM item WHERE state='open' ORDER BY id LIMIT 60").fetchall()):
                c.execute('UPDATE item SET remarks=? WHERE id=?', (f'Remark {n % 30}', ident))
        got = self.read(kind='remark_age', by='line')['ages']
        self.assertEqual((len(got['rows']), got['rows'][-1][0], got['rows'][-1][4]), (dashboard.REMARKS + 1, 'Others', None))
        self.assertEqual(sum(r[2][0] for r in got['rows']), len(self.lines))
        self.assertEqual(sum(D(r[2][1]) for r in got['rows']), sum(D(r['aed']) for r in self.lines))

    def test_at_a_glance(self):
        r = self.read(by='line')
        self.assertEqual((r['kind'], sorted(r['panels'])), ('glance', ['ages', 'largest', 'months']))
        self.assertEqual(r['panels']['ages'], self.read(kind='remark_age', by='line')['ages'])
        self.assertEqual(r['rows'], self.read(kind='subs', by='line')['rows'])
        self.assertEqual(sum(x[0] for m in r['panels']['months'] for x in m[1].values()), len(self.lines))
        self.assertEqual(r['panels']['largest']['rows'], self.read(kind='largest', by='line')['table']['rows'][:8])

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
        first = sorted(folder.iterdir())
        self.assertEqual([p.name.split('-')[0] for p in first], ['docs3', 'open3'])
        self.read(kind='months'); self.op('pool-list', size='25')
        self.assertEqual(sorted(folder.iterdir()), first)
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET remarks='NEW ONE' WHERE id=(SELECT min(id) FROM item WHERE state='open')")
        self.assertIn('NEW ONE', [r[0] for r in self.read(kind='remarks', by='line')['rows']])
        self.assertEqual(len(list(folder.iterdir())), 2)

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
        dest = Path(self.home.parent) / f'{self.home.name}-items.xlsx'
        self.addCleanup(dest.unlink, missing_ok=True)
        self.picks(dest)
        self.op('dashboard-export', by='line', items='1', remark='RAF')
        self.assertEqual(sum(1 for row in load_workbook(dest)['Open items'].iter_rows(values_only=True) if 'RAF' in row), sum((r['remarks'] or '').strip() == 'RAF' for r in self.lines))

    def test_parts_switched_off(self):
        got = dashboard.read(self.home, {}, ('reports.ageing', 'pool.view', 'ar.view', 'pool.gap', 'entries.view'))
        self.assertFalse({'ageing', 'largest'} & {k for k, _ in got['kinds']})
        self.assertFalse({'Receivables pending', 'Differ from OF', 'Entries waiting for OF', 'Older than 3 months', 'Older than 6 months'} & {x['name'] for x in got['cards']})
        self.assertEqual(sorted(got['panels']), ['months'])
        with self.assertRaisesRegex(ValueError, 'listed kinds'):
            dashboard.read(self.home, dict(kind='ageing'), ('reports.ageing',))

    def test_an_empty_workspace(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            for kind in dashboard.KINDS:
                r = dashboard.read(Path(tmp), dict(kind=kind))
                self.assertEqual((r['rows'], r['subs']), ([] if kind not in ('ageing', 'impact') else r['rows'], []))
            self.assertTrue(json.dumps(r))


if __name__ == '__main__':
    import unittest
    unittest.main()
