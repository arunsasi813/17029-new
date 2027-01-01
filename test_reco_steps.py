"""Reconciliation in steps: what each step takes, in which order, parts of the lines, whose order counts, and who may change it."""
import itertools
import json
import random
import unittest
from contextlib import closing
from decimal import Decimal as D

import features
import offsets
import reco_check
import reco_steps as rs
import reopen
import workspace
from testkit import App, Home

ANA, BOB = 'corp\\ana', 'corp\\bob'


def on(*names, rule='tol'):
    return [[n, 1, rule] for n in names]


class Parts(unittest.TestCase):
    def test_against_trying_everything(self):
        rnd = random.Random(3)
        for t in range(600):
            both, tol = (('Sale', 'Other') if t % 2 else None), rnd.choice((0, 0, 1, 3))
            lines = [(i, rnd.choice((-1, 1)) * rnd.randint(1, 12), rnd.choice(('Sale', 'Other')) if both else 'Sale') for i in range(rnd.randint(2, 8))]
            fits = lambda x: abs(sum(y[1] for y in x)) <= tol and min(y[1] for y in x) < 0 < max(y[1] for y in x) and (not both or len({y[2] for y in x}) == 2)
            least = next((n for n in range(2, len(lines) + 1) for x in itertools.combinations(lines, n) if fits(x)), 0); found = rs.part(lines, tol, both)
            self.assertEqual((len(found), not found or fits(found)), (least, True), (lines, tol, both))
            out, _ = rs.parts(lines, tol, both); gone = [y[0] for x in out for y in x]; self.assertEqual(len(gone), len(set(gone))); self.assertTrue(all(map(fits, out)))
            rest = [x for x in lines if x[0] not in gone]; self.assertFalse([1 for n in range(2, len(rest) + 1) for x in itertools.combinations(rest, n) if fits(x)], (lines, out))

    def test_the_oldest_and_the_fewest(self):
        S = lambda *v: [(i, x, 'Sale') for i, x in enumerate(v)]; ids = lambda out: [[x[0] for x in g] for g in out]
        self.assertEqual(ids(rs.parts(S(5, 5, -5, 3), 0)[0]), [[0, 2]]); self.assertEqual(ids(rs.parts(S(7, 3, 10, -10, -10), 0)[0]), [[2, 3], [0, 1, 4]]); self.assertEqual(ids(rs.parts(S(100, -101, -100), 1)[0]), [[0, 2]])
        many = S(*([1000] * 3000 + [-1000] * 2999)); out, cut = rs.parts(many, 1); self.assertEqual((len(out), cut), (2999, False)); self.assertTrue(rs.parts(S(*(3 ** (i % 12) * (1 if i % 5 else -7) for i in range(200))), 0)[1])


