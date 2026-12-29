"""Review comments worked out from final remarks, their links, and where they are shown."""
import json
from contextlib import closing

from openpyxl import load_workbook

import accounts
import dashboard
import pool
import review
import years
from testkit import App, Home, MONTH

OPEN, SALES, REFUNDS, UNDER, NEXT = review.KINDS.values()


class Rules(Home):
    def of(self, *texts):
        with closing(pool.db(self.home)) as c:
            rules = review.Rules(c)
            return [rules.of(t) for t in texts]

    def link(self, *pairs):
        return review.save(self.home, dict(links=json.dumps(pairs)), 'boss')

    def test_the_five_texts_and_what_the_app_sets(self):
        self.assertEqual(self.of(*review.KINDS.values()), list(review.KINDS))
        self.assertEqual(self.of('under  REVIEW', 'Sales – Invoice accounted in subsequent month', 'Open exceptions-Details/action required from GPS/CRT/EKRS'), ['UNDER', 'SALES', 'OPEN'])
        self.assertEqual(self.of('Entry generated, waiting for OF', 'Reviewed entry to be generated', 'Entry posted in OF and cleared', 'Reviewed and cleared in Nov', 'reviewed and cleared in 12/2026'), ['NEXT'] * 5)
        self.assertEqual(self.of('', 'With the bank', 'Reviewed and cleared', 'Not reviewed and cleared in Nov'), ['UNDER'] * 4)

    def test_links_by_text_and_by_start(self):
        self.assertEqual(self.link(['With the bank', 'OPEN'], ['Cleared by %', NEXT])['changed'], 2)
        self.assertEqual(self.of('with the  bank', 'Cleared by RAF', 'Cleared', 'With the bank again'), ['OPEN', 'NEXT', 'UNDER', 'UNDER'])
        self.link(['Cleared by RAF %', 'REFUNDS']); self.assertEqual(self.of('Cleared by RAF in Nov', 'Cleared by LG'), ['REFUNDS', 'NEXT'])  # the longest start counts
        self.link(['Cleared by LG', 'SALES']); self.assertEqual(self.of('Cleared by LG', 'Cleared by LG 2'), ['SALES', 'NEXT'])  # its own link before a start
        self.link(['With the bank', '']); self.assertEqual(self.of('With the bank'), ['UNDER'])
        self.link(['Reviewed and cleared in %', ''], ['Entry generated, waiting for OF', 'UNDER']); self.assertEqual(self.of('Reviewed and cleared in Nov', 'Entry generated, waiting for OF'), ['UNDER', 'UNDER'])
        self.link(['Reviewed and cleared in %', 'NEXT'], ['Entry generated, waiting for OF', 'NEXT'])
        self.assertEqual({r[0] for r in self.sql('SELECT text FROM review_link')}, {'Cleared by %', 'Cleared by RAF %', 'Cleared by LG'})  # as the app has it needs no row
        for pair, why in ((['Under review', 'SALES'], 'a review comment itself'), (['%', 'SALES'], 'Write % once'), (['A % b', 'SALES'], 'Write % once'), (['x', 'Mine'], 'one of the five'), (['', 'SALES'], '1 to 200')):
            with self.assertRaisesRegex(ValueError, why):
                self.link(pair)
        self.assertEqual(self.link(['Cleared by LG', 'SALES'])['changed'], 0)
        with closing(pool.db(self.home)) as c:
            self.assertTrue(c.execute("SELECT count(*) FROM account_audit WHERE what='Review comment'").fetchone()[0] > 5)

    def test_final_remarks_by_their_start_need_not_be_listed(self):
        with closing(pool.db(self.home)) as c:
            self.assertEqual(accounts.canonical(c, ' Reviewed  and cleared in Nov '), 'Reviewed and cleared in Nov')
            with self.assertRaises(accounts.Unlisted) as why:
                accounts.canonical(c, 'Something  else')
            self.assertEqual(why.exception.text, 'Something else')
            with self.assertRaises(accounts.Unlisted):
                accounts.canonical(c, 'Reviewed and cleared in')
        self.scope('M164'); a = self.item('2858000001', '5'); self.save("UPDATE item SET remarks='Reviewed and cleared in Dec' WHERE line_uid=?", a)
        self.assertEqual(accounts.read(self.home)['unlisted'], [])

    def test_a_text_listed_before_is_not_there_twice(self):
        self.save("INSERT INTO remark(key,text,active,place) VALUES('R1','Under  Review',0,9)")
        rows = [r for r in accounts.read(self.home)['remarks'] if review.plain(r['text']) == 'under review']
        self.assertEqual([(r['key'], r['active'], r['fixed']) for r in rows], [('R1', 1, True)])
        with closing(pool.db(self.home)) as c:
            self.assertEqual((accounts.fixed('UNDER', c), accounts.fixed('SALES', c)), ('Under  Review', SALES))
        accounts.remove_remark(self.home, 'R1', 'boss')
        self.assertEqual([r['key'] for r in accounts.read(self.home)['remarks'] if review.plain(r['text']) == 'under review'], ['UNDER'])

    def test_a_changed_text_keeps_its_link_and_the_five_cannot_change(self):
        accounts.add_remarks(self.home, ['With the bank'], 'boss', {'With the bank': 'OPEN'})
        key = next(r['key'] for r in accounts.read(self.home)['remarks'] if r['text'] == 'With the bank')
        accounts.save_remark(self.home, dict(key=key, text='At the bank', rename='1'), 'boss'); self.assertEqual(self.of('At the bank', 'With the bank'), ['OPEN', 'OPEN'])
        accounts.save_remark(self.home, dict(key=key, text='At the bank', review='SALES'), 'boss'); self.assertEqual(self.of('At the bank'), ['SALES'])
        with self.assertRaisesRegex(ValueError, 'one of the five review comments'):
            accounts.save_remark(self.home, dict(key='UNDER', text='Checked'), 'boss')
        accounts.save_remark(self.home, dict(key='UNDER', text=UNDER, place='1'), 'boss')
        accounts.save_remark(self.home, dict(key='WAITING', text='Waiting for the posting'), 'boss'); self.assertEqual(self.of('Waiting for the posting', 'Entry generated, waiting for OF')[0], 'NEXT')


