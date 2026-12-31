"""Issue groups and attachments: lines and documents followed until they are cleared, and the files that belong to them."""
import base64
import hashlib
import json
import os
import random
import shutil
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

import attachments
import closed
import datastore
import issue_groups as ig
import offsets
import operations
import pool
import receivables
import reopen
import split
from testkit import MONTH, App, Home

T = lambda n: f'{2858000000 + n}'


class Base(Home):
    def setUp(self):
        super().setUp(); self.scope('M164', 'M692', 'M205')

    def open(self, title='Double posting', **q):
        return ig.save(self.home, dict(title=title, **q), 'ana')['id']

    def add(self, ident, *uids, text='', **q):
        return ig.add(self.home, ident, dict(uids=','.join(uids), text=text, **q), 'ana')

    def read(self, ident, **q):
        return ig.detail(self.home, dict(id=ident, size=500, **q))

    def uids(self, ident, **q):
        """{Line ID: state} of the lines of a group."""
        r = self.read(ident, **q); at, state = (r['headers'].index(h) for h in ('Line ID', 'State')); return {x[at]: x[state] for x in r['rows']}

    def match(self, sub, *uids):
        seen = operations.check(self.home, sub, list(uids)); return operations.check(self.home, sub, list(uids), token=seen['proof'], reason='By hand')['code']


