"""Measure a workspace before moving it to shared storage (phase 0 of the architecture plan).

Run with the app closed, preferably on a copy of the data folder:
    Project_17029_Desktop.exe --measure "D:\\Copy of Project17029 data"
Every database is opened read-only. The report shows:
  - file and folder sizes, including -wal files and space not given back to Windows;
  - rows and bytes per table, indexes included, largest first;
  - exception pool lines per subnominal and state, which sizes the planned Parquet partitions;
  - the precision of every amount column, to confirm DECIMAL(38, 10) holds every value exactly.
A text report and a JSON copy are written into the measured folder.
"""
import json
import re
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import closed
import datastore

AMOUNT = re.compile(r'(amount|aed|fc|balance|residual|impact|unrepresented|tolerance|net|closing|charge|billed|base|rate|value)'
                    r'|.*_(aed|fc|amount|delta)', re.I)
NUMBER = re.compile(r'[+-]?([0-9]*)(?:\.([0-9]*))?')
FOLDERS = ('objects', 'lines', 'inputs', 'exception-runs', 'receivables-input', 'saved-reports', 'coord')
SCALE, DIGITS = 10, 38


def _size(path):
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _folder(path):
    total = count = 0
    if path.is_dir():
        for f in path.rglob('*'):
            if f.is_file() and not f.is_symlink():
                total += _size(f)
                count += 1
    return total, count


def _mb(n):
    return f'{n / 1048576:,.1f} MB'


def _tables(c):
    names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    owner = {r[0]: r[1] for r in c.execute("SELECT name,tbl_name FROM sqlite_master WHERE type IN ('table','index')")}
    sizes = {}
    try:
        for name, size in c.execute('SELECT name,SUM(pgsize) FROM dbstat GROUP BY name'):
            table = owner.get(name, name)
            sizes[table] = sizes.get(table, 0) + size
    except sqlite3.Error:
        sizes = None  # this SQLite build has no dbstat; rows are still counted
    out = []
    for name in names:
        rows = c.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        out.append(dict(table=name, rows=rows, bytes=None if sizes is None else sizes.get(name, 0)))
    out.sort(key=lambda r: (-(r['bytes'] or 0), -r['rows'], r['table']))
    page = c.execute('PRAGMA page_size').fetchone()[0]
    free = c.execute('PRAGMA freelist_count').fetchone()[0] * page
    return out, free, sizes is not None


