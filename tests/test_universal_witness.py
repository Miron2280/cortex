"""Replay real Git changes. No model or online service required."""

import json
from tests.test_local import RepoCase
from cortex.navigator import call
from cortex.index.store import index


class Witness(RepoCase):
    def version(self, **changes):
        for path, body in changes.items():
            target = self.repo / (path.replace('__', '.') + '.py')
            if body is None:
                target.unlink()
            else:
                target.write_text(body, encoding='utf8')
        self.git('add', '.')
        self.git('commit', '-qm', 'delta')
        self.sha = self.refresh()['sha']

    def setUp(self):
        super().setUp()
        self.version(
            entry='from logic import total\ndef charge(): return total()',
            logic='from prices import price\ndef total(): return price()',
            prices='def price(): return 42',
            test_price='from prices import price\ndef test_price(): assert price()==42',
        )

    def op(self, operation='recheck', **kw):
        return call(
            self.db,
            'workbench',
            'demo',
            operation=operation,
            params=dict(task='cart', label='invoice', **kw),
        )

    def pin(self, **kw):
        return self.op('pin_scope', path='entry.py', symbol='charge', expected_sha=self.sha, **kw)

    def test_dependency_changes_without_touching_the_caller(self):
        first = self.pin()
        self.assertEqual(first['tracked'], 3)
        self.assertIn('test_price.py', first['checks'])
        self.version(unrelated='def unrelated(): pass')
        self.assertEqual(self.op()['status'], 'UNCHANGED_SCOPE')
        self.version(prices='def price(): return 99')
        result = self.op()
        self.assertEqual(result['status'], 'RECHECK')
        self.assertEqual(result['changes']['nodes_changed'], ['prices.py::price'])
        self.assertEqual(result['candidate_checks'], ['test_price.py'])
        self.assertEqual(
            result['changes']['why'], [['entry.py::charge', 'logic.py::total', 'prices.py::price']]
        )
        self.assertEqual(
            call(self.db, 'resume', 'demo', task='cart')['witnesses'][0]['status'], 'RECHECK'
        )
        self.assertEqual(
            call(self.db, 'context', 'demo', task='charge', task_id='cart')['witnesses'][0]['status'],
            'RECHECK',
        )
        with self.assertRaises(ValueError):
            self.pin()
        second = self.pin(previous=first['receipt'])
        self.assertNotEqual(first['receipt'], second['receipt'])
        self.assertEqual(self.op(version=1)['status'], 'RECHECK')
        self.assertEqual(self.op()['status'], 'UNCHANGED_SCOPE')
        self.assertEqual(self.db.execute('SELECT count(*) FROM proofs').fetchone()[0], 0)

    def test_lost_edge_missing_symbol_and_test_only(self):
        self.pin()
        self.version(test_price='from prices import price\ndef test_price(): assert price()==10')
        self.assertEqual(self.op()['changes']['tests_changed'], ['test_price.py'])
        self.version(logic='def total(): return 0')
        self.assertIn('edges_removed', self.op()['changes'])
        self.version(entry=None)
        self.assertIn('missing:entry.py::charge', self.op()['gaps'])
        self.assertEqual(self.op()['status'], 'RECHECK')

    def test_same_name_new_definition_and_repeat(self):
        self.pin()
        self.version(prices='def price(): pass\ndef price(): pass')
        result = self.op(budget=1200)
        self.assertTrue(any(g.startswith('ambiguous:') for g in result['gaps']))
        self.assertEqual(result['status'], 'RECHECK')
        self.pin(previous=result['receipt'])
        self.assertEqual(self.op()['status'], 'INCOMPLETE')
        self.assertEqual(self.op()['version'], 2)

    def test_dirty_and_project_isolation(self):
        self.pin()
        index(self.db, 'peer', self.repo, 'HEAD')
        with self.assertRaises(ValueError):
            call(
                self.db,
                'workbench',
                'peer',
                operation='recheck',
                params=dict(task='cart', label='invoice'),
            )
        (self.repo / 'logic.py').write_text('def total(): pass')
        self.assertEqual(self.op()['status'], 'BLOCKED')
        with self.assertRaises(ValueError):
            self.pin(previous=self.op()['receipt'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM cx_checks').fetchone()[0], 1)

    def test_unresolved_call_is_not_an_empty_proof(self):
        self.version(entry='def charge(): return external()')
        self.pin()
        self.assertEqual(self.op()['status'], 'INCOMPLETE')
        self.assertIn('external', str(self.op()['gaps']))

    def test_budget_and_unknown_check(self):
        with self.assertRaises(ValueError):
            self.pin(checks=['../outside'])
        self.pin()
        self.version(logic='from prices import price\ndef total():\n' + '    price()\n' * 90)
        got = self.op(budget=1200)
        self.assertGreater(got['omitted'], 0)
        self.assertLessEqual(
            len(
                json.dumps(
                    {k: v for k, v in got.items() if k not in ('project', 'sha')},
                    ensure_ascii=False,
                    separators=(',', ':'),
                )
            ),
            1200,
        )
        self.assertEqual(got['status'], 'RECHECK')
