"""What LG, RAF, Short / Over, Paid Seat and EMD hold for the open documents and their related documents, and the conjunction tickets."""
import json
import random
import tempfile
import time
import unittest
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import emd
import engine as e
import offsets
import pool
import register_values as rv
import related
import short_over
import ticket360
import tickets
import workspace
from testkit import App, Home

HEAD = sorted(e.SPECS['SLP'][1])
USER = 'corp\\loader'  # Windows takes accounts of this form only
KEYS = [k for _, some in rv.columns() for k, _, _ in some]


def slp_text(role, lines, n=1):
    """An LG or RAF file with these lines, see Registers."""
    rows = []
    for t, aed, *more in lines:
        fc, ccy = more or (aed, 'AED')
        rows.append({'Reference No': f'{n:04d}', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Other Reference': f'{t[:3] if len(t) == 13 else "176"}-{t[-10:]}-1', 'Account Code': '41061' if role == 'RAF' else '41008-135',
                     'Currency Code': ccy, 'Amount': str(fc), 'Amount in Default Currency': str(aed)})
    return '|'.join(HEAD) + '\n' + '\n'.join('|'.join(r.get(k, '') for k in HEAD) for r in rows)


class Registers:
    """Small files for each register. A line of LG or RAF is (ticket, AED), or (ticket, AED, entered value, currency); a ticket of 13 digits has its airline code."""
    user = USER

    def _file(self, name, text):
        self.files = getattr(self, 'files', 0) + 1
        path = self.home / f'{self.files} {name}'
        path.write_text(text, encoding='utf-8')
        return path

    def slp(self, role, *lines, month='2026-09'):
        return ticket360.upload(self.home, role, self._file(role + '.txt', slp_text(role, lines, getattr(self, 'files', 0) + 1)), month, self.user)

    def emd(self, *lines, month='2026-09'):
        """(EMD number, coupon or '', ticket or '', currency, FC)"""
        return emd.upload(self.home, self._file('emd.csv', 'EMD Number,Coupon,Associated Ticket,Currency,Amount\n' + '\n'.join(','.join(map(str, r)) for r in lines)), month, self.user)

    def paid(self, *lines, month='2026-09'):
        book = Workbook()
        book.active.append(['Tickets', 'Paid Seat (FC)'])
        for t, fc in lines:
            book.active.append([t, float(fc)])
        path = self._file('paid.xlsx', '')
        book.save(path)
        return related.paid_upload(self.home, path, month, self.user)

    def short(self, *lines, day='2026-09-30'):
        path = self._file('short.csv', '')
        path.write_text('Nominal,Sub Nom,System Ref No,Primary Reco Code,Base Amount\n' + '\n'.join(f'16064,00000,R{self.files}-{i},{t},{aed}' for i, (t, aed) in enumerate(lines)), encoding='utf-8')
        q = dict(nominal='16064', subnom='00000', active='1', reason='Test', day=day, complete='1', aed='1')
        short_over.configure(self.home, q, self.user)
        return short_over.replace(self.home, path, q, self.user, short_over.replace(self.home, path, q, self.user)['proof'])

    def links(self, *pairs, month='2026-09'):
        """(original, reissued)"""
        return tickets.upload(self.home, self._file('reissue.csv', 'ORIGINAL TICKET,Document\n' + '\n'.join(','.join(p) for p in pairs)), month, self.user)

    def start(self):
        with closing(workspace.connect(self.home, USER)):
            pass
        self.place = tempfile.TemporaryDirectory()
        self.addCleanup(self.place.cleanup)

    def lines(self):
        return [list(r) for r in self.sql("SELECT sub,doc,ccy FROM main.item WHERE state IN ('open','pending') ORDER BY id")]

    def on_page(self, hide=()):
        """{(subnominal, document): {column: value}} beside the lines of the pool list, only what is there."""
        lines = self.lines()
        return {tuple(line): r for line, r in zip(lines, rv.page(self.home, lines, hide))}

    def in_file(self, hide=()):
        """The same beside the lines of an Excel file."""
        out = {}
        with closing(offsets.connect(self.home)) as p, p:
            p.execute('BEGIN')
            where = "FROM item WHERE state IN ('open','pending')"
            cells, joins = rv.beside(self.home, p, 'SELECT sub,doc ' + where, (), hide)
            keys = [k for _, some in rv.columns(hide, self.home) for k, _, _ in some]
            for sub, doc, ccy, *r in p.execute(f"SELECT sub,doc,ccy,{','.join(sql for _, sql in cells)} {where.replace('FROM item', 'FROM item' + joins)}"):
                out[sub, doc, ccy] = {k: v for k, v in zip(keys, r) if v != ''}
        return out

    def computed(self, hide=(), **q):
        """The same of the comparison of all documents: {(subnominal, ticket): {column: value}}, computed anew."""
        self.state = rv.compute(self.home, q, self.place.name, hide)
        r = rv.rows(self.state, dict(size=100))
        names = [*r['headers'], *(k for _, some in r['groups'] for k, _, _ in some)]
        return {(x[0], x[1]): {k: v for k, v in zip(names, x) if v is not None} for x in r['rows']}

    def seen(self):
        """What is beside each line; the page, the file and the computation have to say the same."""
        page = self.on_page()
        with patch.object(rv, 'FEW', 0), patch.object(rv, 'CHUNK', 7), patch.object(rv, 'SLICE', 5):  # as with very many documents
            file, whole = self.in_file(), self.computed()
        self.assertEqual(page, file)
        for (sub, doc, ccy), mine in page.items():
            if t := tickets.ticket(doc):
                all_ = whole[sub, t]
                if all_.get('Currency') == ccy:
                    self.assertEqual({k: v for k, v in all_.items() if k in KEYS}, mine, (sub, doc))
        return {(sub, doc): v for (sub, doc, _), v in page.items()}


