"""Shared workspace mode of the desktop app (phase 4): which data a launch opens, and sharing it.

A PC works on shared data when its shared folder (the same setting as the folder for locks,
shared_root.py) holds a shared workspace (17029-shared.json, see replica.py). Its data folder is
then a private copy in %LOCALAPPDATA%\\Project17029\\shared\\<id>, filled once from the shared
folder and kept up to date from it. Without that file the PC works on its own data folder.
"""
import getpass
import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

import datastore
import replica
import segments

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


def remember(root, ident, years=()):
    path = _last_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(dict(root=str(root), id=ident, years=list(years))), encoding='utf-8')
    os.replace(tmp, path)


def detect(shared_dir):
    """What this launch opens when shared_dir (or None) is the shared folder.

    None: this PC's own data folder. Otherwise a dict with top (the shared folder), root (that of the financial year that
    is worked in, years.py), years, id, home, online (the shared folder answered), need_join (the private copy must be
    downloaded first) and notice.
    """
    import years
    if not shared_dir:
        return None
    root = top = Path(shared_dir)
    last = _last()
    try:
        info = replica.marker(root)
        if info is None:
            os.stat(root)  # an unreachable \\server\share also reads as "not found": tell the two apart
        found = years.read(top) if info else []
        if found:
            root = years.place(top, found[-1])
            info = replica.marker(root)
            if info is None:
                raise replica.Unshared(f'The folder of FY {years.label(found[-1]["year"])}, {root}, is not there. Put it back, or ask IT to restore it.')
    except OSError:
        if last.get('root') == str(root) and replica.ready(replica.replica_home(base(), last.get('id', '')), last.get('id', '')):
            home = replica.replica_home(base(), last['id'])
            known = last.get('years') or []
            return dict(top=top, years=known, root=years.place(top, known[-1]) if known else root, id=last['id'], home=home, online=False, need_join=False,
                        notice=f'The shared folder {root} cannot be reached. You see this PC\'s copy of the shared data; '
                               'changes are paused until the folder is back. The app reconnects by itself.')
        return None
    if info is None:
        return None
    home = replica.replica_home(base(), info['id'])
    notice = ''
    if last.get('id') != info['id'] and last.get('root') == str(top):
        notice = f'This app works in FY {years.label(found[-1]["year"])} now: the year before it was closed.' if found else 'This app works in the financial year again that was closed before.'
    elif last.get('id') != info['id']:
        notice = (f'This app now works on the shared workspace in {root}, set up by {info.get("account")} on {info.get("pc")}. '
                  'Everyone using this shared folder sees the same uploads, pool and reports. This PC\'s own data folder '
                  'is no longer used and was left unchanged.')
    if info.get('app') in replica.PREVIOUS_APPS:
        # Saved by an earlier version: converted when the app opens (convert()).
        new = uuid.uuid4().hex
        return dict(top=top, years=[], root=root, id=new, old_id=info['id'], old_app=info['app'], home=replica.replica_home(base(), new), online=True, need_join=True,
                    convert=True, notice=f'The shared data in {root} was converted to the format of this version: files of at most '
                    f'{replica.PART // 1048576} MB, only the columns the app uses, and register lines in compact files. The previous '
                    'files were kept in a folder named .previous-version-... there; delete it once everything works. '
                    'Every PC needs this version of the app now.')
    if not replica.fits(info.get('app')):
        raise replica.Unshared(f'The shared workspace in {root} was set up by another version of the app. '
                               'Use the same version of the app on every PC.')
    mark = info.get('app') in replica.SAME_APPS
    if mark:
        notice = (notice + ' ' if notice else '') + (f'The shared folder {root} is marked for this version now. Every PC needs it: an earlier version is refused there, '
                                                     'because it does not know which features are switched off and which months are in the archive.')
    return dict(top=top, years=found, root=root, id=info['id'], home=home, online=True, need_join=not replica.ready(home, info['id']), mark=mark, notice=notice)


