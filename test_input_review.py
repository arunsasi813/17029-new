"""Input File Review: formulas as in Excel, the comparisons made of them, several files together, and the comparisons a workspace keeps."""
import io
import json
import random
import re
import unittest
from contextlib import closing
from decimal import Decimal as D, ROUND_HALF_UP
from unittest.mock import patch

from openpyxl import load_workbook

import datastore
import engine as e
import input_review as ir
import review_formula as rf
import workspace
from testkit import App, Home, MONTH

FX = 'PGE Exchange Rate JV'
WORDS = dict(SUB='M164', ACCOUNT='17029-164', PERIOD=MONTH)


# ---- the formulas ------------------------------------------------------------------------------------

class Formulas(unittest.TestCase):
    ROWS = (('PGE Invoice', '100.00', '0101'), (FX, '-40.5', '0102'), ('PAX Level2', '7', '101'), ('', 'x', 'A%b'), ('pge other', '(12.25)', ''), ('PGE*', '1,000.10', ' 7 '))

    @classmethod
    def setUpClass(cls):
        cls.db = datastore.duck()
        cls.addClassCleanup(cls.db.close)
        for m in rf.MACROS:
            cls.db.execute(m)
        cls.db.execute('CREATE TABLE SLP(c0 VARCHAR,c1 VARCHAR,c2 VARCHAR,m0 DECIMAL(28,8))')
        cls.db.executemany('INSERT INTO SLP VALUES(?,?,?,?)', [(*r, None if r[1] == 'x' else D(1)) for r in cls.ROWS])
        cls.columns = rf.Columns({'SLP': {'JV Source': ('c0', False), 'Amount': ('c1', False), 'Ref': ('c2', False), 'One': ('m0', True)}, 'OF': {'Amount': ('c1', False), 'Batch Source': ('c0', False)}})

    def value(self, text):
        t = rf.Total(text, self.columns, WORDS)
        v = self.db.execute('SELECT ' + t.sql(lambda s: f'(SELECT {s.sql()} FROM {s.table})')).fetchone()[0]
        return None if v is None else v.normalize() + 0

    def test_values(self):
        for text, want in (
                ('=SUM(SLP[Amount])', '1054.35'), ('SUMIFS(SLP[Amount],[JV Source],"PGE*")', '1047.35'), ('SUMIFS(SLP[Amount]; SLP[JV Source]; "<>pge invoice")*2-1', '1907.7'), ('-SUMIF(SLP[Ref],"101",SLP[Amount])', '-107'),
                ('SUMIF(SLP[Ref],"0101",SLP[Amount])', '100'), ('SUMIF(SLP[Ref],101,SLP[Amount])', '107'), ('SUMIF(SLP[Amount],">0")', '1107.1'), ('SUMPRODUCT((SLP[JV Source]="PGE Invoice")*SLP[Amount])', '100'),
                ('SUMPRODUCT(SLP[Amount], SLP[One])', '1054.35'), ('SUM(IF(LEFT(SLP[Ref],2)="01",SLP[Amount],0))/4', '14.875'), ('SUM(IF(SLP[JV Source]="",1,0))', '1'), ('SUM(SLP[Amount]*2, SLP[One])', '2113.7'),
                ('COUNTIFS(SLP[Amount],">0")', '3'), ('COUNTIFS(SLP[Amount],"<=-12.25")', '2'), ('COUNTIFS(SLP[Ref],"a%*")', '1'), ('COUNTIFS(SLP[Ref],"A?B")', '1'), ('COUNTIFS(SLP[JV Source],"PGE~*")', '1'), ('COUNTIFS(SLP[JV Source],"")', '1'),
                ('COUNTIFS(SLP[JV Source],"<>")', '5'), ('COUNTIFS(SLP[JV Source],"<>PGE*")', '2'), ('COUNTIFS(SLP[Amount],1000.1)', '1'), ('COUNTIFS(SLP[Amount],"1,000.10")', '1'), ('COUNTA(SLP[JV Source])', '5'), ('COUNT(SLP[Amount])', '5'),
                ('ROUND(SUM(SLP[Amount])/3,2)', '351.45'), ('ROUND(0.125+COUNT(SLP[One])*0,2)', '.13'), ('ROUND(-0.125+COUNT(SLP[One])*0,2)', '-.13'), ('MAX(SUM(SLP[Amount]),5000)', '5000'), ('MIN(SUM(SLP[Amount]),5000)', '1054.35'), ('ABS(-SUM(SLP[Amount]))', '1054.35'),
                ('IF(SUM(SLP[Amount])>0,SUM(SLP[Amount]),0)', '1054.35'), ('IF(SUM(SLP[Amount])<0,1)', '0'), ('50%*SUM(SLP[Amount])', '527.175'), ('SUMIFS(SLP[Amount],SLP[Ref],"01"&"01")', '100'), ('SUM(SLP[@Amount])', '1054.35'), ('1-2-3+COUNT(SLP[One])', '1'), ('-2*-3+COUNT(SLP[One])*0', '6'),
                ('SUM(IF(ISNUMBER(SEARCH("invoice",SLP[JV Source])),SLP[Amount],0))', '100'), ('SUM(IF(AND(SLP[Amount]>0,NOT(SLP[Ref]="101")),1,0))', '2'), ('SUM(IF(OR(SLP[Ref]="101",SLP[Ref]="0102"),1,0))', '2'), ('SUM(LEN(TRIM(SLP[Ref])))', '15'),
                ('SUM(VALUE(MID(SLP[Ref],2,3)))', '211'), ('SUM(IF(SUBSTITUTE(UPPER(SLP[JV Source])," ","")="PGEINVOICE",1,0))', '1'), ('SUM(IF(ISBLANK(SLP[JV Source]),SLP[One],0))', '0'), ('COUNTIFS(SLP[Ref],SUB)', '0'), ('SUM(IF(SLP[JV Source]&"-"&SLP[Ref]="PAX Level2-101",1,0))', '1'),
                ('SUM(IF(SLP[Amount]=100,1,0))', '1'), ('SUM(IF(SLP[Amount]<>100,1,0))', '5'), ('SUM(IF(SLP[Ref]>"0101",1,0))', '3'), ('SUM(IF(RIGHT(SLP[Ref])="2",1,0))', '1'), ('SUM(IF(TRUE,1,0))+SUM(SLP[One])', None)):
            with self.subTest(text):
                if want is None:
                    with self.assertRaises(rf.Wrong):
                        self.value(text)
                else:
                    self.assertEqual(self.value(text), D(want))
        self.assertIsNone(self.value('SUM(SLP[Amount])/(COUNT(SLP[One])-5)'))
        self.assertEqual(self.value('SUM(SLP[Amount])−SUMIF(SLP[JV Source],“PGE Invoice”,SLP[Amount])'), D('954.35'))  # as mail and Word write them

    def test_what_is_wrong_is_said(self):
        for text, why, at in (
                ('', 'Enter a formula', 0), ('=', 'Enter a formula', 0), ('SUM(SLP[Amount]', r'SUM\( is not closed', 15), ('SUM(SLP[Amont])', 'Is "Amount" meant', 4), ('SUM([Amount])', 'is in SLP and OF', 4), ('SUM([Nothing])', 'No file has a column', 4),
                ('SLP[Amount]', r'stands for many lines.*SUM\(SLP\[Amount\]\)', 0), ('SUM(1)', 'reads no column', 0), ('1+1', 'reads no file', 0), ('SUMIFS(SLP[Amount],SLP[Ref])', 'pairs of a column', 0), ('SUMM(SLP[Amount])', 'Is SUM meant', 0),
                ('SUM(SLP[Amount])+', 'ends too early', 17), ('SUM(LG[x])', 'none of the files', 4), ('"a', 'not closed', 0), ('SUM(SLP[Amount', 'not closed', 7), ('SUM(SLP[Amount]) SUM(SLP[Amount])', 'Something is missing before this', 17), ('SUM(SUM(SLP[Amount]))', 'inside another sum', 4),
                ('SLP', 'Say which column', 0), ('SUM(SLP[Amount]+OF[Amount])', 'one file only', 16), ('LEFT(SLP[Ref],1)', 'works on single lines', 0), ('SUMIFS(SLP[Amount],SLP[Ref],SLP[JV Source])', 'text in double quotes', 28), ('SUM(SLP[Amount]^2)', 'Powers', 15), ('SUM(SLP[Amount]))', 'One \\) too many', 16),
                ('SUM()', 'takes 1 to 30|takes 1', 0), ('IF(SUM(SLP[Amount]),1,2)', 'Compare two amounts', 3), ('ROUND(SUM(SLP[Amount]),x)', '"X" is not known', 23), ('ROUND(SUM(SLP[Amount]),9)', '0 to 8', 23), ("SUMIF(SLP[Ref],'a',SLP[Amount])", 'double quotes', 15), ('SUM(SLP[])', 'Name the column', 4),
                ('SUM(,SLP[Amount])', 'before the comma', 4), ('x' * 5000, '4,000 characters', 0), ('-' * 100 + 'SUM(SLP[Amount])', 'nested too deeply', 60), ('SUM(SLP[Amount]) & "x"', 'An amount is expected', 17), ('hello', '"HELLO" is not known', 0), ('SUM(SLP[Amount]) + #', '"#" is not understood', 19)):
            with self.subTest(text[:60]), self.assertRaisesRegex(rf.Wrong, why) as got:
                rf.Total(text, self.columns, WORDS)
            self.assertEqual(got.exception.at, at, text[:60])
        for text in ('(' * 3000 + '1', 'ABS(' * 900, '1+' * 1500 + 'SUM(SLP[Amount])'):
            with self.assertRaises(rf.Wrong):
                rf.Total(text, self.columns, WORDS)
        self.assertEqual(self.value('+'.join(['SUM(SLP[One])'] * 100)), 500)

    def test_a_text_is_never_sql(self):
        for text in ("SUMIFS(SLP[Amount],SLP[Ref],\"'); DROP TABLE SLP; --\")", 'SUM(IF(SLP[Ref]="\'\' OR 1=1",SLP[Amount],0))', 'COUNTIFS(SLP[Ref],"\\*")', 'COUNTIFS(SLP[Ref],"_0_*")'):
            self.assertEqual(self.value(text), 0, text)
        with self.assertRaises(rf.Wrong):
            rf.Total('SUM(SLP[c1) FROM SLP; --])', self.columns, WORDS)

    def test_what_a_line_counts_with_and_what_is_lost(self):
        t = rf.Total('SUMIFS(SLP[Amount],SLP[JV Source],"PGE*") - 2*SUM(SLP[Amount]) + SUM(SLP[One])/4', self.columns, WORDS)
        self.assertEqual([s.times for s in t.sums], [1, -2, D('.25')])
        self.assertEqual([self.db.execute(f'SELECT count(*) FILTER (WHERE {s.lines()}),count(*) FILTER (WHERE {s.lost()}) FROM SLP').fetchone() for s in t.sums], [(4, 0), (6, 1), (6, 1)])
        self.assertEqual([s.times for s in rf.Total('MAX(SUM(SLP[Amount]),0)', self.columns, WORDS).sums], [None])
        self.assertEqual(rf.Total('SUM(SLP[Amount]) + SUM(OF[Amount])', self.columns, WORDS).tables, ['SLP', 'OF'])

    def test_what_lines_are_matched_by(self):
        k = rf.Keys('SLP[Ref], LEFT(SLP[JV Source],3) & "x"', self.columns, WORDS)
        self.assertEqual(([h for h, _ in k.cells], k.table), (['Ref', 'LEFT(SLP[JV Source],3) & "x"'], 'SLP'))
        self.assertEqual(self.db.execute(f"SELECT {k.cells[1][1]} FROM SLP LIMIT 1").fetchone()[0], 'PGEX')
        for text, why in (('SLP[Ref], OF[Batch Source]', 'columns of one file'), ('"x"', 'Name a column'), ('SLP[Ref] SLP[Ref]', 'comma between')):
            with self.assertRaisesRegex(rf.Wrong, why):
                rf.Keys(text, self.columns, WORDS)

    def test_at_random_against_plain_python(self):
        rnd = random.Random(11)
        number = lambda t: (lambda v: D(v) if re.fullmatch(r'[+-]?(\d+(\.\d*)?|\.\d+)', v) else -D(v[1:-1]) if re.fullmatch(r'\((\d+(\.\d*)?|\.\d+)\)', v) else None)(t.replace(',', '').replace(' ', ''))
        low = lambda t: t.casefold()
        cols = {'JV Source': 0, 'Amount': 1, 'Ref': 2}

        def condition():
            """(formula of a criterion, whether a cell meets it)"""
            kind = rnd.choice(('text', 'not', 'like', 'more', 'blank', 'number'))
            if kind in ('text', 'not'):
                v = rnd.choice(('PGE Invoice', 'pax level2', '0101', FX, 'nothing'))
                return (f'"{v}"', lambda c: low(c) == low(v)) if kind == 'text' else (f'"<>{v}"', lambda c: low(c) != low(v))
            if kind == 'like':
                return '"pge*"', lambda c: low(c).startswith('pge')
            if kind == 'more':
                n, op = D(rnd.choice(('0', '7', '-40.5', '100'))), rnd.choice(('>', '<', '>=', '<='))
                test = {'>': lambda a: a > n, '<': lambda a: a < n, '>=': lambda a: a >= n, '<=': lambda a: a <= n}[op]
                return f'"{op}{n}"', lambda c: number(c) is not None and test(number(c))
            if kind == 'blank':
                return rnd.choice((('""', lambda c: c == ''), ('"<>"', lambda c: c != '')))
            return '101', lambda c: number(c) == 101

        def total(deep):
            """(formula, its value)"""
            kind = rnd.choice(('ifs', 'ifs', 'sum', 'if', 'count', 'plus', 'minus', 'times')) if deep else 'ifs'
            if kind in ('plus', 'minus'):
                (a, x), (b, y) = total(deep - 1), total(deep - 1)
                return (f'({a} + {b})', x + y) if kind == 'plus' else (f'{a} - ({b})', x - y)
            if kind == 'times':
                n, (a, x) = rnd.choice((2, D('0.5'), -1)), total(deep - 1)
                return f'{n} * ({a})', x * n
            if kind == 'sum':
                return 'SUM(SLP[Amount])', sum(number(r[1]) or 0 for r in self.ROWS)
            tests = [(rnd.choice([*cols]), *condition()) for _ in range(rnd.randrange(1, 3))]
            met = [r for r in self.ROWS if all(t(r[cols[c]]) for c, _, t in tests)]
            said = ', '.join(f'SLP[{c}], {x}' for c, x, _ in tests)
            if kind == 'count':
                return f'COUNTIFS({said})', D(len(met))
            if kind == 'if':
                c, x, t = tests[0]
                v = rnd.choice(('PGE Invoice', '0101', ''))
                return f'SUM(IF(SLP[{c}]="{v}", SLP[Amount], 1))', sum((number(r[1]) or 0) if low(r[cols[c]]) == low(v) else 1 for r in self.ROWS)
            return f'SUMIFS(SLP[Amount], {said})', sum(number(r[1]) or 0 for r in met)
        for _ in range(400):
            text, want = total(3)
            self.assertEqual(self.value(text), D(want), text)


