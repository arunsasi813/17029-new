"""Exchange rate file: reading it, keeping it small, and when generation uses it instead of the OF rate."""
import datetime as dt
import io
import tempfile
import unittest
from contextlib import closing
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4

from openpyxl import Workbook

import engine as e
import generation as g
import rates

FX = {('USD', '2026-09'): D('3.6725'), ('EUR', '2026-09'): D('4.30'), ('EUR', '2026-10'): D('4.10')}


class Choice(unittest.TestCase):
    def pick(self, ccy, raws, billed, booked, dates=('2026-09-18',), period='2026-10', fx=FX):
        return rates.choose(ccy, list(raws), [D(b) for b in billed], D(booked), set(dates), period, fx)

    def test_the_of_rate_stays_when_it_ties_within_rounding(self):
        self.assertEqual(self.pick('USD', ['3.6725'], ['-100.00'], '-367.25'), (D('3.6725'), 'OF', ''))
        # Three lines rounded on their own may differ from the booked total by half a fils each.
        self.assertEqual(self.pick('USD', ['3.6725'], ['-0.33', '-0.33', '-0.34'], '-3.67')[1:], ('OF', ''))

    def test_the_file_rate_is_used_when_the_of_rate_does_not_tie(self):
        rate, source, note = self.pick('USD', ['3.60'], ['-100.00'], '-367.25')
        self.assertEqual((rate, source), (D('3.6725'), 'Rate file 2026-09'))
        self.assertIn('OF rate 3.60 differs from the booked AED by +7.25', note)
        # The month of the invoice first, then the accounting month.
        self.assertEqual(self.pick('EUR', ['1'], ['-100.00'], '-430.00')[:2], (D('4.30'), 'Rate file 2026-09'))
        self.assertEqual(self.pick('EUR', ['1'], ['-100.00'], '-410.00', dates=('',))[:2], (D('4.10'), 'Rate file 2026-10'))

    def test_the_of_rate_stays_when_the_file_is_not_nearer(self):
        rate, source, note = self.pick('USD', ['3.70'], ['-100.00'], '-371.00')
        self.assertEqual((rate, source), (D('3.70'), 'OF')); self.assertIn('not nearer', note)
        rate, source, note = self.pick('GBP', ['5'], ['-100.00'], '-460.00')
        self.assertEqual((rate, source), (D('5'), 'OF')); self.assertIn('Upload the exchange rate file with GBP for 2026-09', note)

    def test_missing_invalid_or_conflicting_of_rates(self):
        for raws, text in ((['', '3.6'], 'Missing or invalid'), (['0'], 'Invalid OF'), (['3.6', '3.7'], 'Conflicting')):
            rate, source, note = self.pick('USD', raws, ['-100.00'], '-367.25')
            self.assertEqual((rate, source), (D('3.6725'), 'Rate file 2026-09')); self.assertIn(text, note)
            with self.assertRaisesRegex(ValueError, 'Upload the exchange rate file with USD for 2026-09'):
                self.pick('USD', raws, ['-100.00'], '-367.25', fx={})

    def test_aed_is_never_converted(self):
        self.assertEqual(self.pick('AED', ['', '1'], ['-10.00'], '-99.00'), (D(1), 'OF', ''))
        with self.assertRaisesRegex(ValueError, 'must have a rate of 1'):
            self.pick('AED', ['3.67'], ['-10.00'], '-10.00')

    def test_month_of_of_dates(self):
        for text, month in (('2026-09-18', '2026-09'), ('18-SEP-26', '2026-09'), ('09/18/2026', '2026-09'), ('2026-09-18 00:00:00', '2026-09'), ('', ''), ('soon', '')):
            self.assertEqual(rates.month_of(text), month, text)


