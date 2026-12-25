"""What LG, RAF, Short / Over, Paid Seat and EMD hold for the open documents.

Information beside the exceptions, as the original ticket is: no line is matched, given an account or posted because of it.

Each register has two values for a document, that of the document itself and that of its related documents together. Related are the other
tickets of its reissue chain, as the Reissue Pool links them now, so these values always come after the reissue links. LG, RAF and Short /
Over are in AED. Paid Seat and EMD are in FC, EMD by coupon, 1 to 4, and in total. A value is empty where the register has no line.

Beside them is the conjunction ticket: the next or the previous number, open too and with the other sign, as open_checks.py has it. Of that
ticket the open AED and FC are shown.

An FC is shown as an amount when it is in the currency of the exception, and with its currency code when it is in another one. Amounts of
different currencies are never added up: each is named. Paid Seat files do not say a currency.

page() has the values for the lines of a page of the pool list, beside() for the lines of an Excel file, and compute() for every open
document, in files in a folder of this run of the app, so that the screen can turn its pages (rows, export). Nothing is stored in the
workspace. Each register is read once, however many documents are asked for. Months in the archive are not read.
"""
import shutil
import uuid
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import archive
import datastore
import emd
import engine as e
import linefiles
import offsets
import pool
import related
import report_style
import short_over
import ticket360
import tickets

# key: (name, currency of its amounts, its part in features.py)
REGISTERS = {'lg': ('LG', 'AED', 'lg.view'), 'raf': ('RAF', 'AED', 'raf.view'), 'short': ('Short / Over', 'AED', 'short.view'), 'paid': ('Paid Seat', 'FC', 'paid.view'), 'emd': ('EMD', 'FC', 'emd.view')}
COUPONS = emd.COUPONS
TEN = tickets.TEN
SEP = '\x1f'
FEW = 200         # tickets that are named one by one in a question
PAGE = 200        # lines of a page at most
CHUNK = 100_000   # open lines read at a time
SLICE = 400_000   # documents put together at a time
FETCH = 50 * 2**20  # bytes of register files that may come from a shared folder without anybody asking for them
PLAIN = 'CAST(CAST(CAST({0} AS DECIMAL(20,2))/100 AS DECIMAL(18,2)) AS VARCHAR)'
MONEY = "format('{{:,.2f}}',CAST({0} AS DOUBLE)/100)"
TICKET = "regexp_full_match(trim({0}),'([0-9]{{3}}-?)?[0-9]{{10}}')"
KEY = "CAST('1'||replace(trim({0}),'-','') AS BIGINT)"  # a ticket as the number its digits make with a 1 before them, as in tickets.py
OPEN = "i.state IN ('open','pending') AND i.doc<>''"


def columns(hide=(), home=None):
    """The columns beside an exception: [(heading above them, [(key, heading by itself, heading below that one)])]. hide: registers that are
    left out, 'reissue' for the related documents and 'conjunction' for the conjunction ticket. home: without those nothing is loaded for."""
    hide = {*hide, *(empty(home) if home else ())}
    out, sides = [], (('', 'doc', 'Document', 'this document'), ('_r', 'related', 'Related', 'related documents'))[:1 if 'reissue' in hide else 2]
    for key, (name, ccy, _) in REGISTERS.items():
        if key == 'emd' and key not in hide:
            out += [(f'EMD FC, {words}', [*((c + end, f'EMD {word} coupon {i} FC', f'Coupon {i}') for i, c in enumerate(COUPONS, 1)), ('emd' + end, f'EMD {word} total FC', 'Total')]) for end, word, _, words in sides]
        elif key not in hide:
            out.append((f'{name} {ccy}', [(key + end, f'{name} {word} {ccy}', short) for end, word, short, _ in sides]))
    if 'conjunction' not in hide:
        out.append(('Conjunction ticket', [('next', 'Conjunction ticket', 'Ticket'), ('next_aed', 'Conjunction AED', 'AED'), ('next_fc', 'Conjunction FC', 'FC')]))
    return out


def _emd(key):
    """Whether a column has FC with a currency, and the column that names it."""
    return ('ccy_r' if key.endswith('_r') else 'ccy') if key.removesuffix('_r') in (*COUPONS, 'emd') else 'next_ccy' if key == 'next_fc' else ''


# ---- which registers there are -----------------------------------------------------------------------

def _schemas(c):
    for schema in (ticket360.schema, emd.schema, related.paid_schema, short_over.schema):  # for a register nobody has used yet
        schema(c)


def _in_use(c, key):
    """(table, uploads that are not in the archive) of a register that is kept in line files."""
    if key in ('lg', 'raf'):
        return 'ref_line', ticket360.uploads(c, REGISTERS[key][0])
    if key == 'emd':
        return 'emd_row', emd.uploads(c)
    return 'paid_row', linefiles.used(c, 'paid_row', [r[0] for r in c.execute('SELECT id FROM paid_file')])


