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

    def test_the_id_is_in_every_description(self):
        ident = self.entry()
        rows = entries.detail(self.home, dict(id=ident, view='rows'))['rows']
        self.assertTrue(rows and all(ident in r[-1] for r in rows), rows)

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
