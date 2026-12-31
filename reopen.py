"""Reopen offset cases: the lines of a reconciliation group go back to the Exception Pool.

A group is always reopened as a whole, because its lines were offset against each other. Its
Exchange Impact is taken back with a reversing line, or, when the difference of a manual
reconciliation still waits to be posted, that entry is cancelled. Every reopening keeps who did it,
when, why and a copy of the lines (group_reversal). Several groups are checked and saved together:
if one cannot be reopened, nothing is.
"""
import hashlib
import json
import re
from contextlib import closing
from datetime import date
from decimal import Decimal

import archive
import closed
import engine as e
import manual_items
import offsets
import pool
import split

LIMIT = 200
# SQL for a line that comes back. A line that waited for its documents waits again: offsets.take_up() left its reason. An Exchange Impact line that
# was itself offset belongs again to the reconciliation, or the reversal, it was made by.
WAS = "CASE WHEN trim(coalesce(doc,''))='' AND branch<>'Exchange Impact' AND reason IN (?,?) THEN 'pending' ELSE 'open' END"
OF = ("CASE WHEN branch<>'Exchange Impact' THEN '' WHEN filename LIKE 'Offset %' THEN substr(filename,8) WHEN filename LIKE 'Manual impact %' THEN substr(filename,15) "
      "WHEN filename LIKE 'Reversal %' THEN coalesce((SELECT 'REV-'||v.child FROM group_reversal v WHERE v.line_uid=item.line_uid),'') ELSE '' END")
HEAD = ('Group', 'Subnominal', 'Offset on', 'Document', 'Lines', 'Exchange Impact to take back AED', 'What happens')
LINES = ('Group', 'Line ID', 'Accounting period', 'Document', 'Invoice', 'Accounted AED')


def keys_of(text):
    """Group keys such as 000001/G002 from typed text or a list, without repeats."""
    given = text if isinstance(text, list) else re.split(r'[\s,;]+', str(text))
    keys = list(dict.fromkeys(str(k).strip().upper() for k in given if str(k).strip()))
    if not keys:
        raise ValueError('Select the offset cases to reopen, or enter their group, for example 000001/G002.')
    if len(keys) > LIMIT:
        raise ValueError(f'Reopen at most {LIMIT} groups at a time.')
    return keys


_key = re.compile(r'([A-Z0-9-]{6,30})(?:/G([0-9]{3,9}))?').fullmatch


def _bring(x, keys):
    """Have the groups that keys name from the files, if they are there, for _groups(): all at once. x: closed.Closed."""
    held, wanted = {}, []
    for code, n in (m.groups() for m in map(_key, keys) if m):
        if code not in held:
            held[code] = (x.c.execute('SELECT cases FROM closed_code WHERE code=?', (code,)).fetchone() or [0])[0]
        if held[code] and (n or held[code] <= LIMIT):
            wanted.append((code, int(n) if n else None))
    x.groups(*wanted)


def _groups(c, key):
    """The groups a key names: one group (000001/G002), or every group still offset of a reconciliation (000001)."""
    m = _key(key)
    if not m:
        raise ValueError(f'{key[:40]}: enter the reconciliation and group, for example 000001/G002.')
    code, n = m[1], m[2]
    files, month = c.execute('SELECT cases FROM closed_code WHERE code=?', (code,)).fetchone(), closed.shelved(c, code)
    away = f'{key}: this reconciliation of {month} is in the archive. {archive.BACK}'
    if month and not n:
        raise ValueError(away)
    if files and not n and files[0] > LIMIT:
        raise ValueError(f'Reopen at most {LIMIT} groups at a time.')
    rows = c.execute('SELECT g.*,n.code,n.n FROM offset_group_number n JOIN offset_group g ON g.id=n.child WHERE n.code=?' + (' AND n.n=?' if n else '') + ' ORDER BY n.n', (code, int(n)) if n else (code,)).fetchall()
    if not rows and (not n or int(n) == 1):
        rows = c.execute('SELECT g.*,g.id AS code,1 AS n FROM offset_group g WHERE g.id=? AND NOT EXISTS (SELECT 1 FROM offset_batch_member WHERE child=?)', (code, code)).fetchall()
    if not rows:
        raise ValueError(away if month else f'{key}: reconciliation group not found.')
    if not n:
        rows = [g for g in rows if not c.execute('SELECT 1 FROM group_reversal WHERE child=?', (g['id'],)).fetchone()]
        if not rows:
            raise ValueError(f'{key}: every group of this reconciliation is already reopened.')
    return rows


