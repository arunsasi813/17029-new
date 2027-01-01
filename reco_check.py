"""What a reconciliation would do, before it does it: figures for the screen, and an Excel file with every document and line.

Three things are checked before they are saved: a run of the reconciliation (run()), the approval of proposals (approval()) and a manual
reconciliation (manual()). Each works everything out as the real step does, inside a transaction that is rolled back. What it found is kept
in a small database on this PC until the next check (Kept), so that the Excel file is written without working it out again. The step itself
is done with the proof of its check: when anything changed since, nothing is saved.

What stays open is told with its reason (WHY), because "nothing was reconciled" says little.
"""
import json
from contextlib import closing
from decimal import Decimal
from itertools import islice
from pathlib import Path

import datastore
import engine as e
import gl_dates
import holding
import issue_work
import offsets
import report_style

NOW, LATER = 'Offset', 'Proposal'
KINDS = {'Sale': 'Sale', 'Refund': 'Refund', 'Other': 'Others', '': 'Without a type'}
WHY = {  # why a document stays open, in the order they are asked
    'one': 'All its lines have the same sign',
    'types': 'It nets only with a Sale against a Refund: use Manual Reco',
    'others': 'It nets among Others: tick "Also clear Others among themselves"',
    'untyped': 'It nets only with a line whose type is not known: use Manual Reco',
    'tolerance': 'What is left is above the tolerance',
    # in steps (reco_steps.py)
    'off': 'It nets, but no step that is switched on takes it',
    'none': 'No lines of it net within what the steps allow',
    'many': 'It has too many lines to try every part: use Manual Reco',
}
GROUPS = ('Treatment', 'Document', 'Type', 'Lines', 'Debit AED', 'Credit AED', 'Difference AED')
FIGURES = ('Treatment', 'Type', 'Documents', 'Lines', 'Debit AED', 'Credit AED', 'Difference AED', 'Not at zero')
LINES = ('Treatment', 'Group', 'Document of the group', 'Type', 'Line ID', 'Subnominal', 'Period', 'Document', 'Sale / Refund', 'Branch', 'Invoice', 'OF DOC', 'Currency', 'Entered value', 'Accounted AED', 'OF GL Date', 'Comment', 'Final remarks')
LEFT = ('Document', 'Lines', 'Debit AED', 'Credit AED', 'Net AED', 'Why it stays open')
SHOWN = 100
money = lambda fils: str(e.from_cents(int(fils)))


class Kept:
    """The result of the last check: a database in a folder of its own that goes with the next one."""

    def __init__(self):
        self.folder = datastore.own_folder('check')
        self.path = Path(self.folder.name) / 'check.sqlite'
        self.stats = {}
        with closing(self.open()) as k, k:
            k.executescript('CREATE TABLE line(how TEXT,n INTEGER,doc TEXT,kind TEXT,id INTEGER,v INTEGER);CREATE TABLE stay(doc TEXT,lines INTEGER,up INTEGER,down INTEGER,why TEXT)')

    def open(self):
        k = datastore.scratch(self.path)
        k.execute('PRAGMA journal_mode=OFF')
        k.execute('PRAGMA synchronous=OFF')
        return k

    def put(self, table, rows):
        rows = iter(rows)
        with closing(self.open()) as k, k:
            while some := list(islice(rows, 20000)):
                k.executemany(f"INSERT INTO {table} VALUES({','.join('?' * len(some[0]))})", (tuple(r) for r in some))

    def close(self):
        self.folder.cleanup()


# ---- the three checks --------------------------------------------------------------------------------

def _stays(c, others, tol):
    """(document, lines, debit, credit, why) of the open documents a run leaves alone. After offsets.plan()."""
    c.execute('CREATE TEMP TABLE taken(key TEXT,kind TEXT,PRIMARY KEY(key,kind)) WITHOUT ROWID')
    for some in ("SELECT key,kind FROM temp.fits", 'SELECT key,kind FROM temp.waits', "SELECT key,kind FROM temp.pairs UNION SELECT key,'Other' FROM temp.pairs", 'SELECT key,kind FROM temp.loose'):
        c.execute('INSERT OR IGNORE INTO temp.taken ' + some)
    fils = int(tol * 100)
    rows = c.execute("""SELECT s.key,count(*),sum(max(s.v,0)),sum(min(s.v,0)),max(s.kind='Sale'),max(s.kind='Refund'),max(s.kind='Other'),max(s.kind='') FROM temp.scan s
        WHERE NOT EXISTS(SELECT 1 FROM temp.taken t WHERE t.key=s.key AND t.kind=s.kind) GROUP BY s.key ORDER BY abs(sum(s.v))>?,s.key""", (fils,))
    for doc, n, up, down, sale, refund, other, untyped in rows:
        near = abs(up + down) <= fils
        why = 'one' if not up or not down else 'tolerance' if not near else 'types' if sale and refund else 'untyped' if untyped else 'others' if not others and other and not sale and not refund else 'tolerance'
        yield doc, n, up, down, why


