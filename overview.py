"""Figures for the Overview screen. Counts and sums are made by the database, so it opens at once on a full pool."""
import json
from contextlib import closing
from decimal import Decimal

import emd
import engine as e
import entries
import intake
import of_gap
import offsets
import operations
import rates
import related
import short_over
import sides
import ticket360
import tickets


MONTHS = 12  # months shown one by one in the ageing chart


def _inputs(c):
    """Latest coverage month and number of files in use, by source role."""
    out = {}
    for role, months, coverage in c.execute('SELECT f.role,i.months,f.coverage FROM files f LEFT JOIN intake i ON i.file=f.id WHERE coalesce(i.removed,0)=0 AND ' + intake.IN_USE.format(db='', t='f')):
        latest = max(json.loads(months), default='') if months else coverage or ''
        n, old = out.get(role, (0, ''))
        out[role] = (n + 1, max(old, latest))
    return out


def _pool(p):
    """(by month, by subnominal) of the open and pending lines: count and AED."""
    aed = e.cents('aed')
    months, subs = {}, {}
    for sub, period, state, n, net in p.execute(f"SELECT sub,period,state,count(*),sum({aed}) FROM item WHERE state IN ('open','pending'){sides.only(p)} GROUP BY sub,period,state"):
        m = months.setdefault(period, [0, 0])
        s = subs.setdefault(sub, dict(open=0, pending=0, net=0, oldest=period))
        s[state] += n
        s['net'] += net
        s['oldest'] = min(s['oldest'], period)
        for i, v in enumerate((n, net)):
            m[i] += v
    return months, subs


def _ageing(months):
    """The latest MONTHS months with open lines, and everything before them as one row: [month, lines, AED]."""
    latest = sorted(months)[-MONTHS:]
    rows = [[m, *months[m]] for m in latest]
    early = [v for m, v in months.items() if m not in latest]
    if early:
        rows.insert(0, ['Earlier', *(sum(v[i] for v in early) for i in range(2))])
    return [[m, n, str(e.from_cents(net))] for m, n, net in rows]


def _close(p, months):
    """One row for each subnominal: where its close stands."""
    due = dict(p.execute("SELECT sub,count(*) FROM offset_proposal WHERE state='pending' GROUP BY sub"))
    wait = dict(p.execute("SELECT sub,count(*) FROM manual_impact WHERE state='waiting' GROUP BY sub"))
    gap = of_gap.figures(p, held={k: v['net'] for k, v in months.items()})
    out = []
    for sub, last, active in p.execute('SELECT sub,last,active FROM scope WHERE 1=1' + sides.only(p) + ' ORDER BY active DESC,sub'):
        s = months.get(sub) or dict(open=0, pending=0, net=0, oldest='')
        out.append(dict(sub=sub, last=last, active=bool(active), open=s['open'], pending=s['pending'], net=str(e.from_cents(s['net'])),
                        oldest=s['oldest'], proposals=due.get(sub, 0), waiting=wait.get(sub, 0), gap=str(e.round2(gap[sub]['closing'] - gap[sub]['open']))))
    return out


def read(home, allowed=None):
    """allowed: the subnominals of the reader, for the list of what waits for them."""
    with closing(offsets.connect(home)) as p:
        operations.prepare(p)
        tickets.prepare(p)
        months, subs_open = _pool(p)
        close = _close(p, subs_open)
        waiting = p.execute("SELECT count(*) FROM manual_impact WHERE state='waiting'" + sides.only(p)).fetchone()[0]
        proposals = p.execute("SELECT count(*) FROM offset_proposal WHERE state='pending'" + sides.only(p)).fetchone()[0]
        released, subs = p.execute('SELECT max(period),count(DISTINCT sub) FROM release WHERE 1=1' + sides.only(p)).fetchone()
        kept = lambda lines: f"id NOT IN (SELECT file FROM main.line_archive WHERE tbl='{lines}')"  # files in use
        reissue = p.execute(f"SELECT count(*),max(period) FROM ticket_file WHERE {kept('ticket_link')}").fetchone()
    with closing(e.db(home)) as c:
        for make in (related.paid_schema, ticket360.schema, emd.schema, rates.schema, short_over.schema):
            make(c)
        inputs = _inputs(c)
        register = dict.fromkeys(('LG', 'RAF'), (0, ''))
        register |= {role: (n, last) for role, n, last in c.execute(f"SELECT role,count(*),max(period) FROM ref_upload WHERE {kept('ref_line')} GROUP BY role")}
        register['Paid Seat'] = c.execute(f"SELECT count(*),max(period) FROM paid_file WHERE {kept('paid_row')}").fetchone()
        register['EMD'] = c.execute(f"SELECT count(*),max(period) FROM emd_file WHERE {kept('emd_row')}").fetchone()
        register['Short / Over'] = c.execute('SELECT count(*),max(day) FROM soc_batch').fetchone()
        fx = c.execute('SELECT count(DISTINCT ccy),max(period) FROM fx_rate').fetchone()
    register['Reissue'] = reissue
    todo = entries.todo(home, allowed)
    todo['gaps'] = [[r['sub'], r['gap']] for r in close if r['active'] and Decimal(r['gap']) and (allowed is None or r['sub'] in allowed)]
    return dict(todo=todo, open=sum(s['open'] for s in subs_open.values()), pending=sum(s['pending'] for s in subs_open.values()), ageing=_ageing(months), close=close, proposals=proposals, waiting=waiting,
                released=released or '', subs=subs, inputs={k: list(v) for k, v in inputs.items()},
                registers={k: [v[0], v[1] or ''] for k, v in register.items()}, rates=[fx[0], fx[1] or ''])
