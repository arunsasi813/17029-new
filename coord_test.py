"""Test the write locks on a real shared folder before relying on them.

Run on one PC, or on several PCs at the same time against the same empty folder:
    Project_17029_Desktop.exe --coord-test \\\\server\\share\\17029-lock-test
Options: --clients 12 (simulated users on this PC), --seconds 60 (how long to run).

Simulated users repeatedly take locks on a few test scopes. Inside each lock they:
  1. create work/<scope>/inside only if absent: finding it already there means two holders at once;
  2. read work/<scope>/count, add one and write it back: a lost update shows as a wrong count;
  3. publish catalog/v<n>.json only if absent, quoting the lock number and the new count.
Afterwards the catalog is checked: versions must be contiguous, and for every scope the lock
numbers must rise and the counts must run 1, 2, 3, ... with nothing missing or repeated.
At the same time one simulated user takes a lock and then stops its heartbeat without
releasing, as a crashed or sleeping PC would. Another must take over within 60 seconds,
and the stopped one must detect that it lost the lock.
The plan's gate is no violation, no lost or duplicate publish, and takeover within 60 seconds.
"""
import json
import os
import random
import re
import sys
import threading
import time
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import coord

MARKER = 'lock-test.json'


def _read_count(path):
    obj = coord._read(path)
    return int(obj.get('count', 0)) if obj else 0


class _Catalog:
    """Publish by creating the next version file only if absent, as the planned catalog will."""

    def __init__(self, folder):
        self.dir = folder / 'catalog'
        self.next = 1

    def publish(self, record):
        while True:
            path = self.dir / f'v{self.next:08d}.json'
            if coord._create(path, dict(record, version=self.next)):
                self.next += 1
                return self.next - 1
            self.next += 1


def _client(folder, index, pc, end, scopes, timings, result, lock):
    c = coord.Coordinator(folder / 'coord', f'lock-test-{index}', pc, **timings)
    catalog = _Catalog(folder)
    rng = random.Random()
    done = busy = 0
    waits = []
    try:
        while time.monotonic() < end:
            scope = rng.choice(scopes)
            t0 = time.monotonic()
            try:
                c.acquire([scope], 'Lock test')
            except coord.LeaseBusy:
                busy += 1
                time.sleep(rng.uniform(0, 0.03))
                continue
            waits.append(time.monotonic() - t0)
            try:
                number = c.fence(scope)
                work = folder / 'work' / scope
                if not coord._create(work / 'inside', dict(session=c.session, number=number)):
                    with lock:
                        result['violations'].append(f'{scope}: lock {number} found another holder inside')
                count = _read_count(work / 'count') + 1
                time.sleep(rng.uniform(0, 0.01))
                coord._write(work / 'count', dict(count=count, number=number, session=c.session))
                catalog.publish(dict(scope=scope, number=number, count=count, session=c.session, pc=pc))
                coord._unlink(work / 'inside')
                done += 1
            finally:
                c.finish([scope])
    except Exception as exc:  # report, do not hide
        with lock:
            result['errors'].append(f'client {index}: {type(exc).__name__}: {exc}')
    finally:
        c.stop()
        with lock:
            result['done'] += done
            result['busy'] += busy
            result['waits'].extend(waits)


def _takeover(folder, pc, timings, result, limit):
    scope = 'test-t' + sha256((pc + str(os.getpid())).encode()).hexdigest()[:8]
    holder = coord.Coordinator(folder / 'coord', 'lock-test-crash', pc, **timings)
    taker = coord.Coordinator(folder / 'coord', 'lock-test-taker', pc, **timings)
    try:
        holder.acquire([scope], 'Crash test')
        taker.status()  # the taker watches heartbeats from now on, as an open app does
        time.sleep(timings['heartbeat'] * 2)
        try:
            taker.acquire([scope], 'Crash test')
            result['takeover'] = 'taken while the holder was alive'
            return
        except coord.LeaseBusy:
            pass
        with holder._lock:  # the holder's PC "crashes": its heartbeat stops, nothing is released
            holder._halt = True
        holder._wake.set()
        holder._thread.join()
        crashed = time.monotonic()
        while True:
            try:
                taker.acquire([scope], 'Crash test')
                break
            except coord.LeaseBusy:
                if time.monotonic() - crashed > limit:
                    result['takeover'] = f'not taken over within {limit:.0f} seconds'
                    return
                time.sleep(min(1.0, timings['heartbeat']))
        result['takeover_seconds'] = round(time.monotonic() - crashed, 1)
        # The holder "wakes up": it must find out that it lost the lock and refuse to publish.
        try:
            holder.fence(scope)
            result['takeover'] = 'old holder could still publish after the takeover'
        except ValueError:
            result['takeover'] = 'ok'
        taker.finish([scope])
    except Exception as exc:
        result['takeover'] = f'{type(exc).__name__}: {exc}'
    finally:
        taker.stop()
        holder._held.clear()
        holder.stop()


