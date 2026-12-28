"""Final remarks from the next month tag.

Two rules, for the open lines of a subnominal after its next month tagging (related.py):

  - A line whose final remark says that it is accounted in the subsequent month, but that has no next month tag, becomes Under review.
  - A line of the current month, the last one released, that has the tag gets "Refunds-Credit note accounted in subsequent month" when it is
    a Refund and "Sales-Invoice accounted in subsequent month" otherwise, unless its document has an open line in an earlier month. That is
    for lines without a final remark, or with one of the four texts these rules use: what somebody else wrote stays.

Lines in an entry are left alone, and those that came into the pool after the tagging wait for the next one. An administrator switches it on (switches.py): it then runs after every next month tagging. It can also be
checked and saved by hand. The line keeps in its history which remark was replaced; a line that had none is only counted in the run.
"""
import hashlib
from contextlib import closing

import accounts
import engine as e
import offsets
import pool
import related
import review
import sides
import switches

SWITCH, LINKED = 'auto-remarks', 'auto-remarks-linked'
SOURCE = 'Next month tag'
HEAD = ('Subnominal', 'Month', 'To Under review', 'To Sales-Invoice', 'To Refunds-Credit note', 'Another final remark stays', 'State')
LINES = ('Line ID', 'Subnominal', 'Period', 'Document', 'Sale / Refund', 'AED', 'Next month', 'Final remark now', 'Final remark after')
SHOW = 200
OPEN = "i.state IN ('open','pending')"


