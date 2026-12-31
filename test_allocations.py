"""Allocation: the lines a subnominal keeps for the transfer an entry of another one brings, until its posting clears them."""
import json
import random
import unittest
from contextlib import closing
from decimal import Decimal

import accounts
import allocations
import dashboard
import entries
import offsets
import operations
import pool
import reopen
import split
import suggest
import switches
import tagging
import workspace
from testkit import App, Home

A, B = 'M692', 'M164'  # who takes the entry, and who receives the transfer


class Base(Home):
    def setUp(self):
        super().setUp()
        self.scope(A, B)
        accounts.save_account(self.home, dict(key='RAF', name='RAF', nominal='21150'), 'boss')

    def off(self, name):
        switches.save(self.home, name, '0', 'boss', switches.ENTRIES)

    def take(self, *some, month='2026-10'):
        """An entry of A that transfers these amounts of documents to B: (document, AED)."""
        for doc, aed in some:
            tagging.give(self.home, [self.item(doc, aed, A)], dict(account='TRANSFER', to=B), 'ana')
        q = dict(sub=A, month=month)
        return entries.generate(self.home, q, entries.preview(self.home, q)['proof'], 'ana')

    def list(self, show='all', **q):
        return allocations.listing(self.home, dict(q, show=show))

    def states(self, show='all'):
        return {(s['entry'], s['doc']): s['state'] for s in self.list(show)['states']}

    def kept(self):
        return {r[0]: r[1:] for r in self.sql('SELECT line_uid,entry,doc,how FROM entry_kept')}

    def state(self, uid):
        return self.sql('SELECT state FROM item WHERE line_uid=?', uid)[0][0]

    def reco(self, sub=B, tol='0'):
        return offsets.generate(self.home, sub, tol, 'exchange')

    def posted(self, ident, doc, aed, ref='551', sub=B):
        entries.set_ref(self.home, ref, 'ana', ident=ident)
        return self.item(doc, aed, sub, branch='Spreadsheet', ofdoc=ref, tag='Spreadsheet', period='2026-10')

    def open(self, sub=B):
        return sorted(r[0] for r in self.sql("SELECT aed FROM item WHERE sub=? AND state='open'", sub))


