"""The app's look: the page put together from its files, the themes, and the styles of Excel exports."""
import json
from html import escape
from pathlib import Path

import branding
import coord_ops

FOLDER = Path(__file__).parent
PAGE, SHEET = 'index.html', 'ui.css'
# The scripts of the page in their order: each uses what those before it offer. The ID of its element is ui-<name>.
SCRIPTS = {'shell': 'ui.js', 'cases': 'cases_ui.js', 'entries': 'entry_ui.js', 'alloc': 'alloc_ui.js', 'values': 'values_ui.js', 'files': 'files_ui.js', 'chart': 'chart_ui.js', 'dash': 'dash_ui.js', 'close': 'close_ui.js', 'run': 'run_ui.js',
           'reco': 'reco_ui.js', 'notes': 'note_ui.js', 'issues': 'issue_ui.js', 'invoices': 'invoice_ui.js', 'limits': 'limit_ui.js', 'lines': 'line_ui.js', 'actions': 'action_ui.js', 'layouts': 'layout_ui.js', 'origin': 'origin_ui.js', 'steps': 'steps_ui.js', 'guide': 'guide_ui.js', 'months': 'month_ui.js', 'subs': 'sub_ui.js', 'service': 'service_ui.js', 'review': 'review_ui.js', 'admin': 'admin_ui.js'}
FILES = (PAGE, SHEET, *SCRIPTS.values(), coord_ops.UI_FILE)  # bundled in the EXE by build_windows.py
SLOT = '<style id="ui-css"></style>'
ROOT = '<html lang="en" data-theme="light" data-density="compact">'

# theme: (name, description, scheme). ui.css has one token block for each.
THEMES = {
    'light': ('Pearl', 'Clean white and indigo', 'light'),
    'mist': ('Sea Mist', 'Soft teal on white', 'light'),
    'sand': ('Warm Sand', 'Cream paper and terracotta', 'light'),
    'dark': ('Midnight', 'Deep navy for long hours', 'dark'),
    'glass': ('Frosted Glass', 'Translucent panels on soft colour', 'light'),
    'aurora': ('Aurora Glass', 'Dark glass with a northern glow', 'dark'),
    'plum': ('Plum Night', 'Deep violet and rose', 'dark'),
    'forest': ('Forest', 'Dark green and mint', 'dark'),
    'contrast': ('High contrast', 'Strongest contrast, no effects', 'light'),
}
GONE = {'titanium': 'mist', 'copper': 'sand', 'gold': 'plum'}  # the metal ones of versions up to 2026.12.12: what a PC that used one gets
# page style: (name, description), a set of tokens in part 23 of ui.css
SHAPES = {'soft': ('Soft', 'Rounded cards with a light shadow'), 'crisp': ('Crisp', 'Small corners and thin lines, no shadows'), 'float': ('Floating', 'Large round cards that float'), 'ledger': ('Ledger', 'Ruled tables like a book of accounts')}
# how a page comes in: (name, description), in part 24
MOTIONS = {'rise': ('Rise', 'The parts of a page rise one after the other'), 'slide': ('Slide', 'A page slides in from the side'), 'zoom': ('Zoom', 'A page grows into place'), 'fade': ('Fade', 'A page fades in'), 'none': ('Still', 'Nothing moves but charts')}


def page(folder=FOLDER, logo=branding.LOGO):
    """index.html with the stylesheet, the scripts, the Users & locks panel and the logo in it."""
    folder = Path(folder)
    read = lambda name: (folder / name).read_text(encoding='utf-8')
    html, css, scripts = read(PAGE), read(SHEET), {name: read(file) for name, file in SCRIPTS.items()}
    if html.count(SLOT) != 1 or html.count(ROOT) != 1 or '</style' in css.lower() or '</script' in ''.join(scripts.values()).lower():
        raise RuntimeError('The page files do not fit together.')
    html = html.replace(SLOT, '<style id="ui-css">' + css + '</style>')
    at = html.lower().rindex('</body>')
    scripts = ''.join(f'<script id="ui-{name}">{text}</script>' for name, text in scripts.items())
    html = html[:at] + scripts + html[at:]
    return branding.apply(coord_ops.inject(html, folder), logo)


def dress(html, prefs, tab='dash', go=None, year=''):
    """The page in this PC's saved look, so it does not open in one theme and change to another. tab: the one it opens with (dash, debit or
    credit); go: the lines to open there, a dict(page, sub, period, doc, remark). year: the closed financial year it shows, '' for the current one."""
    theme = prefs['theme']
    return html.replace(ROOT, f'<html lang="en" data-wanted="{theme}" data-theme="{"light" if theme == "system" else theme}" data-density="compact" '
                              f'data-rail="{prefs["rail"]}" data-effects="{prefs["effects"]}" data-shape="{prefs["shape"]}" data-motion="{prefs["motion"]}" '
                              f'data-tab="{tab}" data-side="{"credit" if tab == "credit" else "debit"}" data-go="{escape(json.dumps(go)) if go else ""}" data-year="{escape(year)}">', 1)