class Groups(Base):
    def test_a_group_across_subnominals(self):
        a, b, c = self.item(T(1), '100'), self.item(T(1), '-60', 'M692'), self.item(T(2), '7', 'M205'); n = self.open(about='Seen in two subnominals')
        self.assertEqual(n, 'IG0001'); done = self.add(n, a, b); self.assertEqual((done['added'], done['lines'], done['docs'], done['said'], done['lost']), (2, 2, 0, '2 lines', []))
        r = self.read(n); self.assertEqual((r['lines'], r['open'], r['open_aed'], r['cleared'], r['documents'], r['subs'], r['title'], r['owner']), (2, 2, '40.00', 0, 1, ['M164', 'M692'], 'Double posting', 'ana'))
        self.assertEqual(self.add(n, a, c)['already'], 1); self.assertEqual(self.uids(n), {a: 'Open', b: 'Open', c: 'Open'})
        self.assertEqual([x['text'] for x in self.read(n)['notes']], [f'Added 1 line: {c}', f'Added 2 lines: {a}, {b}', 'Opened the group'])
        # A line can be in several groups, and the pool goes on without them.
        other = self.open('Another'); self.add(other, a); before = pool.list_rows(self.home, 'M164', pending=False)
        self.assertEqual([[g[0] for g in x] for x in before['issues']], [['IG0001', 'IG0002']]); self.assertEqual(self.read(n)['links'][0][:3], ['line', a, 'M164'])

    def test_a_document_brings_what_comes_later(self):
        a, b = self.item(T(1), '100'), self.item('176' + T(1), '5', 'M692'); n = self.open(); self.assertEqual(self.add(n, a, whole='1')['said'], '1 document')
        self.assertEqual(self.uids(n), {a: 'Open', b: 'Open'}); c = self.item('176-' + T(1), '-100', period='2026-10'); self.assertEqual(set(self.uids(n)), {a, b, c}); self.assertEqual([x[5] for x in self.read(n)['links']], [3]); self.save('DELETE FROM item WHERE line_uid=?', c); self.assertEqual([x[5] for x in self.read(n)['links']], [2])
        one = self.open('One subnominal'); self.assertEqual(self.add(one, text=T(1), sub='m692')['docs'], 1); self.assertEqual(set(self.uids(one)), {b}); self.assertEqual(self.read(one)['links'][0][:3], ['doc', T(1), 'M692'])

    def test_typed_lists(self):
        a, b = self.item(T(1), '1'), self.item('SPREAD 01', '2', branch='Spreadsheet'); c = self.item('', '-3', state='pending', branch='Receivables', inv='7001/26-27', tag=''); d = self.item('', '4', branch='SLP', ofdoc='55001', tag='')
        n = self.open(); done = self.add(n, text=f'{a.lower()}\n176-{T(1)}, 7001/26-27; 55001\tspread 02\nSPREAD 01')
        self.assertEqual((done['lines'], done['docs'], done['lost']), (3, 2, ['spread 02'])); self.assertEqual(self.uids(n), {a: 'Open', b: 'Open', c: 'Waits for its documents', d: 'Open'})
        for q, why in ((dict(text='nothing'), 'None of these was found'), (dict(), 'Tick lines, or enter'), (dict(text='\n'.join(map(str, range(ig.MOST + 1)))), 'At most 5,000')):
            with self.assertRaisesRegex(ValueError, why):
                self.add(n, **q)
        with self.assertRaisesRegex(ValueError, 'does not exist'):
            self.add('IG0009', a)

    def test_cleared_lines_stay_with_their_case(self):
        a, _, c = self.item(T(1), '100', period='2026-07'), self.item(T(1), '-100', branch='CCD', period='2026-08'), self.item(T(2), '30', period='2026-08'); n = self.open(); self.add(n, a, c)
        offsets.generate(self.home, 'M164', '0', 'exchange'); r = self.read(n); self.assertEqual(self.uids(n), {a: 'Cleared', c: 'Open'})
        self.assertEqual((r['open_aed'], r['cleared'], r['cleared_aed']), ('30.00', 1, '100.00')); case = r['cases'][0]; self.assertEqual((case[1], case[4], case[5], case[6]), ('M164', 1, '100.00', 2)); self.assertRegex(case[0], r'^\w{6}/G001$')
        self.assertEqual(set(self.uids(n, show='cleared')), {a}); self.assertEqual(set(self.uids(n, show='open')), {c})
        # Reopened, the line is open in the group again.
        seen = reopen.reopen(self.home, case[0], 'me'); reopen.reopen(self.home, case[0], 'me', None, seen['proof'], 'x'); self.assertEqual(self.uids(n), {a: 'Open', c: 'Open'}); self.assertEqual(self.read(n)['cases'], [])

    def test_a_split_and_a_breakup_are_followed(self):
        a = self.item('SPREAD 1', '100', branch='Spreadsheet', tag=''); n = self.open(); self.add(n, a); parts = split.split(self.home, a, [dict(aed='40'), dict(aed='60', doc=T(5))], 'x', 'me')['parts']
        self.assertEqual(self.uids(n), dict.fromkeys(parts, 'Open')); again = split.split(self.home, parts[1], [dict(aed='10'), dict(aed='50')], 'x', 'me')['parts']; self.assertEqual(set(self.uids(n)), {parts[0], *again})
        self.assertEqual([[g[0] for g in x] for x in pool.list_rows(self.home, 'M164', pending=False)['issues']], [['IG0001']] * 3); self.assertEqual(self.read(n)['rows'][0][-1], f'Part of {a}')
        # Linked to a part only: undone, the whole line has it.
        m = self.open('A part'); self.add(m, again[0]); split.undo(self.home, again[0], 'x', 'me'); self.assertEqual(set(self.uids(m)), {parts[1]}); split.undo(self.home, parts[0], 'x', 'me')
        self.assertEqual((self.uids(n), self.uids(m)), ({a: 'Open'}, {a: 'Open'})); self.assertEqual(self.read(m)['links'][0][:2], ['line', a])
        w = self.item('', '-90', state='pending', branch='Receivables', inv='7001', tag=''); self.save("UPDATE item SET reason='Awaiting breakup' WHERE line_uid=?", w); self.add(n, w)
        got = receivables.split_off(self.home, w, [dict(doc=T(7), aed='-30')], 'x', '', 'me'); self.assertEqual(got['count'], 1); self.assertEqual(sorted(self.uids(n).values()), ['Open', 'Open', 'Waits for its documents'])

    def test_in_files_and_in_the_archive(self):
        """The case is packed into files, and then put in the archive: the group still has its line, its case and its figures."""
        a, b = self.item(T(1), '100', period='2026-07'), self.item(T(1), '-100', branch='CCD', period='2026-08'); far = [self.item(T(k), v) for k in range(20, 30) for v in ('5', '-5')]
        n, m = self.open(), self.open('By document'); self.add(n, a); self.add(m, text=T(1)); offsets.generate(self.home, 'M164', '0', 'exchange'); want = {k: {x: self.read(k)[x] for x in ('rows', 'cases', 'movement', 'ages', 'cleared_aed')} for k in (n, m)}
        with closing(offsets.connect(self.home)) as c, c:
            c.execute('BEGIN IMMEDIATE'); closed.sweep(c, self.home, 1)
        self.assertEqual(self.sql('SELECT count(*) FROM main.item')[0][0], 0); self.assertEqual({k: {x: self.read(k)[x] for x in want[k]} for k in want}, want)
        code = self.read(n)['cases'][0][0]; whole = self.open('The case'); self.assertEqual(self.add(whole, text=code)['lines'], 2); self.assertEqual(self.uids(whole), {a: 'Cleared', b: 'Cleared'}); self.assertEqual(self.add(whole, text=code.split('/')[0])['lines'], len(far))
        late = self.open('Linked afterwards'); self.assertEqual(self.add(late, b, far[0])['lines'], 2); self.assertEqual(self.uids(late), {b: 'Cleared', far[0]: 'Cleared'}); self.assertEqual(ig.listing(self.home, dict(find=T(1)))['total'], 1)
        with closing(offsets.connect(self.home)) as c, c:
            c.execute('BEGIN IMMEDIATE'); self.assertEqual(closed.shelve(c, self.home, [date.today().strftime('%Y-%m')])['lines'], len(far) + 2)
        self.assertEqual({k: self.read(k)['rows'] for k in want}, {k: want[k]['rows'] for k in want})

    def test_comments_state_and_who_may(self):
        a = self.item(T(1), '1'); n = self.open(owner='ben'); self.add(n, a); ig.say(self.home, n, 'Bank asked\nfor the swift copy ', 'ben'); r = self.read(n); say = r['notes'][0]
        self.assertEqual((say['kind'], say['text'], say['by'], r['owner']), ('say', 'Bank asked\nfor the swift copy', 'ben', 'ben'))
        with self.assertRaisesRegex(ValueError, 'Only the person who wrote'):
            ig.unsay(self.home, say['id'], 'ana')
        ig.unsay(self.home, say['id'], 'boss', True); self.assertNotIn('say', [x['kind'] for x in self.read(n)['notes']])
        ig.save(self.home, dict(id=n, title='New title', about='Text', owner='ben'), 'ana'); self.assertEqual(self.read(n)['notes'][0]['text'], 'Changed the title and the description')
        ig.close(self.home, n, 'closed', 'Refund came', 'ana'); r = self.read(n); self.assertEqual((r['state'], r['closed_by'], r['notes'][0]['text']), ('closed', 'ana', 'Closed the group: Refund came'))
        self.assertNotIn('issues', pool.list_rows(self.home, 'M164', pending=False)); lists = lambda **q: [x[0] for x in ig.listing(self.home, q)['rows']]; self.assertEqual((lists(), lists(state='closed'), lists(state='all')), ([], [n], [n]))
        with self.assertRaisesRegex(ValueError, 'closed already'):
            ig.close(self.home, n, 'closed', '', 'ana')
        ig.close(self.home, n, 'open', '', 'ana'); self.assertEqual(lists(), [n])
        for q, why in ((dict(title=' '), 'Title: enter'), (dict(title='x' * 200), 'Title: enter'), (dict(title='x', about='y' * 5000), 'Description')):
            with self.assertRaisesRegex(ValueError, why):
                ig.save(self.home, q, 'ana')

    def test_taking_out(self):
        a, b, c = self.item(T(1), '1'), self.item(T(2), '2'), self.item(T(3), '3'); n = self.open(); self.add(n, a); self.add(n, text=T(2)); self.add(n, c)
        self.assertEqual(ig.drop(self.home, n, [['line', a], ['line', b]], 'ana'), dict(id=n, gone=1, held=[b])); self.assertEqual(set(self.uids(n)), {b, c})
        with self.assertRaisesRegex(ValueError, 'through their document'):
            ig.drop(self.home, n, [['line', b]], 'ana')
        self.assertEqual(ig.drop(self.home, n, [['doc', T(2), '']], 'ana')['gone'], 1); self.assertEqual(set(self.uids(n)), {c})

    def test_movement_and_ages(self):
        """What comes in with its month and goes out when it was offset, against a plain count of the lines."""
        rnd, n, uids, day = random.Random(3), self.open(), [], {}
        for name in ('LEAST', 'SWEEP'):  # nothing goes to files while the days are changed in the database below
            held = mock.patch.object(closed, name, 10**9); held.start(); self.addCleanup(held.stop)
        for k in range(60):
            v, p = str(rnd.randrange(-900, 900) or 1), f'2026-{rnd.randrange(3, 10):02d}'; uids.append(self.item(T(k), v, rnd.choice(('M164', 'M692')), period=p))
            if k % 3 == 0:
                sub = self.sql('SELECT sub FROM item WHERE line_uid=?', uids[-1])[0][0]; back = self.item(T(k), str(-int(v)), sub, branch='CCD', period=p); code = self.match(sub, uids[-1], back); day[uids[-1]] = f'2026-{rnd.randrange(8, 12):02d}-15'
                self.save('UPDATE offset_group SET day=? WHERE id IN (SELECT child FROM offset_batch_member WHERE code=?)', day[uids[-1]], code)
        self.add(n, *uids); r, line = self.read(n), {u: self.sql('SELECT aed,period,state,sub FROM item WHERE line_uid=?', u)[0] for u in uids}; new, gone = defaultdict(D), defaultdict(D)
        for u, (aed, p, state, _) in line.items():
            new[p] += D(aed)
            if state == 'offset':
                gone[max(p, day[u][:7])] += D(aed)
        at = D(0)
        for m, opening, came, left, closing_, *_ in r['movement']:
            self.assertEqual((D(opening), D(came), D(left), D(closing_)), (at, new[m], -gone[m], at + new[m] - gone[m]), m); at = D(closing_)
        self.assertEqual((str(at), r['movement'][-1][7]), (r['open_aed'], r['open'])); self.assertEqual([m[0] for m in r['movement']][0], min(new)); self.assertGreaterEqual(r['movement'][-1][0], date.today().strftime('%Y-%m'))
        ages = r['ages']; self.assertEqual([x[0] for x in ages['rows']], ['M164', 'M692', 'All']); self.assertEqual((ages['rows'][-1][2], ages['rows'][-1][3]), (r['open'], r['open_aed']))
        for x in ages['rows']:
            self.assertEqual((sum(c[0] for c in x[1]), str(sum((D(c[1]) for c in x[1]), D('0.00')))), (x[2], x[3]))
        with closing(offsets.connect(self.home)) as c, c:
            c.execute('BEGIN IMMEDIATE'); self.assertGreater(closed.sweep(c, self.home, 1), 0)
        again = self.read(n); self.assertEqual([again[k] for k in ('movement', 'ages', 'cases', 'rows')], [r[k] for k in ('movement', 'ages', 'cases', 'rows')])

    def test_the_list(self):
        a, b = self.item(T(1), '10'), self.item(T(2), '-3', 'M692'); one = self.open('Refunds of the bank', owner='ben'); two = self.open('Other', about='swift copy'); self.add(one, a, b); self.add(two, text=T(2)); ig.say(self.home, one, 'Hello', 'ben')
        r = ig.listing(self.home, dict()); self.assertEqual([x[:11] for x in r['rows']], [[two, 'Other', 'Open', 'ana', 'M692', 1, '-3.00', 0, '0.00', MONTH, 0], [one, 'Refunds of the bank', 'Open', 'ben', 'M164, M692', 2, '7.00', 0, '0.00', MONTH, 1]])
        self.assertEqual((r['counts'], r['open_lines'], r['open_aed']), (dict(open=2, closed=0), 3, '4.00')); found = lambda text, **q: [x[0] for x in ig.listing(self.home, dict(find=text, **q))['rows']]
        for text, want in (('BANK', [one]), ('swift', [two]), ('ig2', [two]), ('1', [one]), (T(2), [two, one]), ('176-' + T(1), [one]), (b, [two, one]), (a.lower(), [one]), ('nothing', [])):
            self.assertEqual(found(text), want, text)
        self.assertEqual((found('', mine='1', me='ben'), ig.names(self.home)), ([one], [[two, 'Other'], [one, 'Refunds of the bank']]))

    def test_the_excel_files(self):
        a, b = self.item(T(1), '100', period='2026-07'), self.item(T(1), '-100', branch='CCD'); c = self.item('395/26-27', '7', 'M692'); n = self.open(about='Why'); self.add(n, a, c); self.match('M164', a, b); ig.say(self.home, n, 'Two\nlines', 'ben'); other = self.open('Second'); self.add(other, b)
        ig.export(self.home, dict(id=n), self.home / 'g.xlsx'); w = load_workbook(self.home / 'g.xlsx'); self.assertEqual(w.sheetnames, ['Report', 'Groups', 'Lines', 'Movement', 'Ageing', 'Offset cases', 'Comments', 'Files'])
        rows = list(w['Lines'].values); self.assertEqual((rows[0], rows[1][:4], rows[2][2], rows[2][8:10]), (ig.LINE_HEAD, ('M692', MONTH, '395/26-27', None), int(T(1)), (100, 'Cleared'))); self.assertEqual([r[1:] for r in list(w['Comments'].values)[-1:]], [('ben', 'Comment', 'Two\nlines')]); w.close()
        ig.export(self.home, dict(state='all'), self.home / 'g.xlsx'); w = load_workbook(self.home / 'g.xlsx'); self.assertEqual({r[0] for r in list(w['Lines'].values)[1:]}, {n, other}); self.assertEqual(w['Lines']['A1'].value, 'Group'); w.close()
        # The download of the Exception Pool names the group of a line.
        offsets.export_data(self.home, 'pool', 'M692', '', self.home / 'p.xlsx'); w = load_workbook(self.home / 'p.xlsx'); rows = list(w['Exception Pool'].values)[1:]; self.assertEqual([r[rows[0].index(ig.NAME)] for r in rows[1:2]], [n]); w.close()

    def test_manual_reco_lists_a_group(self):
        a, b, c = self.item(T(1), '10'), self.item(T(2), '-10'), self.item(T(3), '4'); d = self.item(T(1), '9', 'M692'); n = self.open(); self.add(n, a, b, d); r = operations.search(self.home, dict(sub='M164', issue=n)); self.assertEqual(([x[0] for x in r['rows']], r['every']), ([a, b], 2))
        self.match('M164', a, b); self.assertEqual(operations.search(self.home, dict(sub='M164', issue=n))['total'], 0); self.assertEqual(self.uids(n), {d: 'Open', a: 'Cleared', b: 'Cleared'}); self.assertEqual(operations.search(self.home, dict(sub='M164'))['total'], 1); self.assertTrue(c)