# ---- the comparisons ---------------------------------------------------------------------------------

class Files(Home):
    def setUp(self):
        super().setUp()
        self.desk = ir.Desk(self.home / 'desk')

    def load(self, of=(), slp=(), ccd=(), exchange=None):
        """Registers files; slp and ccd: a list of rows for each file."""
        self.q = dict(sub='M164', period=MONTH)
        if of:
            self.q['of'] = str(self.table('OF', MONTH, of)['id'])
        self.q['slp'] = ','.join(str(self.table('SLP', MONTH, rows)['id']) for rows in slp)
        self.q['ccd'] = ','.join(str(self.ccd_file(rows, i)['id']) for i, rows in enumerate(ccd))
        if exchange is not None:
            self.q['exchange'] = str(self.exchange(MONTH, exchange)['id'])

    def ccd_file(self, rows, i):
        """The first two are of the same month: an official and an interim file."""
        text = '\n'.join(['|'.join(rows[0])] + ['|'.join(r.values()) for r in rows])
        return e.upload(self.home, 'CCD', 'interim' if i == 1 else 'official', MONTH if i < 2 else f'2026-{12 - i:02d}', f'ccd{i}.dlt', io.BytesIO(text.encode()), len(text.encode()))

    def review(self, *checks, **more):
        self.r = ir.run(self.home, self.desk, {**self.q, **more}, [dict(dict.fromkeys(ir.FIELDS, ''), name=f'c{i}', key='') | c for i, c in enumerate(checks)] or ir.checks(self.home))
        return {x['name']: (*x['amounts'], *x['lines'], x['result']) for x in self.r['results']}

    def detail(self, check=0, **q):
        return ir.detail(self.desk, dict(review=self.r['review'], check=check, size=100, **q))


