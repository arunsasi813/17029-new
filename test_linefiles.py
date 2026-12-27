"""Register lines in files: they come back exactly as they were given, and only the files that are named are kept."""
import os
import random
import sqlite3
import time
from contextlib import closing
from unittest.mock import patch

import datastore
import engine as e
import linefiles
from testkit import Home, held_lines, put_lines


def lg(line, doc, fc='10.00', aed=None, carrier='176', coupon='1', sig=None, other=None):
    return (line, doc, carrier, coupon, '4711', 'AED', fc, aed or fc, None, 'PAX', other, line * 7 if sig is None else sig)


class Written(Home):
    ODD = ('1234567890', '1761234567890', '176-1234567890', '0000000007', '12345', 'EMD 17/3', '', '17612345678901', '１234567890', 'x' * 500, 'a"b,c\'d', 'line\nbreak')

    def test_every_text_and_amount_comes_back_as_it_was(self):
        rows = [lg(i, d, fc, aed, c, k, other=o) for i, (d, fc, aed, c, k, o) in enumerate(zip(
            self.ODD, ('0.00', '-0.01', '1.10', '9999999999999999.99', '-9999999999999999.99', '5.00', '6.50', '7.25', '8.00', '9.00', '1.00', '2.00'),
            ('0.00', '3.67', '-1.10', '0.01', '-0.01', '5.00', '6.50', '-7.25', '8.01', '9.00', '1.00', '2.00'),
            ('176', '', None, '235', '176', '', '', '', None, '000', '176', '176'), ('1', '', None, '2', '3', '4', '', '', '', '', '', ''),
            (None, '', 'NULL', '\\N', ' lead', 'tail ', '"', '""', "'", ',', '\t', '😀')), 1)]
        found = put_lines(self.home, 'ref_line', 3, rows)
        self.assertEqual(found, dict(rows=len(rows), repeated=0, tally=0))
        names = 'line,doc,carrier,coupon,account,ccy,fc,aed,refno,jv,other'
        self.assertEqual(held_lines(self.home, 'ref_line', 'file,' + names, order='line'), [(3, *r[:-1]) for r in rows])
        with closing(e.db(self.home)) as c, linefiles.Lines(self.home, inputs=c) as files:
            files.fetch(c, 'ref_line', uploads=[3])
            self.assertEqual([tuple(r) for r in c.execute(f'SELECT {names} FROM ref_line ORDER BY line')], [r[:-1] for r in rows])

    def test_one_document_is_found_by_its_number_whatever_its_airline_code(self):
        put_lines(self.home, 'ref_line', 1, [lg(i, d) for i, d in enumerate(self.ODD, 1)])
        with closing(e.db(self.home)) as c, linefiles.Lines(self.home, inputs=c) as files:
            for doc, lines in (('1761234567890', [1, 2, 3]), ('1234567890', [1, 2, 3]), ('7', []), ('0000000007', [4]), ('12345', [5]), ('EMD 17/3', [6]), ('', []), (None, []), ('9999999999', [])):
                linefiles.clear(c, 'ref_line') if doc != '1761234567890' else None
                files.fetch(c, 'ref_line', ('doc',), [doc])
                self.assertEqual([r[0] for r in c.execute('SELECT line FROM ref_line ORDER BY line')], lines, doc)

    def test_a_repeated_line_is_left_out_within_a_file_and_against_earlier_ones(self):
        self.assertEqual(put_lines(self.home, 'ref_line', 1, [lg(1, '1000000001', sig=11), lg(2, '1000000001', sig=11), lg(3, '1000000002', sig=-5)]), dict(rows=2, repeated=1, tally=0))
        self.assertEqual(put_lines(self.home, 'ref_line', 2, [lg(1, '1000000009', sig=-5), lg(2, '1000000003', sig=12), lg(3, '1000000003', sig=12)]), dict(rows=1, repeated=2, tally=0))
        self.assertEqual([(r[0], r[1]) for r in held_lines(self.home, 'ref_line', 'file,line', order='file,line')], [(1, 1), (1, 3), (2, 2)])
        with closing(e.db(self.home)) as c, c, linefiles.Lines(self.home, inputs=c) as files:
            self.assertEqual(files.write('ref_line', 3, [lg(1, '1000000001', sig=11), lg(2, '', sig=77)], against=(), tally="doc=''"), dict(rows=2, repeated=0, tally=1))
            self.assertEqual(files.write('ref_line', 4, [lg(1, '1000000001', sig=77)], against=[1, 2]), dict(rows=1, repeated=0, tally=0))
            self.assertEqual(files.write('ref_line', 5, [], against=()), dict(rows=0, repeated=0, tally=0))
            self.assertEqual(linefiles.counts(c, 'ref_line'), {1: 2, 2: 1, 3: 2, 4: 1})

    def test_a_long_upload_is_written_in_portions_that_hold_every_line_once(self):
        R = random.Random(4)
        rows = [lg(i, R.choice([f'{R.randrange(10**10):010d}', f'176{R.randrange(10**10):010d}', 'text', '']), f'{R.randrange(10**6)}.{R.randrange(100):02d}') for i in range(1, 2501)]
        with patch.object(linefiles.TABLES['ref_line'], 'part', 400), patch.object(linefiles.SIGNATURES, 'part', 1000):
            put_lines(self.home, 'ref_line', 1, rows)
        with closing(e.db(self.home)) as c:
            parts = linefiles.listed(c, 'ref_line')
            self.assertEqual([p[1] for p in parts], [1, 2, 3, 4, 5, 6, 7])
            self.assertEqual(sum(p[3] for p in parts), 2500)
            self.assertLessEqual(max(p[3] for p in parts), 400)
            self.assertEqual(len(linefiles.listed(c, 'ref_sig')), 3)
        self.assertEqual(held_lines(self.home, 'ref_line', 'line,doc,fc', order='line'), [(r[0], r[1], r[6]) for r in rows])
        self.assertEqual(put_lines(self.home, 'ref_line', 2, rows)['repeated'], 2500)
        with linefiles.Lines(self.home) as files:
            self.assertEqual(files.page('ref_line', 1, 2490, 25), ','.join(map(str, range(2491, 2501))))

    def test_every_register_can_be_longer_than_one_file(self):
        """The links have the reissued ticket as their key and not a line number."""
        ticket = lambda i: f'176{(i * 7919) % 10000:010d}'
        given = {'emd_row': [(i, ticket(i), ticket(i + 1), 'AED', f'{i}.00', f'{i}.50', *(f'{i}.00' if i % 5 == k else None for k in range(4)), 'D', None, '2026-09', i) for i in range(1, 51)],
                 'paid_row': [(i, ticket(i), f'{i}.25', 'USD', 'Accepted', *(f'{i}.{k}0' for k in range(8))) for i in range(1, 51)],
                 'ccd': [(i, f'{i % 5}/26-27', 'AED', f'{i}.00', '176', ticket(i), f'{i}.00', 'AED', 'Sale', i) for i in range(1, 51)], 'ticket_link': [(ticket(i), ticket(i + 60)) for i in range(1, 51)]}
        for table, rows in given.items():
            spec = linefiles.TABLES[table]
            with self.subTest(table=table), patch.object(spec, 'part', 7), patch.object(linefiles.SIGNATURES, 'part', 11):
                self.assertEqual(put_lines(self.home, table, 1, rows)['rows'], 50)
                with closing(datastore.connect(self.home, spec.dataset)) as c:
                    self.assertEqual([p[3] for p in linefiles.listed(c, table)], [7] * 7 + [1])
                names = [n for n in spec.names if n != spec.upload]
                self.assertEqual(sorted(held_lines(self.home, table, ','.join(names)), key=str), sorted((r[:len(names)] for r in rows), key=str))

    def test_an_amount_too_large_to_keep_stops_the_import_in_plain_words(self):
        with self.assertRaisesRegex(ValueError, 'more than 16 digits before its decimal point. Nothing was imported.'):
            put_lines(self.home, 'ref_line', 1, [lg(1, '1000000001', '12345678901234567.00')])
        self.assertEqual(held_lines(self.home, 'ref_line'), [])

    def test_a_missing_file_is_named(self):
        put_lines(self.home, 'paid_row', 1, [(1, '1000000001', '5.00')])
        with closing(e.db(self.home)) as c:
            name = linefiles.listed(c, 'paid_row')[0][2]
        (linefiles.folder(self.home, 'paid_row') / name).unlink()
        with self.assertRaisesRegex(ValueError, f'1 of the files with Paid Seat rows are missing from .*{name}'):
            held_lines(self.home, 'paid_row')

    def test_letters_match_in_either_case_and_numbers_as_they_are(self):
        put_lines(self.home, 'ref_line', 1, [lg(1, 'Voucher A7'), lg(2, '1000000001'), lg(3, 'VOUCHER A8')])
        with linefiles.Lines(self.home) as files:
            files.view('ref_line')
            find = lambda like: [r[0] for r in files.execute("SELECT line FROM ref_line WHERE doc LIKE ? ESCAPE '\\' ORDER BY line", [like])]
            self.assertEqual((find('voucher%'), find('%0001'), find('%A8'), find('100000000_')), ([1, 3], [2], [3], [2]))
            self.assertEqual([r[0] for r in files.execute("SELECT line FROM ref_line WHERE doc LIKE 'voucher%' ORDER BY line")], [1, 3])


