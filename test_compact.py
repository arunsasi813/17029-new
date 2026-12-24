"""The one-time upgrade to the slim tables: nothing a screen shows is lost, and it runs once."""
import gzip
import json
import tempfile
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest import mock

import compact
import datastore
import engine as e
import linefiles
import offsets
import pool
import related
import short_over
import ticket360
import tickets
import view360
from testkit import held_lines

IDENTITY = json.dumps(['176', '0000000001', 'P1', 'O1', 'VISA', '2026-09-01', 'M1'], separators=(',', ':'))

OLD_INPUTS = '''
DROP TABLE IF EXISTS ccd; DROP TABLE IF EXISTS ref_line; DROP TABLE IF EXISTS soc_line; DROP TABLE IF EXISTS paid_row;
CREATE TABLE ccd(file_id INTEGER NOT NULL REFERENCES files(id), line INTEGER NOT NULL, invoice TEXT NOT NULL, currency TEXT NOT NULL, amount TEXT NOT NULL, carrier TEXT, doc TEXT, batch TEXT, PRIMARY KEY(file_id,line));
CREATE INDEX ccd_invoice ON ccd(invoice,currency,file_id);
CREATE TABLE gen_ccd_done(file INTEGER PRIMARY KEY);
CREATE TABLE gen_ccd(file INTEGER,line INTEGER,inv TEXT,ccy TEXT,doc TEXT,charge TEXT,billed TEXT,tag TEXT,charge_ccy TEXT,identity TEXT, PRIMARY KEY(file,line));
CREATE INDEX gen_ccd_invoice ON gen_ccd(inv,ccy,file);
CREATE TABLE ref_line(role TEXT,digest TEXT,file INTEGER REFERENCES ref_upload(id),line INTEGER,doc TEXT,carrier TEXT,coupon TEXT,account TEXT,ccy TEXT,fc TEXT,aed TEXT,raw TEXT,PRIMARY KEY(role,digest)) WITHOUT ROWID;
CREATE INDEX ref_doc ON ref_line(role,doc,carrier,file,line);
CREATE INDEX ref_file ON ref_line(file,line);
CREATE TABLE soc_line(batch INTEGER,ref TEXT,code TEXT,doc TEXT,aed TEXT,line INTEGER,raw TEXT,PRIMARY KEY(batch,ref)) WITHOUT ROWID;
CREATE INDEX soc_doc ON soc_line(doc,batch);
CREATE TABLE paid_row(file INTEGER REFERENCES paid_file(id),line INTEGER,ticket TEXT,fc TEXT,PRIMARY KEY(file,line));
CREATE INDEX paid_ticket ON paid_row(ticket,file);
'''
OLD_POOL = '''
DROP TABLE IF EXISTS ticket_link; DROP TABLE IF EXISTS ticket_file; DROP TABLE IF EXISTS opening_history_item;
CREATE TABLE ticket_link(reissued TEXT PRIMARY KEY, original TEXT NOT NULL, period TEXT NOT NULL, source TEXT NOT NULL, actor TEXT NOT NULL, uploaded TEXT NOT NULL);
CREATE INDEX ticket_reissued_suffix ON ticket_link(substr(reissued,4)) WHERE length(reissued)=13;
CREATE INDEX ticket_original_suffix ON ticket_link(substr(original,4)) WHERE length(original)=13;
CREATE INDEX ticket_parent ON ticket_link(original,reissued);
CREATE INDEX ticket_item_doc ON item(doc,state,sub);
CREATE TABLE opening_history_item(event INTEGER REFERENCES opening_history(id),payload TEXT NOT NULL);
'''


def downgrade(home):
    """Give a workspace the tables an older version of the app made (empty)."""
    with closing(e.db(home)) as c:
        ticket360.schema(c); short_over.schema(c); related.paid_schema(c)
        c.commit()
        c.executescript(OLD_INPUTS)
    with closing(offsets.connect(home)) as c:
        tickets.prepare(c)
        c.commit()
        c.executescript(OLD_POOL)


