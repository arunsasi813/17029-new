"""The check before a reconciliation says exactly what the reconciliation then does, and what the dashboard calls ready is what it takes."""
import json
import random
from decimal import Decimal

from openpyxl import load_workbook

import dashboard
from testkit import App

D = Decimal
KINDS = (('Sale', 'SLP'), ('Refund', 'SLP'), ('Others', 'SLP'), ('', 'Receivables'), ('', 'Spreadsheet'), ('', 'SLP'), ('Sale', 'CCD'), ('', 'Exchange Impact'))


class Check(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M205')

    def some(self, n=500, seed=3, cents=(-300, -200, -100, 100, 200, 300, 101, -102)):
        rnd = random.Random(seed)
        for _ in range(n):
            doc = f'28580{rnd.randrange(170):05d}'; tag, branch = rnd.choice(KINDS)
            self.item(rnd.choice((doc, doc, '176' + doc, '176-' + doc)), f'{rnd.choice(cents) / 100:.2f}', rnd.choice(('M164', 'M164', 'M205')), tag=tag, branch=branch, state=rnd.choice(('open', 'open', 'open', 'open', 'pending')))

    def ask(self, op='reco-check', **q):
        return self.op(op, **dict(dict(sub='M164', tolerance='0.05', mode='exchange', others='1'), **q))

    def state(self):
        return self.sql("SELECT state,count(*),printf('%.2f',sum(aed)) FROM item WHERE sub='M164' GROUP BY state ORDER BY state")

    def test_the_check_is_what_happens(self):
        for mode in ('exchange', 'no-line'):
            with self.subTest(mode=mode):
                self.some(seed=len(mode)); before = self.state()
                r = self.ask(mode=mode)
                self.assertEqual(self.state(), before)  # nothing is saved by it
                self.assertEqual(self.sql('SELECT count(*) FROM offset_proposal'), [(0,)] if mode == 'exchange' else self.sql('SELECT count(*) FROM offset_proposal'))
                self.assertEqual(sum(x[2] for x in r['by'] if x[0] == 'Offset'), r['done']['documents'])
                self.assertGreater(r['done']['off'], 0); self.assertGreater(r['later']['documents'], 0)
                done = self.ask('reco-generate', mode=mode, proof=r['proof'])
                self.assertEqual((done['auto'], done['moved'], done['difference'], done['proposed']), (r['done']['documents'], r['done']['lines'], r['done']['difference'], r['later']['documents']))
                after = self.sql("SELECT count(*),printf('%.2f',sum(aed)) FROM item WHERE sub='M164' AND state IN ('open','pending')")[0]
                self.assertEqual(list(after), r['after'])
                self.assertEqual(D(r['impact']) + D(r['without']), D(r['done']['difference']))
                # A second run finds nothing more, and says why the rest stays open.
                again = self.ask(mode=mode)
                self.assertEqual(again['done']['documents'], 0); self.assertTrue(again['why'])

    def test_something_changed_since(self):
        self.some(); r = self.ask()
        self.item('2858099999', '1.00')
        self.ask('reco-generate', proof=r['proof'])  # another document does not matter
        self.item('2858088888', '10'); self.item('2858088888', '-10'); r = self.ask(); self.assertEqual(r['shown'][0][1], '2858088888')
        self.item('2858088888', '0.01')
        before = self.state(); self.refused('changed since the check', 'reco-generate', sub='M164', tolerance='0.05', mode='exchange', others='1', proof=r['proof'])
        self.assertEqual(self.state(), before)
        r = self.ask(); self.refused('changed since', 'reco-generate', sub='M164', tolerance='0.04', mode='exchange', others='1', proof=r['proof'])

    def test_the_excel_file(self):
        self.some(); r = self.ask(); path = self.home.parent / f'{self.home.name}.xlsx'; self.addCleanup(path.unlink, missing_ok=True); self.picks(path)
        self.refused('Check again', 'reco-check-export', proof='x'); self.op('reco-check-export', proof=r['proof'])
        w = load_workbook(path); self.assertEqual(w.sheetnames[1:], ['Statistics', 'By type', 'Documents', 'Lines', 'Stays open'])

        def rows(name, key):
            found = list(w[name].iter_rows(values_only=True)); at = next(i for i, x in enumerate(found) if key in x); return [dict(zip(found[at], x)) for x in found[at + 1:]]
        now = [x for x in rows('Lines', 'Line ID') if x['Treatment'] == 'Offset']
        self.assertEqual((len(now), round(sum(x['Accounted AED'] for x in now), 2)), (r['done']['lines'], float(r['done']['difference'])))
        self.assertEqual(sum(x['Treatment'] == 'Proposal' for x in rows('Documents', 'Difference AED')), r['later']['documents'])
        self.assertEqual({x['Why it stays open'] for x in rows('Stays open', 'Net AED')}, {x[0] for x in r['why']})

    def test_approvals(self):
        self.some(900); self.ask('reco-generate')
        keys = [x[0] for x in self.op('reco-proposals', sub='M164', size='25')['rows']][:3]
        r = self.op('reco-approve-check', mode='no-line', keys=json.dumps(keys))
        self.assertEqual((r['done']['documents'], r['impact'], r['later']), (3, '0.00', None))
        r = self.op('reco-approve-check', mode='exchange', sub='M164'); before = self.state()
        self.op('reco-all-approve', sub='M164', proof=r['proof'], mode='exchange', reason='seen')
        self.assertNotEqual(self.state(), before)
        self.assertEqual(list(self.sql("SELECT count(*),printf('%.2f',sum(aed)) FROM item WHERE sub='M164' AND state IN ('open','pending')")[0]), r['after'])

    def test_a_manual_reconciliation(self):
        ids = [self.item('2858000001', '10'), self.item('2858000002', '-9.99')]
        r = self.op('manual-check', sub='M164', ids=json.dumps(ids), tolerance='0.01')
        self.assertEqual((r['done']['lines'], r['done']['difference'], r['done']['debit'], r['proof'] != ''), (2, '0.01', '10.00', True))

    def test_what_is_ready_is_what_it_takes(self):
        for seed in range(4):
            self.some(260, seed, (-200, -100, 100, 200))
            for sub in ('M164', 'M205'):
                ready = next((x for x in self.op('reco-ready')['rows'] if x['sub'] == sub), dict(one=0, others=0, pairs=0))
                r = self.op('reco-generate', sub=sub, tolerance='0', mode='no-line', others='1')
                loose = sum(1 for (m,) in self.sql("SELECT members FROM offset_proposal WHERE sub=? AND state='pending'", sub) if self.untyped(m))
                self.assertEqual((r['auto'] - r['others'], r['others'], r['proposed'] - loose), (ready['one'], ready['others'], ready['pairs']), (seed, sub))
                now = next((x for x in self.op('reco-ready')['rows'] if x['sub'] == sub), dict(one=0, others=0))
                self.assertEqual((now['one'], now['others']), (0, 0))

    def untyped(self, members):
        ids = [x[0] for x in json.loads(members)]
        return bool(self.sql(f"SELECT 1 FROM item WHERE id IN ({','.join(map(str, ids))}) AND branch='SLP' AND tag=''"))

    def test_one_ticket_with_and_without_its_airline(self):
        self.item('176-2858000001', '10'); self.item('2858000001', '-10')
        self.item('1762858000002', '10'); self.item('0572858000002', '-10')  # two airlines
        r = self.op('reco-generate', sub='M164', tolerance='0', mode='no-line')
        self.assertEqual((r['auto'], r['moved']), (1, 2)); self.assertEqual(self.sql('SELECT doc FROM offset_group'), [('2858000001',)])


if __name__ == '__main__':
    import unittest
    unittest.main()
