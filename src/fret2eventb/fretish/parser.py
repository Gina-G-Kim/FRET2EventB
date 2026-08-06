"""Parser for the FRETish fragment emitted by CC2FRET.

The parser is deliberately strict: every requirement must match the supported
shape exactly, and any deviation raises :class:`FretishSyntaxError` naming the
requirement. Silently accepting an unrecognised form would produce an Event-B
model that looks complete but no longer means what the requirement says.

Grammar (the fragment actually supported):

    requirement := [scope] [condition] IDENT "shall" timing "satisfy" response
    scope       := "In" IDENT "mode"
    condition   := TRIGGER_KEYWORD expr
    timing      := "immediately" | "eventually" | "always" | "never"
    response    := expr

    expr        := iff
    iff         := implies { "<->" implies }
    implies     := disjunction { "->" implies }          (right associative)
    disjunction := conjunction { "|" conjunction }
    conjunction := unary { "&" unary }
    unary       := "!" unary | "(" expr ")" | IDENT
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .ast import (
    TRIGGER_KEYWORDS,
    Atom,
    BinOp,
    Expr,
    Not,
    Requirement,
    RequirementSet,
    Scope,
    Timing,
)


class FretishSyntaxError(ValueError):
    """Raised when a requirement does not match the supported FRETish shape."""


#: Token spellings that are not part of an expression.
_STRUCTURAL_WORDS = {"shall", "satisfy", "in", "mode"} | set(TRIGGER_KEYWORDS)

_TOKEN_RE = re.compile(
    r"""
    (?P<iff>     <->            )
  | (?P<implies> ->             )
  | (?P<and>     &              )
  | (?P<or>      \|             )
  | (?P<not>     !              )
  | (?P<lparen>  \(             )
  | (?P<rparen>  \)             )
  | (?P<ident>   [A-Za-z_][A-Za-z0-9_.]*  )
  | (?P<space>   \s+            )
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    pos: int


def tokenize(text: str, reqid: str) -> list[Token]:
    """Split ``text`` into FRETish tokens, rejecting unknown characters."""
    tokens: list[Token] = []
    index = 0
    while index < len(text):
        match = _TOKEN_RE.match(text, index)
        if match is None:
            raise FretishSyntaxError(
                f"{reqid}: unexpected character {text[index]!r} at offset {index}"
            )
        kind = match.lastgroup
        assert kind is not None
        if kind != "space":
            tokens.append(Token(kind, match.group(), index))
        index = match.end()
    return tokens


class _ExprParser:
    """Recursive-descent parser over a token slice holding one expression."""

    def __init__(self, tokens: list[Token], reqid: str) -> None:
        self._tokens = tokens
        self._reqid = reqid
        self._index = 0

    def parse(self) -> Expr:
        expr = self._parse_iff()
        if self._index != len(self._tokens):
            token = self._tokens[self._index]
            raise FretishSyntaxError(
                f"{self._reqid}: unexpected {token.text!r} at offset {token.pos}"
            )
        return expr

    # -- precedence levels, lowest binding first --------------------------

    def _parse_iff(self) -> Expr:
        left = self._parse_implies()
        while self._peek("iff"):
            self._advance()
            left = BinOp("<->", left, self._parse_implies())
        return left

    def _parse_implies(self) -> Expr:
        left = self._parse_or()
        if self._peek("implies"):
            self._advance()
            # Right associative: a -> b -> c parses as a -> (b -> c).
            return BinOp("->", left, self._parse_implies())
        return left

    def _parse_or(self) -> Expr:
        left = self._parse_and()
        while self._peek("or"):
            self._advance()
            left = BinOp("|", left, self._parse_and())
        return left

    def _parse_and(self) -> Expr:
        left = self._parse_unary()
        while self._peek("and"):
            self._advance()
            left = BinOp("&", left, self._parse_unary())
        return left

    def _parse_unary(self) -> Expr:
        if self._peek("not"):
            self._advance()
            return Not(self._parse_unary())
        if self._peek("lparen"):
            self._advance()
            inner = self._parse_iff()
            if not self._peek("rparen"):
                raise FretishSyntaxError(f"{self._reqid}: missing ')'")
            self._advance()
            return inner
        if self._peek("ident"):
            token = self._advance()
            if token.text.lower() in _STRUCTURAL_WORDS:
                raise FretishSyntaxError(
                    f"{self._reqid}: reserved word {token.text!r} used as a signal"
                )
            return Atom(token.text)
        if self._index >= len(self._tokens):
            raise FretishSyntaxError(f"{self._reqid}: expression ended unexpectedly")
        token = self._tokens[self._index]
        raise FretishSyntaxError(
            f"{self._reqid}: unexpected {token.text!r} at offset {token.pos}"
        )

    # -- token helpers -----------------------------------------------------

    def _peek(self, kind: str) -> bool:
        return self._index < len(self._tokens) and self._tokens[self._index].kind == kind

    def _advance(self) -> Token:
        token = self._tokens[self._index]
        self._index += 1
        return token


