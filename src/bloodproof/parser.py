"""Parser: Blood source -> definitions.

Every top-level item becomes a `Def`, because every definition must carry its
proof. Functions inside the provable subset get a full tree. Anything else is
still recorded, with the reason BloodProof cannot model it, so that it is
refused (or listed as trusted) instead of being skipped in silence.

Proof annotations are `///` doc comments, so annotated files stay valid Blood:

    /// proof: decreases n
    /// proof: trusted <reason>
"""

from __future__ import annotations

from .ast import (
    SCALAR_TYPES,
    Assert,
    Assign,
    Binary,
    Block,
    BoolLit,
    Call,
    Contract,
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
    Stmt,
    Unary,
)
from .lexer import Token, lex, render

ITEM_START = {
    "pub", "priv", "fn", "struct", "enum", "type", "trait", "impl", "namespace",
    "@", "test", "const", "linear", "extern", "bench",
}
# Items with no executable code and so no proof obligation.
DATA_ITEMS = {"struct", "enum", "test"}
# Attributes that do not change what a function computes.
HARMLESS_ATTRS = {"inline", "noinline", "cold", "budget", "doc"}
UNSUPPORTED_KEYWORDS = {
    "match": "`match`",
    "loop": "`loop`",
    "while": "`while` loops",
    "for": "`for` loops",
    "try": "`try`/`catch`",
    "defer": "`defer`",
    "fail": "`fail`",
    "provide": "`provide`",
    "break": "`break`",
    "continue": "`continue`",
}
COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}
COMPOUND = {"+=": "+", "-=": "-", "*=": "*", "/=": "/", "%=": "%"}


class Unsupported(Exception):
    def __init__(self, message: str, tok: Token):
        super().__init__(message)
        self.message = message
        self.tok = tok


class ParseError(Exception):
    pass


def parse_file(path: str, src: str | None = None) -> Module:
    if src is None:
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
    return Parser(lex(src), path).module()