class ByItself(Base):
    def test_the_line_with_the_amount_is_kept_and_nothing_else_takes_it(self):
        mine, plus = self.item('11', '-100', B), self.item('11', '100', B)
        done = self.take(('11', '100'))
        self.assertEqual((done['kept'], done['left'], self.kept()), (1, 0, {mine: (done['id'], '11', 'auto')}))
        self.assertEqual(self.list('kept')['rows'][0][:10], [done['id'], A, B, '11', '100.00', 1, '100.00', '-100.00', 'Kept for the entry (kept by the app)', ''])
        self.assertEqual(self.list()['groups'], {'todo': [0, '0.00'], 'kept': [1, '100.00'], 'none': [0, '0.00'], 'done': [0, '0.00']})
        # Neither the reconciliation, nor the suggestions, nor the dashboard take it. Manual Reco lists it with a mark, and a selection of all leaves it out.
        self.assertEqual((self.reco()['auto'], self.state(mine)), (0, 'open'))
        found = suggest.find(self.home, B, '0'); self.addCleanup(found.close); self.assertEqual(found.stats['total'], 0)
        self.assertEqual([(x['sub'], x['one'], x['held']) for x in dashboard.ready_list(self.home)['rows'] if x['sub'] == B], [(B, 0, 1)])
        r = operations.search(self.home, dict(sub=B)); self.assertEqual(([x[0] for x in r['rows']], r['marks'], r['kinds'], r['every']), ([mine, plus], [('entry', f'Kept for {done["id"]}', done['id']), None], [['free', 'Open lines', 1], ['entry', 'In an entry', 1]], 2))
        self.assertEqual({k: r[k] for k in ('ids', 'left')} if (r := operations.search(self.home, dict(sub=B, selection='all-filtered'))) else 0, dict(ids=[plus], left=1))
        self.assertEqual([operations.search(self.home, dict(sub=B, show=k, selection='all-filtered'))['ids'] for k in ('entry', 'free', 'impact')], [[mine], [plus], []])
        self.assertEqual(operations.check(self.home, B, [mine, plus])['entries'], [done['id']])
        with self.assertRaisesRegex(ValueError, 'kept for entry E2A2A of another subnominal'):
            split.split(self.home, mine, [dict(aed='-40'), dict(aed='-60')], 'x', 'ana')
        with self.assertRaisesRegex(ValueError, 'kept for entry E2A2A of another subnominal'):
            tagging.give(self.home, [mine], dict(account='RAF'), 'ana')
        tagging.give(self.home, [mine], dict(comment='mine'), 'ana'); self.assertEqual(self.sql('SELECT comment FROM item WHERE line_uid=?', mine), [('mine',)])

    def test_near_the_amount_is_the_amount(self):
        for doc, aed, want in (('1', '-99.90', True), ('2', '-100.10', True), ('3', '-99.89', False), ('4', '-100.11', False), ('5', '100', False)):
            self.item(doc, aed, B)
        ident = self.take(*((str(n), '100') for n in range(1, 6)))['id']
        self.assertEqual({k[1]: v for k, v in self.states().items()}, {'1': 'kept', '2': 'kept', '3': 'choose', '4': 'choose', '5': 'choose'})
        self.assertEqual(len({r[0] for r in self.sql('SELECT entry FROM entry_kept')}), 1); self.assertTrue(ident)

    def test_all_lines_of_the_document_or_the_only_one_that_fits(self):
        for doc, some in (('1', ('-60', '-40')), ('2', ('-100', '-7')), ('3', ('-100', '-100')), ('4', ('-100', '-100.05')), ('5', ('-60', '-50'))):
            for aed in some:
                self.item(doc, aed, B)
        self.take(*((str(n), '100') for n in range(1, 6)))
        self.assertEqual({k[1]: v for k, v in self.states().items()}, {'1': 'kept', '2': 'kept', '3': 'choose', '4': 'kept', '5': 'choose'})
        self.assertEqual(self.sql("SELECT i.doc,i.aed FROM entry_kept k JOIN item i ON i.line_uid=k.line_uid ORDER BY i.id"), [('1', '-60.00'), ('1', '-40.00'), ('2', '-100.00'), ('4', '-100.00')])

    def test_ticket_with_and_without_the_airline_code(self):
        a, b = self.item('176-2858212345', '-10', B), self.item('2858212346', '-20', B)
        self.take(('2858212345', '10'), ('1762858212346', '20'))
        self.assertEqual({u: k[2] for u, k in self.kept().items()}, {a: 'auto', b: 'auto'})

    def test_lines_with_an_account_of_their_own_are_asked_about(self):
        mine = self.item('11', '-100', B); tagging.give(self.home, [mine], dict(account='RAF'), 'ben')
        done = self.take(('11', '100')); self.assertEqual((done['kept'], done['left'], self.states()), (0, 1, {(done['id'], '11'): 'choose'}))

    def test_one_line_is_kept_for_one_entry(self):
        mine = self.item('11', '-100', B)
        first, second = self.take(('11', '100'))['id'], self.take(('11', '100'))['id']
        self.assertEqual((self.kept()[mine][0], self.states()), (first, {(first, '11'): 'kept', (second, '11'): 'none'}))

    def test_a_month_that_brings_the_line_later(self):
        ident = self.take(('11', '100'))['id']; self.assertEqual(self.states(), {(ident, '11'): 'none'})
        late = self.item('11', '-100', B, period='2026-10')
        self.assertEqual(self.states(), {(ident, '11'): 'exact'})
        self.reco(); self.assertEqual(self.kept(), {late: (ident, '11', 'auto')})  # before anything is matched

    def test_switched_off(self):
        self.off('entry-allocate-auto'); mine = self.item('11', '-100', B); ident = self.take(('11', '100'))['id']
        self.assertEqual((self.states(), self.kept()), ({(ident, '11'): 'exact'}, {}))
        self.assertEqual(allocations.detail(self.home, dict(id=ident, sub=B, doc='11'))['take'], [mine])  # offered, not done
        allocations.allocate(self.home, dict(id=ident, sub=B, doc='11', ids=[mine]), 'ben'); plus = self.item('11', '100', B)
        self.off('entry-allocate'); self.assertEqual((self.list()['on'], self.reco()['auto'], self.state(mine), self.state(plus)), (False, 1, 'offset', 'offset'))
        with self.assertRaisesRegex(ValueError, 'switched off'):
            allocations.detail(self.home, dict(id=ident, sub=B, doc='11'))


