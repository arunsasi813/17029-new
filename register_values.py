"""What LG, RAF, Short / Over, Paid Seat and EMD held for the open documents when somebody computed it.

Information beside the exceptions, as the original ticket is: no line is matched, given an account or posted because of it.

Each register has two values for a document, that of the document itself and that of its related documents together. Related are the other
tickets of its reissue chain, as the Reissue Pool linked them then, so these values always come after the reissue links. LG, RAF and Short /
Over are in AED. Paid Seat and EMD are in FC, EMD by coupon, 1 to 4, and in total. The number of an EMD is the document number of its
exception. Of Paid Seat only the requests with the refund status Accepted count, with their OST amount (related.ACCEPTED). A request that
stands in several files with the same amounts counts once. A value is empty where the register has no line.

Beside them is the conjunction ticket: the next or the previous number, open too and with the other sign, as open_checks.py has it. Of that
ticket the open AED and FC are shown.

An FC is shown as an amount when it is in the currency of the exception, and with its currency code when it is in another one. Amounts of
different currencies are never added up: each is named. An older Paid Seat file does not say a currency.

compute() works the values out for the open documents of a subnominal or month, or of all, and keeps them. From then on everybody sees these
values, whatever is loaded into the registers later, until the documents are computed again. They are kept in line files (linefiles.py, table
register_value), one set for each subnominal: value_set names it, and value_run says when, by whom and from what it was computed. When only a
month is computed, or only the documents without values, the others keep what they have.

page() has the values for the lines of a page of the pool list, beside() for the lines of an Excel file; summary(), rows() and export() are
for the screen Register values. standing() says what came after a computation. Each register is read once, however many documents are asked
for. Months in the archive are not read.
"""
import hashlib
import json
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import archive
import computed
import coord
import emd
import engine as e
import linefiles
import offsets
import people
import pool
import related
import report_style
import short_over
import ticket360
import tickets
import sides

# key: (name, currency of its amounts, its part in features.py)
REGISTERS = {'lg': ('LG', 'AED', 'lg.view'), 'raf': ('RAF', 'AED', 'raf.view'), 'short': ('Short / Over', 'AED', 'short.view'), 'paid': ('Paid Seat', 'FC', 'paid.view'), 'emd': ('EMD', 'FC', 'emd.view')}
COUPONS = emd.COUPONS
TEN = tickets.TEN
SEP = '\x1f'
TABLE = 'register_value'  # of linefiles
SPEC = linefiles.TABLES[TABLE]
NEVER = 'Not computed'    # in the column of the date
FEW = 200         # tickets that are named one by one in a question
PAGE = 200        # lines of a page at most
CHUNK = 100_000   # open lines read at a time
SUBS = 4096       # sets in one computation at most, for the number of a set
PLAIN = 'CAST(CAST(CAST({0} AS DECIMAL(20,2))/100 AS DECIMAL(18,2)) AS VARCHAR)'
AMOUNT = 'CAST(CAST({0} AS DECIMAL(20,2))/100 AS DECIMAL(18,2))'  # as it is kept
MONEY = "format('{{:,.2f}}',CAST({0} AS DOUBLE)/100)"
TICKET = "regexp_full_match(trim({0}),'([0-9]{{3}}-?)?[0-9]{{10}}')"
KEY = "CAST('1'||replace(trim({0}),'-','') AS BIGINT)"  # a ticket as the number its digits make with a 1 before them, as in tickets.py
OPEN = "i.state IN ('open','pending') AND i.doc<>''"


def columns(hide=(), home=None):
    """The columns beside an exception: [(heading above them, [(key, heading by itself, heading below that one)])]. hide: registers that are
    left out, 'reissue' for the related documents, 'conjunction' for the conjunction ticket and 'others' for the other subnominals
    (other_subs.py). home: without those that hold nothing and of which nothing is kept."""
    import other_subs
    hide = {*hide, *(empty(home) - _kept(home) if home else ())}
    out, sides = [('Register values', [('at', 'Registers computed', 'Computed')])], (('', 'doc', 'Document', 'this document'), ('_r', 'related', 'Related', 'related documents'))[:1 if 'reissue' in hide else 2]
    for key, (name, ccy, _) in REGISTERS.items():
        if key == 'emd' and key not in hide:
            out += [(f'EMD FC, {words}', [*((c + end, f'EMD {word} coupon {i} FC', f'Coupon {i}') for i, c in enumerate(COUPONS, 1)), ('emd' + end, f'EMD {word} total FC', 'Total')]) for end, word, _, words in sides]
        elif key not in hide:
            out.append((f'{name} {ccy}', [(key + end, f'{name} {word} {ccy}', short) for end, word, short, _ in sides]))
    if 'conjunction' not in hide:
        out.append(('Conjunction ticket', [('next', 'Conjunction ticket', 'Ticket'), ('next_aed', 'Conjunction AED', 'AED'), ('next_fc', 'Conjunction FC', 'FC')]))
    if 'others' not in hide and (home is None or other_subs.any_kept(home)):
        name, some = other_subs.COLUMNS
        out.append((name, [x for x in some if not (x[0] in other_subs.LINKED and 'reissue' in hide)]))
    return out


def _emd(key):
    """Whether a column has FC with a currency, and the column that names it."""
    return ('ccy_r' if key.endswith('_r') else 'ccy') if key.removesuffix('_r') in (*COUPONS, 'emd') else {'next_fc': 'next_ccy', 'paid': 'pay_ccy', 'paid_r': 'pay_ccy_r'}.get(key, '')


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


