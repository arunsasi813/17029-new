"""The shared folder (phase 3): where write locks and presence files live, possibly on the network.

Each PC keeps its data folder on a local drive. What several PCs share is the folder named
here: the app keeps its lock files in <shared folder>\\coord. Later phases add the shared data
beside it. Without a setting, locks stay in <data folder>\\coord and only coordinate apps that use
the same data folder (for example on a terminal server).

The setting belongs to the PC (one small file in %LOCALAPPDATA%\\Project17029), so every PC that
should share locks must be set to the same folder. A launch option --shared-folder overrides it.
"""
import json
import os
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

SLOW = 0.5  # seconds for one file operation that deserve a warning


def profile_file():
    return Path(os.environ.get('LOCALAPPDATA') or str(Path.home() / '.local' / 'share')) / 'Project17029' / 'shared-folder.json'


def configured(profile=None):
    """The saved shared folder of this PC, or None."""
    profile = Path(profile or profile_file())
    try:
        value = json.loads(profile.read_text(encoding='utf-8')).get('shared_dir')
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError(f'The saved shared folder setting ({profile}) is unreadable. Delete it or set the folder again.') from exc
    return Path(value) if isinstance(value, str) and value else None


def is_network(path):
    text = str(path)
    if text.startswith('\\\\') or text.startswith('//'):
        return True
    if sys.platform == 'win32':
        import ctypes
        anchor = Path(text).anchor
        return bool(anchor) and ctypes.windll.kernel32.GetDriveTypeW(anchor) == 4  # DRIVE_REMOTE
    return False


def location(data, override=None, profile=None):
    """(lock folder, description) for this launch: launch option, then PC setting, then data folder."""
    if override:
        return Path(override) / 'coord', 'launch option'
    saved = configured(profile)
    if saved:
        return saved / 'coord', 'this PC\'s setting'
    return Path(data) / 'coord', 'data folder'


def _clean(text):
    text = str(text or '').strip().strip('"')
    if not text:
        raise ValueError('Enter a folder, for example \\\\server\\share\\Project17029.')
    if len(text) > 400 or any(ord(ch) < 32 for ch in text):
        raise ValueError('Enter a valid folder path.')
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise ValueError('Enter a full path, for example \\\\server\\share\\Project17029 or S:\\Project17029.')
    for key in ('OneDrive', 'OneDriveCommercial', 'OneDriveConsumer'):
        root = os.environ.get(key)
        if root and str(path).lower().startswith(str(Path(root)).lower()):
            raise ValueError('Choose a folder outside OneDrive: sync tools copy files later and break locking.')
    return path


PATIENCE = 10.0  # seconds to wait while antivirus or backup software holds a new file


def _transient(exc):
    """Windows reports a file held open by antivirus, backup or indexing as access denied or a sharing violation."""
    return isinstance(exc, PermissionError) or getattr(exc, 'winerror', None) in (5, 32, 33)


def _patient(fn, waited):
    """Run fn, retrying for PATIENCE seconds while the file is held; adds the time waited to waited[0]."""
    end = time.monotonic() + PATIENCE
    pause = 0.05
    while True:
        try:
            return fn()
        except (FileExistsError, FileNotFoundError):
            raise
        except OSError as exc:
            if not _transient(exc) or time.monotonic() >= end:
                raise
        time.sleep(pause)
        waited[0] += pause
        pause = min(pause * 2, 0.5)


def _error(exc):
    code = getattr(exc, 'winerror', None) or getattr(exc, 'errno', None)
    return f'{exc.strerror or exc}' + (f', Windows error {code}' if getattr(exc, 'winerror', None) else f', error {code}' if code else '')


ADVICE = {
    'create folder': 'You may not be allowed to create folders there. Ask IT for Modify rights on this folder.',
    'create file': 'You may not be allowed to create files there. Ask IT for Modify rights on this folder.',
    'write file': 'You may not be allowed to write files there. Ask IT for Modify rights on this folder.',
    'replace file': ('Files can be created there but not replaced. Ask IT to check that your account has Modify rights '
                     'including Delete, and whether antivirus or backup software on the file server keeps new files open.'),
    'read file': 'Files cannot be read back there. Ask IT to check the folder rights.',
    'list folder': 'The folder cannot be listed. Ask IT for List folder contents rights.',
    'delete file': ('Files can be created there but not deleted. Ask IT to check that your account has Modify rights '
                    'including Delete, and whether antivirus or backup software on the file server keeps new files open.'),
}