class Comparisons(Files):
    def month(self):
        inv = '395099/26-27'
        self.load(of=[self.of('RAPID', '130.00'), self.of('RAPID', '9.00', sub='M692'), self.of('Receivables', '-367.25', entered='-100', inv=inv, rate='3.6725', seq='INV'), self.of('Receivables', '5.00', inv='1/26-27', seq='CCe 7'), self.of('Spreadsheet', '2.00'), self.of('Manual', '1.00')],
                  slp=[[self.slp('0101', '100.00'), self.slp('0102', '30.00', source='PGE Invoice'), self.slp('0103', '-367.25', source=FX), self.slp('0104', '77', sub='M692')]],
                  ccd=[[self.ccd_line('0000000001', '60', inv=inv), self.ccd_line('0000000009', '5', inv='111111/26-27')], [self.ccd_line('0000000002', '40', inv=inv), self.ccd_line('0000000001', '60', inv=inv) | {'File Name': 'again', 'Process Date': '2026-09-20'}]],
                  exchange=[['S', '2858200001', 50, '17029-164', '2026-09-03'], ['R', '2858200002', 20, '17029-164', '2026-09-04'], ['S', '3', 999, '17029-164', '2026-08-04'], ['S', '4', 999, '17029-692', '2026-09-04']])

    def test_what_the_app_comes_with(self):
        self.month()
        self.assertEqual(self.review(), {
            'SLP vs OF RAPID': ('130.00', '130.00', '0.00', 2, 1, 'Tied'), 'SLP vs OF Receivables': ('-367.25', '-367.25', '0.00', 1, 1, 'Tied'), 'Exchange vs SLP': ('30.00', '30.00', '0.00', 2, 1, 'Tied: only the totals are compared, Exchange has no EXCFTNNUM'),
            'CCD vs SLP FX JV': ('-367.25', '-367.25', '0.00', 2, 1, 'Tied'), 'OF vs CCD invoices': ('-367.25', '-367.25', '0.00', 1, 2, 'Tied'), 'OF excluded and other': ('8.00', None, None, 3, None, 'Not compared')})
        self.assertEqual([(x[0], x[6], x[7]) for x in self.r['files']], [('OF', 5, 0), ('SLP', 3, 0), ('CCD', 1, 0), ('CCD', 1, 1), ('Exchange IT', 2, 0)])  # the ticket that is in both CCD files counts once
        by = self.detail([x['name'] for x in self.r['results']].index('OF vs CCD invoices'))
        self.assertEqual((by['headers'][:2], by['rows'], by['views']), (['Invoice key', 'Currency / Billing Currency'], [['3950992627R', 'USD', '-367.25', '-367.25', '0.00', '-100.00', '-100.00', '0.00', 1, 2, 'Tied']], [('by', 'Matched'), ('left:OF', 'Left: OF lines'), ('right:CCD', 'Right: CCD lines')]))
        lines = self.detail(4, view='right:CCD', keys='["3950992627R","USD"]')
        self.assertEqual([[r[lines['headers'].index(h)] for h in ('File', 'Line in the file', 'Document Number', 'Signed AED', 'Counted amount')] for r in lines['rows']], [['ccd0.dlt', 2, '0000000001', '-220.35', '-220.35'], ['ccd1.dlt', 2, '0000000002', '-146.90', '-146.90']])
        self.assertEqual(self.detail(4, view='right:CCD', keys='["X","USD"]')['total'], 0)

    def test_only_some_files(self):
        self.month()
        every = dict(self.q)
        self.q = {k: every[k] for k in ('sub', 'period', 'slp', 'exchange')}
        got = {k: v[-1] for k, v in self.review().items()}
        self.assertEqual(got, {'SLP vs OF RAPID': 'No OF file is ticked', 'SLP vs OF Receivables': 'No OF file is ticked', 'Exchange vs SLP': 'Tied: only the totals are compared, Exchange has no EXCFTNNUM', 'CCD vs SLP FX JV': 'No CCD file is ticked', 'OF vs CCD invoices': 'No OF file and no CCD file is ticked', 'OF excluded and other': 'No OF file is ticked'})
        with self.assertRaisesRegex(ValueError, 'No OF file is ticked'):
            self.detail(0)
        self.q = {k: every[k] for k in ('sub', 'period', 'ccd', 'slp')}  # without OF no line of a CCD file belongs to the subnominal
        self.assertEqual(self.review()['CCD vs SLP FX JV'][-1], 'No lines on the left side')

    def test_which_files_can_be_ticked(self):
        self.month()
        second = self.table('OF', MONTH, [self.of('RAPID', '1')])['id']
        data = '\n'.join(['|'.join(self.slp('0101', '1')), '|'.join(self.slp('0101', '1').values())]).encode()
        interim = e.upload(self.home, 'SLP', 'interim', MONTH, 'i.txt', io.BytesIO(data), len(data), {'mode': 'include', 'subs': 'M164', 'override': 'yes', 'reason': 'part'})['id']
        for more, why in ((dict(of=f"{self.q['of']},{second}"), 'one OF file'), (dict(slp=f"{self.q['slp']},{interim}"), 'official or interim'), (dict(period='2026-01'), 'is not for M164 in 2026-01'), (dict(ccd='999'), 'not registered any more'), (dict(ccd=self.q['of']), 'not registered any more'), (dict(ccd='1,1'), 'Tick the CCD files again'), (dict(ccd='x'), 'Tick the CCD files again'),
                          (dict(sub='x'), 'subnominal'), (dict(period=''), 'accounting month'), (dict.fromkeys(('of', 'slp', 'ccd', 'exchange'), ''), 'Tick the files')):
            with self.subTest(more), self.assertRaisesRegex(ValueError, why):
                self.review(**more)

    def test_results(self):
        self.load(slp=[[self.slp('0101', '100.00'), self.slp('0102', '30.00', source='PGE Invoice'), self.slp('0103', '30.02', source='PGE other')]], exchange=[['S', '1', '30.01', '17029-164', '2026-09-03'], ['X', '2', '1', '17029-164', '2026-09-03']])
        one = lambda v: f'SUMIFS(SLP[Amount in Default Currency], SLP[JV Source], "{v}")'
        got = self.review(dict(left=one('PGE Invoice'), right=one('PGE other')), dict(left=one('PGE Invoice'), right=one('PGE other'), tolerance='0.02'), dict(left=one('PGE Invoice'), right=one('none')), dict(left=one('none'), right=one('none')), dict(left='SUM(Exchange[Signed amount])', right=one('PGE Invoice')),
                          dict(left='SUM(Exchange[Wrong])', right=one('PGE Invoice')), dict(left=one('PGE Invoice') + '/' + one('none'), right=one('PGE Invoice')), dict(left='SUMIFS(SLP[Amount],SLP[JV Source],"PGE*")', right='COUNTA(SLP[Reference No])'), dict(left='SUM(SLP[JV Source])', right=one('PGE Invoice')))
        self.assertEqual([x[-1] for x in got.values()], ['Difference', 'Tied', 'No lines on the right side', 'No lines on either side', 'Incomplete: 1 line without an amount', 'Left: Exchange has no column "Wrong".', 'An amount cannot be worked out: a division by zero, or too large a number', 'Difference', 'Incomplete: 3 lines without an amount'])
        self.assertEqual(got['c0'][:3], ('30.00', '30.02', '-0.02'))
        d = self.detail(4, view='left:EXCHANGE')
        self.assertEqual([(r[-2], r[-1]) for r in d['rows']], [('30.01', ''), (None, 'PROTYP is neither S nor R')])

    def test_matched_line_by_line(self):
        self.load(slp=[[self.slp('0101', '10.00', source='PGE Invoice'), self.slp('0102', '5.00', source='PGE Invoice'), self.slp('0102', '6.00', source='PGE Invoice'), self.slp('', '1.00', source='PGE Invoice'), self.slp('0109', '0.00', source='PGE Invoice')]],
                  exchange=[['S', '0101', 10, '17029-164', '2026-09-03'], ['S', '0102', 12, '17029-164', '2026-09-03'], ['R', '0103', 4, '17029-164', '2026-09-03']])
        d = dict(left='SUM(Exchange[Signed amount])', right=ir._slp('PGE Invoice'), by_left='Exchange[DOCNUM]', by_right='SLP[Reference No]')
        self.assertEqual(self.review(d)['c0'], ('18.00', '22.00', '-4.00', 3, 5, '4 of 5 differ'))
        self.assertEqual({r[0]: r[1:] for r in self.detail(issues='1')['rows']}, {'0103': ['-4.00', None, None, 1, 0, 'Only in Exchange'], '0102': ['12.00', '11.00', '1.00', 1, 2, 'Difference'], '': [None, '1.00', None, 0, 1, 'Nothing to match by'], '0109': [None, '0.00', None, 0, 1, 'Only in SLP']})
        self.assertEqual(self.review(d | dict(tolerance='1'))['c0'][-1], '3 of 5 differ')
        for more, why in ((dict(by_right=''), 'for both sides, or for none'), (dict(by_right='SLP[Reference No], SLP[JV Source]'), r'1 column\(s\), the right side by 2'), (dict(by_left='SLP[Reference No]'), 'can read SLP only'), (dict(right=''), 'when there is a right side'), (dict(left2='SUM(Exchange[EXCAMT])'), 'second amount for both sides'), (dict(left=''), 'Enter a formula')):
            with self.subTest(more):
                self.assertRegex(self.review(d | more)['c0'][-1], why)

    def test_several_ccd_files_of_one_month(self):
        """The lines of an invoice are split over the files; what is in two of them counts once, what one file has twice stays."""
        inv, line = '395099/26-27', lambda doc, v: self.ccd_line(doc, v, inv='395099/26-27')
        self.load(of=[self.of('Receivables', '-36.73', entered='-10', inv=inv, rate='3.6725', seq='INV')], ccd=[[line('1', '1'), line('1', '1'), line('2', '3')], [line('1', '1'), line('3', '5')], [line('2', '3')]])
        both = dict(left='SUM(CCD[Signed amount])', right=ir._item['of-entered'], by_left='CCD[Invoice key]', by_right='OF[Invoice key]')
        ids = self.q['ccd'].split(',')
        for some, want in ((ids, '-10.00'), (ids[:1], '-5.00'), (ids[1:2], '-6.00'), (ids[1:], '-9.00'), (ids[::-1], '-10.00')):
            self.assertEqual(self.review(both, ccd=','.join(some))['c0'][0], want, some)
        self.assertEqual(self.review(both)['c0'][-1], 'Tied')
        self.assertEqual([x[7] for x in self.r['files'] if x[0] == 'CCD'], [0, 1, 1])

    def test_a_file_is_read_quickly_or_slowly_with_the_same_lines(self):
        """DuckDB reads the text itself where it is sure to read the same as the app did when the file was loaded."""
        heads = ['Process Date', 'File Name', 'Extra', 'Note']
        need = [h for h in e.SPECS['CCD'][1] if h not in heads]
        given = lambda i: {'Invoice/Credit Note': f'{i}/26-27', 'Carrier Numeric Code': '176', 'Document Number': f' {i} ', 'Billing Currency': 'USD', 'Billed Amount': '1.00', 'Sale/Refund': 'Sale'}
        row = lambda i, note: '|'.join([*(given(i).get(h, '') for h in need), '2026-09-01', '\u00a0x\u2003', 'a"b', note])
        head = '|'.join([*need, *heads])
        texts = {'plain': f'{head}\n' + '\n'.join(row(i, "'") for i in range(1, 9)), 'crlf, bom': '\ufeff' + '\r\n'.join(['report', '', head, *(row(i, '"') for i in range(1, 5))]) + '\r\n', 'blank lines': f'{head}\n{row(1, "é")}\n\n{row(2, " ")}\n   \n{row(3, "")}\n\n'}
        with closing(datastore.duck()) as db:
            for n, (name, text) in enumerate(texts.items()):
                raw = text.encode()
                ident = e.upload(self.home, 'CCD', 'official', f'2026-{n + 1:02d}', name + '.dlt', io.BytesIO(raw), len(raw))['id']
                with closing(e.db(self.home)) as c:
                    f = c.execute('SELECT * FROM files WHERE id=?', (ident,)).fetchone()
                f = dict(id=ident, role='CCD', kind='official', name=name, sha=f['sha'], lines=f['row_count'])
                source, out = datastore.area(self.home, 'objects') / f['sha'], []
                for how in (lambda t: ir.Desk._quick(db, source, f, t), lambda t: ir.Desk._slow(db, self.home, source, f, t)):
                    target = self.home / 'x.parquet'
                    names = how(target)
                    out.append(names and (names, db.execute(f"SELECT * FROM read_parquet('{target}') ORDER BY line").fetchall()))
                if name == 'blank lines':
                    self.assertIsNone(out[0])
                else:
                    self.assertEqual(out[0], out[1], name)
                self.assertEqual([(r[0], dict(zip(out[1][0], r[1:]))) for r in out[1][1]], list(e.rows(source, 'CCD')), name)

    def test_at_random_against_plain_python(self):
        rnd = random.Random(2)
        cent = lambda v: v.quantize(D('.01'), rounding=ROUND_HALF_UP)
        for _ in range(4):
            with patch.object(self, 'home', self.home):
                invs = [f'{39000 + i}{rnd.randrange(10)}/26-27' for i in range(5)]
                of, ccd = [], [[], []]
                for inv in invs:
                    fc = D(rnd.randrange(-90000, 90000) or 1) / 100
                    rate = rnd.choice(('3.6725', '4.0123'))
                    of += [self.of('Receivables', str(cent(fc * D(rate))), entered=str(fc), inv=inv, rate=rate, seq='INV')]
                    ccd[rnd.randrange(2)].append(self.ccd_line(str(rnd.randrange(10 ** 9)), str(abs(fc)), inv=inv, tag='Refund' if fc > 0 else 'Sale'))
                of += [self.of(rnd.choice(('RAPID', 'Spreadsheet', 'Other')), f'{rnd.randrange(-9000, 9000) / 100:.2f}') for _ in range(8)]
                ccd = [[*c, self.ccd_line('9', '1', inv='1/26-27')] for c in ccd]
                slp = [self.slp(f'{i:04d}', f'{rnd.randrange(-9000, 9000) / 100:.2f}', source=rnd.choice(('PAX Level2', 'PGE Invoice', FX))) for i in range(9)]
                exchange = [[rnd.choice('SR'), str(i), rnd.randrange(1, 900) / 4, '17029-164', rnd.choice(('2026-09-09', '2026-10-01'))] for i in range(6)]
                super().setUp()
                self.load(of=of, slp=[slp], ccd=ccd, exchange=exchange)
                got = self.review()
            add = lambda rows, k, test: sum((D(r[k]) for r in rows if test(r)), D(0))
            rates = {e.ccd_ref(r['Invoice Number']): D(r['Currency Conv Rate']) for r in of if r['Currency Conv Rate']}
            ccd_aed = cent(sum((D(r['Billed Amount']) * (-1 if r['Sale/Refund'] == 'Sale' else 1) * rates[k] for c in ccd for r in c if (k := e.ccd_ref(r['Invoice/Credit Note'])) in rates), D(0)))
            fx, booked = add(slp, 'Amount in Default Currency', lambda r: r['JV Source'] == FX), add(of, 'Accounted Value', lambda r: r['Batch Source'] == 'Receivables')
            want = {'SLP vs OF RAPID': (add(slp, 'Amount in Default Currency', lambda r: r['JV Source'] != FX), add(of, 'Accounted Value', lambda r: r['Batch Source'] == 'RAPID')), 'SLP vs OF Receivables': (fx, booked), 'CCD vs SLP FX JV': (ccd_aed, fx), 'OF vs CCD invoices': (booked, ccd_aed),
                    'Exchange vs SLP': (sum((cent(D(str(r[2]))) * (1 if r[0] == 'S' else -1) for r in exchange if r[4][:7] == MONTH), D(0)), add(slp, 'Amount in Default Currency', lambda r: r['JV Source'] == 'PGE Invoice')), 'OF excluded and other': (add(of, 'Accounted Value', lambda r: r['Batch Source'] in ('Spreadsheet', 'Other')), None)}
            self.assertEqual({k: tuple(None if x is None else D(x) for x in v[:2]) for k, v in got.items()}, want)


