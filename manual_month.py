"""Exceptions of a month loaded from Excel, for when they cannot be generated or a draft needs correcting.

The template has a Setup sheet (subnominal, month, net OF movement) and an Exceptions sheet, empty or
filled from a draft: its lines, one line for each invoice CCD could not explain, and the references
that differ from OF. Loading it makes a run of the same form as a generated one, so the month is
checked against OF and released in the same place and by the same rules. The net OF movement comes
from the OF file when it is loaded; only without it is the typed amount used, and the run says so.

For a month already released the pool must keep agreeing with the OF closing balance, so lines can
only be added to it when they total 0.00.
"""
import json
import re
import shutil
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import accounts
import datastore
import engine as e
import generation as g
import headings
import inputs as line_store
import opening_workbook as ow
import originals
import pool
import report_style
import solutions

HEADERS = ('Document Number', 'Invoice Number', 'OF DOC', 'Currency', 'Entered Value', 'Accounted Value (AED)', 'Branch', 'OF GL Date',
           'Sale / Refund', 'Comment', 'Final remarks', 'Notes', 'Source file', 'Source line(s)')
SETUP = (('sub', 'Subnominal', 'One OF subnominal per workbook. Example: M164.'),
         ('period', 'Month', 'YYYY-MM, the accounting month of the lines.'),
         ('net', 'Net OF movement (AED)', 'Leave as it is when the OF file of the month is loaded: the app reads it from there. Otherwise enter the signed OF movement of the month.'))
BRANCHES = ('SLP', 'CCD', 'Exch docs-IT', 'Receivables', 'Manual invoice', 'Spreadsheet')
TIPS = ('Enter one row per exception. Accounted Value (AED) is signed and all rows must total the net OF movement of the month.',
        'Branch: ' + ', '.join(BRANCHES) + '. Leave it blank for any other line.',
        'Each row needs a Document Number, an Invoice Number or an OF DOC. A Receivables row without a document waits in Pending AR for its breakup.',
        'Sale / Refund: Sale, Refund, Others or blank. OF GL Date: MM/DD/YYYY or YYYY-MM-DD. Amounts are rounded to 2 decimals.')
TYPE = 'Manual upload'
WORKBOOK = 'workbook.xlsx'  # in the same folder: the workbook as it was uploaded
KIND = 'Exceptions of a month'
MANUAL = 'manual.json'  # in a run folder made here: who loaded which workbook, when and why
NOTE_COLUMNS = ('Comment', 'Final remarks', 'Notes')
LIMIT = 200_000


def _run_lines(folder, name, sub, period):
    path = datastore.run_file(folder, name)
    if not path.is_file():
        return
    with datastore.open_text(path, 'utf-8') as f:
        for line in f:
            row = json.loads(line)
            if row[:2] == [sub, period]:
                yield row


def _draft(home, run, sub, period):
    """(net, template rows, difference rows) of a scope of a draft; invoices without a CCD match are added as booked in OF."""
    if not re.fullmatch('[a-f0-9]{32}', run):
        raise ValueError('Generate the draft again first.')
    folder = datastore.area(home, 'exception-runs') / run
    if not (folder / 'summary.json').is_file():
        raise ValueError('This draft is no longer stored. Generate it again.')
    found = [r for r in json.loads((folder / 'summary.json').read_text(encoding='utf-8')) if r[:2] == [sub, period]]
    if not found:
        raise ValueError('This draft has no lines for the selected subnominal and month.')
    rows = []
    for r in _run_lines(folder, 'detail.jsonl', sub, period):
        rows.append((r[4], r[6], r[5], r[8], r[9], r[11], r[3], r[15], r[7] if r[7] in ('Sale', 'Refund', 'Others') else '', *(r[19:22] if len(r) > 21 else ('', '', '')), r[12], r[14]))
    invoices = {}
    if not any(r[2] == g.TAKEN_NOTE for r in _run_lines(folder, 'issues.jsonl', sub, period)):
        for r in _run_lines(folder, 'ccd-unmatched.jsonl', sub, period):
            one = invoices.setdefault((r[2], r[7]), [e.ZERO, e.ZERO, [], [], r[3], r[4], r[16]])
            one[0] += Decimal(r[8]); one[1] += Decimal(r[9])
            for i, value in ((2, r[5]), (3, r[6])):
                if value and value not in one[i]:
                    one[i].append(value)
    for (inv, ccy), (fc, aed, docs, dates, name, line, why) in invoices.items():
        rows.append(('', inv, ', '.join(docs), ccy, str(fc), str(aed), 'Receivables', ', '.join(dates), '', why, '', '', name, line))
    return found[0][5], rows, list(_run_lines(folder, 'differences.jsonl', sub, period))


