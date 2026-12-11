"""Arithmetic expressions and unit conversions, in exact decimal arithmetic, by a small parser that never runs the text as code.

An expression has numbers, names of fields, + - * / ^, brackets, sqrt(x) and root(x, n). Everything outside that is refused before any
arithmetic: length, depth, the size of an exponent and of a result are bounded, so an expression cannot cost time or digits.
`evaluate` also reports the numbers and names it used, so the caller can check each against what the person wrote and what the
document states. Units come from an exact table; a unit not in it is refused."""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, localcontext

MAX_LENGTH, MAX_TOKENS, MAX_DEPTH = 200, 100, 20
MAX_EXPONENT, MAX_ROOT = 100, 10
MAX_RESULT = Decimal(10) ** 48
PLACES = Decimal(1).scaleb(-10)
_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|(\^|[-+*/(),]))")


class BadExpression(ValueError):
    """Not arithmetic this system does, or outside its bounds. The message says why, in words a person can act on."""


def _show(number: Decimal, places: Decimal = PLACES) -> str:
    text = format(number.quantize(places, rounding=ROUND_HALF_UP).normalize(), "f")
    return "0" if text in ("-0", "") else text


def _tokens(text: str) -> list[tuple[str, str]]:
    if not isinstance(text, str) or not text.strip():
        raise BadExpression("There is nothing to calculate.")
    if len(text) > MAX_LENGTH or not text.isascii():
        raise BadExpression(f"An expression is at most {MAX_LENGTH} characters of plain digits, letters and + - * / ^ ( ).")
    found, at = [], 0
    while at < len(text):
        match = _TOKEN.match(text, at)
        if not match:
            if text[at:].strip() == "":
                break
            raise BadExpression("The expression has something that is not a number, a name, a bracket or + - * / ^.")
        number, name, symbol = match.groups()
        found.append(("number", number) if number else ("name", name) if name else ("symbol", symbol))
        at = match.end()
        if len(found) > MAX_TOKENS:
            raise BadExpression("The expression is too long.")
    return found


