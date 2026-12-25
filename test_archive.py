"""Old months in the archive: nothing uses them, Document 360 finds them when asked, and brought back they are what they were."""
import io
import json
import os
import random
import shutil
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook

import archive
import ccd_diff
import close_tools
import closed
import datastore
import desktop
import emd
import engine as e
import linefiles
import lookup
import offsets
import related
import reopen
import replica
import reports
import split
import ticket360
import tickets
import view360
import workspace
from test_closed import TABLES, fill
from testkit import App, Home

HEAD = sorted(e.SPECS['SLP'][1] | {'Level2 JV Remark'})
LOADER = 'corp\\loader'  # Windows takes accounts of this form only
OLD, NEW = '2026-01', '2026-02'
LIST = {'LG': ('ref-search', dict(role='LG')), 'RAF': ('ref-search', dict(role='RAF')), 'Paid Seat': ('paid-search', {}), 'EMD': ('emd-search', {}), 'Reissue': ('ticket-search', {})}


class Files:
    """Small register files."""
    def ref(self, name, numbers, account='41008-135', amount='7.32'):
        p = self.home.parent / name
        row = {'Reference No': '0101', 'Fin. Year': '26-27', 'JV Source': 'PAX Level2', 'Account Code': account, 'Currency Code': 'USD', 'Amount': '2', 'Amount in Default Currency': amount}
        p.write_text('\n'.join(['|'.join(HEAD)] + ['|'.join((row | {'Other Reference': f'176-{n:010d}-1'}).get(k, '') for k in HEAD) for n in numbers]))
        return p

    def text(self, name, head, rows):
        p = self.home.parent / name
        p.write_text(head + '\n' + ''.join(r + '\n' for r in rows))
        return p

    def paid(self, name, numbers):
        w = Workbook()
        w.active.append(['Tickets', 'Paid Seat (FC)'])
        for n in numbers:
            w.active.append([f'{n:010d}', 5])
        w.save(self.home.parent / name)
        return self.home.parent / name

    def load(self, kind, month, numbers):
        name = f'{kind} {month} {len(numbers)}-{numbers[0]}'
        if kind in ('LG', 'RAF'):
            return ticket360.upload(self.home, kind, self.ref(name + '.txt', numbers, '41061' if kind == 'RAF' else '41008-135'), month, LOADER)
        if kind == 'EMD':
            return emd.upload(self.home, self.text(name + '.csv', 'EMD Number,Associated Ticket,Currency,Amount', [f'176-{n + 5000:010d},{n:010d},EUR,{n % 7}.5' for n in numbers]), month, LOADER)
        if kind == 'Paid Seat':
            return related.paid_upload(self.home, self.paid(name + '.xlsx', numbers), month, LOADER)
        return tickets.upload(self.home, self.text(name + '.csv', 'ORIGINAL TICKET,Document', [f'{n:010d},{n + 7000:010d}' for n in numbers]), month, LOADER)


class Archive(Files, App):
    def setUp(self):
        super().setUp()
        self.home = self.home / 'data'  # the files to load are put beside it
        self.bridge._close()
        self.bridge = desktop.Bridge(self.home)
        self.addCleanup(self.bridge._close)
        workspace.save_user(self.home, self.bridge._actor, dict(account=LOADER, group_name='Administrators', enabled='1'))

    def shelf(self, away=True, reason='Closed', **picks):
        r = self.op('archive-put' if away else 'archive-back', picks=json.dumps({k.replace('_', ' '): v for k, v in picks.items()}), reason=reason)
        self.assertEqual(r['failed'], 0, r)
        return r['done']

    def look(self, kind, **q):
        op, more = LIST[kind]
        return self.op(op, **more, **q)