def check(text):
    """Prove the folder supports what locks and shared data rely on. Returns a report; raises ValueError if unusable.

    Checks: the folder exists and is writable; creating a file that already exists is refused
    (create-only-if-absent); a file can be replaced in one step and read back; how long each step takes.
    A file held for a moment by antivirus or backup software on the file server is waited for (up to
    10 seconds per step), as the app does in normal use; only a step that stays refused fails, and the
    message names that step and the Windows error.
    """
    path = _clean(text)
    try:
        if not path.is_dir():
            raise ValueError(f'{path} does not exist or is not a folder. Create it first, or check the path.')
    except OSError as exc:
        raise ValueError(f'{path} cannot be reached: {exc.strerror or exc}') from exc
    probe = path / 'coord' / 'probe'
    name = probe / f'{uuid4().hex}.json'
    staged = name.with_suffix('.tmp')
    steps, waited, step = {}, [0.0], ''

    def timed(label, fn):
        nonlocal step
        step = label
        t = time.monotonic()
        result = _patient(fn, waited)
        steps[label] = time.monotonic() - t
        return result

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    try:
        timed('create folder', lambda: probe.mkdir(parents=True, exist_ok=True))
        fd = timed('create file', lambda: os.open(str(name), flags, 0o644))
        try:
            step = 'write file'
            os.write(fd, b'{"probe": 1}')
        finally:
            os.close(fd)
        step = 'create the same file again'
        try:
            os.close(os.open(str(name), flags, 0o644))
            raise ValueError(f'{path} allowed a second create of the same file. Locks need create-only-if-absent; '
                             'use a normal Windows file share, not a sync or cloud folder.')
        except (FileExistsError, PermissionError):
            pass  # refused, as it must be (a file held by antivirus can answer access denied)
        if timed('read file', name.read_bytes) != b'{"probe": 1}':
            raise ValueError(f'{path} changed a file on a second create. Use a normal Windows file share.')
        timed('write file', lambda: staged.write_bytes(b'{"probe": 2}'))
        timed('replace file', lambda: os.replace(staged, name))
        if timed('read file', name.read_bytes) != b'{"probe": 2}':
            raise ValueError(f'{path} returned different content than was written.')
        timed('list folder', lambda: list(os.scandir(probe)))
        timed('delete file', name.unlink)
    except OSError as exc:
        advice = ADVICE.get(step, 'Ask IT to check the rights on this folder.')
        raise ValueError(f'{path} failed the step "{step}" ({_error(exc)})'
                         + (f', still refused after waiting {PATIENCE:.0f} seconds' if _transient(exc) else '') + f'. {advice}') from exc
    finally:
        for leftover in (name, staged):
            try:
                _patient(lambda: leftover.unlink(missing_ok=True), [0.0])
            except OSError:
                pass
    network = is_network(path)
    slowest = max(steps, key=steps.get)
    lines = [f'{path} works for locks and shared data: create-only-if-absent, one-step replace and read-back all passed.',
             'It is a network folder.' if network else 'It is a local folder: only apps on this PC (or a terminal server) can share it.',
             f'Slowest step: {slowest}, {steps[slowest] * 1000:.0f} ms.']
    if waited[0]:
        lines.append(f'A test file was held for about {waited[0]:.1f} s, usually by antivirus or backup software on the file server; '
                     'the app waits for that.')
    if steps[slowest] > SLOW:
        lines.append('That is slow; saves and lock changes may take a few seconds. Ask IT to check the connection to this share.')
    return dict(path=str(path), network=network, steps={k: round(v * 1000) for k, v in steps.items()}, text=' '.join(lines))


def save(text, profile=None):
    report = check(text)
    profile = Path(profile or profile_file())
    profile.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile('w', encoding='utf-8', dir=profile.parent, delete=False, suffix='.tmp') as f:
        json.dump({'shared_dir': report['path']}, f)
        temp = Path(f.name)
    os.replace(temp, profile)
    return (report['text'] + ' Saved for this PC. Close and reopen the app to use it, and set the same folder on '
            'every PC that should share locks.')


def clear(profile=None):
    profile = Path(profile or profile_file())
    try:
        profile.unlink()
    except FileNotFoundError:
        return 'Locks already stay in this PC\'s data folder.'
    return 'Removed. After you reopen the app, locks stay in this PC\'s data folder.'
