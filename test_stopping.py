"""Stopping a job: it ends soon wherever it is, nothing half done is saved, and what was saved before stays."""
import threading
import time
from contextlib import closing
from unittest import mock

import datastore
import desktop
import engine
import jobs
import pool
import report_style
import stopping
from testkit import App


class Stopping(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M205')

    def begin(self, fn, op='generate'):
        """A job of the app that does fn. Returns its id once fn has begun."""
        began = threading.Event()
        self.bridge._tl.op = op
        try:
            ident = self.bridge._start(lambda: (began.set(), fn())[1])['id']
        finally:
            self.bridge._tl.op = None
        self.assertTrue(began.wait(90))
        return ident

    def stop(self, ident):
        self.op('job-stop', id=ident); at = time.monotonic(); job = self.bridge._jobs[ident]
        while not job.done():
            self.assertLess(time.monotonic() - at, 90, 'it goes on')
            time.sleep(.02)
        return self.op('jobs-all')['past'][0]

    def subs(self):
        return [r[0] for r in self.sql('SELECT comment FROM item ORDER BY id')]

    def test_a_question_to_a_database(self):
        def ask():
            with closing(pool.db(self.home)) as c, c:
                c.execute('BEGIN IMMEDIATE'); c.execute("UPDATE item SET comment='changed'")
                c.execute('WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<3000000000) SELECT sum(i) FROM n').fetchone()

        def duck():
            datastore.duck().execute('SELECT sum(a.range*b.range) FROM range(10000000) a, range(100000) b WHERE a.range%7<>b.range%5').fetchone()
        self.item('2858000001', '1.00')
        for fn in (ask, duck):
            with self.subTest(fn.__name__):
                ident = self.begin(fn); time.sleep(.3)
                last = self.stop(ident)
                self.assertEqual((last['state'], last['text'], self.subs()), ('stopped', 'Stopped. Nothing was saved.', ['']))
                self.assertEqual(self.bridge.call('job', dict(id=ident))['error'], 'Stopped. Nothing was saved.')

    def test_what_catches_everything_cannot_save_either(self):
        self.item('2858000001', '1.00'); go = threading.Event()

        def stubborn():
            with closing(pool.db(self.home)) as c, c:
                c.execute('BEGIN IMMEDIATE'); c.execute("UPDATE item SET comment='half'"); go.wait(90)
                try:
                    stopping.check()
                except BaseException:
                    pass
        ident = self.begin(stubborn); self.op('job-stop', id=ident); go.set()
        self.assertEqual((self.stop(ident)['state'], self.subs()), ('stopped', ['']))

    def test_what_was_saved_before_stays(self):
        self.item('2858000001', '1.00'); wait = threading.Event()

        def steps():
            for n in range(1000):
                with closing(pool.db(self.home)) as c, c:
                    c.execute('UPDATE item SET comment=?', (f'step {n}',))
                wait.set(); self.bridge._say(f'{n + 1} of 1000'); time.sleep(.01)
        ident = self.begin(steps); wait.wait(90)
        now = self.op('jobs-all')['running'][0]; self.assertEqual((now['name'], now['state'], now['stop']), ('Generating exceptions', 'runs', True))
        last = self.stop(ident)
        self.assertEqual(last['text'], 'Stopped. What it had finished before is saved, nothing after it.'); self.assertRegex(self.subs()[0], r'step \d+')

    def test_a_save_that_began_is_finished(self):
        self.item('2858000001', '1.00'); inside, go = threading.Event(), threading.Event()

        class Slow:
            def before_commit(self, c, dataset):
                inside.set(); go.wait(90)

        def save():
            c = pool.db(self.home); c._replica = Slow()
            with closing(c), c:
                c.execute("UPDATE item SET comment='whole'")
            return 'saved'
        ident = self.begin(save); inside.wait(90); self.op('job-stop', id=ident); time.sleep(.3); go.set()
        self.assertEqual(self.stop(ident)['state'], 'done'); self.assertEqual(self.subs(), ['whole'])

    def test_rows_that_are_read_and_written(self):
        path = self.home.parent / f'{self.home.name}.xlsx'; self.addCleanup(path.unlink, missing_ok=True)

        def endless():
            n = 0
            while True:
                n += 1; yield ['x', n]

        def write():
            with report_style.Book(path, 'Long') as b:
                b.sheet('Rows', ('A', 'B'), endless())
        ident = self.begin(write, 'export-pool'); time.sleep(.2); self.assertEqual(self.stop(ident)['state'], 'stopped')
        self.assertFalse(path.exists())

    def test_a_stopped_generation_leaves_no_folder(self):
        import generation
        area = datastore.area(self.home, 'exception-runs'); began = threading.Event()

        def slow(*a, **k):
            began.set()
            while True:
                stopping.check(); time.sleep(.01)
        self.table('OF', '2026-09', [self.of('Spreadsheet', '1.00')])
        with mock.patch.object(generation, 'generate', slow):
            ident = self.bridge.call('generate', dict(subs='M164', from_period='2026-09', to_period='2026-09'))['value']['id']; self.assertTrue(began.wait(90)); self.assertEqual(len([*area.iterdir()]), 1)
            self.assertEqual(self.stop(ident)['state'], 'stopped')
        self.assertEqual([*area.iterdir()], [])

    def test_some_are_not_stopped(self):
        go = threading.Event(); ident = self.begin(lambda: go.wait(90), 'year-delete')
        self.assertFalse(self.op('jobs-all')['running'][0]['stop']); self.refused('cannot be stopped half way', 'job-stop', id=ident); go.set()

    def test_the_list_names_what_ran(self):
        r = self.op('reco-generate', sub='M164', tolerance='0', mode='no-line'); self.assertEqual(r['auto'], 0)
        last = self.op('jobs-all')['past'][0]; self.assertEqual((last['name'], last['state'], last['text']), ('Reconciliation', 'done', '0 groups offset, 0 proposals wait for approval.'))
        self.op('job-stop', id='gone')  # ended meanwhile: nothing happens

    def test_every_job_has_a_name(self):
        import re
        text = open(desktop.__file__, encoding='utf-8').read()
        ops = set(re.findall(r"op=='([a-z0-9-]+)'[^\n]*(?:\n(?!        if op)[^\n]*)*?_start\(", text))
        self.assertGreater(len(ops), 60); self.assertEqual([x for x in sorted(ops) if jobs.called(x) == 'A job of this window'], [])


if __name__ == '__main__':
    import unittest
    unittest.main()
