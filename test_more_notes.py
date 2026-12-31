"""Additional comments and Additional notes, and new final remarks of an uploaded list."""
import json
import tempfile
from contextlib import closing
from pathlib import Path

from openpyxl import load_workbook

import accounts
import bulk_split
import more_notes
import pool
import review
import split
from testkit import App, MONTH


class More(App):
    def setUp(self):
        super().setUp()
        self.scope('M164', 'M692')
        self.a, self.b, self.c = self.item('2858000001', '10.00'), self.item('2858000002', '20.00'), self.item('2858000002', '5.00', 'M692', tag='Refund')

    def texts(self, uid):
        r = self.op('annotation-read', uid=uid)
        return r['comment'], r['comment2'], r['notes2']

    def put(self, uid, one, two=''):
        with closing(pool.db(self.home)) as c, c:
            more_notes.put(c, {uid: dict(comment2=one, notes2=two)}, 'me')

    def paste(self, text, **more):
        r = self.op('notes-paste', text=text)
        x = self.op('notes-check', columns=json.dumps(r['columns']), mode=more.pop('mode', 'replace'))
        return r, x

    def test_one_line_on_the_screen_with_its_history(self):
        self.op('annotation-save', uid=self.a, version='0', comment='C', comment2='Asked GPS', notes2='January', order='')
        self.assertEqual(self.texts(self.a), ('C', 'Asked GPS', 'January'))
        self.op('annotation-save', uid=self.a, version='1', notes2=''); self.assertEqual(self.texts(self.a), ('C', 'Asked GPS', ''))
        self.assertEqual([json.loads(r[0]) for r in self.sql('SELECT after_json FROM annotation_audit ORDER BY id')], [dict(comment='C', remarks='', notes=''), dict(comment2='Asked GPS', notes2='January'), dict(notes2='')])
        self.refused('at most 2,000', 'annotation-save', uid=self.a, version='1', comment2='x' * 2001)
        self.op('annotation-save', uid=self.a, version='1', comment2=''); self.assertEqual(self.sql('SELECT count(*) FROM line_more'), [(0,)])
        r = self.op('360-search', doc='2858000001'); self.assertIn('Asked GPS', json.dumps(r))

    def test_uploads_in_every_mode_and_the_template(self):
        r, x = self.paste(f'Line ID\tAdditional comments\tAdditional notes\n{self.a}\tone\tN\nS2858000002\ttwo\t')
        self.assertEqual((r['columns'], x['lines']), (dict(uid=0, comment2=1, notes2=2), 2)); self.op('notes-apply', proof=x['proof'])
        self.assertEqual((self.texts(self.a)[1:], self.texts(self.b)[1:]), (('one', 'N'), ('two', '')))
        _, x = self.paste(f'Line ID\tAdditional comments\n{self.a}\tmore', mode='append'); self.op('notes-apply', proof=x['proof']); self.assertEqual(self.texts(self.a)[1], 'one | more')
        _, x = self.paste(f'Line ID\tAdditional comments\n{self.a}\tother\n{self.c}\tother', mode='fill'); self.assertEqual((x['lines'], x['same']), (1, 1))
        dest = self.home / 'T.xlsx'; self.picks(dest); self.op('notes-template', sub='M164')
        w = load_workbook(dest); ws = w['Annotations']; head = [c.value for c in ws[1]]; row = {h: c.value for h, c in zip(head, ws[2])}
        self.assertEqual((row['Current additional comments'], row['Current additional notes'], row['Additional comments']), ('one | more', 'N', None))
        ws.cell(2, head.index('Additional comments') + 1).value = '[CLEAR]'; ws.cell(2, head.index('Additional notes') + 1).value = 'New'; ws.cell(2, head.index('Order code') + 1).value = 'Q1'; w.save(dest); w.close()
        r = self.op('notes-file'); x = self.op('notes-check', columns=json.dumps(r['columns']), mode='replace'); self.assertEqual((x['lines'], x['problems']), (1, 0)); self.op('notes-apply', proof=x['proof'])
        self.assertEqual(self.texts(self.a)[1:], ('', 'New')); self.assertEqual(self.op('annotation-read', uid=self.a)['order'], 'Q1')

    def test_in_lists_and_every_download(self):
        self.put(self.a, 'Asked GPS', 'January'); self.put(self.b, 'Second'); self.save("UPDATE item SET state='offset',reco_group='G' WHERE line_uid=?", self.b)
        r = self.op('pool-list', pending='0', sub='', page=0, size=25); self.assertEqual(r['extra'], [['Asked GPS', 'January'], ['', '']])
        away = tempfile.TemporaryDirectory(); self.addCleanup(away.cleanup); dest = Path(away.name) / 'x.xlsx'; self.picks(dest)
        def rows(sheet):
            w = load_workbook(dest, read_only=True); out = list(w[sheet].iter_rows(values_only=True)); w.close(); out = out[1:] if sheet == 'Exception Pool' else out; at = [out[0].index(h) for h in more_notes.NAMES]; doc = out[0].index('Line ID')
            return {x[doc]: tuple(x[i] or '' for i in at) for x in out[1:] if x[doc] in (self.a, self.b, self.c)}
        self.op('export-pool'); self.assertEqual(rows('Exception Pool'), {self.a: ('Asked GPS', 'January'), self.c: ('', '')})
        self.op('report-export', kind='report', view='ageing'); self.assertEqual(rows('Open Items')[self.a], ('Asked GPS', 'January'))
        self.op('period-export', period=MONTH); self.assertEqual(rows('Pool transactions')[self.b], ('Second', ''))
        self.op('month-lines-export', first=MONTH, last=MONTH); self.assertEqual(rows('Lines')[self.a], ('Asked GPS', 'January'))
        r = self.op('custom-run', definition=json.dumps(dict(model='exception', rows=['doc', 'additional_comments'], values=[dict(field='_rows', op='count')], filters=[dict(field='additional_notes', op='equals', value='January')])))
        self.assertEqual([list(x)[:2] for x in r['rows']], [['2858000001', 'Asked GPS']])
        self.op('lookup-paste', text='Doc\n2858000002')
        r = self.op('lookup-run', definition=json.dumps(dict(table='offset', columns=['doc', 'additional_comments'], rules=[[dict(field='doc', how='exact', input='Doc')]]))); self.assertIn('Second', json.dumps(r))

    def test_closed_lines_in_files_and_splits_keep_them(self):
        d, f = self.item('2858000009', '7.00'), self.item('2858000009', '-7.00'); self.put(d, 'Kept', 'too'); self.op('reco-generate', sub='M164', tolerance='0', mode='no-line')
        import closed
        with closing(pool.db(self.home)) as c, c:
            c.execute('BEGIN IMMEDIATE'); closed.sweep(c, self.home, least=1) if 'least' in closed.sweep.__code__.co_varnames else closed.sweep(c, self.home)
        dest = self.home / 'o.xlsx'; self.picks(dest); self.op('export-offsets')
        w = load_workbook(dest, read_only=True); out = list(w['Offset Items'].iter_rows(values_only=True)); w.close(); at = out[0].index('Additional comments')
        self.assertEqual({r[at] for r in out[1:]}, {'Kept', None})
        self.put(self.a, 'Whole'); r = split.split(self.home, self.a, [dict(doc='2858000001', aed='4'), dict(doc='2858000001', aed='6')], 'x', 'me')
        self.assertEqual([self.texts(u)[1] for u in r['parts']], ['Whole', 'Whole'])
        split.undo(self.home, r['parts'][0], 'x', 'me'); self.assertEqual(self.sql("SELECT count(*) FROM line_more WHERE comment2='Whole'"), [(1,)]); self.assertEqual(self.texts(self.a)[1], 'Whole')

    def test_a_report_saved_before_there_were_these_columns(self):
        import dated, datastore
        self.put(self.a, 'Now'); r = self.op('dated-save', day='2026-09-30'); got = self.op('dated-read', id=r['id'], view='lines'); self.assertEqual([list(x)[-2:] for x in got['rows'] if x[0] == self.a], [['Now', '']])
        path = next((self.home / 'saved-reports').glob('*.parquet')); names = ', '.join(k for k, _ in dated.COLUMNS[:-2])
        with closing(datastore.duck()) as db:
            db.execute(f"COPY (SELECT {names} FROM read_parquet('{path}')) TO '{self.home / 'old.parquet'}' (FORMAT PARQUET)")
        path.write_bytes((self.home / 'old.parquet').read_bytes()); files = json.loads(self.sql('SELECT files FROM report_copy')[0][0]); files[0][2] = path.stat().st_size
        self.save('UPDATE report_copy SET files=?', json.dumps(files))
        got = self.op('dated-read', id=r['id'], view='lines'); self.assertEqual([list(x)[-3:] for x in got['rows'] if x[0] == self.a], [['open', '', '']])
        self.picks(self.home / 'd.xlsx'); self.op('dated-export', id=r['id']); self.op('dated-compare', then=r['id'], now='now')


