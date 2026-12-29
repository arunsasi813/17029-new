"""360 view: every way to search, the uploaded files, Excel, PDF, and the operations of the bridge."""
import datetime
import shutil
import subprocess
import unittest
from contextlib import closing
from decimal import Decimal
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import accounts
import desktop
import emd
import engine as e
import entries
import offsets
import pdf
import people
import related
import reopen
import reports
import split
import tagging
import tickets
import view360
import workspace
from testkit import Home, MONTH

A, B, C = '1760000000001', '1760000000501', '1760000000002'  # original, reissue, next number of the original


class View360(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        path = self.home / 'r.csv'
        path.write_text(f'ORIGINAL TICKET,REISSUED TICKET\n{A},{B}\n')
        tickets.upload(self.home, path, MONTH)
        self.a = self.item(A[3:], '100', inv='3950992627R', ofdoc='900')
        self.b = self.item(B, '-40', 'M692')
        self.c = self.item(C[3:], '-60', branch='CCD', inv='888R')

    def keys(self, view):
        return {s['key']: (s['count'], s['others']) for s in view['sections']}

    def look(self, text):
        return view360.collect(self.home, text)

    def test_every_way_to_search(self):
        for text, kind in ((A, 'Ticket'), ('176-0000000001', 'Ticket'), ('0000000501', 'Ticket'), (self.a.lower(), 'Line ID'), ('3950992627r', 'Invoice'), ('395099/26-27', 'Invoice'), ('900', 'OF DOC')):
            with self.subTest(text):
                v = self.look(text)
                self.assertEqual((v['kind'], v['original']), (kind, A))
                self.assertEqual([m['ticket'] for m in v['members'] if not m['near']], [B, A] if text == '0000000501' else [A, B])
                self.assertEqual([(m['ticket'], m['relationship']) for m in v['members'] if m['near']], [(C, f'Next number (possible conjunction) of {A}')])
                self.assertEqual(self.keys(v), {'open': (2, 1), 'reissue': (1, 0)})
        for text in ('', 'x' * 151):
            with self.assertRaisesRegex(ValueError, 'Enter a ticket'):
                self.look(text)
        self.assertEqual(self.look('nothing like it')['facts'], ['Nothing in the Exception Pool or the Offset Pool.'])

    def test_a_ticket_is_found_with_and_without_its_airline_code(self):
        path = self.home / 'short.csv'
        path.write_text('ORIGINAL TICKET,REISSUED TICKET\n2850000001,2850000501\n')  # the register without the code
        tickets.upload(self.home, path, '2026-08')
        self.item('2850000001', '10'); self.item('1762850000501', '-4', 'M692')
        for text in ('1762850000001', '176-2850000001', '2850000001'):
            with self.subTest(text):
                v = self.look(text)
                self.assertEqual((v['original'], [m['ticket'] for m in v['members']], self.keys(v)['open'], v['airlines']), ('2850000001', ['2850000001', '2850000501'], (2, 0), []))
        self.assertEqual(self.keys(self.look('2350000000501')), {})  # the register has this number for another airline
        self.item('2352860000001', '5'); self.item('1762860000001', '6')
        v = self.look('2860000001')
        self.assertEqual((v['airlines'], self.keys(v)['open']), (['176', '235'], (2, 0)))
        self.assertIn('The number is stored with the airline codes 176, 235', ' '.join(v['facts']))
        self.assertEqual(self.keys(self.look('2352860000001'))['open'], (1, 0))

    def test_where_it_stands(self):
        v = self.look(A)
        self.assertEqual(v['position'], [['M164', 1, '100.00', 0, '0'], ['M692', 1, '-40.00', 0, '0']])
        text = ' '.join(v['facts'])
        self.assertIn('2 lines open, AED 60.00: M164 100.00; M692 -40.00.', text)
        self.assertIn('Open in 2 subnominals (M164, M692). Together AED 60.00.', text)
        self.assertIn(f'{C} has the next number and 1 open line in M164, AED -60.00. Together with this document AED 40.00.', text)
        head, rows, money = view360.member_table(v)
        self.assertEqual(rows[0], [A, 'Searched and original', 1, '100.00'])

    def test_a_conjunction_pair_says_so(self):
        self.item('0000000040', '9'); self.item('0000000041', '-9')
        self.assertIn('Together they net to zero: probably conjunction tickets', ' '.join(self.look('0000000040')['facts']))
        self.assertIn('has the previous number', ' '.join(self.look('0000000041')['facts']))

    def test_a_conjunction_pair_with_its_fc(self):
        self.item('0000000050', '367.25', ccy='USD', fc='100.00'); self.item('0000000051', '-300.00', ccy='USD', fc='-81.69')
        self.assertIn('0000000051 has the next number and 1 open line in M164, AED -300.00, FC USD -81.69. Together with this document AED 67.25, FC USD 18.31.', ' '.join(self.look('0000000050')['facts']))
        self.item('0000000051', '-9.00', ccy='EUR', fc='-2.10')
        self.assertIn('2 open lines in M164, AED -309.00, FC EUR -2.10 + USD -81.69. Together with this document AED 58.25.', ' '.join(self.look('0000000050')['facts']))

    def test_emd_and_paid_seat_are_added_up_in_fc(self):
        with closing(workspace.connect(self.home, 'corp\\loader')):
            pass
        path = self.home / 'emd.csv'
        path.write_text(f'EMD Number,Coupon,Associated Ticket,Currency,Amount,Rate,Base Amount\n1768200000001,1,{A},USD,10,3.6725,36.73\n1768200000001,2,{A},USD,20,3.6725,73.45\n1768200000002,1,{B},EUR,5,4,20\n')
        emd.upload(self.home, path, '2026-09', 'corp\\loader')
        book = Workbook(); book.active.append(['Tickets', 'Paid Seat (FC)']); book.active.append([A, 45.5]); book.active.append([B, 4])
        path = self.home / 'paid.xlsx'; book.save(path); related.paid_upload(self.home, path, '2026-09', 'corp\\loader')
        v = self.look(A)
        facts = ' '.join(v['facts'])
        self.assertIn('EMD: 3 lines, FC EUR 5.00 + USD 30.00.', facts); self.assertIn('Paid Seat: 2 lines, FC 49.50.', facts)
        head, rows, money = view360.member_table(v)
        got = {r[0]: dict(zip(head, r)) for r in rows}
        self.assertEqual([(got[t]['EMD FC'], got[t]['Paid Seat FC']) for t in (A, B)], [('USD 30.00', '45.50'), ('EUR 5.00', '4.00')])
        self.assertEqual([view360.counted(s) for s in v['sections'] if s['key'] in ('emd', 'paid')], ['2 lines, FC 49.50', '3 lines, FC EUR 5.00 + USD 30.00'])
        view360.excel(v, self.home / 'x.xlsx'); w = load_workbook(self.home / 'x.xlsx')
        self.assertIn('USD 30.00', [c for sheet in w for r in sheet.iter_rows(values_only=True) for c in r]); w.close()

    def test_offsets_splits_and_notes(self):
        self.item(A[3:], '-100', branch='CCD')
        code = offsets.generate(self.home, 'M164', '0', 'no-line')['code']
        reports.save_line(self.home, self.b, 0, {'comment': 'asked bank'})
        v = self.look(f'{code}/G001')
        self.assertEqual((v['kind'], self.keys(v)['offset'], self.keys(v)['reco'], self.keys(v)['notes']), ('Reconciliation group', (2, 0), (1, 0), (1, 0)))
        seen = reopen.reopen(self.home, code, 'me'); reopen.reopen(self.home, code, 'me', None, seen['proof'], 'wrong')
        split.split(self.home, self.a, [dict(aed='70'), dict(aed='30', doc='0000000077')], 'two', 'me')
        v = self.look(A)
        self.assertEqual({k: self.keys(v)[k] for k in ('reopened', 'splits', 'replaced', 'open')}, {'reopened': (2, 0), 'splits': (1, 0), 'replaced': (1, 0), 'open': (3, 1)})
        part = next(s for s in self.look('0000000077')['sections'] if s['key'] == 'replaced')
        self.assertEqual(part['count'] + part['others'], 1)

    def test_accounts_entries_and_transfers(self):
        for key in ('RAF',):
            accounts.save_account(self.home, dict(key=key, nominal='22001', active='1', single='0'), 'boss')
        tagging.give(self.home, [self.a], dict(amounts=[dict(account='RAF', aed='70'), dict(account='TRANSFER', to='M692', aed='30')]), 'me')
        v = self.look(A); s = {x['key']: x for x in v['sections']}
        self.assertEqual([(r[0], r[2], r[3], r[4], r[8]) for r in s['accounts']['rows']], [(A, 'M164', '70.00', 'RAF', 'No entry yet'), (A, 'M164', '30.00', 'Other subnominal M692', 'No entry yet')])
        self.assertIn('M164: AED 70.00 goes to RAF, no entry generated yet.', v['facts']); self.assertNotIn('transfers', s)
        q = dict(sub='M164'); done = entries.generate(self.home, q, entries.preview(self.home, q)['proof'], 'me')
        v = self.look(B); s = {x['key']: x for x in v['sections']}
        self.assertEqual([r[1:7] for r in s['transfers']['rows']], [[done['id'], 'M164', 'M692', '2026-10', '30.00', '']])
        self.assertIn(f'M164: AED 70.00 goes to RAF, entry {done["id"]} of Oct 2026, OF reference not entered yet.', v['facts'])
        self.assertIn(f'M164 took entry {done["id"]} that moves AED 30.00 to M692. Its OF reference is not entered yet.', v['facts'])
        entries.set_ref(self.home, '262512345', 'me', None, done['id'])
        self.assertEqual({r[8] for r in {x['key']: x for x in self.look(A)['sections']}['accounts']['rows']}, {'Waiting for OF'})
        # The history of the lines: their accounts, what the entry wrote (kept once, in the entry), and its cancellation.
        entries.cancel(self.home, done['id'], 'Not posted', 'boss')
        notes = {x['key']: x for x in self.look(A)['sections']}['notes']['rows']
        self.assertEqual([r[3] for r in notes], ['Accounts', 'Accounts', *['Entry ' + done['id']] * 2, *['Entry ' + done['id'] + ' cancelled'] * 2])
        self.assertEqual({tuple(r[4:]) for r in notes[2:4]}, {('Final remarks: Reviewed entry to be generated', 'Final remarks: Entry generated, waiting for OF; Entry: ' + done['id'])})
        self.assertEqual({r[5] for r in notes[4:]}, {'Final remarks: Reviewed entry to be generated'})
        dest = self.home / 'v.xlsx'; view360.excel(self.look(A), dest)
        self.assertIn('Accounts and entries', load_workbook(dest).sheetnames)

    def test_the_uploaded_files(self):
        self.table('OF', MONTH, [self.of('RAPID', '20', doc='900'), self.of('Receivables', '5', inv='3950992627R', doc='901'), self.of('RAPID', '1', doc=A[3:] + '9')])
        self.table('SLP', MONTH, [self.slp('010101', '20', A[3:]), self.slp('010102', '7', B[3:], 'M692'), self.slp('010103', '7', '0000000999')])
        self.table('CCD', MONTH, [self.ccd_line(A[3:], '60'), self.ccd_line('0000000888', '4')])
        self.exchange(rows=[('S', '176-' + A[3:], 3, '17029-164', datetime.date(2026, 9, 5)), ('R', '0000000999', 1, '17029-164', datetime.date(2026, 9, 5))])
        steps = []
        v = view360.search_files(self.home, self.look(A), steps.append)
        parts = {s['key']: s for s in v['sections']}
        self.assertEqual({k: parts[k]['count'] for k in parts if k.startswith('f-')}, {'f-ccd': 2, 'f-slp': 2, 'f-of': 1, 'f-exchange': 1})
        self.assertEqual((parts['f-slp']['aed'], parts['f-of']['rows'][0][0], parts['f-of']['rows'][0][-1]), ('27.00', '3950992627R', 3))
        self.assertEqual(sorted(r[0] for r in parts['f-slp']['rows']), [A, B])
        self.assertEqual(v['searched_files'], dict(files=4, trouble=[], found=6))
        self.assertTrue(any('SLP' in s for s in steps))
        again = view360.search_files(self.home, v)
        self.assertEqual(len(again['sections']), len(v['sections']))

    def test_whole_numbers_only_and_line_numbers(self):
        import io
        data = b'head\n' + b'x' * 50 + b'|12345|\n123456|\n|12345' + b'\n|912345|\nabc12345\n--12345--'
        for chunk in (1, 7, 64, 4096):
            self.assertEqual([(n, t) for n, _, t in view360._hits(io.BytesIO(data), [b'12345'], chunk)], [(2, b'12345'), (4, b'12345'), (7, b'12345')], chunk)

    def test_excel_and_pdf(self):
        v = self.look(A)
        view360.excel(v, self.home / 'v.xlsx')
        w = load_workbook(self.home / 'v.xlsx')
        self.assertEqual(w.sheetnames, ['Report', 'Summary', 'Documents', 'By subnominal', 'Open lines (Exception Pool)', 'Reissue register'])
        w.close()
        out = self.home / 'v.pdf'
        register = next(x for x in v['sections'] if x['key'] == 'reissue')
        account = register['rows'][0][register['headers'].index('Uploaded by')]
        with patch.object(people, '_names', {people.key(account): 'Priya Nair'}):
            view360.report(v, out, 'me')
        self.assertTrue(out.read_bytes().startswith(b'%PDF-1.'))
        if not shutil.which('pdftotext'):
            raise unittest.SkipTest('pdftotext is not installed.')
        text = subprocess.run(['pdftotext', '-layout', str(out), '-'], capture_output=True, text=True, check=True).stdout
        for part in ('360 report', 'Where it stands', 'Open in 2 subnominals', 'Open lines (Exception Pool)', self.a, '-40.00', 'were not searched', f'Priya Nair ({people.key(account)})'):
            self.assertIn(part, text)

    def test_pdf_tables_continue_and_wrap(self):
        r = pdf.Report('Title', 'Sub (x) \\ é ل', dict(head='1F3864', ink='FFFFFF', band='EEF2F8', title='1F3864', title_ink='FFFFFF', line='C8D0DC'))
        r.heading('Many')
        r.table([f'Column {i}' for i in range(20)], [[f'value {n} ' + 'w' * 30] * 20 for n in range(90)], ())
        r.save(self.home / 'many.pdf')
        if shutil.which('pdfinfo'):
            info = subprocess.run(['pdfinfo', str(self.home / 'many.pdf')], capture_output=True, text=True, check=True).stdout
            self.assertGreater(int(next(x for x in info.splitlines() if x.startswith('Pages')).split()[-1]), 2)


class Bridge(Home):
    """The new operations through desktop.Bridge, as the page calls them."""
    def setUp(self):
        super().setUp()
        self.addCleanup(people._names.clear)
        self.scope('M164', 'M692')
        self.x = self.item('0000000001', '100'); self.y = self.item('0000000001', '-60', 'M692')
        self.owner = 'corp\\owner'
        with closing(workspace.connect(self.home, self.owner)):
            pass
        workspace.save_group(self.home, self.owner, dict(name='G', level='operator', subs='M164', upload='1', release='1'))
        workspace.save_user(self.home, self.owner, dict(account='corp\\user', group_name='G', enabled='1'))
        workspace.save_user(self.home, self.owner, dict(account='corp\\viewer', group_name='Viewers', enabled='1'))
        self.user, self.viewer = self.bridge('corp\\user'), self.bridge('corp\\viewer')

    def bridge(self, actor):
        with patch('workspace.account', return_value=actor):
            b = desktop.Bridge(self.home, self.home / f'{actor[5:]}.json')
        self.addCleanup(b._pool.shutdown)
        return b

    def op(self, bridge, called, **q):
        r = bridge.call(called, q)
        if not r['ok']:
            raise ValueError(r['error'])
        v = r['value']
        if isinstance(v, dict) and set(v) == {'id'}:
            return bridge._jobs[v['id']].result(120)
        return v

    def picks(self, bridge, path):
        return patch.object(bridge, '_dialog', return_value=path)

    def test_names_for_everyone(self):
        self.assertEqual(self.op(self.viewer, 'names')['name'], '')
        self.assertEqual(self.op(self.viewer, 'name-save', name='Priya Nair')['name'], 'Priya Nair')
        self.assertEqual(self.op(self.user, 'names')['names'], {'viewer': 'Priya Nair'})

    def test_split_and_its_rights(self):
        import json
        parts = json.dumps([dict(aed='70'), dict(aed='30')])
        with self.assertRaisesRegex(ValueError, 'read-only'):
            self.op(self.viewer, 'line-split', uid=self.x, parts=parts, reason='x')
        with self.assertRaisesRegex(ValueError, 'outside'):
            self.op(self.user, 'line-split', uid=self.y, parts=parts, reason='x')
        r = self.op(self.user, 'line-split', uid=self.x, parts=parts, reason='x')
        self.assertEqual(self.op(self.user, 'split-read', uid=r['parts'][0])['split']['line_uid'], self.x)
        self.op(self.user, 'line-join', uid=r['parts'][0], reason='back')
        self.assertEqual(len(self.op(self.viewer, 'split-list')['rows']), 1)

    def test_reopen_by_a_normal_user(self):
        self.item('0000000001', '-100', branch='CCD')
        code = offsets.generate(self.home, 'M164', '0', 'no-line')['code']
        seen = self.op(self.user, 'reopen-check', keys=code)
        with self.assertRaisesRegex(ValueError, 'confirm'):
            self.op(self.user, 'reopen-apply', keys=code, proof=seen['proof'], reason='x')
        self.assertEqual(self.op(self.user, 'reopen-apply', keys=code, proof=seen['proof'], reason='x', confirm='1')['lines'], 2)

    def test_notes_from_a_paste_and_the_template(self):
        import json
        seen = self.op(self.user, 'notes-paste', text='Ticket\tComment\n0000000001\tasked\n')
        found = self.op(self.user, 'notes-check', columns=json.dumps(seen['columns']), mode='replace')
        self.assertEqual(found['lines'], 1)  # M692 is outside the user's subnominals
        with self.assertRaisesRegex(ValueError, 'Check the list'):
            self.op(self.user, 'notes-apply', proof='other')
        self.assertEqual(self.op(self.user, 'notes-apply', proof=found['proof'])['lines'], 1)
        accounts.add_remarks(self.home, ['from Excel'], 'boss'); path = self.home / 'n.xlsx'
        with self.picks(self.user, path):
            self.op(self.user, 'notes-template', sub='M164', period='')
            w = load_workbook(path); w['Annotations']['M2'] = 'from Excel'; w.save(path); w.close()
            seen = self.op(self.user, 'notes-file')
        found = self.op(self.user, 'notes-check', columns=json.dumps(seen['columns']), mode='replace')
        self.op(self.user, 'notes-apply', proof=found['proof'])
        self.assertEqual(reports.read_line(self.home, self.x)['remarks'], 'from Excel')

    def test_manual_month(self):
        path = self.home / 'm.xlsx'
        with self.picks(self.user, path):
            self.op(self.user, 'manual-template', sub='M164', period=MONTH)
            w = load_workbook(path)
            w['Exceptions'].append(['0000000008', None, None, 'AED', 5, 5]); w['Exceptions'].append(['0000000009', None, None, 'AED', -5, -5]); w.save(path); w.close()
            r = self.op(self.user, 'manual-load', reason='Reclass')
            self.assertEqual((r['extra'], r['rows'], r['name']), (True, 2, 'm.xlsx'))
            with self.assertRaisesRegex(ValueError, 'confirm'):
                self.op(self.user, 'manual-add', sha=r['sha'])
            r = self.op(self.user, 'manual-load', reason='Reclass')
            self.assertEqual(self.op(self.user, 'manual-add', sha=r['sha'], confirm='1')['added'], 2)
            with self.assertRaisesRegex(ValueError, 'assigned'):
                self.op(self.user, 'manual-template', sub='M692', period=MONTH)

    def test_generation_offers_solutions(self):
        self.table('OF', '2026-10', [self.of('RAPID', '20', '2026-10', feeder='0101012627')])
        r = self.op(self.user, 'generate', subs='M164', periods='2026-10')
        self.assertIn('of-lines', r['fixes'])
        r = self.op(self.user, 'generate', subs='M164', periods='2026-10', treat='of-lines')
        self.assertEqual((r['summary'][0][2], r['treat'], r['fixes']), ('TIED TO OF (draft)', ['of-lines'], {}))

    def test_360_on_screen_and_saved(self):
        r = self.op(self.viewer, '360-search', doc='0000000001')
        self.assertEqual(r['documents']['rows'][0][:2], ['0000000001', 'Searched'])
        self.assertIsNone(r['searched_files'])
        self.assertIsNotNone(self.op(self.viewer, '360-files', doc='0000000001')['searched_files'])
        with self.assertRaisesRegex(ValueError, 'Search the document again'):
            self.op(self.viewer, '360-pdf', doc='0000000002')
        for op, name in (('360-pdf', 'x.pdf'), ('360-export', 'x.xlsx')):
            with self.picks(self.viewer, self.home / name):
                self.op(self.viewer, op, doc='0000000001')
            self.assertTrue((self.home / name).is_file())

    def test_checks_and_their_export(self):
        self.assertEqual(self.op(self.viewer, 'open-check', kind='inter')['total'], 1)
        with self.picks(self.viewer, self.home / 'k.xlsx'):
            self.assertEqual(self.op(self.viewer, 'open-check-export'), 'k.xlsx')

    def test_break_up_pending_from_ccd(self):
        self.item('', '-200', state='pending', branch='Receivables', ccy='USD', fc='-100', inv='3950992627R')
        self.table('CCD', MONTH, [self.ccd_line('0000000007', '100')])
        with self.assertRaisesRegex(ValueError, 'assigned'):
            self.op(self.user, 'ar-ccd', sub='M692')
        self.assertEqual(self.op(self.user, 'ar-ccd', sub='M164')['done'], 1)
