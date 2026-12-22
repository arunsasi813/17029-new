"""Figures for the Overview screen. Counts come from indexes and file-level tables only, so it opens at once."""
import json
from contextlib import closing

import emd
import engine as e
import offsets
import operations
import rates
import related
import short_over
import ticket360
import tickets


def _inputs(c):
    """Latest coverage month and number of files in use, by source role."""
    out = {}
    for role, months, coverage in c.execute('SELECT f.role,i.months,f.coverage FROM files f LEFT JOIN intake i ON i.file=f.id WHERE coalesce(i.removed,0)=0'):
        latest = max(json.loads(months), default='') if months else coverage or ''
        n, old = out.get(role, (0, ''))
        out[role] = (n + 1, max(old, latest))
    return out


def read(home):
    with closing(offsets.connect(home)) as p:
        operations.prepare(p)
        tickets.prepare(p)
        state = dict(p.execute("SELECT state,count(*) FROM item WHERE state IN ('open','pending') GROUP BY state"))
        waiting = p.execute("SELECT count(*) FROM manual_impact WHERE state='waiting'").fetchone()[0]
        proposals = p.execute("SELECT count(*) FROM offset_proposal WHERE state='pending'").fetchone()[0]
        released, subs = p.execute('SELECT max(period),count(DISTINCT sub) FROM release').fetchone()
        reissue = p.execute('SELECT count(*),max(period) FROM ticket_file').fetchone()
    with closing(e.db(home)) as c:
        for make in (related.paid_schema, ticket360.schema, emd.schema, rates.schema, short_over.schema):
            make(c)
        inputs = _inputs(c)
        register = dict.fromkeys(('LG', 'RAF'), (0, ''))
        register |= {role: (n, last) for role, n, last in c.execute('SELECT role,count(*),max(period) FROM ref_upload GROUP BY role')}
        register['Paid Seat'] = c.execute('SELECT count(*),max(period) FROM paid_file').fetchone()
        register['EMD'] = c.execute('SELECT count(*),max(period) FROM emd_file').fetchone()
        register['Short / Over'] = c.execute('SELECT count(*),max(day) FROM soc_batch').fetchone()
        fx = c.execute('SELECT count(DISTINCT ccy),max(period) FROM fx_rate').fetchone()
    register['Reissue'] = reissue
    return dict(open=state.get('open', 0), pending=state.get('pending', 0), proposals=proposals, waiting=waiting,
                released=released or '', subs=subs, inputs={k: list(v) for k, v in inputs.items()},
                registers={k: [v[0], v[1] or ''] for k, v in register.items()}, rates=[fx[0], fx[1] or ''])