def _parse_expr(tokens: list[Token], reqid: str) -> Expr:
    if not tokens:
        raise FretishSyntaxError(f"{reqid}: empty expression")
    return _ExprParser(tokens, reqid).parse()


def parse_requirement(
    reqid: str,
    fulltext: str,
    *,
    parent_reqid: str = "",
    project: str = "",
    rationale: str = "",
) -> Requirement:
    """Parse one FRETish sentence into a :class:`Requirement`."""
    tokens = tokenize(fulltext, reqid)
    if not tokens:
        raise FretishSyntaxError(f"{reqid}: empty requirement text")

    cursor = 0

    # -- optional scope: "In <mode> mode" ---------------------------------
    scope: Scope | None = None
    if (
        len(tokens) >= 3
        and tokens[0].kind == "ident"
        and tokens[0].text.lower() == "in"
    ):
        if tokens[1].kind != "ident" or tokens[2].text.lower() != "mode":
            raise FretishSyntaxError(
                f"{reqid}: unsupported scope; only 'In <mode> mode' is handled"
            )
        scope = Scope(tokens[1].text)
        cursor = 3

    # -- optional condition: "<trigger keyword> <expr>" -------------------
    trigger_keyword: str | None = None
    if (
        cursor < len(tokens)
        and tokens[cursor].kind == "ident"
        and tokens[cursor].text.lower() in TRIGGER_KEYWORDS
    ):
        trigger_keyword = tokens[cursor].text.lower()
        cursor += 1

    # -- locate the "shall" keyword that splits condition from response ---
    shall_index = next(
        (
            i
            for i in range(cursor, len(tokens))
            if tokens[i].kind == "ident" and tokens[i].text.lower() == "shall"
        ),
        None,
    )
    if shall_index is None:
        raise FretishSyntaxError(f"{reqid}: no 'shall' keyword found")
    if shall_index == cursor:
        raise FretishSyntaxError(f"{reqid}: missing component name before 'shall'")

    # The component is the identifier immediately preceding "shall"; whatever
    # sits between the condition keyword and the component is the trigger.
    component_token = tokens[shall_index - 1]
    if component_token.kind != "ident":
        raise FretishSyntaxError(f"{reqid}: component name before 'shall' is not an identifier")
    component = component_token.text

    trigger: Expr | None = None
    condition_tokens = tokens[cursor : shall_index - 1]
    if trigger_keyword is not None:
        trigger = _parse_expr(condition_tokens, reqid)
    elif condition_tokens:
        raise FretishSyntaxError(
            f"{reqid}: text before the component is not introduced by a condition keyword"
        )

    # -- timing keyword ----------------------------------------------------
    timing_index = shall_index + 1
    if timing_index >= len(tokens) or tokens[timing_index].kind != "ident":
        raise FretishSyntaxError(f"{reqid}: missing timing keyword after 'shall'")
    try:
        timing = Timing(tokens[timing_index].text.lower())
    except ValueError as exc:
        raise FretishSyntaxError(
            f"{reqid}: unsupported timing keyword {tokens[timing_index].text!r}"
        ) from exc

    # -- "satisfy" and the response ---------------------------------------
    satisfy_index = timing_index + 1
    if (
        satisfy_index >= len(tokens)
        or tokens[satisfy_index].kind != "ident"
        or tokens[satisfy_index].text.lower() != "satisfy"
    ):
        raise FretishSyntaxError(f"{reqid}: expected 'satisfy' after the timing keyword")

    response = _parse_expr(tokens[satisfy_index + 1 :], reqid)

    return Requirement(
        reqid=reqid,
        fulltext=fulltext,
        component=component,
        timing=timing,
        response=response,
        scope=scope,
        trigger=trigger,
        trigger_keyword=trigger_keyword,
        parent_reqid=parent_reqid,
        project=project,
        rationale=rationale,
    )


def parse_fret_export(document: dict) -> RequirementSet:
    """Parse a FRET JSON export (``{"requirements": [...], "variables": [...]}``).

    Every requirement is parsed; the first failure aborts the run so that a
    partially translated model is never written.
    """
    if "requirements" not in document:
        raise FretishSyntaxError("FRET export has no 'requirements' key")

    requirements = []
    for entry in document["requirements"]:
        reqid = entry.get("reqid") or "<unnamed>"
        fulltext = entry.get("fulltext", "")
        if not fulltext.strip():
            raise FretishSyntaxError(f"{reqid}: requirement has no 'fulltext'")
        requirements.append(
            parse_requirement(
                reqid,
                fulltext,
                parent_reqid=entry.get("parent_reqid", ""),
                project=entry.get("project", ""),
                rationale=entry.get("rationale", ""),
            )
        )

    duplicates = {r.reqid for r in requirements}
    if len(duplicates) != len(requirements):
        seen: set[str] = set()
        for req in requirements:
            if req.reqid in seen:
                raise FretishSyntaxError(f"duplicate requirement id {req.reqid!r}")
            seen.add(req.reqid)

    return RequirementSet(requirements)
