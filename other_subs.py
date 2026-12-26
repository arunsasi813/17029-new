"""What the other subnominals have open for the documents of a subnominal, as somebody computed it.

Information beside the exceptions, like the register values (register_values.py), and read from the Exception Pool only: for each open ticket
of the subnominal the AED that is open in other subnominals for the ticket itself, for its original ticket, and for its related tickets, the
others of its reissue chain. Each says in which subnominals it is, the original and the related ones also with their numbers. Debit and
credit subnominals both count.

compute() works them out for one subnominal and keeps them until the next computation, in a line file (linefiles.py, table other_value) that
other_set names. Only documents that were found elsewhere have a line. computed.py says when it was made, and what every subnominal had open
then, so that a screen can say which of them changed.
"""
import uuid
from contextlib import closing
from pathlib import Path

import computed
import coord
import engine as e
import linefiles
import offsets
import pool
import register_values as rv

TABLE = 'other_value'  # of linefiles
SPEC = linefiles.TABLES[TABLE]
OPEN = "state IN ('open','pending')"
COLUMNS = ('Other subnominals', [('oth', 'Other subnominals document AED', 'Document'), ('oth_in', 'Document open in', 'Open in'),
                                 ('oth_o', 'Other subnominals original ticket AED', 'Original'), ('oth_in_o', 'Original ticket open in', 'Open in'),
                                 ('oth_r', 'Other subnominals related AED', 'Related'), ('oth_in_r', 'Related open in', 'Open in'), ('oth_at', 'Other subnominals computed', 'Computed')])
KEYS = tuple(k for k, _, _ in COLUMNS[1])
LINKED = KEYS[2:6]  # those that come from the reissue links
NAMED = 6           # tickets that are named in a cell at most
FORM = 'Original ticket'  # in what a computation used: the original ticket is told apart. An earlier version counted it among the related ones


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS other_set(sub TEXT PRIMARY KEY,pack INTEGER NOT NULL,documents INTEGER NOT NULL,found INTEGER NOT NULL) WITHOUT ROWID')


def state(c):
    """{subnominal: [open lines, AED in fils]}: from an index alone, so that it takes a moment."""
    out = {}
    for one in ('open', 'pending'):
        for sub, n, v in c.execute(f"SELECT sub,count(*),sum({e.cents('aed')}) FROM item INDEXED BY item_state WHERE state=? GROUP BY sub", (one,)):
            x = out.setdefault(sub, [0, 0])
            x[0] += n
            x[1] += v
    return out


def _lines(files, c, now, kept, say):
    """The open tickets of the whole pool as a relation: sub, k, v in fils. kept: a dict that lasts as long as a run over several subnominals.
    They are read once for it, and again when the pool has changed."""
    key = repr(sorted(now.items()))
    if kept.get('key') != key or not Path(kept['path']).is_file():
        def texts():
            last = done = 0
            while True:
                rows, n, last_ = c.execute("SELECT group_concat(t,char(10)),count(*),max(id) FROM (SELECT id,sub||char(31)||replace(doc,char(10),' ')||char(31)||aed AS t FROM item WHERE id>? "
                                           f"AND +{OPEN} AND doc<>'' ORDER BY id LIMIT 50000)", (last,)).fetchone()
                if not n:
                    return
                last, done = last_, done + n
                say(f'Reading the open lines of all subnominals, {done:,}')
                yield rows
        found = files.listed('d', texts())
        path = Path(kept.get('folder') or files.temp) / f'{uuid.uuid4().hex}.parquet'
        parts = f"(SELECT string_split(d,'{rv.SEP}') AS p FROM {found})" if found else '(SELECT CAST([] AS VARCHAR[]) AS p WHERE false)'
        files.db.execute(f"COPY (SELECT p[1] AS sub,{rv.KEY.format('p[2]')} AS k,CAST(sum({rv._fils('p[3]')}) AS BIGINT) AS v FROM {parts} WHERE {rv.TICKET.format('p[2]')} GROUP BY 1,2) "
                         f"TO {linefiles.lit(str(path))} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)")
        if old := kept.get('path'):
            Path(old).unlink(missing_ok=True)
        kept.update(key=key, path=str(path))
    return f"read_parquet({linefiles.lit(kept['path'])})"


