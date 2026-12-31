"""The names of the app and the style of its Overview, and the figures on the cards of the Overview."""
import unittest
from contextlib import closing

import appearance
import look
import offsets
from testkit import App


class Names(App):
    def test_names_for_everybody(self):
        self.assertEqual(look.current(self.home / 'nowhere'), look.USUAL)
        r = self.op('look'); self.assertEqual((r['title'], r['overview'], [s[0] for s in r['styles']]), ('Project 17029', 'cards', ['cards', 'board', 'focus']))
        r = self.op('look-save', title='  Airline   Control ', subtitle='Suspense & more'); self.assertEqual((r['title'], r['subtitle'], r['app'], len(r['history'])), ('Airline Control', 'Suspense & more', look.USUAL['app'], 2))
        r = self.op('look-save', overview='board', title='Airline Control'); self.assertEqual((r['overview'], len(r['history'])), ('board', 3))  # the same name again is no change
        html = look.dress(appearance.page(), look.current(self.home)); self.assertIn('<strong>Airline Control</strong><span>Suspense &amp; more</span>', html); self.assertIn('data-overview="board"', html[:400]); self.assertEqual(self.op('look-save', title='')['title'], 'Project 17029')
        for q, why in ((dict(title='x' * 41), 'at most 40'), (dict(subtitle='<b>'), 'without < and >'), (dict(overview='other'), 'listed styles'), ({}, 'what is to change')): self.refused(why, 'look-save', **q)

    def test_the_page_still_has_what_is_replaced(self):
        html = appearance.page(); self.assertEqual((html.count(look._HEAD), html.count(look._TITLE)), (1, 1))


class Overview(App):
    def test_amounts_documents_and_the_difference(self):
        self.scope('M164'); self.scope('M692')
        for doc, aed, sub, state, branch in (('2858000001', '10.00', 'M164', 'open', 'SLP'), ('2858000001', '-4.00', 'M164', 'open', 'SLP'), ('2858000002', '5.50', 'M692', 'open', 'Receivables'), ('', '100.00', 'M164', 'pending', 'Receivables'), ('', '7.25', 'M692', 'pending', 'SLP')): self.item(doc, aed, sub=sub, state=state, branch=branch, inv='' if doc else 'I1', period='2026-08' if doc else '2026-09')
        with closing(offsets.connect(self.home)) as c, c: c.execute("UPDATE scope SET balance='120.00' WHERE sub='M164'")
        r = self.op('overview'); self.assertEqual((r['amounts'], r['open'], r['pending']), (dict(open=[3, '11.50'], ar=[1, '100.00'], manual=[1, '7.25']), 3, 2)); self.assertEqual(self.op('overview-documents'), dict(documents=2))
        self.assertEqual(r['by_sub'], {'M164': {'2026-08': [2, '6.00'], '2026-09': [1, '100.00']}, 'M692': {'2026-08': [1, '5.50'], '2026-09': [1, '7.25']}}); self.assertEqual(r['ageing'], [['2026-08', 3, '11.50'], ['2026-09', 2, '107.25']])
        self.assertEqual(({x['sub']: x['gap'] for x in r['close']}['M164'], r['post'], r['waiting'], (r['release']['of'], r['release']['month'])), ('14.00', '0.00', 0, (2, r['close'][0]['last'])))


if __name__ == '__main__':
    unittest.main()