def template(home, path, sub='', period='', run=''):
    """Save the template, empty or filled from a draft of the subnominal and month."""
    sub = e.normalize_sub(sub) if sub.strip() else ''
    period = e.period_key(period) if period.strip() else ''
    net, rows, gaps = _draft(home, run, sub, period) if run else ('', [], [])
    with closing(pool.db(home)) as c:
        listed = [r['text'] for r in accounts.remarks(c)]
    values = dict(sub=sub, period=period, net=net or '')
    with report_style.Book(path, 'Exceptions of a month', cover=False) as b:
        s, look = b.book.add_worksheet('Setup'), b.look
        band = dict(font_color='#' + look['title_ink'], bg_color='#' + look['title']) if b.coloured else {}
        head = dict(font_color='#' + look['ink'], bg_color='#' + look['head']) if b.coloured else {}
        entry = b.format(num_format='@', border=1, border_color='#B8C2D0', valign='vcenter', bold=True, **({'bg_color': '#' + look['band']} if b.coloured else {}))
        plain, wrap = b.format(valign='vcenter'), b.format(valign='vcenter', text_wrap=True)
        for col, width in enumerate((30, 24, 78)):
            s.set_column(col, col, width)
        s.set_landscape(); s.fit_to_pages(1, 0)
        s.set_row(0, 34); s.merge_range(0, 0, 0, 2, 'PROJECT 17029  |  EXCEPTIONS OF A MONTH', b.format(bold=True, font_size=15, valign='vcenter', indent=1, **band))
        s.set_row(2, 24)
        for col, text in enumerate(('Setup field', 'Value', 'Instructions')):
            s.write_string(2, col, text, b.format(bold=True, valign='vcenter', **head))
        for n, (key, label, tip) in enumerate(SETUP, 3):
            s.set_row(n, 34); s.write_string(n, 0, label, plain)
            if values[key]:
                s.write_string(n, 1, values[key], entry)
            else:
                s.write_blank(n, 1, None, entry)
            s.write_string(n, 2, tip, wrap)
        at = 7
        for tip in TIPS:
            s.set_row(at, 32); s.merge_range(at, 0, at, 2, tip, wrap); at += 1
        if run:
            total = sum((Decimal(r[5]) for r in rows), e.ZERO)
            left = Decimal(net) - total if net not in ('', None) else None
            for label, value in (('Lines in this workbook', len(rows)), ('Their total (AED)', total), ('Still to explain (AED)', left)):
                at += 1
                s.write_string(at, 0, label, plain)
                if value is not None:
                    s.write_number(at, 1, value, b.format(num_format='#,##0' if label == 'Lines in this workbook' else report_style.MONEY, bold=True, align='right'))
            s.write_string(at, 2, 'Correct, add or remove rows until nothing is left to explain. See the Differences sheet.' if left else 'The lines already agree with OF.', wrap)
        b.sheet('Exceptions', HEADERS, rows, (4, 5), widths=dict(enumerate((22, 24, 22, 11, 18, 24, 18, 18, 14, 32, 28, 28, 30, 18))), freeze=0,
                text=(0, 1, 2, 3, 6, 7, 8, 9, 10, 11, 12, 13))
        at = HEADERS.index('Final remarks')  # other texts stay possible: a month can bring remarks written before the list was kept
        b.book.get_worksheet_by_name('Exceptions').data_validation(1, at, len(rows) + 2000, at, dict(validate='list', source=f'=Lists!$A$2:$A${len(listed) + 1}', error_type='information', error_title='Final remarks',
                                                                   error_message='This text is not in the list of final remarks. An administrator can add it under Accounts & final remarks.'))
        b.sheet('Lists', ('Final remarks',), [(x,) for x in listed], listed=False)
        if gaps:
            b.sheet('Differences', g.BRIDGE, gaps, (6, 7, 8))
        s.activate()
    return path.name


