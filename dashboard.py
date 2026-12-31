"""The figures of the Dashboard for the subnominals that are chosen, counted by document or by line. Each kind of information is a slide of
the page, and At a glance has the cards.

read() answers a request with rows of the same form for every kind, so that the page can show each of them as a chart, a table or tiles:
rows: [name, {side: [how many, AED]}, where they are in the Exception Pool]. What is behind a figure comes from dash_items.py. side: debit or credit, see sides.py. The ageing by final remark is a table of its
own: _remark_ages(). With group='review' final remarks are put together by their review comment (review.py), each row with those that belong to it.

By document, the open lines of one document number in a subnominal count as one, with their net amount and the month of the oldest. A
ticket is the same with and without its airline code. Lines without a document go by their invoice.
"""
import os
import threading
import uuid
from collections import defaultdict
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path

import accounts
import datastore
import engine as e
import entries
import impact
import issue_work
import linefiles
import movement
import of_gap
import offsets
import overview
import pool
import related
import replica
import reports
import review
import sides
import switches
import years

# kind: (name, what it says, the part of the app a person needs for it)
KINDS = {
    'glance': ('At a glance', 'What is open and what waits', ''),
    'movement': ('Balance movement', 'How the balance of each subnominal in OF moved, month by month', ''),
    'close': ('Monthly close', 'Where the close of each subnominal stands', ''),
    'matched': ('Reconciled by month', 'Reconciliations by the month they were made in', 'offsets.view'),
    'impact': ('Ageing by impact', 'How long the open balance stands, by what probably clears it: next month, RAF, LG, other subnominals, Short / Over and Paid Seat. The rest is a possible P&L impact', 'reports.impact'),
    'remark_age': ('Ageing by final remarks', 'How long the open items of each final remark stand', 'reports.ageing'),
    'ageing': ('Ageing', 'How long the open balance stands', 'reports.ageing'),
    'months': ('By accounting month', 'Open balance by the month the lines came from', ''),
    'subs': ('By subnominal', 'Open balance of each subnominal', ''),
    'remarks': ('Final remarks', 'Open balance by final remark', 'reports.remarks'),
    'accounts': ('Accounts', 'Open balance by the account it is to go to', 'entries.accounts'),
    'sources': ('Sources', 'Open balance by where the lines came from', ''),
    'pairs': ('Debit with credit', 'Each credit subnominal beside its debit one, and the documents open on both sides', ''),
    'largest': ('Largest open items', 'The largest net amounts', 'pool.view'),
}
SLIDES = {*KINDS, 'impact_subs'}  # the page has one more, made of the figures of impact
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
    every = [r[0] for r in c.execute('SELECT sub FROM scope WHERE 1=1' + sides.only(c) + ' ORDER BY sub')]  # without those switched off here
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
# As offsets.category(); - for what a reconciliation never takes by document.
KIND = ("CASE WHEN trim(coalesce(doc,''))='' OR branch='Exchange Impact' THEN '-' WHEN lower(trim(coalesce(branch,''))) IN ({0}) OR lower(trim(coalesce(tag,''))) IN ({0}) THEN 'Other' "
        "WHEN lower(trim(coalesce(branch,''))) IN ({1}) AND lower(trim(coalesce(tag,''))) IN ('sale','refund') THEN upper(substr(trim(tag),1,1))||lower(substr(trim(tag),2)) ELSE '' END").format(*(','.join(f"'{x}'" for x in sorted(some)) for some in (offsets.OTHER, offsets.SAFE_BRANCH)))
_CELLS = '||char(31)||'.join(('sub', f"replace({DOCUMENT},char(10),' ')", "coalesce(period,'')", "coalesce(gl_date,'')", "coalesce(branch,'')", "replace(coalesce(inv,''),char(10),' ')",
                              "replace(trim(coalesce(remarks,'')),char(10),' ')", '{account}', "(state='pending')", e.cents('aed'), KIND, '{held}', "(coalesce(next_source,'')<>'')", '{linked}', '{comment}'))


def _texts(c, comments):
    """The open lines, many in each text, for DuckDB to take apart."""
    account = "coalesce((SELECT account FROM item_account a WHERE a.line_uid=item.line_uid),'')" if c.execute('SELECT 1 FROM item_account LIMIT 1').fetchone() else "''"
    held = issue_work.kept(c)
    linked = f"({related.LINKED.format('item.')} IS NOT NULL)" if c.execute('SELECT 1 FROM next_linked LIMIT 1').fetchone() else '0'
    comment = "replace(replace(trim(coalesce(comment,'')),char(10),' '),char(31),' ')" if comments else "''"
    last = 0
    while True:
        rows, last = c.execute(f'SELECT group_concat(t,char(10)),max(id) FROM (SELECT id,{_CELLS.format(account=account, held=held, linked=linked, comment=comment)} AS t FROM item WHERE id>? AND +{OPEN} ORDER BY id LIMIT {ROWS})', (last,)).fetchone()
        if rows is None:
            return
        yield rows