def empty(home):
    """The registers without a line in use. It is asked with each page of the pool list, so it only reads."""
    own = dict(lg='ref_upload', raf='ref_upload', short='soc_line', emd='emd_file', paid='paid_file')

    def loaded(key):
        if own[key] not in there:
            return False
        if key == 'short':
            return bool(c.execute('SELECT 1' + short_over.OPEN + ' LIMIT 1').fetchone())
        table, uploads = _in_use(c, key)
        return any(counts[table].get(x) for x in uploads)
    with closing(e.db(home)) as c:
        there = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts = {t: linefiles.counts(c, t) for t in ('ref_line', 'emd_row', 'paid_row')} if linefiles.CATALOG in there else dict.fromkeys(('ref_line', 'emd_row', 'paid_row'), {})
        return {k for k in REGISTERS if not loaded(k)}


def at_hand(home):
    """Whether the columns start switched on beside the pool list, until this PC chooses: a register is loaded, and at most a little of the
    files has to be copied from a shared folder first."""
    keys = [k for k in REGISTERS if k not in empty(home)]
    if not keys:
        return False
    with closing(e.db(home)) as c, closing(pool.db(home)) as p:
        parts = [(c, *_in_use(c, k)) for k in keys if k != 'short'] + [(p, 'ticket_link', None)]
        return sum(r[4] for c_, table, uploads in parts for r in linefiles.listed(c_, table, uploads) if not (linefiles.folder(home, table) / r[2]).is_file()) <= FETCH


def note(home, hide=()):
    """What the values are without: months in the archive, and the coupons of EMD files of an earlier version until they are read. Or ''."""
    late = 0
    if 'emd' not in hide:
        with closing(e.db(home)) as c:
            emd.schema(c)
            late = len(emd.unread(c))
    return ' '.join(filter(None, (archive.notes(home, *(REGISTERS[k][0] for k in ('lg', 'raf', 'paid', 'emd') if k not in hide), *(() if 'reissue' in hide else ['Reissue'])),
                                  late and f'{late} EMD {"file" if late == 1 else "files"} of an earlier version {"has" if late == 1 else "have"} only totals here until Compute registers reads {"its" if late == 1 else "their"} coupons.')))


# ---- the values of some tickets ----------------------------------------------------------------------

def _code(sql):
    """The airline code of a stored ticket as a number, NULL without one."""
    return f"CASE WHEN length({sql})=3 THEN try_cast({sql} AS INTEGER) END"


def _hits(files, c, key, wanted, few):
    """SQL for the lines of a register with one of the wanted ticket numbers, '' when it has none: n, code, v in fils; for EMD also id, ccy
    and the coupons. few: the numbers themselves when they are not many."""
    db = files.db
    if key == 'short':
        # A few are found by an index, without their airline code and with it.
        marks, asked = ','.join('?' * len(few)), [f'{n:010d}' for n in few]
        ways = [(f' AND l.doc IN ({marks})', asked), (f' AND length(l.doc)=13 AND substr(l.doc,-10) IN ({marks})', asked)] if few else [(" AND l.doc<>''", [])]
        text = files.listed('d', [r[0] for way, args in ways for r in c.execute(f"SELECT group_concat(l.doc||char(31)||{e.cents('l.aed')},char(10)){short_over.OPEN}{way} GROUP BY b.id", args)])
        if not text:
            return ''
        db.execute(f"CREATE OR REPLACE TEMP TABLE short_open AS SELECT CAST(right(p[1],10) AS BIGINT) AS n,{_code('left(p[1],length(p[1])-10)')} AS code,CAST(p[2] AS BIGINT) AS v "
                   f"FROM (SELECT string_split(d,'{SEP}') AS p FROM {text}) WHERE regexp_full_match(p[1],'([0-9]{{3}})?[0-9]{{10}}')")
        return f'SELECT * FROM short_open WHERE n IN {wanted}'
    table, uploads = _in_use(c, key)
    source = files.source(table, uploads)
    if not source:
        return ''
    fils = {k: sql for k, (_, sql) in linefiles.TABLES[table].numbers().items()}
    if key == 'emd':  # by its own number or by the ticket it belongs to
        return ' UNION ALL '.join(f"SELECT {col}_n AS n,{_code(col + '_c')} AS code,{fils['fc']} AS v,{','.join(f'{fils[k]} AS {k}' for k in COUPONS)},coalesce(ccy,'') AS ccy,CAST(file AS BIGINT)*{TEN}+line AS id "
                                  f"FROM {source} WHERE {col}_n IN {wanted}" for col in ('emd', 'ticket'))
    if key == 'paid':
        return f"SELECT ticket_n AS n,{_code('ticket_c')} AS code,{fils['fc']} AS v FROM {source} WHERE ticket_n IN {wanted}"
    return f"SELECT doc_n AS n,{_code('carrier')} AS code,{fils['aed']} AS v FROM {source} WHERE doc_n IN {wanted}"


def _mixed(name, ccy='ccy'):
    """SQL over the currencies of a group: its amount as text, or each with its code when there are several."""
    return (f"CASE WHEN count(*)=1 THEN {PLAIN.format(f'any_value({name})')} ELSE string_agg(CASE {ccy} WHEN '' THEN '' ELSE {ccy}||' ' END||{MONEY.format(name)},' + ' ORDER BY {ccy}) FILTER ({name} IS NOT NULL) END")


