"""The user manual: one text, USER_MANUAL.md, shown in the app (guide_ui.js), behind the i of every screen, and as a PDF.

The text is Markdown of a simple kind: '# chapter', '## Title {#name}', '### heading', numbered and plain lists, tables, '> note', '![what it shows](picture)',
**bold**, `code` and [text](#name). A section whose name is the one of a page (page-name in index.html) is the guide of that screen; it can name several.
'administrators' beside the names marks a section for administrators. The pictures are guide/*.png.
"""
import base64
import re
from functools import lru_cache
from pathlib import Path

import pdf

HERE = Path(__file__).parent
FILE, PICTURES = HERE / 'USER_MANUAL.md', HERE / 'guide'
TITLE = 'User manual'
_INLINE = re.compile(r'\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(#([a-z0-9-]+)\)')


def runs(text):
    """Text as pieces [style, text, where it leads]: style '' plain, b bold, c code, a link."""
    out, at = [], 0
    for m in _INLINE.finditer(text):
        if m.start() > at:
            out.append(['', text[at:m.start()]])
        out.append(['b', m[1]] if m[1] else ['c', m[2]] if m[2] else ['a', m[3], m[4]])
        at = m.end()
    if at < len(text):
        out.append(['', text[at:]])
    return out


def parse(text):
    """[dict(title, sections: [dict(ids, title, admin, blocks)])]. A block is dict(t: p, h, ol, ul, table, note or img, with x, items, head and rows, or name)."""
    chapters, blocks, kind = [], None, ''
    for n, line in enumerate(text.splitlines(), 1):
        line = line.rstrip()
        m = re.match(r'(#{1,3}) (.+?)(?: \{#([a-z0-9 -]+)\})?$', line)
        if m:
            kind = ''
            if m[1] == '#':
                chapters.append(dict(title=m[2], sections=[]))
            elif m[1] == '##':
                names = (m[3] or '').split()
                if not names:
                    raise ValueError(f'Line {n}: the section has no name.')
                blocks = []
                chapters[-1]['sections'].append(dict(ids=[x for x in names if x != 'administrators'], title=m[2], admin='administrators' in names, blocks=blocks))
            else:
                blocks.append(dict(t='h', x=m[2]))
            continue
        if not line:
            kind = ''
            continue
        for now, pattern in (('ol', r'\d+\. (.+)'), ('ul', r'- (.+)'), ('note', r'> (.+)'), ('img', r'!\[(.*?)\]\(([a-z0-9-]+)\)$'), ('table', r'\|(.+)\|$'), ('p', r'(.+)')):
            m = re.match(pattern, line)
            if m:
                break
        if now == 'img':
            blocks.append(dict(t='img', x=m[1], name=m[2]))
        elif now == 'table':
            cells = [x.strip() for x in m[1].split('|')]
            if kind != 'table':
                blocks.append(dict(t='table', head=[runs(x) for x in cells], rows=[]))
            elif not set(''.join(cells)) <= set('-: '):
                blocks[-1]['rows'].append([runs(x) for x in cells])
        elif now in ('ol', 'ul'):
            if kind != now:
                blocks.append(dict(t=now, items=[]))
            blocks[-1]['items'].append(runs(m[1]))
        elif kind == now:
            blocks[-1]['x'] += [['', ' '], *runs(m[1])]
        else:
            blocks.append(dict(t=now, x=runs(m[1])))
        kind = now
    return chapters


@lru_cache(1)
def book():
    return parse(FILE.read_text(encoding='utf-8'))


def picture(name):
    path = PICTURES / f'{name}.png'
    if not re.fullmatch(r'[a-z0-9-]+', str(name or '')) or not path.is_file():
        raise ValueError('This picture is not there.')
    return path.read_bytes()


# ---- as a PDF ----------------------------------------------------------------------------------------

