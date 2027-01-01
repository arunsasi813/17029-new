"""What an OF file says when it is loaded: the movements, and the document numbers of the entries in it."""
import json
import re
import unittest
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import accounts
import engine as e
import entries
import generation as g
import of_feed
import pool
import sides
from testkit import App, Home


class Ids(unittest.TestCase):
    def test_short_different_and_checked(self):
        made = [of_feed.code(n) for n in range(1, 8001)]
        self.assertEqual((len(set(made)), {len(x) for x in made[:6144]}, {len(x) for x in made[6144:]}), (8000, {5}, {6}))
        self.assertTrue(all(of_feed.is_code(x) and re.fullmatch('E[2-9][A-Z][2-9A-Z]{2,3}', x) and not set('IO') & set(x) for x in made))
        wrong = sum(of_feed.is_code(made[0][:i] + x + made[0][i + 1:]) for i in range(1, 5) for x in of_feed.SIGNS if x != made[0][i])
        self.assertLess(wrong, 6)  # of 124 ways to mistype one sign
        self.assertTrue(of_feed.is_code('E000012') and not of_feed.is_code('E12') and not of_feed.is_code('EMD'))

    def test_found_in_a_description(self):
        a, b = of_feed.code(1), of_feed.code(2)
        self.assertEqual(of_feed.named(f'{a} RAF 2858212345'), {a})
        self.assertEqual(of_feed.named(f'jv oct/{a.lower()},{b}; E000123.'), {a, b, 'E000123'})
        for text in (f'X{a}', f'{a}9', a[:4], 'EACH E4X E2E PAYMENT', 'RE' + a):
            self.assertEqual(of_feed.named(text), set(), text)


