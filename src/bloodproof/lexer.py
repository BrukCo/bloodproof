"""Tokenizer for Blood source.

It lexes every Blood file, not only the subset that BloodProof can prove, so
that definitions outside the subset can still be skipped cleanly and reported.
`///` doc comments are kept as tokens because proof annotations live in them;
`//` comments are dropped.
"""

from __future__ import annotations

from dataclasses import dataclass

INT_SUFFIXES = ("u8", "u16", "u32", "u64", "i8", "i16", "i32", "i64")

# Longest first, so that `..=` wins over `..` and `==` over `=`.
OPERATORS = sorted(
    [
        "..=", "<<=", ">>=",
        "=>", "->", "==", "!=", "<=", ">=", "&&", "||", "..", "??", "<<", ">>",
        "+=", "-=", "*=", "/=", "%=",
        "+", "-", "*", "/", "%", "<", ">", "=", "!", "(", ")", "{", "}", "[", "]",
        ",", ":", ".", "@", "?", "|", "&", "^", "$", ";", "#", "'", "~",
    ],
    key=len,
    reverse=True,
)


@dataclass(frozen=True)
class Token:
    kind: str  # ident | int | float | str | op | doc | eof
    text: str
    line: int
    col: int
    nl_before: bool  # a line break separates this token from the previous one


class LexError(Exception):
    def __init__(self, message: str, line: int, col: int):
        super().__init__(f"{message} at {line}:{col}")
        self.line = line
        self.col = col


def lex(src: str, line: int = 1, col: int = 1) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(src)
    nl = True

    def emit(kind: str, text: str, l: int, c: int) -> None:
        nonlocal nl
        tokens.append(Token(kind, text, l, c, nl))
        nl = False

    while i < n:
        ch = src[i]
        if ch == "\n":
            i += 1
            line += 1
            col = 1
            nl = True
            continue
        if ch in " \t\r":
            i += 1
            col += 1
            continue
        if src.startswith("//", i):
            end = src.find("\n", i)
            end = n if end == -1 else end
            if src.startswith("///", i) and not src.startswith("////", i):
                text = src[i + 3 : end]
                emit("doc", text[1:] if text.startswith(" ") else text, line, col)
            col += end - i
            i = end
            continue
        if src.startswith('r#"', i) or src.startswith('r"', i):
            hashes = 1 if src[i + 1] == "#" else 0
            close = '"' + "#" * hashes
            start = i + 2 + hashes
            end = src.find(close, start)
            if end == -1:
                raise LexError("unterminated raw string", line, col)
            text = src[i : end + len(close)]
            emit("str", text, line, col)
            line += text.count("\n")
            col = (len(text) - text.rfind("\n")) if "\n" in text else col + len(text)
            i = end + len(close)
            continue
        if ch == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            if j >= n:
                raise LexError("unterminated string", line, col)
            text = src[i : j + 1]
            emit("str", text, line, col)
            line += text.count("\n")
            col = (len(text) - text.rfind("\n")) if "\n" in text else col + len(text)
            i = j + 1
            continue
        if ch.isdigit():
            j = i
            if src.startswith(("0x", "0X"), i):
                j += 2
                while j < n and (src[j] in "0123456789abcdefABCDEF_"):
                    j += 1
            elif src.startswith(("0b", "0B"), i):
                j += 2
                while j < n and src[j] in "01_":
                    j += 1
            else:
                while j < n and (src[j].isdigit() or src[j] == "_"):
                    j += 1
            kind = "int"
            # A float has digits after the dot; `0..n` is a range, not a float.
            if j + 1 < n and src[j] == "." and src[j + 1].isdigit() and not src.startswith("0x", i):
                j += 1
                while j < n and (src[j].isdigit() or src[j] == "_"):
                    j += 1
                kind = "float"
            for suffix in INT_SUFFIXES + ("f32", "f64"):
                if src.startswith(suffix, j) and not (j + len(suffix) < n and (src[j + len(suffix)].isalnum() or src[j + len(suffix)] == "_")):
                    if suffix.startswith("f"):
                        kind = "float"
                    j += len(suffix)
                    break
            emit(kind, src[i:j], line, col)
            col += j - i
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            emit("ident", src[i:j], line, col)
            col += j - i
            i = j
            continue
        for op in OPERATORS:
            if src.startswith(op, i):
                emit("op", op, line, col)
                i += len(op)
                col += len(op)
                break
        else:
            raise LexError(f"unexpected character {ch!r}", line, col)
    tokens.append(Token("eof", "", line, col, True))
    return tokens


def render(tokens: list[Token]) -> str:
    """Rebuild readable source text from a token run (for messages)."""
    out: list[str] = []
    prev: Token | None = None
    for tok in tokens:
        if prev is not None and not (
            tok.text in (")", ",", ".", "]", "(") and tok.kind == "op"
            or prev.text in ("(", ".", "!", "[") and prev.kind == "op"
        ):
            out.append(" ")
        out.append(tok.text)
        prev = tok
    return "".join(out)
