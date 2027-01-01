"""Syntax tree for the provable subset of Blood."""

from __future__ import annotations

from dataclasses import dataclass, field

from .lexer import Token

INT_TYPES: dict[str, tuple[int, int]] = {
    "u8": (0, 2**8 - 1),
    "u16": (0, 2**16 - 1),
    "u32": (0, 2**32 - 1),
    "u64": (0, 2**64 - 1),
    "i8": (-(2**7), 2**7 - 1),
    "i16": (-(2**15), 2**15 - 1),
    "i32": (-(2**31), 2**31 - 1),
    "i64": (-(2**63), 2**63 - 1),
}
SCALAR_TYPES = set(INT_TYPES) | {"bool"}


def is_int(ty: str | None) -> bool:
    return ty in INT_TYPES


def is_signed(ty: str) -> bool:
    return ty.startswith("i")


def bits(ty: str) -> int:
    return int(ty[1:])


@dataclass
class Node:
    line: int
    col: int


# ---- expressions -----------------------------------------------------------


@dataclass
class IntLit(Node):
    value: int
    suffix: str | None


@dataclass
class BoolLit(Node):
    value: bool


@dataclass
class Name(Node):
    """A bare or dotted name: a local, or a constant such as `std.u64.MAX`."""

    path: tuple[str, ...]


@dataclass
class Unary(Node):
    op: str  # "-" or "!"
    operand: "Expr"


@dataclass
class Binary(Node):
    op: str
    left: "Expr"
    right: "Expr"


@dataclass
class If(Node):
    cond: "Expr"
    then: "Block"
    else_: "Block | If | None"


@dataclass
class Call(Node):
    """`f(args)` or `ns.f(args)`; `x.to_u64()` also parses here and is
    resolved as a method call when `x` is a local."""

    path: tuple[str, ...]
    args: list["Expr"]


@dataclass
class Method(Node):
    receiver: "Expr"
    name: str
    args: list["Expr"]


Expr = IntLit | BoolLit | Name | Unary | Binary | If | Call | Method


# ---- statements ------------------------------------------------------------


@dataclass
class Let(Node):
    name: str
    ty: str | None
    value: Expr


@dataclass
class Assign(Node):
    name: str
    value: Expr


@dataclass
class Assert(Node):
    cond: Expr


@dataclass
class Return(Node):
    value: Expr | None


@dataclass
class ExprStmt(Node):
    expr: Expr


Stmt = Let | Assign | Assert | Return | ExprStmt


@dataclass
class Block(Node):
    stmts: list[Stmt]
    tail: Expr | None


# ---- definitions -----------------------------------------------------------


@dataclass
class Contract:
    expr: Expr
    text: str


@dataclass
class Def:
    """Every top-level definition that must carry a proof."""

    name: str
    qualname: str
    namespace: str
    file: str
    line: int
    kind: str  # "fn" or the Blood keyword of an item outside the subset
    item_tokens: list[Token]  # the whole item, with its doc comments and attributes
    contract_tokens: list[Token]  # the signature and the proof annotations
    trusted: str | None = None  # reason given in `/// proof: trusted <reason>`
    unsupported: str | None = None  # why BloodProof cannot model it

    # Only for functions whose signature is inside the subset:
    params: list[tuple[str, str]] = field(default_factory=list)
    ret: str = "unit"
    requires: Contract | None = None
    ensures: tuple[str, Contract] | None = None
    decreases: Contract | None = None
    body: Block | None = None
    wrap: bool = False  # @overflow(wrap)

    @property
    def has_signature(self) -> bool:
        return self.kind == "fn" and self.unsupported_signature is None

    unsupported_signature: str | None = None


@dataclass
class Module:
    file: str
    defs: list[Def]
