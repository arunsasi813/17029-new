"""Which write operations take which locks, and the Users & locks bridge operations.

The scopes follow the multi-user architecture plan: one lock per subnominal for work on that
subnominal, and a few global locks for workspace-wide inputs, configuration and settings.
Viewing, reports, exports, draft generation and single-line comments take no lock.
"""
import json
from contextlib import closing, contextmanager
from pathlib import Path

import coord
import datastore
import engine
import features
import people

# Operations that work on one subnominal named in the request.
SUB = {
    'pool-opening': 'Opening register', 'opening-total': 'Opening register', 'opening-delete': 'Opening delete',
    'next-tag': 'Next month tagging', 'ticket-recalculate': 'Reissue recalculation',
    'manual-preview': 'Manual reconciliation', 'manual-commit': 'Manual reconciliation',
    'manual-impact-post': 'Manual reco impact posting', 'manual-suggest-take': 'Suggested matches',
    'reco-generate': 'Reconciliation', 'reco-check': 'Reconciliation', 'reco-steps-check': 'Reconciliation', 'reco-steps-run': 'Reconciliation', 'reco-all-preview': 'Reconciliation', 'reco-all-approve': 'Reconciliation',
    'subnominal-save': 'Subnominal status',
    'ar-ccd': 'Breaking up Pending AR', 'new-lines-add': 'New lines',
    'entry-generate': 'Entry', 'gap-post': 'Difference with OF', **dict.fromkeys(('entry-allocate', 'entry-allocation-free', 'entry-allocation-none', 'entry-allocation-clear'), 'Allocation for entries'),
}
# Previews that keep the subnominal held while its screen stays open (released on leaving the
# screen, after 20 minutes without input, or when the user agrees to a request).
HOLD = {'manual-preview': 'manual', 'reco-check': 'reco', 'reco-steps-check': 'reco', 'reco-all-preview': 'reco'}
GROUP = {'manual-commit': 'manual', 'reco-generate': 'reco', 'reco-steps-run': 'reco', 'reco-all-approve': 'reco', 'reco-approve': 'reco'}
# Workspace-wide activities.
GLOBAL = {
    'upload': ('inputs', 'Input upload'), 'files-who': ('inputs', 'Users of earlier files'), 'activate': ('inputs', 'Input activation'),
    'originals-clear': ('inputs', 'Clearing uploaded originals'), 'archive-put': ('inputs', 'Archive'), 'archive-back': ('inputs', 'Archive'),
    'source-remove': ('inputs', 'Input removal'), 'files-load': ('inputs', 'Register upload'), 'ccd-diff-load': ('inputs', 'CCD difference'),
    'values-run': ('values', 'Computing registers'), 'emd-coupons': ('inputs', 'Coupons of EMD files'), 'register-month': ('inputs', 'Register month change'), 'register-remove': ('inputs', 'Register file removal'),
    **dict.fromkeys(('balance-file', 'balance-paste', 'balance-save'), ('balances', 'OF balances')), 'entry-find': ('inputs', 'Entries in the OF files'),
    'short-preview': ('short', 'Short / Over update'), 'short-commit': ('short', 'Short / Over update'),
    'short-configure': ('config', 'Short / Over settings'), 'ref-configure': ('config', 'LG/RAF settings'),
    'relation-save': ('config', 'Report relationships'), 'manual-tolerance-save': ('config', 'Manual Reco tolerance'),
    'side-save': ('config', 'Debit and credit subnominals'), 'sub-parts-save': ('config', 'Switches of a subnominal'), 'gap-limit-save': ('config', 'Largest monthly difference'), 'prepared-switch': ('config', 'Document 360 in advance'), 'closing-day-save': ('config', 'Closing day of a month'), 'report-logo-save': ('config', 'Logo of the reports'), 'switch-save': ('config', 'Switches of the workspace'), 'notes-remarks': ('config', 'Accounts and final remarks'),
    **dict.fromkeys(('input-review-save', 'input-review-change'), ('config', 'Comparisons of the file review')),
    **dict.fromkeys(('account-save', 'account-remove', 'remark-save', 'remark-add', 'remark-remove', 'review-save', 'sub-add', 'sub-remove', 'sub-from-of', 'layout-save'), ('config', 'Accounts and final remarks')),
    'mi-word-save': ('config', 'Words for Sale and Refund'),
    'limit-steps-save': ('config', 'Limits by the number of lines'),
    'look-save': ('config', 'Names and Overview'),
    'entry-option-save': ('config', 'Options of the entries'),
    **dict.fromkeys(('settings-group-save', 'settings-group-remove', 'settings-user-save', 'settings-user-remove', 'settings-staff-add', 'feature-save'), ('settings', 'Staff and features')),
    'settings-folder-save': ('settings', 'Data folder setting'),
    'storage-compact': ('settings', 'Storage clean-up'), 'storage-clean': ('settings', 'Storage clean-up'),
}
# Work on lines or entries named by their IDs: the subnominals are looked up (entry_ops.subs).
ENTRIES = {'tag-apply': 'Accounts on open lines', 'tag-give': 'Accounts on open lines', 'entry-ref': 'Entry', 'entry-clear': 'Entry', 'entry-cancel': 'Entry', 'gap-back': 'Difference with OF'}
UI_FILE = 'coord_ui.js'