def values(files, c, keys, chains=True, say=lambda text: None):
    """For the tickets in the table want(k) of files.db: the tables r_<register>(k,v,v_r), amounts in fils, of the document and of its related
    ones; r_emd with texts and currencies (k,ccy,c1..c4,v and the same with _r); and kin(k,first,many), the related documents.

    What the related documents have is worked out as that of the whole family without the part of the document, so that a family of very many
    tickets, as a wrong file can make one, takes no more than its lines."""
    db, code = files.db, lambda k: f'CASE WHEN {k}>={1000 * TEN} THEN {k}//{TEN}-1000 END'
    _schemas(c)
    if chains:
        db.execute('CREATE OR REPLACE TEMP TABLE asked AS SELECT k FROM want')
        tickets.climb(files, either=True)
        tickets.below(files)
    else:
        db.execute('CREATE OR REPLACE TEMP TABLE top(k BIGINT,t BIGINT)')
        db.execute('CREATE OR REPLACE TEMP TABLE family(t BIGINT,m BIGINT)')
    db.execute(f'CREATE OR REPLACE TEMP TABLE who AS SELECT w.k,w.k%{TEN} AS n,t.t FROM want w LEFT JOIN top t ON t.k=w.k')
    # What is looked for: the document itself (own, g its ticket), and each number of its family (g the first ticket of the family).
    db.execute(f"""CREATE OR REPLACE TEMP TABLE ask AS SELECT true AS own,k AS g,n,{code('k')} AS code FROM who
        UNION ALL SELECT false,t,m%{TEN},CASE WHEN min({code('m')})=max({code('m')}) THEN min({code('m')}) END FROM family GROUP BY t,m%{TEN}""")
    db.execute(f"""CREATE OR REPLACE TABLE kin AS WITH least AS (SELECT t,min(m) AS a FROM family GROUP BY t), size AS (SELECT f.t,any_value(l.a) AS a,min(f.m) FILTER (f.m%{TEN}<>l.a%{TEN}) AS b,count(DISTINCT f.m%{TEN}) AS many FROM family f JOIN least l ON l.t=f.t GROUP BY f.t)
        SELECT w.k,CASE WHEN s.a%{TEN}=w.n THEN s.b ELSE s.a END AS first,s.many-1 AS many FROM who w JOIN size s ON s.t=w.t WHERE s.many>1""")
    for name in ('asked', 'top', 'family'):
        db.execute(f'DROP TABLE IF EXISTS {name}')
    few = [r[0] for r in db.execute(f'SELECT DISTINCT n FROM ask LIMIT {FEW + 1}').fetchall()]
    if len(few) > FEW:
        db.execute('CREATE OR REPLACE TEMP TABLE number AS SELECT DISTINCT n FROM ask')
    wanted, few = ('(SELECT n FROM number)', ()) if len(few) > FEW else ('(' + (','.join(map(str, few)) or 'NULL') + ')', few)
    for key in REGISTERS:
        found = _hits(files, c, key, wanted, few) if key in keys else ''
        if found:
            say(f'Reading {REGISTERS[key][0]}')
        more = f",{','.join(f'0::BIGINT AS {k}' for k in COUPONS)},'' AS ccy,0::BIGINT AS id" if key == 'emd' else ''
        db.execute('CREATE OR REPLACE TEMP TABLE hit AS ' + (found or f'SELECT * FROM (SELECT 0::BIGINT AS n,0 AS code,0::BIGINT AS v{more}) WHERE false'))
        # The same ten digits of two airlines: a document without its code does not say which one it means.
        db.execute('CREATE OR REPLACE TEMP TABLE unclear AS SELECT n FROM hit GROUP BY n HAVING min(code)<>max(code)')
        joined = 'FROM ask a JOIN hit h ON h.n=a.n AND (a.code IS NULL OR h.code IS NULL OR a.code=h.code) WHERE NOT (a.code IS NULL AND a.n IN (SELECT n FROM unclear))'
        if key == 'emd':
            _emd_values(db, joined)
            continue
        db.execute(f'CREATE OR REPLACE TEMP TABLE part AS SELECT a.own,a.g,a.n,sum(h.v) AS v,count(*) AS lines {joined} GROUP BY 1,2,3')
        db.execute(f"""CREATE OR REPLACE TABLE r_{key} AS SELECT * FROM (SELECT w.k,CAST(o.v AS BIGINT) AS v,CASE WHEN f.lines>coalesce(m.lines,0) THEN CAST(f.v-coalesce(m.v,0) AS BIGINT) END AS v_r FROM who w
            LEFT JOIN part o ON o.own AND o.g=w.k LEFT JOIN (SELECT g,sum(v) AS v,sum(lines) AS lines FROM part WHERE NOT own GROUP BY g) f ON f.g=w.t LEFT JOIN part m ON NOT m.own AND m.g=w.t AND m.n=w.n) WHERE v IS NOT NULL OR v_r IS NOT NULL""")
    for name in ('hit', 'unclear', 'number', 'short_open', 'part', 'ask', 'who'):
        db.execute(f'DROP TABLE IF EXISTS {name}')


