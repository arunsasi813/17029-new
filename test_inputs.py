"""Phase 2 gate on synthetic data: the Parquet route must generate exactly what the SQLite route generates."""
import io, json, os, random, shutil, sqlite3, unittest
from decimal import Decimal
from contextlib import closing, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from openpyxl import Workbook

import compare
import datastore
import engine as e
import generation as g
import inputs

PERIOD = '2026-10'
CCD_MONTHS = ('2026-06', '2026-08', '2026-09', '2026-10', '2026-11')


def put(home, role, period, data, suffix):
    return e.upload(home, role, 'official', period, f'{role}-{period}-{uuid4().hex[:6]}{suffix}', io.BytesIO(data), len(data))


def table(home, role, period, values, extra=()):
    sep, required = e.SPECS[role]
    cols = sorted(set(required) | set(extra) | {k for row in values for k in row})
    blob = '\n'.join([sep.join(cols)] + [sep.join(row.get(k, '') for k in cols) for row in values]).encode()
    return put(home, role, period, blob, {'OF': '.tsv', 'SLP': '.txt', 'CCD': '.dlt'}[role])


def register_raw(home, role, period, values):
    """Register a file the way an older version did, bypassing today's upload checks."""
    import hashlib
    sep, required = e.SPECS[role]
    cols = sorted(set(required) | {k for row in values for k in row})
    blob = '\n'.join([sep.join(cols)] + [sep.join(row.get(k, '') for k in cols) for row in values]).encode()
    sha = hashlib.sha256(blob).hexdigest(); (Path(home) / 'objects').mkdir(parents=True, exist_ok=True)
    (Path(home) / 'objects' / sha).write_bytes(blob)
    with closing(e.db(home)) as c, c:
        c.execute("INSERT INTO files(role,coverage,kind,name,sha,row_count) VALUES(?,?,'official',?,?,?)", (role, period, f'old-{role}.txt', sha, len(values)))


def workbook(home, role, period, values):
    b = Workbook(); ws = b.active; ws.title, head = g.AUX[role]; ws.append(head)
    for r in values:
        ws.append(r)
    f = io.BytesIO(); b.save(f); put(home, role, period, f.getvalue(), '.xlsx')


def ccd_line(ref, doc, amount, tag='Sale', ccy='USD', month='2026-10', ident=None):
    return {'Invoice/Credit Note': ref, 'Carrier Numeric Code': '176', 'Document Number': doc, 'Billing Currency': ccy,
            'Billed Amount': amount, 'Sale/Refund': tag, 'Process Date': month + '-05', 'File Name': 'billing',
            'Charge Currency': 'GBP', 'Charge Amount': str(Decimal(amount) * 2) if amount.isdigit() else amount, 'Payment Reference Number': ident or doc,
            'Order Number (Acquirer Name/Credit Card Company/Order No)': ident or doc, 'Payment Method': 'CARD',
            'Transaction Date': month + '-01', 'Acquirer Account': 'TEST'}


