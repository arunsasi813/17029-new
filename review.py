"""The review comment of an open line: one of five fixed texts, worked out from its final remark.

Nobody types a review comment and none is stored with a line. It follows from the final remark whenever it is shown, so that it is right the
moment a remark or a link changes, on every PC. A final remark that is one of the five texts is its own review comment. Any other text is
linked to one of them, by itself or by how it starts ("Reviewed and cleared in %"); without a link, and without a final remark, a line is
Under review. The links come with the remarks the app sets itself (LINKED, STARTS); an administrator changes them and adds others.

Downloads do not show it: they have the final remark.
"""
import json
import re
from contextlib import closing

NAME = 'Review comment'
KINDS = {
    'OPEN': 'Open exceptions - Details / action required from GPS / CRT / EKRS',
    'SALES': 'Sales-Invoice accounted in subsequent month',
    'REFUNDS': 'Refunds-Credit note accounted in subsequent month',
    'UNDER': 'Under review',
    'NEXT': 'Reviewed and cleared in Subsequent month',
}
UNDER = 'UNDER'
LINKED = {'READY': 'NEXT', 'WAITING': 'NEXT', 'CLEARED': 'NEXT'}  # the final remarks the app sets (accounts.REMARKS)
STARTS = {'Reviewed and cleared in %': 'NEXT'}
TABLE = 'review_link'
MOST = 500


def prepare(c):
    # text: a final remark, or how it starts with % at the end. kind '': a link the app comes with was taken away.
    c.execute(f'CREATE TABLE IF NOT EXISTS {TABLE}(text TEXT PRIMARY KEY COLLATE NOCASE,kind TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID')


def plain(text):
    """A text as it is compared: capitals, spaces and the kind of dash do not matter."""
    text = re.sub('[‐-―−]', '-', str(text or ''))
    return ' '.join(re.sub(r'\s*([-/])\s*', r'\1', text).split()).casefold()


FIXED = {plain(text): kind for kind, text in KINDS.items()}
FREE = {plain(text) for text in STARTS}


class Rules:
    """The links as they are now. of(final remark) is a key of KINDS."""

    def __init__(self, c):
        import accounts
        own = {r[0]: r[1] for r in c.execute(f'SELECT text,kind FROM {TABLE}')}
        self.own = own
        self.default = {**{accounts.remark(c, key): kind for key, kind in LINKED.items()}, **STARTS}
        told = {plain(text): (text, kind) for some in (self.default, own) for text, kind in some.items()}
        self.exact = {**{k: kind for k, (text, kind) in told.items() if not text.endswith('%')}, **FIXED}
        self.starts = sorted(((plain(text[:-1] + 'x')[:-1], kind, text) for text, kind in told.values() if text.endswith('%')), key=lambda r: -len(r[0]))
        self.known = {}

    def of(self, remark):
        kind = self.known.get(remark)
        if kind is None:
            text = plain(remark)
            kind = self.known[remark] = self.exact.get(text) or next((k for start, k, _ in self.starts if k and text.startswith(start)), '') or UNDER
        return kind

    def text(self, remark):
        return KINDS[self.of(remark)]

    def start(self, remark):
        """The link by how a text starts that this text fits, or ''. Such a text can be given to a line without being listed by itself. What the
        app comes with ("Reviewed and cleared in" and a month) can always be given, also when an administrator took its link away."""
        text = plain(remark)
        return next((shown for start, k, shown in self.starts if (k or plain(shown) in FREE) and text.startswith(start) and len(text) > len(start)), '')


def attach(c):
    """Give a connection the SQL functions review_of (the key) and review_text for a final remark. Returns the Rules."""
    rules = Rules(c)
    c.create_function('review_of', 1, lambda text: rules.of(' '.join((text or '').split())), deterministic=True)
    c.create_function('review_text', 1, lambda text: rules.text(' '.join((text or '').split())), deterministic=True)
    return rules


def kind_of(value):
    """The key of a review comment that is written as key or text; ValueError when it is none."""
    value = str(value or '').strip()
    found = value if value in KINDS else FIXED.get(plain(value))
    if not found:
        raise ValueError('Choose one of the five review comments.')
    return found


# ---- for the screens ---------------------------------------------------------------------------------