def prepare(c):
    c.execute('CREATE TABLE IF NOT EXISTS auto_remark_run(id INTEGER PRIMARY KEY,sub TEXT NOT NULL,month TEXT NOT NULL,under INTEGER NOT NULL,sales INTEGER NOT NULL,refunds INTEGER NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def _plan(c, sub):
    """temp.auto_new(id,uid,old,new,kind): what the rules change. Returns (month, lines the second rule leaves because of another remark, lines
    the first rule leaves because they came after the tagging), or a text that says why nothing can be done."""
    c.execute('DROP TABLE IF EXISTS temp.auto_new')
    c.execute('CREATE TEMP TABLE auto_new(id INTEGER PRIMARY KEY,uid TEXT,old TEXT,new TEXT,kind TEXT)')
    r = c.execute('SELECT active,last FROM scope WHERE sub=?', (sub,)).fetchone()
    if not r or not r['active']:
        return 'Not an active subnominal'
    month, run = r['last'], c.execute('SELECT max(period) FROM next_run WHERE sub=?', (sub,)).fetchone()[0]
    if not run or run <= month:
        return f'Run the next month tagging of {pool.next_month(month)} first'
    texts = {k: accounts.fixed(k, c) for k in ('SALES', 'REFUNDS', 'UNDER')}
    c.create_function('said', 1, lambda text: review.FIXED.get(review.plain(text), '') if (text or '').strip() else 'BLANK', deterministic=True)
    tagged = "i.next_source<>''" + (f" OR {related.LINKED.format('i.')} IS NOT NULL" if switches.on(c, LINKED) else '')
    free = f"i.sub=:sub AND {OPEN} AND NOT EXISTS(SELECT 1 FROM item_account a WHERE a.line_uid=i.line_uid AND a.entry<>'')"
    r = c.execute("SELECT last FROM computed WHERE kind='next' AND sub=?", (sub,)).fetchone()
    want = dict(sub=sub, month=month, seen=r[0] if r else 1 << 60, under=texts['UNDER'], sales=texts['SALES'], refunds=texts['REFUNDS'])
    untagged = f"FROM item i WHERE {free} AND trim(i.remarks)<>'' AND said(i.remarks) IN ('SALES','REFUNDS') AND NOT ({tagged})"
    c.execute(f"INSERT INTO temp.auto_new SELECT i.id,i.line_uid,trim(i.remarks),:under,'under' {untagged} AND i.id<=:seen", want)
    later = c.execute(f'SELECT count(*) {untagged} AND i.id>:seen', want).fetchone()[0]
    c.execute('DROP TABLE IF EXISTS temp.auto_early')
    c.execute('CREATE TEMP TABLE auto_early(doc TEXT PRIMARY KEY) WITHOUT ROWID')
    c.execute(f"INSERT OR IGNORE INTO temp.auto_early SELECT {offsets.TEN.format('i.doc')} FROM item i WHERE i.sub=:sub AND {OPEN} AND i.period<:month AND i.doc<>''", want)
    mine = f"FROM item i WHERE {free} AND i.period=:month AND i.doc<>'' AND ({tagged}) AND NOT EXISTS(SELECT 1 FROM temp.auto_early x WHERE x.doc={offsets.TEN.format('i.doc')})"
    refund = "lower(trim(coalesce(i.tag,'')))='refund'"
    c.execute(f"""INSERT INTO temp.auto_new SELECT i.id,i.line_uid,trim(coalesce(i.remarks,'')),CASE WHEN {refund} THEN :refunds ELSE :sales END,CASE WHEN {refund} THEN 'refunds' ELSE 'sales' END {mine}
        AND said(i.remarks) IN ('BLANK','UNDER','SALES','REFUNDS') AND said(i.remarks)<>CASE WHEN {refund} THEN 'REFUNDS' ELSE 'SALES' END""", want)
    kept = c.execute(f"SELECT count(*) {mine} AND said(i.remarks) NOT IN ('BLANK','UNDER','SALES','REFUNDS')", want).fetchone()[0]
    return month, kept, later


def _counts(c):
    n = dict(c.execute('SELECT kind,count(*) FROM temp.auto_new GROUP BY kind').fetchall())
    return [n.get(k, 0) for k in ('under', 'sales', 'refunds')]


def _digest(c, digest):
    for r in c.execute('SELECT id,old,new FROM temp.auto_new ORDER BY id'):
        digest.update(repr(tuple(r)).encode())


def _subs(value):
    subs = list(dict.fromkeys(e.normalize_sub(s) for s in (value.split(',') if isinstance(value, str) else value or []) if str(s).strip()))
    if not subs:
        raise ValueError('Choose at least one subnominal.')
    return subs


def look(home, subs, allowed=None):
    """What the rules would change now, for some subnominals. Nothing is saved."""
    subs, rows, lines, digest = _subs(subs), [], [], hashlib.sha256()
    with closing(pool.db(home)) as c:
        c.execute('BEGIN')
        for sub in subs:
            if allowed is not None and sub not in allowed:
                raise ValueError(f'{sub} is outside your assigned subnominals.')
            found = _plan(c, sub)
            if isinstance(found, str):
                rows.append([sub, '', 0, 0, 0, 0, found])
                continue
            n = _counts(c)
            rows.append([sub, found[0], *n, found[1], ('To be changed' if any(n) else 'Nothing to change') + (f'. {found[2]:,} came after the tagging: run it again' if found[2] else '')])
            digest.update(sub.encode())
            _digest(c, digest)
            if len(lines) < SHOW:
                lines += [list(r) for r in c.execute("""SELECT i.line_uid,i.sub,i.period,i.doc,i.tag,i.aed,CASE WHEN i.next_source<>'' THEN i.next_period ELSE '' END,coalesce(nullif(n.old,''),'(Blank)'),n.new
                    FROM temp.auto_new n JOIN item i ON i.id=n.id ORDER BY n.kind DESC,n.id LIMIT ?""", (SHOW - len(lines),))]
        c.rollback()
    return dict(proof=digest.hexdigest(), headers=HEAD, rows=rows, lines=sum(sum(r[2:5]) for r in rows), line_headers=LINES, shown=lines)


def _save(c, sub, month, actor):
    n = _counts(c)
    if any(n):
        c.execute("""INSERT INTO annotation_audit(line_uid,actor,source,before_json,after_json) SELECT uid,?,?,json_object('remarks',old),json_object('remarks',new) FROM temp.auto_new WHERE old<>'' ORDER BY id""", (actor, SOURCE))
        c.execute('UPDATE item SET remarks=n.new,annotation_version=annotation_version+1 FROM temp.auto_new n WHERE item.id=n.id')
    c.execute('INSERT INTO auto_remark_run(sub,month,under,sales,refunds,actor) VALUES(?,?,?,?,?,?)', (sub, month, *n, actor))
    return n


def save(home, subs, proof, actor, allowed=None):
    """Do what look() showed; ValueError when something changed since."""
    subs, digest, rows, done = _subs(subs), hashlib.sha256(), [], [0, 0, 0]
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        for sub in subs:
            if allowed is not None and sub not in allowed:
                raise ValueError(f'{sub} is outside your assigned subnominals.')
            found = _plan(c, sub)
            if isinstance(found, str):
                continue
            digest.update(sub.encode())
            _digest(c, digest)
            n = _save(c, sub, found[0], actor)
            done = [a + b for a, b in zip(done, n)]
            rows.append([sub, *n])
        if digest.hexdigest() != proof:
            raise ValueError('The lines changed after the check. Check them again. Nothing was saved.')
    return dict(rows=rows, under=done[0], sales=done[1], refunds=done[2], lines=sum(done))


def after_tagging(home, sub, actor):
    """What is said after a next month tagging: '' while it is switched off."""
    with closing(pool.db(home)) as c, c:
        if not switches.on(c, SWITCH):  # nothing is held for it then
            return ''
        c.execute('BEGIN IMMEDIATE')
        found = _plan(c, sub)
        if isinstance(found, str):
            return ''
        n = _save(c, sub, found[0], actor)
    return f'Final remarks: {n[0]:,} to Under review, {n[1]:,} to Sales-Invoice and {n[2]:,} to Refunds-Credit note accounted in subsequent month.' if any(n) else 'The final remarks agree with the next month tags already.'


def last(home, allowed=None):
    """[(subnominal, month, to under review, sales, refunds, by, at)] of the last run of each."""
    with closing(pool.db(home)) as c:
        rows = c.execute('SELECT sub,month,under,sales,refunds,actor,substr(at,1,16) FROM auto_remark_run WHERE id IN (SELECT max(id) FROM auto_remark_run GROUP BY sub)' + sides.only(c) + ' ORDER BY length(sub),sub').fetchall()
    return [list(r) for r in rows if allowed is None or r[0] in allowed]