def _precision(c):
    out = []
    for (table,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
        for col in c.execute(f'PRAGMA table_info("{table}")').fetchall():
            name = col[1]
            if not AMOUNT.fullmatch(name):
                continue
            stat = dict(table=table, column=name, values=0, numbers=0, max_scale=0, max_digits=0, over=0, other=0, examples=[])
            for (v,) in c.execute(f'SELECT "{name}" FROM "{table}" WHERE "{name}" IS NOT NULL AND "{name}"<>\'\''):
                stat['values'] += 1
                text = str(v).strip()
                m = NUMBER.fullmatch(text) if isinstance(v, (str, int)) else None
                if not m or not (m[1] or m[2]):
                    stat['other'] += 1
                    if len(stat['examples']) < 3:
                        stat['examples'].append(text[:30])
                    continue
                scale = len(m[2] or '')
                digits = max(1, len((m[1] or '').lstrip('0')) + scale)
                stat['numbers'] += 1
                stat['max_scale'] = max(stat['max_scale'], scale)
                stat['max_digits'] = max(stat['max_digits'], digits)
                if scale > SCALE or digits > DIGITS:
                    stat['over'] += 1
            if stat['values']:
                out.append(stat)
    return out


def run(folder):
    folder = Path(folder).resolve()
    if not datastore.is_workspace(folder):
        raise ValueError(f'No Project 17029 workspace found in {folder}.')
    started = time.monotonic()
    report = dict(folder=str(folder), measured=datetime.now().isoformat(timespec='seconds'), datasets={}, folders={})
    for name in FOLDERS:
        size, count = _folder(folder / name)
        report['folders'][name] = dict(bytes=size, files=count)
    for dataset in datastore.DATASETS:
        if not datastore.exists(folder, dataset):
            continue
        file = datastore.path(folder, dataset)
        entry = dict(file=file.name, bytes=_size(file), wal=_size(Path(str(file) + '-wal')))
        with closing(datastore.connect(folder, dataset, readonly=True)) as c:
            entry['tables'], entry['free_bytes'], entry['dbstat'] = _tables(c)
            entry['amounts'] = _precision(c)
            if dataset == 'pool' and c.execute("SELECT 1 FROM sqlite_master WHERE name='item'").fetchone():
                files, found = closed.by_sub(c), {r[0]: r[1:] for r in c.execute("SELECT sub,COUNT(*),SUM(state IN ('open','pending')),SUM(state='offset') FROM item GROUP BY sub")}
                entry['pool_by_sub'] = sorted((dict(sub=sub, lines=n + files.get(sub, (0,))[0], open=waiting, cleared=offset + files.get(sub, (0,))[0])
                                               for sub, (n, waiting, offset) in {**{sub: (0, 0, 0) for sub in files}, **found}.items()), key=lambda r: -r['lines'])
        report['datasets'][dataset] = entry
    report['seconds'] = round(time.monotonic() - started, 1)
    return report


def text(report):
    lines = [f'Project 17029 workspace measurement, {report["measured"]}', f'Folder: {report["folder"]}', '']
    lines.append('Files')
    for name, d in report['datasets'].items():
        lines.append(f'  {d["file"]}: {_mb(d["bytes"])}' + (f', write-ahead log {_mb(d["wal"])}' if d['wal'] else '')
                     + (f', {_mb(d["free_bytes"])} unused inside the file' if d['free_bytes'] else ''))
    for name, d in report['folders'].items():
        if d['files']:
            lines.append(f'  {name}\\: {_mb(d["bytes"])} in {d["files"]:,} files')
    for name, d in report['datasets'].items():
        lines += ['', f'{d["file"]}: tables, largest first' + ('' if d['dbstat'] else ' (sizes unavailable in this SQLite build)')]
        filled = [t for t in d['tables'] if t['rows']]
        for t in filled[:25]:
            size = '' if t['bytes'] is None else f'{_mb(t["bytes"]):>12}'
            lines.append(f'  {t["table"]:<28}{t["rows"]:>14,} rows {size}')
        if len(filled) > 25:
            lines.append(f'  ... and {len(filled) - 25} smaller tables')
        if len(filled) < len(d['tables']):
            lines.append(f'  {len(d["tables"]) - len(filled)} empty tables not shown')
    pool = report['datasets'].get('pool', {}).get('pool_by_sub')
    if pool:
        lines += ['', 'Exception pool lines per subnominal (open includes pending; cleared means reconciled)']
        for r in pool[:30]:
            lines.append(f'  {r["sub"]:<10}{r["lines"]:>12,} lines {r["open"] or 0:>12,} open {r["cleared"] or 0:>12,} cleared')
        if len(pool) > 30:
            lines.append(f'  ... and {len(pool) - 30} more subnominals')
    lines += ['', f'Amount precision (the plan stores amounts as DECIMAL({DIGITS}, {SCALE}))']
    worst = []
    for d in report['datasets'].values():
        for a in d['amounts']:
            flag = ' TOO PRECISE' if a['over'] else ''
            other = f', {a["other"]:,} not numbers (e.g. {", ".join(a["examples"])})' if a['other'] else ''
            lines.append(f'  {a["table"]}.{a["column"]}: {a["numbers"]:,} values, up to {a["max_scale"]} decimals and '
                         f'{a["max_digits"]} digits{other}{flag}')
            if a['over']:
                worst.append(f'{a["table"]}.{a["column"]}')
    lines += ['', 'Verdict: ' + (f'{len(worst)} column(s) exceed DECIMAL({DIGITS}, {SCALE}): {", ".join(worst)}. Keep the source text for these.'
                                 if worst else f'every amount fits DECIMAL({DIGITS}, {SCALE}) exactly.')]
    lines.append(f'Measured in {report["seconds"]} s. All databases were opened read-only.')
    return '\n'.join(lines)


def cli(folder):
    """Entry point for desktop.py --measure. Shows the result even in the windowed EXE."""
    passed = False
    try:
        report = run(folder)
        body = text(report)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        out = Path(report['folder']) / f'17029-measure-{stamp}.txt'
        out.write_text(body + '\n', encoding='utf-8')
        out.with_suffix('.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
        message = body if len(body) < 3000 else body[:3000] + f'\n...\nFull report: {out}'
        passed = True
    except (OSError, ValueError, sqlite3.Error) as exc:
        body = message = f'Project 17029 measurement could not run: {exc}'
    if sys.stdout:
        print(body)
    if sys.platform == 'win32' and getattr(sys, 'frozen', False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, 'Project 17029 measurement', 0x40 if passed else 0x10)
    return 0 if passed else 1
