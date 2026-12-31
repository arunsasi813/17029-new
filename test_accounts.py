"""Accounts, the list of final remarks, the list of subnominals, and accounts given to open lines."""
from decimal import Decimal

from openpyxl import load_workbook

import accounts
import lookup
import offsets
import pool
import reports
import review
import split
import tagging
from testkit import Home

READY = 'Reviewed entry to be generated'


class Setup(Home):
    def test_accounts_of_a_new_workspace_and_changes(self):
        x = accounts.read(self.home)
        self.assertEqual([(a['name'], a['nominal'], a['sub'], a['single']) for a in x['accounts']],
                         [('17029', '17029', '<SUB>', 0), ('RAF', '', '', 0), ('LG', '', '', 0), ('Revenue', '', '', 0), ('Exchange', '', 'Z<CUR>', 1), ('Other subnominal', '17029', '<TO>', 0)])
        self.assertEqual(self.sql('SELECT count(*) FROM account')[0][0], 0)  # only what was changed is stored
        accounts.save_account(self.home, dict(key='RAF', name='RAF claims', nominal='21150', sub='R<CUR>', centre='100', text='<ENTRY> RAF <DOC>', active='1', place='1'), 'boss')
        new = accounts.save_account(self.home, dict(name='Bank charges', nominal='55001', single='1'), 'boss')
        self.assertEqual((new['key'], accounts.save_account(self.home, dict(name='Waiver', nominal='55002'), 'boss')['key']), ('A1', 'A2'))
        names = {a['key']: a for a in accounts.read(self.home)['accounts']}
        self.assertEqual((names['RAF']['name'], names['RAF']['nominal'], names['A1']['single'], names['A1']['place']), ('RAF claims', '21150', 1, 6))
        for q, why in ((dict(name='Bank Charges'), 'already an account'), (dict(name='Remarks'), 'column of the Excel list'), (dict(name='Final remarks'), 'column of the Excel list'), (dict(name='=x'), 'Name:'), (dict(name='X', nominal='<BANK>'), '<BANK> is not a variable'),
                       (dict(key='TRANSFER', name='Other', nominal='17029', sub='M1'), 'needs <TO>'), (dict(key='OWN', nominal=''), 'needs its nominal'), (dict(key='A9', name='X'), 'not found')):
            with self.assertRaisesRegex(ValueError, why):
                accounts.save_account(self.home, q, 'boss')
        accounts.save_account(self.home, dict(key='LG', nominal='21160'), 'boss')  # what is left out stays
        self.assertEqual([(a['name'], a['nominal'], a['place']) for a in accounts.read(self.home)['accounts'] if a['key'] == 'LG'], [('LG', '21160', 2)])
        accounts.remove_account(self.home, 'A2', 'boss')
        with self.assertRaisesRegex(ValueError, 'cannot be removed'):
            accounts.remove_account(self.home, 'RAF', 'boss')
        self.assertEqual([r[1:] for r in accounts.read(self.home)['history'][:2]], [['Account Waiver', 'Removed', 'boss'], ['Account LG', 'nominal: blank → 21160', 'boss']])

    def test_remarks_list(self):
        self.scope('M164')
        a, b = self.item('1', '5'), self.item('2', '6')
        self.save("UPDATE item SET remarks='Pending with bank' WHERE line_uid IN (?,?)", a, b)
        self.assertEqual(accounts.lists(self.home)['remarks'], [READY, 'Entry generated, waiting for OF', *review.KINDS.values()])
        self.assertEqual(accounts.read(self.home)['unlisted'], [['Pending with bank', 2]])
        self.assertEqual(accounts.add_remarks(self.home, ['Pending  with bank', 'pending with BANK', 'With RAF'], 'boss')['added'], 2)
        self.assertEqual(accounts.read(self.home)['unlisted'], [])
        key = next(r['key'] for r in accounts.read(self.home)['remarks'] if r['text'] == 'Pending with bank')
        self.assertEqual(accounts.save_remark(self.home, dict(key=key, text='With the bank', rename='1'), 'boss')['lines'], 2)
        self.assertEqual(self.sql('SELECT DISTINCT remarks,annotation_version FROM item'), [('With the bank', 1)])
        accounts.save_remark(self.home, dict(key=key, text='With the bank', active='0'), 'boss')
        self.assertNotIn('With the bank', accounts.lists(self.home)['remarks'])
        for q, why in ((dict(text='with raf'), 'already in the list'), (dict(key='READY', text='Ready', active='0'), 'stays in the list'), (dict(text=''), '1 to 200')):
            with self.assertRaisesRegex(ValueError, why):
                accounts.save_remark(self.home, q, 'boss')
        accounts.save_remark(self.home, dict(key='READY', text='Ready for entry'), 'boss')
        self.assertEqual(accounts.lists(self.home)['ready'], 'Ready for entry')
        accounts.remove_remark(self.home, key, 'boss'); self.assertEqual(accounts.read(self.home)['unlisted'], [['With the bank', 2]])

    def test_subnominals_in_use_or_not(self):
        self.scope('M692')
        accounts.save_subs(self.home, 'Subnominal\tName\nM164\tRefunds\n17029-200\tCargo\n300;Agents\nM45', 'boss')
        self.assertEqual(accounts.lists(self.home)['subs'], [['M45', '', False], ['M164', 'Refunds', False], ['M200', 'Cargo', False], ['M300', 'Agents', False], ['M692', '', True]])
        with self.assertRaisesRegex(ValueError, 'Line 2: "XY" is not a subnominal'):
            accounts.save_subs(self.home, 'M1\nXY', 'boss')
        with self.assertRaisesRegex(ValueError, 'because this app works on it'):
            accounts.remove_sub(self.home, 'M692', 'boss')
        self.table('OF', '2026-09', [self.of('Spreadsheet', '1', sub='M164'), self.of('Spreadsheet', '1', sub='M511'), self.of('Spreadsheet', '1', sub='M9') | {'Nominal': '11111'}])
        self.assertEqual(accounts.subs_from_of(self.home, 'boss')['added'], 1)
        self.assertIn(['M511', '', False], accounts.lists(self.home)['subs'])

    def test_entry_file_columns_and_variables(self):
        for columns, why in (([['A', '<DEBIT>'], ['B', '<NOMINAL>']], 'needs the amounts'), ([['A', '<AMOUNT>']], 'needs the nominal'), ([['A', '<AMOUNT>'], ['a', '<NOMINAL>']], 'same heading'), ([['A', '<WHAT>']], 'not a variable')):
            with self.assertRaisesRegex(ValueError, why):
                accounts.save_layout(self.home, columns, 'boss')
        accounts.save_layout(self.home, [['Account', '<NOMINAL>.<SUBNOMINAL>'], ['', ''], ['Amount', '<AMOUNT>']], 'boss')
        x = accounts.read(self.home); self.assertEqual((x['layout'], x['standard']), ([['Account', '<NOMINAL>.<SUBNOMINAL>'], ['Amount', '<AMOUNT>']], False))
        accounts.save_layout(self.home, [], 'boss'); self.assertTrue(accounts.read(self.home)['standard'])
        self.assertEqual([accounts.currency(x) for x in (['usd', 'USD'], ['USD', 'EUR'], ['', None], ['USD', ''], ['aed'])], ['USD', 'AED', 'AED', 'AED', 'AED'])
        self.assertEqual(accounts.fill('Reviewed and cleared in <month>', dict(MONTH=accounts.month_text('2026-12'))), 'Reviewed and cleared in Dec 2026')
        self.assertEqual(accounts.fill('RAF <TO> done', {}), 'RAF done')


