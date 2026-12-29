"""Maintenance: what is planned and running, who is disconnected, and two PCs on one shared folder while it goes on."""
import json
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import maintenance as m
import service
import test_shared_entries as tse
from testkit import App


def at(minutes=0):
    return m.now() + timedelta(minutes=minutes)


def local(minutes):
    return at(minutes).astimezone().strftime('%Y-%m-%dT%H:%M:%S')


class Notice(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory(); self.addCleanup(t.cleanup); self.base = Path(t.name)

    def test_planned_running_over(self):
        self.assertEqual((m.read(self.base), m.phase({})), ({}, ''))
        n = m.schedule(self.base, 'corp\\boss', 'PC-1', local(60), '90', 'New data drive')
        self.assertEqual([m.phase(n, at(x)) for x in (0, 59, 61, 149, 151)], ['planned', 'planned', 'running', 'running', ''])
        self.assertEqual(m.read(self.base), n)
        # Without its own end it goes on until somebody ends it.
        n = m.schedule(self.base, 'corp\\boss', 'PC-1', local(60), '90', 'New data drive', auto=False)
        self.assertEqual((m.phase(n, at(10000)), [x[2] for x in n['log']]), ('running', ['Planned', 'Changed']))
        n = m.extend(self.base, 'corp\\amy', 30)
        self.assertEqual(round((m._time(n['until']) - m._time(n['start'])).total_seconds() / 60), 120)
        n = m.end(self.base, 'corp\\amy')
        self.assertEqual((m.phase(n), n['log'][-1][1:]), ('', ['corp\\amy', 'Called off']))
        with self.assertRaisesRegex(ValueError, 'No maintenance'):
            m.end(self.base, 'corp\\amy')

    def test_started_now(self):
        n = m.schedule(self.base, 'corp\\boss', 'PC-1', '', 30, 'Now')
        self.assertEqual(m.phase(n), 'running')
        for call in (lambda: m.schedule(self.base, 'x', 'y', '', 30, 'Again'),):
            with self.assertRaisesRegex(ValueError, 'running already'):
                call()
        self.assertEqual(m.say(self.base, 'corp\\boss', ' half  done ')['status'], 'half done')
        n = m.end(self.base, 'corp\\boss')
        n = m.schedule(self.base, 'corp\\boss', 'PC-1', local(5), 30, 'Next')
        self.assertEqual([x['reason'] for x in n['before']], ['Now'])

    def test_what_is_refused(self):
        for q, why in (((local(-30), 30, 'x'), 'in the past'), ((local(60), 2, 'x'), 'duration'), ((local(60), 'x', 'x'), 'duration'), ((local(60), 30, ' '), 'what is done'), (('soon', 30, 'x'), 'day and time'),
                       ((local(100 * 1440), 30, 'x'), '90 days')):
            with self.assertRaisesRegex(ValueError, why):
                m.schedule(self.base, 'a', 'b', *q)

    def test_a_damaged_file(self):
        m.path(self.base).parent.mkdir(); m.path(self.base).write_text('{"id":')
        with self.assertRaises(OSError):
            m.read(self.base)
        self.assertEqual(service.held(self.base, 'x'), {})


class OnePC(App):
    """A PC with its own data folder: the screen, the rights and the refusals."""
    def test_the_screen(self):
        d = self.op('service-detail')
        self.assertEqual((d['maintenance']['phase'], d['shared'], d['published'], len(d['sessions'])), ('', False, None, 0))
        d = self.op('maintenance-save', start=local(30), minutes='60', reason='Backup of the drive', auto='1')
        self.assertEqual((d['maintenance']['phase'], d['maintenance']['mine'], d['maintenance']['away'], d['log'][0][2]), ('planned', True, False, 'Planned'))
        self.assertEqual(self.op('coord-status')['service']['maintenance']['reason'], 'Backup of the drive')
        d = self.op('maintenance-end')
        self.assertEqual((d['maintenance']['phase'], d['before'][0]['reason']), ('', 'Backup of the drive'))
        self.op('settings-group-save', name='Clerks', level='operator', subs='M164', release='0', upload='0')
        self.op('settings-user-save', account='corp\\clerk', group_name='Clerks', enabled='1')
        self.bridge._actor = 'corp\\clerk'
        for op in service.ADMIN:
            self.refused('requires a workspace administrator', op)


class TwoPCs(tse.TwoPCs):
    """PC a does maintenance, PC b is disconnected."""
    def looked(self, b):
        """What the app says once it has looked, however long that takes on this machine."""
        if b._desk._looking:
            b._desk._looking.join()
        b._desk._at = 0.0; b._desk.look(); b._desk._looking.join()
        return self.op(b, 'coord-status')

    def look(self, b):
        return self.looked(b)['service']['maintenance']

    def op(self, b, op, **q):
        r = b.call(op, {k: str(v) for k, v in q.items()})
        self.assertTrue(r['ok'], (op, r)); return r['value']

    def no(self, b, why, op, **q):
        r = b.call(op, {k: str(v) for k, v in q.items()})
        self.assertFalse(r['ok'], op); self.assertRegex(r['error'], why)

    def setUp(self):
        super().setUp()
        for b in (self.a, self.b):
            b._top = Path(b._sharing.root)
        self.boss = self.a._actor
        self.op(self.a, 'settings-group-save', name='Admins', level='admin', subs='', release='1', upload='1')
        self.op(self.a, 'settings-user-save', account='corp\\ben', group_name='Admins', enabled='1')
        self.b._sharing.sync(); self.b._actor = 'corp\\ben'

    def test_the_other_pc_is_disconnected_and_connects_again(self):
        self.op(self.b, 'coord-status')
        self.assertEqual(self.look(self.b)['phase'], '')
        self.op(self.a, 'maintenance-save', start='', minutes='30', reason='Moving files', auto='1')
        told = self.look(self.b)
        self.assertEqual((told['phase'], told['away'], told['mine'], told['reason']), ('running', True, False, 'Moving files'))
        # The one who does it goes on working, and the other PC neither sees it nor saves.
        before = self.b._sharing.sync()
        self.op(self.a, 'remark-add', texts=json.dumps(['During maintenance']))
        self.assertEqual((before, self.b._sharing.sync()), (0, 0))
        self.op(self.b, 'pool-list', size='25')
        self.no(self.b, 'Maintenance of the shared workspace is running.*Moving files', 'remark-add', texts=json.dumps(['x']))
        with self.assertRaisesRegex(ValueError, 'Maintenance'):
            self.b._sharing.run('x', lambda: 1)
        with self.assertRaisesRegex(ValueError, 'Maintenance'):
            self.b._sharing.area('objects')
        with self.assertRaisesRegex(ValueError, 'Maintenance'):
            self.b._coord.acquire(['config'], 'x')
        self.assertFalse(any(s['pc'] == self.b._coord.pc and s['account'] == 'corp\\ben' for s in self.op(self.a, 'service-detail')['sessions'] if self.a._coord.pc != self.b._coord.pc))
        self.assertEqual(self.op(self.b, 'coord-status')['sessions'], [])
        self.op(self.a, 'maintenance-say', text='Half done')
        self.assertEqual(self.look(self.b)['status'], 'Half done')
        # Over: connected again, with what was saved meanwhile.
        self.op(self.a, 'maintenance-end')
        status = self.looked(self.b); told = status['service']['maintenance']
        self.assertEqual((told['phase'], told['away']), ('', False))
        self.assertIn('Maintenance is over', ' '.join(n['text'] for n in status['notices']))
        self.b._sharing.sync()
        self.assertIn('During maintenance', self.op(self.b, 'accounts-lists')['remarks'])
        self.op(self.b, 'remark-add', texts=json.dumps(['After it']))
        self.a._sharing.sync()
        self.assertIn('After it', self.op(self.a, 'accounts-lists')['remarks'])

    def test_connecting_again_is_tried_until_it_works(self):
        """The copy on this PC is in use at the first look after the maintenance: the app stays disconnected, says so, and connects at the next look."""
        self.op(self.a, 'maintenance-save', start='', minutes='30', reason='Moving files', auto='1'); self.assertTrue(self.look(self.b)['away'])
        self.op(self.a, 'maintenance-end')
        with patch.object(self.b._sharing, 'resume', side_effect=OSError('in use')), self.assertLogs(level='ERROR'):
            status = self.looked(self.b)
        self.assertTrue(status['service']['maintenance']['away']); self.assertEqual([n for n in status['notices'] if 'over' in n['text']], []); self.no(self.b, '.', 'remark-add', texts=json.dumps(['x']))
        seen = []
        with patch.object(self.b._sharing, 'resume', lambda real=self.b._sharing.resume: (seen.append(self.b._desk.watch.away), real())):
            status = self.looked(self.b)
        self.assertEqual((seen, status['service']['maintenance']['away'], self.b._sharing.paused), ([True], False, '')); self.assertIn('Maintenance is over', ' '.join(n['text'] for n in status['notices']))
        self.op(self.b, 'remark-add', texts=json.dumps(['After it']))

    def test_a_folder_that_does_not_answer_holds_nobody_up(self):
        """Every request comes back while the folder still does not answer: how fast the PC is does not matter."""
        import threading
        answers, asked = threading.Event(), []
        for b in (self.a, self.b):
            b._desk._looking and b._desk._looking.join()  # the last one before is over
        with patch.object(m, 'read', lambda base: asked.append(1) or answers.wait(120) and {} or {}), patch.object(service, 'WAIT', .1):
            try:
                self.b._desk._at = 0.0; self.a._desk._at = time.monotonic()  # only b asks
                for _ in range(5):
                    self.op(self.b, 'pool-list', size='25')
                    self.assertTrue(self.b._desk._looking.is_alive())
                self.assertEqual((asked, answers.is_set()), ([1], False))  # and it is asked once, not by each of them
            finally:
                answers.set()
                self.b._desk._looking.join()

    def test_another_administrator_may_connect(self):
        self.op(self.a, 'maintenance-save', start='', minutes='30', reason='Moving files', auto='1')
        self.assertTrue(self.look(self.b)['away'])
        d = self.op(self.b, 'maintenance-through')
        self.assertEqual((d['maintenance']['phase'], d['maintenance']['away'], d['maintenance']['through']), ('running', False, True))
        self.op(self.b, 'remark-add', texts=json.dumps(['Both work on it']))

    def test_a_running_job_ends_first(self):
        self.op(self.a, 'maintenance-save', start='', minutes='30', reason='Moving files', auto='1')
        with patch.object(self.b, '_busy', lambda but=(): [dict(op='generate')]):
            told = self.look(self.b)
            self.assertEqual((told['away'], told['leaving']), (False, True))
            self.no(self.b, 'Maintenance', 'remark-add', texts=json.dumps(['x']))
        self.assertTrue(self.look(self.b)['away'])

    def test_the_workspace_is_another_one_afterwards(self):
        self.op(self.a, 'maintenance-save', start='', minutes='30', reason='New format', auto='1')
        self.assertTrue(self.look(self.b)['away'])
        import replica
        self.op(self.a, 'maintenance-end')
        with patch.object(replica, 'marker', lambda root: dict(id='other', app=replica.APP)):
            told = self.look(self.b)
            self.assertEqual(told['away'], True); self.assertIn('start it again', told['changed'])
            self.no(self.b, 'start it again', 'remark-add', texts=json.dumps(['x']))
        self.assertFalse(self.look(self.b)['away'])

    def test_who_opens_the_app_meanwhile(self):
        self.op(self.a, 'maintenance-save', start='', minutes='30', reason='Moving files', auto='1')
        self.assertEqual(service.held(self.a._top, 'corp\\ben')['reason'], 'Moving files')
        self.assertEqual(service.held(self.a._top, self.boss), {})
        self.op(self.a, 'maintenance-end')
        self.assertEqual(service.held(self.a._top, 'corp\\ben'), {})


for name in dir(tse.TwoPCs):  # the tests of the other file are not run again here
    if name.startswith('test_') and name not in TwoPCs.__dict__:
        setattr(TwoPCs, name, None)
del name


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for case in (Notice, OnePC, TwoPCs):
        suite.addTests(loader.loadTestsFromTestCase(case))
    return suite


if __name__ == '__main__':
    unittest.main()
