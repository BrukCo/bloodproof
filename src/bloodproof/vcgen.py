"""Verification: turn each definition into proof obligations and discharge
them with Z3.

The method is the one Rattle uses for its contracts: modular verification.
Each function is proved on its own, against the contracts (not the bodies)
of the functions it calls:

* its `ensures` holds for every input that satisfies its `requires`;
* no operation can trap: integer overflow, division by zero, signed
  `MIN / -1`;
* no integer conversion wraps silently (Blood wraps them without a trap);
* every call satisfies the callee's `requires`, for every input, not only
  for literal arguments (Blood's own checker stops there, see F-LANG-06);
* every `assert` holds;
* every recursive call decreases a `/// proof: decreases` measure that
  stays non-negative, so recursion ends. Without this a function could
  "prove" any `ensures` by calling itself.

Integers are mathematical integers with range constraints, which is exact
for trapping arithmetic (if nothing overflows, the machine result equals the
mathematical one) and modelled with modular reduction under
`@overflow(wrap)`. Calls are uninterpreted functions, so the same call with
the same arguments gives the same result.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field

import z3

from .ast import (
    INT_TYPES,
    Assert,
    Assign,
    Binary,
    Block,
    BoolLit,
    Call,
    Def,
    Expr,
    ExprStmt,
    If,
    IntLit,
    Let,
    Method,
    Module,
    Name,
    Return,
    Unary,
    bits,
    is_int,
    is_signed,
)

ARITH = {"+", "-", "*", "/", "%"}
ORDER = {"<", "<=", ">", ">="}
EQUALITY = {"==", "!="}


class ModelError(Exception):
    """The definition uses something BloodProof cannot model, or is ill-typed."""

    def __init__(self, message: str, node=None):
        where = f" at {node.line}:{node.col}" if node is not None else ""
        super().__init__(f"{message}{where}")


@dataclass
class Obligation:
    kind: str
    message: str
    line: int
    col: int
    guard: z3.BoolRef
    cond: z3.BoolRef
    assume_pre: bool = True
    missing_proof: bool = False  # refuted because an annotation is missing
    status: str = "pending"  # proved | refuted | unknown
    counterexample: dict[str, str] = field(default_factory=dict)
    inputs: dict[str, int | bool] = field(default_factory=dict)


@dataclass
class DefResult:
    d: Def
    verdict: str  # proved | refuted | unproved | unknown | unsupported | trusted
    obligations: list[Obligation] = field(default_factory=list)
    reason: str | None = None
    callees: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.verdict in ("proved", "trusted")


class Program:
    def __init__(self, modules: list[Module]):
        self.defs: dict[str, Def] = {}
        self.order: list[Def] = []
        for m in modules:
            for d in m.defs:
                if d.qualname in self.defs:
                    d.unsupported = d.unsupported or f"duplicate definition of {d.qualname}"
                    d.qualname = f"{d.qualname}#{d.line}"
                self.defs[d.qualname] = d
                self.order.append(d)
        self.symbols: dict[str, z3.FuncDeclRef | z3.ExprRef] = {}
        self.edges = {q: sorted(self.calls_of(d)) for q, d in self.defs.items()}
        self.scc = self._scc()

    def resolve(self, path: tuple[str, ...], ns: str) -> Def | None:
        name = ".".join(path)
        if ns and f"{ns}.{name}" in self.defs:
            return self.defs[f"{ns}.{name}"]
        return self.defs.get(name)

    def calls_of(self, d: Def) -> set[str]:
        found: set[str] = set()
        roots: list = []
        if d.body is not None:
            roots.append(d.body)
        for c in (d.requires, d.ensures[1] if d.ensures else None, d.decreases):
            if c is not None:
                roots.append(c.expr)

        def walk(n) -> None:
            if isinstance(n, Call):
                callee = self.resolve(n.path, d.namespace)
                if callee is not None:
                    found.add(callee.qualname)
            if isinstance(n, list):
                for x in n:
                    walk(x)
            elif hasattr(n, "__dataclass_fields__"):
                for f in n.__dataclass_fields__:
                    walk(getattr(n, f))

        walk(roots)
        return found

    def _scc(self) -> dict[str, int]:
        index: dict[str, int] = {}
        low: dict[str, int] = {}
        stack: list[str] = []
        on: set[str] = set()
        comp: dict[str, int] = {}
        counter = [0, 0]

        def strong(v: str) -> None:
            index[v] = low[v] = counter[0]
            counter[0] += 1
            stack.append(v)
            on.add(v)
            for w in self.edges[v]:
                if w not in index:
                    strong(w)
                    low[v] = min(low[v], low[w])
                elif w in on:
                    low[v] = min(low[v], index[w])
            if low[v] == index[v]:
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp[w] = counter[1]
                    if w == v:
                        break
                counter[1] += 1

        for v in self.defs:
            if v not in index:
                strong(v)
        return comp

    def recursive_with(self, a: str, b: str) -> bool:
        return self.scc[a] == self.scc[b]

    def symbol(self, d: Def):
        if d.qualname not in self.symbols:
            sort = z3.BoolSort() if d.ret == "bool" else z3.IntSort()
            if d.params:
                doms = [z3.BoolSort() if t == "bool" else z3.IntSort() for _, t in d.params]
                self.symbols[d.qualname] = z3.Function(f"fn:{d.qualname}", *doms, sort)
            else:
                self.symbols[d.qualname] = z3.Const(f"fn:{d.qualname}", sort)
        return self.symbols[d.qualname]


def in_range(v, ty: str):
    lo, hi = INT_TYPES[ty]
    return z3.And(v >= lo, v <= hi)


def wrap(v, ty: str):
    n = bits(ty)
    if is_signed(ty):
        return (v + 2 ** (n - 1)) % (2**n) - 2 ** (n - 1)
    return v % (2**n)


def _abs(v):
    return z3.If(v >= 0, v, -v)


def tdiv(a, b, ty: str):
    """Blood's division truncates toward zero (checked against blood 0.0.28 and 0.0.30)."""
    if not is_signed(ty):
        return a / b
    q = _abs(a) / _abs(b)
    return z3.If((a >= 0) == (b >= 0), q, -q)