def _text(cell, what):
    if cell is None:
        return ''
    if cell.data_type in ('f', 'e'):
        raise ValueError(f'{what}: enter plain values, not formulas.')
    return ow.text(cell.value)


def _read(path):
    """({sub, period, net}, parsed rows) of a filled template."""
    from openpyxl import load_workbook
    from zipfile import BadZipFile
    try:
        book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    except (BadZipFile, KeyError, OSError) as exc:
        raise ValueError('Choose the filled template (.xlsx).') from exc
    try:
        setup, q = headings.setup(book, SETUP[0][1], 4, 'of the month'), {}
        for n, (key, label, _) in enumerate(SETUP, 4):
            if headings.plain(setup[f'A{n}'].value) != headings.plain(label):
                raise ValueError('Keep the Setup labels of the template.')
            value = setup[f'B{n}'].value
            q[key] = value.strftime('%Y-%m') if key == 'period' and hasattr(value, 'strftime') else _text(setup[f'B{n}'], label)
        if not q['sub'] or not q['period']:
            raise ValueError('Complete Subnominal and Month in the Setup sheet.')
        q.update(sub=e.normalize_sub(q['sub']), period=e.period_key(q['period']), net=ow.opening_amount(q['net']) if q['net'] else None)
        sheet, top, at = headings.sheet(book, HEADERS[:7], HEADERS[7:], ('Exceptions',))
        read_ = [at.get(k) for k in HEADERS]  # other columns do not matter
        q['unread'] = headings.unread(next(sheet.iter_rows(min_row=top, max_row=top, values_only=True)), at)
        rows, problems = [], []
        for n, line in enumerate(sheet.iter_rows(min_row=top + 1), top + 1):
            cells = [line[i] if i is not None and i < len(line) else None for i in read_]
            if not any(c is not None and c.value is not None for c in cells):
                continue
            if len(rows) >= LIMIT:
                raise ValueError(f'Load at most {LIMIT:,} rows at a time.')
            try:
                rows.append(_row(n, [_text(c, 'The row') for c in cells]))
            except ValueError as exc:
                problems.append(f'Row {n}: {exc}')
                if len(problems) >= 10:
                    break
        if problems:
            raise ValueError('Nothing was loaded. ' + ' '.join(problems))
        return q, rows
    finally:
        book.close()


def _row(n, cells):
    doc, inv, ofdoc, ccy, fc, aed, branch, gl, tag, comment, remarks, notes, source, line = cells
    branch = next((b for b in BRANCHES if b.casefold() == branch.casefold()), branch) or 'Manual'
    tag = tag.title()
    if tag not in ('', 'Sale', 'Refund', 'Others'):
        raise ValueError('use Sale, Refund, Others or blank in Sale / Refund.')
    if branch.casefold() == 'exchange impact':
        raise ValueError('Exchange Impact lines are made by the app; use another branch.')
    if not (doc or inv or ofdoc):
        raise ValueError('enter a Document Number, an Invoice Number or an OF DOC.')
    if ccy and not re.fullmatch('[A-Za-z]{3}', ccy):
        raise ValueError('Currency must be blank or a three-letter code.')
    if any(len(x) > 2000 for x in (comment, remarks, notes)) or any(len(x) > 300 for x in (doc, inv, ofdoc, branch, gl, source, line)):
        raise ValueError('a text is too long (2,000 characters for the notes, 300 for the others).')
    amounts = {}
    for name, value in (('Entered Value', fc), ('Accounted Value (AED)', aed)):
        try:
            amounts[name] = ow.opening_amount(value) if value or name != 'Entered Value' else None
        except ValueError as exc:
            raise ValueError(f'{name}: {exc}.') from None
    return dict(n=n, doc=doc, inv=inv.upper(), ofdoc=ofdoc, ccy=ccy.upper(), fc=amounts['Entered Value'], aed=amounts['Accounted Value (AED)'],
                branch=branch, gl=gl, tag=tag, notes=(comment, remarks, notes), source=source, line=line)