class Values(Registers, Home):
    def setUp(self):
        super().setUp()
        self.start()
        self.scope('M692', 'M164')

    def test_the_columns(self):
        names = [name for _, some in rv.columns() for _, name, _ in some]
        self.assertEqual(names[:8], ['LG doc AED', 'LG related AED', 'RAF doc AED', 'RAF related AED', 'Short / Over doc AED', 'Short / Over related AED', 'Paid Seat doc FC', 'Paid Seat related FC'])
        self.assertEqual(names[8:18], [f'EMD {word} {x} FC' for word in ('doc', 'related') for x in ('coupon 1', 'coupon 2', 'coupon 3', 'coupon 4', 'total')])
        self.assertEqual(names[18:], ['Conjunction ticket', 'Conjunction AED', 'Conjunction FC'])
        self.assertEqual([name for _, some in rv.columns({'emd', 'raf', 'reissue', 'conjunction'}) for _, name, _ in some], ['LG doc AED', 'Short / Over doc AED', 'Paid Seat doc FC'])

    def test_of_the_document_and_of_its_related_documents(self):
        self.links(('2858200001', '2858200002'), ('2858200002', '2858200003'), ('2858200001', '2858200009'))
        self.item('2858200002', '100.00'); self.item('2858200002', '-40.00', sub='M692'); self.item('2858200005', '7.00'); self.item('INVOICE', '1.00')
        self.slp('LG', ('2858200002', '-20.00'), ('2858200002', '5.00'), ('2858200001', '-60.00'), ('2858200009', '-1.00')); self.slp('RAF', ('2858200003', '9.00'))
        self.short(('2858200002', '-3.00'), ('2858200002', '3.00')); self.paid(('2858200003', '12'), ('2858200001', '13'))
        both = dict(lg='-15.00', lg_r='-61.00', raf_r='9.00', short='0.00', paid_r='25.00')
        self.assertEqual(self.seen(), {('M164', '2858200002'): both, ('M692', '2858200002'): both, ('M164', '2858200005'): {}, ('M164', 'INVOICE'): {}})
        r = self.computed()['M164', '2858200002']
        self.assertEqual((r['Related documents'], r['Lines'], r['Open AED'], r['Open FC'], r['Currency']), ('2858200001 +2', 1, '100.00', '100.00', 'AED'))
        self.assertEqual([(x['key'], x['name'], x['doc'], x['related'], x['either']) for x in self.state['held']], [('lg', 'LG', 2, 2, 2), ('raf', 'RAF', 0, 2, 2), ('short', 'Short / Over', 2, 0, 2), ('paid', 'Paid Seat', 0, 2, 2)])
        self.assertEqual((self.state['any'], self.state['others']), (2, 1))
        self.assertEqual((self.state['documents'], self.state['lines'], self.state['aed'], self.state['empty']), (3, 3, '67.00', ['EMD']))
        # On a related document that is open itself, the values change places.
        self.item('2858200001', '1.00')
        self.assertEqual(self.seen()['M164', '2858200001'], dict(lg='-60.00', lg_r='-16.00', raf_r='9.00', short_r='0.00', paid='13.00', paid_r='12.00'))

    def test_nothing_changes(self):
        self.item('2858200001', '100.00'); self.slp('LG', ('2858200001', '-100.00'))
        before = self.sql('SELECT * FROM main.item')
        self.seen()
        self.assertEqual((self.sql('SELECT * FROM main.item'), self.sql('SELECT count(*) FROM main.item_account')), (before, [(0,)]))

    def test_emd_by_coupon_in_fc(self):
        self.links(('2858200001', '2858200002'))
        self.item('2858200002', '367.25', ccy='USD', fc='100.00'); self.item('1768200000001', '36.73', ccy='AED', fc='36.73')
        self.emd(('1768200000001', 1, '2858200002', 'USD', 10), ('1768200000001', 2, '2858200002', 'USD', 20), ('1768200000002', 2, '2858200002', 'USD', 5), ('1768200000003', '', '2858200002', 'USD', 1), ('1768200000004', 4, '2858200001', 'USD', 7))
        self.assertEqual(self.seen(), {('M164', '2858200002'): dict(c1='10.00', c2='25.00', emd='36.00', c4_r='7.00', emd_r='7.00'), ('M164', '1768200000001'): dict(c1='USD 10.00', c2='USD 20.00', emd='USD 30.00')})
        # Another currency is named, and never added.
        self.emd(('1768200000005', 1, '2858200002', 'EUR', 1000), ('1768200000006', 3, '2858200002', 'EUR', 2))
        self.assertEqual(self.seen()['M164', '2858200002'], dict(c1='EUR 1,000.00 + USD 10.00', c2='USD 25.00', c3='EUR 2.00', emd='EUR 1,002.00 + USD 36.00', c4_r='7.00', emd_r='7.00'))

    def test_an_emd_found_by_its_number_and_its_ticket_counts_once(self):
        self.links(('1768200000001', '2858200002'))
        self.item('2858200002', '1.00', ccy='USD'); self.item('1768200000001', '1.00', ccy='USD')
        self.emd(('1768200000001', 1, '2858200002', 'USD', 10))
        self.assertEqual(self.seen(), {('M164', '2858200002'): dict(c1='10.00', emd='10.00'), ('M164', '1768200000001'): dict(c1='10.00', emd='10.00')})

    def test_a_family_of_very_many_tickets(self):
        """One wrong original for thousands of reissued tickets: each has the values of all the others, worked out without going through them one by one."""
        docs = [f'{2858300000 + i:010d}' for i in range(4000)]
        self.links(*(('2858200001', d) for d in docs))
        with closing(pool.db(self.home)) as c, c:
            for d in docs:
                pool.insert(c, 'M164', '2026-09', 'SLP', d, '', '', 'USD', '1.00', '3.67', 'x', 1, 'open', tag='Sale')
        self.slp('LG', *((d, '-3.00') for d in docs), ('2858200001', '-1.00')); self.emd(*((f'{1768200000000 + i}', i % 4 + 1, d, 'USD', 2) for i, d in enumerate(docs)))
        start = time.perf_counter()
        got = self.computed()['M164', docs[5]]
        self.assertLess(time.perf_counter() - start, 20)
        self.assertEqual({k: got[k] for k in ('Related documents', 'lg', 'lg_r', 'c2', 'c1_r', 'c2_r', 'emd_r')}, {'Related documents': '2858200001 +3999', 'lg': '-3.00', 'lg_r': '-11998.00', 'c2': '2.00', 'c1_r': '2000.00', 'c2_r': '1998.00', 'emd_r': '7998.00'})
        self.assertEqual(rv.page(self.home, [['M164', docs[5], 'USD']])[0], {k: v for k, v in got.items() if k in KEYS})

    def test_airline_codes(self):
        self.item('0162858200001', '100.00'); self.item('2858200002', '50.00'); self.item('176-2858200003', '5.00'); self.item(' 2858200004 ', '6.00')
        self.slp('LG', ('1762858200001', '-1.00'), ('1762858200002', '-2.00'), ('0162858200002', '-3.00'), ('2858200003', '-4.00'), ('2858200004', '-5.00'))
        self.assertEqual({doc: v.get('lg') for (_, doc), v in self.seen().items()}, {'0162858200001': None, '2858200002': None, '176-2858200003': '-4.00', ' 2858200004 ': '-5.00'})  # 0002 does not say which of the two it is

    def test_conjunction_tickets_with_aed_and_fc(self):
        self.item('2858200001', '100.00', ccy='USD', fc='27.23'); self.item('2858200002', '-90.00', ccy='USD', fc='-24.50'); self.item('2858200002', '-5.00', ccy='USD', fc='-1.36')
        self.item('2858200003', '-4.00'); self.item('2858200004', '9.00', sub='M692', ccy='EUR', fc='2.00'); self.item('2858200007', '1.00'); self.item('2858200008', '-1.00', branch='Exchange Impact'); self.item('2858200009', '1.00')
        got = {k: tuple(v.get(n) for n in ('next', 'next_aed', 'next_fc')) for k, v in self.seen().items()}
        self.assertEqual(got['M164', '2858200001'], ('2858200002', '-95.00', '-25.86'))
        self.assertEqual(got['M164', '2858200002'], ('2858200001', '100.00', '27.23'))  # 0003 has the same sign
        self.assertEqual(got['M164', '2858200003'], ('2858200004 in M692', '9.00', 'EUR 2.00'))
        self.assertEqual({got['M164', x] for x in ('2858200007', '2858200008', '2858200009')}, {(None,) * 3})

    def test_what_is_switched_off(self):
        self.links(('2858200001', '2858200002')); self.item('2858200002', '1.00'); self.item('2858200003', '-1.00')
        self.slp('LG', ('2858200002', '2.00'), ('2858200001', '3.00')); self.slp('RAF', ('2858200002', '4.00'))
        for hide, want in ((set(), dict(lg='2.00', lg_r='3.00', raf='4.00', next='2858200003', next_aed='-1.00', next_fc='-1.00')), ({'raf', 'conjunction'}, dict(lg='2.00', lg_r='3.00')), ({'reissue', 'lg'}, dict(raf='4.00', next='2858200003', next_aed='-1.00', next_fc='-1.00'))):
            self.assertEqual(self.on_page(hide)['M164', '2858200002', 'AED'], want)
            self.assertEqual(self.in_file(hide)['M164', '2858200002', 'AED'], want)
            self.assertEqual({k: v for k, v in self.computed(hide)['M164', '2858200002'].items() if k in KEYS}, want)
        self.assertNotIn('Related documents', self.computed({'reissue'})['M164', '2858200002'])
        self.assertEqual(self.on_page(set(rv.REGISTERS) | {'conjunction'})['M164', '2858200002', 'AED'], {})

    def test_which_documents_are_listed(self):
        self.item('2858200001', '10.00', period='2026-08'); self.item('2858200012', '-30.00', sub='M692', state='pending'); self.item('2858200023', '5.00', state='offset'); self.item('2858200034', '1.00')
        self.slp('LG', ('2858200001', '1.00')); self.paid(('2858200012', '2'))
        self.assertEqual([x[1] for x in self.computed()], ['2858200012', '2858200001', '2858200034'])  # the largest first
        self.assertEqual(set(self.computed(sub='m164', period='2026-08')), {('M164', '2858200001')})
        self.computed()
        for found, want in (('any', {'2858200001', '2858200012'}), ('lg', {'2858200001'}), ('paid', {'2858200012'}), ('none', {'2858200034'}), ('next', set())):
            self.assertEqual({r[1] for r in rv.rows(self.state, dict(found=found))['rows']}, want, found)
        self.assertEqual([r[1] for r in rv.rows(self.state, dict(doc='176-2858200012'))['rows']], ['2858200012'])
        for wrong, q in (('10 or 13 digits', dict(doc='28582')), ('listed register', dict(found='x')), ('listed register', dict(found='emd'))):
            with self.assertRaisesRegex(ValueError, wrong):
                rv.rows(self.state, q)
        self.place.cleanup()
        with self.assertRaisesRegex(ValueError, 'Compute the registers again'):
            rv.rows(self.state, {})
        self.assertEqual(rv.empty(self.home), {'raf', 'short', 'emd'})
        with tempfile.TemporaryDirectory() as tmp:  # it is asked with each page, so it creates nothing
            with closing(e.db(Path(tmp))) as c:
                before = c.execute('SELECT count(*) FROM sqlite_master').fetchone()[0]
            self.assertEqual(rv.empty(Path(tmp)), set(rv.REGISTERS))
            with closing(e.db(Path(tmp))) as c:
                self.assertEqual(c.execute('SELECT count(*) FROM sqlite_master').fetchone()[0], before)


