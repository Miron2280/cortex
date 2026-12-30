"""One group per comparison. Never infer a group from row order or invent weights."""

import re
from decimal import Decimal, DecimalException, localcontext
from typing import TypedDict

from cortex.business import formulas as math
from cortex.business.formulas import compare_results

ALIASES = {
    "sum": "sum",
    "сумма": "sum",
    "avg": "avg",
    "среднее": "avg",
    "окр": "round",
    "абс": "abs",
    "мин": "min",
    "макс": "max",
    "round": "round",
    "min": "min",
    "max": "max",
    "abs": "abs",
}
CALL = re.compile(r"\b(\w+)(?= *\()")


class Metric(math._Formula):
    """Extend the scalar dialect with bounded independent column reductions."""

    def __init__(self, expression):
        if isinstance(expression, str) and len(expression) <= 350:
            expression = CALL.sub(lambda m: ALIASES.get(m[0].casefold(), m[0]), expression)
        self.grouped = False
        self.outside = set()
        super().__init__(expression)
        self._validate(self.tree)
        if self.grouped and self.outside:
            raise ValueError("Do not mix aggregate and row operands in a formula")

    def _call(self, name, depth):
        if name not in ("sum", "avg"):
            return super()._call(name, depth)
        self.grouped = True
        self._take("(")
        arg = self._expr(0, depth)
        self._take(")")
        return name, arg

    def _validate(self, node, inside=False):
        if isinstance(node, tuple):
            aggregated = node[0] in ("sum", "avg")
            if inside and aggregated:
                raise ValueError("Nested group function")
            for arg in node[1:]:
                self._validate(arg, inside or aggregated)
        elif isinstance(node, str) and not inside:
            self.outside.add(node)


class ParsedMetric(TypedDict):
    expression: str
    inputs: list[str]
    shape: str
    grouped: bool


def compile_formula(expression) -> ParsedMetric:
    metric = Metric(expression)
    return ParsedMetric(
        expression=metric.expression,
        inputs=sorted(metric.inputs),
        shape=math._shape(metric.tree),
        grouped=metric.grouped,
    )


def _reduce(node, group):
    if isinstance(node, Decimal):
        return node
    if node[0] in ("sum", "avg"):
        total = sum((math._calculate(node[1], row) for row in group), Decimal(0))
        return total if node[0] == "sum" else total / len(group)
    args = [_reduce(arg, group) for arg in node[1:]]
    if node[0] == "/" and not args[1]:
        raise ZeroDivisionError
    return math._OPERATIONS[node[0]](*args)


def measure(left, right, rows, threshold=None, tolerance="0", *, exposure=None) -> dict:
    first, second = Metric(left), Metric(right)
    if not first.grouped and not second.grouped:
        return math.measure(first.expression, second.expression, rows, threshold, tolerance, exposure=exposure)
    if type(rows) is not list or not 1 <= len(rows) <= 500:
        raise ValueError("Expected 1 to 500 explicitly grouped comparisons")
    columns = set().union(*(m.inputs for m in (first, second) if m.grouped))
    singles = set().union(*(m.inputs for m in (first, second) if not m.grouped))
    count = 0
    outcomes = []
    with localcontext(math._MATH):
        for entry in rows:
            if (
                not isinstance(entry, dict)
                or not {"group"} <= entry.keys() <= {"group", "values"}
                or type(entry["group"]) is not list
                or len(entry["group"]) > 500 - count
            ):
                raise ValueError("Supply group arrays, optional scalar values and at most 500 detail rows")
            count += len(entry["group"])
            group = [math._row(row, columns) for row in entry["group"]]
            row = math._row(entry.get("values", {}), singles)
            if not group or len(row) != len(singles) or any(len(r) != len(columns) for r in group):
                outcomes.append(None)
                continue
            try:
                outcomes.append(
                    tuple(
                        _reduce(m.tree, group) if m.grouped else math._calculate(m.tree, row)
                        for m in (first, second)
                    )
                )
            except ZeroDivisionError:
                outcomes.append(None)
            except DecimalException:
                raise ValueError("Arithmetic outside formula limits") from None
    return compare_results(outcomes, threshold, tolerance, exposure)