def _examine(c, g, allowed, chosen, found):
    """What reopening one group does; raises when it cannot be reopened. found: the Exchange Impact lines of each reconciliation looked at."""
    child, sub, link = g['id'], g['sub'], f'{g["code"]}/G{g["n"]:03}'
    if allowed is not None and sub not in allowed:
        raise ValueError(f'{link}: {sub} is outside your assigned subnominals.')
    scope = c.execute('SELECT active FROM scope WHERE sub=?', (sub,)).fetchone()
    if not scope or not scope['active']:
        raise ValueError(f'{link}: {sub} is inactive and read-only.')
    if c.execute('SELECT 1 FROM group_reversal WHERE child=?', (child,)).fetchone():
        raise ValueError(f'{link} is already reopened.')
    members = c.execute("SELECT * FROM item WHERE reco_group=? AND sub=? AND state='offset' ORDER BY id", (child, sub)).fetchall()
    if len(members) < 2:
        raise ValueError(f'{link}: the lines of this group are not in the Offset Pool any more.')
    if sum((Decimal(x['aed']) for x in members), e.ZERO) != Decimal(g['residual']):
        raise ValueError(f'{link} no longer ties to its reconciliation.')
    code = g['code']
    if (code, sub) not in found:
        found[code, sub] = c.execute("SELECT * FROM main.item WHERE (reco_group=? OR filename=?) AND branch='Exchange Impact' AND sub=?", (code, 'Offset ' + code, sub)).fetchall()
    impacts = found[code, sub]
    for x in impacts:
        if x['state'] != 'open':
            raise ValueError(f'{link}: its Exchange Impact line {x["line_uid"]} is no longer open. Reopen the case that offset it first.')
    impact = -Decimal(g['impact'])
    waiting = c.execute("SELECT amount FROM manual_impact WHERE code=? AND sub=? AND state='waiting'", (code, sub)).fetchone()
    if waiting:
        impact = e.ZERO
    what = 'The waiting impact is cancelled' if waiting else 'A reversing Exchange Impact line is added' if impact else 'The lines go back to the Exception Pool'
    if link in chosen:
        raise ValueError(f'{link} is listed twice.')
    chosen.add(link)
    return dict(group=dict(g), link=link, sub=sub, members=members, impact=impact, waiting=waiting[0] if waiting else '', what=what, code=code,
                token=[dict(g), [dict(x) for x in members], [dict(x) for x in impacts], waiting[0] if waiting else ''])


def subs(home, keys):
    with closing(offsets.connect(home)) as c, closed.Closed(home, c) as files:
        keys = keys_of(keys)
        _bring(files, keys)
        return sorted({g['sub'] for k in keys for g in _groups(c, k)})


def reopen(home, keys, actor, allowed=None, proof=None, reason=''):
    """Check the cases; with the proof of that check and a reason, reopen them."""
    keys = keys_of(keys)
    with closing(offsets.connect(home)) as c, closed.Closed(home, c) as files, c:
        c.execute('BEGIN IMMEDIATE' if proof is not None else 'BEGIN')
        chosen, found = set(), {}
        _bring(files, keys)
        cases = [_examine(c, g, allowed, chosen, found) for k in keys for g in _groups(c, k)]
        if len(cases) > LIMIT:
            raise ValueError(f'Reopen at most {LIMIT} groups at a time.')
        token = hashlib.sha256(json.dumps([x['token'] for x in cases], sort_keys=True).encode()).hexdigest()
        lines = sum(len(x['members']) for x in cases)
        if proof is None:
            return dict(proof=token, groups=len(cases), lines=lines, impact=str(sum((x['impact'] for x in cases), e.ZERO)), headers=HEAD, line_headers=LINES,
                        rows=[[x['link'], x['sub'], x['group']['day'], x['group']['doc'], len(x['members']), str(x['impact']), x['what']] for x in cases],
                        line_rows=[[x['link'], m['line_uid'], m['period'], m['doc'], m['inv'], m['aed']] for x in cases for m in x['members']][:200], subs=sorted({x['sub'] for x in cases}))
        from intake import reason_text
        reason = reason_text(reason)
        if token != proof:
            raise ValueError('The cases changed since they were checked. Check them again.')
        closed.back(c, home, *((x['code'], x['group']['n']) for x in cases))
        import accounts
        import actions
        day, cleared = date.today().isoformat(), accounts.remark(c, 'CLEARED')
        for x in cases:
            child, uid = x['group']['id'], ''
            if x['impact']:
                i = pool.insert(c, x['sub'], day[:7], 'Exchange Impact', '', '', '', 'AED', None, x['impact'], 'Reversal ' + x['link'], '', 'open', reason, gl_date=day, reco_group='REV-' + child)
                uid = c.execute('SELECT line_uid FROM item WHERE id=?', (i,)).fetchone()[0]
            if x['waiting']:
                c.execute("UPDATE manual_impact SET state='cancelled',settled_by=? WHERE code=? AND state='waiting'", ('Reversal ' + x['link'], x['code']))
            c.execute('INSERT INTO group_reversal VALUES (?,?,?,?,?,?,?,?,?)', (child, x['link'], x['sub'], day, actor, reason, str(x['impact']), uid, len(x['members'])))
            actions.stamp(c, 'back ' + x['link'])
            c.executemany('INSERT INTO group_reversal_item VALUES (?,?,?)', ((child, m['line_uid'], json.dumps(dict(m))) for m in x['members']))
            c.execute(f"UPDATE item SET state={WAS},reco_group={OF},next_source='',next_period='' WHERE reco_group=? AND sub=? AND state='offset'", (split.REST, manual_items.WAITS, child, x['sub']))
            # Lines an entry had cleared wait for its posting again.
            c.executemany("UPDATE item SET remarks=(SELECT n.remark FROM item_account a JOIN entry n ON n.id=a.entry WHERE a.line_uid=item.line_uid) WHERE id=? AND remarks=? "
                          "AND EXISTS(SELECT 1 FROM item_account a JOIN entry n ON n.id=a.entry WHERE a.line_uid=item.line_uid AND n.state='waiting')", [(m['id'], cleared) for m in x['members']])
        for sub in {x['sub'] for x in cases}:
            c.execute("UPDATE offset_proposal SET state='superseded' WHERE sub=? AND state='pending'", (sub,))
    return dict(groups=len(cases), lines=lines, impact=str(sum((x['impact'] for x in cases), e.ZERO)), subs=sorted({x['sub'] for x in cases}))