class NewRemarks(App):
    def setUp(self):
        super().setUp()
        self.scope('M164'); self.a, self.b, self.c = (self.item(f'285800000{n}', '10.00') for n in (1, 2, 3))

    def check(self, text):
        r = self.op('notes-paste', text=text)
        return self.op('notes-check', columns=json.dumps(r['columns']), mode='replace')

    def test_added_while_loading_and_linked(self):
        x = self.check('Document\tFinal remarks\n2858000001\tWith the  bank\n2858000002\tWith the bank\n2858000003\tReviewed and cleared in Nov')
        self.assertEqual((x['lines'], x['problems'], x['new_remarks']), (1, 2, [['With the bank', 2]]))
        self.refused('only its new final remarks', 'notes-remarks', remarks=json.dumps([['Another', 'OPEN']]))
        self.refused('one of the five', 'notes-remarks', remarks=json.dumps([['With the bank', 'Mine']]))
        self.assertEqual(self.op('notes-remarks', remarks=json.dumps([['With the bank', 'OPEN']]))['added'], 1)
        x = self.op('notes-check', columns=json.dumps(dict(doc=0, remarks=1)), mode='replace'); self.assertEqual((x['lines'], x['problems'], x['new_remarks']), (3, 0, []))
        self.op('notes-apply', proof=x['proof'])
        self.assertEqual(self.sql('SELECT remarks FROM item ORDER BY id'), [('With the bank',), ('With the bank',), ('Reviewed and cleared in Nov',)])
        self.assertEqual(self.op('pool-list', pending='0', sub='M164', page=0, size=25)['reviews'], [review.KINDS['OPEN'], review.KINDS['OPEN'], review.KINDS['NEXT']])
        self.assertIn('Final remarks', [r[1] for r in accounts.read(self.home)['history']])

    def test_without_a_check_there_is_nothing_to_add(self):
        self.refused('Check the list first', 'notes-remarks', remarks=json.dumps([['With the bank', 'OPEN']]))


if __name__ == '__main__':
    import unittest
    unittest.main()