# ---- the comparisons a workspace keeps ---------------------------------------------------------------

class Kept(Files):
    def names(self, every=False):
        return [x['name'] for x in ir.checks(self.home, every)]

    def test_add_change_hide_restore(self):
        first = [d['name'] for d in ir.CHECKS]
        self.assertEqual(self.names(), first)
        self.assertEqual(ir.history(self.home)['rows'], [])
        d = dict(name='  RAPID  without CCe ', left='SUM(SLP[Amount])', right='=SUM(OF[Accounted Value])', tolerance='1', note='Asked by audit')
        key = ir.save(self.home, d, 'ana')['key']
        x = ir.checks(self.home)[-1]
        self.assertEqual((key, x['name'], x['left'], x['tolerance'], x['app'], x['actor']), ('U1', 'RAPID without CCe', '=SUM(SLP[Amount])', '1.00', False, 'ana'))
        ir.save(self.home, d | dict(key=key, left='SUM(SLP[Amount])*2'), 'ben')
        ir.save(self.home, dict(ir.CHECKS[2], tolerance='5'), 'ben')
        x = next(x for x in ir.checks(self.home) if x['key'] == 'exchange')
        self.assertEqual((x['tolerance'], x['changed'], x['app'], self.names()), ('5.00', True, True, [*first, 'RAPID without CCe']))
        for what in ('down', 'up', 'up'):
            ir.change(self.home, 'exchange', what, 'ben')
        self.assertEqual(self.names()[:3], ['SLP vs OF RAPID', 'Exchange vs SLP', 'SLP vs OF Receivables'])
        ir.change(self.home, 'exchange', 'remove', 'ben')
        self.assertEqual(('Exchange vs SLP' in self.names(), 'Exchange vs SLP' in self.names(True)), (False, True))
        ir.change(self.home, 'exchange', 'show', 'ben')
        self.assertEqual(next(x['tolerance'] for x in ir.checks(self.home) if x['key'] == 'exchange'), '5.00')
        ir.change(self.home, 'exchange', 'restore', 'ben')
        x = next(x for x in ir.checks(self.home) if x['key'] == 'exchange')
        self.assertEqual((x['tolerance'], x['changed']), ('', False))
        ir.change(self.home, key, 'remove', 'ben')
        self.assertEqual(sorted(self.names(True)), sorted(first))
        self.assertEqual(ir.save(self.home, d, 'ana')['key'], 'U2')  # a number is not used again
        rows = ir.history(self.home)['rows']
        self.assertEqual([r[2] for r in rows], ['Added', 'Removed', 'Restored', 'Shown again', 'Hidden', 'Changed', 'Changed', 'Added'])
        self.assertEqual(rows[-2][4], 'Left: =SUM(SLP[Amount]) → =SUM(SLP[Amount])*2')

    def test_what_is_refused(self):
        good = dict(name='X', left='SUM(SLP[Amount])', right='SUM(OF[Accounted Value])')
        for more, why in ((dict(name=''), 'name of 1 to 80'), (dict(name='slp vs of rapid'), 'has this name'), (dict(left=''), 'Left: Enter a formula'), (dict(right='SUM(OF[Accounted])'), 'Right: OF has no column "Accounted".*Accounted Value'), (dict(tolerance='-1'), 'from 0 to 1,000,000'), (dict(tolerance='0.001'), '2 decimals'), (dict(tolerance='x'), 'as an amount'), (dict(tolerance='1000000.01'), 'from 0 to 1,000,000'),
                          (dict(note='x' * 501), '500 characters'), (dict(key='U77'), 'removed meanwhile'), (dict(by_left='SLP[Reference No]'), 'for both sides')):
            with self.subTest(more), self.assertRaisesRegex(ValueError, why):
                ir.save(self.home, good | more, 'ana')
        with patch.object(ir, 'MOST', 6), self.assertRaisesRegex(ValueError, 'At most 6'):
            ir.save(self.home, good, 'ana')
        for key, what in (('U1', 'remove'), ('rapid', 'x'), ('', 'up')):
            with self.assertRaisesRegex(ValueError, 'not found'):
                ir.change(self.home, key, what, 'ana')
        self.assertEqual(ir.problems(self.home, good | dict(left='SUM(SLP[Amont])')), [('left', 'SLP has no column "Amont". Is "Amount" meant?', 4)])

    def test_a_column_of_a_loaded_file_can_be_used(self):
        d = dict(name='X', left='SUM(SLP[Own column])', right='SUM(OF[Accounted Value])')
        with self.assertRaisesRegex(ValueError, 'no column'):
            ir.save(self.home, d, 'ana')
        self.table('SLP', MONTH, [self.slp('1', '1') | {'Own column': '4'}])
        ir.save(self.home, d, 'ana')
        self.assertIn('Own column', next(f for f in ir.setup(self.home)['files'] if f['table'] == 'SLP')['columns'])


    def test_the_exchange_file_by_reference(self):
        """EXCFTNNUM is the Reference No of SLP, there with leading zeros and here as a number."""
        from openpyxl import Workbook
        import generation
        ids = dict(slp=self.table('SLP', MONTH, [self.slp('010109', '-3', source='PGE Invoice'), self.slp('010110', '9', source='PGE Invoice'), self.slp('010110', '1', source='PGE Invoice'), self.slp('010111', '4', source='PGE Invoice'), self.slp('010112', '70')])['id'])
        w = Workbook(); w.active.title, head = generation.AUX['Exchange IT']; w.active.append([*head, 'EXCFTNNUM'])
        for r in (['R', '5', 3, '17029-164', '2026-09-05', 10109], ['S', '6', 7.5, '17029-164', '2026-09-05', '010110'], ['S', '7', 2, '17029-164', '2026-09-05', 10110.0], ['S', '8', 4.5, '17029-164', '2026-09-05', 10113]):
            w.active.append(r)
        out = io.BytesIO(); w.save(out)
        ids['exchange'] = e.upload(self.home, 'Exchange IT', 'official', MONTH, 'it.xlsx', io.BytesIO(out.getvalue()), len(out.getvalue()))['id']
        desk = ir.Desk(self.home / 'desk')
        r = ir.run(self.home, desk, dict(sub='M164', period=MONTH, **{k: str(v) for k, v in ids.items()}), ir.checks(self.home))
        i, x = next((i, x) for i, x in enumerate(r['results']) if x['key'] == 'exchange')
        self.assertEqual((x['amounts'], x['result']), (['11.00', '11.00', '0.00'], '3 of 4 differ'))  # the totals agree, the references do not
        d = ir.detail(desk, dict(review=r['review'], check=i, view='by'))
        self.assertEqual({y[0]: (y[1], y[2], y[-1]) for y in d['rows']}, {'10109': ('-3.00', '-3.00', 'Tied'), '10110': ('9.50', '10.00', 'Difference'), '10111': (None, '4.00', 'Only in SLP'), '10113': ('4.50', None, 'Only in Exchange')})


