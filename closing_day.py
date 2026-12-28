"""From which day the CCD and SLP files of a month are final.

Until the rapid closing of a month is done, its CCD4009 and SLP3209 can still change. A file loaded before that day is therefore registered
as interim, whatever was chosen: it is used for the next month tagging, and for a generation only when that is allowed there. From that day
on the official file is loaded, and it takes the place of the interim one.

The day is one of the next month, the 5th unless an administrator sets another (save()), for all months or as a date for one.
"""
from contextlib import closing
from datetime import date
from pathlib import Path

import engine as e
import offsets

DAY = 5
ROLES = ('CCD', 'SLP')
TABLE = 'closing_day'


def today():
    return date.today()


def schema(c):
    c.execute(f"CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY,month TEXT NOT NULL DEFAULT '',value TEXT NOT NULL,actor TEXT NOT NULL,reason TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)")


def settings(c):
    """(day of the next month, {month: date} of those with a date of their own)."""
    day, months = DAY, {}
    for month, value in c.execute(f'SELECT month,value FROM {TABLE} ORDER BY id'):
        if not month:
            day = int(value)
        elif value:
            months[month] = date.fromisoformat(value)
        else:
            months.pop(month, None)
    return day, months


def final(month, day=DAY, months=None):
    """The first day on which the files of a month are final."""
    own = (months or {}).get(month)
    if own:
        return own
    y, m = map(int, month.split('-'))
    return date(y + m // 12, m % 12 + 1, day)


def info(home):
    with closing(offsets.connect(home)) as c:
        day, months = settings(c)
        history = [list(r) for r in c.execute(f'SELECT month,value,actor,substr(at,1,16),reason FROM {TABLE} ORDER BY id DESC LIMIT 20')]
    return dict(day=day, default=DAY, months={m: d.isoformat() for m, d in sorted(months.items())}, today=today().isoformat(), history=history)


def save(home, q, actor):
    """Set the day for all months, or with a month its own date; an empty date takes that one back."""
    from intake import reason_text
    reason, month, value = reason_text(q.get('reason', '')), str(q.get('month') or '').strip(), str(q.get('value') or '').strip()
    if month:
        month = e.period_key(month)
        if value:
            try:
                at = date.fromisoformat(value)
            except ValueError:
                raise ValueError('Enter the date from which the files of the month are final.') from None
            first = date.fromisoformat(month + '-01')
            if not 0 <= (at - first).days <= 120:
                raise ValueError(f'Choose a date from {first.isoformat()} to four months later.')
    elif not value.isdigit() or not 1 <= int(value) <= 28:
        raise ValueError('Enter a day of the next month from 1 to 28.')
    else:
        value = str(int(value))
    with closing(offsets.connect(home)) as c, c:
        c.execute(f'INSERT INTO {TABLE}(month,value,actor,reason) VALUES(?,?,?,?)', (month, value, actor, reason))
    return info(home)


def early(home, role, kind, months):
    """The date the files of a month become final, when this file comes before it and would be registered as official; else None."""
    if role not in ROLES or kind != 'official':
        return None
    with closing(offsets.connect(home)) as c:
        asked = settings(c)
    dates = [final(e.period_key(m), *asked) for m in str(months).split(',') if m.strip()]
    return max((d for d in dates if today() < d), default=None)


def words(role, month, at):
    from accounts import month_text
    return f'{month_text(month)} is final from {at.day} {at.strftime("%b %Y")}. Until then this {role} file counts as interim only: load it again as the official file after that.'


def register(home, role, months, path, options, actor, kind='official'):
    """engine.upload() of a CCD or SLP file as the calendar allows it. Returns (what upload() gives, a sentence when it became interim).

    A newer interim file takes the place of the one before, of the same month and subnominal. When that one was used by a generation it
    has to stay, and the newer CCD is loaded as a difference on it."""
    import ccd_diff
    path, at = Path(path), early(home, role, kind, months)
    if at and before(home, role, months, dict(options or {}), 'official'):
        at = None  # the month has its official file already: what comes now is a change of that one
    kind, said = ('interim', words(role, months, at)) if at else (kind, '')
    options = dict(options or {})
    if kind == 'interim' and role in ROLES and not options.get('replace'):
        held = before(home, role, months, options)
        if held and held['used'] and role == 'CCD':
            text = ccd_diff.wording(ccd_diff.load(home, months, path, actor, 'A newer interim file'))
            return None, ' '.join(filter(None, (text, said)))
        if held and not held['used']:
            options.update(replace=str(held['id']), reason=options.get('reason') or 'A newer interim file')
    with path.open('rb') as f:
        out = e.upload(home, role, kind, months, path.name, f, path.stat().st_size, options, actor)
    if options.get('replace') and kind == 'interim' and not out['duplicate']:
        said = ' '.join(filter(None, (f'It takes the place of interim file {options["replace"]}.', said)))
    return out, said


def before(home, role, months, options, kind='interim'):
    """The interim (or official) file of the same month and scope that is in use: dict(id, used: by a generation), or None."""
    import intake
    want = intake.config(role, months, options)
    with closing(e.db(home)) as c:
        for r in intake.records(c, role, kind):
            if not r['removed'] and intake.record(r) == want:
                return dict(id=r['id'], used=bool(intake.protected(c, r, home)))
    return None

