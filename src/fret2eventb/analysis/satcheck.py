"""A propositional consistency pre-check for a FRETish requirement set.

Rodin answers the same question through the feasibility obligation of
``INITIALISATION``, and ProB answers it again when it looks for an initial
state. This check runs first, in-process and in milliseconds, so that an
inconsistent requirement set is reported before a multi-minute Rodin run --
and so the report can name a concrete witness state rather than only a verdict.

The procedure is a plain DPLL-style backtracking search over three-valued
evaluation of the requirement predicates. No clause normalisation is needed:
the requirements are evaluated directly as FRETish expressions, where a partial
assignment yields ``True``, ``False`` or ``None`` (not yet determined). A
partial assignment that already falsifies a requirement is abandoned.

Only state predicates participate. Liveness requirements constrain traces
rather than single states, and latched requirements hold vacuously in the
initial state because no trigger has fired yet, so neither restricts which
initial states exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..fretish.ast import Atom, BinOp, Expr, Not, Requirement, RequirementSet, Timing

#: Search budget. The requirement sets this tool targets settle in well under a
#: thousand nodes; the cap only stops a pathological input from hanging a build.
DEFAULT_NODE_LIMIT = 200_000


class SatStatus(str, Enum):
    SATISFIABLE = "satisfiable"
    UNSATISFIABLE = "unsatisfiable"
    UNKNOWN = "unknown"


@dataclass
class ModeResult:
    """Consistency verdict for the requirements that apply in one mode."""

    mode: str
    status: SatStatus
    witness: dict[str, bool] = field(default_factory=dict)
    constraint_count: int = 0
    nodes: int = 0

    @property
    def ok(self) -> bool:
        return self.status is SatStatus.SATISFIABLE


@dataclass
class SatReport:
    """Consistency verdict for the whole requirement set."""

    results: list[ModeResult] = field(default_factory=list)
    skipped_liveness: list[str] = field(default_factory=list)
    skipped_latched: list[str] = field(default_factory=list)

    @property
    def status(self) -> SatStatus:
        if any(r.status is SatStatus.UNSATISFIABLE for r in self.results):
            return SatStatus.UNSATISFIABLE
        if any(r.status is SatStatus.UNKNOWN for r in self.results):
            return SatStatus.UNKNOWN
        return SatStatus.SATISFIABLE


def _evaluate(expr: Expr, assignment: dict[str, bool]) -> bool | None:
    """Three-valued evaluation of ``expr`` under a partial ``assignment``."""
    if isinstance(expr, Atom):
        return assignment.get(expr.name)
    if isinstance(expr, Not):
        value = _evaluate(expr.operand, assignment)
        return None if value is None else not value
    if isinstance(expr, BinOp):
        left = _evaluate(expr.left, assignment)
        # Short-circuit on the dominating value so a partially assigned
        # expression can still be decided.
        if expr.op == "&":
            if left is False:
                return False
            right = _evaluate(expr.right, assignment)
            if right is False:
                return False
            return None if left is None or right is None else True
        if expr.op == "|":
            if left is True:
                return True
            right = _evaluate(expr.right, assignment)
            if right is True:
                return True
            return None if left is None or right is None else False
        if expr.op == "->":
            if left is False:
                return True
            right = _evaluate(expr.right, assignment)
            if right is True:
                return True
            return None if left is None or right is None else False
        if expr.op == "<->":
            right = _evaluate(expr.right, assignment)
            if left is None or right is None:
                return None
            return left == right
    raise TypeError(f"unsupported expression node: {expr!r}")


def _unassigned_atoms(expr: Expr, assignment: dict[str, bool]) -> list[str]:
    return [name for name in expr.atoms() if name not in assignment]


def _solve(constraints: list[Expr], node_limit: int) -> tuple[SatStatus, dict[str, bool], int]:
    """Search for an assignment satisfying every constraint."""
    assignment: dict[str, bool] = {}
    nodes = 0

    def search() -> bool:
        nonlocal nodes
        nodes += 1
        if nodes > node_limit:
            raise TimeoutError

        # Reject early, and find the first constraint still open.
        pending: Expr | None = None
        for constraint in constraints:
            value = _evaluate(constraint, assignment)
            if value is False:
                return False
            if value is None and pending is None:
                pending = constraint
        if pending is None:
            return True

        candidates = _unassigned_atoms(pending, assignment)
        if not candidates:  # pragma: no cover - an open constraint has an open atom
            return False
        name = candidates[0]
        for value in (True, False):
            assignment[name] = value
            if search():
                return True
            del assignment[name]
        return False

    try:
        found = search()
    except TimeoutError:
        return SatStatus.UNKNOWN, {}, nodes
    if not found:
        return SatStatus.UNSATISFIABLE, {}, nodes
    return SatStatus.SATISFIABLE, dict(assignment), nodes


def _state_constraint(req: Requirement) -> Expr:
    """Render the state predicate a requirement imposes, ignoring its scope."""
    response: Expr = Not(req.response) if req.timing is Timing.NEVER else req.response
    if req.trigger is None:
        return response
    return BinOp("->", req.trigger, response)


def check(
    requirements: RequirementSet, *, node_limit: int = DEFAULT_NODE_LIMIT
) -> SatReport:
    """Check whether an initial state satisfying the requirements can exist.

    Each mode is checked separately: a requirement scoped to ``operational``
    says nothing about states in ``maintenance``, so folding all modes into one
    query would report a contradiction that the model does not have.
    """
    report = SatReport()
    modes = requirements.modes or [""]

    for mode in modes:
        constraints: list[Expr] = []
        for req in requirements.requirements:
            if req.timing is Timing.EVENTUALLY:
                if req.reqid not in report.skipped_liveness:
                    report.skipped_liveness.append(req.reqid)
                continue
            if req.trigger is not None and req.timing in (Timing.ALWAYS, Timing.NEVER):
                if req.reqid not in report.skipped_latched:
                    report.skipped_latched.append(req.reqid)
                continue
            if req.scope is not None and req.scope.mode != mode:
                continue
            constraints.append(_state_constraint(req))

        status, witness, nodes = _solve(constraints, node_limit)
        report.results.append(
            ModeResult(
                mode=mode,
                status=status,
                witness=witness,
                constraint_count=len(constraints),
                nodes=nodes,
            )
        )
    return report
