"""Open lines against LG, RAF, Short / Over, EMD and Paid Seat: what fits, the accounts it gives, and the amounts beside the pool list."""
import json
import random
import tempfile
import unittest
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal as D
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import accounts
import closed
import datastore
import emd
import engine as e
import entries
import offsets
import pool
import register_match as rm
import related
import short_over
import ticket360
import tickets
import workspace
from testkit import App, Home

HEAD = sorted(e.SPECS['SLP'][1])
USER = 'corp\\loader'  # Windows takes accounts of this form only
SIGNED = ('lg', 'raf', 'short')


def slp_text(role, lines, n=1):
    """An LG or RAF file with these lines, see Registers."""
    rows = []
    for t, aed, *more in lines:
        fc, ccy = more or (aed, 'AED')
        rows.append({'Reference No': f'{n:04d}', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Other Reference': f'{t[:3] if len(t) == 13 else "176"}-{t[-10:]}-1', 'Account Code': '41061' if role == 'RAF' else '41008-135',
                     'Currency Code': ccy, 'Amount': str(fc), 'Amount in Default Currency': str(aed)})
    return '|'.join(HEAD) + '\n' + '\n'.join('|'.join(r.get(k, '') for k in HEAD) for r in rows)


class Registers:
    """Small files for each register. A line is (ticket, AED), or (ticket, AED, entered value, currency); a ticket of 13 digits has its airline code."""
    user = USER

    def slp(self, role, *lines, month='2026-09'):
        self.files = getattr(self, 'files', 0) + 1
        path = self.home / f'{role} {self.files}.txt'
        path.write_text(slp_text(role, lines, self.files), encoding='utf-8')
        return ticket360.upload(self.home, role, path, month, self.user)

    def emd(self, *lines, month='2026-09'):
        """(EMD number, ticket, currency, amount FC, amount AED or '')"""
        self.files = getattr(self, 'files', 0) + 1
        path = self.home / f'emd {self.files}.csv'
        path.write_text('EMD Number,Associated Ticket,Currency,Amount,Amount AED\n' + '\n'.join(','.join(map(str, r)) for r in lines), encoding='utf-8')
        return emd.upload(self.home, path, month, self.user)

    def paid(self, *lines, month='2026-09'):
        self.files = getattr(self, 'files', 0) + 1
        book = Workbook()
        book.active.append(['Tickets', 'Paid Seat (FC)'])
        for t, fc in lines:
            book.active.append([t, float(fc)])
        path = self.home / f'paid {self.files}.xlsx'
        book.save(path)
        return related.paid_upload(self.home, path, month, self.user)

    def short(self, *lines, day='2026-09-30'):
        self.files = getattr(self, 'files', 0) + 1
        path = self.home / f'short {self.files}.csv'
        path.write_text('Nominal,Sub Nom,System Ref No,Primary Reco Code,Base Amount\n' + '\n'.join(f'16064,00000,R{self.files}-{i},{t},{aed}' for i, (t, aed) in enumerate(lines)), encoding='utf-8')
        q = dict(nominal='16064', subnom='00000', active='1', reason='Test', day=day, complete='1', aed='1')
        short_over.configure(self.home, q, self.user)
        return short_over.replace(self.home, path, q, self.user, short_over.replace(self.home, path, q, self.user)['proof'])

    def links(self, *pairs, month='2026-09'):
        """(original, reissued)"""
        self.files = getattr(self, 'files', 0) + 1
        path = self.home / f'reissue {self.files}.csv'
        path.write_text('ORIGINAL TICKET,Document\n' + '\n'.join(','.join(p) for p in pairs), encoding='utf-8')
        return tickets.upload(self.home, path, month, self.user)

    def start(self):
        with closing(workspace.connect(self.home, USER)):
            pass
        self.place = tempfile.TemporaryDirectory()
        self.addCleanup(self.place.cleanup)

    def compute(self, **q):
        self.state = rm.compute(self.home, q, self.place.name)
        return self.state

    def found(self, **q):
        """{(subnominal, document): (result, what clears it)}, computed anew."""
        s = self.compute(**q)
        out = {}
        for r in s['results']:
            for row in rm.rows(s, dict(kind=r['kind'], used=r['used'], size=100))['rows']:
                out[row[1], row[2]] = (r['kind'], row[-1])
        return out


