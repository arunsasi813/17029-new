"""Two decimals for every amount: the one-time rounding of amounts an older version stored.

From this version, amounts are rounded to 2 decimals, half up, where they enter: uploads
(engine.money), currency conversion in generation and every pool line (engine.round2). This
module brings older workspaces to the same rule, once:

1. If no stored amount has more than 2 decimals, it only records that the workspace is done.
2. Otherwise it copies each database it will change to backups/before-2-decimals-<time>/.
3. It rounds every stored amount column (exchange rates are not touched). Figures derived from
   lines are recomputed from the rounded lines instead of being rounded on their own: an offset
   group's difference is the sum of its lines, a batch's the sum of its groups, and an open
   Exchange Impact line equals the difference it represents. Pending automatic proposals are
   superseded, to be generated again.
4. It writes 17029-two-decimals-<time>.txt in the data folder: what changed, and each
   subnominal's open pool and unexplained difference before and after.
"""
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import datastore
import engine as e

MARK = 'amount_rounding'
COLUMNS = {
    'inputs': {
        'ccd': ('amount',), 'gen_ccd': ('charge', 'billed'), 'ref_line': ('fc', 'aed'),
        'soc_line': ('aed',), 'paid_row': ('fc',),
    },
    'pool': {
        'item': ('fc', 'aed'), 'scope': ('balance',), 'release': ('net', 'closing'), 'variance_release': ('residual',),
        'opening_history': ('balance',), 'group_reversal': ('impact',),
        'offset_group': ('residual', 'impact', 'unrepresented', 'tolerance'),
        'offset_batch': ('residual', 'impact', 'unrepresented', 'tolerance'),
        'offset_proposal': ('residual', 'tolerance'),
        'manual_impact': ('amount', 'tolerance'), 'manual_impact_post': ('amount',), 'manual_tolerance': ('maximum',),
    },
}


def _round(value):
    """SQL function: the value at 2 decimals, or unchanged when it is not a number."""
    if value is None or value == '':
        return value
    try:
        return str(e.round2(Decimal(str(value))))
    except (InvalidOperation, ValueError):
        return value


def _over(value):
    """SQL function: 1 when the value is a number with digits beyond the second decimal."""
    if value is None or value == '':
        return 0
    try:
        d = Decimal(str(value))
        return int(d != e.round2(d))
    except (InvalidOperation, ValueError):
        return 0


def _open(home, name):
    if name == 'pool':
        import offsets
        c = offsets.connect(home)  # also creates tables this version added (the summary reads them)
    else:
        c = datastore.connect(home, name)
    c.create_function('round2', 1, _round, deterministic=True)
    c.create_function('over2', 1, _over, deterministic=True)
    return c


def _columns(c, name):
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, cols in COLUMNS[name].items():
        if table not in tables:
            continue
        present = {r[1] for r in c.execute(f'PRAGMA table_info("{table}")')}
        for col in cols:
            if col in present:
                yield table, col


def _needs(c, name):
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (MARK,)).fetchone():
        return False
    for table, col in _columns(c, name):
        if c.execute(f'SELECT 1 FROM "{table}" WHERE over2("{col}") LIMIT 1').fetchone():
            return True
    return False


def _mark(c, backup, report):
    c.execute(f'CREATE TABLE IF NOT EXISTS {MARK}(at TEXT DEFAULT CURRENT_TIMESTAMP,backup TEXT,report TEXT)')
    c.execute(f'INSERT INTO {MARK}(backup,report) VALUES(?,?)', (backup, report))


def _summary(c):
    import reports
    rows, _ = reports.snapshot(c, '', datetime.now().date())
    return {r[0]: (r[3], r[9]) for r in rows if r[0] != 'Total'}  # open pool, unexplained


def _derived(c):
    """Recompute differences from rounded lines; returns counts of what was recomputed."""
    out = dict(groups=0, batches=0, impact_lines=0, waiting=0, reconciled=0, proposals=0)
    members = {}
    for gid, aed in c.execute("SELECT reco_group,aed FROM item WHERE state='offset' AND reco_group<>''"):
        members[gid] = members.get(gid, e.ZERO) + Decimal(aed)
    for g in list(c.execute('SELECT id,mode,residual FROM offset_group')):
        if g['id'] not in members:
            continue  # reversed: its lines are open again
        net = e.round2(members[g['id']]); impact = net if g['mode'] == 'exchange' else e.round2(0)
        if str(net) != g['residual']:
            out['groups'] += 1
        c.execute('UPDATE offset_group SET residual=?,impact=?,unrepresented=? WHERE id=?', (str(net), str(impact), str(net - impact), g['id']))
    for b in list(c.execute('SELECT id,mode,residual FROM offset_batch')):
        nets = [Decimal(r[0]) for r in c.execute('SELECT g.residual FROM offset_batch_member m JOIN offset_group g ON g.id=m.child WHERE m.code=?', (b['id'],))]
        if not nets:
            continue
        net = e.round2(sum(nets, e.ZERO)); impact = net if b['mode'] == 'exchange' else e.round2(0)
        if str(net) != b['residual']:
            out['batches'] += 1
        c.execute('UPDATE offset_batch SET residual=?,impact=?,unrepresented=? WHERE id=?', (str(net), str(impact), str(net - impact), b['id']))
    # An open Exchange Impact line of a group or batch equals the difference it represents.
    for table in ('offset_group', 'offset_batch'):
        for key, impact in list(c.execute(f'SELECT id,impact FROM {table}')):
            changed = c.execute("UPDATE item SET aed=? WHERE branch='Exchange Impact' AND state='open' AND filename=? AND aed<>? AND ?<>'0.00'",
                                (impact, 'Offset ' + key, impact, impact)).rowcount
            out['impact_lines'] += changed
            # Already reconciled with other lines: left as it is, counted for review.
            out['reconciled'] += c.execute("SELECT count(*) FROM item WHERE branch='Exchange Impact' AND state<>'open' AND filename=? AND aed<>?",
                                           ('Offset ' + key, impact)).fetchone()[0]
    for code, impact in list(c.execute("SELECT b.id,b.impact FROM offset_batch b JOIN manual_impact m ON m.code=b.id WHERE m.state='waiting'")):
        out['waiting'] += c.execute("UPDATE manual_impact SET amount=? WHERE code=? AND state='waiting' AND amount<>?", (impact, code, impact)).rowcount
    out['proposals'] = c.execute("UPDATE offset_proposal SET state='superseded' WHERE state='pending'").rowcount
    return out