class Screen(App):
    def files(self):
        ids = dict(of=self.table('OF', MONTH, [self.of('RAPID', '130.00')])['id'], slp=self.table('SLP', MONTH, [self.slp('0101', '100.00'), self.slp('0102', '30.00', source='PGE Invoice')])['id'], exchange=self.exchange(MONTH, [['S', '1', 31, '17029-164', '2026-09-03']])['id'])
        return dict(sub='M164', period=MONTH, **{k: str(v) for k, v in ids.items()})

    def test_the_steps(self):
        q = self.files()
        listed = self.op('input-review-files')
        self.assertEqual({(f['role'], f['status'], f['lines']) for f in listed}, {('OF', 'Not processed yet', 1), ('SLP', 'Not processed yet', 2), ('Exchange IT', 'Not processed yet', 1)})
        s = self.op('input-review-setup')
        self.assertEqual(([f['name'] for f in s['files']], len(s['checks']), s['items'][0]['formula']), (['OF', 'SLP', 'CCD', 'Exchange'], 6, ir.ITEMS[0][3]))
        self.assertEqual(self.op('input-review-values', **q), dict(values={}, columns={}))  # nothing is read while somebody types
        r = self.op('input-review-run', **q)
        self.assertEqual(self.op('input-review-values', **q)['values']['SLP']['JV Source'], ['PAX Level2', 'PGE Invoice'])
        self.assertEqual({x['key']: x['result'] for x in r['results']}, {'rapid': 'Tied', 'receivables': 'No lines on either side', 'exchange': 'Difference: only the totals are compared, Exchange has no EXCFTNNUM', 'ccd': 'No CCD file is ticked', 'invoices': 'No CCD file is ticked', 'excluded': 'Not compared'})
        # A comparison as it is typed is tried without being saved, and the review before it can still be looked at.
        self.assertEqual(self.op('input-review-check', left='SUM(SLP[x])', right='')['problems'][0][0], 'left')
        t = self.op('input-review-run', only=json.dumps(dict(left='SUM(Exchange[EXCAMT])', right='SUM(SLP[Amount])')), **q)
        self.assertEqual([(x['name'], x['amounts']) for x in t['results']], [('New comparison', ['31.00', '130.00', '-99.00'])])
        self.assertEqual(len(self.op('input-review-setup')['checks']), 6)
        self.assertEqual(self.op('input-review-detail', review=r['review'], check=0, view='left:SLP')['total'], 2)
        self.op('input-review-run', only=json.dumps(dict(left='SUM(Exchange[EXCAMT])')), **q)
        self.refused('Run the review again', 'input-review-detail', review=t['review'], check=0)
        path = self.home.parent / 'review-of-files.xlsx'
        self.addCleanup(path.unlink, missing_ok=True)
        self.picks(path)
        self.assertEqual(self.op('input-review-export', review=r['review']), path.name)
        w = load_workbook(path)
        rows = lambda n: [[c.value for c in x] for x in w[n].iter_rows()]
        self.assertEqual((rows('Comparisons')[3][:9], rows('Comparisons')[3][10]), (['Exchange vs SLP', 'Exchange breakup', 31, 'SLP PGE Invoice', 30, 1, 1, 1, 'Difference: only the totals are compared, Exchange has no EXCFTNNUM'], ir._item['exchange-all']))
        slp = rows('SLP lines')
        self.assertEqual([(r[slp[0].index('JV Source')], r[slp[0].index('SLP vs OF RAPID, left')], r[slp[0].index('Exchange vs SLP, right')]) for r in slp[1:]], [('PAX Level2', 100, None), ('PGE Invoice', 30, 30)])
        w.close()
        self.picks(self.home / 'inside.xlsx')
        self.refused('outside the live workspace', 'input-review-export', review=r['review'])

    def test_saved_for_everybody_and_who_may(self):
        self.op('input-review-save', name='Own', left='SUM(SLP[Amount])', right='SUM(OF[Accounted Value])')
        self.assertEqual(self.op('input-review-setup')['checks'][-1]['actor'], self.bridge._actor)
        self.op('input-review-change', key='U1', what='up')
        self.assertEqual(self.op('input-review-changes')['rows'][0][1:4], ['Own', 'Added', self.bridge._actor])
        self.op('feature-save', scope='everyone', name='', changes=json.dumps({'inputs.checks': False}))
        self.refused('switched off', 'input-review-save', name='Y', left='SUM(SLP[Amount])')
        self.op('input-review-setup')
        self.op('feature-save', scope='everyone', name='', changes=json.dumps({'inputs.checks': True}))
        workspace.save_group(self.home, self.bridge._actor, dict(name='readers', level='viewer', subs=''))
        self.op('settings-staff-add', text='corp\\reader, Somebody, readers')
        with patch('workspace.account', return_value='corp\\reader'):
            import desktop
            self.bridge = desktop.Bridge(self.home)
        self.addCleanup(self.bridge._close)
        q = self.files()
        self.assertEqual(self.op('input-review-run', **q)['results'][-1]['name'] in ('Own', 'OF excluded and other'), True)
        for op, more in (('input-review-save', dict(name='Z', left='SUM(SLP[Amount])')), ('input-review-change', dict(key='U1', what='remove'))):
            self.refused('read-only', op, **more)


if __name__ == '__main__':
    unittest.main()