def listing(c, rules=None):
    """What the administrator's screen shows: the review comments with the final remarks that belong to each, and how they got there."""
    import accounts
    rules = rules or Rules(c)
    open_ = {r[0]: r[1] for r in c.execute("SELECT trim(remarks) t,count(*) FROM item INDEXED BY item_remark WHERE state IN ('open','pending') AND trim(remarks)<>'' GROUP BY t")}
    listed = {r['text']: r for r in accounts.remarks(c, True)}
    counted, rows = {}, []
    for text, n in open_.items():
        counted[plain(text)] = counted.get(plain(text), 0) + n
    own = {plain(t): (t, k) for t, k in rules.own.items()}
    default = {plain(t): k for t, k in rules.default.items()}

    def row(text, how):
        p = plain(text)
        linked = 'Fixed' if p in FIXED else 'Linked' if own.get(p, ('', ''))[1] else 'Taken away' if p in own else 'Comes with the app' if p in default else ''
        by = '' if linked in ('Fixed', 'Linked', 'Comes with the app') or rules.of(text) == UNDER else rules.start(text)
        return dict(text=text, kind=rules.exact.get(p, '') if text.endswith('%') else rules.of(text), how=how, link=linked or (f'Starts like "{by}"' if by else 'Not linked'), own=p in own, fixed=p in FIXED, lines=counted.get(p, 0))
    for text in listed:
        rows.append(row(text, 'listed'))
    have = {plain(r['text']) for r in rows}
    for text, n in sorted(open_.items(), key=lambda x: -x[1]):
        if plain(text) not in have:
            have.add(plain(text))
            rows.append(row(text, 'carried'))
    starts = [dict(text=shown, kind=kind, how='starts', link='Linked' if plain(shown) in own else 'Comes with the app', own=plain(shown) in own, fixed=False,
                   lines=sum(n for t, n in open_.items() if rules.start(t) == shown)) for _, kind, shown in rules.starts if kind]
    blank = c.execute("SELECT count(*) FROM item WHERE state='open' AND trim(coalesce(remarks,''))=''").fetchone()[0]
    return dict(kinds=[[k, t] for k, t in KINDS.items()], rows=rows, starts=starts, blank=blank, gone=[t for t, k in rules.own.items() if not k and plain(t) in default])


def pairs(c, rules=None):
    """{final remark: its review comment} for the drop-downs of the screens."""
    import accounts
    rules = rules or Rules(c)
    return {t: KINDS[rules.of(t)] for t in accounts.choices(c)}


# ---- saving --------------------------------------------------------------------------------------------

def _text(value):
    text = ' '.join(str(value or '').split())
    if not 1 <= len(text) <= 200 or re.search(r'[\x00-\x1f\ud800-\udfff]', text) or text.startswith('['):
        raise ValueError('Final remark: use 1 to 200 characters of plain text.')
    if '%' in text and (text.count('%') > 1 or not text.endswith('%') or len(text) < 5):
        raise ValueError('Write % once, at the end, after how the final remarks start, for example "Reviewed and cleared in %".')
    return text


def put(c, text, kind, actor):
    """Within a save: link a final remark, or how it starts, to a review comment. kind '': take the link away."""
    text, kind = _text(text), kind_of(kind) if kind else ''
    p = plain(text)
    if p in FIXED:
        if not kind or FIXED[p] == kind:
            return False
        raise ValueError(f'"{text}" is a review comment itself.')
    rules = Rules(c)
    if not kind and p not in {plain(t) for t in rules.default}:
        gone = [t for t in rules.own if plain(t) == p]
        c.executemany(f'DELETE FROM {TABLE} WHERE text=?', [(t,) for t in gone])
        return bool(gone)
    if len(rules.own) >= MOST:
        raise ValueError(f'At most {MOST} links can be kept.')
    if {plain(t): k for t, k in {**rules.default, **rules.own}.items()}.get(p) == kind:
        return False
    c.executemany(f'DELETE FROM {TABLE} WHERE text=?', [(t,) for t in rules.own if plain(t) == p])
    if {plain(t): k for t, k in rules.default.items()}.get(p) != kind:  # as the app has it: nothing to keep
        c.execute(f'INSERT INTO {TABLE}(text,kind,actor) VALUES(?,?,?)', (text, kind, actor))
    return True


def save(home, q, actor):
    """links: a list of [final remark or how it starts, review comment or '']."""
    import accounts
    import pool
    try:
        given = json.loads(q.get('links') or '[]')
        given = [(str(t), str(k)) for t, k in given]
    except (TypeError, ValueError):
        raise ValueError('Choose a final remark and its review comment.') from None
    if not 1 <= len(given) <= MOST:
        raise ValueError('Choose a final remark and its review comment.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        done = [(t, k) for t, k in given if put(c, t, k, actor)]
        for text, kind in done:
            accounts._note(c, 'Review comment', f'{" ".join(text.split())} → {KINDS[kind_of(kind)] if kind else "no link"}', actor)
    return dict(changed=len(done), text=f'{len(done):,} link{"" if len(done) == 1 else "s"} saved.' if done else 'That was linked so already.')


def begins(rules):
    """[[how a final remark may start, its review comment]] for the screens: the rest, such as a month, is typed."""
    found = {plain(shown): [shown[:-1].rstrip(), KINDS[kind or UNDER]] for _, kind, shown in rules.starts if kind or plain(shown) in FREE}
    return sorted(found.values())


def condition(rules, c, kind, line=''):
    """(SQL, arguments) of the lines of a review comment, by the final remarks that are in use: so that the index of these is used."""
    kind = kind_of(kind)
    texts = [r[0] for r in c.execute("SELECT DISTINCT trim(remarks) FROM item INDEXED BY item_remark WHERE trim(remarks)<>''") if rules.of(' '.join(r[0].split())) == kind]
    some = f"trim({line}remarks)<>'' AND trim({line}remarks) COLLATE NOCASE IN (SELECT value FROM json_each(?))"
    return (f" AND ({some} OR trim(coalesce({line}remarks,''))='')" if kind == UNDER else f' AND {some}'), [json.dumps(texts)]