class ByHand(Base):
    def choose(self, ident, doc, *uids, **q):
        return allocations.allocate(self.home, dict(id=ident, sub=B, doc=doc, ids=json.dumps(uids), **q), 'ben')

    def test_lines_are_ticked_and_the_difference_is_split_off(self):
        a, b, c = self.item('11', '-150', B, ccy='USD', fc='-40'), self.item('11', '-20', B), self.item('99', '-30', B)
        ident = self.take(('11', '100'))['id']
        d = allocations.detail(self.home, dict(id=ident, sub=B, doc='11', find='99'))
        self.assertEqual(([r[0] for r in d['rows']], [r[0] for r in d['more']], d['need'], d['take']), ([a, b], [c], '-100.00', []))
        for uids, how, why in ((((a,)), '', '50.00 more than the entry'), ((b, c), '', '50.00 less than the entry'), ((a, 'L0000ZZZZZ'), '', 'no longer open'), ((), '', 'Tick the lines')):
            with self.assertRaisesRegex(ValueError, why):
                self.choose(ident, '11', *uids, how=how)
        r = self.choose(ident, '11', a, how='split')
        self.assertEqual((r['how'], r['lines'], r['aed'], r['rest'][1], self.state(a)), ('split', 1, '-100.00', '-50.00', 'superseded'))
        self.assertEqual(self.sql("SELECT aed,fc,state FROM item WHERE parent IS NOT NULL ORDER BY id"), [('-100.00', '-26.67', 'open'), ('-50.00', '-13.33', 'open')])
        self.assertEqual(self.open(), ['-100.00', '-20.00', '-30.00', '-50.00'])
        self.assertEqual([k[2] for k in self.kept().values()], ['split'])
        with self.assertRaisesRegex(ValueError, 'kept for this transfer already'):
            self.choose(ident, '11', b)
        # Taken out again it is an open line, and the app does not choose by itself any more although one line has the amount now.
        self.assertEqual(allocations.release(self.home, dict(id=ident, sub=B, doc='11'), 'ben')['lines'], 1)
        self.reco(); self.assertEqual((self.kept(), self.states()), ({}, {(ident, '11'): 'choose'}))

    def test_the_line_the_difference_comes_off_can_be_named(self):
        a, b, c = self.item('11', '-90', B), self.item('11', '-60', B), self.item('11', '-5', B)
        ident = self.take(('11', '100'))['id']
        with self.assertRaisesRegex(ValueError, 'No ticked line is large enough'):
            self.choose(ident, '11', a, b, c, how='split', line=c)
        self.choose(ident, '11', a, b, how='split', line=b)
        self.assertEqual(sorted(self.sql("SELECT i.aed FROM entry_kept k JOIN item i ON i.line_uid=k.line_uid")), [('-10.00',), ('-90.00',)]); self.assertIn('-50.00', self.open())

    def test_nothing_here_is_for_it(self):
        self.item('11', '-7', B); ident = self.take(('11', '100'))['id']; q = dict(id=ident, sub=B, doc='11')
        with closing(offsets.connect(self.home)) as c, c:
            self.assertEqual(allocations.count(c), (1, [(ident, A, B)], 0))
        allocations.leave(self.home, q, 'ben')
        with closing(offsets.connect(self.home)) as c, c:
            self.assertEqual((allocations.count(c)[0], self.states()), (0, {(ident, '11'): 'left'}))
        allocations.release(self.home, q, 'ben'); self.assertEqual(self.states(), {(ident, '11'): 'choose'})  # thought better of it

    def test_a_cancelled_entry_lets_go(self):
        mine = self.item('11', '-100', B); ident = self.take(('11', '100'))['id']
        entries.cancel(self.home, ident, 'Not posted', 'ana')
        self.assertEqual((self.kept(), self.states(), self.reco()['auto']), ({}, {(ident, '11'): 'cancelled'}, 0))
        self.item('11', '100', B); self.assertEqual((self.reco()['auto'], self.state(mine)), (1, 'offset'))

    def test_a_proposal_with_a_kept_line_is_not_approved(self):
        self.off('entry-allocate-auto')
        mine, other = self.item('11', '-100', B), self.item('11', '100', B, branch='Receivables', tag='Receivables')
        ident = self.take(('11', '100'))['id']; self.assertEqual(self.reco()['proposed'], 1); key = self.sql("SELECT id FROM offset_proposal WHERE state='pending'")[0][0]
        self.choose(ident, '11', mine)
        with self.assertRaisesRegex(ValueError, 'no longer pending'):
            offsets.approve(self.home, key, 'exchange', 'x')
        self.assertEqual((self.state(mine), self.state(other)), ('open', 'open'))


