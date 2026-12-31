"""The OF GL Date: the same in Python, SQLite and DuckDB, on every list and in every workbook, and where it comes from."""
import io
import json
import os
import random
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
from openpyxl import Workbook, load_workbook

import close_tools
import closed
import dated
import generation as g
import gl_dates as gd
import inputs
import lookup
import of_gap
import offsets
import opening_control
import opening_workbook as ow
import operations
import pool
import receivables
import report_builder
import report_style
import reports
import split
import view360
import workspace
from testkit import MONTH, Home

T = lambda n: f'{2858000000 + n}'
TODAY = date.today().isoformat()


class Shown(unittest.TestCase):
    WAYS = (('09/18/2026', '09/18/26'), ('2026-09-18', '09/18/26'), ('2026-09-18 00:00:00', '09/18/26'), ('09/18/2026 00:00', '09/18/26'), ('18-SEP-26', '09/18/26'), ('18-Sep-2026', '09/18/26'), ('9/8/2026', '09/08/26'), ('9/18/26', '09/18/26'),
            ('09/18/26', '09/18/26'), ('09/18/2026, 09/20/2026', '09/18/26, 09/20/26'), ('12/20/2020, 12/31/2025', '12/20/20, 12/31/25'), ('not known', 'not known'), ('18-XXX-26', '18-XXX-26'), ('', '09/30/26'), (None, '09/30/26'))

    def both(self, rows):
        """What SQLite and DuckDB make of (GL date, period)."""
        c = sqlite3.connect(':memory:'); self.addCleanup(c.close); d = duckdb.connect(); self.addCleanup(d.close); out = []
        for run in (c, d):
            run.execute('CREATE TABLE t(n INTEGER,gl_date VARCHAR,period VARCHAR)'); run.executemany('INSERT INTO t VALUES(?,?,?)', [(n, *r) for n, r in enumerate(rows)])
            out.append([r[0] for r in run.execute(f"SELECT {gd.sql('t.')} FROM t ORDER BY n").fetchall()])
        return c, d, out

    def test_every_way_a_date_is_written(self):
        rows = [(gl, '2026-09') for gl, _ in self.WAYS]; want = [w for _, w in self.WAYS]
        self.assertEqual([gd.text(*r) for r in rows], want); _, _, (lite, duck) = self.both(rows); self.assertEqual((lite, duck), (want, want))

    def test_the_last_day_of_every_month(self):
        months = [f'{y}-{m:02d}' for y in range(2019, 2045) for m in range(1, 13)]; want = [((date(int(p[:4]) + (p[5:] == '12'), int(p[5:]) % 12 + 1, 1)) - timedelta(1)).strftime('%m/%d/%y') for p in months]
        self.assertEqual([gd.text('', p) for p in months], want); _, _, found = self.both([('', p) for p in months]); self.assertEqual(found, [want, want]); self.assertEqual([gd.text('', p) for p in ('', None, 'x', '2026-13')], [''] * 4)

    def test_numbers_for_excel(self):
        rnd = random.Random(4); days = [date(2019, 1, 1) + timedelta(rnd.randrange(9000)) for _ in range(500)]; shown = [d.strftime('%m/%d/%y') for d in days] + ['02/30/26', '13/01/26', '09/18/26, 09/19/26', 'x', '']
        want = [(d - date(1899, 12, 30)).days for d in days] + [None] * 5; self.assertEqual([gd.serial(s) for s in shown], want); c, d, _ = self.both([(s, '') for s in shown]); gd.functions(c)
        for run, duck in ((c, False), (d, True)):
            self.assertEqual([r[0] for r in run.execute(f"SELECT {gd.number('gl_date', duck)} FROM t ORDER BY n").fetchall()], want)
            self.assertEqual([r[0] for r in run.execute(f"SELECT {gd.sortable('gl_date')} FROM t ORDER BY n LIMIT 500").fetchall()], [x.isoformat() for x in days])

    def test_what_is_entered_and_looked_for(self):
        self.assertEqual([gd.stored(x) for x in ('09/18/26', '9/8/2026', '18-SEP-26', '2026-09-18', '09/18/2026', ' x ', None, '02/30/26')], ['09/18/2026', '09/08/2026', '09/18/2026', '2026-09-18', '09/18/2026', 'x', '', '02/30/26'])
        self.assertEqual([gd.sought(x) for x in ('09/18/2026', '2026-09-18', '09/18', '/26')], ['09/18/26', '09/18/26', '09/18', '/26']); self.assertEqual(gd.sought('9/18/26', True), '2026-09-18')
        self.assertEqual((gd.latest({'09/30/2026', '09/02/2026', 'x'}), gd.latest(()), gd.latest({'x'})), ('09/30/2026', '', '')); self.assertIsNone(gd.parse('09/18/2026, 09/20/2026'))



