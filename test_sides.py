"""Debit and credit subnominals: declaring them, and that each tab of the app shows its own only."""
import json
import re
from contextlib import closing
from pathlib import Path

import offsets
import operations
import pool
import sides
from testkit import App

DEBIT, CREDIT = 'M164', 'M900'


class Declare(App):
    def test_declare_link_and_change(self):
        self.scope(DEBIT, 'M205')
        rows = {r['sub']: r for r in self.op('side-list')['rows']}
        self.assertEqual({k: (r['side'], r['other']) for k, r in rows.items()}, {DEBIT: ('debit', []), 'M205': ('debit', [])})
        said = self.op('side-save', sub='m900', to='credit', reason='new credit nominal')
        self.assertEqual(said, 'M900: credit, not linked to a debit subnominal yet.')
        self.assertEqual(self.op('side-save', sub='M900', to='credit', debit='M164', nominal='27029', reason='linked'), 'M900: credit of 27029, goes with M164.')
        self.op('side-save', sub='M901', to='credit', debit=DEBIT, reason='second')
        rows = {r['sub']: r for r in self.op('side-list')['rows']}
        self.assertEqual({k: (r['side'], r['other'], r['nominal'], r['known']) for k, r in rows.items()},
                         {DEBIT: ('debit', ['M900', 'M901'], '', True), 'M205': ('debit', [], '', True), 'M900': ('credit', [DEBIT], '27029', False), 'M901': ('credit', [DEBIT], '', False)})
        for q, why in ((dict(sub='M900', to='credit', debit='M901'), 'credit subnominal itself'), (dict(sub='M900', to='credit', debit='M900'), 'go with itself'), (dict(sub=DEBIT, to='credit'), 'debit subnominal of M900, M901'),
                       (dict(sub='M205', to='debit'), 'debit subnominal already'), (dict(sub='M900', to='other'), 'Debit or Credit'), (dict(sub='M900', to='credit', nominal='x'), 'account number'),
                       (dict(sub='M900', to='credit', debit=DEBIT, nominal='27029'), 'Nothing changed')):
            self.refused(why, 'side-save', **q, reason='x')
        self.refused('reason', 'side-save', sub='M205', to='credit')
        self.assertEqual(self.op('side-save', sub='M901', to='debit', reason='wrong'), 'M901: debit again, no longer with M164.')
        log = self.op('side-list')['log']
        self.assertEqual([r[1:4] for r in log[:2]], [['M901', 'Debit again, no longer with M164', 'wrong'], ['M901', 'Credit, goes with M164', 'second']])

    def test_nothing_is_left_out_without_credit_subnominals(self):
        self.scope(DEBIT)
        self.assertEqual([r[0] for r in self.op('subnominals', side='debit')], [DEBIT])
        self.assertEqual(self.op('subnominals', side='credit'), [])
        sides.use('debit')
        self.addCleanup(sides.use, '')
        with closing(pool.db(self.home)) as c:
            self.assertEqual((sides.only(c), sides.mine(c)), ('', None))