_DOCS = ('SELECT sub,k,min(period) AS period,arg_min(gl,period) AS gl,max(branch) AS branch,max(inv) AS inv,max(remark) AS remark,max(comment) AS comment,max(account) AS account,bool_or(pending) AS pending,bool_or(next) AS next,bool_or(linked) AS linked,'
         'CAST(sum(v) AS BIGINT) AS v,count(*) AS n FROM read_parquet({}) GROUP BY sub,k')


def _facts(home, c):
    """The open lines, and the open documents, each in a file of a few MB on this PC. They are made again when the pool has changed: any
    question about them then takes a moment. Returns the folder with the two files, one name for each state of the pool."""
    s = replica.state(c)
    key = f'{s["shared"][:12]}-{s["version"]}' if s else datastore.version(home, 'pool')
    folder = Path(home) / FOLDER
    comments = switches.on(c, 'dash-comments')  # they are only in the files when the Dashboard shows them
    key += '-c' if comments else ''
    names = lines, docs = folder / f'open4-{key}.parquet', folder / f'docs4-{key}.parquet'
    with _making:
        if docs.is_file() and lines.is_file():
            return names
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f'.{uuid.uuid4().hex}.part'
        save = lambda files, what: files.db.execute(f'COPY ({what}) TO {linefiles.lit(str(tmp))} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)')
        with linefiles.Lines(home, pool=c) as files:
            found = files.listed('d', _texts(c, comments))
            source = f"(SELECT string_split(d,'{SEP}') AS p FROM {found})" if found else "(SELECT CAST([] AS VARCHAR[]) AS p WHERE false)"
            files.db.execute('SET threads=2')
            files.db.execute('SET preserve_insertion_order=false')  # nothing is kept to put the lines back in their order
            save(files, f"SELECT p[1] AS sub,p[2] AS k,p[3] AS period,p[4] AS gl,p[5] AS branch,p[6] AS inv,p[7] AS remark,p[8] AS account,p[9]='1' AS pending,CAST(p[10] AS BIGINT) AS v,p[11] AS kind,p[12]='1' AS held,p[13]='1' AS next,p[14]='1' AS linked,p[15] AS comment FROM {source}")
            os.replace(tmp, lines)
            save(files, _DOCS.format(linefiles.lit(str(lines))))
            os.replace(tmp, docs)
        for old in folder.glob('*'):
            if old not in names:
                try:
                    old.unlink()
                except OSError:  # another window reads it
                    pass
    return names


class _Open:
    """The open lines and documents of some subnominals for the questions of one request. files: from _facts()."""
    def __init__(self, files, subs):
        self.db = datastore.duck()
        some = ','.join(map(_lit, subs)) or 'NULL'
        self.lines, self.docs = (f'(SELECT * FROM read_parquet({linefiles.lit(str(p))}) WHERE sub IN ({some}))' for p in files)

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


_READY = """WITH kinds_ AS (SELECT sub,k,kind,held,sum(v) AS v,min(v) AS lo,max(v) AS hi,count(*) AS n,coalesce(sum(v) FILTER (v>0),0) AS plus FROM {0} WHERE NOT pending AND kind<>'-' GROUP BY ALL),
    one_ AS (SELECT sub,k,kind,n,plus FROM kinds_ WHERE NOT held AND kind<>'' AND v=0 AND lo<0 AND hi>0),
    rest_ AS (SELECT sub,k,sum(v) AS v,min(lo) AS lo,max(hi) AS hi,sum(n) AS n,sum(plus) AS plus,bool_or(kind='Sale') AS s,bool_or(kind='Refund') AS r,bool_or(kind='Other') AS o,bool_or(kind='') AS u
        FROM kinds_ x WHERE NOT held AND NOT EXISTS(SELECT 1 FROM one_ WHERE one_.sub=x.sub AND one_.k=x.k AND one_.kind=x.kind) GROUP BY sub,k),
    left_ AS (SELECT sub,k,n,plus,o AND NOT u AND s<>r AS pair FROM rest_ WHERE v=0 AND lo<0 AND hi>0),
    wait_ AS (SELECT sub,k,sum(n) AS n,sum(plus) AS plus FROM kinds_ GROUP BY sub,k HAVING sum(v)=0 AND min(lo)<0 AND max(hi)>0 AND bool_or(held)),
    ready_ AS (SELECT sub,k,CASE kind WHEN 'Other' THEN 'others' ELSE 'one' END AS what,n,plus FROM one_ UNION ALL SELECT sub,k,CASE WHEN pair THEN 'pairs' ELSE 'types' END,n,plus FROM left_
        UNION ALL SELECT sub,k,'held',n,plus FROM wait_ w WHERE NOT EXISTS(SELECT 1 FROM one_ WHERE one_.sub=w.sub AND one_.k=w.k)) """


