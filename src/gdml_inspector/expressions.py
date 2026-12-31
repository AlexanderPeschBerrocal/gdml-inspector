"""Numeric GDML expressions, with the grammar of Geant4's evaluator.

Geant4 evaluates them with CLHEP's ``Evaluator.cc`` after ``G4GDMLEvaluator`` has
replaced matrix elements by names. The rules that differ from Python's are:

- ``^`` and ``**`` group from the left, so ``2^3^2`` is 64. A sign binds less
  tightly than a power and more tightly than a product.
- Comparisons, ``&&`` and ``||`` give 1 or 0. Both sides are always evaluated.
- Numbers are read by C's ``strtod``: ``010`` is ten, ``0x1F`` is 31.
- A name starts with a letter. ``M[2,1]`` means the name ``M_1_0``.
- An empty text is 0, but one with only spaces is an error.

The evaluator uses stacks, so neither long nor deeply nested texts are a problem.
"""

from __future__ import annotations

import math
import operator
import re
import sys
from collections.abc import Callable, Mapping

from .units import PREDEFINED

# The number of columns of each matrix and its values, row by row.
MatrixValues = dict[str, tuple[int, list[float]]]

_BINARY: dict[str, tuple[int, Callable[[float, float], float]]] = {
    "||": (1, lambda a, b: float(bool(a) or bool(b))),
    "&&": (2, lambda a, b: float(bool(a) and bool(b))),
    "==": (3, operator.eq),
    "!=": (3, operator.ne),
    ">=": (4, operator.ge),
    ">": (4, operator.gt),
    "<=": (4, operator.le),
    "<": (4, operator.lt),
    "+": (5, operator.add),
    "-": (5, operator.sub),
    "*": (6, operator.mul),
    "/": (6, operator.truediv),
    "^": (8, math.pow),
    "**": (8, math.pow),
}
_SIGN_PRIORITY = 7
# By name and number of arguments.
_FUNCTIONS: dict[tuple[str, int], Callable[..., float]] = {
    ("abs", 1): abs,
    ("sqrt", 1): math.sqrt,
    ("sin", 1): math.sin,
    ("cos", 1): math.cos,
    ("tan", 1): math.tan,
    ("asin", 1): math.asin,
    ("acos", 1): math.acos,
    ("atan", 1): math.atan,
    ("sinh", 1): math.sinh,
    ("cosh", 1): math.cosh,
    ("tanh", 1): math.tanh,
    ("exp", 1): math.exp,
    ("log", 1): math.log,
    ("log10", 1): math.log10,
    ("min", 2): lambda a, b: a if a < b else b,
    ("max", 2): lambda a, b: a if a > b else b,
    ("pow", 2): math.pow,
    ("atan2", 2): math.atan2,
}
# Their result is only 0 for a first argument other than 0 if it is too small for a
# number, which is an error in Geant4.
_UNDERFLOWING = (math.exp, math.pow, math.atan2)

_TOKEN = re.compile(
    r"""[ \t\r\n\v\f]*(?:
    (?P<hex>0[xX](?:[0-9a-fA-F]+\.?[0-9a-fA-F]*|\.[0-9a-fA-F]+)(?:[pP][+-]?[0-9]+)?)
    |(?P<number>(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)
    |(?P<call>[A-Za-z][A-Za-z0-9_]*)[ \t\r\n\v\f]*\(
    |(?P<name>[A-Za-z][A-Za-z0-9_]*)
    |(?P<symbol>\|\||&&|[=!<>]=|\*\*|[-+*/^<>(),])
    |(?P<other>[^ \t\r\n\v\f])
    )""",
    re.VERBOSE,
)
_BRACKETS = re.compile(r"\[([^\[\]]*)\]")
_NOT_ZERO = re.compile(r"\s*[+-]?(?:0[xX][0.]*[1-9a-fA-F]|[0.]*[1-9])")


class _Invalid(ValueError):
    """Geant4 cannot evaluate the expression."""


def plain_number(text: str) -> float | None:
    """The value of a text that is only a number, or None. This is much faster than
    ``evaluate_expression`` and gives the same value."""
    try:
        value = float(text)
    except ValueError:
        return None
    # Python also reads 1_0, inf, nan and the digits of other scripts.
    if not math.isfinite(value) or "_" in text or not text.isascii():
        return None
    return None if _too_small(value, text) else value


