"""The app with financial years: closing, looking at a closed year, Document 360 over the years, and two PCs on a shared folder."""
import json
import os
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import datastore
import desktop
import offsets
import pool
import replica
import shared_mode
import sides
import tickets
import year_ops
import years
from testkit import App

END = '2027-03'
CLOSE = dict(confirm='CLOSE 2026-27', reason='audited', registers='{"Reissue":"1"}')


def fill(b):
    """Two subnominals at the end of March 2027, a reconciliation, a reissue file of June and one of March."""
    home = b._home
    with closing(pool.db(home)) as c, c:
        for sub in ('M164', 'M205'):
            c.execute("INSERT INTO scope VALUES(?,?,1,'0')", (sub, END))
        put = lambda sub, period, doc, aed, state='open': pool.insert(c, sub, period, 'SLP', doc, '', '', 'AED', aed, aed, 'x', 1, state, tag='Sale')
        for x in ('2858000003', '100'), ('2858000003', '-100'), ('2858000001', '70'):
            put('M164', '2026-06', *x)
        put('M205', '2026-08', '2858000009', '5')


class Base(App):
    def setUp(self):
        super().setUp()
        self.addCleanup(datastore._earlier.clear)
        self.addCleanup(datastore._staff.clear)
        self.addCleanup(datastore.share_with, None)
        self.pages = []
        self.bridge._window = mock.Mock(load_html=lambda html: self.pages.append(html))

    def upload(self, month, old, new):
        f = self.home / f'r{month}.csv'
        f.write_text(f'ORIGINAL TICKET,REISSUED TICKET\n{old},{new}\n')
        tickets.upload(self.bridge._home, f, month, 'ana')

    def prepare(self):
        fill(self.bridge)
        self.op('reco-generate', sub='M164', tolerance='0', mode='no-line')
        self.upload('2026-06', '2858000000', '2858000001'); self.upload(END, '2858000008', '2858000009')
        self.op('year-setup', year='2026-27', reason='start')
        self.op('balance-paste', text='M164\t70\nM205\t5', kind='year')