def _proposed(c, where, args=(), kinds=True):
    """The lines of proposals as rows of Kept.line. kinds: temp.scan is there."""
    for n, r in enumerate(c.execute(f"SELECT doc,members FROM offset_proposal WHERE state='pending' AND {where} ORDER BY doc,rowid", args).fetchall(), 1):
        rows = c.execute(f"SELECT id,tag,branch,{e.cents('aed')} AS v FROM item WHERE id IN (SELECT json_extract(value,'$[0]') FROM json_each(?)) ORDER BY id", (r['members'],)).fetchall()
        kind = 'Conjunction tickets' if offsets.paired(r['doc']) else ' with '.join(dict.fromkeys(KINDS[k] for k in sorted({offsets.category(x) for x in rows}, key=('Sale', 'Refund', 'Other', '').index)))
        for x in rows:
            yield LATER, n, r['doc'], kind, x['id'], x['v']


def _figures(kept, c, sub, mode, how):
    """The statistics of what is kept. how: the treatment that is done now."""
    n, v = c.execute(f"SELECT count(*),coalesce(sum({e.cents('aed')}),0) FROM item WHERE sub=? AND state IN ('open','pending')", (sub,)).fetchone()
    with closing(kept.open()) as k:
        k.execute('CREATE INDEX IF NOT EXISTS line_group ON line(how,n)')
        k.execute('CREATE TABLE grp AS SELECT how,n,doc,kind,count(*) AS lines,sum(max(v,0)) AS up,sum(min(v,0)) AS down,sum(v) AS net FROM line GROUP BY how,n')
        by = [[a, b, g, lines, money(up), money(down), money(net), off] for a, b, g, lines, up, down, net, off in
              k.execute('SELECT how,kind,count(*),sum(lines),sum(up),sum(down),sum(net),sum(net<>0) FROM grp GROUP BY how,kind ORDER BY how,min(rowid)')]
        total = {}
        for a, g, lines, up, down, net, off in k.execute('SELECT how,count(*),sum(lines),sum(up),sum(down),sum(net),sum(net<>0) FROM grp GROUP BY how'):
            total[a] = dict(documents=g, lines=lines, debit=money(up), credit=money(down), difference=money(net), off=off)
        shown = [[a, doc, kind, lines, money(up), money(down), money(net)] for a, doc, kind, lines, up, down, net in
                 k.execute(f'SELECT how,doc,kind,lines,up,down,net FROM grp ORDER BY how=?,abs(net) DESC,up DESC,doc LIMIT {SHOWN}', (LATER if how == NOW else '',))]
        why = [[WHY[w], n_, lines, money(net)] for w, n_, lines, net in k.execute('SELECT why,count(*),sum(lines),sum(up+down) FROM stay GROUP BY why ORDER BY why=\'one\',why=\'tolerance\',count(*) DESC')]
    done = total.get(how, dict(documents=0, lines=0, debit='0.00', credit='0.00', difference='0.00', off=0))
    fils = int(Decimal(done['difference']) * 100)
    impact = fils if mode == 'exchange' else 0
    return dict(sub=sub, mode=mode, by=by, headers=FIGURES, done=done, later=total.get(LATER) if how == NOW else None, impact=money(impact), without=money(fils - impact), shown=shown, group_headers=GROUPS,
                before=[n, money(v)], after=[n - done['lines'] + bool(impact), money(v - fils + impact)], why=why, why_headers=('Why they stay open', 'Documents', 'Lines', 'Net AED'))


