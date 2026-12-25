"""Solutions for a blocked draft: each one ties the month to OF and leaves a note of what was taken."""
import datetime
import io
from contextlib import closing
from decimal import Decimal
from unittest.mock import patch

import engine as e
import generation as g
import inputs
import pool
import solutions
from testkit import Home, MONTH


class Solutions(Home):
    def codes(self, r):
        return sorted({x[2] for x in r['issues']})

    def advice(self, r, code):
        return next(a for a in r['advice'] if a['code'] == code)

    def tied(self, r):
        self.assertEqual([x[2] for x in r['summary']], ['TIED TO OF (draft)'], (r['issues'], r['differences']))

    def bridge(self, r):
        """The differences always add up to the amount the draft is off."""
        self.assertEqual(sum(Decimal(x[8]) for x in r['differences']), Decimal(r['summary'][0][7]))

    def sources(self, query):
        with closing(e.db(self.home)) as c:
            return c.execute(query).fetchone()[0]

    def test_the_wording_covers_every_treatment(self):
        self.assertEqual(set(solutions.FIXES), set(g.TREATMENTS))
        self.assertEqual(solutions.REVIEW_LIMIT, g.REVIEW_LIMIT)
        with self.assertRaisesRegex(ValueError, 'listed solution'):
            self.generate('other')

    def test_an_invoice_without_ccd_is_taken_from_of(self):
        self.table('OF', MONTH, [self.of('Receivables', '-200', entered='-100', inv='3950992627R', seq='RAPXYZ', doc='900', rate='2'), self.of('RAPID', '20', feeder='0101012627')])
        self.table('SLP', MONTH, [self.slp('010101', '20')]); self.exchange()
        r = self.generate(); self.bridge(r)
        self.assertEqual(r['summary'][0][2], 'BLOCKED')
        a = self.advice(r, 'CCD_ALLOCATION')
        self.assertEqual((a['fixes'], a['count'], a['aed'], a['refs']), (['ccd'], 1, '-200.00', ['3950992627R']))
        self.assertIn(MONTH, a['steps'][0]); self.assertEqual(a['go'][0]['role'], 'CCD')
        self.assertEqual([x[2] for x in r['differences']], ['CCD invoices'])
        r = self.generate('ccd'); self.tied(r)
        self.assertEqual(self.codes(r), [g.TAKEN_NOTE])
        self.assertEqual([(x[2], x[6], x[9], x[11]) for x in r['detail'] if x[3] == 'Receivables'], [(g.CCD_FROM_OF, '3950992627R', '-100.00', '-200.00')])
        self.scope('M164', last='2026-08')
        pool.release(self.home, r['run'], 'M164', MONTH, '-180')
        self.assertEqual(self.sql("SELECT inv,aed FROM item WHERE state='pending'"), [('3950992627R', '-200.00')])

    def test_references_that_differ_get_one_line(self):
        self.table('OF', MONTH, [self.of('RAPID', '20', feeder='0101012627'), self.of('RAPID', '35', feeder='0101022627', doc='902'), self.of('RAPID', '7', feeder='0101032627', doc='903')])
        self.table('SLP', MONTH, [self.slp('010101', '20'), self.slp('010102', '30', '0000000002'), self.slp('010104', '4', '0000000004')]); self.exchange()
        r = self.generate(); self.bridge(r)
        self.assertEqual(sorted((x[3], x[8]) for x in r['differences']), [('010102/26-27', '-5.00'), ('010103/26-27', '-7.00'), ('010104/26-27', '4.00')])
        self.assertEqual(self.advice(r, 'OF_TIE_OUT')['fixes'], ['of-lines'])
        r = self.generate('of-lines'); self.tied(r)
        taken = [(x[5], x[11]) for x in r['detail'] if x[2] == g.SLP_FROM_OF]
        self.assertEqual(sorted(taken), [('010104/26-27', '-4.00'), ('902', '5.00'), ('903', '7.00')])

    def test_a_missing_slp_or_exchange_file(self):
        self.table('OF', MONTH, [self.of('RAPID', '20', feeder='0101012627'), self.of('Spreadsheet', '5')])
        r = self.generate(); a = self.advice(r, 'INPUT')
        self.assertEqual((a['fixes'], [x['role'] for x in a['go']]), (['of-lines'], ['SLP', 'Exchange IT']))
        r = self.generate('of-lines'); self.tied(r)
        self.assertEqual(sorted(x[11] for x in r['detail']), ['20.00', '5.00'])

    def test_exchange_lines_stay_when_they_agree_with_of(self):
        self.table('OF', MONTH, [self.of('RAPID', '-3', feeder='0101092627', ccy='AED')])
        jv = dict(self.slp('010109', '-3', source='PGE Exchange Rate JV'), **{'Currency Code': 'AED'})
        self.table('SLP', MONTH, [jv])
        self.exchange(rows=[('R', '0000000005', 3, '17029-164', datetime.date(2026, 9, 5)), ('X', '0000000006', 1, '17029-164', datetime.date(2026, 9, 5))])
        r = self.generate(); a = self.advice(r, 'EXCHANGE_TAG')
        self.assertEqual(a['fixes'], ['of-lines'])
        r = self.generate('of-lines'); self.tied(r)
        self.assertEqual([(x[3], x[4], x[11]) for x in r['detail']], [('Exch docs-IT', '0000000005', '-3.00')])

    def invoices(self, *rows):
        """PGE Invoice lines in two references, one of them with another line too, and a reference that does not agree with OF."""
        self.table('OF', MONTH, [self.of('RAPID', '-3', feeder='0101092627'), self.of('RAPID', '12', feeder='0101102627'), self.of('RAPID', '-8', feeder='0101112627'), self.of('RAPID', '20', feeder='0101012627')])
        self.table('SLP', MONTH, [self.slp('010109', '-3', source='PGE Invoice'), self.slp('010110', '9', source='PGE Invoice'), self.slp('010110', '5'), self.slp('010111', '-8', source='PGE Exchange Rate JV'), self.slp('010101', '26')])
        self.exchange(rows=[(kind, doc, amount, '17029-164', datetime.date(2026, 9, 5)) for kind, doc, amount in rows])
        return lambda r: [(x[2], x[3], *map(Decimal, x[6:9])) for x in r['differences']]

    def test_the_exchange_file_is_the_breakup_of_the_pge_invoice_lines(self):
        gaps = self.invoices(('R', '0000000005', 3), ('S', '0000000006', 7))
        for route in ('sqlite', 'parquet'):
            with self.subTest(route), patch.object(inputs, 'mode', lambda route=route: route):
                r = self.generate(); self.bridge(r)
                # No line for the exchange file and none for each reference it explains.
                self.assertEqual(gaps(r), [('SLP reference in both', '010101/26-27', 20, 26, 6), ('SLP reference only in OF', '010111/26-27', -8, 0, 8)])
                r = self.generate('of-lines'); self.tied(r)
                self.assertEqual(sorted((x[3], x[4] or x[5], x[11]) for x in r['detail']), [('Exch docs-IT', '0000000005', '-3.00'), ('Exch docs-IT', '0000000006', '7.00'), ('SLP', '0000000001', '26.00'), ('SLP', '0000000001', '5.00'),
                                                                                              ('SLP', '000111', '-6.00'), ('SLP', '000111', '-8.00')])

    def test_an_exchange_file_with_references(self):
        """EXCFTNNUM names the SLP reference: the difference is shown for each one, and only the OF postings of those that differ are used."""
        from openpyxl import Workbook
        gaps = self.invoices()
        import intake
        intake.remove(self.home, self.sources("SELECT id FROM files WHERE role='Exchange IT'"), 'without references')
        w = Workbook(); w.active.title, head = g.AUX['Exchange IT']; w.active.append([*head, 'EXCFTNNUM'])
        for kind, doc, amount, ref in (('R', '0000000005', 3, 10109), ('S', '0000000006', 9, '010110'), ('S', '0000000008', 1, 10777)):
            w.active.append([kind, doc, amount, '17029-164', datetime.date(2026, 9, 5), ref])
        out = io.BytesIO(); w.save(out)
        e.upload(self.home, 'Exchange IT', 'official', MONTH, 'it.xlsx', io.BytesIO(out.getvalue()), len(out.getvalue()), dict(mode='all', subs=''))
        r = self.generate(); self.bridge(r)
        self.assertEqual([x for x in gaps(r) if x[0].startswith('Exchange')], [('Exchange IT file', '010110/26-27', 7, 9, 2), ('Exchange IT file, not in SLP', '10777', 0, 1, 1)])
        r = self.generate('of-lines'); self.tied(r)
        self.assertEqual([(x[4], x[11]) for x in r['detail'] if x[3] == 'Exch docs-IT'], [('0000000005', '-3.00')])
        self.assertIn('2 of 3 references of the file do not agree', str(r['issues']))

    def test_an_exchange_file_that_does_not_agree(self):
        gaps = self.invoices(('S', '0000000006', 9))
        r = self.generate(); self.bridge(r)
        self.assertIn(('Exchange IT file', 'PGE Invoice', 4, 9, 5), gaps(r))
        r = self.generate('of-lines'); self.tied(r)
        self.assertEqual([x for x in r['detail'] if x[3] == 'Exch docs-IT'], [])
        self.assertIn('does not agree with what OF has for the PGE Invoice lines', str(r['issues']))

    def test_lines_without_a_document(self):
        self.table('OF', MONTH, [self.of('RAPID', '20', feeder='0101012627')]); self.exchange()
        self.table('SLP', MONTH, [self.slp('010101', '20', '')])
        r = self.generate(); self.assertEqual(self.advice(r, 'MISSING_DOCUMENT')['fixes'], ['placeholder'])
        r = self.generate('placeholder'); self.tied(r)
        self.assertEqual(r['detail'][0][4], g.SLP_PLACEHOLDER)
        self.assertEqual(r['advice'], [])

    def test_a_month_without_movement(self):
        self.table('OF', MONTH, [self.of('RAPID', '20', feeder='0101012627', sub='M692')])
        r = self.generate(); a = self.advice(r, 'SCOPE_INPUT')
        self.assertEqual(a['fixes'], ['zero'])
        r = self.generate('zero'); self.tied(r)
        self.assertEqual(([Decimal(x) for x in r['summary'][0][5:8]], self.codes(r)), ([0, 0, 0], [g.ZERO_NOTE]))
        self.scope('M164', last='2026-08')
        pool.release(self.home, r['run'], 'M164', MONTH, '0')
        self.assertEqual(self.sql('SELECT last FROM scope'), [(MONTH,)])

    def test_repeated_slp_lines(self):
        self.table('OF', MONTH, [self.of('RAPID', '20', feeder='0101012627')]); self.exchange()
        self.table('SLP', MONTH, [self.slp('010101', '20')])
        cols = sorted(set(e.SPECS['SLP'][1]) | set(self.slp('1', '1')))
        text = '|'.join(cols) + '\n' + '|'.join(self.slp('010101', '20').get(k, '') for k in cols) + '\n\n'
        e.upload(self.home, 'SLP', 'official', MONTH, 'second.txt', io.BytesIO(text.encode()), len(text), dict(mode='include', subs='M164', replace='', override='yes', reason='second half'))
        r = self.generate()
        self.assertEqual(self.advice(r, 'SLP_OVERLAP')['fixes'], ['repeats'])
        r = self.generate('repeats'); self.tied(r)
        self.assertEqual(self.codes(r), [g.REPEAT_NOTE])

    def test_the_rate_can_be_loaded_or_taken_from_of(self):
        self.table('OF', MONTH, [self.of('Receivables', '-200', entered='-100', inv='3950992627R', seq='RAPXYZ', doc='900')])
        self.table('SLP', MONTH, [self.slp('010101', '20', sub='M999')]); self.exchange()
        self.table('CCD', MONTH, [self.ccd_line('0000000007', '100')])
        r = self.generate(); a = self.advice(r, 'OF_CCD_RATE')
        self.assertEqual((a['fixes'], a['go'][0]['page']), (['ccd'], 'rates'))
        self.tied(self.generate('ccd'))
