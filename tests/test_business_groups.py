"""Do not silently conflate a ratio of sums with the mean of individual ratios."""

import unittest

from cortex.business.catalog import _discover
from cortex.business.groups import compile_formula, measure


class GroupTests(unittest.TestCase):
    def test_explicit_groups_from_two_providers(self):
        xml = "<schema><totalField><dataPath>Yield</dataPath><expression>Сумма(q) / Сумма(cap) * 100</expression></totalField></schema>"
        sql = "SELECT AVG(q / cap) * 100 AS Yield FROM shifts;"
        rows = [
            dict(group=[dict(q=5, cap=10), dict(q=90, cap=90)]),
            dict(group=[]),
            dict(group=[dict(q=1, cap=0)]),
            dict(group=[dict(q=7)]),
        ]
        a, b = [_discover(name, src.encode())[0][0][4] for name, src in (("a.xml", xml), ("b.sql", sql))]
        self.assertTrue(a and b)
        self.assertNotEqual(compile_formula(a)["shape"], compile_formula(b)["shape"])
        impact = measure(a, b, rows, "80")
        self.assertEqual((impact["compared"], impact["missing"], impact["flips"]), (1, 3, 1))
        self.assertEqual(impact["examples"][0], dict(index=0, left="95", right="75", delta="-20"))

    def test_exposure_is_per_group_not_per_detail(self):
        from cortex.business.impact import unpack
        cases = [dict(key='g1', weight='10', inputs=dict(group=[dict(x=1), dict(x=3)])),
                 dict(key='g2', weight='0.1', inputs=dict(group=[]))]
        inputs, exposure = unpack(cases, 'orders')
        result = measure('sum(x)', 'avg(x)', inputs, threshold=4, exposure=exposure)
        weights = result['movement']['exposure']
        self.assertEqual((weights['total'], weights['exited'], weights['unknown']), ('10.1', '10', '0.1'))

    def test_scalar_needs_its_own_declared_input(self):
        records = [dict(group=[dict(q=10), dict(q=4)], values=dict(target=12)), dict(group=[dict(q=9)])]
        result = measure("target", "sum(q)", records)
        self.assertEqual(result["compared"], 1)
        self.assertEqual(result["max_abs_delta"], "2")
        for expr in ("SUM(SUM(q))", "q / avg(q)", "sum(q, r)", "AVG(q) + r"):
            with self.assertRaises(ValueError):
                compile_formula(expr)
        for rows in ([dict(q=10)], [dict(group=[dict(q=1)] * 501)]):
            with self.assertRaises(ValueError):
                measure("sum(q)", "avg(q)", rows)
