"""Rendering of FRETish boolean expressions into Event-B and ProB syntax.

FRETish signals are untyped propositions. In the Event-B model each signal
becomes a ``BOOL`` variable, so a FRETish atom ``S`` renders as the predicate
``S = TRUE``. The renderer is parameterised by a naming function so that the
same expression can be rendered over the machine variables (the current state)
or over the event parameters (the next state) without duplicating the logic.

Sub-expressions are always parenthesised. Event-B's parser rejects mixed
associative operators that are not explicitly grouped, and full
parenthesisation also removes any dependence on Rodin's precedence table.
"""

from __future__ import annotations

from typing import Callable

from ..fretish.ast import Atom, BinOp, Expr, Not

#: Event-B mathematical language symbols, as stored by Rodin.
CONJUNCTION = "∧"  # AND
DISJUNCTION = "∨"  # OR
NEGATION = "¬"  # NOT
IMPLICATION = "⇒"  # =>
EQUIVALENCE = "⇔"  # <=>
MEMBERSHIP = "∈"  # in
ASSIGNMENT = "≔"  # :=
BECOMES_SUCH_THAT = ":∣"  # :|

_EVENTB_BINARY = {
    "&": CONJUNCTION,
    "|": DISJUNCTION,
    "->": IMPLICATION,
    "<->": EQUIVALENCE,
}

_PROB_BINARY = {
    "&": "&",
    "|": "or",
    "->": "=>",
    "<->": "<=>",
}

#: Naming function type: maps a FRETish signal name to an Event-B identifier.
NameOf = Callable[[str], str]


def identity_name(signal: str) -> str:
    return signal


def to_eventb(expr: Expr, name_of: NameOf = identity_name) -> str:
    """Render ``expr`` as an Event-B predicate over BOOL-valued identifiers."""
    if isinstance(expr, Atom):
        return f"{name_of(expr.name)} = TRUE"
    if isinstance(expr, Not):
        return f"{NEGATION}({to_eventb(expr.operand, name_of)})"
    if isinstance(expr, BinOp):
        left = to_eventb(expr.left, name_of)
        right = to_eventb(expr.right, name_of)
        return f"({left} {_EVENTB_BINARY[expr.op]} {right})"
    raise TypeError(f"unsupported expression node: {expr!r}")


def to_prob(expr: Expr, name_of: NameOf = identity_name) -> str:
    """Render ``expr`` as a B predicate, for use inside a ProB LTL formula."""
    if isinstance(expr, Atom):
        return f"{name_of(expr.name)} = TRUE"
    if isinstance(expr, Not):
        return f"not({to_prob(expr.operand, name_of)})"
    if isinstance(expr, BinOp):
        left = to_prob(expr.left, name_of)
        right = to_prob(expr.right, name_of)
        return f"({left} {_PROB_BINARY[expr.op]} {right})"
    raise TypeError(f"unsupported expression node: {expr!r}")


def negated(predicate: str) -> str:
    """Wrap an already-rendered Event-B predicate in a negation."""
    return f"{NEGATION}({predicate})"


def implies(antecedent: str, consequent: str) -> str:
    return f"({antecedent} {IMPLICATION} {consequent})"


def conjunction(parts: list[str]) -> str:
    """Join rendered predicates with Event-B conjunction."""
    if not parts:
        return "⊤"  # true
    if len(parts) == 1:
        return parts[0]
    return "(" + f" {CONJUNCTION} ".join(parts) + ")"


def disjunction(parts: list[str]) -> str:
    if not parts:
        return "⊥"  # false
    if len(parts) == 1:
        return parts[0]
    return "(" + f" {DISJUNCTION} ".join(parts) + ")"


def bool_of(predicate: str) -> str:
    """Event-B ``bool(P)``: the BOOL value of a predicate."""
    return f"bool({predicate})"