def ready(here):
    """What a reconciliation by document would take now, of what nets to 0.00 exactly: {subnominal: dict(one: documents of one type, all Sale or
    all Refund; others: Others among themselves; pairs: a Sale or a Refund with Others, for approval; types: those that net only with a Sale
    against a Refund or a line without a type, for Manual Reco; held: in an entry that waits for its posting)}."""
    out = {}
    for sub, what, n in here.db.execute(_READY.format(here.lines) + 'SELECT sub,what,count(*) FROM ready_ GROUP BY 1,2').fetchall():
        out.setdefault(sub, dict(one=0, others=0, pairs=0, types=0, held=0))[what] = n
    return out


def ready_documents(here):
    """[(subnominal, document, one of the kinds of ready(), lines, their debit, their credit, both in fils)], the largest first."""
    return [(*r[:4], int(r[4]), -int(r[4])) for r in here.db.execute(_READY.format(here.lines) + 'SELECT sub,k,what,CAST(n AS INTEGER),plus FROM ready_ ORDER BY plus DESC,sub,k,what').fetchall()]


def ready_list(home, allowed=None):
    """ready() of each subnominal somebody works on, with its proposals that wait: for the screen Reconciliation."""
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        here_ = {r[0] for r in c.execute('SELECT sub FROM scope WHERE active=1' + sides.only(c))}
        subs = [r[0] for r in c.execute('SELECT sub FROM scope WHERE active=1 ORDER BY length(sub),sub') if allowed is None or r[0] in allowed]
        waits = dict(c.execute("SELECT sub,count(*) FROM offset_proposal WHERE state='pending' GROUP BY sub").fetchall())
        with _Open(_facts(home, c), subs) as here:
            found = ready(here)
    none = dict(one=0, others=0, pairs=0, types=0, held=0)
    return dict(rows=[dict(sub=s, waits=waits.get(s, 0), **found.get(s, none)) for s in subs if s in here_ and (s in found or waits.get(s))],
                beyond=sum(x[k] for s, x in found.items() if s not in here_ for k in ('one', 'others', 'pairs')))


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


class Hidden:
    """The cards or the slides a person does not want, as one text: their names with | between them."""
    def __init__(self, slides=False):
        self.slides = slides

    def __contains__(self, text):
        return not text or set(text.split('|')) <= (SLIDES if self.slides else set(CARDS))


def _asked(q, off):
    """(kinds the reader may see, the kind, choice of subnominals, those typed, whether documents are counted) of a request."""
    kinds = {k: v for k, v in KINDS.items() if not v[2] or v[2] not in off}
    kind, pick, given = q.get('kind') or 'glance', q.get('pick') or 'all', q.get('subs') or []
    if kind not in kinds or pick not in PICKS or q.get('by') not in (None, '', 'doc', 'line') or (q.get('young') or 'split') not in YOUNG:
        raise ValueError('Choose one of the listed kinds of information.')
    return kinds, kind, pick, given.split(',') if isinstance(given, str) else given, (q.get('by') or 'doc') == 'doc'


