"""The screen Computations: what other subnominals have open against the same worked out line by line here, runs beside other jobs, what is
said about each computation, and who may do what."""
import json
import random
import threading
import time
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import computations
import computed
import coord
import engine as e
import jobs
import other_subs
import pool
import register_values
import tickets
from testkit import App, Home

D = Decimal
SUBS = ('M164', 'M205', 'M692', 'M900')


def ten(doc):
    t = tickets.ticket(doc)
    return t[-10:] if t else ''


class Others(Home):
    def setUp(self):
        super().setUp()
        self.scope(*SUBS)

    def links(self, *pairs):
        path = self.home / 'r.csv'
        path.write_text('ORIGINAL TICKET,Document\n' + ''.join(f'{a},{b}\n' for a, b in pairs))
        tickets.upload(self.home, path, '2026-08', 'ana')

    def seen(self, sub, *docs):
        got = register_values.page(self.home, [[sub, d, 'AED'] for d in docs])
        return [{k: v for k, v in r.items() if k in other_subs.KEYS and k != 'oth_at'} for r in got]

    def test_document_and_related(self):
        self.item('2858000001', '10'); self.item('2858000001', '5.50', 'M205'); self.item('2858000001', '-1', 'M900', state='pending'); self.item('2858000001', '99', 'M692', state='offset')
        self.item('2858000002', '7', 'M692'); self.item('2858000003', '3', 'M692'); self.item('2858000003', '-3', 'M205'); self.item('2858000009', '1'); self.item('', '1'); self.item('ABC', '1')
        self.links(('2858000001', '2858000002'), ('2858000002', '2858000003'))
        self.assertEqual(self.seen('M164', '2858000001'), [{}])
        r = other_subs.compute(self.home, 'M164', 'ana')
        self.assertEqual((r['documents'], r['found']), (2, 1))
        self.assertEqual(self.seen('M164', '2858000001', '176-2858000001', '2858000009', 'ABC'),
                         [dict(oth='4.50', oth_in='M205 5.50, M900 -1.00', oth_r='7.00', oth_in_r='2858000002 in M692 7.00; 2858000003 in M205 -3.00, M692 3.00'), {}, {}, {}])
        self.assertEqual(self.seen('M205', '2858000001'), [{}])  # that one is not computed yet
        self.assertEqual(register_values.page(self.home, [['M205', '2858000001', 'AED']])[0]['oth_at'], register_values.NEVER)

    def test_the_original_and_the_related_tickets_are_told_apart(self):
        for doc, sub in (('2858000003', 'M164'), ('2858000001', 'M164'), ('176-2858000001', 'M692'), ('2858000002', 'M205'), ('2858000004', 'M900')):
            self.item(doc, '5', sub)
        self.links(('2858000001', '2858000002'), ('2858000002', '2858000003'), ('2858000002', '2858000004'))
        other_subs.compute(self.home, 'M164', 'ana'); other_subs.compute(self.home, 'M205', 'ana')
        rest = 'in M205 5.00; 2858000004 in M900 5.00'
        self.assertEqual(self.seen('M164', '2858000003', '2858000001'), [dict(oth_o='5.00', oth_in_o='1762858000001 in M692', oth_r='10.00', oth_in_r='2858000002 ' + rest),
                                                                        dict(oth='5.00', oth_in='M692', oth_r='10.00', oth_in_r='2858000002 ' + rest)])
        self.assertEqual(self.seen('M205', '2858000002'), [dict(oth_o='10.00', oth_in_o='1762858000001 in M164 5.00, M692 5.00', oth_r='10.00', oth_in_r='2858000003 in M164 5.00; 2858000004 in M900 5.00')])
        # Without the reissue links there is only the document itself.
        self.assertEqual([k for g, some in register_values.columns({'reissue'}, self.home) if g == 'Other subnominals' for k, _, _ in some], ['oth', 'oth_in', 'oth_at'])

    def test_many_related_tickets(self):
        docs = [f'28580001{n:02d}' for n in range(9)]
        self.item('2858000001', '1'); self.links(*((('2858000001', d) for d in docs)))
        for d in docs:
            self.item(d, '2', 'M205')
        other_subs.compute(self.home, 'M164', 'ana')
        x, = self.seen('M164', '2858000001')
        self.assertEqual((x['oth_r'], x['oth_in_r'].count('; '), x['oth_in_r'][:23], x['oth_in_r'][-30:]), ('18.00', 5, '2858000100 in M205 2.00', '2858000105 in M205 2.00 and 3 more'[-30:]))

    def test_values_of_an_earlier_version(self):
        import linefiles
        self.item('2858000002', '1'); self.item('2858000001', '5', 'M205'); self.links(('2858000001', '2858000002'))
        # It wrote files without the two columns, and did not say that the original ticket is told apart.
        table = linefiles.TABLES['other_value']; now = [c for c in table.columns if c[0] not in table.added]; names = [c[0] for c in now]
        with patch.object(table, 'columns', now), patch.object(table, 'names', names):
            real = linefiles.Lines.write
            with patch.object(linefiles.Lines, 'write', lambda me, name, pack, select, **k: real(me, name, pack, f"SELECT {','.join(names[1:])} FROM ({select})", **k)):
                other_subs.compute(self.home, 'M164', 'ana')
        file, = linefiles.folder(self.home, 'other_value').rglob('*.parquet')
        import duckdb
        self.assertNotIn('oth_o', [r[0] for r in duckdb.sql(f"SELECT name FROM parquet_schema('{file.as_posix()}')").fetchall()])
        self.save("UPDATE computed SET uses=json_remove(uses,'$.\"Original ticket\"') WHERE kind='others'")
        self.item('2858000002', '3', 'M692'); other_subs.compute(self.home, 'M692', 'ana')  # both kinds beside each other
        self.assertEqual(self.seen('M164', '2858000002'), [{}]); self.assertEqual(self.seen('M692', '2858000002')[0]['oth_o'], '5.00')
        why = {r['sub']: r['cells']['others'] for r in computations.listing(self.home)['rows']}
        self.assertIn('not told apart', why['M164']['why']); self.assertNotIn('not told', why['M692'].get('why', ''))

    def test_against_the_lines(self):
        rnd = random.Random(5)
        docs = [f'28580{n:05d}' for n in range(60)]
        pairs = [(docs[i], docs[i + 1]) for i in range(0, 30) if i % 5 != 4]
        self.links(*pairs)
        above = {b: a for a, b in pairs}

        def family(d):
            while d in above:
                d = above[d]
            return d
        for _ in range(500):
            d = rnd.choice(docs)
            self.item(rnd.choice((d, d, d, '176' + d, '176-' + d, 'X' + d)), f'{rnd.randrange(-9000, 9000) / 100 or 1:.2f}', rnd.choice(SUBS), state=rnd.choice(('open', 'open', 'open', 'pending', 'offset')))
        lines = [(r[0], r[1], D(r[2])) for r in self.sql("SELECT sub,doc,aed FROM item WHERE state IN ('open','pending')") if ten(r[1])]
        kept = {}
        for sub in SUBS:
            other_subs.compute(self.home, sub, 'ana', kept=kept)
        self.assertEqual(list(Path(self.home).glob('*.parquet')), [])
        for sub in SUBS:
            for doc in sorted({d for s, d, _ in lines if s == sub}):
                n, own, first, rel = ten(doc), defaultdict(D), defaultdict(D), defaultdict(D)
                for s, d, v in lines:
                    if s != sub and ten(d) == n:
                        own['', s] += v
                    elif s != sub and family(ten(d)) == family(n) and (family(n) != n or n in above.values()):
                        (first if ten(d) == family(n) else rel)[ten(d), s] += v
                want = {}
                for key, some in (('oth', own), ('oth_o', first), ('oth_r', rel)):
                    if some:
                        want[key] = str(sum(some.values()))
                        said = {t: ', '.join(s + (f' {v:,.2f}' if len(some) > 1 else '') for (x, s), v in sorted(some.items()) if x == t) for t in sorted({t for t, _ in some})}
                        full = {t: next((c for c in ('176',) if any(s != sub and ten(d) == t and d.startswith(c) for s, d, _ in lines)), '') for t in said}
                        want[key.replace('oth', 'oth_in')] = '; '.join((f'{full[t]}{t} in ' if t else '') + x for t, x in said.items())
                self.assertEqual(self.seen(sub, doc), [want], (sub, doc))

    def test_again_after_changes(self):
        self.item('2858000001', '10'); uid = self.item('2858000001', '5', 'M205')
        other_subs.compute(self.home, 'M164', 'ana')
        self.assertEqual(self.seen('M164', '2858000001')[0]['oth'], '5.00')
        self.save("UPDATE item SET aed='8.00' WHERE line_uid=?", uid)
        self.assertEqual(self.seen('M164', '2858000001')[0]['oth'], '5.00')  # as computed
        why = lambda: {r['sub']: r['cells']['others'] for r in computations.listing(self.home)['rows']}['M164']
        self.assertEqual((why()['state'], why()['why']), ('late', 'M205 changed'))
        other_subs.compute(self.home, 'M164', 'ana')
        self.assertEqual((self.seen('M164', '2858000001')[0]['oth'], why()['state']), ('8.00', 'ok'))
        self.assertEqual(self.sql('SELECT count(*) FROM other_set'), [(1,)])
        self.save("UPDATE item SET state='offset' WHERE line_uid=?", uid)
        self.assertEqual(other_subs.compute(self.home, 'M164', 'ana')['found'], 0)
        self.assertEqual(self.seen('M164', '2858000001'), [{}])

    def test_columns_and_excel_files(self):
        from openpyxl import load_workbook
        import offsets
        self.item('2858000001', '10'); self.item('2858000001', '5', 'M205'); self.item('2858000002', '1')

        def heads():
            offsets.export_data(self.home, 'pool', 'M164', '', self.home / 'x.xlsx', hide=set())
            rows = [r for r in load_workbook(self.home / 'x.xlsx')['Exception Pool'].iter_rows(values_only=True)]
            top = next(i for i, r in enumerate(rows) if 'Line ID' in r)
            return [dict(zip(rows[top], r)) for r in rows[top + 1:]]
        name = 'Other subnominals document AED'
        self.assertNotIn(name, heads()[0])
        self.assertNotIn('Other subnominals', [g for g, _ in register_values.columns((), self.home)])
        other_subs.compute(self.home, 'M164', 'ana')
        by = {r['Document']: r for r in heads()}
        self.assertEqual((by['2858000001'][name], by['2858000001']['Document open in'], by['2858000002'][name]), (5, 'M205', None))
        self.assertTrue(by['2858000002']['Other subnominals computed'].startswith('20'))
        self.assertIn('Other subnominals', [g for g, _ in register_values.columns((), self.home)])
        self.assertNotIn('Other subnominals', [g for g, _ in register_values.columns({'others'}, self.home)])