class FromOF(Home):
    """Exch docs-IT: the Feeder Ref No. of OF is EXCFTNNUM and EXCFINYER of the Exchange IT file."""
    HEAD = (*g.AUX['Exchange IT'], 'EXCFTNNUM', 'EXCFINYER')

    def file(self, *rows, head=HEAD):
        w = Workbook(); w.active.append(head)
        for r in rows:
            w.active.append(r)
        out = io.BytesIO(); w.save(out); return self.put('Exchange IT', MONTH, out.getvalue(), '.xlsx')

    def booked(self, *some):
        """OF with a RAPID posting for each (Feeder Ref No., amount, GL date), and SLP with its PGE Invoice line."""
        self.table('OF', MONTH, [self.of('RAPID', aed, feeder=ref) | {'GL Date': gl} for ref, aed, gl in some])
        self.table('SLP', MONTH, [self.slp(ref[:6], aed, '', source='PGE Invoice') | {'Fin. Year': f'{ref[6:8]}-{ref[8:]}'} for ref, aed, _ in some])

    def line(self, doc, amount, ref, year='26-27', kind='S'):
        return (kind, doc, amount, '17029-164', date(2026, 9, 5), ref, year)

    def test_the_reference_and_its_year(self):
        for given, want in (((415119, '26-27'), '4151192627'), (('415119', '26-27'), '4151192627'), ((10109, '26-27'), '0101092627'), (('010109', '26/27'), '0101092627'), ((415119.0, 2627.0), '4151192627'), (('415119', '2026-2027'), '4151192627'),
                            (('415119', '2026-27'), '4151192627'), (('415119', None), ''), ((None, '26-27'), ''), (('4151190', '26-27'), ''), (('A15119', '26-27'), '')):
            self.assertEqual(g.feeder_ref(*given), want, given)

    def test_a_line_gets_the_date_of_its_posting(self):
        self.booked(('4151192627', '10', '09/11/2026'), ('0101092627', '20', '09/12/2026'), ('4151202627', '30', '09/13/2026'), ('4151212627', '5', '09/14/2026'), ('4151212627', '2', '09/16/2026'), ('4151222526', '4', '09/17/2026'))
        self.file(self.line(T(1), 10, 415119), self.line(T(2), 20, 10109), self.line(T(3), -30, '415120', '2026-2027', 'R'), self.line(T(4), 7, '415121'), self.line(T(5), 4, '415122', '25-26'))
        r = self.generate(); self.assertEqual([float(x or 0) for x in r['summary'][0][5:8]], [71.0, 71.0, 0.0], r['issues'])
        got = {x[4]: x[15] for x in r['detail'] if x[3] == 'Exch docs-IT'}; want = {T(1): '09/11/26', T(2): '09/12/26', T(3): '09/13/26', T(4): '09/16/26', T(5): '09/17/26'}  # of two days the later one
        self.assertEqual(got, want)
        self.scope('M164', last='2026-08'); pool.release(self.home, r['run'], 'M164', MONTH, '71')
        self.assertEqual(dict(self.sql("SELECT doc,gl_date FROM item WHERE branch='Exch docs-IT'"))[T(1)], '09/11/2026')  # as OF has it
        shown = pool.list_rows(self.home, 'M164', pending=False); self.assertEqual({x[4]: x[-1] for x in shown['rows']}, want)

    def test_without_the_year_and_without_a_posting(self):
        self.booked(('4151192627', '10', '09/11/2026'), ('4151202627', '6', '09/13/2026'))
        self.file((*self.line(T(1), 10, 415119)[:6],), (*self.line(T(2), 6, 999999)[:6],), head=self.HEAD[:6]); r = self.generate(); got = {x[4]: x[15] for x in r['detail'] if x[3] == 'Exch docs-IT'}
        self.assertEqual(got, {T(1): '09/11/26', T(2): '09/30/26'})  # nothing of OF has 999999: the last day of the month

    def test_the_same_from_either_store(self):
        out = []
        for store in ('sqlite', 'parquet'):
            before = os.environ.get(inputs.SETTING); os.environ[inputs.SETTING] = store
            try:
                if not out:
                    self.booked(('4151192627', '10', '09/11/2026'), ('0101092627', '20', '09/12/2026')); self.file(self.line(T(1), 10, 415119), self.line(T(2), 20, '010109'))
                out.append(self.generate()['detail'])
            finally:
                os.environ.pop(inputs.SETTING) if before is None else os.environ.__setitem__(inputs.SETTING, before)
        self.assertEqual(out[0], out[1]); self.assertEqual([x[15] for x in out[0]], ['09/11/26', '09/12/26'])


