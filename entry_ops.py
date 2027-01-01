"""The bridge operations of accounts, the list of final remarks, accounts on open lines, entries, the difference with OF, and saved reports.

desktop.Bridge calls run() after it checked the permission of the operation (workspace.py) and with
the locks of coord_ops.plan(). What the user picked or checked is kept in bridge._files.
"""
import json
from contextlib import closing

import accounts
import actions
import allocations
import balances
import datastore
import dated
import emd
import engine as e
import entries
import holding
import invoice_ops
import issue_ops
import issue_work
import guide
import layouts
import limit_ops
import new_lines
import origin
import lookup
import note_ops
import of_gap
import offsets
import pool
import register_values
import switches
import tagging
import workspace

LIST, CHECK, CHANGES = 'accounts list', 'accounts check', 'report comparison'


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


# ---- accounts and final remarks ----------------------------------------------------------------------------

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
    return b._start(lambda: tagging.template(b._data, b._xlsx_path(dest), q.get('sub', ''), q.get('period', ''), q.get('doc', ''), q.get('remark', ''), q.get('only') or 'all', chosen, q.get('account', ''), beside(perms)))


def _keep(b, data, named=True):
    """Keep a list that was read, and say what is in it."""
    data['named'] = named
    with b._lock:
        b._files[LIST] = data
        b._files.pop(CHECK, None)
    return dict(name=data['name'], rows=len(data['rows']), headers=data['headers'][:40])


def _file(b, q, perms, allowed):
    path = b._dialog(slot='Notes list')
    return b._start(lambda: _keep(b, b.read_list(path, tagging.SHEET))) if path else None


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
            b._copies = datastore.own_folder('copies')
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


# ---- what the registers held for the open documents ---------------------------------------------------

def hidden(perms):
    """What is left out of the values because this person's screen or part of it is switched off."""
    off = perms['off']
    return {k for k, r in register_values.REGISTERS.items() if r[2] in off} | {k for k, part in (('reissue', 'reissue.view'), ('conjunction', 'pool.conjunction'), ('others', 'pool.others')) if part in off}


def beside(perms):
    """What is left out of the values beside open lines, None when this person does not see any."""
    return hidden(perms) if 'pool.registers' not in perms['off'] else None


def _values_options(b, q, perms, allowed):
    """What the screen starts with: the active subnominals whose reissues this person may recalculate, and the EMD files whose coupons are not read yet."""
    with closing(pool.db(b._data)) as p, closing(e.db(b._data)) as c:
        emd.schema(c)
        subs = [r[0] for r in p.execute('SELECT sub FROM scope WHERE active=1 ORDER BY sub')]
        return dict(subs=[s for s in subs if allowed is None or s in allowed], unread=len(emd.unread(c)))


def _save_by(b, long=False):
    """What runs a save of a job that saves by itself: on the latest shared data, on a shared workspace."""
    return (lambda label, fn: b._sharing.run(label, fn, long=long)) if b._sharing else (lambda label, fn: fn())


def _values_run(b, q, perms, allowed):
    def work():
        return register_values.compute(b._data, q, b._actor, allowed, _save_by(b), b._say)
    work.saves_itself = True  # a short save at the end
    return b._start(work)


def _values_export(b, q, perms, allowed):
    dest = b._dialog(save=True, filename='17029_Registers' + ('_' + q['sub'].strip().upper() if q.get('sub', '').strip() else '') + '.xlsx')
    return b._start(register_values.export, b._data, q, b._xlsx_path(dest), hidden(perms)) if dest else None


def _coupons(b, q, perms, allowed):
    """The coupons of EMD files an earlier version loaded, read from their stored originals."""
    def work():
        found, lost = emd.read_coupons(b._data, _save_by(b, True), b._say)
        return dict(files=found, lost=lost)
    work.saves_itself = True  # a save for each file
    return b._start(work)


def _both(perms):
    """The subnominals this person works on, in both tabs."""
    import workspace
    return workspace.scope_set(perms)


def _balance_template(b, q, perms, allowed):
    month = q.get('month', '').strip()
    dest = b._dialog(save=True, filename='17029_OF_Balances' + ('_' + month if month else '') + '.xlsx')
    return b._start(balances.template, b._data, b._xlsx_path(dest), month, allowed) if dest else None


def _balance_file(b, q, perms, allowed):
    path = b._dialog(slot='Balances')
    return b._start(balances.from_file, b._data, path, q.get('month', ''), b._actor, _both(perms)) if path else None


def _options(b):
    r = switches.read(b._data, switches.ENTRIES)
    return dict(options=[dict(name=n, text=switches.NAMES[n][0], on=r['on'][n], usual=switches.NAMES[n][1]) for n in switches.ENTRIES], history=r['history'])


def _option_save(b, q, perms, allowed):
    """Switch an option of the entries. When allocation is switched on, the transfers that wait get their lines at once."""
    def work():
        switches.save(b._data, q.get('name', ''), q.get('active', ''), b._actor, switches.ENTRIES)
        found = 0
        if str(q.get('active')) == '1' and q.get('name') in (holding.ALLOCATE, allocations.AUTO):
            with closing(offsets.connect(b._data)) as c, c:
                c.execute('BEGIN IMMEDIATE')
                found = allocations.settle(c)
        return dict(_options(b), kept=found)
    return b._start(work)


OPS = {
    'balance-list': lambda b, q, perms, allowed: balances.listing(b._data, allowed),
    'balance-template': _balance_template, 'balance-file': _balance_file, 
    'balance-paste': lambda b, q, perms, allowed: b._start(balances.pasted, b._data, q.get('text', ''), q.get('month', ''), b._actor, _both(perms)),
    'balance-save': lambda b, q, perms, allowed: b._start(balances.typed, b._data, _json(q, 'items', []), b._actor, _both(perms)),
    'entry-find': lambda b, q, perms, allowed: b._start(entries.look, b._data, b._say),
    'values-options': _values_options, 'values-run': _values_run, 'values-export': _values_export, 'emd-coupons': _coupons,
    'values-summary': lambda b, q, perms, allowed: register_values.summary(b._data, q, hidden(perms)),
    'values-list': lambda b, q, perms, allowed: register_values.rows(b._data, _numbers(q), hidden(perms)),
    'values-page': lambda b, q, perms, allowed: dict(rows=register_values.page(b._data, _json(q, 'lines', []), hidden(perms))),  # not a job, which would keep others waiting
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
    'entry-allocations': lambda b, q, perms, allowed: allocations.listing(b._data, _numbers(q), allowed),
    'entry-allocation': lambda b, q, perms, allowed: allocations.detail(b._data, q, allowed),
    'entry-allocate': lambda b, q, perms, allowed: b._start(allocations.allocate, b._data, q, b._actor, allowed),
    'entry-allocation-free': lambda b, q, perms, allowed: b._start(allocations.release, b._data, q, b._actor, allowed),
    'entry-allocation-none': lambda b, q, perms, allowed: b._start(allocations.leave, b._data, q, b._actor, allowed),
    'entry-allocation-clear': lambda b, q, perms, allowed: b._start(allocations.clear, b._data, q, b._actor, allowed),
    'entry-options': lambda b, q, perms, allowed: _options(b),
    'entry-option-save': _option_save,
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
    'dated-compare': _compare, 'dated-changes': _changes, 'dated-changes-export': _changes_export, **note_ops.OPS, **issue_ops.OPS, **issue_work.OPS, **invoice_ops.OPS, **limit_ops.OPS, **new_lines.OPS, **actions.OPS, **layouts.OPS, **origin.OPS, **guide.OPS,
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
