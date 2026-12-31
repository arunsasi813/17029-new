"""Where a line of the pool without a document comes from. For Exchange Impact: the reconciliations, the release of a month, or the reopened case behind it.

Such a line has no document, so lists show its Line ID in place of one, and Document 360 has nothing to look up. read() follows what the line itself
says (its source, as it was given when the line was made) to the records of what made it, and to the reconciliation that cleared it since.
"""
import json
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import closed
import engine as e
import gl_dates
import offsets
import people

MOST = 200  # reconciliations, and lines, shown on the screen
GROUPS = ('Reconciliation ID', 'Subnominal', 'Offset on', 'Document', 'Lines', 'Difference AED', 'Exchange Impact AED', 'By', 'Reason', 'Reopened')
LINES = ('Reconciliation ID', 'Line ID', 'Subnominal', 'Period', 'Document', 'Sale / Refund', 'Invoice', 'Branch', 'Currency', 'Entered Value', 'Accounted AED', 'OF GL Date', 'Final remarks', 'Comment')
_KEYS = ('line_uid', 'sub', 'period', 'doc', 'tag', 'inv', 'branch', 'ccy', 'fc', 'aed', 'gl_date', 'remarks', 'comment')
MONTHS = ('Period', 'Generation', 'Released', 'By', 'Difference with OF AED', 'OF balance AED', 'Reason')


class _Reader:
    """The groups and lines behind something, each group once. c: the pool with closed.Closed around it."""

    def __init__(self, c, files):
        self.c, self.files, self.groups, self.lines, self.months, self.seen = c, files, [], [], [], set()

    def cases(self, codes, only=False):
        """The groups of reconciliations. only: those with an amount in their Exchange Impact, which is what one line of a whole run stands for."""
        codes = [x for x in dict.fromkeys(codes) if x]
        if not codes:
            return
        self.files.bring(f"i.g_code IN ({','.join('?' * len(codes))})" + (' AND CAST(i.g_impact AS DOUBLE)<>0' if only else ''), codes)
        for code in codes:
            found = self.c.execute('SELECT g.*,m.code FROM offset_batch_member m JOIN offset_group g ON g.id=m.child WHERE m.code=?' + (' AND CAST(g.impact AS REAL)<>0' if only else ''), (code,)).fetchall()
            self._add(found or self.c.execute("SELECT *,'' code FROM offset_group WHERE id=?", (code,)).fetchall())  # before reconciliations had a code

    def children(self, ids):
        ids = [x for x in dict.fromkeys(ids) if x]
        if not ids:
            return
        self.files.bring(f"i.reco_group IN ({','.join('?' * len(ids))})", ids)
        at = f"g.id IN ({','.join('?' * len(ids))})"
        self._add(self.c.execute(f'SELECT g.*,(SELECT code FROM offset_batch_member m WHERE m.child=g.id) code FROM offset_group g WHERE {at}', ids).fetchall())

    def _add(self, found):
        for g in found:
            if g['id'] in self.seen:
                continue
            self.seen.add(g['id'])
            n = self.c.execute('SELECT n FROM offset_group_number WHERE child=?', (g['id'],)).fetchone()
            link = f"{g['code']}/G{n[0]:03}" if g['code'] and n else g['code'] or g['id']
            back = self.c.execute('SELECT day,actor FROM group_reversal WHERE child=?', (g['id'],)).fetchone()
            rows = [json.loads(x[0]) for x in self.c.execute('SELECT payload FROM group_reversal_item WHERE child=?', (g['id'],))] if back else self.c.execute("SELECT * FROM item WHERE reco_group=? AND state='offset' ORDER BY id", (g['id'],)).fetchall()
            docs = {r['doc'] for r in map(dict, rows) if r['doc']} if g['doc'] == 'Manual selection' else {g['doc']}
            self.groups.append([link, g['sub'], g['day'], min(docs) if len(docs) == 1 else f'{len(docs):,} documents' if docs else '', len(rows), g['residual'], g['impact'], people.show(g['actor']), g['reason'], f"{back['day']} by {people.show(back['actor'])}" if back else ''])
            for r in rows:
                r = dict(r)
                self.lines.append([link, *(gl_dates.text(r[k], r['period']) if k == 'gl_date' else r[k] or '' for k in _KEYS)])

    def months_of(self, where, args):
        for r in self.c.execute(f'SELECT v.*,r.closing,r.at released FROM variance_release v LEFT JOIN release r ON r.sub=v.sub AND r.period=v.period WHERE {where} ORDER BY v.period', args):
            self.months.append([r['period'], (r['run'] or '')[:8], (r['released'] or r['at'] or '')[:10], people.show(r['actor']), r['residual'], r['closing'], r['reason']])