class Tabs(App):
    """A workspace with the same things on both sides. Every list is asked for once in each tab."""
    def setUp(self):
        super().setUp()
        self.scope(DEBIT, CREDIT)
        self.op('side-save', sub=CREDIT, to='credit', debit=DEBIT, reason='test')
        n = 0
        with closing(pool.db(self.home)) as c, c:
            for sub in (DEBIT, CREDIT):
                for i in range(3):
                    n += 1
                    doc = f'28580000{n:02d}'
                    for aed in ('10.00', '-10.00'):
                        pool.insert(c, sub, '2026-08', 'SLP', doc, 'OF' + sub, 'INV' + sub, 'AED', aed, aed, f'{sub}.txt', i, 'open', tag='Sale' if aed[0] != '-' else 'Refund')
                    pool.insert(c, sub, '2026-09', 'SLP', f'28581000{n:02d}', 'OF' + sub, 'INV' + sub, 'AED', '7.00', '7.00', f'{sub}.txt', i, 'open', tag='Sale')
                pool.insert(c, sub, '2026-09', 'Receivables', '', 'OF' + sub, 'AR' + sub, 'AED', '50.00', '50.00', f'{sub}.txt', 9, 'pending', 'Awaiting breakup')
                c.execute("INSERT INTO variance_release(sub,period,run,mode,residual,reason,actor) VALUES(?,'2026-09',?,'no-line','0.05','x','ana')", (sub, 'run' + sub))
                c.execute("INSERT INTO release(sub,period,run,net,closing) VALUES(?,'2026-09',?,'0','0')", (sub, 'run' + sub))
        for sub in (DEBIT, CREDIT):
            lines = operations.search(self.home, dict(sub=sub, period='2026-08', selection='all-filtered'))['ids']
            for some, reason in ((lines[:2], 'whole'), (lines[2:4], 'again')):
                operations.check(self.home, sub, some, token=operations.check(self.home, sub, some)['proof'], reason=reason + sub)
            offsets.generate(self.home, sub, '0.01', 'no-line')
            with closing(pool.db(self.home)) as c, c:
                uid = c.execute("SELECT line_uid FROM item WHERE sub=? AND state='open' AND period='2026-09'", (sub,)).fetchone()[0]
                c.execute("INSERT INTO manual_impact(code,sub,period,amount,tolerance,lines,actor,reason) VALUES(?,?,'2026-09','0.03','1',2,'ana','x')", ('W' + sub, sub))
                c.execute("UPDATE item SET remarks='SEEN' WHERE line_uid=?", (uid,))
            self.op('line-split', uid=uid, parts=json.dumps([dict(aed='3', doc='1'), dict(aed='4', doc='2')]), reason='r' + sub)

    def other(self, side):
        return CREDIT if side == 'debit' else DEBIT

    def test_every_list(self):
        page = dict(size='25')
        lists = [('pool-list', page), ('ar-pending', page), ('reco-proposals', page), ('reco-offsets', page), ('period-transactions', dict(page, period='2026-08')), ('period-transactions', dict(page, period='2026-09')),
                 ('overview', {}), ('subnominals', {}), ('opening-dashboard', {}), ('split-list', {}), ('gap-list', {}), ('entry-list', page), ('entry-incoming', page), ('entry-todo', {}), ('report-summary', {}), ('open-check', dict(page, kind='conjunction')), ('open-check', dict(page, kind='inter')),
                 ('values-summary', {}), ('values-options', {}), ('files-board', {}), ('custom-run', dict(definition=json.dumps(dict(model='exception', rows=['sub', 'doc'], values=[], filters=[])))), ('custom-run', dict(definition=json.dumps(dict(model='scope', rows=['sub'], values=[], filters=[]))))]
        asked, held = 0, 0
        for op, q in lists:
            both = self.answer(op, q)
            if not both['ok'] and 'Unknown operation' in both['error']:
                self.fail(op)
            for side, own in (('debit', DEBIT), ('credit', CREDIT)):
                with self.subTest(op=op, side=side):
                    r = self.op(op, side=side, **q)
                    self.assertNotIn(self.other(side), json.dumps(r))
                    asked += 1; held += own in json.dumps(r)
        self.assertGreater(held, asked * 0.6)

    def test_the_figures_of_each_tab_add_up(self):
        for side in ('debit', 'credit'):
            r = self.op('pool-list', side=side, size='25')
            self.assertEqual((r['total'], self.op('pool-list', size='25')['total']), (7, 14))
            self.assertEqual(self.op('overview', side=side)['open'], 6)
            self.assertEqual(self.op('reco-offsets', side=side, size='25')['total'], 2)

    def test_files(self):
        from openpyxl import load_workbook
        for op, q in (('export-pool', {}), ('export-offsets', {}), ('period-export', dict(period='2026-09')), ('report-export', dict(kind='report', view='all')), ('split-template', {}), ('tag-template', {})):
            for side in ('debit', 'credit'):
                with self.subTest(op=op, side=side):
                    dest = Path(self.home.parent) / f'{self.home.name}-{op}-{side}.xlsx'
                    self.addCleanup(dest.unlink, missing_ok=True)
                    self.picks(dest)
                    self.op(op, side=side, **q)
                    w = load_workbook(dest)
                    text = ' '.join(str(v) for ws in w.worksheets if ws.sheet_state == 'visible' and ws.title not in ('Lists', 'Read me', 'How to') for row in ws.iter_rows(values_only=True) for v in row if v is not None)
                    self.assertNotIn(self.other(side), text)
                    self.assertIn(DEBIT if side == 'debit' else CREDIT, text)

    def test_a_report_saved_as_on_a_date(self):
        """It holds both sides, and each tab shows and compares its own."""
        r = self.op('dated-save', side='debit', day='2026-09-30', title='September')
        self.assertEqual(r['lines'], 14)
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET aed='9.00',fc='9.00' WHERE state='pending'")
        for side, own in (('debit', DEBIT), ('credit', CREDIT), ('', None)):
            got = {view: self.op('dated-read', side=side, id=r['id'], view=view, size='25') for view in ('summary', 'lines')}
            self.assertEqual(got['lines']['total'], 7 if own else 14)
            rows = got['summary']['rows']
            self.assertEqual([x[0] for x in rows], [own, 'Total'] if own else [DEBIT, CREDIT, 'Total'])
            self.assertEqual((rows[-1][2], rows[-1][3]), (sum(x[2] for x in rows[:-1]), f'{sum(float(x[3]) for x in rows[:-1]):.2f}'))
            diff = self.op('dated-compare', side=side, then=r['id'], now='')
            self.assertEqual(diff['count'], dict(new=0, cleared=0, changed=1 if own else 2))
            dest = Path(self.home.parent) / f'{self.home.name}-saved-{side}.xlsx'
            self.addCleanup(dest.unlink, missing_ok=True)
            self.picks(dest)
            self.op('dated-export', side=side, id=r['id'])
            from openpyxl import load_workbook
            text = ' '.join(str(v) for ws in load_workbook(dest).worksheets for row in ws.iter_rows(values_only=True) for v in row if v is not None)
            self.assertEqual((DEBIT in text, CREDIT in text), (side != 'credit', side != 'debit'))

    def test_the_subnominal_of_an_account_can_be_any(self):
        for side in ('debit', 'credit'):
            for sub in (DEBIT, CREDIT):
                self.op('account-save', side=side, key='RAF', name='RAF', nominal='21150', sub=sub, text='<ENTRY> <DOC>', single='0', active='1')

    def test_the_other_tab_is_named(self):
        self.refused('M900 is a credit subnominal. Open it in the Credit tab', 'pool-list', side='debit', sub=CREDIT, size='25')
        self.refused('M164 is not a credit subnominal. Open it in the Debit tab', 'pool-list', side='credit', sub='m164', size='25')
        self.assertEqual(self.op('pool-list', side='credit', sub='m900', size='25')['total'], 7)
        self.assertEqual(self.op('pool-list', side='debit', sub=DEBIT, size='25')['total'], 7)

    def test_a_job_keeps_the_tab(self):
        r = self.op('report-summary', side='credit')
        self.assertTrue(re.search(CREDIT, json.dumps(r)))
        self.assertEqual(sides.now(), '')


if __name__ == '__main__':
    import unittest
    unittest.main()