def run(home, sub, tolerance, mode, basis='document', at_once='all', others=False):
    """Check a run of the reconciliation. Returns Kept; stats has the figures and the proof."""
    kept = Kept()

    def look(c, out, proof):
        if basis != 'conjunction':
            kept.put('line', c.execute(f"SELECT '{NOW}',f.n,f.key,CASE f.kind WHEN 'Other' THEN 'Others' ELSE f.kind END,s.id,s.v FROM temp.fits f CROSS JOIN temp.scan s ON s.key=f.key AND s.kind=f.kind ORDER BY f.n,s.id"))
            kept.put('stay', _stays(c, others, e.typed_money(tolerance, 'tolerance')))
        kept.put('line', _proposed(c, 'sub=?', (e.normalize_sub(sub),)))
        held = c.execute(f"SELECT count(DISTINCT doc),count(*) FROM item WHERE sub=? AND state='open' AND {holding.sql(c)}", (e.normalize_sub(sub),)).fetchone()
        return dict(_figures(kept, c, e.normalize_sub(sub), mode, NOW), proof=proof, basis=basis, tolerance=str(tolerance), at_once=at_once, others=others, held=list(held), locked=len([1 for r in c.execute(f"SELECT 1 FROM item WHERE sub=? AND state='open' AND {issue_work.sql(c)}", (e.normalize_sub(sub),))]),
                    **{k: str(v) if isinstance(v, Decimal) else v for k, v in out.items() if k in ('entries', 'entry_docs', 'entry_codes', 'mixed', 'left', 'unclassified', 'note')})
    try:
        kept.stats = offsets.generate(home, sub, tolerance, mode, basis, at_once, others, look=look)
    except BaseException:
        kept.close()
        raise
    return kept


def steps(home, sub, tolerance, mode, basis, order):
    """Check a run of the reconciliation in steps. Returns Kept; stats has the figures by step and the proof."""
    import reco_steps
    kept, sub = Kept(), e.normalize_sub(sub)
    fils = int(e.typed_money(tolerance, 'tolerance') * 100)
    some = any(on and reco_steps.STEPS[k][2] for k, on, _ in reco_steps.clean(order))

    def stays(c):
        for doc, n, up, down, many in c.execute('SELECT s.key,count(*),sum(max(s.v,0)),sum(min(s.v,0)),max(s.key IN (SELECT key FROM temp.many)) FROM temp.scan s WHERE NOT EXISTS(SELECT 1 FROM temp.member m WHERE m.id=s.id) '
                                                'GROUP BY s.key ORDER BY abs(sum(s.v))>?,s.key', (fils,)):
            yield doc, n, up, down, 'one' if not up or not down else 'off' if abs(up + down) <= fils else 'many' if many else 'none' if some else 'tolerance'

    def look(c, out, proof):
        kept.put('line', c.execute(f"SELECT '{NOW}',f.n,f.key,f.kind,s.id,s.v FROM temp.fits f JOIN temp.member m ON m.n=f.n JOIN temp.scan s ON s.id=m.id ORDER BY f.n,s.id"))
        kept.put('stay', stays(c))
        held = c.execute(f"SELECT count(DISTINCT doc),count(*) FROM item WHERE sub=? AND state='open' AND {holding.sql(c)}", (sub,)).fetchone()
        return dict(_figures(kept, c, sub, mode, NOW), proof=proof, basis=basis, tolerance=str(tolerance), steps=reco_steps.clean(order), took=out['steps'], held=list(held), **{k: str(v) if isinstance(v, Decimal) else v for k, v in out.items() if k in ('entries', 'entry_docs', 'entry_codes', 'many', 'note')})
    try:
        kept.stats = reco_steps.run(home, sub, tolerance, mode, basis, order, look=look)
    except BaseException:
        kept.close()
        raise
    return kept


def approval(home, mode, keys=None, sub='', allowed=None):
    """Check the approval of proposals: these, or all of a subnominal."""
    kept = Kept()
    try:
        with closing(offsets.connect(home)) as c:
            c.execute('BEGIN')
            if keys is None:
                sub = e.normalize_sub(sub)
                kept.put('line', _proposed(c, 'sub=?', (sub,)))
                proof = offsets.pending_snapshot(c, sub)[1]
            else:
                subs = {r[0] for r in c.execute(f"SELECT DISTINCT sub FROM offset_proposal WHERE state='pending' AND id IN ({','.join('?' * len(keys))})", keys)}
                if len(subs) != 1:
                    raise ValueError('Select pending proposals of one subnominal.')
                sub, = subs
                kept.put('line', _proposed(c, f"id IN ({','.join('?' * len(keys))})", keys))
                proof = ''
            if allowed is not None and sub not in allowed:
                raise ValueError('Subnominal is outside your assignments.')
            kept.stats = dict(_figures(kept, c, sub, mode, LATER), proof=proof)
            c.rollback()
    except BaseException:
        kept.close()
        raise
    return kept