class Shown(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        accounts.add_remarks(self.home, ['With the bank', 'With RAF'], 'boss', {'With RAF': 'OPEN'})
        said = ('', 'With the bank', 'With RAF', OPEN, SALES, 'Reviewed and cleared in Nov', 'Entry generated, waiting for OF', UNDER)
        self.kinds = ('UNDER', 'UNDER', 'OPEN', 'OPEN', 'SALES', 'NEXT', 'NEXT', 'UNDER')
        self.uids = [self.item(f'28580000{n:02d}', str(100 + n)) for n in range(len(said))]
        for uid, text in zip(self.uids, said):
            self.save('UPDATE item SET remarks=? WHERE line_uid=?', text, uid)

    def test_in_the_pool_list_and_as_its_filter(self):
        r = self.op('pool-list', pending='0', sub='M164', page=0, size=25)
        self.assertEqual(r['reviews'], [review.KINDS[k] for k in self.kinds])
        for kind in review.KINDS:
            r = self.op('pool-list', pending='0', sub='M164', page=0, size=25, remark='REVIEW:' + kind)
            self.assertEqual([x[12] for x in r['rows']], [u for u, k in zip(self.uids, self.kinds) if k == kind], kind)
        self.refused('one of the five', 'pool-list', pending='0', sub='', page=0, size=25, remark='REVIEW:X')
        self.assertEqual(self.op('tag-count', sub='M164', remark='REVIEW:OPEN')['lines'], 2)
        line = self.op('annotation-read', uid=self.uids[2]); self.assertEqual((line['review'], line['reviews']['With the bank']), (OPEN, UNDER))
        self.assertEqual(self.op('accounts-lists')['reviews']['With RAF'], OPEN)

    def test_nobody_can_write_it_and_no_download_has_it(self):
        self.op('annotation-save', uid=self.uids[0], version='0', comment='x', review=SALES); self.assertEqual(self.op('annotation-read', uid=self.uids[0])['review'], UNDER)
        self.assertEqual(self.op('notes-paste', text=f'Line ID\tReview comment\n{self.uids[0]}\t{SALES}')['columns'], dict(uid=0))  # a list cannot bring it either
        dest = self.home / 'x.xlsx'; self.picks(dest)
        for op, q in (('export-pool', dict(sub='M164', remark='REVIEW:NEXT')), ('notes-template', dict(sub='M164')), ('report-export', dict(kind='report', view='all')), ('dashboard-export', dict(kind='remark_age', group='review', pick='all')),
                      ('dashboard-export', dict(kind='remarks', group='review', pick='all')), ('dashboard-export', dict(kind='remark_age', group='review', items='1', review='NEXT', title=NEXT, pick='all')), ('tag-template', dict(sub='M164'))):
            self.op(op, **q)
            w = load_workbook(dest); cells = [str(x) for ws in w if ws.title != 'Lists' for row in ws.iter_rows(values_only=True) for x in row if x is not None]; w.close()
            self.assertFalse([x for x in cells if 'review comment' in x.lower()], op)
            self.assertNotIn(NEXT, cells, (op, q))  # no line has this text itself
            if q.get('remark') or q.get('review'):
                self.assertTrue([x for x in cells if 'Reviewed and cleared in Nov' in x], op)

    def test_dashboard_by_review_comment_and_what_is_behind_it(self):
        for by in ('doc', 'line'):
            r = self.op('dashboard', kind='remark_age', group='review', by=by, pick='all'); plain = self.op('dashboard', kind='remark_age', by=by, pick='all')
            self.assertEqual([(x[0], x[2][0], x[4]) for x in r['ages']['rows']], [(OPEN, 2, dict(review='OPEN')), (SALES, 1, dict(review='SALES')), (UNDER, 3, dict(review='UNDER')), (NEXT, 2, dict(review='NEXT'))])
            self.assertEqual({x[0]: sorted(k[0] for k in x[5]) for x in r['ages']['rows']}, {OPEN: sorted([OPEN, 'With RAF']), SALES: [], UNDER: ['(Blank)', UNDER, 'With the bank'], NEXT: ['Entry generated, waiting for OF', 'Reviewed and cleared in Nov']})
            self.assertEqual((r['ages']['total'], r['ages']['ages'], r['total']), (plain['ages']['total'], plain['ages']['ages'], plain['total']))
            kids = [k for x in r['ages']['rows'] for k in (x[5] or [x[:4] + [dict(remark=x[0])]])]
            self.assertEqual(sorted(k[:4] for k in kids), sorted(x[:4] for x in plain['ages']['rows']))
            rows = self.op('dashboard', kind='remarks', group='review', by=by, pick='all')['rows']
            self.assertEqual([(x[0], x[1]['debit'][0], len(x[3])) for x in rows], [(OPEN, 2, 2), (SALES, 1, 0), (UNDER, 3, 3), (NEXT, 2, 2)])
            for row in r['ages']['rows']:
                got = self.op('dashboard-items', kind='remark_age', group='review', by=by, pick='all', review=row[4]['review'])
                self.assertEqual((got['total'], got['aed'], {x[-1] for x in got['rows']}), (row[2][0], row[2][1], {row[0]}))
                for kid in row[5]:
                    got = self.op('dashboard-items', kind='remark_age', group='review', by=by, pick='all', review=row[4]['review'], remark=kid[0]); self.assertEqual((got['total'], got['aed']), tuple(kid[2]))
        self.assertEqual(self.op('dashboard-items', kind='remark_age', by='line', pick='all')['headers'][-1], 'Age')

    def test_many_remarks_of_one_review_comment(self):
        for n in range(20):
            uid = self.item(f'28590000{n:02d}', '1', 'M692'); self.save('UPDATE item SET remarks=? WHERE line_uid=?', f'Reviewed and cleared in {n:02d}', uid)
        r = self.op('dashboard', kind='remark_age', group='review', by='line', pick='some', subs='M692')['ages']['rows']
        self.assertEqual((len(r), len(r[0][5]), r[0][5][-1][0], r[0][5][-1][2][0]), (1, dashboard.REMARKS + 1, dashboard.REST, 6))
        shown = [k[0] for k in r[0][5]][:-1]
        got = self.bridge.call('dashboard-items', dict(kind='remark_age', group='review', by='line', pick='some', subs='M692', review='NEXT', remark=dashboard.REST, but=shown))
        self.assertEqual(got['value']['total'], 6)

    def test_a_month_can_always_be_given(self):
        """"Reviewed and cleared in" and a month is never in the list, and is taken all the same: also when its link was taken away."""
        uid = self.item('2858000900', '4')
        lists = self.op('accounts-lists')
        self.assertEqual(lists['starts'], [['Reviewed and cleared in', NEXT]])
        for v, text in enumerate(('Reviewed and cleared in Dec', 'reviewed and cleared in January 2027')):
            self.op('annotation-save', uid=uid, version=str(v), comment='', remarks=text, notes='')
            self.assertEqual((self.op('annotation-read', uid=uid)['remarks'], self.op('annotation-read', uid=uid)['review']), (text, NEXT))
        self.assertIn('reviewed and cleared in January 2027', self.op('accounts-lists')['used'])
        self.assertNotIn('reviewed and cleared in January 2027', [t for t, _ in self.op('accounts-read')['unlisted']])
        self.op('review-save', links=json.dumps([['Reviewed and cleared in %', '']]))
        self.op('annotation-save', uid=uid, version='2', comment='', remarks='Reviewed and cleared in Feb', notes='')
        self.assertEqual((self.op('annotation-read', uid=uid)['review'], self.op('accounts-lists')['starts']), (UNDER, [['Reviewed and cleared in', UNDER]]))
        self.refused('not in the list of final remarks', 'annotation-save', uid=uid, version='3', comment='', remarks='Something in Feb', notes='')

    def test_who_may_change_links(self):
        self.op('review-save', links=json.dumps([['With the bank', 'SALES']])); self.assertEqual(self.op('accounts-read')['review']['kinds'][0], ['OPEN', OPEN])
        rows = {r['text']: (r['kind'], r['link'], r['lines']) for r in self.op('accounts-read')['review']['rows']}
        self.assertEqual((rows['With the bank'], rows[UNDER], rows['Reviewed and cleared in Nov'][:2]), (('SALES', 'Linked', 1), ('UNDER', 'Fixed', 1), ('NEXT', 'Starts like "Reviewed and cleared in %"')))


if __name__ == '__main__':
    import unittest
    unittest.main()
