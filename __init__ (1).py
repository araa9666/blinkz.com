"""
actions/calc_engine.py — Safe arithmetic evaluator.

Ported from a separate Electron project's calcEngine.js — also called VEXA,
no relation to this assistant's own name — whose stated design rule was:
"a hand-written parser, never eval() on transcribed voice text." Same rule
applies here — this is a real tokenizer + recursive-descent parser, not a
wrapper around Python's eval()/exec(), so a malformed or adversarial
expression can only ever raise a caught ValueError, never execute arbitrary
code.

Supports: + - * / % ^ (power), parentheses, unary minus, decimals,
and a small set of safe named functions (sqrt, abs, round).
"""
from __future__ import annotations

import math
import re

_TOKEN_RE = re.compile(r"""
    \s*(?:
        (?P<NUMBER>\d+\.\d+|\.\d+|\d+)
      | (?P<NAME>[a-zA-Z_][a-zA-Z0-9_]*)
      | (?P<OP>\*\*|[+\-*/%^()])
    )
""", re.VERBOSE)

_FUNCS = {
    "sqrt":  math.sqrt,
    "abs":   abs,
    "round": round,
    "floor": math.floor,
    "ceil":  math.ceil,
}

_WORD_REPLACEMENTS = [
    (r"\bplus\b", "+"),
    (r"\bminus\b", "-"),
    (r"\btimes\b", "*"),
    (r"\bmultiplied by\b", "*"),
    (r"\bdivided by\b", "/"),
    (r"\bover\b", "/"),
    (r"\bx\b", "*"),
    (r"\bsquared\b", "^2"),
    (r"\bcubed\b", "^3"),
    (r"%\s*of\b", "*0.01*"),   # "20% of 50" → "20*0.01*50"
]


class CalcError(ValueError):
    pass


def _normalise(expr: str) -> str:
    expr = expr.strip().lower()
    for pattern, repl in _WORD_REPLACEMENTS:
        expr = re.sub(pattern, repl, expr)
    return expr


def _tokenize(expr: str) -> list[str]:
    tokens = []
    pos = 0
    while pos < len(expr):
        m = _TOKEN_RE.match(expr, pos)
        if not m or m.end() == pos:
            if expr[pos].isspace():
                pos += 1
                continue
            raise CalcError(f"Unexpected character: '{expr[pos]}'")
        pos = m.end()
        tok = m.group("NUMBER") or m.group("NAME") or m.group("OP")
        tokens.append(tok)
    return tokens


class _Parser:
    """Grammar (lowest to highest precedence):
        expr   := term (('+' | '-') term)*
        term   := factor (('*' | '/' | '%') factor)*
        factor := power
        power  := unary ('^' factor)?      # right-associative
        unary  := ('-' | '+')? atom
        atom   := NUMBER | NAME '(' expr ')' | '(' expr ')'
    """

    def __init__(self, tokens: list[str]):
        self.tokens = tokens
        self.i = 0

    def _peek(self) -> str | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def _next(self) -> str:
        tok = self._peek()
        if tok is None:
            raise CalcError("Unexpected end of expression")
        self.i += 1
        return tok

    def parse(self) -> float:
        val = self._expr()
        if self.i != len(self.tokens):
            raise CalcError(f"Unexpected token: '{self._peek()}'")
        return val

    def _expr(self) -> float:
        val = self._term()
        while self._peek() in ("+", "-"):
            op = self._next()
            rhs = self._term()
            val = val + rhs if op == "+" else val - rhs
        return val

    def _term(self) -> float:
        val = self._power()
        while self._peek() in ("*", "/", "%"):
            op = self._next()
            rhs = self._power()
            if op == "*":
                val = val * rhs
            elif op == "/":
                if rhs == 0:
                    raise CalcError("Division by zero")
                val = val / rhs
            else:
                if rhs == 0:
                    raise CalcError("Modulo by zero")
                val = math.fmod(val, rhs)
        return val

    def _power(self) -> float:
        val = self._unary()
        if self._peek() in ("^", "**"):
            self._next()
            rhs = self._power()   # right-associative
            try:
                val = math.pow(val, rhs)
            except (ValueError, OverflowError) as e:
                raise CalcError(str(e))
        return val

    def _unary(self) -> float:
        if self._peek() == "-":
            self._next()
            return -self._unary()
        if self._peek() == "+":
            self._next()
            return self._unary()
        return self._atom()

    def _atom(self) -> float:
        tok = self._next()
        if re.fullmatch(r"\d+\.\d+|\.\d+|\d+", tok):
            return float(tok)
        if tok == "(":
            val = self._expr()
            if self._peek() != ")":
                raise CalcError("Missing closing parenthesis")
            self._next()
            return val
        if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", tok):
            fn = _FUNCS.get(tok)
            if fn is None:
                raise CalcError(f"Unknown function: '{tok}'")
            if self._peek() != "(":
                raise CalcError(f"Expected '(' after function '{tok}'")
            self._next()
            arg = self._expr()
            if self._peek() != ")":
                raise CalcError("Missing closing parenthesis")
            self._next()
            return float(fn(arg))
        raise CalcError(f"Unexpected token: '{tok}'")


def evaluate(expression: str) -> float:
    """Safely evaluates an arithmetic expression. Raises CalcError on any
    malformed input — never executes arbitrary code."""
    if not expression or not expression.strip():
        raise CalcError("Empty expression")
    normalised = _normalise(expression)
    tokens = _tokenize(normalised)
    if not tokens:
        raise CalcError("Empty expression")
    return _Parser(tokens).parse()


def _fmt(value: float) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return f"{value:.6g}"


# ── Tool entry point (same calling convention as every other actions/*.py) ──

def calculate_action(parameters: dict, player=None, speak=None) -> str:
    expr = parameters.get("expression") or parameters.get("query") or ""
    try:
        result = evaluate(expr)
    except CalcError as e:
        return f"Sir, I couldn't calculate that: {e}"
    except Exception as e:
        return f"Sir, that expression isn't valid: {e}"

    text = f"{expr.strip()} = {_fmt(result)}"
    if player:
        try:
            player.write_log(f"CALC: {text}")
        except Exception:
            pass
    return text
