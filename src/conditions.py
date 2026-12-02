"""Inline condition blocks: whole-line {{if}} / {{elif}} / {{else}} / {{end}} in module files."""

import re

from dotmod.config import DotmodError
from dotmod.facts import Facts, text

BLOCK_RE = re.compile(r"^[ \t]*\{\{\s*(if|elif|else|end)(?:\s+(.*?))?\s*\}\}[ \t]*$")
TOKEN_RE = re.compile(r'\s*(?:(==|!=|[()\[\],])|"([^"]*)"|([A-Za-z_][A-Za-z0-9_-]*))')
KEYWORDS = {"and", "or", "not", "in"}


def has_blocks(src: str) -> bool:
    """Does any whole line open or close a block?"""
    return any(BLOCK_RE.match(line.rstrip("\r\n")) for line in src.splitlines())


def _tokens(expr: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    while expr[pos:].strip():
        m = TOKEN_RE.match(expr, pos)
        if not m:
            raise ValueError(f"unexpected {expr[pos:].strip()[:10]!r}")
        op, string, name = m.groups()
        out.append(("op", op) if op else ("str", string) if string is not None
                   else ("kw" if name in KEYWORDS else "name", name))
        pos = m.end()
    return out


class _Parser:
    """or > and > not > comparison; yields nested tuples evaluated later."""

    def __init__(self, expr: str) -> None:
        self.toks, self.i = _tokens(expr), 0
        self.tree = self.or_()
        if self.i != len(self.toks):
            raise ValueError(f"unexpected {self.toks[self.i][1]!r}")

    def peek(self) -> tuple[str, str]:
        return self.toks[self.i] if self.i < len(self.toks) else ("end", "")

    def take(self, kind: str, value: str | None = None) -> str:
        tok = self.peek()
        if tok[0] != kind or (value is not None and tok[1] != value):
            raise ValueError(f"expected {value or kind}, got {tok[1] or 'end of condition'!r}")
        self.i += 1
        return tok[1]

    def accept(self, kind: str, value: str) -> bool:
        if self.peek() == (kind, value):
            self.i += 1
            return True
        return False

    def or_(self):
        node = self.and_()
        while self.accept("kw", "or"):
            node = ("or", node, self.and_())
        return node

    def and_(self):
        node = self.not_()
        while self.accept("kw", "and"):
            node = ("and", node, self.not_())
        return node

    def not_(self):
        if self.accept("kw", "not"):
            return ("not", self.not_())
        return self.atom()

    def atom(self):
        if self.accept("op", "("):
            node = self.or_()
            self.take("op", ")")
            return node
        name = self.take("name")
        if self.peek()[0] == "op" and self.peek()[1] in ("==", "!="):
            op = self.take("op")
            return ("cmp", name, op, self.take("str"))
        negate = self.accept("kw", "not")
        if self.accept("kw", "in"):
            self.take("op", "[")
            items = []
            while not self.accept("op", "]"):
                items.append(self.take("str"))
                if self.peek() != ("op", "]"):
                    self.take("op", ",")
            return ("in", name, items, negate)
        if negate:
            raise ValueError("expected 'in' after 'not'")
        return ("name", name)


def _names(node) -> list[str]:
    if node[0] in ("name", "cmp", "in"):
        return [node[1]]
    return [n for child in node[1:] if isinstance(child, tuple) for n in _names(child)]


def _eval(node, facts: Facts) -> bool:
    kind = node[0]
    if kind == "name":
        return facts.get(node[1]) is True
    if kind == "cmp":
        return (text(facts.get(node[1])) == node[3]) == (node[2] == "==")
    if kind == "in":
        return (text(facts.get(node[1])) in node[2]) != node[3]
    if kind == "not":
        return not _eval(node[1], facts)
    if kind == "and":
        return _eval(node[1], facts) and _eval(node[2], facts)
    return _eval(node[1], facts) or _eval(node[2], facts)


def render(src: str, facts: Facts, origin: str) -> str:
    """Resolve the blocks of src; every condition is parsed and its facts checked up front."""
    top: list = []
    stack: list[dict] = []  # open ifs: branches [(cond, items)], else seen, line
    items = top
    for no, line in enumerate(src.splitlines(keepends=True), 1):
        m = BLOCK_RE.match(line.rstrip("\r\n"))
        if not m:
            items.append(line)
            continue
        word, expr = m.groups()
        where = f"{origin}:{no}"
        if word in ("if", "elif"):
            try:
                if not expr:
                    raise ValueError("empty condition")
                cond = _Parser(expr).tree
            except ValueError as exc:
                raise DotmodError(f"{where}: bad {{{{{word}}}}} condition {expr!r}: {exc}") from None
            for name in _names(cond):
                if not facts.known(name):
                    raise DotmodError(f"{where}: unknown fact {name!r} in {origin}")
        if word == "if":
            frame = {"branches": [(cond, [])], "else": False, "line": no}
            items.append(("if", frame["branches"]))
            stack.append(frame)
            items = frame["branches"][-1][1]
        elif not stack:
            raise DotmodError(f"{where}: {{{{{word}}}}} without {{{{if}}}}")
        elif word == "end":
            stack.pop()
            items = stack[-1]["branches"][-1][1] if stack else top
        else:
            frame = stack[-1]
            if frame["else"]:
                raise DotmodError(f"{where}: {{{{{word}}}}} after {{{{else}}}}")
            frame["else"] = word == "else"
            frame["branches"].append((cond if word == "elif" else None, []))
            items = frame["branches"][-1][1]
    if stack:
        raise DotmodError(f"{origin}:{stack[-1]['line']}: unterminated {{{{if}}}}")

    def emit(nodes: list) -> str:
        out = []
        for node in nodes:
            if isinstance(node, str):
                out.append(node)
                continue
            for cond, body in node[1]:
                if cond is None or _eval(cond, facts):
                    out.append(emit(body))
                    break
        return "".join(out)

    return emit(top)