def _there(c):
    """The registers whose tables exist: a workspace has them once the register was used."""
    have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {k for k, table in dict(lg='ref_upload', raf='ref_upload', short='soc_line', emd='emd_file', paid='paid_file').items() if table in have}


def empty(home):
    """The registers without a line in use. It is asked with each page of the pool list, so it only reads."""
    def loaded(key):
        if key not in there:
            return False
        if key == 'short':
            return bool(c.execute('SELECT 1' + short_over.OPEN + ' LIMIT 1').fetchone())
        table, uploads = _in_use(c, key)
        return any(counts[table].get(x) for x in uploads)
    with closing(e.db(home)) as c:
        there, counts = _there(c), {t: linefiles.counts(c, t) for t in ('ref_line', 'emd_row', 'paid_row')}
        return {k for k in REGISTERS if not loaded(k)}


def _kept(home):
    """The registers of which a value is kept."""
    with closing(pool.db(home)) as p:
        return {k for r in p.execute('SELECT held FROM value_set') for k in r[0].split(',') if k}


def _tokens(c, p):
    """What each register and the Reissue Pool hold, in short: kept with a computation, so that a screen can say which of them changed later."""
    there = _there(c)
    used = {k: [] if k not in there else [r[0] for r in c.execute('SELECT latest FROM soc_account WHERE active=1')] if k == 'short' else _in_use(c, k)[1] for k in REGISTERS}
    return {**{k: hashlib.sha256(json.dumps(sorted(x for x in ids if x is not None)).encode()).hexdigest()[:12] if ids else '' for k, ids in used.items()}, 'reissue': tickets.used(p)}


def note(home, hide=()):
    """What a computation is without: months in the archive, and the coupons of EMD files of an earlier version until they are read. Or ''."""
    late = 0
    if 'emd' not in hide:
        with closing(e.db(home)) as c:
            emd.schema(c)
            late = len(emd.unread(c))
    return ' '.join(filter(None, (archive.notes(home, *(REGISTERS[k][0] for k in ('lg', 'raf', 'paid', 'emd') if k not in hide), *(() if 'reissue' in hide else ['Reissue'])),
                                  late and f'{late} EMD {"file" if late == 1 else "files"} of an earlier version {"has" if late == 1 else "have"} no coupon, RFIC, RFIS or month of uplift here. The next computation of the registers reads {"it" if late == 1 else "them"} again.')))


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
    if key == 'paid':  # a request that is in several files counts once, with as many rows as the file has that lists it most often
        more = ','.join(related.PAID_MORE)
        return (f"SELECT n,code,v*many AS v,ccy FROM (SELECT n,code,v,ccy,max(many) AS many FROM (SELECT file,ticket_n AS n,{_code('ticket_c')} AS code,{fils['fc']} AS v,coalesce(ccy,'') AS ccy,status IS NULL AS old,"
                f"CASE WHEN status IS NULL THEN line END AS line,{more},count(*) AS many FROM {source} r WHERE ticket_n IN {wanted} AND fc IS NOT NULL AND {related.ACCEPTED} GROUP BY ALL) GROUP BY n,code,v,ccy,old,line,"
                f"CASE WHEN old THEN file END,{more})")
    return f"SELECT doc_n AS n,{_code('carrier')} AS code,{fils['aed']} AS v FROM {source} WHERE doc_n IN {wanted}"


def _mixed(name, ccy='ccy'):
    """SQL over the currencies of a group: its amount as text, or each with its code when there are several."""
    return (f"CASE WHEN count(*)=1 THEN {PLAIN.format(f'any_value({name})')} ELSE string_agg(CASE {ccy} WHEN '' THEN '' ELSE {ccy}||' ' END||{MONEY.format(name)},' + ' ORDER BY {ccy}) FILTER ({name} IS NOT NULL) END")


def values(files, c, keys, chains=True, say=lambda text: None):
    """For the tickets in the table want(k) of files.db: the tables r_<register>(k,v,v_r), amounts in fils, of the document and of its related
    ones; r_emd with texts and currencies (k,ccy,c1..c4,v and the same with _r); and kin(k,first,many), the related documents.

    What the related documents have is worked out as that of the whole family without the part of the document, so that a family of very many
    tickets, as a wrong file can make one, takes no more than its lines."""
    db = files.db
    _schemas(c)
    wanted, few = families(files, chains)
    for key in REGISTERS:
        found = _hits(files, c, key, wanted, few) if key in keys else ''
        if found:
            say(f'Reading {REGISTERS[key][0]}')
        more = f",{','.join(f'0::BIGINT AS {k}' for k in COUPONS)},'' AS ccy,0::BIGINT AS id" if key == 'emd' else ",'' AS ccy" if key == 'paid' else ''
        db.execute('CREATE OR REPLACE TEMP TABLE hit AS ' + (found or f'SELECT * FROM (SELECT 0::BIGINT AS n,0 AS code,0::BIGINT AS v{more}) WHERE false'))
        joined = matched(db)
        if key == 'emd':
            _emd_values(db, joined)
            continue
        if key == 'paid':
            _paid_values(db, joined)
            continue
        db.execute(f'CREATE OR REPLACE TEMP TABLE part AS SELECT a.own,a.g,a.n,sum(h.v) AS v,count(*) AS lines {joined} GROUP BY 1,2,3')
        db.execute(f"""CREATE OR REPLACE TABLE r_{key} AS SELECT * FROM (SELECT w.k,CAST(o.v AS BIGINT) AS v,CASE WHEN f.lines>coalesce(m.lines,0) THEN CAST(f.v-coalesce(m.v,0) AS BIGINT) END AS v_r FROM who w
            LEFT JOIN part o ON o.own AND o.g=w.k LEFT JOIN (SELECT g,sum(v) AS v,sum(lines) AS lines FROM part WHERE NOT own GROUP BY g) f ON f.g=w.t LEFT JOIN part m ON NOT m.own AND m.g=w.t AND m.n=w.n) WHERE v IS NOT NULL OR v_r IS NOT NULL""")
    for name in ('hit', 'unclear', 'number', 'short_open', 'part', 'ask', 'who'):
        db.execute(f'DROP TABLE IF EXISTS {name}')


