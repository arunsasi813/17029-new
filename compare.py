"""Phase 2 gate: generate the same scopes through the SQLite route and the Parquet route, and compare.

    Project_17029_Desktop.exe --compare-generation "D:\\Project17029 data" --subs M692,M164 --periods 2026-10

The workspace is not changed. Its inputs database is copied to a temporary folder, Parquet files are
written there, and the originals in objects\\ are only read. Both routes run the same batch logic
in the same order. The Parquet route runs first, then again on its saved files, then the SQLite
route. CCD lines are read from the workspace's ccd table on both routes.

Every summary, detail, issue and unmatched CCD row is compared as the text written to the run
files, in order. AED totals are compared per scope. A text report and a JSON copy are saved in
the workspace folder.
"""
import json
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import compact
import datastore
import engine as e
import generation as g
import inputs

PARTS = (('summary', 'summary'), ('detail', 'detail rows'), ('issues', 'issues'), ('unmatched', 'unmatched CCD rows'))
SHOW = 3


def _text(row):
    return json.dumps([str(v) if isinstance(v, Decimal) else v for v in row], ensure_ascii=False)


def generate(dbhome, home, selection, lines, allow_missing_slp_doc=False):
    """Run generation for every scope, collecting rows as the run files would hold them."""
    out = {}; claimed = set(); started = time.monotonic()
    with closing(e.db(dbhome)) as c, c:
        for sub, period in selection:
            rows = {'detail': [], 'issues': [], 'unmatched': []}
            summary = g.generate(c, home, sub, period, g.PROFILE, lambda r: rows['detail'].append(_text(r)),
                                 lambda r: rows['issues'].append(_text(r)), claimed, lambda r: rows['unmatched'].append(_text(r)),
                                 allow_missing_slp_doc=allow_missing_slp_doc, lines=lines)
            rows['summary'] = [_text(summary)]
            out[f'{sub} {period}'] = rows
    return out, time.monotonic() - started


def _aed(rows):
    total = Decimal(0)
    for line in rows:
        value = json.loads(line)[11]
        total += Decimal(value) if value not in (None, '') else 0
    return total


def diff(sqlite_run, parquet_run):
    """Per scope: matching flag, counts, AED totals and the first differences."""
    result = []
    for scope in sqlite_run:
        a, b = sqlite_run[scope], parquet_run.get(scope, {})
        entry = dict(scope=scope, status=json.loads(a['summary'][0])[2], match=True, differences=[],
                     detail_rows=len(a['detail']), aed_sqlite=str(_aed(a['detail'])), aed_parquet=str(_aed(b.get('detail', []))))
        for key, label in PARTS:
            left, right = a[key], b.get(key, [])
            if left == right:
                continue
            entry['match'] = False
            shown = 0
            for i in range(max(len(left), len(right))):
                x = left[i] if i < len(left) else None
                y = right[i] if i < len(right) else None
                if x != y:
                    entry['differences'].append(dict(part=label, row=i + 1, sqlite=x, parquet=y))
                    shown += 1
                    if shown == SHOW:
                        break
            if len(left) != len(right):
                entry['differences'].append(dict(part=label, row=None, sqlite=f'{len(left)} rows', parquet=f'{len(right)} rows'))
        entry['aed_equal'] = entry['aed_sqlite'] == entry['aed_parquet']
        entry['match'] = entry['match'] and entry['aed_equal']
        result.append(entry)
    return result