def month_of_data(home, scale=1, seed=7):
    """A month for M692 and M164 (and M691 as another owner) with every matching outcome."""
    rnd = random.Random(seed)
    of = []; ccd = {m: [] for m in CCD_MONTHS}; doc = iter(range(10_000, 10_000_000))

    def base(sub, **k):
        return {'Nominal': '17029', 'Sub Nominal': sub, 'Financial Period': rnd.choice((PERIOD, 'OCT-26', 'oct-2026')),
                'Currency': 'USD', 'Cost Center': '50000', 'Source Module': 'GL', 'Category': 'Test',
                'Reconciliation Code': '7777777777', 'Invoice Number': '', 'Invoice Date': PERIOD + '-01',
                'Document Number': f'{next(doc):06d}', 'Document Seq Name': 'OTHER', 'Batch Source': 'RAPID',
                'Accounted Value': '20', 'Entered Value': '20', 'GL Date': '10/18/2026', 'Feeder Ref No.': '',
                'Currency Conv Rate': '1'} | k

    def invoice(n):
        return f'{n:06d}/26-27', f'{n:06d}2627R'

    serial = iter(range(100_000, 999_999))
    for sub in ('M692', 'M164', 'M691'):
        for i in range(40 * scale):
            kind = rnd.random()
            amount = f'{rnd.randint(-99999, 99999) / 100:.2f}'
            if kind < 0.25:  # RAPID feeder lines linked to SLP by feeder reference
                of.append(base(sub, **{'Feeder Ref No.': f'{rnd.randint(100000, 100099)}2627', 'Accounted Value': amount, 'Entered Value': amount}))
            elif kind < 0.40:
                of.append(base(sub, **{'Batch Source': 'Receivables', 'Source Module': 'AR', 'Invoice Number': f'INV{i}', 'Accounted Value': amount, 'Entered Value': amount}))
            elif kind < 0.50:
                of.append(base(sub, **{'Batch Source': 'Spreadsheet', 'Reconciliation Code': rnd.choice(('', 'R1')), 'Accounted Value': amount, 'Entered Value': amount}))
            elif kind < 0.60:  # manual postings grouped by invoice, date, source, category, document
                row = base(sub, **{'Batch Source': 'Manual', 'Invoice Number': f'MAN{i % 7}', 'Document Number': f'M{i % 5}', 'Accounted Value': amount, 'Entered Value': amount})
                of.append(row); of.append(row | {'Accounted Value': '1.5', 'Entered Value': '1.5'})
            else:  # CCD-settled invoices
                ref, inv = invoice(next(serial))
                ccy, rate = rnd.choice((('USD', '3.6725'), ('EUR', '4.1'), ('AED', '1'), ('AED', '')))
                fc = rnd.randint(1, 9999) * 10
                case = rnd.choice(('here', 'prev', 'next', 'old', 'split', 'missing', 'rates', 'owner', 'repeat', 'aedrate', 'format', 'refund'))
                parts = [(f'-{fc}', 'Sale')]
                post = dict(Currency=ccy, **{'Currency Conv Rate': rate, 'Entered Value': f'-{fc}', 'Accounted Value': f'-{fc * 2}'})
                if case == 'refund':
                    parts = [(str(fc), 'Refund')]; post |= {'Entered Value': str(fc), 'Accounted Value': str(fc * 2)}
                row = base(sub, **{'Batch Source': 'Receivables', 'Source Module': 'AR', 'Document Seq Name': rnd.choice(('RAPXYZ', 'RAP01')),
                                   'Invoice Number': inv if case != 'format' else 'X' + inv} | post)
                of.append(row)
                if case == 'rates':
                    of.append(row | {'Currency Conv Rate': '9.9', 'Entered Value': '0', 'Accounted Value': '0'})
                if case == 'aedrate':
                    of.append(row | {'Currency': 'AED', 'Currency Conv Rate': '2'})
                if case == 'owner':
                    of.append(row | {'Sub Nominal': 'M691' if sub != 'M691' else 'M692'})
                month = {'here': '2026-10', 'prev': '2026-09', 'next': '2026-11', 'old': '2026-06', 'split': '2026-10',
                         'missing': None, 'rates': '2026-10', 'owner': '2026-10', 'repeat': '2026-10', 'aedrate': '2026-10',
                         'format': '2026-10', 'refund': '2026-08'}[case]
                if month is None:
                    ccd['2026-10'].append(ccd_line(ref, f'{next(doc)}', str(fc // 2), ccy=ccy))
                    continue
                for amount_text, tag in parts:
                    value = amount_text.lstrip('-')
                    if case == 'split':  # cumulative: half this month, half last month
                        half = str(int(value) // 2); rest = str(int(value) - int(value) // 2)
                        ccd['2026-10'].append(ccd_line(ref, f'{next(doc)}', half, tag, ccy))
                        ccd['2026-09'].append(ccd_line(ref, f'{next(doc)}', rest, tag, ccy, '2026-09'))
                        continue
                    line = ccd_line(ref, f'{next(doc)}', value, tag, ccy, month)
                    ccd[month].append(line)
                    if case == 'repeat':
                        ccd[month].append(dict(line))
    # M600 is clean, so it ties to OF; its invoices are paid in several lines in one month.
    clean_slp = []
    for i in range(10 * scale):
        amount = f'{rnd.randint(1, 99999) / 100:.2f}'
        of.append(base('M600', **{'Feeder Ref No.': f'{100000 + i}2627', 'Accounted Value': amount, 'Entered Value': amount}))
        clean_slp.append({'Account Code': '17029-600', 'JV Source': 'PAX Level2', 'Other Reference': f'176-{i:010d}-', 'Currency Code': 'USD',
                          'Amount': amount, 'Amount in Default Currency': amount, 'Reference No': f'{100000 + i}', 'Fin. Year': '26-27',
                          'Cost Centre': '50000', 'Reco. Code': '7777777777'})
        of.append(base('M600', **{'Batch Source': 'Receivables', 'Source Module': 'AR', 'Invoice Number': f'C{i}', 'Accounted Value': '3', 'Entered Value': '3'}))
        ref, inv = invoice(next(serial)); pieces = [rnd.randint(1, 999) for _ in range(rnd.randint(2, 4))]
        for piece in pieces:
            ccd[rnd.choice(('2026-10', '2026-10', '2026-09'))].append(ccd_line(ref, f'{next(doc)}', str(piece)))
        of.append(base('M600', **{'Batch Source': 'Receivables', 'Source Module': 'AR', 'Document Seq Name': 'RAPXYZ', 'Invoice Number': inv,
                                  # A rate that converts every piece exactly, so the clean scope ties at 2 decimals.
                                  'Currency Conv Rate': '3.5', 'Entered Value': f'-{sum(pieces)}', 'Accounted Value': str(-sum(pieces) * Decimal('3.5'))}))
    # Lines the generator must skip: another nominal and another period.
    of += [base('M692', Nominal='18000'), base('M164', **{'Financial Period': '2026-09'})]
    rnd.shuffle(of)
    table(home, 'OF', PERIOD, of, extra=('Invoice Number', 'Invoice Date', 'Document Seq Name', 'Document Number', 'GL Date', 'Currency Conv Rate'))
    for m, lines in ccd.items():
        for i in range(5 * scale):  # unrelated payments
            lines.append(ccd_line(f'{900000 + i:06d}/26-27', f'N{m}{i}', str(rnd.randint(1, 500)), month=m))
        rnd.shuffle(lines)
        table(home, 'CCD', m, lines)
    for sub in ('M692', 'M164', 'M691'):
        slp = []
        for i in range(30 * scale):
            jv = rnd.choice(('PAX Level2', 'PAX Level2', 'Other JV', 'PGE Invoice', 'PGE Exchange Rate JV'))
            amount = f'{rnd.randint(-5000, 5000) / 4:.2f}'
            slp.append({'Account Code': '17029-' + sub[1:], 'JV Source': jv, 'Other Reference': rnd.choice(('176-0000000001-', 'X', '176-12-9')),
                        'Currency Code': 'USD', 'Amount': amount, 'Amount in Default Currency': amount, 'Reference No': f'{rnd.randint(100000, 100099)}',
                        'Fin. Year': '26-27', 'Cost Centre': '50000', 'Reco. Code': '7777777777'})
        table(home, 'SLP', PERIOD, slp)
        if sub == 'M692':  # a second file repeating two lines of the first
            kept = [r for r in slp if r['JV Source'] not in inputs.PGE]
            table(home, 'SLP', PERIOD, kept[:2] + [kept[3] | {'Amount': '1'}])
    table(home, 'SLP', PERIOD, clean_slp)
    workbook(home, 'Exchange IT', PERIOD, [('R', 'D1', 10, '17029-692', '2026-10-03'), ('S', 'D2', 12.5, '17029-164', '2026-10-04'), ('Q', 'D3', 1, '17029-692', '2026-10-05')])


def batch_files(home, run):
    folder = Path(home) / 'exception-runs' / run
    return {p.name: p.read_text(encoding='utf-8') for p in sorted(folder.iterdir())}


class RouteEquivalenceTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve(); self.home = self.root / 'data'
        old = os.environ.get(inputs.SETTING)
        self.addCleanup(lambda: os.environ.__setitem__(inputs.SETTING, old) if old is not None else os.environ.pop(inputs.SETTING, None))

    def compare(self, subs='M692,M164', periods=PERIOD):
        report = compare.run(self.home, subs, periods)
        self.assertTrue(report['identical'], compare.text(report))
        return report

    def test_full_month_identical(self):
        month_of_data(self.home)
        report = self.compare('M692,M164,M691,M600')
        statuses = {s['status'] for s in report['scopes_detail']}
        self.assertEqual(statuses, {'BLOCKED', 'TIED TO OF (draft)'})
        self.assertGreater(sum(s['detail_rows'] for s in report['scopes_detail']), 100)
        whats = {(f['role'], f['what']) for f in report['files']}
        for role in ('OF', 'SLP', 'CCD'):
            self.assertIn((role, 'converted'), whats)
        # Every outcome is exercised, so equality is not trivial.
        with closing(e.db(self.home)):
            pass
        legacy = g.batch(self.home, g.scopes('M692,M164,M691,M600', PERIOD), uuid4().hex)
        issues = [json.loads(x) for x in batch_files(self.home, legacy['run'])['issues.jsonl'].splitlines()]
        codes = {i[2] for i in issues}
        for code in ('CCD_ALLOCATION', 'OF_CCD_RATE', 'SLP_OVERLAP', 'EXCHANGE_TAG'):
            self.assertIn(code, codes)
        self.assertTrue(legacy['unmatched'])
        self.assertTrue(any(r[3] == 'CCD' for r in legacy['detail']))

    def test_batches_write_identical_run_files_and_source_use(self):
        month_of_data(self.home)
        twin = self.root / 'twin'; shutil.copytree(self.home, twin)
        runs = {}
        for home, route in ((self.home, 'sqlite'), (twin, 'parquet')):
            inputs.set_mode(route)
            run = uuid4().hex
            g.batch(home, g.scopes('M692,M164,M600', PERIOD), run)
            g.batch(home, g.scopes('M164,M691', PERIOD), uuid4().hex)  # second run: saved index and done markers
            with closing(sqlite3.connect(home / 'pilot.sqlite')) as c:
                use = sorted(c.execute('SELECT file FROM source_use').fetchall())
            runs[route] = (batch_files(home, run), use)
        self.assertEqual(runs['sqlite'], runs['parquet'])
        self.assertTrue((twin / 'inputs' / 'ccd_lines').is_dir())
        self.assertFalse((self.home / 'inputs').exists())

    def test_saved_ccd_index_is_copied_even_without_the_original(self):
        month_of_data(self.home)
        inputs.set_mode('sqlite')
        g.batch(self.home, g.scopes('M692', PERIOD), uuid4().hex)  # builds gen_ccd
        with closing(sqlite3.connect(self.home / 'pilot.sqlite')) as c:
            sha = c.execute("SELECT f.sha FROM files f JOIN gen_ccd_done d ON d.file=f.id WHERE f.coverage='2026-10'").fetchone()[0]
        (self.home / 'objects' / sha).unlink()
        report = self.compare()
        self.assertTrue(any(f['role'] == 'CCD' and 'saved index' in f['detail'] for f in report['files']), report['files'])

    def test_malformed_files_fall_back_or_fail_the_same_way(self):
        month_of_data(self.home)
        sep, required = e.SPECS['OF']
        cols = sorted(required | {'Invoice Number', 'Invoice Date', 'Document Seq Name', 'Document Number'})
        good = dict.fromkeys(cols, '1') | {'Nominal': '17029', 'Sub Nominal': 'M692', 'Financial Period': '2026-11', 'Accounted Value': '5', 'Entered Value': '5'}
        # A 17029 line with no valid month, from a file registered before upload checked every line.
        register_raw(self.home, 'OF', '2026-11', [good, good | {'Financial Period': 'BAD'}, good | {'Nominal': '1', 'Financial Period': 'BAD'}])
        ccd = [ccd_line('123456/26-27', 'A1', '10', month='2026-11'), ccd_line('123456/26-27', 'A2', 'ten', month='2026-11')]
        sep = e.SPECS['CCD'][0]
        cols = sorted(ccd[0])
        blob = '\n'.join([sep.join(cols)] + [sep.join(r[k] for k in cols) for r in ccd]).encode()
        with self.assertRaises(ValueError):  # upload refuses a bad billed amount, so put a bad charge amount instead
            put(self.home, 'CCD', '2026-12', blob, '.dlt')
        ccd[1] = ccd_line('123456/26-27', 'A2', '10', month='2026-11') | {'Charge Amount': 'ten'}
        blob = '\n'.join([sep.join(cols)] + [sep.join(r[k] for k in cols) for r in ccd]).encode()
        put(self.home, 'CCD', '2026-12', blob, '.dlt')
        report = self.compare('M692,M164', '2026-10,2026-11')
        self.assertTrue(any(f['role'] == 'OF' and f['what'] == 'read from original' for f in report['files']), report['files'])
        legacy = g.batch(self.home, g.scopes('M692', '2026-10'), uuid4().hex)
        self.assertTrue(any('could not be indexed' in i[4] and 'line 3' in i[4] for i in legacy['issues']), legacy['issues'][:5])

    def test_converted_files_are_reused_and_rebuilt_when_damaged(self):
        month_of_data(self.home)
        inputs.set_mode('parquet')
        g.batch(self.home, g.scopes('M692', PERIOD), uuid4().hex)
        store = datastore.lines_folder(self.home)
        parts = sorted(store.glob('*/*.parquet'))
        self.assertTrue(parts)
        with inputs.Lines(self.home) as lines, closing(e.db(self.home)) as c:
            g.generate(c, self.home, 'M692', PERIOD, g.PROFILE, lambda r: None, lambda r: None, set(), lines=lines)
            self.assertEqual({w for _, _, w, _ in lines.events}, {'reused'})
        with parts[0].open('ab') as f:
            f.write(b'damaged')
        with inputs.Lines(self.home) as lines, closing(e.db(self.home)) as c:
            g.generate(c, self.home, 'M692', PERIOD, g.PROFILE, lambda r: None, lambda r: None, set(), lines=lines)
            self.assertIn('converted', {w for _, _, w, _ in lines.events})
        self.compare('M692')

    def test_compare_reports_differences(self):
        a = {'M1 2026-10': {'summary': ['["M1","2026-10","TIED TO OF (draft)"]'], 'detail': [json.dumps([0] * 11 + ['5'])], 'issues': [], 'unmatched': []}}
        b = {'M1 2026-10': {'summary': a['M1 2026-10']['summary'], 'detail': [json.dumps([0] * 11 + ['6'])], 'issues': ['x'], 'unmatched': []}}
        result = compare.diff(a, b)[0]
        self.assertFalse(result['match']); self.assertFalse(result['aed_equal'])
        self.assertEqual({d['part'] for d in result['differences']}, {'detail rows', 'issues'})
        self.assertTrue(compare.diff(a, a)[0]['match'])

    def test_cli_writes_report_and_exit_code(self):
        month_of_data(self.home)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(compare.cli(self.home, 'M692', PERIOD), 0)
            self.assertEqual(compare.cli(self.root / 'none', 'M692', PERIOD), 1)
        self.assertIn('IDENTICAL', out.getvalue())
        self.assertTrue(list(self.home.glob('17029-compare-*.txt')))
        self.assertFalse((self.home / 'inputs').exists())  # the workspace is not changed


if __name__ == '__main__':
    unittest.main()
