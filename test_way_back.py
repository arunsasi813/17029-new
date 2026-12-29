"""An Excel file the app saved, opened in Excel, saved there and loaded again: the document numbers are the same ones."""
import re
import zipfile

from openpyxl import load_workbook

import lookup
import manual_month as mm
import notes
import offsets
import opening_workbook as ow
import registers
import report_style
import tickets
from testkit import MONTH, Home

A, B = '1762858000001', '1762858000002'  # 13 digits, which Excel can keep as 1.762858000001E12


class WayBack(Home):
    def setUp(self):
        super().setUp(); self.addCleanup(report_style.numbers, 'documents'); self.path = self.home / 'a.xlsx'

    def excel(self):
        """Store long whole numbers of the file as Excel can do it: 1.762858000001E+12. Returns how many there were."""
        parts, n = {}, 0
        with zipfile.ZipFile(self.path) as z:
            for name in z.namelist():
                data = z.read(name)
                if name.startswith('xl/worksheets/'):
                    text, some = re.subn(r'<v>([1-9])(\d{9,14})</v>', lambda m: f'<v>{m[1]}.{m[2]}E+{len(m[2])}</v>', data.decode()); data, n = text.encode(), n + some
                parts[name] = data
        with zipfile.ZipFile(self.path, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, data in parts.items():
                z.writestr(name, data)
        return n

    def each(self, make):
        """make(change, number) with the numbers as text, as numbers, and as numbers that went through Excel."""
        for key, saved in (('off', False), ('documents', False), ('documents', True)):
            report_style.numbers(key)
            with self.subTest(key=key, saved=saved):
                make(lambda: self.assertGreater(self.excel(), 0) if saved else None, str if key == 'off' else int)

    def test_the_reissue_pool(self):
        f = self.home / 'r.csv'; f.write_text(f'ORIGINAL TICKET,Document\n{A},{B}\n2858000003,2858000004\n'); tickets.upload(self.home, f, MONTH)


        def make(change, number):
            registers.export(self.home, 'Reissue', {}, self.path); w = load_workbook(self.path); ws = w.worksheets[-1]; heads = [c.value for c in ws[1]]
            self.assertEqual({ws.cell(r, heads.index('Original Ticket') + 1).value for r in (2, 3)}, {number(A), number('2858000003')})
            ws.cell(1, heads.index('Reissued Ticket') + 1).value = 'Document'; w.save(self.path); w.close(); change()
            self.assertEqual(tickets.upload(self.home, self.path, MONTH), dict(added=0, duplicates=2, total=2))  # the same links
        self.each(make)

    def test_the_opening_list_and_a_month_by_hand(self):
        def make(change, number):
            ow.save(self.path, dict(sub='M164', period='2026-08', closing='3'), [(A, '', '', 'AED', '1', '1', 'SLP'), ('0002858001', '', '', 'AED', '2', '2', 'SLP')])
            self.assertEqual(load_workbook(self.path)['Opening Items']['A2'].value, number(A)); change()
            with ow.read(self.path) as (_, rows):
                self.assertEqual([r[0] for _, r in rows], [A, '0002858001'])
            mm.template(self.home, self.path, 'M164', MONTH); w = load_workbook(self.path); w['Exceptions'].append([number(A) if h == 'Document Number' else 1 if 'Value' in h else 'AED' if h == 'Currency' else None for h in mm.HEADERS]); w.save(self.path); w.close(); change()
            self.assertEqual([r['doc'] for r in mm._read(self.path)[1]], [A])
        self.each(make)

    def test_the_download_as_a_list(self):
        """The Exception Pool as the list of a Bulk Lookup, and of comments by document."""
        self.scope('M164'); a, b, c = self.item(A, '5'), self.item('395090/26-27', '7'), self.item('0002858001', '9')
        times = iter(range(3))

        def make(change, number):
            n = next(times)
            offsets.export_data(self.home, 'pool', 'M164', '', self.path); change(); data = lookup.read_file(self.path); at = {h: i for i, h in enumerate(data['headers'])}
            self.assertEqual(sorted(r[at['Document']] for r in data['rows']), sorted([A, '395090/26-27', '0002858001']))
            keep = [at['Document'], at['Comment']]; d = dict(name='pool', headers=['Document', 'Comment'], rows=[[r[keep[0]], f'seen {n}'] for r in data['rows']])
            spot = notes.columns(d['headers'], d['rows']); seen = notes.check(self.home, d, spot, 'replace'); notes.apply(self.home, d, spot, 'replace', seen['proof'])
            self.assertEqual(self.sql('SELECT line_uid,comment FROM item ORDER BY id'), [(x, f'seen {n}') for x in (a, b, c)])
        self.each(make)


if __name__ == '__main__':
    import unittest
    unittest.main()
