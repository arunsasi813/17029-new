"""The bridge operations of accounts, the Remarks list, accounts on open lines, entries, the difference with OF, and saved reports.

desktop.Bridge calls run() after it checked the permission of the operation (workspace.py) and with
the locks of coord_ops.plan(). What the user picked or checked is kept in bridge._files.
"""
import json
import shutil
from tempfile import TemporaryDirectory

import accounts
import dated
import engine as e
import entries
import lookup
import of_gap
import register_match
import tagging
import workspace

LIST, CHECK, CHANGES, COMPARED, PLANNED = 'accounts list', 'accounts check', 'report comparison', 'registers compared', 'registers planned'


def _numbers(q):
    return dict(q, page=q.get('page', 0), size=q.get('size', 25))


def _json(q, key, empty):
    try:
        value = json.loads(q.get(key) or json.dumps(empty))
    except ValueError:
        value = None
    if not isinstance(value, type(empty)):
        raise ValueError('Invalid request.')
    return value


# ---- accounts and remarks ----------------------------------------------------------------------------

def _save(fn, *keys):
    """An administrator's change of one list."""
    return lambda b, q, perms, allowed: fn(b._data, *(q if k == '*' else q.get(k, '') for k in keys), b._actor)


# ---- accounts on open lines --------------------------------------------------------------------------

def _template(b, q, perms, allowed):
    if allowed is not None:
        workspace.require_scope(perms, q.get('sub', ''))
    dest = b._dialog(save=True, filename='17029_Accounts' + ('_' + q['sub'].strip().upper() if q.get('sub', '').strip() else '') + '.xlsx')
    if not dest:
        return None
    chosen = _json(q, 'chosen', []) if 'chosen' in q else None  # every account
    return b._start(lambda: tagging.template(b._data, b._xlsx_path(dest), q.get('sub', ''), q.get('period', ''), q.get('doc', ''), q.get('remark', ''), q.get('only') or 'all', chosen, q.get('account', '')))


def _keep(b, data, named=True):
    """Keep a list that was read, and say what is in it."""
    data['named'] = named
    with b._lock:
        b._files[LIST] = data
        b._files.pop(CHECK, None)
    return dict(name=data['name'], rows=len(data['rows']), headers=data['headers'][:40])


def _file(b, q, perms, allowed):
    path = b._dialog(slot='Notes list')
    return b._start(lambda: _keep(b, lookup.read_file(path, tagging.SHEET))) if path else None


def _paste(b, q, perms, allowed):
    text = q.get('text', '')
    first = text.strip('\r\n').split('\n', 1)[0].split('\t')
    if not tagging.has_heads(first):
        raise ValueError('Copy the cells together with their headings (Line ID, Entry, …).')
    return _keep(b, lookup.read_text(text, True))


def _kept(b):
    with b._lock:
        data = b._files.get(LIST)
    if not data:
        raise ValueError('Choose the filled Excel list or paste its cells first.')
    return data


def _check(b, q, perms, allowed):
    data = _kept(b)

    def look():
        found = tagging.check(b._data, data, allowed)
        with b._lock:
            b._files[CHECK] = dict(proof=found['proof'], subs=found['subs'])
        return dict(found, name=data['name'])
    return b._start(look)


def _apply(b, q, perms, allowed):
    data = _kept(b)
    with b._lock:
        checked = b._files.get(CHECK)
    if not checked or checked['proof'] != q.get('proof'):
        raise ValueError('Check the list first.')
    return b._start(tagging.apply, b._data, data, checked['proof'], b._actor, allowed)


def uids(q):
    return [x for x in q.get('uids', '').split(',') if x.strip()]


def _give(b, q, perms, allowed):
    return b._start(tagging.give, b._data, uids(q), dict(q, amounts=_json(q, 'amounts', []), filter=_json(q, 'filter', {})), b._actor, allowed)


# ---- entries -----------------------------------------------------------------------------------------

def _wish(q):
    return dict(_numbers(q), accounts=_json(q, 'accounts', []), skip=_json(q, 'skip', []))


def _export(b, q, perms, allowed):
    dest = b._dialog(save=True, filename=entries.file_name(b._data, q.get('id'), allowed))
    return b._start(entries.export, b._data, q.get('id'), b._xlsx_path(dest), allowed) if dest else None


def _export_list(b, q, perms, allowed):
    dest = b._dialog(save=True, filename='17029_Entries' + ('_' + q['sub'].strip().upper() if q.get('sub', '').strip() else '') + '.xlsx')
    return b._start(entries.export_list, b._data, q, b._xlsx_path(dest), allowed) if dest else None


# ---- reports saved as on a date ----------------------------------------------------------------------

def _temp(b):
    """A folder of this run of the app for files fetched from the share and for comparisons; deleted when the app closes."""
    with b._lock:
        if not getattr(b, '_copies', None):
            b._copies = TemporaryDirectory(prefix='project17029-copies-')
        return b._copies.name