class OnePC(Base):
    def test_closing_and_looking_back(self):
        self.assertEqual(self.op('year-list')['years'][0]['current'], True)
        self.prepare()
        s = self.op('year-status')
        self.assertEqual((s['year'], s['ready'], s['months']['Reissue']), ('2026-27', True, [['2026-06', 1, 1, 0], [END, 1, 1, 0]]))
        self.refused('Type CLOSE', 'year-close', **dict(CLOSE, confirm='x'))
        self.assertEqual(self.op('year-close', **CLOSE)['year'], '2027-28')
        self.assertEqual(self.bridge._home, self.home / 'FY2027-28')
        r = self.op('year-list')
        self.assertEqual(([(y['fy'], y['current']) for y in r['years']], r['now'], r['shown'], r['mark']), ([('2027-28', True), ('2026-27', False)], '2027-28', '2027-28', 'FY2027-28'))
        # The page of the closed year reads, and changes nothing.
        self.assertEqual((self.op('reco-offsets')['total'], self.op('reco-offsets', fy='2026-27')['total']), (0, 1))
        self.assertEqual(self.op('pool-list', fy='2026-27')['total'], self.op('pool-list')['total'])
        uid = self.op('pool-list')['rows'][0][12]
        for op, q in (('annotation-save', dict(uid=uid, version='0', comment='x', remarks='', notes='')), ('reco-generate', dict(sub='M164', tolerance='0', mode='no-line')), ('custom-save', dict(name='a', definition='{}')),
                      ('files-pick', dict(role='LG')), ('restore-pick', {}), ('balance-save', dict(items='[]'))):
            self.refused('FY 2026-27 is closed. It can be looked at', op, fy='2026-27', **q)
        self.op('annotation-save', uid=uid, version='0', comment='x', remarks='', notes='', fy='2027-28')
        self.op('settings-status', fy='2026-27'); self.op('storage-status', fy='2026-27'); self.op('archive-list', fy='2026-27')
        self.assertIsNone(self.op('year-open', to='2026-27', tab='debit'))
        import time
        for _ in range(100):
            if self.pages:
                break
            time.sleep(0.02)
        self.assertIn('data-year="2026-27"', self.pages[0])
        self.refused('no FY 2020-21', 'pool-list', fy='2020-21')
        # A new window on the same folder opens in the latest year.
        b = desktop.Bridge(self.home); self.addCleanup(b._close)
        self.assertEqual(b._home, self.home / 'FY2027-28')

    def test_document_360_over_the_years(self):
        self.prepare()
        self.op('year-close', **CLOSE)
        keys = lambda **q: {s['key']: s['count'] for s in self.op('360-search', **q)['sections']}
        self.assertEqual(keys(doc='2858000003'), {})
        self.assertEqual(keys(doc='2858000003', years='all'), {'offset@2026-27': 2, 'reco@2026-27': 1})
        self.assertEqual(keys(doc='2858000001'), {'open': 1})
        r = self.op('360-search', doc='2858000001', years='2026-27')
        self.assertEqual(({s['key'] for s in r['sections']}, r['original'], r['sections'][1]['rows'][0][3]), ({'open', 'reissue'}, '2858000000', 'r2026-06.csv (FY 2026-27)'))
        self.assertIn('FY 2026-27: nothing on this document.', r['facts'])
        self.assertEqual(keys(doc='2858000009'), {'open': 1, 'reissue': 1})  # a month the new year uses
        self.assertEqual(self.op('360-search', doc='285800000*', years='all')['total'], 5)
        self.assertEqual({m[0]: m[2] for m in self.op('360-search', doc='285800000*', years='all')['matches']}['2858000003'], 'Offset Pool FY 2026-27')
        self.refused('earlier financial years that are listed', '360-search', doc='2858000001', years='2027-28')
        self.assertEqual(keys(doc='2858000003', fy='2026-27'), {'offset': 2, 'reco': 1})

    def test_one_run_reads_earlier_months_too(self):
        self.prepare()
        self.op('year-close', **CLOSE)
        self.assertEqual(self.op('year-periods', kinds='Reissue,LG'), {'Reissue': [['2026-06', 1]]})
        r = self.op('ticket-recalculate', sub='M164')
        self.assertEqual((r['matched'], r['note']), (0, 'Not searched: Reissue Pool of 2026-06, in the archive.'))
        r = self.op('ticket-recalculate', sub='M164', years='{"Reissue":["2026-06"]}')
        self.assertEqual((r['matched'], r['changed'], r['note']), (1, 1, 'Read for this run too: Reissue Pool of 2026-06.'))
        self.assertEqual(self.op('ticket-recalculate', sub='M164')['changed'], 0)
        r = self.op('values-run', sub='M164', years='{"Reissue":["2026-06"]}')
        self.assertEqual(r['note'], 'Read for this run too: Reissue Pool of 2026-06.')
        self.assertFalse(self.op('values-summary', sub='M164').get('changed'))

    def test_deleting_the_new_year(self):
        self.prepare()
        self.op('year-close', **CLOSE)
        self.op('settings-user-save', account='corp\\new.person', group_name='Viewers', enabled='1')
        self.refused('Type DELETE 2027-28', 'year-delete', confirm='x', reason='y')
        out = self.op('year-delete', confirm='DELETE 2027-28', reason='one more item')
        self.assertEqual((out['year'], self.bridge._home, (self.home / 'FY2027-28').exists()), ('2026-27', self.home, False))
        self.assertIn('corp\\new.person', [u['account'] for u in self.op('settings-users')['users']])  # staff stays as it is now
        self.op('reco-generate', sub='M205', tolerance='0', mode='no-line')
        self.op('year-close', **CLOSE)
        self.assertEqual(self.bridge._home, self.home / 'FY2027-28')

    def test_a_person_who_may_not(self):
        self.prepare()
        # Whoever closes sees what is missing, also without the part for loading the balances. Others do not.
        self.op('feature-save', scope='everyone', changes=json.dumps({'years.balances': False}))
        self.assertEqual(self.op('year-status')['year'], '2026-27')
        import features
        off = {'years.balances': 'everyone'}
        features.check(dict(level='admin', off=off, name='x'), 'year-status', {})
        with self.assertRaisesRegex(ValueError, 'switched off'):
            features.check(dict(level='operator', off=off, name='x'), 'year-status', {})
        self.op('feature-save', scope='everyone', changes=json.dumps({'years.balances': True}))
        self.op('year-close', **CLOSE)
        self.op('feature-save', scope='everyone', changes=json.dumps({'years.open': False, 'doc360.years': False, 'pool.years': False}))
        self.refused('Open a closed year', 'year-open', to='2026-27', tab='debit')
        self.refused('earlier financial years', '360-search', doc='2858000001', years='all')
        self.refused('Read earlier financial years', 'ticket-recalculate', sub='M164', years='{"Reissue":["2026-06"]}')