def read(home, q, off=()):
    """q: kind (of KINDS), pick (of PICKS), subs (a list, for some and pair), by ('doc' or 'line'), young (of YOUNG). off: parts switched off for
    the reader."""
    kinds, kind, pick, given, by_doc = _asked(q, off)
    young = q.get('young') or 'split'
    menu = [[k, name] for k, (name, _, _) in kinds.items()]
    with sides.whole(), closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        subs, credit = _chosen(c, pick, given)
        every = [[r[0], 'credit' if r[0] in credit else 'debit', credit.get(r[0], '')] for r in c.execute('SELECT sub FROM scope WHERE 1=1' + sides.only(c) + ' ORDER BY sub')]
        out = dict(kind=kind, kinds=menu, title=KINDS[kind][0], note=KINDS[kind][1], by='doc' if by_doc else 'line', pick=pick, subs=subs, every=every, unlinked=[s for s, d in credit.items() if not d],
                   sides=sorted({'credit' if s in credit else 'debit' for s in subs}, reverse=True), unit='documents' if by_doc else 'lines')
        rows, today = _Rows(credit), years.age_day(c, q.get('asat'))
        rules = review.Rules(c) if q.get('group') == 'review' else None
        out['group'] = 'review' if rules else 'remark'
        out['today'], out['asat'] = today.isoformat(), [years.age_day(c).isoformat(), years.as_at(c).isoformat()]
        out['comments'] = kind in ('remark_age', 'remarks') and switches.on(c, 'dash-comments')
        out['released'] = movement.released(c, subs)
        facts = _facts(home, c)
        if kind == 'close':
            _close(c, subs, credit, rows, out)
        elif kind == 'matched':
            some = ','.join(map(_lit, subs)) or 'NULL'
            found = c.execute(f'SELECT sub,substr(day,1,7),count(*) FROM offset_batch WHERE sub IN ({some}) GROUP BY 1,2').fetchall()
            name = _tail({r[1] for r in found})
            for sub, month, n in found:
                rows.add(name(month), sub, n, 0)
            out.update(rows=rows.out(sorted(rows.by, key=_in_time)), unit='reconciliations', counts=True)
        elif kind == 'movement':
            found = out['movement'] = movement.table(c, subs)
            for x in found['rows']:
                rows.add(x['sub'], x['sub'], sum(map(bool, x['cells'])), int(Decimal(x['closing']) * 100))
            out.update(rows=rows.out(subs, lambda k: dict(sub=k)), unit='months', what='OF balance')
        elif kind == 'pairs':
            pairs = _with(subs, credit)
            with _Open(facts, sorted({s for d, some, _ in pairs for s in (d, *some) if s})) as here:
                out.update(_pairs(here, pairs, by_doc))
        if kind == 'impact':
            with closing(e.db(home)) as i:
                out.update(impact.read(home, c, i, subs, facts, q, by_doc, today, young, credit, off), cards=None)
        with _Open(facts, subs) as here:
            if kind != 'impact':
                out['cards'] = _cards(c, here, subs, off, by_doc, today) if q.get('cards') != '0' else None  # None: not asked for
            if kind in ('glance', 'subs'):
                for sub, n, v in [*here.by(by_doc, 'sub'), *((s, 0, 0) for s in subs)]:  # one with nothing open is there too
                    rows.add(sub, sub, n, v)
                out['rows'] = rows.out(subs, lambda k: dict(sub=k))
                if kind == 'glance':
                    out['panels'] = dict(ages=_remark_ages(here, by_doc, today, young, rules)) if not {'reports.ageing', 'reports.remarks'} & set(off) else {}
                    moved = movement.table(c, subs, 12)
                    out['panels']['movement'] = {k: moved[k] for k in ('months', 'total', 'opening', 'closing')}
            elif kind == 'remark_age':
                out['ages'] = _remark_ages(here, by_doc, today, young, rules, whole=out['comments'])
                out['rows'] = _by_remark(here, by_doc, rows, rules)
            elif kind == 'months':
                out['rows'] = _by_month(here, by_doc, rows)
            elif kind == 'ageing':
                for sub, period, gl, n, v in here.by(by_doc, 'sub', 'period', 'gl'):
                    rows.add(_aged(young, reports.bucket(gl, period, today, True)[0], False), sub, n, v)
                out['rows'] = rows.out(list(dict.fromkeys(_aged(young, a, False) for a in reports.age_labels(True))))
            elif kind == 'remarks':
                out['rows'] = _by_remark(here, by_doc, rows, rules, whole=out['comments'])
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
    if 'total' not in out:
        out['total'] = {s: [sum(r[1].get(s, (0, 0))[0] for r in out['rows']), str(sum((Decimal(r[1][s][1]) for r in out['rows'] if s in r[1]), e.ZERO))] for s in out['sides']}
    return out


def _with_comments(home, q, off):
    """[final remark, comment, how many, AED] of the open items, for the Excel file."""
    _, _, pick, given, by_doc = _asked(q, off)
    with sides.whole(), closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        with _Open(_facts(home, c), _chosen(c, pick, given)[0]) as here:
            return [[r or BLANK, k or BLANK, n, e.from_cents(v)] for r, k, n, v in sorted(here.by(by_doc, 'remark', 'comment'), key=lambda x: (x[0], -x[2], x[1]))]


def comments(home, q, off=()):
    """The comments of the open items of one final remark, on the slides of the final remarks: rows as those of the final remarks themselves. q: as for
    read(), with remark. ages: which age each cell is."""
    _, kind, pick, given, by_doc = _asked(q, off)
    remark = str(q.get('remark') or '')
    with sides.whole(), closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN')
        if kind not in ('remark_age', 'remarks') or not remark or not switches.on(c, 'dash-comments'):
            raise ValueError('The comments are not shown on this slide.')
        subs, credit = _chosen(c, pick, given)
        with _Open(_facts(home, c), subs) as here:
            here.db.execute('SET VARIABLE said=?', ['' if remark == BLANK else remark])
            here.lines, here.docs = (f"(SELECT * FROM {x} WHERE remark=getvariable('said'))" for x in (here.lines, here.docs))
            if kind == 'remarks':
                return dict(rows=_by_remark(here, by_doc, _Rows(credit), column='comment'))
            found = _remark_ages(here, by_doc, years.age_day(c, q.get('asat')), q.get('young') or 'split', column='comment')
            return dict(rows=found['rows'], ages=[a[0] for a in found['ages']])


_in_time = lambda k: '' if k == 'Earlier' else k


def _by_month(here, by_doc, rows, most=MOST):
    found = here.by(by_doc, 'sub', 'period')
    late = set(sorted({r[1] for r in found})[-most:])
    for sub, period, n, v in found:
        rows.add(period if period in late else 'Earlier', sub, n, v)
    return rows.out(sorted(rows.by, key=_in_time), lambda k: None if k == 'Earlier' else dict(period=k))


