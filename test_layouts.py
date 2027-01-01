"""Layouts of the Exception Pool: what they hold, whose they are, which one counts, and the Excel file and the list by them."""
import json
import unittest
from contextlib import closing

from openpyxl import load_workbook

import layouts
import lookup
import offsets
import pool
from testkit import App, Home

ANA, BOB = 'DOMAIN\\ana', 'DOMAIN\\bob'
SPEC = dict(columns=[['doc', 'Ticket'], ['aed', 'Amount'], ['remarks', '']], registers='none')


class Kept(Home):
    def save(self, spec=None, who=ANA, admin=False, **q):
        return layouts.save(self.home, dict(dict(kind='excel', name='Mine', spec=json.dumps(spec or SPEC)), **q), who, admin)['layout']

    def now(self, who, kind='excel'):
        with closing(offsets.connect(self.home)) as c: x = layouts.chosen(c, kind, who); return x and x['name']

    def test_whose_it_is_and_which_counts(self):
        a = self.save(use='me'); self.assertEqual((self.now(ANA), self.now(BOB), layouts.listing(self.home, 'excel', BOB)['rows']), ('Mine', None, []))
        with self.assertRaisesRegex(ValueError, 'not there'): layouts.use(self.home, dict(kind='excel', layout=a), BOB, False)
        with self.assertRaisesRegex(ValueError, 'Only an administrator'): layouts.use(self.home, dict(kind='excel', layout=a, use='all'), ANA, False)
        self.save(id=a, shared='1'); r = layouts.listing(self.home, 'excel', BOB)['rows'][0]; self.assertEqual((r['mine'], r['shared'], self.now(BOB)), (False, True, None))
        with self.assertRaisesRegex(ValueError, 'Only who made'): self.save(id=a, who=BOB)
        with self.assertRaisesRegex(ValueError, 'Only who made'): layouts.remove(self.home, a, BOB, False)
        all_ = self.save(name='Office', who='boss', admin=True, use='all'); self.assertEqual((self.now(BOB), self.now(ANA)), ('Office', 'Mine'))
        layouts.use(self.home, dict(kind='excel', layout=0), BOB, False); self.assertIsNone(self.now(BOB)); layouts.use(self.home, dict(kind='excel', layout=''), BOB, False); self.assertEqual(self.now(BOB), 'Office')
        layouts.use(self.home, dict(kind='excel', layout=a), BOB, False); self.assertEqual(self.now('other\\BOB'), 'Mine'); layouts.remove(self.home, a, ANA, False); self.assertEqual((self.now(ANA), self.now(BOB)), ('Office', 'Office')); layouts.remove(self.home, all_, 'boss', True); self.assertIsNone(self.now(BOB))

    def test_what_is_refused(self):
        for spec, why in ((dict(columns=[]), 'at least one'), (dict(columns=[['nothing', '']]), 'not known'), (dict(columns=[['doc', ''], ['doc', '']]), 'there twice'), (dict(columns=[['doc', 'x' * 61]]), 'at most 60'), (dict(columns=[['doc', 'Line id'], ['uid', '']]), 'Two columns'), (dict(columns=[['doc', '']], registers='x'), 'where the values')):
            with self.assertRaisesRegex(ValueError, why): self.save(spec)
        with self.assertRaisesRegex(ValueError, 'name'): self.save(name=' ')
        self.save()
        with self.assertRaisesRegex(ValueError, 'already'): self.save(name='mine')
        self.assertEqual(layouts.clean('screen', dict(columns=[['doc', 'Document number']], filters=['doc', 'comment', 'x', 'doc'])), dict(columns=[['doc', '']], filters=['doc', 'comment']))