def trem(a, b, ty: str):
    if not is_signed(ty):
        return a % b
    return a - b * tdiv(a, b, ty)


class State:
    def __init__(self, scopes: list[dict], pc, ret, ret_val):
        self.scopes = scopes
        self.pc = pc
        self.ret = ret
        self.ret_val = ret_val

    def copy(self) -> "State":
        return State([dict(s) for s in self.scopes], self.pc, self.ret, self.ret_val)

    def lookup(self, name: str):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    @property
    def active(self):
        return z3.simplify(z3.And(self.pc, z3.Not(self.ret)))


def _is_untyped(e: Expr) -> bool:
    return isinstance(e, IntLit) and e.suffix is None


class FnVerifier:
    def __init__(self, program: Program, d: Def):
        self.p = program
        self.d = d
        self.obligations: list[Obligation] = []
        self.facts: list = []
        self.pre_facts: list = []
        self.calls: list[tuple[Def, list, object, object]] = []  # (callee, args, result, requires)
        self.record = True
        self.assume_pre = True
        self.params: dict[str, tuple] = {}
        self.measure = None
        self.in_contract_of: str | None = None

    # ---- obligations -------------------------------------------------------

    def oblige(self, kind: str, message: str, node, guard, cond, missing: bool = False) -> None:
        if self.record:
            self.obligations.append(
                Obligation(kind, message, node.line, node.col, guard, cond, self.assume_pre, missing)
            )

    @contextlib.contextmanager
    def spec(self, record: bool = False):
        saved = self.record
        self.record = record and self.record
        try:
            yield
        finally:
            self.record = saved

    # ---- entry point -------------------------------------------------------

    def build(self) -> None:
        d = self.d
        for name, ty in d.params:
            v = z3.Bool(name) if ty == "bool" else z3.Int(name)
            self.params[name] = (v, ty)
            if is_int(ty):
                self.facts.append(in_range(v, ty))
        top = lambda scopes: State(scopes, z3.BoolVal(True), z3.BoolVal(False), None)

        pre = z3.BoolVal(True)
        if d.requires is not None:
            self.assume_pre = False
            self.in_contract_of = d.qualname
            pre, ty = self.eval(d.requires.expr, top([dict(self.params)]), "bool")
            self.in_contract_of = None
            self.assume_pre = True
            if ty != "bool":
                raise ModelError("`requires` must be a bool", d.requires.expr)
        self.pre_facts.append(pre)

        if d.decreases is not None:
            self.in_contract_of = d.qualname
            self.measure, ty = self.eval(d.decreases.expr, top([dict(self.params)]), None)
            self.in_contract_of = None
            if not is_int(ty):
                raise ModelError("a `decreases` measure must be an integer", d.decreases.expr)

        assert d.body is not None
        st = top([dict(self.params)])
        tail, tty = self.exec_block(d.body, st, d.ret if d.ret != "unit" else None)
        result = None
        if d.ret != "unit":
            if tail is not None and tty != d.ret:
                raise ModelError(f"the body returns {tty}, the signature says {d.ret}", d.body)
            if tail is None and st.ret_val is None:
                raise ModelError("the body produces no value", d.body)
            if st.ret_val is None:
                result = tail
            elif tail is None:
                result = st.ret_val
            else:
                result = z3.If(st.ret, st.ret_val, tail)

        if d.ensures is not None:
            binder, c = d.ensures
            if d.ret == "unit":
                raise ModelError("`ensures` on a function with no result", c.expr)
            scopes = [dict(self.params), {binder: (result, d.ret)}]
            self.in_contract_of = d.qualname
            post, ty = self.eval(c.expr, top(scopes), "bool")
            self.in_contract_of = None
            self.oblige("postcondition", f"ensures {{ {binder} => {c.text} }}", c.expr, z3.BoolVal(True), post)

    # ---- statements --------------------------------------------------------

    def exec_block(self, block: Block, st: State, expected: str | None):
        st.scopes.append({})
        for s in block.stmts:
            self.exec_stmt(s, st)
        if block.tail is not None:
            val, ty = self.eval(block.tail, st, expected)
        else:
            val, ty = None, "unit"
        st.scopes.pop()
        return val, ty

    def exec_stmt(self, s, st: State) -> None:
        if isinstance(s, Let):
            v, ty = self.eval(s.value, st, s.ty)
            if ty == "unit":
                raise ModelError("`let` of a value with no type", s)
            if s.ty is not None and ty != s.ty:
                raise ModelError(f"`let {s.name}: {s.ty}` is given a {ty}", s)
            st.scopes[-1][s.name] = (v, ty)
        elif isinstance(s, Assign):
            for i in range(len(st.scopes) - 1, -1, -1):
                if s.name in st.scopes[i]:
                    if i == 0:
                        raise ModelError(f"assignment to parameter `{s.name}`", s)
                    old_ty = st.scopes[i][s.name][1]
                    v, ty = self.eval(s.value, st, old_ty)
                    if ty != old_ty:
                        raise ModelError(f"`{s.name}` is a {old_ty}, assigned a {ty}", s)
                    st.scopes[i][s.name] = (v, ty)
                    return
            raise ModelError(f"assignment to unknown name `{s.name}`", s)
        elif isinstance(s, Assert):
            v, ty = self.eval(s.cond, st, "bool")
            if ty != "bool":
                raise ModelError("`assert` needs a bool", s)
            self.oblige("assertion", "assert", s, st.active, v)
            st.pc = z3.And(st.pc, v)
        elif isinstance(s, Return):
            if s.value is None:
                if self.d.ret != "unit":
                    raise ModelError("`return` without a value", s)
                v = None
            else:
                v, ty = self.eval(s.value, st, self.d.ret)
                if ty != self.d.ret:
                    raise ModelError(f"returns {ty}, the signature says {self.d.ret}", s)
            if v is not None:
                st.ret_val = v if st.ret_val is None else z3.If(st.active, v, st.ret_val)
            st.ret = z3.simplify(z3.Or(st.ret, st.pc))
        elif isinstance(s, ExprStmt):
            self.eval(s.expr, st, None)
        else:  # pragma: no cover
            raise ModelError(f"statement {type(s).__name__}", s)

    # ---- expressions -------------------------------------------------------

    def eval(self, e: Expr, st: State, expected: str | None):
        if isinstance(e, IntLit):
            ty = e.suffix or (expected if is_int(expected) else None)
            if ty is None:
                raise ModelError("integer literal without a type (write a suffix such as `5u64`)", e)
            lo, hi = INT_TYPES[ty]
            if not lo <= e.value <= hi:
                raise ModelError(f"literal {e.value} does not fit {ty}", e)
            return z3.IntVal(e.value), ty
        if isinstance(e, BoolLit):
            return z3.BoolVal(e.value), "bool"
        if isinstance(e, Name):
            return self.name(e, st)
        if isinstance(e, Unary):
            if e.op == "!":
                v, ty = self.eval(e.operand, st, "bool")
                if ty != "bool":
                    raise ModelError("`!` needs a bool", e)
                return z3.Not(v), "bool"
            v, ty = self.eval(e.operand, st, expected)
            if not is_int(ty):
                raise ModelError("unary `-` needs an integer", e)
            return self.arith_result(-v, ty, e, st, "-x"), ty
        if isinstance(e, Binary):
            return self.binary(e, st, expected)
        if isinstance(e, If):
            return self.if_(e, st, expected)
        if isinstance(e, Call):
            if len(e.path) == 2 and st.lookup(e.path[0]) is not None:
                recv = Name(e.line, e.col, (e.path[0],))
                return self.method(Method(e.line, e.col, recv, e.path[1], e.args), st)
            return self.call(e, st)
        if isinstance(e, Method):
            return self.method(e, st)
        raise ModelError(f"expression {type(e).__name__}", e)  # pragma: no cover

    def name(self, e: Name, st: State):
        if len(e.path) == 1:
            found = st.lookup(e.path[0])
            if found is None:
                raise ModelError(f"unknown name `{e.path[0]}`", e)
            return found
        if len(e.path) == 3 and e.path[0] == "std" and e.path[1] in INT_TYPES and e.path[2] in ("MAX", "MIN"):
            lo, hi = INT_TYPES[e.path[1]]
            return z3.IntVal(hi if e.path[2] == "MAX" else lo), e.path[1]
        raise ModelError(f"name `{'.'.join(e.path)}`", e)

    def arith_result(self, v, ty: str, node, st: State, what: str):
        if self.d.wrap:
            return wrap(v, ty)
        self.oblige("overflow", f"`{what}` stays within {ty}", node, st.active, in_range(v, ty))
        return v

    def binary(self, e: Binary, st: State, expected: str | None):
        op = e.op
        if op in ("&&", "||"):
            lv, lt = self.eval(e.left, st, "bool")
            saved = st.pc
            st.pc = z3.And(saved, lv) if op == "&&" else z3.And(saved, z3.Not(lv))
            rv, rt = self.eval(e.right, st, "bool")
            st.pc = saved
            if lt != "bool" or rt != "bool":
                raise ModelError(f"`{op}` needs bools", e)
            return (z3.And(lv, rv) if op == "&&" else z3.Or(lv, rv)), "bool"

        want = expected if op in ARITH else None
        if _is_untyped(e.left) and not _is_untyped(e.right):
            rv, rt = self.eval(e.right, st, want)
            lv, lt = self.eval(e.left, st, rt)
        else:
            lv, lt = self.eval(e.left, st, want)
            rv, rt = self.eval(e.right, st, lt)
        if lt != rt:
            raise ModelError(f"`{op}` between {lt} and {rt}", e)
        if op in EQUALITY:
            if lt not in INT_TYPES and lt != "bool":
                raise ModelError(f"`{op}` on {lt}", e)
            return (lv == rv if op == "==" else lv != rv), "bool"
        if not is_int(lt):
            raise ModelError(f"`{op}` needs integers", e)
        if op in ORDER:
            return {"<": lv < rv, "<=": lv <= rv, ">": lv > rv, ">=": lv >= rv}[op], "bool"
        if op in ("+", "-", "*"):
            raw = {"+": lv + rv, "-": lv - rv, "*": lv * rv}[op]
            return self.arith_result(raw, lt, e, st, f"{op}"), lt
        # `/` and `%` trap on zero and on signed MIN / -1 even under @overflow(wrap).
        self.oblige("division_by_zero", f"divisor of `{op}` is not zero", e, st.active, rv != 0)
        if is_signed(lt):
            lo = INT_TYPES[lt][0]
            self.oblige(
                "overflow", f"`{op}` is not {lt} MIN by -1", e, st.active, z3.Not(z3.And(lv == lo, rv == -1))
            )
        return (tdiv(lv, rv, lt) if op == "/" else trem(lv, rv, lt)), lt

    def if_(self, e: If, st: State, expected: str | None):
        c, ct = self.eval(e.cond, st, "bool")
        if ct != "bool":
            raise ModelError("`if` needs a bool condition", e.cond)
        s1 = st.copy()
        s1.pc = z3.And(st.pc, c)
        v1, t1 = self.exec_block(e.then, s1, expected)
        s2 = st.copy()
        s2.pc = z3.And(st.pc, z3.Not(c))
        if isinstance(e.else_, If):
            v2, t2 = self.if_(e.else_, s2, expected)
        elif isinstance(e.else_, Block):
            v2, t2 = self.exec_block(e.else_, s2, expected)
        else:
            v2, t2 = None, "unit"
        for i, scope in enumerate(st.scopes):
            for name in scope:
                a, ty = s1.scopes[i][name]
                b, _ = s2.scopes[i][name]
                scope[name] = (a if a.eq(b) else z3.If(c, a, b), ty)
        st.ret = z3.simplify(z3.If(c, s1.ret, s2.ret))
        if s1.ret_val is None:
            st.ret_val = s2.ret_val
        elif s2.ret_val is None:
            st.ret_val = s1.ret_val
        else:
            st.ret_val = z3.If(c, s1.ret_val, s2.ret_val)
        if t1 == "unit" and t2 == "unit":
            return None, "unit"
        if t1 == "unit":  # a branch that returns early has no value
            return v2, t2
        if t2 == "unit":
            return v1, t1
        if t1 != t2:
            raise ModelError(f"`if` branches give {t1} and {t2}", e)
        return z3.If(c, v1, v2), t1

    def method(self, e: Method, st: State):
        if e.name.startswith("to_") and e.name[3:] in INT_TYPES and not e.args:
            target = e.name[3:]
            v, ty = self.eval(e.receiver, st, None)
            if not is_int(ty):
                raise ModelError(f"`{e.name}` on {ty}", e)
            if target == ty:
                return v, ty
            self.oblige(
                "lossless_conversion",
                f"`{ty}` to `{target}` keeps the value (Blood wraps conversions silently)",
                e,
                st.active,
                in_range(v, target),
            )
            return wrap(v, target), target
        raise ModelError(f"method `.{e.name}()`", e)

    def call(self, e: Call, st: State):
        callee = self.p.resolve(e.path, self.d.namespace)
        name = ".".join(e.path)
        if callee is None:
            raise ModelError(f"call to `{name}`, which is not defined in the files given", e)
        if callee.kind != "fn" or callee.unsupported_signature is not None:
            raise ModelError(f"call to `{name}`, whose signature BloodProof cannot model", e)
        if self.in_contract_of is not None and self.p.recursive_with(self.in_contract_of, callee.qualname):
            raise ModelError(f"the contract of `{self.in_contract_of}` calls `{name}`, which calls it back", e)
        if len(e.args) != len(callee.params):
            raise ModelError(f"`{name}` takes {len(callee.params)} argument(s), given {len(e.args)}", e)
        values = []
        arg_env: dict[str, tuple] = {}
        for arg, (pname, pty) in zip(e.args, callee.params):
            v, ty = self.eval(arg, st, pty)
            if ty != pty:
                raise ModelError(f"argument `{pname}` of `{name}` is a {pty}, given a {ty}", arg)
            values.append(v)
            arg_env[pname] = (v, pty)

        def spec_state(extra: dict | None = None) -> State:
            scopes = [dict(arg_env)] + ([extra] if extra else [])
            return State(scopes, z3.BoolVal(True), z3.BoolVal(False), None)

        req = z3.BoolVal(True)
        if callee.requires is not None:
            with self.spec():
                req, _ = self.eval(callee.requires.expr, spec_state(), "bool")
            self.oblige(
                "precondition",
                f"`{callee.qualname}` requires {callee.requires.text}",
                e,
                st.active,
                req,
            )

        if self.record and self.p.recursive_with(self.d.qualname, callee.qualname):
            if self.measure is None or callee.decreases is None:
                missing = self.d if self.measure is None else callee
                self.oblige(
                    "termination",
                    f"recursive call to `{callee.qualname}` ends: add `/// proof: decreases <expr>` to `{missing.name}`",
                    e,
                    st.active,
                    z3.BoolVal(False),
                    missing=True,
                )
            else:
                with self.spec():
                    m, mty = self.eval(callee.decreases.expr, spec_state(), None)
                self.oblige(
                    "termination",
                    f"recursive call to `{callee.qualname}` decreases `{callee.decreases.text}` and keeps it >= 0",
                    e,
                    st.active,
                    z3.And(m >= 0, m < self.measure),
                )

        if callee.ret == "unit":
            return None, "unit"
        sym = self.p.symbol(callee)
        result = sym(*values) if callee.params else sym
        if is_int(callee.ret):
            self.facts.append(in_range(result, callee.ret))
        if callee.ensures is not None:
            binder, c = callee.ensures
            with self.spec():
                post, _ = self.eval(c.expr, spec_state({binder: (result, callee.ret)}), "bool")
            self.facts.append(z3.Implies(req, post))
        self.calls.append((callee, values, result, req))
        return result, callee.ret


