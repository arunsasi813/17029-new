"""Files of any size: no limit on the bytes of a file or the rows of a list, plain words when the drive or the memory is full, and a turn for
the other screens while a large file is read."""
import errno
import json
import shutil
import sqlite3
import threading
import time
import unittest
from collections import namedtuple
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import datastore
import desktop
import engine as e
import lookup
import short_over
import stopping
import uploads
from testkit import App, Home

Usage = namedtuple('Usage', 'total used free')
OF = ('Nominal', 'Sub Nominal', 'Financial Period', 'Financial Year', 'Accounted Value', 'Entered Value', 'Currency', 'Cost Center', 'Reconciliation Code', 'Feeder Ref No.', 'Source Module', 'Category', 'Batch Source')


class Sizes(App):
    def file(self, name, text):
        path = self.home.parent / f'{self.home.name}-{name}'; path.write_text(text, encoding='utf-8'); self.addCleanup(path.unlink, missing_ok=True); return path

    def of(self, name='OF SEP-26.tsv'):
        return self.file(name, '\t'.join(OF) + '\n' + '\t'.join(('17029', 'M164', 'SEP-26', '2026-27', '1.00', '1.00', 'AED', '0', 'X', 'Y', 'Trade', 'Z', 'SLP')) + '\n')

    def load(self, *paths, period='2026-09'):
        self.picks(list(paths)); listed = self.op('files-pick', role='Any')['files']
        return self.op('files-load', role='Any', items=json.dumps([dict(id=x['id'], role='OF', period=period) for x in listed]))['files']

    def test_a_file_far_above_the_old_limit(self):
        """A sparse start is no OF file, so the text of 160 MB is written: a heading, a line, and blank lines that are passed over."""
        path = self.of()
        with open(path, 'a', encoding='utf-8') as f:
            for _ in range(160):
                f.write((' ' * 1023 + '\n') * 1024)
        self.assertGreater(path.stat().st_size, 160 * 1024 * 1024); done, = self.load(path); self.assertTrue(done['ok'], done)
        with closing(e.db(self.home)) as c:
            self.assertEqual([tuple(r) for r in c.execute('SELECT role,row_count FROM files')], [('OF', 1)])

    def test_no_limit_is_left_in_the_code(self):
        for f in Path(__file__).parent.glob('*.py'):
            if not f.name.startswith('test_'):
                self.assertNotRegex(f.read_text(encoding='utf-8'), 'MAX_BYTES|MAX_FILES|150 MiB|128 MiB', f.name)

    def test_the_room_on_the_drive_is_checked_first(self):
        path = self.of(); size = path.stat().st_size
        with patch.object(shutil, 'disk_usage', lambda p: Usage(10 ** 12, 0, 2 * size)):  # a work copy and the original
            self.assertEqual(datastore.fits(self.home, path), size)
        with patch.object(shutil, 'disk_usage', lambda p: Usage(10 ** 12, 0, 2 * size - 1)):
            done, = self.load(path); self.assertFalse(done['ok']); self.assertRegex(done['text'], 'Loading it needs at least less than 1 MB free on the drive of .*, and less than 1 MB is free. Nothing was loaded.')
        with patch.object(shutil, 'disk_usage', side_effect=OSError):  # a drive that does not say
            self.assertEqual(datastore.fits(self.home, path), size)
        with self.assertRaisesRegex(ValueError, 'x.txt is empty'):
            datastore.fits(self.home, Path('x.txt'), 0)
        self.assertTrue(self.load(path)[0]['ok'])

    def test_a_full_drive_or_memory_is_told_and_the_next_file_still_loads(self):
        import duckdb
        try:
            c = sqlite3.connect(':memory:'); c.execute('PRAGMA max_page_count=1'); c.execute('CREATE TABLE t(x)'); c.execute('CREATE TABLE u(x)')
        except sqlite3.OperationalError as exc:
            whole = exc
        finally:
            c.close()
        drive, memory = 'The drive is full, so nothing was saved', 'This PC ran out of memory, so nothing was saved'
        for exc, text in ((OSError(errno.ENOSPC, 'No space left on device'), drive), (whole, drive), (duckdb.IOException('IO Error: Could not write file: No space left on device'), drive), (MemoryError(), memory),
                          (duckdb.OutOfMemoryException('Out of Memory Error: failed to allocate'), memory)):
            with self.subTest(repr(exc)):
                self.assertIn(text, datastore.full(exc)); real = uploads.load; seen = []
                def load(*a, **k):
                    seen.append(1)
                    if len(seen) == 1:
                        raise exc
                    return real(*a, **k)
                with patch.object(uploads, 'load', load):
                    one, two = uploads.load_all(self.home, [dict(role='OF', path=self.of(), period='2026-09')] * 2, 'u')['files']
                self.assertIn(text, one['text']); self.assertTrue(two['ok'], two)
        for exc in (OSError(errno.EACCES, 'denied'), sqlite3.OperationalError('no such table: x'), ValueError('x'), duckdb.CatalogException('x')):
            self.assertEqual(datastore.full(exc), '', repr(exc))
        with patch.object(uploads, 'load', side_effect=KeyError('x')), self.assertRaises(KeyError):
            uploads.load_all(self.home, [dict(role='OF', path=self.of(), period='2026-09')], 'u')

    def test_many_files_at_once(self):
        self.picks([self.of(f'OF {n}.tsv') for n in range(70)]); self.assertEqual(len(self.op('files-pick', role='Any')['files']), 70)

    def test_a_long_list_for_the_lookup(self):
        path = self.file('list.csv', 'Document,Amount\n' + ''.join(f'28{n:08d},1.00\n' for n in range(210_000))); self.picks(path)
        self.scope('M164'); self.item('2800209999', '5.00'); self.op('lookup-file')
        r = self.op('lookup-run', definition=json.dumps(dict(table='exception', rules=[[dict(field='doc', how='ticket', input='Document')]], columns=['doc', 'aed'], missing=False)))
        self.assertEqual([x[-2:] for x in r['rows']], [['2800209999', '5.00']])
        latin = self.file('l.csv', ''); latin.write_bytes('Name;Doc\nCaf\xe9;1\n'.encode('cp1252')); self.assertEqual(lookup.read_file(latin)['rows'], [['Café', '1']])


