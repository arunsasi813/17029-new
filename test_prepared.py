"""Document 360 in advance: a prepared answer is what a search gives, or it is not used."""
import hashlib
import json
import random
import sqlite3
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import engine as e
import offsets
import pool
import prepared
import registers
import sides
import test_register_values
import test_shared_app
import view360
import workspace
from testkit import App

T = lambda n: f'{2858000000 + n}'
plain = lambda x: json.loads(json.dumps(x))


class Base(test_register_values.Registers, App):
    """A workspace with every register, and the option switched on."""
    def setUp(self):
        App.setUp(self)
        self.user = workspace.account()
        self.scope('M164', 'M205')
        few = mock.patch.object(prepared, 'PLACES', 8)  # quicker; test_two_apps_share_the_work has all of them
        few.start(); self.addCleanup(few.stop)
        self.bridge._ahead.look = lambda now=False: None  # these tests make the files themselves
        prepared.switch(self.home, True, 'ana')

    def bring(self):
        return prepared.bring(self.home)

    def same(self, docs, ready=None, hide=()):
        """The prepared answers of these documents are those of a search. ready: whether they have to be there, None when they need not. Returns how many were."""
        got = {d: prepared.answer(self.home, d, hide) for d in docs}
        if ready is not None:
            self.assertEqual({d: x is not None for d, x in got.items()}, dict.fromkeys(docs, ready))
        used = {d: x for d, x in got.items() if x is not None}
        for d, want in self.search(used, hide).items():
            self.assertEqual(plain(used[d]), plain(want), d)
        return len(used)

    def search(self, docs, hide=()):
        """view360.collect() of several documents, with the databases opened once. One that is refused is left out."""
        out = {}
        with view360.reading(self.home) as r:
            for d in docs:
                try:
                    out[d] = view360.told(self.home, view360.gather(r, d), d, hide)
                except ValueError:
                    pass
        return out

    def answerable(self):
        """The tickets that are open now, without those a search refuses, such as when a row it needs is missing."""
        with closing(offsets.connect(self.home)) as c:
            return list(self.search([n for some in prepared.wanted(c).values() for n in some]))

    def rich(self):
        """Lines and what can be said on them, in every table a search reads. Returns the open tickets."""
        rnd = random.Random(4)
        docs = [T(n) for n in (1, 2, 3, 10, 11, 20, 30, 40, 50, 60)]
        for d in docs:
            for sub in ('M164', 'M205')[:rnd.choice((1, 2))]:
                self.item(rnd.choice(('', '176', '176-')) + d, str(rnd.randrange(-900, 900)), sub=sub, tag='Sale')
        self.item(T(71), '5', state='offset'); self.item(T(72), '-5', state='offset')
        self.slp('RAF', (T(1), '10.00'), (T(12), '3.00'), ('176' + T(20), '7.50')); self.slp('LG', (T(2), '4.00')); self.emd((f'176{T(30)}', 1, '176' + T(1), 'USD', '9.00')); self.paid((T(40), '6.00'), (T(9), '1.00'))
        self.short((T(50), '2.50'), (T(3), '1.25')); self.links((T(1), T(2)), (T(2), T(80)), (T(60), T(81)))
        with closing(offsets.connect(self.home)) as c, c:
            lines = [dict(r) for r in c.execute('SELECT id,line_uid,sub,doc,aed,state FROM item ORDER BY id')]
            c.execute("INSERT INTO entry(id,sub,month,remark,comment,docs,lines,debit,ref,actor,payload) VALUES('E000001','M164','2026-09','RAF','',1,1,'10.00','OF-7','ana',?)", (e_payload(lines[0]),))
            for n, x in enumerate(lines):
                if n % 3 == 0:
                    c.execute('INSERT INTO item_account(line_uid,account,to_sub,entry,actor) VALUES(?,?,?,?,?)', (x['line_uid'], 'RAF', '', 'E000001' if n == 0 else '', 'ana'))
                if n % 4 == 1:
                    c.execute('INSERT INTO annotation_audit(line_uid,actor,source,before_json,after_json) VALUES(?,?,?,?,?)', (x['line_uid'], 'ana', 'Typed', '{}', '{"notes": "seen"}'))
                    c.execute("UPDATE item SET notes='seen' WHERE id=?", (x['id'],))
                if n % 5 == 2:
                    c.execute('INSERT INTO order_code(line_uid,code,actor) VALUES(?,?,?)', (x['line_uid'], f'OC{n}', 'ana'))
            c.execute("INSERT INTO entry_transfer VALUES('E000001','M205',?,'3.00')", (T(11),))
            c.execute("INSERT INTO item_split(id,line_uid,sub,parts,reason,actor) VALUES('s1',?,?,'[[\"L000000009\",\"\",\"\",\"1.00\"]]','why','ana')", (lines[1]['line_uid'], lines[1]['sub']))
            c.execute("INSERT INTO offset_group(id,sub,doc,day,mode,residual,impact,unrepresented,tolerance,reason,actor) VALUES('g1','M164',?,'2026-09-30','exact','0.00','0.00','0.00','','','ana')", (T(71),))
            c.execute("INSERT INTO offset_group_number(child,code,n) VALUES('g1','000001',1)")
            c.execute("UPDATE item SET reco_group='g1' WHERE state='offset'")
            c.execute("INSERT INTO group_reversal(child,code,sub,day,actor,reason,impact,line_uid,member_count) VALUES('g0','000002/G001','M164','2026-09-30','ana','why','0.00',?,1)", (lines[2]['line_uid'],))
            c.execute("INSERT INTO group_reversal_item(child,line_uid,payload) VALUES('g0',?,'{}')", (lines[2]['line_uid'],))
        return docs


