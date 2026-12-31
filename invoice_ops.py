"""The manual invoice file through the bridge (manual_invoices.py). Part of the operations of entry_ops.py.

The file that is open belongs to the window: its lines are kept in memory, by the Bridge, until another file is read.
"""
import json
import shutil
from pathlib import Path
from uuid import uuid4

import datastore
import manual_invoices as mi

SLOT = 'Manual invoices'


def _data(b):
    with b._lock:
        found = b._files.get('manual invoices')
    if not found:
        raise ValueError('Choose the manual invoice file first.')
    return found


def _file(b, q, perms, allowed):
    path = b._dialog(slot=SLOT)
    if not path:
        return None

    def go():
        with b._lock:
            if not hasattr(b, '_lists'):
                b._lists = datastore.own_folder('lists')
        copy = Path(b._lists.name) / uuid4().hex / path.name  # so that what is kept with the uploaded files is what was read
        copy.parent.mkdir()
        shutil.copyfile(path, copy)
        found = mi.sheets(copy)
        with b._lock:
            b._files['manual invoice book'] = copy
            b._files.pop('manual invoices', None)
        return dict(name=copy.name, sheets=found)
    return b._start(go)


def _read(b, q, perms, allowed):
    with b._lock:
        path = b._files.get('manual invoice book')
    if not path:
        raise ValueError('Choose the manual invoice file first.')

    def go():
        data = mi.read(b._data, path, json.loads(q.get('sheets') or '[]'), b._say)
        with b._lock:
            b._files['manual invoices'] = data
        return mi.overview(b._data, data, q, allowed)
    return b._start(go)


def subs(b, op, q):
    """The subnominals an operation changes, for the locks."""
    if op == 'mi-forget':
        return mi.subs_of(b._data, roots=json.loads(q.get('roots') or '[]'))
    if op == 'mi-take-all':
        return mi.subs_in(b._data, _data(b))
    return mi.subs_of(b._data, uids=[q.get('uid', '')])


OPS = {
    'mi-file': _file,
    'mi-read': _read,
    'mi-list': lambda b, q, perms, allowed: mi.overview(b._data, _data(b), q, allowed),
    'mi-invoice': lambda b, q, perms, allowed: mi.invoice(b._data, _data(b), q.get('key', ''), allowed),
    'mi-words': lambda b, q, perms, allowed: mi.words(b._data),
    'mi-word-save': lambda b, q, perms, allowed: mi.save_words(b._data, json.loads(q.get('words') or '{}'), b._actor),
    'mi-take': lambda b, q, perms, allowed: b._start(lambda: mi.take(b._data, _data(b) if q.get('file') == '1' else None, q, b._actor, allowed)),
    'mi-take-all': lambda b, q, perms, allowed: b._start(lambda: mi.take_all(b._data, _data(b), q, b._actor, allowed, b._say)),
    'mi-kept': lambda b, q, perms, allowed: mi.kept(b._data, q, allowed),
    'mi-kept-lines': lambda b, q, perms, allowed: mi.kept_lines(b._data, q.get('root', ''), allowed),
    'mi-forget': lambda b, q, perms, allowed: mi.forget(b._data, json.loads(q.get('roots') or '[]'), b._actor, allowed),
}