class Reissues(Home):
    def test_links_brings_the_originals_and_on_request_the_whole_family(self):
        put_lines(self.home, 'ticket_link', 1, [('1000000002', '1000000001'), ('1000000003', '1000000002'), ('1000000004', '1000000002'), ('1000000009', '1000000008')])
        put_lines(self.home, 'ticket_link', 2, [('1761000000005', '1761000000003')])
        with closing(datastore.connect(self.home, 'pool')) as c, linefiles.Lines(self.home, pool=c) as files:
            found = lambda: [r[0][-1] for r in c.execute('SELECT reissued FROM ticket_link ORDER BY substr(reissued,-10)')]
            files.links(c, ['1000000005'])
            self.assertEqual(found(), ['2', '3', '5'])
            files.links(c, ['176-1000000005'], whole=True)
            self.assertEqual(found(), ['2', '3', '4', '5'])
            files.links(c, ['1000000008'])
            self.assertEqual(found(), ['2', '3', '4', '5', '9'])


class Kept(Home):
    def test_only_files_that_an_upload_names_are_kept(self):
        put_lines(self.home, 'paid_row', 1, [(1, '1000000001', '5.00')])
        put_lines(self.home, 'paid_row', 2, [(1, '1000000002', '6.00')])
        at = linefiles.folder(self.home, 'paid_row')
        with closing(e.db(self.home)) as c, c:
            one, two = (r[2] for r in linefiles.listed(c, 'paid_row'))
            linefiles.drop(c, 'paid_row', 1)
        self.assertEqual(linefiles.tidy(self.home), (0, 0))  # a save may be about to name it
        (at / 'other.txt').write_text('not ours')
        self.assertEqual(linefiles.tidy(self.home, now=time.time() + 7200)[0], 1)
        self.assertEqual(sorted(os.listdir(at)), sorted([two, 'other.txt']))
        self.assertEqual(held_lines(self.home, 'paid_row', 'file,ticket,fc'), [(2, '1000000002', '6.00')])

    def test_the_same_lines_again_are_the_same_file(self):
        for k in range(2):
            put_lines(self.home, 'paid_row', 1, [(1, '1000000001', '5.00')])
            with closing(e.db(self.home)) as c, c:
                names = [r[2] for r in linefiles.listed(c, 'paid_row')]
                linefiles.drop(c, 'paid_row', 1)
        self.assertEqual([p.name for p in linefiles.folder(self.home, 'paid_row').iterdir()], names)

    def test_a_save_that_fails_lists_nothing(self):
        with self.assertRaises(RuntimeError):
            with closing(e.db(self.home)) as c, c, linefiles.Lines(self.home, inputs=c) as files:
                files.write('paid_row', 1, [(1, '1000000001', '5.00', *[None] * 10)])
                raise RuntimeError('stop')
        self.assertEqual(held_lines(self.home, 'paid_row'), [])


