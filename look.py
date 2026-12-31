"""How the app names itself and how its Overview is laid out, for everybody in the workspace. An administrator sets it under Settings.

title and subtitle stand at the top left of every screen, and the subtitle on the first card of the Overview. app is the name of the window, in
the title bar and the task bar. overview is the style of the Overview. The names are kept in the pool and go to every PC with it. The program
file, the data folder and the reports keep their names, since the app knows its own files by them.
"""
import re
import sqlite3
from contextlib import closing
from html import escape

import datastore
import offsets

TABLE = 'workspace_look'
STYLES = {'cards': ('Cards', 'Every figure on a card of its own, one part below the other'), 'board': ('Board', 'The month and the main figures in one band; the chart beside the subnominals'),
          'focus': ('Focus', 'A column with the figures at the left, the chart and the subnominals large beside it')}
# name: (what it is, what it is without a choice, its longest)
NAMES = {'title': ('Display title', 'Project 17029', 40), 'subtitle': ('Subtitle', 'Reconciliation desktop', 60), 'app': ('App name', 'Project 17029 | Reconciliation', 80), 'overview': ('Style of the Overview', 'cards', 20)}
USUAL = {k: v[1] for k, v in NAMES.items()}
_HEAD = '<strong>Project 17029</strong><span>Reconciliation desktop</span>'
_TITLE = '<title>Project 17029 | Reconciliation</title>'


def prepare(c):
    c.execute(f'CREATE TABLE IF NOT EXISTS {TABLE}(id INTEGER PRIMARY KEY,name TEXT NOT NULL,value TEXT NOT NULL,actor TEXT NOT NULL,at TEXT DEFAULT CURRENT_TIMESTAMP)')


def _held(c):
    said = dict(c.execute(f'SELECT name,value FROM {TABLE} WHERE id IN (SELECT max(id) FROM {TABLE} GROUP BY name)'))
    out = {k: said.get(k) or v for k, v in USUAL.items()}
    return dict(out, overview=out['overview'] if out['overview'] in STYLES else 'cards')


def current(home):
    """The names as they are now. Never stands in the way of the start."""
    try:
        with closing(datastore.connect(home, 'pool', readonly=True)) as c:
            return _held(c)
    except (OSError, sqlite3.Error, ValueError):  # a workspace of an earlier version, or none at all
        return dict(USUAL)


def read(home):
    with closing(offsets.connect(home)) as c:
        rows = [[NAMES[n][0], STYLES[v][0] if n == 'overview' and v in STYLES else v or f'{USUAL[n]} (as delivered)', actor, at[:16]] for n, v, actor, at in c.execute(f'SELECT name,value,actor,at FROM {TABLE} ORDER BY id DESC LIMIT 20') if n in NAMES]
        return dict(_held(c), usual=USUAL, styles=[[k, *v] for k, v in STYLES.items()], history=rows)


def save(home, q, actor):
    """q: some of NAMES. A blank name is the one the app came with."""
    given = {}
    for k in NAMES:
        if k not in q:
            continue
        text = ' '.join(str(q[k] or '').split())
        what, usual, most = NAMES[k]
        if len(text) > most or re.search(r'[\x00-\x1f<>\ud800-\udfff]', text):
            raise ValueError(f'{what}: enter at most {most} characters, without < and >.')
        if k == 'overview' and text not in STYLES:
            raise ValueError('Choose one of the listed styles.')
        given[k] = '' if text == usual else text
    if not given:
        raise ValueError('Enter what is to change.')
    with closing(offsets.connect(home)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        now = _held(c)
        c.executemany(f'INSERT INTO {TABLE}(name,value,actor) VALUES(?,?,?)', [(k, v, actor) for k, v in given.items() if (v or USUAL[k]) != now[k]])
    return read(home)


def dress(html, names):
    """The page with these names."""
    return (html.replace(_HEAD, f'<strong>{escape(names["title"])}</strong><span>{escape(names["subtitle"])}</span>', 1)
            .replace(_TITLE, f'<title>{escape(names["app"])}</title>', 1).replace('<html ', f'<html data-overview="{names["overview"]}" ', 1))