class Files(Home):
    def setUp(self):
        super().setUp(); self.scope('M164')
        for n, comment in enumerate(('sent', '', 'sent again'), 1):
            uid = self.item(f'285800000{n}', f'{n}0.00', ccy='USD', fc=f'{n}', inv=f'I{n}', tag='Sale' if n % 2 else 'Refund', period='2026-08')
            with closing(offsets.connect(self.home)) as c, c: c.execute('UPDATE item SET comment=? WHERE line_uid=?', (comment, uid))

    def book(self, spec=None, **q):
        path = self.home / 'p.xlsx'; offsets.export_data(self.home, 'pool', 'M164', '', path, hide=(), layout=dict(name='Mine', spec=layouts.clean('excel', spec)) if spec else None, **q); return load_workbook(path)

    def test_the_warning_is_always_on_top(self):
        w = self.book(); ws = w['Exception Pool']; self.assertEqual((ws['A1'].value, ws['A2'].value, ws.freeze_panes, ws.auto_filter.ref.startswith('A2:')), (layouts.WARNING, 'Item ID', 'A3', True)); self.assertEqual([c.value for c in ws[3]][3], 2858000001); self.assertIn('Registers computed', [c.value for c in ws[2]])
        self.assertIn(layouts.WARNING, [c.value for row in w['Report'].iter_rows() for c in row]); self.assertEqual(self.book(SPEC)['Exception Pool']['A1'].value, layouts.WARNING)
        self.assertEqual(lookup.read_file(self.home / 'p.xlsx', 'Exception Pool')['headers'], ['Ticket', 'Amount', 'Final remarks'])  # read back, the line above the headings is passed over

    def test_columns_order_headings_and_registers(self):
        rows = lambda ws: [[c.value for c in r] for r in ws.iter_rows(min_row=2, max_col=3)]; self.assertEqual(rows(self.book(SPEC)['Exception Pool']), [['Ticket', 'Amount', 'Final remarks'], [2858000001, 10, None], [2858000002, 20, None], [2858000003, 30, None]])
        w = self.book(dict(SPEC, columns=[['aed', ''], ['age', ''], ['id', 'No']], registers='beside', values=[['raf', 'RAF value'], ['next', '']])); self.assertEqual([c.value for c in w['Exception Pool'][2]][:5], ['Accounted AED', 'Age', 'No', 'RAF value', 'Conjunction ticket']); self.assertIsInstance(w['Exception Pool']['C3'].value, int); self.assertIn('month', w['Exception Pool']['B3'].value)
        w = self.book(dict(SPEC, registers='sheet')); ws = w['Registers and conjunction']; self.assertEqual(([c.value for c in ws[2]][:4], ws['A1'].value, ws.max_row), (['Subnominal', 'Ticket', 'Line ID', 'Amount'], layouts.WARNING, 5)); self.assertEqual(len([c for c in ws[2] if c.value]), 4 + len(layouts.registers({'others'}))); self.assertNotIn('Registers and conjunction', self.book(SPEC).sheetnames)

    def test_fixed_texts(self):
        spec = dict(columns=[['text', 'Team', "Ana's desk"], ['doc', ''], ['text', 'Checked by', ''], ['aed', 'Amount'], ['text', 'Amount FC', '0123']], registers='none'); kept = layouts.clean('excel', spec)
        self.assertEqual((kept['columns'], kept['texts']), ([['doc', ''], ['aed', 'Amount']], [[0, 'Team', "Ana's desk"], [2, 'Checked by', ''], [4, 'Amount FC', '0123']])); self.assertEqual(layouts.ordered(kept), spec['columns'])  # an earlier version reads the columns alone
        ws = self.book(spec)['Exception Pool']; self.assertEqual([[c.value for c in r] for r in ws.iter_rows(min_row=2, max_row=3, max_col=5)], [['Team', 'Document', 'Checked by', 'Amount', 'Amount FC'], ["Ana's desk", 2858000001, None, 10, '0123']])
        ident = layouts.save(self.home, dict(kind='excel', name='T', spec=json.dumps(spec)), ANA, False)['layout']; self.assertEqual([x['spec']['columns'] for x in layouts.listing(self.home, 'excel', ANA)['rows'] if x['id'] == ident], [spec['columns']])
        for bad, why in (([['text', '', 'x'], ['doc', '']], 'needs a heading'), ([['text', 'A', 'x' * 251], ['doc', '']], 'at most 250'), ([['text', 'Document', 'x'], ['doc', '']], 'Two columns'), ([['text', 'A', 'x']], 'at least one'), ([['doc', ''], *([['text', f'T{n}', ''] for n in range(21)])], 'At most 20')):
            with self.assertRaisesRegex(ValueError, why): layouts.clean('excel', dict(columns=bad))
        with self.assertRaisesRegex(ValueError, 'Only the Excel'): layouts.clean('screen', dict(columns=[['doc', ''], ['text', 'A', '']]))

    def test_filters(self):
        docs = lambda **f: [r[0].value for r in self.book(SPEC, filters=f)['Exception Pool'].iter_rows(min_row=3)]
        self.assertEqual((docs(comment='sent'), docs(comment='sent', tag='refund'), docs(inv='I2'), docs(aed='30'), docs()), ([2858000001, 2858000003], [], [2858000002], [2858000003], [2858000001, 2858000002, 2858000003]))
        r = pool.list_rows(self.home, 'M164', pending=False, filters=dict(comment='again')); self.assertEqual((r['total'], r['aed']), (1, '30.00'))
        with self.assertRaisesRegex(ValueError, 'listed columns'): pool.list_rows(self.home, 'M164', pending=False, filters=dict(nothing='x'))


class Screen(App):
    def test_through_the_app(self):
        self.scope('M164'); self.item('1', '5.00', inv='A9'); self.item('2', '6.00'); self.picks(self.home / 'x.xlsx'); n = self.op('pool-layout-save', kind='excel', name='Short', spec=json.dumps(SPEC), use='me')['layout']; head = lambda: [c.value for c in load_workbook(self.home / 'x.xlsx')['Exception Pool'][2]][:3]
        self.op('export-pool'); self.assertEqual(head(), ['Ticket', 'Amount', 'Final remarks']); self.op('export-pool', layout='0'); self.assertEqual(head(), ['Item ID', 'Subnominal', 'Period']); self.op('export-pool', layout=str(n), more=json.dumps(dict(inv='A9'))); self.assertEqual(load_workbook(self.home / 'x.xlsx')['Exception Pool'].max_row, 3)
        self.assertEqual(self.op('pool-list', more='{"inv":"a9"}')['total'], 1); self.assertEqual(self.op('pool-layout-list', kind='excel')['now'], n); self.op('pool-layout-use', kind='excel', layout='0'); self.assertEqual(self.op('pool-layout-list', kind='excel')['now'], 0); self.op('pool-layout-remove', layout=n)


if __name__ == '__main__':
    unittest.main()
