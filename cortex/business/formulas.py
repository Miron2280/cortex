"""Bounded scalar formulas. Only the grammar below can produce operations."""

import keyword
import operator
import re
from decimal import (
    ROUND_HALF_UP,
    Clamped,
    Context,
    Decimal,
    DecimalException,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    Rounded,
    Subnormal,
    Underflow,
    localcontext,
)
from unicodedata import normalize

from cortex.universal.store import valid

_NUMBER = r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?"
# The fallback consumes *every* non-space character, even unknown punctuation.
_TOKEN = re.compile(rf"{_NUMBER}|\w+|[^ ]")
_SENSITIVE = re.compile(r"token|cookie|credential|bearer|private_?key|connection_?string", re.I)
_RESERVED = {"true", "false", "none", "null", "inf", "infinity", "nan", "snan"}
_PRECEDENCE = {"+": 1, "-": 1, "*": 2, "/": 2}
_ARITY = {"abs": (1, 1), "min": (2, 16), "max": (2, 16), "round": (1, 2)}
_TRAPS = [InvalidOperation, DivisionByZero, Overflow, Underflow, Subnormal]
# Input conversion must be exact. Only arithmetic (not parsing) may round.
_INPUT = Context(prec=36, Emin=-36, Emax=35, rounding=ROUND_HALF_UP, traps=_TRAPS + [Rounded, Clamped])
_MATH = Context(prec=80, Emin=-96, Emax=35, rounding=ROUND_HALF_UP, traps=_TRAPS)


def _identifier(name):
    if (
        type(name) is not str
        or len(name) > 64
        or not name.isidentifier()
        or "__" in name
        or keyword.iskeyword(name)
        or name.casefold() in _RESERVED
        or normalize("NFKC", name) != name
        or not valid(name)
        or _SENSITIVE.search(name)
    ):
        raise ValueError("Invalid formula identifier")


def _decimal(value):
    if type(value) is float:
        value = str(value)  # Use the decimal spelling, never the binary expansion.
    if type(value) is str:
        if len(value) > 64 or not re.fullmatch(rf"[+-]?{_NUMBER}", value):
            raise ValueError("Expected a decimal number")
    elif type(value) is int:
        if value.bit_length() > 120:
            raise ValueError("Number too large")
    elif type(value) is not Decimal or not value.is_finite():
        raise ValueError("Expected a finite number")
    try:
        return _INPUT.copy().create_decimal(value)
    except DecimalException:
        raise ValueError("Number outside formula limits") from None


class _Formula:
    """Precedence parser. A leaf is a name or Decimal; a tuple is an operation."""

    def __init__(self, expression):
        if type(expression) is not str or not 1 <= len(expression) <= 350 or not expression.isprintable():
            raise ValueError("Expected a single-line formula of at most 350 characters")
        self.tokens = _TOKEN.findall(expression)
        if len(self.tokens) > 128:
            raise ValueError("Too many formula tokens")
        self.tokens.append("")  # end marker
        self.pos = 0
        self.inputs = set()
        self.input_tokens = []
        self.tree = self._expr(0, 0)
        if self.tokens[self.pos]:
            raise ValueError("Unexpected token after expression")
        self.expression = "".join(self.tokens)
        if len(self.expression) > 350:  # Keep the normalized form re-parseable.
            self.expression = self.expression.replace(" ", "")

    def renamed(self, names):
        # Only tokens parsed as variable leaves. Function names and exponents are never rewritten.
        tokens = self.tokens.copy()
        for pos in self.input_tokens:
            tokens[pos] = names.get(tokens[pos], tokens[pos])
        return "".join(tokens).replace(" ", "")

    def _take(self, expected=None):
        token = self.tokens[self.pos]
        if not token or (expected is not None and token != expected):
            raise ValueError("Invalid formula syntax")
        self.pos += 1
        return token

    def _expr(self, precedence, depth):
        if depth > 24:
            raise ValueError("Formula nesting limit exceeded")
        token = self._take()
        if token in ("+", "-"):
            node = ("unary" + token, self._expr(3, depth + 1))
        elif token == "(":
            node = self._expr(0, depth + 1)
            self._take(")")
        elif re.fullmatch(_NUMBER, token):
            node = _decimal(token)
        elif self.tokens[self.pos] == "(":
            node = self._call(token, depth + 1)
        else:
            _identifier(token)
            self.inputs.add(token)
            self.input_tokens.append(self.pos - 1)
            node = token
        while _PRECEDENCE.get(self.tokens[self.pos], 0) > precedence:
            op = self._take()
            self.tokens[self.pos - 1] = f" {op} "
            node = (op, node, self._expr(_PRECEDENCE[op], depth + 1))
        return node

    def _call(self, name, depth):
        if name not in _ARITY:
            raise ValueError("Unsupported formula function")
        low, high = _ARITY[name]
        self._take("(")
        args = [self._expr(0, depth)]
        while self.tokens[self.pos] == ",":
            if len(args) >= high:
                raise ValueError("Too many function arguments")
            self._take(",")
            self.tokens[self.pos - 1] = ", "
            if name == "round":
                places = self._take()
                if not re.fullmatch(r"[0-9]|1[0-2]", places):
                    raise ValueError("Rounding places must be a literal from 0 to 12")
                args.append(Decimal(places))
            else:
                args.append(self._expr(0, depth))
        self._take(")")
        if len(args) < low:
            raise ValueError("Too few function arguments")
        return (name, *args)


