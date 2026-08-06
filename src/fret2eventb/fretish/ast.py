"""Abstract syntax of the FRETish fragment produced by the CC2FRET pipeline.

A FRETish requirement has the general shape

    [scope] [condition] <component> shall [timing] satisfy <response>

Only the fragment that CC2FRET actually emits is modelled here. Anything
outside it is rejected by the parser instead of being silently approximated,
so a translation is never built on a guess about what the author meant.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Sequence


# --------------------------------------------------------------------------
# Boolean expressions
# --------------------------------------------------------------------------


class Expr:
    """Base class of FRETish boolean expressions."""

    def atoms(self) -> list[str]:
        """Return the signal names occurring in this expression, in order."""
        seen: dict[str, None] = {}
        for name in self._walk_atoms():
            seen.setdefault(name, None)
        return list(seen)

    def _walk_atoms(self) -> list[str]:
        raise NotImplementedError


@dataclass(frozen=True)
class Atom(Expr):
    """A named boolean signal, e.g. ``KernelService_halt``."""

    name: str

    def _walk_atoms(self) -> list[str]:
        return [self.name]

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True)
class Not(Expr):
    operand: Expr

    def _walk_atoms(self) -> list[str]:
        return self.operand._walk_atoms()

    def __str__(self) -> str:
        return f"!({self.operand})"


@dataclass(frozen=True)
class BinOp(Expr):
    """Binary connective. ``op`` is one of ``& | -> <->``."""

    op: str
    left: Expr
    right: Expr

    def _walk_atoms(self) -> list[str]:
        return self.left._walk_atoms() + self.right._walk_atoms()

    def __str__(self) -> str:
        return f"({self.left} {self.op} {self.right})"


def conjoin(parts: Sequence[Expr]) -> Expr | None:
    """Fold ``parts`` into a single conjunction, or None when empty."""
    result: Expr | None = None
    for part in parts:
        result = part if result is None else BinOp("&", result, part)
    return result


# --------------------------------------------------------------------------
# Requirement structure
# --------------------------------------------------------------------------


class Timing(str, Enum):
    """FRETish timing keyword.

    IMMEDIATELY  the response must hold at the point the requirement applies
    EVENTUALLY   the response must hold at some later point (liveness)
    ALWAYS       the response must hold at every point the requirement applies
    NEVER        the response must not hold at any such point
    """

    IMMEDIATELY = "immediately"
    EVENTUALLY = "eventually"
    ALWAYS = "always"
    NEVER = "never"


#: Condition keywords treated as an ordinary trigger. FRET distinguishes
#: several of these when generating temporal logic, but all of them denote
#: "the requirement applies at points where the condition is met", which is
#: the only distinction the Event-B encoding depends on.
TRIGGER_KEYWORDS = ("upon", "when", "whenever", "if", "where")


@dataclass(frozen=True)
class Scope:
    """A FRETish mode scope, i.e. ``In <mode> mode``."""

    mode: str


@dataclass(frozen=True)
class Requirement:
    """One parsed FRETish requirement together with its provenance."""

    reqid: str
    fulltext: str
    component: str
    timing: Timing
    response: Expr
    scope: Scope | None = None
    trigger: Expr | None = None
    trigger_keyword: str | None = None
    parent_reqid: str = ""
    project: str = ""
    rationale: str = ""

    #: Signal names referenced anywhere in the requirement.
    def atoms(self) -> list[str]:
        names: list[str] = []
        if self.trigger is not None:
            names.extend(self.trigger.atoms())
        names.extend(self.response.atoms())
        seen: dict[str, None] = {}
        for name in names:
            seen.setdefault(name, None)
        return list(seen)


@dataclass
class RequirementSet:
    """A parsed FRET export: the requirements plus their derived vocabulary."""

    requirements: list[Requirement] = field(default_factory=list)

    @property
    def signals(self) -> list[str]:
        """All signal names used by the set, sorted for stable output."""
        names: set[str] = set()
        for req in self.requirements:
            names.update(req.atoms())
        return sorted(names)

    @property
    def modes(self) -> list[str]:
        """All mode names named by a scope, sorted for stable output."""
        names = {req.scope.mode for req in self.requirements if req.scope}
        return sorted(names)
