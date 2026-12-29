import sqlite3, threading, time, unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from tempfile import TemporaryDirectory

import coord, coord_ops, coord_test, datastore

FAST = dict(heartbeat=0.05, stale=0.4, idle=0.6, later=0.3, ui_timeout=0.3)


class CoordTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root = Path(tmp.name).resolve()

    def make(self, account, pc, **kw):
        c = coord.Coordinator(self.root, account, pc, **(FAST | kw)); self.addCleanup(c.stop); return c

    def take_eventually(self, c, scope, limit=5.0):
        end = time.monotonic() + limit
        while True:
            try: return c.acquire([scope], 'test')
            except coord.LeaseBusy:
                if time.monotonic() > end: raise
                time.sleep(0.02)

    def test_one_holder_and_refusal_names_holder(self):
        a, b = self.make('corp\\alice', 'PC-A'), self.make('corp\\bob', 'PC-B')
        a.acquire(['sub-M164'], 'Manual reconciliation')
        with self.assertRaises(coord.LeaseBusy) as cm: b.acquire(['sub-M164'], 'Monthly release')
        self.assertIn('corp\\alice on PC-A', str(cm.exception)); self.assertIn('Manual reconciliation', str(cm.exception))
        b.acquire(['sub-M692'], 'Monthly release')  # another subnominal is not blocked
        a.acquire(['sub-M164'], 'again'); a.finish(['sub-M164']); self.assertTrue(a.holds('sub-M164'))
        a.finish(['sub-M164']); self.assertFalse(a.holds('sub-M164'))
        self.assertEqual(b.acquire(['sub-M164'], 'Monthly release'), ['sub-M164'])
        self.assertGreater(b.fence('sub-M164'), 1)

    def test_all_or_none(self):
        a, b = self.make('a', 'PC-A'), self.make('b', 'PC-B')
        a.acquire(['sub-M5'], 'x')
        with self.assertRaises(coord.LeaseBusy): b.acquire(['sub-M6', 'sub-M4', 'sub-M5'], 'y')
        self.assertFalse(b.holds('sub-M4')); self.assertFalse(b.holds('sub-M6'))
        with self.assertRaises(ValueError): b.acquire(['../evil'], 'y')

    def test_takeover_after_silence_and_old_holder_refused(self):
        a, b = self.make('a', 'PC-A'), self.make('b', 'PC-B')
        a.acquire(['sub-M164'], 'Manual reconciliation')
        number = a.fence('sub-M164')
        with a._lock: a._halt = True  # PC-A freezes: no heartbeat, nothing released
        a._wake.set(); a._thread.join()
        with self.assertRaises(coord.LeaseBusy): b.acquire(['sub-M164'], 'Release')
        t0 = time.monotonic(); self.take_eventually(b, 'sub-M164')
        self.assertGreaterEqual(time.monotonic() - t0, 0.25)
        self.assertEqual(b.fence('sub-M164'), number + 1)
        with self.assertRaises(ValueError): a.fence('sub-M164')  # the late publish is refused
        self.assertIn('taken over by b on PC-B', a._notices[-1]['text'])
        events = {e['event'] for e in b.events()}; self.assertIn('takeover', events)
        a._held.clear()

    def test_force_release_request_and_reply(self):
        a, b, admin = self.make('a', 'PC-A'), self.make('b', 'PC-B'), self.make('admin', 'PC-X')
        a.acquire(['inputs'], 'Input upload'); a.finish(['inputs'], keep=True)
        self.assertIn('Asked a', b.request('inputs'))
        self.assertEqual([r['account'] for r in a.status()['requests']], ['b'])
        a.reply('inputs', b.session, 'decline')
        self.assertIn('declined', b.status()['notices'][0]['text'])
        b.request('inputs'); a.reply('inputs', b.session, 'release'); self.assertFalse(a.holds('inputs'))
        self.assertIn('released', b.status()['notices'][0]['text'])
        b.acquire(['inputs'], 'Input upload')
        with self.assertRaises(ValueError): admin.force_release('inputs', '')
        self.assertIn('Released Inputs from b', admin.force_release('inputs', 'stuck after a crash'))
        self.assertFalse(b._verify('inputs')); self.assertIn('stuck after a crash', b._notices[-1]['text'])
        admin.acquire(['inputs'], 'Input upload')

    def test_screen_hold_idle_and_leave(self):
        a, b = self.make('a', 'PC-A'), self.make('b', 'PC-B')
        a.acquire(['sub-M1'], 'Manual reconciliation', group='manual'); a.finish(['sub-M1'], keep=True)
        a.acquire(['sub-M2'], 'Manual reconciliation', group='manual'); a.finish(['sub-M2'], keep=True)
        self.assertFalse(a.holds('sub-M1'))  # moving to another subnominal releases the first
        self.assertEqual(a.leave(), ['M2']); self.assertFalse(a.holds('sub-M2'))
        a.acquire(['sub-M3'], 'Manual reconciliation'); a.finish(['sub-M3'], keep=True)
        end = time.monotonic() + 90
        while a.holds('sub-M3') and time.monotonic() < end: time.sleep(0.05)
        self.assertFalse(a.holds('sub-M3')); self.take_eventually(b, 'sub-M3', 1.0)

    def test_parallel_writers_never_overlap(self):
        clients = [self.make(f'u{i}', 'PC', stale=3.0) for i in range(8)]  # no takeover wanted here
        inside, bad, count = {}, [], {'n': 0}
        guard = threading.Lock(); end = time.monotonic() + 1.0
        def work(c):
            while time.monotonic() < end:
                try: c.acquire(['sub-M9'], 'x')
                except coord.LeaseBusy: time.sleep(0.001); continue
                try:
                    with guard:
                        if inside.get('sub-M9'): bad.append(c.session)
                        inside['sub-M9'] = c.session
                    value = count['n']; time.sleep(0.001); count['n'] = value + 1
                    with guard: inside['sub-M9'] = None
                finally: c.finish(['sub-M9'])
        threads = [threading.Thread(target=work, args=(c,)) for c in clients]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(bad, []); self.assertGreater(count['n'], 10)

    def test_numbers_continue_across_shards_and_lagging_view(self):
        a = self.make('a', 'PC-A', shard=3)
        for _ in range(10): a.acquire(['config'], 'x'); a.finish(['config'])
        b = self.make('b', 'PC-B', shard=3)
        with b._lock: b._known['config'] = 4  # a view that lags behind
        b.acquire(['config'], 'x'); self.assertEqual(b.fence('config'), 11)
        shards = sorted(p.name for p in (self.root / 'leases' / 'config').iterdir())
        self.assertNotIn('000000', shards)  # old numbers tidied away

    def test_presence_shows_sessions_and_is_removed_on_stop(self):
        a, b = self.make('a', 'PC-A'), self.make('b', 'PC-B')
        a.status('page-manual'); s = b.status('page-reco')
        self.assertEqual(sorted(x['account'] for x in s['sessions']), ['a', 'b'])
        a.stop(); self.assertFalse((self.root / 'presence' / f'{a.session}.json').exists())

    def test_commit_refused_once_lock_is_lost(self):
        a, admin = self.make('a', 'PC-A'), self.make('admin', 'PC-X')
        a.acquire(['sub-M164'], 'Manual reconciliation')
        data = self.root / 'data'
        with closing(datastore.connect(data, 'pool')) as c:
            c.execute('CREATE TABLE t(x)'); c.commit()
            with datastore.fenced(a.guard(['sub-M164'])):
                with c: c.execute('INSERT INTO t VALUES(1)')  # still held: saved
                admin.force_release('sub-M164', 'test')
                with self.assertRaises(coord.LeaseLost) as cm:
                    with c: c.execute('INSERT INTO t VALUES(2)')
            self.assertIn('not saved', str(cm.exception))
            self.assertEqual([r[0] for r in c.execute('SELECT x FROM t')], [1])
            with c: c.execute('INSERT INTO t VALUES(3)')  # outside the call: no lock involved
        self.assertIn('released by admin', a._notices[-1]['text'])

    def test_unreachable_share_is_not_proof_of_holding(self):
        a = self.make('a', 'PC-A')
        a.acquire(['sub-M164'], 'x')
        with mock.patch.object(coord, '_read', side_effect=OSError(53, 'The network path was not found')):
            self.assertGreater(a.fence('sub-M164'), 0)  # the heartbeat waits and sees
            with self.assertRaises(coord.LeaseLost) as cm: a.fence('sub-M164', strict=True)
        self.assertIn('cannot be reached', str(cm.exception)); self.assertTrue(a.holds('sub-M164'))

    def test_lock_test_harness_passes(self):
        report = coord_test.run(self.root / 'share', clients=4, seconds=1.5, heartbeat=0.1, stale=2.0, limit=15)
        self.assertTrue(report['passed'], report['text']); self.assertIn('PASSED', report['text'])
        self.assertTrue(any((self.root / 'share' / 'reports').iterdir()))
        with self.assertRaises(ValueError): coord_test.run(self.root, clients=1, seconds=1)  # not empty