def _by_remark(here, by_doc, rows, rules=None, column='remark', whole=False):
    """The open balance by final remark; with rules by review comment, a row then has those that belong to it as its last item."""
    under = defaultdict(lambda: _Rows(rows.credit))
    for sub, remark, n, v in here.by(by_doc, 'sub', column):
        (under[rules.of(remark)] if rules else rows).add(remark or BLANK, sub, n, v)
        if rules:
            rows.add(rules.of(remark), sub, n, v)
    named = lambda x: _few(x, lambda k: {column: k})
    if not rules:
        return named(rows)
    return [[review.KINDS[kind], sides_, dict(review=kind), _apart(kind, named(under[kind]), whole)] for kind, sides_, _ in rows.out([k for k in review.KINDS if k in rows.by])]


def _apart(kind, rows, whole):
    """The final remarks of a review comment, or [] when it is only the review comment itself. whole: they are always given, since each opens to its
    comments."""
    return [] if not whole and len(rows) == 1 and review.FIXED.get(review.plain(rows[0][0])) == kind else rows


# ---- how long the open items of each final remark stand ------------------------------------------------

BLANK = '(Blank)'
SHORT = {'Up to 1 month': '0-1 month', 'Over 1 to 2 months': '1-2 months', 'Over 2 to 3 months': '2-3 months', 'Over 3 to 6 months': '3-6 months', 'Over 6 to 12 months': '6-12 months', 'Over 1 year': 'Over 1 year',
         'Future date': 'Future date', 'Date unavailable': 'No date'}
OLD = ('Over 6 to 12 months', 'Over 1 year')
CARDS = ('Open balance', 'Last released month', 'Reconciliation month', 'Older than 3 months', 'Older than 6 months', 'Without a final remark', 'Receivables pending', 'Manual items', 'Ready to be reconciled', 'Differ from OF', 'Entries waiting for OF', 'OF balance missing')
PAST = {'Older than 3 months': ('Over 3 to 6 months', *OLD), 'Older than 6 months': OLD}  # the cards at the top
# How the ages up to 3 months are shown: split at 1 and 2 months, split at 1 month, or as one. {age: (its name, its short name)}
_SOME = ('Over 1 to 2 months', 'Over 2 to 3 months')
YOUNG = {'split': {}, 'half': dict.fromkeys(_SOME, ('Over 1 to 3 months', '1-3 months')), 'whole': dict.fromkeys(('Up to 1 month', *_SOME), ('Up to 3 months', '0-3 months'))}
_YOUNGEST = ('Up to 1 month', *_SOME)
AGES = {**{name: (age,) for pair in SHORT.items() for age in pair[:1] for name in pair}, '1-3 months': _SOME, 'Over 1 to 3 months': _SOME, '0-3 months': _YOUNGEST, 'Up to 3 months': _YOUNGEST, **PAST}  # what can be asked for
REMARKS = 14  # shown one by one
REST = 'All others'  # the ones after them, as one row


def _aged(young, age, short=True):
    """How an age is called."""
    return YOUNG[young].get(age, (age, SHORT[age]))[short]


def _remark_ages(here, by_doc, today, young='split', rules=None, column='remark', whole=False):
    """dict(ages, rows, total): for each final remark the open items in each age, [how many, AED], most first. rows: [remark, one for each
    age, all of it, oldest month]. The ones after the first REMARKS are one row, REST. An age: [its name, whether that is old, its colour
    from 1 to 6 or 0]. Those without a date are left out when nothing is in them. young: a key of YOUNG. rules: a row is then a review comment,
    in their order, and has the rows of its final remarks as its last item."""
    labels = list(reports.age_labels(True))
    steps = {_aged(young, a): n if n <= 6 else 0 for n, a in enumerate(labels, 1)}  # the last of those that go together counts
    ages, old = list(steps), {_aged(young, a) for a in OLD}
    by, oldest = defaultdict(lambda: {a: [0, 0] for a in ages}), {}
    for remark, period, gl, n, v in here.by(by_doc, column, 'period', 'gl'):
        x = by[remark or BLANK][_aged(young, reports.bucket(gl, period, today, True)[0])]
        x[0] += n
        x[1] += v
        if period:
            oldest[remark or BLANK] = min(oldest.get(remark or BLANK, period), period)
    ages = [a for a in ages if steps[a] or any(x[a][0] for x in by.values())]
    money = lambda x: [x[0], str(e.from_cents(x[1]))]
    add = lambda some: money([sum(x[i] for x in some) for i in (0, 1)])
    row = lambda name, some, go: [name, [add([by[k][a] for k in some]) for a in ages], add([x for k in some for x in by[k].values()]), min((oldest[k] for k in some if k in oldest), default=''), go]

    def listed(some):
        order = sorted(some, key=lambda k: (-sum(x[0] for x in by[k].values()), k))
        most = REMARKS if len(order) > REMARKS + 1 else len(order)
        return [*(row(k, [k], {column: k}) for k in order[:most]), *([row(REST, order[most:], None)] if order[most:] else [])]
    if rules:
        under = {kind: [k for k in by if rules.of('' if k == BLANK else k) == kind] for kind in review.KINDS}
        rows = [[*row(review.KINDS[kind], some, dict(review=kind)), _apart(kind, listed(some), whole)] for kind, some in under.items() if some]
    else:
        rows = listed(by)
    return dict(ages=[[a, a in old, steps[a]] for a in ages], rows=rows, total=[[add([x[a] for x in by.values()]) for a in ages], add([y for x in by.values() for y in x.values()])])