class Feed(App):
    def file(self, period, *rows):
        return self.table('OF', period, [dict(self.of(source, aed, period, sub, doc=doc), Description=text) for sub, source, aed, doc, text in rows])

    def entry(self, sub='M164', aed='100', doc='11'):
        uid = self.item(doc, aed, sub)
        import tagging
        tagging.give(self.home, [uid], dict(account='RAF', remark=''), 'ana')
        q = dict(sub=sub, month='2026-10')
        return entries.generate(self.home, q, entries.preview(self.home, q)['proof'], 'ana')['id']

    def setUp(self):
        super().setUp()
        self.scope('M164', 'M205')
        accounts.save_account(self.home, dict(key='RAF', name='RAF', nominal='21150', text='To the airline <DOC>'), 'boss')

    def refs(self):
        return {r[0]: r[1:] for r in self.sql('SELECT id,ref,ref_by FROM entry')}

    def test_the_description_is_as_it_was_set_up(self):
        """The entry ID stands there only where <ENTRY> was written: the posting is found without it."""
        ident = self.entry(); rows = entries.detail(self.home, dict(id=ident, view='rows'))['rows']
        self.assertEqual([r[-1] for r in rows], [f'{ident} RAF 11', 'To the airline 11'])

    def load(self, *rows, period='2026-10', name='of.tsv'):
        """Load an OF file: (subnominal, source, AED, OF document number, reconciliation code[, description])."""
        rows = [dict(self.of(source, aed, period, sub, doc=doc), **{'Reconciliation Code': code, 'Line Description': more[0] if more else ''}) for sub, source, aed, doc, code, *more in rows]
        cols, path = sorted(set(e.SPECS['OF'][1]) | set(rows[0])), self.home / name; path.write_text('\n'.join('\t'.join(r) for r in [cols, *[[r.get(k, '') for k in cols] for r in rows]])); self.picks([path]); self.bridge.pick('OF')
        out = self.op('upload', role='OF', kind='official', period=period, scope_mode='all')[-1]; self.assertNotIn('error', out); return {x[0]: x[1] for x in out.get('entries', [])}

    def test_found_by_reconciliation_code_and_amount(self):
        a, b, c = self.entry(doc='2858000011'), self.entry(doc='12', aed='-40'), self.entry('M205', doc='13', aed='7')
        got = self.load(('M164', 'Spreadsheet', '-100', '4501', '2858000011'), ('M164', 'Spreadsheet', '40.01', '4502', '12'), ('M164', 'RAPID', '40', '4503', '12'), ('M205', 'Spreadsheet', '-5', '4504', '13'), ('M205', 'Spreadsheet', '-2', '4504', '13'), ('M164', 'Spreadsheet', '-7', '4505', '13'))
        self.assertEqual(got, {a: '4501', c: '4504'})  # another amount, another source and another subnominal are no posting of it; two lines of one document are
        self.assertEqual(self.refs()[b], ('', '')); self.assertEqual(self.load(('M164', 'Spreadsheet', '40', '4600', '12'), period='2026-11', name='of2.tsv'), {b: '4600'}); self.assertEqual(entries.fetch(self.home), [])
        with closing(e.db(self.home)) as i: self.assertEqual([tuple(r[:3]) + (r[5],) for r in of_feed.posted(i, c)], [('M205', '13', '4504', -700)])

    def test_with_and_without_the_airline_code(self):
        a = self.entry(doc='1762858000011'); b = self.entry(doc='2858000022', aed='8'); self.assertEqual(self.load(('M164', 'Spreadsheet', '-100', '1', '2858000011'), ('M164', 'Spreadsheet', '-8', '2', '176-2858000022'.replace('-', ''))), {a: '1', b: '2'})

    def test_a_posting_is_of_one_entry(self):
        """Two entries of the same document and amount: each has a posting of its own, the earlier entry the earlier one. An ID in the description goes before."""
        a, b = self.entry(doc='11'), self.entry(doc='11'); self.assertEqual(self.load(('M164', 'Spreadsheet', '-100', '71', '11')), {a: '71'}); self.assertEqual(self.load(('M164', 'Spreadsheet', '-100', '72', '11'), period='2026-11', name='b.tsv'), {b: '72'})
        c, d = self.entry(doc='15'), self.entry(doc='15'); self.assertEqual(self.load(('M164', 'Spreadsheet', '-100', '81', '15', f'{d} by hand'), ('M164', 'Spreadsheet', '-100', '82', '15'), period='2026-12', name='c.tsv'), {c: '82', d: '81'})

    def test_only_what_comes_after_the_entry(self):
        self.load(('M164', 'Spreadsheet', '-100', '60', '11')); self.save_inputs("UPDATE files SET uploaded='2020-01-01 00:00:00'"); a = self.entry(); self.assertEqual(entries.fetch(self.home), []); self.assertEqual(self.load(('M164', 'Spreadsheet', '-100', '61', '11'), period='2026-11', name='b.tsv'), {a: '61'})

    def save_inputs(self, sql):
        with closing(e.db(self.home)) as c, c: c.execute(sql)

    def test_the_other_subnominal_of_a_transfer(self):
        """An entry of M103 takes a document to M164, which has the same document open with the opposite amount: M164 is told at once and keeps its line;
        the posting of both sides is found by code and amount, and clears both."""
        import allocations, tagging
        self.scope('M103'); mine, theirs = self.item('2858000011', '100', 'M103'), self.item('2858000011', '-100', 'M164'); tagging.give(self.home, [mine], dict(account='TRANSFER', to='M164', remark=''), 'ana'); q = dict(sub='M103', month='2026-10'); made = entries.generate(self.home, q, entries.preview(self.home, q)['proof'], 'ana'); a = made['id']
        self.assertEqual((made['to'], made['kept']), (['M164'], 1)); listed = allocations.listing(self.home, dict(show='all')); self.assertEqual([r[:5] for r in listed['rows']], [[a, 'M103', 'M164', '2858000011', '100.00']]); self.assertEqual(self.sql('SELECT line_uid FROM entry_kept'), [(theirs,)])
        self.assertEqual(self.load(('M103', 'Spreadsheet', '-100', '91', '2858000011'), ('M164', 'Spreadsheet', '100', '92', '2858000011')), {a: '91, 92'})
        for sub, aed, of in (('M103', '-100', '91'), ('M164', '100', '92')): self.item('2858000011', aed, sub, branch='Spreadsheet', ofdoc=of, tag='', period='2026-10')  # the month is in the pool
        import offsets
        for sub in ('M103', 'M164'): self.assertEqual(offsets.generate(self.home, sub, '0', 'exchange')['entry_docs'], 1, sub)
        self.assertEqual(self.sql("SELECT count(*) FROM item WHERE state='open'"), [(0,)])

    def test_found_in_the_pool_by_the_reconciliation(self):
        """The OF file was never searched: the month is in the pool, and the reconciliation knows the posting by code and amount."""
        import offsets
        a, b, c = self.entry(doc='2858000011'), self.entry(doc='12', aed='-40'), self.entry(doc='14', aed='9'); put = lambda doc, aed, of, **k: self.item(doc, aed, ofdoc=of, tag='', period='2026-10', **dict(dict(branch='Spreadsheet'), **k))
        put('1762858000011', '-100', '4501'); put('12', '40.5', '4502'); put('14', '-9', '4503', branch='SLP'); self.assertEqual(offsets.generate(self.home, 'M164', '0', 'exchange')['entry_docs'], 0)  # no month was released after the entries
        self.save("INSERT INTO release(sub,period,run,net,closing,at) VALUES('M164','2026-10','r','0','0',datetime('now','+1 minute'))"); self.assertEqual(offsets.generate(self.home, 'M164', '0', 'exchange')['entry_docs'], 1); self.assertEqual({k: v[0] for k, v in self.refs().items()}, {a: '4501', b: '', c: ''})

    def test_both_sides_of_a_transfer_found_in_the_pool(self):
        """OF gave the two sides different numbers, and the files were never searched: each side is found when its subnominal is reconciled."""
        import offsets, tagging
        self.scope('M103'); mine = self.item('2858000011', '100', 'M103'); self.item('2858000011', '-100', 'M164'); tagging.give(self.home, [mine], dict(account='TRANSFER', to='M164', remark=''), 'ana'); q = dict(sub='M103', month='2026-10'); a = entries.generate(self.home, q, entries.preview(self.home, q)['proof'], 'ana')['id']
        for sub, aed, of in (('M103', '-100', '91'), ('M164', '100', '92')): self.item('2858000011', aed, sub, branch='Spreadsheet', ofdoc=of, tag='', period='2026-10'); self.save("INSERT INTO release(sub,period,run,net,closing,at) VALUES(?,'2026-10','r','0','0',datetime('now','+1 minute'))", sub)
        for sub, ref in (('M103', '91'), ('M164', '91, 92')): self.assertEqual(offsets.generate(self.home, sub, '0', 'exchange')['entry_docs'], 1, sub); self.assertEqual(self.refs()[a][0], ref)
        self.assertEqual(self.sql("SELECT count(*) FROM item WHERE state='open'"), [(0,)])

    def test_the_same_document_in_a_subnominal_the_entry_does_not_go_to(self):
        import tagging
        self.scope('M103', 'M692'); mine = self.item('2858000011', '100', 'M103'); self.item('1762858000011', '-60', 'M164'); self.item('2858000011', '-40', 'M164'); self.item('2858000011', '-99', 'M205'); tagging.give(self.home, [mine], dict(account='TRANSFER', to='M692', remark=''), 'ana'); q = dict(sub='M103', month='2026-10')
        x = entries.preview(self.home, q); self.assertEqual(x['elsewhere'], [['2858000011', '100.00', 'M164', 'M692']])
        # Only the subnominal the entry goes to has something to allocate; M164 keeps its lines free, also when the tag is shared with it.
        import allocations
        made = entries.generate(self.home, dict(q, share='1'), x['proof'], 'ana'); self.assertEqual([r[2] for r in allocations.listing(self.home, dict(show='all'))['rows']], ['M692']); self.assertEqual(self.sql('SELECT count(*) FROM entry_kept'), [(0,)])
        entries.cancel(self.home, made['id'], 'Wrong subnominal', 'ana'); tagging.give(self.home, [mine], dict(account='TRANSFER', to='M164', remark=''), 'ana'); self.assertEqual(entries.preview(self.home, q)['elsewhere'], [])

    def test_loading_of_gives_the_number(self):
        a, b, c = self.entry(), self.entry(doc='12'), self.entry('M205', doc='13')
        entries.set_ref(self.home, '777', 'ana', ident=b)
        path = self.home / 'of.tsv'
        rows = [dict(self.of(source, aed, '2026-10', sub, doc=doc), **{'Line Description': text}) for sub, source, aed, doc, text in (
            ('M164', 'Spreadsheet', '-100', '4501', f'JV {a} to the airline 11'), ('M164', 'Spreadsheet', '-100', '4502', f'{b.lower()} corrected'),
            ('M205', 'Spreadsheet', '-60', '4503', f'{c}/1'), ('M205', 'Spreadsheet', '-40', '4504', f'{c}/2'), ('M205', 'Spreadsheet', '-1', '4505', f'X{c}'))]
        cols = sorted(set(e.SPECS['OF'][1]) | set(rows[0]))
        path.write_text('\n'.join('\t'.join(r) for r in [cols, *[[r.get(k, '') for k in cols] for r in rows]]))
        self.picks([path])
        self.bridge.pick('OF')
        out = self.op('upload', role='OF', kind='official', period='2026-10', scope_mode='all')
        self.assertIn('entries', out[-1], out)
        self.assertEqual(sorted(x[:2] for x in out[-1]['entries']), sorted([[a, '4501'], [c, '4503, 4504']]))
        self.assertEqual(self.refs(), {a: ('4501', 'OF file of.tsv'), b: ('777', 'ana'), c: ('4503, 4504', 'OF file of.tsv')})  # what somebody typed stays
        self.assertEqual(entries.fetch(self.home), [])

    def test_a_file_of_an_earlier_version_is_read_when_asked(self):
        a = self.entry()
        self.file('2026-10', ('M164', 'Spreadsheet', '-100', '4501', a))
        self.assertEqual(self.refs()[a], ('', ''))
        with closing(e.db(self.home)) as c, c:
            c.execute('DELETE FROM of_entry')
            c.execute('DELETE FROM of_movement')
        self.assertEqual(self.op('balance-list')['unread'], 1)
        out = self.op('entry-find')
        self.assertEqual((out['read'], out['left'], [x[:2] for x in out['found']]), (1, 0, [[a, '4501']]))
        self.assertEqual((self.refs()[a][0], self.op('balance-list')['unread']), ('4501', 0))

    def test_movements_follow_the_scope_of_the_file(self):
        self.file('2026-10', ('M164', 'RAPID', '10.10', '1', ''), ('M164', 'Spreadsheet', '-4', '2', ''), ('M205', 'RAPID', '7', '3', ''))
        with closing(e.db(self.home)) as c:
            self.assertEqual(of_feed.movements(c), {('M164', '2026-10'): Decimal('6.10'), ('M205', '2026-10'): Decimal('7.00')})
            self.assertEqual((of_feed.movement(c, 'M300', '2026-10'), of_feed.movement(c, 'M164', '2026-11')), (Decimal(0), None))