class _Manual(pdf.Report):
    wide, high = pdf.HEIGHT, pdf.WIDTH  # A4 upright
    SIZE = 9.6
    FACES = {'': (False, 1), 'b': (True, 2), 'a': (False, 1), 'c': (False, 3)}

    def __init__(self, *args):
        self.places = {}  # name of a section -> (page, y)
        self.goes = []    # links to sections: (page, x, y, width, height, name)
        super().__init__(*args)

    def measure(self, text, size, style):
        return len(pdf.encode(text)) * .6 * size * .94 if style == 'c' else pdf.width(text, size, style == 'b') + (size * .278 if text == ' ' else 0)

    def piece(self, x, y, text, size, style, color):
        raw = text.encode('cp1252', 'replace').replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)').decode('latin-1')
        self.ops.append(f'BT /F{self.FACES[style][1]} {size * (.94 if style == "c" else 1):.2f} Tf {pdf._rgb(color)} rg {x:.2f} {y:.2f} Td ({raw}) Tj ET')

    def laid(self, pieces, room, size):
        """Pieces of text as lines that fit: [[(x, text, style, where it leads)]]."""
        lines, x = [[]], 0
        for style, text, *to in pieces:
            for word in re.findall(r'\s+|\S+', text):
                if word.isspace():
                    if lines[-1]:
                        lines[-1].append((x, ' ', style, ''))
                        x += size * .278
                    continue
                w = self.measure(word, size, style)
                if x + w > room and lines[-1] and any(t != ' ' for _, t, _, _ in lines[-1]):
                    # a word made of several pieces, such as a bold one with a comma, stays together
                    tail = []
                    while lines[-1] and lines[-1][-1][1] != ' ':
                        tail.insert(0, lines[-1].pop())
                    if not lines[-1]:
                        lines[-1], tail = tail, []
                    lines.append([])
                    x = 0
                    for _, t, s, k in tail:
                        lines[-1].append((x, t, s, k))
                        x += self.measure(t, size, s)
                lines[-1].append((x, word, style, to[0] if to else ''))
                x += w
        return lines

    def draw(self, lines, x, y, size, color=pdf.INK, lead=1.38):
        for n, line in enumerate(lines):
            at = y - n * size * lead
            for dx, text, style, to in line:
                if text == ' ':
                    continue
                if style == 'c':
                    self.box(x + dx - 1, at - size * .22, self.measure(text, size, style) + 2, size * 1.02, 'EEF0F4')
                self.piece(x + dx, at, text, size, style, self.link if to else color)
                if to:
                    self.goes.append((len(self.pages) - 1, x + dx, at - 2, self.measure(text, size, style), size + 2, to))

    def flow(self, pieces, indent=0, size=SIZE, mark='', after=5.5, color=pdf.INK):
        """A paragraph, or an item of a list with its mark. It goes on over the end of a page."""
        x, room = pdf.LEFT + indent, self.wide - pdf.LEFT - pdf.RIGHT - indent
        lines, step = self.laid(pieces, room, size), size * 1.38
        for n, line in enumerate(lines):
            self.room(step * (2 if not n and len(lines) > 1 else 1))
            if not n and mark:
                self.text(x - 6, self.y, mark, size, mark != '\u2022', self.link if mark != '\u2022' else pdf.SOFT, right=True)
            self.draw([line], x, self.y, size, color)
            self.y -= step
        self.y -= after

    def grid(self, head, rows, size=8.8):
        total, pad = self.wide - pdf.LEFT - pdf.RIGHT, 5
        text = lambda cell: ''.join(x[1] for x in cell)
        want = [max([self.measure(text(head[i]), size, 'b'), *(min(self.measure(text(r[i]), size, 'b' if r[i] and r[i][0][0] == 'b' else ''), total * .62) for r in rows)]) + 2 * pad + 2 for i in range(len(head))]
        if sum(want) > total:  # the last columns hold the sentences
            first = min(want[0], total * .36)
            rest = sum(want[1:])
            want = [first, *(w * (total - first) / rest for w in want[1:])]
        else:
            want[-1] += total - sum(want)

        def line(cells, top=False, band=False):
            laid = [self.laid([['b', x[1], *x[2:]] for x in c] if top else c, w - 2 * pad, size) for c, w in zip(cells, want)]
            tall = max(len(c) for c in laid) * size * 1.32 + 6
            if self.room(tall) and not top:
                line(head, True)
            if top or band:
                self.box(pdf.LEFT, self.y - tall + size + 1, total, tall, self.head if top else self.band)
            x = pdf.LEFT
            for c, w in zip(laid, want):
                self.draw(c, x + pad, self.y - 1, size, self.on_head if top else pdf.INK, 1.32)
                x += w
            self.y -= tall
        self.room(70)
        line(head, True)
        for n, r in enumerate(rows):
            line(r, band=n % 2 == 1)
        self.y -= 9

    def note(self, pieces):
        size = self.SIZE
        lines = self.laid(pieces, self.wide - pdf.LEFT - pdf.RIGHT - 26, size)
        tall = len(lines) * size * 1.38 + 11
        self.room(tall + 10)
        self.y -= 4
        self.box(pdf.LEFT, self.y - tall + size + 4, self.wide - pdf.LEFT - pdf.RIGHT, tall, 'FFF4D9')
        self.box(pdf.LEFT, self.y - tall + size + 4, 3, tall, 'C98A12')
        self.draw(lines, pdf.LEFT + 14, self.y - 2, size)
        self.y -= tall + 7

    def image(self, name, caption):
        import report_logo
        data = picture(name)
        w, h = report_logo.size(data)
        wide = (self.wide - pdf.LEFT - pdf.RIGHT) * .84
        tall = wide * h / w
        self.room(tall + 26)
        key = 'P' + name.replace('-', '')
        self.pictures[key] = data
        self.box(pdf.LEFT - .6, self.y + 6.4 - tall - .6, wide + 1.2, tall + 1.2, pdf.LINE)
        self.ops.append(f'q {wide:.2f} 0 0 {tall:.2f} {pdf.LEFT:.2f} {self.y + 6.4 - tall:.2f} cm /{key} Do Q')
        self.y -= tall + 7
        self.text(pdf.LEFT, self.y, caption, 8, False, pdf.SOFT)
        self.y -= 16

    def title_line(self, text, size, level, names=(), rule=False):
        self.outline.append((text, len(self.pages) - 1, self.y + size + 6, level))
        for name in names:
            self.places[name] = (len(self.pages) - 1, self.y + size + 6)
        self.text(pdf.LEFT, self.y, text, size, True, self.link)
        self.y -= 6
        if rule:
            self.box(pdf.LEFT, self.y, self.wide - pdf.LEFT - pdf.RIGHT, .7, pdf.LINE)
        self.y -= 15