def _few(rows, go=lambda k: None, most=14):
    """The largest names one by one, the others together."""
    listed = rows.out(None, go)
    if len(listed) <= most + 1:
        return listed
    other = _Rows(rows.credit)
    for name, by, _ in listed[most:]:
        for side, (n, v) in by.items():
            x = other.by[REST][side]
            x[0] += n
            x[1] += int(Decimal(v) * 100)
    return listed[:most] + other.out([REST])


def _close(c, subs, credit, rows, out):
    import reco_month
    _, held, _ = overview._pool(c)
    runs = reco_month.listing(c, subs)
    close = [x for x in overview._close(c, held) if x['sub'] in subs]
    for x in close:
        rows.add(x['sub'], x['sub'], x['proposals'] + x['waiting'], int(Decimal(x['gap']) * 100))
    out.update(rows=rows.out([x['sub'] for x in close], lambda k: dict(sub=k)), unit='waiting', what='Difference with OF',
               table=dict(headers=('Subnominal', 'Side', 'Released to', 'Open lines', 'Open AED', 'Oldest month', 'Proposals waiting', 'Differences waiting', 'Difference with OF AED', 'Reconciled to', 'Last reconciliation'),
                          rows=[[x['sub'], 'Credit' if x['sub'] in credit else 'Debit', x['last'], x['open'] + x['pending'], x['net'], x['oldest'], x['proposals'], x['waiting'], x['gap'], runs[x['sub']]['done'], runs[x['sub']]['at'][:10]] for x in close]))


