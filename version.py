"""The version of the app: year, month and a number in that month. build_windows.py puts it, with the list of improvements, into the EXE, where
Windows shows it under Properties > Details and where of() reads it again: an administrator who publishes a new EXE (updates.py) need not type it.
"""
import re
import sys
from functools import lru_cache
from pathlib import Path

NUMBER = '2026.12.12'
PRODUCT = 'Project 17029'
NOTES = (
    'Suggested matches in Manual Reco: documents that net to 0.00 or within your tolerance, also a Sale against a Refund, to accept one by one or many at once',
    'Manual Reco: choose the columns of the list, and filter by any part of a text',
    'Review comment: one of five fixed comments for every open line, which follows from its final remark; the Dashboard shows them, and each opens to its final remarks',
    'Two more columns for each line: Additional comments and Additional notes',
    'Share a tag with the other subnominals of a document, for example that the entry is taken; they see it in a column of its own',
    'An option for administrators: final remarks for sales and refunds of the subsequent month follow from the next month tag',
    'A new final remark in an uploaded list can be added to the list of final remarks at once',
)
LOOK = 16 * 1024 * 1024  # the start of an EXE, where its resources are; what is packed into it comes after them


def parse(text):
    """A version as numbers that can be compared. Raises ValueError for something else."""
    text = str(text or '').strip()
    if not re.fullmatch(r'\d{1,4}(\.\d{1,4}){1,3}', text):
        raise ValueError(f'"{text[:40]}" is not a version. It is numbers with points, for example 2026.12.1.')
    return tuple(int(x) for x in text.split('.'))


def newer(one, other):
    return parse(one) > parse(other)


def _text(data, name):
    """The text of this name in the version resource of a program: name, padding to four bytes, value, each in UTF-16 and ended by a zero."""
    key = name.encode('utf-16-le') + b'\0\0'
    at = data.find(key)
    if at < 0:
        return ''
    at += len(key)
    while data[at:at + 2] == b'\0\0' and at < len(data):
        at += 2
    end = at
    while end < len(data) and data[end:end + 2] not in (b'\0\0', b''):
        end += 2
    return data[at:end].decode('utf-16-le', 'replace')


def of(path):
    """dict(product, version, notes) of a program file, with '' where it says nothing."""
    with open(path, 'rb') as f:
        data = f.read(LOOK)
    return dict(product=_text(data, 'ProductName'), version=_text(data, 'ProductVersion').strip(), notes=[x.strip() for x in _text(data, 'Comments').splitlines() if x.strip()])


@lru_cache(maxsize=1)
def current():
    """The version that runs: what the EXE says, or NUMBER when the app runs from its source."""
    if getattr(sys, 'frozen', False):
        try:
            said = of(sys.executable)['version']
            parse(said)
            return said
        except (OSError, ValueError):
            pass
    return NUMBER


def resource():
    """The version file PyInstaller takes (--version-file)."""
    four = (*parse(NUMBER), 0, 0)[:4]
    words = {'CompanyName': PRODUCT, 'FileDescription': PRODUCT + ' reconciliation', 'FileVersion': NUMBER, 'InternalName': 'Project_17029_Desktop', 'OriginalFilename': 'Project_17029_Desktop.exe',
             'ProductName': PRODUCT, 'ProductVersion': NUMBER, 'Comments': '\n'.join(NOTES)}
    return (f"VSVersionInfo(ffi=FixedFileInfo(filevers={four}, prodvers={four}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),\n"
            f" kids=[StringFileInfo([StringTable('040904B0', [{', '.join(f'StringStruct({k!r}, {v!r})' for k, v in words.items())}])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n")


def write_resource(path):
    Path(path).write_text(resource(), encoding='utf-8')
    return path
