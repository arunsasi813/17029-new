"""The figures of the Dashboard: one kind of information at a time, for the subnominals that are chosen, counted by document or by line.

read() answers a request with rows of the same form for every kind, so that the page can show each of them as a chart, a table or tiles:
rows: [name, {side: [how many, AED]}, where a click leads]. side: debit or credit, see sides.py.

By document, the open lines of one document number in a subnominal count as one, with their net amount and the month of the oldest. A
ticket is the same with and without its airline code. Lines without a document go by their invoice.
"""
import os
import threading
import uuid
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path

import accounts
import datastore
import engine as e
import entries
import linefiles
import of_gap
import offsets
import overview
import replica
import reports
import sides

# kind: (name, what it says, the part of the app a person needs for it)
KINDS = {
    'summary': ('Summary', 'What is open, and what waits for somebody', ''),
    'subs': ('By subnominal', 'Open balance of each subnominal', ''),
    'months': ('By accounting month', 'Open balance by the month the lines came from', ''),
    'ageing': ('Ageing', 'How long the open balance stands', 'reports.ageing'),
    'remarks': ('Final remarks', 'Open balance by final remark', 'reports.remarks'),
    'accounts': ('Accounts', 'Open balance by the account it is to go to', 'entries.accounts'),
    'sources': ('Sources', 'Open balance by where the lines came from', ''),
    'largest': ('Largest open items', 'The largest net amounts', 'pool.view'),
    'pairs': ('Debit with credit', 'Each credit subnominal beside its debit one, and the documents open on both sides', ''),
    'close': ('Monthly close', 'Where the close of each subnominal stands', ''),
    'matched': ('Reconciled by month', 'Reconciliations by the month they were made in', 'offsets.view'),
}
PICKS = ('all', 'debit', 'credit', 'some', 'pair')
TOP, MOST = 25, 24  # largest items; months shown one by one
OPEN = "state IN ('open','pending')"
FOLDER = 'dashboard'  # of the workspace on this PC
_making = threading.Lock()
_TICKET = "CASE WHEN length(doc) IN (13,14) AND substr(doc,-10) NOT GLOB '*[^0-9]*' THEN substr(doc,-10) ELSE doc END"
DOCUMENT = f"CASE WHEN coalesce(doc,'')<>'' THEN {_TICKET} ELSE coalesce(nullif(inv,''),nullif(ofdoc,''),line_uid) END"


def _chosen(c, pick, given):
    """([subnominals], {credit: its debit}) of a choice. given: the subnominals typed or ticked."""
    credit = sides.credits(c)
    every = [r[0] for r in c.execute('SELECT sub FROM scope ORDER BY sub')]
    if pick in ('all', 'debit', 'credit'):
        return [s for s in every if pick == 'all' or (s in credit) == (pick == 'credit')], credit
    asked = list(dict.fromkeys(e.normalize_sub(s) for s in given if str(s).strip()))
    if not asked:
        raise ValueError('Choose a subnominal.')
    if pick == 'pair':
        for s in list(asked):
            asked += [credit[s]] if credit.get(s) else [k for k, d in credit.items() if d == s]
    return [s for s in every if s in asked], credit


# ---- the open lines as one small file ----------------------------------------------------------------

SEP, ROWS = '\x1f', 50_000
_CELLS = '||char(31)||'.join(('sub', f"replace({DOCUMENT},char(10),' ')", "coalesce(period,'')", "coalesce(gl_date,'')", "coalesce(branch,'')", "replace(coalesce(inv,''),char(10),' ')",
                              "replace(trim(coalesce(remarks,'')),char(10),' ')", '{account}', "(state='pending')", e.cents('aed')))


def _texts(c):
    """The open lines, many in each text, for DuckDB to take apart."""
    account = "coalesce((SELECT account FROM item_account a WHERE a.line_uid=item.line_uid),'')" if c.execute('SELECT 1 FROM item_account LIMIT 1').fetchone() else "''"
    last = 0
    while True:
        rows, last = c.execute(f'SELECT group_concat(t,char(10)),max(id) FROM (SELECT id,{_CELLS.format(account=account)} AS t FROM item WHERE id>? AND +{OPEN} ORDER BY id LIMIT {ROWS})', (last,)).fetchone()
        if rows is None:
            return
        yield rows


