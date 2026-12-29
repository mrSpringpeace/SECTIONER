"""Výrazy v číselných polích: vlastní malý parser, nikdy ``eval``."""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping

from ..i18n import tr

MAX_LENGTH = 500

_TOKEN = re.compile(r"""\s*(?:
      (?P<num>(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)
    | (?P<name>[^\W\d]\w*)
    | (?P<op>[-+*/^()])
)""", re.VERBOSE)

_FUNCTIONS: dict[str, Callable[[float], float]] = {
    "sqrt": math.sqrt,
    "abs": abs,
    "sin": lambda v: math.sin(math.radians(v)),
    "cos": lambda v: math.cos(math.radians(v)),
    "tan": lambda v: math.tan(math.radians(v)),
}
_CONSTANTS = {"pi": math.pi}


class ExprError(ValueError):
    """Výraz nejde vyhodnotit; zpráva je určená uživateli."""


def _tokens(text: str) -> list[tuple[str, str, int, int]]:
    if len(text) > MAX_LENGTH:
        raise ExprError(tr("Výraz je příliš dlouhý."))
    out, pos, end = [], 0, len(text.rstrip())
    while pos < end:
        m = _TOKEN.match(text, pos)
        if not m:
            raise ExprError(tr("Nerozumím znaku „{char}“.", char=text[pos:].lstrip()[:1]))
        kind = str(m.lastgroup)
        out.append((kind, m.group(kind), m.start(kind), m.end(kind)))
        pos = m.end()
    return out


class _Parser:
    def __init__(self, text: str, names: Mapping[str, float]):
        self.tokens = _tokens(text)
        self.names = names
        self.i = 0

    def peek(self) -> str:
        return self.tokens[self.i][1] if self.i < len(self.tokens) else ""

    def take(self) -> tuple[str, str]:
        if self.i >= len(self.tokens):
            raise ExprError(tr("Výraz není úplný."))
        kind, value, *_ = self.tokens[self.i]
        self.i += 1
        return kind, value

    def expect(self, value: str) -> None:
        if self.peek() != value:
            raise ExprError(tr("Chybí „{char}“.", char=value))
        self.i += 1

    def run(self) -> float:
        value = self.sum()
        if self.i < len(self.tokens):
            raise ExprError(tr("Nečekané „{char}“.", char=self.peek()))
        return value

    def sum(self) -> float:
        value = self.product()
        while self.peek() in ("+", "-"):
            value = value + self.product() if self.take()[1] == "+" else value - self.product()
        return value

    def product(self) -> float:
        value = self.unary()
        while self.peek() in ("*", "/"):
            value = value * self.unary() if self.take()[1] == "*" else value / self.unary()
        return value

    def unary(self) -> float:
        if self.peek() in ("+", "-"):
            return self.unary() if self.take()[1] == "+" else -self.unary()
        return self.power()

    def power(self) -> float:
        base = self.atom()
        if self.peek() == "^":
            self.take()
            result = base ** self.unary()
            if isinstance(result, complex):
                raise ValueError
            return result
        return base

    def atom(self) -> float:
        kind, value = self.take()
        if kind == "num":
            return float(value.replace(",", "."))
        if kind == "name":
            if value in _FUNCTIONS:
                self.expect("(")
                arg = self.sum()
                self.expect(")")
                return _FUNCTIONS[value](arg)
            if value in _CONSTANTS:
                return _CONSTANTS[value]
            if value in self.names:
                return float(self.names[value])
            raise ExprError(tr("Neznámý parametr „{name}“.", name=value))
        if value == "(":
            inner = self.sum()
            self.expect(")")
            return inner
        raise ExprError(tr("Nečekané „{char}“.", char=value))


def evaluate(text: str, names: Mapping[str, float]) -> float:
    if not text.strip():
        raise ExprError(tr("Pole je prázdné."))
    try:
        value = _Parser(text, names).run()
    except ZeroDivisionError:
        raise ExprError(tr("Dělení nulou.")) from None
    except (OverflowError, RecursionError):
        raise ExprError(tr("Výraz nejde spočítat.")) from None
    except ExprError:
        raise
    except ValueError:
        raise ExprError(tr("Výsledek není reálné číslo.")) from None
    if not math.isfinite(value):
        raise ExprError(tr("Výraz nejde spočítat."))
    return value


class _AnyName(dict):
    """Kterýkoli parametr má nějakou hodnotu."""

    def __contains__(self, name: object) -> bool:
        return True

    def __missing__(self, name: str) -> float:
        return 1.0


def check_syntax(text: str) -> None:
    """Ověří jen zápis výrazu; na parametrech ani na hodnotě nezáleží."""
    if not text.strip():
        raise ExprError(tr("Pole je prázdné."))
    try:
        _Parser(text, _AnyName()).run()
    except ExprError:
        raise
    except RecursionError:
        raise ExprError(tr("Výraz nejde spočítat.")) from None
    except (ArithmeticError, ValueError):
        pass


def names_in(text: str) -> set[str]:
    """Jména parametrů použitá ve výrazu. Nečitelný výraz žádná nemá."""
    try:
        return {v for kind, v, *_ in _tokens(text)
                if kind == "name" and v not in _FUNCTIONS and v not in _CONSTANTS}
    except ExprError:
        return set()


def rename(text: str, old: str, new: str) -> str:
    try:
        tokens = _tokens(text)
    except ExprError:
        return text
    for kind, value, start, end in reversed(tokens):
        if kind == "name" and value == old:
            text = text[:start] + new + text[end:]
    return text


def is_valid_name(name: str) -> bool:
    return bool(re.fullmatch(r"[^\W\d]\w*", name)) and name not in _FUNCTIONS and name not in _CONSTANTS


def is_plain_number(text: str) -> bool:
    """Číslo bez parametrů a operací, které smí přepsat tažení myší."""
    return bool(re.fullmatch(r"\s*[-+]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?\s*", text))


def format_number(value: float) -> str:
    """Zápis čísla do pole: nejvýš 10 desetinných míst, bez zbytečných nul."""
    text = f"{value:.10f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text