class File(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.home = Path(t.name)

    def book(self, name, *rows, title='Sheet1'):
        w = Workbook(); w.active.title = title
        for r in rows:
            w.active.append(r)
        path = self.home / name; w.save(path); return path

    def test_layouts(self):
        path = self.book('a.xlsx', ('Consolidated FX rates',), ('Currency', 'Month', 'Helper', 'Rate'), ('usd', dt.datetime(2026, 9, 1), 'x', 3.6725), ('EUR', 'SEP-26', '', '4.3'), (None, None, None, None))
        self.assertEqual(rates.read(path), {('USD', '2026-09'): D('3.6725'), ('EUR', '2026-09'): D('4.3')})
        csv = self.home / 'b.csv'; csv.write_text('Currency Code,Exchange Rate\nUSD,3.6725\n')
        with self.assertRaisesRegex(ValueError, 'no Month column'):
            rates.read(csv)
        self.assertEqual(rates.read(csv, '2026-10'), {('USD', '2026-10'): D('3.6725')})

    def test_refusals_name_the_row(self):
        head = ('Currency', 'Month', 'Rate')
        for row, text in ((('USD', '2026-09', 0), 'Row 3: the rate must be above zero'), (('US', '2026-09', 3), 'Row 3: US is not'), (('USD', 'x', 3), 'Row 3: enter the month'),
                          (('USD', '2026-09', None), 'Row 3: the rate is missing'), (('AED', '2026-09', 2), 'Row 3: the AED rate'), (('USD', '2026-09', 3.7), 'Row 3: USD 2026-09 appears twice')):
            with self.assertRaisesRegex(ValueError, text):
                rates.read(self.book('bad.xlsx', head, ('USD', '2026-09', 3.6725), row))
        with self.assertRaisesRegex(ValueError, 'No sheet has the headings'):
            rates.read(self.book('none.xlsx', ('A', 'B')))

    def test_only_new_and_changed_rates_are_stored(self):
        head = ('Currency', 'Month', 'Rate')
        first = rates.upload(self.home, self.book('1.xlsx', head, ('USD', '2026-09', 3.6725), ('EUR', '2026-09', 4.3)), '', 'x')
        self.assertEqual((first['added'], first['changed'], first['same']), (2, 0, 0))
        second = rates.upload(self.home, self.book('2.xlsx', head, ('USD', '2026-09', 3.6725), ('EUR', '2026-09', 4.31), ('EUR', '2026-10', 4.1)), '', 'x')
        self.assertEqual((second['added'], second['changed'], second['same'], second['changes']), (1, 1, 1, ['EUR 2026-09: 4.3 to 4.31']))
        self.assertEqual(rates.upload(self.home, self.home / '2.xlsx', '', 'x')['same'], 3)
        with closing(e.db(self.home)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM fx_rate').fetchone()[0], 4)
            self.assertEqual(c.execute('SELECT count(*) FROM fx_file').fetchone()[0], 2)
            self.assertEqual(rates.current(c)['EUR', '2026-09'], D('4.31'))
        found = rates.search(self.home, 'eur')
        self.assertEqual([r[:4] for r in found['rows']], [['2026-10', 'EUR', '4.1', '2.xlsx'], ['2026-09', 'EUR', '4.31', '2.xlsx']])


class Generation(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.home = Path(t.name)

    def put(self, role, values, suffix):
        sep, required = e.SPECS[role]
        cols = sorted(set(required) | {k for r in values for k in r})
        blob = '\n'.join([sep.join(cols)] + [sep.join(r.get(k, '') for k in cols) for r in values]).encode()
        e.upload(self.home, role, 'official', '2026-10', role + suffix, io.BytesIO(blob), len(blob))

    def test_a_wrong_of_rate_is_replaced_and_the_scope_ties(self):
        of = {'Nominal': '17029', 'Sub Nominal': 'M164', 'Financial Period': '2026-10', 'Currency': 'USD', 'Cost Center': '5', 'Source Module': 'AR', 'Category': 'T', 'Reconciliation Code': '7',
              'Document Number': '111', 'Document Seq Name': 'RAPXYZ', 'Batch Source': 'Receivables', 'Feeder Ref No.': '', 'GL Date': '10/18/2026', 'Invoice Date': '18-SEP-26'}
        self.put('OF', [of | {'Invoice Number': '1000012627R', 'Entered Value': '-100', 'Accounted Value': '-367.25', 'Currency Conv Rate': '3.6'},
                        of | {'Invoice Number': '1000022627R', 'Entered Value': '-10', 'Accounted Value': '-36.73', 'Currency Conv Rate': '3.6725'},
                        of | {'Invoice Number': 'X', 'Document Seq Name': 'OTHER', 'Entered Value': '1', 'Accounted Value': '1', 'Currency': 'AED'}], '.tsv')
        line = {'Carrier Numeric Code': '176', 'Billing Currency': 'USD', 'Sale/Refund': 'Sale', 'Process Date': '2026-10-01', 'File Name': 'b', 'Charge Currency': 'USD', 'Payment Method': 'V',
                'Transaction Date': '2026-10-01', 'Acquirer Account': 'M', 'Order Number (Acquirer Name/Credit Card Company/Order No)': '1'}
        self.put('CCD', [line | {'Invoice/Credit Note': f'10000{i}/26-27', 'Document Number': str(i), 'Billed Amount': a, 'Charge Amount': a, 'Payment Reference Number': str(i)} for i, a in ((1, '100'), (2, '10'))], '.dlt')
        slp = {'Account Code': '17029-164', 'JV Source': 'PGE Invoice', 'Other Reference': 'X', 'Currency Code': 'AED', 'Amount': '0', 'Amount in Default Currency': '0'}
        self.put('SLP', [slp], '.txt')
        w = Workbook(); w.active.title, head = g.AUX['Exchange IT']; w.active.append(head); f = io.BytesIO(); w.save(f)
        e.upload(self.home, 'Exchange IT', 'official', '2026-10', 'x.xlsx', io.BytesIO(f.getvalue()), len(f.getvalue()))
        before = g.batch(self.home, g.scopes('M164', '2026-10'), uuid4().hex)
        self.assertEqual(before['summary'][0][7], '7.25')
        self.assertIn('Upload the exchange rate file with USD for 2026-09', next(i[4] for i in before['issues'] if i[2] == g.RATE_NOTE))
        path = self.home / 'fx.csv'; path.write_text('Currency,Month,Rate\nUSD,2026-09,3.6725\n')
        rates.upload(self.home, path, '', 'x')
        after = g.batch(self.home, g.scopes('M164', '2026-10'), uuid4().hex)
        self.assertEqual((after['summary'][0][2], after['summary'][0][7]), ('TIED TO OF (draft)', '0.00'))
        self.assertEqual([(r[6], r[11], r[17], r[18]) for r in after['detail'] if r[3] == 'CCD'],
                         [('1000012627R', '-367.25', '3.6725', 'Rate file 2026-09'), ('1000022627R', '-36.73', '3.6725', 'OF')])
        self.assertEqual([i[2] for i in after['issues']], [g.RATE_NOTE])
        # A note about a rate does not block the release.
        import pool
        opening = self.home / 'opening.csv'; opening.write_text(','.join(pool.OPEN) + '\n')
        pool.opening(self.home, 'M164', '2026-09', '0', opening)
        # A rate that was corrected or removed after the draft stops it; the rate it used lets it through.
        path.write_text('Currency,Month,Rate\nUSD,2026-09,3.68\n')
        rates.upload(self.home, path, '', 'x')
        with self.assertRaisesRegex(ValueError, 'was 3.6725 when this draft was generated and is now 3.68'):
            pool.release(self.home, after['run'], 'M164', '2026-10', '-402.98')
        import registers
        fixed, first = registers.files(self.home, 'Exchange rates')['files']
        registers.remove(self.home, 'Exchange rates', first['id'], 'test', 'x')
        registers.remove(self.home, 'Exchange rates', fixed['id'], 'test', 'x')
        with self.assertRaisesRegex(ValueError, 'no longer loaded'):
            pool.release(self.home, after['run'], 'M164', '2026-10', '-402.98')
        path.write_text('Currency,Month,Rate\nUSD,2026-09,3.6725\n')
        rates.upload(self.home, path, '', 'x')
        pool.release(self.home, after['run'], 'M164', '2026-10', '-402.98')
        self.assertEqual(pool.list_rows(self.home, pending=False)['total'], 3)


if __name__ == '__main__':
    unittest.main()