def manual(home, sub, ids, tolerance=None, allowed=None, issue=0):
    """Check a manual reconciliation of these lines."""
    import operations
    checked, kept = operations.check(home, sub, ids, allowed, tol=tolerance, issue=issue), Kept()
    with closing(offsets.connect(home)) as c:
        kept.put('line', c.execute(f"SELECT '{NOW}',1,'Manual selection','Manual',id,{e.cents('aed')} FROM item WHERE sub=? AND line_uid IN (SELECT value FROM json_each(?)) ORDER BY id", (e.normalize_sub(sub), json.dumps(ids))))
        kept.stats = dict(_figures(kept, c, e.normalize_sub(sub), 'exchange', NOW), **{k: checked[k] for k in ('proof', 'limit', 'entries')})
    return kept


# ---- the Excel file ------------------------------------------------------------------------------------

def export(home, kept, dest):
    """The check as a workbook: the figures, each document, each line, and what stays open."""
    s = kept.stats
    facts = [('Subnominal', s['sub']), ('Difference', 'Exchange Impact line' if s['mode'] == 'exchange' else 'No line, recorded'), *([('Tolerance AED', s['tolerance'])] if 'tolerance' in s else []), ('State', 'Before it is saved: nothing was offset yet')]
    with closing(offsets.connect(home)) as c, closing(kept.open()) as k, report_style.Book(dest, 'Reconciliation to confirm', facts) as b:
        done = s['done']
        b.sheet('Statistics', ('Figure', 'Value'), [
            ('Documents offset', done['documents']), ('Lines offset', done['lines']), ('Debit AED', Decimal(done['debit'])), ('Credit AED', Decimal(done['credit'])), ('Difference AED', Decimal(done['difference'])),
            ('Documents with a difference', done['off']), ('Exchange Impact AED to be posted', Decimal(s['impact'])), ('Difference AED without a line', Decimal(s['without'])),
            *([('Proposals that wait for approval', s['later']['documents']), ('Lines of the proposals', s['later']['lines']), ('Difference AED of the proposals', Decimal(s['later']['difference']))] if s.get('later') else []),
            ('Open lines before', s['before'][0]), ('Open AED before', Decimal(s['before'][1])), ('Open lines after', s['after'][0]), ('Open AED after', Decimal(s['after'][1]))], (), widths={0: 38, 1: 22})
        b.sheet('By type', FIGURES, [[*r[:4], *map(Decimal, r[4:7]), r[7]] for r in s['by']], (4, 5, 6))
        fils = lambda v: e.from_cents(int(v))
        b.sheet('Documents', GROUPS, ([a, doc, kind, n, fils(up), fils(down), fils(net)] for a, doc, kind, n, up, down, net in k.execute('SELECT how,doc,kind,lines,up,down,net FROM grp ORDER BY how,n')), (4, 5, 6))

        def lines():
            rows = k.execute('SELECT how,n,doc,kind,id FROM line ORDER BY how,n,id')
            while some := rows.fetchmany(5000):
                found = {r['id']: r for r in c.execute('SELECT id,line_uid,sub,period,doc,tag,branch,inv,ofdoc,ccy,fc,aed,gl_date,comment,remarks FROM item WHERE id IN (SELECT value FROM json_each(?))', (json.dumps([r[4] for r in some]),))}
                for how, n, doc, kind, ident in some:
                    r = found.get(ident)
                    if r is not None:
                        yield [how, n, doc, kind, r['line_uid'], r['sub'], r['period'], r['doc'], r['tag'], r['branch'], r['inv'], r['ofdoc'], r['ccy'], None if r['fc'] in (None, '') else Decimal(r['fc']), Decimal(r['aed']), gl_dates.text(r['gl_date'], r['period']), r['comment'], r['remarks']]
        b.sheet('Lines', LINES, lines(), (13, 14))
        if k.execute('SELECT 1 FROM stay LIMIT 1').fetchone():
            b.sheet('Stays open', LEFT, ([doc, n, fils(up), fils(down), fils(up + down), WHY[why]] for doc, n, up, down, why in k.execute("SELECT doc,lines,up,down,why FROM stay ORDER BY why='one',why='tolerance',why,doc")), (2, 3, 4))
    return dict(name=Path(dest).name)
