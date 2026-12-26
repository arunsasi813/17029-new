"""Wildcards in document searches.

% stands for any text and * for one character, in every search field for a document. Document 360
reads every pool and register for what it finds, so it takes only *, at most two of them (single()).

The functions return a condition and its arguments. A pattern that starts with digits also gets the
range of texts that start with them, so an index on the column is used.
"""
import re

import common_id
import engine as e

LIMIT = 150
MOST = 2  # * in one Document 360 search


def used(text):
    return '%' in str(text) or '*' in str(text)


def clean(text):
    text = ' '.join(str(text or '').split())
    if len(text) > LIMIT:
        raise ValueError(f'The search text is longer than {LIMIT} characters.')
    return text


def single(text):
    """Whether a Document 360 search has unknown characters; refuses what that search does not take."""
    text = clean(text)
    if '%' in text:
        raise ValueError('Document 360 does not search with %. Write * for each unknown character, at most two, for example 28582123*5 or 28582123**.')
    stars = text.count('*')
    if stars > MOST:
        raise ValueError(f'Use at most {MOST} * in Document 360: each stands for one character. For a wider search use % in the Exception Pool or a register.')
    if stars and len(text) - stars < 4:
        raise ValueError('Enter at least 4 known characters with *.')
    return bool(stars)


def like(text):
    return ''.join('\\' + ch if ch in '\\_' else '_' if ch == '*' else ch for ch in text)


def match(col, text):
    """The column holds the text, or a text that fits its wildcards. Upper and lower case are the same."""
    if not text.strip('%'):
        return '1=1', []  # % alone: everything, also lines without a value
    sql, args = f"{col} LIKE ? ESCAPE '\\'", [like(text)]
    start = re.match(r'[^%*]*', text)[0]
    if start and start.upper() == start.lower():
        sql, args = f'{col}>=? AND {col}<? AND ' + sql, [start, start[:-1] + chr(ord(start[-1]) + 1), *args]
    return f'({sql})', args


def split(text):
    """(airline code, number) when the text is written as a ticket, whole or with wildcards; otherwise None."""
    if not re.fullmatch(r'[0-9%*]+|[0-9*]{3}-[0-9%*]+', text):
        return None
    if '-' in text:
        return text[:3], text[4:]
    return (text[:3], text[3:]) if '%' not in text and len(text) == 13 else ('', text)


def ticket(col, text):
    """match() for a column of documents, where a ticket can be stored with or without its airline code."""
    sql, args = match(col, text)
    parts = split(text)
    if not parts or not args:
        return sql, args
    code, number = parts
    if code:
        more, extra = f"length({col})=10 AND {col} LIKE ? OR length({col})>=13 AND replace({col},'-','') LIKE ?", [like(number), like(code + number)]
    else:
        more, extra = f"length({col})>=13 AND (substr({col},-10) LIKE ? OR replace({col},'-','') LIKE ?)", [like(number)] * 2
    return f'({sql} OR {more})', args + extra


def fits(text, value):
    """ticket() for a value at hand."""
    def like_text(pattern, x):
        return re.fullmatch(''.join('.*' if ch == '%' else '.' if ch == '*' else re.escape(ch) for ch in pattern), x, re.I | re.S)
    parts, plain = split(text), value.replace('-', '')
    if not parts:
        return bool(like_text(text, value))
    code, number = parts
    return bool(like_text(code + number, plain) or len(plain) == (10 if code else 13) and like_text(number, plain[-10:]))


def either(*found):
    """Any of the conditions."""
    return '(' + ' OR '.join(sql for sql, _ in found) + ')', [a for _, args in found for a in args]


def whole(text):
    """Every way a whole ticket is written, or None when the text is not one."""
    import tickets
    t = tickets.ticket(text)
    if not t:
        return None
    short = t[-10:]
    return [short] + ([t, t[:3] + '-' + short] if len(t) == 13 else [])


def document(col, text):
    """The column holds this document. A ticket is found with and without its airline code."""
    if used(text):
        return ticket(col, text)
    ways = whole(text)
    if not ways:
        ways = list(dict.fromkeys((text, text.upper())))
        return f"{col} IN ({','.join('?' * len(ways))})", ways
    sql, args = f"{col} IN ({','.join('?' * len(ways))})", ways
    if len(ways) == 1:
        sql, args = f'({sql} OR length({col})>=13 AND substr({col},-10)=?)', args * 2
    return sql, args


def others(text):
    """[(column, text with wildcards)]: where a search of the pool looks beside the document."""
    found = [('inv', text), ('ofdoc', text)]
    if re.fullmatch(r'[0-9%*]+/[0-9*]{2}-[0-9*]{2}', text):  # 10002*/26-27 is stored as 10002*2627R
        found.append(('inv', re.sub('[/-]', '', text) + 'R'))
    return found


def pool(text, at=''):
    """Lines of the pool whose document, invoice or OF DOC is the text, or whose Common Line ID it is. at: the alias of the item table, with its dot."""
    common = common_id.parse(text)
    if common:
        found, args = document(at + 'doc', common[1])
        return f'({common_id.kind(common[0], at)} AND {found})', args
    found = [document(at + 'doc', text)]
    if used(text):
        found += [match(at + col, pattern) for col, pattern in others(text)]
    elif not whole(text):
        inv = invoices(text)
        found += [(f"{at}inv IN ({','.join('?' * len(inv))})", inv), (f'{at}ofdoc=?', [text])]
    return either(*found)


def invoices(text):
    """The ways an invoice typed without wildcards is written in the pool."""
    return [text.upper()] + ([e.ccd_ref(text)] if re.fullmatch(r'\d+/\d{2}-\d{2}', text) else [])
