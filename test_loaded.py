"""What was loaded: who and when for every file, the grid of months, and users of files an earlier version loaded."""
import io
import json
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import patch

import engine as e
import loaded
import offsets
from testkit import App, Home

TODAY = date(2026, 12, 25)


class Grid(Home):
    def slp_file(self, sub, month, kind='official', **more):
        data = self.text('SLP', [self.slp('0101', '5', sub=sub)])
        return e.upload(self.home, 'SLP', kind, month, f'SLP3209_{sub}_{month}_{kind}.txt', io.BytesIO(data), len(data), dict(mode='include', subs=sub, **more), 'corp\\ana')

    def text(self, role, rows):
        sep, need = e.SPECS[role]
        cols = sorted(set(need) | {k for r in rows for k in r})
        return '\n'.join([sep.join(cols)] + [sep.join(r.get(k, '') for k in cols) for r in rows]).encode()

    def source(self, role, months, kind='official', mode='all', subs=''):
        rows = [self.of('RAPID', '5', period=m) for m in months.split(', ')] if role == 'OF' else [self.ccd_line('0000000001', '5', period=months)]
        data = self.text(role, rows)
        return e.upload(self.home, role, kind, months, f'{role}_{months}{".dlt" if role == "CCD" else ".tsv"}', io.BytesIO(data), len(data), dict(mode=mode, subs=subs), 'corp\\ana')

    def look(self, today=TODAY):
        b = loaded.board(self.home, today=today)
        g = b['grid']
        return g, {(m, s): ' '.join(x[0] for x in g['cells'][m][s]) for m in g['months'] for s in g['subs']}

    def test_what_is_loaded_interim_and_missing(self):
        self.scope('M164', 'M692', last='2026-09')
        self.source('OF', '2026-10, 2026-11'); self.source('CCD', '2026-10'); self.source('CCD', '2026-11', 'interim')
        self.slp_file('M164', '2026-10'); self.slp_file('M164', '2026-11', 'interim'); self.slp_file('M692', '2026-11', 'interim'); self.slp_file('M692', '2026-11')
        g, cells = self.look()
        self.assertEqual((g['months'], g['subs'], g['registers']), (['2026-11', '2026-10'], ['M164', 'M692'], []))
        # OF, SLP, CCD, Exchange IT. The official file counts before the interim one.
        self.assertEqual(cells, {('2026-10', 'M164'): 'full full full none', ('2026-10', 'M692'): 'full none full none', ('2026-11', 'M164'): 'full interim interim none', ('2026-11', 'M692'): 'full full interim none'})
        ids = {f['id']: f for f in loaded.files(self.home)}
        self.assertEqual([ids[i]['kind'] for i in g['cells']['2026-11']['M692'][1][1]], ['official'])

    def test_months_that_miss_nothing(self):
        self.scope('M164', last='2026-08')
        self.scope('M692', last='2026-10')
        self.scope('M205', last='2026-01')
        with closing(offsets.connect(self.home)) as c, c:
            c.execute("UPDATE scope SET active=0 WHERE sub='M205'")
        self.exchange_for('2026-09', 'exclude', 'M164')
        self.source('CCD', '2026-12'); self.source('CCD', '2025-03')
        g, cells = self.look()
        self.assertEqual((g['months'], g['subs']), (['2026-12', '2026-11', '2026-10', '2026-09'], ['M164', 'M692']))  # an old CCD file does not add its month
        self.assertEqual(cells[('2026-12', 'M164')], 'off off full off')    # the month is not over
        self.assertEqual(cells[('2026-10', 'M692')], 'off off off off')     # before its first month
        self.assertEqual((cells[('2026-09', 'M164')], cells[('2026-09', 'M692')]), ('none none none off', 'off off off full'))  # the exchange file is not for M164

    def exchange_for(self, month, mode, subs):
        from openpyxl import Workbook
        import generation
        w = Workbook(); w.active.title, head = generation.AUX['Exchange IT']; w.active.append(head); out = io.BytesIO(); w.save(out)
        return e.upload(self.home, 'Exchange IT', 'official', month, 'it.xlsx', io.BytesIO(out.getvalue()), len(out.getvalue()), dict(mode=mode, subs=subs), 'corp\\ana')

    def test_released_months_and_no_subnominal_yet(self):
        self.slp_file('M300', '2026-10'); self.source('OF', '2026-10')
        g, cells = self.look()
        self.assertEqual((g['subs'], cells[('2026-10', 'M300')]), (['M300'], 'full full none none'))
        self.scope('M164', last='2026-11')
        with closing(offsets.connect(self.home)) as c, c:
            c.execute("INSERT INTO release(sub,period,run,net,closing) VALUES('M164','2026-10','r','0','0')")
        g, cells = self.look()
        # A new subnominal stays in the grid beside the registered ones, before its opening is registered.
        self.assertEqual((g['subs'], g['months'][-1], cells[('2026-10', 'M164')], cells[('2026-10', 'M300')]), (['M164', 'M300'], '2026-10', 'full none none none', 'full full none none'))
        self.slp_file('M777', '2026-11')
        g, cells = self.look()
        self.assertEqual((g['subs'], cells[('2026-10', 'M777')], cells[('2026-11', 'M777')]), (['M164', 'M300', 'M777'], 'full off off off', 'none full none none'))
        self.scope('M777', last='2026-11')
        self.assertEqual(self.look()[1][('2026-11', 'M777')], 'off full off off')
        with closing(offsets.connect(self.home)) as c, c:
            c.execute("UPDATE scope SET active=0 WHERE sub='M777'")
        self.assertEqual(self.look()[0]['subs'], ['M164', 'M300'])

    def test_new_subnominals_of_each_tab(self):
        import sides
        self.scope('M164', last='2026-09'); self.source('OF', '2026-10'); self.slp_file('M300', '2026-10')
        sides.save(self.home, 'M900', 'credit', 'M164', '', 'its credit', 'ana'); sides.save(self.home, 'M901', 'credit', 'M205', '', 'its credit', 'ana')
        try:
            for tab, subs in (('debit', ['M164', 'M205', 'M300']), ('credit', ['M900', 'M901'])):
                sides.use(tab)
                self.assertEqual(self.look()[0]['subs'], subs, tab)
        finally:
            sides.use('')

    def test_removed_files_do_not_count_and_nothing_loaded(self):
        self.assertEqual(loaded.board(self.home, today=TODAY), dict(files=[], grid=dict(months=[], subs=[], registers=[], cells={}, shared={}, sources=loaded.SOURCES), unknown=0))
        self.scope('M164', last='2026-10')
        up = self.source('OF', '2026-11')
        import intake
        intake.remove(self.home, up['id'], 'wrong file')
        self.assertEqual(self.look()[1][('2026-11', 'M164')], 'none none none none')
        f, = loaded.files(self.home)
        self.assertEqual((f['state'], f['by'], [x[1:3] for x in f['log']]), ('removed', 'corp\\ana', [['remove', 'wrong file']]))
        # The same file again: loaded anew, by whoever did that.
        data = self.text('OF', [self.of('RAPID', '5', period='2026-11')])
        e.upload(self.home, 'OF', 'official', '2026-11', 'x.tsv', io.BytesIO(data), len(data), dict(mode='all', subs=''), 'corp\\ben')
        f, = loaded.files(self.home)
        self.assertEqual((f['state'], f['by'], self.look()[1][('2026-11', 'M164')]), ('unused', 'corp\\ben', 'full none none none'))


