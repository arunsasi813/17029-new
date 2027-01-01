"""Features switched off for everyone, a group or a person; staff, groups and the record of their changes."""
import json
import re
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import desktop
import features as f
import lookup
import report_builder as rb
import workspace as w
from testkit import MONTH, App, put_lines
import datastore
import emd
import engine as e
import related
import ticket360

OWNER, REVIEWER, OPERATOR, VIEWER = 'corp\\owner', 'corp\\reviewer', 'corp\\operator', 'corp\\viewer'


class Catalogue(unittest.TestCase):
    def test_every_operation_is_placed_once(self):
        known = w.READ | w.ADMIN | w.WRITE
        self.assertEqual(known - f.OPS.keys() - f.ALWAYS, set(), 'operations no feature names')
        self.assertEqual((f.OPS.keys() | f.ALWAYS) - known - {'settings-status'}, set(), 'operations that do not exist')
        self.assertEqual(f.OPS.keys() & f.ALWAYS, set())

    def test_parts_exist_and_every_part_does_something(self):
        q = {'for': 'all'} | dict(role='LG', basis='original', kind='inter', files='1', archives='1', years='all', view='summary', items=json.dumps([dict(role='EMD'), dict(role='SLP')]),
                 definition=json.dumps(dict(table='all_items', model='offset', relationship='offset_reissue')))
        used = {'home.figures', *f.SECTIONS.values(), *f.PLACES.values(), *(x for v in f.TABLES.values() for x in v), *(x for v in f.PAGES.values() for x in v.split('|')), *filter(None, f.NEEDS.values())}
        self.assertLessEqual(used, f.NAMES.keys())
        for op in f.OPS:
            for ask in ({}, q, dict(q, kind='conjunction', basis='conjunction', role='Any'), dict(q, kind='template'), dict(q, kind='report', view='')):
                wishes = {x for wish in f.wanted(op, ask) for x in wish.split('|')}
                self.assertLessEqual(wishes, f.NAMES.keys(), op)
                used |= wishes
        for role in f.ROLES:
            for op in f.OPS:
                if op.startswith(('register-', 'files-')):
                    used |= {x for wish in f.wanted(op, dict(role=role)) for x in wish.split('|')}
        self.assertEqual(f.NAMES.keys() - used, set(), 'parts that switch nothing')
        self.assertEqual({x for x in f.wanted('files-load', q)}, {'lg.load'})
        self.assertEqual(f.wanted('files-load', dict(q, role='Any')), ['emd.load', 'inputs.load'])
        self.assertEqual(f.wanted('lookup-export', q), ['lookup.run', 'pool.view', 'offsets.view', 'lookup.export', 'files.save'])
        self.assertEqual(f.wanted('custom-run', q), ['reports.custom', 'offsets.view', 'reissue.view'])

    def test_every_screen_and_table_is_placed(self):
        page = Path(f.__file__).with_name('index.html').read_text(encoding='utf-8')
        screens = set(re.findall(r'<section class="page" id="page-([a-z0-9-]+)"', page))
        self.assertEqual(screens - f.PAGES.keys(), {'home', 'year', 'jobs', 'settings', 'guide', 'staff', 'features', 'archive', 'limits', 'maintenance'})
        self.assertLessEqual(f.PAGES.keys(), screens)
        self.assertEqual(lookup.SOURCES.keys() | rb.MODELS.keys(), f.TABLES.keys())

    def test_levels(self):
        self.assertEqual({k: f.level_of(k) for k in ('lg.view', 'lg.load', 'pool.split', 'reco.approve', 'pool.next', 'generate.release', 'entries.generate')},
                         {'lg.view': ('read', True), 'lg.load': ('upload', False), 'pool.split': ('write', True), 'reco.approve': ('write', True), 'pool.next': ('write', True), 'generate.release': ('release', True), 'entries.generate': ('write', True)})

    def test_everyone_comes_before_the_person_and_the_person_before_the_group(self):
        rules = {('group', 'clerks', 'pool.split'): False, ('group', 'clerks', 'pool.next'): False, ('person', 'a', 'pool.next'): True, ('person', 'a', 'pool.gap'): False,
                 ('everyone', '', 'reco.conjunction'): False, ('person', 'a', 'reco.conjunction'): True, ('group', 'clerks', 'entries.view'): False, ('person', 'a', 'entries.generate'): True}
        entries = {k: 'group' for k in f.NAMES if f.NEEDS[k] == 'entries.view'} | {'entries.view': 'group', 'entries.allocate': 'group'}  # what is on that screen goes with it
        self.assertEqual(f.switched_off(rules, 'Clerks', 'A'), {'pool.split': 'group', 'pool.splits': 'group', 'pool.gap': 'person', 'pool.post': 'person', 'reco.conjunction': 'everyone', 'reco.orders': 'given', **entries})
        self.assertEqual(f.switched_off(rules, 'Clerks', 'b'), {'pool.split': 'group', 'pool.splits': 'group', 'pool.next': 'group', 'pool.auto': 'group', 'reco.conjunction': 'everyone', 'reco.orders': 'given', **entries})
        self.assertEqual(f.switched_off(rules, 'Others'), {'reco.conjunction': 'everyone', 'reco.orders': 'given'})
        # What is given: to administrators from the start, to others by everyone, their group or their own tick; one's own tick goes before.
        has = lambda admin=False, **given: 'reco.orders' not in f.switched_off({(k, '' if k == 'everyone' else 'x', 'reco.orders'): v for k, v in given.items()}, 'X', 'x', admin)
        self.assertEqual([has(), has(True), has(everyone=True), has(group=True), has(person=True), has(group=True, person=False), has(True, person=False)], [False, True, True, True, True, False, False])
        self.assertEqual(f.pages_off(f.switched_off(rules, 'Clerks', 'b')), ['pool-split', 'entries'])