def ccd_text(rows):
    head = sorted(e.SPECS['CCD'][1] | set(e.CCD_IDENTITY) | {'Charge Amount', 'Charge Currency'})
    base = {'Invoice/Credit Note': '100000/26-27', 'Carrier Numeric Code': '176', 'Billing Currency': 'usd', 'Billed Amount': '10.005', 'Sale/Refund': 'Sale',
            'Process Date': '2026-09-02', 'File Name': 'b', 'Payment Reference Number': 'P', 'Payment Method': 'VISA', 'Transaction Date': '2026-09-01',
            'Acquirer Account': 'M1', 'Charge Amount': '36.73', 'Charge Currency': 'AED'}
    return '\n'.join(['|'.join(head)] + ['|'.join((base | r).get(k, 'O') for k in head) for r in rows]).encode()


class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        downgrade(self.home)
        objects = self.home / 'objects'; objects.mkdir(exist_ok=True)
        self.original = ccd_text([{'Document Number': '1'}, {'Document Number': '2', 'Sale/Refund': 'Refund'}, {'Document Number': '3', 'Charge Amount': 'x'}])
        self.sha = sha256(self.original).hexdigest()
        (objects / self.sha).write_bytes(self.original)
        slp = lambda ref, **k: json.dumps({'Other Reference': ref, 'Reference No': '0101', 'JV Source': 'PAX', 'Remarks': 'long text'} | k)
        with closing(e.db(self.home)) as c, c:
            for f, sha in ((1, 'a' * 64), (2, self.sha), (3, 'c' * 64)):
                c.execute("INSERT INTO files(id,role,coverage,kind,name,sha,row_count) VALUES(?,'CCD',?,'official',?,?,1)", (f, f'2026-0{f}', f'ccd{f}.dlt', sha))
            c.executemany('INSERT INTO ccd VALUES(?,?,?,?,?,?,?,?)', [(1, 2, '1000002627R', 'USD', '-10.01', '176', '1', 'batch'), (3, 2, '1000002627R', 'USD', '-1.00', '176', '9', 'batch')]
                          + [(2, n, '1000002627R', 'USD', a, '176', str(n - 1), 'batch') for n, a in ((2, '-10.01'), (3, '10.01'), (4, '-10.01'))])
            c.execute('INSERT INTO gen_ccd_done VALUES(1)')
            c.execute('INSERT INTO gen_ccd VALUES(1,2,?,?,?,?,?,?,?,?)', ('1000002627R', 'USD', '1', '-36.73', '-10.01', 'Sale', 'AED', IDENTITY))
            for f, role in ((1, 'LG'), (2, 'RAF')):
                c.execute("INSERT INTO ref_upload(id,role,period,name,sha,actor,codes,accepted,duplicates,unlinked) VALUES(?,?,'2026-09',?,?,'x','[]',?,0,0)", (f, role, role + '.txt', role, 3 - f + 1 if f == 1 else 1))
            raws = [('LG', 1, 5, '2858263650', '176', '1', slp('176-2858263650-1')), ('LG', 1, 6, '2858263651', '176', '', slp('176 - 2858263651')),
                    ('LG', 1, 7, '', '', '', slp('Unallocated é')), ('RAF', 2, 5, '2858263650', '176', '1', slp('176-2858263650-1'))]
            c.executemany('INSERT INTO ref_line VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', [(role, sha256(raw.encode()).hexdigest(), f, n, doc, carrier, coupon, '41008-135', 'USD', '2.00', '7.32', raw)
                                                                                  for role, f, n, doc, carrier, coupon, raw in raws])
            c.execute("INSERT INTO soc_account VALUES('16064','00000',1,1,3)")
            for b in (1, 2, 3):
                c.execute("INSERT INTO soc_batch(id,n,s,day,name,sha,actor,reason,retained,added,absent,unlinked,prior) VALUES(?,'16064','00000',?,?,?,'x','r',1,1,1,0,?)", (b, f'2026-0{b}-28', f'{b}.csv', str(b), b - 1 or None))
            for b, refs in ((1, 'AB'), (2, 'BC'), (3, 'CD')):
                c.executemany("INSERT INTO soc_line VALUES(?,?,'1762858263650','1762858263650','1.00',2,'{}')", [(b, r) for r in refs])
            c.executemany('INSERT INTO soc_archive VALUES(?,?,?)', [(2, 1, 'A'), (3, 2, 'B')])
            c.execute("INSERT INTO paid_file(id,period,sha,name,actor) VALUES(1,'2026-09','p','paid.xlsx','x')")
            c.execute("INSERT INTO paid_row VALUES(1,2,'1762858263650','5.00')")
        with closing(offsets.connect(self.home)) as c, c:
            c.execute("INSERT INTO scope VALUES('M164','2026-08',1,'5')")
            c.executemany('INSERT INTO ticket_link VALUES(?,?,?,?,?,?)', [('1762858263650', '1762858263649', '2026-08', 'a.csv', 'x', 't1'), ('1762858263652', '1762858263651', '2026-08', 'a.csv', 'x', 't1'),
                                                                        ('1762858263653', '1762858263650', '2026-09', 'b.csv', 'y', 't2')])
            c.execute("INSERT INTO opening_history(id,sub,action,period,balance,reason,actor) VALUES(4,'M164','amend','2026-08','5','r','x')")
            c.executemany('INSERT INTO opening_history_item VALUES(4,?)', [(json.dumps({'doc': d, 'aed': '1'}),) for d in ('é1', '2')])
        run = self.home / 'exception-runs' / ('d' * 32); run.mkdir(parents=True)
        (run / 'detail.jsonl').write_bytes(b'["M164","2026-09"]\n'); (run / 'summary.json').write_text('[]')

    def test_upgrade_keeps_what_the_screens_show(self):
        self.assertTrue(compact.needed(self.home))
        message = compact.migrate(self.home)
        self.assertIn('Storage was reduced once', message)
        self.assertFalse(compact.needed(self.home)); self.assertIsNone(compact.migrate(self.home))
        rows = held_lines(self.home, 'ccd', 'file_id,line,amount,charge,charge_ccy,tag,identity', order='file_id,line')
        with closing(e.db(self.home)) as c:
            names = {r[0] for r in c.execute('SELECT name FROM sqlite_master')}
            self.assertEqual([tuple(r) for r in c.execute('SELECT batch,ref FROM soc_line ORDER BY batch,ref')], [(1, 'A'), (2, 'B'), (3, 'C'), (3, 'D')])
        self.assertFalse(names & {'gen_ccd', 'gen_ccd_done', 'ccd', 'ref_line', 'paid_row'} or any(n.startswith(compact.TEMP) for n in names))
        self.assertTrue({'soc_doc', linefiles.CATALOG} <= names)
        # File 1 from the generation index, file 2 read again from its original, file 3 (original missing) without identity.
        self.assertEqual(rows[0], (1, 2, '-10.01', '-36.73', 'AED', 'Sale', e.ccd_identity(IDENTITY)))
        self.assertEqual([r[2:6] for r in rows[1:4]], [('-10.01', '-36.73', 'AED', 'Sale'), ('10.01', '36.73', 'AED', 'Refund'), ('-10.01', None, None, 'Sale')])
        self.assertEqual(rows[4][3:], (None, None, None, None))
        report = next(self.home.glob('17029-storage-*.txt')).read_text(encoding='utf-8')
        self.assertIn('ccd3.dlt: its archived original is missing', report)
        self.assertIn('Lines in files', report)
        lg = ticket360.reference(self.home, 'LG')
        self.assertEqual([r[10:] for r in lg['rows']], [['176-2858263650-1', '0101', 'PAX'], ['176 - 2858263651', '0101', 'PAX'], ['Unallocated é', '0101', 'PAX']])
        self.assertEqual(view360.collect(self.home, '1762858263650')['original'], '1762858263649')
        self.assertEqual([r[:6] for r in tickets.search(self.home)['rows']], [['1762858263649', '1762858263650', '1762858263649', '2026-08', 'a.csv', 'x'],
                         ['1762858263651', '1762858263652', '1762858263651', '2026-08', 'a.csv', 'x'], ['1762858263650', '1762858263653', '1762858263649', '2026-09', 'b.csv', 'y']])
        self.assertEqual(short_over.listing(self.home, dict(view='archive'))['total'], 2)
        self.assertEqual(related.paid_search(self.home, '1762858263650')['total'], 1)
        with closing(pool.db(self.home)) as c:
            event, lines, payload = c.execute('SELECT event,lines,payload FROM opening_history_item').fetchone()
        self.assertEqual((event, lines, [r['doc'] for r in pool.kept_lines(payload)]), (4, 2, ['é1', '2']))

    def test_a_line_loaded_before_is_still_a_duplicate(self):
        head = sorted(e.SPECS['SLP'][1])
        row = {'Reference No': '1', 'Other Reference': '176-2858263655-1', 'Account Code': '41061', 'Currency Code': 'USD', 'Amount': '2', 'Amount in Default Currency': '7', 'JV Source': 'PAX'}
        raw = json.dumps({k: row.get(k, '') for k in head}, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        with closing(e.db(self.home)) as c, c:
            c.execute("INSERT INTO ref_line VALUES('RAF',?,2,9,'2858263655','176','1','41061','USD','2.00','7.00',?)", (sha256(raw.encode()).hexdigest(), raw))
        compact.migrate(self.home)
        path = self.home / 'again.txt'
        path.write_text('|'.join(head) + '\n' + '\n'.join('|'.join((row | k).get(x, '') for x in head) for k in ({}, {'Amount': '3'})), encoding='utf-8')
        result = ticket360.upload(self.home, 'RAF', path, '2026-10', 'x')
        self.assertEqual((result['inserted'], result['duplicates']), (1, 1))

    def test_files_are_compressed_and_still_read(self):
        damaged = self.home / 'objects' / ('e' * 64); damaged.write_bytes(b'not this content')
        compact.migrate(self.home)
        kept = self.home / 'objects' / self.sha
        self.assertTrue(datastore.is_packed(kept)); self.assertLess(kept.stat().st_size, len(self.original))
        with datastore.read_original(kept) as f:
            self.assertEqual(f.read(), self.original)
        self.assertEqual(len(list(e.rows(kept, 'CCD'))), 3)
        self.assertEqual(damaged.read_bytes(), b'not this content')  # its name is not its checksum: left alone
        run = self.home / 'exception-runs' / ('d' * 32)
        self.assertEqual(sorted(p.name for p in run.iterdir()), ['detail.jsonl.gz', 'summary.json'])
        with datastore.open_text(datastore.run_file(run, 'detail.jsonl'), 'utf-8') as f:
            self.assertEqual(f.read(), '["M164","2026-09"]\n')

    def test_a_drive_without_room_is_refused_before_anything_is_done(self):
        with mock.patch('shutil.disk_usage', lambda folder: mock.Mock(free=2 << 20)):
            with mock.patch.object(compact, '_backup', side_effect=AssertionError('started')):
                compact.room(self.home, 1 << 20)
                with self.assertRaisesRegex(ValueError, r'needs about 11\.0 MB free on the drive of .*, and 2\.0 MB is free'):
                    compact.room(self.home, 10 << 20)
        with mock.patch('shutil.disk_usage', lambda folder: mock.Mock(free=5)):
            with self.assertRaisesRegex(ValueError, 'free on the drive'):
                compact.migrate(self.home)
        self.assertFalse((self.home / 'backups').exists())
        self.assertTrue(compact.needed(self.home))

    def test_a_backup_is_kept_and_a_failure_changes_nothing(self):
        with mock.patch.object(linefiles, 'move_in', side_effect=RuntimeError('stopped')):
            with self.assertRaisesRegex(RuntimeError, 'stopped'):
                compact.migrate(self.home)
        self.assertTrue(compact.needed(self.home))
        with closing(datastore.connect(self.home, 'inputs', readonly=True)) as c:
            self.assertEqual(c.execute('SELECT count(*), max(batch) FROM ccd').fetchone()[:], (5, 'batch'))
            self.assertEqual(c.execute('SELECT count(raw) FROM ref_line').fetchone()[0], 4)
        compact.migrate(self.home)
        copy = sorted((self.home / 'backups').glob('before-compact-*/pilot.sqlite.gz'))[0]
        restored = self.home / 'restored.sqlite'; restored.write_bytes(gzip.decompress(copy.read_bytes()))
        with closing(datastore.scratch(restored)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM gen_ccd').fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