def _facts(home, c):
    """The open lines in a file of a few MB on this PC, made again when the pool has changed: any question about them then takes a moment."""
    s = replica.state(c)
    key = f'{s["shared"][:12]}-{s["version"]}' if s else datastore.version(home, 'pool')
    folder = Path(home) / FOLDER
    path = folder / f'open-{key}.parquet'
    with _making:
        if path.is_file():
            return path
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f'.{uuid.uuid4().hex}.part'
        with linefiles.Lines(home, pool=c) as files:
            found = files.listed('d', _texts(c))
            source = f"(SELECT string_split(d,'{SEP}') AS p FROM {found})" if found else "(SELECT CAST([] AS VARCHAR[]) AS p WHERE false)"
            files.db.execute('SET threads=2')
            files.db.execute('SET preserve_insertion_order=false')  # nothing is kept to put the lines back in their order
            files.db.execute(f"""COPY (SELECT p[1] AS sub,p[2] AS k,p[3] AS period,p[4] AS gl,p[5] AS branch,p[6] AS inv,p[7] AS remark,p[8] AS account,p[9]='1' AS pending,CAST(p[10] AS BIGINT) AS v
                FROM {source}) TO {linefiles.lit(str(tmp))} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)""")
        os.replace(tmp, path)
        for old in folder.glob('*'):
            if old != path:
                try:
                    old.unlink()
                except OSError:  # another window reads it
                    pass
    return path


class _Open:
    """The open lines of some subnominals for the questions of one request."""
    def __init__(self, path, subs):
        self.db = datastore.duck()
        some = ','.join(map(_lit, subs)) or 'NULL'
        self.lines = f'(SELECT * FROM read_parquet({linefiles.lit(str(path))}) WHERE sub IN ({some}))'
        self.docs = (f'(SELECT sub,k,min(period) AS period,arg_min(gl,period) AS gl,max(branch) AS branch,max(inv) AS inv,max(remark) AS remark,max(account) AS account,bool_or(pending) AS pending,'
                     f'CAST(sum(v) AS BIGINT) AS v,count(*) AS n FROM {self.lines} GROUP BY sub,k)')

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    def ask(self, what, by_doc, tail=''):
        return self.db.execute(f'SELECT {what} FROM {self.docs if by_doc else self.lines} {tail}').fetchall()

    def by(self, by_doc, *columns):
        """[(*columns, how many, AED in fils)]"""
        names = ','.join(columns)
        return [(*r[:-1], int(r[-1] or 0)) for r in self.ask(f'{names},count(*),sum(v)', by_doc, f'GROUP BY {names}')]


def _tail(months):
    """The latest months one by one, and the ones before them together."""
    late = set(sorted(months)[-MOST:])
    return lambda p: p if p in late else 'Earlier'


class _Rows:
    """Adds up amounts by name and side."""
    def __init__(self, credit):
        self.credit, self.by = credit, defaultdict(lambda: defaultdict(lambda: [0, 0]))

    def add(self, name, sub, n, v):
        x = self.by[name]['credit' if sub in self.credit else 'debit']
        x[0] += n
        x[1] += v or 0

    def out(self, order=None, go=lambda name: None):
        names = order if order is not None else sorted(self.by, key=lambda k: -abs(sum(x[1] for x in self.by[k].values())))
        return [[k, {s: [n, str(e.from_cents(v))] for s, (n, v) in sorted(self.by[k].items(), reverse=True)}, go(k)] for k in names if k in self.by]