def _subs(values):
    return sorted({coord.sub_scope(engine.normalize_sub(v)) for v in values if str(v).strip()})


def _pending_subs(home):
    import pool
    import sides
    with closing(pool.db(home)) as c:
        return [r[0] for r in c.execute("SELECT DISTINCT sub FROM item WHERE state='pending'" + sides.only(c))]


def _proposal_subs(home, key):
    import offsets
    keys = [k for k in (key.split(',') if isinstance(key, str) else key or []) if isinstance(k, str) and k]
    if not keys:
        return []
    with closing(offsets.connect(home)) as c:
        marks = ','.join('?' * len(keys))
        return [r[0] for r in c.execute(f'SELECT DISTINCT sub FROM offset_proposal WHERE id IN ({marks})', keys)]


def scopes_of(q):
    """[(subnominal, month)] a release is asked for: a list in scopes, or one in sub and period."""
    try:
        given = json.loads(q['scopes']) if q.get('scopes') else [[q.get('sub', ''), q.get('period', '')]]
        found = [(engine.normalize_sub(s), engine.period_key(p)) for s, p in given]
    except (TypeError, ValueError):
        found = []
    if not found or len(set(found)) != len(found) or len(found) > 500:
        raise ValueError('Choose the subnominals and months to add to the pool.')
    return found