def _cards(c, here, subs, off, by_doc, today):
    """The cards at the top: [dict(name, n, aed, unit, note, page it leads to, tone, share: what part of all it is, items: what items() is
    asked for the ones behind it)]. n: how many, counted by document or by line as everything else; aed: their amount, None where there is
    none. Those that only say that something is to be done are left out while there is nothing."""
    import balances
    import reco_month
    some, unit = ','.join(map(_lit, subs)) or 'NULL', 'documents' if by_doc else 'lines'
    lines, aed = here.db.execute(f'SELECT count(*),coalesce(sum(v),0) FROM {here.lines}').fetchone()
    docs, oldest = here.db.execute(f'SELECT count(*),min(period) FROM {here.docs}').fetchone()
    count = docs if by_doc else lines
    out = []

    def card(name, n, v, unit, page, tone='', note='', share=None, items=None, side=''):
        out.append(dict(name=name, side=side, n=n, aed=None if v is None else str(e.from_cents(int(v))), unit=unit, note=note, page=page, tone=tone, share=share if count else None, items=items))
    card('Open balance', count, aed, unit, 'pool', items={}, note=' '.join(filter(None, (f'{lines:,} lines' if by_doc else f'{docs:,} documents', oldest and f'from {oldest}'))))
    if done := movement.released(c, subs):
        behind = ', '.join(f'{s} {month}' for s, month in done['behind'][:3]) + (' …' if len(done['behind']) > 3 else '')
        card('Last released month', done['n'], None, f'of {done["of"]:,} subnominals', 'generate', 'info' if done['opening'] else 'wait' if behind else 'good',
             'Opening, no month was added yet' if done['opening'] else f'Behind: {behind}' if behind else f'Added on {done["at"][:10]}', items=dict(what='released'))
        out[-1]['month'] = done['month']
    takes = {s: x for s, x in ready(here).items() if s not in sides.off(c, 'reco')}
    runs = reco_month.listing(c, [s for s in subs if s not in sides.off(c, 'reco')])
    if runs:
        month = max(x['month'] for x in runs.values())
        here_ = {s: x for s, x in runs.items() if x['month'] == month}
        first = [s for s, x in runs.items() if x['later'] and sum(takes.get(s, {}).get(k, 0) for k in ('one', 'others', 'pairs'))]
        done = sum(x['done'] >= month for x in here_.values())
        opening = sum(not x['added'] and x['done'] < month for x in here_.values())  # nothing was added to these yet
        last = max(((x['at'], x['by']) for x in runs.values() if x['at']), default=None)
        card('Reconciliation month', done, None, f'of {len(here_):,} subnominals reconciled', 'reco-ready', 'wait' if first else 'info' if opening == len(here_) else 'good',
             f"Reconcile first: {', '.join(first[:4])}{' …' if len(first) > 4 else ''}" if first else 'Only the opening so far' if opening == len(here_) else f'{opening:,} with only their opening' if opening else 'Nothing nets to 0.00 in the others' if done < len(here_) else f'Last run on {last[0][:10]}' if last else '', items=dict(what='runs'))
        out[-1]['month'] = month
    if 'reports.ageing' not in off:
        past = {name: [0, 0] for name in PAST}
        for period, gl, n, v in here.by(by_doc, 'period', 'gl'):
            age = reports.bucket(gl, period, today, True)[0]
            for name, x in past.items():
                if age in PAST[name]:
                    x[0] += n
                    x[1] += v
        for name, (n, v) in past.items():
            card(name, n, v, unit, 'reports', 'wait' if n else 'good', share=n / count if count else None, items=dict(age=name))
    if 'reports.remarks' not in off:
        n, v = here.ask('count(*),coalesce(sum(v),0)', by_doc, "WHERE remark=''")[0]
        card('Without a final remark', n, v, unit, 'pool', 'wait' if n else 'good', share=n / count if count else None, items=dict(remark=BLANK))
    if 'ar.view' not in off:
        held = {bool(r[0]): r[1:] for r in c.execute(f"SELECT branch='SLP',count(*),sum({e.cents('aed')}) FROM item WHERE state='pending' AND sub IN ({some}) GROUP BY 1")}
        n, v = held.get(False, (0, 0))
        card('Receivables pending', n, v, 'invoices', 'ar', 'wait' if n else 'good', 'They wait for their documents' if n else 'None is waiting', items=dict(what='waiting'))
        if True in held:
            card('Manual items', *held[True], 'lines', 'ar-manual', 'wait', 'PAX Manual lines of SLP', items=dict(what='manual'))
    waits = c.execute(f"SELECT count(*) FROM offset_proposal WHERE state='pending' AND sub IN ({some})").fetchone()[0]
    credit = sides.credits(c)
    now, among, pairs, types = (sum(x[k] for x in takes.values()) for k in ('one', 'others', 'pairs', 'types'))
    where = {'credit' if s in credit else 'debit' for s, x in takes.items() if x['one'] or x['others'] or x['pairs']}
    if now or among or pairs or waits:
        said = [f'{n:,} {text}' for n, text in ((among, 'among Others'), (pairs, 'with a receivable, for approval'), (waits, 'proposals to approve'), (types, 'more only by Manual Reco')) if n]
        card('Ready to be reconciled', now + among + pairs, None, 'documents', 'reco-ready', 'info', ', '.join(said) or 'They net to 0.00', side=where.pop() if len(where) == 1 else '', items=dict(what='ready' if now + among + pairs else 'proposals'))
    if 'pool.gap' not in off:
        gap = [x['closing'] - x['open'] for s, x in of_gap.figures(c).items() if s in subs]
        if n := sum(map(bool, gap)):
            card('Differ from OF', n, sum(gap, e.ZERO) * 100, 'subnominals', 'pool-gap', 'bad', f'Of {len(subs):,} subnominals', items=dict(what='gap'))
    if 'entries.view' not in off:
        n, seen = c.execute(f"SELECT count(*),coalesce(sum(ref<>''),0) FROM entry WHERE {entries.WAITS} AND sub IN ({some})").fetchone()
        if n:
            card('Entries waiting for OF', n, None, 'entries', 'entries', 'info', f'{seen:,} seen in an OF file, not cleared yet' if seen else 'Not seen in OF yet', items=dict(what='entries'))
    if 'generate.balances' not in off:
        have = balances.held(c)
        due = [r['sub'] for r in c.execute(f'SELECT sub,last FROM scope WHERE active=1 AND sub IN ({some})') if (r['sub'], pool.next_month(r['last'])) not in have]
        if due:
            card('OF balance missing', len(due), None, 'subnominals', 'balances', 'wait', 'Without one for their next month', items=dict(what='balances'))
    return out


def _largest(here, by_doc, credit, most=TOP):
    found = here.ask(f"sub,k,inv,period,{'n' if by_doc else '1'},v,remark", by_doc, f'ORDER BY abs(v) DESC,sub,k LIMIT {most}')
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


def items(home, q, off=(), most=None):
    """What is behind a figure: see dash_items.py."""
    import dash_items
    return dash_items.items(home, q, off, most or dash_items.SHOWN)


@contextmanager
def _impact(home, q, off):
    """(line files with the table doc_class, today, young, the subnominals) for a request of the kind impact."""
    _, _, pick, given, _ = _asked(q, off)
    with sides.whole(), closing(offsets.connect(home)) as c, c, closing(e.db(home)) as i, linefiles.Lines(home, inputs=i, pool=c) as files:
        c.execute('BEGIN')
        subs, _ = _chosen(c, pick, given)
        impact.classify(files, c, i, _facts(home, c), subs, impact.Asked(q, off))
        yield files, years.age_day(c, q.get('asat')), q.get('young') or 'split', subs