def _emd_values(db, joined):
    """r_emd of values(). An EMD line is found by its own number and by its ticket: it counts once, and with the document when one is that of the document."""
    names = (*COUPONS, 'v')
    total = lambda t: f"any_value({t}.ccy) AS ccy," + ','.join(f'any_value({t}.{n}) AS {n}' for n in names)
    whole = 'count(*) AS lines,' + ','.join(f'sum({n}) AS {n},count({n}) AS n_{n}' for n in names)
    db.execute(f'CREATE OR REPLACE TEMP TABLE part AS SELECT g AS k,true AS own,ccy,{",".join(f"sum({n}) AS {n}" for n in names)} FROM (SELECT a.g,h.id,{total("h")} {joined} AND a.own GROUP BY 1,2) GROUP BY 1,3')
    # The lines of each family, ways: by how many of its numbers. From them those of the document: found by its number alone, or its own.
    db.execute(f'CREATE OR REPLACE TEMP TABLE kept AS SELECT a.g AS t,h.id,count(DISTINCT a.n) AS ways,min(a.n) AS n,{total("h")} {joined} AND NOT a.own GROUP BY 1,2')
    db.execute(f'CREATE OR REPLACE TEMP TABLE its AS SELECT DISTINCT w.k,w.t,h.id {joined.replace("WHERE", "JOIN who w ON w.k=a.g WHERE", 1)} AND a.own AND w.t IS NOT NULL')
    db.execute(f"""CREATE OR REPLACE TEMP TABLE less AS SELECT k,ccy,{whole} FROM (SELECT w.k,f.* FROM who w JOIN kept f ON f.t=w.t AND f.n=w.n AND f.ways=1
        UNION SELECT i.k,f.* FROM its i JOIN kept f ON f.t=i.t AND f.id=i.id) GROUP BY 1,2""")
    db.execute(f"""INSERT INTO part SELECT w.k,false,a.ccy,{','.join(f'CASE WHEN a.n_{n}>coalesce(b.n_{n},0) THEN a.{n}-coalesce(b.{n},0) END' for n in names)}
        FROM who w JOIN (SELECT t,ccy,{whole} FROM kept GROUP BY 1,2) a ON a.t=w.t LEFT JOIN less b ON b.k=w.k AND b.ccy=a.ccy WHERE a.lines>coalesce(b.lines,0)""")
    for name in ('hit', 'kept', 'its', 'less'):
        db.execute(f'DROP TABLE IF EXISTS {name}')
    sides = (f"SELECT k,CASE WHEN count(*)=1 THEN any_value(ccy) ELSE '*' END AS money,{','.join(f'{_mixed(n)} AS {n}' for n in names)} FROM part WHERE {own} GROUP BY k" for own in ('own', 'NOT own'))
    db.execute(f"CREATE OR REPLACE TABLE r_emd AS SELECT coalesce(a.k,b.k) AS k,a.money AS ccy,b.money AS ccy_r,{','.join(f'a.{n} AS {n},b.{n} AS {n}_r' for n in names)} FROM ({next(sides)}) a FULL JOIN ({next(sides)}) b ON a.k=b.k")


def _joined(k):
    """({column: SQL}, joins) that read the tables of values() for the ticket k: amounts as text."""
    cells = {key + end: PLAIN.format(f'r_{key}.v{end}') for key in REGISTERS if key != 'emd' for end in ('', '_r')}
    cells.update({('emd' if n == 'v' else n) + end: f'r_emd.{n}{end}' for n in (*COUPONS, 'v', 'ccy') for end in ('', '_r')})
    return cells, ' '.join(f'LEFT JOIN r_{key} ON r_{key}.k={k}' for key in REGISTERS)


# ---- conjunction tickets -----------------------------------------------------------------------------