def verify(folder):
    """Check every publish in the folder, from this PC and any other that ran the test."""
    problems = []
    versions = []
    for name in coord._names(folder / 'catalog'):
        m = re.fullmatch(r'v([0-9]{8})\.json', name)
        if m:
            obj = coord._read(folder / 'catalog' / name)
            versions.append((int(m[1]), obj))
    versions.sort(key=lambda x: x[0])
    numbers = [v for v, _ in versions]
    if numbers != list(range(1, len(numbers) + 1)):
        problems.append('catalog versions are not contiguous')
    per_scope = {}
    for v, obj in versions:
        if not obj or 'scope' not in obj:
            problems.append(f'catalog version {v} is empty or damaged')
            continue
        per_scope.setdefault(obj['scope'], []).append((v, obj))
    for scope, rows in sorted(per_scope.items()):
        nums = [o['number'] for _, o in rows]
        counts = [o['count'] for _, o in rows]
        if any(b <= a for a, b in zip(nums, nums[1:])):
            problems.append(f'{scope}: lock numbers do not rise in publish order (fencing failed)')
        if counts != list(range(1, len(counts) + 1)):
            problems.append(f'{scope}: counts run {counts[:3]}... instead of 1, 2, 3 (lost or repeated update)')
        final = _read_count(folder / 'work' / scope / 'count')
        if final != len(counts):
            problems.append(f'{scope}: final count {final} but {len(counts)} publishes')
    return dict(versions=len(numbers), scopes=len(per_scope), problems=problems)


def run(folder, clients=12, seconds=60, scopes=6, *, heartbeat=coord.HEARTBEAT, stale=coord.STALE,
        takeover=True, limit=60.0):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / MARKER
    if not marker.exists():
        if any(folder.iterdir()):
            raise ValueError('Use an empty folder for the lock test (it must not be a live workspace).')
        coord._create(marker, dict(created=coord.stamp(), purpose='Project 17029 lock test'))
    pc = str(os.environ.get('COMPUTERNAME') or coord.socket.gethostname() or 'PC')[:64]
    timings = dict(heartbeat=heartbeat, stale=stale)
    result = dict(violations=[], errors=[], done=0, busy=0, waits=[], takeover='not run')
    lock = threading.Lock()
    names = [f'test-s{i + 1}' for i in range(scopes)]
    started = time.monotonic()
    end = started + seconds
    threads = [threading.Thread(target=_client, args=(folder, i, pc, end, names, timings, result, lock), daemon=True)
               for i in range(clients)]
    if takeover:
        threads.append(threading.Thread(target=_takeover, args=(folder, pc, timings, result, limit), daemon=True))
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - started
    check = verify(folder)
    waits = sorted(result['waits'])
    ok = (not result['violations'] and not result['errors'] and not check['problems']
          and (not takeover or result['takeover'] == 'ok') and result['done'] > 0)
    lines = [
        f'Project 17029 lock test: {"PASSED" if ok else "FAILED"}',
        f'Folder: {folder}',
        f'PC: {pc}   Simulated users: {clients}   Time: {elapsed:.0f} s   Finished: {datetime.now():%Y-%m-%d %H:%M:%S}',
        f'Locked updates by this PC: {result["done"]} ({result["done"] / max(elapsed, 1):.1f} per second); refused while busy: {result["busy"]}',
        f'Time to take a free lock: median {1000 * waits[len(waits) // 2]:.0f} ms, slowest {1000 * waits[-1]:.0f} ms' if waits else 'No lock was taken.',
        f'Publishes checked in the folder (all PCs): {check["versions"]} across {check["scopes"]} scopes',
        f'Two holders at once: {len(result["violations"])}',
        f'Lost or repeated updates and ordering problems: {len(check["problems"])}',
    ]
    if takeover:
        lines.append(f'Crashed holder taken over after: {result.get("takeover_seconds", "-")} s (limit {limit:.0f} s); '
                     f'result: {result["takeover"]}')
    for title, rows in (('Problems', check['problems']), ('Two holders', result['violations']), ('Errors', result['errors'])):
        if rows:
            lines.append(f'{title}:')
            lines.extend('  ' + r for r in rows[:20])
    lines.append('Run the same command on two or three PCs at once against the same folder to test the share between PCs.')
    text = '\n'.join(lines)
    report_dir = folder / 'reports'
    report_dir.mkdir(exist_ok=True)
    safe_pc = re.sub(r'[^A-Za-z0-9_.-]', '_', pc)
    (report_dir / f'{safe_pc}-{datetime.now():%Y%m%d-%H%M%S}.txt').write_text(text + '\n', encoding='utf-8')
    return dict(passed=ok, text=text, result=result, check=check)


def cli(folder, clients=12, seconds=60):
    """Entry point for desktop.py --coord-test. Shows the report even in the windowed EXE."""
    try:
        if not 1 <= clients <= 64 or not 5 <= seconds <= 3600:
            raise ValueError('Use --clients 1 to 64 and --seconds 5 to 3600.')
        report = run(folder, clients, seconds)
        text, passed = report['text'], report['passed']
    except (OSError, ValueError) as exc:
        text, passed = f'Project 17029 lock test could not run: {exc}', False
    if sys.stdout:
        print(text)
    if sys.platform == 'win32' and getattr(sys, 'frozen', False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, 'Project 17029 lock test', 0x40 if passed else 0x10)
    return 0 if passed else 1
