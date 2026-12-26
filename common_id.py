"""The Common Line ID: one ID for all lines of a document that are of the same kind, in every month.

    S2858123456   the Sale lines of document 2858123456
    R2858123456   its Refund lines
    O2858123456   all its other lines: receivables, spreadsheet, exchange, manual

A Line ID names one line. When the months are generated a document can have several lines of a kind, and what is written about it is meant for
all of them. The ID is worked out from the line, not stored, so every line has it, also those of earlier months and in the files of the
Offset Pool. A ticket is the same with and without its airline code. A line without a document has none.
"""
import re

NAME = 'Common Line ID'
KINDS = {'S': 'Sale', 'R': 'Refund', 'O': 'Others'}


def of(tag, doc):
    """The ID of a line."""
    doc = str(doc or '')
    plain = doc.replace('-', '')
    if not doc:
        return ''
    return {'Sale': 'S', 'Refund': 'R'}.get(tag, 'O') + (plain[3:] if re.fullmatch('[0-9]{13}', plain) else doc)


def sql(at=''):
    """of() as SQL, for SQLite and for the line files. at: the alias of the table, with its dot."""
    doc, tag = at + 'doc', at + 'tag'
    plain = f"replace({doc},'-','')"
    return (f"CASE WHEN coalesce({doc},'')='' THEN '' ELSE CASE {tag} WHEN 'Sale' THEN 'S' WHEN 'Refund' THEN 'R' ELSE 'O' END || "
            f"CASE WHEN length({plain})=13 AND ltrim({plain},'0123456789')='' THEN substr({plain},4) ELSE {doc} END END")


def parse(text):
    """(S, R or O, document) of a typed ID, or None when the text is something else. The document can have the wildcards % and *.
    Also taken: S&2858123456, S 2858123456 and an airline code in front of the ticket."""
    m = re.fullmatch(r'\s*([SRO])(?:\s*&\s*(\S.*?)|[\s-]*([0-9%*-]{4,}))\s*', str(text or ''), re.I)
    if not m:
        return None
    doc = m[2] or m[3]
    plain = doc.replace('-', '')
    return m[1].upper(), plain[3:] if re.fullmatch('[0-9]{13}', plain) else doc


def kind(letter, at=''):
    """SQL for the lines of a kind."""
    tag = at + 'tag'
    return f"coalesce({tag},'') NOT IN ('Sale','Refund')" if letter == 'O' else f"{tag}='{KINDS[letter]}'"