class Files(Base):
    def file(self, name, data=b'hello'):
        p = self.home.parent / f'{self.home.name}-{name}'; p.write_bytes(data); self.addCleanup(p.unlink, missing_ok=True); return p

    def add_file(self, kind, key, *files, **q):
        return attachments.add(self.home, kind, key, files, 'ana', **q)

    def names(self, kind, key):
        return [(x['name'].split('-', 1)[-1] if x['name'].startswith('tmp') else x['name'], x['about']) for x in attachments.listing(self.home, kind, key)['rows']]

    def stored(self):
        area = datastore.area(self.home, 'attachments'); return sorted(p.relative_to(area).as_posix() for p in area.rglob('*') if p.is_file()) if area.is_dir() else []

    def test_a_group_a_line_and_a_document(self):
        a, b = self.item('176' + T(1), '1'), self.item(T(2), '2'); n = self.open(); done = self.add_file('group', n, ('mail.msg', b'mail'), ('scan.pdf', b'scan'), note=' From  the bank '); self.assertEqual((done['added'], done['same'], [x['note'] for x in done['rows']]), (2, [], ['From the bank'] * 2))
        self.add_file('line', a, ('line.txt', b'line')); self.add_file('doc', '176-' + T(1), ('doc.txt', b'doc')); self.assertEqual(self.names('line', a), [('line.txt', ''), ('doc.txt', f'Document {T(1)}')]); self.assertEqual((self.names('doc', T(1)), self.names('line', b)), ([('doc.txt', '')], []))
        got = pool.list_rows(self.home, 'M164', pending=False); self.assertEqual(got['files'], [2, 0]); self.assertEqual([x['text'] for x in self.read(n)['notes']][0], 'Attached mail.msg, scan.pdf')
        about = ig.about(self.home, dict(doc=T(1))); self.assertEqual(sorted((x['name'], x['about']) for x in about['files']), [('doc.txt', ''), ('line.txt', f'Line {a} in M164')]); self.add(n, a); self.assertEqual(ig.about(self.home, dict(uid=a))['groups'], [[n, 'Double posting', 'open']])
        self.assertEqual([(x['name'], x['about']) for x in self.read(n)['line_files']], [('line.txt', f'Line {a} in M164'), ('doc.txt', f'Document {T(1)}')]); ig.export(self.home, dict(id=n), self.home / 'f.xlsx'); w = load_workbook(self.home / 'f.xlsx'); self.assertEqual([r[:2] for r in w['Files'].values][1:], [('mail.msg', 'The group'), ('scan.pdf', 'The group'), ('line.txt', f'Line {a} in M164'), ('doc.txt', f'Document {T(1)}')]); w.close()
        ig.close(self.home, n, 'closed', '', 'ana'); self.assertEqual(ig.about(self.home, dict(doc=T(1)))['groups'], [[n, 'Double posting', 'closed']]); self.assertEqual(ig.about(self.home, dict(doc='999'))['files'], [])

    def test_stored_once_and_given_back(self):
        a, b, data = self.item(T(1), '1'), self.item(T(2), '2'), bytes(random.Random(1).randbytes(300_000)); path = self.file('big one.xlsx', data); self.add_file('line', a, path); self.add_file('line', b, path); self.assertEqual(self.add_file('line', b, path)['same'], [path.name])
        self.assertEqual(len(self.stored()), 1); one, two = (attachments.listing(self.home, 'line', u)['rows'][0] for u in (a, b)); out = self.file('out.xlsx'); attachments.save(self.home, one['id'], out); self.assertEqual(out.read_bytes(), data)
        with mock.patch.object(attachments, 'viewed', lambda: self.home.parent / f'{self.home.name}-look'):
            seen = attachments.view(self.home, one['id']); self.assertEqual((seen.read_bytes() == data, seen.suffix), (True, '.xlsx')); shutil.rmtree(attachments.viewed())
        with self.assertRaisesRegex(ValueError, 'outside the data folder'):
            attachments.save(self.home, one['id'], self.home / 'x.xlsx')
        attachments.remove(self.home, one['id'], 'ana'); self.assertEqual(len(self.stored()), 1); self.assertEqual(self.names('line', a), [])
        at = datastore.area(self.home, 'attachments') / self.stored()[0]; attachments.tidy(self.home, self.stored()); self.assertEqual(len(self.stored()), 1); os.utime(at, (1, 1))
        with self.assertRaisesRegex(ValueError, 'Only the person who attached'):
            attachments.remove(self.home, two['id'], 'ben')
        attachments.remove(self.home, two['id'], 'boss', True); self.assertEqual(self.stored(), []); self.assertEqual(self.sql('SELECT gone_by FROM attachment ORDER BY id'), [('ana',), ('boss',)])
        with self.assertRaisesRegex(ValueError, 'not attached any more'):
            attachments.save(self.home, one['id'], out)

    def test_attached_again_while_another_pc_takes_it_out(self):
        """The other PC does not know yet that the file has a second place: it stays, and goes later."""
        a, b = self.item(T(1), '1'), self.item(T(2), '2'); self.add_file('line', a, ('a.txt', b'one')); self.add_file('line', b, ('a.txt', b'one')); path = self.stored()
        self.save('DELETE FROM attachment'); self.assertEqual(attachments.tidy(self.home, path), (0, 0)); self.assertEqual(self.stored(), path)
        os.utime(datastore.area(self.home, 'attachments') / path[0], (1, 1)); self.assertEqual(attachments.tidy(self.home, path), (1, 3)); self.assertEqual(self.stored(), [])

    def test_what_cannot_be_attached(self):
        a = self.item(T(1), '1')
        for files, why in (((('run.exe', b'x'),), 'is a program'), ((('a.PS1', b'x'),), 'is a program'), ((('ok.txt', b'x'), ('b.py', b'x')), 'is a program'), ((('empty.txt', b''),), 'is empty'), ((), 'at least one file'), ((('  ', b'x'),), 'has no name')):
            with self.assertRaisesRegex(ValueError, why):
                self.add_file('line', a, *files)
        for kind, key, why in (('line', 'L99', 'was not found'), ('group', 'IG0005', 'does not exist'), ('x', 'y', 'Choose a group')):
            with self.assertRaisesRegex(ValueError, why):
                self.add_file(kind, key, ('a.txt', b'x'))
        self.assertEqual(self.stored(), []); self.assertEqual(self.add_file('line', a, ('../..\\C:evil:name?.txt', b'x'))['rows'][0]['name'], 'Cevilname.txt')

    def test_pasted(self):
        a, png = self.item(T(1), '1'), b'\x89PNG' + bytes(500); url = 'data:image/png;base64,' + base64.b64encode(png).decode(); self.assertEqual(attachments.paste(self.home, 'line', a, 'Picture 1.png', url, 'ana')['added'], 1)
        self.assertEqual(self.sql('SELECT bytes,sha FROM attachment'), [(504, hashlib.sha256(png).hexdigest())])
        for bad in ('', 'data:image/png,abc', 'data:image/png;base64,###'):
            with self.assertRaisesRegex(ValueError, 'cannot be attached'):
                attachments.paste(self.home, 'line', a, 'x.png', bad, 'ana')

    def test_they_follow_a_split_and_its_undoing(self):
        a = self.item(T(1), '100'); self.add_file('line', a, ('whole.txt', b'1')); parts = split.split(self.home, a, [dict(aed='40'), dict(aed='60')], 'x', 'me')['parts']; self.add_file('line', parts[0], ('part.txt', b'2'))
        self.assertEqual(self.names('line', parts[0]), [('part.txt', ''), ('whole.txt', f'Line {a}, which this one was split from')]); self.assertEqual(pool.list_rows(self.home, 'M164', pending=False)['files'], [2, 1])
        split.undo(self.home, parts[0], 'x', 'me'); self.assertEqual(self.names('line', a), [('whole.txt', ''), ('part.txt', '')])

    def test_a_changed_or_missing_file_is_told(self):
        a = self.item(T(1), '1'); self.add_file('line', a, ('a.txt', b'one')); place, out = datastore.area(self.home, 'attachments') / self.stored()[0], self.file('o.txt'); place.write_bytes(b'two')
        with self.assertRaisesRegex(ValueError, 'was changed in the folder'):
            attachments.save(self.home, 1, out)
        place.unlink()
        with self.assertRaisesRegex(ValueError, 'not in the folder'):
            attachments.save(self.home, 1, out)

    def test_what_nothing_is_attached_to_goes(self):
        area = datastore.area(self.home, 'attachments'); a = self.item(T(1), '1'); self.add_file('line', a, ('a.txt', b'one')); lost = area / 'zz' / 'lost'; lost.mkdir(parents=True); (lost / 'x.txt').write_bytes(b'12345'); self.assertEqual(attachments.tidy(self.home), (0, 0))
        for p in area.rglob('*'):
            os.utime(p, (1, 1))
        self.assertEqual(attachments.tidy(self.home), (1, 5)); self.assertEqual(len(self.stored()), 1); self.assertFalse(lost.parent.exists())