def e_payload(line):
    import entries
    return entries.pack(dict(lines=[[line['line_uid'], '', '', '', '', '', '', '', '', '', '', '', 'by the entry']]))


class Answers(Base):
    def test_what_a_search_gives(self):
        docs = self.rich()
        self.assertIn(self.bring().made - len(docs) - len(self.long()), range(4))  # a related one can be made twice
        self.assertEqual(self.same([*docs, *self.long()], True), len(docs) + len(self.long()))
        self.assertGreater(self.same([d + ' ' for d in docs] + ['S' + d for d in docs] + ['R' + d for d in docs], True), 0)  # typed otherwise, and as Common Line IDs
        for hide in (('open',), ('offset', 'accounts', 'raf'), ('emd', 'paid', 'lg', 'short', 'reissue')):
            self.same(docs, True, hide)
        self.same([T(71), T(80), '999', 'L000000001', '100023/26-27', T(7), ''], False)  # not open, or not a ticket

    def long(self):
        with closing(offsets.connect(self.home)) as c:
            return sorted({r[0].replace('-', '') for r in c.execute("SELECT doc FROM item WHERE length(doc)>10 AND state='open'")})

    def test_any_change_of_any_table(self):
        """A value of a row changes, a row goes or comes, wherever a search reads: the answers that are still used are right."""
        docs = [*self.rich(), *self.long()]
        rnd, used, refused = random.Random(11), 0, 0
        fixed = {'payload', 'before_json', 'after_json', 'parts', 'line_uid', 'state', 'parent', 'id', 'child', 'aed', 'fc', 'impact', 'residual', 'debit', 'key', 'latest', 'n', 's', 'batch', 'entry', 'reco_group', 'sha', 'day', 'at', 'accepted'}
        tables = [('pool', t) for t in ('item', 'item', 'item', 'item_account', 'annotation_audit', 'entry', 'entry_transfer', 'item_split', 'group_reversal', 'offset_group', 'offset_group_number', 'order_code', 'account', 'ticket_file')] \
            + [('inputs', t) for t in ('soc_line', 'soc_batch', 'ref_upload', 'paid_file', 'emd_file')]
        for step in range(130):
            if step % 6 == 0:
                self.bring()
                self.same(self.answerable(), True)
            dataset, table = rnd.choice(tables)
            with closing(offsets.connect(self.home) if dataset == 'pool' else e.db(self.home)) as c, c:
                c.execute('PRAGMA foreign_keys=OFF')
                row = c.execute(f'SELECT * FROM {table} ORDER BY random() LIMIT 1').fetchone()
                columns, how = row.keys() if row else (), rnd.random()
                if not row:
                    continue
                where, args = ' AND '.join(f'{k} IS ?' for k in columns), list(row)
                try:
                    if how < .72:
                        k = rnd.choice([k for k in columns if k not in fixed] or ['actor'])
                        value = rnd.choice([d for d in docs]) if k == 'doc' else rnd.choice(('changed', f'x{step}')) if k not in ('period', 'month', 'ccy', 'sub') else {'period': '2026-07', 'month': '2026-07', 'ccy': 'EUR', 'sub': 'M205'}[k]
                        c.execute(f'UPDATE {table} SET {k}=? WHERE {where}', (value, *args))
                    elif how < .9:
                        c.execute(f'DELETE FROM {table} WHERE {where}', args)
                    elif table == 'item':
                        c.execute("INSERT INTO item(sub,period,branch,doc,ccy,fc,aed,filename,line,state,parent) SELECT sub,period,branch,?,ccy,fc,'1.00',filename,line,'open',NULL FROM item WHERE id=?", (T(rnd.choice((4, 12, 21, 31))), row['id']))  # just beside others
                except sqlite3.IntegrityError:
                    continue
            now = self.same(docs)
            used, refused = used + now, refused + len(docs) - now
        self.assertGreater(used, 300)
        self.assertGreater(refused, 60)

    def test_the_tables_a_search_reads(self):
        """Every table a search reads is one the mark, or the list of uploads, looks at. A new one has to come in there."""
        docs, seen = self.rich(), set()

        def watch(action, table, column, db, trigger):
            if action == sqlite3.SQLITE_READ and db == 'main':
                seen.add(table)
            return sqlite3.SQLITE_OK
        real = {m: getattr(*m) for m in ((offsets, 'connect'), (e, 'db'))}

        def opened(m):
            def connect(home):
                c = real[m](home)
                c.set_authorizer(watch)
                return c
            return connect
        with mock.patch.object(offsets, 'connect', opened((offsets, 'connect'))), mock.patch.object(e, 'db', opened((e, 'db'))), view360.reading(self.home) as r:
            seen.clear()
            for d in docs:
                view360.gather(r, d)
        looked = ' '.join((*prepared._LINES, *prepared._POOL, *prepared._INPUTS)).replace('main.', '')
        known = {t for t in seen if f' {t} ' in looked + ' '} | {files for files, _ in prepared.UPLOADS.values()} | {'emd_month', 'line_file', 'line_archive', 'sqlite_master', 'closed_out', 'offset_batch_member'}
        self.assertEqual(seen - known, set())
        self.assertLessEqual({'item', 'item_account', 'entry', 'annotation_audit', 'soc_line', 'order_code', 'offset_group'}, seen)

    def test_registers_come_and_go(self):
        docs = self.rich()
        self.bring()
        kept = [prepared._read(p) for p in prepared.folder(self.home).glob('docs/*/*/*.json.gz')]
        self.slp('RAF', (T(3), '8.00'), ('176' + T(99), '1.00'), month='2026-10')
        self.assertEqual(self.same(docs), 0)  # nobody has looked yet for whom the new file has something
        self.assertIn(self.bring().made - sum(T(3) in x['numbers'] for x in kept), range(3))  # the ticket, and those whose answer names the number just beside
        self.same(docs, True)
        with closing(e.db(self.home)) as c:
            first = c.execute("SELECT id FROM ref_upload WHERE role='RAF' ORDER BY id").fetchone()[0]
        for change in (lambda: registers.set_month(self.home, 'RAF', first, '2026-08', 'why', self.user), lambda: self.links((T(30), T(10)), month='2026-10'), lambda: registers.remove(self.home, 'RAF', first, 'why', self.user),
                       lambda: self.short((T(50), '2.75'), day='2026-10-31'), lambda: self.emd((T(11), 1, '', 'AED', '1.00'), month='2026-10')):
            change()
            self.same(docs)
            made = self.bring().made
            self.assertTrue(0 < made < len(docs) + len(self.long()), made)
            self.same(docs, True)

    def test_a_ticket_leaves_the_pool(self):
        self.item(T(1), '5'); self.item(T(2), '5'); self.item(T(2), '-1'); self.links((T(1), T(300)))
        self.bring()
        there = lambda: sorted(p.name[:10] for p in prepared.folder(self.home).glob('docs/*/*/*.json.gz'))
        self.assertEqual(there(), [T(1), T(2)])
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET state='offset' WHERE doc=?", (T(1),)); c.execute("UPDATE item SET state='offset' WHERE doc=? AND aed='5'", (T(2),))
        work = self.bring()
        self.assertEqual((there(), work.removed), ([T(2)], 1))  # one of its lines is still open
        self.assertEqual(self.bring().made, 0)
        progress = prepared.progress(self.home)
        self.assertEqual((progress['open'], progress['ready'], progress['files']), (1, 1, 1))
        self.assertEqual(progress['bytes'], sum(p.stat().st_size for p in prepared.folder(self.home).glob('docs/*/*/*')))
        (prepared.folder(self.home) / 'docs' / 'M164' / prepared.place_of(T(2)) / f'{T(1)}.json.gz').write_bytes(b'x')  # a stray one, found once a day or with other work
        index = prepared.folder(self.home) / 'index' / f'{prepared.place_of(T(2))}.json.gz'
        prepared._write(index, dict(prepared._read(index), listed=0))
        self.bring()
        self.assertEqual(there(), [T(2)])

    def back(self, *places):
        """What a version before SHAPE 3 left: the same files without the folders of the subnominals."""
        new, old = prepared.folder(self.home), prepared.base(self.home) / str(prepared.BEFORE)
        for p in list(new.glob('docs/*/*/*.json.gz')):
            to = old / 'docs' / p.parent.name / p.name; to.parent.mkdir(parents=True, exist_ok=True); p.rename(to)
        for p in new.glob('index/*'):
            index = prepared._read(p); index['docs'] = {n: x[:5] for n, x in index['docs'].items()}; prepared._write(old / 'index' / p.name, index)
        for p in new.glob('uploads/*'):
            prepared._write(old / 'uploads' / p.name, prepared._read(p))
        __import__('shutil').rmtree(new); return old

    def lying(self):
        return sorted('/'.join(p.parts[-3:]) for p in prepared.folder(self.home).glob('docs/*/*/*.json.gz'))

    def test_folders_by_subnominal(self):
        self.item(T(1), '5'); self.item(T(5), '5', 'M205'); self.item(T(9), '5', 'M205'); self.item(T(9), '-5'); self.item('176' + T(14), '7', 'M205')  # apart: an answer is also about the numbers beside
        self.bring(); at = lambda sub, n: f'{sub}/{prepared.place_of(n)}/{n}.json.gz'
        self.assertEqual(self.lying(), sorted([at('M164', T(1)), at('M205', T(5)), at('M164', T(9)), at('M205', T(14)), at('M205', '176' + T(14))]))
        self.same([T(1), T(5), T(9), T(14), '176' + T(14)], True)
        with closing(offsets.connect(self.home)) as c:
            some = prepared.Open(c); names = [n for x in some.names.values() for n in x]
            self.assertEqual({n: some.sub(n) for n in (*names, T(99))}, {**{n: prepared.home_of(c, n) for n in names}, T(99): ''}); self.assertEqual(prepared.home_of(c, T(99)), '')
        self.assertEqual(prepared.progress(self.home)['by'], [['M164', 2, sum(p.stat().st_size for p in prepared.folder(self.home).glob('docs/M164/*/*'))], ['M205', 3, sum(p.stat().st_size for p in prepared.folder(self.home).glob('docs/M205/*/*'))]])
        with closing(pool.db(self.home)) as c, c:  # M164 is done with it, M205 is not: the file moves on
            c.execute("UPDATE item SET state='offset' WHERE doc=? AND sub='M164'", (T(9),))
        work = self.bring(); self.assertEqual((work.made, work.removed), (1, 1)); self.assertIn(at('M205', T(9)), self.lying()); self.assertNotIn(at('M164', T(9)), self.lying()); self.same([T(9)], True)

    def test_what_is_there_is_sorted_not_made_again(self):
        self.rich()
        for n in range(200, 360, 4):
            self.item(T(n), '5', ('M164', 'M205')[n % 8 // 4])
        self.bring(); before = self.lying(); names = {f.split('/')[-1].split('.')[0] for f in before}; old = self.back()
        self.assertEqual(self.lying(), [])
        self.same(sorted(names)[:9], True)  # found where they were before anything was moved
        gone, changed = T(200), T(208)
        with closing(pool.db(self.home)) as c, c:
            c.execute("UPDATE item SET state='offset' WHERE doc=?", (gone,)); c.execute("UPDATE item SET comment='new' WHERE doc=?", (changed,))
        with mock.patch.object(view360, 'gather', side_effect=view360.gather) as asked:
            work = self.bring()
        self.assertEqual((asked.call_count, work.made, work.moved), (1, 1, len(names) - 1))  # only the one that changed
        self.assertEqual(self.lying(), [f for f in before if gone not in f]); self.assertEqual(list((old / 'docs').iterdir()), [])
        self.same(sorted(names - {gone}), True); self.assertEqual((self.bring().made, prepared.progress(self.home)['move']), (0, 0))
        # The rest goes when no app of an earlier version wrote there for a week.
        self.assertTrue(old.is_dir()); work = self.bring(); work.tidy('x'); self.assertTrue(old.is_dir())
        for p in (old / 'index').iterdir():
            __import__('os').utime(p, (1, 1))
        work.tidy('x'); self.assertFalse(old.is_dir())

    def test_sorting_while_uploads_changed(self):
        """A register file that came between: what it touches is made again, the rest only moves. And a version before writes on beside this one."""
        docs = [T(n) for n in range(1, 90, 3)]; [self.item(d, '5') for d in docs]; self.bring(); self.back(); self.links((T(500), docs[1]))
        work = self.bring(); self.assertEqual((work.moved, work.made), (30, 1)); self.same(docs, True)
        old = prepared._old(self.home, docs[4]); old.parent.mkdir(parents=True, exist_ok=True); prepared._write(old, dict(name=docs[4], key='x', uploads='y', numbers=[docs[4]], used=[], data={}))
        index = prepared.folder(self.home) / 'index' / f'{prepared.place_of(docs[4])}.json.gz'; self.assertEqual(self.bring().made, 0); self.assertFalse(old.is_file()); self.assertTrue(index.is_file()); self.same([docs[4]], True)

    def test_related_tickets_are_made_together(self):
        for n in (1, 2, 40, 47):
            self.item(T(n), '5')
        self.links((T(1), T(40)), (T(40), T(2)))
        work = prepared.Work(self.home)
        with closing(offsets.connect(self.home)) as c:
            work.open = prepared.Open(c)
        work.take(prepared.place_of(T(1)))
        self.assertEqual(self.same([T(1), T(2), T(40)], True), 3)
        self.assertIsNone(prepared.answer(self.home, T(47)))
        self.assertEqual(work.made, 3)
        self.assertEqual(self.bring().made, 1)  # the others are taken over as they are

    def test_a_number_that_cannot_be_answered(self):
        self.item(T(1), '5')
        self.links(('176' + T(5), '176' + T(1)), ('177' + T(6), '177' + T(1)))
        with self.assertRaisesRegex(ValueError, 'multiple register matches'):
            view360.collect(self.home, T(1))
        self.assertEqual(self.bring().made, 0)
        self.assertIsNone(prepared.answer(self.home, T(1)))
        self.assertEqual(self.bring().made, 0)

    def test_the_form_of_the_files(self):
        """What gather() gives. When this fails the form has changed: give prepared.SHAPE another number, so that no app reads files of the other form, and put the new one here."""
        self.rich()

        def form(x):
            return {k: form(v) for k, v in sorted(x.items()) if k not in ('per', 'pools')} if isinstance(x, dict) else [form(x[0])] if isinstance(x, list) and x and isinstance(x[0], dict) else type(x).__name__
        with view360.reading(self.home) as r:
            data = view360.gather(r, T(1))
        sections = [[x['section']['key'], x['section']['title'], x['section']['headers']] for x in data['sections']]
        got = hashlib.sha256(json.dumps([form(data), sections]).encode()).hexdigest()[:12]
        self.assertEqual((prepared.SHAPE, got), (3, SHAPE_3))


SHAPE_3 = 'e71db563f329'


class Apps(Base):
    @mock.patch.object(prepared, 'PLACES', 256)
    def test_two_apps_share_the_work(self):
        for n in range(1, 60):
            self.item(T(n), '5')
        works = [prepared.Work(self.home, f'PC {i}') for i in range(3)]
        failed = []

        def run(work):
            try:
                for _ in work.round():
                    pass
            except Exception as exc:
                failed.append(exc)
        threads = [threading.Thread(target=run, args=(w,)) for w in works]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(failed, [])
        self.bring()  # what one of them left because another was at it
        self.same([T(n) for n in range(1, 60)], True)
        self.assertLess(sum(w.made for w in works), 75)
        self.assertEqual(list((prepared.folder(self.home) / 'claims').iterdir()), [])

    def test_a_file_that_is_open_elsewhere(self):
        """Windows does not delete or replace a file another app has open, such as a claim that is looked at."""
        self.item(T(1), '5'); place, real, tried = prepared.place_of(T(1)), prepared.os.unlink, []
        claim = prepared.folder(self.home) / 'claims' / f'{place}.json'

        def refuse(times):
            def unlink(path, *a, **k):
                if str(path).endswith(f'{place}.json') and 'claims' in str(path):
                    tried.append(path)
                    if len(tried) <= times:
                        raise PermissionError(13, 'in use')
                return real(path, *a, **k)
            tried.clear(); return mock.patch.object(prepared.os, 'unlink', unlink)
        with refuse(2):
            work = self.bring()
        self.assertEqual((work.made, len(tried), claim.exists()), (1, 3, False))
        with refuse(99):  # it stays open: the claim runs out by itself, and this app can take it again
            work.release(place) if work.claim(place) else self.fail()
        self.assertTrue(claim.exists()); self.assertTrue(work.claim(place)); work.release(place); self.assertFalse(claim.exists())
        self.assertTrue(work.claim(place)); late = prepared.Work(self.home, 'late'); late.CLAIM = 0.0; self.assertFalse(late.claim(place))
        with mock.patch.object(Path, 'write_text', side_effect=PermissionError(13, 'in use')):
            self.assertFalse(late.claim(place))
        self.assertTrue(late.claim(place)); late.release(place)

    def test_an_app_that_was_closed_in_the_middle(self):
        self.item(T(1), '5')
        place, gone, here = prepared.place_of(T(1)), prepared.Work(self.home, 'gone'), prepared.Work(self.home, 'here')
        self.assertTrue(gone.claim(place))
        run = lambda: [x for x in here.round() if x[0] == place][0]
        self.assertEqual(run(), (place, 0, False))
        self.assertEqual(run(), (place, 0, False))
        here.CLAIM = 0.0  # its claim did not change for long enough
        self.assertEqual(run(), (place, 1, True))

    def test_switched_off(self):
        self.item(T(1), '5'); self.bring()
        with self.assertRaisesRegex(ValueError, 'Switch the option off first'):
            prepared.clear(self.home)
        prepared.switch(self.home, False, 'ana')
        self.assertIsNone(prepared.answer(self.home, T(1)))
        self.assertEqual(prepared.size(self.home)[0], 1)  # the files stay
        prepared.switch(self.home, True, 'ana')
        self.same([T(1)], True)
        prepared.switch(self.home, False, 'ana')
        self.assertEqual(prepared.clear(self.home), dict(removed=1))
        self.assertFalse(any(prepared.FOLDER in p.name for p in self.home.iterdir()))
        self.assertEqual(prepared.size(self.home), (0, 0))

    def test_through_the_app(self):
        for n in range(1, 8):
            self.item(T(n), '5')
        del self.bridge._ahead.look
        prepared.switch(self.home, False, 'ana')
        state = self.op('prepared-state')
        self.assertEqual((state['on'], state['now']), (False, 'off'))
        self.assertNotIn('prepared', self.op('360-search', doc=T(1)))
        worker = self.bridge._ahead
        self.assertIsNone(worker._thread)  # switched off, nothing of it is there
        with mock.patch.multiple(prepared.Worker, QUIET=.05, EVERY=.2, LOOK=.05):
            self.assertTrue(self.op('prepared-switch', on='1')['on'])
            self.wait(lambda: worker.now == 'done')
            got = self.op('360-search', doc=T(1))
            self.assertTrue(got.pop('prepared'))
            self.assertIn('documents', got)
            progress = self.op('prepared-progress')
            self.assertEqual((progress['open'], progress['ready'], progress['on']), (7, 7, True))
            self.item(T(9), '5')
            self.wait(lambda: prepared.answer(self.home, T(9)))
            self.assertIn(['Document 360, prepared in advance', 'data folder', 8], [r[:3] for r in self.op('storage-status')['rows']])
            self.refused('Switch the option off first', 'prepared-clear')
            self.assertFalse(self.op('prepared-switch', on='0')['on'])
            worker._thread.join(90)
            self.assertFalse(worker._thread.is_alive())
            self.assertEqual(self.op('prepared-clear'), dict(removed=8))
        self.assertNotIn('prepared', self.op('360-search', doc=T(1)))

    def wait(self, ok, seconds=90):  # only so that a test ends: how fast the PC is does not matter
        end = time.monotonic() + seconds
        while not ok():
            self.assertLess(time.monotonic(), end, self.bridge._ahead.state())
            time.sleep(.02)

    def test_it_steps_aside(self):
        for n in range(1, 40):
            self.item(T(n), '5')
        worker = self.bridge._ahead
        del worker.look
        with mock.patch.multiple(prepared.Worker, QUIET=.05, EVERY=.2, LOOK=.05):
            worker.look(True)
            self.wait(lambda: worker.made)
            go, stay = threading.Event(), threading.Event()
            with sides.whole():
                self.bridge._tl.op = 'erase-apply'  # one of the jobs that are alone with the databases
                self.bridge._start(lambda: (go.set(), stay.wait(120)))
                self.bridge._tl.op = None
            self.assertTrue(go.wait(90))
            self.wait(lambda: worker.now == 'waits')
            made = worker.made
            time.sleep(.4)
            self.assertEqual(worker.made, made)
            stay.set()
            self.wait(lambda: worker.now == 'done')
            self.same([T(n) for n in range(1, 40)], True)
        with mock.patch.object(prepared.Worker, 'QUIET', 30.0):
            worker.aside()
            self.assertFalse(worker.free())  # the person has just done something

    def test_a_job_that_comes_in_between(self):
        """A job takes the databases for itself right after the worker looked whether it may work: the worker leaves, and does not wait until the job is over."""
        for n in range(1, 10):
            self.item(T(n), '5')
        worker = self.bridge._ahead; worker.now = 'works'
        with mock.patch.object(prepared.Worker, 'free', lambda self: True):
            with worker.hold():
                t = threading.Thread(target=lambda: worker._round(worker._state())); t.start(); t.join(90)
                self.assertFalse(t.is_alive()); self.assertEqual((worker.now, worker.made), ('waits', 0))
            self.assertTrue(worker._round(worker._state())); self.assertEqual(worker.made, 9)
        self.same([T(n) for n in range(1, 10)], True)

    def test_rights(self):
        self.item(T(1), '5'); self.slp('RAF', (T(1), '5.00')); self.bring()
        worker = self.bridge._ahead
        worker.now = 'done'
        self.assertEqual([s['key'] for s in worker.answer(T(1), {'open'})['sections']], ['raf'])
        self.assertIn('prepared-switch', workspace.ADMIN)
        self.assertIn('prepared-clear', workspace.ADMIN)
        self.assertNotIn('prepared-switch', workspace.READ)


class Shared(test_shared_app.TwoPCs):
    """Two PCs on one shared folder: one makes the answer, the other reads it."""
    def test_one_makes_it_the_other_reads_it(self):
        with closing(pool.db(self.a._home)) as c, c:
            c.execute("INSERT INTO scope VALUES('M164','2026-08',1,'0.00')")
            for n in (1, 2, 3):
                pool.insert(c, 'M164', '2026-08', 'SLP', T(n), '', '', 'AED', '5.00', '5.00', 'x', n, 'open', tag='Sale')
        for b in (self.a, self.b):
            b._ahead.look = lambda now=False: None
        self.assertTrue(self.run_op(self.a, 'prepared-switch', {'on': '1'}) is not None)
        self.b._sharing.sync()
        self.assertTrue(prepared.on(self.b._home))
        work = prepared.bring(self.a._home)
        self.assertEqual((work.made, prepared.base(self.b._home)), (3, self.root / prepared.FOLDER))
        got = prepared.answer(self.b._home, T(1))
        self.assertEqual(plain(got), plain(view360.collect(self.b._home, T(1))))
        with closing(pool.db(self.a._home)) as c, c:
            c.execute("UPDATE item SET notes='new' WHERE doc=?", (T(1),))
        self.assertIsNone(prepared.answer(self.a._home, T(1)))
        self.assertIsNotNone(prepared.answer(self.b._home, T(1)))  # this PC has not heard of it yet: it shows what it has
        self.b._sharing.sync()
        self.assertIsNone(prepared.answer(self.b._home, T(1)))
        self.assertEqual(prepared.bring(self.b._home).made, 2)  # and the ticket with the next number, whose answer names it
        self.assertEqual(plain(prepared.answer(self.a._home, T(1))), plain(view360.collect(self.a._home, T(1))))
        self.a._sharing.pause('away')
        self.assertIsNone(prepared.answer(self.a._home, T(1)))


for name in [x for x in dir(Shared) if x.startswith('test_') and x not in Shared.__dict__]:
    setattr(Shared, name, None)  # those of test_shared_app run there


if __name__ == '__main__':
    unittest.main()
