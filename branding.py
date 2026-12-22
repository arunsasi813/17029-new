"""The app logo: shown in the sidebar header, and the EXE icon (assets/app.ico, set in build_windows.py).

Windows takes the window, taskbar and shortcut icon from the EXE. The page itself is left as
written; apply() adds the logo when it is loaded, as coord_ops.inject adds the Users & locks panel.
page() is the plain page shown before the app itself can open: a one-time step, or a problem.
"""
import base64
from html import escape
from pathlib import Path

ASSETS = Path(__file__).with_name('assets')
LOGO = ASSETS / 'logo.png'
ICON = ASSETS / 'app.ico'
HEADER = '<div class="identity">'
POLICY = "default-src 'none';"
CSS = """<style id="branding">
.identity{display:grid;grid-template-columns:auto minmax(0,1fr);column-gap:11px;align-items:center}
.identity::before{display:none}
.identity .app-logo{grid-row:1/span 2;width:38px;height:38px;display:block}
.identity strong{margin-top:0}
.identity span{grid-column:2}
@media (max-width:1000px){.identity{display:block}.identity .app-logo{width:30px;height:30px;margin-bottom:10px}}
@media (min-width:1000px){html[data-density="compact"] .identity{display:block}html[data-density="compact"] .identity .app-logo{width:28px;height:28px;margin-bottom:8px}}
@media (max-width:680px){.identity,html[data-density="compact"] .identity{display:grid}.identity .app-logo,html[data-density="compact"] .identity .app-logo{width:34px;height:34px;margin:0}}
</style>"""


def apply(html, logo=LOGO):
    """The page with the logo in its sidebar header; unchanged if the logo or the header is missing."""
    if 'class="app-logo"' in html or HEADER not in html:
        return html
    try:
        data = base64.b64encode(Path(logo).read_bytes()).decode('ascii')
    except OSError:
        return html
    image = f'<img class="app-logo" src="data:image/png;base64,{data}" alt="" width="38" height="38">'
    html = html.replace(HEADER, HEADER + image, 1)
    # The page blocks all images; allow embedded ones only (nothing is fetched).
    html = html.replace(POLICY, POLICY + ' img-src data:;', 1)
    return html.replace('</head>', CSS + '</head>', 1)


PAGE_CSS = """:root{color-scheme:light dark;--bg:linear-gradient(150deg,#eef2f7,#dfe7f1 60%,#e9e4f3);--card:#fffffff0;--ink:#172033;--soft:#546178;--line:#c9d3e2;--mark:#1f5fae}
@media (prefers-color-scheme:dark){:root{--bg:linear-gradient(150deg,#10151f,#182234 60%,#1d1a2c);--card:#1a2233f0;--ink:#eef2f9;--soft:#a9b5c9;--line:#33415a;--mark:#7db2f2}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:1.5rem;background:var(--bg) fixed;color:var(--ink);font:15px/1.55 "Segoe UI",system-ui,sans-serif}
main{width:100%;max-width:35rem;padding:2rem 2.1rem;background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:0 18px 50px #0b132633}
img{display:block;width:44px;height:44px;margin-bottom:1rem}h1{font-size:1.3rem;line-height:1.3;margin:0 0 .6rem}p{margin:0 0 .6rem;overflow-wrap:anywhere}
#step{color:var(--soft);min-height:1.55em}.bar{height:4px;border-radius:4px;overflow:hidden;background:var(--line);margin:1.1rem 0 .9rem}
.bar i{display:block;width:35%;height:100%;border-radius:4px;background:var(--mark);animation:go 1.6s ease-in-out infinite}
@keyframes go{from{transform:translateX(-100%)}to{transform:translateX(290%)}}@media (prefers-reduced-motion:reduce){.bar i{animation:none;width:100%;opacity:.5}}"""


def page(title, text, busy=False):
    """A page of its own: a problem to read, or (busy) a one-time step with a line for its progress (id step)."""
    try:
        logo = '<img alt="" src="data:image/png;base64,' + base64.b64encode(LOGO.read_bytes()).decode('ascii') + '">'
    except OSError:
        logo = ''
    more = '<div class="bar" aria-hidden="true"><i></i></div><p id="step" role="status" aria-live="polite">Starting</p>' if busy else ''
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:">'
            f'<title>Project 17029</title><style>{PAGE_CSS}</style></head><body><main{"" if busy else " role=" + chr(34) + "alert" + chr(34)}>'
            f'{logo}<h1>{escape(title)}</h1><p>{escape(text)}</p>{more}</main></body></html>')


JOINING = ('Opening the shared workspace', 'This PC is getting its copy of the shared data. This happens once and can take a few minutes on a slow connection.')
UPGRADING = ('Preparing your data for this version', 'This happens once for this data folder. A backup is saved first. Keep this window open; the app opens when it is done.')