def read(home, q, off=()):
    """q: kind (of KINDS), pick (of PICKS), subs (a list, for some and pair), by ('doc' or 'line'). off: parts switched off for the reader."""
    kinds = {k: v for k, v in KINDS.items() if not v[2] or v[2] not in off}
    kind, pick, by_doc = q.get('kind') or 'summary', q.get('pick') or 'all', (q.get('by') or 'doc') == 'doc'
    given = q.get('subs') or []
    given = given.split(',') if isinstance(given, str) else given
    if kind not in kinds or pick not in PICKS or q.get('by') not in (None, '', 'doc', 'line'):
        raise ValueError('Choose one of the listed kinds of information.')
    menu = [[k, name] for k, (name, _, _) in kinds.items()]
    with sides.whole(), closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        subs, credit = _chosen(c, pick, given)
        every = [[r[0], 'credit' if r[0] in credit else 'debit', credit.get(r[0], '')] for r in c.execute('SELECT sub FROM scope ORDER BY sub')]
        out = dict(kind=kind, kinds=menu, title=KINDS[kind][0], note=KINDS[kind][1], by='doc' if by_doc else 'line', pick=pick, subs=subs, every=every, unlinked=[s for s, d in credit.items() if not d],
                   sides=sorted({'credit' if s in credit else 'debit' for s in subs}, reverse=True), unit='documents' if by_doc else 'lines')
        rows = _Rows(credit)
        in_time = lambda k: '' if k == 'Earlier' else k
        if kind == 'close':
            _close(c, subs, credit, rows, out)
        elif kind == 'matched':
            some = ','.join(map(_lit, subs)) or 'NULL'
            found = c.execute(f'SELECT sub,substr(day,1,7),count(*) FROM offset_batch WHERE sub IN ({some}) GROUP BY 1,2').fetchall()
            name = _tail({r[1] for r in found})
            for sub, month, n in found:
                rows.add(name(month), sub, n, 0)
            out.update(rows=rows.out(sorted(rows.by, key=in_time)), unit='reconciliations', counts=True)
        else:
            pairs = _with(subs, credit) if kind == 'pairs' else []
            with _Open(_facts(home, c), subs if kind != 'pairs' else sorted({s for d, some, _ in pairs for s in (d, *some) if s})) as here:
                if kind in ('summary', 'subs'):
                    for sub, n, v in [*here.by(by_doc, 'sub'), *((s, 0, 0) for s in subs)]:  # one with nothing open is there too
                        rows.add(sub, sub, n, v)
                    out['rows'] = rows.out(subs, lambda k: dict(sub=k))
                    if kind == 'summary':
                        out['tiles'] = _tiles(c, here, subs, off)
                elif kind == 'months':
                    found = here.by(by_doc, 'sub', 'period')
                    name = _tail({r[1] for r in found})
                    for sub, period, n, v in found:
                        rows.add(name(period), sub, n, v)
                    out['rows'] = rows.out(sorted(rows.by, key=in_time), lambda k: None if k == 'Earlier' else dict(period=k))
                elif kind == 'ageing':
                    today = date.today()
                    for sub, period, gl, n, v in here.by(by_doc, 'sub', 'period', 'gl'):
                        rows.add(reports.bucket(gl, period, today, True)[0], sub, n, v)
                    out['rows'] = rows.out(list(reports.age_labels(True)))
                elif kind == 'remarks':
                    for sub, remark, n, v in here.by(by_doc, 'sub', 'remark'):
                        rows.add(remark or '(Blank)', sub, n, v)
                    out['rows'] = _few(rows, lambda k: dict(remark=k))
                elif kind == 'sources':
                    for sub, branch, n, v in here.by(by_doc, 'sub', 'branch'):
                        rows.add(branch or '(Blank)', sub, n, v)
                    out['rows'] = _few(rows)
                elif kind == 'accounts':
                    known = accounts.by_key(c)
                    for sub, key, n, v in here.by(by_doc, 'sub', 'account'):
                        rows.add((known[key]['name'] if key in known else key) or 'No account yet', sub, n, v)
                    out['rows'] = _few(rows)
                elif kind == 'largest':
                    out.update(_largest(here, by_doc, credit))
                else:
                    out.update(_pairs(here, pairs, by_doc))
    if 'total' not in out:
        out['total'] = {s: [sum(r[1].get(s, (0, 0))[0] for r in out['rows']), str(sum((Decimal(r[1][s][1]) for r in out['rows'] if s in r[1]), e.ZERO))] for s in out['sides']}
    return out