class Access(App):
    def setUp(self):
        with patch('workspace.account', return_value=OWNER):
            super().setUp()
        self.owner = self.bridge
        w.save_group(self.home, OWNER, dict(name='Clerks', level='operator', subs='M164'))
        w.save_group(self.home, OWNER, dict(name='Reviewers', level='reviewer', upload='1', release='1'))
        self.op('settings-staff-add', text=f'{REVIEWER}, Rita Review, Reviewers\n{OPERATOR}\tOmar Operator\tClerks\n{VIEWER};;Viewers')
        self.people = {who: self.app(who) for who in (REVIEWER, OPERATOR, VIEWER)}

    def app(self, who):
        with patch('workspace.account', return_value=who):
            b = desktop.Bridge(self.home)
        self.addCleanup(b._close)
        return b

    def by(self, who):
        self.bridge = self.people.get(who, self.owner)
        return self

    def switch(self, scope, name='', **parts):
        return self.by(OWNER).op('feature-save', scope=scope, name=name, changes=json.dumps({k.replace('__', '.'): v for k, v in parts.items()}))

    def test_everything_is_allowed_at_the_start(self):
        for who in (OWNER, REVIEWER, OPERATOR, VIEWER):
            r = self.by(who).op('settings-status')
            self.assertEqual((r['off'], r['pages']), ({} if who == OWNER else {'reco.orders': 'given'}, []), who)
        r = self.by(OWNER).op('feature-list')
        self.assertEqual(r['rules'], dict(everyone={}, group={}, person={}))
        self.assertEqual([x['key'] for x in r['features']], [x[0] for x in f.FEATURES])

    def test_a_group_a_person_and_everyone(self):
        self.scope('M164')
        self.switch('group', 'clerks', entries__view=False, reco__conjunction=False)
        self.by(OPERATOR).refused('Entries: See the entries is switched off for the group Clerks', 'entry-list')
        self.refused('Entries: Preview and generate an entry is switched off for the group Clerks', 'entry-preview', sub='M164', remark='x')
        self.refused('Match conjunction tickets is switched off for the group', 'reco-generate', sub='M164', tolerance='0.01', mode='exchange', basis='conjunction')
        self.op('reco-generate', sub='M164', tolerance='0.01', mode='exchange')
        self.assertIn('entries', self.op('settings-status')['pages'])
        self.by(REVIEWER).op('entry-list')
        self.switch('person', OPERATOR, entries__view=True)  # granted to one person of the group
        self.by(OPERATOR).op('entry-list')
        self.refused('conjunction', 'reco-generate', sub='M164', tolerance='0.01', mode='exchange', basis='conjunction')
        self.switch('person', REVIEWER, entries__export=False)
        self.by(REVIEWER).refused('Save entries to Excel is switched off for your account', 'entry-list-export')
        self.switch('everyone', entries__view=False)  # now nobody, whatever a group or a person is allowed
        for who in (OWNER, REVIEWER, OPERATOR, VIEWER):
            self.by(who).refused('Entries: See the entries is switched off for everyone', 'entry-list')
        self.switch('everyone', entries__view=True)
        self.by(OPERATOR).op('entry-list')
        self.switch('person', OPERATOR, entries__view=None)  # as the group again
        self.by(OPERATOR).refused('switched off for the group', 'entry-list')

    def test_a_tick_gives_no_more_than_the_level(self):
        self.switch('person', VIEWER, reco__document=True, lg__load=True)
        self.by(VIEWER).refused('read-only', 'reco-generate', sub='M164')
        self.by(OPERATOR).refused('cannot upload', 'files-pick', role='LG')
        self.refused('requires a workspace administrator', 'feature-save', scope='everyone', changes='{"pool.view":true}')
        self.refused('requires a workspace administrator', 'feature-list')

    def test_registers_one_by_one(self):
        self.switch('group', 'Reviewers', lg__load=False, raf__view=False)
        self.by(REVIEWER).refused('LG Pool: Load files', 'files-pick', role='LG')
        self.picks([])
        self.assertIsNone(self.op('files-pick', role='EMD'))
        self.assertIsNone(self.op('files-pick', role='Any'))
        self.op('ref-search', role='LG')
        self.refused('RAF Pool: See and search the lines', 'ref-search', role='RAF')
        self.refused('RAF Pool: Export to Excel', 'register-export', role='RAF')
        self.refused('RAF Pool: Load files', 'files-load', role='Any', items=json.dumps([dict(id='a', role='EMD'), dict(id='b', role='RAF')]))
        self.refused('The list of files changed', 'files-load', role='Any', items=json.dumps([dict(id='a', role='EMD')]))  # allowed: only the pick is missing
        self.switch('group', 'Reviewers', **{k + '__load': False for k in set(f.ROLES.values())})
        self.by(REVIEWER).refused('Load files is switched off', 'files-pick', role='Any')

    def test_downloads_are_one_switch_for_every_screen(self):
        self.switch('everyone', files__save=False)
        for op, q in {'export-pool': {}, 'register-export': dict(role='LG'), 'entry-list-export': {}, '360-pdf': dict(doc='1'), 'report-export': dict(kind='report', view='summary'), 'notes-template': dict(sub='M164')}.items():
            self.by(OWNER).refused('Downloads: Save files is switched off for everyone', op, **q)
        self.op('pool-list')

    def test_file_dialogs_of_the_older_screens(self):
        self.switch('group', 'Reviewers', pool__bulk=False, inputs__load=False)
        self.by(REVIEWER).picks(Path('a.xlsx'))
        self.assertTrue(self.bridge.pick('Receivables breakup')['ok'])
        self.assertIn('Input files: Load files', self.bridge.pick('OF')['error'])
        self.switch('group', 'Reviewers', ar__breakup=False)
        self.by(REVIEWER)
        self.assertIn('Clear them with a breakup workbook', self.bridge.pick('Receivables breakup')['error'])

    def test_data_of_a_feature_is_left_out_elsewhere(self):
        self.scope('M164')
        self.item('1762858212345', '100.00')
        with closing(e.db(self.home)) as c, c:
            ticket360.schema(c); emd.schema(c); related.paid_schema(c)
            c.execute("INSERT INTO ref_upload(id,role,period,name,sha,actor,codes,accepted,duplicates,unlinked) VALUES(1,'LG',?,'lg.txt','x','a','[]',1,0,0)", (MONTH,))
        put_lines(self.home, 'ref_line', 1, [(1, '2858212345', '176', '1', '41008-135', 'AED', '5.00', '5.00', '', '', None, 1)])
        ask = lambda who, **q: self.by(who).op('360-search', doc='2858212345', **q)
        self.assertEqual({'open', 'lg'}, {s['key'] for s in ask(VIEWER)['sections']})
        self.switch('group', 'Viewers', lg__view=False, reports__summary=False, manual__impact=False)
        r = ask(VIEWER)
        self.assertEqual({'open'}, {s['key'] for s in r['sections']})
        self.assertIn('Not shown, because it is switched off for you: LG.', r['facts'])
        self.assertEqual({'open', 'lg'}, {s['key'] for s in ask(OWNER)['sections']})
        self.by(VIEWER)
        self.assertNotIn('LG Pool', str(self.op('360-search', doc='285821234*')))
        self.assertNotIn('lg', [t['key'] for t in self.op('lookup-catalog')['tables']])
        self.op('lookup-paste', text='Doc\n2858212345\n')
        rule = dict(columns=['ticket'], rules=[[dict(field='ticket', how='ticket', input='Doc')]])
        self.refused('LG Pool: See and search the lines', 'lookup-run', definition=json.dumps(dict(rule, table='lg')))
        self.assertEqual(self.op('report-summary')['summary'], [])
        self.assertTrue(self.op('report-summary')['ageing'])
        self.refused('Reconciliation summary', 'report-export', kind='report', view='summary')
        o = self.op('overview')
        self.assertEqual((o['waiting'], o['open'], 'LG' in o['registers'], 'RAF' in o['registers']), (None, 1, False, True))
        self.switch('group', 'Viewers', pool__view=False)
        r = ask(VIEWER)
        self.assertEqual((r['sections'], r['facts'][0]), ([], 'Nothing in the Offset Pool.'))
        self.assertNotIn('exception', self.op('custom-catalog')['models'])
        self.refused('Exception Pool: See the open lines', 'custom-run', definition=json.dumps(dict(model='exception', rows=['sub'], values=[], filters=[])))
        self.refused('Exception Pool: See the open lines', 'custom-run', definition=json.dumps(dict(model='all_items', rows=['sub'], values=[], filters=[])))
        self.switch('group', 'Viewers', home__figures=False)
        self.assertEqual(self.by(VIEWER).op('overview'), dict(hidden=True))

    def test_only_listed_changes_are_saved(self):
        self.by(OWNER).refused('Choose listed features', 'feature-save', scope='everyone', changes='{"pool.nothing":false}')
        self.refused('Choose listed features', 'feature-save', scope='somebody', changes='{"pool.view":false}')
        self.refused('Choose listed features', 'feature-save', scope='everyone', changes='{}')
        self.refused('Choose an existing group', 'feature-save', scope='group', name='Nobody', changes='{"pool.view":false}')
        self.refused('Choose a person in the list', 'feature-save', scope='person', name='corp\\nobody', changes='{"pool.view":false}')
        self.refused('Only a person', 'feature-save', scope='group', name='Clerks', changes='{"pool.view":null}')
        self.assertEqual(self.switch('group', 'Clerks', pool__view=True)['changed'], 0)
        self.assertEqual(self.switch('group', 'Clerks', pool__view=False)['changed'], 1)
        self.assertEqual(self.switch('group', 'Clerks', pool__view=False)['changed'], 0)
        self.assertEqual(self.op('feature-list')['rules']['group'], {'Clerks': {'pool.view': False}})

    def test_staff(self):
        r = self.by(OWNER).op('settings-users')
        self.assertEqual([(g['name'], g['members']) for g in r['groups']], [('Administrators', 1), ('Clerks', 1), ('Reviewers', 1), ('Viewers', 1)])
        self.assertEqual([(u['account'], u['name'], u['level']) for u in r['users']], [(OPERATOR, 'Omar Operator', 'operator'), (OWNER, '', 'admin'), (REVIEWER, 'Rita Review', 'reviewer'), (VIEWER, '', 'viewer')])
        self.switch('group', 'Clerks', pool__split=False)
        self.op('settings-group-save', was='Clerks', name='Night shift', level='operator', subs='M164,M692', release='1')
        self.by(OPERATOR).refused('switched off for the group Night shift', 'split-list')  # its people and features went with the name
        self.assertEqual(self.op('settings-status')['subs'], 'M164,M692')
        self.by(OWNER).op('settings-group-save', was='Night shift', name='NIGHT SHIFT', level='operator', subs='M164')
        self.assertEqual([g['name'] for g in self.op('settings-users')['groups']], ['Administrators', 'NIGHT SHIFT', 'Reviewers', 'Viewers'])
        self.refused('There is a group Viewers already', 'settings-group-save', was='NIGHT SHIFT', name='Viewers', level='viewer')
        self.refused('still has 1 person', 'settings-group-remove', name='Night shift')
        self.op('settings-user-save', account=OPERATOR, group_name='Reviewers', enabled='1', name='Omar Said')
        self.op('settings-group-remove', name='Night shift')
        self.assertEqual(self.op('feature-list')['rules']['group'], {})
        self.switch('person', OPERATOR, pool__split=False)
        self.assertIn('Omar Said', self.op('settings-user-remove', account=OPERATOR))
        self.assertEqual(self.op('feature-list')['rules']['person'], {})
        self.by(OPERATOR).refused('not enabled', 'pool-list')
        self.by(OWNER).refused('Keep at least one enabled administrator', 'settings-user-remove', account=OWNER)
        self.refused('Keep at least one enabled administrator', 'settings-group-save', was='Administrators', name='Boss', level='viewer')
        self.op('settings-group-save', was='Administrators', name='Boss', level='admin')
        self.assertEqual(self.op('settings-status')['group'], 'Boss')

    def test_a_list_of_people_is_saved_whole_or_not_at_all(self):
        self.by(OWNER).refused(r'Nothing was saved\. Line 2: there is no group Clerk\. Line 3: .*listed twice', 'settings-staff-add', text='corp\\a,Anna Able,Clerks\ncorp\\b,Ben Baker,Clerk\ncorp\\a,Anna Able,Clerks')
        self.assertEqual(len(self.op('settings-users')['users']), 4)
        self.assertEqual(self.op('settings-staff-add', text='Account\tName\ncorp\\a\tAnna Able\n\ncorp\\viewer\t', group_name='Clerks'), dict(added=1, changed=1))
        self.assertEqual([(u['account'], u['name'], u['group_name']) for u in self.op('settings-users')['users'] if u['account'] in ('corp\\a', VIEWER)], [('corp\\a', 'Anna Able', 'Clerks'), (VIEWER, '', 'Clerks')])
        self.refused('Enter a line for each person', 'settings-staff-add', text='\n , \n')
        self.refused('own administrator access|at least one', 'settings-staff-add', text=OWNER + ',,Viewers')

    def test_the_record_reads_as_words(self):
        self.switch('group', 'Clerks', entries__view=False, pool__split=False)
        self.switch('person', OPERATOR, pool__split=True)
        self.switch('person', OPERATOR, pool__split=None)
        self.op('settings-group-save', was='Clerks', name='Clerks', level='operator', subs='M692', release='1')
        self.op('settings-user-save', account=VIEWER, group_name='Viewers', enabled='0')
        self.op('settings-user-remove', account=VIEWER)
        r = self.op('settings-history')
        self.assertEqual(r['headers'], w.HISTORY)
        self.assertEqual([x[2:] for x in r['rows'][:6]], [
            ['Person removed', VIEWER, 'Removed'],
            ['Person saved', VIEWER, 'Enabled: yes to no'],
            ['Group saved', 'Group Clerks', 'Subnominals: M164 to M692; Monthly release: no to yes'],
            ['Features changed', 'Omar Operator (operator)', 'As the group: Exception Pool: Split a line, or undo a split'],
            ['Features changed', 'Omar Operator (operator)', 'Allowed: Exception Pool: Split a line, or undo a split'],
            ['Features changed', 'Group Clerks', 'Switched off: Entries: See the entries; Exception Pool: Split a line, or undo a split']])
        self.by(REVIEWER).refused('requires a workspace administrator', 'settings-history')

    def test_data_of_an_earlier_version(self):
        with closing(datastore.connect(self.home, 'access')) as c:
            c.execute('DROP TABLE access_feature')
        self.assertEqual(w.permissions(self.home, OPERATOR)['off'], {'reco.orders': 'given'})  # before this version prepared it
        self.app(OWNER)
        self.assertEqual(self.switch('group', 'Clerks', pool__view=False)['changed'], 1)


if __name__ == '__main__':
    unittest.main()
