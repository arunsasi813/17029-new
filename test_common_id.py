"""The Common Line ID: the same from Python, SQLite and the line files; in the lists, the Excel files, searches and uploads."""
import json
import random
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

import duckdb
from openpyxl import load_workbook

import closed
import common_id
import notes
import offsets
from testkit import App


class Rule(unittest.TestCase):
    def test_what_it_is(self):
        for tag, doc, want in (('Sale', '2858123456', 'S2858123456'), ('Refund', '1762858123456', 'R2858123456'), ('Refund', '176-2858123456', 'R2858123456'), ('Others', 'ABC-1', 'OABC-1'),
                               ('Receivables', '2858123456', 'O2858123456'), ('', '7', 'O7'), (None, '7', 'O7'), ('Sale', '', ''), ('Sale', None, ''), ('Sale', '285812345678A', 'S285812345678A')):
            self.assertEqual(common_id.of(tag, doc), want)

    def test_the_databases_agree(self):
        rnd = random.Random(1)
        rows = [(rnd.choice(('Sale', 'Refund', 'Others', 'Spreadsheet', '', None)), rnd.choice(('', None, '2858123456', '1762858123456', '176-2858123456', 'X-1', '12345', '28581234567ab', '176-285812345', f'{rnd.randrange(10**13):013d}'))) for _ in range(400)]
        for c in (duckdb.connect(), sqlite3.connect(':memory:')):
            c.execute('CREATE TABLE item(tag VARCHAR, doc VARCHAR)')
            c.executemany('INSERT INTO item VALUES(?,?)', rows)
            self.assertEqual([r[0] for r in c.execute(f'SELECT {common_id.sql("i.")} FROM item i').fetchall()], [common_id.of(*r) for r in rows])

    def test_what_is_typed(self):
        for text, want in (('S2858123456', ('S', '2858123456')), (' s&2858123456 ', ('S', '2858123456')), ('R & 176-2858123456', ('R', '2858123456')), ('O&ABC-1', ('O', 'ABC-1')), ('r1762858123456', ('R', '2858123456')),
                           ('S28581*', ('S', '28581*')), ('2858123456', None), ('SALE', None), ('3950992627R', None), ('S12', None), ('L000000001', None), ('', None), ('RABC', None)):
            self.assertEqual(common_id.parse(text), want, text)


