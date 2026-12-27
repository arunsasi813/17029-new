"""A newer CCD file of a loaded month: only its new and changed lines are loaded, and everything reads the month as one."""
import io
import json
from contextlib import closing
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

import ccd_diff
import engine as e
import generation as g
import input_review
import intake
import lookup
import related
import uploads
import view360
import workspace
from testkit import Home, MONTH, held_lines

INV, KEY = '395099/26-27', '3950992627R'
OTHER, OKEY = '395100/26-27', '3951002627R'


class Difference(Home):
    def dlt(self, name, rows, extra=()):
        """A CCD file on disk, as the user picks it."""
        cols = [*dict.fromkeys(k for r in rows for k in r)]
        path = self.home / name
        path.write_text('\n'.join([*extra, '|'.join(cols)] + ['|'.join(r[k] for k in cols) for r in rows]) + '\n', encoding='utf-8')
        return path

    def of_text(self, rows):
        return '\n'.join(['|'.join(rows[0])] + ['|'.join(r.values()) for r in rows]).encode()

    def ccd(self, period, *rows):
        return self.table('CCD', period, list(rows))['id']

    def scene(self, amount='-300.00'):
        """OF booked an invoice that the CCD file of the month explains only in part."""
        rap = dict(seq='RAPPSI', inv=KEY, rate='1', feeder='')
        self.of_id = self.table('OF', MONTH, [self.of('Receivables', amount, **rap, doc='R1')])['id']
        self.exchange()
        self.table('SLP', MONTH, [self.slp('1', '0.00', source='PGE Invoice')])
        self.old = [self.ccd_line('0000000001', '100'), self.ccd_line('0000000002', '150'), self.ccd_line('0000000009', '40', inv=OTHER)]
        self.base = self.ccd(MONTH, *self.old)

    def newer(self):
        """The same file again: a line changed from 150 to 120, one is new, one has gone and one is as it was."""
        return self.dlt('CCD4009_SEP26_v2.dlt', [self.ccd_line('0000000001', '100'), self.ccd_line('0000000002', '120'), self.ccd_line('0000000003', '80')], extra=['Extract of the CCD system'])

    def lines(self, where='1=1'):
        return held_lines(self.home, 'ccd', 'file_id,line,invoice,doc,amount', where, 'file_id,line')

    def inputs(self, sql, *args):
        with closing(e.db(self.home)) as c:
            return [tuple(r) for r in c.execute(sql, args)]

    def test_check_says_what_differs_and_saves_nothing(self):
        self.scene()
        run = self.generate()
        self.assertEqual(run['summary'][0][2], 'BLOCKED')
        r = ccd_diff.check(self.home, MONTH, self.newer(), run['run'])
        self.assertEqual([r[k] for k in ('rows', 'held', 'same', 'added', 'changed', 'gone')], [3, 3, 1, 1, 1, 1])
        self.assertEqual((r['blocked'], r['matched'], r['warning']), (1, 1, ''))
        self.assertEqual(r['invoices'][0], [KEY, 'USD', 2, '-250.00', '-300.00', '-50.00', None, '-300.00', 'Matches OF'])
        self.assertEqual(r['invoices'][1][:7], [OKEY, 'USD', 1, '-40.00', '-40.00', '0.00', '0.00'])
        what = {row[0]: row for row in r['lines']}
        self.assertEqual(what['Changed'][2:3] + what['Changed'][6:7] + what['Changed'][9:], ['0000000002', '-120.00', 4, 'billed -150.00, charge -150.00', f'file {self.base}, line 3'])
        self.assertEqual(what['New'][2], '0000000003')
        self.assertEqual(what['Not in the new file'][2], '0000000009')
        self.assertEqual(self.inputs('SELECT count(*) FROM files')[0][0], 4)
        self.assertEqual(self.inputs('SELECT count(*) FROM ccd_replaced')[0][0], 0)

    def test_only_the_difference_is_stored_and_the_invoice_matches(self):
        self.scene()
        self.assertEqual(self.generate()['advice'][0]['go'][-1]['page'], 'ccd-diff')
        path = self.newer()
        proof = ccd_diff.check(self.home, MONTH, path)['proof']
        r = ccd_diff.load(self.home, MONTH, path, 'tester', 'New file from the CCD team', proof=proof)
        self.assertEqual([r[k] for k in ('added', 'changed', 'gone', 'kept', 'taken', 'same')], [1, 1, 1, 1, 0, 1])
        self.assertEqual(self.lines(f'file_id={r["id"]}'), [(r['id'], 4, KEY, '0000000002', '-120.00'), (r['id'], 5, KEY, '0000000003', '-80.00')])  # line numbers of the user's file
        done = self.generate()
        self.assertEqual(done['summary'][0][2], 'TIED TO OF (draft)', done['issues'])
        self.assertEqual({(x[4], x[11], x[12], x[14]) for x in done['detail']}, {('0000000001', '-100.00', f'CCD{MONTH}.dlt', '2'), ('0000000002', '-120.00', 'CCD4009_SEP26_v2.dlt', '4'), ('0000000003', '-80.00', 'CCD4009_SEP26_v2.dlt', '5')})
        self.assertEqual({f for f, in self.inputs('SELECT file FROM source_use WHERE run=?', done['run'])}, {self.of_id, self.base, r['id'], *[f for f, in self.inputs("SELECT id FROM files WHERE role IN ('SLP','Exchange IT')")]})
        # the archive holds the note, the headings and the two lines, with their numbers
        sha = self.inputs('SELECT sha FROM files WHERE id=?', r['id'])[0][0]
        import datastore
        with datastore.open_text(self.home / 'objects' / sha) as f:
            text = f.read().splitlines()
        self.assertEqual((len(text), text[1].split('|')[-1], [t.split('|')[-1] for t in text[2:]]), (4, ccd_diff.LINE, ['4', '5']))
        self.assertIn('1 new, 1 changed, 0 taken out', text[0])
        # the same file again has nothing to add
        again = ccd_diff.load(self.home, MONTH, path, 'tester', 'again')
        self.assertEqual((again['id'], again['added'], again['changed'], again['gone']), (None, 0, 0, 1))
        self.assertIn('Nothing to load', ccd_diff.wording(again))

    def test_missing_lines_go_only_when_asked(self):
        self.scene()
        path = self.newer()
        r = ccd_diff.load(self.home, MONTH, path, 'tester', 'Full file', gone=True)
        self.assertEqual((r['taken'], r['kept']), (1, 0))
        with g.CcdLines(self.home) as ccd, closing(e.db(self.home)) as c:
            f, = g.ccd_files(c)
            self.assertEqual([x['doc'] for x in ccd.find(OKEY, 'USD', f)], [])
            self.assertEqual([(x['doc'], x['billed']) for x in ccd.find(KEY, 'USD', f)], [('0000000001', '-100.00'), ('0000000002', '-120.00'), ('0000000003', '-80.00')])
            self.assertEqual([(x['doc'], x['billed']) for x in ccd.find(KEY, 'USD', f['parts'][0])], [('0000000001', '-100.00'), ('0000000002', '-150.00')])  # the upload itself is as it was
        self.assertEqual(ccd_diff.load(self.home, MONTH, path, 'tester', 'again')['id'], None)

    def test_a_payment_that_moved_to_another_invoice_leaves_the_old_one(self):
        self.scene()
        moved = [self.ccd_line('0000000001', '100'), self.ccd_line('0000000002', '150', inv=OTHER), self.ccd_line('0000000009', '40', inv=OTHER)]
        r = ccd_diff.check(self.home, MONTH, self.dlt('moved.dlt', moved))
        self.assertEqual((r['added'], r['changed'], r['gone']), (0, 1, 0))
        self.assertEqual({(x[0], x[3], x[4]) for x in r['invoices']}, {(KEY, '-250.00', '-100.00'), (OKEY, '-40.00', '-190.00')})
        self.assertIn(f'invoice {KEY}', r['lines'][0][10])

    def test_a_new_payment_reference_replaces_the_line_of_the_ticket(self):
        self.scene()
        line = dict(self.ccd_line('0000000002', '150'), **{'Payment Reference Number': 'CORRECTED'})
        r = ccd_diff.check(self.home, MONTH, self.dlt('reference.dlt', [self.old[0], line, self.old[2]]))
        self.assertEqual((r['added'], r['changed'], r['gone']), (0, 1, 0))
        self.assertEqual(r['lines'][0][10], 'another payment reference')
        self.assertEqual(r['invoices'][0][3:6], ['-250.00', '-250.00', '0.00'])

    def test_equal_lines_count_one_by_one(self):
        self.scene()
        twice = [self.old[0], self.old[0], self.old[1], self.old[2]]
        r = ccd_diff.check(self.home, MONTH, self.dlt('twice.dlt', twice))
        self.assertEqual((r['same'], r['added'], r['changed'], r['gone']), (3, 1, 0, 0))

    def test_what_was_read_is_kept_for_the_next_step(self):
        self.scene()
        path, keep = self.newer(), self.home / 'kept'
        keep.mkdir()
        seen = ccd_diff.check(self.home, MONTH, path, keep=keep)
        with mock.patch.object(e, 'ccd_checked', side_effect=AssertionError('read again')):
            self.assertEqual(ccd_diff.check(self.home, MONTH, path, keep=keep), seen)
            ccd_diff.export(self.home, self.home / 'x.xlsx', None, MONTH, path, keep=keep)
        self.assertEqual(ccd_diff.check(self.home, MONTH, path), seen)
        path.write_text(path.read_text().replace('|80|', '|81|'))  # another file under the same name
        with self.assertRaisesRegex(ValueError, 'changed since it was compared'):
            ccd_diff.load(self.home, MONTH, path, 'tester', 'x', proof=seen['proof'], keep=keep)
        self.assertEqual(len(list(keep.iterdir())), 1)
        again = ccd_diff.check(self.home, MONTH, path, keep=keep)
        self.assertEqual(ccd_diff.load(self.home, MONTH, path, 'tester', 'x', proof=again['proof'], keep=keep)['added'], 1)

    def test_differences_stack_and_come_off_in_order(self):
        self.scene()
        first = ccd_diff.load(self.home, MONTH, self.newer(), 'tester', 'v2')['id']
        v3 = self.dlt('v3.dlt', [self.ccd_line('0000000001', '100'), self.ccd_line('0000000002', '110'), self.ccd_line('0000000003', '80'), self.old[2]])
        r = ccd_diff.load(self.home, MONTH, v3, 'tester', 'v3')
        self.assertEqual((r['added'], r['changed'], r['gone'], r['same']), (0, 1, 0, 3))
        self.assertEqual(self.inputs('SELECT old_file,old_line,file FROM ccd_replaced ORDER BY old_file'), [(self.base, 3, first), (first, 4, r['id'])])
        for ident, say in ((self.base, 'Remove those first'), (first, 'Remove that first')):
            with self.assertRaisesRegex(ValueError, say):
                intake.remove(self.home, ident, 'wrong')
        intake.remove(self.home, r['id'], 'wrong file')
        intake.remove(self.home, first, 'wrong file')
        self.assertEqual(self.inputs('SELECT count(*) FROM ccd_replaced')[0][0], 0)
        with closing(e.db(self.home)) as c:
            self.assertEqual(len(g.ccd_files(c)[0]['parts']), 1)
        back = ccd_diff.load(self.home, MONTH, self.newer(), 'tester', 'v2 after all')  # the same bytes again
        self.assertEqual(back['id'], first)
        self.assertEqual([x[-1] for x in ccd_diff.listing(self.home, MONTH)['rows']], ['Removed', 'Active'])
        self.assertEqual([d['id'] for d in ccd_diff.listing(self.home, MONTH)['file']['differences']], [first])

    def test_what_is_refused(self):
        self.scene()
        path = self.newer()
        with self.assertRaisesRegex(ValueError, 'No CCD file is loaded for 2026-10 yet'):
            ccd_diff.check(self.home, '2026-10', path)
        with self.assertRaisesRegex(ValueError, 'Compare it again'):
            ccd_diff.load(self.home, MONTH, path, 'tester', 'x', proof='0' * 64)
        with self.assertRaisesRegex(ValueError, 'Load this one as a CCD difference'):
            uploads.load(self.home, 'CCD', path, MONTH, 'tester')
        self.ccd('2026-10', self.ccd_line('0000000007', '5', period='2026-10'))
        october = self.home / 'objects' / self.inputs("SELECT sha FROM files WHERE coverage='2026-10'")[0][0]
        import datastore
        copy = self.home / 'october.dlt'
        copy.write_bytes(datastore.read_original(october).read())
        with self.assertRaisesRegex(ValueError, 'This is the CCD file loaded for 2026-10'):
            ccd_diff.check(self.home, MONTH, copy)
        alien = ccd_diff.check(self.home, MONTH, self.dlt('alien.dlt', [self.ccd_line(f'00000001{n:02d}', '1') for n in range(5)]))
        self.assertIn('Only 0 of the 3 lines are in both files', alien['warning'])
        bad = dict(self.old[0], **{'Process Date': 'soon'})
        with self.assertRaisesRegex(ValueError, 'CCD line 2: Invalid CCD Process Date'):
            ccd_diff.check(self.home, MONTH, self.dlt('bad.dlt', [bad]))

    def test_a_used_file_cannot_go_but_a_difference_corrects_it(self):
        self.scene('-250.00')
        self.generate()
        with self.assertRaisesRegex(ValueError, 'Load a CCD difference instead'):
            intake.remove(self.home, self.base, 'old')
        self.assertTrue(ccd_diff.load(self.home, MONTH, self.newer(), 'tester', 'corrected')['id'])

    def test_load_files_window_proposes_the_difference(self):
        self.scene()
        path = self.newer()
        seen = uploads.look_any(self.home, path)
        self.assertEqual((seen['role'], seen['kind'], seen['period']), ('CCD', 'difference', MONTH))
        done = uploads.load_all(self.home, [dict(role='CCD', path=str(path), period=MONTH, kind='difference')], 'tester')
        self.assertEqual(done['files'][0]['ok'], True, done)
        self.assertRegex(done['files'][0]['text'], r'^Stored as file \d+: 1 new and 1 changed lines of 2026-09 added; 1 were there already\. 1 loaded line is not in this file and stays\.$')
        self.assertNotIn('kind', uploads.look_any(self.home, self.dlt('CCD_OCT.dlt', [self.ccd_line('0000000001', '1', period='2026-10')])))

    def test_every_reader_sees_the_month_as_one(self):
        self.scene()
        self.scope('M164', last='2026-08')
        r = ccd_diff.load(self.home, MONTH, self.newer(), 'tester', 'v2')
        # Document 360: the changed line once, with its new amount
        view = view360.search_files(self.home, dict(members=[dict(ticket='0000000002', relationship='Entered')], invoices=[], kind='Document', searched='0000000002', sections=[]))
        ccd = next(s for s in view['sections'] if s['key'] == 'f-ccd')
        self.assertEqual([(x[7], x[10], x[11]) for x in ccd['rows']], [('-120.00', 'CCD4009_SEP26_v2.dlt (difference)', 4)])
        # Bulk Lookup
        rules = json.dumps(dict(table='ccd', rules=[[dict(field='doc', how='same', input='Doc', value='', n='')]], columns=['doc', 'amount'], keep=['Doc'], mode='all', missing=False))
        found = lookup.run(self.home, dict(headers=['Doc'], rows=[['0000000002'], ['0000000003']], name='pasted'), rules)
        self.assertEqual(sorted(x[found['headers'].index('Amount')] for x in found['rows']), ['-120.00', '-80.00'])
        # the engine's own lookup, the file review and next month tagging
        self.assertEqual(e.ccd_lookup(self.home, INV, 'USD', MONTH, '-300')['status'], 'STANDALONE_FILE_TIE')
        self.assertNotIn('difference', {f['kind'] for f in input_review.catalog(self.home)})
        slp = self.inputs("SELECT id FROM files WHERE role='SLP' AND coverage=?", MONTH)[0][0]
        review = input_review.run(self.home, input_review.Desk(self.home / 'review'), dict(sub='M164', period=MONTH, of=str(self.of_id), slp=str(slp), ccd=str(self.base)), input_review.checks(self.home))
        kind, used = (review['file_headers'].index(x) for x in ('Kind', 'Lines used'))
        self.assertEqual([(x[kind], x[used]) for x in review['files'] if x[0] == 'CCD'], [('Official', 1), ('CCD difference', 2)])  # the changed line only as the difference has it
        self.assertEqual([x['lines'] for x in review['results'] if x['key'] == 'invoices'], [[1, 3]])
        data = self.of_text([self.slp('2', '1.00')])
        e.upload(self.home, 'SLP', 'official', MONTH, 'scoped.txt', io.BytesIO(data), len(data), {'mode': 'include', 'subs': 'M164', 'override': 'yes', 'reason': 'part'})
        with closing(e.db(self.home)) as c:
            self.assertEqual([x[0] for x in related.sources(c, 'M164', MONTH)['CCD']], [self.base, r['id']])
        with closing(workspace.connect(self.home, 'tester')):
            pass
        line = self.item('0000000003', '10.00', period='2026-08')
        self.assertEqual(related.tag(self.home, 'M164', MONTH, 'tester')['matched'], 1)
        self.assertEqual(self.sql('SELECT next_source FROM item WHERE line_uid=?', line), [('CCD',)])

    def test_break_up_from_ccd_uses_the_difference(self):
        import split
        self.scene()
        self.scope('M164')
        uid = self.item('', '-300.00', state='pending', branch='Receivables', ccy='USD', inv=KEY, ofdoc='R1')
        self.assertEqual(split.from_ccd(self.home, 'M164', 'tester')['done'], 0)
        ccd_diff.load(self.home, MONTH, self.newer(), 'tester', 'v2')
        done = split.from_ccd(self.home, 'M164', 'tester')
        self.assertEqual((done['done'], done['tickets']), (1, 3), done['left'])
        self.assertEqual(self.sql("SELECT doc,aed FROM item WHERE state='open' ORDER BY doc"), [('0000000001', '-100.00'), ('0000000002', '-120.00'), ('0000000003', '-80.00')])
        self.assertEqual(self.sql('SELECT state FROM item WHERE line_uid=?', uid), [('superseded',)])

    def test_the_interim_file_of_a_month_without_an_official_one(self):
        self.scene()
        rest = [self.ccd_line('0000000003', '50', period='2026-10')]
        text = '\n'.join(['|'.join(rest[0]), '|'.join(rest[0].values())]).encode()
        interim = e.upload(self.home, 'CCD', 'interim', '2026-10', 'interim.dlt', io.BytesIO(text), len(text), {'mode': 'all'})['id']
        blocked = self.generate()
        card = next(a for a in blocked['advice'] if a['code'] == 'CCD_ALLOCATION')
        self.assertEqual(card['fixes'], ['interim', 'part', 'ccd'])
        self.assertIn('2026-10: not uploaded, interim file loaded', blocked['unmatched'][0][14])
        done = self.generate('interim')
        self.assertEqual(done['summary'][0][2], 'TIED TO OF (draft)', done['issues'])
        self.assertEqual([i[2:4] for i in done['issues']], [[g.INTERIM_NOTE, 'interim.dlt']])
        self.assertIn((interim,), self.inputs('SELECT file FROM source_use WHERE run=?', done['run']))
        # a newer interim file: a difference on the interim one
        newer = self.dlt('interim2.dlt', [rest[0], self.ccd_line('0000000004', '5', period='2026-10')])
        self.assertEqual(ccd_diff.load(self.home, '2026-10', newer, 'tester', 'later')['added'], 1)
        blocked = self.generate('interim')
        self.assertNotEqual(blocked['summary'][0][2], 'TIED TO OF (draft)', 'the invoice has 5 more now')
        # the official file takes over from the interim one and what was loaded on it
        official = e.upload(self.home, 'CCD', 'official', '2026-10', 'official.dlt', io.BytesIO(text), len(text), {'mode': 'all'})['id']
        for treat in ((), ('interim',)):
            done = self.generate(*treat)
            self.assertEqual((done['summary'][0][2], done['issues']), ('TIED TO OF (draft)', []))
            used = {r[0] for r in self.inputs("SELECT u.file FROM source_use u JOIN files f ON f.id=u.file WHERE f.role='CCD' AND f.coverage='2026-10' AND u.run=?", done['run'])}
            self.assertEqual(used, {official})
        with closing(e.db(self.home)) as c:
            self.assertEqual((ccd_diff.holding(c, '2026-10')['id'], len(ccd_diff.holding(c, '2026-10')['parts'])), (official, 1))

    def test_a_difference_on_an_interim_file_once_the_official_one_is_there(self):
        self.scene()
        def upload(kind, name, doc):
            row = self.ccd_line(doc, '50', period='2026-10')
            text = '\n'.join(['|'.join(row), '|'.join(row.values())]).encode()
            return e.upload(self.home, 'CCD', kind, '2026-10', name, io.BytesIO(text), len(text), {'mode': 'all'})['id']
        state = lambda: ccd_diff.listing(self.home, '2026-10')['rows'][0][-1]
        interim = upload('interim', 'interim.dlt', '0000000003')
        newer = ccd_diff.load(self.home, '2026-10', self.dlt('interim2.dlt', [self.ccd_line('0000000004', '5', period='2026-10')]), 'tester', 'later')['id']
        self.assertEqual(state(), 'Active')
        upload('official', 'official.dlt', '0000000005')
        self.assertEqual(state(), 'Official file counts')
        for ident in (newer, interim):  # neither is needed any more: they can go, the difference first
            intake.remove(self.home, ident, 'the official file is there')
        self.assertEqual(state(), 'Removed')

    def test_excel_of_a_comparison_and_of_a_loaded_difference(self):
        self.scene()
        path = self.newer()
        ccd_diff.export(self.home, self.home / 'a.xlsx', month=MONTH, path=path)
        book = load_workbook(self.home / 'a.xlsx')
        head = lambda ws: next(r for r in ws.iter_rows(values_only=True) if r[0] in ('Invoice', 'What'))
        self.assertEqual(head(book['Invoices']), ccd_diff.INVOICES)
        self.assertEqual([r[0] for r in book['Lines'].iter_rows(min_row=2, values_only=True)], ['New', 'Changed', 'Not in the new file'])
        ident = ccd_diff.load(self.home, MONTH, path, 'tester', 'v2', gone=True)['id']
        ccd_diff.export(self.home, self.home / 'b.xlsx', ident=str(ident))
        rows = [r for r in load_workbook(self.home / 'b.xlsx')['Lines'].iter_rows(min_row=2, values_only=True)]
        self.assertEqual([(r[0], r[2], r[6]) for r in rows], [('Changed', '0000000002', -120), ('New', '0000000003', -80), ('Taken out', '0000000009', -40)])