def _value(model: z3.ModelRef, v) -> int | bool:
    r = model.eval(v, model_completion=True)
    if z3.is_true(r):
        return True
    if z3.is_false(r):
        return False
    return r.as_long()


def prove_obligation(fv: FnVerifier, ob: Obligation, timeout_ms: int) -> None:
    if ob.missing_proof:
        ob.status = "refuted"
        return
    s = z3.Solver()
    s.set(timeout=timeout_ms)
    s.add(*fv.facts)
    if ob.assume_pre:
        s.add(*fv.pre_facts)
    s.add(ob.guard)
    s.add(z3.Not(ob.cond))
    r = s.check()
    if r == z3.unsat:
        ob.status = "proved"
    elif r == z3.sat:
        ob.status = "refuted"
        m = s.model()
        for name, (v, _) in fv.params.items():
            ob.inputs[name] = _value(m, v)
            ob.counterexample[name] = str(ob.inputs[name]).lower()
        seen = set()
        for callee, args, res, req in fv.calls:
            if not z3.is_true(m.eval(req, model_completion=True)):
                continue  # the call itself would trap; its result means nothing
            shown = ", ".join(str(_value(m, a)).lower() for a in args)
            key = f"{callee.name}({shown})"
            if key not in seen:
                seen.add(key)
                ob.counterexample[key] = str(_value(m, res)).lower()
    else:
        ob.status = "unknown"