class What(Registers, Home):
    """One document for each result."""
    def setUp(self):
        super().setUp()
        self.start()
        self.scope('M692', 'M164')

    def test_an_opposite_amount_clears(self):
        self.item('2858200001', '100.00'); self.item('2858200002', '-40.00'); self.item('2858200003', '15.00', sub='M692')
        self.slp('LG', ('2858200001', '-100.00')); self.slp('RAF', ('2858200002', '40.00')); self.short(('2858200003', '-15.00'))
        self.assertEqual(self.found(), {('M164', '2858200001'): ('clears', 'LG 100.00'), ('M164', '2858200002'): ('clears', 'RAF -40.00'), ('M692', '2858200003'): ('clears', 'Short / Over 15.00')})
        self.assertEqual([(r['name'], r['used'], r['documents'], r['aed'], r['gives']) for r in self.state['results']],
                         [('Clears', 'LG', 1, '100.00', True), ('Clears', 'RAF', 1, '-40.00', True), ('Clears', 'Short / Over', 1, '15.00', True)])
        self.assertEqual((self.state['lines'], self.state['documents'], self.state['aed'], self.state['empty']), (3, 3, '75.00', ['EMD', 'Paid Seat']))

    def test_two_registers_together(self):
        self.item('2858200001', '110.00'); self.item('2858200002', '60.00'); self.item('2858200002', '40.00')
        self.slp('LG', ('2858200001', '-20.00'), ('2858200002', '-70.00')); self.slp('RAF', ('2858200001', '-90.00'), ('2858200002', '-30.00'))
        self.assertEqual(self.found(), {('M164', '2858200001'): ('clears', 'LG 20.00, RAF 90.00'), ('M164', '2858200002'): ('clears', 'LG 70.00, RAF 30.00')})

    def test_all_lines_of_a_ticket_count(self):
        """Several lines of a register, and of the pool with and without the airline code, are one amount each."""
        self.item('2858200001', '100.00'); self.item('176-2858200001', '-30.00'); self.item('1762858200001', '5.00')
        self.slp('LG', ('2858200001', '-90.00'), ('2858200001', '15.00'), month='2026-08'); self.slp('LG', ('2858200001', '0.00'))
        self.assertEqual(self.found(), {('M164', '2858200001'): ('clears', 'LG 75.00')})
        self.assertEqual(rm.rows(self.state, {})['rows'][0][3:6], [3, '75.00', '-75.00'])

    def test_another_airline_is_another_ticket(self):
        self.item('0162858200001', '100.00'); self.item('2858200002', '50.00')
        self.slp('LG', ('1762858200001', '-100.00'), ('1762858200002', '-50.00'), ('0162858200002', '-50.00'))
        self.assertEqual(self.found(), {('M164', '0162858200001'): ('none', ''), ('M164', '2858200002'): ('none', '')})  # the second does not say which of the two it is

    def test_by_original_and_reissued_tickets(self):
        self.links(('2858200001', '2858200002'), ('2858200002', '2858200003'), ('2858200001', '2858200009'))
        self.item('2858200002', '100.00'); self.item('2858200005', '1.00')
        self.slp('RAF', ('2858200001', '-60.00'), ('2858200009', '-40.00'))
        self.assertEqual(self.found()['M164', '2858200002'], ('clears', 'RAF 100.00 under 2858200001'))
        self.assertEqual(self.found(chains='0')['M164', '2858200002'], ('none', ''))
        self.item('2858200003', '-100.00')  # the reissued ticket is open too: together they come to nothing
        self.assertEqual(self.found()['M164', '2858200002 +1'], ('zero', 'Reconcile the lines'))

    def test_in_its_currency(self):
        self.item('2858200001', '367.25', ccy='USD', fc='100.00'); self.item('2858200002', '367.25', ccy='USD', fc='100.00'); self.item('2858200003', '10.00', ccy='USD', fc='2.72')
        self.slp('LG', ('2858200001', '-366.90', '-100.00', 'USD'), ('2858200002', '-366.90', '-100.00', 'EUR'), ('2858200003', '-10.00', '-2.70', 'USD'))
        self.assertEqual(self.found(), {('M164', '2858200001'): ('rate', 'LG 366.90, Exchange 0.35'), ('M164', '2858200002'): ('part', 'LG 366.90, 0.35 stays open'), ('M164', '2858200003'): ('clears', 'LG 10.00')})
        self.assertEqual(self.found(tolerance='0.50')['M164', '2858200001'], ('clears', 'LG 367.25'))

    def test_amounts_without_a_sign(self):
        self.item('2858200001', '45.00'); self.item('2858200002', '-45.00'); self.item('1762858205003', '30.00'); self.item('2858200004', '80.00'); self.item('2858200005', '9.00')
        self.paid(('2858200001', '45'), ('2858200005', '8')); self.slp('LG', ('2858200004', '-35.00'))
        self.emd(('1762858205001', '2858200002', 'AED', '45', '45'), ('1762858205009', '2858200002', 'AED', '12', '12'), ('1762858205003', '2858200003', 'USD', '8.17', '30'), ('1762858205004', '2858200004', 'AED', '45', '45'))
        self.assertEqual(self.found(), {('M164', '2858200001'): ('value', 'Paid Seat 45.00'), ('M164', '2858200002'): ('value', 'EMD -45.00'), ('M164', '1762858205003'): ('value', 'EMD 30.00'),
                                        ('M164', '2858200004'): ('value', 'LG 35.00, EMD 45.00'), ('M164', '2858200005'): ('other', 'No amount fits')})
        self.assertEqual({r['used'] for r in self.state['results'] if r['kind'] == 'value'}, {'Paid Seat', 'EMD', 'LG + EMD'})

    def test_more_less_and_the_same_sign(self):
        self.item('2858200001', '60.00'); self.item('2858200002', '100.00'); self.item('2858200003', '20.00'); self.item('2858200004', '20.00'); self.item('2858200005', '7.00')
        self.slp('LG', ('2858200001', '-90.00'), ('2858200002', '-30.00'), ('2858200003', '20.00'), ('2858200004', '4.00'))
        self.assertEqual(self.found(), {('M164', '2858200001'): ('more', 'LG 60.00 of 90.00'), ('M164', '2858200002'): ('part', 'LG 30.00, 70.00 stays open'), ('M164', '2858200003'): ('same', 'LG 20.00, same sign'),
                                        ('M164', '2858200004'): ('other', 'No amount fits'), ('M164', '2858200005'): ('none', '')})

    def test_open_in_two_subnominals(self):
        self.item('2858200001', '33.00'); self.item('2858200001', '-33.00', sub='M692'); self.slp('LG', ('2858200001', '-33.00'))
        self.assertEqual(self.found(), {('M164', '2858200001'): ('shared', 'LG 33.00; also open in M692'), ('M692', '2858200001'): ('shared', 'LG -33.00, same sign; also open in M164')})

    def test_which_lines_are_compared(self):
        self.item('2858200001', '10.00', branch='Exchange Impact'); self.item('900/2627R', '20.00', state='pending'); self.item('INVOICE', '1.00'); self.item(' 2858200002 ', '30.00', period='2026-08')
        self.item('2858200003', '5.00', state='offset'); uid = self.item('2858200004', '6.00'); self.item('2858200005', '7.00', sub='M692')
        self.assertEqual(set(self.found()), {('M164', '2858200002'), ('M164', '2858200004'), ('M692', '2858200005')})
        self.assertEqual(set(self.found(sub='m164', period='2026-08')), {('M164', '2858200002')})
        self.save("INSERT INTO item_account(line_uid,account,actor) VALUES(?,'LG','x')", uid)
        self.assertNotIn(('M164', '2858200004'), self.found())
        self.assertIn(('M164', '2858200004'), self.found(lines='all'))
        self.save("UPDATE item_account SET entry='E000001'")
        self.assertNotIn(('M164', '2858200004'), self.found(lines='all'))
        self.save("UPDATE scope SET active=0 WHERE sub='M692'")
        self.assertEqual({s for s, _ in self.found()}, {'M164'})

    def test_what_was_given_before(self):
        """Lines that have the account of a register use its amount, also when they are cleared."""
        uid = self.item('2858200001', '40.00', state='offset'); self.item('2858200001', '60.00'); self.item('2858200002', '10.00')
        other = self.item('2858200002', '10.00', sub='M692', state='offset')
        self.slp('LG', ('2858200001', '-100.00'), ('2858200002', '-10.00'))
        self.assertEqual(self.found()['M164', '2858200001'], ('more', 'LG 60.00 of 100.00'))
        self.save("INSERT INTO item_account(line_uid,account,entry,actor) VALUES(?,'LG','E000001','x'),(?,'LG','E000001','x')", uid, other)
        self.assertEqual(self.found(), {('M164', '2858200001'): ('clears', 'LG 60.00'), ('M164', '2858200002'): ('taken', 'Nothing is left')})

    def test_registers_chosen_and_wrong_wishes(self):
        self.item('2858200001', '100.00'); self.slp('LG', ('2858200001', '-100.00'))
        self.assertEqual(self.found(registers='raf,emd')['M164', '2858200001'], ('none', ''))
        self.assertEqual(rm.rows(self.state, {})['headers'], ['Subnominal', 'Document', 'Lines', 'Open AED', 'What clears it'])  # a column for each register that has something
        self.compute()
        self.assertEqual(rm.rows(self.state, {})['headers'], ['Subnominal', 'Document', 'Lines', 'Open AED', 'LG AED', 'What clears it'])
        for wrong, q in (('at least one register', dict(registers='x')), ('which lines', dict(lines='x')), ('at most AED 1', dict(tolerance='5'))):
            with self.assertRaisesRegex(ValueError, wrong):
                self.compute(**q)
        self.compute()
        with self.assertRaisesRegex(ValueError, '10 or 13 digits'):
            rm.rows(self.state, dict(doc='28582'))
        self.assertEqual(rm.rows(self.state, dict(doc='176-2858200001'))['total'], 1)
        self.place.cleanup()
        with self.assertRaisesRegex(ValueError, 'Compute the registers again'):
            rm.rows(self.state, {})