def matched(db):
    """SQL from FROM on: the lines of hit(n, code) for what ask() looks for."""
    # The same ten digits of two airlines: a document without its code does not say which one it means.
    db.execute('CREATE OR REPLACE TEMP TABLE unclear AS SELECT n FROM hit GROUP BY n HAVING min(code)<>max(code)')
    return 'FROM ask a JOIN hit h ON h.n=a.n AND (a.code IS NULL OR h.code IS NULL OR a.code=h.code) WHERE NOT (a.code IS NULL AND a.n IN (SELECT n FROM unclear))'


def families(files, chains=True):
    """For the tickets in want(k) of files.db: who(k,n,t), each with its number and the first ticket of its chain; ask(own,g,n,code), the
    numbers that are looked for, those of the document and those of its family; kin, the related documents. Returns (SQL for the numbers, the
    numbers themselves when they are not many)."""
    db, code = files.db, lambda k: f'CASE WHEN {k}>={1000 * TEN} THEN {k}//{TEN}-1000 END'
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
    return ('(SELECT n FROM number)', ()) if len(few) > FEW else ('(' + (','.join(map(str, few)) or 'NULL') + ')', few)


def _paid_values(db, joined):
    """r_paid of values(): v and v_r, the amount when it is in one currency; pay and pay_r, the amounts as text, each with its currency when
    there are several, and pay_ccy and pay_ccy_r, that currency, * for several."""
    db.execute(f'CREATE OR REPLACE TEMP TABLE part AS SELECT a.own,a.g,a.n,h.ccy,sum(h.v) AS v,count(*) AS lines {joined} GROUP BY 1,2,3,4')
    own = 'SELECT g AS k,ccy,v FROM part WHERE own'
    related_ = """SELECT w.k,f.ccy,f.v-coalesce(m.v,0) AS v FROM who w JOIN (SELECT g,ccy,sum(v) AS v,sum(lines) AS lines FROM part WHERE NOT own GROUP BY 1,2) f ON f.g=w.t
        LEFT JOIN part m ON NOT m.own AND m.g=w.t AND m.n=w.n AND m.ccy=f.ccy WHERE f.lines>coalesce(m.lines,0)"""
    side = lambda found: f"SELECT k,CASE WHEN count(*)=1 THEN any_value(ccy) ELSE '*' END AS ccy,{_mixed('v')} AS pay,CASE WHEN count(*)=1 THEN CAST(any_value(v) AS BIGINT) END AS v FROM ({found}) GROUP BY k"
    db.execute(f'CREATE OR REPLACE TABLE r_paid AS SELECT coalesce(a.k,b.k) AS k,a.v AS v,b.v AS v_r,a.pay AS pay,b.pay AS pay_r,a.ccy AS pay_ccy,b.ccy AS pay_ccy_r FROM ({side(own)}) a FULL JOIN ({side(related_)}) b ON a.k=b.k')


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
    """({column: SQL}, joins) that read the tables of values() for the ticket k, as the values are kept."""
    cells = {key + end: AMOUNT.format(f'r_{key}.v{end}') for key in REGISTERS if key != 'emd' for end in ('', '_r')}
    cells.update({('emd' if n == 'v' else n) + end: f'r_emd.{n}{end}' for n in (*COUPONS, 'v', 'ccy') for end in ('', '_r')})
    cells.update({name + end: f'r_paid.{name}{end}' for name in ('pay', 'pay_ccy') for end in ('', '_r')})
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
    """The table name(sub,k,aed,fc,ccy,mine,plain,period) of files.db from texts of open lines, many in each. plain: no Exchange Impact line."""
    found = files.listed('d', rows)
    files.db.execute(f'CREATE OR REPLACE TABLE {name}(sub VARCHAR,k BIGINT,aed BIGINT,fc BIGINT,ccy VARCHAR,mine BOOLEAN,plain BOOLEAN,period VARCHAR)')
    if found:
        fc = _fils("nullif(trim(p[4]),'')")
        files.db.execute(f"INSERT INTO {name} SELECT p[1],{KEY.format('p[2]')},{_fils('p[3]')},{fc},upper(trim(p[5])),p[6]='1',p[7]='1',p[8] FROM (SELECT string_split(d,'{SEP}') AS p FROM {found}) WHERE {TICKET.format('p[2]')}")


_CELL = '||char(31)||'.join(("i.sub", "replace(i.doc,char(10),' ')", 'i.aed', "coalesce(i.fc,'')", "coalesce(i.ccy,'')"))
_PLAIN = "CASE WHEN coalesce(i.branch,'')='Exchange Impact' THEN 0 ELSE 1 END"


