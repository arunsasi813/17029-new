"""A small PDF writer for the reports of the app: text, rules, boxes and tables on A4 landscape.

It uses the Helvetica fonts every PDF reader has, so nothing is embedded and the files stay small.
Those fonts hold Western characters only; a character they lack is written as '?'.
"""
import zlib
from datetime import datetime
from pathlib import Path

WIDTH, HEIGHT = 842, 595  # A4 landscape, in points
LEFT, RIGHT, TOP, BOTTOM = 36, 36, 40, 34
INK, SOFT, LINE = '1F2933', '5B6472', 'D9DEE7'
# Character widths (1/1000 of the size) of codes 32 to 255, two base-36 digits each.
_REGULAR = ('7q7q9vfgfgopij5b9999atg87q997q7qfgfgfgfgfgfgfgfgfgfg7q7qg8g8g8fgs7ijijk2k2ijgzlmk27qdwijfgn5k2lmijlmk2ijgzk2ijq8ijijgz7q7q7qd1fg99fgfgdwfgfg'
    '7qfgfg6666dw66n5fgfgfgfg99dw7qfgdwk2dwdwdw9a789ag89qfg9q66fg99rsfgfg99rsij99rs9qgz9q9q666699999qfgrs99rsdw99q89qdwij7q99fgfgfgfg78fg99khaafg'
    'g899kh99b4g8999999fgex7q9999a5fgn6n6n6gzijijijijijijrsk2ijijijij7q7q7q7qk2k2lmlmlmlmlmg8lmk2k2k2k2ijijgzfgfgfgfgfgfgopdwfgfgfgfg7q7q7q7qfgfg'
    'fgfgfgfgfgg8gzfgfgfgfgdwfgdw')
_BOLD = ('7q99d6fgfgopk26m9999atg87q997q7qfgfgfgfgfgfgfgfgfgfg9999g8g8g8gzr3k2k2k2k2ijgzlmk27qfgk2gzn5k2lmijlmk2ijgzk2ijq8ijijgz997q99g8fg99fggzfggzfg'
    '99gzgz7q7qfg7qopgzgzgzgzatfg99gzfglmfgfgdwat7satg89qfg9q7qfgdwrsfgfg99rsij99rs9qgz9q9q7q7qdwdw9qfgrs99rsfg99q89qdwij7q99fgfgfgfg7sfg99khaafg'
    'g899kh99b4g8999999gzfg7q9999a5fgn6n6n6gzk2k2k2k2k2k2rsk2ijijijij7q7q7q7qk2k2lmlmlmlmlmg8lmk2k2k2k2ijijgzfgfgfgfgfgfgopfgfgfgfgfg7q7q7q7qgzgz'
    'gzgzgzgzgzg8gzgzgzgzgzfggzfg')


def _unpack(text):
    return [0] * 32 + [int(text[i:i + 2], 36) for i in range(0, len(text), 2)]


FONTS = {False: _unpack(_REGULAR), True: _unpack(_BOLD)}


def encode(text):
    return ' '.join(str(text).split()).encode('cp1252', 'replace')


def width(text, size, bold=False):
    table = FONTS[bold]
    return sum(table[b] for b in encode(text)) * size / 1000


def _rgb(color):
    return ' '.join(f'{int(color[i:i + 2], 16) / 255:.3f}' for i in (0, 2, 4))


def wrap(text, size, room, bold=False, most=3):
    """The text as at most `most` lines that fit into room points; the last ends with an ellipsis when it is cut."""
    out, line = [], ''
    words = ' '.join(str(text).split()).split(' ')
    while words:
        word = words.pop(0)
        trial = f'{line} {word}' if line else word
        if width(trial, size, bold) <= room:
            line = trial
            continue
        if line:
            out.append(line)
            line = ''
            words.insert(0, word)
        else:  # one long word: cut it where it no longer fits
            n = len(word)
            while n > 1 and width(word[:n], size, bold) > room:
                n -= 1
            out.append(word[:n])
            if word[n:]:
                words.insert(0, word[n:])
        if len(out) == most:
            last = out[-1]
            while last and width(last + '\u2026', size, bold) > room:
                last = last[:-1]
            out[-1] = last + '\u2026'
            return out
    return out + [line] if line or not out else out