class Steps(Home):
    def setUp(self):
        super().setUp(); self.scope('M164')

    def put(self, doc, *lines):
        """Lines of a document: 's10' is a Sale of 10.00, 'r-5' a Refund of -5.00, 'o3' one of Others, 'x3' one without a type."""
        kind = dict(s=dict(tag='Sale'), r=dict(tag='Refund'), o=dict(tag='', branch='Spreadsheet'), x=dict(tag='', branch='SLP'))
        return [self.item(doc, x[1:], **kind[x[0]]) for x in lines]

    def go(self, steps, tol='0.01', basis='document', mode='exchange', **more):
        kept = reco_check.steps(self.home, 'M164', tol, mode, basis, steps); self.addCleanup(kept.close); self.figures = kept.stats
        return rs.run(self.home, 'M164', tol, mode, basis, steps, kept.stats['proof'])

    def groups(self):
        """{document: [(step as it is written, amounts of its lines)]} of what was offset."""
        out = {}
        with closing(offsets.connect(self.home)) as c:
            for g in c.execute('SELECT * FROM offset_group ORDER BY rowid').fetchall():
                out.setdefault(g['doc'], []).append((g['reason'].split(': ')[-1], sorted(D(r[0]) for r in c.execute('SELECT aed FROM item WHERE reco_group=? AND state=\'offset\'', (g['id'],)))))
        return out

    def total(self): return sum((D(r[0]) for r in self.sql("SELECT aed FROM item WHERE state='open'")), D(0))

    def test_each_step_takes_its_lines(self):
        for doc, lines in (('1', ('s10', 's-10')), ('2', ('r-4', 'r4')), ('3', ('s8', 'o-8')), ('4', ('r-9', 'o9')), ('5', ('o2', 'o-2')), ('6', ('s7', 'r-7')), ('7', ('x3', 'x-3')), ('8', ('s5', 's5'))): self.put(doc, *lines)
        before, r = self.total(), self.go(rs.USUAL); self.assertEqual((r['auto'], r['moved'], r['difference'], self.total()), (5, 10, '0.00', before))
        self.assertEqual({k: v[0][0] for k, v in self.groups().items()}, {'1': 'Sale with Sale', '2': 'Refund with Refund', '3': 'Sale with Others', '4': 'Refund with Others', '5': 'Others with Others'})
        self.assertEqual(r['steps'], [['ss', 1, 2], ['rr', 1, 2], ['so', 1, 2], ['ro', 1, 2], ['oo', 1, 2]]); self.assertEqual({w[0]: w[1] for w in self.figures['why']}, {reco_check.WHY['one']: 1, reco_check.WHY['off']: 2})
        self.go(on('all', rule='zero')); self.assertEqual({k: self.groups()[k][0][0] for k in '67'}, dict.fromkeys('67', rs.STEPS['all'][0])); self.assertEqual(self.total(), D('10.00'))

    def test_the_order_decides(self):
        """One line of Others fits the Sale and the Refund: whichever step comes first takes it."""
        for first, kind in ((('so', 'ro'), 's'), (('ro', 'so'), 'r')):
            doc = f'D{kind}'; self.put(doc, 's6', 'r6', 'o-6'); self.go(on(*first)); self.assertEqual(self.groups()[doc], [(rs.STEPS[first[0]][0], [D(-6), D(6)])]); self.assertEqual(self.sql("SELECT tag FROM item WHERE doc=? AND state='open'", doc), [('Refund' if kind == 's' else 'Sale',)])

    def test_parts_of_the_lines(self):
        self.put('1', 's10', 's-10', 's3'); self.put('2', 's6', 's4', 's-10', 's1'); self.put('3', 's12', 'o-5', 'o-7', 'o-1'); self.put('4', 'r2', 'r-2.01', 'r9')
        self.assertEqual(self.go(on('ss', 'rr', 'so'))['auto'], 0); self.assertIn(reco_check.WHY['tolerance'], [w[0] for w in self.figures['why']])
        r = self.go([*on('ss+', 'so+', rule='zero'), ['rr+', 1, 'tol']]); g = self.groups(); self.assertEqual((r['auto'], r['difference']), (4, '-0.01'))
        self.assertEqual([g[k][0][1] for k in '1234'], [[D(-10), D(10)], [D(-10), D(4), D(6)], [D(-7), D(-5), D(12)], [D('-2.01'), D(2)]]); self.assertEqual(self.sql("SELECT aed,branch FROM item WHERE state='open' ORDER BY id"), [('3.00', 'SLP'), ('1.00', 'SLP'), ('-1.00', 'Spreadsheet'), ('9.00', 'SLP'), ('-0.01', 'Exchange Impact')])

    def test_rules_tolerance_and_treatment(self):
        self.put('1', 's10', 's-9.50'); self.assertEqual(self.go(on('ss'), '0.10')['auto'], 0); self.assertEqual(self.go(on('ss', rule='zero'), '1')['auto'], 0); before = self.total()
        r = self.go(on('ss'), '1', mode='no-line'); self.assertEqual((r['auto'], r['difference'], r['unrepresented'], self.total()), (1, '0.50', '0.50', before - D('0.50')))
        for bad, why in ((dict(tol='-1'), 'nonnegative'), (dict(mode='x'), 'treatment'), (dict(basis='conjunction'), 'matched by'), (dict(steps=[['ss', 0, 'tol']]), 'at least one'), (dict(steps=[['zz', 1, 'tol']]), 'not known'), (dict(steps=on('ss', 'ss')), 'there twice'), (dict(steps='x'), 'could not be read')):
            with self.assertRaisesRegex(ValueError, why): self.go(**dict(dict(steps=on('ss')), **bad))

    def test_nothing_after_a_change_and_it_can_be_reopened(self):
        self.put('1', 's10', 's-10'); kept = reco_check.steps(self.home, 'M164', '0', 'exchange', 'document', on('ss')); self.addCleanup(kept.close); self.assertEqual(self.groups(), {}); self.put('2', 's1', 's-1')
        for proof in (kept.stats['proof'], ''):
            with self.assertRaisesRegex(ValueError, 'changed since the check'): rs.run(self.home, 'M164', '0', 'exchange', 'document', on('ss'), proof)
        r = self.go(on('ss')); p = reopen.reopen(self.home, [r['code']], 'me')['proof']; reopen.reopen(self.home, [r['code']], 'me', proof=p, reason='Wrong'); self.assertEqual(len(self.sql("SELECT 1 FROM item WHERE state='open'")), 4)
        self.assertEqual(self.go(on('ss'))['auto'], 2)

    def test_by_original_ticket_and_lines_of_an_entry(self):
        self.item('1761234567890', '9', tag='Sale'); self.item('1234567890', '-9', tag='Sale'); self.assertEqual(self.go(on('ss'))['auto'], 1)  # with and without the airline code
        a = self.put('5', 's4', 's-4'); self.save("INSERT INTO entry(id,sub,month,remark,comment,docs,lines,debit,actor,payload) VALUES('E4K7P','M164','2026-10','','',1,1,'4','x',x'')"); self.save("INSERT INTO item_account(line_uid,account,entry,actor) VALUES(?,'RAF','E4K7P','x')", a[0])
        self.assertEqual(self.go(on(*rs.STEPS))['auto'], 0)


