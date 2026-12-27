"""Temporary: how long a screen waits beside a load on Windows, for some ways to give it a turn."""
import sys, threading, time, types, tempfile, random; sys.path.insert(0, '.')
sys.modules.setdefault('webview', types.SimpleNamespace(FOLDER_DIALOG=20, OPEN_DIALOG=10, SAVE_DIALOG=30))
from contextlib import contextmanager
from pathlib import Path
import engine as e, desktop, of_feed, stopping, testkit, workspace
workspace.account = lambda: 'VM\\u'; tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); home = Path(tmp.name) / 'data'; home.mkdir(); b = desktop.Bridge(home); k = testkit.Home(); k.home = home; k.scope('M164')
R = random.Random(1); head = sorted(e.SPECS['OF'][1]) + ['Other 1', 'Other 2']; f = Path(tmp.name) / 'of.tsv'
pad = [''.join(R.choice('ABCDEFGHIJ 0123456789') for _ in range(40)) for _ in range(99)]
row = {'Nominal': '17029', 'Sub Nominal': 'M164', 'Financial Period': 'SEP-26', 'Accounted Value': '12.50', 'Entered Value': '12.50', 'Currency': 'AED'}
with open(f, 'w', encoding='utf-8') as o:
    o.write('\t'.join(head) + '\n')
    for i in range(400000): o.write('\t'.join(row.get(h, pad[(i + n) % 99]) for n, h in enumerate(head)) + '\n')
def ask(): t = time.perf_counter(); r = b.call('pool-list', dict(page='0', size='25')); assert r['ok'], r; return time.perf_counter() - t
real, now = stopping.checked, stopping._guests
def none(rows, every=2000): yield from rows
def zero(rows, every=2000):
    for n, r in enumerate(rows):
        if not n % 50: time.sleep(0)
        yield r
for name, way, pause in (('nothing', none, 0), ('sleep(0)', zero, 0), ('guest 1 ms', real, .001), ('guest 0.5 ms', real, .0005), ('guest 2 ms', real, .002)):
    stopping.checked, stopping.PAUSE = way, pause; stop, lines = [False], [0]
    def load():
        feed = of_feed.Feed()
        with stopping.under(stopping.Token()):
            while not stop[0]:
                for n, r in e.rows(f, 'OF'):
                    feed.add(r); lines[0] += 1
                    if stop[0]: break
    t = threading.Thread(target=load); t.start(); time.sleep(3); alone = lines[0] / 3; times = []; a, n = time.perf_counter(), lines[0]
    while time.perf_counter() - a < 12: times.append(ask()); time.sleep(.2)
    beside = (lines[0] - n) / (time.perf_counter() - a); stop[0] = True; t.join()
    print(f'{name:13s} answers {len(times):3d}, middle {sorted(times)[len(times) // 2] * 1000:6.0f} ms, longest {max(times) * 1000:6.0f} ms; lines/s alone {alone:,.0f}, while asked {beside:,.0f}', flush=True)
quiet = [ask() for _ in range(20)]; print(f'quiet: middle {sorted(quiet)[10] * 1000:.0f} ms'); b._close()