class Runs(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M205')
        self.item('2858000001', '10'); self.item('2858000001', '5', 'M205')

    def table_(self):
        return {(r['sub'], k): x for r in self.op('compute-list')['rows'] for k, x in r['cells'].items()}

    def test_a_run_says_what_it_did(self):
        got = self.op('compute-list')
        self.assertEqual([k for k, _ in got['kinds']], ['reissue', 'next', 'registers', 'others'])
        self.assertEqual({x['state'] for x in self.table_().values()}, {'never'})
        out = self.op('compute-start', subs='M164,M205', kinds='reissue,next,registers,others')
        self.assertEqual((out['total'], out['done'], out['nofile'], out['failed'], out['text']), (8, 6, 2, 0, '6 of 8 done, 2 without a file yet.'))
        self.assertEqual([(s['sub'], s['kind'], s['state']) for s in out['steps']][:5], [('M164', 'reissue', 'done'), ('M164', 'next', 'nofile'), ('M164', 'registers', 'done'), ('M164', 'others', 'done'), ('M205', 'reissue', 'done')])
        self.assertIn('No CCD file of 2026-10', out['steps'][1]['text'])
        cells = self.table_()
        self.assertEqual({k: x['state'] for k, x in cells.items() if k[1] != 'next'}, {(s, k): 'ok' for s in ('M164', 'M205') for k in ('reissue', 'registers', 'others')})
        self.assertEqual(cells['M164', 'others']['said'], '1 of 1 document open in another subnominal')
        self.assertEqual(self.op('compute-list', only='run'), dict(run=self.bridge._run.view()))
        # Only what is not up to date is done again.
        self.item('2858000007', '1')
        cells = self.table_()
        self.assertEqual((cells['M164', 'registers']['why'], cells['M205', 'registers']['state'], cells['M205', 'others']['why']), ('1 open line came later', 'ok', 'M164 changed'))
        out = self.op('compute-start', subs='M164,M205', kinds='registers,others', only='late')
        self.assertEqual([(s['sub'], s['kind']) for s in out['steps']], [('M164', 'registers'), ('M164', 'others'), ('M205', 'others')])
        self.refused('up to date', 'compute-start', subs='M164,M205', kinds='registers', only='late')
        for q, why in ((dict(subs='', kinds='others'), 'Tick at least'), (dict(subs='M164', kinds='x'), 'Tick at least'), (dict(subs='M777', kinds='others'), 'M777 is not among')):
            self.refused(why, 'compute-start', **q)

    def test_next_month_and_registers_changed(self):
        self.table('CCD', '2026-10', [self.ccd_line('2858000001', '10', period='2026-10')])
        line = self.slp('x', '1', ticket='2858000001')
        sep, cols = e.SPECS['SLP']
        text = '\n'.join([sep.join(sorted(cols))] + [sep.join(line.get(k, '') for k in sorted(cols))]).encode()
        import io
        e.upload(self.home, 'SLP', 'official', '2026-10', 'SLP.txt', io.BytesIO(text), len(text), dict(mode='include', subs='M164', replace=''))
        out = self.op('compute-start', subs='M164', kinds='next')
        self.assertEqual((out['done'], out['steps'][0]['text']), (1, '1 of 1 open lines are in the files of 2026-10.'))
        self.assertEqual(self.table_()['M164', 'next']['state'], 'ok')
        self.save("UPDATE scope SET last='2026-10' WHERE sub='M164'")
        self.assertEqual(self.table_()['M164', 'next']['why'], '2026-11 comes next')
        self.op('compute-start', subs='M164', kinds='reissue,registers')
        f = self.home / 'r.csv'; f.write_text('ORIGINAL TICKET,Document\n2858000001,2858000002\n')
        tickets.upload(self.home, f, '2026-09', 'ana')
        cells = self.table_()
        self.assertEqual((cells['M164', 'reissue']['why'], cells['M164', 'registers']['why']), ('Reissue Pool changed', 'Reissue Pool changed'))

    def test_other_jobs_go_on_beside_it_and_it_can_be_stopped(self):
        begun, go = threading.Event(), threading.Event()
        real = other_subs.compute

        def slow(*a, **k):
            begun.set(); self.assertTrue(go.wait(20))
            return real(*a, **k)
        other_subs.compute = slow
        self.addCleanup(setattr, other_subs, 'compute', real)
        b = self.bridge
        job = b.call('compute-start', {'subs': 'M164,M205', 'kinds': 'others', 'from': 'compute debit'})['value']
        self.assertTrue(begun.wait(20))
        now = self.op('jobs-now')
        self.assertEqual([(x['op'], x['name'], x['page'], x['tab'], x['part'], x['done'], x['kept']) for x in now], [('compute-start', 'Computations', 'compute', 'debit', 0, False, True)])
        self.assertIn('M164: Other subnominals', now[0]['step'])
        self.assertEqual(b.call('job', job)['value']['state'], 'running')
        # A search, and a heavy job on the other subnominal and on the same one.
        self.op('open-check', kind='inter')
        self.assertEqual(self.op('reco-generate', sub='M205', tolerance='0', mode='no-line')['auto'], 0)
        self.assertEqual(self.op('reco-generate', sub='M164', tolerance='0', mode='no-line')['auto'], 0)
        self.refused('Another job is running: Computations', 'compute-start', subs='M164', kinds='others')
        self.refused('Computations is still running', 'storage-compact')
        self.assertTrue(self.op('compute-stop')['stopping'])
        go.set()
        while (r := b.call('job', job)['value'])['state'] == 'running':
            time.sleep(.01)
        self.assertEqual((r['result']['text'], [s['state'] for s in r['result']['steps']]), ('1 of 2 done, 1 stopped.', ['done', 'stopped']))
        self.assertEqual(self.op('jobs-now'), [])  # its screen took the result

    def test_a_subnominal_somebody_works_on_is_tried_again_at_the_end(self):
        busy, real, order = [2], computations._step, []

        def step(b, sub, *a):
            order.append(sub)
            if sub == 'M164' and busy[0]:
                busy[0] -= 1
                raise coord.LeaseBusy('M164 is in use by ana.')
            return real(b, sub, *a)
        with patch.object(computations, '_step', step), patch.object(computations, 'PAUSE', .05), patch.object(computations, 'PATIENCE', .4):
            out = self.op('compute-start', subs='M164,M205', kinds='others')
            self.assertEqual((out['text'], order), ('2 of 2 done.', ['M164', 'M205', 'M164', 'M164']))
            busy[0] = 1000
            out = self.op('compute-start', subs='M164,M205', kinds='others')
        self.assertEqual([(s['state'], s['text']) for s in out['steps']], [('failed', 'M164 is in use by ana.'), ('done', '1 of 1 documents are open in another subnominal.')])

    def test_a_result_nobody_took_stays_until_it_is_seen(self):
        ident = self.bridge.call('reco-generate', {'sub': 'M164', 'tolerance': '0', 'mode': 'no-line', 'from': 'reco debit'})['value']['id']
        self.bridge._jobs[ident].result(20)
        now = self.op('jobs-now')
        self.assertEqual([(x['id'], x['done'], x['step'], x['page']) for x in now], [(ident, True, '0 groups offset, 0 proposals wait for approval.', 'reco')])
        self.assertEqual(self.op('jobs-now', seen=ident), [])
        # The page took the result while another screen was open: it is still offered, until its own screen asks.
        ident = self.bridge.call('reco-generate', {'sub': 'M164', 'tolerance': '0', 'mode': 'no-line', 'from': 'reco debit'})['value']['id']
        self.bridge._jobs[ident].result(20)
        self.op('job', id=ident, **{'from': 'pool debit'})
        self.assertEqual([x['id'] for x in self.op('jobs-now')], [ident])
        self.op('job', id=ident, **{'from': 'reco debit'})
        self.assertEqual(self.op('jobs-now'), [])
        bad = self.bridge.call('reco-generate', {'sub': 'M777', 'tolerance': '0', 'mode': 'no-line'})['value']['id']
        self.bridge._jobs[bad].exception(20)
        self.assertEqual([(x['failed'], x['step']) for x in self.op('jobs-now')], [(True, 'Select a registered, active subnominal.')])

    def test_who_may(self):
        self.op('settings-group-save', name='Clerks', level='operator', subs='M164', release='0', upload='0')
        self.op('settings-user-save', account='corp\\clerk', group_name='Clerks', enabled='1')
        self.bridge._actor = 'corp\\clerk'
        self.assertEqual([r['sub'] for r in self.op('compute-list')['rows']], ['M164'])
        self.refused('M205 is not among', 'compute-start', subs='M164,M205', kinds='others')
        self.assertEqual(self.op('compute-start', subs='M164', kinds='others')['done'], 1)
        import workspace
        self.bridge._actor = workspace.account()
        self.op('feature-save', scope='everyone', changes=json.dumps({'pool.others': False}))
        self.assertNotIn('others', dict(self.op('compute-list')['kinds']))
        self.refused('Other subnominals: see and compute', 'compute-start', subs='M164', kinds='others')
        self.assertNotIn('oth', self.op('values-page', lines=json.dumps([['M164', '2858000001', 'AED']]))['rows'][0])


class Lanes(Home):
    def test_which_jobs_wait_for_each_other(self):
        fact = lambda op: dict(op=op, lane=jobs.lane(op))
        self.assertEqual([jobs.room(op, [fact('compute-start')]) for op in ('generate', '360-search')], ['heavy', 'light'])
        for op, running in (('generate', 'files-load'), ('360-search', 'export'), ('year-close', '360-search'), ('360-search', 'year-close')):
            with self.assertRaisesRegex(ValueError, 'finish'):
                jobs.room(op, [fact(running)])
        self.assertEqual([jobs.part(x) for x in ('Reading 1 of 4: x', '3 of 4', 'Reading', '9 of 4', '1,001 of 2,000')], [0, .5, None, None, .5])

    def test_what_an_earlier_version_computed(self):
        self.scope('M164')
        self.item('2858000001', '1')
        self.save("INSERT INTO reissue_refresh VALUES('M164','','ana','2026-11-02T10:11:12+00:00',1,0,0)") if self.sql("SELECT 1 FROM sqlite_master WHERE name='reissue_refresh'") else None
        self.save("INSERT INTO next_run(sub,period,actor,evidence,checked,matched) VALUES('M164','2026-10','ana','{}',1,1)")
        cells = computations.listing(self.home)['rows'][0]['cells']
        self.assertEqual((cells['next']['state'], cells['next']['actor'], cells['next']['month'], cells['next']['why']), ('late', 'ana', '2026-10', 'linked tickets are not looked for yet'))


if __name__ == '__main__':
    import unittest
    unittest.main()
