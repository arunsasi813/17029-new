"""Bulk notes from a list, and the names of the users."""
from contextlib import closing

import accounts
import lookup
import notes
import people
import pool
import reports
from testkit import Home, MONTH


class Notes(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        self.a = self.item('0000000001', '10'); self.b = self.item('0000000001', '5', 'M692'); self.c = self.item('0000000002', '7', inv='777R')
        reports.save_line(self.home, self.c, 0, {'comment': 'old'})
        accounts.add_remarks(self.home, ['Q3', 'By invoice', 'second', 'y', 'one', 'two'], 'tester')

    def data(self, text):
        named = notes.has_heads(text.split('\n', 1)[0].split('\t'))
        d = lookup.read_text(text, named); d['named'] = named
        return d, notes.described(d)['columns']

    def run_list(self, text, mode='replace', allowed=None):
        d, spot = self.data(text)
        seen = notes.check(self.home, d, spot, mode, allowed)
        if seen['lines']:
            notes.apply(self.home, d, spot, mode, seen['proof'], allowed)
        return seen

    def texts(self, uid):
        r = reports.read_line(self.home, uid)
        return r['comment'], r['remarks'], r['notes']

    def test_by_ticket_line_id_and_invoice(self):
        r = self.run_list('Ticket\tComment\tRemarks\n176-0000000001\tasked bank\tQ3\n0000000009\tnone\t\n')
        self.assertEqual((r['lines'], r['missing'], r['not_used'][0][1]), (2, 1, '0000000009'))
        self.assertEqual((self.texts(self.a), self.texts(self.b)), (('asked bank', 'Q3', ''),) * 2)
        self.run_list(f'Line ID\tNotes\n{self.a}\tonly this\n'); self.assertEqual((self.texts(self.a)[2], self.texts(self.b)[2]), ('only this', ''))
        self.run_list('Invoice No\tRemark\n777r\tby invoice\n'); self.assertEqual(self.texts(self.c), ('old', 'By invoice', ''))  # as the list writes it
        self.run_list('Document\tSubnominal\tComment\n0000000001\tm692\tone side\n'); self.assertEqual((self.texts(self.a)[0], self.texts(self.b)[0]), ('asked bank', 'one side'))

    def test_by_of_document(self):
        x, y, z = self.item('0000000005', '1', ofdoc='R77'), self.item('0000000006', '2', 'M692', ofdoc='R77'), self.item('0000000006', '3', 'M692', ofdoc='R78')
        r = self.run_list('OF DOC\tComment\nR77\tboth\nR78\tlast\nR79\tnone\n')
        self.assertEqual((r['lines'], r['missing'], [self.texts(u)[0] for u in (x, y, z, self.a)]), (3, 1, ['both', 'both', 'last', '']))
        r = self.run_list('OF DOC\tSubnominal\tComment\nR77\tM692\tone\n'); self.assertEqual((r['lines'], self.texts(x)[0], self.texts(y)[0]), (1, 'both', 'one'))
        r = self.run_list('OF DOC\tTicket\tComment\nR77\t0000000005\tby ticket\nR78\t0000000005\tneither\n'); self.assertEqual((r['lines'], r['missing'], self.texts(x)[0]), (1, 1, 'by ticket'))

    def test_a_long_list_does_not_read_every_open_line_for_each_row(self):
        for text in ('Ticket\tComment\n0000000001\tx', 'OF DOC\tComment\nR77\tx', 'OF DOC\tSubnominal\tPeriod\tComment\nR77\tM164\t2026-09\tx', 'Invoice No\tComment\n777R\tx', f'Line ID\tComment\n{self.a}\tx'):
            d, spot = self.data(text)
            with closing(pool.db(self.home)) as c:
                seen = []
                c.set_trace_callback(seen.append); notes._plan(c, d, spot, 'replace', None); c.set_trace_callback(None)
                look = next(s for s in seen if 'i.annotation_version FROM item i' in s)
                plan = ' / '.join(r[3] for r in c.execute('EXPLAIN QUERY PLAN ' + look))
            self.assertRegex(plan, r'item_doc_lookup \(doc=|item_uid|item_invoice|INTEGER PRIMARY KEY', text); self.assertNotRegex(plan, r'SCAN i\b|item_state|item_reco_scope', text)

    def test_pasted_without_headings(self):
        d, spot = self.data('0000000002\tfirst\tsecond\n0000000001\tx\ty')
        self.assertEqual(spot, dict(doc=0, comment=1, remarks=2))
        self.assertEqual(notes.check(self.home, d, spot, 'replace')['lines_shown'][0][0], 1)

    def test_modes_and_clear(self):
        self.run_list(f'Line ID\tComment\n{self.c}\tnew\n', 'fill'); self.assertEqual(self.texts(self.c)[0], 'old')
        self.run_list(f'Line ID\tComment\n{self.c}\tnew\n', 'append'); self.assertEqual(self.texts(self.c)[0], 'old | new')
        self.assertEqual(self.run_list(f'Line ID\tComment\n{self.c}\tnew\n', 'append')['same'], 1)
        self.run_list(f'Line ID\tComment\n{self.c}\t[CLEAR]\n'); self.assertEqual(self.texts(self.c)[0], '')

    def test_a_row_is_used_whole_or_not_at_all(self):
        reports.save_line(self.home, self.b, 0, {'comment': 'z' * 1999})
        r = self.run_list('Ticket\tComment\n0000000001\tlonger\n', 'append')
        self.assertEqual((r['lines'], r['problems']), (0, 1)); self.assertIn('2,000', r['not_used'][0][-1])
        self.assertEqual(self.texts(self.a)[0], '')
        r = self.run_list('Ticket\tFinal remarks\n0000000001\tone\n0000000001\ttwo\n')
        self.assertEqual((r['lines'], r['problems'], self.texts(self.a)[1]), (2, 1, 'one'))

    def test_only_remarks_of_the_list(self):
        r = self.run_list(f'Line ID\tRemarks\n{self.a}\tPending with bank\n{self.c}\tONE\n')
        self.assertEqual((r['lines'], r['problems'], self.texts(self.a)[1], self.texts(self.c)[1]), (1, 1, '', 'one')); self.assertIn('not in the list of final remarks', r['not_used'][0][-1])
        with self.assertRaisesRegex(ValueError, 'not in the list of final remarks'):
            reports.save_line(self.home, self.a, 0, {'remarks': 'Pending with bank'})
        self.save("UPDATE item SET remarks='Written before the list' WHERE line_uid=?", self.a)  # a line keeps what it has
        reports.save_line(self.home, self.a, 0, {'remarks': 'Written before the list', 'comment': 'ok'}); self.assertEqual(self.texts(self.a), ('ok', 'Written before the list', ''))
        self.run_list(f'Line ID\tRemarks\n{self.a}\ttwo\n', 'append'); self.assertEqual(self.texts(self.a)[1], 'two')

    def test_a_change_after_the_check_stops_the_save(self):
        d, spot = self.data(f'Line ID\tComment\n{self.a}\tmine\n')
        seen = notes.check(self.home, d, spot, 'replace')
        reports.save_line(self.home, self.a, 0, {'comment': 'theirs'})
        with self.assertRaisesRegex(ValueError, 'changed after the check'):
            notes.apply(self.home, d, spot, 'replace', seen['proof'])
        with self.assertRaisesRegex(ValueError, 'Choose the column'):
            notes.check(self.home, d, {'comment': 1}, 'replace')


class People(Home):
    def test_names(self):
        self.addCleanup(people._names.clear)
        self.assertEqual(people.mine(self.home, r'CORP\s609787')['name'], '')
        for bad in ('', 'x', '123', 'a<b>', 'y' * 61):
            with self.assertRaisesRegex(ValueError, 'Enter your name'):
                people.save(self.home, r'CORP\s609787', bad)
        people.save(self.home, r'CORP\S609787', '  Priya   Nair ')
        self.assertEqual((people.show('s609787'), people.show(r'corp\S609787'), people.show('other'), people.show(None)), ('Priya Nair (s609787)',) * 2 + ('other', ''))
        people.save(self.home, 's609787', 'Priya N'); self.assertEqual(people.mine(self.home, r'CORP\s609787')['name'], 'Priya N')