def _behind(c, read, r):
    """(kind, in words what made the Exchange Impact line r), and read filled with the records."""
    import of_gap
    source, uid = str(r['filename'] or ''), r['line_uid']
    code = source.split(' ', 1)[1] if source.startswith(('Offset ', 'Reversal ')) else source.rsplit(' ', 1)[-1]
    if source.startswith('Offset '):
        read.cases([code], only=True)
        return 'offset', f'The difference that reconciliation {code} left' + (f', of its {len(read.groups):,} groups with a difference.' if len(read.groups) > 1 else '.')
    if source.startswith('Manual impact '):
        made = c.execute('SELECT * FROM manual_impact_post WHERE code=?', (code,)).fetchone()
        codes = [x[0] for x in c.execute('SELECT code FROM manual_impact WHERE settled_by=? ORDER BY rowid', (code,))]
        read.cases(codes)
        return 'offset', f"The differences of {len(codes):,} manual reconciliation{'' if len(codes) == 1 else 's'}, posted as one line under {code}" + (f" on {made['at'][:10]} by {people.show(made['actor'])}: {made['reason']}." if made else '.')
    if source.startswith('Monthly variance '):
        read.months_of('v.run=? AND v.sub=?', (code, r['sub']))
        return 'release', f"The difference between the lines generated for {r['period']} and the balance of OF, accepted when the month was released."
    if source.startswith('Reversal '):
        back = c.execute('SELECT * FROM group_reversal WHERE code=? AND sub=?', (code, r['sub'])).fetchone()
        if back:
            read.children([back['child']])
        return 'reopened', f'Takes back the Exchange Impact of {code}' + (f", which was reopened on {back['day']} by {people.show(back['actor'])}: {back['reason']}." if back else '.')
    if source.startswith('Difference with OF'):
        gap = c.execute('SELECT * FROM gap_post WHERE line_uid=?', (uid,)).fetchone()
        if gap is None:
            return 'gap', 'A line for the difference between OF and the pool.'
        stands = of_gap._unpack(gap['detail'])
        if gap['kind'] == 'monthly':
            read.months_of(f"v.sub=? AND v.period IN ({','.join('?' * len(stands))})", (r['sub'], *stands))
        elif gap['kind'] == 'offset':
            read.children(stands)
        return 'gap', f"{of_gap.KINDS[gap['kind']]}. The line was added on {gap['at'][:10]} by {people.show(gap['actor'])}: {gap['reason']}."
    return 'line', ''


def _root(c, r):
    while r['parent'] is not None:
        up = c.execute('SELECT * FROM item WHERE id=?', (r['parent'],)).fetchone()
        if up is None:
            break
        r = up
    return r


def _read(home, uid):
    uid = str(uid or '').strip().upper()
    with closing(offsets.connect(home)) as c, closed.Closed(home, c, archives=True) as files:
        c.execute('BEGIN')
        files.ids([uid])
        r = c.execute('SELECT * FROM item WHERE line_uid=?', (uid,)).fetchone()
        if r is None:
            raise ValueError('Line ID was not found.')
        root, impact, read = _root(c, r), r['branch'] == 'Exchange Impact', _Reader(c, files)
        kind, words = _behind(c, read, root) if impact else ('line', '')
        out = dict(uid=uid, sub=r['sub'], period=r['period'], doc=r['doc'] or '', inv=r['inv'] or '', branch=r['branch'], aed=r['aed'], state=r['state'], date=gl_dates.text(r['gl_date'], r['period']), impact=impact, kind=kind, words=words,
                   part=root['line_uid'] if root['line_uid'] != uid else '', source=' '.join(str(x) for x in (r['filename'], r['line']) if x), texts=[[name, r[k]] for name, k in (('Comment', 'comment'), ('Final remarks', 'remarks'), ('Notes', 'notes')) if r[k]])
        cleared = None
        if r['state'] == 'offset':  # which reconciliation it was cleared in, with what
            cleared = _Reader(c, files)
            cleared.children([r['reco_group']])
    return out, read, cleared


def read(home, uid):
    """What there is to say about a line: dict. A line with a document only names it, since Document 360 tells the rest."""
    out, found, cleared = _read(home, uid)
    show = lambda heads, rows: dict(headers=heads, rows=rows[:MOST], total=len(rows))
    out.update(groups=show(GROUPS, found.groups), lines=show(LINES, found.lines), months=show(MONTHS, found.months), total=str(sum((Decimal(g[6] or 0) for g in found.groups), e.ZERO)) if found.groups else '')
    if cleared:
        out['cleared'] = dict(code=cleared.groups[0][0] if cleared.groups else '', groups=show(GROUPS, cleared.groups), lines=show(LINES, cleared.lines))
    return out


def export(home, uid, dest):
    import report_style
    x, found, cleared = _read(home, uid)
    facts = [('Line ID', x['uid']), ('Subnominal', x['sub']), ('Period', x['period']), ('Branch', x['branch']), ('Accounted AED', f"{Decimal(x['aed']):,.2f}"), ('OF GL Date', x['date']), ('State', x['state']), ('Source', x['source']), *([('Where it comes from', x['words'])] if x['words'] else []), *x['texts']]
    with report_style.Book(dest, f"Line {x['uid']}", facts) as b:
        for title, heads, rows in (('Reconciliations behind it', GROUPS, found.groups), ('Their lines', LINES, found.lines), ('Released months behind it', MONTHS, found.months), ('Cleared in', GROUPS, cleared.groups if cleared else []), ('Cleared with', LINES, cleared.lines if cleared else [])):
            if rows:
                b.sheet(title, heads, rows, [i for i, h in enumerate(heads) if h.endswith(' AED') or h == 'Entered Value'])
    return Path(dest).name


OPS = {
    'line-origin': lambda b, q, perms, allowed: read(b._data, q.get('uid')),
    'line-origin-export': lambda b, q, perms, allowed: (lambda dest: b._start(export, b._data, q.get('uid'), b._xlsx_path(dest)) if dest else None)(b._dialog(save=True, filename=f"17029_Line_{''.join(ch for ch in q.get('uid', '') if ch.isalnum())[:12]}.xlsx")),
}