class Erased(Base):
    def test_what_belonged_to_a_subnominal_that_is_deleted(self):
        import erase
        a, b = self.item(T(1), '1'), self.item(T(2), '2', 'M692'); n = self.open(); self.add(n, a, b); keep = lambda: sorted(p.name for p in datastore.area(self.home, 'attachments').rglob('*') if p.is_file())
        for uid, name in ((a, 'a.txt'), (b, 'b.txt')):
            attachments.add(self.home, 'line', uid, [(name, name.encode())], 'ana')
        attachments.add(self.home, 'line', b, [('both.txt', b'a.txt')], 'ana'); self.assertEqual(keep(), ['a.txt', 'b.txt'])  # the same file, for a line of each
        seen = erase.look(self.home, 'M692', 'pools'); erase.erase(self.home, 'M692', 'pools', 'x', 'M692', seen['proof'], 'boss')
        self.assertEqual(keep(), ['a.txt']); self.assertEqual(self.uids(n), {a: 'Open'}); self.assertEqual([x['name'] for x in attachments.listing(self.home, 'line', a)['rows']], ['a.txt'])


class Screen(App):
    def setUp(self):
        super().setUp(); self.scope('M164', 'M692')

    def test_from_a_group_to_its_files(self):
        a, b = self.item(T(1), '5'), self.item(T(2), '6', 'M692'); n = self.op('issue-save', title='From the app')['id']; self.assertEqual(self.op('issue-add', id=n, uids=f'{a},{b}')['added'], 2); self.op('issue-say', id=n, text='Seen')
        f = self.home.parent / f'{self.home.name}-x.pdf'; f.write_bytes(b'%PDF'); self.addCleanup(f.unlink)
        with mock.patch.object(type(self.bridge), '_dialog', lambda s, save=False, slot=None, filename=None, multiple=False: [f] if multiple else self.home.parent / f'{self.home.name}-{filename}'):
            self.assertEqual(self.op('attach-add', kind='group', key=n, note='Scan')['added'], 1); r = self.op('issue-read', id=n); self.assertEqual((len(r['files']), r['open'], r['notes'][1]['text']), (1, 2, 'Seen'))
            saved = self.home.parent / f'{self.home.name}-{f.name}'; self.assertEqual(self.op('attach-save', id=r['files'][0]['id'])['name'], saved.name); self.assertEqual(saved.read_bytes(), b'%PDF'); saved.unlink()
            for q in (dict(id=n), dict(state='all')):
                out = self.home.parent / f'{self.home.name}-{self.op("issue-export", **q).split("-", 1)[-1]}'; self.assertTrue(out.is_file()); out.unlink()
        opened = []
        with mock.patch.object(attachments, 'viewed', lambda: self.home.parent / f'{self.home.name}-look'):
            with mock.patch('os.startfile', opened.append, create=True):  # what Windows opens a file with: a copy, with its name
                self.assertEqual(self.op('attach-open', id=r['files'][0]['id'])['name'], f.name); self.assertEqual((Path(opened[0]).read_bytes(), Path(opened[0]).is_relative_to(attachments.viewed())), (b'%PDF', True))
            shutil.rmtree(attachments.viewed())
        if not hasattr(os, 'startfile'):
            self.refused('on Windows only', 'attach-open', id=r['files'][0]['id'])
        self.assertEqual(self.op('issue-list')['total'], 1); self.assertEqual(self.op('issue-drop', id=n, links=json.dumps([['line', b]]))['gone'], 1)
        self.assertEqual(self.op('issue-state', id=n, state='closed', text='Done')['state'], 'closed'); self.refused('cannot be read', 'issue-drop', id=n, links='{}'); self.assertEqual(self.op('attach-remove', id=r['files'][0]['id'])['rows'], [])

    def test_who_may(self):
        import features
        import workspace
        for op in ('issue-save', 'issue-add', 'issue-say', 'attach-add', 'attach-paste', 'attach-remove'):
            self.assertIn(op, workspace.WRITE)
        for op in ('issue-list', 'issue-read', 'issue-export', 'attach-open', 'attach-save'):
            self.assertIn(op, workspace.READ)
        self.assertEqual((features.wanted('issue-add', {}), features.wanted('attach-add', {}), features.wanted('issue-export', {})), (['issues.edit'], ['attach.add'], ['issues.export', 'files.save']))


if __name__ == '__main__':
    import unittest
    unittest.main()