def _shape(node) -> str:
    if type(node) is str:
        return node
    if type(node) is Decimal:
        return format(node, "E")
    return node[0] + "(" + ",".join(_shape(child) for child in node[1:]) + ")"


def compile_formula(expression: str) -> dict:
    """Describe the parsed tree without algebraic rewrites or float conversion."""
    formula = _Formula(expression)
    return dict(expression=formula.expression, inputs=sorted(formula.inputs), shape=_shape(formula.tree))


def _round(value, places=0):
    return value.quantize(Decimal(1).scaleb(-int(places)), rounding=ROUND_HALF_UP)


_OPERATIONS = {
    "unary+": operator.pos,
    "unary-": operator.neg,
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "min": min,
    "max": max,
    "abs": abs,
    "round": _round,
}


def _calculate(node, row):
    if type(node) is str:
        return row[node]
    if type(node) is Decimal:
        return node
    op = node[0]
    args = [_calculate(child, row) for child in node[1:]]
    if op == "/" and not args[1]:  # Includes 0/0, which Decimal calls InvalidOperation.
        raise ZeroDivisionError
    return _OPERATIONS[op](*args)


def _row(source, inputs):
    if type(source) is not dict or len(source) > 128:
        raise ValueError("Expected a row of at most 128 columns")
    values = {}
    for key, value in source.items():
        _identifier(key)
        if key in inputs and value is not None:
            values[key] = _decimal(value)
    return values


def _text(value):
    if not value:
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def measure(left: str, right: str, rows: list[dict], threshold=None, tolerance="0", *, exposure=None) -> dict:
    """Compare on shared rows. Delta is right minus left, indices are zero-based.

    Missing/null operands and division by zero exclude the row. Tolerance applies
    only to differences; threshold and sign (-1, 0, +1) use the actual results.
    """
    if type(rows) is not list or not 1 <= len(rows) <= 500:
        raise ValueError("Expected 1 to 500 rows")
    first, second = _Formula(left), _Formula(right)
    inputs = first.inputs | second.inputs
    outcomes = []
    with localcontext(_MATH):
        for source in rows:
            row = _row(source, inputs)
            if len(row) != len(inputs):
                outcomes.append(None)
                continue
            try:
                outcomes.append((_calculate(first.tree, row), _calculate(second.tree, row)))
            except ZeroDivisionError:
                outcomes.append(None)
            except DecimalException:
                raise ValueError("Arithmetic outside formula limits") from None
    return compare_results(outcomes, threshold, tolerance, exposure)


def compare_results(outcomes, threshold, tolerance, exposure=None) -> dict:
    limit = None if threshold is None else _decimal(threshold)
    epsilon = _decimal(tolerance)
    if epsilon < 0:
        raise ValueError("Tolerance cannot be negative")
    compared = different = flips = sign_changes = 0
    largest = None
    examples = []
    # Subtract exactly across the entire result range, including a possible carry.
    delta_context = Context(
        prec=_MATH.Emax - _MATH.Etiny() + 2,
        Emin=_MATH.Etiny(),
        Emax=_MATH.Emax + 1,
        traps=_TRAPS + [Rounded],
    )
    with localcontext(_MATH):
        for index, pair in enumerate(outcomes):
            if pair is None:
                continue
            a, b = pair
            try:
                delta = delta_context.subtract(b, a)
            except DecimalException:
                raise ValueError("Arithmetic outside formula limits") from None
            compared += 1
            magnitude = delta.copy_abs()
            largest = magnitude if largest is None else max(largest, magnitude)
            if limit is not None and (a >= limit) != (b >= limit):
                flips += 1
            if a.compare(0) != b.compare(0):
                sign_changes += 1
            if magnitude > epsilon:
                different += 1
                if len(examples) < 3:
                    examples.append(dict(index=index, left=_text(a), right=_text(b), delta=_text(delta)))
    result: dict = dict(
        total=len(outcomes),
        compared=compared,
        missing=len(outcomes) - compared,
        different=different,
        flips=flips,
        sign_changes=sign_changes,
        max_abs_delta=None if largest is None else _text(largest),
        examples=examples,
    )
    if limit is not None:
        from cortex.business.impact import movement

        result['movement'] = movement(outcomes, limit, exposure)
    elif exposure is not None:
        raise ValueError('Specify a decision threshold for exposure')
    return result