def _dated_export(b, q, perms, allowed):
    dest = b._dialog(save=True, filename=f"17029_Report_{str(q.get('id', '')).strip().upper()}.xlsx")
    return b._start(dated.export, b._data, q.get('id'), b._xlsx_path(dest), _temp(b)) if dest else None


def _compare(b, q, perms, allowed):
    def work():
        with b._lock:
            b._files.pop(CHANGES, None)
        found = dated.compare(b._data, q.get('then'), q.get('now'), _temp(b), b._say)
        with b._lock:
            b._files[CHANGES] = found
        return found
    return b._start(work)


def _compared(b):
    found = b._files.get(CHANGES)
    if not found:
        raise ValueError('Compare the two reports again.')
    return found


def _changes(b, q, perms, allowed):
    _compared(b)
    return dated.changes(b._data, _temp(b), _numbers(q))


def _changes_export(b, q, perms, allowed):
    found = _compared(b)
    dest = b._dialog(save=True, filename=f"17029_Changes_{found['then']['id']}_to_{found['now']['id']}.xlsx")
    return b._start(dated.export_changes, b._data, _temp(b), found, b._xlsx_path(dest)) if dest else None


# ---- the open lines against the registers ------------------------------------------------------------

def hidden(perms):
    """The registers whose screen is switched off for this person."""
    return {k for k, r in register_match.REGISTERS.items() if r[3] in perms['off']} | ({'reissue'} if 'reissue.view' in perms['off'] else set())


def _match_run(b, q, perms, allowed):
    def work():
        with b._lock:
            before = b._files.pop(COMPARED, None)
            b._files.pop(PLANNED, None)
        if before:
            shutil.rmtree(before['place'], ignore_errors=True)
        state = register_match.compute(b._data, q, _temp(b), hidden(perms), b._say)
        with b._lock:
            b._files[COMPARED] = state
        return {k: v for k, v in state.items() if k not in ('place', 'names', 'stamp')}
    return b._start(work)


def _compared_with(b):
    with b._lock:
        state = b._files.get(COMPARED)
    if not state:
        raise ValueError('Compute the registers first.')
    return state


def _match_check(b, q, perms, allowed):
    state = _compared_with(b)

    def look():
        found = register_match.check(b._data, state, q, allowed, b._say)
        with b._lock:
            b._files[PLANNED] = dict(q=q, proofs=found['proofs'], subs=found['subs'], place=state['place'])
        return {k: v for k, v in found.items() if k != 'proofs'}
    return b._start(look)


def _match_give(b, q, perms, allowed):
    state = _compared_with(b)
    with b._lock:
        plan = b._files.pop(PLANNED, None)
    if not plan or plan['place'] != state['place']:
        raise ValueError('Check the documents first.')
    save = b._sharing.run if b._sharing else (lambda label, fn: fn())

    def giving():
        return register_match.give(b._data, state, plan['q'], plan['proofs'], b._actor, allowed, save, b._say)
    giving.saves_itself = True  # a long list is several saves
    return b._start(giving)


def _match_export(b, q, perms, allowed):
    state = _compared_with(b)
    dest = b._dialog(save=True, filename='17029_Registers' + ('_' + state['sub'] if state['sub'] else '') + '.xlsx')
    return b._start(register_match.export, b._data, state, q, b._xlsx_path(dest)) if dest else None


def _match_accounts_export(b, q, perms, allowed):
    state = _compared_with(b)
    dest = b._dialog(save=True, filename='17029_Accounts_From_Registers.xlsx')
    return b._start(register_match.proposal, b._data, state, q, b._xlsx_path(dest), allowed) if dest else None