def conjunctions(db):
    """The table beside(k,sub,next,next_aed,next_fc,next_ccy) for the documents in mine(k,sub): the conjunction tickets among the open lines in
    near(k,sub,aed,fc,ccy). As in open_checks: consecutive numbers with amounts of opposite signs, of one subnominal when both have lines in one."""
    code = lambda t: f'{t}.k//{TEN}'  # 1 without an airline code
    db.execute('CREATE OR REPLACE TEMP TABLE part AS SELECT k,sub,ccy,sum(aed) AS aed,CASE WHEN count(fc)=count(*) THEN sum(fc) END AS fc FROM near GROUP BY k,sub,ccy')
    db.execute(f'CREATE OR REPLACE TEMP TABLE total AS SELECT k,k%{TEN} AS n,sub,sum(aed) AS aed FROM part GROUP BY k,sub')
    db.execute(f"""CREATE OR REPLACE TEMP TABLE pair AS SELECT a.k AS a,b.k AS b FROM (SELECT DISTINCT t.k,n,unnest([1,-1]) AS way FROM total t WHERE t.k IN (SELECT k FROM mine)) a
        JOIN (SELECT DISTINCT k,n FROM total) b ON b.n=a.n+a.way AND ({code('a')}={code('b')} OR {code('a')}=1 OR {code('b')}=1)""")
    db.execute("""CREATE OR REPLACE TEMP TABLE found AS SELECT x.k,x.sub,y.k AS other,y.sub AS there,y.aed FROM (SELECT a,b,bool_or(x.sub=y.sub) AS same FROM pair JOIN total x ON x.k=a JOIN total y ON y.k=b GROUP BY a,b) p
        JOIN total x ON x.k=p.a JOIN total y ON y.k=p.b AND (y.sub=x.sub OR NOT p.same) JOIN mine m ON m.k=x.k AND m.sub=x.sub WHERE x.aed<0 AND y.aed>0 OR x.aed>0 AND y.aed<0""")
    db.execute(f"""CREATE OR REPLACE TABLE beside AS WITH money AS (SELECT f.k,f.sub,p.ccy,CASE WHEN count(p.fc)=count(*) THEN sum(p.fc) END AS fc FROM found f JOIN part p ON p.k=f.other AND p.sub=f.there GROUP BY f.k,f.sub,p.ccy)
        SELECT a.*,b.next_fc,b.next_ccy FROM (SELECT k,sub,string_agg(substr(CAST(other AS VARCHAR),2)||CASE WHEN there=sub THEN '' ELSE ' in '||there END,', ' ORDER BY other,there) AS next,{PLAIN.format('sum(aed)')} AS next_aed FROM found GROUP BY k,sub) a
        JOIN (SELECT k,sub,{_mixed('fc')} AS next_fc,CASE WHEN count(*)=1 THEN any_value(ccy) ELSE '*' END AS next_ccy FROM money GROUP BY k,sub) b ON b.k=a.k AND b.sub=a.sub""")
    for name in ('part', 'total', 'pair', 'found', 'near'):
        db.execute(f'DROP TABLE IF EXISTS {name}')


def _fils(sql):
    return f'CAST(CAST(try_cast({sql} AS DECIMAL(18,2)) AS DECIMAL(20,2))*100 AS BIGINT)'


def _give(files, name, rows):
    """The table name(sub,k,aed,fc,ccy,mine,plain) of files.db from texts of open lines, many in each. plain: no Exchange Impact line."""
    found = files.listed('d', rows)
    files.db.execute(f'CREATE OR REPLACE TABLE {name}(sub VARCHAR,k BIGINT,aed BIGINT,fc BIGINT,ccy VARCHAR,mine BOOLEAN,plain BOOLEAN)')
    if found:
        fc = _fils("nullif(trim(p[4]),'')")
        files.db.execute(f"INSERT INTO {name} SELECT p[1],{KEY.format('p[2]')},{_fils('p[3]')},{fc},upper(trim(p[5])),p[6]='1',p[7]='1' FROM (SELECT string_split(d,'{SEP}') AS p FROM {found}) WHERE {TICKET.format('p[2]')}")


_CELL = '||char(31)||'.join(("i.sub", "replace(i.doc,char(10),' ')", 'i.aed', "coalesce(i.fc,'')", "coalesce(i.ccy,'')"))
_PLAIN = "CASE WHEN coalesce(i.branch,'')='Exchange Impact' THEN 0 ELSE 1 END"


def _open_lines(p, mine='1', args=(), say=lambda text: None):
    """The open lines of the pool on p as texts for _give(). mine: SQL that says which of them are asked for."""
    last = done = 0
    while True:
        rows, n, last_ = p.execute(f"SELECT group_concat(t,char(10)),count(*),max(id) FROM (SELECT i.id AS id,{_CELL}||char(31)||({mine})||char(31)||{_PLAIN} AS t FROM item i WHERE i.id>? AND +{OPEN} ORDER BY i.id LIMIT {CHUNK})", (*args, last)).fetchone()
        if not n:
            return
        last, done = last_, done + n
        say(f'Reading the open lines, {done:,}')
        yield rows


# ---- beside the lines of a page ----------------------------------------------------------------------

def _named(ccy, value):
    return None if value is None else f'{ccy} {Decimal(value):,.2f}'


def _shown(value, ccy, own):
    """An FC beside a line in the currency own: with its code when it is in another one."""
    return value if ccy in ('', '*', None, own) else _named(ccy, value)