def _few(rows, go=lambda k: None, most=14):
    """The largest names one by one, the others together."""
    listed = rows.out(None, go)
    if len(listed) <= most + 1:
        return listed
    other = _Rows(rows.credit)
    for name, by, _ in listed[most:]:
        for side, (n, v) in by.items():
            x = other.by['Others'][side]
            x[0] += n
            x[1] += int(Decimal(v) * 100)
    return listed[:most] + other.out(['Others'])


def _close(c, subs, credit, rows, out):
    _, held = overview._pool(c)
    close = [x for x in overview._close(c, held) if x['sub'] in subs]
    for x in close:
        rows.add(x['sub'], x['sub'], x['proposals'] + x['waiting'], int(Decimal(x['gap']) * 100))
    out.update(rows=rows.out([x['sub'] for x in close], lambda k: dict(sub=k)), unit='waiting', what='Difference with OF',
               table=dict(headers=('Subnominal', 'Side', 'Released to', 'Open lines', 'Open AED', 'Oldest month', 'Proposals waiting', 'Differences waiting', 'Difference with OF AED'),
                          rows=[[x['sub'], 'Credit' if x['sub'] in credit else 'Debit', x['last'], x['open'] + x['pending'], x['net'], x['oldest'], x['proposals'], x['waiting'], x['gap']] for x in close]))


def _tiles(c, here, subs, off):
    """The figures above the summary: [kind of value, name, value, what it says, the page it leads to]."""
    some = ','.join(map(_lit, subs)) or 'NULL'
    lines, aed, pending, held = here.db.execute(f'SELECT count(*),coalesce(sum(v),0),count(*) FILTER (pending),coalesce(sum(v) FILTER (pending),0) FROM {here.lines}').fetchone()
    docs, zero, oldest = here.db.execute(f'SELECT count(*),count(*) FILTER (v=0),min(period) FROM {here.docs}').fetchone()
    out = [['aed', 'Open balance', str(e.from_cents(int(aed))), 'AED of all open lines', 'pool'], ['count', 'Open documents', docs, f'{lines:,} lines', 'pool'],
           ['count', 'Documents that net to 0.00', zero, 'Ready to be reconciled', 'reco'], ['month', 'Oldest open month', oldest or '', 'Of an open document', 'reports']]
    if 'ar.view' not in off:
        out.append(['count', 'Receivables pending', pending, f'AED {e.from_cents(int(held)):,.2f} without a document', 'ar'])
    waits = c.execute(f"SELECT count(*) FROM offset_proposal WHERE state='pending' AND sub IN ({some})").fetchone()[0]
    out.append(['count', 'Proposals to approve', waits, 'Found by the automatic matching', 'reco'])
    if 'pool.gap' not in off:
        gap = [x['closing'] - x['open'] for s, x in of_gap.figures(c).items() if s in subs]
        out.append(['count', 'Subnominals that differ from OF', sum(map(bool, gap)), f'Of {len(subs):,}', 'pool-gap'])
    if 'entries.view' not in off:
        n = c.execute(f'SELECT count(*) FROM entry WHERE {entries.WAITS} AND sub IN ({some})').fetchone()[0]
        out.append(['count', 'Entries that wait for OF', n, 'Posted, or still to be', 'entries'])
    return out


def _largest(here, by_doc, credit):
    found = here.ask(f"sub,k,inv,period,{'n' if by_doc else '1'},v,remark", by_doc, f'ORDER BY abs(v) DESC,sub,k LIMIT {TOP}')
    rows = [[k, {'credit' if sub in credit else 'debit': [n, str(e.from_cents(v))]}, dict(sub=sub, doc=k), sub] for sub, k, _, _, n, v, _ in found]
    table = [[k, sub, period, inv, n, str(e.from_cents(v)), remark] for sub, k, inv, period, n, v, remark in found]
    return dict(rows=rows, table=dict(headers=('Document', 'Subnominal', 'Oldest month' if by_doc else 'Period', 'Invoice', 'Lines', 'AED', 'Final remarks'), rows=table), partly=True)