class Give(Home):
    def setUp(self):
        super().setUp()
        self.scope('M692', 'M164')
        accounts.save_subs(self.home, 'M200 Cargo', 'boss')
        self.a = self.item('2858212345', '110', 'M692', ccy='USD', fc='29.95', tag='Sale')
        self.b, self.c = self.item('2858212346', '-45.5', 'M692'), self.item('2858212346', '12.25', 'M692')
        self.d = self.item('', '-3.4', 'M692', branch='Exchange Impact')

    def line(self, uid):
        r = self.sql('SELECT i.aed,i.state,i.comment,i.remarks,a.account,a.to_sub FROM item i LEFT JOIN item_account a USING(line_uid) WHERE line_uid=?', uid)
        return r[0]

    def parts(self, uid):
        return self.sql('SELECT p.aed,p.fc,p.doc,p.comment,p.remarks,a.account,a.to_sub FROM item i JOIN item p ON p.parent=i.id LEFT JOIN item_account a ON a.line_uid=p.line_uid WHERE i.line_uid=? ORDER BY p.id', uid)

    def filled(self, change, **more):
        """The downloaded list, filled in by change(sheet, column number by heading, row number by Line ID), read back."""
        path = self.home / 'list.xlsx'
        tagging.template(self.home, path, 'M692', **more)
        wb = load_workbook(path)
        ws = wb['Exceptions']
        head = {c.value: c.column for c in ws[1]}
        rows = {ws.cell(n, 1).value: n for n in range(2, ws.max_row + 1)}
        change(ws, head, rows)
        wb.save(path)
        return dict(lookup.read_file(path, 'Exceptions'), named=True)

    def load(self, data, allowed=None):
        seen = tagging.check(self.home, data, allowed)
        done = tagging.apply(self.home, data, seen['proof'], 'tester', allowed) if seen['lines'] else None
        return seen, done

    def test_list_has_drop_downs_and_the_chosen_account_columns(self):
        path = self.home / 'list.xlsx'
        self.assertEqual(tagging.template(self.home, path, 'M692', chosen=['RAF', 'LG'])['lines'], 4)
        ws = load_workbook(path)['Exceptions']
        head = [c.value for c in ws[1]]
        self.assertEqual(head[9:], ['Accounted AED', 'Current final remarks', 'Current comment', 'Entry', 'RAF', 'LG', 'Transfer to', 'Transfer amount', 'Final remarks', 'Comment', 'Notes'])
        lists = {str(v.sqref).split(':')[0][:-1]: v.formula1 for v in ws.data_validations.dataValidation if v.type == 'list'}
        self.assertEqual(lists, {'M': 'Lists!$A$2:$A$7', 'P': 'Lists!$B$2:$B$4', 'R': 'Lists!$C$2:$C$8'})  # with the five review comments
        wb = load_workbook(path); self.assertEqual([[c.value for c in r] for r in wb['Lists'].iter_rows()][:4], [['Entry', 'Subnominal', 'Final remarks', 'Subnominal name'], ['RAF', 'M164', READY, None],
                                                                                                             ['LG', 'M200', 'Entry generated, waiting for OF', 'Cargo'], ['Revenue', 'M692', review.KINDS['OPEN'], None]])
        with self.assertRaisesRegex(ValueError, 'No open line fits'):
            tagging.template(self.home, path, 'M164')

    def test_one_line_shared_over_three_accounts_and_the_rest_stays_open(self):
        def fill(ws, head, rows):
            for name, v in (('RAF', 30), ('LG', 20), ('Revenue', 50.004), ('Comment', 'Checked with RAF')):
                ws.cell(rows[self.a], head[name], v)
            ws.cell(rows[self.b], head['Entry'], 'Exchange'); ws.cell(rows[self.c], head['Entry'], 'exchange'); ws.cell(rows[self.d], head['Entry'], 'Exchange')
        seen, done = self.load(self.filled(fill))
        self.assertEqual((seen['lines'], seen['split'], seen['whole'], seen['rest'], seen['problems']), (4, 1, 3, [1, '10.00'], 0))
        self.assertEqual(seen['totals'], [['Exchange', 3, '-36.65'], ['LG', 1, '20.00'], ['RAF', 1, '30.00'], ['Revenue', 1, '50.00']])
        self.assertIn('RAF 30.00; LG 20.00; Revenue 50.00; new open line 10.00; Checked with RAF', [r[-1] for r in seen['shown']])
        self.assertEqual((done['lines'], done['parts'], done['rest']), (4, 4, 1))
        self.assertEqual(self.parts(self.a), [('30.00', '8.17', '2858212345', 'Checked with RAF', READY, 'RAF', ''), ('20.00', '5.45', '2858212345', 'Checked with RAF', READY, 'LG', ''),
                                              ('50.00', '13.61', '2858212345', 'Checked with RAF', READY, 'REVENUE', ''), ('10.00', '2.72', '2858212345', '', '', None, None)])
        self.assertEqual((self.line(self.a)[1], self.line(self.b)), ('superseded', ('-45.50', 'open', '', READY, 'EXCHANGE', '')))
        self.assertEqual(sum(Decimal(r[0]) for r in self.sql("SELECT aed FROM item WHERE state='open'")), Decimal('73.35'))

    def test_transfers_signs_and_several_rows_of_a_line(self):
        def fill(ws, head, rows):
            n = rows[self.b]  # a credit: the amounts are typed without the minus
            ws.cell(n, head['Transfer to'], 'M164'); ws.cell(n, head['Transfer amount'], 20)
            extra = ws.max_row + 1
            ws.cell(extra, 1, self.b); ws.cell(extra, head['Transfer to'], 'M200'); ws.cell(extra, head['Transfer amount'], 5.5); ws.cell(extra, head['Comment'], 'Cargo part')
            ws.cell(rows[self.a], head['Entry'], 'Other subnominal'); ws.cell(rows[self.a], head['Transfer to'], 'M164')
            ws.cell(rows[self.c], head['Entry'], 'RAF'); ws.cell(rows[self.c], head['LG'], 2.25)
        seen, _ = self.load(self.filled(fill))
        self.assertEqual((seen['lines'], seen['flipped'], seen['problems'], seen['rest']), (3, 1, 0, [1, '-20.00']))
        self.assertEqual([(r[0], r[3], *r[5:]) for r in self.parts(self.b)], [('-20.00', '', 'TRANSFER', 'M164'), ('-5.50', 'Cargo part', 'TRANSFER', 'M200'), ('-20.00', '', None, None)])
        self.assertEqual(self.line(self.a)[4:], ('TRANSFER', 'M164'))
        self.assertEqual([(r[0], r[5]) for r in self.parts(self.c)], [('2.25', 'LG'), ('10.00', 'RAF')])  # Entry takes what the amounts leave over

    def test_rows_that_cannot_be_used_are_listed(self):
        def fill(ws, head, rows):
            ws.cell(rows[self.a], head['Entry'], 'Other subnominal')
            ws.cell(rows[self.b], head['Entry'], 'Petty cash')
            ws.cell(rows[self.c], head['RAF'], 5); ws.cell(rows[self.c], head['Final remarks'], 'My own words')
            ws.cell(rows[self.d], head['RAF'], 1)
            for n, (col, v) in enumerate((('Transfer to', 'M999'), ('Transfer to', 'M692'), ('LG', 'abc'), ('Transfer amount', 4)), ws.max_row + 1):
                ws.cell(n, 1, self.a); ws.cell(n, head[col], v)
            ws.cell(ws.max_row + 1, 1, 'L00000ZZZ1'); ws.cell(ws.max_row, head['Entry'], 'RAF')
        seen, done = self.load(self.filled(fill))
        self.assertIsNone(done)
        said = ' '.join(r[-1] for r in seen['not_used'])
        for words in ('Choose the subnominal under Transfer to', '"Petty cash" is not an account', '"My own words" is not in the list of final remarks', 'goes to one account as a whole', 'M999 is not in the list of subnominals',
                      'The line is in M692 already', 'LG: "abc" is not an amount', 'Choose the subnominal the amount is transferred to', 'No open line found'):
            self.assertIn(words, said)

    def test_list_loaded_twice_changes_nothing_and_a_stale_one_is_refused(self):
        def fill(ws, head, rows):
            ws.cell(rows[self.a], head['Entry'], 'RAF')
        data = self.filled(fill)
        self.load(data)
        seen, done = self.load(data)
        self.assertEqual((seen['lines'], seen['problems'], done), (0, 1, None)); self.assertIn('changed after the list was downloaded', seen['not_used'][0][-1])
        again = self.filled(lambda *x: None)  # a filled-in Entry that is left as it is
        self.assertEqual({k: tagging.check(self.home, again)[k] for k in ('lines', 'same', 'problems', 'empty')}, dict(lines=0, same=1, problems=0, empty=3))
        seen = tagging.check(self.home, data | {'headers': [h if h != 'Revision' else 'Note to self' for h in data['headers']]})
        self.assertEqual((seen['same'], seen['unused']), (1, ['Note to self']))

    def test_check_goes_stale_and_scope(self):
        data = self.filled(lambda ws, head, rows: ws.cell(rows[self.a], head['Entry'], 'RAF'))
        seen = tagging.check(self.home, data)
        reports.save_line(self.home, self.a, 0, {'comment': 'meanwhile'})
        with self.assertRaisesRegex(ValueError, 'changed after the check'):
            tagging.apply(self.home, data, seen['proof'], 'tester')
        self.assertEqual(tagging.check(self.home, data, {'M164'})['not_used'][0][-1], 'Outside your subnominals')

    def test_on_the_screen(self):
        done = tagging.give(self.home, [self.b, self.c], dict(account='LG', comment='LG called'), 'tester')
        self.assertEqual((done['whole'], self.line(self.b)[2:5]), (2, ('LG called', READY, 'LG')))
        self.assertEqual(tagging.read(self.home, self.b)['given']['name'], 'LG')
        done = tagging.give(self.home, [self.a], dict(amounts=[dict(account='RAF', aed='30'), dict(account='TRANSFER', to='m200', aed='20', comment='Cargo')]), 'tester')
        self.assertEqual((done['split'], done['rest'], [(r[0], r[3], r[5]) for r in self.parts(self.a)]), (1, 1, [('30.00', '', 'RAF'), ('20.00', 'Cargo', 'TRANSFER'), ('60.00', '', None)]))
        tagging.give(self.home, [self.b], dict(account='[CLEAR]'), 'tester'); self.assertEqual(self.line(self.b)[2:], ('LG called', '', None, None))
        for uids, q, why in (([self.b, self.c], dict(amounts=[dict(account='RAF', aed='1')]), 'one line at a time'), ([self.b], dict(account='OWN'), 'listed account'), ([self.b], dict(account='TRANSFER'), 'Choose the subnominal'),
                             ([self.b], {}, 'Choose an account'), ([self.a], dict(account='RAF'), 'not open any more'), ([self.c], dict(amounts=[dict(account='RAF', aed='-3')]), 'negative and the line is positive')):
            with self.assertRaisesRegex(ValueError, why):
                tagging.give(self.home, uids, q, 'tester')
        self.assertEqual([r[2:] for r in tagging.summary(self.home, 'M692')['rows'] if r[1] == READY], [['RAF', 1, '30.00'], ['LG', 1, '12.25'], ['Other subnominal M200', 1, '20.00']])  # in the order of the accounts

    def test_every_line_of_a_filter(self):
        given = dict(sub='m692', doc='28582%', remark='(Blank)', account='NONE')
        found = tagging.fitting(self.home, given); self.assertEqual((found['sub'], found['lines'], found['aed']), ('M692', self.sql("SELECT count(*) FROM item WHERE doc LIKE '28582%'")[0][0], found['aed']))
        with self.assertRaisesRegex(ValueError, 'changed meanwhile'):
            tagging.give(self.home, [], dict(account='LG', filter=given, expect=found['lines'] + 1), 'tester')
        done = tagging.give(self.home, [], dict(account='LG', filter=given, expect=found['lines']), 'tester')
        self.assertEqual((done['whole'], tagging.fitting(self.home, given)['lines']), (found['lines'], 0))
        with self.assertRaisesRegex(ValueError, 'one subnominal'):
            tagging.fitting(self.home, dict(doc='28582%'))

    def test_pool_list_and_export_by_account_and_remark(self):
        tagging.give(self.home, [self.b, self.c], dict(account='LG'), 'tester')
        self.save("UPDATE item SET remarks='Old words' WHERE line_uid=?", self.a)
        look = lambda **q: pool.list_rows(self.home, 'M692', pending=False, **q)
        x = look()
        self.assertEqual((x['total'], x['tags'][:2], 'aed' in x), (4, [('', '', ''), ('LG', '', '')], False))
        for q, n, aed in ((dict(account='LG'), 2, '-33.25'), (dict(account='any'), 2, '-33.25'), (dict(account='NONE'), 2, '106.60'), (dict(account='ENTRY'), 0, '0.00'), (dict(remark='old WORDS'), 1, '110.00'), (dict(remark='(Blank)'), 1, '-3.40'), (dict(remark=READY, doc='28582%'), 2, '-33.25')):
            x = look(**q); self.assertEqual((x['total'], x['aed']), (n, aed), q)
            path = self.home / 'pool.xlsx'
            offsets.export_data(self.home, 'pool', 'M692', '', path, **q)
            wb = load_workbook(path); self.assertEqual((wb['Exception Pool'].max_row - 2, len(wb.sheetnames)), (max(n, 0), len(wb.sheetnames)), q)
        offsets.export_data(self.home, 'pool', '', '', path)
        ws = load_workbook(path)['Exception Pool']; self.assertEqual([[r[16].value, r[26].value, r[27].value] for r in ws.iter_rows(min_row=3)][1], [self.b, 'LG', None])

    def test_splits_keep_or_give_back_the_account(self):
        tagging.give(self.home, [self.a], dict(account='RAF'), 'tester')
        split.split(self.home, self.a, [dict(aed='100'), dict(aed='10', doc='2858219999')], 'Two documents', 'tester')
        self.assertEqual([(r[0], r[2], r[5]) for r in self.parts(self.a)], [('100.00', '2858212345', 'RAF'), ('10.00', '2858219999', 'RAF')]); self.assertIsNone(self.line(self.a)[4])
        part = self.sql('SELECT p.line_uid FROM item i JOIN item p ON p.parent=i.id WHERE i.line_uid=?', self.a)[0][0]
        split.undo(self.home, part, 'Mistake', 'tester'); self.assertEqual(self.line(self.a)[4], 'RAF')
        tagging.give(self.home, [self.a], dict(amounts=[dict(account='LG', aed='60'), dict(account='RAF', aed='50')]), 'tester')
        part = self.sql('SELECT p.line_uid FROM item i JOIN item p ON p.parent=i.id WHERE i.line_uid=? AND p.aed=?', self.a, '60.00')[0][0]
        split.undo(self.home, part, 'Mistake', 'tester'); self.assertEqual((self.line(self.a)[0], self.line(self.a)[4], self.sql('SELECT count(*) FROM item_account')[0][0]), ('110.00', None, 0))

    def test_pending_lines_go_whole(self):
        p = self.item('', '80', 'M692', 'pending', branch='Receivables', inv='395099262R')
        with self.assertRaisesRegex(ValueError, 'waits for its breakup'):
            tagging.give(self.home, [p], dict(amounts=[dict(account='RAF', aed='30')]), 'tester')
        self.assertEqual(tagging.give(self.home, [p], dict(account='RAF'), 'tester')['whole'], 1)

    def test_pasted_cells_by_document(self):
        text = 'Document\tEntry\tComment\n2858212346\tLG\tboth lines\n2858212345\t\t\n'
        data = dict(lookup.read_text(text, True), named=True)
        seen, _ = self.load(data)
        self.assertEqual((seen['whole'], seen['empty'], self.line(self.b)[4], self.line(self.c)[4]), (2, 1, 'LG', 'LG'))
        seen = tagging.check(self.home, dict(lookup.read_text('Document\tRAF\n2858212346\t5', True), named=True)); self.assertIn('2 open lines fit', seen['not_used'][0][-1])
