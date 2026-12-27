"""The kind Impact of the Dashboard: where the open balance of some subnominals probably goes, and what would be left as a P&L impact.

It is worked out from what the system computed (computations.py): whether a document is in the files of the next month, what the registers
hold for it, and what other subnominals have open for it. No line is tagged, given an account or moved because of it, and WARNING says so
wherever the figures are shown.

Each open document of a subnominal, with its net amount, is in one class of CLASSES only:

    zero    its lines net to 0.00: it has no balance
    next    it is in the CCD or SLP of the next month; if asked for, also when only a linked ticket is (related.LINKED)
    open    the registers are not computed for it yet
    raf, lg, short, others, paid, both   the best match within the variance: of RAF, LG, Short / Over and EMD each by itself and all that
            hold the document in every combination, and of the other subnominals, the one whose amount differs least from the open one. At the
            same difference fewer registers win. EMD alone counts as Paid Seat, several together as both.
    paid    what is left and in the Paid Seat file (accepted refunds), whatever the amount; not when EMD has the document with another
            amount, unless that is asked for
    pl      all the rest: a possible P&L impact

The variance is the difference as a part of the open amount. The sign does not matter for the registers, as each has its own; the other
subnominals must have the opposite one, because only then would a transfer clear both. EMD is in FC: it is compared with the open FC when the
currency is the same, else with the open AED at the latest exchange rate that was uploaded, or the usual one of the open lines.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation

import engine as e
import linefiles
import other_subs
import rates
import register_values as rv
import reports

WARNING = 'This is not based on actual tagging. The system worked it out from the computed next month, registers and other subnominals. No line was tagged, posted or moved.'
# class: (name, what it means)
CLASSES = {
    'next': ('Next month', 'In the CCD or SLP of the next month'),
    'raf': ('RAF', 'The RAF amount matches within the variance'),
    'lg': ('LG', 'The LG amount matches within the variance'),
    'both': ('Registers combined', 'Several registers together match best'),
    'others': ('Other subnominals', 'Open with the opposite sign in another subnominal, within the variance'),
    'short': ('Short / Over', 'The Short / Over amount matches within the variance'),
    'paid': ('Paid Seat', 'The EMD value matches within the variance, or the document is in the Paid Seat file'),
    'zero': ('Nets to 0.00', 'Open lines that cancel out: no balance'),
    'open': ('Not computed yet', 'The registers were not computed for these documents'),
    'pl': ('Possible P&L impact', 'Nothing explains the balance'),
}
RARE = ('both', 'zero', 'open')  # shown only when they hold something
PARTS = {'own': 'itself', 'linked': 'by a linked ticket', 'emd': 'by EMD', 'file': 'by the Paid Seat file', 'far': 'in a register, but outside the variance', 'none': 'in no register',
         'noticket': 'without a ticket number', 'emdpaid': 'in Paid Seat, but EMD has another amount', '': ''}
BITS = {'raf': 1, 'lg': 2, 'short': 4, 'emd': 8, 'others': 16}
NAMES = {'raf': 'RAF', 'lg': 'LG', 'short': 'Short / Over', 'emd': 'EMD', 'others': 'Other subnominals'}
USUAL = '10'  # % of the open amount
_FILS = 'CAST(CAST({0} AS DECIMAL(20,2))*100 AS BIGINT)'
RULES = ('Lines of a document that cancel out have no balance: Nets to 0.00.',
         'Next month: the document is in the CCD or SLP of the next month. A linked ticket, its original or a reissued one, counts only when that is ticked.',
         'RAF, LG, Short / Over, EMD and the other subnominals: the amount that differs least from the open one wins, if it is within the variance. When a document is in several registers, their amounts are also tried together.',
         'The sign of a register does not matter. In another subnominal the document must be open with the opposite sign, as only then a transfer clears both.',
         'EMD alone counts as Paid Seat. It is in FC: it is compared with the open FC, or in AED when the currencies differ.',
         'Paid Seat: what is left, not in EMD, and in the Paid Seat file with an accepted refund, whatever the amount.',
         'All the rest is a possible P&L impact, also what has no ticket number.')
KINDS = (('next', 'Next month'), ('registers', 'Registers'), ('others', 'Other subnominals'))  # of computations.py


def _percent(text):
    """A variance as hundredths of a percent."""
    try:
        x = Decimal(str(text).strip().replace('%', ''))
    except InvalidOperation:
        x = Decimal(-1)
    if not 0 <= x <= 100 or x != x.quantize(Decimal('0.01')):
        raise ValueError('Enter the variance as a number from 0 to 100 with at most 2 decimals, for example 10 or 7.5.')
    return int(x * 100)


class Percent:
    """What is remembered of the choices: a variance, or some of them by register."""
    def __init__(self, several=False):
        self.several = several

    def __contains__(self, text):
        try:
            Asked({'pcts' if self.several else 'pct': text})
        except ValueError:
            return False
        return self.several or bool(text.strip())


class Asked:
    """What a request wants. pct: the variance for all; pcts: 'raf:5,lg:7.5' for some registers; linked, emdpaid: '1' for these ticks."""
    def __init__(self, q, off=()):
        every = _percent(q.get('pct') if str(q.get('pct') or '').strip() else USUAL)
        own = dict(x.split(':', 1) for x in str(q.get('pcts') or '').split(',') if ':' in x)
        if set(own) - set(BITS):
            raise ValueError('Choose one of the listed registers.')
        self.pct = {k: _percent(own[k]) if own.get(k, '').strip() else every for k in BITS}
        self.every, self.linked, self.emdpaid = every, q.get('linked') == '1', q.get('emdpaid') == '1'
        self.hide = {k for k, (_, _, part) in rv.REGISTERS.items() if part in off} | ({'others'} if 'pool.others' in off else set())

    def words(self):
        show = lambda n: f'{Decimal(n) / 100:f}'.rstrip('0').rstrip('.') + '%' if n % 100 else f'{n // 100}%'
        if len(set(self.pct.values())) == 1:
            return show(self.every if self.pct['raf'] == self.every else self.pct['raf'])
        return ', '.join(f'{NAMES[k]} {show(n)}' for k, n in self.pct.items())


def _registers(files, p, subs, ask):
    """The table reg(sub,n,…) of files.db: what the registers held for a document of a subnominal, by the last ten digits. The same document
    can be there with and without its airline code: the one with it goes first."""
    fils = lambda name: _FILS.format('v.' + name)
    first = lambda sql, there: f'first({sql} ORDER BY v.k DESC) FILTER ({there})'
    source = rv._source(files, p, set(subs)) or f'(SELECT {rv.SPEC.empty()} WHERE false)'
    has = lambda k: 'false' if k in ask.hide else 'true'
    files.db.execute(f"""CREATE TABLE reg AS SELECT v.sub,v.k%{rv.TEN} AS n,{','.join(f"{first(fils(k), f'{fils(k)}<>0 AND {has(k)}')} AS {k}" for k in ('raf', 'lg', 'short'))},
        {first('v.emd', f"v.emd IS NOT NULL AND {has('emd')}")} AS emd,{first("coalesce(v.ccy,'')", f"v.emd IS NOT NULL AND {has('emd')}")} AS ccy,{first(rv._read('paid'), f"{rv._read('paid')} IS NOT NULL AND {has('paid')}")} AS paid,
        {first("coalesce(v.pay_ccy,'')", f"{rv._read('paid')} IS NOT NULL AND {has('paid')}")} AS paid_ccy,
        max(coalesce(v.money,'')) AS money,{first(fils('fc'), 'v.fc IS NOT NULL')} AS fc,{first(fils('aed'), 'v.fc IS NOT NULL')} AS aed FROM {source} v GROUP BY 1,2""")


def _emd_in_aed(files, c):
    """The table emd(sub,n,v) of files.db: what EMD has for a document, in fils AED, NULL when a currency has no rate."""
    db = files.db
    db.execute('CREATE TABLE rate AS SELECT money AS c,median(abs(aed/fc)) AS r FROM reg WHERE length(money)=3 AND fc<>0 AND aed<>0 GROUP BY 1')
    latest = {}
    for (ccy, month), rate in rates.current(c).items():
        latest[ccy] = max(latest.get(ccy, ('', 0)), (month, float(rate)))
    if latest:
        db.execute('DELETE FROM rate WHERE c IN (SELECT unnest(?::VARCHAR[]))', [list(latest)])
        db.execute('INSERT INTO rate SELECT unnest(?::VARCHAR[]),unnest(?::DOUBLE[])', [list(latest), [r for _, r in latest.values()]])
    # Several currencies are one text, as register_values._mixed() writes it: EUR 1,020.50 + USD 10.00.
    db.execute("""CREATE TABLE emd AS WITH one AS (SELECT sub,n,money,fc,aed,ccy,unnest(CASE WHEN ccy='*' THEN string_split(emd,' + ') ELSE [emd] END) AS x FROM reg WHERE emd IS NOT NULL),
        two AS (SELECT sub,n,money,fc,aed,CASE WHEN ccy<>'*' THEN ccy WHEN strpos(x,' ')>0 THEN split_part(x,' ',1) ELSE '' END AS c,
            CAST(replace(regexp_extract(x,'(-?[0-9,]+[.][0-9]{2})$',1),',','') AS DECIMAL(18,2))*100 AS v FROM one)
        SELECT sub,n,CASE WHEN count(w)=count(*) THEN CAST(round(sum(w)) AS BIGINT) END AS v
        FROM (SELECT t.sub,t.n,CASE WHEN t.c='AED' THEN CAST(t.v AS DOUBLE) WHEN t.c IN ('',t.money) AND t.fc<>0 THEN CAST(t.v AS DOUBLE)*t.aed/t.fc ELSE CAST(t.v AS DOUBLE)*r.r END AS w FROM two t LEFT JOIN rate r ON r.c=t.c) GROUP BY 1,2""")


def classify(files, p, c, facts, subs, ask):
    """The table doc_class of files.db: every open document of the subnominals with its class. facts: from dashboard._facts(); p, c: the pool
    and the inputs; ask: an Asked.

    sub, k, period, gl, inv, remark, v (fils), n (lines), cat, part, mask (BITS of what it was compared with best), total and diff (fils of
    that), and what each register holds: raf, lg, short, emd, others in fils, emd_said and paid as text."""
    db, some = files.db, ','.join(map(linefiles.lit, subs)) or 'NULL'
    db.execute(f"CREATE TABLE d AS SELECT *,CASE WHEN regexp_full_match(k,'[0-9]{{10}}') THEN CAST(k AS BIGINT) END AS t FROM read_parquet({linefiles.lit(str(facts[1]))}) WHERE sub IN ({some})")
    _registers(files, p, subs, ask)
    _emd_in_aed(files, c)
    db.execute(f"CREATE TABLE oth AS SELECT sub,k%{rv.TEN} AS n,first({_FILS.format('oth')} ORDER BY k DESC) FILTER (oth IS NOT NULL) AS v FROM {other_subs.source(files, p, set(subs) if 'others' not in ask.hide else set())} GROUP BY 1,2")
    db.execute("""CREATE TABLE val AS SELECT d.*,r.n IS NOT NULL AS computed,r.raf,r.lg,r.short,e.v AS emd,o.v AS others,CASE WHEN r.ccy IN ('','*') THEN r.emd ELSE r.ccy||' '||r.emd END AS emd_said,
        CASE WHEN r.paid_ccy IN ('','*') THEN r.paid ELSE r.paid_ccy||' '||r.paid END AS paid FROM d LEFT JOIN reg r ON r.sub=d.sub AND r.n=d.t LEFT JOIN emd e ON e.sub=d.sub AND e.n=d.t LEFT JOIN oth o ON o.sub=d.sub AND o.n=d.t""")
    # Every combination of the registers that hold it. Those in AED have one sign convention and are added up as they are.
    masks = ','.join(f"({m},{bin(m).count('1')},{min(ask.pct[k] for k, b in BITS.items() if m & b)})" for m in range(1, 16))
    total = "abs(CASE WHEN m.mask&1>0 THEN raf ELSE 0 END+CASE WHEN m.mask&2>0 THEN lg ELSE 0 END+CASE WHEN m.mask&4>0 THEN short ELSE 0 END)+CASE WHEN m.mask&8>0 THEN abs(emd) ELSE 0 END"
    db.execute(f"""CREATE TABLE best AS WITH here AS (SELECT sub,k,v,raf,lg,short,emd,CASE WHEN raf<>0 THEN 1 ELSE 0 END+CASE WHEN lg<>0 THEN 2 ELSE 0 END+CASE WHEN short<>0 THEN 4 ELSE 0 END+CASE WHEN emd<>0 THEN 8 ELSE 0 END AS there FROM val WHERE v<>0),
        near_ AS (SELECT h.sub,h.k,h.v,m.mask,m.many,m.pct,{total} AS total FROM here h JOIN (VALUES {masks}) m(mask,many,pct) ON h.there>0 AND m.mask&h.there=m.mask
            UNION ALL SELECT sub,k,v,16,1,{ask.pct['others']},abs(others) FROM val WHERE v<0 AND others>0 OR v>0 AND others<0)
        SELECT sub,k,mask,CAST(total AS BIGINT) AS total,CAST(abs(abs(v)-total) AS BIGINT) AS diff,abs(abs(v)-total)*10000<=pct*abs(v) AS fits FROM near_
        QUALIFY row_number() OVER (PARTITION BY sub,k ORDER BY fits DESC,diff,many,mask)=1""")
    next_ = 'v.next OR v.linked' if ask.linked else 'v.next'
    paid = 'v.paid IS NOT NULL' + ('' if ask.emdpaid else ' AND v.emd_said IS NULL')
    db.execute(f"""CREATE TABLE doc_class AS SELECT x.*,CASE cat WHEN 'next' THEN CASE WHEN next THEN 'own' ELSE 'linked' END WHEN 'paid' THEN CASE WHEN fits THEN 'emd' ELSE 'file' END
            WHEN 'pl' THEN CASE WHEN t IS NULL THEN 'noticket' WHEN paid IS NOT NULL THEN 'emdpaid' WHEN mask IS NOT NULL OR emd_said IS NOT NULL THEN 'far' ELSE 'none' END ELSE '' END AS part,v AS whole
        FROM (SELECT v.*,b.mask,b.total,b.diff,coalesce(b.fits,false) AS fits,CASE WHEN v.v=0 THEN 'zero' WHEN {next_} THEN 'next' WHEN v.t IS NOT NULL AND NOT v.computed THEN 'open'
            WHEN b.fits THEN CASE b.mask WHEN 1 THEN 'raf' WHEN 2 THEN 'lg' WHEN 4 THEN 'short' WHEN 8 THEN 'paid' WHEN 16 THEN 'others' ELSE 'both' END WHEN {paid} THEN 'paid' ELSE 'pl' END AS cat
            FROM val v LEFT JOIN best b ON b.sub=v.sub AND b.k=v.k) x""")
    db.execute(f'CREATE TEMP VIEW open_line AS SELECT * FROM read_parquet({linefiles.lit(str(facts[0]))})')
    for name in ('d', 'reg', 'rate', 'emd', 'oth', 'val', 'best'):
        db.execute(f'DROP TABLE {name}')


def _where(q):
    """(condition, arguments) on doc_class for what is behind a figure: cat, part and of, a subnominal."""
    sql, args = 'true', []
    for name, known in (('cat', CLASSES), ('part', PARTS)):
        if q.get(name):
            if q[name] not in known:
                raise ValueError('Choose one of the listed classes.')
            sql, args = sql + f' AND {name}=?', [*args, q[name]]
    if q.get('mask'):
        if q['mask'] not in {str(n) for n in range(1, 16)}:
            raise ValueError('Choose one of the listed classes.')
        sql, args = sql + ' AND mask=?', [*args, int(q['mask'])]
    if q.get('of'):
        sql, args = sql + ' AND sub=?', [*args, e.normalize_sub(q['of'])]
    return sql, args


def state(home, subs):
    """How the computations stand that this uses: [[name, subnominals without it, those where it is out of date, oldest and newest time]]."""
    import computations
    cells = {r['sub']: r['cells'] for r in computations.listing(home)['rows'] if r['sub'] in subs}
    out = []
    for kind, name in KINDS:
        have = {s: x[kind] for s, x in cells.items() if kind in x}
        at = sorted(x['at'] for x in have.values() if x['state'] != 'never')
        by = lambda which: sorted((s for s, x in have.items() if x['state'] == which), key=lambda s: (len(s), s))
        out.append(dict(kind=kind, name=name, never=by('never'), late=by('late'), at=[at[0], at[-1]] if at else [], months=sorted({x['month'] for x in have.values() if x.get('month')}) if kind == 'next' else []))
    return out


def notes(ask, states):
    """What a reader has to know beside WARNING, as sentences."""
    named = lambda some: ', '.join(some[:6]) + (f' and {len(some) - 6} more' if len(some) > 6 else '')
    out = []
    for which, said in (('never', 'Not computed for {}: {}.'), ('late', 'Something changed since the computation for {}: {}.')):
        by = defaultdict(list)  # the computations that lack the same subnominals in one sentence
        for x in states:
            if x[which]:
                by[tuple(x[which])].append(x['name'])
        out += [said.format(named(subs), ', '.join(names)) for subs, names in by.items()]
    if off := [NAMES.get(k) or rv.REGISTERS[k][0] for k in (*rv.REGISTERS, 'others') if k in ask.hide]:
        out.append(f"Not looked at, because it is switched off for you: {', '.join(off)}.")
    return out


def figures(files, facts, by_doc, aged, credit):
    """dict(rows, total, ages, subs, sides) of doc_class. rows: a class each, [key, name, note, a cell for each age, all of it, oldest month,
    parts [[key, text, how many, AED]], debit, credit]. A cell is [how many, AED]. subs: [subnominal, side, {class: cell}, all of it].
    aged(period, gl): (age, whether that is old, its step), in the order of ages. sides: {class: {side: cell}}."""
    source = 'doc_class' if by_doc else (f"(SELECT c.cat,c.part,c.mask,l.sub,l.period,l.gl,l.v FROM read_parquet({linefiles.lit(str(facts[0]))}) l JOIN doc_class c ON c.sub=l.sub AND c.k=l.k)")
    found = files.db.execute(f'SELECT cat,part,CASE cat WHEN \'both\' THEN mask ELSE 0 END,sub,period,gl,count(*),CAST(sum(v) AS BIGINT) FROM {source} GROUP BY ALL').fetchall()
    signs = {r[0]: r[1:] for r in files.db.execute('SELECT cat,CAST(coalesce(sum(v) FILTER (v>0),0) AS BIGINT),CAST(coalesce(sum(v) FILTER (v<0),0) AS BIGINT) FROM doc_class GROUP BY cat').fetchall()}
    cell = lambda: [0, 0]
    ages, by, parts, subs, sides, oldest = {}, defaultdict(lambda: defaultdict(cell)), defaultdict(lambda: defaultdict(cell)), defaultdict(lambda: defaultdict(cell)), defaultdict(lambda: defaultdict(cell)), {}
    for cat, part, mask, sub, period, gl, n, v in found:
        age, old, step = aged(period, gl)
        ages[age] = [age, old, step]
        for x in (by[cat][age], parts[cat][part or mask], subs[sub][cat], sides[cat]['credit' if sub in credit else 'debit']):
            x[0] += n
            x[1] += v
        if period:
            oldest[cat] = min(oldest.get(cat, period), period)
    money = lambda x: [x[0], str(e.from_cents(x[1]))]
    add = lambda some: money([sum(x[i] for x in some) for i in (0, 1)])
    keys = [k for k in CLASSES if k not in RARE or k in by]
    words = lambda part: ' + '.join(NAMES[k] for k, b in BITS.items() if part & b) if isinstance(part, int) else PARTS[part]
    told = lambda cat: [[str(part), words(part), *money(x)] for part, x in sorted(parts[cat].items(), key=lambda y: (-y[1][0], str(y[0]))) if words(part)] if cat in parts else []
    return dict(ages=ages, by=by, keys=keys, cell=money, add=add, oldest=oldest, parts={k: told(k) for k in keys}, signs={k: [str(e.from_cents(x)) for x in signs.get(k, (0, 0))] for k in keys},
                subs={s: {k: money(x) for k, x in found.items()} | {'': add(found.values())} for s, found in subs.items()}, sides={k: {s: money(x) for s, x in sides[k].items()} for k in keys})


def read(home, p, c, subs, facts, q, by_doc, today, young, credit, off=()):
    """What dashboard.read() gives for this kind: rows for its chart, and impact with everything else."""
    import dashboard
    ask, labels = Asked(q, off), list(reports.age_labels(True))
    steps = {dashboard._aged(young, a): n if n <= 6 else 0 for n, a in enumerate(labels, 1)}
    old, known = {dashboard._aged(young, a) for a in dashboard.OLD}, {}

    def aged(period, gl):
        if (period, gl) not in known:
            name = dashboard._aged(young, reports.bucket(gl, period, today, True)[0])
            known[period, gl] = name, name in old, steps[name]
        return known[period, gl]
    with linefiles.Lines(home, inputs=c, pool=p) as files:
        classify(files, p, c, facts, subs, ask)
        f = figures(files, facts, by_doc, aged, credit)
    ages = [a for a in steps if steps[a] or a in f['ages']]
    rows = [[CLASSES[k][0], [f['cell'](f['by'][k].get(a, [0, 0])) for a in ages], f['add'](f['by'][k].values()), f['oldest'].get(k, ''), k, CLASSES[k][1], f['parts'][k], f['signs'][k]] for k in f['keys']]
    states = state(home, subs)
    every = [x for k in f['keys'] for x in f['by'][k].values()]
    return dict(rows=[[CLASSES[k][0], f['sides'][k] or {s: [0, '0.00'] for s in ['debit']}, dict(cat=k)] for k in f['keys']],
                impact=dict(warning=WARNING, notes=notes(ask, states), states=states, pct={k: n / 100 for k, n in ask.pct.items()}, every=ask.every / 100, names=NAMES, said=ask.words(), rules=RULES, explained=f['add']([x for k in f['keys'] if k not in ('pl', 'open', 'zero') for x in f['by'][k].values()]), linked=ask.linked, emdpaid=ask.emdpaid,
                            ages=[[a, a in old, steps[a]] for a in ages], rows=rows, total=[[f['add']([f['by'][k][a] for k in f['keys'] if a in f['by'][k]]) for a in ages], f['add'](every)],
                            subs=[[s, 'credit' if s in credit else 'debit', f['subs'].get(s, {'': [0, '0.00']})] for s in subs]))


# ---- the documents behind a figure -------------------------------------------------------------------

_MONEY = "CASE WHEN {0} IS NOT NULL THEN CAST(CAST(CAST({0} AS DECIMAL(20,2))/100 AS DECIMAL(18,2)) AS VARCHAR) END"
_FOUND = "CASE WHEN cat='next' AND part='linked' THEN 'Linked ticket' WHEN cat='next' THEN 'Next month' WHEN cat='paid' AND part='file' THEN 'Paid Seat' WHEN mask IS NULL THEN '' ELSE array_to_string(list_filter([" \
         + ','.join(f"CASE WHEN mask&{b}>0 THEN '{NAMES[k]}' END" for k, b in BITS.items()) + "],x->x IS NOT NULL),' + ') END"
_MATCH = f"CASE WHEN cat IN ('raf','lg','short','both','others','pl') OR part='emd' THEN {_MONEY.format('total')} END"
_VARY = "CASE WHEN mask IS NOT NULL AND whole<>0 AND (cat IN ('raf','lg','short','both','others','pl') OR part='emd') THEN printf('%.2f',100.0*diff/abs(whole)) END"
CLASS = 'CASE cat ' + ' '.join(f'WHEN {linefiles.lit(k)} THEN {linefiles.lit(name)}' for k, (name, _) in CLASSES.items()) + ' END'
WHY = 'CASE part ' + ' '.join(f'WHEN {linefiles.lit(k)} THEN {linefiles.lit(name[:1].upper() + name[1:])}' for k, name in PARTS.items() if name) + " ELSE '' END"
# heading: SQL on doc_class; the first ones are on the screen, all of them in the Excel file. {age}: a function of the period and GL date.
COLUMNS = (('Document', 'k'), ('Subnominal', 'sub'), ('Class', CLASS), ('Oldest month', 'period'), ('Age', '{age}'), ('Lines', 'CAST(n AS INTEGER)'), ('AED', _MONEY.format('v')), ('Compared with', '{found}'), ('Its AED', _MATCH),
           ('Variance %', _VARY), ('Final remarks', 'remark'), ('Detail', WHY), ('Invoice', 'inv'), ('RAF AED', _MONEY.format('raf')), ('LG AED', _MONEY.format('lg')), ('Short / Over AED', _MONEY.format('short')), ('EMD', 'emd_said'),
           ('EMD in AED', _MONEY.format('emd')), ('Paid Seat', 'paid'), ('Other subnominals AED', _MONEY.format('others')))
SCREEN = 11


def _ages(files, today, young, there):
    """The table age(p,g,a) of files.db: how old each month and GL date is."""
    import dashboard
    pairs = files.db.execute(f'SELECT DISTINCT period,gl FROM {there}').fetchall()
    names = [dashboard._aged(young, reports.bucket(g, p, today, True)[0]) for p, g in pairs]
    files.db.execute('CREATE OR REPLACE TABLE age AS SELECT unnest(?::VARCHAR[]) AS p,unnest(?::VARCHAR[]) AS g,unnest(?::VARCHAR[]) AS a', [[p for p, _ in pairs], [g for _, g in pairs], names])


def _source(q, today, young, files):
    """(relation, condition, arguments) of the documents behind a figure, or of their lines when lines are counted."""
    import dashboard
    there = 'doc_class'
    if q.get('by') == 'line':  # each with its own month and amount, as figures() adds them up
        there = 'line_class'
        files.db.execute('CREATE OR REPLACE TEMP VIEW line_class AS SELECT c.* REPLACE (l.period AS period,l.gl AS gl,l.v AS v,1 AS n,l.inv AS inv,l.remark AS remark) FROM open_line l JOIN doc_class c ON c.sub=l.sub AND c.k=l.k')
    _ages(files, today, young, there)
    where, args = _where(q)
    if q.get('age'):
        if q['age'] not in dashboard.AGES:
            raise ValueError('Choose one of the ages.')
        where, args = where + ' AND a=?', [*args, q['age']]
    return f'(SELECT c.*,age.a FROM {there} c JOIN age ON age.p=c.period AND age.g=c.gl)', where, args


def items(files, q, today, young, most):
    """The documents behind a figure, the largest first: dict(headers, rows, total, aed)."""
    source, where, args = _source(q, today, young, files)
    total, aed = files.db.execute(f'SELECT count(*),CAST(coalesce(sum(v),0) AS BIGINT) FROM {source} WHERE {where}', args).fetchone()
    some = [(h, sql.replace('{age}', 'a').replace('{found}', f"coalesce(nullif({_FOUND},''),{WHY})")) for h, sql in COLUMNS[:SCREEN] if h != 'Class' or not q.get('cat')]
    rows = files.db.execute(f"SELECT {','.join(sql for _, sql in some)} FROM {source} WHERE {where} ORDER BY abs(v) DESC,sub,k LIMIT {int(most)}", args).fetchall()
    return dict(headers=[h for h, _ in some], rows=[list(r) for r in rows], total=total, aed=str(e.from_cents(aed)), unit='lines' if q.get('by') == 'line' else 'documents')


def sheet(book, files, q, today, young):
    """Every document behind a figure, or all, as a sheet."""
    source, where, args = _source(q, today, young, files)
    heads = [h for h, _ in COLUMNS]
    money = [i for i, h in enumerate(heads) if 'AED' in h or h == 'Variance %']
    book.sheet('Lines' if q.get('by') == 'line' else 'Documents', heads, lambda cells: cells.rows(files.db.cursor(), [sql.replace('{age}', 'a').replace('{found}', _FOUND) for _, sql in COLUMNS], f'FROM {source} WHERE {where} ORDER BY abs(v) DESC,sub,k', args, whole=[heads.index('Lines')]), money)


def facts_of(d):
    """The cover of the Excel file, from what read() gave."""
    x = d['impact']
    return [('Please note', x['warning']), ('Variance', x['said'] + ' of the open amount'), ('Next month', 'Also by a linked ticket' if x['linked'] else 'The document itself'),
            ('Paid Seat', 'Also where EMD has another amount' if x['emdpaid'] else 'Not where EMD has another amount'),
            *((s['name'] + ' computed', ' to '.join(dict.fromkeys(s['at'])) or 'Not computed') for s in x['states']), *(('Note', n) for n in x['notes'])]