def compute(home, sub, actor, save=lambda label, fn: fn(), say=lambda text: None, kept=None, more=''):
    """Work the values out for the open documents of a subnominal and keep them. save(label, fn) runs the save, which takes a moment. more:
    months of earlier financial years whose reissues are read as well. Returns dict(sub, documents, found, note)."""
    import archive
    import years
    sub, kept = e.normalize_sub(sub), {} if kept is None else kept
    with years.reading(home, more) as said, closing(offsets.connect(home)) as p, closing(e.db(home)) as c, linefiles.Lines(home, inputs=c, pool=p) as files:
        p.execute('BEGIN')
        offsets.active(p, sub)
        db, was, now = files.db, _pack(p, sub), state(p)
        pack = p.execute(f'SELECT 1+max(coalesce((SELECT max(pack) FROM other_set),0),coalesce((SELECT max(file) FROM {linefiles.CATALOG} WHERE tbl=?),0))', (TABLE,)).fetchone()[0]
        last = p.execute('SELECT coalesce(max(id),0) FROM item').fetchone()[0]
        lines, mine, listed = _lines(files, p, now, kept, say), linefiles.lit(sub), []
        db.execute(f'CREATE TABLE want AS SELECT k FROM {lines} WHERE sub={mine}')
        count = db.execute('SELECT count(*) FROM want').fetchone()[0]
        say('Following the reissue links')
        wanted, _ = rv.families(files)
        say('Looking in the other subnominals')
        db.execute(f'CREATE TEMP TABLE hit AS SELECT k%{rv.TEN} AS n,CASE WHEN k>={1000 * rv.TEN} THEN k//{rv.TEN}-1000 END AS code,sub,v FROM {lines} WHERE sub<>{mine} AND k%{rv.TEN} IN {wanted}')
        db.execute(f'CREATE TEMP TABLE part AS SELECT a.own,a.g,a.n,h.sub,max(h.code) AS code,sum(h.v) AS v {rv.matched(db)} GROUP BY 1,2,3,4')
        # The document itself, the first ticket of its chain, and the others of the chain.
        first = f'w.t%{rv.TEN}'
        db.execute(f"""CREATE TEMP TABLE beyond AS SELECT g AS k,'d' AS kind,n,NULL AS code,sub,v FROM part WHERE own
            UNION ALL SELECT w.k,CASE WHEN p.n={first} THEN 'o' ELSE 'r' END,p.n,p.code,p.sub,p.v FROM who w JOIN part p ON NOT p.own AND p.g=w.t AND p.n<>w.n""")
        # In words, one entry for each ticket: "1762858000001 in M205 9.30, M692 174.14; 2858000002 in M205 78.64". A place alone needs no amount.
        ticket = "CASE WHEN kind='d' THEN '' ELSE CASE WHEN max(code) IS NULL THEN '' ELSE lpad(CAST(max(code) AS VARCHAR),3,'0') END||lpad(CAST(n AS VARCHAR),10,'0')||' in ' END"
        db.execute(f"""CREATE TEMP TABLE told AS SELECT k,kind,CAST(sum(v) AS BIGINT) AS v,array_to_string(list(t ORDER BY n)[1:{NAMED}],'; ')||CASE WHEN count(*)>{NAMED} THEN ' and '||(count(*)-{NAMED})||' more' ELSE '' END AS names
            FROM (SELECT k,kind,n,sum(v) AS v,{ticket}||string_agg(sub||CASE WHEN many>1 THEN ' '||{rv.MONEY.format('v')} ELSE '' END,', ' ORDER BY length(sub),sub) AS t
                FROM (SELECT *,count(*) OVER (PARTITION BY k,kind) AS many FROM beyond) GROUP BY k,kind,n) GROUP BY 1,2""")
        one = lambda kind, end: f"{rv.AMOUNT.format(f'any_value(v) FILTER (kind={linefiles.lit(kind)})')} AS oth{end},any_value(names) FILTER (kind={linefiles.lit(kind)}) AS oth_in{end}"
        select = f"SELECT {mine} AS sub,k,{one('d', '')},{one('r', '_r')},{one('o', '_o')} FROM told GROUP BY k"
        found = files.write(TABLE, pack, select, to=listed)['rows']
        note = ' '.join(filter(None, (said, archive.note(p, 'Reissue'))))

    def keep():
        with closing(offsets.connect(home)) as p, p:
            p.execute('BEGIN IMMEDIATE')
            if _pack(p, sub) != was or p.execute(f'SELECT 1 FROM {linefiles.CATALOG} WHERE tbl=? AND file=?', (TABLE, pack)).fetchone():
                raise coord.Later('Another computation of the other subnominals was saved at the same moment. Compute again.')
            if was:
                linefiles.drop(p, TABLE, was)
            linefiles.enter(p, listed)
            p.execute('INSERT OR REPLACE INTO other_set VALUES(?,?,?,?)', (sub, pack, count, found))
            computed.note(p, 'others', sub, actor, f"{found:,} of {count:,} document{'' if count == 1 else 's'} open in another subnominal", '', {**now, FORM: 1}, last)
    say('Keeping the values')
    save('Values of other subnominals', keep)
    return dict(sub=sub, documents=count, found=found, note=note)


