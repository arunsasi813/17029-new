"""Manual items: SLP lines with JV Source PAX Manual that name no ticket.

They are like receivables: one amount whose documents somebody has to say. So they wait in Receivables Pending, under Manual items, with the
reference of their SLP line in place of an invoice, and do not block the generation of their month. They are given their documents on the
screen (receivables.split_off) or by an Excel list (bulk_split.py); what is left over waits on.

A line of PAX Manual with a ticket is an open line like any other. It is marked, so that the screen can list all of them.
"""
from collections import defaultdict
from contextlib import closing
from decimal import Decimal

import engine as e

NAME = 'PAX Manual'
KIND = 'SLP (PAX Manual)'  # the source of such a line in a draft
WAITS = 'Awaiting breakup'
WAITING = "branch='SLP' AND state='pending'"                                 # those without their documents
ALL = f"(branch='SLP' AND (state='pending' OR state='open' AND reason='{NAME}'))"  # and those that came with a ticket
RECEIVABLE = "branch<>'SLP'"                                                 # of the pending lines


def named(r):
    """Whether an SLP line is one."""
    return r['JV Source'].strip().casefold() == NAME.casefold()


def reference(r):
    """What stands in place of the invoice: 010109/26-27."""
    return '/'.join(x for x in (r['Reference No'].strip(), r.get('Fin. Year', '').strip()) if x)


def told(r):
    """The Other Reference of a line without a ticket: often the only text that says what it is."""
    return ' '.join(r['Other Reference'].split())[:60]


def waited(r):
    """Whether a line without a ticket, whose state is not known any more, was one of those that wait: only they have the reference."""
    return r['branch'] == 'SLP' and not r['doc'] and bool(r['inv'])


def count(c, where='', args=()):
    """(lines, AED) that wait. where: more SQL, beginning with AND."""
    n, v = c.execute(f"SELECT count(*),coalesce(sum({e.cents('aed')}),0) FROM item WHERE {WAITING}{where}", args).fetchone()
    return n, str(e.from_cents(v))


# ---- months that were released before the app knew them ----------------------------------------------

LATER = "state='open' AND branch='SLP' AND parent IS NULL AND coalesce(tag,'') IN ('','Others') AND coalesce(reason,'')<>? AND line GLOB '[0-9]*'"


def subs(home, sub=''):
    """The subnominals with lines take() looks at."""
    if str(sub or '').strip():
        return [e.normalize_sub(sub)]
    import offsets
    import sides
    with closing(offsets.connect(home)) as c:
        return [r[0] for r in c.execute(f'SELECT DISTINCT sub FROM item WHERE {LATER}' + sides.only(c), (NAME,))]


def _source(home, names, sub, say):
    """{(file name, line): the SLP line} of the PAX Manual lines of a subnominal in the loaded files with these names."""
    import datastore
    import inputs
    import intake
    out = defaultdict(list)
    with closing(e.db(home)) as c:
        files = [f for f in intake.records(c, 'SLP', archives=True) if f['name'] in names]
    lines = inputs.open_lines(home)
    try:
        for n, f in enumerate(files, 1):
            say(f'Reading {f["name"]}, {n} of {len(files)}')
            path = datastore.stored(home, 'objects', f['sha'])
            if not path.is_file():
                continue
            feed = lines.slp_rows(path, sub) if lines else None
            for at, r in e.rows(path, 'SLP') if feed is None else feed:
                if r['Account Code'] == '17029-' + sub[1:] and named(r):
                    out[f['name'], str(at)].append(dict(r))
    finally:
        if lines:
            lines.close()
    return out


def take(home, sub='', allowed=None, say=lambda text: None):
    """Find the manual items among the open SLP lines of released months. Those without a ticket wait for their documents from now on, the
    others are marked. Lines in an entry are left alone. Returns dict(waiting, marked, aed, subs)."""
    import offsets
    out = dict(waiting=0, marked=0, aed=e.ZERO, subs=[])
    for one in subs(home, sub):
        if allowed is not None and one not in allowed:
            continue
        with closing(offsets.connect(home)) as c:
            names = {r[0] for r in c.execute(f'SELECT DISTINCT filename FROM item WHERE {LATER} AND sub=?', (NAME, one))}
        found = _source(home, names, one, say) if names else {}
        if not found:
            continue
        with closing(offsets.connect(home)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            offsets.active(c, one)
            done = 0
            for r in c.execute(f"SELECT id,doc,inv,ofdoc,ccy,aed,filename,line,line_uid FROM item WHERE {LATER} AND sub=? AND NOT EXISTS(SELECT 1 FROM item_account a WHERE a.line_uid=item.line_uid AND a.entry<>'') ORDER BY id", (NAME, one)).fetchall():
                # A file can have been loaded again under its name: the line has to agree with what it says.
                x = next((x for x in found.get((r['filename'], str(r['line'])), ()) if e.money(x['Amount in Default Currency']) == Decimal(r['aed']) and x['Currency Code'].strip().upper() == (r['ccy'] or '').upper()), None)
                if x is None:
                    continue
                done += 1
                if r['doc']:
                    out['marked'] += 1
                    c.execute('UPDATE item SET reason=?,inv=? WHERE id=?', (NAME, r['inv'] or reference(x), r['id']))
                else:
                    out['waiting'] += 1
                    out['aed'] += Decimal(r['aed'])
                    c.execute("UPDATE item SET state='pending',reason=?,inv=?,ofdoc=? WHERE id=?", (WAITS, r['inv'] or reference(x), r['ofdoc'] or told(x), r['id']))
            if done:
                out['subs'].append(one)
    return dict(out, aed=str(out['aed']))