def plan(bridge, op, q):
    """(scopes, activity, group, hold) for op, or None when it takes no lock."""
    home = bridge._data
    if op == 'pool-release':
        return _subs({s for s, _ in scopes_of(q)}), 'Monthly release', None, False
    if op in SUB:
        return _subs([q.get('sub', '')]), SUB[op], HOLD.get(op) or GROUP.get(op), op in HOLD
    if op in GLOBAL:
        scope, activity = GLOBAL[op]
        return [scope], activity, None, False
    if op == 'erase-apply':
        return sorted({scope for scope, _ in GLOBAL.values()}) + _subs([q.get('sub', '')]), 'Deleting data of a subnominal', None, False
    if op in ('restore-apply', 'year-delete', 'year-mend'):
        import pool
        with closing(pool.db(home)) as c:
            subs = [r[0] for r in c.execute('SELECT sub FROM scope')]
        return sorted({scope for scope, _ in GLOBAL.values()}) + _subs(subs), 'Restoring a backup' if op == 'restore-apply' else 'Financial year', None, False
    if op == 'part-add':
        return _subs((bridge._files.get('opening part') or {}).get('subs', ())), 'Documents of an opening', None, False
    if op == 'part-back':
        import opening_parts
        return _subs([opening_parts.sub_of(home, q.get('id'))]), 'Documents of an opening', None, False
    if op == 'ar-clear':
        subs = [q['sub']] if str(q.get('sub', '')).strip() else _pending_subs(home)
        return _subs(subs), 'Receivables breakup clearing', None, False
    if op == 'manual-take':
        import manual_items
        return _subs(manual_items.subs(home, q.get('sub', ''))), 'Manual items of released months', None, False
    if op == 'reco-approve':
        return _subs(_proposal_subs(home, q.get('key'))), 'Reconciliation', 'reco', False
    if op == 'opening-amend':
        entry = bridge._files.get('opening amendment')
        sub = entry[2] if isinstance(entry, tuple) and len(entry) > 2 else ''
        return _subs([sub]), 'Opening amendment', None, False
    if op in ('issue-take', 'issue-text', 'issue-lock'):
        import issue_work
        some = json.loads(q.get('sets') or '[]') if op == 'issue-take' else json.loads(q.get('uids') or '[]') if op == 'issue-text' and q.get('all') != '1' else None
        return _subs(issue_work.subs(home, q.get('id', ''), [u for x in some for u in x] if op == 'issue-take' else some)), 'Issue group', None, False
    if op == 'new-lines-undo':
        import new_lines
        return _subs([new_lines.sub_of(home, q.get('set', ''))]), 'New lines', None, False
    if op in ('mi-take', 'mi-take-all', 'mi-forget'):
        import invoice_ops
        return _subs(invoice_ops.subs(bridge, op, q)), 'Manual invoice file', None, False
    if op in ('line-split', 'line-join', 'ar-split'):
        import split
        return _subs([split.sub_of(home, q.get('uid', ''))]), 'Receivables split' if op == 'ar-split' else 'Line split', None, False
    if op == 'split-apply':
        return _subs((bridge._files.get('split check') or {}).get('subs', ())), 'Split of many lines', None, False
    if op == 'split-back':
        import bulk_split
        return _subs(bulk_split.subs(home, q.get('id', ''))), 'Split of many lines', None, False
    if op == 'reopen-apply':
        import reopen
        return _subs(reopen.subs(home, q.get('keys', ''))), 'Reopening offset cases', None, False
    if op == 'auto-remarks-save':
        return _subs(str(q.get('subs', '')).split(',')), 'Final remarks from the next month tag', None, False
    if op == 'notes-apply':
        return _subs((bridge._files.get('notes check') or {}).get('subs', ())), 'Bulk notes', None, False
    if op in ENTRIES:
        import entry_ops
        return _subs(entry_ops.subs(bridge, op, q)), ENTRIES[op], None, False
    if op == 'manual-add':
        return _subs([(bridge._files.get('manual month') or {}).get('sub', '')]), 'Adding exception lines', None, False
    return None


def run(bridge, op, q, body):
    """Run body() while holding the locks op needs. A job started by body keeps them until it ends."""
    found = plan(bridge, op, q)
    if not found or not found[0]:
        return body()
    scopes, activity, group, hold = found
    try:
        bridge._coord.acquire(scopes, activity, group=group)
    except OSError as exc:
        raise ValueError(unreachable(bridge._coord, exc)) from exc
    ticket = dict(scopes=scopes, hold=hold, moved=False)
    bridge._tl.ticket = ticket
    try:
        with datastore.fenced(bridge._coord.guard(scopes)):
            result = body()
    except BaseException:
        if not ticket['moved']:
            bridge._coord.finish(scopes, False)
        raise
    finally:
        bridge._tl.ticket = None
    if not ticket['moved']:
        bridge._coord.finish(scopes, hold and result is not None)
    return result


@contextmanager
def holding(bridge, scopes, activity):
    """Hold locks for a step of a job that takes them itself (computations.py)."""
    try:
        taken = bridge._coord.acquire(scopes, activity)
    except OSError as exc:
        raise ValueError(unreachable(bridge._coord, exc)) from exc
    try:
        with datastore.fenced(bridge._coord.guard(taken)):
            yield
    finally:
        bridge._coord.finish(taken, False)