def run(folder, subs, periods, allow_missing_slp_doc=False):
    folder = Path(folder).resolve()
    if not datastore.exists(folder, 'inputs'):
        raise ValueError(f'No Project 17029 inputs database ({datastore.path(folder, "inputs").name}) in {folder}.')
    if compact.needed(folder):
        raise ValueError('This data folder is in the format of an older version. Open it once in this version of the app, then compare.')
    selection = g.scopes(subs, periods)
    report = dict(folder=str(folder), compared=datetime.now().isoformat(timespec='seconds'),
                  scopes=[f'{s} {p}' for s, p in selection], allow_missing_slp_doc=allow_missing_slp_doc)
    with TemporaryDirectory(prefix='17029-compare-') as tmp:
        tmp = Path(tmp); copy = tmp / 'db'; copy.mkdir()
        datastore.snapshot(folder, 'inputs', datastore.path(copy, 'inputs'))
        with closing(datastore.connect(copy, 'inputs', readonly=True)) as c:
            names = {r['sha']: f"{r['role']} {r['coverage']} {r['name']}" for r in c.execute('SELECT sha,role,coverage,name FROM files')}
        with inputs.Lines(folder, store=tmp / 'inputs') as lines:
            parquet, first = generate(copy, folder, selection, lines, allow_missing_slp_doc)
            used = {}
            for role, sha, what, detail in lines.events:  # how each file was first used
                used.setdefault((role, sha), dict(file=names.get(sha, sha[:12]), role=role, what=what, detail=detail))
            report['files'] = list(used.values())
        with inputs.Lines(folder, store=tmp / 'inputs') as lines:
            again, second = generate(copy, folder, selection, lines, allow_missing_slp_doc)
        sqlite_run, legacy = generate(copy, folder, selection, None, allow_missing_slp_doc)
    report['seconds'] = dict(sqlite=round(legacy, 1), parquet_first=round(first, 1), parquet_again=round(second, 1))
    report['scopes_detail'] = diff(sqlite_run, parquet)
    report['repeat_identical'] = again == parquet
    report['identical'] = all(s['match'] for s in report['scopes_detail']) and report['repeat_identical']
    return report


def text(report):
    lines = [f'Project 17029 generation comparison, {report["compared"]}', f'Folder: {report["folder"]}',
             'Routes: SQLite (original files) against Parquet (inputs read through DuckDB)', '']
    if report['identical']:
        lines.append('Result: IDENTICAL. Every summary, detail, issue and unmatched CCD row matches in order, and AED totals are equal.')
    else:
        lines.append('Result: DIFFERENT. See the differences below. Keep using the SQLite route.')
    lines += ['', f'{"Scope":<15}{"Status":<22}{"Detail rows":>12}{"AED (SQLite)":>22}{"AED (Parquet)":>22}  Match']
    for s in report['scopes_detail']:
        lines.append(f'{s["scope"]:<15}{s["status"]:<22}{s["detail_rows"]:>12,}{s["aed_sqlite"]:>22}{s["aed_parquet"]:>22}  {"yes" if s["match"] else "NO"}')
    if not report['repeat_identical']:
        lines.append('The Parquet route gave different rows on its second run from saved files.')
    t = report['seconds']
    lines += ['', f'Time: SQLite route {t["sqlite"]} s; Parquet route {t["parquet_first"]} s on first run (includes converting files), '
                  f'{t["parquet_again"]} s from saved files.', '', 'Input files on the Parquet route']
    for f in report['files'] or [dict(file='(none used)', what='', detail='')]:
        lines.append(f'  {f["file"]}: {f["what"]}' + (f' ({f["detail"]})' if f['detail'] else ''))
    for s in report['scopes_detail']:
        if s['differences']:
            lines += ['', f'Differences in {s["scope"]} (first {SHOW} per part)']
            for d in s['differences']:
                where = f'row {d["row"]}' if d['row'] else 'row count'
                lines += [f'  {d["part"]}, {where}', f'    SQLite:  {str(d["sqlite"])[:400]}', f'    Parquet: {str(d["parquet"])[:400]}']
    lines.append('')
    lines.append(f'The workspace was not changed: the comparison ran on a temporary copy of {datastore.DATASETS["inputs"][0]}.')
    return '\n'.join(lines)


def cli(folder, subs, periods, allow_missing_slp_doc=False):
    """Entry point for desktop.py --compare-generation. Returns 0 only when the routes are identical."""
    passed = False
    try:
        report = run(folder, subs, periods, allow_missing_slp_doc)
        body = text(report)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        out = Path(report['folder']) / f'17029-compare-{stamp}.txt'
        out.write_text(body + '\n', encoding='utf-8')
        out.with_suffix('.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
        message = (body if len(body) < 2500 else body[:2500] + '\n...') + f'\n\nFull report: {out}'
        passed = report['identical']
    except (OSError, ValueError, sqlite3.Error, ImportError) as exc:
        body = message = f'Project 17029 generation comparison could not run: {exc}'
    if sys.stdout:
        print(body)
    if sys.platform == 'win32' and getattr(sys, 'frozen', False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, 'Project 17029 generation comparison', 0x40 if passed else 0x30)
    return 0 if passed else 1