def _open_lines(p, mine='1', args=(), say=lambda text: None):
    """The open lines of the pool on p as texts for _give(). mine: SQL that says which of them are asked for."""
    last = done = 0
    while True:
        rows, n, last_ = p.execute(f"SELECT group_concat(t,char(10)),count(*),max(id) FROM (SELECT i.id AS id,{_CELL}||char(31)||({mine})||char(31)||{_PLAIN}||char(31)||i.period AS t FROM item i WHERE i.id>? AND +{OPEN} ORDER BY i.id LIMIT {CHUNK})", (*args, last)).fetchone()
        if not n:
            return
        last, done = last_, done + n
        say(f'Reading the open lines, {done:,}')
        yield rows


# ---- computing and keeping ---------------------------------------------------------------------------

def prepare(c):
    """The tables of the pool that name what is kept. value_run: a computation. value_set: what is kept for a subnominal, by the computation
    run and, for the documents that kept their values, earlier ones since first; last: the newest line of the pool then; without: documents that
    were not asked for and have no values; held: the registers with a value; uses: _tokens() of the registers."""
    c.execute('CREATE TABLE IF NOT EXISTS value_run(id INTEGER PRIMARY KEY,at TEXT NOT NULL,actor TEXT NOT NULL,sub TEXT NOT NULL,period TEXT NOT NULL,documents INTEGER NOT NULL,note TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS value_set(sub TEXT PRIMARY KEY,pack INTEGER NOT NULL,run INTEGER NOT NULL,first INTEGER NOT NULL,last INTEGER NOT NULL,documents INTEGER NOT NULL,without INTEGER NOT NULL,'
              'held TEXT NOT NULL,uses TEXT NOT NULL) WITHOUT ROWID')


def _asked(q):
    """(subnominal or '', period or '') of a request."""
    return (e.normalize_sub(q['sub']) if str(q.get('sub') or '').strip() else ''), (e.period_key(q['period']) if str(q.get('period') or '').strip() else '')


def _packs(p, subs=None):
    """{subnominal: number of the set that is kept for it}, for some of them or all."""
    return {r[0]: r[1] for r in p.execute('SELECT sub,pack FROM value_set') if subs is None or r[0] in subs}


def compute(home, q, actor, allowed=None, save=lambda label, fn: fn(), say=lambda text: None):
    """Work out the values of the open documents of a subnominal or month, or of all (q: sub, period), and keep them. q['new']='1': only of
    documents without values. allowed: the subnominals of this person, None for all. save(label, fn) runs the save, which takes a moment.
    Returns the figures of what was computed. q['years']: months of earlier financial years to read as well, as years.also() has them."""
    import years
    with years.reading(home, q.get('years')) as more:
        return _compute(home, q, actor, allowed, save, say, more)