class _Parser:
    def __init__(self, tokens: list, names: dict, dry: bool = False):
        self.tokens, self.names, self.at, self.depth, self.dry = tokens, names, 0, 0, dry
        self.numbers: list[str] = []          # the figures written in the expression (not an exponent or a root's degree)
        self.used: list[str] = []

    def peek(self, kind=None, value=None):
        if self.at >= len(self.tokens):
            return None
        token = self.tokens[self.at]
        return token if (kind is None or token[0] == kind) and (value is None or token[1] == value) else None

    def take(self, value: str):
        if not self.peek("symbol", value):
            raise BadExpression(f"Expected {value!r} in the expression.")
        self.at += 1

    def enter(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise BadExpression("The expression has too many brackets inside brackets.")

    def leave(self):
        self.depth -= 1

    def expression(self) -> Decimal:
        value = self.term()
        while (op := self.peek("symbol")) and op[1] in "+-":
            self.at += 1
            right = self.term()
            value = value + right if op[1] == "+" else value - right
            self.limit(value)
        return value

    def term(self) -> Decimal:
        value = self.unary()
        while (op := self.peek("symbol")) and op[1] in "*/":
            self.at += 1
            right = self.unary()
            if self.dry:
                value = Decimal(1)
            elif op[1] == "/":
                if right == 0:
                    raise BadExpression("The expression divides by zero.")
                value = value / right
            else:
                value = value * right
            self.limit(value)
        return value

    def unary(self) -> Decimal:
        if self.peek("symbol", "-"):
            self.at += 1
            self.enter()
            try:
                return -self.unary()
            finally:
                self.leave()
        return self.power()

    def power(self) -> Decimal:
        base = self.atom()
        if not self.peek("symbol", "^"):
            return base
        self.at += 1
        start = self.at
        self.enter()
        try:
            exponent = self.unary()
        finally:
            self.leave()
        # A bare whole number right after ^ is the shape of the expression (squared, cubed), not a figure to be checked.
        if self.at - start <= 2 and self.tokens[self.at - 1][0] == "number" and self.numbers and self.numbers[-1] == self.tokens[self.at - 1][1] \
                and not self.peek("symbol", "^") and "." not in self.tokens[self.at - 1][1]:
            self.numbers.pop()
        if self.dry:
            return Decimal(1)
        if exponent != exponent.to_integral_value() or abs(exponent) > MAX_EXPONENT:
            raise BadExpression(f"An exponent is a whole number from -{MAX_EXPONENT} to {MAX_EXPONENT}.")
        if base == 0 and exponent < 0:
            raise BadExpression("The expression divides by zero.")
        result = base ** int(exponent)
        self.limit(result)
        return result

    def atom(self) -> Decimal:
        token = self.peek()
        if token is None:
            raise BadExpression("The expression ends too soon.")
        self.at += 1
        kind, value = token
        if kind == "number":
            self.numbers.append(value)
            return Decimal(value)
        if kind == "name":
            if self.peek("symbol", "("):
                return self.call(value)
            if value not in self.names:
                raise BadExpression(f"{value!r} is not a figure from the document.")
            self.used.append(value)
            return self.names[value]
        if value == "(":
            self.enter()
            try:
                inner = self.expression()
            finally:
                self.leave()
            self.take(")")
            return inner
        raise BadExpression("The expression has a symbol where a number should be.")

    def call(self, name: str) -> Decimal:
        if name not in ("sqrt", "root"):
            raise BadExpression("Only sqrt(x) and root(x, n) are functions here.")
        self.take("(")
        self.enter()
        try:
            x = self.expression()
            degree = Decimal(2)
            if name == "root":
                self.take(",")
                before = len(self.numbers)
                degree = self.expression()
                if len(self.numbers) == before + 1 and self.numbers[-1] == str(degree):      # a bare degree is the shape, not a figure
                    self.numbers.pop()
        finally:
            self.leave()
        self.take(")")
        if self.dry:
            return Decimal(1)
        if degree != degree.to_integral_value() or not 2 <= degree <= MAX_ROOT:
            raise BadExpression(f"A root is of a whole degree from 2 to {MAX_ROOT}.")
        if x < 0:
            raise BadExpression("The root of a negative number is not a real number.")
        result = x.sqrt() if degree == 2 else (Decimal(0) if x == 0 else (x.ln() / degree).exp())
        self.limit(result)
        return result

    def limit(self, value: Decimal) -> None:
        if not self.dry and abs(value) >= MAX_RESULT:
            raise BadExpression("The result is too large to calculate.")


def evaluate(text: str, names: dict[str, Decimal] | None = None) -> dict:
    """The value of an expression, with the numbers and names it used. `names` are the figures the document states (field sums)."""
    tokens = _tokens(text)
    with localcontext() as context:
        context.prec = 100
        parser = _Parser(tokens, names or {})
        value = parser.expression()
        if parser.at != len(tokens):
            raise BadExpression("The expression has something left over after it.")
        shown = _show(value)
        return {"value": shown, "numbers": parser.numbers, "names": sorted(set(parser.used)), "steps": [f"{text.strip()} = {shown}"]}


def shape(text: str, allowed: set[str] | frozenset = frozenset()) -> dict:
    """The numbers and names an expression uses, from its structure alone (nothing is calculated): to check them before any figure is read."""
    tokens = _tokens(text)
    parser = _Parser(tokens, {name: Decimal(1) for name in allowed}, dry=True)
    parser.expression()
    if parser.at != len(tokens):
        raise BadExpression("The expression has something left over after it.")
    return {"numbers": parser.numbers, "names": sorted(set(parser.used))}


# Units: an exact factor to the kind's base unit (metre, kilogram, litre, second); temperatures convert by formula.
_FACTORS = {
    "length": {"mm": "0.001", "cm": "0.01", "m": "1", "km": "1000", "in": "0.0254", "ft": "0.3048", "yd": "0.9144", "mi": "1609.344"},
    "mass": {"mg": "0.000001", "g": "0.001", "kg": "1", "t": "1000", "oz": "0.028349523125", "lb": "0.45359237"},
    "volume": {"ml": "0.001", "l": "1", "gal": "3.785411784", "qt": "0.946352946", "pt": "0.473176473"},
    "time": {"s": "1", "min": "60", "h": "3600", "day": "86400", "week": "604800"},
}
_TEMPERATURE = ("c", "f", "k")
_ALIASES = {"millimetre": "mm", "millimeter": "mm", "centimetre": "cm", "centimeter": "cm", "metre": "m", "meter": "m", "kilometre": "km", "kilometer": "km",
            "inch": "in", "inches": "in", "foot": "ft", "feet": "ft", "yard": "yd", "mile": "mi", "gram": "g", "kilogram": "kg", "tonne": "t",
            "ounce": "oz", "pound": "lb", "litre": "l", "liter": "l", "millilitre": "ml", "milliliter": "ml", "gallon": "gal", "quart": "qt", "pint": "pt",
            "second": "s", "sec": "s", "minute": "min", "hour": "h", "hr": "h", "d": "day", "wk": "week",
            "celsius": "c", "centigrade": "c", "fahrenheit": "f", "kelvin": "k"}


def _unit(name: str) -> str:
    text = str(name or "").strip().casefold()
    text = _ALIASES.get(text.rstrip("s") if text.rstrip("s") in _ALIASES else text, text)
    return "" if not re.fullmatch(r"[a-z]{1,12}", text) else text


def convert(value: Decimal, source: str, target: str) -> dict:
    """`value` from one unit to another of the same kind, by exact factors (temperatures by formula)."""
    if not isinstance(value, Decimal) or not value.is_finite() or abs(value) >= MAX_RESULT:
        raise BadExpression("That value cannot be converted.")
    a, b = _unit(source), _unit(target)
    with localcontext() as context:
        context.prec = 60
        if a in _TEMPERATURE and b in _TEMPERATURE:
            kelvin = {"c": value + Decimal("273.15"), "f": (value - 32) * 5 / 9 + Decimal("273.15"), "k": value}[a]
            if kelvin < 0:
                raise BadExpression("That is below absolute zero.")
            result = {"c": kelvin - Decimal("273.15"), "f": (kelvin - Decimal("273.15")) * 9 / 5 + 32, "k": kelvin}[b]
            steps = [f"{value} {a.upper()} = {_show(result, Decimal('0.000001'))} {b.upper()}"]
        else:
            kind = next((k for k, table in _FACTORS.items() if a in table and b in table), None)
            if kind is None:
                raise BadExpression("Those units are not of the same kind, or are not in the table of units.")
            table = _FACTORS[kind]
            result = value * Decimal(table[a]) / Decimal(table[b])
            steps = [f"{value} {a} × {table[a]} / {table[b]} = {_show(result, Decimal('0.000001'))} {b}"]
        return {"value": _show(result, Decimal("0.000001")), "unit": b, "from_unit": a, "steps": steps}
