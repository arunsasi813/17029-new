"""The logo on the reports: on the first page of the Excel files (report_style.py) and of the PDF of Document 360 (pdf.py).

An administrator chooses it for everybody under Settings: none, the logo of the app, or a picture. The page makes a small PNG of the picture
that is picked, so that what is kept, and what every report carries, stays small. It is in the pool and goes to every PC with it.
"""
import base64
import sqlite3
import struct
import zlib
from contextlib import closing
from functools import lru_cache

import branding
import datastore
import offsets

KINDS = {'none': 'No logo', 'app': 'Logo of the app', 'own': 'A picture'}
TABLE = 'report_logo'
SIDE, SIZE = 1200, 600_000  # pixels of a side and bytes of the picture that is kept
PICTURES = {b'\x89PNG': 'image/png', b'\xff\xd8\xff': 'image/jpeg', b'GIF8': 'image/gif', b'BM': 'image/bmp', b'RIFF': 'image/webp'}


def schema(c):
    c.execute(f"CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,name TEXT NOT NULL DEFAULT '',data BLOB,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)")


def size(png):
    """(width, height) of a PNG."""
    if png[:8] != b'\x89PNG\r\n\x1a\n' or png[12:16] != b'IHDR':
        raise ValueError('This is not a picture the reports can use.')
    return struct.unpack('>II', png[16:24])


def _held(c):
    """(the latest choice, the picture that is there or None)."""
    return (c.execute(f'SELECT kind,name,actor,substr(at,1,16) AS at FROM {TABLE} ORDER BY id DESC LIMIT 1').fetchone(),
            c.execute(f"SELECT name,data FROM {TABLE} WHERE kind='own' AND data IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone())


def current(home):
    """The PNG for a report, or None. Never stands in the way of a report."""
    try:
        with closing(datastore.connect(home, 'pool', readonly=True)) as c:
            choice, own = _held(c)
        if not choice or choice[0] == 'none':
            return None
        return bytes(own[1]) if choice[0] == 'own' and own else branding.LOGO.read_bytes() if choice[0] == 'app' else None
    except (OSError, sqlite3.Error, ValueError):  # a workspace of an earlier version, or none at all
        return None


def info(home):
    with closing(offsets.connect(home)) as c:
        choice, own = _held(c)
    url = lambda data: 'data:image/png;base64,' + base64.b64encode(data).decode()
    return dict(kind=choice[0] if choice else 'none', by=choice[2] if choice else '', at=choice[3] if choice else '', kinds=[[k, v] for k, v in KINDS.items()],
                own=dict(name=own[0], url=url(own[1])) if own else None, app=url(branding.LOGO.read_bytes()) if branding.LOGO.is_file() else '')


def read(path):
    """A picture somebody picked, for the page to make it small: dict(name, url)."""
    data = path.read_bytes()
    kind = next((mime for start, mime in PICTURES.items() if data.startswith(start)), None) or ('image/svg+xml' if b'<svg' in data[:2000] else None)
    if kind is None:
        raise ValueError(f'{path.name} is not a picture the app can read. Use a PNG or JPG file.')
    if len(data) > 30_000_000:
        raise ValueError(f'{path.name} is very large for a logo. Use a picture of less than 30 MB.')
    return dict(name=path.name, url=f'data:{kind};base64,' + base64.b64encode(data).decode())


def save(home, q, actor):
    """Choose the logo for everybody. q: kind; for a new picture its name and data, the PNG the page made, as a data URL."""
    kind, data, name = q.get('kind'), None, str(q.get('name') or '')[:120]
    if kind not in KINDS:
        raise ValueError('Choose one of the listed logos.')
    if kind == 'own' and q.get('data'):
        try:
            data = base64.b64decode(str(q['data']).partition('base64,')[2], validate=True)
        except ValueError:
            data = b''
        w, h = size(data)
        if not (0 < w <= SIDE and 0 < h <= SIDE and len(data) <= SIZE):
            raise ValueError('The picture is too large for a logo.')
        pixels(data)  # that a PDF can show it
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if kind == 'own' and data is None and not _held(c)[1]:
            raise ValueError('Choose a picture first.')
        if data is not None:
            c.execute(f'UPDATE {TABLE} SET data=NULL WHERE data IS NOT NULL')  # only the latest is kept
        c.execute(f'INSERT INTO {TABLE}(kind,name,data,actor) VALUES(?,?,?,?)', (kind, name, data, actor))
    return info(home)


@lru_cache(4)
def pixels(png):
    """(width, height, the colours of each pixel on white as RGB bytes) of a PNG with 8 bits a channel, as the page makes them."""
    w, h = size(png)
    depth, form, _, _, laced = png[24:29]
    if depth != 8 or form not in (0, 2, 4, 6) or laced:
        raise ValueError('This is not a picture the reports can use.')
    n, packed, at = {0: 1, 2: 3, 4: 2, 6: 4}[form], b'', 8
    try:
        while at < len(png):
            long, name = struct.unpack('>I4s', png[at:at + 8])
            if name == b'IDAT':
                packed += png[at + 8:at + 8 + long]
            at += long + 12
        raw, step = zlib.decompress(packed), w * n
        if len(raw) != (step + 1) * h:
            raise ValueError
    except (zlib.error, struct.error, ValueError):
        raise ValueError('The picture is damaged.') from None
    out, above = bytearray(), bytearray(step)
    for y in range(h):
        how, row = raw[y * (step + 1)], bytearray(raw[y * (step + 1) + 1:(y + 1) * (step + 1)])
        if how == 2:
            row = bytearray((a + b) & 255 for a, b in zip(row, above))
        elif how:
            for i in range(step):
                a, b = row[i - n] if i >= n else 0, above[i]
                if how == 1:
                    guess = a
                elif how == 3:
                    guess = (a + b) >> 1
                else:
                    c = above[i - n] if i >= n else 0
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    guess = a if pa <= pb and pa <= pc else b if pb <= pc else c
                row[i] = (row[i] + guess) & 255
        above = row
        if n in (1, 3):
            out += row if n == 3 else bytes(v for v in row for _ in range(3))
        else:
            for i in range(0, step, n):
                part = row[i + n - 1]
                colours = row[i:i + 3] if n == 4 else row[i:i + 1] * 3
                out += colours if part == 255 else bytes((v * part + 255 * (255 - part)) // 255 for v in colours)
    return w, h, bytes(out)


def fit(png, wide, high):
    """(width, height) of a PNG in a room of wide by high, never larger than it is by more than half."""
    w, h = size(png)
    part = min(wide / w, high / h, 1.5)
    return w * part, h * part