class Screen(Registers, App):
    """The same as the app runs it: the pool list, the Excel files, the screen Compute registers, and who sees what."""

    def setUp(self):
        with patch('workspace.account', return_value=USER):
            super().setUp()
        self.owner = self.bridge
        self.scope('M692', 'M164')
        self.links(('2858200001', '2858200002'))
        self.item('2858200002', '367.25', ccy='USD', fc='100.00'); self.item('2858200003', '-300.00', ccy='USD', fc='-81.69'); self.item('2858200005', '45.00', sub='M692'); self.item('INV 1', '3.00')
        self.slp('LG', ('2858200002', '-20.00'), ('2858200001', '-60.00')); self.slp('RAF', ('2858200001', '9.00')); self.paid(('2858200005', '12'))
        self.emd(('1768200000001', 1, '2858200002', 'USD', 10), ('1768200000001', 2, '2858200002', 'EUR', '1020.50'), ('1768200000002', 3, '2858200001', 'USD', 7))
        self.first = dict(lg='-20.00', lg_r='-60.00', raf_r='9.00', c1='USD 10.00', c2='EUR 1,020.50', emd='EUR 1,020.50 + USD 10.00', c3_r='7.00', emd_r='7.00', next='2858200003', next_aed='-300.00', next_fc='-81.69')

    def person(self, who, level, subs=None):
        workspace.save_group(self.home, USER, dict(name=level, level=level, **(dict(subs=subs) if subs else {})))
        self.bridge = self.owner
        self.op('settings-staff-add', text=f'{who}, Somebody Else, {level}')
        with patch('workspace.account', return_value=who):
            import desktop
            self.bridge = desktop.Bridge(self.home)
        self.addCleanup(self.bridge._close)

    def switch(self, **parts):
        self.op('feature-save', scope='everyone', name='', changes=json.dumps({k.replace('__', '.'): v for k, v in parts.items()}))

    def beside(self):
        """What the pool list shows beside its lines: (headings above the columns, {document: values})."""
        r = self.op('pool-list', registers='yes')
        if 'groups' not in r:
            return None, None
        found = self.op('values-page', lines=json.dumps([[x[1], x[4], x[7]] for x in r['rows']]))
        return [g[0] for g in r['groups']], {x[4]: v for x, v in zip(r['rows'], found['rows'])}

    def sheet(self, path, name):
        with closing(load_workbook(path, read_only=True)) as book:  # Windows does not let the app replace a file that is open
            return [list(r) for r in book[name].iter_rows(values_only=True)]

    def facts(self, path):
        return {r[1]: r[2] for r in self.sheet(path, 'Report') if len(r) > 2 and r[1]}

    def saved(self, op, name, **q):
        """The rows of a sheet the app saves: {document: {heading: value}}, with only the columns of the registers, and their headings."""
        path = self.home / 'out.xlsx'
        self.picks(path)
        self.op(op, **q)
        rows = self.sheet(path, name)
        known = {name for _, some in rv.columns() for _, name, _ in some} | {'Entered value'}
        doc, at = rows[0].index('Document'), [i for i, h in enumerate(rows[0]) if h in known]
        return [rows[0][i] for i in at], {r[doc]: {rows[0][i]: r[i] for i in at if r[i] is not None} for r in rows[1:] if any(x is not None for x in r)}

    HELD = ['LG AED', 'RAF AED', 'Paid Seat FC', 'EMD FC, this document', 'EMD FC, related documents', 'Conjunction ticket']  # nothing is loaded for Short / Over

    def test_beside_the_lines_of_the_pool(self):
        self.assertNotIn('groups', self.op('pool-list'))
        self.assertEqual(self.beside(), (self.HELD, {'2858200002': self.first, '2858200003': dict(next='2858200002', next_aed='367.25', next_fc='100.00'), '2858200005': dict(paid='12.00'), 'INV 1': {}}))
        self.short(('2858200002', '-3.00'))
        self.assertIn('Short / Over AED', self.beside()[0])

    def test_the_files(self):
        first = {'LG doc AED': -20, 'LG related AED': -60, 'RAF related AED': 9, 'EMD doc coupon 1 FC': 'USD 10.00', 'EMD doc coupon 2 FC': 'EUR 1,020.50', 'EMD doc total FC': 'EUR 1,020.50 + USD 10.00', 'EMD related coupon 3 FC': 7, 'EMD related total FC': 7,
                 'Conjunction ticket': '2858200003', 'Conjunction AED': -300, 'Conjunction FC': -81.69}
        names = [name for _, some in rv.columns({'short'}) for _, name, _ in some]
        head, got = self.saved('export-pool', 'Exception Pool', registers='yes')
        self.assertEqual((head, got['2858200002'], got['2858200005'], got['INV 1'], len(got)), (names, first, {'Paid Seat doc FC': 12}, {}, 4))
        self.assertEqual(self.saved('export-pool', 'Exception Pool', registers='yes', sub='M692')[1], {'2858200005': {'Paid Seat doc FC': 12}})
        self.assertEqual(self.saved('export-pool', 'Exception Pool')[0], [])
        self.assertNotIn('Archive', self.facts(self.home / 'out.xlsx'))
        # The Excel list for accounts and entries has them too. They are not read when it comes back.
        head, got = self.saved('tag-template', 'Exceptions', registers='yes')
        self.assertEqual((head, got['2858200002'], got['INV 1']), (['Entered value', *names], {'Entered value': 100, **first}, {'Entered value': 3}))
        self.op('tag-file')
        x = self.op('tag-check')
        self.assertEqual((x['lines'], x['problems'], x['unused']), (0, 0, []))
        self.assertEqual(self.saved('tag-template', 'Exceptions')[0], [])
        self.refused('column of the Excel list already', 'account-save', name='LG doc AED', kind='account')

    def test_the_screen(self):
        self.assertEqual(self.op('values-options'), dict(subs=['M164', 'M692'], unread=0))
        for op in ('values-list', 'values-export'):
            self.refused('Compute the registers first', op)
        r = self.op('values-run', sub='M164')
        self.assertEqual((r['documents'], r['lines'], r['others'], r['aed'], r['any'], r['pairs'], r['empty'], [x['key'] for x in r['held']]), (2, 2, 1, '67.25', 1, 2, ['Short / Over'], ['lg', 'raf', 'paid', 'emd']))
        self.assertEqual(set(r) & {'place', 'hide'}, set())
        self.assertEqual(self.op('values-run')['documents'], 3)
        with self.bridge._lock:
            place = Path(self.bridge._files['register values']['place'])
        self.assertEqual([x.name for x in place.parent.glob('registers-*')], [place.name])  # the first one is gone
        r = self.op('values-list', found='lg')
        keys = [k for _, some in r['groups'] for k, _, _ in some]
        self.assertEqual(r['rows'][0][:7], ['M164', '2858200002', 1, 'USD', '100.00', '367.25', '2858200001'])
        self.assertEqual({k: v for k, v in zip(keys, r['rows'][0][7:]) if v is not None}, self.first)
        path = self.home / 'values.xlsx'
        self.picks(path)
        self.assertEqual(self.op('values-export', found='any'), 'values.xlsx')
        rows = self.sheet(path, 'Documents')
        self.assertEqual((rows[0][:9], len(rows)), (['Subnominal', 'Document', 'Lines', 'Currency', 'Open FC', 'Open AED', 'Related documents', 'LG doc AED', 'LG related AED'], 3))
        self.assertEqual(rows[1][:9], ['M164', '2858200002', 1, 'USD', 100, 367.25, '2858200001', -20, -60])
        self.assertEqual(self.facts(path)['Selection'], 'Found in any register')
        self.picks(None)
        self.assertIsNone(self.op('values-export'))

    def test_who_may_do_what(self):
        self.person('corp\\clerk', 'operator', 'M692')
        self.assertEqual(self.op('values-options')['subs'], ['M692'])  # whose reissues they may recalculate
        self.assertEqual(self.op('values-run')['documents'], 3)        # looking is not limited to the own subnominals
        self.op('emd-coupons')
        self.person('corp\\reader', 'viewer')
        self.op('values-run')
        self.assertEqual((self.op('values-list')['total'], self.beside()[1]['2858200002']), (3, self.first))
        self.refused('read-only', 'emd-coupons')
        self.refused('read-only', 'ticket-recalculate', sub='M164')

    def test_what_is_switched_off(self):
        self.switch(lg__view=False, reissue__view=False)
        some = {k: v for k, v in self.first.items() if not k.startswith('lg') and not k.endswith('_r')}
        self.assertEqual((self.beside()[0], self.beside()[1]['2858200002']), (['RAF AED', 'Paid Seat FC', 'EMD FC, this document', 'Conjunction ticket'], some))
        r = self.op('values-run')
        self.assertEqual(([x['key'] for x in r['held']], r['chains'], self.op('values-list')['headers'][-1]), (['raf', 'paid', 'emd'], False, 'Open AED'))
        self.refused('listed register', 'values-list', found='lg')
        self.assertEqual([h for h in self.saved('export-pool', 'Exception Pool', registers='yes')[0] if 'LG' in h or 'related' in h], [])
        self.switch(pool__conjunction=False)
        self.assertEqual((self.beside()[0][-1], self.op('values-run')['pairs']), ('EMD FC, this document', None))
        self.switch(pool__registers=False)
        self.assertEqual(self.beside(), (None, None))
        for op in ('values-options', 'values-run', 'values-list', 'values-export', 'values-page', 'emd-coupons'):
            self.refused('switched off', op, lines='[]')
        for op, name in (('export-pool', 'Exception Pool'), ('tag-template', 'Exceptions')):
            self.assertEqual(self.saved(op, name, registers='yes')[0], [])

    def test_after_the_reissue_step(self):
        """The related documents are those the reissue register links now, also of links loaded after the last recalculation."""
        self.op('ticket-recalculate', sub='M164')
        self.links(('2858200002', '2858200009')); self.slp('LG', ('2858200009', '-5.00'), month='2026-10')
        self.assertEqual(self.beside()[1]['2858200002']['lg_r'], '-65.00')
        self.item('2858200009', '1.00')
        self.assertEqual({k: self.beside()[1]['2858200009'].get(k) for k in ('lg', 'lg_r')}, dict(lg='-5.00', lg_r='-80.00'))

    def test_emd_files_an_earlier_version_loaded(self):
        """Their coupons are not known until they are read again, the first step of Compute."""
        with closing(e.db(self.home)) as c, c:
            c.execute('DELETE FROM emd_coupon')
        self.assertEqual((self.op('values-options')['unread'], self.op('values-page', lines='[]')['note']), (1, '1 EMD file of an earlier version has only totals here until Compute registers reads its coupons.'))
        self.assertEqual(self.op('emd-coupons'), dict(files=1, lost=[]))
        self.assertEqual(self.op('values-page', lines='[]')['note'], '')
        self.assertEqual((self.op('values-options')['unread'], self.beside()[1]['2858200002']), (0, self.first))

    def test_months_in_the_archive_are_not_read(self):
        self.slp('LG', ('2858200002', '-1.00'), month='2025-06')
        self.assertEqual((self.op('values-run')['note'], self.beside()[1]['2858200002']['lg']), ('', '-21.00'))
        self.op('archive-put', picks='{"LG":["2025-06"]}', reason='Closed')
        self.assertRegex(self.op('values-run')['note'], 'LG.*2025-06')
        self.assertRegex(self.op('values-page', lines='[]')['note'], 'LG.*2025-06')
        self.assertEqual(self.beside()[1]['2858200002']['lg'], '-20.00')
        self.saved('export-pool', 'Exception Pool', registers='yes')
        self.assertRegex(self.facts(self.home / 'out.xlsx')['Archive'], 'LG.*2025-06')
        self.op('archive-back', picks='{"LG":["2025-06"]}', reason='Asked for')
        self.assertEqual((self.op('values-run')['note'], self.beside()[1]['2858200002']['lg']), ('', '-21.00'))

    def test_whether_there_is_anything_to_show(self):
        """The pool list starts with these columns once a register is loaded, until this PC chooses for itself."""
        self.assertTrue(self.op('settings-status')['registers'])
        self.op('save-appearance', registers='0')
        self.assertFalse(self.op('settings-status')['registers'])
        self.refused('listed option', 'save-appearance', registers='x')
        with tempfile.TemporaryDirectory() as tmp:
            self.home = Path(tmp)
            with patch('workspace.account', return_value=USER):
                App.setUp(self)
            self.assertFalse(self.op('settings-status')['registers'])
            self.bridge._close()


