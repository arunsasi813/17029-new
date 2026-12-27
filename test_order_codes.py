"""Order codes: from the receivables file, given later, and kept with the line."""
import json
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import closed
import offsets
import order_codes
import pool
from testkit import App, MONTH

HEAD = ('Invoice/Credit Note', 'Billing Currency', 'Document Number', 'Billed Amount')


class Orders(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M900', last=MONTH)
        self.op('side-save', sub='M900', to='credit', debit='M164', reason='x')

    def pending(self, inv, aed, sub='M164'):
        return self.item('', aed, sub, 'pending', 'Receivables', inv=inv)

    def book(self, *rows, head=(*HEAD, 'Order code')):
        path = self.home / 'ar.xlsx'
        b = Workbook()
        for r in (head, *rows):
            b.active.append(r)
        b.save(path)
        self.picks(path)
        self.bridge._files['Receivables breakup'] = path
        return self.op('ar-clear')

    def codes(self):
        return dict(self.sql('SELECT i.doc,o.code FROM order_code o JOIN item i ON i.line_uid=o.line_uid ORDER BY i.doc'))

    def test_the_column_may_be_missing_and_come_later(self):
        self.pending('A1', '30'); self.pending('A2', '5', 'M900')
        rows = [('A1', 'AED', '2858000001', 10), ('A1', 'AED', '2858000002', 20), ('A2', 'AED', '2858000003', 5)]
        out = self.book(*rows, head=HEAD)
        self.assertEqual((out['split'], out['orders'], out['later'], self.codes()), (2, 0, 0, {}))
        out = self.book(*[(*r, c) for r, c in zip(rows, ('or-77', 88012345678, None))], head=(*HEAD, ' Order  No. '))
        self.assertEqual((out['split'], out['orders'], out['later'], self.codes()), (0, 0, 2, {'2858000001': 'OR-77', '2858000002': '88012345678'}))
        out = self.book(('A1', 'AED', '176-2858000001', 10, 'OR-78'), ('A2', 'AED', '2858000003', 5, 'CR 1'))
        self.assertEqual((out['later'], self.codes()), (2, {'2858000001': 'OR-78', '2858000002': '88012345678', '2858000003': 'CR 1'}))
        self.assertEqual(self.sql("SELECT json_extract(before_json,'$.order'),json_extract(after_json,'$.order') FROM annotation_audit"), [('OR-77', 'OR-78')])

    def test_with_the_breakup_and_for_an_invoice_that_waits_on(self):
        self.pending('A1', '30'); wait = self.pending('A3', '7')
        out = self.book(('A1', 'AED', '2858000001', 10, 'X1'), ('A1', 'AED', '2858000002', 20, ''), ('A3', 'AED', '2858000009', 6.5, 'X3'))
        self.assertEqual((out['split'], out['pending'], out['orders']), (1, 1, 2))
        self.assertEqual(self.sql('SELECT code FROM order_code ORDER BY code'), [('X1',), ('X3',)])
        r = self.op('ar-pending')
        self.assertEqual((r['uids'], r['orders']), ([wait], ['X3']))
        self.op('ar-split', uid=wait, parts=json.dumps([dict(doc='2858000011', aed='2', order='own'), dict(doc='2858000012', aed='4')]), reason='x')
        self.assertEqual({k: v for k, v in self.codes().items() if k > '2858000009'}, {'2858000011': 'OWN', '2858000012': 'X3'})
        self.assertEqual(self.op('ar-pending')['orders'], ['X3'])  # what is left of the invoice

    def test_two_columns_and_a_long_code(self):
        self.pending('A1', '30')
        path = self.home / 'ar.xlsx'
        for head, row, why in (((*HEAD, 'Order code'), ('A1', 'AED', '1', 30, 'x' * 61), 'Row 2: An order code has at most 60'), ((*HEAD, 'Order code', 'Order no'), ('A1', 'AED', '2858000001', 30, 'a', 'b'), '')):
            b = Workbook(); b.active.append(head); b.active.append(row); b.save(path)
            self.bridge._files['Receivables breakup'] = path
            self.refused(why, 'ar-clear') if why else self.assertEqual(self.op('ar-clear')['split'], 1)
        self.assertEqual(self.codes()['2858000001'], 'A')  # the first column counts, the other one is not read

    def test_lists_line_editor_search_and_undo(self):
        a, b = self.item('2858000021', '10'), self.item('2858000022', '20', 'M900')
        d = self.op('annotation-read', uid=a)
        self.assertEqual(d['order'], '')
        self.op('annotation-save', uid=a, version=d['annotation_version'], comment='', remarks='', notes='', order='ab 1')
        self.assertEqual(self.op('annotation-read', uid=a)['order'], 'AB 1')
        self.op('notes-paste', text=f'Line ID\tOrder code\tComment\n{a}\t\tseen\n{b}\tab 2\t')
        found = self.op('notes-check', columns=json.dumps(dict(uid=0, order=1, comment=2)))
        self.assertEqual((found['lines'], [x[7] for x in found['lines_shown']]), (2, ['Comment: seen', 'Order code: AB 2']))
        self.op('notes-apply', proof=found['proof'])
        self.assertEqual(self.codes(), {'2858000021': 'AB 1', '2858000022': 'AB 2'})
        page = lambda **q: [r[4] for r in self.op('pool-list', **q)['rows']]
        self.assertEqual((page(order='ab 2'), page(order='AB%'), page(order='zz')), (['2858000022'], ['2858000021', '2858000022'], []))
        self.assertEqual(self.op('pool-list')['orders'], ['AB 1', 'AB 2'])
        parts = self.op('line-split', uid=a, parts=json.dumps([dict(aed='4'), dict(aed='6', order='P2')]), reason='x')['parts']
        self.assertEqual(sorted(dict(self.sql('SELECT line_uid,code FROM order_code')).items()), sorted({a: 'AB 1', b: 'AB 2', parts[0]: 'AB 1', parts[1]: 'P2'}.items()))
        self.op('line-join', uid=parts[0], reason='x')
        self.assertEqual(dict(self.sql('SELECT line_uid,code FROM order_code')), {a: 'AB 1', b: 'AB 2'})

    def test_files_reports_and_lookup_have_it_also_for_packed_lines(self):
        with patch.object(closed, 'LEAST', 1), patch.object(closed, 'SWEEP', 1):
            uids = [self.item(d, x) for d in ('2858000031', '2858000032') for x in ('5', '-5')]
            self.item('2858000033', '9')
            with closing(pool.db(self.home)) as c, c:
                order_codes.put(c, {uids[0]: 'Q1', uids[3]: 'Q2'})
            self.op('reco-generate', sub='M164', tolerance='0', mode='no-line')
        self.assertTrue(closed.held(pool.db(self.home)))
        dest = Path(str(self.home) + '-x.xlsx'); self.addCleanup(lambda: dest.unlink(missing_ok=True)); self.picks(dest)
        cells = lambda sheet: [[c.value for c in r] for r in load_workbook(dest)[sheet].iter_rows()]
        self.op('export-offsets')
        rows = cells('Offset Items'); at = rows[0].index('Order code')
        self.assertEqual([r[at] for r in rows[1:]], ['Q1', None, None, 'Q2'])
        self.op('period-export', period=MONTH)
        rows = cells('Pool transactions'); at = rows[0].index('Order code')
        self.assertEqual([r[at] for r in rows[1:6]], ['Q1', None, None, 'Q2', None])
        self.assertEqual([r[-1] for r in self.op('period-transactions', period=MONTH)['rows']], ['Q1', '', '', 'Q2', ''])
        self.op('export-pool'); self.assertIn('Order code', cells('Exception Pool')[0])
        r = self.op('custom-run', definition=json.dumps(dict(model='offset', rows=['doc', 'order_code'], values=[dict(field='_rows', op='count')], filters=[dict(field='order_code', op='equals', value='Q2')])))
        self.assertEqual([list(x)[:2] for x in r['rows']], [['2858000032', 'Q2']])
        self.op('lookup-paste', text='Code\nQ1\nQ9')
        r = self.op('lookup-run', definition=json.dumps(dict(table='offset', columns=['doc', 'order_code'], rules=[[dict(field='order_code', how='exact', input='Code')]])))
        self.assertEqual((r['summary']['matched'] if 'matched' in r['summary'] else None, r['summary']['not_found']), (r['summary'].get('matched'), 1))
        found = self.op('360-search', doc='2858000032')
        s = next(x for x in found['sections'] if x['key'] == 'offset')
        self.assertEqual([r[s['headers'].index('Order code')] for r in s['rows'] if r[3] == '2858000032'], ['', 'Q2'])
