"""The limits and the cases above them through the bridge (limits.py). Part of the operations of entry_ops.py."""
import json

import limits


def _admin(perms):
    return perms['level'] == 'admin'


OPS = {
    'limit-steps': lambda b, q, perms, allowed: limits.read(b._data),
    'limit-steps-save': lambda b, q, perms, allowed: limits.save(b._data, q.get('kind'), json.loads(q.get('steps') or '[]'), q.get('reason', ''), b._actor),
    'limit-ask': lambda b, q, perms, allowed: limits.ask(b._data, q, b._actor, _admin(perms), allowed),
    'limit-decide': lambda b, q, perms, allowed: limits.decide(b._data, q.get('case'), q.get('yes') == '1', q.get('answer', ''), b._actor),
    'limit-withdraw': lambda b, q, perms, allowed: limits.withdraw(b._data, q.get('case'), b._actor, _admin(perms)),
    'limit-cases': lambda b, q, perms, allowed: limits.cases(b._data, b._actor, _admin(perms), allowed),
    'limit-lines': lambda b, q, perms, allowed: limits.lines(b._data, q.get('case'), allowed),
}