# ---- what is kept ------------------------------------------------------------------------------------

def _pack(c, sub):
    r = c.execute('SELECT pack FROM other_set WHERE sub=?', (sub,)).fetchone()
    return r[0] if r else None


def any_kept(home):
    with closing(pool.db(home)) as c:
        return c.execute('SELECT 1 FROM other_set LIMIT 1').fetchone() is not None


def hidden(home, hide):
    """What is left out of the columns of an Excel file: also those of the other subnominals, while nothing was computed."""
    return hide if hide is None or 'others' in hide or any_kept(home) else {*hide, 'others'}


def source(files, p, subs=None):
    """What is kept for some subnominals or for all, as a relation without lines when there is nothing."""
    packs = [r[1] for r in p.execute('SELECT sub,pack FROM other_set') if subs is None or r[0] in subs]
    return (files.source(TABLE, packs) if packs else '') or f'(SELECT {SPEC.empty()} WHERE false)'


def made(files, p):
    """The table other_made(sub,made) in files.db: when each subnominal was computed."""
    files.db.execute('CREATE OR REPLACE TABLE other_made(sub VARCHAR,made VARCHAR)')
    if rows := [(r[0], computed.local(r[1])) for r in p.execute("SELECT sub,at FROM computed WHERE kind='others'")]:
        files.db.execute('INSERT INTO other_made SELECT unnest(?::VARCHAR[]),unnest(?::VARCHAR[])', [[r[0] for r in rows], [r[1] for r in rows]])


def told(key):
    """SQL of a value beside a line l, with source() as o and other_made as om."""
    return f"CASE WHEN l.k IS NOT NULL THEN coalesce(om.made,'{rv.NEVER}') END" if key == 'oth_at' else f'CAST(o.{key} AS VARCHAR)'


def page(files, p, keys):
    """{(subnominal, ticket): {key of COLUMNS: value}} for the few lines of a page, keys: the (subnominal, ticket) that are asked for."""
    subs, out = {s for s, _ in keys}, {}
    dates = {r[0]: computed.local(r[1]) for r in p.execute("SELECT sub,at FROM computed WHERE kind='others'")}
    if not dates:  # nobody uses it yet
        return {}
    for key in keys:
        out[key] = {'oth_at': dates.get(key[0], rv.NEVER)}
    numbers = ','.join(map(str, sorted({k for _, k in keys})))
    for sub, k, *r in files.db.execute(f"SELECT sub,k,{','.join(f'CAST({x} AS VARCHAR)' for x in KEYS[:-1])} FROM {source(files, p, subs)} WHERE k IN ({numbers})").fetchall() if numbers else ():
        if (sub, k) in out:
            out[sub, k].update({x: v for x, v in zip(KEYS[:-1], r) if v is not None})
    return out
