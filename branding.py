"""The app logo: shown in the sidebar header, and the EXE icon (assets/app.ico, set in build_windows.py).

Windows takes the window, taskbar and shortcut icon from the EXE. The page itself is left as
written; apply() adds the logo when it is loaded, as coord_ops.inject adds the Users & locks panel.
"""
import base64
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