def page(home, lines, hide=()):
    """The values for the few lines of a page, [subnominal, document, currency] each: {key of columns(): value} for each line, only what is there."""
    keys, tick = [k for _, some in columns(hide) for k, _, _ in some], {}
    for sub, doc, _ in lines[:PAGE]:
        if t := tickets.ticket(str(doc or '')):
            tick[str(doc)] = int('1' + t)
    if not keys or not tick:
        return [{} for _ in lines]
    with closing(e.db(home)) as c, closing(pool.db(home)) as p, linefiles.Lines(home, inputs=c, pool=p) as files:
        db, want = files.db, sorted(set(tick.values()))
        db.execute('CREATE TABLE want AS SELECT unnest(?::BIGINT[]) AS k', [want])
        values(files, c, [k for k in REGISTERS if k not in hide], 'reissue' not in hide)
        cells, joins = _joined('w.k')
        names = [*cells]
        got = {r[0]: dict(zip(names, r[1:])) for r in db.execute(f"SELECT w.k,{','.join(cells.values())} FROM want w {joins}").fetchall()}
        near = {}
        if 'conjunction' not in hide:
            db.execute('CREATE TABLE mine(k BIGINT,sub VARCHAR)')
            db.executemany('INSERT INTO mine VALUES(?,?)', sorted({(tick[str(doc)], sub) for sub, doc, _ in lines if str(doc) in tick}))
            numbers = sorted({f'{(k % TEN + way) % TEN:010d}' for k in want for way in (-1, 0, 1)})
            marks = ','.join('?' * len(numbers))
            text = f"SELECT group_concat({_CELL}||char(31)||'1'||char(31)||{_PLAIN},char(10)) FROM item i WHERE +{OPEN} AND "
            _give(files, 'line', [r[0] for where in (f'i.doc IN ({marks})', f'length(i.doc)>=13 AND substr(i.doc,-10) IN ({marks})') for r in p.execute(text + where, numbers)])
            db.execute('CREATE TABLE near AS SELECT k,sub,aed,fc,ccy FROM line WHERE plain')
            conjunctions(db)
            near = {(r[0], r[1]): dict(zip(('next', 'next_aed', 'next_fc', 'next_ccy'), r[2:])) for r in db.execute('SELECT k,sub,next,next_aed,next_fc,next_ccy FROM beside').fetchall()}
    out = []
    for sub, doc, ccy in lines:
        k = tick.get(str(doc))
        mine = {**got.get(k, {}), **near.get((k, sub), {})}
        out.append({key: _shown(mine[key], mine.get(_emd(key)), str(ccy or '').strip().upper()) if _emd(key) else mine[key] for key in keys if mine.get(key) is not None})
    return out


# ---- beside the lines of an Excel file ---------------------------------------------------------------

def beside(home, p, found, args, hide=(), line='item'):
    """Give SQL on the connection p of the pool the values for many lines, in temporary tables. found, args: SQL on p that gives (subnominal,
    document) of the lines. line: how their SQL names the lines.
    Returns ([(heading, SQL of the column)], joins to put behind the table of the lines)."""
    heads = [(key, name) for _, some in columns(hide, home) for key, name, _ in some]
    p.create_function('named_fc', 2, lambda ccy, value: ccy and _named(ccy, value), deterministic=True)
    p.execute('DROP TABLE IF EXISTS temp.value_doc')
    p.execute('DROP TABLE IF EXISTS temp.value_next')
    names = [*_joined('')[0]]
    p.execute(f"CREATE TEMP TABLE value_doc(v_doc TEXT PRIMARY KEY,{','.join(f'v_{n} TEXT' for n in names)}) WITHOUT ROWID")
    p.execute('CREATE TEMP TABLE value_next(n_doc TEXT,n_sub TEXT,n_next TEXT,n_next_aed TEXT,n_next_fc TEXT,n_next_ccy TEXT,PRIMARY KEY(n_doc,n_sub)) WITHOUT ROWID')
    with closing(e.db(home)) as c, linefiles.Lines(home, inputs=c, pool=p) as files:
        text, db = files.listed('d', (f'{sub}{SEP}{doc}' for sub, doc in p.execute(found, args))), files.db
        if text and heads:
            db.execute(f"CREATE TABLE doc AS SELECT d,sub,{KEY.format('d')} AS k FROM (SELECT DISTINCT split_part(d,'{SEP}',1) AS sub,split_part(d,'{SEP}',2) AS d FROM {text}) WHERE {TICKET.format('d')}")
            db.execute('CREATE TABLE want AS SELECT DISTINCT k FROM doc')
            values(files, c, [k for k in REGISTERS if k not in hide], 'reissue' not in hide)
            cells, joins = _joined('w.k')
            cur = db.execute(f"SELECT w.d,{','.join(cells.values())} FROM (SELECT DISTINCT d,k FROM doc) w {joins} WHERE {' OR '.join(f'r_{k}.k IS NOT NULL' for k in REGISTERS)}")
            while batch := cur.fetchmany(20000):
                p.executemany(f"INSERT INTO temp.value_doc VALUES({','.join('?' * (1 + len(names)))})", batch)
            if 'conjunction' not in hide:
                _give(files, 'line', _open_lines(p))
                db.execute('CREATE TABLE mine AS SELECT DISTINCT k,sub FROM doc')
                db.execute('CREATE TABLE near AS SELECT k,sub,aed,fc,ccy FROM line WHERE plain')
                conjunctions(db)
                cur = db.execute('SELECT DISTINCT d.d,d.sub,b.next,b.next_aed,b.next_fc,b.next_ccy FROM doc d JOIN beside b ON b.k=d.k AND b.sub=d.sub')
                while batch := cur.fetchmany(20000):
                    p.executemany('INSERT INTO temp.value_next VALUES(?,?,?,?,?,?)', batch)

    def cell(key):
        at = ('n_' if key.startswith('next') else 'v_') + key
        ccy = _emd(key) and ('n_' if key.startswith('next') else 'v_') + _emd(key)
        return f"coalesce(CASE WHEN {ccy} IN ('','*',upper(trim({line}.ccy))) THEN {at} ELSE named_fc({ccy},{at}) END,'')" if ccy else f"coalesce({at},'')"
    return [(name, cell(key)) for key, name in heads], f' LEFT JOIN temp.value_doc ON v_doc={line}.doc LEFT JOIN temp.value_next ON n_doc={line}.doc AND n_sub={line}.sub'