class Registers(Archive):
    def test_a_month_out_of_use_and_back(self):
        for kind in archive.REGISTERS:
            with self.subTest(kind=kind):
                self.load(kind, OLD, [100, 101, 102])
                self.load(kind, NEW, [103, 104])
                views = [{}, dict(period=OLD), dict(period=NEW), dict(doc='0000000101'), dict(doc='%00010%')]
                before = [self.look(kind, **q) for q in views]
                self.assertEqual([r['note'] for r in before], [''] * 5)
                done = self.shelf(**{kind.replace(' ', '_'): [OLD]})
                self.assertIn('3 lines in 1 file', done[0]['text'])
                all_, old, new, one, some = [self.look(kind, **q) for q in views]
                self.assertEqual((all_['total'], old['total'], new['rows'], one['total'], some['total']), (2, 0, before[2]['rows'], 0, 2))
                self.assertEqual(all_['rows'], before[2]['rows'])
                self.assertEqual(all_['note'], f'Not searched: {archive.name(kind)} of {OLD}, in the archive.')
                self.assertIn('is in the archive and was not searched. An administrator can bring it back', old['note'])
                self.assertEqual(new['note'], '')
                dest = self.home.parent / 'out.xlsx'
                self.picks(dest)
                self.assertEqual(self.op('register-export', role=kind)['rows'], 2)
                listed = self.op('register-files', role=kind)['files']
                self.assertEqual([(f['period'], f['rows'], f['archived']) for f in listed], [(NEW, 2, False), (OLD, 3, True)])
                self.refused('This file is in the archive', 'register-remove', role=kind, id=listed[1]['id'], reason='x')
                self.refused('This file is in the archive', 'register-month', role=kind, id=listed[1]['id'], period='2026-03', reason='x')
                self.refused(f'of {OLD} is in the archive, so no file can be added', 'register-month', role=kind, id=listed[0]['id'], period=OLD, reason='x')
                with self.assertRaisesRegex(ValueError, f'of {OLD} is in the archive, so no file can be added'):
                    self.load(kind, OLD, [900])
                self.shelf(False, **{kind.replace(' ', '_'): [OLD]})
                self.assertEqual([self.look(kind, **q) for q in views], before)

    def test_a_line_that_was_loaded_before_is_still_known(self):
        for kind, one, two in (('LG', 'inserted', 'duplicates'), ('EMD', 'inserted', 'duplicates'), ('Reissue', 'added', 'duplicates')):
            self.load(kind, OLD, [100, 101, 102])
            self.shelf(**{kind: [OLD]})
            r = self.load(kind, NEW, [101, 102, 103])
            self.assertEqual((r[one], r[two]), (1, 2), kind)
            self.assertEqual(self.look(kind)['total'], 1)
            self.shelf(False, **{kind: [OLD]})
            self.assertEqual(self.look(kind)['total'], 4)
        with self.assertRaisesRegex(ValueError, 'already has a different original'):  # also against a link in the archive
            self.shelf(Reissue=[OLD])
            tickets.upload(self.home, self.text('other.csv', 'ORIGINAL TICKET,Document', ['0000000999,0000007100']), NEW, LOADER)

    def test_removing_a_file_gives_its_lines_to_a_later_one_in_the_archive(self):
        self.load('LG', NEW, [100, 101])
        self.load('LG', OLD, [101, 102])  # 101 is with the first file
        self.shelf(LG=[OLD])
        first = next(f for f in self.op('register-files', role='LG')['files'] if f['period'] == NEW)
        self.assertIn('1 of them are also in files loaded later', self.op('register-remove', role='LG', id=first['id'], reason='wrong'))
        self.assertEqual(self.look('LG')['total'], 0)
        self.shelf(False, LG=[OLD])
        self.assertEqual(self.look('LG')['total'], 2)

    def test_lookups_reports_and_the_open_pool(self):
        self.scope('M164')
        self.item('0000007100', '10')
        self.item('0000007103', '20')
        for kind in archive.REGISTERS:
            self.load(kind, OLD, [100, 101])
            self.load(kind, NEW, [103])
        find = dict(lg='ticket', raf='ticket', paid='ticket', emd='ticket', reissue='original')
        def looked():
            self.op('lookup-paste', text='Doc\n0000000100\n0000000103\n')
            return {t: self.op('lookup-run', definition=json.dumps(dict(table=t, columns=[f], rules=[[dict(field=f, how='ticket', input='Doc')]]))) for t, f in find.items()}
        def report(**q):
            r = self.op('custom-run', definition=json.dumps(dict(rows=[], values=[dict(field='_rows', op='count')], filters=[], **q)))
            return r['rows'], r['note']
        self.assertEqual({t: (r['summary']['found'], r['note']) for t, r in looked().items()}, dict.fromkeys(find, (2, '')))
        self.op('ticket-recalculate', sub='M164')
        shown = lambda: [r[-4] for r in self.op('pool-list', original='yes')['rows']]
        self.assertEqual(shown(), ['0000000100', '0000000103'])
        self.shelf(**{k.replace(' ', '_'): [OLD] for k in archive.REGISTERS})
        for t, r in looked().items():
            self.assertEqual((r['summary']['found'], r['note']), (1, f'Not searched: {archive.name(lookup.ASIDE[t])} of {OLD}, in the archive.'))
        self.assertEqual(report(model='emd'), ([['1']], f'Not searched: EMD of {OLD}, in the archive.'))
        self.assertEqual(report(model='reissue')[0], [['1']])
        r = self.op('custom-run', definition=json.dumps(dict(model='exception', relationship='open_reissue', rows=['doc', 'ref.original'], values=[], filters=[])))
        self.assertEqual((r['rows'], r['note']), ([['0000007100', None], ['0000007103', '0000000103']], f'Not searched: Reissue Pool of {OLD}, in the archive.'))
        done = self.op('ticket-recalculate', sub='M164')  # what was found before stays
        self.assertEqual((done['matched'], done['changed'], done['kept']), (1, 0, 1))
        self.assertEqual(shown(), ['0000000100', '0000000103'])
        self.assertIn('Reissue Pool', self.op('open-check', kind='inter')['note'])
        o = self.op('overview')['registers']
        self.assertEqual({k: o[k] for k in archive.REGISTERS}, dict.fromkeys(archive.REGISTERS, [1, NEW]))

    def test_open_lines_that_still_name_a_document(self):
        self.scope('M164', 'M692')
        for doc in ('0000000100', '176-0000000100', '1760000000101', 'AR/1'):
            self.item(doc, '10')
        self.item('0000007102', '10', sub='M692')
        self.item('0000000102', '10', state='offset')
        self.load('LG', OLD, [100, 102]); self.load('LG', NEW, [101]); self.load('Reissue', OLD, [102]); self.load('Paid Seat', OLD, [500])
        r = self.op('archive-check', picks=json.dumps({'LG': [OLD, NEW], 'Reissue': [OLD], 'Paid Seat': [OLD], 'OF': [OLD]}))
        self.assertEqual(r, dict(open=4, rows=[['LG', OLD, 2, 2], ['LG', NEW, 1, 1], ['Paid Seat', OLD, 1, 0], ['Reissue', OLD, 1, 1]]))

    def test_the_list_and_its_history(self):
        self.load('LG', OLD, [100]); self.load('LG', OLD, [101, 102]); self.load('LG', NEW, [103]); self.load('EMD', NEW, [103])
        r = self.op('archive-list')
        self.assertEqual([k['key'] for k in r['kinds']], list(archive.KINDS))
        self.assertEqual(r['months'], [NEW, OLD])
        self.assertEqual({k: {x: m[x] for x in ('files', 'lines', 'state')} for k, m in r['cells']['LG'].items()}, {OLD: dict(files=2, lines=3, state='use'), NEW: dict(files=1, lines=1, state='use')})
        self.assertGreater(r['cells']['LG'][OLD]['bytes'], 0)
        done = self.shelf(LG=[OLD, NEW], EMD=[NEW], reason='Year closed')
        self.assertEqual([x['text'] for x in done], [f'LG, {OLD} to {NEW}: 4 lines in 3 files.', f'EMD, {NEW}: 1 line in 1 file.'])
        r = self.op('archive-list')
        self.assertEqual({k: r['cells']['LG'][OLD][k] for k in ('state', 'by', 'reason')}, dict(state='archive', by=self.bridge._actor, reason='Year closed'))
        self.assertEqual(self.op('archive-months'), dict(LG=[OLD, NEW], EMD=[NEW]))
        self.assertEqual(sorted(x[1:6] for x in r['history']), [['EMD', NEW, 'Archived', 1, 'Year closed'], ['LG', f'{OLD} to {NEW}', 'Archived', 4, 'Year closed']])
        self.shelf(False, LG=[NEW], reason='Needed')
        r = self.op('archive-list')
        self.assertEqual(r['cells']['LG'][NEW]['state'], 'use')
        self.assertIn(['LG', NEW, 'Brought back', 1, 'Needed'], [x[1:6] for x in r['history']])
        some = self.op('archive-put', picks=json.dumps({'LG': [OLD], 'EMD': ['2025-01'], 'RAF': [OLD]}), reason='x')
        self.assertEqual((some['moved'], [x['text'] for x in some['done']]), (0, ['LG: These months are in the archive already.', f'RAF: There is nothing of {OLD}.', 'EMD: There is nothing of 2025-01.']))
        self.refused('Enter a reason', 'archive-put', picks='{"LG":["2026-02"]}')
        for bad in ('', '{}', '[]', '{"X":["2026-01"]}', '{"LG":[]}', '{"LG":"2026-01"}'):
            self.refused('Tick the months first', 'archive-put', picks=bad, reason='x')

    def test_storage_says_how_much_is_in_the_archive(self):
        self.load('LG', OLD, [100, 101]); self.load('LG', NEW, [103]); self.load('Reissue', OLD, [100])
        before = self.op('storage-status', days='30')
        self.assertFalse([r for r in before['rows'] if 'archive' in r[0]])
        self.shelf(LG=[OLD], Reissue=[OLD])
        after = self.op('storage-status', days='30')
        row = next(r for r in after['rows'] if 'archive' in r[0])
        with closing(datastore.connect(self.home, 'inputs', readonly=True)) as c, closing(datastore.connect(self.home, 'pool', readonly=True)) as p:
            away = [r for db, tbl, file in ((c, 'ref_line', 1), (p, 'ticket_link', 1)) for r in db.execute('SELECT bytes FROM line_file WHERE tbl=? AND file=?', (tbl, file))]
        self.assertEqual(row[2:], [len(away), sum(r[0] for r in away)])  # not the signatures: they still tell a line that is loaded again
        self.assertEqual(after['total'], sum(r[3] for r in after['rows'] if r is not row))

    def test_spans(self):
        self.assertEqual(archive.spans(['2026-01', '2025-11', '2025-12', '2026-03']), '2025-11 to 2026-01, 2026-03')
        self.assertEqual(archive.spans([]), '')