class Credit(App):
    """A credit subnominal of nominal 17029: OF has all of it."""
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M900', last='2026-08')
        self.op('side-save', sub='M900', to='credit', debit='M164', reason='x')

    def test_receivables_and_spreadsheet_only_need_of(self):
        self.table('OF', '2026-09', [self.of('Receivables', '-300', sub='M900', inv='7001', seq='ARSEQ', doc='1'), self.of('Receivables', '-45.50', sub='M900', inv='395099/26-27', seq='RAPXYZ', doc='2'),
                                    self.of('Spreadsheet', '20', sub='M900', doc='3'), self.of('RAPID', '5', sub='M900', feeder='0101012627', doc=''), self.of('RAPID', '9', feeder='0101022627')])
        r = self.op('generate', subs='M900', periods='2026-09', side='credit')
        self.assertEqual((r['summary'][0][2], r['summary'][0][5], r['summary'][0][8]), ('TIED TO OF (draft)', '-320.50', 0), r['issues'])
        self.assertEqual(sorted((x[3], x[6], x[5], x[11]) for x in r['detail']), [('OF posting', '', '0101012627', '5.00'), ('Receivables', '395099/26-27', '2', '-45.50'), ('Receivables', '7001', '1', '-300.00'),
                                                                                ('Spreadsheet', '', '3', '20.00')])
        self.assertEqual(self.op('generate', subs='M164', periods='2026-09', side='debit')['summary'][0][2], 'BLOCKED')  # the debit side needs SLP
        self.op('balance-save', items=json.dumps([dict(sub='M900', period='2026-09', aed='-320.50')]), side='credit')
        self.op('pool-release', run=r['run'], sub='M900', period='2026-09', confirmed='yes', side='credit')
        self.assertEqual(self.sql("SELECT state,count(*) FROM item WHERE sub='M900' GROUP BY state ORDER BY state"), [('open', 2), ('pending', 2)])


if __name__ == '__main__':
    unittest.main()