# ---- every open document -----------------------------------------------------------------------------

FIXED = (('sub', 'Subnominal'), ('doc', 'Document'), ('lines', 'Lines'), ('money', 'Currency'), ('fc', 'Open FC'), ('aed', 'Open AED'), ('kin', 'Related documents'))


def compute(home, q, folder, hide=(), say=lambda text: None):
    """The values of every open document of a subnominal or month, or of all; the answer goes to a new folder in folder. hide: as in columns();
    a register nothing is loaded for is left out as well. Returns what rows() and export() need, with the figures the screen shows."""
    sub = e.normalize_sub(q['sub']) if str(q.get('sub') or '').strip() else ''
    period = e.period_key(q['period']) if str(q.get('period') or '').strip() else ''
    bare, away = empty(home) - set(hide), note(home, hide)
    hide = {*hide, *bare}
    keys = [k for k in REGISTERS if k not in hide]
    place = Path(folder) / f'registers-{uuid.uuid4().hex}'
    place.mkdir(parents=True)
    try:
        with closing(offsets.connect(home)) as p, closing(e.db(home)) as c, linefiles.Lines(home, inputs=c, pool=p) as files:
            p.execute('BEGIN')
            db, chains = files.db, 'reissue' not in hide
            asked = [(f'i.{col}=?', v) for col, v in (('sub', sub), ('period', period)) if v]
            _give(files, 'line', _open_lines(p, ' AND '.join(x for x, _ in asked) or '1', [v for _, v in asked], say))
            one = lambda col: f'CASE WHEN min({col})=max({col}) THEN min({col}) END'
            db.execute(f"""CREATE TABLE doc AS SELECT CAST(row_number() OVER (ORDER BY abs(aed) DESC,sub,k) AS INTEGER) AS cid,* FROM (SELECT sub,k,CAST(count(*) AS INTEGER) AS lines,CAST(sum(aed) AS BIGINT) AS aed,
                {one('ccy')} AS money,CASE WHEN min(ccy)=max(ccy) AND min(ccy)<>'' AND count(fc)=count(*) THEN CAST(sum(fc) AS BIGINT) END AS fc FROM line WHERE mine GROUP BY sub,k)""")
            if 'conjunction' in hide:
                db.execute('CREATE TABLE beside(k BIGINT,sub VARCHAR,next VARCHAR,next_aed VARCHAR,next_fc VARCHAR,next_ccy VARCHAR)')
            else:
                say('Looking for conjunction tickets')
                db.execute('CREATE TABLE near AS SELECT k,sub,aed,fc,ccy FROM line WHERE plain')
                db.execute('DROP TABLE line')
                db.execute('CREATE TABLE mine AS SELECT DISTINCT k,sub FROM doc')
                conjunctions(db)
            for name in ('line', 'mine'):  # before the registers need the memory
                db.execute(f'DROP TABLE IF EXISTS {name}')
            db.execute('CREATE TABLE want AS SELECT DISTINCT k FROM doc')
            say('Following the reissue links' if chains else 'Reading the registers')
            values(files, c, keys, chains, say)
            say('Putting the values together')
            cells, joins = _joined('d.k')
            cells.update({n: f'b.{n}' for n in ('next', 'next_aed', 'next_fc', 'next_ccy')})
            for key in list(cells):
                if ccy := _emd(key):
                    cells[key] = f"CASE WHEN {cells[ccy]} IN ('','*',coalesce(d.money,'')) THEN {cells[key]} ELSE {cells[ccy]}||' '||format('{{:,.2f}}',CAST({cells[key]} AS DOUBLE)) END"
            ticket = lambda k: f'substr(CAST({k} AS VARCHAR),2)'
            whole = dict(cid='d.cid', sub='d.sub', doc=ticket('d.k'), lines='d.lines', money='d.money', fc=PLAIN.format('d.fc'), aed=PLAIN.format('d.aed'), v='d.aed', n=f'd.k%{TEN}',
                         kin=f"{ticket('kin.first')}||CASE WHEN kin.many>1 THEN ' +'||(kin.many-1) ELSE '' END", **{k: v for k, v in cells.items() if 'ccy' not in k})
            count, lines, aed = db.execute('SELECT count(*),coalesce(sum(lines),0),coalesce(sum(aed),0) FROM doc').fetchone()
            every, = p.execute("SELECT count(*) FROM item i WHERE i.state IN ('open','pending')" + ''.join(f' AND {x}' for x, _ in asked), [v for _, v in asked]).fetchone()
            for part, start in enumerate(range(1, max(count, 1) + 1, SLICE)):
                db.execute(f"COPY (SELECT {','.join(f'{sql} AS {name}' for name, sql in whole.items())} FROM (SELECT * FROM doc WHERE cid BETWEEN {start} AND {start + SLICE - 1}) d {joins} LEFT JOIN kin ON kin.k=d.k "
                           f"LEFT JOIN beside b ON b.k=d.k AND b.sub=d.sub) TO {linefiles.lit(place / f'part-{part:03d}.parquet')} (FORMAT PARQUET,ROW_GROUP_SIZE 20480)")
            found, pairs, *held = db.execute(f"SELECT count(*) FILTER ({_some(keys)}),count(next){''.join(f',count({k}),count({k}_r),count(coalesce({k},{k}_r))' for k in keys)} FROM {_source(place)}").fetchone()
    except BaseException:
        shutil.rmtree(place, ignore_errors=True)
        raise
    return dict(place=str(place), sub=sub, period=period, documents=count, lines=int(lines), others=every - int(lines), aed=str(e.from_cents(aed)), at=datetime.now().strftime('%H:%M'), note=away, hide=sorted(hide), chains=chains,
                held=[dict(key=k, name=REGISTERS[k][0], doc=held[3 * i], related=held[3 * i + 1], either=held[3 * i + 2]) for i, k in enumerate(keys)], any=found, pairs=None if 'conjunction' in hide else pairs, empty=[r[0] for k, r in REGISTERS.items() if k in bare])