class Share(unittest.TestCase):
    """How the lines of a document are shared out."""
    def test_examples(self):
        self.assertEqual(rm.share({'a': 100}, [('LG', 100)]), {'a': [('LG', 100)]})
        self.assertEqual(rm.share({'a': 60, 'b': -20}, [('LG', 40)]), {'a': [('LG', 60)], 'b': [('LG', -20)]})
        self.assertEqual(rm.share({'a': 110}, [('LG', 20), ('RAF', 90)]), {'a': [('LG', 20), ('RAF', 90)]})
        self.assertEqual(rm.share({'a': 20, 'b': 90}, [('LG', 90), ('RAF', 20)]), {'b': [('LG', 90)], 'a': [('RAF', 20)]})
        self.assertEqual(rm.share({'a': 100, 'b': 5}, [('LG', 30), (None, 75)]), {'a': [('LG', 30), (None, 70)], 'b': [(None, 5)]})
        self.assertEqual(rm.share({'a': 100, 'b': -40}, [('LG', 20), ('RAF', 40)]), {'b': [('RAF', -40)], 'a': [('LG', 20), ('RAF', 80)]})
        self.assertIsNone(rm.share({'a': 10, 'b': 10, 'c': 10, 'd': -5}, [('LG', 12), ('RAF', 13)]))

    def test_at_random(self):
        rnd, by_hand = random.Random(5), 0
        for _ in range(4000):
            lines = {f'L{i}': rnd.choice((10, 20, 30, 45, 60, -10, -25, 0)) for i in range(rnd.randrange(1, 5))}
            total, takes = sum(lines.values()), []
            if not total:
                continue
            for name in rnd.sample(('LG', 'RAF', 'EXCHANGE', None), rnd.randrange(1, 4)):
                takes.append((name, rnd.choice((5, 10, 20, 35)) * (1 if total > 0 else -1)))
            takes[-1] = (takes[-1][0], total - sum(n for _, n in takes[:-1]))
            takes = [t for t in takes if t[1]]
            got = rm.share(lines, takes)
            if got is None:
                by_hand += 1
                self.assertTrue(len(takes) > 1 and len({n > 0 for n in lines.values() if n} | {n > 0 for _, n in takes}) > 1, (lines, takes))
                continue
            self.assertEqual({k: sum(n for _, n in v) for k, v in got.items()}, lines, (lines, takes))
            by = defaultdict(int)
            for v in got.values():
                for name, n in v:
                    by[name] += n
            self.assertEqual({k: n for k, n in by.items() if n}, dict(takes), (lines, takes, got))
        self.assertLess(by_hand, 900)


OWNER, OPERATOR, VIEWER = 'corp\\owner', 'corp\\operator', 'corp\\viewer'
READY = 'Reviewed entry to be generated'


