"""What a step with many lines took, the app gives back when it rests, so the PC has it for other programs."""
import contextlib
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import datastore
import desktop
import pool
from testkit import MONTH

LINES = 60_000
KEEPS = 40  # MB a session may hold on to; it was 11 on Linux and 20 on Windows with more lines


def own():
    """The memory only this process uses, in MB: what the Task Manager shows for it."""
    if os.name == 'nt':
        class Counters(ctypes.Structure):
            _fields_ = [('size', ctypes.c_uint32), ('faults', ctypes.c_uint32)] + [(n, ctypes.c_size_t) for n in (
                'peak_working', 'working', 'peak_paged', 'paged', 'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile', 'private')]
        k, x = ctypes.WinDLL('kernel32'), Counters()
        x.size = ctypes.sizeof(x)
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.K32GetProcessMemoryInfo.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32)
        assert k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(x), x.size)
        return x.private / 1e6
    words = Path('/proc/self/status').read_text().split()
    return int(words[words.index('RssAnon:') + 1]) / 1000


def session(folder):
    """A session of the app in a process of its own: what it uses after each step, before and after giving back."""
    folder = Path(folder)
    with contextlib.closing(datastore.duck()) as db:  # loads the engine, and pandas where that is installed
        db.execute('SELECT ?', [1]).fetchall()
    out = [['start', own(), own()]]
    bridge = desktop.Bridge(folder / 'data')
    bridge.REST = 3600

    def step(name, op, **q):
        t = time.time()
        r = bridge.call(op, {k: str(v) for k, v in q.items()})
        while r['ok'] and isinstance(r['value'], dict) and set(r['value']) == {'id'}:
            job = bridge.call('job', r['value'])
            if not job['ok'] or job['value']['state'] != 'running':
                r = dict(job, value=job['ok'] and job['value']['result'])
                break
            time.sleep(.02)
        assert r['ok'], r
        value, r = r['value'], None
        t, before = time.time() - t, own()
        datastore.give_back()
        out.append([f'{name} {t:.1f} s', before, own()])
        return value
    files = {'LG': folder / 'LG.txt', 'EMD': folder / 'EMD.csv'}
    bridge._dialog = lambda *a, **k: [files[k['slot']]] if k.get('slot') in files else folder / 'out.xlsx'
    with open(files['LG'], 'w') as f:
        f.write('Account Code|JV Source|Other Reference|Reference No|Fin. Year|Cost Centre|Reco. Code|Currency Code|Amount|Amount in Default Currency\n')
        f.writelines(f'41008-135|PAX Level2|176-{2850000000 + i * 7919 % 4000000}-{1 + i % 4}|{i:07d}|26-27|1|1|USD|{i % 900}.25|{i % 900 * 3}.67\n' for i in range(LINES))
    with open(files['EMD'], 'w') as f:
        f.write('EMD Number,Linked Ticket,Currency,Amount FC,Amount AED\n')
        f.writelines(f'176{4500000000 + i},176{2850000000 + i * 104729 % 4000000},AED,{i % 700}.10,{i % 700}.10\n' for i in range(LINES))
    with contextlib.closing(pool.db(folder / 'data')) as c, c:
        c.execute("INSERT INTO scope(sub,last,active,balance) VALUES('M164',?,1,'0')", (MONTH,))
        for i in range(LINES // 2):
            for sign in ('', '-') if i % 2 else ('',):
                pool.insert(c, 'M164', MONTH, 'SLP', f'{2850000000 + i}', '2611934556', '', 'AED', f'{sign}{i % 900}.25', f'{sign}{i % 900}.25', 'SLP3209.txt', i, 'open', gl_date='09/18/2026', tag='Sale')
    out.append(['data written', own(), own()])
    for role in files:
        items = [dict(id=x['id'], role=role, period=MONTH) for x in step(f'look at {role}', 'files-pick', role=role)['files']]
        step(f'load {role}', 'files-load', role=role, items=json.dumps(items))
    step('page', 'ref-search', role='LG')
    step('search', 'ref-search', role='LG', doc='%5000%')
    step('EMD search', 'emd-search', doc='%5000%')
    step('export LG', 'register-export', role='LG', period=MONTH)
    for _ in range(2):
        step('reconcile', 'reco-generate', sub='M164', tolerance='0.01', mode='exchange')
        step('360', '360-search', doc='2850000001')
        step('offset search', 'reco-offsets', doc='2850000003')
        step('inter check', 'open-check', kind='inter')
        step('export pool', 'export-pool')
        step('export offsets', 'export-offsets', sub='M164', period=MONTH)
        step('page', 'ref-search', role='LG')
    bridge._close()
    print(json.dumps(out))


class Memory(unittest.TestCase):
    @unittest.skipIf(os.environ.get('PROJECT17029_INPUTS') or os.environ.get('PROJECT17029_PACK'), 'the same there')
    def test_a_session_gives_back_what_its_steps_took(self):
        with tempfile.TemporaryDirectory() as folder:
            r = subprocess.run([sys.executable, __file__, folder], capture_output=True, text=True, cwd=Path(__file__).parent)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        steps = json.loads(r.stdout.splitlines()[-1])
        text = '\n'.join(f'{name:<24}{before:6.0f} MB, after giving back {after:6.0f} MB' for name, before, after in steps)
        for name, before, after in steps:
            self.assertLess(after, before + 1, text)
            self.assertLess(after, steps[0][1] + KEEPS, text)

    def test_pythons_attribute_cache_lets_go_of_names_made_anew(self):
        name = ''.join(('a_name_', 'made_anew'))
        held = sys.getrefcount(name)
        hasattr(self, name)  # as DuckDB's binding does with each error it looks at
        datastore.give_back()
        self.assertEqual(sys.getrefcount(name), held)

    def test_it_is_given_back_when_the_app_rests(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        datastore.duck().close()  # by something before
        with mock.patch.object(desktop.Bridge, 'REST', .2), mock.patch.object(datastore, 'give_back') as given:
            b = desktop.Bridge(Path(folder.name))
            self.addCleanup(b._close)

            def rested():
                """How often it was given back once nothing more came: a slow PC may take seconds over the job before."""
                until = time.time() + (0 if b._resting is None and not b._jobs else 20)
                while time.time() < until and not given.call_count:
                    time.sleep(.02)
                time.sleep(.8)
                n = given.call_count
                given.reset_mock()
                return n
            self.assertTrue(b.call('settings-status', {})['ok'])
            self.assertEqual(rested(), 0, 'a call that read no line files')
            for _ in range(3):
                datastore.duck().close()
                self.assertTrue(b.call('settings-status', {})['ok'])
            self.assertEqual(rested(), 1, 'once, after the last of them')
            self.assertTrue(b.call('open-check', {'kind': 'inter'})['ok'])
            self.assertEqual(rested(), 1, 'after a job')
            with mock.patch.object(desktop.workspace, 'permissions', side_effect=lambda *a, real=desktop.workspace.permissions: time.sleep(.4) or real(*a)):
                self.assertTrue(b.call('settings-status', {})['ok'])
            self.assertEqual(rested(), 1, 'after a slow call')


if __name__ == '__main__':
    session(sys.argv[1])