def of_movement(home, sub, period):
    """(net AED, postings, file record) of a scope in the loaded OF file, or None when the month has no OF file."""
    with closing(e.db(home)) as c, line_store.open_lines(home) or nullcontext() as lines:
        found = g.inputs(c, 'OF', period, sub)
        if not found:
            return None
        if len(found) != 1:
            raise ValueError(f'Multiple official OF files apply to {period}; resolve the overlap in Input Centre.')
        path = g.archive(home, found[0], set())
        feed = lines.of_rows(path, period, sub) if lines else None
        net, count = e.ZERO, 0
        for _, r in e.rows(path, 'OF') if feed is None else feed:
            if r['Nominal'] == '17029' and r['Sub Nominal'].upper() == sub and g.month(r['Financial Period']) == period:
                net, count = net + e.money(r['Accounted Value']), count + 1
        return net, count, dict(found[0])


def _released(home, sub, period):
    with closing(pool.db(home)) as c:
        scope = c.execute('SELECT last,active FROM scope WHERE sub=?', (sub,)).fetchone()
    if scope and not scope['active']:
        raise ValueError('Inactive subnominal is read-only.')
    return bool(scope and period <= scope['last'])


def check_reason(reason):
    reason = str(reason).strip()
    if not 1 <= len(reason) <= 500:
        raise ValueError('Say why the lines are loaded by hand (1 to 500 characters).')
    return reason


def scope_of(path):
    """The subnominal and month a filled template is for (to check rights and take the lock)."""
    q, _ = _read(path)
    return q['sub'], q['period']


def load(home, path, reason, actor, say=lambda text: None):
    """Check a filled template. Makes a run to release, or, for a released month, describes the lines to add."""
    reason = check_reason(reason)
    sha = ow.digest(path)
    say('Reading ' + path.name)
    q, rows = _read(path)
    if ow.digest(path) != sha:
        raise ValueError('The workbook changed while it was read. Choose it again.')
    sub, period = q['sub'], q['period']
    total = sum((r['aed'] for r in rows), e.ZERO)
    if _released(home, sub, period):
        if total:
            raise ValueError(f'{sub} {period} is already released. Lines can be added to it only when they total 0.00, so the pool keeps agreeing with OF; these total {total:,.2f}.')
        if not rows:
            raise ValueError('The Exceptions sheet has no rows.')
        return dict(extra=True, sub=sub, period=period, rows=len(rows), sha=sha, unread=q['unread'])
    say(f'Reading the OF movement of {sub} {period}')
    of = of_movement(home, sub, period)
    issues = []
    if of:
        net, count, source = of
        if q['net'] is not None and q['net'] != net:
            raise ValueError(f'Setup has a net OF movement of {q["net"]:,.2f}, but the loaded OF file has {net:,.2f} for {sub} {period}. Leave the field blank to use the file.')
        basis = f'the OF file {source["name"]} ({count:,} postings)'
    else:
        if q['net'] is None:
            raise ValueError(f'No OF file is loaded for {period}. Enter the net OF movement in the Setup sheet, or load the OF file first.')
        net, count, basis = q['net'], 0, 'the amount typed in the workbook (no OF file is loaded)'
    delta = total - net
    note = f'{len(rows):,} lines loaded from {path.name} by {actor}. Net OF movement {net:,.2f} from {basis}. Reason: {reason}{"." if q["unread"] and reason[-1:] != "." else ""}{q["unread"]}'
    issues.append((sub, period, g.MANUAL_NOTE, path.name, note))
    if delta:
        issues.append((sub, period, 'OF_TIE_OUT', sub, f'Loaded lines minus net OF AED: {delta}.'))
    status = 'TIED TO OF (draft)' if not delta else 'VARIANCE REVIEW' if abs(delta) <= g.REVIEW_LIMIT else 'BLOCKED'
    summary = [[sub, period, status, count, len(rows), str(net), str(total), str(delta), 1 if delta else 0, g.PROFILE]]
    run = uuid4().hex
    folder = datastore.area(home, 'exception-runs') / run
    folder.mkdir(parents=True)
    detail = []
    with datastore.write_run(folder, 'detail.jsonl') as d:
        for r in rows:
            placeholder = r['branch'] == 'SLP' and r['doc'] == g.SLP_PLACEHOLDER
            row = [sub, period, g.SLP_PLACEHOLDER_TYPE if placeholder else TYPE, r['branch'], r['doc'], r['ofdoc'], r['inv'], r['tag'], r['ccy'], None if r['fc'] is None else str(r['fc']),
                   None, str(r['aed']), r['source'] or path.name, period, r['line'] or str(r['n']), r['gl'], '', None, '', *r['notes']]
            d.write(json.dumps(row, ensure_ascii=False) + '\n')
            if len(detail) < 200:
                detail.append(row[:len(g.DETAIL)])
    tally = solutions.Tally()
    with datastore.write_run(folder, 'issues.jsonl') as f:
        for issue in issues:
            tally.issue(issue)
            f.write(json.dumps(issue, ensure_ascii=False) + '\n')
    shutil.copyfile(path, folder / WORKBOOK)  # kept with the uploaded files when the month is released
    (folder / MANUAL).write_text(json.dumps(dict(name=path.name, sha=sha, reason=reason, actor=actor, at=datetime.now(timezone.utc).isoformat(timespec='seconds')), ensure_ascii=False), encoding='utf-8')
    (folder / 'summary.json').write_text(json.dumps(summary), encoding='utf-8')
    advice = tally.advice(summary)
    for entry in advice:
        entry['fixes'] = []
        if abs(delta) > g.REVIEW_LIMIT:
            entry['steps'] = ['Correct the rows in Excel until they total the net OF movement, then load the workbook again.']
    return dict(run=run, summary=summary, detail=detail, issues=[list(i) for i in issues], unmatched=[], unmatched_headers=g.UNMATCHED,
                differences=[], difference_headers=g.BRIDGE, advice=advice, treat=[], manual=path.name)