class Screen(Registers, App):
    """The steps of the screen as the app runs them: compare, list, check, save, and the files."""
    user = OWNER

    def setUp(self):
        with patch('workspace.account', return_value=OWNER):
            super().setUp()
        self.owner = self.bridge
        self.scope('M692', 'M164')
        self.item('2858200001', '110.00'); self.item('2858200002', '100.00'); self.item('2858200003', '50.00'); self.item('2858200004', '367.25', ccy='USD', fc='100.00'); self.item('2858200005', '45.00')
        self.item('2858200006', '-12.00', sub='M692'); self.item('2858200006', '4.00', sub='M692')
        self.slp('LG', ('2858200001', '-20.00'), ('2858200002', '-100.00'), ('2858200003', '-30.00'), ('2858200004', '-366.90', '-100.00', 'USD'))
        self.slp('RAF', ('2858200001', '-90.00'), ('2858200006', '8.00'))
        self.paid(('2858200005', '45'))

    def person(self, who, level, subs=None):
        workspace.save_group(self.home, OWNER, dict(name=level, level=level, **(dict(subs=subs) if subs else {})))
        self.bridge = self.owner
        self.op('settings-staff-add', text=f'{who}, Somebody Else, {level}')
        with patch('workspace.account', return_value=who):
            import desktop
            self.bridge = desktop.Bridge(self.home)
        self.addCleanup(self.bridge._close)

    def given(self):
        """{(subnominal, document): [(account, AED)]} of the open lines, with their remark."""
        out = defaultdict(list)
        for sub, doc, account, aed, remark in self.sql("SELECT i.sub,i.doc,coalesce(a.account,''),i.aed,i.remarks FROM main.item i LEFT JOIN main.item_account a ON a.line_uid=i.line_uid WHERE i.state='open'"):
            self.assertEqual(bool(account), remark == READY, (doc, account, remark))
            out[sub, doc].append((account, aed))
        return {k: sorted(v) for k, v in out.items()}

    def test_from_the_comparison_to_the_accounts(self):
        before, r = self.sql("SELECT sum(CAST(aed AS REAL)) FROM main.item"), self.op('match-run')
        self.assertEqual([(x['kind'], x['used'], x['documents']) for x in r['results']], [('clears', 'LG', 1), ('clears', 'LG + RAF', 1), ('clears', 'RAF', 1), ('rate', 'LG', 1), ('value', 'Paid Seat', 1), ('part', 'LG', 1)])
        self.assertEqual((r['documents'], r['lines'], r['aed'], r['held'][0], set(r) & {'place', 'stamp', 'names'}), (6, 7, '664.25', ['LG', 4, 4], set()))
        self.assertEqual(self.op('match-list', kind='clears', used='LG + RAF')['rows'], [[2, 'M164', '2858200001', 1, '110.00', '-20.00', '-90.00', 'LG 20.00, RAF 90.00']])
        self.refused('Choose the account that takes the amounts of Paid Seat', 'match-check')
        x = self.op('match-check', accounts='{"paid":"REVENUE"}', note='1')
        self.assertEqual((x['lines'], x['whole'], x['split'], x['changed'], x['by_hand'], x['problems'], x['subs'], x['rest'], x['ready']), (7, 4, 3, 0, 0, 0, ['M164', 'M692'], [1, '20.00'], READY))
        self.assertEqual(x['totals'], [['Exchange', 1, '0.35'], ['LG', 4, '516.90'], ['RAF', 3, '82.00'], ['Revenue', 1, '45.00']])
        self.assertNotIn('proofs', x)
        self.assertEqual(self.given()['M164', '2858200001'], [('', '110.00')])  # nothing was changed
        done = self.op('match-give')
        self.assertEqual((done['lines'], done['whole'], done['split'], done['stopped']), (7, 4, 3, ''))
        self.assertEqual(self.given(), {('M164', '2858200001'): [('LG', '20.00'), ('RAF', '90.00')], ('M164', '2858200002'): [('LG', '100.00')], ('M164', '2858200003'): [('', '20.00'), ('LG', '30.00')],
                                        ('M164', '2858200004'): [('EXCHANGE', '0.35'), ('LG', '366.90')], ('M164', '2858200005'): [('REVENUE', '45.00')], ('M692', '2858200006'): [('RAF', '-12.00'), ('RAF', '4.00')]})
        self.assertEqual(self.sql("SELECT sum(CAST(aed AS REAL)) FROM main.item WHERE state='open'"), before)
        self.assertEqual(self.sql("SELECT DISTINCT comment FROM main.item WHERE doc='2858200001' AND state='open'"), [('LG -20.00 (2026-09), RAF -90.00 (2026-09)',)])
        self.assertEqual([(x['kind'], x['aed']) for x in self.op('match-run')['results']], [('taken', '20.00')])  # what is left of the third document, and LG has no more
        for key in ('LG', 'RAF', 'EXCHANGE', 'REVENUE'):
            self.op('account-save', key=key, nominal='2115', sub='<SUB>')
        seen = self.op('entry-preview', sub='M164')  # the entry takes what the registers hold
        self.assertEqual((seen['lines'], seen['net'], seen['problems']), (7, '652.25', []))
        self.assertEqual({k: v for k, _, v in seen['by']}, {'LG': '516.90', 'RAF': '90.00', 'Exchange': '0.35', 'Revenue': '45.00'})

    def test_only_some_documents_and_another_account(self):
        self.op('match-run')
        ids = {r[2]: r[0] for r in self.op('match-list', size='100')['rows']}
        x = self.op('match-check', cids=f"{ids['2858200001']},{ids['2858200005']}", account='REVENUE')
        self.assertEqual((x['lines'], x['whole'], x['totals']), (2, 2, [['Revenue', 2, '155.00']]))
        self.op('match-give')
        self.assertEqual({k: v for k, v in self.given().items() if v[0][0]}, {('M164', '2858200001'): [('REVENUE', '110.00')], ('M164', '2858200005'): [('REVENUE', '45.00')]})
        self.refused('listed account', 'match-check', account='X')
        self.refused('listed account', 'match-check', accounts='{"lg":"OWN"}')
        self.assertEqual(self.op('match-check', kind='rate', rate='same')['totals'], [['LG', 1, '367.25']])
        self.assertEqual(self.op('match-check', doc='176-2858200003')['rest'], [1, '20.00'])
        self.assertEqual(self.op('match-check', kind='none')['lines'], 0)

    def test_what_changed_in_between(self):
        self.refused('Compute the registers first', 'match-list')
        self.refused('Compute the registers first', 'match-check')
        self.op('match-run')
        self.refused('Check the documents first', 'match-give')
        uid = self.sql("SELECT line_uid FROM main.item WHERE doc='2858200002'")[0][0]
        self.op('tag-give', uids=uid, account='REVENUE')
        x = self.op('match-check', kind='clears')
        self.assertEqual((x['changed'], x['lines']), (1, 3))
        uid = self.sql("SELECT line_uid FROM main.item WHERE doc='2858200001'")[0][0]
        self.op('tag-give', uids=uid, account='REVENUE')  # after the check
        self.refused('changed|again', 'match-give')
        self.refused('Check the documents first', 'match-give')  # a check is good for one save
        self.assertEqual(self.given()['M692', '2858200006'], [('', '-12.00'), ('', '4.00')])
        self.op('match-check', kind='clears')
        self.slp('RAF', ('2858200006', '8.00'))
        self.refused('A register was changed after the comparison', 'match-give')
        self.refused('A register was changed after the comparison', 'match-check', kind='clears')
        self.assertEqual({(x['kind'], x['used']) for x in self.op('match-run')['results']}, {('more', 'RAF'), ('rate', 'LG'), ('value', 'Paid Seat'), ('part', 'LG')})

    def test_a_long_list_is_several_saves(self):
        for i in range(9):
            self.item(f'28582001{i:02d}', '5.00')
        self.slp('LG', *((f'28582001{i:02d}', '-5.00') for i in range(9)))
        with patch.object(rm, 'PORTION', 3):
            self.op('match-run', registers='lg')
            self.assertEqual(self.op('match-check', kind='clears')['lines'], 10)
            saves, plain = [], rm.tagging.apply

            def third_fails(home, data, *more):
                saves.append(len(data['rows']))
                if len(saves) == 3:
                    raise ValueError('The network folder cannot be reached.')
                return plain(home, data, *more)
            with patch.object(rm.tagging, 'apply', third_fails):
                done = self.op('match-give')
            self.assertEqual((saves, done['lines'], done['stopped']), ([2, 3, 3], 5, 'The network folder cannot be reached.'))
            self.assertEqual(sum(v[0][0] == 'LG' for v in self.given().values()), 5)
            self.op('match-run', registers='lg')  # what is left goes on from here
            self.op('match-check', kind='clears')
            self.assertEqual(self.op('match-give')['lines'], 5)

    def test_who_may_do_what(self):
        self.person(OPERATOR, 'operator', 'M692')
        self.assertEqual(self.op('match-run')['documents'], 6)  # looking is not limited to the own subnominals
        self.refused('administrator', 'match-accounts', accounts='{"paid":"REVENUE"}')
        x = self.op('match-check', kind='clears')
        self.assertEqual((x['outside'], x['lines'], x['subs']), (2, 2, ['M692']))
        self.op('match-give')
        self.assertEqual({k for k, v in self.given().items() if v[0][0]}, {('M692', '2858200006')})
        self.person(VIEWER, 'viewer')
        self.op('match-run')
        self.assertEqual(self.op('match-list', kind='part')['total'], 1)
        self.refused('read-only', 'match-check', kind='clears')
        self.refused('read-only', 'match-give')

    def test_registers_switched_off(self):
        def switch(**parts):
            self.op('feature-save', scope='everyone', name='', changes=json.dumps({k.replace('__', '.'): v for k, v in parts.items()}))
        self.links(('2858200002', '2858200009')); self.item('2858200009', '100.00', sub='M692')
        self.assertEqual({r[1:3] == ['M692', '2858200009'] and r[-1] for r in self.op('match-run') and self.op('match-list', doc='2858200009')['rows']}, {'LG 100.00 under 2858200002; also open in M164'})
        switch(lg__view=False, reissue__view=False)
        r = self.op('match-run')
        self.assertEqual((r['registers'], [h[0] for h in r['held']]), (['raf', 'short', 'emd', 'paid'], ['RAF', 'Short / Over', 'EMD', 'Paid Seat']))
        self.assertEqual({r[2]: r[-1] for r in self.op('match-list', size='100')['rows']}, {'2858200001': 'RAF 90.00, 20.00 stays open', '2858200002': '', '2858200009': '', '2858200003': '', '2858200004': '', '2858200005': 'Paid Seat 45.00', '2858200006': 'RAF -8.00'})
        self.refused('switched off for you', 'match-run', registers='lg')
        self.assertEqual(self.op('match-page', docs='["2858200001","2858200002"]')['found'], {'2858200001': [['RAF', '-90.00', 1, '2026-09', True]]})
        path = self.home / 'pool.xlsx'
        self.picks(path)
        self.op('export-pool', registers='yes')
        self.assertEqual([x for x in self.sheet(path, 'Exception Pool')[0] if x.endswith((' FC', ' AED'))], ['Accounted AED', 'RAF AED', 'Short / Over AED', 'EMD AED', 'Paid Seat FC'])
        switch(pool__registers=False)
        self.refused('switched off', 'match-run')
        self.refused('switched off', 'match-page', docs='["2858200001"]')
        self.op('export-pool', registers='yes')
        self.assertNotIn('RAF AED', self.sheet(path, 'Exception Pool')[0])
        self.assertEqual(self.op('settings-status')['pages'], ['pool-registers', 'lg', 'tickets'])

    def test_the_account_of_each_register(self):
        self.assertEqual({x['key']: x['account'] for x in self.op('match-options')['registers']}, dict(lg='LG', raf='RAF', short='', emd='', paid=''))
        r = self.op('match-accounts', accounts='{"paid":"REVENUE","lg":"RAF","raf":""}')
        self.assertEqual({x['key']: x['account'] for x in r['registers']}, dict(lg='RAF', raf='', short='', emd='', paid='REVENUE'))
        self.assertEqual(self.sql("SELECT detail,actor FROM main.account_audit WHERE what='Register' ORDER BY detail"), [('LG: LG to RAF', OWNER), ('Paid Seat: none to Revenue', OWNER), ('RAF: RAF to none', OWNER)])
        self.op('match-run')
        self.assertEqual(self.op('match-check', kind='value')['totals'], [['Revenue', 1, '45.00']])
        self.assertEqual(self.op('match-check', kind='clears', used='LG')['totals'], [['RAF', 1, '100.00']])
        for wrong in ('{"lg":"X"}', '{"lg":"OWN"}', '{"x":"LG"}', '{}'):
            self.refused('listed', 'match-accounts', accounts=wrong)
        self.op('account-save', key='REVENUE', active='0')
        self.assertEqual(self.op('match-options')['registers'][-1]['account'], '')  # an account no longer in use

    def test_a_register_that_shows_its_amounts_the_other_way_round(self):
        for i in range(6):
            self.item(f'28582001{i:02d}', '-7.00'); self.item(f'28582002{i:02d}', '9.00', sub='M692')
        self.short(*((f'28582001{i:02d}', '-7.00') for i in range(6)), ('2858200005', '45.00'), ('2858200200', '-9.00'))
        r = self.op('match-run')
        self.assertEqual((r['hints'], r['turned']), ([['Short / Over', 6, 1]], []))  # one more is the amount of a Paid Seat
        self.assertEqual({x['key']: x['turned'] for x in self.op('match-accounts', turned='{"short":true}')['registers']}, dict(lg=False, raf=False, short=True, emd=False, paid=False))
        self.refused('A register was changed', 'match-check')
        r = self.op('match-run')
        self.assertEqual((r['hints'], r['turned'], [(x['kind'], x['used'], x['documents']) for x in r['results'] if 'Short' in x['used']]), ([], ['Short / Over'], [('clears', 'Short / Over', 7), ('same', 'Short / Over', 1)]))
        self.assertEqual(self.op('match-check', kind='clears', used='Short / Over', accounts='{"short":"REVENUE"}')['totals'], [['Revenue', 7, '3.00']])
        self.assertEqual(self.op('match-page', docs='["2858200100"]')['found'], {'2858200100': [['Short / Over', '7.00', 1, '2026-09-30', True]]})
        self.assertEqual(self.sql("SELECT detail FROM main.account_audit WHERE what='Register'"), [('Short / Over: its files show the amounts the other way round',)])
        self.op('match-accounts', accounts='{"lg":"RAF"}')  # leaves the sign as it is
        self.assertEqual([x['turned'] for x in self.op('match-options')['registers']], [False, False, True, False, False])
        self.refused('listed register', 'match-accounts', turned='{"paid":true}')

    def sheet(self, path, name):
        with closing(load_workbook(path, read_only=True)) as book:  # Windows does not let the app replace a file that is open
            return [list(r) for r in book[name].iter_rows(values_only=True)]

    def test_the_files(self):
        path = self.home / 'out.xlsx'
        self.picks(path)
        self.op('match-run')
        self.assertEqual(self.op('match-export', kind='clears'), 'out.xlsx')
        self.assertEqual(self.sheet(path, 'Documents'), [['Subnominal', 'Document', 'Lines', 'Open AED', 'LG AED', 'RAF AED', 'Short / Over AED', 'EMD AED', 'Paid Seat FC', 'Result', 'What clears it'],
            ['M164', '2858200001', 1, 110, -20, -90, None, None, None, 'Clears', 'LG 20.00, RAF 90.00'], ['M164', '2858200002', 1, 100, -100, None, None, None, None, 'Clears', 'LG 100.00'], ['M692', '2858200006', 2, -8, None, 8, None, None, None, 'Clears', 'RAF -8.00']])
        lines = self.sheet(path, 'Lines')
        self.assertEqual(([r[2] for r in lines[1:]], lines[1][9:12], lines[1][15:17]), (['2858200001', '2858200002', '2858200006', '2858200006'], [110, -20, -90], ['Clears', 'LG 20.00, RAF 90.00']))
        self.assertEqual([r[:5] for r in self.sheet(path, 'Results')[1:3]], [['Clears', 'LG', 1, 1, 100], ['Clears', 'LG + RAF', 1, 1, 110]])
        # The accounts as an Excel list, which the screen Accounts for entries reads.
        self.refused('Choose the account that takes the amounts of Paid Seat', 'match-accounts-export')
        self.assertEqual(self.op('match-accounts-export', accounts='{"paid":"REVENUE"}', note='1'), dict(file='out.xlsx', lines=7))
        rows = self.sheet(path, rm.tagging.SHEET)
        at = {h: i for i, h in enumerate(rows[0])}
        got = {(r[at['Document']], r[at['Accounted AED']]): [r[at[h]] for h in ('Entry', 'RAF', 'LG', 'Revenue', 'Exchange') if h in at] for r in rows[1:] if r[0]}
        self.assertEqual(got[('2858200001', 110)], [None, 90, 20, None])
        self.assertEqual((got[('2858200002', 100)], got[('2858200003', 50)][2], got[('2858200005', 45)][0]), (['LG', None, None, None], 30, 'Revenue'))
        self.assertEqual(rows[1][at['Comment']], 'LG -20.00 (2026-09), RAF -90.00 (2026-09)')
        self.op('tag-file')
        x = self.op('tag-check')
        self.assertEqual((x['lines'], x['totals'], x['rest'], x['problems']), (7, [['Exchange', 1, '0.35'], ['LG', 4, '516.90'], ['RAF', 3, '82.00'], ['Revenue', 1, '45.00']], [1, '20.00'], 0))
        self.op('tag-apply', proof=x['proof'])
        self.assertEqual(self.given()['M164', '2858200003'], [('', '20.00'), ('LG', '30.00')])

    def test_beside_the_lines_of_the_pool(self):
        self.item('2858200001', '-20.00', sub='M692'); self.item('INV 1', '3.00'); self.item('176-2858200002', '3.00')
        r = self.op('match-page', docs=json.dumps(['2858200001', '176-2858200002', 'INV 1', '2858299999']))
        self.assertEqual(r, dict(found={'2858200001': [['LG', '-20.00', 1, '2026-09', True], ['RAF', '-90.00', 1, '2026-09', True]], '176-2858200002': [['LG', '-100.00', 1, '2026-09', True]]},
                                 open={'2858200001': {'M164': '110.00', 'M692': '-20.00'}, '176-2858200002': {'M164': '3.00'}}))
        path = self.home / 'pool.xlsx'
        self.picks(path)
        self.op('export-pool', registers='yes', sub='M164')
        rows = self.sheet(path, 'Exception Pool')
        got = {r[rows[0].index('Document number') if 'Document number' in rows[0] else rows[0].index('Document')]: r[-5:] for r in rows[1:]}
        self.assertEqual(rows[0][-5:], ['LG AED', 'RAF AED', 'Short / Over AED', 'EMD AED', 'Paid Seat FC'])
        self.assertEqual((got['2858200001'], got['176-2858200002'], got['2858200005'], got['INV 1']), ([-20, -90, None, None, None], [-100, None, None, None, None], [None, None, None, None, 45], [None] * 5))
        self.op('export-pool')
        self.assertNotIn('LG AED', self.sheet(path, 'Exception Pool')[0])

    def test_whether_there_is_anything_to_show(self):
        """The pool list starts with the column once a register is loaded, until this PC chooses for itself."""
        self.assertTrue(self.op('settings-status')['registers'])
        with tempfile.TemporaryDirectory() as tmp:
            with closing(e.db(Path(tmp))):
                pass
            before = {f: f.stat().st_mtime_ns for f in Path(tmp).rglob('*') if f.is_file()}
            self.assertFalse(rm.anything(Path(tmp)))
            self.assertEqual({f: f.stat().st_mtime_ns for f in Path(tmp).rglob('*') if f.is_file() and not f.name.endswith(('-wal', '-shm'))}, {f: n for f, n in before.items() if not f.name.endswith(('-wal', '-shm'))})
        self.op('save-appearance', registers='0')
        self.assertFalse(self.op('settings-status')['registers'])
        self.refused('listed option', 'save-appearance', registers='x')

    def test_months_in_the_archive_are_not_read(self):
        self.slp('LG', ('2858200002', '-1.00'), ('2858200005', '-45.00'), month='2025-06')
        self.assertEqual((self.op('match-run')['note'], self.op('match-list', doc='2858200002')['rows'][0][-1]), ('', 'LG 100.00 of 101.00'))
        self.op('archive-put', picks='{"LG":["2025-06"]}', reason='Closed')
        self.refused('A register was changed', 'match-check', kind='clears')
        r = self.op('match-run')
        self.assertRegex(r['note'], 'LG.*2025-06')
        self.assertEqual(self.op('match-list', doc='2858200002')['rows'][0][-1], 'LG 100.00')
        self.op('archive-back', picks='{"LG":["2025-06"]}', reason='Asked for')
        self.assertEqual((self.op('match-run')['note'], self.op('match-list', doc='2858200002')['rows'][0][-1]), ('', 'LG 100.00 of 101.00'))