OPS = {
    'match-options': lambda b, q, perms, allowed: register_match.options(b._data),
    'match-accounts': lambda b, q, perms, allowed: register_match.save_accounts(b._data, _json(q, 'accounts', {}), b._actor, _json(q, 'turned', {})),
    'match-run': _match_run,
    'match-list': lambda b, q, perms, allowed: register_match.rows(_compared_with(b), _numbers(q)),
    'match-check': _match_check, 'match-give': _match_give, 'match-export': _match_export, 'match-accounts-export': _match_accounts_export,
    'match-page': lambda b, q, perms, allowed: register_match.page(b._data, _json(q, 'docs', []), hidden(perms)),  # not a job, which would keep others waiting
    'accounts-lists': lambda b, q, perms, allowed: accounts.lists(b._data),
    'accounts-read': lambda b, q, perms, allowed: accounts.read(b._data),
    'account-save': _save(accounts.save_account, '*'),
    'account-remove': _save(accounts.remove_account, 'key'),
    'remark-save': _save(accounts.save_remark, '*'),
    'remark-add': lambda b, q, perms, allowed: accounts.add_remarks(b._data, _json(q, 'texts', []), b._actor),
    'remark-remove': _save(accounts.remove_remark, 'key'),
    'sub-add': _save(accounts.save_subs, 'text'),
    'sub-remove': _save(accounts.remove_sub, 'code'),
    'sub-from-of': lambda b, q, perms, allowed: b._start(accounts.subs_from_of, b._data, b._actor, b._say),
    'layout-save': lambda b, q, perms, allowed: accounts.save_layout(b._data, _json(q, 'columns', []), b._actor),
    'tag-template': _template, 'tag-file': _file, 'tag-paste': _paste, 'tag-check': _check, 'tag-apply': _apply, 'tag-give': _give,
    'tag-count': lambda b, q, perms, allowed: tagging.fitting(b._data, q),
    'tag-read': lambda b, q, perms, allowed: tagging.read(b._data, q.get('uid', ''), allowed),
    'tag-summary': lambda b, q, perms, allowed: tagging.summary(b._data, q.get('sub', '')),
    'entry-preview': lambda b, q, perms, allowed: b._start(entries.preview, b._data, _wish(q), allowed),
    'entry-generate': lambda b, q, perms, allowed: b._start(entries.generate, b._data, _wish(q), q.get('proof'), b._actor, allowed),
    'entry-list': lambda b, q, perms, allowed: entries.listing(b._data, _numbers(q), allowed),
    'entry-detail': lambda b, q, perms, allowed: entries.detail(b._data, _numbers(q), allowed),
    'entry-export': _export, 'entry-list-export': _export_list,
    'entry-ref': lambda b, q, perms, allowed: b._start(entries.set_ref, b._data, q.get('ref', ''), b._actor, allowed, q.get('id', '')),
    'entry-clear': lambda b, q, perms, allowed: b._start(entries.clear, b._data, q.get('id'), q.get('tolerance', ''), b._actor, allowed),
    'entry-cancel': lambda b, q, perms, allowed: b._start(entries.cancel, b._data, q.get('id'), q.get('reason', ''), b._actor, allowed),
    'entry-incoming': lambda b, q, perms, allowed: entries.incoming(b._data, _numbers(q), allowed),
    'entry-incoming-detail': lambda b, q, perms, allowed: entries.incoming_detail(b._data, _numbers(q), allowed),
    'entry-seen': lambda b, q, perms, allowed: entries.seen(b._data, q.get('id'), q.get('sub', ''), b._actor, allowed),
    'entry-todo': lambda b, q, perms, allowed: entries.todo(b._data, allowed),
    'gap-list': lambda b, q, perms, allowed: of_gap.listing(b._data, allowed),
    'gap-read': lambda b, q, perms, allowed: of_gap.read(b._data, q.get('sub', ''), allowed),
    'gap-post': lambda b, q, perms, allowed: b._start(lambda: of_gap.post(b._data, q.get('sub', ''), q.get('kinds', '').split(','), q.get('reason', ''), b._actor, allowed, perms['level'] == 'admin', q.get('proof'))),
    'gap-back': lambda b, q, perms, allowed: b._start(of_gap.take_back, b._data, q.get('id'), q.get('reason', ''), b._actor, allowed),
    'gap-limit': lambda b, q, perms, allowed: of_gap.limit_info(b._data),
    'gap-limit-save': lambda b, q, perms, allowed: of_gap.save_limit(b._data, q.get('maximum', ''), q.get('reason', ''), b._actor),
    'dated-list': lambda b, q, perms, allowed: dated.listing(b._data),
    'dated-save': lambda b, q, perms, allowed: b._start(dated.save, b._data, q, b._actor, b._say),
    'dated-read': lambda b, q, perms, allowed: dated.read(b._data, _numbers(q), _temp(b)),
    'dated-export': _dated_export,
    'dated-remove': lambda b, q, perms, allowed: dated.remove(b._data, q.get('id'), q.get('reason', ''), b._actor),
    'dated-compare': _compare, 'dated-changes': _changes, 'dated-changes-export': _changes_export,
}


OPEN = {'entry-detail', 'entry-export', 'entry-incoming-detail', 'gap-read'}


def run(bridge, op, q, perms, allowed):
    """Reading is open to everybody, as in the pool. An operator's lists hold the subnominals assigned to them, a viewer's hold all."""
    if op in OPEN or perms['level'] == 'viewer' and op != 'entry-todo':  # a viewer has nothing to do
        allowed = None
    return OPS[op](bridge, q, perms, allowed)


def subs(bridge, op, q):
    """The subnominals an operation works on, for its locks; None when it is not one of these."""
    home = bridge._data
    if op == 'tag-apply':
        return (bridge._files.get(CHECK) or {}).get('subs', ())
    if op == 'match-give':
        return (bridge._files.get(PLANNED) or {}).get('subs', ())
    if op == 'tag-give':
        given = str(_json(q, 'filter', {}).get('sub') or '').strip()
        return [e.normalize_sub(given)] if given else tagging.subs_of(home, uids(q))
    if op == 'entry-ref':
        return entries.sub_of(home, [name for name, _ in entries.listed_refs(q.get('ref', ''), q.get('id', ''))])
    if op in ('entry-clear', 'entry-cancel'):
        return entries.sub_of(home, q.get('id'))
    if op == 'gap-back':
        return of_gap.sub_of(home, q.get('id'))
    return None
