"""Suggested matches for Manual Reco."""
import random
from collections import defaultdict
from contextlib import closing
from decimal import Decimal as D

from openpyxl import load_workbook

import offsets
import operations
import suggest
from testkit import App, Home, MONTH


def groups(found):
    """[(kind, why, {IDs of the lines}, net)]"""
    with closing(found.open()) as k:
        lines = defaultdict(set)
        for n, i in k.execute('SELECT n,id FROM line'):
            lines[n].add(i)
        return [(kind, why, frozenset(lines[n]), D(net) / 100) for n, kind, why, net in k.execute('SELECT n,kind,why,net FROM grp ORDER BY n')]


class Find(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')

    def find(self, tol='0', kinds=None, sub='M164'):
        found = suggest.find(self.home, sub, tol, kinds)
        self.addCleanup(found.close)
        return found

    def seen(self, **q):
        """[(kind, why, the Line IDs)] of the suggestions."""
        named = dict(self.sql('SELECT id,line_uid FROM item'))
        return [(kind, why, sorted(named[i] for i in ids)) for kind, why, ids, _ in groups(self.find(**q))]

    def test_whole_documents(self):
        a, b = self.item('2858000001', '100.00'), self.item('1762858000001', '-100.00', tag='Refund')          # Sale against Refund, written in two ways
        c, d = self.item('2858000002', '50.00', branch='Unknown', tag=''), self.item('2858000002', '-50.00')      # a type that is not known
        x, y = self.item('2858000003', '70.00'), self.item('2858000003', '-69.40')                                # one type, with a difference
        self.item('2858000004', '9.00'); self.item('2858000004', '-9.00')                                        # the reconciliation takes it
        self.item('2858000005', '9.00'); self.item('2858000005', '-8.00')
        self.item('2858000006', '9.00'); self.item('2858000006', '-9.00', 'M692', tag='Refund')                  # another subnominal
        self.assertEqual(self.seen(), [('doc', 'types', [a, b]), ('doc', 'untyped', [c, d])])
        self.assertEqual(self.seen(tol='0.60'), [('doc', 'types', [a, b]), ('doc', 'untyped', [c, d]), ('doc', 'same', [x, y])])
        self.assertEqual(self.find(tol='0.60').stats['kinds'][0][3:], [3, 6, '0.60', 1])
        with self.assertRaisesRegex(ValueError, 'at most AED 1.00'):
            self.find(tol='1.01')
        with self.assertRaisesRegex(ValueError, 'outside'):
            suggest.find(self.home, 'M164', '0', None, {'M692'})

    def test_what_a_type_clears_by_itself_is_left_to_the_reconciliation(self):
        self.item('2858000001', '30.00'); self.item('2858000001', '-30.00')
        a, b = self.item('2858000001', '20.00', tag='Refund'), self.item('2858000001', '-20.00', branch='Receivables', tag='')
        self.assertEqual(self.seen(), [('doc', 'mixed', sorted([a, b]))])

    def test_parts_of_a_document(self):
        a, b, _ = self.item('2858000001', '100.00'), self.item('2858000001', '-100.00'), self.item('2858000001', '50.00')
        c, d, e_ = self.item('2858000002', '-90.00'), self.item('2858000002', '40.00'), self.item('2858000002', '50.00', tag='Refund')
        self.item('2858000002', '-7.00')
        self.assertEqual(self.seen(), [('part', 'pair', [a, b]), ('part', 'one', [c, d, e_])])
        self.assertEqual(self.seen(kinds='doc,digit'), [])

    def test_the_same_invoice_and_a_reissue(self):
        a, b = self.item('2858000001', '100.00', inv='77/2627R'), self.item('', '-100.00', inv='77/2627r', branch='Receivables', tag='')
        self.item('2858000009', '10.00', inv='78/2627R'); self.item('2858000009', '-9.00', inv='78/2627R')
        self.assertEqual(self.seen(), [('inv', 'inv', [a, b])])
        import tickets
        f = self.home / 'r.csv'; f.write_text('ORIGINAL TICKET,Document\n2857000001,2858000021\n'); tickets.upload(self.home, f, MONTH, 'me')
        c, d = self.item('2857000001', '33.00'), self.item('2858000021', '-33.00', tag='Refund')
        self.assertEqual(self.seen(kinds='linked'), [('linked', 'linked', [c, d])])

    def test_similar_numbers(self):
        a, b = self.item('2858123456', '10.00'), self.item('2858123956', '-10.00')     # one digit
        c, d = self.item('2858777712', '11.00'), self.item('2858777721', '-11.00')     # two swapped
        x, y = self.item('2858555550', '12.00'), self.item('2858555551', '-12.00', tag='Refund')     # the next number
        self.item('2858444401', '13.00'); self.item('2858444491', '-13.00'); self.item('2858444481', '-13.00')  # two that could be it
        self.item('2858333301', '14.00'); self.item('2858333391', '-14.10')
        self.assertEqual(sorted(self.seen()), sorted([('digit', 'digit', [a, b]), ('digit', 'swap', [c, d]), ('digit', 'next', [x, y])]))

    def test_lines_in_an_entry_and_exchange_impact_are_left_out(self):
        a = self.item('2858000001', '100.00'); self.item('2858000001', '-100.00', tag='Refund'); self.item('2858000002', '5.00'); self.item('2858000002', '-5.00', branch='Exchange Impact', tag='')
        self.save("INSERT INTO item_account(line_uid,account,entry,actor) VALUES(?,'RAF','E1','x')", a)
        self.assertEqual(self.seen(), [])

    def test_random_documents(self):
        """Each line is in one suggestion at most, each suggestion nets within the tolerance and has both signs, and every document that nets is found."""
        rnd = random.Random(4)
        for turn in range(4):
            sub = f'M{300 + turn}'; self.scope(sub)
            for n in range(70):
                doc = f'2858{turn}{rnd.randrange(60):05d}'
                for _ in range(rnd.randrange(1, 4)):
                    self.item(rnd.choice((doc, doc, '176-' + doc, '')), f'{rnd.choice((1, -1)) * rnd.choice((10, 10, 10, 20, 20.3, 9.8, 35)):.2f}', sub, tag=rnd.choice(('Sale', 'Refund', '')), branch=rnd.choice(('SLP', 'CCD', 'Receivables')), inv=rnd.choice(('', 'A1', 'A2')))
            tol = rnd.choice(('0', '0.30', '1')); found = groups(self.find(tol=tol, sub=sub)); used = [i for _, _, ids, _ in found for i in ids]
            rows = {r[0]: r for r in self.sql("SELECT id,CASE WHEN length(doc)>10 THEN substr(doc,-10) ELSE doc END,tag,branch,CAST(aed AS REAL) FROM item WHERE sub=? AND state='open'", sub)}
            self.assertEqual(len(used), len(set(used)))
            for kind, why, ids, net in found:
                v = [D(str(rows[i][4])) for i in ids]; self.assertTrue(min(v) < 0 < max(v)); self.assertEqual(sum(v), net); self.assertLessEqual(abs(net), D(tol))
                docs = {rows[i][1] for i in ids}; self.assertEqual(len(docs) == 1, kind in ('doc', 'part'), (kind, why, docs))
            # by hand: what is left of a document without the types that clear themselves
            left = defaultdict(list)
            with closing(offsets.connect(self.home)) as c:
                kinds = {r['id']: offsets.category(r) for r in c.execute('SELECT id,tag,branch FROM item WHERE sub=?', (sub,))}
            by = defaultdict(lambda: defaultdict(list))
            for i, r in rows.items():
                if r[1]:
                    by[r[1]][kinds[i]].append(i)
            for doc, some in by.items():
                for kind, ids in some.items():
                    v = [round(rows[i][4] * 100) for i in ids]
                    if not (kind and sum(v) == 0 and min(v) < 0 < max(v)):
                        left[doc] += ids
            want = {frozenset(ids) for doc, ids in left.items() if min(v := [round(rows[i][4] * 100) for i in ids]) < 0 < max(v) and abs(sum(v)) <= D(tol) * 100}
            self.assertEqual({ids for kind, _, ids, _ in found if kind == 'doc'}, want)


class Take(App):
    def setUp(self):
        super().setUp()
        self.scope('M164')
        self.lines = [self.item(f'28580000{n:02d}', a, tag=t) for n, a, t in ((1, '100.00', 'Sale'), (1, '-100.00', 'Refund'), (2, '80.00', 'Sale'), (2, '-79.50', 'Refund'), (3, '60.00', 'Sale'), (3, '-60.00', 'Refund'), (4, '5.00', 'Sale'), (4, '-4.80', 'Refund'))]

    def test_accepted_ones_are_offset_and_differences_wait(self):
        r = self.op('manual-suggest', sub='M164', tolerance='1'); self.assertEqual((r['total'], [x[3] for x in r['rows']], r['shown_net']), (4, ['2858000001', '2858000003', '2858000002', '2858000004'], '0.70'))
        got = self.op('manual-suggest-lines', n=1); self.assertEqual([x[0] for x in got['rows']], self.lines[:2])
        self.refused('Provide a reason|reason', 'manual-suggest-take', sub='M164', ns='1')
        d = self.op('manual-suggest-take', sub='M164', ns='1,2,3', reason='Checked'); self.assertEqual((d['done'], d['lines'], d['left'], d['exact_count'], d['differences'], d['waiting']), (3, 6, 0, 2, 1, '0.50'))
        self.assertEqual(self.sql("SELECT count(*) FROM item WHERE state='open'"), [(2,)])
        self.assertEqual(self.op('manual-impact-list', sub='M164')['total'], '0.50')
        self.assertEqual(self.sql('SELECT doc,reason FROM offset_group ORDER BY doc')[0], ('2858000001', 'Checked (Whole document: Sale against Refund)'))
        r = self.op('manual-suggest-page', sub='M164', page='0', size='25'); self.assertEqual((r['shown'], r['rows'][0][3]), (1, '2858000004'))
        self.refused('gone', 'manual-suggest-take', sub='M164', ns='1', reason='again')
        # each can be reopened by itself: the waiting difference of one goes with it, the others stay
        import reopen
        keys = [f'{d["exact"]}/G001', d['codes'][0]]; x = reopen.reopen(self.home, keys, 'me'); reopen.reopen(self.home, keys, 'me', proof=x['proof'], reason='Back')
        self.assertEqual((self.sql("SELECT count(*) FROM item WHERE state='open'"), self.op('manual-impact-list', sub='M164')['total']), ([(6,)], '0'))

    def test_all_of_the_list_and_lines_that_changed(self):
        self.op('manual-suggest', sub='M164', tolerance='1')
        self.op('annotation-save', uid=self.lines[0], version='0', comment='a comment does not matter')
        self.save("UPDATE item SET state='superseded' WHERE line_uid=?", self.lines[4])
        d = self.op('manual-suggest-take', sub='M164', every='1', exact='1', reason='All at zero'); self.assertEqual((d['done'], d['left'], d['differences']), (1, 1, 0))
        d = self.op('manual-suggest-take', sub='M164', every='1', doc='0002', reason='One document'); self.assertEqual((d['done'], d['differences']), (1, 1))
        self.assertEqual(sum(D(r[0]) for r in self.sql("SELECT aed FROM item WHERE state='open'")) + D(self.op('manual-impact-list', sub='M164')['total']), D('0.20') - D('60') + D('0.50'))

    def test_the_excel_file_and_who_may(self):
        self.refused('Look for matches first', 'manual-suggest-page', sub='M164')
        self.op('manual-suggest', sub='M164', tolerance='1', kinds='doc'); self.refused('Look for matches first', 'manual-suggest-page', sub='M692')
        dest = self.home / 'S.xlsx'; self.picks(dest); self.op('manual-suggest-export', sub='M164')
        w = load_workbook(dest); a, b = list(w['Suggestions'].values), list(w['Lines'].values); w.close()
        self.assertEqual((a[0], len(a), len(b), a[3][3:8]), (suggest.HEAD, 5, 9, ('2858000002', 2, 80, -79.5, 0.5)))
        import features, workspace
        self.assertIn('manual-suggest-take', workspace.WRITE); self.assertEqual(features.wanted('manual-suggest-take', {}), ['manual.suggest'])
        operations.save_maximum(self.home, '0.10', 'Lower', 'boss'); self.refused('was lowered since', 'manual-suggest-take', sub='M164', every='1', reason='x')


class List(App):
    def test_columns_and_parts_of_a_text(self):
        self.scope('M164')
        a = self.item('1762858123456', '150.00', inv='ABC/2627R', ofdoc='OF99'); b = self.item('2858123999', '-1234.50', tag='Refund')
        self.save("UPDATE item SET remarks='Reviewed and cleared in Nov',next_period='2026-10',next_source='CCD' WHERE line_uid=?", a); self.op('annotation-save', uid=b, version='0', comment2='Asked GPS')
        look = lambda **q: [r[0] for r in self.op('manual-search', sub='M164', **q)['rows']]
        r = self.op('manual-search', sub='M164'); self.assertEqual((r['headers'][:11], len(r['headers']), len(r['rows'][0])), (operations.HEAD, len(operations.KEYS), len(operations.KEYS)))
        for q, want in ((dict(doc='58123'), [a, b]), (dict(doc='3456'), [a]), (dict(doc='2858123456'), [a]), (dict(doc='176-2858123456'), [a]), (dict(doc='2858123%'), [a, b]), (dict(inv='bc/26'), [a]), (dict(ofdoc='f9'), [a]), (dict(aed='1,234'), [b]),
                        (dict(aed='150.00'), [a]), (dict(remarks='NOV'), [a]), (dict(review='subsequent'), [a]), (dict(review='under'), [b]), (dict(comment2='gps'), [b]), (dict(period='2026'), [a, b]), (dict(period='2026-09'), [a, b]), (dict(period='2026-08'), []),
                        (dict(next='2026-10'), [a]), (dict(source='cc'), [a]), (dict(common='S2858'), [a]), (dict(uid=a[-3:]), [a]), (dict(tag='ref', doc='999'), [b]), (dict(branch='sl'), [a, b]), (dict(account='x'), [])):
            self.assertEqual(look(**q), want, q)
        self.assertEqual(self.op('manual-search', sub='M164', selection='all-filtered', aed='150')['ids'], [a])
        self.op('save-appearance', manual_columns='doc|review|aed'); self.assertEqual(self.op('preferences')['manual_columns'], 'doc|review|aed')
        for bad in ('', 'uid', 'doc|x'):
            self.refused('listed option', 'save-appearance', manual_columns=bad)


if __name__ == '__main__':
    import unittest
    unittest.main()