class Everywhere(Home):
    """Lines without a date count as of the last day of their month, on every list and in every workbook."""
    def setUp(self):
        super().setUp(); self.scope('M164'); self.a, self.b, self.c = self.item(T(1), '10'), self.item(T(2), '20', period='2026-02'), self.item(T(3), '-20', period='2026-04')
        self.save("UPDATE item SET gl_date='' WHERE line_uid IN (?,?)", self.b, self.c); self.want = {self.a: '09/18/26', self.b: '02/28/26', self.c: '04/30/26'}

    def book(self, name='x.xlsx'):
        w = load_workbook(self.home / name); self.addCleanup(w.close); return w

    def dates(self, ws, key='Line ID', head='OF GL Date'):
        """{Line ID: date} of a sheet, whose cells are dates of Excel that show MM/DD/YY."""
        rows = list(ws.values); rows = rows[1:] if head not in rows[0] else rows; at, uid = rows[0].index(head), rows[0].index(key); self.assertEqual({c.number_format for c, in ws.iter_rows(min_row=2, min_col=at + 1, max_col=at + 1) if isinstance(c.value, datetime)}, {gd.FORMAT})
        return {r[uid]: r[at].strftime('%m/%d/%y') for r in rows[1:] if r[uid]}

    def test_the_lists(self):
        r = pool.list_rows(self.home, 'M164', pending=False); self.assertEqual({x[12]: x[-1] for x in r['rows']}, self.want)
        r = operations.search(self.home, dict(sub='M164')); at = r['keys'].index('gl'); self.assertEqual({x[0]: x[at] for x in r['rows']}, self.want)
        found = lambda text: [x[0] for x in operations.search(self.home, dict(sub='M164', gl=text))['rows']]; self.assertEqual([found(x) for x in ('09/18/26', '09/18/2026', '2026-02-28', '/28/', '04/')], [[self.a], [self.a], [self.b], [self.b], [self.c]])

    def test_the_workbooks(self):
        out = self.home / 'x.xlsx'; offsets.export_data(self.home, 'pool', 'M164', '', out); self.assertEqual(self.dates(self.book()['Exception Pool']), self.want)
        with closing(offsets.connect(self.home)) as c, c:
            rows = list(reports.open_lines(c, 'M164', date(2026, 12, 29))); self.assertEqual({r[0]: r[5:8] for r in rows}, {self.a: ('09/18/26', '09/18/26', 'GL date'), self.b: ('02/28/26', '02/28/26', 'Period end'), self.c: ('04/30/26', '04/30/26', 'Period end')})
            with report_style.Book(out, 'Open') as b:
                b.sheet('Quick', reports.OPEN_HEAD, reports.open_cells(c, 'M164', date(2026, 12, 29)), money=[9]); b.sheet('Slow', reports.OPEN_HEAD, rows, money=[9])
        w = self.book(); self.assertEqual([self.dates(w[n]) for n in ('Quick', 'Slow')], [self.want] * 2); self.assertEqual([self.dates(w[n], head='Age basis date') for n in ('Quick', 'Slow')], [self.want] * 2)

    def test_many_lines_are_written_by_the_database(self):
        """More lines than Python looks at one by one, of every kind, against what the module says of each."""
        rnd = random.Random(2); kinds = ('', '09/18/2026', '2026-07-04', '18-SEP-26', '09/18/2026, 09/19/2026', 'unknown', '02/30/2026')
        with closing(pool.db(self.home)) as c, c:
            for k in range(700):
                pool.insert(c, 'M164', f'2026-{rnd.randrange(1, 10):02d}', 'SLP', T(100 + k), '', '', 'AED', '1', '1.00', 'x', k, 'open', gl_date=rnd.choice(kinds))
        offsets.export_data(self.home, 'pool', 'M164', '', self.home / 'x.xlsx'); rows = list(self.book()['Exception Pool'].values)[1:]; at, uid = rows[0].index('OF GL Date'), rows[0].index('Line ID')
        want = {u: gd.text(gl, p) for u, gl, p in self.sql('SELECT line_uid,gl_date,period FROM item')}; self.assertEqual({r[uid]: r[at].strftime('%m/%d/%y') if isinstance(r[at], datetime) else r[at] for r in rows[1:]}, want)
        self.assertEqual({type(r[at]).__name__ for r in rows[1:]}, {'datetime', 'str'}); self.assertEqual({r[at] for r in rows[1:] if isinstance(r[at], str)}, {'09/18/26, 09/19/26', 'unknown', '02/30/26'})

    def test_cleared_lines_in_the_database_and_in_files(self):
        seen = operations.check(self.home, 'M164', [self.b, self.c]); operations.check(self.home, 'M164', [self.b, self.c], token=seen['proof'], reason='x'); some = {k: self.want[k] for k in (self.b, self.c)}
        for packed in (False, True):
            if packed:
                with closing(offsets.connect(self.home)) as c, c:
                    c.execute('BEGIN IMMEDIATE'); closed.sweep(c, self.home, 1)
                self.assertEqual(self.sql("SELECT count(*) FROM main.item WHERE state='offset'"), [(0,)])
            offsets.export_data(self.home, 'offsets', 'M164', '', self.home / 'x.xlsx'); self.assertEqual(self.dates(self.book()['Offset Items']), some, packed)
            r = report_builder.execute(self.home, json.dumps(dict(model='offset', rows=['line_uid', 'gl_date'], values=[], filters=[]))); self.assertEqual({x[0]: x[1] for x in r['rows']}, some, packed)
            r = lookup.run(self.home, dict(headers=['Day'], rows=[['2026-02-28']], name='x'), json.dumps(dict(table='offset', rules=[[dict(field='gl_date', how='same', input='Day')]], columns=['line_uid', 'gl_date']))); self.assertEqual([x[-2:] for x in r['rows']], [[self.b, '02/28/26']], packed)
            r = close_tools.transactions(self.home, '2026-02', 'M164'); self.assertEqual([x[r['headers'].index('OF GL Date')] for x in r['rows']], ['02/28/26'], packed)

    def test_custom_reports_and_lookups_by_date(self):
        ask = lambda op, value: sorted(x[0] for x in report_builder.execute(self.home, json.dumps(dict(model='exception', rows=['line_uid', 'gl_date'], values=[], filters=[dict(field='gl_date', op=op, value=value)])))['rows'])
        self.assertEqual([ask('equals', '09/18/2026'), ask('equals', '02/28/26'), ask('from', '2026-04-01'), ask('to', '04/30/2026'), ask('contains', '/30/')], [[self.a], [self.b], sorted([self.a, self.c]), sorted([self.b, self.c]), [self.c]])
        report_builder.execute(self.home, json.dumps(dict(model='exception', rows=['line_uid', 'gl_date'], values=[], filters=[])), self.home / 'x.xlsx'); w = self.book(); ws = next(w[n] for n in w.sheetnames if 'gl_date' in [c.value for c in w[n][1]] or 'OF GL Date' in [c.value for c in w[n][1]])
        heads = [c.value for c in ws[1]]; self.assertEqual({r[0]: r[1].strftime('%m/%d/%y') for r in list(ws.values)[1:]}, self.want, heads)

    def test_document_360(self):
        for uid, doc in ((self.a, T(1)), (self.b, T(2))):
            r = view360.collect(self.home, doc); s, = [x for x in r['sections'] if x['key'] == 'open']; at = s['headers'].index('OF GL Date'); self.assertEqual({x[s['headers'].index('Line ID')]: x[at] for x in s['rows']}[uid], self.want[uid])
        self.assertEqual({r[0] for r in self.sql('SELECT gl_date FROM item')}, {'09/18/2026', ''})  # what is stored stays

    def test_a_saved_report_of_an_earlier_version(self):
        ident = dated.save(self.home, dict(day='2026-12-29'), 'me'); ident = ident['id'] if isinstance(ident, dict) else ident; temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        r = dated.read(self.home, dict(id=ident, view='lines'), Path(temp.name)); self.assertEqual({x[0]: tuple(x[5:7]) for x in r['rows']}, {u: (d, d) for u, d in self.want.items()})
        d = duckdb.connect(); self.addCleanup(d.close)  # one of before has the dates as they were stored
        d.execute("CREATE TABLE t AS SELECT * FROM (VALUES ('09/18/2026','2026-09-18','2026-09'),('','2026-02-28','2026-02')) v(gl,basis,period)")
        self.assertEqual(d.execute(f"SELECT {gd.sql(gl='gl')},{gd.sql(gl='basis', period=chr(39) * 2)} FROM t").fetchall(), [('09/18/26', '09/18/26'), ('02/28/26', '02/28/26')])

    def test_what_waits_for_its_documents(self):
        self.item('', '5', state='pending', branch='Receivables', inv='7001', tag='', period='2026-06'); self.save("UPDATE item SET gl_date='' WHERE state='pending'"); r = pool.list_rows(self.home, 'M164', pending=True); self.assertEqual([x[-1] for x in r['rows']], ['06/30/26'])
        receivables.export(self.home, dict(sub='M164'), self.home / 'x.xlsx'); self.assertEqual(list(self.dates(self.book()['Fully pending']).values()), ['06/30/26'])

    def test_ages_stay_as_they_were(self):
        for gl, p in (('', '2026-02'), ('09/18/2026', '2026-01'), ('2026-09-18', '2026-01'), ('x', '2026-02'), ('09/18/2026, 09/19/2026', '2026-09')):
            basis, fallback = reports.age_date(gl, p); self.assertEqual((basis, fallback), (date(2026, 9, 18), False) if '09-18' in gl or gl == '09/18/2026' else (gd.last_day(p), True), gl)


