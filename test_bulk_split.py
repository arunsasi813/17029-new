"""Many lines split at once from an Excel list or pasted cells: the template, the check, the save, and taking a list back."""
import random
import unittest
from contextlib import closing
from decimal import Decimal as D
from unittest.mock import patch

from openpyxl import load_workbook

import bulk_split as bs
import lookup
import offsets
import pool
import split
import workspace
from testkit import App, Home

WHO = 'corp\\loader'


class Lists(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        self.usd = self.item('2858200001', '100.00', ccy='USD', fc='27.23')
        self.minus = self.item('2858200002', '-50.00', inv='100001/26-27')
        self.other = self.item('2858200003', '9.00', sub='M692')

    def text(self, *rows, heads='Line ID\tPart document\tPart AED'):
        data = lookup.read_text('\n'.join([heads, *('\t'.join(map(str, r)) for r in rows)]), True)
        data['named'] = True
        return data

    def look(self, *rows, keep=False, allowed=None, **more):
        self.data, self.keep = self.text(*rows, **more), keep
        self.found = bs.check(self.home, self.data, keep, allowed)
        return self.found

    def run_list(self, *rows, **more):
        self.look(*rows, **more)
        self.assertEqual(self.found['not_used'], [])
        return bs.apply(self.home, self.data, self.keep, self.found['proof'], 'By station', WHO)

    def lines(self, state='open'):
        return self.sql('SELECT doc,aed,fc FROM main.item WHERE state=? ORDER BY id', state)

    def total(self):
        return sum(D(x[0]) for x in self.sql("SELECT aed FROM main.item WHERE state IN ('open','pending','offset')"))

    def test_the_rows_of_a_line_are_its_parts(self):
        whole = self.total()
        r = self.run_list((self.usd, '2858200011', '60'), (self.minus, '', '-20'), (self.usd, '2858200012', '40'), (self.minus, '2858200013', '-30.00'))
        self.assertEqual((r['lines'], r['parts'], self.total()), (2, 4, whole))
        self.assertEqual(self.lines(), [('2858200003', '9.00', '9.00'), ('2858200011', '60.00', '16.34'), ('2858200012', '40.00', '10.89'), ('2858200002', '-20.00', '-20.00'), ('2858200013', '-30.00', '-30.00')])
        self.assertEqual(self.sql("SELECT count(*),count(DISTINCT parent) FROM main.item WHERE inv='100001/26-27' AND parent IS NOT NULL"), [(2, 1)])  # what is not given is as on the line
        with self.assertRaisesRegex(ValueError, 'The lines changed after the check'):
            bs.apply(self.home, self.data, False, self.found['proof'], 'By station', WHO)

    def test_what_is_easier_in_a_list(self):
        """One amount may be missing, the minus of a negative line too, and what is left over can stay a line of its own."""
        x = self.look((self.usd, '2858200011', '60.50'), (self.usd, '2858200012', ''), (self.minus, 'A', '20'), (self.minus, 'B', '30'))
        self.assertEqual((x['lines'], x['parts'], x['flipped'], x['rest'], x['aed'], x['problems']), (2, 4, 1, 0, '50.00', 0))
        self.assertEqual([r[-1] for r in x['shown']], ['2858200011 60.50; 2858200012 39.50', 'A -20.00; B -30.00 (taken as negative, like the line)'])
        x = self.look((self.usd, '2858200011', '60'), (self.minus, 'A', '20'), (self.minus, 'B', '10'))
        self.assertEqual((x['lines'], [b[1:] for b in x['not_used']]), (0, [[self.usd, 'Only one part is given. Add a row for each further part, or keep what is left over as an open line.'],
                                                                             [self.minus, 'The parts must total AED -50.00. Still to allot: 20.00.']]))
        r = self.run_list((self.usd, '2858200011', '60'), (self.minus, 'A', '20'), (self.minus, 'B', '10'), keep=True)
        self.assertEqual((r['lines'], r['parts'], self.found['rest']), (2, 5, 2))
        self.assertEqual(self.lines()[1:], [('2858200011', '60.00', '16.34'), ('2858200001', '40.00', '10.89'), ('A', '-20.00', '-20.00'), ('B', '-10.00', '-10.00'), ('2858200002', '-20.00', '-20.00')])

    def test_entered_values(self):
        heads = 'Line ID\tPart document\tPart entered value\tPart AED\tPart Sale / Refund\tPart comment'
        self.run_list((self.usd, 'X', '20', '70', 'refund', 'first'), (self.usd, 'Y', '7.23', '30', '', ''), heads=heads)
        self.assertEqual(self.sql("SELECT doc,fc,aed,tag,comment FROM main.item WHERE parent IS NOT NULL ORDER BY id"), [('X', '20.00', '70.00', 'Refund', 'first'), ('Y', '7.23', '30.00', 'Sale', '')])
        usd = self.item('2858200009', '10.00', ccy='USD', fc='2.00')
        self.run_list((usd, 'X', '1.50', '7', '', ''), heads=heads, keep=True)  # what is left over takes its share of the entered value
        self.assertEqual(self.sql("SELECT doc,fc,aed FROM main.item WHERE parent IS NOT NULL ORDER BY id DESC LIMIT 2"), [('2858200009', '0.50', '3.00'), ('X', '1.50', '7.00')])

    def test_the_entered_value_is_enough(self):
        a, b = self.item('2858000001', '73.45', ccy='USD', fc='20'), self.item('2858000002', '-36.73', ccy='USD', fc='-10')
        with closing(offsets.connect(self.home)) as c:
            plan, bad, _ = bs._plan(c, dict(headers=['Line ID', 'Part document', 'Part entered value'], rows=[[a, 'X1', '5'], [a, 'X2', '15'], [b, 'Y1', '4'], [b, 'Y2', '6']]), False, None)
        self.assertEqual((bad, [[[p[0], str(p[2]), str(p[3])] for p in x['parts']] for x in plan], [x['flipped'] for x in plan]), ([], [[['X1', '5.00', '18.36'], ['X2', '15.00', '55.09']], [['Y1', '-4.00', '-14.69'], ['Y2', '-6.00', '-22.04']]], [False, True]))

    def test_a_new_document_is_never_called_invalid(self):
        a, b = self.item('2858000001', '100.00'), self.item('2858000002', '50.00'); one = [[('2859999991', '60.00'), ('2858000001', '40.00')]]
        def parts(heads, *rows):
            with closing(offsets.connect(self.home)) as c:
                plan, bad, _ = bs._plan(c, dict(headers=heads, rows=[list(r) for r in rows]), False, None)
            return [[(p[0], str(p[3])) for p in x['parts']] for x in plan], [x[2] for x in bad]
        full = ['Line ID', 'Document', 'Part document', 'Part AED']
        self.assertEqual(parts(full, [a, '2858000001', '2859999991', '60'], [a, '2858000001', '', '40']), (one, []))   # as it is meant
        self.assertEqual(parts(full, [a, '2859999991', '', '60'], [a, '2858000001', '', '40']), (one, []))             # written over the document of the line
        self.assertEqual(parts(full, [a, '2858000001', '', '40'], ['', '', '2859999991', '60'])[0][0][::-1], one[0])     # a row below without anything
        for row in (['', '2859999991', '', '60'], ['2859999991', '', '', '60']):                                        # or only with the new number
            self.assertEqual((parts(full, [a, '2858000001', '', '40'], row)[0][0][::-1], parts(full, [a, '2858000001', '', '40'], row)[1]), (one[0], []))
        got = parts(['Document', 'Part document', 'Part AED'], ['2858000001', '', '40'], ['176-2859999991', '', '60'], ['2858000002', 'AB/1', '20'], ['2858000002', '', '30']); self.assertEqual(got, ([[('2858000001', '40.00'), ('176-2859999991', '60.00')], [('AB/1', '20.00'), ('2858000002', '30.00')]], []))
        # When that does not add up it is told, and the line is as without that row. A line of the pool is never taken for a new number, and a first row has to name its line.
        self.assertEqual(parts(full, [a, '', '', '40'], ['', '2859999991', '', '50'])[1], ['Only one part is given. Add a row for each further part, or keep what is left over as an open line.', '2859999991: No open line found. For a new document enter the Line ID of the line that is split, and the number under Part document.'])
        self.assertRegex(parts(full, [a, '', '', '40'], ['', '2858000002', '', '60'])[1][0], 'Only one part|must total'); self.assertRegex(parts(full, ['', '2859999991', '', '60'])[1][0], 'No open line found'); self.assertTrue(b)

    def test_which_line_is_meant(self):
        heads = 'Document\tSubnominal\tPart AED'
        self.item('2858200001', '1.00', sub='M692')
        x = self.look(('2858200001', '', '60'), ('2858200001', '', '40'), ('176-2858200001', 'M164', '60'), ('176-2858200001', 'M164', '40'), ('2858299999', '', '1'), heads=heads)
        self.assertEqual((x['lines'], x['shown'][0][1], sorted({b[2] for b in x['not_used']})), (1, self.usd, ['2858200001: More than one open line has it: use the Line ID.', '2858299999: No open line found. For a new document enter the Line ID of the line that is split, and the number under Part document.']))
        # A list without the columns of the template: the Line ID says which line, the rest is about its parts.
        self.run_list((self.usd, 'P1', '60'), (self.usd, 'P2', '40'), heads='Line ID\tDocument\tAED')
        self.assertEqual([r[0] for r in self.lines()[-2:]], ['P1', 'P2'])
        for heads, why in (('Line ID\tDocument', 'no column Part AED'), ('Document\tAED', 'no column Part AED'), ('Part document\tPart AED', 'which line is split')):
            with self.assertRaisesRegex(ValueError, why):
                bs.columns(heads.split('\t'))

    def test_problems_leave_the_whole_line_as_it_is(self):
        gone = self.item('2858200004', '10.00', state='offset'); impact = self.item('2858200005', '10.00', branch='Exchange Impact')
        x = self.look((self.usd, 'a', '60'), (self.usd, 'b', 'forty'), (gone, '', '5'), (gone, '', '5'), (impact, '', '4'), (impact, '', '6'), (self.minus, 'a', '-20'), (self.minus, 'b', ''), (self.minus, 'c', ''), ('L00000000', '', '1'), (self.other, 'a', '0'), (self.other, 'b', '9'))
        why = {b[1]: b[2] for b in x['not_used']}
        self.assertEqual((x['lines'], x['problems']), (0, 7))
        self.assertRegex(why[self.usd], 'Part AED: "forty" is not an amount'); self.assertRegex(why[impact], 'Exchange Impact line cannot be split'); self.assertRegex(why[self.minus], 'More than one part has no AED')
        self.assertRegex(why[self.other], 'cannot be zero'); self.assertRegex(why[gone], 'No open line found'); self.assertRegex(why['L00000000'], 'Line ID is not valid')
        self.assertEqual(self.look((self.other, 'a', '4'), (self.other, 'b', '5'), allowed={'M164'})['not_used'][0][2], f'{self.other}: Outside your subnominals.')
        with self.assertRaisesRegex(ValueError, 'splits nothing'):
            bs.apply(self.home, self.data, False, bs._proof([]), 'why', WHO, {'M164'})
        with self.assertRaisesRegex(ValueError, 'reason'):
            bs.apply(self.home, self.data, False, self.found['proof'], '', WHO)

    def test_the_template(self):
        path = self.home / 'template.xlsx'
        self.item('2858200005', '10.00', branch='Exchange Impact'); self.item('2858200006', '10.00', state='offset')
        self.assertEqual(bs.template(self.home, path, dict(times='3')), dict(file='template.xlsx', lines=3, rows=9))
        w = load_workbook(path); ws = w['Split']; head = [c.value for c in ws[1]]
        self.assertEqual(head, [*bs.LINE, *bs.PART, bs.LEFT])
        self.assertEqual([c.value for c in ws[2]][:9], [self.usd, 'M164', '2026-09', 2858200001, None, 'Sale', 'USD', 27.23, 100])
        self.assertRegex(ws.cell(2, 17).value, r'^=IF\(COUNTIFS\(\$A\$2:\$A\$1010,\$A2,\$M\$2:\$M\$1010,"<>"\)=0,"",ROUND\(\$I2-SUMIFS')
        self.assertEqual([ws.cell(i, 1).value for i in range(2, 12)], [self.usd] * 3 + [self.minus] * 3 + [self.other] * 3 + [None])
        at = {h: i for i, h in enumerate(head, 1)}
        for row, doc, aed in ((2, '2858200011', 60), (3, '2858200012', None), (6, None, 20.5), (7, '2858200013', 29.5)):
            ws.cell(row, at['Part document']).value = doc; ws.cell(row, at['Part AED']).value = aed
        w.save(path); w.close()
        data = lookup.read_file(path, bs.SHEET); data['named'] = True
        x = bs.check(self.home, data)
        self.assertEqual((x['lines'], x['parts'], x['empty'], x['problems']), (2, 4, 5, 0))
        self.assertEqual(x['shown'][1][-1], '-20.50; 2858200013 -29.50 (taken as negative, like the line)')
        # The amount of the line changed since the template was downloaded.
        self.save("UPDATE item SET aed='101.00' WHERE line_uid=?", self.usd)
        self.assertRegex(bs.check(self.home, data)['not_used'][0][2], r'has AED 101.00 now, not 100. Download the template again')
        for q, n in ((dict(sub='M692'), 1), (dict(doc='%0002'), 1), (dict(empty='1'), 0)):
            self.assertEqual(bs.template(self.home, path, q)['lines'], n, q)
        for q, why in ((dict(sub='M999'), 'No open line'), (dict(times='21'), 'rows for each line'), (dict(times='x'), 'rows for each line')):
            with self.assertRaisesRegex(ValueError, why):
                bs.template(self.home, path, q)
        with patch.object(bs, 'LIMIT', 5), self.assertRaisesRegex(ValueError, 'too many for this list'):
            bs.template(self.home, path, {})
        with patch.object(bs, 'COUNTED', 5):
            bs.template(self.home, path, {}); w = load_workbook(path); self.assertEqual([c.value for c in w['Split'][1]][-1], 'Part order code'); w.close()

    def test_a_list_is_taken_back(self):
        before = self.sql("SELECT doc,aed,fc,state,split FROM main.item ORDER BY id")
        r = self.run_list((self.usd, 'a', '60'), (self.usd, 'b', '40'), (self.minus, 'a', '-20'), (self.minus, 'b', '-30'), (self.other, 'a', '4'), (self.other, 'b', '5'))
        h = split.history(self.home)
        self.assertEqual(([x[1:7] for x in h['rows']], h['lists']), ([['2 subnominals', 'List of 3 lines', '', '59.00', 6, 'By station']], [dict(id=r['id'], live=3)]))
        self.assertEqual([x[2] for x in split.history(self.home, of=r['id'])['rows']], [self.other, self.minus, self.usd])
        self.assertEqual(bs.subs(self.home, r['id']), ['M164', 'M692'])
        self.save("UPDATE item SET state='offset' WHERE parent=(SELECT id FROM item WHERE line_uid=?) AND doc='a'", self.usd)
        x = bs.back(self.home, r['id'], 'Wrong list', WHO, {'M164'})
        self.assertEqual((x['done'], x['left_count'], [w[0] for w in x['left']]), (1, 2, [self.other, self.usd]))
        self.assertRegex(x['left'][1][1], 'no longer open')
        self.assertEqual(split.history(self.home)['lists'], [dict(id=r['id'], live=2)])
        self.save("UPDATE item SET state='open' WHERE doc='a'")
        self.assertEqual(bs.back(self.home, r['id'], 'Wrong list', WHO)['done'], 2)
        self.assertEqual(self.sql("SELECT doc,aed,fc,state,split FROM main.item ORDER BY id"), before)
        for ident in (r['id'], 'SPLIT-' + '0' * 12, 'x', ''):
            with self.assertRaisesRegex(ValueError, 'undone already|not found'):
                bs.back(self.home, ident, 'Again', WHO)

    def test_a_line_in_an_entry(self):
        with closing(offsets.connect(self.home)) as c, c:
            c.execute("INSERT INTO item_account(line_uid,account,to_sub,entry,actor) VALUES(?,'RAF','','E2A2A','x')", (self.usd,))
        self.assertRegex(self.look((self.usd, 'a', '60'), (self.usd, 'b', '40'))['not_used'][0][2], 'in entry E2A2A. Cancel the entry first')

    def test_at_random(self):
        """Lists with mistakes among them: exactly the lines without one are split, and every balance stays."""
        rnd = random.Random(5)
        for _ in range(12):
            uids = {self.item(f'{2858300000 + rnd.randrange(10 ** 6)}', f'{rnd.randrange(-9000, 9000) / 100 or 1:.2f}', sub=rnd.choice(('M164', 'M692')), ccy='USD', fc=f'{rnd.randrange(1, 9000) / 100:.2f}') for _ in range(8)}
            line = {r[0]: D(r[1]) for r in self.sql('SELECT line_uid,aed FROM main.item') if r[0] in uids}
            rows, good = [], {}
            for uid, aed in line.items():
                kind, n = rnd.choice(('ok', 'ok', 'blank', 'plus', 'short', 'word')), rnd.randrange(2, 5)
                cents = int(aed * 100)
                cuts = [rnd.randrange(-300, 300) or 7 for _ in range(n - 1)] if kind != 'plus' else [max(1, abs(cents) // (n + 1))] * (n - 1)
                if kind == 'plus' and (cents > 0 or abs(cents) < 20):
                    kind = 'ok'
                    cuts = [rnd.randrange(-300, 300) or 7 for _ in range(n - 1)]
                parts = [*cuts, (abs(cents) if kind == 'plus' else cents) - sum(cuts)]
                if not parts[-1] or cents < 0 and all(p > 0 for p in parts) and kind != 'plus':
                    continue
                told = [f'{p / 100:.2f}' for p in parts]
                want = [D(-p if kind == 'plus' else p) / 100 for p in parts]
                if kind == 'blank':
                    if cents < 0 and all(p > 0 for p in parts[1:]):
                        continue  # all with the sign turned: another line
                    told[0] = ''
                elif kind == 'short':
                    told[0] = f'{(parts[0] + 1) / 100:.2f}'
                    if cents < 0 and all(D(t) > 0 for t in told):
                        continue
                elif kind == 'word':
                    told[-1] = 'x'
                if kind not in ('short', 'word'):
                    good[uid] = sorted(want)
                rows += [(uid, f'd{i}', t) for i, t in enumerate(told)]
            rnd.shuffle(rows)
            before = self.total()
            x = self.look(*rows)
            self.assertEqual(x['lines'], len(good))
            if not good:
                continue
            bs.apply(self.home, self.data, False, x['proof'], 'Random', WHO)
            self.assertEqual(self.total(), before)
            for uid in line:
                got = sorted(D(r[0]) for r in self.sql('SELECT aed FROM main.item WHERE parent=(SELECT id FROM main.item WHERE line_uid=?)', uid))
                self.assertEqual(got, good.get(uid, []))
                if uid in good:
                    whole, parts = self.sql('SELECT fc FROM main.item WHERE line_uid=?', uid)[0][0], self.sql('SELECT fc FROM main.item WHERE parent=(SELECT id FROM main.item WHERE line_uid=?)', uid)
                    self.assertEqual(sum(D(p[0]) for p in parts), D(whole))


class Screen(App):
    user = WHO

    def setUp(self):
        super().setUp()
        with patch('workspace.account', return_value=self.user):
            pass
        self.scope('M164', 'M692')
        self.a, self.b = self.item('2858200001', '100.00'), self.item('2858200002', '9.00', sub='M692')

    def test_the_steps(self):
        path = self.home / 'list.xlsx'
        self.picks(path)
        self.assertEqual(self.op('split-template', times='2'), dict(file='list.xlsx', lines=2, rows=4))
        self.refused('Choose the filled template', 'split-check')
        w = load_workbook(path); ws = w['Split']
        for row, aed in ((2, 60), (3, 40), (4, 5)):
            ws.cell(row, 13).value = aed
        w.save(path); w.close()
        self.assertEqual(self.op('split-file'), dict(name='list.xlsx', rows=4))
        self.refused('Check the list first', 'split-apply', proof='x', reason='r')
        x = self.op('split-check')
        self.assertEqual((x['lines'], x['problems'], x['subs']), (1, 1, ['M164']))
        x = self.op('split-check', keep='1')
        self.assertEqual((x['lines'], x['problems'], x['rest'], x['subs'], x['name']), (2, 0, 1, ['M164', 'M692'], 'list.xlsx'))
        self.refused('reason', 'split-apply', proof=x['proof'], reason='')
        done = self.op('split-apply', proof=x['proof'], reason='By station')
        self.assertEqual((done['lines'], done['parts']), (2, 4))
        r = self.op('split-list')
        self.assertEqual((r['rows'][0][2], r['lists'][0]['live'], len(self.op('split-list', of=done['id'])['rows'])), ('List of 2 lines', 2, 2))
        self.assertEqual(self.op('split-back', id=done['id'], reason='Wrong')['done'], 2)
        self.assertEqual(self.op('split-paste', text=f'Line ID\tPart AED\n{self.a}\t1\n{self.a}\t99')['rows'], 2)
        self.refused('together with their headings', 'split-paste', text=f'{self.a}\t1')
        self.refused('no column Part AED', 'split-paste', text='Line ID\tDocument\nx\ty')
        self.assertEqual(self.op('split-check')['lines'], 1)
        self.picks(None)
        self.assertIsNone(self.op('split-template'))

    def test_who_may(self):
        import json
        self.op('feature-save', scope='everyone', name='', changes=json.dumps({'pool.splits': False}))
        for op in ('split-template', 'split-file', 'split-paste', 'split-check', 'split-apply', 'split-back'):
            self.refused('switched off', op)
        self.op('split-read', uid=self.a)
        self.op('feature-save', scope='everyone', name='', changes=json.dumps({'pool.splits': True}))
        workspace.save_group(self.home, self.bridge._actor, dict(name='clerks', level='operator', subs='M692'))
        self.op('settings-staff-add', text='corp\\clerk, Somebody, clerks')
        with patch('workspace.account', return_value='corp\\clerk'):
            import desktop
            self.bridge = desktop.Bridge(self.home)
        self.addCleanup(self.bridge._close)
        self.picks(self.home / 'x.xlsx')
        self.refused('assigned to your user group', 'split-template')
        self.assertEqual((self.op('split-template', empty='1')['lines'], self.op('split-template', sub='M692')['lines']), (0, 1))
        self.op('split-paste', text=f'Line ID\tPart AED\n{self.a}\t1\n{self.a}\t99\n{self.b}\t4\n{self.b}\t5')
        x = self.op('split-check')
        self.assertEqual((x['lines'], x['not_used'][0][2]), (1, f'{self.a}: Outside your subnominals.'))


if __name__ == '__main__':
    unittest.main()
