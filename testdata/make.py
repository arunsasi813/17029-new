"""Makes a data folder of an earlier version, for test_previous.py. Run with a checkout of that version:

    git worktree add ../earlier 11c0702
    python testdata/make.py ../earlier testdata/data-5.tar.xz

The archive holds, all made-up data:

    local/          a data folder
    share/          the same data shared through a folder, with work saved there afterwards by two PCs
    pc/             the working copy of the first of them
    expected.json   what that version's own screens showed for local and for share
"""
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path

CODE, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path[0] = str(CODE)
os.environ.update(PROJECT17029_INPUTS='', USERNAME='TESTER', USER='TESTER', LOGNAME='TESTER')

import workspace  # noqa: E402  (that version's modules)
workspace.account = lambda: 'TESTER'
import datastore, desktop, engine as e, offsets, pool, related, replica, short_over, ticket360, tickets  # noqa: E402
try:
    import emd
except ImportError:
    emd = None
try:
    import registers
except ImportError:
    registers = None
try:
    import view360
except ImportError:
    view360 = None
from openpyxl import Workbook  # noqa: E402

FILES = Path(tempfile.mkdtemp())


def text(name, sep, rows):
    head = list(dict.fromkeys(k for r in rows for k in r))
    path = FILES / name
    path.write_text('\n'.join([sep.join(head)] + [sep.join(str(r.get(k, '')) for k in head) for r in rows]) + '\n', encoding='utf-8')
    return path


def slp(name, account, refs):
    rows = []
    for i, ref in enumerate(refs):
        rows.append({k: '' for k in sorted(e.SPECS['SLP'][1])} | {
            'Level2 JV Remark': f'remark {i} é', 'Account Code': account, 'JV Source': 'PAX Level2', 'Other Reference': ref, 'Reference No': f'{100 + i}', 'Fin. Year': '26-27',
            'Currency Code': ('USD', 'AED', 'EUR')[i % 3], 'Amount': f'{i * 7 - 30}.{i % 100:02}', 'Amount in Default Currency': f'{i * 7 - 30 if i % 3 == 1 else i * 25 - 111}.{i % 100:02}'})
    return text(name, '|', rows)


def ccd(name, first, n, invoices, step=1):
    rows = [{'Invoice/Credit Note': invoices[i % len(invoices)], 'Carrier Numeric Code': '176', 'Document Number': f'{first + i * step:010d}', 'Billing Currency': 'USD', 'Billed Amount': f'{i}.25',
             'Sale/Refund': 'Refund' if i % 5 == 4 else 'Sale', 'Process Date': '2026-09-02', 'File Name': 'b', 'Payment Reference Number': f'P{first + i}',
             'Order Number (Acquirer Name/Credit Card Company/Order No)': f'O{i}', 'Payment Method': 'VISA', 'Transaction Date': '2026-09-01', 'Acquirer Account': 'M1',
             'Charge Amount': f'{i * 4}.00' if i % 7 else f'{i}.25', 'Charge Currency': 'AED' if i % 7 else 'USD'} for i in range(n)]
    return text(name, '|', rows)


def put(home, role, period, path):
    data = path.read_bytes()
    return e.upload(home, role, 'official', period, path.name, io.BytesIO(data), len(data))['id']


def first(home):
    """The data before it is shared."""
    ticket360.upload(home, 'LG', slp('LG AUG-26.txt', '41008-135', [f'176-28582636{i:02d}-{i % 4 + 1}' for i in range(40)] + ['Unallocated', '176 - 2858263651', '2858263652', '999-2858263650-3', '']), '2026-08', 'TESTER')
    ticket360.upload(home, 'RAF', slp('RAF AUG-26.txt', '41061', [f'176-28582636{i:02d}-' for i in range(0, 30, 3)]), '2026-08', 'TESTER')
    put(home, 'CCD', '2026-08', ccd('CCD4009_AUG26.dlt', 2858263600, 60, ('100000/26-27', '100001/26-27', '395099/26-27')))
    put(home, 'CCD', '2026-09', ccd('CCD4009_SEP26.dlt', 2858263700, 45, ('100001/26-27', '395100/26-27'), 3))
    tickets.upload(home, text('reissue AUG-26.csv', ',', [{'ORIGINAL TICKET': f'17628582636{i:02d}', 'REISSUED TICKET': f'17628582637{i:02d}'} for i in range(25)]), '2026-08')
    tickets.upload(home, text('reissue SEP-26.csv', ',', [{'ORIGINAL TICKET': f'17628582637{i:02d}', 'REISSUED TICKET': f'17628582638{i:02d}'} for i in range(0, 25, 2)]), '2026-09')
    if emd:
        emd.upload(home, text('EMD AUG-26.csv', ',', [{'EMD Number': f'176-82000000{i:02d}', 'Associated Ticket': f'176-28582636{i:02d}' if i % 3 else '', 'Currency': 'EUR', 'Amount': f'{i}.5'} for i in range(30)]), '2026-08', 'TESTER')
    book = Workbook(); book.active.append(['Tickets', 'Paid Seat (FC)'])
    for i in range(20):
        book.active.append([f'{"176" if i % 2 else ""}28582636{i:02d}', f'-{i}.10'])
    book.save(FILES / 'paid.xlsx')
    related.paid_upload(home, FILES / 'paid.xlsx', '2026-08', 'TESTER')
    q = dict(nominal='16064', subnom='00000', active='1', reason='Complete extract', complete='1', aed='1', day='2026-08-31')
    short_over.configure(home, q, 'TESTER')
    for day, docs in (('2026-08-31', range(10)), ('2026-09-30', range(5, 14))):
        path = text(f'short {day}.csv', ',', [dict(zip(short_over.REQUIRED, ('16064', '00000', f'{i:03d}', f'28582636{i:02d}', f'-{i}.77'))) for i in docs])
        q['day'] = day
        short_over.replace(home, path, q, 'TESTER', short_over.replace(home, path, q, 'TESTER')['proof'])
    with closing(offsets.connect(home)) as c, c:
        c.executemany("INSERT INTO scope(sub,last,active,balance) VALUES(?,'2026-09',1,'0')", [('M164',), ('M692',)])
        for i in range(24):
            sub, doc = ('M164', 'M692')[i % 2], f'28582636{i // 4:02d}'
            pool.insert(c, sub, '2026-09', ('SLP', 'CCD')[i % 2], doc, f'{900 + i}', '1000002627R' if i % 5 == 0 else '', 'AED', f'{(10, 10, -10, -10)[i % 4] + i // 20}.00', f'{(10, 10, -10, -10)[i % 4] + i // 20}.00', 'x.txt', i + 2, 'open', gl_date='09/18/2026', tag='Sale')
    offsets.generate(home, 'M164', '0', 'exchange')


