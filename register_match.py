"""What the registers hold for the open lines of the Exception Pool, and which account would clear them.

LG, RAF and Short / Over are balances of accounts: AED 100.00 open in 17029 and AED -100.00 in LG for the same
ticket clear each other once an entry takes the line to LG. EMD and Paid Seat are lists of amounts without a
sign: they explain an open line of the same amount.

compute() takes the open lines of a subnominal and ticket together, with its original and reissued tickets when
asked, and adds up what each register holds for them, less what lines were given to its account before. Then it
says of each document what fits, see RESULTS, and changes nothing. The answer is kept in files in a folder of this
run of the app, so that the screen can turn its pages. check() and give() hand the accounts to tagging.py, which
checks them against the lines as they are then, splits a line that goes to several accounts, and saves.

page() and beside() say for the lines of the pool list and of its Excel file what each register holds.

Each register is read once, however many lines are open. Months in the archive are not read.
"""
import hashlib
import json
import shutil
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

import accounts
import archive
import datastore
import emd
import engine as e
import linefiles
import offsets
import operations
import pool
import related
import report_style
import short_over
import tagging
import ticket360
import tickets

# key: (name, whether its amounts have the sign of a balance, the account its amounts go to until an administrator chooses another, its part in features.py)
REGISTERS = {
    'lg': ('LG', True, 'LG', 'lg.view'),
    'raf': ('RAF', True, 'RAF', 'raf.view'),
    'short': ('Short / Over', True, '', 'short.view'),
    'emd': ('EMD', False, '', 'emd.view'),
    'paid': ('Paid Seat', False, '', 'paid.view'),
}
SIGNED = tuple(k for k, r in REGISTERS.items() if r[1])
SETS = ((0,), (1,), (2,), (0, 1), (0, 2), (1, 2), (0, 1, 2))  # which of SIGNED together can clear a document, the fewest first
BIT = {k: 1 << i for i, k in enumerate(SIGNED)}
RESULTS = {
    'clears': ('Clears', 'The register holds the opposite amount.'),
    'rate': ('Clears in its currency', 'The entered values are opposite; the AED differs by the exchange rate.'),
    'value': ('Amount of an EMD or Paid Seat', 'The open amount, or what LG, RAF and Short / Over leave of it, is one of these amounts.'),
    'more': ('Register holds more', 'The register holds the opposite amount and more, so it covers the document.'),
    'part': ('Covers a part', 'The register holds less than is open. The rest stays open.'),
    'shared': ('Open in another subnominal too', 'An amount fits, but the ticket is open in more than one subnominal and the amount is there only once.'),
    'same': ('Same amount, same sign', 'The two amounts add up and do not clear each other. Check the posting before you give the account.'),
    'taken': ('Taken before', 'Lines given to the account before have used what the register holds.'),
    'zero': ('Lines net to zero', 'The open lines of the document clear each other. Reconcile them.'),
    'other': ('Another amount', 'Found in a register, but no amount fits.'),
    'none': ('In no register', 'None of the registers compared has the ticket.'),
}
GIVES = ('clears', 'rate', 'value', 'more', 'part', 'shared', 'same')  # results that name an account
TEN = tickets.TEN
SEP = '\x1f'
CHUNK = 100_000   # open lines read at a time
PORTION = 20_000  # lines given their accounts in one save
SLICE = 400_000   # documents compared at a time
SHOW = 200
MONEY = "format('{{:,.2f}}',CAST({0} AS DOUBLE)/100)"
AED = "CAST(CAST(CAST({0} AS DECIMAL(20,2))/100 AS DECIMAL(18,2)) AS VARCHAR)"
USUAL = ("(length({0}) IN (10,13) AND {0} NOT GLOB '*[^0-9]*' OR length({0})=14 AND {0} GLOB '[0-9][0-9][0-9]-*' AND substr({0},5) NOT GLOB '*[^0-9]*')")  # as tickets.ticket()


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS register_account(register TEXT PRIMARY KEY,account TEXT NOT NULL,turned INTEGER NOT NULL DEFAULT 0,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID')


# ---- the account of each register --------------------------------------------------------------------

def given_to(c):
    """{register: key of the account its amounts go to, or ''}."""
    known, saved = accounts.by_key(c), dict(tuple(r) for r in c.execute('SELECT register,account FROM register_account'))
    out = {k: saved.get(k, r[2]) for k, r in REGISTERS.items()}
    return {k: v if v in known and known[v]['active'] and known[v]['kind'] == 'account' else '' for k, v in out.items()}


def turned(c):
    """The registers whose files show the amounts the other way round, as an administrator said: there the same sign clears."""
    return {r[0] for r in c.execute('SELECT register FROM register_account WHERE turned=1')}


def options(home):
    """What the screen starts with: the registers with their accounts, and the accounts to choose from."""
    with closing(pool.db(home)) as c:
        chosen, known, other = given_to(c), accounts.by_key(c), turned(c)
        return dict(registers=[dict(key=k, name=r[0], signed=r[1], account=chosen[k], turned=k in other) for k, r in REGISTERS.items()], maximum=str(operations.maximum(c)),
                    accounts=[[a['key'], a['name']] for a in sorted(known.values(), key=lambda a: a['place']) if a['kind'] == 'account' and a['active']])


def save_accounts(home, chosen, actor, signs=None):
    """An administrator says which account takes what a register holds, and which registers show their amounts the other way round.
    chosen: {register: key or ''}. signs: {register: whether it is turned}; one that is not named stays as it is."""
    signs = signs or {}
    if not isinstance(chosen, dict) or not isinstance(signs, dict) or not (chosen or signs) or set(chosen) - set(REGISTERS) or set(signs) - set(SIGNED):
        raise ValueError('Choose a listed register.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        known, was, other = accounts.by_key(c), given_to(c), turned(c)
        for key in REGISTERS:
            if key not in chosen and key not in signs:
                continue
            account, turn = str(chosen.get(key, was[key]) or ''), bool(signs.get(key, key in other))
            if account and (account not in known or known[account]['kind'] != 'account' or not known[account]['active']):
                raise ValueError('Choose a listed account.')
            if account == was[key] and turn == (key in other):
                continue
            c.execute('INSERT INTO register_account(register,account,turned,actor) VALUES(?,?,?,?) ON CONFLICT(register) DO UPDATE SET account=excluded.account,turned=excluded.turned,actor=excluded.actor,at=CURRENT_TIMESTAMP', (key, account, int(turn), actor))
            if account != was[key]:
                name = lambda k: known[k]['name'] if k else 'none'
                accounts._note(c, 'Register', f'{REGISTERS[key][0]}: {name(was[key])} to {name(account)}', actor)
            if turn != (key in other):
                accounts._note(c, 'Register', f'{REGISTERS[key][0]}: its files show the amounts ' + ('the other way round' if turn else 'as a balance'), actor)
    return options(home)


# ---- what a register holds for some tickets ----------------------------------------------------------

def _code(sql):
    """The airline code of a stored ticket as a number, NULL without one."""
    return f"CASE WHEN length({sql})=3 THEN try_cast({sql} AS INTEGER) END"


def _in_use(c, key):
    """(table, uploads that are not in the archive) of a register that is kept in line files."""
    if key in ('lg', 'raf'):
        return 'ref_line', ticket360.uploads(c, REGISTERS[key][0])
    if key == 'emd':
        return 'emd_row', emd.uploads(c)
    return 'paid_row', linefiles.used(c, 'paid_row', [r[0] for r in c.execute('SELECT id FROM paid_file')])


def _stamp(c, p, keys, chains):
    """A name for what the registers hold: another one once a file is loaded, taken out, put in the archive or brought back, or its sign is turned."""
    held = [[tuple(r) for r in c.execute('SELECT n,s,latest FROM soc_account WHERE active=1 ORDER BY n,s')] if k == 'short' else linefiles.listed(c, *_in_use(c, k)) for k in keys]
    return hashlib.sha256(repr([held, sorted(turned(p) & set(keys)), linefiles.listed(p, 'ticket_link') if chains else '']).encode()).hexdigest()


def _lines_of(files, c, key, wanted, few):
    """SQL for the lines of a register with one of the wanted ticket numbers, '' when it has none: n, code, aed and fc in fils, ccy, last (its month
    or day), id (of the line, for a register that finds one by two numbers). few: the numbers themselves when they are not many."""
    db = files.db
    if key == 'short':
        # A few are found by an index, without their airline code and with it.
        marks, asked = ','.join('?' * len(few)), [f'{n:010d}' for n in few]
        ways = [(f' AND l.doc IN ({marks})', asked), (f' AND length(l.doc)=13 AND substr(l.doc,-10) IN ({marks})', asked)] if few else [(" AND l.doc<>''", [])]
        rows = [r for way, args in ways for r in c.execute(f"SELECT group_concat(l.doc||char(31)||{e.cents('l.aed')}||char(31)||b.day,char(10)){short_over.OPEN}{way} GROUP BY b.id", args)]
        text = files.listed('d', [r[0] for r in rows])
        if not text:
            return ''
        db.execute(f"CREATE OR REPLACE TEMP TABLE short_open AS SELECT CAST(right(p[1],10) AS BIGINT) AS n,{_code('left(p[1],length(p[1])-10)')} AS code,CAST(p[2] AS BIGINT) AS aed,p[3] AS last "
                   f"FROM (SELECT string_split(d,'{SEP}') AS p FROM {text}) WHERE regexp_full_match(p[1],'([0-9]{{3}})?[0-9]{{10}}')")
        return f'SELECT n,code,aed,CAST(NULL AS BIGINT) AS fc,NULL AS ccy,last,NULL AS id FROM short_open WHERE n IN {wanted}'
    table, uploads = _in_use(c, key)
    source, of = files.source(table, uploads), linefiles.TABLES[table].files[0]
    if not source:
        return ''
    files.give(c, of, 'id,period')
    fils = {k: sql for k, (_, sql) in linefiles.TABLES[table].numbers().items()}
    source = f'(SELECT * FROM {source} WHERE {{}}) LEFT JOIN {of} u ON u.id=file'
    if key == 'emd':  # by its own number or by the ticket it belongs to
        one = lambda col, other: f"SELECT coalesce({other}_n IN {wanted},false) AS again,{col}_n AS n,{_code(col + '_c')} AS code,{fils['aed']} AS aed,{fils['fc']} AS fc,ccy,period AS last,CAST(file AS BIGINT)*{TEN}+line AS id FROM {source.format(f'{col}_n IN {wanted}')}"
        return f"{one('emd', 'ticket')} UNION ALL {one('ticket', 'emd')}"
    if key == 'paid':
        return f"SELECT ticket_n AS n,{_code('ticket_c')} AS code,CAST(NULL AS BIGINT) AS aed,{fils['fc']} AS fc,NULL AS ccy,period AS last,NULL AS id FROM {source.format(f'ticket_n IN {wanted}')}"
    return f"SELECT doc_n AS n,{_code('carrier')} AS code,{fils['aed']} AS aed,{fils['fc']} AS fc,ccy,period AS last,NULL AS id FROM {source.format(f'doc_n IN {wanted}')}"


def _schemas(c):
    for schema in (ticket360.schema, emd.schema, related.paid_schema, short_over.schema):  # for a register nobody has used yet
        schema(c)


def _entered(db, among):
    """The table entered(cid,ccy,fc): the entered value of the documents of a table, where all their lines have one, in one currency."""
    db.execute(f"""CREATE OR REPLACE TEMP TABLE entered AS SELECT cid,min(ccy) AS ccy,CAST(sum(fc) AS BIGINT) AS fc FROM member WHERE cid IN (SELECT cid FROM {among})
        GROUP BY cid HAVING count(fc)=count(*) AND min(ccy)=max(ccy) AND min(ccy)<>''""")


def _gather(files, c, keys, other=(), fits=None, say=lambda text: None):
    """For the tickets in the table ask(cid,n,code,own) of files.db the tables r_<register>(cid,lines,aed,fc,ccy,last,via,fits): what each register holds
    for the document cid. via: a ticket that is not open itself and has lines. fits: SQL that says of a line p and its document (c, and x with
    its entered value) whether their amounts agree, by register. other: the registers whose amounts are turned round."""
    db = files.db
    _schemas(c)
    few = [r[0] for r in db.execute('SELECT DISTINCT n FROM ask LIMIT 201').fetchall()]
    if len(few) > 200:
        db.execute('CREATE OR REPLACE TEMP TABLE number AS SELECT DISTINCT n FROM ask')
    wanted = '(SELECT n FROM number)' if len(few) > 200 else '(' + (','.join(map(str, few)) or 'NULL') + ')'
    for key in REGISTERS:
        found = _lines_of(files, c, key, wanted, few if len(few) <= 200 else ()) if key in keys and few else ''
        if found:
            say(f'Comparing with {REGISTERS[key][0]}')
        db.execute('CREATE OR REPLACE TEMP TABLE hit AS ' + (found or 'SELECT * FROM (SELECT 0::BIGINT AS n,0 AS code,0::BIGINT AS aed,0::BIGINT AS fc,NULL::VARCHAR AS ccy,NULL::VARCHAR AS last,0::BIGINT AS id) WHERE false'))
        # The same ten digits of two airlines: a document without its code does not say which one it means.
        db.execute('CREATE OR REPLACE TEMP TABLE unclear AS SELECT n FROM hit GROUP BY n HAVING min(code)<>max(code)')
        joined = """SELECT a.cid,a.own,h.* FROM ask a JOIN hit h ON h.n=a.n AND (a.code IS NULL OR h.code IS NULL OR a.code=h.code)
            WHERE NOT (a.code IS NULL AND a.n IN (SELECT n FROM unclear))"""
        test = (fits or {}).get(key)
        if test or key == 'emd':
            db.execute('CREATE OR REPLACE TEMP TABLE pair AS ' + joined)
            db.execute('DROP TABLE hit')
            joined = 'SELECT * FROM pair'
        if test:
            _entered(db, 'pair')
            joined = f'SELECT p.*,{test} AS fits FROM pair p JOIN cases c ON c.cid=p.cid LEFT JOIN entered x ON x.cid=p.cid'
        else:
            joined = f'SELECT *,false AS fits FROM ({joined})'
        if key == 'emd' and found:  # a line that both its numbers find counts once
            some = 'cid,own,n,aed,fc,ccy,last,fits'
            joined = (f'SELECT {some} FROM ({joined}) WHERE NOT again UNION ALL SELECT cid,bool_or(own),min(n),any_value(aed),any_value(fc),any_value(ccy),any_value(last),bool_or(fits) FROM ({joined}) WHERE again GROUP BY cid,id')
        way = '-' if key in other else ''
        db.execute(f"""CREATE OR REPLACE TABLE r_{key} AS SELECT cid,count(*) AS lines,CAST({way}sum(aed) AS BIGINT) AS aed,CAST({way}sum(fc) AS BIGINT) AS fc,CASE WHEN min(ccy)=max(ccy) AND count(ccy)=count(*) THEN min(ccy) END AS ccy,
            max(last) AS last,min(CASE WHEN NOT own THEN n END) AS via,bool_or(coalesce(fits,false)) AS fits FROM ({joined}) GROUP BY cid""")
    for name in ('hit', 'unclear', 'number', 'short_open', 'pair'):
        db.execute(f'DROP TABLE IF EXISTS {name}')


# ---- the comparison ----------------------------------------------------------------------------------

def _open_lines(files, p, sub, period, every, say):
    """The open lines with a ticket as the table line(id,sub,k,aed,fc,ccy) of files.db. k: the number the digits of the ticket make with a 1 before them."""
    cell = lambda name: f"coalesce(i.{name},'')"
    text = '||char(31)||'.join(('i.id', 'i.sub', "replace(i.doc,char(10),' ')", 'i.aed', cell('fc'), cell('ccy')))
    where, args = f" AND +i.state IN ('open','pending') AND i.doc<>'' AND {cell('branch')}<>'Exchange Impact' AND +i.sub IN (SELECT sub FROM scope WHERE active=1)", []
    where += ' AND NOT EXISTS(SELECT 1 FROM item_account a WHERE a.line_uid=i.line_uid' + (" AND a.entry<>'')" if every else ')')
    for column, value in (('sub', sub), ('period', period)):
        if value:
            where += f' AND +i.{column}=?'
            args.append(value)
    db, fils = files.db, lambda x: f'CAST(CAST(try_cast({x} AS DECIMAL(18,2)) AS DECIMAL(20,2))*100 AS BIGINT)'

    def texts(last=-1, done=0):
        while True:
            rows, n, last = p.execute(f'SELECT group_concat(t,char(10)),count(*),max(id) FROM (SELECT i.id AS id,{text} AS t FROM item i WHERE i.id>?{where} ORDER BY i.id LIMIT {CHUNK})', (last, *args)).fetchone()
            if not n:
                return
            done += n
            say(f'Reading the open lines, {done:,}')
            yield rows
    listed = files.listed('d', texts())
    db.execute('CREATE OR REPLACE TABLE line(id BIGINT,sub VARCHAR,k BIGINT,aed BIGINT,fc BIGINT,ccy VARCHAR)')
    if listed:
        db.execute(f"""INSERT INTO line SELECT CAST(p[1] AS BIGINT),p[2],CAST('1'||replace(trim(p[3]),'-','') AS BIGINT),{fils('p[4]')},{fils("nullif(trim(p[5]),'')")},upper(trim(p[6])) FROM (SELECT string_split(d,'{SEP}') AS p FROM {listed})
            WHERE regexp_full_match(trim(p[3]),'([0-9]{{3}}-?)?[0-9]{{10}}')""")


def _documents(files, chains):
    """From line, which it uses up, the tables cases (a document: the open lines of a subnominal and ticket, numbered by size, the largest first),
    member (its lines) and ask (the tickets the registers are asked for). chains: with the original and reissued tickets of each."""
    db = files.db
    if chains:
        db.execute('CREATE OR REPLACE TEMP TABLE asked AS SELECT DISTINCT k FROM line')
        tickets.climb(files, either=True)
        tickets.below(files)
    else:
        db.execute('CREATE OR REPLACE TABLE top(k BIGINT,t BIGINT)')
        db.execute('CREATE OR REPLACE TABLE family(t BIGINT,m BIGINT)')
    code = lambda k: f'CASE WHEN {k}>={1000 * TEN} THEN {k}//{TEN}-1000 END'
    db.execute(f'CREATE OR REPLACE TEMP TABLE twice AS SELECT k%{TEN} AS n FROM line WHERE k>={1000 * TEN} GROUP BY 1 HAVING min(k)<>max(k)')  # the same ten digits of two airlines
    db.execute(f"""CREATE OR REPLACE TEMP TABLE keyed AS SELECT l.*,coalesce(top.t,CASE WHEN l.k>={1000 * TEN} AND l.k%{TEN} IN (SELECT n FROM twice) THEN -l.k ELSE l.k%{TEN} END) AS key
        FROM line l LEFT JOIN top ON top.k=l.k""")
    db.execute('DROP TABLE line')
    db.execute(f"""CREATE OR REPLACE TABLE cases AS SELECT CAST(row_number() OVER (ORDER BY abs(aed) DESC,sub,key) AS INTEGER) AS cid,* FROM (
        SELECT sub,key,CAST(count(*) AS INTEGER) AS lines,CAST(sum(aed) AS BIGINT) AS aed,min(k) AS k,min(k%{TEN})<max(k%{TEN}) AS several FROM keyed GROUP BY sub,key)""")
    db.execute('CREATE OR REPLACE TABLE member AS SELECT c.cid,k.id,k.k,k.aed,k.fc,k.ccy FROM keyed k JOIN cases c ON c.sub=k.sub AND c.key=k.key')
    db.execute('DROP TABLE keyed')
    # One line and no other ticket of its family: nearly every document. The others need their tickets put together.
    alone = f'c.lines=1 AND c.key<{TEN}'
    db.execute(f"""CREATE OR REPLACE TABLE ask AS SELECT c.cid,c.k%{TEN} AS n,{code('c.k')} AS code,true AS own FROM cases c WHERE {alone} UNION ALL
        SELECT cid,n,CASE WHEN min(code)=max(code) THEN min(code) END,bool_or(own) FROM (SELECT m.cid,m.k%{TEN} AS n,{code('m.k')} AS code,true AS own FROM member m JOIN cases c ON c.cid=m.cid WHERE NOT ({alone})
            UNION ALL SELECT c.cid,f.m%{TEN},{code('f.m')},false FROM cases c JOIN family f ON f.t=c.key) GROUP BY cid,n""")
    for name in ('twice', 'top', 'family', 'asked'):
        db.execute(f'DROP TABLE IF EXISTS {name}')


def _given_before(files, p, chosen):
    """The table taken(cid,<register>...): AED in fils of the lines that have the account of a register already, open or cleared, and are not compared themselves."""
    db, of = files.db, {}
    for key in REGISTERS:
        if chosen[key]:
            of.setdefault(chosen[key], key)  # two registers with one account: the first takes it all
    rows = p.execute(f"SELECT i.id||char(31)||replace(trim(i.doc),'-','')||char(31)||{e.cents('i.aed')}||char(31)||a.account FROM item_account a CROSS JOIN item i ON i.line_uid=a.line_uid "
                     f"WHERE a.account IN ({','.join('?' * len(of))}) AND +i.state IN ('open','pending','offset') AND {USUAL.format('trim(i.doc)')}", tuple(of)) if of else iter(())
    text = files.listed('d', (r[0] for r in rows))
    split = f"SELECT string_split(d,'{SEP}') AS p FROM {text}" if text else 'SELECT NULL::VARCHAR[] AS p WHERE false'
    db.execute(f"CREATE OR REPLACE TEMP TABLE had AS SELECT CAST(p[1] AS BIGINT) AS id,CAST('1'||p[2] AS BIGINT) AS k,CAST(p[3] AS BIGINT) AS aed,p[4] AS account FROM ({split})")
    db.execute('DELETE FROM had WHERE id IN (SELECT id FROM member)')
    account = lambda key: next((a for a, k in of.items() if k == key), '')
    db.execute(f"""CREATE OR REPLACE TABLE taken AS SELECT a.cid,{','.join(f"CAST(coalesce(sum(h.aed) FILTER (h.account={linefiles.lit(account(key))}),0) AS BIGINT) AS {key}" for key in REGISTERS)}
        FROM ask a JOIN had h ON h.k%{TEN}=a.n AND (a.code IS NULL OR h.k<{1000 * TEN} OR h.k//{TEN}-1000=a.code) GROUP BY a.cid""")
    db.execute('DROP TABLE had')


def _known(db):
    """The documents a register knows as the table known(cid), and twin: the tickets among them that are open in several subnominals, with their names."""
    db.execute('CREATE OR REPLACE TABLE known AS ' + ' UNION '.join(f'SELECT cid FROM r_{k}' for k in REGISTERS))
    db.execute("""CREATE OR REPLACE TABLE twin AS SELECT key,list(sub ORDER BY sub) AS subs FROM cases WHERE aed<>0 AND key IN (SELECT key FROM cases c JOIN known f ON f.cid=c.cid) GROUP BY key HAVING count(*)>1""")


def _decide(db, tolerance, first_, last_):
    """SQL for the documents numbered first_ to last_ that a register knows, with what the registers hold and what fits. Amounts are in fils.

    b_<register> is what a register has left, l_ how many lines it has; t_<register> the part of the open amount that goes to its account, t_value the
    part an EMD or Paid Seat amount explains (which of them is in v), t_rate an exchange difference and rest what stays open."""
    keys, tol = list(REGISTERS), int(tolerance)
    base = ','.join(f'coalesce(r_{k}.lines,0) AS l_{k},r_{k}.aed AS aed_{k},r_{k}.fc AS fc_{k},r_{k}.ccy AS ccy_{k},r_{k}.last AS last_{k},r_{k}.via AS via_{k},coalesce(g.{k},0) AS g_{k},coalesce(r_{k}.fits,false) AS fits_{k}' for k in keys)
    near = f'WHERE cid BETWEEN {first_} AND {last_}'
    joins = ' '.join(f'LEFT JOIN (SELECT * FROM r_{k} {near}) r_{k} ON r_{k}.cid=c.cid' for k in keys)
    # What a register can take of the open amount: the opposite of what it has left.
    left = ','.join(f'CASE WHEN l_{k}>0 THEN -(coalesce(aed_{k},0)+g_{k}) ELSE 0 END AS c_{k}' for k in SIGNED)
    alike = lambda k: f'sign(c_{k})=sign(aed)'

    def first(test, other='0'):
        return 'CASE ' + ' '.join(f"WHEN {test([SIGNED[i] for i in s])} THEN {sum(BIT[SIGNED[i]] for i in s)}" for s in SETS) + f' ELSE {other} END'
    total = lambda ks: '+'.join(f'c_{k}' for k in ks)
    clears = lambda within: lambda ks: ' AND '.join([*(f'c_{k}<>0' for k in ks), *(alike(k) for k in ks if len(ks) > 1), f'abs(aed-({total(ks)}))<={within}'])
    rate = lambda ks: 'false' if 'short' in ks else ' AND '.join([*(f'c_{k}<>0 AND g_{k}=0 AND ccy_{k}=ccy AND {alike(k)}' for k in ks), f"ccy<>'AED' AND fc<>0 AND fc+{'+'.join(f'fc_{k}' for k in ks)}=0"])
    same = lambda ks: f'c_{ks[0]}<>0 AND abs(aed+c_{ks[0]})<={tol}' if len(ks) == 1 else 'false'
    covers = lambda ks: '+'.join(f'p_{k}' for k in ks) + '>=size' + ''.join(f' AND p_{k}>0' for k in ks)
    # An amount without a sign that is there more often than it was given before.
    value = lambda size, any_: f"""CASE WHEN l_emd>0 AND abs(abs(coalesce(aed_emd,0))-abs(g_emd))+{tol}>={size} AND ({'fits_emd OR ' if any_ else ''}abs(abs(aed_emd)-{size})<={tol}) OR l_emd>0 AND g_emd=0 AND {'fits_emd' if any_ else 'false'} THEN 'emd'
        WHEN l_paid>0 AND g_paid=0 AND ({'fits_paid OR ' if any_ else ''}coalesce(ccy,'')='AED' AND abs(abs(fc_paid)-{size})<={tol}) THEN 'paid' ELSE '' END"""
    here = f'(SELECT cid FROM known {near})'
    _entered(db, here)
    return f"""WITH a AS (SELECT c.*,x.ccy,x.fc,CASE WHEN c.aed<>0 THEN t.subs END AS twins,{base} FROM (SELECT * FROM cases {near}) c JOIN {here} f ON f.cid=c.cid LEFT JOIN entered x ON x.cid=c.cid LEFT JOIN twin t ON t.key=c.key {joins} LEFT JOIN taken g ON g.cid=c.cid),
      b AS (SELECT *,abs(aed) AS size,{left} FROM a),
      d AS (SELECT *,{','.join(f'CASE WHEN c_{k}<>0 AND {alike(k)} THEN abs(c_{k}) ELSE 0 END AS p_{k}' for k in SIGNED)} FROM b),
      f AS (SELECT *,{first(clears(0), first(clears(tol)) if tol else '0')} AS m_clears,{first(rate)} AS m_rate,{first(same)} AS m_same,{first(covers)} AS m_more,p_lg+p_raf+p_short AS part,{value('size', True)} AS v_all FROM d),
      h AS (SELECT *,CASE WHEN part>0 AND part<size THEN {value('(size-part)', False)} ELSE '' END AS v_rest FROM f),
      i AS (SELECT *,CASE WHEN aed=0 THEN 'zero' WHEN m_clears>0 THEN 'clears' WHEN m_rate>0 THEN 'rate' WHEN v_all<>'' THEN 'value' WHEN m_more>0 THEN 'more' WHEN v_rest<>'' THEN 'value' WHEN m_same>0 THEN 'same' WHEN part>0 THEN 'part'
          WHEN {' OR '.join(f'l_{k}>0 AND g_{k}<>0 AND c_{k}=0' for k in SIGNED)} OR l_emd>0 AND g_emd<>0 OR l_paid>0 AND g_paid<>0 THEN 'taken' WHEN {'+'.join(f'l_{k}' for k in keys)}>0 THEN 'other' ELSE 'none' END AS fit FROM h),
      j AS (SELECT *,CASE fit WHEN 'clears' THEN m_clears WHEN 'rate' THEN m_rate WHEN 'more' THEN m_more WHEN 'same' THEN m_same WHEN 'part' THEN 7 WHEN 'value' THEN CASE WHEN v_all='' THEN 7 ELSE 0 END ELSE 0 END AS mask,
          CAST(sign(aed) AS BIGINT) AS way FROM i),
      k AS (SELECT *,CASE WHEN mask&1=0 THEN 0 WHEN fit IN ('clears','rate') THEN c_lg WHEN fit='same' THEN aed ELSE way*least(p_lg,size) END AS u_lg FROM j),
      m AS (SELECT *,CASE WHEN mask&2=0 THEN 0 WHEN fit IN ('clears','rate') THEN c_raf WHEN fit='same' THEN aed ELSE way*least(p_raf,size-abs(u_lg)) END AS u_raf FROM k),
      o AS (SELECT *,CASE WHEN mask&4=0 THEN 0 WHEN fit IN ('clears','rate') THEN c_short WHEN fit='same' THEN aed ELSE way*least(p_short,size-abs(u_lg)-abs(u_raf)) END AS u_short FROM m),
      q AS (SELECT *,aed-u_lg-u_raf-u_short AS over FROM o)
      SELECT cid,sub,k,lines,aed,size,several,fit,twins,{','.join(f'l_{k},aed_{k},fc_{k},last_{k}' for k in keys)},{','.join(f'c_{k},via_{k}' for k in SIGNED)},
        CASE WHEN twins IS NOT NULL AND fit IN ('clears','rate','value','more','part','same') THEN 'shared' ELSE fit END AS kind,
        CAST(u_lg+CASE WHEN fit='clears' AND u_lg<>0 THEN over ELSE 0 END AS BIGINT) AS t_lg,CAST(u_raf+CASE WHEN fit='clears' AND u_lg=0 AND u_raf<>0 THEN over ELSE 0 END AS BIGINT) AS t_raf,
        CAST(u_short+CASE WHEN fit='clears' AND u_lg=0 AND u_raf=0 THEN over ELSE 0 END AS BIGINT) AS t_short,
        CAST(CASE WHEN fit='value' THEN over ELSE 0 END AS BIGINT) AS t_value,CASE WHEN fit='value' THEN CASE WHEN v_all<>'' THEN v_all ELSE v_rest END ELSE '' END AS v,
        CAST(CASE WHEN fit='rate' THEN over ELSE 0 END AS BIGINT) AS t_rate,CAST(CASE WHEN fit='part' THEN over ELSE 0 END AS BIGINT) AS rest FROM q"""


def _words(chosen):
    """SQL for the columns used (the registers a result rests on) and what (in words, what happens to the open amount)."""
    say, name = lambda sql: MONEY.format(sql), {k: r[0] for k, r in REGISTERS.items()}
    under = lambda k: f"CASE WHEN via_{k} IS NOT NULL THEN ' under '||lpad(CAST(via_{k} AS VARCHAR),10,'0') ELSE '' END"
    part = lambda k: f"CASE WHEN t_{k}<>0 THEN '{name[k]} '||{say(f't_{k}')}||CASE WHEN fit IN ('more','same') AND size<>abs(c_{k}) THEN ' of '||{say(f'c_{k}')} ELSE '' END||{under(k)} END"
    takes = "concat_ws(', '," + ','.join([*map(part, SIGNED), f"CASE WHEN t_value<>0 THEN CASE v WHEN 'emd' THEN '{name['emd']}' ELSE '{name['paid']}' END||' '||{say('t_value')} END", f"CASE WHEN t_rate<>0 THEN 'Exchange '||{say('t_rate')} END"]) + ')'
    used = "concat_ws(' + '," + ','.join([*(f"CASE WHEN t_{k}<>0 THEN '{name[k]}' END" for k in SIGNED), "CASE v WHEN 'emd' THEN 'EMD' WHEN 'paid' THEN 'Paid Seat' END"]) + ')'
    what = f"""CASE WHEN fit='zero' THEN 'Reconcile the lines' WHEN fit='none' THEN '' WHEN fit='taken' THEN 'Nothing is left' WHEN fit='other' THEN 'No amount fits'
        ELSE {takes}||CASE WHEN rest<>0 THEN ', '||{say('rest')}||' stays open' ELSE '' END||CASE WHEN fit='same' THEN ', same sign' ELSE '' END||CASE WHEN twins IS NOT NULL THEN '; also open in '||array_to_string(list_filter(twins,x->x<>sub),', ') ELSE '' END END"""
    return used, what


def _said_before(q):
    """The wishes of a comparison, checked: dict(registers, sub, period, every, chains, tolerance)."""
    keys = [k for k in REGISTERS if k in str(q.get('registers') or ','.join(REGISTERS)).split(',')]
    if not keys:
        raise ValueError('Choose at least one register.')
    if q.get('lines', 'none') not in ('none', 'all'):
        raise ValueError('Choose which lines are compared.')
    return dict(registers=keys, sub=e.normalize_sub(q['sub']) if str(q.get('sub') or '').strip() else '', period=e.period_key(q['period']) if str(q.get('period') or '').strip() else '',
                every=q.get('lines') == 'all', chains=str(q.get('chains', '1')) == '1', tolerance=str(q.get('tolerance') or '').strip())


def compute(home, q, folder, hide=(), say=lambda text: None):
    """Compare the open lines with the registers; the answer goes to a new folder in folder. hide: registers this person may not see.
    Returns what rows(), check() and export() need, with the figures the screen shows."""
    wish = _said_before(q)
    keys = [k for k in wish['registers'] if k not in hide]
    if not keys:
        raise ValueError('These registers are switched off for you.')
    place = Path(folder) / f'registers-{uuid.uuid4().hex}'
    place.mkdir(parents=True)
    try:
        with closing(offsets.connect(home)) as p, closing(e.db(home)) as c, linefiles.Lines(home, inputs=c, pool=p) as files:
            p.execute('BEGIN')
            tolerance = int(operations.tolerance(p, wish['tolerance'] or '0') * 100)
            chosen, other, known, db = given_to(p), turned(p), accounts.by_key(p), files.db
            _open_lines(files, p, wish['sub'], wish['period'], wish['every'], say)
            say('Looking up original and reissued tickets' if wish['chains'] else 'Reading the registers')
            _documents(files, wish['chains'] and 'reissue' not in hide)
            near = lambda a, b: f'abs(abs({a})-abs({b}))<={tolerance}'
            _gather(files, c, keys, other, dict(emd=f"{near('p.aed', 'c.aed')} OR p.ccy=x.ccy AND p.fc<>0 AND abs(p.fc)=abs(x.fc)", paid='p.fc<>0 AND abs(p.fc)=abs(x.fc)'), say)
            say('Comparing the amounts')
            _given_before(files, p, {k: v if k in keys else '' for k, v in chosen.items()})
            _known(db)
            used, what = _words(chosen)
            put = lambda sql, name: db.execute(f"COPY ({sql}) TO {linefiles.lit(place / name)} (FORMAT PARQUET,ROW_GROUP_SIZE 20480)")
            several = f'SELECT cid,CAST(count(DISTINCT k%{TEN}) AS INTEGER) AS docs FROM member WHERE cid IN (SELECT cid FROM cases WHERE several) GROUP BY cid'
            count = db.execute('SELECT count(*) FROM cases').fetchone()[0]
            for part, start in enumerate(range(1, max(count, 1) + 1, SLICE)):
                put(f"SELECT r.* EXCLUDE(size,several,fit,twins,{','.join(f'c_{k},via_{k}' for k in SIGNED)}),coalesce(d.docs,1) AS docs,{used} AS used,{what} AS what FROM ({_decide(db, tolerance, start, start + SLICE - 1)}) r LEFT JOIN ({several}) d ON d.cid=r.cid", f'case-{part:03d}.parquet')
            put(f"""SELECT c.cid,c.sub,c.k,c.lines,c.aed,CASE WHEN c.aed=0 THEN 'zero' ELSE 'none' END AS kind,coalesce(d.docs,1) AS docs,'' AS used,CASE WHEN c.aed=0 THEN 'Reconcile the lines' ELSE '' END AS what
                FROM cases c LEFT JOIN ({several}) d ON d.cid=c.cid WHERE c.cid NOT IN (SELECT cid FROM known)""", 'none.parquet')
            put('SELECT cid,id FROM member ORDER BY cid,id', 'line.parquet')
            held = {k: db.execute(f'SELECT count(*),coalesce(sum(lines),0) FROM r_{k}').fetchone() for k in keys}
            groups = db.execute(f"SELECT kind,used,count(*),sum(lines),CAST(sum(aed) AS BIGINT) FROM {_files(dict(place=place))[0]} GROUP BY 1,2").fetchall()
            empty = [REGISTERS[k][0] for k in keys if not held[k][0] and not _loaded(c, k)]
            wish['chains'] = wish['chains'] and 'reissue' not in hide
            note, stamp = archive.notes(home, *(REGISTERS[k][0] for k in keys if k != 'short'), *(['Reissue'] if wish['chains'] else [])), _stamp(c, p, keys, wish['chains'])
    except BaseException:
        shutil.rmtree(place, ignore_errors=True)
        raise
    order = list(RESULTS)
    groups.sort(key=lambda g: (order.index(g[0]), -g[2], g[1]))
    fils = lambda n: str(e.from_cents(n))
    return dict(wish, place=str(place), stamp=stamp, turned=[REGISTERS[k][0] for k in keys if k in other], hints=_hints(groups, keys), at=datetime.now().strftime('%H:%M'), registers=keys, lines=int(sum(g[3] for g in groups)), documents=sum(g[2] for g in groups), aed=fils(sum(g[4] for g in groups)), accounts=chosen, note=note, empty=empty,
                names={k: v['name'] for k, v in known.items()}, tolerance=fils(tolerance), held=[[REGISTERS[k][0], *held[k]] for k in keys],
                results=[dict(kind=k, used=u, name=RESULTS[k][0], text=RESULTS[k][1], documents=n, lines=int(m), aed=fils(v), gives=k in GIVES) for k, u, n, m, v in groups])


def _hints(groups, keys):
    """[[register, documents with the same sign, documents it clears]] where the first are more: its files may show the amounts the other way round."""
    out = []
    for k in keys:
        name = REGISTERS[k][0]
        same, clears = (sum(g[2] for g in groups if g[0] in kinds and name in g[1].split(' + ')) for kinds in (('same',), ('clears', 'rate', 'more', 'part')))
        if same >= 5 and same > clears:
            out.append([name, same, clears])
    return out


def anything(home):
    """Whether any of the registers has lines in use: without them the pool list needs no column for them. It is asked at each start, so it only reads."""
    own = dict(lg='ref_upload', raf='ref_upload', short='soc_line', emd='emd_file', paid='paid_file')
    with closing(e.db(home)) as c:
        there = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return any(own[k] in there and _loaded(c, k) for k in REGISTERS)


def _loaded(c, key):
    """Whether a register has any lines in use."""
    if key == 'short':
        return bool(c.execute('SELECT 1' + short_over.OPEN + ' LIMIT 1').fetchone())
    table, uploads = _in_use(c, key)
    counts = linefiles.counts(c, table)
    return any(counts.get(x) for x in uploads)


# ---- reading the answer ------------------------------------------------------------------------------

def _where(state, q, allowed=None):
    """(condition, arguments) on case.parquet for what the screen shows or has ticked."""
    sql, args = 'true', []
    if q.get('cids'):
        ids = [int(x) for x in str(q['cids']).split(',') if x.strip().isdigit()]
        listed, given = linefiles.many(ids, 'INTEGER')
        sql += f' AND cid IN (SELECT {listed})'
        args.append(given)
    for column in ('kind', 'used'):
        if q.get(column):
            sql += f' AND {column}=?'
            args.append(q[column])
    if str(q.get('sub') or '').strip():
        sql += ' AND sub=?'
        args.append(e.normalize_sub(q['sub']))
    if str(q.get('doc') or '').strip():
        t = tickets.ticket(q['doc'])
        if not t:
            raise ValueError('Enter a ticket of 10 or 13 digits.')
        sql += f' AND cid IN (SELECT cid FROM asked_for WHERE n=?)'
        args.append(int(t[-10:]))
    if allowed is not None:
        listed, given = linefiles.many(sorted(allowed))
        sql += f' AND sub IN (SELECT {listed})'
        args.append(given)
    return sql, args


def _files(state):
    at = Path(state['place'])
    if not (at / 'line.parquet').is_file():
        raise ValueError('Compute the registers again.')
    read = lambda *names: f"read_parquet([{','.join(linefiles.lit(at / name) for name in names)}])"
    return f"(SELECT * FROM {read(*sorted(x.name for x in at.glob('case-*.parquet')))} UNION ALL BY NAME SELECT * FROM {read('none.parquet')})", read('line.parquet')


def _asked_for(db, state, q):
    """For a search by document: the open ticket each document is shown with."""
    if str(q.get('doc') or '').strip():
        db.execute(f'CREATE OR REPLACE TEMP TABLE asked_for AS SELECT cid,k%{TEN} AS n FROM {_files(state)[0]}')


def _name(k):
    return f"{REGISTERS[k][0]} {'FC' if k == 'paid' else 'AED'}"


def _cells(keys):
    """SQL for the columns subnominal, document, lines, open AED, what each register holds, and what clears it."""
    held = lambda k: f"CASE WHEN l_{k}>0 THEN {AED.format('fc_paid' if k == 'paid' else f'coalesce(aed_{k},fc_{k})')} END"
    return ['sub', "substr(CAST(k AS VARCHAR),2)||CASE WHEN docs>1 THEN ' +'||(docs-1) ELSE '' END", 'lines', AED.format('aed'), *map(held, keys), 'what']


def rows(state, q):
    """A page of the documents with one result, the largest amounts first; the first cell is the number of the document."""
    page, size = offsets.paging(q.get('page', 0), q.get('size', 25))
    with closing(datastore.duck()) as db:
        _asked_for(db, state, q)
        where, args = _where(state, q)
        cases, _ = _files(state)
        total, lines, aed, *any_ = db.execute(f"SELECT count(*),coalesce(sum(lines),0),coalesce(sum(aed),0),{','.join(f'bool_or(l_{k}>0)' for k in state['registers'])} FROM {cases} WHERE {where}", args).fetchone()
        keys = [k for k, has in zip(state['registers'], any_) if has]  # a column for each register that has something here
        page = min(page, max(0, (total - 1) // size))
        found = db.execute(f"SELECT cid,{','.join(_cells(keys))} FROM {cases} WHERE {where} ORDER BY cid LIMIT {size} OFFSET {page * size}", args).fetchall()
    return dict(headers=['Subnominal', 'Document', 'Lines', 'Open AED', *map(_name, keys), 'What clears it'], rows=[list(r) for r in found], total=total, lines=int(lines), aed=str(e.from_cents(aed)), page=page)


# ---- giving the accounts -----------------------------------------------------------------------------

def share(lines, takes):
    """What each line gets: {line: [(account, fils)]}, or None when it has to be done by hand.

    lines: {line: fils}. takes: [(account, fils)], in total what the lines are; the account None keeps its part open. A line that has the
    amount of an account goes there as a whole; what is then left is filled up in order, or one line takes the smaller amounts."""
    takes, out, left = [t for t in takes if t[1]], {}, dict(lines)
    if len(takes) == 1:
        return {line: [(takes[0][0], n)] for line, n in lines.items()}
    for t in sorted(takes, key=lambda t: -abs(t[1])):
        fits = next((line for line, n in left.items() if n == t[1]), None)
        if fits is not None and len(left) > 1:
            out[fits] = [(t[0], left.pop(fits))]
            takes.remove(t)
    if not takes:  # what is left nets to zero: with the first account
        return {**out, **{line: [(next(iter(out.values()))[0][0], n)] for line, n in left.items()}} if not sum(left.values()) else None
    if len(takes) == 1:
        return {**out, **{line: [(takes[0][0], n)] for line, n in left.items()}}
    signs = {n > 0 for n in left.values() if n} | {n > 0 for _, n in takes}
    if len(signs) == 1:
        queue = [list(t) for t in takes]
        for line, n in left.items():
            parts = out.setdefault(line, [])
            while n:
                use = queue[0][1] if abs(queue[0][1]) <= abs(n) else n
                parts.append((queue[0][0], use))
                n -= use
                queue[0][1] -= use
                if not queue[0][1]:
                    queue.pop(0)
            if not parts:  # a line of nothing
                parts.append((takes[0][0], 0))
        return out
    most = max(takes, key=lambda t: (t[0] is None, abs(t[1])))
    others = [t for t in takes if t is not most]
    small = sum(n for _, n in others)
    line = next((x for x, n in sorted(left.items(), key=lambda x: -abs(x[1])) if (n > 0) == (small > 0) and abs(n) > abs(small)), None)
    if line is None or len({n > 0 for _, n in others}) > 1:
        return None
    return {**out, **{x: [(most[0], n)] for x, n in left.items() if x != line}, line: [*others, (most[0], left[line] - small)]}


def _instead(q):
    """{register: account} chosen for this time only."""
    try:
        found_ = json.loads(q.get('accounts') or '{}')
    except ValueError:
        found_ = None
    if not isinstance(found_, dict) or set(found_) - set(REGISTERS) or any(not isinstance(a, str) for a in found_.values()):
        raise ValueError('Choose a listed account.')
    return found_


def _portions(home, state, q, allowed):
    """The chosen documents as lists for tagging.py, PORTION lines at a time: (data, dict(changed, by_hand) with what is left out)."""
    account, rate = str(q.get('account') or ''), q.get('rate', 'exchange')
    with closing(datastore.duck()) as db, closing(pool.db(home)) as p:
        with closing(e.db(home)) as c:
            if _stamp(c, p, state['registers'], state['chains']) != state['stamp']:
                raise ValueError('A register was changed after the comparison. Compute again.')
        known, chosen = accounts.by_key(p), given_to(p)
        instead = _instead(q)
        if any(a and (a not in known or known[a]['kind'] != 'account' or not known[a]['active']) for a in (account, *instead.values())):
            raise ValueError('Choose a listed account.')
        chosen.update({k: a for k, a in instead.items() if a})
        _asked_for(db, state, q)
        where, args = _where(state, q, allowed)
        cases, lines = _files(state)
        if not account:
            where += f" AND kind IN ({','.join(linefiles.lit(k) for k in GIVES)})"
            short = db.execute(f"SELECT DISTINCT k FROM (SELECT unnest([{','.join(f'CASE WHEN t_{k}<>0 THEN {linefiles.lit(k)} END' for k in SIGNED)},nullif(v,'')]) AS k FROM {cases} WHERE {where}) WHERE k IS NOT NULL", args).fetchall()
            lack = [REGISTERS[k][0] for (k,) in short if not chosen[k]]
            if lack:
                raise ValueError(f'Choose the account that takes the amounts of {" and ".join(sorted(lack))}.')
            exchange = known.get('EXCHANGE') if rate == 'exchange' else None
            exchange = 'EXCHANGE' if exchange and exchange['active'] else ''
        used = [account] if account else list(dict.fromkeys([*(v for v in chosen.values() if v), *([exchange] if exchange else [])]))
        heads_ = ['Line ID', 'Revision', 'Entry', *(known[k]['name'] for k in used), 'Comment']
        cur = db.execute(f"""SELECT c.*,l.ids,CAST(sum(c.lines) OVER (ORDER BY c.cid)//{PORTION} AS INTEGER) AS portion FROM (SELECT cid,aed,lines,{','.join(f't_{k}' for k in SIGNED)},t_value,v,t_rate,rest,
            {','.join(f'l_{k},aed_{k},fc_{k},last_{k}' for k in REGISTERS)} FROM {cases} WHERE {where}) c JOIN (SELECT cid,list(id ORDER BY id) AS ids FROM {lines} WHERE cid IN (SELECT cid FROM {cases} WHERE {where}) GROUP BY cid) l ON l.cid=c.cid ORDER BY c.cid""", [*args, *args])
        names = [d[0] for d in cur.description]
        now, data, count = None, [], dict(changed=0, by_hand=0)

        def ready():
            return dict(name='Compute registers', headers=heads_, rows=data, named=True), dict(count)
        while batch := cur.fetchmany(2000):
            batch = [dict(zip(names, r)) for r in batch]
            pool_lines = {r['id']: r for r in p.execute("SELECT i.id,i.line_uid,i.annotation_version,i.state,i.comment,coalesce(a.entry,'') AS entry,a.account," + e.cents('i.aed') + ' AS v FROM item i LEFT JOIN item_account a ON a.line_uid=i.line_uid '
                                                         'WHERE i.id IN (SELECT value FROM json_each(?))', (json.dumps([x for d in batch for x in d['ids']]),))}
            for d in batch:
                if now is not None and d['portion'] != now and data:
                    yield ready()
                    data, count = [], dict(changed=0, by_hand=0)
                now = d['portion']
                mine = [pool_lines.get(x) for x in d['ids']]
                if any(r is None or r['state'] not in ('open', 'pending') or r['entry'] or (r['account'] and not state['every']) for r in mine) or sum(r['v'] for r in mine) != d['aed']:
                    count['changed'] += 1
                    continue
                if account:
                    takes = [(account, d['aed'] or 1)]  # every line as a whole, whatever they come to
                else:
                    takes = [*((chosen[k], d['t_' + k]) for k in SIGNED), (chosen.get(d['v'], ''), d['t_value']), (exchange, d['t_rate']), (None, d['rest'])]
                    if d['t_rate'] and not exchange:  # with the amount it comes from
                        at = next(i for i, t in enumerate(takes) if t[1])
                        takes[at], takes[4] = (takes[at][0], takes[at][1] + d['t_rate']), ('', 0)
                    by = {}
                    for name, n in takes:
                        by[name] = by.get(name, 0) + n
                    takes = [(name, n) for name, n in by.items() if n]
                parts = share({r['line_uid']: r['v'] for r in mine}, takes)
                if parts is None:
                    count['by_hand'] += 1
                    continue
                note = found(d) if q.get('note') == '1' else ''
                for r in mine:
                    shares = {}
                    for name, n in parts[r['line_uid']]:
                        shares[name] = shares.get(name, 0) + n
                    if list(shares) == [None]:
                        continue
                    whole = len(shares) == 1
                    data.append([r['line_uid'], str(r['annotation_version']), known[next(iter(shares))]['name'] if whole else '',
                                 *('' if whole or not shares.get(k) else str(e.from_cents(shares[k])) for k in used), '' if r['comment'] else note])
        if data or any(count.values()):
            yield ready()


def found(d):
    """What the registers hold for a document, in words: 'LG -100.00 (2026-09), Paid Seat 45.00'."""
    out = []
    for k, (name, _, _, _) in REGISTERS.items():
        if d['l_' + k]:
            n = d['fc_' + k] if k == 'paid' or d['aed_' + k] is None else d['aed_' + k]
            out.append(f"{name} {e.from_cents(n):,.2f}" + (f" ({d['last_' + k]})" if d['last_' + k] else ''))
    return ', '.join(out)


def check(home, state, q, allowed=None, say=lambda text: None):
    """What giving the chosen documents their accounts would change, with the proofs give() needs. Nothing is saved."""
    out = dict(lines=0, whole=0, split=0, changed=0, by_hand=0, problems=0, subs=set(), shown=[], not_used=[], proofs=[])
    totals, rest = {}, [0, e.ZERO]
    for data, left in _portions(home, state, q, allowed):
        found_ = tagging.check(home, data, allowed) if data['rows'] else None
        out['proofs'].append(found_['proof'] if found_ and found_['lines'] else '')
        for k, n in left.items():
            out[k] += n
        if not found_:
            continue
        for k in ('lines', 'whole', 'split'):
            out[k] += found_[k]
        out['problems'] += found_['problems'] + found_['missing']
        out['subs'] |= set(found_['subs'])
        for name, n, v in found_['totals']:
            at = totals.setdefault(name, [0, e.ZERO])
            at[0], at[1] = at[0] + n, at[1] + e.val(v)
        rest = [rest[0] + found_['rest'][0], rest[1] + e.val(found_['rest'][1])]
        for k in ('shown', 'not_used'):
            out[k] += found_[k][:SHOW - len(out[k])]
        out['ready'], out['headers'] = found_['ready'], found_['headers']
        say(f'Checked {out["lines"]:,} lines')
    if allowed is not None:
        with closing(datastore.duck()) as db:
            _asked_for(db, state, q)
            (every, args), (mine, own) = _where(state, q), _where(state, q, allowed)
            out['outside'] = db.execute(f'SELECT (SELECT count(*) FROM {_files(state)[0]} WHERE {every})-(SELECT count(*) FROM {_files(state)[0]} WHERE {mine})', [*args, *own]).fetchone()[0]
    return dict(out, subs=sorted(out['subs']), totals=[[k, n, str(v)] for k, (n, v) in sorted(totals.items())], rest=[rest[0], str(rest[1])])


def proposal(home, state, q, dest, allowed=None):
    """The same accounts as the Excel list of Accounts for entries: to change there, and to load on that screen."""
    filled = {}
    for data, _ in _portions(home, state, q, allowed):
        names = data['headers'][3:-1]
        filled.update((r[0], (r[2], {n: v for n, v in zip(names, r[3:-1]) if v}, r[-1])) for r in data['rows'])
    if not filled:
        raise ValueError('No line can be given an account.')
    return tagging.template(home, dest, filled=filled)


def give(home, state, q, proofs, actor, allowed=None, save=lambda label, fn: fn(), say=lambda text: None):
    """Give the accounts exactly as check() found them. Each portion of lines is a save of its own: save wraps it (replica.Sharing.run on a shared workspace)."""
    done = dict(lines=0, whole=0, split=0, parts=0, rest=0, stopped='')
    for (data, _), proof in zip(_portions(home, state, q, allowed), proofs):
        if not proof:
            continue
        try:
            made = save('Accounts on open lines', lambda: tagging.apply(home, data, proof, actor, allowed))
        except ValueError as exc:
            if not done['lines']:
                raise
            done['stopped'] = str(exc)
            break
        for k in ('lines', 'whole', 'split', 'parts', 'rest'):
            done[k] += made[k]
        say(f'{done["lines"]:,} lines have their account')
    return done


# ---- Excel -------------------------------------------------------------------------------------------

LINE_HEAD = ('Subnominal', 'Period', 'Document', 'Line ID', 'Branch', 'Sale / Refund', 'Invoice', 'Currency', 'Entered value', 'Accounted AED')


def export(home, state, q, dest):
    """The documents with one result, or all, and their open lines."""
    keys, cases = state['registers'], _files(state)[0]
    amounts = [_name(k) for k in keys]
    facts = [('Subnominal', state['sub'] or 'All subnominals'), ('Period', state['period'] or 'All periods'), ('Result', RESULTS[q['kind']][0] + (f": {q['used']}" if q.get('used') else '') if q.get('kind') in RESULTS else 'All results'),
             ('Tolerance AED', state['tolerance']), ('Amounts turned round', ', '.join(state['turned'])), ('Archive', state['note'])]
    title = 'CASE kind ' + ' '.join(f'WHEN {linefiles.lit(k)} THEN {linefiles.lit(v[0])}' for k, v in RESULTS.items()) + ' END'
    with report_style.Book(dest, 'Open lines and registers', facts) as b, closing(datastore.duck()) as db, closing(offsets.connect(home)) as p, p:
        _asked_for(db, state, q)
        where, args = _where(state, q)
        cells = _cells(keys)
        b.sheet('Results', ('Result', 'Register', 'Documents', 'Lines', 'Open AED'), ([r['name'], r['used'], r['documents'], r['lines'], r['aed']] for r in state['results']), (4,))
        b.sheet('Documents', ('Subnominal', 'Document', 'Lines', 'Open AED', *amounts, 'Result', 'What clears it'), lambda x: x.rows(db.cursor(), [*cells[:-1], title, 'what'], f'FROM {cases} WHERE {where} ORDER BY cid', args, whole=[2]), range(3, 4 + len(keys)))
        # The lines as they are now, beside what was found for their document.
        p.execute('CREATE TEMP TABLE match_case(cid INTEGER PRIMARY KEY,' + ','.join(f'a{i} TEXT' for i in range(len(keys))) + ',result TEXT,what TEXT)')
        p.execute('CREATE TEMP TABLE match_line(id INTEGER PRIMARY KEY,cid INTEGER)')
        cur = db.execute(f"SELECT cid,{','.join([*cells[4:-1], title, 'what'])} FROM {cases} WHERE {where}", args)
        while batch := cur.fetchmany(20000):
            p.executemany(f"INSERT INTO temp.match_case VALUES({','.join('?' * (len(keys) + 3))})", batch)
        cur = db.execute(f'SELECT id,cid FROM {_files(state)[1]} WHERE cid IN (SELECT cid FROM {cases} WHERE {where})', args)
        while batch := cur.fetchmany(20000):
            p.executemany('INSERT INTO temp.match_line VALUES(?,?)', batch)
        given = tagging.labels(p, state['sub'])
        p.create_function('label_of', 1, lambda uid: given.get(uid, ('', ''))[0])
        b.sheet('Lines', (*LINE_HEAD, *amounts, 'Result', 'What clears it', 'Remarks', 'Comment', 'Account'), lambda x: x.rows(
            p, ('i.sub', 'i.period', 'i.doc', 'i.line_uid', 'i.branch', 'i.tag', 'i.inv', 'i.ccy', 'i.fc', 'i.aed', *(f'm.a{i}' for i in range(len(keys))), 'm.result', 'm.what', 'i.remarks', 'i.comment', 'label_of(i.line_uid)' if given else "''"),
            "FROM temp.match_line l CROSS JOIN temp.match_case m ON m.cid=l.cid CROSS JOIN main.item i ON i.id=l.id WHERE i.state IN ('open','pending') ORDER BY m.cid,i.id"), (8, 9, *range(10, 10 + len(keys))))
    return Path(dest).name


# ---- beside the lines of the pool --------------------------------------------------------------------

def _ask_for(files, docs):
    """The table ask for the documents of docs, a DuckDB relation with the column d; cid is the number of the document in the table doc(cid,d)."""
    db, digits = files.db, "replace(trim(d),'-','')"
    db.execute(f"CREATE OR REPLACE TABLE doc AS SELECT CAST(row_number() OVER () AS INTEGER) AS cid,d FROM (SELECT DISTINCT d FROM {docs}) WHERE regexp_full_match(trim(d),'([0-9]{{3}}-?)?[0-9]{{10}}')")
    db.execute(f"CREATE OR REPLACE TABLE ask AS SELECT cid,CAST(right({digits},10) AS BIGINT) AS n,{_code(f'left({digits},length({digits})-10)')} AS code,true AS own FROM doc")


def page(home, docs, hide=()):
    """For the few documents of a page: dict(found={document: [[register, amount, lines, latest month or day, whether it is a balance]]}, open={document:
    {subnominal: AED of its open lines}})."""
    docs, keys, out, there = [str(d) for d in docs if tickets.ticket(d)][:200], [k for k in REGISTERS if k not in hide], {}, {}
    if docs and keys:
        with closing(pool.db(home)) as p:
            other = turned(p)
        with closing(e.db(home)) as c, linefiles.Lines(home, inputs=c) as files:
            _ask_for(files, files.listed('d', docs))
            _gather(files, c, keys, other)
            for k in keys:
                for d, aed, fc, n, last in files.db.execute(f'SELECT doc.d,r.aed,r.fc,r.lines,r.last FROM r_{k} r JOIN doc ON doc.cid=r.cid').fetchall():
                    out.setdefault(d, []).append([REGISTERS[k][0], str(e.from_cents(fc if aed is None else aed)), n, last or '', REGISTERS[k][1]])
    if out:
        with closing(pool.db(home)) as p:
            for d, sub, n in p.execute(f"SELECT doc,sub,sum({e.cents('aed')}) FROM item WHERE doc IN ({','.join('?' * len(out))}) AND +state IN ('open','pending') AND coalesce(branch,'')<>'Exchange Impact' GROUP BY doc,sub", list(out)):
                there.setdefault(d, {})[sub] = str(e.from_cents(n))
    return dict(found=out, open=there)


def beside(home, p, files, found, args, hide=()):
    """Give SQL on the connection p of the pool what the registers hold for many documents, in temp.register_found(doc,<register>...), amounts as text.
    found, args: SQL on p that gives the documents. Returns [(heading, SQL of the column for item.doc)]."""
    keys = [k for k in REGISTERS if k not in hide]
    p.execute('DROP TABLE IF EXISTS temp.register_found')
    p.execute(f"CREATE TEMP TABLE register_found(doc TEXT PRIMARY KEY,{','.join(f'{k} TEXT' for k in REGISTERS)}) WITHOUT ROWID")
    text = files.listed('d', (r[0] for r in p.execute(found, args)))
    if text and keys:
        with closing(e.db(home)) as c, linefiles.Lines(home, inputs=c) as own:
            _ask_for(own, text)
            _gather(own, c, keys, turned(p))
            amount = lambda k: 'NULL' if k not in keys else AED.format('r_paid.fc' if k == 'paid' else f'coalesce(r_{k}.aed,r_{k}.fc)')
            cur = own.db.execute(f"SELECT doc.d,{','.join(map(amount, REGISTERS))} FROM doc {' '.join(f'LEFT JOIN r_{k} ON r_{k}.cid=doc.cid' for k in keys)} WHERE {' OR '.join(f'r_{k}.lines>0' for k in keys)}")
            while batch := cur.fetchmany(20000):
                p.executemany(f"INSERT INTO temp.register_found VALUES({','.join('?' * (1 + len(REGISTERS)))})", batch)
    return [(_name(k), f"coalesce((SELECT {k} FROM temp.register_found f WHERE f.doc=item.doc),'')") for k in keys]
