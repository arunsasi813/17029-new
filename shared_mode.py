"""Shared workspace mode of the desktop app (phase 4): which data a launch opens, and sharing it.

A PC works on shared data when its shared folder (the same setting as the folder for locks,
shared_root.py) holds a shared workspace (17029-shared.json, see replica.py). Its data folder is
then a private copy in %LOCALAPPDATA%\\Project17029\\shared\\<id>, filled once from the shared
folder and kept up to date from it. Without that file the PC works on its own data folder.
"""
import json
import os
import re
from contextlib import closing
from pathlib import Path

import datastore
import replica

GLOBAL_SCOPES = ['config', 'ids', 'inputs', 'settings', 'short']


def base():
    return Path(os.environ.get('LOCALAPPDATA') or str(Path.home() / '.local' / 'share')) / 'Project17029' / 'shared'


def _last_file():
    return base() / 'last.json'


def _last():
    try:
        value = json.loads(_last_file().read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(root, ident):
    path = _last_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(dict(root=str(root), id=ident)), encoding='utf-8')
    os.replace(tmp, path)


def detect(shared_dir):
    """What this launch opens when shared_dir (or None) is the shared folder.

    None: this PC's own data folder. Otherwise a dict with root, id, home, online (the shared
    folder answered), need_join (the private copy must be downloaded first) and notice.
    """
    if not shared_dir:
        return None
    root = Path(shared_dir)
    last = _last()
    try:
        info = replica.marker(root)
        if info is None:
            os.stat(root)  # an unreachable \\server\share also reads as "not found": tell the two apart
    except OSError:
        if last.get('root') == str(root) and replica.ready(replica.replica_home(base(), last.get('id', '')), last.get('id', '')):
            home = replica.replica_home(base(), last['id'])
            return dict(root=root, id=last['id'], home=home, online=False, need_join=False,
                        notice=f'The shared folder {root} cannot be reached. You see this PC\'s copy of the shared data; '
                               'changes are paused until the folder is back. The app reconnects by itself.')
        return None
    if info is None:
        return None
    home = replica.replica_home(base(), info['id'])
    notice = ''
    if last.get('id') != info['id']:
        notice = (f'This app now works on the shared workspace in {root}, set up by {info.get("account")} on {info.get("pc")}. '
                  'Everyone using this shared folder sees the same uploads, pool and reports. This PC\'s own data folder '
                  'is no longer used and was left unchanged.')
    if info.get('app') != replica.APP:
        raise replica.Unshared(f'The shared workspace in {root} was set up by another version of the app. '
                               'Use the same version of the app on every PC.')
    return dict(root=root, id=info['id'], home=home, online=True, need_join=not replica.ready(home, info['id']), notice=notice)


def open_shared(plan, account=None, progress=None):
    """Download the private copy if needed, catch up, and route the app's saves through it."""
    if plan['need_join']:
        replica.join(plan['root'], plan['home'], plan['id'], progress=progress)
    sharing = replica.Sharing(plan['root'], plan['home'], plan['id'], account=account)
    if plan['online']:
        if progress:
            progress('Applying the latest changes')
        try:
            sharing.sync()
        except (OSError, ValueError) as exc:
            if plan['need_join']:
                raise
            # Open this PC's copy anyway; the background sync keeps trying and saves wait for it.
            plan['online'] = False
            plan['notice'] = (f'The shared folder {plan["root"]} cannot be reached, so you see this PC\'s copy of the shared '
                              f'data and changes are paused. The app reconnects by itself. ({exc})') if isinstance(exc, OSError) \
                else f'{exc} You see this PC\'s copy of the shared data; changes are paused.'
        else:
            remember(plan['root'], plan['id'])
            tidy(plan['id'])
    datastore.share_with(sharing)
    return sharing


def local_size(home):
    total = 0
    for folder, _, names in os.walk(home):
        for name in names:
            try:
                total += os.stat(os.path.join(folder, name)).st_size
            except OSError:
                pass
    return total


def tidy(ident):
    """Keep only what this PC needs locally: the working copy of the current shared workspace.

    Working copies of other shared workspaces (an earlier share or a test) and unfinished downloads
    are caches that the shared folder can always rebuild, so they are removed. Returns MB freed.
    """
    import shutil
    freed = 0
    keep = replica.replica_home(base(), ident).name
    try:
        entries = list(base().iterdir())
    except OSError:
        return 0
    for entry in entries:
        try:
            if entry.is_dir() and entry.name != keep and re.fullmatch(r'[0-9a-f]{12}', entry.name):
                size = local_size(entry)
                shutil.rmtree(entry)
                freed += size
            elif entry.is_dir() and entry.name == keep:
                for leftover in entry.glob('.*.part'):
                    size = leftover.stat().st_size
                    leftover.unlink()
                    freed += size
        except OSError:
            continue  # in use by another window of the app: try again next start
    return round(freed / 1048576)


WAIT_PAGE = ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
             '<title>Project 17029</title><style>body{font:16px/1.5 "Segoe UI",system-ui,sans-serif;margin:0;padding:2rem;'
             'background:#f6f7f9;color:#1f2937}h1{font-size:1.25rem;margin:0 0 .5rem}</style></head><body><main>'
             '<h1>Opening the shared workspace</h1><p>This PC is downloading its copy of the shared data. This happens once '
             'and can take a few minutes on a slow connection.</p><p id="step" role="status" aria-live="polite">Starting</p>'
             '</main></body></html>')


