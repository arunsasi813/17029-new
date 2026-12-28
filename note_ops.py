"""The operations of the page for review comments, switches, final remarks from the next month tag, shared tags and suggested matches.

entry_ops.OPS has them together with its own; each is called with the bridge, the request, the permissions and the subnominals the person is
limited to (None: all).
"""
import json

import accounts
import auto_remarks
import review
import shared_tags
import suggest
import switches

FOUND = 'manual suggest'  # the last suggestions, among the files of the bridge


def _json(q, key, empty):
    try:
        found = json.loads(q.get(key) or json.dumps(empty))
    except ValueError:
        found = None
    if not isinstance(found, type(empty)):
        raise ValueError('The request cannot be read.')
    return found


# ---- final remarks and review comments -----------------------------------------------------------------

def _add_remarks(b, q, perms, allowed):
    """New final remarks of an uploaded list: only those the last check found missing can be added."""
    given = {str(t): str(k or '') for t, k in _json(q, 'remarks', [])}
    with b._lock:
        found = {' '.join(t.split()) for t in (b._files.get('notes check') or {}).get('new', ())}
    if not given or {' '.join(t.split()) for t in given} - found:
        raise ValueError('Check the list first: only its new final remarks can be added here.')
    return accounts.add_remarks(b._data, list(given), b._actor, given)


def _switches(b, q, perms, allowed):
    return dict(switches.read(b._data), last=auto_remarks.last(b._data, allowed))


# ---- tags ------------------------------------------------------------------------------------------------

def _share_back(b, q, perms, allowed):
    return shared_tags.take_back(b._data, [tuple(x) for x in _json(q, 'rows', []) if isinstance(x, list) and len(x) == 2], b._actor, allowed)


# ---- suggested matches -------------------------------------------------------------------------------------

def _found(b, q):
    with b._lock:
        found = b._files.get(FOUND)
    if not found or q.get('sub') and found.stats['sub'] != str(q['sub']).strip().upper():
        raise ValueError('Look for matches first.')
    return found


def _suggest(b, q, perms, allowed):
    def look():
        found = suggest.find(b._data, q.get('sub', ''), q.get('tolerance'), q.get('kinds'), allowed, lambda text: b._say(dict(text=text)))
        with b._lock:
            old = b._files.get(FOUND)
            b._files[FOUND] = found
        if old:
            old.close()
        return suggest.page(found, dict(size=q.get('size', 25)))
    return b._start(look)


def _suggest_take(b, q, perms, allowed):
    if not str(q.get('sub') or '').strip():  # the lock is taken for it
        raise ValueError('Look for matches first.')
    found = _found(b, q)
    return b._start(suggest.take, b._data, found, q, q.get('reason', ''), b._actor, allowed)


def _suggest_export(b, q, perms, allowed):
    found = _found(b, q)
    dest = b._dialog(save=True, filename=f"17029_Suggested_Matches_{found.stats['sub']}.xlsx")
    return b._start(suggest.export, b._data, found, q, b._xlsx_path(dest)) if dest else None


OPS = {
    'review-save': lambda b, q, perms, allowed: review.save(b._data, q, b._actor),
    'switch-list': _switches,
    'switch-save': lambda b, q, perms, allowed: switches.save(b._data, q.get('name', ''), q.get('active', ''), b._actor),
    'notes-remarks': _add_remarks,
    'auto-remarks-look': lambda b, q, perms, allowed: b._start(auto_remarks.look, b._data, q.get('subs', ''), allowed),
    'auto-remarks-save': lambda b, q, perms, allowed: b._start(auto_remarks.save, b._data, q.get('subs', ''), q.get('proof'), b._actor, allowed),
    'share-look': lambda b, q, perms, allowed: b._start(shared_tags.look, b._data, q, allowed),
    'share-save': lambda b, q, perms, allowed: b._start(shared_tags.share, b._data, q, b._actor, allowed),
    'share-back': _share_back,
    'share-list': lambda b, q, perms, allowed: shared_tags.listing(b._data, q, allowed),
    'share-seen': lambda b, q, perms, allowed: shared_tags.seen(b._data, b._actor, allowed, q.get('sub', '')),
    'manual-suggest': _suggest,
    'manual-suggest-page': lambda b, q, perms, allowed: suggest.page(_found(b, q), q),
    'manual-suggest-lines': lambda b, q, perms, allowed: suggest.lines(b._data, _found(b, q), q.get('n', 0)),
    'manual-suggest-take': _suggest_take,
    'manual-suggest-export': _suggest_export,
}