# ---- against a slow version -------------------------------------------------------------------------------

def slowly(home, held):
    """What is beside each open line, worked out line by line. held: {register: [(numbers of the line, coupon, currency, amount)]}."""
    cents = lambda v: int((D(str(v)) * 100).to_integral_value())
    with closing(offsets.connect(home)) as c:
        items = [dict(r) for r in c.execute("SELECT * FROM item WHERE state IN ('open','pending')")]
        links = tickets.known(home, c, [i['doc'] for i in items])
        from testkit import held_lines
        parent = dict(held_lines(home, 'ticket_link', 'reissued,original'))
    root = lambda t: root(parent[t]) if t in parent else t
    parts = lambda t: (t[-10:], t[:-10])
    out, plain = {}, lambda n: f'{D(n) / 100:.2f}'

    def texts(by, own):  # {currency: fils}
        if not by:
            return None
        if len(by) == 1:
            (ccy, n), = by.items()
            return plain(n) if ccy in ('', own) else f'{ccy} {D(n) / 100:,.2f}'
        return ' + '.join(f'{ccy} {D(n) / 100:,.2f}'.strip() for ccy, n in sorted(by.items()))
    for i in items:
        t = tickets.ticket(i['doc'])
        mine = out.setdefault((i['sub'], i['doc'], i['ccy']), {})
        if not t:
            continue
        top, others = tickets.resolve(links, t, either=True), defaultdict(set)
        for x in {*parent, *parent.values()} if top else ():
            if root(x) == top and x[-10:] != t[-10:]:
                others[x[-10:]].add(x[:-10])
        related_ = {(n, next(iter(found)) if len(found) == 1 else '') for n, found in others.items()}
        for key, theirs in held.items():
            sums = {'': defaultdict(lambda: defaultdict(int)), '_r': defaultdict(lambda: defaultdict(int))}
            codes = defaultdict(set)
            for numbers, *_ in theirs:
                for n, code in map(parts, numbers):
                    codes[n].add(code)
            hit = lambda asked, numbers: any(a[0] == n and (not a[1] or not code or a[1] == code) and (a[1] or len(codes[n] - {''}) < 2) for a in asked for n, code in map(parts, numbers))
            for numbers, coupon, ccy, value in theirs:
                end = '' if hit({parts(t)}, numbers) else '_r' if hit(related_, numbers) else None
                if end is not None:
                    sums[end]['emd' if key == 'emd' else key][ccy] += cents(value)
                    if coupon:
                        sums[end][f'c{coupon}'][ccy] += cents(value)
            for end, found in sums.items():
                ccys = {c for by in found.values() for c in by}
                for name, by in found.items():
                    # With several currencies in the document every amount is named, also one that is there in one of them only.
                    mine[name + end] = texts(by, i['ccy']) if len(ccys) < 2 or len(by) > 1 else ' '.join(x for x in (next(iter(by)), f'{D(next(iter(by.values()))) / 100:,.2f}') if x)
        by = defaultdict(lambda: defaultdict(list))
        for x in items:
            if (u := tickets.ticket(x['doc'])) and x['branch'] != 'Exchange Impact':
                by[u][x['sub']].append(x)
        total = lambda u, sub: sum(cents(x['aed']) for x in by[u][sub])
        found = []
        for u in list(by):
            if abs(int(u[-10:]) - int(t[-10:])) == 1 and (len(u) == 10 or len(t) == 10 or u[:3] == t[:3]) and i['sub'] in by.get(t, {}):
                same = set(by[u]) & set(by[t])
                found += [(u, s) for s in by[u] if (s == i['sub'] if same else True) and total(u, s) * total(t, i['sub']) < 0]
        if found:
            fc = defaultdict(int)
            for u, s in found:
                for x in by[u][s]:
                    fc[x['ccy']] += cents(x['fc'])
            mine.update(next=', '.join(u + ('' if s == i['sub'] else f' in {s}') for u, s in sorted(found, key=lambda x: (int('1' + x[0]), x[1]))), next_aed=plain(sum(total(u, s) for u, s in found)), next_fc=texts(fc, i['ccy']))
    return out