def verify_def(program: Program, d: Def, timeout_ms: int = 10000) -> DefResult:
    callees = program.edges.get(d.qualname, [])
    if d.trusted is not None:
        return DefResult(d, "trusted", reason=d.trusted, callees=callees)
    if d.unsupported is not None:
        return DefResult(d, "unsupported", reason=d.unsupported, callees=callees)
    fv = FnVerifier(program, d)
    try:
        fv.build()
    except ModelError as err:
        return DefResult(d, "unsupported", reason=str(err), callees=callees)
    for ob in fv.obligations:
        prove_obligation(fv, ob, timeout_ms)
    statuses = {ob.status for ob in fv.obligations}
    real_refutation = any(ob.status == "refuted" and not ob.missing_proof for ob in fv.obligations)
    if real_refutation:
        verdict = "refuted"
    elif "refuted" in statuses:
        verdict = "unproved"  # only a missing annotation stands in the way
    elif "unknown" in statuses:
        verdict = "unknown"
    else:
        verdict = "proved"
    return DefResult(d, verdict, fv.obligations, callees=callees)


def verify(modules: list[Module], timeout_ms: int = 10000) -> tuple[Program, list[DefResult]]:
    program = Program(modules)
    return program, [verify_def(program, d, timeout_ms) for d in program.order]
