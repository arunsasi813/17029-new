"""OF balances in one place, and that a month is released only with one."""
import json
from contextlib import closing
from decimal import Decimal

from openpyxl import Workbook, load_workbook

import balances
import pool
from testkit import App

NOW = '2026-09'


class Balances(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M205', 'M900', last='2026-08')
        self.op('side-save', sub='M900', to='credit', debit='M164', reason='x')

    def rows(self, **q):
        return {r['sub']: (r['state'], r['aed'], r['gap']) for r in self.op('balance-list', **q)['rows']}

    def book(self, *rows, head=balances.COLUMNS):
        path = self.home / 'balances.xlsx'
        b = Workbook()
        for r in (head, *rows):
            b.active.append(r)
        b.save(path)
        self.picks(path)
        return path

    def test_loaded_from_excel_for_all_at_once(self):
        self.table('OF', NOW, [self.of('RAPID', '100', sub='M164'), self.of('Receivables', '-30', sub='M900')])
        self.assertEqual(self.rows(side='debit'), {'M164': ('missing', None, None), 'M205': ('missing', None, None)})
        self.book(['M164', NOW, 100], ['m900', NOW, '(31.00)'], ['M205', 'SEP-26', '0.004'], ['M333', NOW, 5], ['M205', NOW, None])
        out = self.op('balance-file', side='debit')
        self.assertEqual((out['kept'], out['same'], out['unknown'], out['refused'], out['months'], out['name']), (3, 0, ['M333'], [], [NOW], 'balances.xlsx'))
        self.assertEqual(self.rows(), {'M164': ('agrees', '100.00', '0.00'), 'M205': ('agrees', '0.00', '0.00'), 'M900': ('differs', '-31.00', '-1.00')})
        self.assertEqual(self.op('balance-paste', text='Sub Nominal\tClosing balance\nM900\t-30', month=NOW)['kept'], 1)
        self.assertEqual(self.op('balance-paste', text='M900\t2026-09\t-30.00\nM164\t2026-10\t1,250.5')['same'], 1)
        self.assertEqual(self.rows()['M900'], ('agrees', '-30.00', '0.00'))
        self.assertEqual([r['later'] for r in self.op('balance-list')['rows']], [['2026-10'], [], []])
        self.assertEqual([r[4:] for r in self.op('balance-list')['log'][:3]], [['pasted', self.bridge._actor]] * 2 + [['balances.xlsx', self.bridge._actor]])
        self.assertEqual([x['kind'] for x in self.op('originals')], ['OF balances', 'OF'])

    def test_what_is_refused(self):
        for q, why in ((dict(text='A\tB\n1\t2'), 'needs the columns'), (dict(text='Subnominal\tBalance\nM164\t5'), 'no column Month'), (dict(text='M164\t2026-09\tx'), 'is not an amount'),
                       (dict(text='M164\t2026-09\t1\nM164\t2026-09\t2'), 'listed twice'), (dict(text='Subnominal\tMonth\tBalance\nM164\t2026-19\t2'), 'Row 2')):
            self.refused(why, 'balance-paste', **q)
        self.refused('at most 2 decimals', 'balance-save', items=json.dumps([dict(sub='M164', period=NOW, aed='1.005')]))
        self.assertEqual(self.sql('SELECT count(*) FROM of_balance'), [(0,)])

    def test_the_template(self):
        dest = self.home.parent / (self.home.name + '-t.xlsx')
        self.addCleanup(dest.unlink)
        self.picks(dest)
        self.assertEqual(self.op('balance-template', side='credit')['rows'], 1)
        self.assertEqual(self.op('balance-template')['rows'], 3)
        rows = [[c.value for c in r] for r in load_workbook(dest)['Balances'].iter_rows()]
        self.assertEqual(rows[1], ['M164', NOW, None, 'Debit', None, '2026-08'])
        self.assertEqual(rows[3][3:5], ['Credit', 'M164'])

    def draft(self, *subs):
        self.table('OF', NOW, [self.of('Spreadsheet', '100', sub=s, doc='1') for s in subs])
        self.table('OF', '2026-10', [self.of('Spreadsheet', '7', '2026-10', sub=s, doc='2') for s in subs])
        for s in subs:
            if s != 'M900':
                for m in (NOW, '2026-10'):
                    self.put('SLP', m, b'', '.txt') if False else None
        return self.op('generate', subs=','.join(subs), periods=f'{NOW},2026-10')['run']

    def test_a_month_is_released_only_with_its_balance(self):
        run = self.draft('M900')
        table = lambda: [(r['period'], r['state'], r['expected'], r['balance'], r['off']) for r in self.op('release-options', run=run)]
        self.assertEqual(table(), [(NOW, 'balance', '100.00', None, None)])
        self.refused('Load the OF balance of M900 for Sep 2026 first', 'pool-release', run=run, sub='M900', period=NOW, confirmed='yes', closing='100')
        self.op('balance-paste', text='M900\t2026-09\t100.01\nM900\t2026-10\t107')
        self.assertEqual(table(), [(NOW, 'differs', '100.00', '100.01', '0.01')])
        self.refused('is 100.00, and the OF balance loaded is 100.01', 'pool-release', run=run, sub='M900', period=NOW, confirmed='yes')
        self.op('balance-save', items=json.dumps([dict(sub='M900', period=NOW, aed='100')]))
        self.assertEqual(table(), [(NOW, 'ready', '100.00', '100.00', '0.00'), ('2026-10', 'ready', '107.00', '107.00', '0.00')])
        out = self.op('pool-release', run=run, scopes=json.dumps([['M900', NOW], ['M900', '2026-10']]), confirmed='yes')
        self.assertEqual([r[:3] for r in out['released']], [['M900', NOW, True], ['M900', '2026-10', True]])
        self.assertEqual(self.sql("SELECT last,balance FROM scope WHERE sub='M900'"), [('2026-10', '107.00')])
        said = self.op('balance-paste', text='M900\t2026-10\t108\nM900\t2026-09\t100')
        self.assertEqual((said['kept'], said['same'], said['refused']), (0, 1, [['M900', '2026-10', '107.00', '108.00']]))