class Screen(App):
    def test_who_loaded_what(self):
        self.scope('M164', last='2026-08')
        sep, need = e.SPECS['SLP']
        cols = sorted(set(need) | set(self.slp('1', '1')))
        for name, op, more in (('a.txt', 'upload', dict(role='SLP', kind='official', period='2026-09', scope_mode='include', scope_subs='M164')),):
            path = self.home.parent / (self.home.name + name)
            path.write_text(sep.join(cols) + '\n' + sep.join(self.slp('0101', '5').get(k, '') for k in cols))
            self.addCleanup(path.unlink)
            self.bridge._files['SLP'] = [path]
            self.op(op, **more)
        b = self.op('files-board')
        f, = b['files']
        self.assertEqual((f['by'], f['months'], f['subs'], f['state'], b['unknown'], b['mine']), (self.bridge._actor, ['2026-09'], ['M164'], 'unused', 0, None))
        self.assertRegex(f['at'], r'^\d{4}-\d\d-\d\d \d\d:\d\d$')
        self.assertEqual(list(self.op('files-who')), [0, 0])
        r, = self.op('input-review-files')
        self.assertEqual((r['at'], r['by']), (f['at'], f['by']))

    def test_files_of_an_earlier_version(self):
        """The history of the locks says who loaded a file, when just one person held the inputs at that moment."""
        self.table('OF', '2026-09', [self.of('RAPID', '5')]); self.table('CCD', '2026-09', [self.ccd_line('1', '5')]); self.table('CCD', '2026-10', [self.ccd_line('2', '5', period='2026-10')])
        with closing(e.db(self.home)) as c, c:
            c.execute("DELETE FROM source_audit")
            c.execute("UPDATE files SET uploaded='2026-10-03 08:15:20' WHERE role='OF'")
            c.execute("UPDATE files SET uploaded='2026-10-05 08:15:20' WHERE coverage='2026-09' AND role='CCD'")
            c.execute("UPDATE files SET uploaded='2026-10-31 21:30:00' WHERE coverage='2026-10'")
        root = Path(self.bridge._coord.root) / 'audit'
        put = lambda month, name, *rows: ((root / month).mkdir(parents=True, exist_ok=True), (root / month / f'{name}.jsonl').write_text('\n'.join(r if isinstance(r, str) else json.dumps(r) for r in rows)))
        lease = lambda who, n, start, end, scope='inputs': [dict(at=start, event='acquire', scope=scope, account=who, number=n), dict(at=end, event='release', scope=scope, account=who, number=n)]
        put('2026-10', 'a', *lease('corp\\ana', 7, '2026-10-03T12:15:18+04:00', '2026-10-03T12:15:21+04:00'), '{broken', *lease('corp\\ana', 8, '2026-10-05T12:10:00+04:00', '2026-10-05T12:20:00+04:00', 'config'))
        put('2026-11', 'b', *lease('corp\\ben', 9, '2026-11-01T01:29:59+04:00', '2026-11-01T01:30:02+04:00'), dict(at='2026-10-05T12:00:00+04:00', event='acquire', scope='inputs', account='corp\\ben', number=6))
        self.assertEqual(self.op('files-board')['unknown'], 3)
        self.assertEqual(list(self.op('files-who')), [2, 1])
        b = self.op('files-board')
        self.assertEqual({(f['role'], f['months'][0]): f['by'] for f in b['files']}, {('OF', '2026-09'): 'corp\\ana', ('CCD', '2026-10'): 'corp\\ben', ('CCD', '2026-09'): ''})
        self.assertEqual((b['unknown'], {f['at'] for f in b['files']}), (0, {'2026-10-03 08:15', '2026-10-05 08:15', '2026-10-31 21:30'}))
        self.assertEqual(list(self.op('files-who')), [0, 0])

    def test_registers_and_what_is_switched_off(self):
        self.scope('M164', last='2026-08')
        with closing(e.db(self.home)) as c, c:
            import ticket360
            ticket360.schema(c)
            for role, month in (('LG', '2026-09'), ('LG', '2026-11'), ('RAF', '2026-10')):
                c.execute('INSERT INTO ref_upload(role,period,name,sha,actor,codes,accepted,at) VALUES(?,?,?,?,?,?,?,?)', (role, month, f'{role} {month}.txt', role + month, 'corp\\ana', '[]', 3, '2026-11-02 07:00:00'))
        with patch('loaded.date') as day:
            day.today.return_value = TODAY
            g = self.op('files-board')['grid']
            self.assertEqual((g['registers'], {m: [x[0] for x in v] for m, v in g['shared'].items()}), (['LG', 'RAF'], {'2026-09': ['full', 'off'], '2026-10': ['none', 'full'], '2026-11': ['full', 'none']}))
            self.op('feature-save', scope='everyone', name='', changes=json.dumps({'raf.view': False}))
            b = self.op('files-board')
            self.assertEqual((b['grid']['registers'], {f['role'] for f in b['files']}), (['LG'], {'LG'}))
        self.op('feature-save', scope='everyone', name='', changes=json.dumps({'inputs.load': False}))
        self.refused('switched off', 'files-who')
        self.op('files-board')