class Arrival(Base):
    """The posting comes into the pool of the receiving subnominal and clears what was kept for it."""
    def test_cleared_by_the_reconciliation_before_anything_else(self):
        mine, plus = self.item('11', '-100', B), self.item('11', '3', B)
        ident = self.take(('11', '100'))['id']; came = self.posted(ident, '11', '100')
        self.assertEqual(self.states(), {(ident, '11'): 'found'})
        out = self.reco(); self.assertEqual((out['entries'], out['entry_docs'], out['entry_lines'], str(out['entry_difference'])), (1, 1, 2, '0.00'))
        self.assertEqual((self.state(mine), self.state(came), self.state(plus), self.states()), ('offset', 'offset', 'open', {(ident, '11'): 'cleared'}))
        self.assertEqual(self.sql('SELECT reason FROM offset_group'), [(f'Entry {ident} of {A} posted as OF 551',)])
        reopen.reopen(self.home, out['entry_codes'], 'ben', proof=reopen.reopen(self.home, out['entry_codes'], 'ben')['proof'], reason='Look again')
        self.assertEqual(self.states(), {(ident, '11'): 'found'}); self.reco(); self.assertEqual(self.state(mine), 'offset')

    def test_a_small_difference_becomes_an_exchange_line(self):
        self.item('11', '-99.93', B); ident = self.take(('11', '100'))['id']; self.posted(ident, '11', '100')
        done = allocations.clear(self.home, dict(sub=B), 'ben'); self.assertEqual((done['docs'], done['difference']), (1, '0.07'))
        self.assertEqual(self.sql("SELECT aed,branch FROM item WHERE sub=? AND state='open'", B), [('0.07', 'Exchange Impact')])

    def test_less_was_kept_and_the_rest_of_the_posting_stays_open(self):
        a = self.item('11', '-60', B); ident = self.take(('11', '100'))['id']
        self.assertEqual(ByHand.choose(self, ident, '11', a, how='part')['how'], 'part'); self.posted(ident, '11', '100')
        self.assertEqual(self.reco()['entry_docs'], 1)
        self.assertEqual((self.open(), self.sql("SELECT comment FROM item WHERE sub=? AND state='open'", B)), (['40.00'], [(f'Left of entry {ident} of {A}',)]))

    def test_posted_with_another_amount(self):
        mine = self.item('11', '-100', B); ident = self.take(('11', '100'))['id']; self.posted(ident, '11', '80')
        self.assertEqual((self.states(), self.reco()['entry_docs'], self.state(mine)), ({(ident, '11'): 'differs'}, 0, 'open'))
        with self.assertRaisesRegex(ValueError, 'No posting that arrived'):
            allocations.clear(self.home, dict(sub=B), 'ben')

    def test_posted_as_one_line_for_all_documents(self):
        some = [self.item(str(n), str(-n), B) for n in (11, 12, 13)]; ident = self.take(('11', '11'), ('12', '12'), ('13', '13'))['id']; self.posted(ident, '', '36')
        out = self.reco(); self.assertEqual((out['entry_docs'], out['entry_lines'], [self.state(u) for u in some]), (1, 4, ['offset'] * 3))

    def test_the_line_in_the_pool_says_it(self):
        a, b = self.item('11', '-100', B), self.item('12', '-7', B); ident = self.take(('11', '100'), ('12', '9'))['id']
        r = pool.list_rows(self.home, B, pending=False); by = {x[12]: t for x, t in zip(r['rows'], r['taken'])}
        self.assertEqual(by, {a: ('kept', ident, A, '100.00', '11'), b: ('take', ident, A, '9.00', '12')})
        from openpyxl import load_workbook
        offsets.export_data(self.home, 'pool', B, '', self.home / 'p.xlsx'); rows = list(load_workbook(self.home / 'p.xlsx')['Exception Pool'].iter_rows(values_only=True))[1:]; at, uid = rows[0].index(allocations.NAME), rows[0].index('Line ID')
        self.assertEqual({x[uid]: x[at] for x in rows[1:]}, {a: f'Kept for {ident} of {A}', b: f'{ident} of {A} takes AED 9.00'})
        came = self.posted(ident, '12', '9'); r = pool.list_rows(self.home, B, pending=False); self.assertIsNone(dict(zip((x[12] for x in r['rows']), r['taken']))[came])
        offsets.export_data(self.home, 'pool', B, '', self.home / 'p.xlsx'); rows = list(load_workbook(self.home / 'p.xlsx')['Exception Pool'].iter_rows(values_only=True))[1:]; self.assertIsNone({x[uid]: x[at] for x in rows[1:]}[came])
        x = entries.detail(self.home, dict(id=ident, view='moved')); self.assertEqual((x['headers'], x['rows']), (entries.MOVED, [[B, '11', '100.00', 'Kept for the entry (kept by the app)', '-100.00', ''], [B, '12', '9.00', 'Choose the lines', '', '']]))


