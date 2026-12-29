"""The OF GL Date of a line: what it is, and how it is shown, MM/DD/YY.

item.gl_date keeps the date as OF wrote it, 09/18/2026, or as a person or this app entered it, 2026-09-18. A CCD invoice that OF booked on several
days has them all, with commas. It is empty for a line OF gives no date for, and such a line counts as of the last day of its accounting month: that is
decided here, when the date is read, so it holds for every line, whenever it was loaded and also in files (closed.py), and what is stored stays true.

text() and sql() say the same. The SQL runs in SQLite and in DuckDB. reports.age_date() works out the ages from the same dates.
"""
import re
from calendar import monthrange
from datetime import date
from functools import lru_cache

FORMAT = r'mm\/dd\/yy'      # of the cells in Excel: a real date, written this way whatever the PC is set to
EPOCH = date(1899, 12, 30)  # day 0 of Excel
HEAD = re.compile(r'(?i)(?:ref\.)?(?:of[ _])?gl[ _]date|age basis date')  # the columns of a workbook that hold such dates
MONTHS = ('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC')
_long = re.compile(r'(\d\d/\d\d/)20(\d\d)(?!\d).*', re.S)
_iso = re.compile(r'20(\d\d)-(\d\d)-(\d\d)(?!\d).*', re.S)
_named = re.compile(r'(\d\d)-([A-Za-z]{3})-(?:20)?(\d\d)')
_loose = re.compile(r'(\d{1,2})/(\d{1,2})/(?:20)?(\d\d)')
_shown = re.compile(r'\d\d/\d\d/\d\d').fullmatch
YEARS = range(15, 46)  # of the dates in a list of several, for the SQL


def _one(gl):
    """One date as MM/DD/YY; what is no date stays as it is."""
    if m := _long.fullmatch(gl):
        return m[1] + m[2]
    if m := _iso.fullmatch(gl):
        return f'{m[2]}/{m[3]}/{m[1]}'
    if (m := _named.fullmatch(gl)) and m[2].upper() in MONTHS:
        return f'{MONTHS.index(m[2].upper()) + 1:02d}/{m[1]}/{m[3]}'
    if m := _loose.fullmatch(gl):
        return f'{int(m[1]):02d}/{int(m[2]):02d}/{m[3]}'
    return gl


@lru_cache(maxsize=8192)
def text(gl, period=''):
    """The date of a line as it is shown. period: its accounting month, whose last day counts when it has no date."""
    gl = str(gl or '').strip()
    if not gl:
        return end.strftime('%m/%d/%y') if (end := last_day(period)) else ''
    return ', '.join(_one(x.strip()) for x in gl.split(',')) if ',' in gl else _one(gl)


@lru_cache(maxsize=8192)
def parse(gl):
    """The date, or None for no date, several, and one that does not exist."""
    shown = text(gl)
    if not _shown(shown):
        return None
    try:
        return date(2000 + int(shown[6:]), int(shown[:2]), int(shown[3:5]))
    except ValueError:
        return None


def last_day(period):
    """The last day of a month such as 2026-09, None for anything else."""
    m = re.fullmatch(r'(\d{4})-(\d\d)', str(period or ''))
    return date(int(m[1]), int(m[2]), monthrange(int(m[1]), int(m[2]))[1]) if m and 1 <= int(m[2]) <= 12 and int(m[1]) else None


def latest(some):
    """Of the dates OF has for one reference the last one, as OF wrote it; '' for none."""
    known = [(d, gl) for gl in some if (d := parse(gl))]
    return max(known)[1] if known else ''


def stored(gl):
    """A date somebody entered, as it is kept: with its whole year, as OF writes it, so that every version of the app reads it."""
    gl = str(gl or '').strip()
    return gl if not (day := parse(gl)) or re.fullmatch(r'\d{4}-\d\d-\d\d|\d\d/\d\d/\d{4}', gl) else day.strftime('%m/%d/%Y')


@lru_cache(maxsize=8192)
def serial(shown):
    """The number Excel has for a date as text() gives it, None when it is not one."""
    day = parse(shown) if shown and _shown(shown) else None
    return None if day is None else (day - EPOCH).days


# ---- the same in SQL -------------------------------------------------------------------------------------

def sql(at='', gl='gl_date', period='period'):
    """SQL of text() for a table called at, for example i. with its point. gl, period: its columns."""
    x, p = at + gl, at + period
    day = (f"CASE WHEN substr({p},6,2) IN ('04','06','09','11') THEN '30' WHEN substr({p},6,2)<>'02' THEN '31' "
           f"WHEN CAST(substr({p},1,4) AS INTEGER)%4=0 THEN '29' ELSE '28' END")
    several = x
    for y in YEARS:
        several = f"replace({several},'/20{y}','/{y}')"
    named = ' '.join(f"WHEN '{m}' THEN '{n:02d}'" for n, m in enumerate(MONTHS, 1))
    first, rest = f"substr({x},1,instr({x},'/')-1)", f"substr({x},instr({x},'/')+1)"
    return (f"CASE WHEN coalesce({x},'')='' THEN CASE WHEN length({p})=7 THEN substr({p},6,2)||'/'||{day}||'/'||substr({p},3,2) ELSE '' END "
            f"WHEN {x} LIKE '%,%' THEN {several} "
            f"WHEN {x} LIKE '__/__/20__%' THEN substr({x},1,6)||substr({x},9,2) "
            f"WHEN {x} LIKE '20__-__-__%' THEN substr({x},6,2)||'/'||substr({x},9,2)||'/'||substr({x},3,2) "
            f"WHEN ({x} LIKE '__-___-__' OR {x} LIKE '__-___-20__') AND upper(substr({x},4,3)) IN ({','.join(f"'{m}'" for m in MONTHS)}) "
            f"THEN CASE upper(substr({x},4,3)) {named} END||'/'||substr({x},1,2)||'/'||substr({x},-2) "
            f"WHEN length({x})<10 AND {x} LIKE '%_/%_/__%' THEN substr('0'||{first},-2)||'/'||substr('0'||substr({rest},1,instr({rest},'/')-1),-2)||'/'||substr({x},-2) ELSE {x} END")


def sortable(shown):
    """SQL of a date sql() gives as 2026-09-18, for comparisons; anything else stays as it is."""
    return f"CASE WHEN {shown} LIKE '__/__/__' THEN '20'||substr({shown},7,2)||'-'||substr({shown},1,2)||'-'||substr({shown},4,2) ELSE {shown} END"


def sought(value, whole=False):
    """What somebody types to find a date: a whole one in the way the lines show it; for from and to, whole, as sortable() has it."""
    day = parse(value)
    return str(value) if day is None else day.isoformat() if whole else day.strftime('%m/%d/%y')


def number(shown, duck):
    """SQL of serial(), NULL when the text is no date. In SQLite it is the function itself, which takes half the time of SQL: give it to the connection
    with functions()."""
    iso = f"'20'||substr({shown},7,2)||'-'||substr({shown},1,2)||'-'||substr({shown},4,2)"
    return f"date_diff('day',DATE '{EPOCH}',CASE WHEN {shown} LIKE '__/__/__' THEN try_cast({iso} AS DATE) END)" if duck else f'gl_serial({shown})'


def functions(c):
    c.create_function('gl_serial', 1, serial, deterministic=True)
