"""Synthetic inputs only: structure, paired arithmetic and refusal boundaries."""

import json
import unittest
from decimal import ROUND_DOWN, Decimal, Inexact, localcontext

from cortex.business.formulas import compile_formula, measure


class FormulaTests(unittest.TestCase):
    def test_normalization_and_round_trip(self):
        info = compile_formula("  round ( (Цена-скидка_1)*n + n/2 , 2 ) ")
        self.assertEqual(set(info), {"expression", "inputs", "shape"})
        self.assertEqual(info["expression"], "round((Цена - скидка_1) * n + n / 2, 2)")
        self.assertEqual(info["inputs"], ["n", "Цена", "скидка_1"])
        self.assertEqual(compile_formula(info["expression"]), info)
        long = "+".join(["amount"] * 50)
        for expression in ("x" + " " * 349, long, "a+-b/-c", "1e-12 - .25 * (+a)"):
            parsed = compile_formula(expression)
            self.assertLessEqual(len(parsed["expression"]), 350)
            self.assertEqual(compile_formula(parsed["expression"]), parsed)

    def test_shape_is_syntax_not_an_equivalence_proof(self):
        def shape(expression):
            return compile_formula(expression)["shape"]

        self.assertEqual(shape("a - b - c"), shape("((a - b) - c)"))
        self.assertEqual(shape("a+b*c"), shape("a + (b * c)"))
        for left, right in (
            ("a / b / c", "a / (b / c)"),
            ("a+b", "b+a"),
            ("-a", "+a"),
            ("a+(b+c)", "(a+b)+c"),
            ("x", "x*1"),
            ("max(a,b)", "min(a,b)"),
            ("round(x, 2)", "round(x, 3)"),
            ("round(x, 2) * y", "round(x * y, 2)"),
            ("1.00000000000000000000000000000000001", "1.00000000000000000000000000000000002"),
        ):
            with self.subTest(left=left):
                self.assertNotEqual(shape(left), shape(right))

    def test_precedence_and_exact_numbers(self):
        for left, right, row in (
            ("8 / 4 / 2", "1", {}),
            ("8 / (4 / 2)", "4", {}),
            ("-2*3+10-2", "+2", {}),
            ("min(3, abs(-8), max(1,2))", "2", {}),
            ("цена * штук - скидка", "1.4", {"цена": 0.1, "штук": 15, "скидка": Decimal(".1")}),
            ("0.1 + 0.2", ".3", {}),
            ("1e-12 * 1e12", "1", {}),
            ("9007199254740993 - 9007199254740992", "1", {}),
            ("1.00000000000000000000000000000000001 - 1", "1e-35", {}),
            ("x * x - 1e34", "200000000000000001", {"x": "100000000000000001"}),
            ("-0.00", "0", {}),
        ):
            with self.subTest(left=left):
                result = measure(left, right, [row])
                self.assertEqual(result["compared"], 1)
                self.assertEqual(result["different"], 0)
                self.assertEqual(result["max_abs_delta"], "0")
                self.assertEqual(result["examples"], [])

    def test_rounding_is_explicit_and_context_is_local(self):
        with localcontext() as ctx:
            ctx.prec = 2
            ctx.rounding = ROUND_DOWN
            ctx.traps[Inexact] = True
            ctx.capitals = 0
            ctx.clear_flags()
            self.assertEqual(measure("round(-2.005, 2)", "-2.01", [{}])["different"], 0)
            self.assertEqual(measure("round(2.5)", "3", [{}])["different"], 0)
            self.assertEqual(measure("round(1/3, 12)", ".333333333333", [{}])["different"], 0)
            self.assertEqual(measure("round(1/3, 2)*3", "round(1/3*3, 2)", [{}])["max_abs_delta"], "0.01")
            self.assertEqual(measure("1.00001", "1", [{}])["max_abs_delta"], "0.00001")
            shape = compile_formula("0.01*x")["shape"]
            self.assertEqual((ctx.prec, ctx.rounding, ctx.traps[Inexact]), (2, ROUND_DOWN, True))
            self.assertFalse(any(ctx.flags.values()))
        self.assertEqual(shape, compile_formula("0.01*x")["shape"])

    def test_compare_on_paired_rows_only(self):
        rows = [
            {"x": 7},
            {"x": 0, "y": 0},
            {"x": 4, "y": None},
            {"y": -4},
            {"x": "1.00", "y": 2},
            {"x": -3, "y": 2},
            {"x": 8, "y": 1},
        ]
        self.assertEqual(
            measure("x/y", "x-2", rows, threshold="0"),
            dict(
                total=7,
                compared=3,
                missing=4,
                different=3,
                flips=1,
                movement=dict(threshold="0", predicate=">=", net=-1,
                              counts=dict(below=1, entered=0, exited=1, above=1, unknown=4)),
                sign_changes=1,
                max_abs_delta="3.5",
                examples=[
                    dict(index=4, left="0.5", right="-1", delta="-1.5"),
                    dict(index=5, left="-1.5", right="-5", delta="-3.5"),
                    dict(index=6, left="8", right="6", delta="-2"),
                ],
            ),
        )
        empty = measure("1", "x/(y-y)", [{"x": 1, "y": 8}, {}])
        self.assertEqual(
            empty,
            dict(
                total=2,
                compared=0,
                missing=2,
                different=0,
                flips=0,
                sign_changes=0,
                max_abs_delta=None,
                examples=[],
            ),
        )

    def test_tolerance_does_not_hide_predicate_or_sign_changes(self):
        rows = [{"x": "-.01", "y": 0}, {"x": 0, "y": ".01"}, {"x": 0, "y": "-.01"}]
        self.assertEqual(
            measure("x", "y", rows, threshold=0, tolerance=".01"),
            dict(
                total=3,
                compared=3,
                missing=0,
                different=0,
                flips=2,
                movement=dict(threshold="0", predicate=">=", net=0,
                              counts=dict(below=0, entered=1, exited=1, above=1, unknown=0)),
                sign_changes=3,
                max_abs_delta="0.01",
                examples=[],
            ),
        )
        self.assertEqual(measure("x", "y", rows)["flips"], 0)
        self.assertEqual(measure("2", "2.001", [{}], threshold="2.001")["flips"], 1)
        self.assertEqual(measure("2", "2.001", [{}], threshold="2")["flips"], 0)

    def test_examples_are_bounded_and_do_not_include_inputs(self):
        rows = [{"n": 732451, "extra": 956128}] * 500
        result = measure("n+1", "n-1", rows)
        self.assertEqual((result["total"], result["compared"], result["different"]), (500, 500, 500))
        self.assertEqual(
            result["examples"], [dict(index=i, left="732452", right="732450", delta="-2") for i in range(3)]
        )
        for marker in ("732451", "956128", "extra"):
            self.assertNotIn(marker, json.dumps(result))
        self.assertEqual(rows[0], {"n": 732451, "extra": 956128})

    def test_delta_preserves_the_full_result_range(self):
        result = measure("-9e35", "9e35", [{}])
        self.assertEqual(result["max_abs_delta"], "18" + "0" * 35)
        result = measure("1e35", "1e-36*1e-36", [{}])
        self.assertEqual(result["max_abs_delta"], "9" * 35 + "." + "9" * 72)
        # A small offset beyond the arithmetic precision still crosses tolerance.
        result = measure("-1e-36*1e-36", "1e35", [{}], tolerance="1e35")
        self.assertEqual(result["different"], 1)
        self.assertEqual(result["max_abs_delta"], "1" + "0" * 35 + "." + "0" * 71 + "1")

    def test_refuse_non_grammar_and_sensitive_identifiers(self):
        for text in (
            "",
            "   ",
            None,
            1,
            b"x",
            ["x"],
            {},
            "a b",
            "1 2",
            "2x",
            "x+",
            "x)",
            "(x",
            "()",
            "a, b",
            "[x]",
            "x.y",
            "x[0]",
            "x=0",
            "x % y",
            "x ** 2",
            "x//2",
            "x ^ y",
            "x > 0",
            "0x10",
            "1_000",
            "True",
            "null",
            "None",
            "NaN",
            "Infinity",
            "lambda:1",
            "a if b else c",
            "x # comment",
            "x; y",
            '"x"',
            "__import__(x)",
            "__class__",
            "f(x)",
            "sum(x)",
            "open(1)",
            "abs(x, y)",
            "abs()",
            "min(x)",
            "max()",
            "min(1,)",
            "round()",
            "round(x, 1, 2)",
            "round(x, n)",
            "round(x, -1)",
            "round(x, 1.5)",
            "round(x, 1+1)",
            "round(x, 13)",
            "round(x, 999999)",
            "max(" + "1," * 16 + "2)",
            "password",
            "API_key + x",
            "cookie",
            "accessToken",
            "passwd",
            "SECRET",
            "private_key",
            "ｔｏｋｅｎ",
            "a\n",
            "\tx",
            "x\x00",
            "x\r",
            "x\x7f",
            "x\u202e",
            "x\u200d",
            "x\ufeff",
        ):
            with self.subTest(text=text):
                self.assertRaises(ValueError, compile_formula, text)

    def test_refuse_resource_exhaustion_and_out_of_range_intermediates(self):
        for text in (
            "x" + " " * 350,
            "(" * 30 + "1" + ")" * 30,
            "+" * 40 + "x",
            "1+" * 65 + "1",
            "я" * 65,
            "1" * 37,
            "1e999",
            "0e-999",
            "1e-37",
            "1e999999999",
            "1." + "0" * 35 + "1",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                compile_formula(text)
        for text in (
            "1e35*10/10",
            "1e-36*1e-36*1e-36",
            "1e-36*1e-36*1e-24/3*10",
            "1e35/1e-35",
            "round(1e35+9e35)",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                measure(text, "0", [{}])

    def test_invalid_requests_are_not_missing_data(self):
        for rows in (
            None,
            (),
            [{}] * 501,
            [],
            {},
            [None],
            [1],
            [["x"]],
            [{"token": 1}],
            [{1: 2}],
            [{"x\n": 1}],
            [{f"col{i}": i for i in range(129)}],
        ):
            with self.subTest(kind=type(rows)):
                self.assertRaises(ValueError, measure, "x", "x", rows)
        for value in (
            True,
            False,
            [],
            {},
            "",
            "1\n",
            " 1",
            "1_0",
            "1e999999",
            "0" * 5000,
            10**5000,
            float("inf"),
            float("nan"),
            Decimal("NaN"),
            Decimal("sNaN"),
            Decimal("Infinity"),
            Decimal("1e-9999"),
            Decimal("1." + "1" * 1000),
        ):
            with self.subTest(kind=type(value)):
                with self.assertRaises(ValueError):
                    measure("x", "missing", [{"x": value}])
                with self.assertRaises(ValueError):
                    measure("x", "x", [{}], threshold=value)
                self.assertRaises(ValueError, measure, "x", "x", [{}], tolerance=value)
        for tolerance in (None, -1, "-0.0001"):
            self.assertRaises(ValueError, measure, "1", "1", [{}], tolerance=tolerance)

    def test_no_user_callbacks_or_raw_values_in_errors(self):
        class Hostile(str):
            def __str__(self):
                raise AssertionError("unexpected conversion")

            def __len__(self):
                raise AssertionError("unexpected length check")

        class HostileRow(dict):
            def items(self):
                raise AssertionError("unexpected iteration")

        with self.assertRaises(ValueError):
            compile_formula(Hostile("x"))
        for rows in ([HostileRow(x=1)], [{Hostile("x"): 1}], [{"x": Hostile("1")}]):
            self.assertRaises(ValueError, measure, "x", "1", rows)
        with self.assertRaises(ValueError) as error:
            measure("x", "1", [{"x": "marker"}])
        self.assertNotIn("marker", str(error.exception))
        with self.assertRaises(ValueError) as error:
            compile_formula("secret_marker + 1")
        self.assertNotIn("marker", str(error.exception))
