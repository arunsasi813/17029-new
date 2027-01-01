"""Each operation has one name, one place that does it and one level: a new one cannot take the name of another."""
import ast
import collections
import json
import unittest
from contextlib import closing
from pathlib import Path

import entry_ops
import workspace
from testkit import App

HERE = Path(__file__).parent


def _keys(node):
    """The keys a dict is written with, also those of **dict.fromkeys((...)) and of **module.OPS in it."""
    for k, v in zip(node.keys, node.values):
        if isinstance(k, ast.Constant):
            yield k.value
        elif k is None and isinstance(v, ast.Call) and getattr(v.func, 'attr', '') == 'fromkeys' and isinstance(v.args[0], (ast.Tuple, ast.List)):
            yield from (x.value for x in v.args[0].elts if isinstance(x, ast.Constant))
        elif k is None and isinstance(v, ast.Attribute) and v.attr == 'OPS' and isinstance(v.value, ast.Name):
            yield from getattr(entry_ops, v.value.id).OPS


class Names(App):
    def level(self, level, subs='*'):
        with closing(workspace.connect(self.home, workspace.account())) as c, c:
            c.execute('UPDATE access_group SET level=?,subs=? WHERE name=(SELECT group_name FROM access_user WHERE account=?)', (level, subs, workspace.account()))

    def test_no_name_twice(self):
        for file in ('entry_ops.py', 'features.py', 'coord_ops.py', 'jobs.py'):
            for node in ast.walk(ast.parse((HERE / file).read_text(encoding='utf-8'))):
                if isinstance(node, ast.Dict):
                    self.assertEqual([k for k, n in collections.Counter(_keys(node)).items() if n > 1], [], f'{file}, line {node.lineno}')
        for a, b in (('READ', 'WRITE'), ('READ', 'ADMIN'), ('WRITE', 'ADMIN')):
            self.assertEqual(getattr(workspace, a) & getattr(workspace, b), set(), (a, b))

    def test_both_layouts_can_be_saved(self):
        """Those of the entry file by an administrator, those of the Exception Pool by everyone."""
        self.scope('M164'); self.op('layout-save', columns=json.dumps([['Entry', '<ENTRY>'], ['Account', '<NOMINAL>'], ['Sub', '<SUBNOMINAL>'], ['Value', '<AMOUNT>']])); self.assertEqual([x[0] for x in self.op('accounts-read')['layout']], ['Entry', 'Account', 'Sub', 'Value'])
        spec = json.dumps(dict(columns=[['doc', 'Ticket']])); self.op('pool-layout-save', kind='screen', name='Office', spec=spec)
        self.level('operator', 'M164'); self.op('pool-layout-save', kind='screen', name='Mine', spec=spec, use='me'); self.refused('administrator', 'pool-layout-save', kind='screen', name='All', spec=spec, use='all'); self.refused('administrator', 'layout-save', columns='[]')
        self.level('viewer'); self.assertTrue(self.op('pool-layout-save', kind='screen', name='Seen', spec=spec, use='me'))


if __name__ == '__main__':
    unittest.main()