def _compute(home, q, actor, allowed, save, say, more):
    sub, period = _asked(q)
    if sub and allowed is not None and sub not in allowed:
        raise ValueError('Choose a subnominal assigned to your user group for this action.')
    subs = {sub} if sub else allowed
    new, without = str(q.get('new') or '') == '1', ' '.join(filter(None, (more, note(home))))
    keys = [k for k in REGISTERS if k not in empty(home)]
    with closing(offsets.connect(home)) as p, closing(e.db(home)) as c, linefiles.Lines(home, inputs=c, pool=p) as files:
        p.execute('BEGIN')
        db, was = files.db, _packs(p, subs)
        with linefiles.choosing():  # what the registers have for every run
            uses = _tokens(c, p)
        run, last = p.execute('SELECT (SELECT coalesce(max(id),0)+1 FROM value_run),(SELECT coalesce(max(id),0) FROM item)').fetchone()
        ours, theirs = '' if subs is None else f"sub IN ({','.join(map(linefiles.lit, sorted(subs))) or 'NULL'})", [period] if period else []
        asked = ' AND '.join(filter(None, [ours and 'i.' + ours, period and 'i.period=?']))
        _give(files, 'line', _open_lines(p, asked or '1', theirs, say))
        one = lambda col: f'CASE WHEN min({col})=max({col}) THEN min({col}) END'
        db.execute(f"""CREATE TABLE doc AS SELECT sub,k,CAST(count(*) AS INTEGER) AS lines,CAST(sum(aed) AS BIGINT) AS aed,{one('ccy')} AS money,CASE WHEN min(ccy)=max(ccy) AND min(ccy)<>'' AND count(fc)=count(*) THEN CAST(sum(fc) AS BIGINT) END AS fc,
            string_agg(DISTINCT period,',' ORDER BY period) AS months,bool_or(mine) AS now FROM line {ours and 'WHERE ' + ours} GROUP BY sub,k""")
        old = files.source(TABLE, was.values()) if was and (new or period) else ''  # what the documents that are not computed now keep
        db.execute('CREATE TABLE stays AS ' + (f'SELECT sub,k FROM {old}' if old else 'SELECT sub,k FROM doc WHERE false'))
        if new:
            db.execute('UPDATE doc SET now=false FROM stays s WHERE s.sub=doc.sub AND s.k=doc.k')
        count, lines, aed = db.execute('SELECT count(*),coalesce(sum(lines),0),coalesce(sum(aed),0) FROM doc WHERE now').fetchone()
        every, = p.execute("SELECT count(*) FROM item i WHERE i.state IN ('open','pending')" + (asked and ' AND ' + asked), theirs).fetchone()
        said = dict(sub=sub, period=period, documents=count, lines=int(lines), aed=str(e.from_cents(aed)), others=every - db.execute('SELECT count(*) FROM line WHERE mine').fetchone()[0], note=without,
                    empty=[r[0] for k, r in REGISTERS.items() if k not in keys])
        if new and not count:
            return said
        say('Looking for conjunction tickets')
        db.execute('CREATE TABLE near AS SELECT k,sub,aed,fc,ccy FROM line WHERE plain')
        db.execute('DROP TABLE line')
        db.execute('CREATE TABLE mine AS SELECT DISTINCT k,sub FROM doc WHERE now')
        conjunctions(db)
        db.execute('DROP TABLE mine')  # before the registers need the memory
        db.execute('CREATE TABLE want AS SELECT DISTINCT k FROM doc WHERE now')
        say('Following the reissue links')
        values(files, c, keys, True, say)
        cells, joins = _joined('d.k')
        cells.update({n: f'd.{n}' for n in ('sub', 'k', 'months', 'lines', 'money')}, run=run, fc=AMOUNT.format('d.fc'), aed=AMOUNT.format('d.aed'), kin='kin.first', kins='CAST(kin.many AS INTEGER)',
                     next='b.next', next_aed='CAST(b.next_aed AS DECIMAL(18,2))', next_fc='b.next_fc', next_ccy='b.next_ccy')
        names = [n for n in SPEC.names if n != SPEC.upload]
        # A subnominal of which nothing is computed keeps its set; one without open documents loses it.
        todo = db.execute(f"""SELECT d.sub,count(*) FILTER (NOT d.now AND s.k IS NOT NULL),count(*) FILTER (NOT d.now AND s.k IS NULL) FROM doc d LEFT JOIN stays s ON s.sub=d.sub AND s.k=d.k
            GROUP BY d.sub HAVING {'bool_or(d.now)' if old else 'true'} ORDER BY d.sub""").fetchall()
        gone = [s for s in was if s in {t[0] for t in todo} or not db.execute('SELECT 1 FROM doc WHERE sub=? LIMIT 1', [s]).fetchone()]
        if len(todo) >= SUBS:
            raise ValueError(f'Compute at most {SUBS - 1:,} subnominals at a time.')
        sets, listed = [], []
        for i, (s, stay, lacks) in enumerate(todo, 1):
            say(f'Keeping the values of {s}' + (f', {i} of {len(todo)}' if len(todo) > 1 else ''))
            this, pack = linefiles.lit(s), run * SUBS + i
            select = f"SELECT {','.join(f'{cells[n]} AS {n}' for n in names)} FROM (SELECT * FROM doc WHERE now AND sub={this}) d {joins} LEFT JOIN kin ON kin.k=d.k LEFT JOIN beside b ON b.k=d.k AND b.sub=d.sub"
            if stay:
                select += f" UNION ALL SELECT {','.join(names)} FROM {old} o WHERE o.sub={this} AND EXISTS(SELECT 1 FROM doc d WHERE d.sub={this} AND d.k=o.k AND NOT d.now)"
            if not files.write(TABLE, pack, select, to=listed)['rows']:
                continue
            made = '[' + ','.join(linefiles.lit(linefiles.where(home, TABLE, x[3])) for x in listed if x[1] == pack) + ']'
            total, first, *held = db.execute(f"SELECT count(*),min(run),{','.join(f'bool_or({_has(k)})' for k in REGISTERS)} FROM read_parquet({made})").fetchone()
            before = json.loads(p.execute('SELECT uses FROM value_set WHERE sub=?', (s,)).fetchone()[0]) if stay else {}
            sets.append((s, pack, run, first, last, total, lacks, ','.join(k for k, x in zip(REGISTERS, held) if x), json.dumps({**uses, **before})))

    def keep():
        with closing(offsets.connect(home)) as p, p:
            p.execute('BEGIN IMMEDIATE')
            if _packs(p, subs) != was or p.execute('SELECT 1 FROM value_run WHERE id>=?', (run,)).fetchone():
                raise coord.Later('Another computation of the registers was saved at the same moment. Compute again.')
            for s in gone:
                linefiles.drop(p, TABLE, was[s])
                p.execute('DELETE FROM value_set WHERE sub=?', (s,))
            p.execute('INSERT INTO value_run VALUES(?,?,?,?,?,?,?)', (run, datetime.now().strftime('%Y-%m-%d %H:%M'), actor, sub, period, count, without))
            linefiles.enter(p, listed)
            p.executemany(f"INSERT INTO value_set VALUES({','.join('?' * 9)})", sets)
            for s, _, _, _, _, total, _, held, tokens in sets:
                names = [REGISTERS[k][0] for k in held.split(',') if k]
                computed.note(p, 'registers', s, actor, f"{total:,} document{'' if total == 1 else 's'}, " + (f"found in {', '.join(names)}" if names else 'in no register'), period, json.loads(tokens), last)
    save('Register values', keep)
    return said


def _has(key):
    """SQL: whether a register has the document or a related one."""
    return ' OR '.join(f'{name} IS NOT NULL' for x in ((key, 'pay') if key == 'paid' else (key,)) for name in (x, x + '_r'))


# ---- what is kept ------------------------------------------------------------------------------------

def _runs(files, p):
    """The table value_made(id,made) in files.db: when each computation was made."""
    files.db.execute('CREATE OR REPLACE TABLE value_made(id INTEGER,made VARCHAR)')
    if rows := [tuple(r) for r in p.execute('SELECT id,at FROM value_run')]:
        files.db.execute('INSERT INTO value_made SELECT unnest(?::INTEGER[]),unnest(?::VARCHAR[])', [[r[0] for r in rows], [r[1] for r in rows]])


def _source(files, p, subs=None):
    """What is kept for some subnominals or for all, as a relation, '' when there is nothing."""
    packs = _packs(p, subs)
    return files.source(TABLE, packs.values()) if packs else ''


