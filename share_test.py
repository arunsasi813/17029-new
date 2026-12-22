"""--share-test FOLDER: prove shared data works on a real network folder, from several PCs at once.

Each run starts some clients (separate private copies, as if each were a PC) that save as fast as
they can into one test workspace in FOLDER\\share-test. Every save adds a row and changes one
shared counter, so lost or doubled saves show up. At the end every copy catches up and the run
prints a fingerprint of the data: all clients must agree, and when several PCs ran at the same
time their final fingerprints must match too (run --share-test once more on each PC with
--seconds 0 to compare after all have finished). Nothing outside FOLDER\\share-test is touched.
"""
import getpass
import socket
import statistics
import tempfile
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

import coord
import datastore
import replica


def _seed(local):
    with closing(datastore.connect(local, 'pool')) as c, c:
        c.execute('CREATE TABLE IF NOT EXISTS save_test(id INTEGER PRIMARY KEY, client TEXT NOT NULL, n INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS save_count(k TEXT PRIMARY KEY, v INTEGER NOT NULL)')
        c.execute("INSERT OR IGNORE INTO save_count VALUES('all', 0)")


def _workspace(root, say):
    """The test workspace in root: created by the first PC, joined by the others."""
    for _ in range(120):
        info = replica.marker(root)
        if info:
            return info['id']
        if not root.exists() or not any(root.iterdir()):
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory() as local:
                _seed(Path(local))
                try:
                    ident = replica.share(local, root)
                    say(f'Created the test workspace in {root}.')
                    return ident
                except replica.Unshared:
                    pass  # another PC is creating it at the same moment
        time.sleep(1)
    raise ValueError(f'{root} holds files but no finished test workspace. Delete the share-test folder and try again.')


def cli(folder, clients=4, seconds=60, say=print):
    root = Path(folder) / 'share-test'
    pc = socket.gethostname()
    say(f'Shared data test in {root}: {clients} clients on {pc} for {seconds} s.')
    replica.probe(Path(folder))
    say('The folder refuses to replace an existing file on rename, which shared saves rely on.')
    ident = _workspace(root, say)
    run = uuid.uuid4().hex[:8]  # this run's saves, apart from earlier runs and other PCs
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        copies = []
        for i in range(max(1, clients)):
            home = Path(tmp) / f'client{i}'
            t = time.monotonic()
            replica.join(root, home, ident)
            # Each client has its own lock session too, as each PC's app does (the 'save' lock keeps a
            # client that keeps losing from waiting for ever).
            co = coord.Coordinator(root / 'coord', getpass.getuser(), pc=f'{pc}#{i}')
            s = replica.Sharing(root, home, ident, account=getpass.getuser(), pc=f'{pc}#{i}', coordinator=co)
            datastore.share_with(s)
            s.sync()
            copies.append(s)
            say(f'Client {i}: copy ready in {time.monotonic() - t:.1f} s.')
        end = time.monotonic() + seconds
        lock = threading.Lock()

        def work(s, i):
            saves = tries = 0
            times, errors = [], []
            n = 0
            while time.monotonic() < end:
                n += 1
                attempt = [0]

                def save():
                    attempt[0] += 1
                    with closing(datastore.connect(s.home, 'pool')) as c, c:
                        c.execute('BEGIN IMMEDIATE')
                        c.execute('INSERT INTO save_test(client, n) VALUES(?, ?)', (f'{run}:{s.pc}', n))
                        c.execute("UPDATE save_count SET v=v+1 WHERE k='all'")
                t = time.monotonic()
                try:
                    s.run('share test', save)
                    saves += 1
                    times.append(time.monotonic() - t)
                except Exception as exc:  # reported below
                    errors.append(str(exc))
                tries += attempt[0]
            with lock:
                results.append(dict(client=i, saves=saves, tries=tries, times=times, errors=errors))
        threads = [threading.Thread(target=work, args=(s, i)) for i, s in enumerate(copies)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        # Other PCs may still be saving: bring every client to the same version before comparing.
        settle = time.monotonic() + 120
        while True:
            for s in copies:
                s.sync()
            versions = {s.info()['versions'].get('pool') for s in copies}
            if len(versions) == 1 or time.monotonic() > settle:
                break
        prints = set()
        for s in copies:
            with closing(datastore.connect(s.home, 'pool', readonly=True)) as c:
                prints.add(replica.fingerprint(c))
                rows = c.execute('SELECT count(*) FROM save_test').fetchone()[0]
                total = c.execute("SELECT v FROM save_count WHERE k='all'").fetchone()[0]
                mine = c.execute('SELECT count(*) FROM save_test WHERE client LIKE ?', (run + ':%',)).fetchone()[0]
                version = replica.state(c)['version']
        for s in copies:
            datastore.unshare(s)
            s.coordinator.stop()
    ok = True
    times = [x for r in results for x in r['times']]
    saves = sum(r['saves'] for r in results)
    retries = sum(r['tries'] for r in results) - saves - sum(len(r['errors']) for r in results)
    for r in sorted(results, key=lambda r: r['client']):
        say(f"Client {r['client']}: {r['saves']} saves, {len(r['errors'])} errors" + (f" (first: {r['errors'][0]})" if r['errors'] else ''))
    if times:
        times.sort()
        say(f'Save time: median {statistics.median(times) * 1000:.0f} ms, 95% under {times[int(len(times) * 0.95) - 1] * 1000:.0f} ms; '
            f'{retries} repeats after another client saved first.')
    if len(prints) != 1:
        ok = False
        say('FAIL: the clients\' copies differ after catching up.')
    if rows != total:
        ok = False
        say(f'FAIL: {rows} rows but the counter says {total}: a save was lost or doubled.')
    if mine != saves:
        ok = False
        say(f'FAIL: this PC made {saves} saves but {mine} are in the data.')
    say(f'Workspace version {version}, {rows} saves from all PCs. Fingerprint {next(iter(prints))[:16]}'
        ' (compare with the other PCs after all have finished).')
    say('PASS' if ok and not any(r['errors'] for r in results) else 'FAIL')
    return 0 if ok else 1
