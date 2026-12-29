"""Manual Reco lists every line of the Exception Pool, and each of them can be matched by hand and brought back."""
import json
from decimal import Decimal as D

import accounts
import entries
import offsets
import operations as op
import pool
import reopen
import split
import tagging
from testkit import App, Home


class Kinds:
    """A subnominal with a line of each kind."""
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        accounts.save_account(self.home, dict(key='RAF', name='RAF', nominal='21150'), 'boss')

    def waits(self, aed, inv, **more):
        """A receivable without its documents, as a release makes it."""
        uid = self.item('', aed, state='pending', branch='Receivables', inv=inv, tag='', **more)
        self.save("UPDATE item SET reason='Awaiting breakup' WHERE line_uid=?", uid)
        return uid

    def listed(self, **q):
        """{line: words of its mark} of the whole list."""
        r = op.search(self.home, dict(sub='M164', size=100, **q)); self.assertEqual(len(r['rows']), r['total'])
        return {x[0]: m and m[1] for x, m in zip(r['rows'], r['marks'])}

    def match(self, *uids, tol='0'):
        seen = op.check(self.home, 'M164', list(uids), tol=tol)
        return seen, op.check(self.home, 'M164', list(uids), token=seen['proof'], reason='By hand', tol=tol)

    def back(self, key):
        r = reopen.reopen(self.home, key, 'me'); return reopen.reopen(self.home, key, 'me', None, r['proof'], 'Wrong match')

    def state(self, *uids):
        return [self.sql('SELECT state,reason,reco_group FROM item WHERE line_uid=?', u)[0] for u in uids]

    def everything(self):
        """One line of each kind, by its name."""
        out = dict(free=self.item('2858000001', '10'), entry=self.item('2858000002', '20'), waiting=self.waits('-30', '7001'), opening=self.item('', '40', branch='Opening balance', tag=''))
        tagging.give(self.home, [out['entry']], dict(account='RAF'), 'ana'); q = dict(sub='M164', month='2026-10'); self.entry = entries.generate(self.home, q, entries.preview(self.home, q)['proof'], 'ana')['id']
        self.item('2858000003', '5'); self.item('2858000003', '-4.99', branch='CCD'); self.code = offsets.generate(self.home, 'M164', '0.01', 'exchange')['code']
        out['impact'] = self.sql("SELECT line_uid FROM item WHERE branch='Exchange Impact'")[0][0]
        self.item('2858000009', '1', 'M692'); return out