def add_lines(home, path, expected, reason, actor):
    """Add the lines of a workbook to a month already released; they must total 0.00."""
    if ow.digest(path) != expected:
        raise ValueError('The workbook changed after it was checked. Check it again.')
    q, rows = _read(path)
    reason = check_reason(reason)
    if not rows or sum((r['aed'] for r in rows), e.ZERO):
        raise ValueError('The lines must total 0.00.')
    if not _released(home, q['sub'], q['period']):
        raise ValueError('The month is not released yet. Check the workbook again.')
    with closing(pool.db(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        for r in rows:
            insert_row(c, q['sub'], q['period'], r, path.name, f'Added by upload: {reason}')
        originals.keep(c, home, path, KIND, f"{q['sub']} {q['period']}", actor)
        c.execute('INSERT INTO opening_history(sub,action,period,balance,reason,actor) VALUES(?,?,?,?,?,?)', (q['sub'], 'lines-added', q['period'], '0.00', f'{len(rows)} lines from {path.name}. {reason}'[:500], actor))
    return dict(added=len(rows), sub=q['sub'], period=q['period'])


def released(c, home, folder, sub, period, actor=''):
    """Within the release of a month: keep the workbook its lines came from, if they came from one."""
    if (folder / WORKBOOK).is_file() and (folder / MANUAL).is_file():
        name = json.loads((folder / MANUAL).read_text(encoding='utf-8')).get('name')
        originals.keep(c, home, folder / WORKBOOK, KIND, f'{sub} {period}', actor, name or '')


def insert_row(c, sub, period, r, name, why):
    pending = r['branch'] == 'Receivables' and not r['doc']
    ident = pool.insert(c, sub, period, r['branch'], r['doc'], r['ofdoc'], r['inv'], r['ccy'], r['fc'], r['aed'], r['source'] or name, r['line'] or r['n'],
                        'pending' if pending else 'open', 'Awaiting breakup' if pending else why, gl_date=r['gl'], tag=r['tag'])
    if any(r['notes']):
        c.execute('UPDATE item SET comment=?,remarks=?,notes=? WHERE id=?', (*r['notes'], ident))
    return ident
