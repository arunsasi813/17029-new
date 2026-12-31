import unittest
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import reopen
import operations as op
import pool
import reports
import workspace


class ManualImpact(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.home = Path(tmp.name)
        self.actor = workspace.account()
        with closing(workspace.connect(self.home, self.actor)):
            pass
        source = self.home / 'opening.csv'
        lines = [('A', '100'), ('B', '-99.40'), ('C', '50'), ('D', '-49.75'), ('E', '10'), ('F', '-10')]
        source.write_text(','.join(pool.OPEN) + '\n' + ''.join(f'{d},,OF{d},AED,{v},{v},SLP\n' for d, v in lines))
        pool.opening(self.home, 'M164', '2026-08', '0.85', source)
        with closing(pool.db(self.home)) as c:
            self.uid = {r['doc']: r['line_uid'] for r in c.execute('SELECT doc,line_uid FROM item')}

    def reco(self, docs, tol=None):
        ids = [self.uid[d] for d in docs]
        preview = op.check(self.home, 'M164', ids, tol=tol)
        return op.check(self.home, 'M164', ids, token=preview['proof'], reason='Reviewed', tol=tol)

    def impact_lines(self):
        with closing(pool.db(self.home)) as c:
            return [tuple(r) for r in c.execute("SELECT aed,filename,state FROM item WHERE branch='Exchange Impact' ORDER BY id")]

    def test_tolerance_limited_by_admin_maximum(self):
        ids = [self.uid['A'], self.uid['B']]
        with self.assertRaisesRegex(ValueError, 'at most AED 0.01'):
            op.check(self.home, 'M164', ids)  # blank tolerance means AED 0.01
        self.assertEqual(op.check(self.home, 'M164', ids, tol='0.60')['net'], '0.60')
        with self.assertRaisesRegex(ValueError, 'at most AED 1.00'):
            op.check(self.home, 'M164', ids, tol='1.50')
        with self.assertRaisesRegex(ValueError, 'at most 2 decimals'):
            op.check(self.home, 'M164', ids, tol='0.605')
        with self.assertRaisesRegex(ValueError, 'reason'):
            op.save_maximum(self.home, '0.50', '', self.actor)
        op.save_maximum(self.home, '0.50', 'Policy for small differences', self.actor)
        info = op.tolerance_info(self.home)
        self.assertEqual((info['maximum'], info['history'][0][1:]), ('0.50', ['0.50', self.actor, 'Policy for small differences']))
        x = op.check(self.home, 'M164', ids, tol='0.60'); self.assertEqual((x['over'], x['maximum'], 'proof' in x), (True, '0.50', False))  # an administrator can allow this case (limits.py)
        with self.assertRaisesRegex(ValueError, 'at most AED 0.50'):
            op.check(self.home, 'M164', [self.uid['C'], self.uid['D']], tol='0.60')
        # A preview with one tolerance cannot be committed with another.
        p = op.check(self.home, 'M164', [self.uid['C'], self.uid['D']], tol='0.25')
        with self.assertRaisesRegex(ValueError, 'Preview again'):
            op.check(self.home, 'M164', [self.uid['C'], self.uid['D']], token=p['proof'], reason='x', tol='0.30')

    def test_differences_wait_and_post_as_one_line(self):
        first = self.reco('AB', '0.60'); second = self.reco('CD', '0.25'); even = self.reco('EF')
        self.assertEqual((first['waiting'], second['waiting'], even['waiting']), (True, True, False))
        self.assertEqual(self.impact_lines(), [])  # nothing posted per reconciliation
        waiting = op.impacts(self.home, 'M164')
        self.assertEqual(([r[0] for r in waiting['rows']], waiting['total']), ([first['code'], second['code']], '0.85'))
        summary = reports.summary(self.home, 'M164')['summary'][0]
        self.assertEqual(summary[8:], ['0.85', '0.00'])  # waiting, unexplained
        with self.assertRaisesRegex(ValueError, 'Refresh'):
            op.post_impacts(self.home, 'M164', [first['code'], 'NOPE'], 'Month end')
        posted = op.post_impacts(self.home, 'M164', [first['code']], 'Month end')
        self.assertEqual((posted['count'], posted['amount']), (1, '0.60'))
        self.assertEqual(self.impact_lines(), [('0.60', 'Manual impact ' + posted['code'], 'open')])
        self.assertEqual([r[0] for r in op.impacts(self.home, 'M164')['rows']], [second['code']])
        self.assertEqual(op.impacts(self.home, 'M164')['posted'][0][:5], [posted['code'], '2026-08', date.today().isoformat(), 1, '0.60'])
        rest = op.post_impacts(self.home, 'M164', None, 'Month end')  # all that wait
        self.assertEqual(rest['amount'], '0.25')
        self.assertEqual(reports.summary(self.home, 'M164')['summary'][0][8:], ['0.00', '0.00'])
        with self.assertRaisesRegex(ValueError, 'No manual reco differences'):
            op.post_impacts(self.home, 'M164', None, 'Again')
        with self.assertRaisesRegex(ValueError, 'outside your assignments'):
            op.post_impacts(self.home, 'M164', None, 'x', {'M692'})

    def test_reopening_cancels_a_waiting_difference(self):
        first = self.reco('AB', '0.60'); second = self.reco('CD', '0.25')
        r = reopen.reopen(self.home, f'{second["code"]}/G001', self.actor)
        self.assertEqual((Decimal(r['impact']), r['rows'][0][6]), (0, 'The waiting impact is cancelled'))
        reopen.reopen(self.home, f'{second["code"]}/G001', self.actor, None, r['proof'], 'Wrong match')
        self.assertEqual(self.impact_lines(), [])
        self.assertEqual([x[0] for x in op.impacts(self.home, 'M164')['rows']], [first['code']])
        # Once posted, a reversal needs its own reversing line.
        op.post_impacts(self.home, 'M164', None, 'Month end')
        r = reopen.reopen(self.home, f'{first["code"]}/G001', self.actor)
        self.assertEqual((r['impact'], r['rows'][0][6]), ('-0.60', 'A reversing Exchange Impact line is added'))
        reopen.reopen(self.home, f'{first["code"]}/G001', self.actor, None, r['proof'], 'Wrong match')
        self.assertEqual([x[0] for x in self.impact_lines()], ['0.60', '-0.60'])

    def test_permissions(self):
        viewer = dict(level='viewer', subs='*', release=0, upload=0, name='v')
        user = dict(level='user', subs='M164', release=0, upload=0, name='u')
        workspace.authorize(viewer, 'manual-impact-list', {}); workspace.authorize(viewer, 'manual-tolerance', {})
        with self.assertRaisesRegex(ValueError, 'read-only'):
            workspace.authorize(viewer, 'manual-impact-post', {'sub': 'M164'})
        workspace.authorize(user, 'manual-impact-post', {'sub': 'M164'})
        with self.assertRaisesRegex(ValueError, 'assigned'):
            workspace.authorize(user, 'manual-impact-post', {'sub': 'M692'})
        with self.assertRaisesRegex(ValueError, 'administrator'):
            workspace.authorize(user, 'manual-tolerance-save', {})


class BridgeRoute(unittest.TestCase):
    """The page sends lists joined with commas; the bridge must turn them back into lists."""
    def test_manual_flow_through_the_bridge(self):
        import desktop
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); home = Path(tmp.name)
        b = desktop.Bridge(home); self.addCleanup(b._close)
        with closing(pool.db(home)) as c, c:
            c.execute('INSERT INTO scope VALUES(?,?,?,?)', ('M164', '2026-09', 1, '0'))
            for doc, v in [('A', '100'), ('B', '-99.95')]:
                pool.insert(c, 'M164', '2026-09', 'SLP', doc, '', '', 'AED', v, v, 'x', 1, 'open', tag='Sale')
            ids = ','.join(r[0] for r in c.execute('SELECT line_uid FROM item ORDER BY id'))
        def run(op, q):
            r = b.call(op, q); self.assertTrue(r['ok'], r)
            v = r['value']
            if isinstance(v, dict) and set(v) == {'id'}:
                for _ in range(400):
                    j = b.call('job', {'id': v['id']}); self.assertTrue(j['ok'], j); j = j['value']
                    if j['state'] != 'running':
                        return j['result']
                    import time; time.sleep(0.05)
                self.fail('job did not finish')
            return v
        preview = run('manual-preview', {'sub': 'M164', 'ids': ids, 'tolerance': '0.05'})
        done = run('manual-commit', {'sub': 'M164', 'ids': ids, 'tolerance': '0.05', 'proof': preview['proof'], 'reason': 'Reviewed'})
        self.assertTrue(done['waiting'])
        listing = run('manual-impact-list', {'sub': 'M164'})
        self.assertEqual(listing['total'], '0.05')
        posted = run('manual-impact-post', {'sub': 'M164', 'codes': listing['rows'][0][0], 'reason': 'Month end'})
        self.assertEqual(posted['amount'], '0.05')
        self.assertEqual(run('manual-tolerance', {})['maximum'], '1.00')
        self.assertIn('AED 0.75', run('manual-tolerance-save', {'maximum': '0.75', 'reason': 'Policy'}))


if __name__ == '__main__':
    unittest.main()
