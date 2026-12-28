"""Final remarks that follow from the next month tag."""
import io
import random

import accounts
import engine as e
import review
import switches
from testkit import App

OPEN, SALES, REFUNDS, UNDER, NEXT = review.KINDS.values()
LAST, COMES = '2026-09', '2026-10'


class Auto(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')

    def line(self, doc, tag='Sale', remark='', period=LAST, aed='10.00', sub='M164'):
        uid = self.item(doc, aed, sub, tag=tag, period=period)
        self.save('UPDATE item SET remarks=? WHERE line_uid=?', remark, uid)
        return uid

    def files(self, *docs):
        self.table('CCD', COMES, [self.ccd_line(d, '1.00', period=COMES) for d in docs])
        sep, cols = e.SPECS['SLP'][0], sorted(e.SPECS['SLP'][1]); row = self.slp('1', '1.00', ticket='2899999999')
        raw = (sep.join(cols) + '\n' + sep.join(row.get(c, 'X') for c in cols) + '\n').encode()
        e.upload(self.home, 'SLP', 'official', COMES, 'slp.txt', io.BytesIO(raw), len(raw), dict(mode='include', subs='M164'))

    def said(self, uid):
        return self.sql('SELECT remarks FROM item WHERE line_uid=?', uid)[0][0]

    def test_the_two_rules(self):
        a = self.line('2858000001'); b = self.line('2858000002', 'Refund'); c = self.line('2858000003', '', UNDER); d = self.line('2858000004', 'Refund', SALES)
        old = self.line('2858000005', period='2026-08'); late = self.line('2858000005')  # its document is open in an earlier month
        untagged = self.line('2858000006', remark=SALES), self.line('2858000007', remark=REFUNDS, period='2026-07'); other = self.line('2858000008', remark='With the bank'); plain = self.line('2858000009', remark='With the bank')
        self.files(*(f'285800000{n}' for n in (1, 2, 3, 4, 5, 8)))
        self.assertIn('Run the next month tagging of 2026-10 first', self.op('auto-remarks-look', subs='M164')['rows'][0][-1])
        self.op('next-tag', sub='M164', period=COMES)  # it is switched off: nothing changes by itself
        self.assertEqual((self.said(a), self.said(untagged[0])), ('', SALES))
        look = self.op('auto-remarks-look', subs='M164'); self.assertEqual(look['rows'], [['M164', LAST, 2, 2, 2, 1, 'To be changed']])
        done = self.op('auto-remarks-save', subs='M164', proof=look['proof']); self.assertEqual((done['under'], done['sales'], done['refunds']), (2, 2, 2))
        self.assertEqual([self.said(x) for x in (a, b, c, d, old, late, *untagged, other, plain)], [SALES, REFUNDS, SALES, REFUNDS, '', '', UNDER, UNDER, 'With the bank', 'With the bank'])
        self.assertEqual(self.sql("SELECT count(*) FROM annotation_audit WHERE source='Next month tag'"), [(4,)])  # those that had a remark
        look = self.op('auto-remarks-look', subs='M164'); self.assertEqual((look['lines'], look['rows'][0][-1]), (0, 'Nothing to change'))
        self.refused('changed after the check', 'auto-remarks-save', subs='M164', proof='x')

    def test_after_each_tagging_when_switched_on(self):
        a = self.line('2858000001', 'Refund'); b = self.line('2858000002', remark=SALES)
        self.files('2858000001')
        self.op('switch-save', name='auto-remarks', active='1')
        r = self.op('next-tag', sub='M164', period=COMES); self.assertIn('1 to Under review, 0 to Sales-Invoice and 1 to Refunds-Credit note', r['note'])
        self.assertEqual((self.said(a), self.said(b)), (REFUNDS, UNDER))
        self.assertIn('agree with the next month tags', self.op('next-tag', sub='M164', period=COMES)['note'])
        self.assertEqual(self.op('switch-list')['last'][0][:5], ['M164', LAST, 0, 0, 0])
        self.op('switch-save', name='auto-remarks', active='0'); self.assertNotIn('final remarks', self.op('next-tag', sub='M164', period=COMES)['note'])
        self.assertEqual([h[1] for h in self.op('switch-list')['history']], ['Off', 'On'])

    def test_lines_of_an_entry_and_those_that_came_later(self):
        a = self.line('2858000001', remark=SALES); self.files('2858000099'); self.op('next-tag', sub='M164', period=COMES)
        self.save("INSERT INTO item_account(line_uid,account,entry,actor) VALUES(?,'RAF','E1','x')", a); later = self.line('2858000002', remark=SALES)
        r = self.op('auto-remarks-look', subs='M164,M692'); self.assertEqual((r['lines'], r['rows'][0][2], r['rows'][0][-1]), (0, 0, 'Nothing to change. 1 came after the tagging: run it again'))
        self.op('next-tag', sub='M164', period=COMES); r = self.op('auto-remarks-look', subs='M164'); self.assertEqual([x[0] for x in r['shown']], [later])

    def test_a_linked_ticket_counts_only_when_that_is_switched_on(self):
        a = self.line('2858000001', remark=SALES); b = self.line('2858000002')
        self.files('2858000099'); self.op('next-tag', sub='M164', period=COMES)
        run = self.sql('SELECT max(id) FROM next_run')[0][0]
        for doc in ('2858000001', '2858000002'):
            self.save("INSERT OR REPLACE INTO next_linked VALUES('M164',?,'2859 in 2026-10')", doc)
        self.save("INSERT OR REPLACE INTO next_linked_run VALUES('M164',?,?,2)", run, COMES)
        self.assertEqual(self.op('auto-remarks-look', subs='M164')['rows'][0][2:5], [1, 0, 0])
        self.op('switch-save', name='auto-remarks-linked', active='1'); self.assertEqual(self.op('auto-remarks-look', subs='M164')['rows'][0][2:5], [0, 1, 0])

    def test_random_against_the_rules_in_words(self):
        rnd = random.Random(7); accounts.add_remarks(self.home, ['Mine'], 'boss'); lines, tagged = [], {f'28580001{n:02d}' for n in range(0, 40, 2)}
        for _ in range(160):
            doc, tag, remark, period = f'28580001{rnd.randrange(40):02d}', rnd.choice(('Sale', 'Refund', '')), rnd.choice(('', UNDER, SALES, REFUNDS, 'Mine', OPEN)), rnd.choice((LAST, LAST, '2026-08'))
            written = rnd.choice((doc, '176' + doc)); lines.append((self.line(written, tag, remark, period), doc, tag, remark, period))
        self.files(*tagged); self.op('switch-save', name='auto-remarks', active='1'); self.op('next-tag', sub='M164', period=COMES)
        marked = {u for (u,) in self.sql("SELECT line_uid FROM item WHERE next_source<>''")}; early = {doc for _, doc, _, _, period in lines if period < LAST}
        for uid, doc, tag, remark, period in lines:
            want = remark
            if uid not in marked and remark in (SALES, REFUNDS):
                want = UNDER
            elif uid in marked and period == LAST and doc not in early and remark in ('', UNDER, SALES, REFUNDS):
                want = REFUNDS if tag == 'Refund' else SALES
            self.assertEqual(self.said(uid), want, (doc, tag, remark, period, uid in marked))

    def test_only_an_administrator_switches(self):
        import workspace
        self.assertTrue({'switch-save', 'review-save'} <= workspace.ADMIN); self.assertIn('switch-list', workspace.READ)
        self.refused('listed switches', 'switch-save', name='x', active='1')
        self.assertEqual(self.op('accounts-lists')['switches'], {k: v[1] for k, v in switches.NAMES.items()})


if __name__ == '__main__':
    import unittest
    unittest.main()