def _others_active(root, account, wait=None):
    """Sessions of the app on other PCs that are still running (their presence file keeps changing)."""
    import coord
    folder = Path(root) / 'coord' / 'presence'

    def read():
        out = {}
        try:
            names = [n for n in os.listdir(folder) if n.endswith('.json')]
        except OSError:
            return out
        for name in names:
            try:
                obj = json.loads((folder / name).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(obj, dict) and not (obj.get('account') == account and obj.get('pid') == os.getpid()):
                out[name] = obj
        return out
    first = read()
    if not first:
        return []
    time.sleep(coord.HEARTBEAT * 1.5 if wait is None else wait)
    second = read()
    return [o for k, o in second.items() if k in first and first[k].get('counter') != o.get('counter')]


def convert(plan, account, progress=None):
    """Bring a shared folder saved by an earlier version to this version's format, once.

    This PC's copy of the old shared data is brought up to date (or downloaded, if it has none),
    turned into a plain workspace, upgraded (compact.py) and shared again in plan['root'] under
    plan['id']. The old change files, full copies, line files and the old marker are moved into
    .previous-version-<time>; the uploaded originals and generation runs stay where they are and
    are compressed afterwards. Refused unless the account is an administrator of that data and no
    other PC has the app open.
    """
    import shutil
    import tempfile
    import time as clock
    import compact
    import workspace
    root, old, old_app = Path(plan['root']), plan['old_id'], plan['old_app']
    say = progress or (lambda text: None)
    say('Checking that no other PC has the app open')
    busy = _others_active(root, account)
    if busy:
        who = ', '.join(sorted({f"{o.get('account') or 'someone'} on {o.get('pc') or 'another PC'}" for o in busy}))
        raise replica.Unshared(f'The shared data in {root} was saved by the previous version of the app and must be converted once. '
                               f'Close the app on the other PCs first ({who}), then start this version again.')
    base().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base()) as tmpdir:
        work = Path(tmpdir)
        mine = replica.replica_home(base(), old)
        if replica.ready(mine, old, app=old_app):
            copy = mine
        else:
            copy = work / 'old'
            say('Downloading the shared data saved by the previous version')
            replica.join(root, copy, old, app=old_app, progress=say)
        say('Applying the last changes saved by the previous version')
        replica.Sharing(root, copy, old, account=account, app=old_app).sync()
        level = workspace.permissions(copy, account)['level']
        if level != 'admin':
            raise replica.Unshared(f'The shared data in {root} was saved by the previous version of the app and must be converted '
                                   'once, by an administrator. Ask an administrator to start this version first; then start it again here.')
        say('Preparing the data for the new format')
        compact.room(work, sum(datastore.path(copy, d).stat().st_size for d in replica.DATASETS if datastore.exists(copy, d)) + segments.size(copy, root))
        local = work / 'local'
        local.mkdir()
        for dataset in replica.DATASETS:
            if datastore.exists(copy, dataset):
                target = datastore.snapshot(copy, dataset, datastore.path(local, dataset))
                with closing(datastore.scratch(target)) as c:
                    c.row_factory = sqlite3.Row
                    c.execute('PRAGMA foreign_keys=OFF')
                    segments.fill(c, root, old, say)
                    segments.detach(c)
                    replica.detach(c)
                    c.commit()
                    c.execute('BEGIN IMMEDIATE')
                    compact.upgrade(c, local, dataset, root / 'objects', say)
                    c.commit()
                if dataset == 'pool':
                    compact.pack_closed(local, say)
                compact.vacuum(local, dataset)
        aside = root / f'.previous-version-{clock.strftime("%Y%m%d-%H%M%S")}'
        aside.mkdir()
        moved = []
        try:
            for name in (replica.MARKER, 'log', 'snap', 'lines'):  # the marker first: the old data is no longer offered
                if (root / name).exists():
                    os.rename(root / name, aside / name)
                    moved.append(name)
        except OSError as exc:
            for name in reversed(moved):
                os.rename(aside / name, root / name)
            raise replica.Unshared(f'The previous version\'s files in {root} could not be moved aside ({exc.strerror or exc}). '
                                   'Close the app on every other PC and try again.') from exc
        try:
            replica.share(local, root, replica_base=base(), account=account, progress=say, ident=plan['id'])
        except BaseException:
            for name in ('log', 'snap', 'lines'):
                shutil.rmtree(root / name, ignore_errors=True)
            (root / replica.MARKER).unlink(missing_ok=True)
            for name in reversed(moved):
                os.rename(aside / name, root / name)
            try:
                aside.rmdir()
            except OSError:
                pass
            raise
        # Last, so a slow connection only delays the end: each file is replaced in one step, in use or not.
        try:
            compact.pack_files(root / 'objects', root / 'exception-runs', say)
        except OSError:
            pass  # they stay readable as they are; Settings > Storage compresses them later
    plan.update(need_join=False, convert=False)
    return plan