def second(home):
    """Saved on the first PC after sharing."""
    ticket360.upload(home, 'LG', slp('LG SEP-26.txt', '41008-135', [f'176-28582636{i:02d}-{i % 4 + 1}' for i in range(20)] + [f'176-28582639{i:02d}-1' for i in range(30)]), '2026-09', 'TESTER')
    put(home, 'CCD', '2026-10', ccd('CCD4009_OCT26.dlt', 2858263900, 20, ('100001/26-27',)))
    if emd:
        emd.upload(home, text('EMD SEP-26.csv', ',', [{'EMD Number': f'176-82000001{i:02d}', 'Associated Ticket': '', 'Currency': 'USD', 'Amount': f'{i}'} for i in range(12)]), '2026-09', 'TESTER')
    offsets.generate(home, 'M692', '0', 'exchange')


def third(home):
    """Saved on the second PC."""
    ticket360.upload(home, 'RAF', slp('RAF SEP-26.txt', '41061', [f'176-28582638{i:02d}-1' for i in range(8)]), '2026-09', 'TESTER')
    tickets.upload(home, text('reissue OCT-26.csv', ',', [{'ORIGINAL TICKET': '1762858263824', 'REISSUED TICKET': '1762858263899'}]), '2026-10')
    if registers:
        registers.remove(home, 'LG', 1, 'Loaded twice', 'TESTER')


def shown(home):
    """What the screens show."""
    def pages(search, *args):
        first = search(home, *args, page=0, size=100)
        return first['rows'] + [r for page in range(1, -(-first['total'] // 100)) for r in search(home, *args, page=page, size=100)['rows']]
    out = {role: pages(ticket360.reference, role) for role in ('LG', 'RAF')}
    out['Reissue'] = pages(tickets.search)
    out['Paid Seat'] = pages(related.paid_search)
    if emd:
        out['EMD'] = pages(emd.search)
    out['Short'] = [short_over.listing(home, dict(view=v))['rows'] for v in ('open', 'archive')]
    if hasattr(datastore, 'need_lines'):
        datastore.need_lines(home, 'ccd')
    with closing(e.db(home)) as c:
        out['CCD'] = [list(r) for r in c.execute('SELECT file_id,line,invoice,currency,amount,carrier,doc FROM ccd ORDER BY file_id,line')]
    with closing(offsets.connect(home)) as c:
        out['Pool'] = [list(r) for r in c.execute('SELECT id,line_uid,sub,period,doc,state,aed FROM item ORDER BY id')]
    out['Offsets'] = offsets.listing(home, 'offsets', '', 0, 50)['rows']
    if view360:
        out['360'] = {d: {k: v for k, v in view360.collect(home, d).items() if k in ('original', 'members', 'position', 'sections')} for d in ('2858263802', '1762858263605', '1768200000004', '100001/26-27')}
    return json.loads(json.dumps(out, default=str))


def main():
    work = Path(tempfile.mkdtemp())
    local, share, pc = work / 'local', work / 'share', work / 'pc'
    share.mkdir()
    desktop.Bridge(local)._close()
    first(local)
    expected = dict(app=replica.APP, local=shown(local))
    ident = replica.share(local, share, replica_base=pc, account='TESTER', pc='PC-A')
    one, two = replica.replica_home(pc, ident), work / 'two'
    replica.join(share, two, ident)
    for home, name, step in ((one, 'PC-A', second), (two, 'PC-B', third)):
        s = replica.Sharing(share, home, ident, account='TESTER', pc=name)
        datastore.share_with(s)
        s.run('later work', lambda: step(home))
    s = replica.Sharing(share, one, ident, account='TESTER', pc='PC-A')
    datastore.share_with(s)
    s.sync()
    expected['share'] = shown(one)
    datastore.share_with(None)
    (work / 'expected.json').write_text(json.dumps(expected, ensure_ascii=False), encoding='utf-8')
    with tarfile.open(OUT, 'w:xz', preset=9) as t:
        for p in sorted(work.rglob('*'), key=lambda p: (p.suffix, p.name, str(p))):  # alike files next to each other
            name = p.relative_to(work).as_posix()
            if p.is_file() and not name.startswith('two/') and not name.endswith(('-wal', '-shm')) and '/coord/' not in name:
                info = t.gettarinfo(p, name)
                info.uid = info.gid = 0; info.uname = info.gname = ''
                with open(p, 'rb') as f:
                    t.addfile(info, f)
    shutil.rmtree(work); shutil.rmtree(FILES)
    print(OUT.name, replica.APP, f'{OUT.stat().st_size:,} bytes', {k: len(v) for k, v in expected['share'].items()})


main()