# ---- against a slow version -------------------------------------------------------------------------------

def slowly(home, held, chains, every, tolerance, chosen):
    """What compute() should say, worked out line by line. held: {register: [(ticket, AED or None, FC, currency)]}, an EMD line with two tickets."""
    cents = lambda v: None if v in (None, '') else int((D(str(v)) * 100).to_integral_value())
    with closing(offsets.connect(home)) as c:
        tickets.load(home, c, [], True)
        items = [dict(r) for r in c.execute("SELECT i.*,a.account,coalesce(a.entry,'') AS entry FROM item i LEFT JOIN item_account a ON a.line_uid=i.line_uid JOIN scope s ON s.sub=i.sub WHERE s.active=1")]
        links = tickets.known(home, c, [i['doc'] for i in items])
        parent = {r: o for r, o, *_ in closed_links(home)}
    root = lambda t: root(parent[t]) if t in parent else t
    parts = lambda t: (t[-10:], t[:-10])
    fits = lambda own, line: own[0] == line[0] and (not own[1] or not line[1] or own[1] == line[1])
    mine = [i for i in items if tickets.ticket(i['doc']) and i['state'] in ('open', 'pending') and i['branch'] != 'Exchange Impact' and not i['entry'] and (every or not i['account'])]
    codes = defaultdict(set)
    for i in mine:
        n, code = parts(tickets.ticket(i['doc']))
        codes[n] |= {code} - {''}
    cases = defaultdict(list)
    for i in mine:
        t = tickets.ticket(i['doc'])
        n, code = parts(t)
        top = tickets.resolve(links, t, either=True) if chains else ''
        cases[i['sub'], top and 'family ' + top or (t if code and len(codes[n]) > 1 else n)].append(i)
    out = {}
    for (sub, key), lines in cases.items():
        asked = {parts(tickets.ticket(i['doc'])) for i in lines}
        if key.startswith('family '):
            asked |= {parts(t) for t in {*parent, *parent.values()} if root(t) == key[7:]}
        by_n = defaultdict(set)
        for n, code in asked:
            by_n[n].add(code)
        asked = {(n, next(iter(found - {''}))) if len(found - {''}) == 1 else (n, '') for n, found in by_n.items()}
        total = sum(cents(i['aed']) for i in lines)
        has_fc = all(cents(i['fc']) is not None for i in lines) and len({i['ccy'] for i in lines}) == 1 and lines[0]['ccy']
        ccy, fc = (lines[0]['ccy'], sum(cents(i['fc']) for i in lines)) if has_fc else (None, None)
        sums = {}
        for name, theirs in held.items():
            got = []
            for *named, aed, amount, cur in theirs:
                named = [parts(t) for t in named if t]
                hit = False
                for own in asked:
                    others = {p[1] for *ts, _, _, _ in theirs for p in map(parts, filter(None, ts)) if p[0] == own[0]} - {''}
                    if not own[1] and len(others) > 1:
                        continue
                    hit |= any(fits(own, t) for t in named)
                if hit:
                    got.append((cents(aed), cents(amount), cur))
            before = sum(cents(i['aed']) for i in items if i['account'] == chosen[name] and i['state'] in ('open', 'pending', 'offset') and i not in mine and tickets.ticket(i['doc']) and any(fits(own, parts(tickets.ticket(i['doc']))) for own in asked)) if chosen[name] else 0
            sums[name] = (got, before)
        out[sub, frozenset(i['line_uid'] for i in lines)] = _judge(total, ccy, fc, sums, tolerance)
    keys = defaultdict(int)
    for (sub, key), lines in cases.items():
        keys[key] += bool(sum(cents(i['aed']) for i in lines))
    for (sub, key), lines in cases.items():
        at = sub, frozenset(i['line_uid'] for i in lines)
        if keys[key] > 1 and out[at][0] in ('clears', 'rate', 'value', 'more', 'part', 'same'):
            out[at] = ('shared', out[at][1])
    return out