class In360(Archive):
    def setUp(self):
        super().setUp()
        self.scope('M164')
        self.item('0000000100', '10')
        for kind in archive.REGISTERS:
            self.load(kind, OLD, [100, 101])
            self.load(kind, NEW, [102])
        self.table('OF', OLD, [self.of('SLP', '10', OLD, feeder='0000000100', doc='0000000100')])
        self.table('SLP', OLD, [self.slp('R1', '10', '0000000100')])

    def ask(self, doc='0000000100', **q):
        r = self.op('360-search', doc=doc, **q)
        return r, {s['key']: s for s in r['sections']}

    def test_the_archive_only_when_it_is_ticked(self):
        plain, was = self.ask(files='1')
        self.assertLessEqual({'open', 'lg', 'raf', 'paid', 'emd', 'reissue', 'f-of', 'f-slp'}, was.keys())
        self.assertEqual((plain['archives'], plain['archive']), (False, ''))
        self.shelf(**{k.replace(' ', '_'): [OLD] for k in (*archive.REGISTERS, 'OF', 'SLP')})
        r, now = self.ask(files='1')
        self.assertEqual(now.keys(), {'open'})
        self.assertIn(f'Not searched: the archive (LG of {OLD}; RAF of {OLD}; Paid Seat of {OLD}; EMD of {OLD}; Reissue Pool of {OLD}; OF of {OLD}; SLP of {OLD}).', r['facts'])
        self.assertEqual(r['files']['count'], 0)
        self.assertEqual([m['ticket'] for m in r['members']], ['0000000100'])
        r, now = self.ask(files='1', archives='1')
        self.assertEqual(now.keys(), was.keys())
        for key, s in was.items():  # the same, apart from the mark behind the file
            self.assertEqual(json.loads(json.dumps(now[key]).replace(view360.MARK, '')), s, key)
        self.assertEqual({k for k, s in now.items() if view360.MARK in str(s['rows'])}, was.keys() - {'open'})
        self.assertEqual([m['ticket'] for m in r['members']], [m['ticket'] for m in plain['members']])
        self.assertTrue(any(f.startswith('Searched too: the archive') for f in r['facts']))
        for suffix, op in (('.pdf', '360-pdf'), ('.xlsx', '360-export')):
            dest = self.home.parent / ('view' + suffix)
            self.picks(dest)
            self.op(op, doc='0000000100')
            self.assertTrue(dest.is_file())
        self.assertIn('lg 2026-01'.upper(), ' '.join(str(c.value).upper() for ws in load_workbook(dest) for row in ws.iter_rows() for c in row))

    def test_a_search_with_a_star(self):
        self.shelf(LG=[OLD], RAF=[OLD], EMD=[OLD], Reissue=[OLD], Paid_Seat=[OLD])
        plain = self.op('360-search', doc='000000010*')
        self.assertEqual([m[0] for m in plain['matches']], ['0000000100', '0000000102'])
        self.assertIn('LG of', plain['archive'])
        found = self.op('360-search', doc='000000010*', archives='1')
        self.assertEqual([m[0] for m in found['matches']], ['0000000100', '0000000101', '0000000102'])

    def test_it_can_be_switched_off(self):
        self.shelf(LG=[OLD])
        self.op('feature-save', scope='everyone', changes='{"doc360.archive":false}')
        self.refused('Document 360: Look in the archive is switched off for everyone', '360-search', doc='0000000100', archives='1')
        self.op('360-search', doc='0000000100')