def _with(subs, credit):
    """[(debit subnominal or '', its credit ones that are shown, whether they are linked)] for the chosen subnominals."""
    groups = defaultdict(list)
    for s, d in credit.items():
        groups[d].append(s)
    return [(d, some, True) for d, some in sorted(groups.items()) if d and (d in subs or set(some) & set(subs))] + [('', [s], False) for s in groups.get('', ()) if s in subs]


def _pairs(here, pairs, by_doc):
    """Each debit subnominal with its credit ones: the open balance of both and together, and the documents that are open on both sides."""
    held = {sub: (n, v) for sub, n, v in here.by(by_doc, 'sub')}
    rows, table = [], []
    for d, some, linked in pairs:
        n, v = held.get(d, (0, 0))
        cn, cv = (sum(held.get(s, (0, 0))[i] for s in some) for i in (0, 1))
        both, net = 0, 0
        if linked:
            both, net = here.db.execute(f"SELECT count(*),coalesce(sum(v),0) FROM (SELECT k,sum(v) AS v FROM {here.lines} WHERE sub IN ({','.join(map(_lit, (d, *some)))}) AND NOT pending GROUP BY k HAVING bool_or(sub={_lit(d)}) AND bool_or(sub<>{_lit(d)}))").fetchone()
        rows.append([f'{d} with {", ".join(some)}' if linked else f'{some[0]}, not linked yet', dict(**(dict(debit=[n, str(e.from_cents(v))]) if linked else {}), credit=[cn, str(e.from_cents(cv))]), dict(sub=d or some[0])])
        table.append([d, ', '.join(some), str(e.from_cents(v)), str(e.from_cents(cv)), str(e.from_cents(v + cv)), both, str(e.from_cents(int(net)))])
    return dict(rows=rows, sides=['debit', 'credit'], table=dict(headers=('Debit', 'Credit', 'Debit open AED', 'Credit open AED', 'Together AED', 'Documents open on both sides', 'Net AED of these'), rows=table))


def export(home, q, dest, off=()):
    """What the dashboard shows, as an Excel file: the figures of its chart, and its table where it has one."""
    import report_style
    d = read(home, q, off)
    amount = lambda v: Decimal(v) if isinstance(v, str) and v else v
    facts = [('Information', d['title']), ('Subnominals', ', '.join(d['subs']) or 'None'), ('Counted by', 'Document' if d['by'] == 'doc' else 'Line'), ('Population', 'Open and pending lines now')]
    said = {'debit': 'Debit', 'credit': 'Credit'}
    with report_style.Book(dest, 'Dashboard', facts) as b:
        if d.get('tiles'):
            b.sheet('Figures', ('Figure', 'Value', 'Meaning'), [[t[1], amount(t[2]) if t[0] == 'aed' else t[2], t[3]] for t in d['tiles']], ())
        heads = ['Name'] + [h for s in d['sides'] for h in (f'{said[s]} {d["unit"]}', *(() if d.get('counts') else (f'{said[s]} AED',)))]
        step = 1 if d.get('counts') else 2
        b.sheet('By subnominal' if d['kind'] == 'summary' else d['title'], heads, [[r[0], *(x for s in d['sides'] for x in ((lambda n, v: (n,) if step == 1 else (n, Decimal(v)))(*r[1].get(s, (0, '0.00')))))] for r in d['rows']], [i for i, h in enumerate(heads) if h.endswith('AED')])
        if t := d.get('table'):
            at = [i for i, h in enumerate(t['headers']) if 'AED' in h]
            b.sheet('Details', t['headers'], [[Decimal(v) if i in at and v not in (None, '') else v for i, v in enumerate(r)] for r in t['rows']], at)
    return Path(dest).name


def _lit(sub):
    return f"'{sub}'"