class AtRandom(Registers, Home):
    SEEDS = range(12)

    def one(self, seed):
        rnd = random.Random(seed)
        code = lambda t: rnd.choice(('', '', '', '176', '176', '016')) + t
        numbers = [f'{2858200000 + rnd.randrange(9):010d}' for _ in range(5)] + [f'{2858200020 + i:010d}' for i in range(rnd.randrange(4, 9))]
        money = lambda: rnd.choice((10, 20, 30, 40, 50, 60, 100, '10.40', '1030.30')) if rnd.random() < .85 else f'{rnd.randrange(1, 9999) / 100:.2f}'
        signed = lambda: f"{'-' if rnd.random() < .6 else ''}{money()}"
        self.start()
        self.scope('M692', 'M164')
        pairs, used = [], set()
        for _ in range(rnd.randrange(0, 8)):
            a, b = rnd.choice(numbers), rnd.choice(numbers)
            if a < b and b not in used:  # always a higher number, so there is no circle
                used.add(b)
                pairs.append((a, b))
        if pairs:
            self.links(*pairs)
        held = {k: [] for k in rv.REGISTERS}
        for role in ('LG', 'RAF'):
            for month in ('2026-08', '2026-09')[:rnd.randrange(0, 3)]:
                lines = list(dict.fromkeys(((rnd.choice(('176', '176', '016')) + rnd.choice(numbers)), signed(), signed(), rnd.choice(('USD', 'AED'))) for _ in range(rnd.randrange(1, 9))))  # a register keeps a line that a file repeats once
                self.slp(role, *lines, month=month)
                held[role.lower()] += [((t,), '', '', aed) for t, aed, *_ in lines]
        if rnd.random() < .7:
            lines = [(code(rnd.choice(numbers)), signed()) for _ in range(rnd.randrange(1, 6))]
            self.short(*lines)
            held['short'] = [((t,), '', '', aed) for t, aed in lines]
        if rnd.random() < .8:
            lines = list(dict.fromkeys((code(rnd.choice((rnd.choice(numbers), f'{2858209000 + i:010d}'))), rnd.choice(('', 1, 2, 3, 4)), rnd.choice(('', code(rnd.choice(numbers)), code(rnd.choice(numbers)))), rnd.choice(('USD', 'USD', 'USD', 'AED', '')), money()) for i in range(rnd.randrange(1, 12))))
            self.emd(*lines)
            held['emd'] = [((a, b) if b else (a,), coupon, ccy, fc) for a, coupon, b, ccy, fc in lines]
        if rnd.random() < .7:
            lines = [(code(rnd.choice(numbers)), money()) for _ in range(rnd.randrange(1, 6))]
            self.paid(*lines)
            held['paid'] = [((t,), '', '', fc) for t, fc in lines]
        for _ in range(rnd.randrange(8, 26)):
            self.item(rnd.choice((code(rnd.choice(numbers)), code(rnd.choice(numbers)), 'INV 1')), signed(), sub=rnd.choice(('M692', 'M692', 'M164')), ccy=rnd.choice(('AED', 'USD', 'USD', 'EUR')), fc=signed(),
                      state=rnd.choice(('open', 'open', 'open', 'pending', 'offset')), branch=rnd.choice(('SLP', 'CCD', 'CCD', 'Exchange Impact')))
        got, want = self.on_page(), slowly(self.home, held)
        self.assertEqual(got, want, f'seed {seed}')
        self.seen()
        return [k for r in want.values() for k in r]

    def test_against_a_slow_version(self):
        seen = defaultdict(int)
        for seed in self.SEEDS:
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as tmp:
                self.home = Path(tmp)
                for kind in self.one(seed):
                    seen[kind] += 1
        return seen


if __name__ == '__main__':
    unittest.main()