def _read(name, t='v'):
    """SQL of a value that is kept, as text."""
    if name in ('paid', 'paid_r'):  # what an earlier version computed has no currency
        return f'coalesce({t}.pay{name[4:]},CAST({t}.{name} AS VARCHAR))'
    return 'r.made' if name == 'at' else f'CAST({t}.{name} AS VARCHAR)' if next(k for n, k, _ in SPEC.columns if n == name) == linefiles.M else f'{t}.{name}'


VALUES = ('at', *SPEC.names[SPEC.names.index('lg'):])


def _named(ccy, value):
    return None if value is None else f'{ccy} {Decimal(value):,.2f}'


def _shown(value, ccy, own):
    """An FC beside a line in the currency own: with its code when it is in another one."""
    return value if ccy in ('', '*', None, own) else _named(ccy, value)


def page(home, lines, hide=()):
    """The values for the few lines of a page, [subnominal, document, currency] each: {key of columns(): value} for each line, only what is
    there. at says when they were computed, or that they were not; a line without a ticket number has nothing."""
    import other_subs
    keys, tick = [k for _, some in columns(hide) for k, _, _ in some], {}
    for sub, doc, _ in lines[:PAGE]:
        if t := tickets.ticket(str(doc or '')):
            tick[str(doc)] = int('1' + t)
    if not tick:
        return [{} for _ in lines]
    got = {}
    with closing(pool.db(home)) as p, linefiles.Lines(home, pool=p) as files:
        if source := _source(files, p, {sub for sub, _, _ in lines}):
            _runs(files, p)
            for sub, k, *r in files.db.execute(f"SELECT v.sub,v.k,{','.join(map(_read, VALUES))} FROM {source} v JOIN value_made r ON r.id=v.run WHERE v.k IN ({','.join(map(str, sorted(set(tick.values()))))})").fetchall():
                got[sub, k] = dict(zip(VALUES, r))
        beyond = other_subs.page(files, p, {(sub, tick[str(doc)]) for sub, doc, _ in lines[:PAGE] if str(doc) in tick}) if 'others' not in hide else {}
    out = []
    for sub, doc, ccy in lines:
        k = tick.get(str(doc))
        mine = {**(got.get((sub, k)) or ({'at': NEVER} if k else {})), **beyond.get((sub, k), {})}
        out.append({key: _shown(mine[key], mine.get(_emd(key)), str(ccy or '').strip().upper()) if _emd(key) else mine[key] for key in keys if mine.get(key) is not None})
    return out


def _beside(files, p, found, args, line, hide=()):
    """Give files.db the lines of an Excel file as l(n,sub,k,ccy), numbered in their order. found, args: SQL on p that lists them, from FROM
    on; line: how it names the pool. Returns the relation of l with the values that are kept, v, and those of other subnominals, o, or ''
    without a line."""
    import other_subs
    cells = ','.join(f"replace(replace(coalesce({line}{x},''),char(10),' '),char(31),' ')" for x in ('sub', 'doc', 'ccy'))
    text = files.listed('d', (SEP.join((str(n), *r)) for n, r in enumerate(p.execute(f'SELECT {cells} {found}', args))))
    if not text:
        return ''
    _runs(files, p)
    ticket = f"CASE WHEN {TICKET.format('d')} THEN {KEY.format('d')} END"
    files.db.execute(f"CREATE OR REPLACE TABLE beside_line AS SELECT n,sub,ccy,{ticket} AS k FROM (SELECT CAST(p[1] AS BIGINT) AS n,p[2] AS sub,p[3] AS d,upper(trim(p[4])) AS ccy FROM (SELECT string_split(d,'{SEP}') AS p FROM {text}))")
    more = ''
    if 'others' not in hide:
        other_subs.made(files, p)
        more = f' LEFT JOIN {other_subs.source(files, p)} o ON o.sub=l.sub AND o.k=l.k LEFT JOIN other_made om ON om.sub=l.sub'
    return f"beside_line l LEFT JOIN {_source(files, p) or f'(SELECT {SPEC.empty()} WHERE false)'} v ON v.sub=l.sub AND v.k=l.k LEFT JOIN value_made r ON r.id=v.run{more}"


def _told(key, own='l.ccy'):
    """SQL of a value beside a line, as text: an FC with its currency when that is another one than own."""
    import other_subs
    if key in other_subs.KEYS:
        return other_subs.told(key)
    if key == 'at':
        return f"CASE WHEN l.k IS NOT NULL THEN coalesce(r.made,'{NEVER}') END"
    if ccy := _emd(key):
        return f"CASE WHEN coalesce(v.{ccy},'') IN ('','*',{own}) THEN {_read(key)} ELSE v.{ccy}||' '||format('{{:,.2f}}',CAST({_read(key)} AS DOUBLE)) END"
    return _read(key)


def _heads(hide):
    return [(key, name) for _, some in columns(hide) for key, name, _ in some]


def beside(home, p, found, args, hide=(), line=''):
    """The values of the columns beside the lines of an Excel file, a row for each line. found, args, line: as in _beside()."""
    with linefiles.Lines(home, pool=p) as files:
        if source := _beside(files, p, found, args, line, hide):
            cur = files.db.execute(f"SELECT {','.join(_told(k) for k, _ in _heads(hide))} FROM {source} ORDER BY l.n")
            while batch := cur.fetchmany(2000):
                yield from batch


