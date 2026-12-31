"""Issue groups at work: their lines locked, reconciled among themselves, and commented on together."""
import json
import unittest
from contextlib import closing
from decimal import Decimal as D

import closed
import dashboard
import issue_groups
import issue_work
import offsets
import operations
import reco_check
import split
import suggest
from testkit import App, Home

ANA = 'ana'


class Work(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164'); self.scope('M692')
        # Two documents that net, one line that does not, and the same document in another subnominal
        self.a, self.b, self.c, self.d, self.e = (self.item(doc, aed, period='2026-08', tag=tag, sub=sub) for doc, aed, tag, sub in (('2858000001', '10.00', 'Sale', 'M164'), ('2858000001', '-10.00', 'Sale', 'M164'), ('2858000002', '7.00', 'Sale', 'M164'), ('2858000003', '20.00', 'Sale', 'M164'), ('2858000003', '-20.00', 'Sale', 'M164')))
        self.f = self.item('2858000001', '5.00', sub='M692', period='2026-08')
        self.g = issue_groups.save(self.home, dict(title='Bank dispute'), ANA)['id']
        issue_groups.add(self.home, self.g, dict(uids=f'{self.a},{self.b},{self.c}'), ANA)

    def run_reco(self):
        return offsets.generate(self.home, 'M164', '0.01', 'exchange', 'document')

    def states(self):
        with closing(offsets.connect(self.home)) as c, closed.Closed(self.home, c) as files: files.find(); return {r[0]: r[1] for r in c.execute('SELECT line_uid,state FROM item')}

    def test_the_reconciliation_leaves_locked_lines_alone(self):
        for doc in ('2858000007', '2858000008'): self.item(doc, '5.00', period='2026-08'); self.item(doc, '-4.99', period='2026-08')
        issue_groups.add(self.home, self.g, dict(text='2858000008'), ANA); issue_work.lock(self.home, self.g, 'auto', ANA); self.assertEqual(reco_check.run(self.home, 'M164', '0.01', 'exchange').stats['locked'], 5); found = suggest.find(self.home, 'M164', '0.01', 'doc'); self.addCleanup(found.close)
        with closing(found.open()) as k: self.assertEqual([r[0] for r in k.execute('SELECT doc FROM grp')], ['2858000007'])
        self.run_reco(); s = self.states(); self.assertEqual((s[self.a], s[self.b], s[self.d]), ('open', 'open', 'offset'))
        self.assertIn('proof', operations.check(self.home, 'M164', [self.a, self.b]))  # by hand it still goes
        issue_work.lock(self.home, self.g, '', ANA); self.run_reco(); self.assertEqual(self.states()[self.a], 'offset')

    def test_manual_reco_only_within_the_group(self):
        issue_work.lock(self.home, self.g, 'all', ANA)
        with self.assertRaisesRegex(ValueError, '2 of the lines are locked in IG0001'): operations.check(self.home, 'M164', [self.a, self.b])
        with self.assertRaisesRegex(ValueError, 'not in IG0001'): operations.check(self.home, 'M164', [self.d, self.e], issue=self.g)
        r = operations.search(self.home, dict(sub='M164')); marks = dict(zip([x[0] for x in r['rows']], r['marks'])); self.assertEqual((marks[self.a], marks[self.d]), (('locked', 'Locked in IG0001', 'IG0001'), None)); self.assertEqual(sorted(operations.search(self.home, dict(sub='M164', selection='all-filtered'))['ids']), sorted([self.d, self.e]))
        r = operations.search(self.home, dict(sub='M164', issue=self.g)); self.assertEqual((r['total'], set(r['marks'])), (3, {None}))
        p = operations.check(self.home, 'M164', [self.a, self.b], issue=self.g); operations.check(self.home, 'M164', [self.a, self.b], None, p['proof'], 'agreed', None, self.g); self.assertEqual(self.states()[self.a], 'offset')

    def test_what_nets_within_the_group(self):
        issue_groups.add(self.home, self.g, dict(uids=f'{self.f}'), ANA); x = self.item('2858000009', '-6.50', period='2026-08'); issue_groups.add(self.home, self.g, dict(uids=x), ANA); issue_work.lock(self.home, self.g, 'all', ANA)
        r = issue_work.sets(self.home, self.g); self.assertEqual((r['rows'], r['left'], r['open']), ([['M164', '2858000001', 2, '0.00']], 3, 5)); r = issue_work.sets(self.home, self.g, '1'); self.assertEqual(r['rows'], [['M164', '2858000001', 2, '0.00'], ['M164', 'All other open lines of the group', 2, '0.50']])
        done = issue_work.take(self.home, self.g, [*r['uids'], [self.d, self.e]], '1', 'agreed'); self.assertEqual((done['done'], done['waiting'], [x[:2] for x in done['left']]), (2, '0.50', [['M164', 2]])); self.assertEqual({self.states()[u] for u in (self.a, self.b, self.c, x)}, {'offset'})
        d = issue_groups.detail(self.home, dict(id=self.g)); self.assertEqual((d['lock']['mode'], d['open'], len(d['cases'])), ('all', 1, 2)); self.assertIn('Reconciled within the group: 2 sets', d['notes'][0]['text'])

    def test_later_lines_parts_and_closing(self):
        issue_groups.add(self.home, self.g, dict(text='2858000003'), ANA); issue_work.lock(self.home, self.g, 'all', ANA); late = self.item('176-2858000003', '1.00', period='2026-09'); r = split.split(self.home, self.c, [dict(aed='3'), dict(aed='4')], 'x', ANA)
        with closing(offsets.connect(self.home)) as c: locked = {row[0] for row in c.execute(f"SELECT line_uid FROM item WHERE state='open' AND {issue_work.sql(c)}")}
        self.assertEqual(locked, {self.a, self.b, self.d, self.e, late, *r['parts']}); issue_groups.close(self.home, self.g, 'closed', '', ANA)
        with closing(offsets.connect(self.home)) as c: self.assertEqual(issue_work.sql(c), '0')
        with self.assertRaisesRegex(ValueError, 'closed group'): issue_work.lock(self.home, self.g, 'auto', ANA)

    def test_the_dashboard_does_not_call_locked_lines_ready(self):
        ready = lambda: dashboard.ready_list(self.home)['rows']; before = json.dumps(ready(), default=str); issue_work.lock(self.home, self.g, 'auto', ANA); self.assertNotEqual(json.dumps(ready(), default=str), before)

    def test_one_text_for_many_lines(self):
        texts = lambda: {u: (cm, r) for u, cm, r in self.sql("SELECT line_uid,comment,remarks FROM item")}
        r = issue_work.text(self.home, self.g, None, dict(comment='with the bank', remarks='Reviewed and cleared in Dec')); self.assertEqual((r['lines'], r['left']), (3, 0)); t = texts(); self.assertEqual((t[self.a], t[self.c], t[self.d]), (('with the bank', 'Reviewed and cleared in Dec'), ('with the bank', 'Reviewed and cleared in Dec'), ('', '')))
        self.assertEqual(issue_work.text(self.home, self.g, [self.a, self.d], dict(comment='answered', how='append'))['lines'], 1); self.assertIn('answered', texts()[self.a][0]); self.assertIn('with the bank', texts()[self.a][0]); self.assertEqual(issue_work.text(self.home, self.g, [self.b], dict(comment='[CLEAR]'))['lines'], 1); self.assertEqual(texts()[self.b][0], '')
        for uids, q, why in ((None, {}, 'Enter a comment'), ([self.d], dict(comment='x'), 'ticked'), (None, dict(comment='x', how='z'), 'what happens'), (None, dict(remarks='No such remark'), 'not in the list')):
            with self.assertRaisesRegex(ValueError, why): issue_work.text(self.home, self.g, uids, q)
        self.assertEqual(issue_work.subs(self.home, self.g), ['M164'])


class Screen(App):
    def test_through_the_app(self):
        self.scope('M164'); a, b = self.item('1', '10.00', period='2026-08'), self.item('1', '-10.00', period='2026-08'); g = self.op('issue-save', title='Test')['id']; self.op('issue-add', id=g, uids=f'{a},{b}')
        self.assertEqual(self.op('issue-lock', id=g, mode='all')['mode'], 'all'); r = self.bridge.call('manual-preview', dict(sub='M164', ids=[a, b], tolerance='')); self.assertIn('locked in IG', r['error']); self.assertEqual(self.op('issue-text', id=g, all='1', comment='x')['lines'], 2)
        s = self.op('issue-sets', id=g); self.assertEqual(self.op('issue-take', id=g, sets=json.dumps(s['uids']), reason='x')['done'], 1); self.assertEqual(sum(D(r[0]) for r in self.sql("SELECT aed FROM item WHERE state='open'")), 0)


if __name__ == '__main__':
    unittest.main()
