"""Finding the columns an upload needs, whatever else is in the file.

A file may have more columns than the app reads, in any order, and columns without a heading or with the same heading twice: they are ignored.
Only what is needed counts. It is found by its name, without regard to capitals and spaces; when a needed column is there twice nobody can say which
one is right, and the file is refused with its name. In a workbook the sheet is found by the headings on it; what it is called does not matter.
"""
import re

AMOUNT = re.compile('AED|Amount|Value')


def plain(value):
    return ' '.join(str(value if value is not None else '').replace('\ufeff', '').split()).casefold()


OLDER = {'remarks': 'final remarks'}  # as an earlier version named it


def places(row, needed, also=(), what='The file'):
    """{name: place} of the needed names in a row of headings, and of those in also that are there. None when a needed one is missing."""
    heads = [plain(x) for x in row]
    if 'final remarks' in map(plain, (*needed, *also)) and 'final remarks' not in heads:
        heads = [OLDER.get(h, h) for h in heads]
    if any(plain(k) not in heads for k in needed):
        return None
    out = {}
    for k in (*needed, *also):
        n = heads.count(plain(k))
        if n > 1 and (k in needed or AMOUNT.search(k)):
            raise ValueError(f'{what} has the column "{k}" twice. Keep the right one and load it again.')
        if n:
            out[k] = heads.index(plain(k))
    return out


def setup(book, label, row, what):
    """The sheet of a filled template that starts with its questions: the one with this label in column A of the row."""
    for ws in book.worksheets:
        if plain(ws.cell(row=row, column=1).value) == plain(label):
            return ws
    raise ValueError(f'Keep the Setup sheet {what} as it is in the downloaded template: "{label}" is missing in cell A{row}.')


def lacking(row, needed):
    heads = {plain(x) for x in row}
    return [k for k in needed if plain(k) not in heads]


def unread(row, at):
    """' Columns that were not read: Remark.' for the headings of a filled template that mean nothing to the app, or ''."""
    named = [str(x).strip() for i, x in enumerate(row) if plain(x) and i not in at.values()]
    return f' Columns that were not read: {", ".join(dict.fromkeys(named))}.' if named else ''


def sheet(book, needed, also=(), prefer=(), top=15):
    """(sheet, number of the row with the headings, places) of the sheet of an open workbook that has the needed columns.

    When several have them, the one with a name of prefer is taken, or the only one with rows below; else it is asked for one."""
    found, near = [], None
    for ws in book.worksheets:
        ws.reset_dimensions() if hasattr(ws, 'reset_dimensions') else None  # some programs write a wrong size
        for n, row in enumerate(ws.iter_rows(max_row=top, values_only=True), 1):
            lost = lacking(row, needed)
            if not lost:
                found.append((ws, n, places(row, needed, also, f'The sheet {ws.title}')))
                break
            if len(lost) < len(needed) and (near is None or len(lost) < len(near[1])):
                near = ws.title, lost
    if not found:
        some = lambda names: ', '.join(names)
        raise ValueError(f'The sheet {near[0]} lacks the column{"s" if len(near[1]) > 1 else ""} {some(near[1])}.' if near else f'No sheet has the columns {some(needed)}.')
    if len(found) > 1:
        chosen = [x for x in found if x[0].title in prefer]
        filled = chosen or [x for x in found if next(x[0].iter_rows(min_row=x[1] + 1, max_row=x[1] + 1, values_only=True), None)]
        if len(filled) != 1:
            raise ValueError(f'The sheets {", ".join(x[0].title for x in found)} have the same columns. Keep only the one to load.')
        found = filled
    return found[0]