def ready(home, p, cells, start, found, args, hide=(), line='', only=None):
    """The same as cells that are ready, for report_style.Cells.rows(more), the first in column start. They are put together in portions, so
    that very many lines take little memory. only: the keys of the columns that are wanted, in their order."""
    with linefiles.Lines(home, pool=p) as files:
        source = _beside(files, p, found, args, line, hide)
        if not source:
            return
        count = files.db.execute('SELECT count(*) FROM beside_line').fetchone()[0]
        heads = _heads(hide)
        if only is not None:
            names = dict(heads)
            heads = [(k, names[k]) for k in only if k in names]
        made, told = cells.made(start, [('x_' + k, False if k in ('at', 'next', 'oth_at', 'oth_in', 'oth_in_o', 'oth_in_r') else None if _emd(k) else True) for k, _ in heads]), ','.join(f'{_told(k)} AS x_{k}' for k, _ in heads)
        for first in range(0, count, CHUNK):
            cur = files.db.execute(f'SELECT {made} FROM (SELECT l.n,{told} FROM {source} WHERE l.n BETWEEN {first} AND {first + CHUNK - 1}) ORDER BY n')
            while batch := cur.fetchmany(2000):
                yield from (r[0] for r in batch)


def standing(home, sub='', hide=()):
    """What a screen says about the values of a subnominal or of all: when they were computed last (at, and since for the oldest), by whom, and
    what came after: later, open lines; changed, registers; without, documents that were not asked for; none, subnominals nothing is kept for."""
    sub = e.normalize_sub(sub) if str(sub or '').strip() else ''
    with closing(pool.db(home)) as p, closing(e.db(home)) as c:
        more = '' if sub else sides.only(p, 's.sub')
        rows = p.execute(f"SELECT s.sub,s.without,s.last,s.uses,r.at,r.actor,f.at AS since FROM value_set s JOIN value_run r ON r.id=s.run JOIN value_run f ON f.id=s.first WHERE ? IN ('',s.sub){more} ORDER BY r.id", (sub,)).fetchall()
        have = {r['sub'] for r in rows}
        none = [r[0] for r in p.execute(f"SELECT sub FROM scope WHERE active=1 AND ? IN ('',sub){'' if sub else sides.only(p)} ORDER BY sub", (sub,)) if r[0] not in have]
        beyond = [r[0] for r in p.execute(f"SELECT at FROM computed s WHERE kind='others' AND ? IN ('',s.sub){more} ORDER BY at", (sub,))] if 'others' not in hide else []
        beyond = computed.local(beyond[0]) if beyond else ''  # the oldest
        if not rows:
            return dict(at='', none=none, others=beyond)
        now, names = _tokens(c, p), {**{k: r[0] for k, r in REGISTERS.items()}, 'reissue': 'Reissue'}
        changed = [name for k, name in names.items() if k not in hide and any(json.loads(r['uses']).get(k, '') != now[k] for r in rows)]
        later = p.execute(f"SELECT count(*) FROM item i JOIN value_set s ON s.sub=i.sub WHERE i.id>? AND i.id>s.last AND ? IN ('',i.sub){more} AND +{OPEN}", (min(r['last'] for r in rows), sub)).fetchone()[0]
        return dict(at=rows[-1]['at'], since=min(r['since'] for r in rows), actor=rows[-1]['actor'], later=later, changed=changed, without=sum(r['without'] for r in rows), none=none, others=beyond)


# ---- the screen Register values --------------------------------------------------------------------

FIXED = (('sub', 'Subnominal'), ('doc', 'Document'), ('lines', 'Lines'), ('money', 'Currency'), ('fc', 'Open FC'), ('aed', 'Open AED'), ('kin', 'Related documents'))


def _some(keys):
    """SQL: whether one of these registers has the document or a related one."""
    return ' OR '.join(map(_has, keys)) or 'false'


def _where(q, hide):
    """(condition, arguments) for what the screen shows: the documents of a subnominal or month, found in a register, or one ticket."""
    sub, period = _asked(q)
    keys, found = [k for k in REGISTERS if k not in hide], str(q.get('found') or '')
    if found and (found not in (*keys, 'any', 'none', 'next') or found == 'next' and 'conjunction' in hide):
        raise ValueError('Choose a listed register.')
    sql, args = {'': 'true', 'none': f'NOT ({_some(keys)})', 'next': 'next IS NOT NULL'}.get(found) or f"({_some(keys if found == 'any' else [found])})", []
    if period:
        sql += " AND list_contains(string_split(months,','),?)"
        args.append(period)
    if str(q.get('doc') or '').strip():
        t = tickets.ticket(q['doc'])
        if not t:
            raise ValueError('Enter a ticket of 10 or 13 digits.')
        sql += f' AND k%{TEN}=?'
        args.append(int(t[-10:]))
    return sub, sql, args


def _cell(key):
    """SQL of a column of the screen, on a row v of what is kept."""
    ticket = lambda k: f'substr(CAST(v.{k} AS VARCHAR),2)'
    if key in ('doc', 'kin'):
        return ticket('k') if key == 'doc' else f"{ticket('kin')}||CASE WHEN v.kins>1 THEN ' +'||(v.kins-1) ELSE '' END"
    if ccy := _emd(key):
        return f"CASE WHEN coalesce(v.{ccy},'') IN ('','*',coalesce(v.money,'')) THEN {_read(key)} ELSE v.{ccy}||' '||format('{{:,.2f}}',CAST({_read(key)} AS DOUBLE)) END"
    return _read(key)


