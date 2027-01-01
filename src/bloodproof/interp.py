"""A concrete interpreter for the provable subset, with Blood's runtime
semantics: trapping arithmetic, truncating division, silently wrapping
conversions, and runtime checks of `requires`, `ensures` and `assert`.

BloodProof uses it as an oracle, as the Rattle edition of proof-gap-lab used
Rattle's interpreter: every refuted obligation is replayed on its
counterexample to show the failure is real, and the tests run proved
functions on random inputs to check that the prover is not unsound.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ast import (
    INT_TYPES,
    Assert,
    Assign,
    Binary,
    Block,
    BoolLit,
    Call,
    Def,
    ExprStmt,
    If,
    IntLit,
    Let,
    Method,
    Name,
    Return,
    Unary,
    bits,
    is_signed,
)
from .vcgen import Program


class Trap(Exception):
    def __init__(self, kind: str, where: str, detail: str = ""):
        super().__init__(f"{kind} in {where}{': ' + detail if detail else ''}")
        self.kind = kind
        self.where = where
        self.detail = detail


class _Return(Exception):
    def __init__(self, value):
        self.value = value


@dataclass
class Event:
    kind: str  # silent_wrap
    where: str
    detail: str


def _wrap(v: int, ty: str) -> int:
    n = bits(ty)
    v %= 2**n
    if is_signed(ty) and v >= 2 ** (n - 1):
        v -= 2**n
    return v


def _tdiv(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


class Interpreter:
    def __init__(self, program: Program, max_steps: int = 2_000_000, max_depth: int = 400):
        self.p = program
        self.max_steps = max_steps
        self.max_depth = max_depth
        self.steps = 0
        self.depth = 0
        self.events: list[Event] = []

    def run(self, d: Def, args: list) -> object:
        self.steps = 0
        self.depth = 0
        self.events = []
        return self.invoke(d, args)

    def invoke(self, d: Def, args: list):
        if d.body is None:
            raise Trap("unmodelled_call", d.qualname, "its body is outside the subset")
        self.depth += 1
        if self.depth > self.max_depth:
            raise Trap("stack_exhaustion", d.qualname, f"recursion deeper than {self.max_depth}")
        env = {name: v for (name, _), v in zip(d.params, args)}
        types = dict(d.params)
        if d.requires is not None and not self.eval(d.requires.expr, [dict(env)], [types], d):
            raise Trap("requires_violation", d.qualname, d.requires.text)
        try:
            result = self.block(d.body, [dict(env)], [dict(types)], d)
        except _Return as r:
            result = r.value
        if d.ensures is not None:
            binder, c = d.ensures
            if not self.eval(c.expr, [dict(env), {binder: result}], [types, {binder: d.ret}], d):
                raise Trap("ensures_violation", d.qualname, c.text)
        self.depth -= 1
        return result

    def block(self, b: Block, env: list[dict], types: list[dict], d: Def):
        env.append({})
        types.append({})
        for s in b.stmts:
            self.stmt(s, env, types, d)
        value = self.eval(b.tail, env, types, d) if b.tail is not None else None
        env.pop()
        types.pop()
        return value

    def stmt(self, s, env, types, d: Def) -> None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise Trap("step_budget_exceeded", d.qualname)
        if isinstance(s, Let):
            env[-1][s.name] = self.eval(s.value, env, types, d, s.ty)
            types[-1][s.name] = s.ty or self.type_of(s.value, env, types, d)
        elif isinstance(s, Assign):
            for scope, tys in zip(reversed(env), reversed(types)):
                if s.name in scope:
                    scope[s.name] = self.eval(s.value, env, types, d, tys[s.name])
                    return
        elif isinstance(s, Assert):
            if not self.eval(s.cond, env, types, d):
                raise Trap("assertion_failed", d.qualname, f"line {s.line}")
        elif isinstance(s, Return):
            raise _Return(None if s.value is None else self.eval(s.value, env, types, d, d.ret))
        elif isinstance(s, ExprStmt):
            self.eval(s.expr, env, types, d)

    def lookup(self, name: str, env: list[dict], types: list[dict]):
        for scope, tys in zip(reversed(env), reversed(types)):
            if name in scope:
                return scope[name], tys[name]
        raise KeyError(name)

    def type_of(self, e, env, types, d: Def, expected: str | None = None) -> str:
        """The static type of an expression (the verifier already checked it)."""
        if isinstance(e, IntLit):
            return e.suffix or expected or "i64"
        if isinstance(e, BoolLit):
            return "bool"
        if isinstance(e, Name):
            if len(e.path) == 1:
                return self.lookup(e.path[0], env, types)[1]
            return e.path[1]
        if isinstance(e, Unary):
            return "bool" if e.op == "!" else self.type_of(e.operand, env, types, d, expected)
        if isinstance(e, Binary):
            if e.op in ("&&", "||", "==", "!=", "<", "<=", ">", ">="):
                return "bool"
            if isinstance(e.left, IntLit) and e.left.suffix is None:
                return self.type_of(e.right, env, types, d, expected)
            return self.type_of(e.left, env, types, d, expected)
        if isinstance(e, If):
            t = e.then.tail
            if t is None:
                if isinstance(e.else_, If):
                    return self.type_of(e.else_, env, types, d, expected)
                if isinstance(e.else_, Block) and e.else_.tail is not None:
                    return self.type_of(e.else_.tail, env, types, d, expected)
                return expected or "unit"
            return self.type_of(t, env, types, d, expected)
        if isinstance(e, Call):
            if len(e.path) == 2 and any(e.path[0] in s for s in env):
                return e.path[1][3:]
            callee = self.p.resolve(e.path, d.namespace)
            return callee.ret if callee else "unit"
        if isinstance(e, Method):
            return e.name[3:]
        return expected or "unit"

    def check(self, v: int, ty: str, d: Def, what: str) -> int:
        if d.wrap:
            return _wrap(v, ty)
        lo, hi = INT_TYPES[ty]
        if not lo <= v <= hi:
            raise Trap("integer_overflow", d.qualname, f"{what} = {v} does not fit {ty}")
        return v

    def eval(self, e, env, types, d: Def, expected: str | None = None):
        if isinstance(e, IntLit):
            return e.value
        if isinstance(e, BoolLit):
            return e.value
        if isinstance(e, Name):
            if len(e.path) == 1:
                return self.lookup(e.path[0], env, types)[0]
            lo, hi = INT_TYPES[e.path[1]]
            return hi if e.path[2] == "MAX" else lo
        if isinstance(e, Unary):
            v = self.eval(e.operand, env, types, d, expected)
            if e.op == "!":
                return not v
            return self.check(-v, self.type_of(e.operand, env, types, d, expected), d, "-x")
        if isinstance(e, Binary):
            return self.binary(e, env, types, d, expected)
        if isinstance(e, If):
            if self.eval(e.cond, env, types, d):
                return self.block(e.then, env, types, d)
            if isinstance(e.else_, If):
                return self.eval(e.else_, env, types, d, expected)
            if isinstance(e.else_, Block):
                return self.block(e.else_, env, types, d)
            return None
        if isinstance(e, Call):
            if len(e.path) == 2 and any(e.path[0] in s for s in env):
                return self.convert(Name(e.line, e.col, (e.path[0],)), e.path[1], env, types, d)
            callee = self.p.resolve(e.path, d.namespace)
            args = [self.eval(a, env, types, d, pty) for a, (_, pty) in zip(e.args, callee.params)]
            return self.invoke(callee, args)
        if isinstance(e, Method):
            return self.convert(e.receiver, e.name, env, types, d)
        raise Trap("unmodelled", d.qualname, type(e).__name__)

    def convert(self, recv, name: str, env, types, d: Def):
        v = self.eval(recv, env, types, d)
        target = name[3:]
        out = _wrap(v, target)
        if out != v:
            self.events.append(Event("silent_wrap", d.qualname, f"{v}.{name}() = {out}"))
        return out

    def binary(self, e: Binary, env, types, d: Def, expected):
        op = e.op
        if op == "&&":
            return bool(self.eval(e.left, env, types, d)) and bool(self.eval(e.right, env, types, d))
        if op == "||":
            return bool(self.eval(e.left, env, types, d)) or bool(self.eval(e.right, env, types, d))
        if isinstance(e.left, IntLit) and e.left.suffix is None:
            ty = self.type_of(e.right, env, types, d, expected)
        else:
            ty = self.type_of(e.left, env, types, d, expected if op in "+-*/%" else None)
        a = self.eval(e.left, env, types, d, ty)
        b = self.eval(e.right, env, types, d, ty)
        if op == "==":
            return a == b
        if op == "!=":
            return a != b
        if op in ("<", "<=", ">", ">="):
            return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
        if op in ("+", "-", "*"):
            return self.check({"+": a + b, "-": a - b, "*": a * b}[op], ty, d, f"{a} {op} {b}")
        if b == 0:
            raise Trap("division_by_zero", d.qualname, f"{a} {op} 0")
        if is_signed(ty) and a == INT_TYPES[ty][0] and b == -1:
            raise Trap("integer_overflow", d.qualname, f"{a} {op} -1")
        q = _tdiv(a, b)
        return q if op == "/" else a - b * q