def _round_columns(c, name):
    changed = {}
    for table, col in _columns(c, name):
        n = c.execute(f'UPDATE "{table}" SET "{col}"=round2("{col}") WHERE over2("{col}")').rowcount
        if n:
            changed[f'{table}.{col}'] = n
    return changed


WAIT_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Project 17029</title><style>body{font:16px/1.5 "Segoe UI",system-ui,sans-serif;margin:0;display:grid;place-items:center;min-height:100vh;background:#f6f7f9;color:#1f2937}
main{max-width:34rem;padding:2rem}h1{font-size:1.25rem;margin:0 0 .5rem}</style></head><body><main role="status">
<h1>Updating amounts to 2 decimals</h1><p>This happens once for this data folder. A backup is saved first, then stored amounts are
rounded. It can take a few minutes on a network folder. Keep this window open; the app opens when it is done.</p></main></body></html>"""


def needed(home):
    """Quick check, before the window opens: True when the one-time rounding still has to run."""
    home = Path(home)
    if not datastore.is_workspace(home):
        return False
    try:
        for name in ('inputs', 'pool'):
            if datastore.exists(home, name):
                with closing(datastore.connect(home, name, readonly=True)) as c:
                    if not c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (MARK,)).fetchone():
                        return True
    except sqlite3.Error:
        return True  # let migrate() report the problem with the window open
    return False


def migrate(home, now=None):
    """Round stored amounts once. Returns None when nothing had to change, else a short message."""
    home = Path(home)
    if not datastore.is_workspace(home):
        return None
    names = [n for n in ('inputs', 'pool') if datastore.exists(home, n)]
    todo = []
    for name in names:
        with closing(_open(home, name)) as c:
            if _needs(c, name):
                todo.append(name)
            elif not c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (MARK,)).fetchone():
                with c:
                    _mark(c, '', '')
    if not todo:
        return None
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S')
    backup = home / 'backups' / f'before-2-decimals-{stamp}'
    backup.mkdir(parents=True, exist_ok=True)
    for name in todo:
        datastore.snapshot(home, name, backup / datastore.path(home, name).name)
    report = home / f'17029-two-decimals-{stamp}.txt'
    changed, before, after, derived = {}, {}, {}, {}
    for name in todo:
        with closing(_open(home, name)) as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                if not _needs(c, name):  # another app on this data folder did it meanwhile
                    c.rollback()
                    continue
                if name == 'pool':
                    before = _summary(c)
                changed.update(_round_columns(c, name))
                if name == 'pool':
                    derived = _derived(c)
                    after = _summary(c)
                _mark(c, str(backup), str(report))
                c.commit()
            except BaseException:
                c.rollback()
                raise
    lines = ['Project 17029: amounts rounded to 2 decimals (half up), once', f'Data folder: {home}',
             f'Backup of the databases before rounding: {backup}', '', 'Values rounded']
    lines += [f'  {k}: {v:,}' for k, v in sorted(changed.items())] or ['  (none)']
    if derived:
        lines += ['', 'Recomputed from rounded lines',
                  f'  offset group differences changed: {derived["groups"]:,}', f'  batch differences changed: {derived["batches"]:,}',
                  f'  open Exchange Impact lines changed: {derived["impact_lines"]:,}',
                  f'  manual reco differences waiting to be posted changed: {derived["waiting"]:,}',
                  f'  Exchange Impact lines already reconciled whose difference changed (review): {derived["reconciled"]:,}',
                  f'  pending automatic proposals superseded (generate them again): {derived["proposals"]:,}']
    if before:
        lines += ['', f'{"Subnominal":<12}{"Open pool before":>20}{"Open pool after":>20}{"Unexplained before":>22}{"Unexplained after":>20}']
        for sub in sorted(set(before) | set(after)):
            b, a = before.get(sub, ('', '')), after.get(sub, ('', ''))
            lines.append(f'{sub:<12}{str(b[0]):>20}{str(a[0]):>20}{str(b[1]):>22}{str(a[1]):>20}')
        lines += ['', 'A change in the unexplained difference is the rounding of individual lines. Review it on the',
                  'Reports screen; restore the backup only if the result is not acceptable.']
    lines += ['', 'Generation runs made before this version must be generated again before release.']
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    report.with_suffix('.json').write_text(json.dumps(dict(backup=str(backup), changed=changed, derived=derived,
                                                           before={k: [str(x) for x in v] for k, v in before.items()},
                                                           after={k: [str(x) for x in v] for k, v in after.items()}), indent=1), encoding='utf-8')
    return (f'Amounts are now kept with 2 decimals. Stored amounts were rounded once; a backup was saved first in {backup}. '
            f'See {report.name} in the data folder for what changed.')