class BridgeLockTest(unittest.TestCase):
    def test_write_refused_while_other_session_holds_subnominal(self):
        import desktop
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); data = Path(tmp.name).resolve()
        a = desktop.Bridge(data); self.addCleanup(a._close); b = desktop.Bridge(data); self.addCleanup(b._close)
        a._coord.acquire([coord.sub_scope('M164')], 'Manual reconciliation'); a._coord.finish(['sub-M164'], keep=True)
        r = b.call('subnominal-save', {'sub': 'M164', 'active': '0', 'reason': 'test'})
        self.assertFalse(r['ok']); self.assertIn('is in use by', r['error'])
        status = b.call('coord-status', {'page': 'page-admin'})['value']
        self.assertEqual([(x['label'], x['live']) for x in status['leases']], [('M164', True)])
        self.assertTrue(b.call('coord-request', {'scope': 'sub-M164'})['ok'])
        incoming = a.call('coord-status', {})['value']['requests']
        self.assertEqual(len(incoming), 1)
        self.assertTrue(a.call('coord-reply', {'scope': 'sub-M164', 'session': incoming[0]['session'], 'decision': 'release'})['ok'])
        r = b.call('subnominal-save', {'sub': 'M164', 'active': '0', 'reason': 'test'})
        self.assertTrue(r['ok'], r); b._jobs[r['value']['id']].exception()
        self.assertFalse(b._coord.holds('sub-M164'))  # returned when the job ended
        self.assertFalse(b.call('coord-force', {'scope': 'sub-M164'})['ok'])

    def test_running_job_cannot_save_after_losing_its_lock(self):
        import desktop, pool
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); data = Path(tmp.name).resolve()
        a = desktop.Bridge(data); self.addCleanup(a._close); b = desktop.Bridge(data); self.addCleanup(b._close)
        gate, started = threading.Event(), threading.Event()

        def work():
            started.set(); gate.wait(90)
            with closing(pool.db(data)) as c, c:
                c.execute("INSERT INTO scope VALUES('M164','2026-09',1,'0')")
            return 'saved'
        job = coord_ops.run(a, 'subnominal-save', {'sub': 'M164'}, lambda: a._start(work))
        self.assertTrue(started.wait(90)); self.assertTrue(a._coord.holds('sub-M164'))
        b._coord.force_release('sub-M164', 'administrator test')
        gate.set()
        with self.assertRaises(coord.LeaseLost): a._jobs[job['id']].result(120)  # refused while creating the pool
        fds = Path('/proc/self/fd')
        if fds.is_dir():  # the opener closed its connection when setup was refused (datastore.prepared)
            open_files = []
            for fd in fds.iterdir():
                try: open_files.append(fd.readlink().name)
                except OSError: pass
            self.assertNotIn(datastore.path(data, 'pool').name, open_files)
        with closing(pool.db(data)) as c:
            self.assertIsNone(c.execute("SELECT 1 FROM scope WHERE sub='M164'").fetchone())

    def test_lock_folder_errors_are_plain(self):
        c = coord.Coordinator(Path('/nonexistent-share/coord'), 'a', 'PC-A'); self.addCleanup(c.stop)
        self.assertIn('held open by another program', coord_ops.unreachable(c, PermissionError(13, 'denied')))
        self.assertIn('cannot be reached', coord_ops.unreachable(c, OSError(53, 'The network path was not found')))

    def test_panel_script_is_added_to_page(self):
        html = coord_ops.inject(Path(__file__).with_name('index.html').read_text(encoding='utf-8'))
        self.assertIn('<script id="coord-ui">', html); self.assertLess(html.index('coord-ui'), html.rindex('</body>'))


if __name__ == '__main__':
    unittest.main()