class Parser:
    def __init__(self, tokens: list[Token], file: str):
        self.t = tokens
        self.i = 0
        self.file = file

    # ---- helpers -----------------------------------------------------------

    def peek(self, k: int = 0) -> Token:
        return self.t[min(self.i + k, len(self.t) - 1)]

    def at(self, text: str, k: int = 0) -> bool:
        tok = self.peek(k)
        return tok.text == text and tok.kind in ("op", "ident")

    def advance(self) -> Token:
        tok = self.peek()
        self.i = min(self.i + 1, len(self.t) - 1)
        return tok

    def expect(self, text: str) -> Token:
        if not self.at(text):
            tok = self.peek()
            raise Unsupported(f"expected `{text}`, found `{tok.text or 'end of file'}`", tok)
        return self.advance()

    def ident(self) -> Token:
        tok = self.peek()
        if tok.kind != "ident":
            raise Unsupported(f"expected a name, found `{tok.text or 'end of file'}`", tok)
        return self.advance()

    def skip_item(self, start: int) -> None:
        """Skip to the next top-level item, whatever this one contains."""
        self.i = start
        depth = 0
        first = True
        while self.peek().kind != "eof":
            tok = self.peek()
            if not first and depth == 0 and tok.nl_before and (tok.kind == "doc" or (tok.kind in ("op", "ident") and tok.text in ITEM_START)):
                break
            if tok.kind == "op" and tok.text in "({[":
                depth += 1
            elif tok.kind == "op" and tok.text in ")}]":
                depth = max(0, depth - 1)
            self.advance()
            first = False

    # ---- items -------------------------------------------------------------

    def module(self) -> Module:
        defs: list[Def] = []
        ns = ""
        docs: list[Token] = []
        attrs: list[tuple[str, str]] = []
        item_start: int | None = None
        while self.peek().kind != "eof":
            tok = self.peek()
            if tok.kind == "doc":
                item_start = self.i if item_start is None else item_start
                docs.append(self.advance())
                continue
            if self.at("@"):
                item_start = self.i if item_start is None else item_start
                self.advance()
                name = self.ident().text
                arg = ""
                if self.at("("):
                    arg_start = self.i
                    self.skip_group()
                    arg = render(self.t[arg_start + 1 : self.i - 1])
                attrs.append((name, arg))
                continue
            if self.at("namespace"):
                self.advance()
                ns = self.path()
                docs, attrs, item_start = [], [], None
                continue
            start = self.i if item_start is None else item_start
            kw_index = self.i
            if self.at("pub") or self.at("priv"):
                self.advance()
            if self.at("fn"):
                defs.append(self.fn(ns, docs, attrs, start))
            else:
                kw = self.peek()
                keyword = kw.text
                name = self.peek(1).text if self.peek(1).kind == "ident" else keyword
                self.skip_item(kw_index)
                if keyword not in DATA_ITEMS:
                    items = self.t[start : self.i]
                    d = Def(
                        name=name,
                        qualname=f"{ns}.{name}" if ns else name,
                        namespace=ns,
                        file=self.file,
                        line=kw.line,
                        kind=keyword,
                        item_tokens=items,
                        contract_tokens=items,
                        unsupported=f"`{keyword}` items are outside the provable subset",
                    )
                    d.trusted = self.directives(docs, d)[1]
                    defs.append(d)
            docs, attrs, item_start = [], [], None
        return Module(self.file, defs)

    def path(self) -> str:
        parts = [self.ident().text]
        while self.at(".") and self.peek(1).kind == "ident":
            self.advance()
            parts.append(self.advance().text)
        return ".".join(parts)

    def skip_group(self) -> None:
        depth = 0
        while self.peek().kind != "eof":
            tok = self.advance()
            if tok.kind == "op" and tok.text in "({[":
                depth += 1
            elif tok.kind == "op" and tok.text in ")}]":
                depth -= 1
                if depth == 0:
                    return

    def directives(self, docs: list[Token], d: Def) -> tuple[Contract | None, str | None]:
        """Read `/// proof: ...` annotations."""
        decreases = None
        trusted = None
        for doc in docs:
            text = doc.text.strip()
            if not text.startswith("proof:"):
                continue
            rest = text[len("proof:") :].strip()
            if rest.startswith("decreases"):
                src = rest[len("decreases") :].strip()
                sub = Parser(lex(src, doc.line, doc.col), self.file)
                expr = sub.expr()
                if sub.peek().kind != "eof":
                    raise Unsupported("unexpected text after the `decreases` measure", sub.peek())
                decreases = Contract(expr, src)
            elif rest.startswith("trusted"):
                trusted = rest[len("trusted") :].strip().strip('"') or "no reason given"
            else:
                raise Unsupported(f"unknown proof annotation `{rest}` (use `decreases <expr>` or `trusted <reason>`)", doc)
        return decreases, trusted

    def fn(self, ns: str, docs: list[Token], attrs: list[tuple[str, str]], start: int) -> Def:
        fn_index = self.i
        fn_tok = self.expect("fn")
        name = self.path()
        d = Def(
            name=name,
            qualname=f"{ns}.{name}" if ns else name,
            namespace=ns,
            file=self.file,
            line=fn_tok.line,
            kind="fn",
            item_tokens=[],
            contract_tokens=[],
        )
        sig_start = self.i
        body_start = None
        try:
            d.decreases, d.trusted = self.directives(docs, d)
            for attr, arg in attrs:
                if attr == "overflow" and arg in ("wrap", "trap"):
                    d.wrap = arg == "wrap"
                elif attr not in HARMLESS_ATTRS:
                    raise Unsupported(f"attribute `@{attr}`", fn_tok)
            if "." in name:
                raise Unsupported("methods (`T.f`)", fn_tok)
            if self.at("<"):
                raise Unsupported("generic functions", self.peek())
            self.expect("(")
            while not self.at(")"):
                if self.at("mut") or self.at("move"):
                    raise Unsupported(f"`{self.peek().text}` parameters", self.peek())
                pname = self.ident().text
                self.expect(":")
                d.params.append((pname, self.type_()))
                if not self.at(")"):
                    self.expect(",")
            self.expect(")")
            if self.at("->"):
                self.advance()
                d.ret = self.type_()
            while not self.at("{"):
                if self.at("needs"):
                    raise Unsupported("effects (`needs`)", self.peek())
                if self.at("fails"):
                    raise Unsupported("failures (`fails`)", self.peek())
                if self.at("requires"):
                    self.advance()
                    s = self.i
                    e = self.expr()
                    d.requires = Contract(e, render(self.t[s : self.i]))
                elif self.at("ensures"):
                    self.advance()
                    self.expect("{")
                    binder = self.ident().text
                    self.expect("=>")
                    s = self.i
                    e = self.expr()
                    text = render(self.t[s : self.i])
                    self.expect("}")
                    d.ensures = (binder, Contract(e, text))
                else:
                    raise Unsupported(f"unexpected `{self.peek().text}` in the signature", self.peek())
            body_start = self.i
            d.contract_tokens = [t for t in docs if t.text.strip().startswith("proof:")] + self.t[sig_start:body_start]
            d.body = self.block()
        except Unsupported as err:
            where = f"{err.tok.line}:{err.tok.col}"
            if body_start is None:
                d.unsupported_signature = err.message
                d.params, d.ret, d.requires, d.ensures = [], "unit", None, None
            d.unsupported = f"{err.message} at {where}"
            d.body = None
            self.skip_item(fn_index)
            if not d.contract_tokens:
                d.contract_tokens = self.t[start : self.i]
        d.item_tokens = self.t[start : self.i]
        return d

    def type_(self) -> str:
        tok = self.peek()
        if tok.kind == "ident" and tok.text in SCALAR_TYPES and not self.at("<", 1) and not self.at(".", 1):
            return self.advance().text
        raise Unsupported(f"type `{tok.text}` (only u8..u64, i8..i64 and bool are modelled)", tok)

    # ---- statements --------------------------------------------------------

    def block(self) -> Block:
        open_tok = self.expect("{")
        stmts: list[Stmt] = []
        tail: Expr | None = None
        while not self.at("}"):
            tok = self.peek()
            if tok.kind == "eof":
                raise Unsupported("unterminated block", open_tok)
            if tok.kind == "ident" and tok.text in UNSUPPORTED_KEYWORDS:
                raise Unsupported(UNSUPPORTED_KEYWORDS[tok.text], tok)
            if self.at("let"):
                self.advance()
                if self.peek().kind != "ident":
                    raise Unsupported("pattern `let`", self.peek())
                name = self.advance().text
                ty = None
                if self.at(":"):
                    self.advance()
                    ty = self.type_()
                self.expect("=")
                stmts.append(Let(tok.line, tok.col, name, ty, self.expr()))
            elif self.at("return"):
                self.advance()
                value = None if (self.at("}") or self.peek().nl_before) else self.expr()
                stmts.append(Return(tok.line, tok.col, value))
            elif self.at("assert"):
                self.advance()
                stmts.append(Assert(tok.line, tok.col, self.expr()))
            elif tok.kind == "ident" and self.peek(1).kind == "op" and self.peek(1).text in ("=", *COMPOUND):
                self.advance()
                op = self.advance().text
                value = self.expr()
                if op in COMPOUND:
                    value = Binary(tok.line, tok.col, COMPOUND[op], Name(tok.line, tok.col, (tok.text,)), value)
                stmts.append(Assign(tok.line, tok.col, tok.text, value))
            else:
                e = self.expr()
                if self.at("}"):
                    tail = e
                    break
                stmts.append(ExprStmt(tok.line, tok.col, e))
            if not self.at("}") and not self.peek().nl_before:
                if self.at(";"):
                    raise Unsupported("`;` (Blood separates statements with line breaks)", self.peek())
                raise Unsupported(f"unexpected `{self.peek().text}`", self.peek())
        self.expect("}")
        return Block(open_tok.line, open_tok.col, stmts, tail)

    # ---- expressions -------------------------------------------------------

    def expr(self) -> Expr:
        return self.or_()

    def _continues(self, op: str) -> bool:
        tok = self.peek()
        # A `-` that starts a line begins a new statement, not a subtraction.
        return self.at(op) and not (op == "-" and tok.nl_before)

    def or_(self) -> Expr:
        left = self.and_()
        while self._continues("||"):
            tok = self.advance()
            left = Binary(tok.line, tok.col, "||", left, self.and_())
        return left

    def and_(self) -> Expr:
        left = self.cmp()
        while self._continues("&&"):
            tok = self.advance()
            left = Binary(tok.line, tok.col, "&&", left, self.cmp())
        return left

    def cmp(self) -> Expr:
        left = self.add()
        if self.peek().kind == "op" and self.peek().text in COMPARISONS:
            tok = self.advance()
            left = Binary(tok.line, tok.col, tok.text, left, self.add())
            if self.peek().kind == "op" and self.peek().text in COMPARISONS:
                raise Unsupported("chained comparison", self.peek())
        elif self.at("is"):
            raise Unsupported("`is` patterns", self.peek())
        return left

    def add(self) -> Expr:
        left = self.mul()
        while self._continues("+") or self._continues("-"):
            tok = self.advance()
            left = Binary(tok.line, tok.col, tok.text, left, self.mul())
        return left

    def mul(self) -> Expr:
        left = self.unary()
        while self.at("*") or self.at("/") or self.at("%"):
            tok = self.advance()
            left = Binary(tok.line, tok.col, tok.text, left, self.unary())
        for op in ("&", "|", "^", "<<", ">>"):
            if self.at(op):
                raise Unsupported(f"bitwise operator `{op}`", self.peek())
        if self.at("??"):
            raise Unsupported("`??`", self.peek())
        return left

    def unary(self) -> Expr:
        tok = self.peek()
        if self.at("!"):
            self.advance()
            return Unary(tok.line, tok.col, "!", self.unary())
        if self.at("-"):
            self.advance()
            if self.peek().kind == "int":
                lit = self.int_lit()
                return self.postfix(IntLit(tok.line, tok.col, -lit.value, lit.suffix))
            return Unary(tok.line, tok.col, "-", self.unary())
        return self.postfix(self.primary())

    def postfix(self, e: Expr) -> Expr:
        while True:
            if self.at(".") and self.peek(1).kind == "ident":
                self.advance()
                name_tok = self.advance()
                if not (self.at("(") and not self.peek().nl_before):
                    raise Unsupported("field access", name_tok)
                e = Method(name_tok.line, name_tok.col, e, name_tok.text, self.args())
            elif self.at("?"):
                raise Unsupported("failure propagation `?`", self.peek())
            elif self.at("["):
                raise Unsupported("indexing", self.peek())
            else:
                return e

    def args(self) -> list[Expr]:
        self.expect("(")
        args: list[Expr] = []
        while not self.at(")"):
            args.append(self.expr())
            if self.at(":"):
                raise Unsupported("labelled arguments", self.peek())
            if not self.at(")"):
                self.expect(",")
        self.expect(")")
        return args

    def int_lit(self) -> IntLit:
        tok = self.advance()
        text = tok.text.replace("_", "")
        suffix = None
        for s in ("u8", "u16", "u32", "u64", "i8", "i16", "i32", "i64"):
            if text.endswith(s):
                suffix = s
                text = text[: -len(s)]
                break
        value = int(text, 0) if text[:2].lower() in ("0x", "0b") else int(text)
        return IntLit(tok.line, tok.col, value, suffix)

    def primary(self) -> Expr:
        tok = self.peek()
        if tok.kind == "int":
            return self.int_lit()
        if tok.kind == "float":
            raise Unsupported("floating point", tok)
        if tok.kind == "str":
            raise Unsupported("strings", tok)
        if self.at("true") or self.at("false"):
            self.advance()
            return BoolLit(tok.line, tok.col, tok.text == "true")
        if self.at("("):
            self.advance()
            e = self.expr()
            if self.at(","):
                raise Unsupported("tuples", self.peek())
            self.expect(")")
            return e
        if self.at("if"):
            return self.if_()
        if tok.kind == "ident" and tok.text in UNSUPPORTED_KEYWORDS:
            raise Unsupported(UNSUPPORTED_KEYWORDS[tok.text], tok)
        if tok.kind == "ident":
            parts = [self.advance().text]
            while self.at(".") and self.peek(1).kind == "ident":
                self.advance()
                parts.append(self.advance().text)
            if self.at("(") and not self.peek().nl_before:
                return Call(tok.line, tok.col, tuple(parts), self.args())
            if self.at("{") and parts[0][:1].isupper():
                raise Unsupported("struct literals", self.peek())
            return Name(tok.line, tok.col, tuple(parts))
        if self.at("{"):
            raise Unsupported("block expressions", tok)
        if self.at("."):
            raise Unsupported("enum values", tok)
        raise Unsupported(f"unexpected `{tok.text or 'end of file'}`", tok)

    def if_(self) -> If:
        tok = self.expect("if")
        cond = self.expr()
        then = self.block()
        else_: Block | If | None = None
        if self.at("else"):
            self.advance()
            else_ = self.if_() if self.at("if") else self.block()
        return If(tok.line, tok.col, cond, then, else_)
