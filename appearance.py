"""The app's look: the page put together from its files, the themes, and the styles of Excel exports."""
import json
from html import escape
from pathlib import Path

import branding
import coord_ops

FOLDER = Path(__file__).parent
PAGE, SHEET, SHELL, CASES, ENTRIES, VALUES, FILES_UI, CHART, DASH, CLOSE, RUN, RECO, MONTH, SUBS, SERVICE, REVIEW, ADMIN = 'index.html', 'ui.css', 'ui.js', 'cases_ui.js', 'entry_ui.js', 'values_ui.js', 'files_ui.js', 'chart_ui.js', 'dash_ui.js', 'close_ui.js', 'run_ui.js', 'reco_ui.js', 'month_ui.js', 'sub_ui.js', 'service_ui.js', 'review_ui.js', 'admin_ui.js'
FILES = (PAGE, SHEET, SHELL, CASES, ENTRIES, VALUES, FILES_UI, CHART, DASH, CLOSE, RUN, RECO, MONTH, SUBS, SERVICE, REVIEW, ADMIN, coord_ops.UI_FILE)  # bundled in the EXE by build_windows.py
SLOT = '<style id="ui-css"></style>'
ROOT = '<html lang="en" data-theme="light" data-density="compact">'

# theme: (name, description, scheme). ui.css has one token block for each.
THEMES = {
    'light': ('Pearl', 'Clean white and indigo', 'light'),
    'dark': ('Midnight', 'Deep navy for long hours', 'dark'),
    'glass': ('Frosted Glass', 'Translucent panels on soft colour', 'light'),
    'aurora': ('Aurora Glass', 'Dark glass with a northern glow', 'dark'),
    'titanium': ('Titanium', 'Brushed silver and steel blue', 'light'),
    'gold': ('Graphite & Gold', 'Black metal with gold accents', 'dark'),
    'copper': ('Rose Copper', 'Warm bronze and copper', 'light'),
    'contrast': ('High contrast', 'Strongest contrast, no effects', 'light'),
}


def page(folder=FOLDER, logo=branding.LOGO):
    """index.html with the stylesheet, the scripts, the Users & locks panel and the logo in it."""
    folder = Path(folder)
    html, css, js, cases, entries, values, loaded, chart, dash, close, run, reco, months, subs, service, review, admin = ((folder / n).read_text(encoding='utf-8') for n in (PAGE, SHEET, SHELL, CASES, ENTRIES, VALUES, FILES_UI, CHART, DASH, CLOSE, RUN, RECO, MONTH, SUBS, SERVICE, REVIEW, ADMIN))
    if html.count(SLOT) != 1 or html.count(ROOT) != 1 or '</style' in css.lower() or '</script' in (js + cases + entries + values + loaded + chart + dash + close + run + reco + months + subs + service + review + admin).lower():
        raise RuntimeError('The page files do not fit together.')
    html = html.replace(SLOT, '<style id="ui-css">' + css + '</style>')
    at = html.lower().rindex('</body>')
    scripts = ''.join(f'<script id="{name}">{text}</script>' for name, text in (('ui-shell', js), ('ui-cases', cases), ('ui-entries', entries), ('ui-values', values), ('ui-files', loaded), ('ui-chart', chart), ('ui-dash', dash), ('ui-close', close), ('ui-run', run), ('ui-reco', reco), ('ui-months', months), ('ui-subs', subs), ('ui-service', service), ('ui-review', review), ('ui-admin', admin)))
    html = html[:at] + scripts + html[at:]
    return branding.apply(coord_ops.inject(html, folder), logo)


def dress(html, prefs, tab='dash', go=None, year=''):
    """The page in this PC's saved look, so it does not open in one theme and change to another. tab: the one it opens with (dash, debit or
    credit); go: the lines to open there, a dict(page, sub, period, doc, remark). year: the closed financial year it shows, '' for the current one."""
    theme = prefs['theme']
    return html.replace(ROOT, f'<html lang="en" data-wanted="{theme}" data-theme="{"light" if theme == "system" else theme}" data-density="compact" '
                              f'data-rail="{prefs["rail"]}" data-effects="{prefs["effects"]}" '
                              f'data-tab="{tab}" data-side="{"credit" if tab == "credit" else "debit"}" data-go="{escape(json.dumps(go)) if go else ""}" data-year="{escape(year)}">', 1)