class ShortOver(Home):
    """The lines of an extract go into a work table and no longer into memory; what is found, kept and refused is the same."""
    def csv(self, *rows, name='s.csv', code='utf-8'):
        path = self.home / name; path.write_bytes(('Nominal,Sub Nom,System Ref No,Primary Reco Code,Base Amount\n' + ''.join(','.join(r) + '\n' for r in rows)).encode(code)); return path

    def test_two_extracts(self):
        ask = lambda path, day, proof=None, **q: short_over.replace(self.home, path, dict(nominal='41009', subnom='1', day=day, complete='1', aed='1', reason='month', **q), 'u', proof)
        short_over.configure(self.home, dict(nominal='41009', subnom='1', active='1', reason='x'), 'u')
        one = self.csv(('41009', '1', 'A', '1762858000001', '1.005'), ('41009', '1', 'B', 'none', '-2'), ('41009', '2', 'A', '', '9'), ('41009', '1', 'C', '2858000003', '3')); seen = ask(one, '2026-08-31')
        self.assertEqual({k: seen[k] for k in ('count', 'added', 'retained', 'absent', 'other', 'unlinked')}, dict(count=3, added=3, retained=0, absent=0, other=1, unlinked=1))
        ask(one, '2026-08-31', seen['proof'])
        two = self.csv(('41009', '1', 'B', 'none', '-2'), ('41009', '1', 'D', 'Caf\xe9', '4'), name='t.csv', code='cp1252'); seen = ask(two, '2026-09-30')
        self.assertEqual({k: seen[k] for k in ('count', 'added', 'retained', 'absent', 'other', 'unlinked')}, dict(count=2, added=1, retained=1, absent=2, other=0, unlinked=2))
        ask(two, '2026-09-30', seen['proof'])
        with closing(e.db(self.home)) as c:
            self.assertEqual([tuple(r) for r in c.execute('SELECT batch,ref,code,doc,aed,line FROM soc_line ORDER BY batch,ref')],
                             [(1, 'A', '1762858000001', '1762858000001', '1.01', 2), (1, 'C', '2858000003', '2858000003', '3.00', 5), (2, 'B', 'none', '', '-2.00', 2), (2, 'D', 'Café', '', '4.00', 3)])
            self.assertEqual([tuple(r) for r in c.execute('SELECT batch,old,ref FROM soc_archive ORDER BY ref')], [(2, 1, 'A'), (2, 1, 'C')])
        self.assertEqual(datastore.read_original(datastore.stored(self.home, 'objects', short_over.digest(two)[0])).read(), two.read_bytes())
        for rows, why in (((('41009', '1', 'A', '', '1'), ('41009', '1', 'A', '', '1')), 'CSV line 3: missing, overlong or duplicate'), ((('41009', '1', '', '', '1'),), 'CSV line 2: missing, overlong or duplicate'), ((('41009', '1', 'A', '', 'x'),), 'CSV line 2: invalid Base Amount')):
            with self.subTest(why), self.assertRaisesRegex(ValueError, why):
                ask(self.csv(*rows, name='bad.csv'), '2026-10-31')
        with closing(e.db(self.home)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM soc_batch').fetchone()[0], 2)

    def test_the_encoding_is_found_a_piece_at_a_time(self):
        for tail, code in ((b'', 'utf-8-sig'), ('é'.encode(), 'utf-8-sig'), (b'\xe9', 'cp1252'), (b'\xc3', 'cp1252')):
            path = self.home / 'c.csv'; path.write_bytes(b'x' * (1024 * 1024 - 1) + tail)
            with self.subTest(tail):
                self.assertEqual(short_over.digest(path)[1], code)


class Turns(unittest.TestCase):
    """A job that reads many lines steps aside while the page asks for something, and only then."""
    def pauses(self, passed=None):
        """How long the job sleeps at its turns within 200 lines. passed: the seconds since the page began to ask, None when it does not."""
        seen = []
        with stopping.under(stopping.Token()), patch.object(stopping, 'time', SimpleNamespace(sleep=seen.append, monotonic=time.monotonic)), \
                patch.object(stopping, '_guests', int(passed is not None)), patch.object(stopping, '_until', time.monotonic() + 3 - (passed or 0)):
            self.assertEqual(list(stopping.checked(range(200))), list(range(200)))
        return seen

    def test_it_steps_aside_only_for_a_screen(self):
        self.assertEqual((self.pauses(), self.pauses(0)), ([0] * 4, [stopping.PAUSE] * 4))
        self.assertEqual(self.pauses(4), [0] * 4)  # an answer that waits for the person does not hold up the job
        self.assertEqual(list(stopping.checked('ab')), ['a', 'b'])  # outside a job nothing waits

    def test_every_call_of_the_page_is_a_guest(self):
        seen = []
        with patch.object(desktop.Bridge, '_guard', lambda self, fn, *a: seen.append(stopping._guests)):
            b = object.__new__(desktop.Bridge); b._rest = lambda much: None; b.call('x', {})
        self.assertEqual((seen, stopping._guests), ([1], 0))

    def test_an_answer_beside_a_job_that_reads(self):
        stop = threading.Event()
        def read():
            with stopping.under(stopping.Token()):
                for _ in stopping.checked(iter(lambda: [x.upper().split() for x in ('a b', 'c d') * 20], None)):
                    if stop.is_set():
                        break
        t = threading.Thread(target=read); t.start()
        try:
            with closing(sqlite3.connect(':memory:')) as c, stopping.guest():
                a = time.perf_counter()
                for _ in range(300):
                    c.execute('SELECT 1').fetchone()
                self.assertLess(time.perf_counter() - a, 2.5)  # some hundredths of a second; without the turns up to several seconds
        finally:
            stop.set(); t.join()


if __name__ == '__main__':
    unittest.main()
