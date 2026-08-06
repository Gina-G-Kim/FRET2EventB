"""An in-memory Event-B model, independent of any concrete file format.

The structure mirrors the Event-B language as implemented by Rodin, but holds
predicates and assignments as already-rendered strings: the translator is
responsible for producing well-formed Event-B mathematical language, and this
module only manages structure, ordering and identity.

Every element carries an optional ``comment``. Rodin displays comments in the
model editor, and the translator uses them to keep the originating Common
Criteria requirement visible next to the formula derived from it.
"""

from __future__ import annotations

from dataclasses import dataclass, field


# Convergence codes as stored by Rodin in org.eventb.core.convergence.
CONVERGENCE_ORDINARY = 0
CONVERGENCE_CONVERGENT = 1
CONVERGENCE_ANTICIPATED = 2


@dataclass
class CarrierSet:
    identifier: str
    comment: str = ""


@dataclass
class Constant:
    identifier: str
    comment: str = ""


@dataclass
class Axiom:
    label: str
    predicate: str
    theorem: bool = False
    comment: str = ""


@dataclass
class Context:
    """An Event-B context: carrier sets, constants and axioms."""

    name: str
    carrier_sets: list[CarrierSet] = field(default_factory=list)
    constants: list[Constant] = field(default_factory=list)
    axioms: list[Axiom] = field(default_factory=list)
    extends: list[str] = field(default_factory=list)
    comment: str = ""


@dataclass
class Variable:
    identifier: str
    comment: str = ""


@dataclass
class Invariant:
    label: str
    predicate: str
    theorem: bool = False
    comment: str = ""


@dataclass
class Parameter:
    identifier: str
    comment: str = ""


@dataclass
class Guard:
    label: str
    predicate: str
    theorem: bool = False
    comment: str = ""


@dataclass
class Action:
    label: str
    assignment: str
    comment: str = ""


@dataclass
class Event:
    label: str
    parameters: list[Parameter] = field(default_factory=list)
    guards: list[Guard] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    convergence: int = CONVERGENCE_ORDINARY
    extended: bool = False
    comment: str = ""


@dataclass
class Machine:
    """An Event-B machine: variables, invariants and events."""

    name: str
    sees: list[str] = field(default_factory=list)
    refines: list[str] = field(default_factory=list)
    variables: list[Variable] = field(default_factory=list)
    invariants: list[Invariant] = field(default_factory=list)
    variant: str | None = None
    events: list[Event] = field(default_factory=list)
    comment: str = ""


@dataclass
class Project:
    """A Rodin project: one or more contexts and machines under a name."""

    name: str
    contexts: list[Context] = field(default_factory=list)
    machines: list[Machine] = field(default_factory=list)
