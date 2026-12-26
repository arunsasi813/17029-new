"""Correcting the month of a loaded register file, removing one, and exporting a register."""
import json
import random
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

import emd
import engine as e
import rates
import registers
import related
import ticket360
import tickets
from testkit import held_lines, put_lines

HEAD = sorted(e.SPECS['SLP'][1] | {'Level2 JV Remark'})
BASE = {'Reference No': '0101', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Account Code': '41008-135', 'Currency Code': 'USD',
        'Amount': '2', 'Amount in Default Currency': '7.32'}


class Registers(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.base = Path(t.name); self.home = self.base / 'data'; self.other = self.base / 'other'
        for h in (self.home, self.other):
            h.mkdir()

    def slp(self, name, tickets):
        p = self.base / name
        p.write_text('\n'.join(['|'.join(HEAD)] + ['|'.join((BASE | {'Other Reference': f'176-{t}-1' if t else 'no ticket'}).get(k, '') for k in HEAD) for t in tickets]))
        return p

    def emds(self, name, numbers):
        p = self.base / name; p.write_text('EMD Number,Associated Ticket,Currency,Amount\n' + ''.join(f'176-{n:010d},,EUR,{n}.5\n' for n in numbers)); return p

    def content(self, home, role):
        """Everything a register shows, without the file IDs."""
        files, lines = registers.TABLES[role]
        with closing(registers._open(home, role)) as c:
            names = {r['id']: r['name'] for r in c.execute(f'SELECT id,name FROM {files}')}
        rows = sorted([names[r[0]], *r[1:]] for r in held_lines(home, lines))
        listed = [(f['name'], f['period'], f['rows'], f['repeated']) for f in registers.files(home, role)['files']]
        return rows, listed

    def test_removing_a_file_leaves_what_the_register_would_be_without_it(self):
        R = random.Random(11)
        for role, make, load in (('LG', self.slp, lambda h, p, m: ticket360.upload(h, 'LG', p, m, 'u')), ('EMD', self.emds, lambda h, p, m: emd.upload(h, p, m, 'u'))):
            files = [make(f'{role}{i}.csv' if role == 'EMD' else f'{role}{i}.txt', [R.randrange(1, 40) if role == 'EMD' else R.choice([None, *range(2858263600, 2858263640)]) for _ in range(30)]) for i in range(5)]
            for gone in (0, 2, 4):
                with self.subTest(role=role, gone=gone):
                    for h in (self.home, self.other):
                        for f in registers.files(h, role)['files']: registers.remove(h, role, f['id'], 'clean', 'u')
                        self.assertEqual(self.content(h, role), ([], []))
                    for i, p in enumerate(files):
                        load(self.home, p, f'2026-0{i + 1}')
                        if i != gone: load(self.other, p, f'2026-0{i + 1}')
                    ident = next(f['id'] for f in registers.files(self.home, role)['files'] if f['name'] == files[gone].name)
                    text = registers.remove(self.home, role, ident, 'wrong file', 'u')
                    self.assertIn('was removed', text)
                    self.assertEqual(self.content(self.home, role), self.content(self.other, role))
            with closing(registers._open(self.home, role)) as c, closing(registers._open(self.other, role)) as d:
                if role == 'LG':
                    q = 'SELECT name,unlinked FROM ref_upload ORDER BY name'
                    self.assertEqual([tuple(r) for r in c.execute(q)], [tuple(r) for r in d.execute(q)])

    def test_nothing_changes_when_a_later_file_cannot_be_read_again(self):
        ticket360.upload(self.home, 'LG', self.slp('a.txt', [2858263650, 2858263651]), '2026-08', 'u')
        ticket360.upload(self.home, 'LG', self.slp('b.txt', [2858263651, 2858263652]), '2026-09', 'u')
        before = self.content(self.home, 'LG')
        with closing(registers._open(self.home, 'LG')) as c: sha = c.execute("SELECT sha FROM ref_upload WHERE name='b.txt'").fetchone()[0]
        (self.home / 'objects' / sha).unlink()
        with self.assertRaisesRegex(ValueError, 'stored original of b.txt is missing.*Nothing was changed'): registers.remove(self.home, 'LG', 1, 'x', 'u')
        self.assertEqual(self.content(self.home, 'LG'), before); self.assertEqual(registers.files(self.home, 'LG')['changes'], [])

    def test_month_and_audit(self):
        ticket360.upload(self.home, 'LG', self.slp('a.txt', [2858263650]), '2026-08', 'u')
        with self.assertRaisesRegex(ValueError, 'Enter a reason'): registers.set_month(self.home, 'LG', 1, '2026-09', ' ', 'boss')
        with self.assertRaisesRegex(ValueError, 'already in 2026-08'): registers.set_month(self.home, 'LG', 1, '2026-08', 'x', 'boss')
        with self.assertRaisesRegex(ValueError, 'no longer in the register'): registers.set_month(self.home, 'RAF', 1, '2026-09', 'x', 'boss')
        self.assertEqual(registers.set_month(self.home, 'LG', '1', 'SEP-26', 'typed wrong', 'boss'), 'a.txt moved from 2026-08 to 2026-09.')
        self.assertEqual(ticket360.reference(self.home, 'LG', period='2026-09')['total'], 1)
        self.assertEqual(ticket360.reference(self.home, 'LG', period='2026-08')['total'], 0)
        registers.remove(self.home, 'LG', 1, 'not needed', 'boss')
        ticket360.upload(self.home, 'LG', self.base / 'a.txt', '2026-10', 'u')  # the same file can be loaded again
        self.assertEqual([r[1:] for r in registers.files(self.home, 'LG')['changes']],
                         [['a.txt', 'Removed from 2026-09: 1 rows', 'not needed', 'boss'], ['a.txt', 'Month changed from 2026-08 to 2026-09', 'typed wrong', 'boss']])
        self.assertEqual(registers.files(self.home, 'RAF'), dict(files=[], changes=[]))

    def fx(self, name, text):
        p = self.base / name; p.write_text(text); return p

    def test_paid_reissue_and_rates(self):
        with closing(registers._open(self.home, 'Paid Seat')) as c, c:
            c.execute("INSERT INTO paid_file(period,sha,name,actor) VALUES('2026-09','x','p.xlsx','u')")
        put_lines(self.home, 'paid_row', 1, [(2, '0000000123', '5.00')])
        registers.set_month(self.home, 'Paid Seat', 1, '2026-10', 'x', 'u')
        self.assertEqual(related.paid_search(self.home, month='2026-10')['total'], 1)
        self.assertIn('with 1 rows', registers.remove(self.home, 'Paid Seat', 1, 'x', 'u')); self.assertEqual(related.paid_search(self.home)['total'], 0)
        tickets.upload(self.home, self.fx('r.csv', 'ORIGINAL TICKET,Document\n1762858263649,1762858263650\n'), '2026-09', 'someone')
        self.assertEqual(registers.files(self.home, 'Reissue')['files'][0]['by'], 'someone')
        self.assertIn('run Reissues under Computations', registers.remove(self.home, 'Reissue', 1, 'x', 'u')); self.assertEqual(tickets.search(self.home)['total'], 0)
        rates.upload(self.home, self.fx('one.csv', 'Currency,Rate\nUSD,3.6725\nEUR,4.2\n'), '2026-09', 'u')
        rates.upload(self.home, self.fx('two.csv', 'Currency,Month,Rate\nEUR,2026-09,4.3\nGBP,2026-10,4.9\n'), '', 'u')
        self.assertEqual([(f['name'], f['period'], f['rows']) for f in registers.files(self.home, 'Exchange rates')['files']], [('two.csv', '2026-09 to 2026-10', 2), ('one.csv', '2026-09', 2)])
        with self.assertRaisesRegex(ValueError, 'several months'): registers.set_month(self.home, 'Exchange rates', 2, '2026-10', 'x', 'u')
        self.assertIn('1 of them now come from an earlier file; 1 have no rate', registers.remove(self.home, 'Exchange rates', 2, 'x', 'u'))
        self.assertEqual([r[:3] for r in rates.search(self.home)['rows']], [['2026-09', 'EUR', '4.2'], ['2026-09', 'USD', '3.6725']])
        registers.set_month(self.home, 'Exchange rates', 1, '2026-08', 'x', 'u'); self.assertEqual(rates.search(self.home, period='2026-08')['total'], 2)

    def test_export_holds_what_the_screen_shows(self):
        ticket360.upload(self.home, 'LG', self.slp('a.txt', range(2858263600, 2858263640)), '2026-08', 'u')
        ticket360.upload(self.home, 'LG', self.slp('b.txt', [2858263700, None]), '2026-09', 'u')
        emd.upload(self.home, self.emds('e.csv', range(1, 31)), '2026-09', 'u')
        tickets.upload(self.home, self.fx('r.csv', 'ORIGINAL TICKET,Document\n1762858263649,1762858263650\n1762858263650,1762858263651\n'), '2026-09', 'u')
        rates.upload(self.home, self.fx('one.csv', 'Currency,Rate\nUSD,3.6725\n'), '2026-09', 'u')
        for role, q, count in (('LG', {}, 42), ('LG', {'period': '2026-09'}, 2), ('LG', {'doc': '2858263605'}, 1), ('RAF', {}, 0), ('EMD', {'doc': '176-0000000007'}, 1), ('EMD', {}, 30),
                               ('Reissue', {}, 2), ('Reissue', {'doc': '1762858263649'}, 2), ('Reissue', {'doc': '1760000000001'}, 0), ('Exchange rates', {'ccy': 'usd'}, 1), ('Paid Seat', {}, 0)):
            with self.subTest(role=role, q=q):
                dest = self.base / 'out.xlsx'
                self.assertEqual(registers.export(self.home, role, q, dest), dict(file='out.xlsx', rows=count))
                w = load_workbook(dest); rows = list(w.worksheets[1].iter_rows(min_row=2, values_only=True)); w.close()
                self.assertEqual(len(rows), count)
        shown = tickets.search(self.home, '1762858263650')['rows']
        self.assertEqual(json.loads(json.dumps(registers.files(self.home, 'EMD')))['files'][0]['rows'], 30)
        registers.export(self.home, 'Reissue', {'doc': '1762858263650'}, dest)
        w = load_workbook(dest); self.assertEqual([[str(v) for v in r] for r in w.worksheets[1].iter_rows(min_row=2, values_only=True)], shown); w.close()
        with self.assertRaisesRegex(ValueError, '10- or 13-digit'): registers.export(self.home, 'EMD', {'doc': '12'}, dest)

    def test_export_in_turns_keeps_the_order(self):
        """A long register is sorted some lines at a time."""
        for n, month in enumerate(('2026-09', '2026-07', '2026-08', '2026-08')):
            ticket360.upload(self.home, 'LG', self.slp(f'l{n}.txt', random.sample(range(2858260000 + 1000 * n, 2858260900 + 1000 * n), 9 + n)), month, 'u')
            emd.upload(self.home, self.emds(f'e{n}.csv', random.sample(range(1000 * n + 1, 1000 * n + 900), 9 + n)), month, 'u')
            with closing(registers._open(self.home, 'Paid Seat')) as c, c:
                ident = c.execute('INSERT INTO paid_file(period,sha,name,actor) VALUES(?,?,?,?)', (month, str(n), f'p{n}.xlsx', 'u')).lastrowid
            put_lines(self.home, 'paid_row', ident, [(i, f'{x:010d}', f'{x}.00') for i, x in enumerate(random.sample(range(9000), 9 + n), 2)])
        dest = self.base / 'out.xlsx'
        for role in ('LG', 'RAF', 'EMD', 'Paid Seat'):
            for q in ({}, {'period': '2026-08'}):
                made = []
                for turn in (registers.TURN, 4):
                    with mock.patch.object(registers, 'TURN', turn):
                        registers.export(self.home, role, q, dest)
                    w = load_workbook(dest); made.append(list(w.worksheets[1].iter_rows(values_only=True))); w.close()
                with self.subTest(role=role, q=q):
                    self.assertEqual(len(made[0]), 1 if role == 'RAF' else 43 - 19 * bool(q)); self.assertEqual(*made)


if __name__ == '__main__':
    unittest.main()