class Lines(Kinds, Home):
    def test_the_list_is_that_of_the_exception_pool(self):
        x = self.everything(); shown = pool.list_rows(self.home, 'M164', pending=False, size=100)['rows']
        self.assertEqual(self.listed(), {x['free']: None, x['entry']: f'In entry {self.entry}', x['waiting']: 'Waits for its documents', x['opening']: None, x['impact']: 'Exchange Impact'})
        self.assertEqual(sorted(self.listed()), sorted(r[12] for r in shown))
        r = op.search(self.home, dict(sub='M164')); self.assertEqual((r['kinds'], r['every']), ([['free', 'Open lines', 2], ['entry', 'In an entry', 1], ['waiting', 'Waiting for documents', 1], ['impact', 'Exchange Impact', 1]], 5))
        for kind, want in (('free', {x['free'], x['opening']}), ('entry', {x['entry']}), ('waiting', {x['waiting']}), ('impact', {x['impact']})):
            self.assertEqual(set(self.listed(show=kind)), want)
        with self.assertRaisesRegex(ValueError, 'listed kinds'):
            self.listed(show='x')
        # The filters go with the kinds; a selection of all leaves the lines of an entry to its posting.
        r = op.search(self.home, dict(sub='M164', aed='0')); self.assertEqual((r['total'], sorted(k[0] for k in r['kinds'])), (5, ['entry', 'free', 'impact', 'waiting']))
        r = op.search(self.home, dict(sub='M164', show='waiting', inv='7001')); self.assertEqual((r['total'], r['every']), (1, 1))
        # A line without a document is found by its invoice, with a part of it and with a pattern, as in the Exception Pool.
        for text, want in (('7001', [x['waiting']]), ('700', [x['waiting']]), ('70%', [x['waiting']]), ('2858000001', [x['free']]), ('7009', [])):
            self.assertEqual(list(self.listed(doc=text)), want)
        r = op.search(self.home, dict(sub='M164', selection='all-filtered')); self.assertEqual((set(r['ids']), r['total'], r['left']), (set(x.values()) - {x['entry']}, 5, 1))

    def test_a_split_line_is_found_by_its_parts_and_its_old_number(self):
        """A Spreadsheet line of the opening is split, one of its parts again: all that is open is in the list, and each part is found by the Line ID of the line it comes from."""
        a = self.item('SPREAD 1', '100', branch='Spreadsheet', tag=''); before = op.search(self.home, dict(sub='M164'))['newest']
        first = split.split(self.home, a, [dict(aed='40'), dict(aed='60', doc='2858000001')], 'x', 'me')['parts']; second = split.split(self.home, first[1], [dict(aed='10'), dict(aed='50')], 'x', 'me')['parts']
        self.assertEqual(set(self.listed()), {first[0], *second}); self.assertGreater(op.search(self.home, dict(sub='M164'))['newest'], before)
        self.assertEqual(set(self.listed(uid=a)), {first[0], *second}); self.assertEqual(set(self.listed(uid=first[1])), set(second)); self.assertEqual(set(self.listed(uid=second[0])), {second[0]}); self.assertEqual(self.listed(uid='L9'), {})
        other = self.item('2858000002', '-40'); self.match(first[0], other); self.assertEqual(set(self.listed()), set(second))

    def test_a_line_that_waits_for_its_documents(self):
        """An invoice cleared by hand is offset as it is. Brought back, it waits for its documents again and not as an open line without a document."""
        a, b, rest = self.waits('100', '7001'), self.item('2858000001', '-100'), self.waits('30', '7002'); self.save('UPDATE item SET reason=? WHERE line_uid=?', split.REST, rest)
        c = self.item('2858000002', '-30'); seen, done = self.match(a, b); self.assertEqual((seen['waiting'], seen['net'], done['count']), (1, '0.00', 2))
        self.match(rest, c); self.assertEqual({s[0] for s in self.state(a, b, rest, c)}, {'offset'}); self.assertEqual(self.listed(), {})
        for code in [r[0] for r in self.sql('SELECT id FROM offset_batch')]:
            self.back(code)
        self.assertEqual(self.state(a, b, rest, c), [('pending', 'Awaiting breakup', ''), ('open', '', ''), ('pending', split.REST, ''), ('open', '', '')])
        self.assertEqual(pool.list_rows(self.home, 'M164')['total'], 2)  # in Receivables Pending
        # A reason that names what was wrong with the breakup does not matter.
        self.save("UPDATE item SET reason='The amounts do not add up' WHERE line_uid=?", a); _, done = self.match(a, b); self.back(done['code']); self.assertEqual(self.state(a)[0][:2], ('pending', 'Awaiting breakup'))

    def test_exchange_impact_lines(self):
        """Small differences that clear each other, and the way back in both orders."""
        for n, (up, down) in enumerate((('5', '-4.99'), ('4.99', '-5')), 1):
            self.item(f'285800000{n}', up); self.item(f'285800000{n}', down, branch='CCD')
            setattr(self, f'code{n}', offsets.generate(self.home, 'M164', '0.01', 'exchange')['code'])
        plus, minus = (self.sql("SELECT line_uid FROM item WHERE filename=?", 'Offset ' + c)[0][0] for c in (self.code1, self.code2)); was = self.state(plus, minus)
        self.assertEqual([s[2] for s in was], [self.code1, self.code2]); _, done = self.match(plus, minus); self.assertEqual(self.listed(), {})
        with self.assertRaisesRegex(ValueError, 'is no longer open. Reopen the case that offset it first'):
            self.back(self.code1)
        self.back(done['code']); self.assertEqual(self.state(plus, minus), was); self.back(self.code1)
        self.assertEqual(sum(D(r[0]) for r in self.sql("SELECT aed FROM item WHERE state='open'")), 0)
        # The reversing line belongs to its reversal again as well.
        reverse = self.sql("SELECT line_uid,reco_group FROM item WHERE filename LIKE 'Reversal %'")[0]; self.assertTrue(reverse[1].startswith('REV-'))
        _, done = self.match(plus, reverse[0]); self.back(done['code']); self.assertEqual(self.state(plus, reverse[0]), [was[0], ('open', 'Wrong match', reverse[1])])

    def test_a_posted_impact_of_manual_reco(self):
        a, b = self.item('2858000001', '5'), self.item('2858000002', '-4.99'); self.match(a, b, tol='0.01'); code = op.post_impacts(self.home, 'M164', None, 'Month end')['code']
        line, c = self.sql("SELECT line_uid FROM item WHERE branch='Exchange Impact'")[0][0], self.item('2858000003', '-0.01'); self.assertEqual(self.listed(), {line: 'Exchange Impact', c: None})
        _, done = self.match(line, c); self.back(done['code']); self.assertEqual([s[2] for s in self.state(line, c)], [code, ''])


class Screen(Kinds, App):
    def test_through_the_app(self):
        x = self.everything()
        r = self.op('manual-search', sub='M164', page=0, size=25); self.assertEqual((r['total'], r['every'], len(r['marks'])), (5, 5, 5)); self.refused('listed kinds', 'manual-search', sub='M164', show='x')
        both = [x['waiting'], self.item('2858000005', '30')]; two = ','.join(both); seen = self.op('manual-preview', sub='M164', ids=two); self.assertEqual((seen['waiting'], seen['entries']), (1, []))
        self.assertEqual(self.op('manual-check', sub='M164', ids=json.dumps(both))['done']['lines'], 2)
        self.op('manual-commit', sub='M164', ids=two, proof=seen['proof'], reason='By hand'); self.assertNotIn(x['waiting'], self.listed())


if __name__ == '__main__':
    import unittest
    unittest.main()