def closed_links(home):
    from testkit import held_lines
    return held_lines(home, 'ticket_link', 'reissued,original')


def _judge(total, ccy, fc, sums, tol):
    if not total:
        return 'zero', {}
    way = 1 if total > 0 else -1
    left = {k: -(sum(a or 0 for a, _, _ in sums[k][0]) + sums[k][1]) for k in SIGNED if sums.get(k, ([],))[0]}
    left = {k: n for k, n in left.items() if n}
    sets = [s for size in (1, 2, 3) for s in combinations(SIGNED, size) if all(k in left for k in s)]
    alike = lambda s: all(left[k] * way > 0 for k in s)
    for within in (0, tol):
        for s in sets:
            gap = total - sum(left[k] for k in s)
            if (len(s) == 1 or alike(s)) and abs(gap) <= within:
                return 'clears', {k: left[k] + (gap if k == s[0] else 0) for k in s}
    for s in sets:
        rows = {k: sums[k][0] for k in s}
        if ccy not in (None, 'AED') and fc and 'short' not in s and alike(s) and all(not sums[k][1] and {c for _, _, c in rows[k]} == {ccy} for k in s) and fc + sum(f for k in s for _, f, _ in rows[k]) == 0:
            return 'rate', {**{k: left[k] for k in s}, 'rate': total - sum(left[k] for k in s)}
    size = abs(total)

    def value(n, any_line):
        lines, before = sums.get('emd', ([], 0))
        aed = [a for a, _, _ in lines if a is not None]
        one = any_line and any(a is not None and abs(abs(a) - n) <= tol or c == ccy and f and fc is not None and abs(f) == abs(fc) for a, f, c in lines)
        if lines and (abs(abs(sum(aed)) if aed else 0) - abs(before) + tol >= n and (one or aed and abs(abs(sum(aed)) - n) <= tol) or not before and one):
            return 'emd'
        lines, before = sums.get('paid', ([], 0))
        if lines and not before and (any_line and any(f and fc is not None and abs(f) == abs(fc) for _, f, _ in lines) or ccy == 'AED' and abs(abs(sum(f for _, f, _ in lines)) - n) <= tol):
            return 'paid'
    if value(size, True):
        return 'value', {value(size, True): total}
    can = {k: abs(n) for k, n in left.items() if n * way > 0}
    for s in (s for size_ in (1, 2, 3) for s in combinations(SIGNED, size_) if all(k in can for k in s)):
        if sum(can[k] for k in s) >= size:
            out, rest = {}, size
            for k in s:
                out[k] = way * min(can[k], rest)
                rest -= abs(out[k])
            return 'more', {k: n for k, n in out.items() if n}
    part = sum(can.values())
    takes = {k: way * n for k, n in can.items()}
    if part and value(size - part, False):
        return 'value', {**takes, value(size - part, False): total - way * part}
    for k in SIGNED:
        if k in left and abs(total + left[k]) <= tol:
            return 'same', {k: total}
    if part:
        return 'part', {**takes, 'rest': total - way * part}
    if any(got and before and (k in ('emd', 'paid') or k not in left) for k, (got, before) in sums.items()):
        return 'taken', {}
    return ('other' if any(got for got, _ in sums.values()) else 'none'), {}