def _source(place):
    return f"read_parquet({linefiles.lit(Path(place) / 'part-*.parquet')})"


def _some(keys):
    """SQL: whether one of these registers has the document or a related one."""
    return ' OR '.join(f'{k} IS NOT NULL OR {k}_r IS NOT NULL' for k in keys) or 'false'


def _where(state, q):
    """(condition, arguments) for what the screen shows: documents found in a register, or one ticket."""
    if not list(Path(state['place']).glob('part-*.parquet')):
        raise ValueError('Compute the registers again.')
    keys, found = [k for k in REGISTERS if k not in state['hide']], str(q.get('found') or '')
    if found and found not in (*keys, 'any', 'none', 'next'):
        raise ValueError('Choose a listed register.')
    sql, args = {'': 'true', 'none': f'NOT ({_some(keys)})', 'next': 'next IS NOT NULL'}.get(found) or f"({_some(keys if found == 'any' else [found])})", []
    if str(q.get('doc') or '').strip():
        t = tickets.ticket(q['doc'])
        if not t:
            raise ValueError('Enter a ticket of 10 or 13 digits.')
        sql += ' AND n=?'
        args.append(int(t[-10:]))
    return sql, args


def rows(state, q):
    """A page of the documents, the largest open amounts first. The headings come in the groups of columns()."""
    at, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    groups = columns(state['hide'])
    names = [k for k, _ in FIXED if k != 'kin' or state['chains']] + [k for _, some in groups for k, _, _ in some]
    with closing(datastore.duck()) as db:
        where, args = _where(state, q)
        total, lines, aed = db.execute(f"SELECT count(*),coalesce(sum(lines),0),coalesce(sum(v),0) FROM {_source(state['place'])} WHERE {where}", args).fetchone()
        at = min(at, max(0, (total - 1) // size))
        found = db.execute(f"SELECT {','.join(names)} FROM {_source(state['place'])} WHERE {where} ORDER BY cid LIMIT {size} OFFSET {at * size}", args).fetchall()
    return dict(headers=[name for k, name in FIXED if k in names], groups=groups, rows=[list(r) for r in found], total=total, lines=int(lines), aed=str(e.from_cents(aed)), page=at)


def export(home, state, q, dest):
    """The documents the screen shows, with all their values."""
    fixed, more = [x for x in FIXED if x[0] != 'kin' or state['chains']], [(k, name) for _, some in columns(state['hide']) for k, name, _ in some]
    kinds = {'any': 'Found in any register', 'none': 'In no register', 'next': 'With a conjunction ticket', **{k: 'Found in ' + r[0] for k, r in REGISTERS.items()}}
    facts = [('Subnominal', state['sub'] or 'All subnominals'), ('Period', state['period'] or 'All periods'), ('Selection', kinds.get(q.get('found'), 'All open documents')), ('Ticket', q.get('doc', '')), ('Archive', state['note'])]
    names = [*fixed, *more]
    money = [i for i, (k, _) in enumerate(names) if k not in ('sub', 'doc', 'lines', 'money', 'kin', 'next')]
    with report_style.Book(dest, 'Open documents and registers', facts) as b, closing(datastore.duck()) as db:
        where, args = _where(state, q)
        b.sheet('Documents', [name for _, name in names], lambda x: x.rows(db.cursor(), [k for k, _ in names], f"FROM {_source(state['place'])} WHERE {where} ORDER BY cid", args, whole=[2]), money)
    return Path(dest).name
