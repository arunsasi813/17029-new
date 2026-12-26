"""An opening that is entered as one amount: its documents come later, in full or in part, and the balance never changes by it."""
import csv
import json
from contextlib import closing
from decimal import Decimal

from openpyxl import Workbook, load_workbook

import offsets
import opening_parts as parts
import pool
from testkit import App

D = Decimal


class Opening(App):
    def total(self, sub='M164'):
        return self.sql("SELECT printf('%.2f',sum(aed)) FROM item WHERE sub=? AND state IN ('open','pending')", sub)[0][0]

    def lines(self, sub='M164'):
        return self.sql("SELECT doc,inv,branch,aed,state,period FROM item WHERE sub=? AND state IN ('open','pending') ORDER BY id", sub)

    def one(self, sub='M164', closing_='1000.00'):
        return self.op('opening-total', sub=sub, period='2026-08', closing=closing_)

    def book(self, *rows, head=parts.HEAD, name='items.xlsx'):
        b = Workbook(); b.active.title = parts.SHEET; b.active.append(head)
        for r in rows:
            b.active.append(r)
        path = self.home / name; b.save(path); self.picks(path)
        return path

    def upload(self, *rows, reason='Papers of August'):
        self.book(*rows)
        r = self.op('part-file')
        return r, self.op('part-add', proof=r['proof'], reason=reason)

    def row(self, doc, aed, sub='M164', inv='', branch='SLP', gl='', tag='Sale', comment='', remark='', notes='', order='', ccy='AED', fc=None):
        return [sub, doc, inv, '', ccy, fc, aed, branch, gl, tag, comment, remark, notes, order]

    def test_one_line_then_its_documents_in_parts(self):
        self.assertIn('as one line of AED 1,000.00', self.one())
        self.assertEqual((self.lines(), self.sql('SELECT last,balance FROM scope')), ([('', '', 'Opening balance', '1000.00', 'open', '2026-08')], [('2026-08', '1000.00')]))
        self.refused('already registered', 'opening-total', sub='M164', period='2026-08', closing='5')
        r, done = self.upload(self.row('2858000001', 700, gl='2026-03-04', order='ORD1', comment='c', notes='n'), self.row('2858000002', '-150.50', tag='Refund'), self.row('', 90, inv='INV9', branch='Receivables', tag=''))
        self.assertEqual(r['rows'], [['M164', 3, '639.50', '1000.00', '360.50', 0]])
        self.assertEqual((done['added'], self.total(), self.op('ar-pending', size='25')['total']), (3, '1000.00', 1))
        self.assertEqual(self.lines()[0], ('', '', 'Opening balance', '360.50', 'open', '2026-08'))
        self.assertEqual(self.sql("SELECT gl_date,comment,notes,(SELECT code FROM order_code o WHERE o.line_uid=i.line_uid) FROM item i WHERE doc='2858000001'"), [('2026-03-04', 'c', 'n', 'ORD1')])
        # A month is released meanwhile; more than what is left; then the rest: the opening line is gone.
        self.save("UPDATE scope SET last='2026-09'")
        self.upload(self.row('2858000003', 400))
        self.assertEqual((self.lines()[0][3], self.total()), ('-39.50', '1000.00'))
        x, = self.op('part-list')
        self.assertEqual((x['opening'], x['uploaded'], x['left'], x['lines'], [p['lines'] for p in x['parts']]), ('1000.00', '1039.50', '-39.50', 4, [1, 3]))
        self.upload(self.row('2858000004', '-39.50', tag='Refund'))
        self.assertEqual((self.total(), self.sql("SELECT count(*) FROM item WHERE branch='Opening balance' AND state='open'"), self.op('part-list')[0]['line']), ('1000.00', [(0,)], ''))
        self.assertEqual({r[5] for r in self.lines()}, {'2026-08'})
        self.refused('no opening line', 'part-file')
        # Taken back, the line is there again.
        self.op('part-back', id=self.op('part-list')[0]['parts'][0]['id'], reason='wrong file')
        self.assertEqual((self.lines()[0][3], self.total()), ('-39.50', '1000.00'))
        self.refused('taken back already', 'part-back', id=self.op('part-list')[0]['parts'][0]['id'], reason='again')
        self.assertEqual([r['kind'] for r in self.op('originals')], ['Documents of an opening'] * 3)

    def test_an_account_goes_with_the_opening_line(self):
        self.one()
        self.save("INSERT INTO item_account(line_uid,account,actor) SELECT line_uid,'LG','ana' FROM item")
        self.upload(self.row('2858000001', 400))
        self.assertEqual(self.sql('SELECT count(*) FROM item_account'), [(1,)])  # it is still for the rest
        self.upload(self.row('2858000002', 600))
        self.assertEqual(self.sql('SELECT count(*) FROM item_account'), [(0,)])

    def test_the_opening_line_in_manual_reco(self):
        self.one()
        self.item('2858000009', '-1000', sub='M164')
        r = self.op('manual-search', sub='M164', size='25')
        self.assertEqual(r['total'], 2)

    def test_what_is_refused(self):
        self.one(); self.one('M205', '-50'); self.scope('M692')
        self.book(self.row('2858000001', 1, 'M692'))
        self.refused('M692 has no opening line', 'part-file')
        self.book(self.row('', 1), self.row('2858000001', 'x'))
        self.refused(r'Row 2: enter a Document.*Row 3', 'part-file')
        self.book(self.row('', 5, branch='Opening balance', inv='X'))
        self.refused('use another Branch', 'part-file')
        self.book(['M164', 1], head=('Subnominal', 'Total'))
        self.refused('needs the column Accounted Value', 'part-file')
        self.book(['M164', *[None] * 13])
        self.refused('no filled row', 'part-file')
        # The check is only good for what it saw.
        self.book(self.row('2858000001', 10)); r = self.op('part-file')
        self.refused('Check the list first', 'part-add', proof='x', reason='y')
        self.refused('reason', 'part-add', proof=r['proof'], reason=' ')
        self.save("UPDATE item SET aed='999.00' WHERE sub='M164'")
        self.refused('changed after the check', 'part-add', proof=r['proof'], reason='y')
        # The line itself: not to be split or shared, and not while it is in an entry.
        uid = self.sql("SELECT line_uid FROM item WHERE sub='M164'")[0][0]
        self.refused('Upload them under', 'line-split', uid=uid, reason='x', parts=json.dumps([dict(aed='1'), dict(aed='998')]))
        self.save("INSERT INTO item_account(line_uid,account,to_sub,actor,entry) VALUES(?,'RAF','','ana','E2222')", uid)
        self.refused('is in the entry E2222', 'part-file')

    def test_taking_back_needs_untouched_lines(self):
        self.one()
        self.upload(self.row('2858000001', 10), self.row('2858000001', -10), self.row('2858000002', 5))
        ident = self.op('part-list')[0]['parts'][0]['id']
        offsets.generate(self.home, 'M164', '0', 'no-line')
        self.refused('reconciled, split, changed', 'part-back', id=ident, reason='x')
        self.assertEqual(self.total(), '1000.00')

    def test_several_subnominals_pasted_and_twice(self):
        self.one(); self.one('M205', '-50')
        self.upload(self.row('2858000001', 10))
        text = 'Subnominal\tDocument Number\tAccounted Value (AED)\nM164\t2858000001\t20\nM205\t2858000009\t-50'
        r = self.op('part-file', text=text)
        self.assertEqual(r['rows'], [['M164', 1, '20.00', '990.00', '970.00', 1], ['M205', 1, '-50.00', '-50.00', '0.00', 0]])
        self.op('part-add', proof=r['proof'], reason='pasted')
        self.assertEqual((self.total(), self.total('M205'), [x['left'] for x in self.op('part-list')]), ('1000.00', '-50.00', ['970.00', '0.00']))

    def test_the_template(self):
        self.picks(self.home / 't.xlsx')
        self.refused('No opening waits', 'part-template')
        self.one()
        self.assertEqual(self.op('part-template')['subs'], 1)
        w = load_workbook(self.home / 't.xlsx')
        head = [c for r in w[parts.SHEET].iter_rows(values_only=True) for c in r if c]
        self.assertEqual(tuple(head[:len(parts.HEAD)]), parts.HEAD)
        ws = w[parts.SHEET]
        top = next(i for i, r in enumerate(ws.iter_rows(values_only=True), 1) if r[0] == 'Subnominal')
        ws.cell(top + 1, 2, '2858000001'); ws.cell(top + 1, 7, 1000); w.save(self.home / 't.xlsx')
        r = self.op('part-file'); self.op('part-add', proof=r['proof'], reason='all of it')
        self.assertEqual(self.lines(), [('2858000001', '', 'Manual', '1000.00', 'open', '2026-08')])

    def test_a_file_that_does_not_add_up_leaves_the_rest_as_one_line(self):
        path = self.home / 'o.csv'
        with path.open('w', newline='') as f:
            csv.writer(f).writerows([pool.OPEN, ['2858000001', '', '', 'AED', '', '600', 'SLP']])
        with self.assertRaisesRegex(ValueError, 'Opening lines total 600.00'):
            pool.opening(self.home, 'M164', '2026-08', '1000', path)
        self.assertIn('AED 400.00 without documents is one line', pool.opening(self.home, 'M164', '2026-08', '1000', path, rest=True))
        self.assertEqual([(r[2], r[3]) for r in self.lines()], [('SLP', '600.00'), ('Opening balance', '400.00')])
        self.assertEqual(self.op('opening-dashboard')[0]['difference'], '0.00')
        self.upload(self.row('2858000002', 400))
        self.assertEqual((self.total(), self.op('opening-dashboard')[0]['difference']), ('1000.00', '0.00'))

    def test_a_new_year_takes_the_line_over(self):
        self.one(); self.save("UPDATE scope SET last='2027-03'")
        self.op('year-setup', year='2026-27', reason='x'); self.op('balance-paste', kind='year', text='M164\t1000')
        self.op('year-close', confirm='CLOSE 2026-27', reason='x', registers='{}')
        self.home, old = self.bridge._home, self.home
        self.addCleanup(setattr, self, 'home', old)
        self.upload(self.row('2858000001', 1000))
        self.assertEqual((self.total(), self.op('part-list')[0]['left']), ('1000.00', '0.00'))