class Sources(Archive):
    def load_month(self, month, ticket, inv='395099/26-27'):
        self.table('OF', month, [self.of('RAPID', '10', month, feeder='R', doc='1'), self.of('Receivables', '-8', month, entered='-4', inv=e.ccd_ref(inv), seq='RAPXYZ', doc='900', rate='2')])
        self.table('SLP', month, [self.slp('R', '10', ticket)])
        self.exchange(month)

    def test_files_of_a_month(self):
        self.load_month('2026-08', '0000000100')
        self.load_month('2026-09', '0000000200')
        self.table('CCD', '2026-08', [self.ccd_line('2858263648', '4', period='2026-08')])
        self.table('CCD', '2026-09', [self.ccd_line('2858263649', '9', inv='111111/26-27', period='2026-09')])
        run = lambda: self.generate(period='2026-09')
        before = run()
        self.scope('M164', last='2026-08')
        with closing(e.db(self.home)) as c:
            self.assertEqual(set(archive._held(c, 'OF')), {'2026-08', '2026-09'})
        self.shelf(OF=['2026-08'], SLP=['2026-08'])
        self.assertEqual({k: v for k, v in run().items() if k != 'run'}, {k: v for k, v in before.items() if k != 'run'})
        r = self.generate(period='2026-08')
        self.assertEqual(r['summary'][0][2], 'BLOCKED')
        self.assertIn('The OF file of 2026-08 is in the archive. An administrator can bring it back', str(r['issues']))
        self.assertIn('is in the archive', str(r['advice']))
        for role in ('OF', 'SLP'):
            with self.assertRaisesRegex(ValueError, f'{role} of 2026-08 is in the archive, so no file can be added'):
                e.upload(self.home, role, 'official', '2026-08', 'x.txt', io.BytesIO(self.raw(role)), len(self.raw(role)), dict(mode='include', subs='M164') if role == 'SLP' else dict(mode='all'))
        self.assertEqual({f['role'] for f in self.op('input-review-files') if '2026-08' in f['months']}, {'CCD', 'Exchange IT'})  # neither OF nor SLP
        state = {(f['role'], f['coverage']): f['archived'] for f in self.op('files')}
        self.assertEqual({k for k, v in state.items() if v}, {('OF', '2026-08'), ('SLP', '2026-08')})
        self.refused('This file is in the archive', 'source-remove', id=next(f['id'] for f in self.op('files') if f['archived']), reason='x')
        self.assertEqual(self.op('overview')['inputs']['OF'], [1, '2026-09'])
        self.shelf(False, OF=['2026-08'], SLP=['2026-08'])
        self.assertNotIn('in the archive', str(self.generate(period='2026-08')['issues']))

    def raw(self, role):
        rows = [self.of('SLP', '11', '2026-08', doc='7')] if role == 'OF' else [self.slp('R9', '11', '0000000900')]
        sep, required = e.SPECS[role]
        cols = sorted(set(required) | {k for r in rows for k in r})
        return '\n'.join([sep.join(cols)] + [sep.join(r.get(k, '') for k in cols) for r in rows]).encode()

    def test_ccd_lines_of_an_old_month(self):
        self.load_month('2026-09', '0000000200')
        self.scope('M164')
        self.table('CCD', '2026-05', [self.ccd_line('2858263648', '4', period='2026-05')])
        self.table('CCD', '2026-09', [self.ccd_line('2858263649', '9', inv='111111/26-27')])
        self.assertEqual(self.generate()['unmatched'], [])
        self.shelf(CCD=['2026-05'])
        r = self.generate()
        self.assertEqual(len(r['unmatched']), 1)
        self.assertIn('In the archive, not searched: 2026-05', str(r['unmatched']))
        self.assertTrue(any('The CCD of 2026-05 is in the archive and was not searched.' in s for a in r['advice'] for s in a['steps']), r['advice'])
        self.assertEqual(self.op('ccd-diff-list')['months'], ['2026-09'])
        with closing(e.db(self.home)) as c:
            self.assertIsNone(ccd_diff.holding(c, '2026-05'))
        self.assertEqual(e.ccd_lookup(self.home, '395099/26-27', 'USD', '2026-06', '-4')['attempts'][0]['candidates'], [])
        find = lambda: self.op('lookup-run', definition=json.dumps(dict(table='ccd', columns=['doc'], rules=[[dict(field='doc', how='ticket', input='Doc')]])))
        self.op('lookup-paste', text='Doc\n2858263648\n')
        self.assertEqual((find()['summary']['found'], find()['note']), (0, 'Not searched: CCD4009 of 2026-05, in the archive.'))
        r = self.op('360-search', doc='2858263648', files='1', archives='1')
        self.assertIn('CCD2026-05.dlt (archive)', str(r['sections']))
        self.shelf(False, CCD=['2026-05'])
        self.assertEqual((self.generate()['unmatched'], find()['summary']['found']), ([], 1))