class Impact(Home):
    """Exchange Impact: of a release as of the last day of its month, of a reconciliation as of its date."""
    def impact(self):
        return self.sql("SELECT filename,gl_date FROM item WHERE branch='Exchange Impact' ORDER BY id")

    def test_of_a_release(self):
        self.table('OF', MONTH, [self.of('RAPID', '20.05', feeder='0101012627')]); self.exchange(); self.table('SLP', MONTH, [self.slp('010101', '20', T(1), entered='20.05')]); r = self.generate(); self.assertEqual(r['summary'][0][2], 'VARIANCE REVIEW', r['issues'])
        self.scope('M164', last='2026-08'); pool.release(self.home, r['run'], 'M164', MONTH, '20.05', 'exchange', 'Reviewed'); (name, day), = self.impact(); self.assertEqual((name[:16], day), ('Monthly variance', '2026-09-30'))
        shown = pool.list_rows(self.home, 'M164', pending=False)['rows']; self.assertEqual([x[-1] for x in shown if x[3] == 'Exchange Impact'], ['09/30/26'])

    def test_of_a_reconciliation(self):
        self.scope('M164'); self.item(T(1), '10.00'); self.item(T(1), '-9.99', branch='CCD'); offsets.generate(self.home, 'M164', '0.01', 'exchange'); self.assertEqual([d for _, d in self.impact()], [TODAY])

    def test_of_manual_reconciliations_posted_together(self):
        """As of the last of them, not of the day somebody posts the line."""
        self.scope('M164'); codes = []
        for n, v in ((1, '-9.99'), (2, '-9.98')):
            uids = [self.item(T(n), '10.00'), self.item(T(n), v)]; seen = operations.check(self.home, 'M164', uids, tol='0.05'); codes.append(operations.check(self.home, 'M164', uids, token=seen['proof'], reason='x', tol='0.05')['code'])
        for code, day in zip(codes, ('2026-10-02', '2026-10-05')):
            self.save('UPDATE offset_batch SET day=? WHERE id=?', day, code)
        operations.post_impacts(self.home, 'M164', None, 'x'); (name, day), = self.impact(); self.assertEqual((name[:13], day), ('Manual impact', '2026-10-05'))

    def test_of_the_difference_with_of(self):
        self.scope('M164'); self.item(T(1), '10.00'); self.save("UPDATE scope SET balance='10.05'"); r = of_gap.read(self.home, 'M164'); of_gap.post(self.home, 'M164', ['unexplained'], 'x', 'me', admin=True, proof=r['proof']); self.assertEqual(self.impact(), [('Difference with OF', '2026-09-30')])