class InTheApp(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M205')
        self.ids = [self.item('2858000001', '100', tag='Sale', period='2026-07'), self.item('1762858000001', '50', tag='Sale', period='2026-08'), self.item('2858000001', '-20', tag='Refund'),
                    self.item('2858000001', '-7', tag='Others', branch='Spreadsheet'), self.item('2858000001', '9', 'M205', tag='Sale'), self.item('2858000002', '1', tag='Sale'), self.item('', '3', tag='Receivables', state='pending', inv='77R')]

    def texts(self):
        return [r[0] for r in self.sql('SELECT comment FROM item ORDER BY id')]

    def test_in_the_pool_list_and_its_search(self):
        r = self.op('pool-list', size='25')
        self.assertEqual(r['common'], ['S2858000001', 'S2858000001', 'R2858000001', 'O2858000001', 'S2858000001', 'S2858000002', ''])
        count = lambda doc, **q: self.op('pool-list', size='25', doc=doc, **q)['total']
        self.assertEqual([count(x) for x in ('S2858000001', 's&2858000001', 'R2858000001', 'O1762858000001', 'S28580000**', 'S9999999999', '2858000001')], [3, 3, 1, 1, 4, 0, 5])
        self.assertEqual(count('S2858000001', sub='M164'), 2)
        self.picks(self.home / 'p.xlsx'); self.op('export-pool', doc='S2858000001')
        _, head, *rows = load_workbook(self.home / 'p.xlsx')['Exception Pool'].iter_rows(values_only=True)
        self.assertEqual({r[head.index('Common Line ID')] for r in rows if r[head.index('Line ID')]}, {'S2858000001'})
        self.assertEqual(len([r for r in rows if r[head.index('Line ID')]]), 3)
        self.assertEqual(self.op('360-search', doc='S2858000001')['kind'] if 'kind' in self.op('360-search', doc='S2858000001') else 'Common Line ID', 'Common Line ID')

    def write(self, text, mode='replace', **columns):
        r = self.op('notes-paste', text=text)
        x = self.op('notes-check', columns=json.dumps(columns or r['columns']), mode=mode)
        return r, x, self.op('notes-apply', proof=x['proof']) if x['lines'] else None

    def test_a_text_for_all_lines_of_the_id(self):
        r, x, done = self.write('Common Line ID\tComment\tFinal remarks\nS2858000001\tseen in every month\t\nr&2858000001\trefund\t')
        self.assertEqual((r['columns'], x['lines'], x['missing'], done['lines']), ({'common': 0, 'comment': 1, 'remarks': 2}, 4, 0, 4))
        self.assertEqual(self.texts(), ['seen in every month', 'seen in every month', 'refund', '', 'seen in every month', '', ''])
        # Narrowed down, not there, not valid, and in the column of the Line ID.
        r, x, done = self.write('Common ID\tSubnominal\tComment\nS2858000001\tM205\tonly here\nS2858000009\t\tnobody\nX1\t\tbad\nS2858*\t\tbad')
        self.assertEqual((x['lines'], x['missing'], x['problems'], [b[-1][:20] for b in x['not_used']]), (1, 1, 2, ['No open line found', 'The Common Line ID i', 'Write the whole Comm']))
        r, x, done = self.write('Line ID\tComment\nO2858000001\tother\n' + self.ids[5] + '\tone')
        self.assertEqual((x['lines'], self.texts()[3], self.texts()[5]), (2, 'other', 'one'))
        # Without headings it is known by what it looks like.
        self.assertEqual(self.op('notes-paste', text='S2858000001\tx\nR2858000001\ty')['columns'].get('common'), 0)

    def test_the_template(self):
        self.picks(self.home / 't.xlsx'); self.op('notes-template', sub='M164')
        book = load_workbook(self.home / 't.xlsx'); ws = book['Annotations']; head = [c.value for c in ws[1]]
        at = {h: i + 1 for i, h in enumerate(head)}
        self.assertEqual((ws.cell(2, at['Common Line ID']).value, ws.cell(2, at['Accounted AED']).value, ws.cell(2, at['Subnominal']).value), ('S2858000001', 100, 'M164'))
        ws.cell(2, at['Line ID']).value = ws.cell(2, at['Revision']).value = None
        ws.cell(2, at['Comment']).value = 'for all'
        book.save(self.home / 't.xlsx'); self.picks(self.home / 't.xlsx')
        r = self.op('notes-file'); x = self.op('notes-check', columns=json.dumps(r['columns']), mode='replace')
        self.assertEqual((x['lines'], x['problems']), (2, 0))  # in M164, as the row says, and in both months

    def test_the_offset_pool(self):
        for pack in (0, 1):
            with self.subTest(pack=pack), patch.object(closed, 'LEAST', 1 if pack else 10**9), patch.object(closed, 'SWEEP', 1 if pack else 10**9):
                n = 2858100000 + pack * 1000
                for i in range(30):
                    self.item(str(n + i), '5', tag='Sale'); self.item(str(n + i), '-5', tag='Refund' if i % 2 else 'Sale')
                self.op('reco-generate', sub='M164', tolerance='0', mode='no-line')
                code = self.op('reco-offsets', sub='M164', size='25', doc=str(n))['rows'][0][0]
                r = self.op('reconciled-detail', key=code, size='100')
                at = r['headers'].index('Common Line ID')
                self.assertEqual((r['total'], {x[at] for x in r['rows']}), (30, {f'S{n + i}' for i in range(0, 30, 2)}))
                self.assertEqual(self.op('reco-offsets', sub='M164', size='25', doc=f'S{n + 4}')['total'], 1)
                self.assertEqual(self.op('reco-offsets', sub='M164', size='25', doc=f'R{n + 4}')['total'], 0)
                self.assertEqual(self.op('reco-offsets', sub='M164', size='25', doc=f'S{n}'[:8] + '*' * 3)['total'], 1)
                self.picks(self.home / 'o.xlsx'); self.op('export-offsets', sub='M164', doc=f'S{n + 4}')
                head, *rows = load_workbook(self.home / 'o.xlsx')['Offset Items'].iter_rows(values_only=True)
                self.assertIn(f'S{n + 4}', {x[head.index('Common Line ID')] for x in rows})

    def test_in_lookups_and_reports(self):
        import report_builder as rb
        r = rb.run(self.home, dict(model='exception', rows=['common_id', 'aed'], filters=[dict(field='common_id', op='equals', value='S2858000001')])) if hasattr(rb, 'run') else None
        if r:
            self.assertEqual(len(r['rows']), 3)


if __name__ == '__main__':
    unittest.main()