def status(bridge, detail=False):
    """Shared data part of the Users & locks panel."""
    s = datastore.sharing(bridge._data)
    if s:
        info = s.info()
        out = dict(mode='offline' if info['error'] else 'shared', root=info['root'], id=info['id'], versions=info['versions'],
                   checked=info['checked'], error=info['error'], last_from=info['last_from'], checkpoint=info['checkpoint'])
        if detail:
            out.update(cache=str(s.home), cache_mb=round(local_size(s.home) / 1048576))
        return out
    out = dict(mode='local', can_share=False)
    where = getattr(bridge, '_coord_where', None) or {}
    if detail and not str(where.get('source', '')).startswith('data folder'):
        root = Path(where.get('path', '')).parent
        try:
            found = replica.marker(root)
            out.update(can_share=found is None, waiting=found is not None, root=str(root))
        except (OSError, ValueError):
            pass
    return out


def share_now(bridge):
    """Share this PC's workspace in the shared folder set for locks (administrators)."""
    where = getattr(bridge, '_coord_where', None) or {}
    if datastore.sharing(bridge._data):
        raise ValueError('This workspace is already shared.')
    if str(where.get('source', '')).startswith('data folder'):
        raise ValueError('First set a shared folder for locks (below), test it, save it for this PC and reopen the app.')
    root = Path(where['path']).parent
    with bridge._lock:
        if any(not j.done() for j in bridge._jobs.values()):
            raise ValueError('Wait for the current job to finish.')
    size = _share_into(bridge, root)
    return (f'Shared in {root}. Close and reopen the app to work on the shared data. On every other PC, choose the same '
            f'folder in Settings > Data folder (or set it in Users & locks) and reopen the app: it downloads the shared data once '
            f'(about {size} MB). This PC\'s data folder {bridge._data} is left unchanged.')


def _share_into(bridge, root):
    """Copy this PC's workspace into root as the shared workspace. Returns its size in MB."""
    co = bridge._coord
    try:
        co.acquire(GLOBAL_SCOPES, 'Sharing the workspace')
    except OSError as exc:
        raise ValueError(f'The shared folder {root} cannot be reached ({exc}).') from exc
    try:
        ident = replica.share(bridge._data, root, replica_base=base(), account=bridge._actor)
    finally:
        co.finish(GLOBAL_SCOPES, False)
    size = sum(datastore.path(replica.replica_home(base(), ident), d).stat().st_size for d in replica.DATASETS)
    return max(1, size // 1048576)


SUBFOLDER = 'Project17029-shared'


def find(folder):
    """folder, or its Project17029-shared subfolder, when it holds a shared workspace; else None. OSError when unreachable."""
    for root in (Path(folder), Path(folder) / SUBFOLDER):
        if replica.marker(root) is not None:
            return root
    os.stat(folder)  # an unreachable \\server\share also reads as "not found"
    return None


def _free(folder):
    """True when folder can take a new shared workspace itself: empty, or used only for locks."""
    try:
        return all(p.name == 'coord' or p.name.startswith('.') for p in Path(folder).iterdir())
    except FileNotFoundError:
        return True


def use_folder(bridge, folder, new=False):
    """Settings > Data folder with a network folder (administrators).

    The databases never move to the network drive. If the folder (or its Project17029-shared
    subfolder) already holds a shared workspace, this PC joins it at the next start. Otherwise this
    PC's data is copied there as the shared workspace: into the folder itself when it is empty or
    holds only lock files, else into a new Project17029-shared subfolder. Either way the folder
    becomes this PC's shared folder, as if it had been saved in Users & locks.
    """
    import shared_root
    folder = Path(folder)
    if datastore.sharing(bridge._data):
        raise ValueError('This PC already works on a shared workspace.')
    try:
        found = find(folder)
    except OSError as exc:
        raise ValueError(f'{folder} cannot be reached ({exc.strerror or exc}). Check the path and the network.') from exc
    if found:
        info = replica.marker(found)
        if info.get('app') != replica.APP:
            raise ValueError(f'The shared workspace in {found} was set up by another version of the app. '
                             'Use the same version of the app on every PC.')
        shared_root.save(str(found))
        return (f'{found} holds the shared workspace set up by {info.get("account")} on {info.get("pc")}. Saved for this PC. '
                f'Close and reopen the app: the first start downloads the shared data once, then this PC works on it with '
                f'everyone else. This PC\'s data folder {bridge._data} is left unchanged.')
    if new:
        raise ValueError('A network folder shares this PC\'s current data with other PCs. Under Folder use choose '
                         '"Use an existing Project 17029 workspace", then save again.')
    root = folder if _free(folder) else folder / SUBFOLDER
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f'The folder {root} cannot be created ({exc.strerror or exc}). Ask IT for modify rights on {folder}.') from exc
    shared_root.check(str(root))
    replica.probe(root)
    size = _share_into(bridge, root)
    shared_root.save(str(root))
    note = '' if root == folder else (f' {folder} already holds other files, so the shared data was put in its new subfolder '
                                      f'{SUBFOLDER}; the other files were not touched.')
    return (f'This PC\'s data is now shared in {root}.{note} Close and reopen the app to work on the shared data. '
            f'On every other PC, choose {folder} in Settings > Data folder, save, and reopen the app: it downloads the shared '
            f'data once (about {size} MB). This PC\'s data folder {bridge._data} is left unchanged.')


def save_copy(bridge):
    """Save full copies of the shared data now (administrators), so joining PCs download less."""
    s = datastore.sharing(bridge._data)
    if not s:
        raise ValueError('This workspace is not shared.')
    done = [f'{d} version {s.checkpoint(d)}' for d in replica.DATASETS]
    return 'Full copies saved: ' + ', '.join(done) + '.'