class AtOnce(App):
    """Which matches of a reconciliation wait for approval."""
    def setUp(self):
        super().setUp()
        self.scope('M164')
        for doc, some in (('2858000001', (10, -10)), ('2858000002', (10, '-9.99')), ('2858000003', (7, ('-7', 'Others')))):
            for x in some:
                aed, tag = x if isinstance(x, tuple) else (x, 'Sale')
                self.item(doc, str(aed), tag=tag)

    def run_(self, **q):
        return self.op('reco-generate', sub='M164', tolerance='0.05', mode='exchange', **q)

    def approve(self):
        r = self.op('reco-all-preview', sub='M164')
        self.op('reco-all-approve', sub='M164', proof=r['proof'], mode='exchange', reason='ok')

    def test_everything_within_the_tolerance(self):
        r = self.run_()
        self.assertEqual((r['auto'], r['proposed'], r['waiting'], r['difference']), (2, 1, 0, '0.01'))

    def test_only_what_nets_to_zero(self):
        r = self.run_(at_once='exact')
        self.assertEqual((r['auto'], r['proposed'], r['waiting'], r['difference']), (1, 2, 1, '0.00'))
        self.assertEqual(self.sql("SELECT count(*) FROM item WHERE branch='Exchange Impact'"), [(0,)])
        self.approve()
        self.assertEqual(self.sql("SELECT aed FROM item WHERE state='open'"), [('0.01',)])  # now with an approval

    def test_nothing(self):
        r = self.run_(at_once='none')
        self.assertEqual((r['auto'], r['proposed'], r['waiting'], r['code']), (0, 3, 2, ''))
        self.approve()
        self.assertEqual(self.sql("SELECT count(*) FROM item WHERE state='offset'"), [(6,)])
        self.refused('without approval', 'reco-generate', sub='M164', tolerance='0', mode='exchange', at_once='x')