def evaluate_expression(
    text: str, constants: Mapping[str, float], matrices: MatrixValues | None = None
) -> float | None:
    """The value of a GDML expression, or None if Geant4 cannot evaluate it or the
    result is not finite. A name in ``constants`` wins over a predefined one."""

    def variable(name: str) -> float:
        for names in constants, PREDEFINED:
            if name in names:
                return float(names[name])
        return _matrix_element(name, matrices or {})

    def index(match: re.Match[str]) -> str:
        name = ""
        for part in match[1].split(","):
            value = _evaluate(part, variable)
            if not value.is_integer() or abs(value) >= 2**31:
                raise _Invalid("an index is not an integer")
            name += f"_{int(value) - 1}"
        return name

    try:
        result = _evaluate(_BRACKETS.sub(index, text), variable)
    except (ValueError, ArithmeticError):
        return None
    return result if math.isfinite(result) else None


def _too_small(value: float, text: str) -> bool:
    """Whether a number is too close to 0 for the full precision."""
    return abs(value) < sys.float_info.min and _NOT_ZERO.match(text) is not None


def _matrix_element(name: str, matrices: MatrixValues) -> float:
    """``M_1_0`` is the first element in the second row of M, and ``M_1`` the second
    element of a matrix with one row or one column."""
    base, _, last = name.rpartition("_")
    if base in matrices:
        columns, values = matrices[base]
        if columns in (1, len(values)):
            return float(values[_position(last, len(values))])
    base, _, first = base.rpartition("_")
    if base in matrices:
        columns, values = matrices[base]
        if columns not in (1, len(values)):
            row = _position(first, len(values) // columns)
            return float(values[row * columns + _position(last, columns)])
    raise _Invalid("unknown name")


def _position(digits: str, count: int) -> int:
    # Compare the lengths first: Python refuses to convert very long numbers.
    if digits.isdecimal() and len(digits) <= len(str(count)):
        position = int(digits)
        if position < count and str(position) == digits:
            return position
    raise _Invalid("no such matrix element")


def _evaluate(text: str, variable: Callable[[str], float]) -> float:
    if not text:
        return 0.0
    values: list[float] = []
    # Operators whose right side is not complete, with "(" for an open parenthesis
    # and "sign-" or "sign+" for a sign.
    waiting: list[str] = []
    # For each open parenthesis, the function it belongs to and the number of values
    # before its arguments. The function is "" for a normal parenthesis.
    opened: list[tuple[str, int]] = []
    operand_next = True

    def complete(priority: int) -> None:
        """Calculate the waiting operators that bind at least as tightly."""
        while waiting and waiting[-1] != "(":
            symbol = waiting[-1]
            sign = symbol.startswith("sign")
            if (_SIGN_PRIORITY if sign else _BINARY[symbol][0]) < priority:
                return
            waiting.pop()
            right = values.pop()
            if sign:  # Geant4 adds to 0 or subtracts from it, so -0 is 0
                values.append(0.0 - right if symbol == "sign-" else 0.0 + right)
            else:
                values.append(_calculate(_BINARY[symbol][1], values.pop(), right))

    for match in _TOKEN.finditer(text.rstrip(" \t\r\n\v\f")):
        kind = match.lastgroup or ""
        token = match[kind]
        if kind == "other":
            raise _Invalid("unexpected symbol")
        if kind != "symbol" or token == "(":
            if not operand_next:
                raise _Invalid("an operator is missing")
            if kind in {"call", "symbol"}:
                opened.append((token if kind == "call" else "", len(values)))
                waiting.append("(")
                continue
            if kind == "name":
                values.append(variable(token))
            else:
                value = float.fromhex(token) if kind == "hex" else float(token)
                if math.isinf(value) or _too_small(value, token):
                    raise _Invalid("the number is too large or too small")
                values.append(value)
            operand_next = False
        elif operand_next:
            if token not in "+-":
                raise _Invalid("a value is missing")
            waiting.append(f"sign{token}")
        elif token in _BINARY:
            complete(_BINARY[token][0])
            waiting.append(token)
            operand_next = True
        else:  # a comma or a closing parenthesis
            if not opened or (token == "," and not opened[-1][0]):
                raise _Invalid(f"unexpected {token}")
            complete(0)
            if token == ",":
                operand_next = True
                continue
            waiting.pop()
            name, first = opened.pop()
            if name:
                arguments = values[first:]
                del values[first:]
                if (name, len(arguments)) not in _FUNCTIONS:
                    raise _Invalid("unknown function")
                function = _FUNCTIONS[name, len(arguments)]
                values.append(_calculate(function, *arguments))
    if operand_next or opened:
        raise _Invalid("the expression is not complete")
    complete(0)
    return values[0]


def _calculate(function: Callable[..., float], *arguments: float) -> float:
    result = float(function(*arguments))
    if result == 0 and arguments[0] != 0 and function in _UNDERFLOWING:
        raise _Invalid("the result is too small")
    return result