class Offsets(Home):
    """Two copies of one pool with closed lines in files; the reconciliations are of three months."""
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.made = Path(tmp.name) / 'made'
        cls.made.mkdir()
        with mock.patch.object(closed, 'LEAST', 10**9), mock.patch.object(closed, 'SWEEP', 10**9):
            cls.codes = fill(cls.made)
        with closing(offsets.connect(cls.made)) as c, c:
            cls.all = [r[0] for r in c.execute('SELECT id FROM offset_batch ORDER BY id')]
            for i, code in enumerate(cls.all):
                day = f'2026-0{1 + i % 3}-15'
                c.execute('UPDATE offset_batch SET day=? WHERE id=?', (day, code))
                c.execute('UPDATE offset_group SET day=? WHERE id IN (SELECT child FROM offset_batch_member WHERE code=?)', (day, code))

    def setUp(self):
        super().setUp()
        for name in ('LEAST', 'SWEEP'):
            p = mock.patch.object(closed, name, 10**9)
            p.start()
            self.addCleanup(p.stop)
        base = self.home
        self.home, self.plain = base / 'archived', base / 'plain'
        for to in (self.home, self.plain):
            shutil.copytree(self.made, to)

    def pack(self, home):
        with closing(offsets.connect(home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            return closed.sweep(c, home, 1)

    def lines(self, home, archives=False, months=None):
        """(Line ID, state, reconciliation, …) of every closed line that is found."""
        with closing(offsets.connect(home)) as c, closed.Closed(home, c, archives) as files:
            files.find()
            rows = [tuple(r) for r in c.execute("SELECT i.*,g.day,g.residual,b.code FROM item i JOIN offset_group g ON g.id=i.reco_group JOIN offset_batch_member b ON b.child=g.id WHERE i.state='offset' ORDER BY i.id")]
        return [r for r in rows if months is None or r[-3][:7] in months]

    def moved(self, away, *months):
        r = archive.move(self.home, {archive.OFFSETS: list(months)}, 'Closed', 'me', away)
        self.assertEqual(r['failed'], 0, r)
        return r['done'][0]['text']

    def views(self, home):
        """What the screens show, with IDs that do not depend on the order of the files."""
        out = {}
        for sub in ('', 'M164'):
            for period in ('', '2026-09'):
                for doc in ('', '%28582123%'):
                    r = offsets.listing(home, 'offsets', sub, 0, 100, doc, period)
                    out['list', sub, period, doc] = (r['total'], r['rows'])
        out['month'] = close_tools.transactions(home, '2026-09', size=100)
        return out

    def test_months_of_reconciliations(self):
        self.pack(self.home); self.pack(self.plain)
        with closing(offsets.connect(self.home)) as c:
            stay = {r[0] for r in c.execute("SELECT id FROM item WHERE state='offset'")}  # tied: they stay in the database
        whole = self.lines(self.plain)
        text = self.moved(True, '2026-01', '2026-02')
        self.assertRegex(text, r'Offset Pool, 2026-01 to 2026-02: [0-9,]+ lines of [0-9,]+ cases')
        away = {r[0] for r in whole if r[-3][:7] in ('2026-01', '2026-02')} - stay
        self.assertTrue(away)
        self.assertEqual(self.lines(self.home), [r for r in whole if r[0] not in away])
        self.assertEqual(self.lines(self.home, archives=True), whole)
        listed = offsets.listing(self.home, 'offsets', '', 0, 100)
        with closing(offsets.connect(self.plain)) as c:
            month = dict(c.execute('SELECT id,substr(day,1,7) FROM offset_batch').fetchall())
        self.assertEqual({r[0] for r in listed['rows']}, {x for x in self.all if month[x] == '2026-03' or x in self.left(stay)})
        self.assertNotEqual(len(listed['rows']), len(self.all))
        self.assertEqual(listed['note'], 'Not searched: reconciliations made in 2026-01 to 2026-02, in the archive.')
        self.assertEqual(reports.summary(self.home, '')['summary'], reports.summary(self.plain, '')['summary'])  # the totals count the archive
        self.moved(False, '2026-02')  # one of the two: its file is divided again
        self.assertEqual(self.lines(self.home), [r for r in whole if r[0] not in away or r[-3][:7] == '2026-02'])
        self.moved(False, '2026-01')
        self.assertEqual(self.lines(self.home), whole)
        self.assertEqual(self.views(self.home), self.views(self.plain))
        with closing(offsets.connect(self.home)) as c, closing(offsets.connect(self.plain)) as d:
            for table in ('closed_sum', 'closed_code', 'closed_out', *TABLES):
                q = f'SELECT * FROM {table} ORDER BY 1,2'
                self.assertEqual([tuple(r) for r in c.execute(q)], [tuple(r) for r in d.execute(q)], table)
            self.assertEqual(c.execute('SELECT count(*) FROM closed_shelf').fetchone()[0] + c.execute(f'SELECT count(*) FROM {linefiles.ARCHIVE}').fetchone()[0], 0)
            total = lambda c: tuple(c.execute('SELECT sum(lines),sum(cases) FROM closed_pack').fetchone())
            self.assertEqual(total(c), total(d))

    def left(self, stay):
        with closing(offsets.connect(self.home)) as c:
            return {r[0] for r in c.execute(f"SELECT DISTINCT m.code FROM item i JOIN offset_batch_member m ON m.child=i.reco_group WHERE i.id IN ({','.join(map(str, stay))})")}

    def test_lines_in_the_database_are_packed_with_their_month(self):
        whole = self.lines(self.plain)
        self.moved(True, '2026-03')  # nothing was in files yet
        with closing(offsets.connect(self.home)) as c:
            self.assertGreater(c.execute("SELECT count(*) FROM item WHERE state='offset'").fetchone()[0], 0)  # the other months are left alone
            self.assertEqual({r[0] for r in c.execute('SELECT month FROM closed_shelf')}, {'2026-03'})
        gone = {r[0] for r in whole} - {r[0] for r in self.lines(self.home)}
        self.assertTrue(gone)
        self.assertEqual({r[-3][:7] for r in whole if r[0] in gone}, {'2026-03'})
        self.pack(self.home)  # a later sweep does not bring anything into the archive or out of it
        self.assertEqual({r[0] for r in whole} - {r[0] for r in self.lines(self.home)}, gone)
        self.moved(False, '2026-03')
        self.assertEqual(self.lines(self.home), whole)

    def test_a_case_in_the_archive_cannot_be_reopened(self):
        self.pack(self.home)
        with closing(offsets.connect(self.home)) as c:
            code, day = c.execute('SELECT b.id,b.day FROM offset_batch b JOIN closed_code k ON k.code=b.id ORDER BY k.lines DESC LIMIT 1').fetchone()
            tied = {r[0] for r in c.execute('SELECT n FROM offset_group_number WHERE code=?', (code,))}
        with closing(offsets.connect(self.home)) as c, closed.Closed(self.home, c) as x:
            n = next(r[0] for r in x.ask('SELECT g_n FROM closed WHERE g_first=1 AND g_code=? ORDER BY g_n DESC', (code,)) if r[0] not in tied)
        key, uid = f'{code}/G{n:03}', None
        with closing(offsets.connect(self.home)) as c, closed.Closed(self.home, c) as x:
            uid = x.ask('SELECT line_uid FROM closed WHERE g_code=? AND g_n=?', (code, n)).fetchone()[0]
        before = reopen.reopen(self.home, key, 'me')
        self.moved(True, day[:7])
        for k in (key, code):
            with self.assertRaisesRegex(ValueError, f'this reconciliation of {day[:7]} is in the archive. An administrator'):
                reopen.reopen(self.home, k, 'me')
        with self.assertRaisesRegex(ValueError, 'is in the archive'):
            close_tools.transactions(self.home, '', key=key)
        self.assertEqual(split.read(self.home, uid)['line_uid'], uid)  # a line is still found by its ID
        self.moved(False, day[:7])
        self.assertEqual(reopen.reopen(self.home, key, 'me')['proof'], before['proof'])

    def test_nothing_to_move(self):
        r = archive.move(self.home, {archive.OFFSETS: ['2025-01']}, 'x', 'me')
        self.assertEqual(r['done'][0]['text'], 'Offset Pool: There is nothing of 2025-01.')
        self.assertIn('not in the archive', archive.move(self.home, {archive.OFFSETS: ['2026-01']}, 'x', 'me', False)['done'][0]['text'])
        with closing(offsets.connect(self.home)) as c, c:  # every line of the month has an account
            c.execute("INSERT OR IGNORE INTO item_account(line_uid,account,actor) SELECT i.line_uid,'AR','me' FROM item i JOIN offset_batch_member m ON m.child=i.reco_group JOIN offset_batch b ON b.id=m.code WHERE b.day LIKE '2026-01%'")
        self.assertIn('have to stay in use', archive.move(self.home, {archive.OFFSETS: ['2026-01']}, 'x', 'me')['done'][0]['text'])

    def test_with_any_months_at_random(self):
        r = random.Random(3)
        whole, out = self.lines(self.plain), set()
        for step in range(10):
            months = r.sample(['2026-01', '2026-02', '2026-03'], r.choice((1, 1, 2)))
            away = r.random() < .6
            archive.move(self.home, {archive.OFFSETS: months}, 'x', 'me', away)
            out = out | set(months) if away else out - set(months)
            if r.random() < .3:
                self.pack(self.home)
            found = self.lines(self.home)
            self.assertEqual(self.lines(self.home, archives=True), whole, step)
            self.assertLessEqual({x[0] for x in whole if x[-3][:7] not in out}, {x[0] for x in found}, step)
            with closing(offsets.connect(self.home)) as c:
                kept = {x[0] for x in c.execute("SELECT id FROM item WHERE state='offset'")}
            self.assertEqual({x[0] for x in found if x[-3][:7] in out} - kept, set(), step)


class Shared(Files, Home):
    def test_other_pcs_and_the_share(self):
        base = self.home
        self.home = base / 'local'
        self.home.mkdir()
        with closing(workspace.connect(self.home, 'u')):
            pass
        for month, numbers in ((OLD, [100, 101]), (NEW, [102])):
            self.load('LG', month, numbers); self.load('Reissue', month, numbers)
        archive.move(self.home, dict(Reissue=[OLD]), 'x', 'u')
        root = base / 'share'
        root.mkdir()
        ident = replica.share(self.home, root, replica_base=base / 'a')
        a, b = replica.replica_home(base / 'a', ident), base / 'b'
        self.assertEqual(len(list((root / 'lines' / 'ticket_link').iterdir())), 2)  # the share has what is in the archive
        replica.join(root, b, ident)
        one, two = replica.Sharing(root, a, ident), replica.Sharing(root, b, ident)
        datastore.share_with(one); datastore.share_with(two)
        self.addCleanup(datastore.share_with, None)
        total = lambda home: ticket360.reference(home, 'LG')['total']
        self.assertEqual((total(a), total(b)), (3, 3))
        self.assertEqual(tickets.search(b, '')['total'], 1)
        r = archive.move(a, dict(LG=[OLD]), 'x', 'u', True, one.run)
        self.assertEqual(r['failed'], 0, r)
        self.assertEqual((total(a), total(b)), (1, 3))
        two.sync()
        self.assertEqual(total(b), 1)
        here = lambda: sum(1 for f in linefiles.present(b) if f[0] == 'ref_line')
        before = here()
        for _, path, _, _ in linefiles.present(b):
            past = time.time() - 2 * 86400
            os.utime(path, (past, past))
        self.assertEqual(two.trim_files(), before - here())
        self.assertEqual(here(), before - 1)  # the copy of the old month is gone, the other one is kept
        found = view360.collect(b, '0000000100', archives=True)
        self.assertIn('lg', [s['key'] for s in found['sections']])  # copied again
        self.assertEqual(here(), before)
        r = archive.move(b, dict(LG=[OLD], Reissue=[OLD]), 'x', 'u', False, two.run)
        self.assertEqual(r['failed'], 0, r)
        one.sync()
        self.assertEqual((total(a), total(b), tickets.search(a, '')['total']), (3, 3, 3))

    def test_a_backup_has_the_archive(self):
        self.home = self.home / 'data'
        self.home.mkdir()
        self.load('LG', OLD, [100]); self.load('LG', NEW, [101])
        archive.move(self.home, dict(LG=[OLD]), 'x', 'u')
        self.assertEqual(linefiles.tidy(self.home, time.time() + 10**7)[0], 0)
        close_tools.backup(self.home, self.home.parent / 'b.zip')
        with ZipFile(self.home.parent / 'b.zip') as z:
            self.assertEqual(sum(n.startswith('lines/ref_line/') for n in z.namelist()), 2)


if __name__ == '__main__':
    unittest.main()