class Shared(Base):
    """Two PCs on one shared folder."""
    def setUp(self):
        super().setUp()
        self.base = self.home.parent / (self.home.name + '-pcs')
        self.addCleanup(lambda: __import__('shutil').rmtree(self.base, ignore_errors=True))
        self.root = self.base / 'share'
        self.root.mkdir(parents=True)

    def pc(self, name):
        """What starting the app on a PC does."""
        with mock.patch.dict(os.environ, LOCALAPPDATA=str(self.base / name)):
            plan = shared_mode.detect(self.root)
            Path(plan['home']).mkdir(parents=True, exist_ok=True)
            sharing = shared_mode.open_shared(plan, account=self.bridge._actor)
            b = desktop.Bridge(plan['home'], lock_folder=plan['top'] / 'coord', top=plan['top'])
            with mock.patch.object(replica.Sharing, 'start'):
                b._share(sharing)
        b._window = mock.Mock()
        self.addCleanup(b._close)
        return b, plan

    def on(self, name, b, op, **q):
        with mock.patch.dict(os.environ, LOCALAPPDATA=str(self.base / name)), mock.patch.object(replica.Sharing, 'start'):
            was, self.bridge = self.bridge, b
            try:
                return self.answer(op, q)
            finally:
                self.bridge = was

    def good(self, *a, **q):
        r = self.on(*a, **q)
        self.assertTrue(r['ok'], r)
        return r['value']

    def share(self):
        with mock.patch.dict(os.environ, LOCALAPPDATA=str(self.base / 'first')):
            return shared_mode._share_years(self.bridge, self.root)

    def test_a_year_is_closed_and_the_other_pc_follows(self):
        self.prepare()
        self.share()
        a, _ = self.pc('a'); b, _ = self.pc('b')
        self.assertEqual(self.good('a', a, 'year-close', **CLOSE)['year'], '2027-28')
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if not p.name.startswith('.')), sorted(['17029-shared.json', '17029-years.json', 'FY2027-28', 'coord', 'lines', 'log', 'snap', *(n for n in datastore.AREAS if (self.root / n).is_dir())]))
        self.assertFalse((self.root / 'FY2027-28' / 'lines').exists())  # the register files stay where they are
        uid = self.good('a', a, 'pool-list')['rows'][0][12]
        self.good('a', a, 'annotation-save', uid=uid, version='0', comment='new year', remarks='', notes='')
        # The other PC has the closed year open: it cannot save, and is told.
        r = self.on('b', b, 'annotation-save', uid=uid, version='0', comment='late', remarks='', notes='')
        self.assertIn('FY 2026-27 is closed', r['error'])
        b._years_seen = 0
        self.assertEqual(self.good('b', b, 'coord-status', page='page-home')['year'], ['first', 'FY2027-28'])
        self.assertEqual(self.good('b', b, 'year-follow')['changed'], True)
        self.assertEqual(self.good('b', b, 'annotation-read', uid=uid)['comment'], 'new year')
        self.assertEqual(self.good('b', b, 'ticket-recalculate', sub='M205')['matched'], 1)  # its file is read from the folder of the closed year
        # Looking back: the copy of the closed year is there, or downloaded.
        self.good('b', b, 'year-open', to='2026-27', tab='debit')
        self.assertEqual(self.good('b', b, 'reco-offsets', fy='2026-27')['total'], 1)
        c, plan = self.pc('c')
        self.assertIn('Open FY 2026-27 at the top first', self.on('c', c, 'reco-offsets', fy='2026-27')['error'])
        self.assertEqual((plan['years'][-1]['year'], c._home.name), (2027, a._home.name))
        self.assertEqual({s['key'] for s in self.good('c', c, '360-search', doc='2858000003', years='all')['sections']}, {'offset@2026-27', 'reco@2026-27'})
        # Started again, a PC keeps the copy of the closed year it used.
        kept = {p.name for p in (self.base / 'c' / 'Project17029' / 'shared').iterdir() if p.is_dir()}
        self.pc('c')
        self.assertEqual({p.name for p in (self.base / 'c' / 'Project17029' / 'shared').iterdir() if p.is_dir()}, kept)
        self.assertEqual(len(kept), 2)

    def test_the_new_year_is_deleted_for_everybody(self):
        self.prepare()
        self.share()
        a, _ = self.pc('a')
        self.good('a', a, 'year-close', **CLOSE)
        b, _ = self.pc('b')
        uid = self.good('b', b, 'pool-list')['rows'][0][12]
        out = self.good('a', a, 'year-delete', confirm='DELETE 2027-28', reason='again')
        self.assertEqual((out['year'], (self.root / 'FY2027-28').exists(), (self.root / 'backups' / out['kept']).is_file(), shared_mode.detect(self.root)['root']), ('2026-27', False, True, self.root))
        self.good('a', a, 'annotation-save', uid=uid, version='0', comment='open again', remarks='', notes='')
        self.assertTrue(self.good('b', b, 'year-follow')['changed'])
        self.assertEqual(self.good('b', b, 'annotation-read', uid=uid)['comment'], 'open again')
        self.good('b', b, 'annotation-save', uid=uid, version='1', comment='and here', remarks='', notes='')
        self.assertEqual(self.good('b', b, 'year-close', **CLOSE)['year'], '2027-28')

    def test_a_workspace_with_years_is_shared_whole(self):
        self.prepare()
        self.op('year-close', **CLOSE)
        self.share()
        a, plan = self.pc('a')
        self.assertEqual((plan['root'], self.good('a', a, 'pool-list')['total']), (self.root / 'FY2027-28', self.op('pool-list')['total']))
        self.assertEqual(self.good('a', a, 'ticket-recalculate', sub='M205')['matched'], 1)
        self.assertEqual({s['key'] for s in self.good('a', a, '360-search', doc='2858000003', years='2026-27')['sections']}, {'offset@2026-27', 'reco@2026-27'})
        self.assertEqual(self.on('a', a, 'annotation-save', fy='2026-27', uid='L000000001', version='0')['ok'], False)


class OtherSpelling(Shared):
    """The folders of the PCs are reached through a link, as by a mapped drive or a short name on Windows."""
    test_a_year_is_closed_and_the_other_pc_follows = test_the_new_year_is_deleted_for_everybody = None

    def setUp(self):
        super().setUp()
        real = self.base
        self.addCleanup(lambda: __import__('shutil').rmtree(real, ignore_errors=True))
        link = real.with_name(real.name + '-link')
        try:
            link.symlink_to(real, target_is_directory=True)
        except OSError:
            self.skipTest('This Windows user may not make links.')
        self.addCleanup(link.unlink)
        self.base, self.root = link, link / 'share'


if __name__ == '__main__':
    unittest.main()