class Entered(Home):
    def test_an_opening_there_and_back(self):
        """The workbook of an opening shows MM/DD/YY, and comes back as the same dates; a line without one stays without."""
        rows = [(T(1), '', '', 'AED', '1', '5', 'SLP', '09/18/26', 'Sale', '', '', ''), (T(2), '', '', 'AED', '1', '6', 'SLP', '2026-08-04', 'Sale', '', '', ''), (T(3), '', '', 'AED', '1', '7', 'SLP', '', 'Sale', '', '', '')]
        ow.save(self.home / 'o.xlsx', dict(sub='M164', period='2026-08', closing='18'), rows); pool.opening(self.home, 'M164', '2026-08', '18', self.home / 'o.xlsx', ow.digest(self.home / 'o.xlsx')); kept = 'SELECT doc,gl_date FROM item ORDER BY doc'
        self.assertEqual(self.sql(kept), [(T(1), '09/18/2026'), (T(2), '2026-08-04'), (T(3), '')]); opening_control.template(self.home, 'M164', self.home / 'a.xlsx')
        with ow.read(self.home / 'a.xlsx') as (_, some):
            self.assertEqual([r[7] for _, r in some], ['09/18/26', '08/04/26', ''])
        with closing(workspace.connect(self.home, workspace.account())):
            pass  # who may do it
        done = opening_control.amend(self.home, self.home / 'a.xlsx', 'me'); opening_control.amend(self.home, self.home / 'a.xlsx', workspace.account(), True, 'x', done['sha']); self.assertEqual([gd.text(d) for _, d in self.sql(kept)], ['09/18/26', '08/04/26', ''])
        self.assertEqual([x[-1] for x in pool.list_rows(self.home, 'M164', pending=False)['rows']], ['09/18/26', '08/04/26', '08/31/26'])

    def test_a_split_keeps_it(self):
        self.scope('M164'); a = self.item(T(1), '10', period='2026-05'); self.save("UPDATE item SET gl_date=''"); split.split(self.home, a, [dict(aed='4'), dict(aed='6')], 'x', 'me'); self.assertEqual([x[-1] for x in pool.list_rows(self.home, 'M164', pending=False)['rows']], ['05/31/26'] * 2)


if __name__ == '__main__':
    unittest.main()