class AtRandom(Base):
    def test_against_the_rules_in_words(self):
        """Many documents at once: what is kept without asking is exactly what the rules say, and every balance stays what it is."""
        rnd, want, take = random.Random(29), {}, []
        for n in range(220):
            doc, need = str(2858000000 + n), rnd.choice((100, 100, 40, -25)); take.append((doc, str(need)))
            lines = [Decimal(rnd.choice((-need, -need, '-60', '-40', '25', '7', Decimal(-need) + Decimal('0.1'), Decimal(-need) - Decimal('0.11'), 3))) for _ in range(rnd.choice((0, 1, 1, 2, 2, 3)))]
            uids = [self.item(doc, str(x), B) for x in lines]
            same = [u for u, x in zip(uids, lines) if x == -need] or [u for u, x in zip(uids, lines) if abs(x + need) <= Decimal('.1')]
            want[doc] = same if len(same) == 1 else uids if not same and len(uids) > 1 and abs(sum(lines) + need) <= Decimal('.1') else []
        before = sum(map(Decimal, self.open()))
        ident = self.take(*take)['id']
        got = {}
        for uid, (_, doc, _) in self.kept().items():
            got.setdefault(doc, []).append(uid)
        self.assertEqual({d: sorted(u) for d, u in got.items()}, {d: sorted(u) for d, u in want.items() if u})
        states = {k[1]: v for k, v in self.states_all().items()}
        for doc, _ in take:
            self.assertEqual(states[doc], 'kept' if want[doc] else 'choose' if self.sql("SELECT 1 FROM item WHERE sub=? AND doc=? LIMIT 1", B, doc) else 'none', doc)
        entries.set_ref(self.home, '551', 'ana', ident=ident)
        for doc, aed in take:
            self.item(doc, aed, B, branch='Spreadsheet', ofdoc='551', tag='Spreadsheet', period='2026-10')
        out = self.reco(tol='0.01'); self.assertEqual(out['entry_docs'], len(got))
        self.assertEqual(sum(map(Decimal, self.open())), before + sum(Decimal(a) for _, a in take))
        self.assertEqual({self.state(u) for some in got.values() for u in some}, {'offset'})

    def states_all(self):
        out, page = {}, 0
        while True:
            r = self.list(size=100, page=page); out.update({(s['entry'], s['doc']): s['state'] for s in r['states']}); page += 1
            if page * 100 >= r['total']:
                return out