def export(home, q, dest, off=()):
    """What the dashboard shows, as an Excel file: the figures of its chart, and its table where it has one. With items='1' the items behind
    one figure, all of them."""
    import report_style
    if q.get('kind') == 'impact':
        return _export_impact(home, q, dest, off)
    if q.get('items') == '1':
        import dash_items
        return dash_items.export(home, q, dest, off)
    d = read(home, dict(q, group='remark'), off)  # a download has the final remarks: the review comment is for the screen
    if d['kind'] == 'movement':
        return movement.export(d, dest)
    amount = lambda v: Decimal(v) if isinstance(v, str) and v else v
    facts = [('Information', d['title']), ('Subnominals', ', '.join(d['subs']) or 'None'), ('Counted by', 'Document' if d['by'] == 'doc' else 'Line'), ('Population', 'Open and pending lines now')]
    said = {'debit': 'Debit', 'credit': 'Credit'}
    with report_style.Book(dest, 'Dashboard', facts) as b:
        if d.get('cards'):
            b.sheet('Figures', ('Figure', 'How many', 'Counted in', 'AED', 'Meaning'), [[x['name'], x['n'], x['unit'], amount(x['aed']), x['note']] for x in d['cards']], (3,))
        ages = d.get('ages') or d.get('panels', {}).get('ages')
        if ages:
            heads = [a for a, *_ in ages['ages']]
            for i, name in ((1, 'Ageing by remark, AED'), (0, f'Ageing by remark, {d["unit"]}')):
                put = (lambda x: Decimal(x[1])) if i else (lambda x: x[0])
                b.sheet(name, ('Final remarks', *(f'{h} AED' if i else h for h in heads), 'Total AED' if i else 'Total', 'Oldest month'), [[r[0], *map(put, r[1]), put(r[2]), r[3]] for r in ages['rows']], list(range(1, len(heads) + 2)) if i else ())
        heads = ['Name'] + [h for s in d['sides'] for h in (f'{said[s]} {d["unit"]}', *(() if d.get('counts') else (f'{said[s]} AED',)))]
        step = 1 if d.get('counts') else 2
        b.sheet('By subnominal' if d['kind'] == 'glance' else 'By final remark' if d['kind'] == 'remark_age' else d['title'], heads, [[r[0], *(x for s in d['sides'] for x in ((lambda n, v: (n,) if step == 1 else (n, Decimal(v)))(*r[1].get(s, (0, '0.00')))))] for r in d['rows']], [i for i, h in enumerate(heads) if h.endswith('AED')])
        if d['comments']:
            b.sheet('By comment', ('Final remarks', 'Comment', d['unit'].capitalize(), 'AED'), _with_comments(home, q, off), (3,))
        if t := d.get('table'):
            at = [i for i, h in enumerate(t['headers']) if 'AED' in h]
            b.sheet('Details', t['headers'], [[Decimal(v) if i in at and v not in (None, '') else v for i, v in enumerate(r)] for r in t['rows']], at)
    return Path(dest).name


def _export_impact(home, q, dest, off):
    """The classes with their ageing, by subnominal, and every document; with items='1' the documents behind one figure alone."""
    import report_style
    d = read(home, dict(q, cards='0'), off)
    x, count, facts = d['impact'], d['unit'], [('Subnominals', ', '.join(d['subs']) or 'None'), ('Ages on', d['today']), *impact.facts_of(d)]
    if q.get('items') == '1':
        facts[2:2] = [(name, value) for name, value in (('Class', impact.CLASSES.get(q.get('cat'), ('',))[0]), ('Age', q.get('age')), ('Of subnominal', q.get('of'))) if value]
    with report_style.Book(dest, 'Impact on the open balance', facts) as b:
        if q.get('items') != '1':
            whole = x['total'][1][0] or 1
            b.sheet('Impact', ('Class', count.capitalize(), f'Of all {count} %', 'Net AED', 'Debit AED', 'Credit AED', 'Oldest month', 'Meaning', 'Made up of'),
                    [[r[0], r[2][0], Decimal(r[2][0] * 100) / whole, Decimal(r[2][1]), *map(Decimal, r[7]), r[3], r[5], '; '.join(f'{text}: {n:,}, AED {Decimal(v):,.2f}' for _, text, n, v in r[6])] for r in x['rows']], (2, 3, 4, 5))
            heads = [a for a, *_ in x['ages']]
            for at, name in ((1, 'Ageing, AED'), (0, f'Ageing, {count}')):
                put = (lambda y: Decimal(y[1])) if at else (lambda y: y[0])
                b.sheet(name, ('Class', *(f'{h} AED' if at else h for h in heads), 'Total AED' if at else 'Total'), [[r[0], *map(put, r[1]), put(r[2])] for r in x['rows']], list(range(1, len(heads) + 2)) if at else ())
            for at, name in ((1, 'By subnominal, AED'), (0, f'By subnominal, {count}')):
                put = (lambda y: Decimal(y[1])) if at else (lambda y: y[0])
                b.sheet(name, ('Subnominal', 'Side', *(f'{r[0]} AED' if at else r[0] for r in x['rows']), 'Total AED' if at else 'Total'),
                        [[s, side.capitalize(), *(put(by.get(r[4], [0, '0.00'])) for r in x['rows']), put(by[''])] for s, side, by in x['subs']], list(range(2, len(x['rows']) + 3)) if at else ())
        with _impact(home, q, off) as (files, today, young, _):
            impact.sheet(b, files, q if q.get('items') == '1' else {}, today, young)
    return Path(dest).name


def _lit(sub):
    return f"'{sub}'"