def _made(found, look, subtitle, app, logo, numbers):
    """The PDF with the page numbers of its contents as given. Returns it with the numbers they really have."""
    r = _Manual(TITLE, subtitle, look, '', logo)
    r.app = app
    r.link = next((c for c in (look['line'], look['head'], '2F4A7D') if c and _dark(c)), '2F4A7D')
    r.y -= 4
    r.text(pdf.LEFT, r.y, 'Contents', 15, True, r.link)
    r.y -= 20
    top, half, tall = r.y, (r.wide - pdf.LEFT - pdf.RIGHT - 26) / 2, sum(20 + 14 * len(c['sections']) for c in found)
    x = pdf.LEFT
    for chapter in found:  # two columns, each chapter whole
        if x == pdf.LEFT and top - r.y + (10 + 7 * len(chapter['sections'])) > tall / 2:
            x, r.y = pdf.LEFT + half + 26, top
        r.text(x, r.y, chapter['title'], 10.5, True)
        r.y -= 15
        for s in chapter['sections']:
            r.text(x + 10, r.y, s['title'], 9.6, False, r.link)
            r.text(x + half, r.y, str(numbers.get(s['ids'][0], '')), 9.6, False, pdf.SOFT, right=True)
            r.goes.append((len(r.pages) - 1, x + 10, r.y - 3, half - 10, 13, s['ids'][0]))
            r.y -= 14
        r.y -= 7
    for chapter in found:
        r._page()
        r.y -= 12
        r.title_line(chapter['title'], 19, 0)
        r.y -= 6
        for n, s in enumerate(chapter['sections']):
            if r.y < r.high * .3 or n and s['blocks'] and s['blocks'][0]['t'] == 'img' and r.y < r.high * .62:
                r._page()
            elif n:
                r.y -= 12
            r.title_line(s['title'] + (' (administrators)' if s['admin'] else ''), 14, 1, s['ids'], True)
            for b in s['blocks']:
                if b['t'] == 'p':
                    r.flow(b['x'])
                elif b['t'] == 'h':
                    r.room(58)
                    r.y -= 4
                    r.text(pdf.LEFT, r.y, b['x'], 11, True)
                    r.y -= 15.5
                elif b['t'] in ('ol', 'ul'):
                    for i, x in enumerate(b['items'], 1):
                        r.flow(x, 20, mark=f'{i}.' if b['t'] == 'ol' else '\u2022', after=2)
                    r.y -= 4
                elif b['t'] == 'table':
                    r.grid(b['head'], b['rows'])
                elif b['t'] == 'note':
                    r.note(b['x'])
                elif (PICTURES / f"{b['name']}.png").is_file():
                    r.image(b['name'], b['x'])
    r.links = [(page, x, y, w, h, *r.places[to]) for page, x, y, w, h, to in r.goes if to in r.places]
    return r, {name: page + 1 for name, (page, _) in r.places.items()}


def _dark(color):
    return sum(int(color[i:i + 2], 16) * f for i, f in ((0, .3), (2, .59), (4, .11))) < 130


def save(home, dest):
    """The whole manual as a PDF in the colours of the reports."""
    import look as naming
    import report_style
    import version
    app = naming.current(home)['title']
    args = (book(), report_style.STYLES[report_style.current()], f'{app}   |   Version {version.current()}', app, report_style.logo())
    _, numbers = _made(*args, {})
    return _made(*args, numbers)[0].save(dest)  # the contents take the same room with and without their numbers


def _save(b, q, perms, allowed):
    dest = b._dialog(save=True, filename='17029_User_Manual.pdf')
    if not dest:
        return None
    dest = Path(dest)
    dest = dest if dest.suffix.lower() == '.pdf' else dest.with_name(dest.name + '.pdf')
    return b._start(save, b._data, dest)


OPS = {
    'guide-read': lambda b, q, perms, allowed: dict(title=TITLE, chapters=book()),
    'guide-picture': lambda b, q, perms, allowed: dict(url='data:image/png;base64,' + base64.b64encode(picture(q.get('name'))).decode()),
    'guide-save': _save,
}
