"""Build and smoke-test the single-file Windows x64 pilot."""
import os
import platform
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
NAME = 'Project_17029_Desktop'
PAGE_FILES = ('index.html', 'ui.css', 'ui.js', 'cases_ui.js', 'entry_ui.js', 'values_ui.js', 'files_ui.js', 'dash_ui.js', 'close_ui.js', 'run_ui.js', 'review_ui.js', 'admin_ui.js', 'coord_ui.js')  # as appearance.FILES (test_appearance.py)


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
                        '--add-data', f'{ROOT / "assets" / "logo.png"}{os.pathsep}assets', '--icon', str(ROOT / 'assets' / 'app.ico'),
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