class AtRandom(Registers, Home):
    SEEDS = range(12)

    def one(self, seed):
        rnd = random.Random(seed)
        code = lambda t: rnd.choice(('', '', '', '176', '176', '016')) + t
        numbers = [f'{2858200000 + rnd.randrange(9):010d}' for _ in range(5)] + [f'{2858200020 + i:010d}' for i in range(rnd.randrange(4, 9))]
        money = lambda: rnd.choice((10, 20, 30, 40, 50, 60, 100, '10.40', '30.30')) if rnd.random() < .85 else f'{rnd.randrange(1, 9999) / 100:.2f}'
        signed = lambda: f"{'-' if rnd.random() < .6 else ''}{money()}"
        self.start()
        self.scope('M692', 'M164')
        pairs, used = [], set()
        for _ in range(rnd.randrange(0, 6)):
            a, b = rnd.choice(numbers), rnd.choice(numbers)
            if a < b and b not in used:  # always a higher number, so there is no circle
                used.add(b)
                pairs.append((a, b))
        if pairs:
            self.links(*pairs)
        held = {k: [] for k in rm.REGISTERS}
        for role in ('LG', 'RAF'):
            for month in ('2026-08', '2026-09')[:rnd.randrange(0, 3)]:
                lines = [((rnd.choice(('176', '176', '016')) + rnd.choice(numbers)), signed(), signed(), rnd.choice(('USD', 'USD', 'AED', 'EUR'))) for _ in range(rnd.randrange(1, 9))]
                lines = list(dict.fromkeys(lines))  # a register keeps a line that a file repeats once
                self.slp(role, *lines, month=month)
                held[role.lower()] += lines
        if rnd.random() < .7:
            lines = [(code(rnd.choice(numbers)), signed()) for _ in range(rnd.randrange(1, 6))]
            self.short(*lines)
            held['short'] = [(t, aed, None, None) for t, aed in lines]
        if rnd.random() < .7:
            lines = [(code(rnd.choice((rnd.choice(numbers), f'{2858209000 + i:010d}'))), code(rnd.choice(numbers)), rnd.choice(('USD', 'AED')), money(), rnd.choice(('', money(), money()))) for i in range(rnd.randrange(1, 7))]
            lines = list(dict.fromkeys(lines))
            self.emd(*lines)
            held['emd'] = [(a, b, aed, fc, ccy) for a, b, ccy, fc, aed in lines]
        if rnd.random() < .7:
            lines = [(code(rnd.choice(numbers)), money()) for _ in range(rnd.randrange(1, 6))]
            self.paid(*lines)
            held['paid'] = [(t, None, fc, None) for t, fc in lines]
        every = [a for _, *line in ((0, *x) for x in held.values()) for a in line]
        for _ in range(rnd.randrange(8, 30)):
            near = rnd.choice(every) if every and rnd.random() < .6 else None  # often the amount of a line of a register
            if near and near[-1] and len(near) == 4 and rnd.random() < .4:  # its value in the same currency, at another rate
                self.item(near[0], f"{D(rnd.choice(('0.35', '-0.08', '-0.60'))) - D(near[1]):.2f}", sub=rnd.choice(('M692', 'M692', 'M164')), ccy=near[-1], fc=f'{-D(near[2]):.2f}')
                continue
            amount = str(near[-3] or money()) if near else str(money())
            ccy = rnd.choice(('AED', 'USD', 'USD', ''))
            fc = '' if ccy == '' else amount if ccy == 'AED' else str(near[-2] or money()) if near else str(money())
            flip = lambda v: '' if v == '' else f'{-D(v):.2f}' if rnd.random() < .7 else f'{D(v):.2f}'
            uid = self.item(rnd.choice((code(rnd.choice(numbers)), near[0] if near and near[0] else rnd.choice(numbers), 'INV 1')), flip(amount), sub=rnd.choice(('M692', 'M692', 'M164')), ccy=ccy, fc=flip(fc),
                            state=rnd.choice(('open', 'open', 'open', 'pending', 'offset')), branch=rnd.choice(('SLP', 'CCD', 'CCD', 'Exchange Impact')))
            if rnd.random() < .2:
                self.save("INSERT INTO item_account(line_uid,account,entry,actor) VALUES(?,?,?,'x')", uid, rnd.choice(('LG', 'RAF', 'REVENUE')), rnd.choice(('', 'E000001')))
        chosen = {**{k: r[2] for k, r in rm.REGISTERS.items()}, **({'paid': 'REVENUE'} if rnd.random() < .5 else {})}
        signs = {k: rnd.random() < .2 for k in SIGNED}  # files that show their amounts the other way round
        rm.save_accounts(self.home, {'paid': chosen['paid']}, USER, signs)
        turn = lambda v: None if v is None else -D(str(v))
        held.update({k: [(t, turn(aed), turn(fc), ccy) for t, aed, fc, ccy in held[k]] for k in SIGNED if signs[k]})
        q = dict(chains=rnd.choice('0111'), lines=rnd.choice(('none', 'all')), tolerance=rnd.choice(('', '0.50')))
        want = slowly(self.home, held, q['chains'] == '1', q['lines'] == 'all', 50 if q['tolerance'] else 0, chosen)
        s = self.compute(**q)
        got = {}
        uids = dict(self.sql('SELECT id,line_uid FROM main.item'))
        with closing(datastore.duck()) as db:
            cases, lines = rm._files(s)
            for sub, kind, v, ids, *takes in db.execute(f'SELECT sub,kind,v,(SELECT list(id) FROM {lines} l WHERE l.cid=c.cid),t_lg,t_raf,t_short,t_value,t_rate,rest FROM {cases} c').fetchall():
                names = (*SIGNED, v, 'rate', 'rest')
                got[sub, frozenset(uids[i] for i in ids)] = kind, {k: n for k, n in zip(names, takes) if n}
        self.assertEqual(got.keys(), want.keys(), f'seed {seed}')
        for k in want:
            self.assertEqual((k, *got[k]), (k, *want[k]), f'seed {seed} {q}')
        return [k for k, _ in want.values()]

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
