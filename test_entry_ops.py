"""Accounts, lists and entries through the app: what the screens call, with permissions and locks."""
import json
import unittest
from contextlib import closing

from openpyxl import load_workbook

import coord
import workspace
from testkit import App

READY = 'Reviewed entry to be generated'


class Screens(App):
    def setUp(self):
        super().setUp()
        self.scope('M692', 'M164')
        self.a, self.b = self.item('2858212345', '110', 'M692'), self.item('2858212346', '-40', 'M692')

    def level(self, level, subs='*'):
        with closing(workspace.connect(self.home, workspace.account())) as c, c:
            c.execute('UPDATE access_group SET level=?,subs=? WHERE name=(SELECT group_name FROM access_user WHERE account=?)', (level, subs, workspace.account()))

    def test_from_the_downloaded_list_to_the_entry_file(self):
        for key, name, nominal in (('RAF', 'RAF', '21150'), ('LG', 'LG', '21160'), ('EXCHANGE', 'Exchange', '59000')):
            self.op('account-save', key=key, name=name, nominal=nominal, sub='Z<CUR>' if key == 'EXCHANGE' else '', single=int(key == 'EXCHANGE'), text='<ENTRY> <DOC>')
        self.op('remark-add', texts=json.dumps(['Pending with bank'])); self.op('sub-add', text='M200 Cargo')
        x = self.op('accounts-lists')
        self.assertEqual(([a['name'] for a in x['accounts']], x['subs'][-1]), (['RAF', 'LG', 'Revenue', 'Exchange', 'Other subnominal'], ['M692', '', True]))
        path = self.home / 'filled.xlsx'; self.picks(path)
        self.assertEqual(self.op('tag-template', sub='M692', chosen='["RAF","LG"]')['lines'], 2)
        wb = load_workbook(path); ws = wb['Exceptions']; head = {c.value: c.column for c in ws[1]}
        ws.cell(2, head['RAF'], 30); ws.cell(2, head['LG'], 70); ws.cell(3, head['Entry'], 'Exchange'); wb.save(path)
        self.refused('Choose the filled Excel list', 'tag-check')
        self.assertEqual(self.op('tag-file')['rows'], 2)
        seen = self.op('tag-check'); self.assertEqual((seen['lines'], seen['rest'], seen['name']), (2, [1, '10.00'], 'filled.xlsx'))
        self.refused('Check the list first', 'tag-apply', proof='x')
        self.assertEqual(self.op('tag-apply', proof=seen['proof'])['parts'], 3)
        self.assertEqual([r[1:4] for r in self.op('tag-summary', sub='M692')['rows']], [['(Blank)', '', 1], [READY, 'RAF', 1], [READY, 'LG', 1], [READY, 'Exchange', 1]])
        rows = self.op('pool-list', sub='M692', account='ANY'); self.assertEqual((rows['total'], rows['tags'][0]), (3, ['Exchange', '', '']) if isinstance(rows['tags'][0], list) else (3, ('Exchange', '', '')))
        seen = self.op('entry-preview', sub='M692', comment='Reviewed in <month>'); self.assertEqual((seen['docs'], seen['debit']), (2, '140.00'))
        done = self.op('entry-generate', sub='M692', comment='Reviewed in <month>', proof=seen['proof'])
        self.picks(self.home / 'entry'); self.assertEqual(self.op('entry-export', id=done['id']), 'entry.xlsx')
        self.assertEqual(self.op('entry-todo')['reference'], [done['id']])
        self.op('entry-ref', id=done['id'], ref='551')
        self.assertEqual(self.op('entry-list')['rows'][0][8:], ['551', 'Waiting for Oct 2026'])
        self.assertEqual(self.op('entry-list-export', sub='M692'), dict(name='entry.xlsx', entries=1))
        wb = load_workbook(self.home / 'entry.xlsx'); row = dict(zip(*[[c.value for c in r] for r in wb['Entries'].iter_rows(max_row=2)]))
        self.assertEqual([row[k] for k in ('Entry', 'OF reference', 'State', 'Debit AED', 'Open lines', 'Open AED', 'Comment on the lines')], [done['id'], 551, 'Waiting for Oct 2026', 140, 3, 60, 'Reviewed in Oct 2026'])
        # Its first two columns, copied with their heading, enter the references; an entry without a number stays as it was.
        said = self.op('entry-ref', ref=f'Entry\tOF reference\n{done["id"]}\t552\nE000077\t\n'); self.assertEqual((said['saved'], said['left']), (1, 1))
        self.op('entry-ref', id=done['id'], ref='551')
        self.assertEqual([self.op('pool-list', sub='M692', account=x)['total'] for x in (done['id'], 'E000099', 'ENTRY')], [3, 0, 3])
        self.refused('No posting of OF 551', 'entry-clear', id=done['id'])
        self.assertEqual(self.op('entry-cancel', id=done['id'], reason='Wrong accounts')['lines'], 3)

    def test_pasted_and_given_on_the_screen(self):
        self.refused('together with their headings', 'tag-paste', text='2858212345\tRAF')
        self.assertEqual(self.op('tag-paste', text='Document\tEntry\n2858212345\tRAF')['rows'], 1)
        self.op('tag-apply', proof=self.op('tag-check')['proof'])
        self.assertEqual(self.op('tag-read', uid=self.a)['given']['name'], 'RAF')
        self.assertEqual(self.op('tag-give', uids=f'{self.a},{self.b}', account='LG')['whole'], 2)
        given = dict(sub='M692', account='LG'); self.assertEqual(self.op('tag-count', **given)['lines'], 2)
        self.assertEqual(self.op('tag-give', filter=json.dumps(given), expect='2', account='EXCHANGE')['whole'], 2)
        self.assertEqual(self.op('tag-give', uids=self.b, amounts=json.dumps([dict(account='RAF', aed='-10')]))['rest'], 1)

    def test_accounts_and_entries_in_lookups_reports_and_the_overview(self):
        self.op('account-save', key='RAF', nominal='21150', single='0', active='1')
        self.op('tag-give', uids=self.a, amounts=json.dumps([dict(account='RAF', aed='60'), dict(account='TRANSFER', to='M164', aed='50')]))
        done = self.op('entry-generate', sub='M692', proof=self.op('entry-preview', sub='M692')['proof']); self.op('entry-ref', id=done['id'], ref='551')
        given = dict(values=[dict(field='aed', op='sum')], filters=[dict(field='entry', op='equals', value=done['id'])])
        self.assertEqual(self.op('custom-run', definition=json.dumps(dict(given, model='exception', rows=['account', 'entry_ref'])))['rows'], [['Other subnominal M164', '551', '50.00'], ['RAF', '551', '60.00']])
        self.assertEqual(self.op('custom-run', definition=json.dumps(dict(given, model='transfers', rows=['from_sub', 'to_sub'])))['rows'], [['M692', 'M164', '50.00']])
        self.op('lookup-paste', text='Ticket\n2858212345\n', named='1')
        r = self.op('lookup-run', definition=json.dumps(dict(table='exception', rules=[[dict(field='doc', how='ticket', input='Ticket')]], columns=['account', 'entry', 'entry_ref'], every=True)))
        self.assertIn(['RAF', done['id'], '551'], [x[-3:] for x in r['rows']])
        self.save("UPDATE scope SET balance='71' WHERE sub='M692'")
        r = self.op('overview'); self.assertEqual((r['todo']['waiting'], r['todo']['allocate'], r['todo']['allocation'], r['todo']['gaps']), ([done['id']], 0, True, [['M692', '1.00']]))
        self.op('manual-tolerance-save', maximum='10', reason='Test'); self.assertEqual(self.op('manual-preview', sub='M692', ids=f'{self.b},{self.sql("SELECT line_uid FROM item WHERE aed=?", "50.00")[0][0]}', tolerance='10')['entries'], [done['id']])
        self.level('operator', 'M200'); self.assertEqual(self.op('overview')['todo'], dict(reference=[], found=[], differs=[], late=[], waiting=[], tags=[], new=0, new_rows=[], ready=[], gaps=[], allocate=0, allocate_some=[], arrived=0, allocation=True, limits=dict(decide=[], approved=[], refused=[])))

    def test_who_may_do_what(self):
        self.op('account-save', key='RAF', nominal='21150', single='0', active='1')
        self.op('sub-add', text='M200 Cargo'); self.op('tag-give', uids=self.b, amounts=json.dumps([dict(account='TRANSFER', to='M200', aed='-5')]))
        ident = self.op('entry-generate', sub='M692', proof=self.op('entry-preview', sub='M692')['proof'])['id']; self.save("UPDATE scope SET balance='71' WHERE sub='M692'")
        self.level('operator', 'M164')
        # What others do can be read, as in the pool; the lists of an operator hold what is assigned to them.
        self.assertEqual(self.op('entry-detail', id=ident, view='track', page='0', size='25')['id'], ident)
        self.assertEqual(self.op('gap-read', sub='M692')['sub'], 'M692')
        self.assertEqual((self.op('entry-list')['total'], self.op('entry-incoming', show='all')['total'], self.op('gap-list')['rows']), (0, 0, []))
        for op, q in (('entry-ref', dict(id=ident, ref='551')), ('entry-cancel', dict(id=ident, reason='Test')), ('gap-post', dict(sub='M692', kinds='unexplained', reason='Test')), ('entry-seen', dict(id=ident, sub='M200'))):
            self.refused('assigned|assignments', op, **q)
        self.refused('requires a workspace administrator', 'account-save', key='RAF', name='RAF')
        self.refused('requires a workspace administrator', 'remark-add', texts='["x"]')
        self.refused('outside your assigned', 'tag-give', uids=self.a, account='RAF')
        self.refused('assigned to your user group', 'tag-template')
        self.refused('assigned to your user group', 'entry-generate', sub='M692', proof='x')
        self.op('tag-paste', text='Document\tEntry\n2858212345\tRAF'); self.assertEqual(self.op('tag-check')['not_used'][0][-1], 'Outside your subnominals')
        self.assertEqual(self.op('accounts-read')['accounts'][0]['name'], '17029')
        self.level('viewer', '')  # as Settings saves a group of viewers
        for op in ('tag-give', 'tag-file', 'entry-generate', 'entry-ref', 'entry-cancel', 'entry-seen'):
            self.refused('read-only', op, sub='M692')
        self.assertEqual((self.op('entry-list')['total'], self.op('entry-incoming', show='all')['total'], len(self.op('gap-list')['rows'])), (1, 1, 1))
        self.assertEqual((self.op('entry-todo')['reference'], self.op('entry-todo')['new']), ([], 0))  # nothing for a viewer to do

    def test_a_subnominal_somebody_else_works_on_is_left_alone(self):
        other = coord.Coordinator(self.home / 'coord', r'CORP\other'); self.addCleanup(other.stop)
        other.acquire(['sub-M692'], 'Manual reconciliation')
        for op, q in (('tag-give', dict(uids=self.a, account='RAF')), ('entry-generate', dict(sub='M692', proof='x'))):
            self.refused('other', op, **q)
        other.finish(['sub-M692'], False)
        self.op('tag-give', uids=self.a, account='RAF')


if __name__ == '__main__':
    unittest.main()
