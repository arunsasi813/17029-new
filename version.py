"""The version of the app: year, month and a number in that month. build_windows.py puts it, with the list of improvements, into the EXE, where
Windows shows it under Properties > Details and where of() reads it again: an administrator who publishes a new EXE (updates.py) need not type it.
"""
import re
import sys
from functools import lru_cache
from pathlib import Path

NUMBER = '2026.12.13'
PRODUCT = 'Project 17029'
NOTES = (
    'Lines of an entry are kept for its posting: the reconciliation and the suggested matches leave them alone',
    'Click an entry to see the exception lines behind it, what OF posted for each reconciliation code, and what is open now',
    'Exchange is posted by currency, with a reconciliation code of currency, day and subnominal, such as USD122926692',
    'Allocation: the subnominal that receives a transfer keeps its own lines for it. An exact amount needs no action; otherwise tick the lines and split off a difference',
    'Each of these can be switched on or off under Entries > Options',
    '"Reviewed and cleared in" and a month can be entered in every drop-down of final remarks',
    'Comments by Common Line ID: a template with one row for all lines of a document',
    'New themes without the metal ones, four page styles for any theme, and a choice of motion',
    'Document 360 in advance: the files are sorted by subnominal, without making them again',
    'Financial years are no longer closed: a workspace simply goes on',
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
