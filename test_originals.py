"""The untouched copies of uploaded files: kept with the upload, downloaded byte for byte, cleared by the month of the upload."""
import io
from contextlib import closing
from datetime import datetime
from pathlib import Path

import datastore
import engine as e
import loaded
import originals
import pool
import storage
import uploads
from testkit import App, Home

NOW = datetime.now().strftime('%Y-%m')


class Copies(Home):
    def put(self, name, data):
        path = self.home.parent / f'{self.home.name}-in-{name}'
        path.write_bytes(data)
        self.addCleanup(path.unlink, missing_ok=True)
        return path

    def slp_text(self, amount='5'):
        return self.text_of('SLP', [self.slp('0101', amount)])

    def text_of(self, role, rows):
        sep, need = e.SPECS[role]
        cols = sorted(set(need) | {k for r in rows for k in r})
        return ('\r\n'.join([sep.join(cols)] + [sep.join(r.get(k, '') for k in cols) for r in rows]) + '\r\n').encode()

    def out(self, q, **more):
        dest = self.home.parent / f'{self.home.name}-out'
        self.addCleanup(dest.unlink, missing_ok=True)
        r = originals.save(self.home, q, dest, **more)
        return r['name'], dest.read_bytes()

    def test_every_kind_is_kept_as_it_came(self):
        self.scope('M164')
        given = {}
        def load(role, name, data, period='2026-09', **more):
            path = self.put(name, data)
            uploads.load(self.home, role, path, period, 'corp\\ana', **more)
            given[role] = path.name, data
        load('SLP', 'slp.txt', self.slp_text(), subs='M164')
        load('CCD', 'c.dlt', self.text_of('CCD', [self.ccd_line('0000000001', '5')]))
        load('OF', 'of.tsv', self.text_of('OF', [self.of('RAPID', '5')]))
        load('Exchange rates', 'rates.csv', b'Currency,Month,Rate\r\nEUR,2026-09,4.01\r\n')
        load('Reissue', 'reissue.csv', b'ORIGINAL TICKET,DOCUMENT\r\n1762858000001,1762858000002\r\n', columns=None)
        load('EMD', 'emd.csv', b'EMD,Currency,Amount\r\n1762858000009,AED,5\r\n', columns=None)
        listed = {f['kind']: f for f in originals.listing(self.home)}
        self.assertEqual({k: (f['name'], f['bytes'], f['month'], f['by']) for k, f in listed.items()}, {k: (name, len(data), NOW, 'corp\\ana') for k, (name, data) in given.items()})
        for kind, (name, data) in given.items():
            self.assertEqual(self.out(dict(key=listed[kind]['key'])), (name, data), kind)
            self.assertEqual(self.out(dict(role=kind, id=listed[kind]['ref'])), (name, data), kind)
        for f in loaded.files(self.home):
            self.assertTrue(f['original'], f['role'])
        self.assertNotIn('original', loaded.files(self.home, ('inputs.original',))[0])
        self.assertEqual({f['kind'] for f in originals.listing(self.home, ('reissue.view', 'inputs.view'))}, {'Exchange rates', 'EMD'})
        with self.assertRaisesRegex(ValueError, 'switched off'):
            self.out(dict(role='EMD', id=listed['EMD']['ref']), off=('emd.view',))

    def test_nothing_is_kept_of_a_refused_upload(self):
        path = self.put('bad.txt', b'not an SLP file')
        with self.assertRaises(ValueError):
            uploads.load(self.home, 'SLP', path, '2026-09', 'ana', subs='M164')
        self.assertEqual((originals.listing(self.home), originals.months(self.home)), ([], []))

    def test_the_same_file_takes_the_space_once(self):
        with closing(e.db(self.home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            for name in ('one.txt', 'two.txt'):
                originals.keep(c, self.home, self.put(name, b'the same'), 'SLP', name, 'ana')
        self.assertEqual((len(originals.listing(self.home)), originals.months(self.home)), (2, [[NOW, 1, 8]]))
        for f in originals.listing(self.home):
            self.assertEqual(self.out(dict(key=f['key'])), (f['name'], b'the same'))

    def test_clearing_a_month(self):
        """The app goes on working, and what it needs itself can still be downloaded from its own copy."""
        data = self.slp_text()
        uploads.load(self.home, 'SLP', self.put('one.txt', data), '2026-09', 'ana', subs='M164')
        uploads.load(self.home, 'Exchange rates', self.put('r.csv', b'Currency,Month,Rate\r\nEUR,2026-09,4.01\r\n'), '', 'ana')
        keys = [f['key'] for f in originals.listing(self.home)]
        self.assertEqual(storage.status(self.home)['originals'][0][:2], [NOW, 2])
        for month, count, said in ((NOW, 1, 'changed meanwhile'), ('2020-01', 1, 'changed meanwhile'), ('../x', 1, 'Choose a month')):
            with self.assertRaisesRegex(ValueError, said):
                originals.clear(self.home, month, count, 'ben')
        done = originals.clear(self.home, NOW, 2, 'ben')
        self.assertEqual((done['removed'], done['left'], originals.months(self.home), originals.listing(self.home)), (2, 0, [], []))
        self.assertFalse((datastore.area(self.home, originals.FOLDER) / NOW).exists())
        for key in keys:
            with self.assertRaisesRegex(ValueError, 'cleared'):
                self.out(dict(key=key))
        files = {f['role']: f for f in loaded.files(self.home)}
        self.assertEqual({k: f['original'] for k, f in files.items()}, {'SLP': True, 'Exchange rates': False})
        self.assertEqual(self.out(dict(role='SLP', id=files['SLP']['id']))[1], data)  # unpacked from the app's own copy
        with self.assertRaisesRegex(ValueError, 'not available'):
            self.out(dict(role='Exchange rates', id=files['Exchange rates']['id']))
        with closing(e.db(self.home)) as c:
            self.assertRegex(c.execute('SELECT cleared FROM original_file').fetchone()[0], r'^\d{4}-\d\d-\d\d \d\d:\d\d ben$')

    def test_a_changed_copy_is_not_given_as_the_original(self):
        uploads.load(self.home, 'SLP', self.put('one.txt', self.slp_text()), '2026-09', 'ana', subs='M164')
        path = next(p for p in datastore.area(self.home, originals.FOLDER).rglob('*') if p.is_file())
        path.write_bytes(path.read_bytes().replace(b'5', b'6'))
        with self.assertRaisesRegex(ValueError, 'was changed in the folder'):
            self.out(dict(role='SLP', id=1))
        with self.assertRaisesRegex(ValueError, 'outside the data folder'):
            originals.save(self.home, dict(role='SLP', id=1), self.home / 'x.txt')

    def test_a_long_name(self):
        self.assertEqual((originals._short('a' * 300 + '.xlsx'), originals._short('short.txt')), ('a' * 115 + '.xlsx', 'short.txt'))


class Screen(App):
    def test_lists_are_kept_and_downloaded(self):
        """What is kept of a list is what was read when it was chosen, also when the file changes before it is applied."""
        self.scope('M164')
        with closing(pool.db(self.home)) as c, c:
            uid = c.execute('SELECT line_uid FROM item WHERE id=?', (pool.insert(c, 'M164', '2026-08', 'SLP', '2858000001', '', '', 'AED', '1', '1.00', 'x', 1, 'open'),)).fetchone()[0]
        self.assertEqual(self.op('originals'), [])
        path = self.home.parent / f'{self.home.name}-notes.csv'
        self.addCleanup(path.unlink, missing_ok=True)
        data = f'Line ID,Comment\r\n{uid},checked\r\n'.encode()
        path.write_bytes(data); self.picks(path)
        self.op('notes-file')
        path.write_bytes(b'something else')
        found = self.op('notes-check', columns='{"uid":0,"comment":1}')
        self.op('notes-apply', proof=found['proof'])
        f, = self.op('originals')
        self.assertEqual((f['kind'], f['name'], f['bytes']), ('List of comments and final remarks', path.name, len(data)))
        self.assertEqual(self.op('original-save', key=f['key']), dict(name=path.name, bytes=len(data)))
        self.assertEqual(path.read_bytes(), data)
        self.refused('changed meanwhile', 'originals-clear', month=NOW, count='7')
        self.assertEqual(self.op('originals-clear', month=NOW, count='1')['removed'], 1)
        self.refused('not available', 'original-save', key=f['key'])


if __name__ == '__main__':
    import unittest
    unittest.main()