class Orders(Home):
    def test_whose_order_counts(self):
        both, mine = (True, True), (True, False); save = lambda who, may, **q: rs.save(self.home, dict(q, steps=json.dumps(q['steps']) if q.get('steps') else ''), who, may)
        self.assertEqual(rs.read(self.home, ANA, mine)['steps'], rs.USUAL); r = save(ANA, mine, steps=on('oo', 'ss')); self.assertEqual((r['mine'], r['steps'][:3], len(r['steps'])), (True, [['oo', 1, 'tol'], ['ss', 1, 'tol'], ['rr', 0, 'tol']], 11)); self.assertFalse(rs.read(self.home, BOB, mine)['mine'])
        with self.assertRaisesRegex(ValueError, 'Only an administrator'): save(ANA, mine, steps=on('ss'), **{'for': 'all'})
        with self.assertRaisesRegex(ValueError, 'switched off for you'): save(BOB, (False, False), steps=on('ss'))
        with self.assertRaisesRegex(ValueError, 'at least one'): save(ANA, mine, steps=[['ss', 0, 'tol']])
        save('boss', both, steps=on('all', 'ss'), **{'for': 'all'}); self.assertEqual([rs.read(self.home, w, mine)['steps'][0][0] for w in (ANA, BOB, 'other\\ANA')], ['oo', 'all', 'oo']); self.assertEqual(save(ANA, mine)['steps'][0][0], 'all'); self.assertEqual(save('boss', both, **{'for': 'all'})['steps'], rs.USUAL)
        q = dict(steps=json.dumps(on('rr'))); self.assertEqual(rs.asked(self.home, q, ANA, mine)[0][0], 'rr'); self.assertEqual(rs.asked(self.home, {}, BOB, (False, False)), rs.USUAL); self.assertEqual(rs.asked(self.home, dict(steps=json.dumps(rs.USUAL)), BOB, (False, False)), rs.USUAL)
        with self.assertRaisesRegex(ValueError, 'Run the steps as they are'): rs.asked(self.home, q, BOB, (False, False))


class Screen(App):
    def level(self, level, subs='*'):
        with closing(workspace.connect(self.home, workspace.account())) as c, c: c.execute('UPDATE access_group SET level=?,subs=? WHERE name=(SELECT group_name FROM access_user WHERE account=?)', (level, subs, workspace.account()))

    def rule(self, part, value, scope='everyone', name=''):
        with closing(workspace.connect(self.home, workspace.account())) as c, c: features.change(c, scope, name, {part: value})

    def test_through_the_app_and_who_may(self):
        self.scope('M164'); self.item('1', '5', tag='Sale'); self.item('1', '-5', tag='Sale'); q = dict(sub='M164', tolerance='0.01', mode='exchange'); self.assertTrue(self.op('reco-steps')['all']); self.op('reco-steps-save', steps=json.dumps(on('rr', 'ss')), **{'for': 'all'})
        r = self.op('reco-steps-check', **q); self.assertEqual((r['done']['documents'], [x[0] for x in r['took']]), (1, ['rr', 'ss'])); self.picks(self.home / 'c.xlsx'); self.op('reco-check-export', proof=r['proof']); self.assertEqual(self.op('reco-steps-run', **q, proof=r['proof'])['auto'], 1)
        self.level('operator', 'M164'); x = self.op('reco-steps'); self.assertEqual((x['own'], x['all']), (True, False)); self.refused('until one of them gives it', 'reco-steps-save', steps=json.dumps(on('ss')), **{'for': 'all'}); self.op('reco-steps-save', steps=json.dumps(on('ss')))
        group = workspace.permissions(self.home, workspace.account())['name']; self.rule('reco.orders', True, 'group', group); self.assertTrue(self.op('reco-steps')['all']); self.op('reco-steps-save', steps=json.dumps(on('ss')), **{'for': 'all'}); self.rule('reco.orders', False, 'group', group); self.assertFalse(self.op('reco-steps')['all'])
        self.rule('reco.order', False); self.refused('switched off', 'reco-steps-save', steps=json.dumps(on('rr'))); self.refused('as they are', 'reco-steps-check', **q, steps=json.dumps(on('rr'))); self.op('reco-steps-check', **q)
        self.rule('reco.steps', False); self.refused('switched off', 'reco-steps-check', **q); self.rule('reco.steps', True); self.level('viewer'); self.assertEqual([self.op('reco-steps')[k] for k in ('own', 'all')], [False, False]); self.refused('read-only', 'reco-steps-check', **q)


if __name__ == '__main__':
    unittest.main()
