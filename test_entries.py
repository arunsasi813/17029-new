"""Entries: the accounting built from reviewed lines, its file, and its way through OF back into the pool."""
import json
from contextlib import closing
from datetime import date
from decimal import Decimal

from openpyxl import load_workbook

import accounts
import entries
import offsets
import pool
import reopen
import split
import switches
import tagging
from testkit import Home

READY, WAITING, CLEARED = 'Reviewed entry to be generated', 'Entry generated, waiting for OF', 'Entry posted in OF and cleared'


class Base(Home):
    def setUp(self):
        super().setUp()
        self.scope('M692', 'M164')
        for key, name, nominal, sub in (('RAF', 'RAF', '21150', 'R01'), ('LG', 'LG', '21160', ''), ('REVENUE', 'Revenue', '40010', 'PAX')):
            accounts.save_account(self.home, dict(key=key, name=name, nominal=nominal, sub=sub, text='<ENTRY> <ACCOUNT> <DOC>'), 'boss')
        accounts.save_account(self.home, dict(key='EXCHANGE', name='Exchange', nominal='59000', sub='Z<CUR>', text='<ENTRY> <ACCOUNT> <CUR> <DOC>', single='1'), 'boss')

    def give(self, uid, account=None, to='', *amounts):
        tagging.give(self.home, [uid], dict(account=account, to=to, amounts=[dict(account=a, aed=v, to=t) for a, v, t in amounts]), 'tester')

    def make(self, sub='M692', **q):
        q = dict(sub=sub, comment='Reviewed and cleared in <month>', **q)
        self.seen = entries.preview(self.home, q)
        return entries.generate(self.home, q, self.seen['proof'], 'tester')

    def posted(self, doc, aed, ref, sub='M692', period='2026-10'):
        return self.item(doc, aed, sub, branch='Spreadsheet', ofdoc=ref, tag='Spreadsheet', period=period)

    def line(self, uid):
        return self.sql('SELECT state,comment,remarks FROM item WHERE line_uid=?', uid)[0]

    def states(self, sub='M692', show='all'):
        x = entries.listing(self.home, dict(sub=sub, show=show))
        return [(r[0], s['key'], r[-1]) for r, s in zip(x['rows'], x['states'])]