def open_shared(plan, account=None, progress=None):
    """Download the private copy if needed, catch up, and route the app's saves through it."""
    import year_ops
    import years
    top, known = plan.get('top', plan['root']), plan.get('years') or []
    if plan.get('convert'):
        convert(plan, account or getpass.getuser(), progress)
    datastore.follow(plan['home'], years.before(top, known, known[-1]) if known else ())
    datastore.staff_of(plan['home'], plan['home'])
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
            if plan.get('mark'):
                import workspace
                if workspace.permissions(plan['home'], account or workspace.account())['level'] != 'admin':
                    raise replica.Unshared(f'The shared data in {plan["root"]} was last used with an earlier version of the app. Ask an administrator to start '
                                           'this version first; then start it again here. Until then the earlier version still works.')
                replica.mark(plan['root'])
            replica.adopt(plan['home'])
            was = _last()
            if was.get('root') == str(top) and was.get('id') not in (None, plan['id']):
                year_ops._look_like(replica.replica_home(base(), was['id']), plan['home'])
            remember(top, plan['id'], known)
            tidy(plan['id'], {*(year_ops.tidy(top, [plan['id']]) if known else ()), *plan.get('using', ())})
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


def tidy(ident, beside=()):
    """Keep only what this PC needs locally: the working copy of the current shared workspace.

    Working copies of other shared workspaces (an earlier share or a test) and unfinished downloads
    are caches that the shared folder can always rebuild, so they are removed. beside: names of copies that
    stay, of closed years. Returns MB freed.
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
            if entry.is_dir() and entry.name != keep and entry.name not in beside and re.fullmatch(r'[0-9a-f]{12}', entry.name):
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


def status(bridge, detail=False):
    """Shared data part of the Users & locks panel."""
    s = datastore.sharing(bridge._data)
    if s:
        info = s.info()
        out = dict(mode='offline' if info['error'] else 'shared', root=str(getattr(bridge, '_top', None) or info['root']), id=info['id'], versions=info['versions'],
                   checked=info['checked'], error=info['error'], last_from=info['last_from'], checkpoint=info['checkpoint'])
        if detail:
            out.update(cache=str(s.home), cache_mb=round(local_size(s.home) / 1048576), lines=s.lines_info(),
                       idle_days=replica.LINE_IDLE // 86400, part_mb=replica.PART // 1048576)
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


def _share_years(bridge, root):
    """Share the workspace with all its financial years. Returns the ID of the one that is worked in."""
    import years
    found = years.read(bridge._top)
    if not found:
        return replica.share(bridge._home, root, replica_base=base(), account=bridge._actor)
    made = {}
    for entry in reversed(found):  # the first year last: its marker says that everything is there
        target = years.place(root, entry)
        target.mkdir(exist_ok=True)
        if entry is found[0]:
            made[entry['year']] = uuid.uuid4().hex
            years.write(root, [dict(y, id=made[y['year']]) for y in found])
        made[entry['year']] = replica.share(years.place(bridge._top, entry), target, replica_base=base() if entry is found[-1] else None, account=bridge._actor, ident=made.get(entry['year']),
                                            earlier=years.before(bridge._top, found, entry), beside=(years.FILE, 'backups', *(y['folder'] for y in found if y['folder'])))
    return made[found[-1]['year']]


def _share_into(bridge, root):
    """Copy this PC's workspace into root as the shared workspace. Returns its size in MB."""
    co = bridge._coord
    try:
        co.acquire(GLOBAL_SCOPES, 'Sharing the workspace')
    except OSError as exc:
        raise ValueError(f'The shared folder {root} cannot be reached ({exc}).') from exc
    try:
        ident = _share_years(bridge, root)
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
        if info.get('app') not in (replica.APP, *replica.SAME_APPS, *replica.PREVIOUS_APPS):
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
