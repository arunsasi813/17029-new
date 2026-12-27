"""Helpers for the tests: a workspace in a temporary folder with small source files and pool lines."""
import io
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from openpyxl import Workbook

import closed
import datastore
import engine as e
import generation as g
import linefiles
import offsets
import pool

MONTH = '2026-09'


def put_lines(home, table, upload, rows):
    """Store register lines of an upload as its screen does. rows: the table's columns without the upload; those of Paid Seat may end with the amount."""
    dataset = linefiles.TABLES[table].dataset
    rows = [(*r, *[None] * (len(linefiles.TABLES[table].names) - 1 - len(r))) for r in rows] if table == 'paid_row' else rows
    with closing(datastore.connect(home, dataset)) as c, c, linefiles.Lines(home, **{dataset: c}) as files:
        linefiles.schema(c)
        return files.write(table, upload, rows)


def held_lines(home, table, columns='*', where='true', order='ALL', args=()):
    """The register lines a workspace holds."""
    with linefiles.Lines(home) as files:
        return files.view(table).execute(f'SELECT {columns} FROM {table} WHERE {where} ORDER BY {order}', args).fetchall()


def pool_sql(home, query, args=()):
    """What SQL finds in the pool, the closed lines in files among it."""
    with closing(offsets.connect(home)) as c, closed.Closed(home, c) as files:
        files.find()
        return [tuple(r) for r in c.execute(query, args)]


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    # ---- source files
    def put(self, role, period, data, suffix):
        return e.upload(self.home, role, 'official', period, role + period + suffix, io.BytesIO(data), len(data))

    def table(self, role, period, rows):
        sep, required = e.SPECS[role]
        cols = sorted(set(required) | {k for r in rows for k in r})
        text = '\n'.join([sep.join(cols)] + [sep.join(r.get(k, '') for k in cols) for r in rows])
        return self.put(role, period, text.encode(), {'OF': '.tsv', 'SLP': '.txt', 'CCD': '.dlt'}[role])

    def of(self, source, amount, period=MONTH, sub='M164', entered=None, **more):
        """An OF posting. more: feeder, doc, inv, seq, rate, ccy."""
        return {'Nominal': '17029', 'Sub Nominal': sub, 'Financial Period': period, 'Currency': more.get('ccy', 'USD'), 'Cost Center': '50000', 'Source Module': 'GL', 'Category': 'Test',
                'Reconciliation Code': '7777777777', 'Invoice Number': more.get('inv', ''), 'Invoice Date': period + '-01', 'Document Number': more.get('doc', '000111'), 'Document Seq Name': more.get('seq', 'OTHER'),
                'Batch Source': source, 'GL Date': '09/18/2026', 'Currency Conv Rate': more.get('rate', ''), 'Feeder Ref No.': more.get('feeder', ''), 'Accounted Value': amount, 'Entered Value': entered or amount}

    def slp(self, ref, amount, ticket='0000000001', sub='M164', source='PAX Level2', entered=None):
        return {'Account Code': '17029-' + sub[1:], 'JV Source': source, 'Other Reference': f'176-{ticket}-' if ticket else 'none', 'Reference No': ref, 'Fin. Year': '26-27', 'Cost Centre': '50000', 'Reco. Code': '7777777777',
                'Currency Code': 'USD', 'Amount': entered or amount, 'Amount in Default Currency': amount}

    def ccd_line(self, doc, amount, inv='395099/26-27', tag='Sale', period=MONTH, ccy='USD'):
        return {'Invoice/Credit Note': inv, 'Carrier Numeric Code': '176', 'Document Number': doc, 'Billing Currency': ccy, 'Billed Amount': amount, 'Sale/Refund': tag, 'Process Date': period + '-01', 'File Name': 'billing',
                'Charge Currency': 'USD', 'Charge Amount': amount, 'Payment Reference Number': doc, 'Order Number (Acquirer Name/Credit Card Company/Order No)': doc, 'Payment Method': 'CARD',
                'Transaction Date': period + '-01', 'Acquirer Account': 'TEST'}

    def exchange(self, period=MONTH, rows=()):
        book = Workbook()
        ws = book.active
        head = g.AUX['Exchange IT']
        ws.append(head)
        for r in rows:
            ws.append(r)
        out = io.BytesIO()
        book.save(out)
        return self.put('Exchange IT', period, out.getvalue(), '.xlsx')

    def generate(self, *treat, subs='M164', period=MONTH, way='differ'):
        return g.batch(self.home, g.scopes(subs, period), uuid4().hex, treat=treat, way=way)

    # ---- the pool
    def scope(self, *subs, last=MONTH):
        with closing(pool.db(self.home)) as c, c:
            c.executemany("INSERT INTO scope(sub,last,active,balance) VALUES(?,?,1,'0')", [(s, last) for s in subs])

    def item(self, doc, aed, sub='M164', state='open', branch='SLP', ccy='AED', fc=None, inv='', ofdoc='', tag='Sale', period=MONTH):
        with closing(pool.db(self.home)) as c, c:
            i = pool.insert(c, sub, period, branch, doc, ofdoc, inv, ccy, aed if fc is None else fc, aed, 'x', 1, state, gl_date='09/18/2026', tag=tag)
            return c.execute('SELECT line_uid FROM item WHERE id=?', (i,)).fetchone()[0]

    def sql(self, query, *args):
        return pool_sql(self.home, query, args)

    def save(self, query, *args):
        with closing(offsets.connect(self.home)) as c, c:
            c.execute(query, args)


class App(Home):
    """A workspace with its app: op() runs an operation as the page does and waits for its job."""
    def setUp(self):
        super().setUp()
        import desktop
        self.bridge = desktop.Bridge(self.home)
        self.addCleanup(self.bridge._close)

    def answer(self, op, q):
        r = self.bridge.call(op, {k: v if isinstance(v, str) else str(v) for k, v in q.items()})
        value = r.get('value')
        while r['ok'] and isinstance(value, dict) and set(value) == {'id'}:
            r = self.bridge.call('job', value)
            if not r['ok'] or r['value']['state'] != 'running':
                return dict(r, value=r['value']['result']) if r['ok'] else r
            time.sleep(0.01)
        return r

    def op(self, op, **q):
        r = self.answer(op, q)
        self.assertTrue(r['ok'], (op, r))
        return r['value']

    def refused(self, why, op, **q):
        r = self.answer(op, q)
        self.assertFalse(r['ok'], (op, r))
        self.assertRegex(r['error'], why)

    def picks(self, path):
        """What the next file dialogs return."""
        self.bridge._dialog = lambda *a, **k: path