class Accounting(Base):
    def several(self):
        a = self.item('2858212345', '110', 'M692', ccy='USD', fc='30')
        self.give(a, None, '', ('RAF', '30', ''), ('LG', '20', ''), ('REVENUE', '60', ''))
        for doc, aed, ccy in (('2858212346', '4.10', 'USD'), ('2858212346', '-1.05', 'usd'), ('2858212347', '2', 'EUR'), ('2858212347', '1', 'USD'), ('2858212348', '0.5', ''), ('2858212349', '-9', 'USD')):
            self.give(self.item(doc, aed, 'M692', ccy=ccy), 'EXCHANGE')
        b = self.item('2858212350', '-75.25', 'M692'); self.give(b, 'TRANSFER', 'M164')
        self.item('2858212399', '3', 'M692')  # without the remark
        done = self.make(month='2026-12')
        self.assertEqual((done['id'], done['docs'], done['lines'], done['to']), ('E2A2A', 6, 10, ['M164']))
        self.b = b
        x = entries.detail(self.home, dict(id='E2A2A', size=100, view='rows')); self.assertEqual(x['headers'], entries.ROW_HEAD)
        return x, [r[1:8] + [r[9]] for r in x['rows']]

    def test_exchange_by_currency_under_a_code_of_its_own(self):
        """Exchange has no line for each document: one for each currency on both sides, found again by its reconciliation code."""
        x, rows = self.several()
        day = date.today().strftime('%m%d%y'); aed, eur, usd = (f'{k}{day}692' for k in ('AED', 'EUR', 'USD'))
        self.assertEqual(entries.code_of('M164', 'usd', date(2026, 12, 29)), 'USD122926164')
        self.assertEqual(rows, [
            *[[d, d, *r] for d, *r in (
                ['2858212345', '17029', 'M692', '', '', '110.00', 'E2A2A RAF, LG, Revenue 2858212345'], ['2858212345', '21150', 'R01', '', '30.00', '', 'E2A2A RAF 2858212345'],
                ['2858212345', '21160', '', '', '20.00', '', 'E2A2A LG 2858212345'], ['2858212345', '40010', 'PAX', '', '60.00', '', 'E2A2A Revenue 2858212345'],
                ['2858212350', '17029', 'M692', '', '75.25', '', 'E2A2A Other subnominal M164 2858212350'], ['2858212350', '17029', 'M164', '', '', '75.25', 'E2A2A Other subnominal 2858212350'])],
            ['', aed, '17029', 'M692', '', '', '0.50', f'E2A2A Exchange {aed}'], ['', aed, '59000', 'ZAED', '', '0.50', '', f'E2A2A Exchange AED {aed}'],
            ['', eur, '17029', 'M692', '', '', '2.00', f'E2A2A Exchange {eur}'], ['', eur, '59000', 'ZEUR', '', '2.00', '', f'E2A2A Exchange EUR {eur}'],
            ['', usd, '17029', 'M692', '', '4.95', '', f'E2A2A Exchange {usd}'], ['', usd, '59000', 'ZUSD', '', '', '4.95', f'E2A2A Exchange USD {usd}']])  # 4.10 - 1.05 + 1.00 - 9.00
        self.assertEqual(sum(Decimal(r[5] or 0) - Decimal(r[6] or 0) for r in rows), 0)
        self.assertEqual((self.seen['docs'], self.seen['codes'], self.seen['total'], self.seen['doc_rows'][2:]), (6, 5, 5, [[aed, 1, '0.50', 'Exchange 0.50'], [eur, 1, '2.00', 'Exchange 2.00'], [usd, 4, '-4.95', 'Exchange -4.95']]))
        # The file for OF has the code as well, also with columns of one's own that say <DOC>.
        path = self.home / 'entry.xlsx'; entries.export(self.home, 'E2A2A', path); wb = load_workbook(path)
        at = [c.value for c in wb['Entry'][1]].index('Reconciliation Code'); self.assertEqual({r[at].value for r in wb['Entry'].iter_rows(min_row=2)}, {'2858212345', '2858212350', aed, eur, usd})
        self.assertEqual([c.value for c in wb['Lines'][1]], list(entries.LINE_HEAD))
        accounts.save_layout(self.home, [['Code', '<DOC>'], ['Nominal', '<NOMINAL>'], ['Net', '<AMOUNT>']], 'boss'); entries.export(self.home, 'E2A2A', path)
        self.assertIn(usd, [r[0].value for r in load_workbook(path)['Entry'].iter_rows()])
        # The lines keep the comment for their own document, and the entry shows them under their code.
        track = entries.detail(self.home, dict(id='E2A2A', size=100)); self.assertEqual((track['view'], track['headers'], track['total']), ('track', entries.TRACK, 10))
        mine = [r for r in track['rows'] if r[0] == usd]
        self.assertEqual([(r[1], r[7], r[8], r[10], r[11]) for r in mine], [('2858212346', '4.10', 'Open', '-4.95', 'Waiting for its posting'), ('2858212346', '-1.05', 'Open', '', ''), ('2858212347', '1.00', 'Open', '', ''), ('2858212349', '-9.00', 'Open', '', '')])
        # A currency can be left out like a document.
        entries.cancel(self.home, 'E2A2A', 'Again', 'tester')
        x = entries.preview(self.home, dict(sub='M692', skip=[usd])); self.assertEqual((x['codes'], x['skipped'], x['docs']), (4, 1, 4))

    def test_exchange_in_one_line_without_the_option(self):
        switches.save(self.home, 'entry-currency', '0', 'boss', switches.ENTRIES)
        x, rows = self.several(); b = self.b
        self.assertTrue(all(r[0] == r[1] for r in rows)); rows = [r[1:] for r in rows]
        self.assertEqual(rows, [
            ['2858212345', '17029', 'M692', '', '', '110.00', 'E2A2A RAF, LG, Revenue 2858212345'],
            ['2858212345', '21150', 'R01', '', '30.00', '', 'E2A2A RAF 2858212345'],
            ['2858212345', '21160', '', '', '20.00', '', 'E2A2A LG 2858212345'],
            ['2858212345', '40010', 'PAX', '', '60.00', '', 'E2A2A Revenue 2858212345'],
            ['2858212346', '17029', 'M692', '', '', '3.05', 'E2A2A Exchange 2858212346'],
            ['2858212347', '17029', 'M692', '', '', '3.00', 'E2A2A Exchange 2858212347'],
            ['2858212348', '17029', 'M692', '', '', '0.50', 'E2A2A Exchange 2858212348'],
            ['2858212349', '17029', 'M692', '', '9.00', '', 'E2A2A Exchange 2858212349'],
            ['2858212350', '17029', 'M692', '', '75.25', '', 'E2A2A Other subnominal M164 2858212350'],
            ['2858212350', '17029', 'M164', '', '', '75.25', 'E2A2A Other subnominal 2858212350'],
            ['', '59000', 'ZUSD', '', '', '5.95', 'E2A2A Exchange USD'],      # 4.10 - 1.05 - 9.00
            ['', '59000', 'ZAED', '', '3.50', '', 'E2A2A Exchange AED']])     # two currencies on a document, or none: AED
        self.assertEqual(sum(Decimal(r[4] or 0) - Decimal(r[5] or 0) for r in rows), 0)
        self.assertEqual(self.line(b), ('open', 'Reviewed and cleared in Dec 2026', WAITING))
        self.assertEqual(self.seen['rows'][0][-1], 'E…… RAF, LG, Revenue 2858212345')
        self.assertEqual((self.seen['debit'], self.seen['by'][0], x['comment'], self.sql('SELECT debit FROM entry')[0][0]), ('197.75', ['RAF', 1, '30.00'], 'Reviewed and cleared in Dec 2026', '197.75'))

    def test_what_is_left_out_and_what_stops_an_entry(self):
        a, b = self.item('1', '10', 'M692'), self.item('2', '20', 'M692')
        self.give(a, 'RAF'); self.give(b, 'LG')
        self.item('3', '30', 'M692'); self.save("UPDATE item SET remarks=? WHERE doc='3'", READY)
        x = entries.preview(self.home, dict(sub='M692', accounts=['RAF']))
        self.assertEqual((x['docs'], x['others'], x['without'], x['problems']), (1, 1, [1, '30.00'], []))
        x = entries.preview(self.home, dict(sub='M692', skip=['1'])); self.assertEqual((x['docs'], x['skipped'], x['doc_rows']), (1, 1, [['2', 1, '20.00', 'LG 20.00']]))
        accounts.save_account(self.home, dict(key='LG', name='LG', nominal='', text=''), 'boss')
        self.assertIn('Enter the nominal of LG', entries.preview(self.home, dict(sub='M692'))['problems'][0])
        with self.assertRaisesRegex(ValueError, 'changed after the preview'):
            entries.generate(self.home, dict(sub='M692', accounts=['RAF']), 'x', 'tester')
        with self.assertRaisesRegex(ValueError, 'outside your assignments'):
            entries.preview(self.home, dict(sub='M692'), {'M164'})
        with self.assertRaisesRegex(ValueError, '<mnth> is not a variable'):
            entries.preview(self.home, dict(sub='M692', comment='Cleared <mnth>'))

    def test_variables_in_the_comment_of_a_line(self):
        a, b, c = self.item('1', '5', 'M692'), self.item('2', '6', 'M692'), self.item('3', '7', 'M692')
        for uid, text in ((a, 'Reviewed and cleared in <month>, <ENTRY>'), (b, 'Asked <Airline>  by mail'), (c, '')):
            tagging.give(self.home, [uid], dict(account='RAF', comment=text), 'tester')
        q = dict(sub='M692', month='2026-12')
        x = entries.preview(self.home, q)
        self.assertEqual((x['comment'], x['filled']), ('', 1))
        done = entries.generate(self.home, q, x['proof'], 'tester')
        self.assertEqual([self.line(u)[1] for u in (a, b, c)], [f'Reviewed and cleared in Dec 2026, {done["id"]}', 'Asked <Airline>  by mail', ''])
        entries.cancel(self.home, done['id'], 'Not posted', 'tester')
        self.assertEqual(self.line(a)[1], 'Reviewed and cleared in <month>, <ENTRY>')
        self.make(accounts=['RAF']); self.assertEqual(entries.preview(self.home, dict(sub='M692', accounts=['RAF']))['docs'], 0)
        with self.assertRaisesRegex(ValueError, 'No line with this remark'):
            self.make(accounts=['RAF'])

    def test_lines_of_an_entry_are_left_alone(self):
        a = self.item('5', '10', 'M692'); self.give(a, 'RAF')
        self.item('5', '-10', 'M692'); self.make()
        out = offsets.generate(self.home, 'M692', '1', 'exchange'); self.assertEqual((out['auto'], out['entry_docs']), (0, 0))  # its own refund does not take it away
        with self.assertRaisesRegex(ValueError, 'is in entry E2A2A'):
            split.split(self.home, a, [dict(aed='4'), dict(aed='6')], 'no', 'tester')
        with self.assertRaisesRegex(ValueError, 'in entry E2A2A'):
            self.give(a, 'LG')
        self.assertEqual(pool.opening_status(self.home, 'M692')['reason'], 'An accounting entry already depends on this opening pool.')

    def test_file_with_the_standard_and_with_own_columns(self):
        a = self.item('2858212345', '110', 'M692'); self.give(a, None, '', ('RAF', '30.5', ''), ('LG', '79.5', '')); self.make(month='2026-12')
        path = self.home / 'entry.xlsx'
        self.assertEqual(entries.file_name(self.home, 'e2a2a'), 'E2A2A_M692_2026-12.xlsx')
        entries.export(self.home, 'E2A2A', path)
        wb = load_workbook(path); self.assertEqual(wb.sheetnames, ['Entry', 'Totals', 'Lines', 'About'])
        self.assertEqual([[c.value for c in r] for r in wb['Entry'].iter_rows()], [[h for h, _ in accounts.LAYOUT],
                         ['E2A2A', 1, 'Dec 2026', '17029', 'M692', None, 'AED', None, 110, '2858212345', 'E2A2A RAF, LG 2858212345'],
                         ['E2A2A', 2, 'Dec 2026', '21150', 'R01', None, 'AED', 30.5, None, '2858212345', 'E2A2A RAF 2858212345'],
                         ['E2A2A', 3, 'Dec 2026', '21160', None, None, 'AED', 79.5, None, '2858212345', 'E2A2A LG 2858212345']])
        self.assertEqual([[c.value for c in r] for r in wb['Totals'].iter_rows()][-1], ['Total', None, None, 110, 110])
        accounts.save_layout(self.home, [['Account', '<NOMINAL>-<SUBNOMINAL>'], ['Net', '<AMOUNT>'], ['Text', '<MONTH>/<SUBNO>: AED <AMOUNT>']], 'boss')
        entries.export(self.home, 'E2A2A', path)
        self.assertEqual([[c.value for c in r] for r in load_workbook(path)['Entry'].iter_rows()][1], ['17029-M692', -110, 'Dec 2026/692: AED -110.00'])