def _png(png):
    """A PNG with a palette of 8 bits as an object of the file, as it is packed already."""
    import struct
    at, size, palette, data = 8, None, b'', b''
    while at < len(png):
        n, kind = struct.unpack('>I4s', png[at:at + 8])
        part, at = png[at + 8:at + 8 + n], at + 12 + n
        if kind == b'IHDR':
            size = struct.unpack('>IIBBBBB', part)
        elif kind == b'PLTE':
            palette = part
        elif kind == b'IDAT':
            data += part
    if size is None or size[2:] != (8, 3, 0, 0, 0):
        raise ValueError('The picture has to be a PNG with a palette.')
    return (b'<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace [/Indexed /DeviceRGB %d <%s>] /BitsPerComponent 8 /Filter /FlateDecode /DecodeParms << /Predictor 15 /Colors 1 /BitsPerComponent 8 /Columns %d >> /Length %d >>\nstream\n'
            % (size[0], size[1], len(palette) // 3 - 1, palette.hex().encode(), size[0], len(data)) + data + b'\nendstream')


class Report:
    """Pages with a title band on the first, a heading line on the others, and the page numbers. wide, high: their size in points."""
    wide, high = WIDTH, HEIGHT

    def __init__(self, title, subtitle, look, prepared='', logo=None):
        """logo: a PNG for the band of the first page, or None."""
        self.logo = logo
        self.title, self.subtitle, self.prepared = title, subtitle, prepared
        self.head, self.on_head = look['head'] or '3B4754', look['ink'] or 'FFFFFF'
        self.dark, self.on_dark = look['title'] or 'FFFFFF', look['title_ink'] or INK
        self.accent, self.band = look['line'] or '3B4754', look['band'] or 'F5F6F8'
        self.pages, self.outline = [], []  # outline: (text, page, y, level from 0)
        self.links, self.pictures = [], {}  # links: (page, x, y, width, height, page it goes to, y there); pictures: {name: PNG with a palette}
        self._page(first=True)

    # ---- drawing ------------------------------------------------------------------------
    def _page(self, first=False):
        self.ops = []
        self.pages.append(self.ops)
        if first:
            self.box(0, self.high - 74, self.wide, 74, self.dark)
            self.box(0, self.high - 77, self.wide, 3, self.accent)
            self.text(LEFT, self.high - 38, self.title, 20, True, self.on_dark)
            self.text(LEFT, self.high - 58, self.subtitle, 10, False, self.on_dark)
            if self.logo:
                import report_logo
                w, h = report_logo.fit(self.logo, 170, 42)
                x, y = self.wide - RIGHT - w - 8, self.high - 37 - h / 2
                self.box(x - 8, self.high - 63, w + 16, 52, 'FFFFFF')  # on white, whatever the colour of the band
                self.ops.append(f'q {w:.2f} 0 0 {h:.2f} {x:.2f} {y:.2f} cm /Logo Do Q')
            self.y = self.high - 98
        else:
            self.text(LEFT, self.high - 26, f'{self.title}  |  {self.subtitle}'[:150], 8, False, SOFT)
            self.box(LEFT, self.high - 32, self.wide - LEFT - RIGHT, .8, self.accent)
            self.y = self.high - 50

    def box(self, x, y, w, h, color):
        self.ops.append(f'{_rgb(color)} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f')

    def text(self, x, y, value, size=9, bold=False, color=INK, right=False):
        if right:
            x -= width(value, size, bold)
        raw = encode(value).replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)').decode('latin-1')
        self.ops.append(f'BT /F{2 if bold else 1} {size} Tf {_rgb(color)} rg {x:.2f} {y:.2f} Td ({raw}) Tj ET')

    def room(self, need):
        """Start a new page when fewer than need points are left. Returns whether it did."""
        if self.y - need < BOTTOM:
            self._page()
            return True
        return False

    # ---- blocks -------------------------------------------------------------------------
    def heading(self, text, note='', keep=100):
        self.room(keep)
        self.y -= 8
        self.outline.append((text, len(self.pages) - 1, self.y + 14, 0))
        self.text(LEFT, self.y, text, 12.5, True, self.head if self.head != 'FFFFFF' else INK)
        if note:
            self.text(self.wide - RIGHT, self.y, note, 8.5, False, SOFT, right=True)
        self.y -= 6
        self.box(LEFT, self.y, self.wide - LEFT - RIGHT, .6, LINE)
        self.y -= 12

    def lines(self, texts, size=9.5):
        for t in texts:
            for i, part in enumerate(wrap(t, size, self.wide - LEFT - RIGHT - 14, most=8)):
                self.room(size + 5)
                if not i:
                    self.box(LEFT + 1, self.y + 2, 3.5, 3.5, self.accent)
                self.text(LEFT + 12, self.y, part, size)
                self.y -= size + 4
        self.y -= 4

    def table(self, headers, rows, money=(), limits=None, size=7.6):
        """A table over the full width; headings are repeated on every page. Returns the rows written."""
        total = self.wide - LEFT - RIGHT
        shown = [[('' if v is None else str(v)) for v in r] + [''] * (len(headers) - len(r)) for r in rows]
        sample = shown[:200]
        want = [max(max((width(w, size, True) for w in str(h).split()), default=0),
                    min(max((width(r[i], size) for r in sample), default=0), (limits or {}).get(i, 150)), 22) + 8 for i, h in enumerate(headers)]
        scale = total / sum(want)
        cols = [w * scale for w in want] if scale < 1 else [w + (total - sum(want)) / len(want) for w in want]
        heads = [wrap(h, size, w - 7, True, 3) for h, w in zip(headers, cols)]
        tall = max(len(h) for h in heads) * (size + 2) + 7

        def head():
            self.box(LEFT, self.y - tall + 9, total, tall, self.head)
            x = LEFT
            for i, (h, w) in enumerate(zip(heads, cols)):
                for k, part in enumerate(h):
                    self.text(x + w - 4 if i in money else x + 4, self.y - k * (size + 2), part, size, True, self.on_head, right=i in money)
                x += w
            self.y -= tall
        self.room(tall + 30)
        head()
        for n, r in enumerate(shown):
            cells = [wrap(v, size, w - 7) for v, w in zip(r, cols)]
            high = max(len(c) for c in cells) * (size + 2) + 4
            if self.room(high + 2):
                head()
            if n % 2:
                self.box(LEFT, self.y - high + size + 2, total, high, self.band)
            x = LEFT
            for i, (c, w) in enumerate(zip(cells, cols)):
                for k, part in enumerate(c):
                    self.text(x + w - 4 if i in money else x + 4, self.y - k * (size + 2), part, size, False, 'B3261E' if i in money and part.startswith(('-', '(')) else INK, right=i in money)
                x += w
            self.y -= high
        self.y -= 8
        return len(shown)

    # ---- the file -----------------------------------------------------------------------
    def save(self, dest):
        stamp = datetime.now()
        foot = f'Project 17029 reconciliation  |  {stamp:%d %b %Y, %H:%M}' + (f'  |  {self.prepared}' if self.prepared else '')
        for n, ops in enumerate(self.pages, 1):
            self.ops = ops
            self.text(LEFT, 20, foot, 7.5, False, SOFT)
            self.text(self.wide - RIGHT, 20, f'{n} / {len(self.pages)}', 7.5, False, SOFT, right=True)
        objects = [b'', b'', b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
                   b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>']
        kids, picture = [], b''
        if self.logo:
            import report_logo
            w, h, colours = report_logo.pixels(self.logo)
            data = zlib.compress(colours, 9)
            objects.append(b'<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 /Length %d /Filter /FlateDecode >>\nstream\n' % (w, h, len(data)) + data + b'\nendstream')
            picture = b' /XObject << /Logo %d 0 R >>' % len(objects)
        held = [f'/Logo {len(objects)} 0 R'] if picture else []
        for name, png in self.pictures.items():
            objects.append(_png(png))
            held.append(f'/{name} {len(objects)} 0 R')
        picture = f" /XObject << {' '.join(held)} >>".encode() if held else b''
        first = len(objects) + 2  # the object of the first page: a page comes after what is on it
        for n, ops in enumerate(self.pages):
            data = zlib.compress('\n'.join(ops).encode('latin-1'), 9)
            objects.append(b'<< /Length %d /Filter /FlateDecode >>\nstream\n' % len(data) + data + b'\nendstream')
            goes = b''.join(b'<< /Type /Annot /Subtype /Link /Border [0 0 0] /Rect [%.1f %.1f %.1f %.1f] /Dest [%d 0 R /XYZ 0 %d 0] >> ' % (x, y, x + w, y + h, first + 2 * to, int(there)) for page, x, y, w, h, to, there in self.links if page == n)
            objects.append(b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 << /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >> >>%s >> /Contents %d 0 R%s >>'
                           % (self.wide, self.high, picture, len(objects), b' /Annots [' + goes + b']' if goes else b''))
            kids.append(len(objects))
        hold = lambda text: b'(' + encode(text).replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)') + b')'
        top = len(objects) + 1
        objects.append(b'')
        up, last, under = [], {}, {}  # the entry each one belongs to, the last one of each level so far, and the entries under each
        for i, entry in enumerate(self.outline):
            level = min(entry[3], len(last))
            last = {k: v for k, v in last.items() if k < level} | {level: i}
            up.append(last.get(level - 1, -1))
            under.setdefault(up[-1], []).append(i)
        for i, (text, page, y, _) in enumerate(self.outline):
            beside, mine = under[up[i]], under.get(i, [])
            at = beside.index(i)
            near = (b' /Prev %d 0 R' % (top + 1 + beside[at - 1]) if at else b'') + (b' /Next %d 0 R' % (top + 1 + beside[at + 1]) if at + 1 < len(beside) else b'')
            more = b' /First %d 0 R /Last %d 0 R /Count %d' % (top + 1 + mine[0], top + 1 + mine[-1], -len(mine)) if mine else b''
            objects.append(b'<< /Title ' + hold(text) + b' /Parent %d 0 R /Dest [%d 0 R /XYZ 0 %d 0]' % (top + 1 + up[i] if up[i] >= 0 else top, kids[page], int(y)) + near + more + b' >>')
        outer = under.get(-1, [])
        objects[top - 1] = b'<< /Type /Outlines /Count %d' % len(outer) + (b' /First %d 0 R /Last %d 0 R' % (top + 1 + outer[0], top + 1 + outer[-1]) if outer else b'') + b' >>'
        info = len(objects) + 1
        objects.append(b'<< /Title ' + hold(f'{self.title} {self.subtitle}') + b' /Producer (Project 17029) /CreationDate (D:' + stamp.strftime('%Y%m%d%H%M%S').encode() + b') >>')
        objects[0] = b'<< /Type /Catalog /Pages 2 0 R /Outlines %d 0 R >>' % top
        objects[1] = b'<< /Type /Pages /Count %d /Kids [' % len(kids) + b' '.join(b'%d 0 R' % k for k in kids) + b'] >>'
        out, at = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n'), []
        for n, body in enumerate(objects, 1):
            at.append(len(out))
            out += b'%d 0 obj\n' % n + body + b'\nendobj\n'
        start = len(out)
        out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1) + b''.join(b'%010d 00000 n \n' % x for x in at)
        out += b'trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, info, start)
        dest = Path(dest)
        try:
            dest.write_bytes(out)
        except PermissionError as exc:
            raise ValueError(f'{dest.name} cannot be replaced. If it is open in another program, close it and save again.') from exc
        return dest.name