class Others(App):
    """The tick that also clears the lines among themselves that are neither Sale nor Refund."""
    def setUp(self):
        super().setUp()
        self.scope('M164')

    def lines(self, doc, *some):
        for aed, tag, *branch in some:
            self.item(doc, str(aed), tag=tag, branch=branch[0] if branch else 'SLP')

    def run_(self, **q):
        return self.op('reco-generate', **dict(dict(sub='M164', tolerance='0.05', mode='exchange'), **q))

    def state(self):
        return self.sql("SELECT doc,count(*),state FROM item WHERE branch<>'Exchange Impact' GROUP BY doc,state ORDER BY doc,state")

    def test_only_with_the_tick(self):
        self.lines('2858000001', (10, '', 'Receivables'), (-4, '', 'Spreadsheet'), ('-5.99', 'Others'))
        self.lines('2858000002', (10, '', 'Receivables'), (-3, '', 'Receivables'))  # it does not net
        self.lines('2858000003', (7, 'Sale'), (-7, 'Others'), (2, '', 'Manual'), (-2, '', 'Manual'))  # Others with a Sale, as before: a proposal
        r = self.run_()
        self.assertEqual((r['auto'], r['proposed'], r['others'], r['left']), (0, 1, 0, 1))
        r = self.run_(others='1')
        self.assertEqual((r['auto'], r['moved'], r['proposed'], r['others'], r['left'], r['difference']), (1, 3, 1, 1, 0, '0.01'))
        self.assertEqual(self.state(), [('2858000001', 3, 'offset'), ('2858000002', 2, 'open'), ('2858000003', 4, 'open')])
        self.assertEqual(self.sql('SELECT reason FROM offset_group'), [('Same document and Others',)])
        self.assertEqual(self.sql("SELECT aed FROM item WHERE branch='Exchange Impact'"), [('0.01',)])

    def test_as_proposals(self):
        self.lines('2858000001', (10, '', 'Receivables'), (-10, '', 'Spreadsheet')); self.lines('2858000002', (10, 'Others'), ('-9.98', 'Others'), (4, 'Sale'), (-4, 'Sale'))
        r = self.run_(others='1', at_once='exact')
        self.assertEqual((r['auto'], r['others'], r['proposed'], r['waiting']), (2, 1, 1, 1))
        p = self.op('reco-all-preview', sub='M164'); self.op('reco-all-approve', sub='M164', proof=p['proof'], mode='no-line', reason='ok')
        self.assertEqual({s for *_, s in self.state()}, {'offset'})

    def test_a_line_without_a_type_is_only_proposed(self):
        self.lines('2858000001', (10, ''), (-10, '', 'Receivables')); self.lines('2858000002', (10, ''), (-10, ''))
        self.lines('2858000003', (10, ''), (-10, 'Others'), (5, 'Sale'))  # it could belong to the Sale
        some = lambda r: [r[k] for k in ('auto', 'proposed', 'unclassified')]
        self.assertEqual(some(self.run_()), [0, 0, 4]); self.assertEqual(some(self.run_(others='1')), [0, 2, 1])
        rows = self.op('reco-proposals', sub='M164', size='25')['rows']; self.assertEqual(len(rows), 2)
        p = self.op('reco-all-preview', sub='M164'); self.op('reco-all-approve', sub='M164', proof=p['proof'], mode='no-line', reason='seen')
        self.assertEqual(self.state(), [('2858000001', 2, 'offset'), ('2858000002', 2, 'offset'), ('2858000003', 3, 'open')])

    def test_by_original_ticket_and_in_a_credit_subnominal(self):
        import tickets
        path = self.home / 'r.csv'; path.write_text('ORIGINAL TICKET,Document\n2858000001,2858000002\n'); tickets.upload(self.home, path, '2026-08', 'ana')
        self.op('side-save', sub='M164', to='credit', reason='x')
        self.lines('2858000001', (10, '', 'Receivables')); self.lines('2858000002', (-10, '', 'Spreadsheet'))
        self.assertEqual(self.run_(others='1')['auto'], 0)
        r = self.run_(basis='original', others='1'); self.assertEqual((r['auto'], r['others'], r['moved']), (1, 1, 2))

    def test_against_the_rules_line_by_line(self):
        import random
        from collections import defaultdict
        from decimal import Decimal as D
        rnd = random.Random(8); kinds = (('Sale', 'SLP'), ('Refund', 'SLP'), ('Others', 'SLP'), ('', 'Receivables'), ('', 'Spreadsheet'), ('', 'SLP'))
        lines = [(f'28580{rnd.randrange(260):05d}', D(rnd.choice((-300, -200, -100, 100, 200, 300, 101, -102))) / 100, *rnd.choice(kinds)) for _ in range(700)]
        for doc, aed, tag, branch in lines:
            self.item(doc, str(aed), tag=tag, branch=branch)
        of = defaultdict(lambda: defaultdict(list))
        for doc, aed, tag, branch in lines:
            of[doc][tag if tag in ('Sale', 'Refund') else 'Other' if tag or branch != 'SLP' else ''].append(aed)
        fits = lambda x: bool(x) and min(x) < 0 < max(x) and abs(sum(x)) <= D('0.05')
        gone, wait = {}, set()
        for doc, by in of.items():
            rest = {}
            for kind, x in by.items():
                if kind and fits(x):
                    gone[doc, kind] = len(x)
                else:
                    rest[kind] = x
            one = [k for k in ('Sale', 'Refund') if k in rest]
            if 'Other' in rest and len(one) == 1 and '' not in rest and fits(rest['Other'] + rest[one[0]]) or '' in rest and not one and fits(rest[''] + rest.get('Other', [])):
                wait.add(doc)
        r = self.run_(others='1')
        self.assertEqual((r['auto'], r['moved'], r['others'], r['proposed']), (len(gone), sum(gone.values()), sum(k == 'Other' for _, k in gone), len(wait)))
        self.assertEqual({d for d, in self.sql('SELECT doc FROM offset_proposal')}, wait); self.assertGreater(r['others'], 5); self.assertGreater(len(wait), 5)
        self.assertEqual({(d, x.rsplit(' ', 1)[1].replace('Others', 'Other')) for d, x in self.sql('SELECT doc,reason FROM offset_group')}, set(gone))


if __name__ == '__main__':
    import unittest
    unittest.main()