def _listed(home, hide):
    hide = {*hide, 'others', *(empty(home) - _kept(home))}  # this screen is about the registers
    return [x for x in FIXED if x[0] != 'kin' or 'reissue' not in hide], columns(hide)


def summary(home, q, hide=()):
    """The figures above the documents the screen shows, for a subnominal or month, or for all."""
    sub, where, args = _where(dict(q, found='', doc=''), hide)
    keys = [k for k in REGISTERS if k not in {*hide, *(empty(home) - _kept(home))}]
    out = dict(standing(home, sub, hide), documents=0, lines=0, aed='0.00', any=0, held=[], pairs=None if 'conjunction' in hide else 0, chains='reissue' not in hide, note='')
    with closing(pool.db(home)) as p, linefiles.Lines(home, pool=p) as files:
        source = _source(files, p, {sub} if sub else sides.mine(p))
        if source:
            held = lambda k, end: f'coalesce(pay{end},CAST(paid{end} AS VARCHAR))' if k == 'paid' else k + end
            some = [held(k, '_r') if 'reissue' not in hide else 'NULL' for k in keys]
            count, lines, aed, found, pairs, *held = files.db.execute(f"SELECT count(*),coalesce(sum(lines),0),coalesce(sum(aed),0),count(*) FILTER ({_some(keys)}),count(next)"
                                                                       f"{''.join(f',count({held(k, str())}),count({r}),count(*) FILTER ({_has(k)})' for k, r in zip(keys, some))} FROM {source} WHERE {where}", args).fetchone()
            out.update(documents=count, lines=int(lines), aed=str(aed), any=found, pairs=None if 'conjunction' in hide else pairs,
                       held=[dict(key=k, name=REGISTERS[k][0], doc=held[3 * i], related=held[3 * i + 1], either=held[3 * i + 2]) for i, k in enumerate(keys)])
            out['note'] = p.execute(f"SELECT r.note FROM value_run r JOIN value_set s ON s.run=r.id WHERE ? IN ('',s.sub){'' if sub else sides.only(p, 's.sub')} ORDER BY r.id DESC", (sub,)).fetchone()[0]
    return out


def rows(home, q, hide=()):
    """A page of the documents, the largest open amounts first. The headings come in the groups of columns()."""
    at, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    sub, where, args = _where(q, hide)
    fixed, groups = _listed(home, hide)
    names = [k for k, _ in fixed] + [k for _, some in groups for k, _, _ in some]
    total = lines = 0
    aed, found = Decimal(0), []
    with closing(pool.db(home)) as p, linefiles.Lines(home, pool=p) as files:
        if source := _source(files, p, {sub} if sub else sides.mine(p)):
            _runs(files, p)
            total, lines, aed = files.db.execute(f'SELECT count(*),coalesce(sum(lines),0),coalesce(sum(aed),0) FROM {source} WHERE {where}', args).fetchone()
            at = min(at, max(0, (total - 1) // size))
            found = files.db.execute(f"SELECT {','.join(map(_cell, names))} FROM (SELECT * FROM {source} WHERE {where} ORDER BY abs(aed) DESC,sub,k LIMIT {size} OFFSET {at * size}) v JOIN value_made r ON r.id=v.run ORDER BY abs(v.aed) DESC,v.sub,v.k", args).fetchall()
    return dict(headers=[name for _, name in fixed], groups=groups, rows=[list(r) for r in found], total=total, lines=int(lines), aed=str(e.round2(aed)), page=at)


def told(state):
    """standing() in a line, for the cover sheet of an Excel file."""
    if not state['at']:
        return 'Not computed yet'
    first = f"{state['since']} to " if state['since'] != state['at'] else ''
    more = [state['later'] and f"{state['later']:,} open lines came later", state['without'] and f"{state['without']:,} documents were not asked for",
            state['changed'] and f"changed since: {', '.join(state['changed'])}", state['none'] and f"not yet for {', '.join(state['none'])}"]
    return '; '.join([f"Computed {first}{state['at']} by {people.show(state['actor'])}", *filter(None, more)])


def export(home, q, dest, hide=()):
    """The documents the screen shows, with all their values."""
    sub, where, args = _where(q, hide)
    fixed, groups = _listed(home, hide)
    kinds = {'any': 'Found in any register', 'none': 'In no register', 'next': 'With a conjunction ticket', **{k: 'Found in ' + r[0] for k, r in REGISTERS.items()}}
    facts = [('Subnominal', sub or 'All subnominals'), ('Period', _asked(q)[1] or 'All periods'), ('Selection', kinds.get(q.get('found'), 'All open documents')), ('Ticket', q.get('doc', '')), ('Register values', told(standing(home, sub, hide)))]
    names = [*fixed, *((k, name) for _, some in groups for k, name, _ in some)]
    money = [i for i, (k, _) in enumerate(names) if k not in ('sub', 'doc', 'lines', 'money', 'kin', 'next', 'at')]
    with closing(pool.db(home)) as p, linefiles.Lines(home, pool=p) as files:
        source = _source(files, p, {sub} if sub else sides.mine(p))
        if not source:
            raise ValueError('Compute the registers first.')
        _runs(files, p)
        with report_style.Book(dest, 'Open documents and registers', facts) as b:
            b.sheet('Documents', [name for _, name in names], lambda x: x.rows(files.db.cursor(), [_cell(k) for k, _ in names], f'FROM {source} v JOIN value_made r ON r.id=v.run WHERE {where} ORDER BY abs(v.aed) DESC,v.sub,v.k', args, whole=[2]), money)
    return Path(dest).name
