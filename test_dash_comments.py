"""The Dashboard: the comments under a final remark, and the day the ages are counted at."""
import unittest
from contextlib import closing
from datetime import date, timedelta
from unittest.mock import patch

from openpyxl import load_workbook

import dash_items
import dashboard
import offsets
import reports
import switches
import years
from testkit import App, Home

TODAY = date(2026, 12, 15)


class Now(date):
    @classmethod
    def today(cls):
        return cls(TODAY.year, TODAY.month, TODAY.day)


class Figures(Home):
    def setUp(self):
        super().setUp()
        self.scope('M164')
        p = patch.object(years, 'date', Now); p.start(); self.addCleanup(p.stop)
        rows = [('01', '10.00', 'With the bank', 'mail sent', '2026-11', '11/20/2026'), ('02', '20.00', 'With the bank', 'mail sent', '2026-08', '08/15/2026'), ('03', '-5.00', 'With the bank', '', '2026-12', '12/02/2026'), ('04', '7.00', '', 'who knows', '2026-01', '01/10/2026'), ('05', '3.00', 'Disputed', 'mail\nsent', '2026-11', '11/05/2026')]
        for n, aed, remark, comment, period, gl in rows:
            uid = self.item('28580000' + n, aed, period=period)
            with closing(offsets.connect(self.home)) as c, c: c.execute('UPDATE item SET remarks=?,comment=?,gl_date=? WHERE line_uid=?', (remark, comment, gl, uid))

    def on(self):
        switches.save(self.home, 'dash-comments', '1', 'boss')

    def read(self, kind, **q):
        return dashboard.read(self.home, dict(q, kind=kind))

    def test_the_comments_of_a_remark(self):
        self.assertFalse(self.read('remarks')['comments'])
        with self.assertRaisesRegex(ValueError, 'not shown'):
            dashboard.comments(self.home, dict(kind='remarks', remark='With the bank'))
        self.on(); d = self.read('remarks', by='line'); self.assertEqual((d['comments'], self.read('months')['comments']), (True, False))
        r = dashboard.comments(self.home, dict(kind='remarks', by='line', remark='With the bank'))['rows']; self.assertEqual(r, [['mail sent', {'debit': [2, '30.00']}, dict(comment='mail sent')], ['(Blank)', {'debit': [1, '-5.00']}, dict(comment='(Blank)')]])
        self.assertEqual([x[0] for x in dashboard.comments(self.home, dict(kind='remarks', remark='(Blank)'))['rows']], ['who knows']); self.assertEqual(dashboard.comments(self.home, dict(kind='remarks', remark='Disputed'))['rows'][0][0], 'mail sent')
        whole = {x[0]: x[1]['debit'] for x in d['rows']}; self.assertEqual(whole['With the bank'], [3, '25.00'])
        ages = dashboard.comments(self.home, dict(kind='remark_age', by='line', remark='With the bank', asat='today')); at = ages['ages'].index('3-6 months'); self.assertEqual({x[0]: x[1][at] for x in ages['rows']}, {'mail sent': [1, '20.00'], '(Blank)': [0, '0.00']})

    def test_the_items_behind_a_comment(self):
        self.on(); q = dict(by='line', remark='With the bank')
        self.assertEqual([x[0] for x in dash_items.items(self.home, dict(q, comment='mail sent'))['rows']], ['2858000002', '2858000001']); self.assertEqual(dash_items.items(self.home, dict(q, comment='(Blank)'))['total'], 1)
        self.assertEqual(dash_items.items(self.home, dict(q, comment='All others', but=['mail sent']))['total'], 1); self.assertEqual(dash_items.items(self.home, dict(by='line', review='REVIEW', remark='All others', but=['Disputed']))['total'] >= 0, True)

    def test_the_day_of_the_ages(self):
        with closing(offsets.connect(self.home)) as c:
            self.assertEqual([years.age_day(c, x).isoformat() for x in ('', 'month', 'today', '2026-10-31')], ['2026-11-30', '2026-11-30', '2026-12-15', '2026-10-31'])
            for bad in ('2027-01-01', 'x', '1999-01-01', '2026-13-01'):
                with self.assertRaisesRegex(ValueError, 'Choose the end of the previous month'): years.age_day(c, bad)
        ages = lambda **q: {x[0]: x[1]['debit'][0] for x in self.read('ageing', by='line', **q)['rows'] if x[1].get('debit', [0])[0]}
        self.assertEqual(ages(), {'Up to 1 month': 2, 'Over 3 to 6 months': 1, 'Over 6 to 12 months': 1, 'Future date': 1}); self.assertEqual(ages(asat='today'), {'Up to 1 month': 2, 'Over 1 to 2 months': 1, 'Over 3 to 6 months': 1, 'Over 6 to 12 months': 1})
        d = self.read('ageing'); self.assertEqual((d['today'], d['asat']), ('2026-11-30', ['2026-11-30', '2026-12-15'])); self.assertEqual(dash_items.items(self.home, dict(by='line', age='Future date'))['total'], 1); self.assertEqual(dash_items.items(self.home, dict(by='line', age='Future date', asat='today'))['total'], 0)

    def test_the_report_counts_from_the_same_day(self):
        self.assertEqual([reports.summary(self.home, 'M164', at=x)['day'] for x in ('', 'today', '2026-09-30')], ['2026-11-30', '2026-12-15', '2026-09-30'])
        reports.export(self.home, 'report', 'M164', '', self.home / 'r.xlsx', view='ageing', at='today'); w = load_workbook(self.home / 'r.xlsx'); self.assertIn('2026-12-15', [str(c.value) for ws in w for row in ws.iter_rows(max_row=20) for c in row])

    def test_the_excel_file_has_the_comments(self):
        dashboard.export(self.home, dict(kind='remarks'), self.home / 'a.xlsx'); self.assertNotIn('By comment', load_workbook(self.home / 'a.xlsx').sheetnames); self.on()
        dashboard.export(self.home, dict(kind='remarks', by='line'), self.home / 'b.xlsx'); w = load_workbook(self.home / 'b.xlsx')['By comment']; self.assertIn(('With the bank', 'mail sent', 2, 30), [tuple(c.value for c in r) for r in w.iter_rows(min_row=2)])


class Screen(App):
    def test_through_the_app(self):
        self.scope('M164'); self.item('2858000001', '5.00'); self.refused('not shown', 'dashboard-comments', kind='remarks', remark='(Blank)'); self.assertIn('dash-comments', self.op('switch-list')['names']); self.op('switch-save', name='dash-comments', active='1')
        self.assertEqual(self.op('dashboard-comments', kind='remarks', remark='(Blank)')['rows'][0][0], '(Blank)'); last = date.today().replace(day=1) - timedelta(days=1); self.assertEqual((self.op('report-summary')['day'], self.op('report-summary', age_day='today')['day']), (last.isoformat(), date.today().isoformat()))


if __name__ == '__main__':
    unittest.main()
