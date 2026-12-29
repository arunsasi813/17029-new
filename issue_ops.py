"""The operations of the page for issue groups (issue_groups.py) and attachments (attachments.py). entry_ops.OPS has them with its own; each is called
with the bridge, the request, the permissions and the subnominals the person is limited to. A group changes no line, so it can hold lines of any
subnominal, whoever opens it."""
import json
import os
import sys

import attachments
import issue_groups


def _admin(perms):
    return perms['level'] == 'admin'


def _links(q):
    try:
        found = json.loads(q.get('links') or '[]')
    except ValueError:
        found = None
    if not isinstance(found, list) or not all(isinstance(x, list) and len(x) in (2, 3) for x in found):
        raise ValueError('The request cannot be read.')
    return found


def _export(b, q, perms, allowed):
    name = f'17029_{issue_groups.name(issue_groups._number(q["id"]))}.xlsx' if q.get('id') else '17029_Issue_Groups.xlsx'
    dest = b._dialog(save=True, filename=name)
    return b._start(issue_groups.export, b._data, dict(q, me=b._actor), b._xlsx_path(dest), lambda text: b._say(dict(text=text))) if dest else None


def _attach(b, q, perms, allowed):
    files = b._dialog(slot='Attachment', multiple=True)
    return b._start(attachments.add, b._data, q.get('kind'), q.get('key'), files, b._actor, q.get('note', ''), lambda text: b._say(dict(text=text))) if files else None


def _open(b, q, perms, allowed):
    if sys.platform != 'win32':
        raise ValueError('Files are opened on Windows only. Save a copy instead.')
    path = attachments.view(b._data, q.get('id'))
    os.startfile(str(path))
    return dict(name=path.name)


def _save(b, q, perms, allowed):
    name = attachments.name_of(b._data, q.get('id'))
    dest = b._dialog(save=True, filename=name)
    ending = os.path.splitext(name)[1]
    return b._start(attachments.save, b._data, q.get('id'), dest if dest.suffix or not ending else dest.with_suffix(ending)) if dest else None


OPS = {
    'issue-list': lambda b, q, perms, allowed: issue_groups.listing(b._data, dict(q, me=b._actor)),
    'issue-names': lambda b, q, perms, allowed: issue_groups.names(b._data),
    'issue-read': lambda b, q, perms, allowed: issue_groups.detail(b._data, q),
    'issue-about': lambda b, q, perms, allowed: issue_groups.about(b._data, q),
    'issue-export': _export,
    'issue-save': lambda b, q, perms, allowed: issue_groups.save(b._data, q, b._actor),
    'issue-state': lambda b, q, perms, allowed: issue_groups.close(b._data, q.get('id'), q.get('state'), q.get('text', ''), b._actor),
    'issue-say': lambda b, q, perms, allowed: issue_groups.say(b._data, q.get('id'), q.get('text'), b._actor),
    'issue-unsay': lambda b, q, perms, allowed: issue_groups.unsay(b._data, q.get('note'), b._actor, _admin(perms)),
    'issue-add': lambda b, q, perms, allowed: issue_groups.add(b._data, q.get('id'), q, b._actor),
    'issue-drop': lambda b, q, perms, allowed: issue_groups.drop(b._data, q.get('id'), _links(q), b._actor),
    'attach-list': lambda b, q, perms, allowed: attachments.listing(b._data, q.get('kind'), q.get('key')),
    'attach-add': _attach,
    'attach-paste': lambda b, q, perms, allowed: attachments.paste(b._data, q.get('kind'), q.get('key'), q.get('name'), q.get('data'), b._actor, q.get('note', '')),
    'attach-open': _open,
    'attach-save': _save,
    'attach-remove': lambda b, q, perms, allowed: attachments.remove(b._data, q.get('id'), b._actor, _admin(perms)),
}