class Temporary(Home):
    def test_reading_never_ends_or_leaves_a_transaction(self):
        put_lines(self.home, 'paid_row', 1, [(1, '1000000001', '5.00')])
        with closing(e.db(self.home)) as c, linefiles.Lines(self.home, inputs=c) as files:
            files.fetch(c, 'paid_row', ('ticket',), ['1000000001'])
            self.assertFalse(c.in_transaction)
            c.execute('BEGIN IMMEDIATE')
            c.execute('CREATE TABLE mine(a)')
            files.fetch(c, 'paid_row', uploads=[1])
            linefiles.clear(c, 'paid_row')
            self.assertTrue(c.in_transaction)
            sqlite3.Connection.rollback(c)
            self.assertIsNone(c.execute("SELECT 1 FROM main.sqlite_master WHERE name='mine'").fetchone())

    def test_the_work_folder_goes_when_the_operation_ends(self):
        put_lines(self.home, 'paid_row', 1, [(1, '1000000001', '5.00')])
        held_lines(self.home, 'paid_row')
        self.assertEqual([p.name for p in linefiles.folder(self.home).iterdir()], ['paid_row'])

    def test_a_page_over_several_uploads(self):
        files = [(7, 3), (5, 0), (4, 4), (1, 2)]
        self.assertEqual(linefiles.pages(files, 0, 5), [(7, 0, 3), (4, 0, 2)])
        self.assertEqual(linefiles.pages(files, 1, 5), [(4, 2, 2), (1, 0, 2)])
        self.assertEqual(linefiles.pages(files, 2, 5), [])


if __name__ == '__main__':
    import unittest
    unittest.main()