class OnScreen(App):
    def level(self, level, subs='*'):
        with closing(workspace.connect(self.home, workspace.account())) as c, c:
            c.execute('UPDATE access_group SET level=?,subs=? WHERE name=(SELECT group_name FROM access_user WHERE account=?)', (level, subs, workspace.account()))

    def test_who_may_and_the_options(self):
        self.scope(A, B); mine = self.item('11', '-100', B); self.item('12', '-7', B)
        self.op('tag-give', uids=self.item('11', '100', A), account='TRANSFER', to=B); self.op('tag-give', uids=self.item('12', '9', A), account='TRANSFER', to=B)
        ident = self.op('entry-generate', sub=A, proof=self.op('entry-preview', sub=A)['proof'])['id']
        self.assertEqual({k: self.op('entry-todo')[k] for k in ('allocate', 'allocate_some', 'arrived', 'new', 'allocation')}, dict(allocate=1, allocate_some=[(ident, A, B)], arrived=0, new=0, allocation=True))
        r = self.op('entry-options'); self.assertEqual([(o['name'], o['on']) for o in r['options']], [(n, True) for n in switches.ENTRIES])
        self.assertEqual(self.op('entry-option-save', name='entry-allocate', active='0')['kept'], 0); self.refused('one of the listed', 'entry-option-save', name='shared-tags', active='0')
        self.assertEqual((self.op('entry-allocations')['on'], self.op('entry-todo')['new']), (False, 1)); self.save('DELETE FROM entry_kept')
        self.assertEqual(self.op('entry-option-save', name='entry-allocate', active='1')['kept'], 1)  # what waits gets its lines at once
        self.level('operator', A); self.assertEqual(self.op('entry-allocations', show='all')['total'], 0)
        q = dict(id=ident, sub=B, doc='12')
        self.refused('assignments|assigned', 'entry-allocation', **q); self.refused('assigned', 'entry-allocate', **q, ids='["x"]')
        self.level('operator', B); self.assertEqual(self.op('entry-allocations')['total'], 1); uid = self.op('entry-allocation', **q)['rows'][0][0]
        self.op('entry-allocate', **q, ids=json.dumps([uid]), how='part'); self.op('entry-allocation-free', **q); self.op('entry-allocation-none', **q)
        self.refused('No posting that arrived', 'entry-allocation-clear', sub=B)
        self.level('viewer'); self.assertEqual(self.op('entry-allocations', show='kept')['total'], 1); self.refused('read-only', 'entry-allocate', **q, ids=json.dumps([mine]))

    def test_document_360_shows_the_kept_line(self):
        self.scope(A, B); mine = self.item('2858000011', '-100', B); self.op('tag-give', uids=self.item('2858000011', '100', A), account='TRANSFER', to=B)
        ident = self.op('entry-generate', sub=A, proof=self.op('entry-preview', sub=A)['proof'])['id']
        s = {x['key']: x for x in self.op('360-search', doc='2858000011')['sections']}
        self.assertIn(['2858000011', mine, B, '-100.00', f'From {A}', ident, '2026-10', '', 'Kept for the entry'], [r[:9] for r in s['accounts']['rows']])


class Download(Base):
    def test_the_download_says_what_the_screen_says(self):
        """Documents with their airline code, lines that are in an entry themselves, the posting, and what was left: column and marks agree for every line."""
        from openpyxl import load_workbook
        some = [('2858000001', '10'), ('2858000002', '20'), ('2858000003', '30'), ('2858000004', '40'), ('2858000005', '50')]
        mine = [self.item('176' + some[0][0], '-10', B), self.item('176-' + some[1][0], '-25', B), self.item(some[2][0], '-31', B), self.item(some[3][0], '-41', B), self.item(some[3][0], '3', B), self.item(some[4][0], '-7', B), self.item('2858000009', '-1', B)]
        tagging.give(self.home, [mine[2]], dict(account='RAF'), 'ben'); q = dict(sub=B, month='2026-10'); other = entries.generate(self.home, q, entries.preview(self.home, q)['proof'], 'ben')['id']
        ident = self.take(*some)['id']; allocations.leave(self.home, dict(id=ident, sub=B, doc=some[4][0]), 'ben'); came = self.posted(ident, some[3][0], '40')
        with closing(pool.db(self.home)) as c:
            want = {uid: f'Kept for {x[1]} of {x[2]}' if x[0] == 'kept' else f'{x[1]} of {x[2]} takes AED {x[3]}' for uid, x in allocations.marks(c, [tuple(r) for r in c.execute("SELECT line_uid,sub,doc FROM item WHERE sub=? AND state IN ('open','pending')", (B,))]).items()}
        offsets.export_data(self.home, 'pool', B, '', self.home / 'p.xlsx'); rows = list(load_workbook(self.home / 'p.xlsx')['Exception Pool'].iter_rows(values_only=True))[1:]; at, uid = rows[0].index(allocations.NAME), rows[0].index('Line ID')
        self.assertEqual({x[uid]: x[at] for x in rows[1:] if x[at]}, want)
        self.assertEqual(want, {mine[0]: f'Kept for {ident} of {A}', mine[1]: f'{ident} of {A} takes AED 20.00', mine[3]: f'{ident} of {A} takes AED 40.00', mine[4]: f'{ident} of {A} takes AED 40.00'})
        self.assertNotIn(came, want); self.assertNotIn(mine[2], want); self.assertTrue(other)


if __name__ == '__main__':
    unittest.main()