class Arrival(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = self.item('11', '100', 'M692'), self.item('12', '-40', 'M692'), self.item('12', '15', 'M692')
        self.give(self.a, 'TRANSFER', 'M164'); self.give(self.b, 'RAF'); self.give(self.c, 'LG')
        self.make(month='2026-10')

    def test_reference_then_postings_then_cleared(self):
        self.assertEqual(self.states(), [('E2A2A', 'reference', 'Not seen in OF yet')])
        self.assertEqual(entries.set_ref(self.home, '26-10/0551', 'tester', ident='E2A2A')['found'], 0)
        self.assertEqual(self.states()[0][1:], ('waiting', 'Waiting for Oct 2026'))
        self.save("UPDATE scope SET last='2026-10' WHERE sub='M692'"); self.assertEqual(self.states()[0][1:], ('late', 'Not found in OF up to Oct 2026'))
        with self.assertRaisesRegex(ValueError, 'No posting of OF 26-10/0551 agrees'):
            entries.clear(self.home, 'E2A2A', '', 'tester')
        self.posted('11', '-100', '26-10/0551'); self.posted('12', '25', '26-10/0551'); self.posted('13', '7', '26-10/0551')
        self.assertEqual(self.states()[0][1:], ('found', 'Posting found in OF'))
        check = entries.detail(self.home, dict(id='E2A2A', view='check'))
        self.assertEqual(check['rows'], [['11', 1, '100.00', '-100.00', '0.00', 'Agrees'], ['12', 2, '-25.00', '25.00', '0.00', 'Agrees'], ['13', 0, '0.00', '7.00', '7.00', 'Posted, not in the entry']])
        done = entries.clear(self.home, 'E2A2A', '', 'tester')
        self.assertEqual((done['docs'], done['lines'], done['difference'], done['left']), (2, 5, '0.00', 0))
        self.assertEqual((self.states(), self.states(show='open'), self.line(self.a)), ([('E2A2A', 'cleared', 'Cleared')], [], ('offset', 'Reviewed and cleared in Oct 2026', CLEARED)))
        self.assertEqual(self.sql("SELECT doc,aed FROM item WHERE state='open'"), [('13', '7.00')])
        # Reopening one document brings it back into the entry; reconciling again clears it again.
        reopen.reopen(self.home, done['code'] + '/G001', 'tester', proof=reopen.reopen(self.home, done['code'] + '/G001', 'tester')['proof'], reason='Look again')
        self.assertEqual((self.states()[0][2], self.line(self.a)[2]), ('2 of 3 lines cleared. Posting found in OF', WAITING))
        out = offsets.generate(self.home, 'M692', '0', 'exchange'); self.assertEqual((out['entries'], out['entry_docs'], self.line(self.a)[0]), (1, 1, 'offset'))

    def test_small_difference_and_a_document_that_differs(self):
        entries.set_ref(self.home, '000551', 'tester', ident='E2A2A')
        self.posted('11', '-99.99', '551'); self.posted('12', '20', '0551'); self.posted('99', '3', '551')  # leading zeros do not matter
        done = entries.clear(self.home, 'E2A2A', '', 'tester')
        self.assertEqual((done['docs'], done['difference'], done['left']), (1, '0.01', 1))
        self.assertEqual(self.sql("SELECT aed,filename FROM item WHERE branch='Exchange Impact'"), [('0.01', 'Offset ' + done['code'])])
        self.assertEqual(self.states()[0][1:], ('differs', '1 of 3 lines cleared. Posted in OF with other amounts'))
        self.assertEqual(entries.detail(self.home, dict(id='E2A2A', view='check'))['rows'], [['12', 2, '-25.00', '20.00', '-5.00', 'Differs'], ['99', 0, '0.00', '3.00', '3.00', 'Posted, not in the entry']])
        done = entries.cancel(self.home, 'E2A2A', 'Posted with another amount', 'tester'); self.assertEqual((done['state'], done['lines']), ('closed', 2))
        self.assertEqual((self.line(self.b), self.states()[0][1:]), (('open', '', READY), ('closed', 'Closed: 1 of 3 lines cleared')))

    def test_posted_as_one_line(self):
        self.posted('', '-75', '551'); entries.set_ref(self.home, 'E2A2A\t551', 'tester')
        done = entries.clear(self.home, 'E2A2A', '0', 'tester'); self.assertEqual((done['docs'], done['lines'], self.states()[0][1]), (1, 4, 'cleared'))

    def test_reference_is_suggested_when_the_postings_are_there(self):
        self.posted('11', '-100', '551'); self.posted('12', '25', '551'); self.posted('11', '-100', '552')
        self.assertEqual(entries.listing(self.home, {})['states'][0], dict(id='E2A2A', key='reference', suggest='551'))
        for text, why in (('E2A2A 5 5!', 'not an OF document'), ('E2A2A', 'Write one entry on each line'), ('E4BSV 551', 'was not found')):
            with self.assertRaisesRegex(ValueError, why):
                entries.set_ref(self.home, text, 'tester')

    def test_remarks_renamed_while_an_entry_waits(self):
        accounts.save_remark(self.home, dict(key='WAITING', text='In an entry', rename='1'), 'boss')
        accounts.save_remark(self.home, dict(key='READY', text='Ready for entry', rename='1'), 'boss')
        self.assertEqual(self.line(self.a)[2], 'In an entry')
        entries.cancel(self.home, 'E2A2A', 'Again', 'tester'); self.assertEqual(self.line(self.a)[2], 'Ready for entry')

    def test_cancelled_as_a_whole(self):
        entries.cancel(self.home, 'E2A2A', 'Wrong month', 'tester')
        self.assertEqual((self.line(self.a), self.states()[0][1]), (('open', '', READY), 'cancelled'))
        self.assertEqual(self.sql("SELECT entry,account,to_sub FROM item_account WHERE line_uid=?", self.a), [('', 'TRANSFER', 'M164')])
        self.assertEqual((entries.incoming(self.home, {})['total'], entries.incoming(self.home, dict(show='all'))['rows'][0][7]), (0, 'Cancelled'))
        self.assertEqual(self.make(month='2026-11')['id'], 'E5G92')
        with self.assertRaisesRegex(ValueError, 'E2A2A is cancelled'):
            entries.set_ref(self.home, '5', 'tester', ident='E2A2A')

    def test_exchange_posted_by_currency_is_found_by_its_code(self):
        """The posting has the code and no document of the lines: it clears them, also when nobody knows its OF number."""
        x, y, z = self.item('21', '3', 'M692', ccy='USD'), self.item('22', '-1', 'M692', ccy='USD'), self.item('23', '4', 'M692', ccy='EUR')
        for uid in (x, y, z):
            self.give(uid, 'EXCHANGE')
        ident = self.make(month='2026-10', accounts=['EXCHANGE'])['id']; usd, eur = entries.code_of('M692', 'USD'), entries.code_of('M692', 'EUR')
        self.posted(usd, '-2', '777'); self.posted(eur, '-4', '777')
        self.assertEqual({s['id']: s['suggest'] for s in entries.listing(self.home, {})['states']}[ident], '777')
        entries.set_ref(self.home, '777', 'tester', ident=ident)
        t = entries.detail(self.home, dict(id=ident)); self.assertEqual([(r[0], r[9], r[10], r[11]) for r in t['rows'] if r[11]], [(eur, '-4.00', '0.00', 'Posted as in the entry'), (usd, '-2.00', '0.00', 'Posted as in the entry')])
        self.assertEqual((t['track']['codes'], t['track']['posted'], t['track']['open'], t['track']['others']), (2, 2, '0.00', []))
        out = offsets.generate(self.home, 'M692', '0', 'exchange'); self.assertEqual((out['entries'], out['entry_docs'], out['entry_lines'], [self.line(u)[0] for u in (x, y, z)]), (1, 2, 5, ['offset'] * 3))
        t = entries.detail(self.home, dict(id=ident)); self.assertEqual([r[8] for r in t['rows']], [f"Cleared in {out['entry_codes']}/G001", *[f"Cleared in {out['entry_codes']}/G002"] * 2]); self.assertEqual(t['track']['cleared'], 3)

    def test_the_line_values_now_against_the_document(self):
        """What the entry took, what OF posted, and what is open for the document now, also of lines that are not in the entry."""
        self.item('12', '7', 'M692'); entries.set_ref(self.home, '551', 'tester', ident='E2A2A'); self.posted('176-11', '-60', '551')
        rows = entries.detail(self.home, dict(id='E2A2A'))['rows']
        self.assertEqual([(r[0], r[2], r[7], r[8], r[9], r[10], r[11]) for r in rows], [('11', self.a, '100.00', 'Open', '', '100.00', 'Waiting for its posting'), ('12', self.b, '-40.00', 'Open', '', '-18.00', 'Waiting for its posting'), ('12', self.c, '15.00', 'Open', '', '', '')])
        t = entries.detail(self.home, dict(id='E2A2A'))['track']; self.assertEqual(t['others'], [['176-11', '-60.00']])
        self.posted('11', '-60', '551'); self.assertEqual(entries.detail(self.home, dict(id='E2A2A'))['rows'][0][9:12], ['-60.00', '40.00', 'Posted with a difference of 40.00'])

    def test_lines_go_free_without_the_option(self):
        """Without it the reconciliation takes the lines of an entry like any other, as somebody may want."""
        refund = self.item('11', '-100', 'M692')
        self.assertEqual(offsets.generate(self.home, 'M692', '0', 'exchange')['auto'], 0)
        switches.save(self.home, 'entry-keep', '0', 'boss', switches.ENTRIES)
        self.assertEqual((offsets.generate(self.home, 'M692', '0', 'exchange')['auto'], self.line(refund)[0], self.line(self.a)[0]), (1, 'offset', 'offset'))
        self.assertEqual(self.states()[0][2], '1 of 3 lines cleared. Not seen in OF yet')

    def test_the_receiving_subnominal_is_told(self):
        switches.save(self.home, 'entry-allocate', '0', 'boss', switches.ENTRIES)  # with it: test_allocations.py
        mine = self.item('11', '-100', 'M164')
        x = entries.incoming(self.home, {}, {'M164'})
        self.assertEqual((x['total'], x['rows'][0][:8]), (1, ['E2A2A', 'M692', 'M164', 'Oct 2026', 1, '100.00', '', 'Entry taken']))
        self.assertEqual(entries.incoming(self.home, {}, {'M692'})['total'], 0)
        d = entries.incoming_detail(self.home, dict(id='E2A2A', sub='M164'), {'M164'})
        self.assertEqual((d['rows'], d['clears'], d['seen']), ([['11', '100.00', 1, '-100.00', '0.00', 'Nets to zero']], 1, None))
        self.assertEqual(entries.todo(self.home, {'M164'})['new'], 1)
        with closing(offsets.connect(self.home)) as c:
            self.assertEqual(entries.marks(c, [(mine, 'M164', '11'), (self.a, 'M692', '11')]), {mine: ('', '', 'From M692 E2A2A: 100.00'), self.a: ('Other subnominal M164', 'E2A2A', '')})
        entries.seen(self.home, 'E2A2A', 'M164', 'other'); self.assertEqual((entries.incoming(self.home, {})['total'], entries.incoming(self.home, dict(show='all'))['total']), (0, 1))
        got = self.posted('11', '100', '551', 'M164')
        entries.set_ref(self.home, '551', 'tester', ident='E2A2A')
        self.assertEqual(self.line(got)[1], 'From M692, entry E2A2A')
        self.assertEqual(entries.incoming(self.home, dict(show='all'))['rows'][0][7], 'In the pool')
        self.assertEqual(entries.incoming_detail(self.home, dict(id='E2A2A', sub='M164'))['rows'], [['11', '100.00', 2, '0.00', '0.00', 'Posted. Nets to zero']])
        self.assertEqual(entries.detail(self.home, dict(id='E2A2A'), {'M164'})['to'], ['M164'])  # the receiver can open it
        with self.assertRaisesRegex(ValueError, 'outside your assigned'):
            entries.detail(self.home, dict(id='E2A2A'), {'M200'})


class ThroughOF(Base):
    """The whole way: exception lines of September, an entry, and its postings in the OF file of October."""
    def test_postings_of_the_next_month_clear_the_entry(self):
        a = self.item('2858212345', '110', 'M692'); b = self.item('2858212346', '-30', 'M692')
        self.save("UPDATE scope SET balance='80' WHERE sub='M692'")
        self.give(a, 'RAF'); self.give(b, 'TRANSFER', 'M164'); self.make()
        entries.set_ref(self.home, '262510777', 'tester', ident='E2A2A')
        post = lambda doc, aed, sub: self.of('Spreadsheet', aed, '2026-10', sub, doc='262510777', ccy='AED') | {'Reconciliation Code': doc}
        self.table('OF', '2026-10', [post('2858212345', '-110', 'M692'), post('2858212346', '30', 'M692'), post('2858212346', '-30', 'M164')])
        self.table('SLP', '2026-10', [self.slp('1', '1', sub='M999')]); self.exchange('2026-10')
        run = self.generate(subs='M692,M164', period='2026-10')
        self.assertEqual([r[2] for r in run['summary']], ['TIED TO OF (draft)'] * 2, json.dumps(run['issues'][:3]))
        pool.release(self.home, run['run'], 'M692', '2026-10', '0'); pool.release(self.home, run['run'], 'M164', '2026-10', '-30')
        self.assertEqual(self.sql("SELECT comment FROM item WHERE sub='M164'"), [('From M692, entry E2A2A',)])  # said when the month was released
        self.assertEqual(entries.todo(self.home)['found'], ['E2A2A'])
        out = offsets.generate(self.home, 'M692', '0.01', 'exchange')
        self.assertEqual((out['entry_docs'], out['auto'], self.states()[0][1]), (2, 0, 'cleared'))
        self.assertEqual(self.sql("SELECT count(*) FROM item WHERE sub='M692' AND state='open'"), [(0,)])
