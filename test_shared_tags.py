"""Tags a subnominal shares about a document with the others that have it open."""
import json

from openpyxl import load_workbook

import shared_tags
from testkit import App


class Tags(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692', 'M205')
        self.a = self.item('2858000001', '10.00'); self.b = self.item('1762858000001', '-10.00', 'M692'); self.c = self.item('2858000002', '20.00'); self.d = self.item('2858000003', '30.00')
        self.item('2858000003', '3.00', 'M205'); self.item('2858000003', '4.00', 'M692')

    def shared(self, sub):
        return self.op('pool-list', pending='0', sub=sub, page=0, size=25).get('shared')

    def give(self, **q):
        r = self.op('share-look', **q)
        return r, self.op('share-save', **q, proof=r['proof'])

    def test_the_others_see_it_beside_the_document(self):
        self.assertIsNone(self.shared('M692'))
        self.save("UPDATE item SET remarks='Entry generated, waiting for OF' WHERE line_uid=?", self.a)
        q = dict(uids=','.join((self.a, self.c, self.d)), what='remark'); r, done = self.give(**q)
        self.assertEqual((r['documents'], sorted(map(tuple, r['left'])), r['subs'], r['rows']), (1, [('no final remark to share', 1), ('not open in another subnominal', 1)], ['M692'], [['2858000001', 'M164', 'Entry generated, waiting for OF', 'M692 -10.00']]))
        self.assertEqual((self.shared('M692'), self.shared('M164')), (['M164: Entry generated, waiting for OF', ''], None))
        r, done = self.give(uids=self.d, what='text', text='  Entry   taken '); self.assertEqual((done['new'], done['subs']), (1, ['M205', 'M692']))
        self.assertEqual(self.shared('M205'), ['M164: Entry taken'])
        r = self.op('share-look', uids=self.d, what='text', text='Entry taken'); self.assertEqual(r['same'], 1)
        self.op('share-save', uids=self.d, what='text', text='Entry taken', proof=r['proof']); self.assertEqual(self.sql('SELECT count(*) FROM shared_tag'), [(2,)])
        dest = self.home / 'p.xlsx'; self.picks(dest); self.op('export-pool', sub='M692'); w = load_workbook(dest); rows = list(w['Exception Pool'].values)[1:]; w.close()
        at = rows[0].index(shared_tags.NAME); self.assertEqual([x[at] for x in rows[1:]], ['M164: Entry generated, waiting for OF', 'M164: Entry taken'])
        self.assertEqual([x[-1] for x in self.op('manual-search', sub='M692', shared='taken')['rows']], ['M164: Entry taken'])

    def test_account_filter_and_both_sides_sharing(self):
        self.save("INSERT INTO item_account(line_uid,account,entry,actor) VALUES(?,'RAF','E4K7P','x')", self.d)
        r, _ = self.give(filter=json.dumps(dict(sub='M164')), what='account'); self.assertEqual((r['documents'], r['rows'][0][2]), (1, 'RAF, entry E4K7P'))
        self.give(filter=json.dumps(dict(sub='M692', doc='2858000003')), what='text', text='Do not clear')
        self.assertEqual((self.shared('M205'), self.shared('M164')[-1]), (['M164: RAF, entry E4K7P; M692: Do not clear'], 'M692: Do not clear'))
        self.refused('one subnominal', 'share-look', filter=json.dumps({}), what='remark')
        self.refused('1 to 300', 'share-look', uids=self.a, what='text', text=''); self.refused('changed after the check', 'share-save', uids=self.a, what='text', text='x', proof='1')

    def test_news_seen_and_taken_back(self):
        self.give(uids=f'{self.a},{self.d}', what='text', text='Entry taken')
        r = self.op('share-list', way='in', page=0, size=25); self.assertEqual((r['new'], [(x[0], x[1], x[3], x[5]) for x in r['rows']]), (3, [('2858000003', 'M164', 'M205', '3.00'), ('2858000003', 'M164', 'M692', '4.00'), ('2858000001', 'M164', 'M692', '-10.00')]))
        self.assertEqual(self.op('overview')['todo']['tags'], [['M692', 2, 'M164'], ['M205', 1, 'M164']])
        self.op('share-seen', sub='M692'); self.assertEqual(self.op('entry-todo')['tags'], [['M205', 1, 'M164']])
        self.op('share-seen'); r = self.op('share-list', way='in', new='1', page=0, size=25); self.assertEqual((r['new'], r['total']), (0, 0))
        self.give(uids=self.a, what='text', text='Another'); self.assertEqual(self.op('entry-todo')['tags'], [['M692', 1, 'M164']])
        r = self.op('share-list', way='out', page=0, size=25); self.assertEqual([x[:4] for x in r['rows']], [['2858000001', 'M164', 'Another', 'M692'], ['2858000003', 'M164', 'Entry taken', 'M205, M692']])
        self.assertEqual(self.op('share-back', rows=json.dumps([['M164', '2858000001']]))['removed'], 1); self.assertEqual(self.shared('M692'), ['', 'M164: Entry taken'])

    def test_switched_off_and_on_again(self):
        self.give(uids=self.a, what='text', text='Entry taken'); self.op('switch-save', name='shared-tags', active='0')
        self.assertIsNone(self.shared('M692')); self.assertEqual((self.op('share-list', way='in')['on'], self.op('entry-todo')['tags']), (False, [])); self.refused('switched off', 'share-look', uids=self.a, what='text', text='x')
        self.assertEqual(self.op('manual-search', sub='M692', shared='taken')['rows'], [])
        self.op('switch-save', name='shared-tags', active='1'); self.assertEqual(self.shared('M692')[0], 'M164: Entry taken')

    def test_an_entry_tells_it_and_takes_it_back_when_it_is_cancelled(self):
        import accounts
        accounts.save_account(self.home, dict(key='RAF', nominal='16064', sub='Z', name='RAF'), 'boss')
        self.op('tag-give', uids=f'{self.a},{self.c}', account='RAF')
        q = dict(sub='M164', remark='Reviewed entry to be generated', share='1'); x = self.op('entry-preview', **q); d = self.op('entry-generate', **q, proof=x['proof'])
        self.assertEqual((d['told'], self.shared('M692')[0]), (1, f'M164: Entry {d["id"]} taken (for information)'))
        self.op('entry-cancel', id=d['id'], reason='Wrong'); self.assertIsNone(self.shared('M692'))

    def entry(self, **more):
        """An entry of M164: document …1 to another nominal, document …3 to M205. M692 has both open, M205 only …3. Returns its ID and how many were told."""
        import accounts
        accounts.save_account(self.home, dict(key='RAF', nominal='16064', sub='Z', name='RAF'), 'boss'); self.op('tag-give', uids=self.a, account='RAF'); self.op('tag-give', uids=self.d, account='TRANSFER', to='M205')
        q = dict(sub='M164', remark='Reviewed entry to be generated', **more); d = self.op('entry-generate', **q, proof=self.op('entry-preview', **q)['proof']); return d['id'], d['told']

    def test_an_entry_speaks_only_to_the_subnominals_chosen_in_it(self):
        self.item('2858000001', '7.00', 'M205'); ident, told = self.entry(); self.assertEqual(told, 0); self.assertEqual((self.shared('M692'), self.shared('M205'), self.op('entry-todo')['tags']), (None, None, []))
        self.assertEqual([r[:4] for r in self.op('entry-allocations', show='all')['rows']], [[ident, 'M164', 'M205', '2858000003']])  # M205 has …1 open as well, but only …3 is brought to it
        r = self.op('pool-list', pending='0', sub='M205', page=0, size=25); self.assertEqual([(x[4], t[2]) for x, t in zip(r['rows'], r['tags'])], [('2858000003', f'From M164 {ident}: 30.00'), ('2858000001', '')])

    def test_tags_of_an_earlier_version_are_for_those_the_entry_goes_to(self):
        ident, _ = self.entry()
        for doc in ('2858000001', '2858000003'): self.save("INSERT INTO shared_tag(sub,doc,tag,entry,actor) VALUES('M164',?,?,?,'x')", doc, f'Entry {ident} taken', ident)
        self.assertEqual((self.shared('M692'), self.shared('M205')), (None, [f'M164: Entry {ident} taken'])); self.assertEqual(self.op('entry-todo')['tags'], [['M205', 1, 'M164']])
        self.assertEqual([(x[0], x[3]) for x in self.op('share-list', way='in', page=0, size=25)['rows']], [('2858000003', 'M205')]); self.assertEqual([(x[0], x[3]) for x in self.op('share-list', way='out', page=0, size=25)['rows']], [('2858000003', 'M205'), ('2858000001', 'Nobody sees it')])
        dest = self.home / 'p.xlsx'; self.picks(dest); self.op('export-pool'); w = load_workbook(dest); rows = list(w['Exception Pool'].values)[1:]; w.close(); at, sub = rows[0].index(shared_tags.NAME), rows[0].index('Subnominal'); self.assertEqual([x[sub] for x in rows[1:] if x[at]], ['M205'])

    def test_the_others_are_told_for_information_when_it_is_ticked(self):
        ident, told = self.entry(share='1'); said = f'M164: Entry {ident} taken (for information)'; self.assertEqual((told, self.shared('M692'), self.shared('M205')), (2, [said, said], None))  # M205 has it under Allocation
        self.assertEqual(self.op('entry-todo')['tags'], [['M692', 2, 'M164']]); self.op('entry-cancel', id=ident, reason='Wrong'); self.assertEqual((self.shared('M692'), self.op('entry-todo')['tags']), (None, []))

    def test_a_person_with_one_subnominal(self):
        with self.assertRaisesRegex(ValueError, 'outside'):
            shared_tags.look(self.home, dict(uids=[self.b], what='text', text='x'), {'M164'})
        with self.assertRaisesRegex(ValueError, 'outside'):
            shared_tags.take_back(self.home, [('M692', '2858000001')], 'x', {'M164'})
        self.give(uids=self.b, what='text', text='Mine'); r = shared_tags.listing(self.home, dict(way='in'), {'M164'}); self.assertEqual([(x[1], x[3]) for x in r['rows']], [('M692', 'M164')])
        self.assertEqual((shared_tags.news(self.home, {'M205'}), shared_tags.listing(self.home, dict(way='out'), {'M205'})['total']), ([], 0))


if __name__ == '__main__':
    import unittest
    unittest.main()