def unreachable(c, exc):
    """Plain words for a lock file that could not be created or read."""
    if isinstance(exc, PermissionError) or getattr(exc, 'winerror', None) in (32, 33):
        return (f'A lock file in {c.root} is held open by another program (often antivirus or backup), and it stayed '
                f'busy for {int(coord.RETRY)} seconds. Nothing was changed. Try again; if this keeps happening, ask IT to '
                'exclude the folder from scanning.')
    return (f'The shared folder for locks ({c.root}) cannot be reached, so changes are paused. You can still view '
            f'everything. ({exc.strerror or exc})')


def bind(bridge, fn):
    """Hand the current call's locks to a background job: they are returned when it finishes."""
    ticket = getattr(bridge._tl, 'ticket', None)
    if not ticket or ticket['moved']:
        return fn
    ticket['moved'] = True

    def job(*args):
        ok = False
        try:
            with datastore.fenced(bridge._coord.guard(ticket['scopes'])):
                value = fn(*args)
            ok = True
            return value
        finally:
            bridge._coord.finish(ticket['scopes'], ticket['hold'] and ok)
    return job


def panel(bridge, op, q, perms):
    """Bridge operations of the Users & locks panel."""
    c = bridge._coord
    admin = perms['level'] == 'admin'
    if op == 'coord-status':
        result = c.status(q.get('page', ''), q.get('idle', 0))
        result.update(admin=admin, level=perms['level'], rights=features.token(perms), names=people.load(bridge._data), folder=getattr(bridge, '_coord_where', None))
        import shared_mode
        import year_ops
        result['service'] = bridge._desk.told()
        result['year'] = [year_ops.mine(bridge), year_ops.mark(bridge)]  # the one this app works in, and the latest: another PC may have closed one
        result['data'] = shared_mode.status(bridge, detail=admin and q.get('data') == '1')
        if admin and q.get('events') == '1':
            result['events'] = c.events(40)
        return result
    if op == 'coord-leave':
        return c.leave()
    if op == 'coord-request':
        if perms['level'] == 'viewer':
            raise ValueError('Viewer access is read-only; there is nothing to request.')
        return c.request(coord.check_scope(q.get('scope', '')))
    if op == 'coord-reply':
        return c.reply(coord.check_scope(q.get('scope', '')), q.get('session', ''), q.get('decision', ''))
    if op == 'coord-force':
        if not admin:
            raise ValueError('Only workspace administrators can force a release.')
        return c.force_release(coord.check_scope(q.get('scope', '')), q.get('reason', ''))
    if op in ('coord-data-share', 'coord-data-copy'):
        import shared_mode
        if not admin:
            raise ValueError('Only workspace administrators can share the workspace.')
        return shared_mode.share_now(bridge) if op == 'coord-data-share' else shared_mode.save_copy(bridge)
    if op in ('coord-shared-test', 'coord-shared-save', 'coord-shared-clear'):
        import shared_root
        if not admin:
            raise ValueError('Only workspace administrators can change the shared folder for locks.')
        if op == 'coord-shared-test':
            return shared_root.check(q.get('path', ''))['text']
        profile = getattr(bridge, '_shared_profile', None)
        if not profile:
            raise ValueError('This launch cannot save the shared folder setting. Use the normal launcher.')
        if op == 'coord-shared-save':
            return shared_root.save(q.get('path', ''), profile)
        return shared_root.clear(profile)
    raise ValueError('Unknown operation.')


def inject(html, folder=None):
    """Add the Users & locks panel script to the page without changing index.html."""
    path = Path(folder or Path(__file__).parent) / UI_FILE
    script = path.read_text(encoding='utf-8')
    if '</script>' in script.lower():
        raise RuntimeError('The Users & locks script must not contain a closing script tag.')
    tag = '<script id="coord-ui">' + script + '</script>'
    at = html.lower().rfind('</body>')
    return html[:at] + tag + html[at:] if at >= 0 else html + tag
