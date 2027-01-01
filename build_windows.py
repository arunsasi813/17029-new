"""Build and smoke-test the single-file Windows x64 pilot."""
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import venv
from pathlib import Path
from tempfile import TemporaryDirectory

import updates
import version

ROOT = Path(__file__).resolve().parent
NAME = 'Project_17029_Desktop'
PAGE_FILES = ('index.html', 'ui.css', 'ui.js', 'cases_ui.js', 'entry_ui.js', 'alloc_ui.js', 'values_ui.js', 'files_ui.js', 'chart_ui.js', 'dash_ui.js', 'close_ui.js', 'run_ui.js', 'reco_ui.js', 'note_ui.js', 'issue_ui.js', 'invoice_ui.js', 'limit_ui.js', 'line_ui.js', 'action_ui.js', 'layout_ui.js', 'origin_ui.js', 'steps_ui.js', 'guide_ui.js', 'month_ui.js', 'sub_ui.js', 'service_ui.js', 'review_ui.js', 'admin_ui.js', 'coord_ui.js')  # as appearance.FILES (test_appearance.py)


def update(built, base):
    """The real program replaces itself: a copy that says it is of next year is published, and the one that was built installs it."""
    said, newer = version.of(built), str(int(version.NUMBER[:4]) + 1) + version.NUMBER[4:]
    if (said['product'], said['version'], said['notes']) != (version.PRODUCT, version.NUMBER, list(version.NOTES)):
        raise SystemExit(f'The EXE does not say what it is: {said}')
    share, pc = base / 'share', base / 'pc'
    pc.mkdir()
    share.mkdir()
    app, given = pc / built.name, base / 'given' / built.name
    given.parent.mkdir()
    shutil.copyfile(built, app)
    given.write_bytes(built.read_bytes().replace(version.NUMBER.encode('utf-16-le'), newer.encode('utf-16-le')))
    updates.publish(share, given, 'Test', 'Test', True, 'build')

    def run():
        code = subprocess.run([str(app), '--update-test', str(share)], timeout=240, cwd=pc).returncode
        result, end = share / 'result.json', time.monotonic() + 120
        while not result.is_file() and time.monotonic() < end:
            time.sleep(.5)
        told = json.loads(result.read_text(encoding='utf-8')) if result.is_file() else 'nothing'
        result.unlink(missing_ok=True)
        print(f'Update check: {code} {told} {sorted(p.name for p in pc.iterdir())}', flush=True)
        return code, told
    code, told = run()
    if code or told != dict(ran=newer, before=version.NUMBER, replaced=True) or version.of(app)['version'] != newer:
        raise SystemExit('The program did not replace itself.')
    code, told = run()
    if code or not told.get('tidied') or [p.name for p in pc.iterdir()] != [app.name]:
        raise SystemExit('The copy of the update was not removed.')


def main():
    if sys.platform != 'win32' or platform.machine().lower() not in ('amd64', 'x86_64') or sys.maxsize <= 2**32 or sys.version_info[:2] != (3, 12):
        raise SystemExit('Build requires Python 3.12 x64 on Windows x64.')
    with TemporaryDirectory(prefix='project17029-build-') as temp:
        base = Path(temp)
        envdir = base / 'venv'
        venv.EnvBuilder(with_pip=True).create(envdir)
        python = envdir / 'Scripts' / 'python.exe'
        subprocess.run([str(python), '-m', 'pip', 'install', 'pyinstaller==6.11.1', 'pywebview==5.4', 'openpyxl==3.1.5', 'xlsxwriter==3.2.9', 'duckdb==1.5.6'], check=True, cwd=ROOT)
        subprocess.run([str(python), '-m', 'PyInstaller', '--onefile', '--windowed', '--noupx', '--collect-all', 'webview', '--hidden-import', 'duckdb', '--collect-submodules', 'duckdb', '--name', NAME,
                        *(part for name in PAGE_FILES for part in ('--add-data', f'{ROOT / name}{os.pathsep}.')),
                        '--add-data', f'{ROOT / "USER_MANUAL.md"}{os.pathsep}.', '--add-data', f'{ROOT / "guide"}{os.pathsep}guide',  # guide.py
                        '--add-data', f'{ROOT / "assets" / "logo.png"}{os.pathsep}assets', '--icon', str(ROOT / 'assets' / 'app.ico'),
                        '--version-file', str(version.write_resource(base / 'version.txt')),
                        '--distpath', str(base / 'out'),
                        '--workpath', str(base / 'build'), '--specpath', str(base / 'spec'), str(ROOT / 'desktop.py')],
                       check=True, cwd=ROOT)
        built = base / 'out' / (NAME + '.exe')
        try:
            subprocess.run([str(built), '--self-test'], check=True, timeout=90, cwd=base)
        except subprocess.SubprocessError:
            said = base / 'self-test.txt'
            print(said.read_text(encoding='utf-8') if said.is_file() else 'The self-test said nothing.', flush=True)
            raise
        update(built, base)
        dist = ROOT / 'dist'
        dist.mkdir(exist_ok=True)
        target = dist / built.name
        staged = dist / (built.name + '.partial')
        try:
            shutil.copyfile(built, staged)
            os.replace(staged, target)
        finally:
            staged.unlink(missing_ok=True)
    print(f'Build verified: {target}')


if __name__ == '__main__':
    main()
