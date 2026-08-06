"""Translation of a FRETish requirement set into an Event-B model.

Encoding overview
-----------------
Every FRETish signal becomes a ``BOOL`` machine variable, and every FRETish
mode becomes a constant of the carrier set ``MODE``. A single ``step`` event
represents one observation point of the system: its parameters carry the next
value of every signal, its guards restrict that next value to the values the
requirements permit, and its actions commit them.

That shape puts each requirement in two places at once, which is deliberate:

* as a machine **invariant**, so Rodin generates one proof obligation per
  requirement per event and the requirement becomes a checkable property of
  the model rather than a comment;
* as a **guard** on ``step``, so the model only admits behaviour the
  requirements allow. Without the guards every invariant would be violated by
  an unconstrained environment and the proof obligations would carry no
  information.

The interesting analyses then fall out of Rodin and ProB rather than out of
this translator:

* the ``INITIALISATION`` feasibility obligation is exactly the question
  "is this requirement set satisfiable at all?";
* ProB's constraint-based deadlock check asks whether some reachable state
  admits no next state, i.e. whether the requirements can paint the system
  into a corner;
* ProB's constraint-based invariant check asks whether ``step`` can break a
  requirement from an arbitrary state satisfying the others.

Per-timing encoding
-------------------
``S`` is the mode scope predicate, ``T`` the trigger, ``R`` the response.

=================  ========  ===========================================
timing             trigger   encoding
=================  ========  ===========================================
immediately        yes       invariant ``S and T => R``
immediately/always no        invariant ``S => R``
never              no        invariant ``S => not R``
always             yes       latch ``L``; invariant ``S and L => R``
never              yes       latch ``L``; invariant ``S and L => not R``
eventually         any       obligation flag ``P``; exported as LTL
=================  ========  ===========================================

A latch records that a trigger has fired and stays set until the scope is left,
which is what "always, from the trigger onwards" means. Liveness (``eventually``)
is not a state predicate and therefore has no invariant; it is emitted as a ProB
LTL property instead, and the obligation flag makes the outstanding response
visible in the state space.

Trigger semantics
-----------------
FRET reads a condition as a trigger, and whether "trigger" means *the condition
holds* or *the condition has just become true* changes what the model asserts.
Both readings are supported:

``holding`` (default)
    the requirement applies at every point where the condition holds.
``edge``
    the requirement applies only where the condition holds and did not hold at
    the previous point. This adds one ``pre_`` variable per signal used in a
    condition to make the previous value available to invariants.

``holding`` is the stronger reading: it constrains a superset of the points
``edge`` constrains, so a model that checks under ``holding`` also checks under
``edge``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from ..fretish.ast import Expr, Requirement, RequirementSet, Timing
from . import formula as F
from .model import (
    Action,
    Axiom,
    CarrierSet,
    Constant,
    Context,
    Event,
    Guard,
    Invariant,
    Machine,
    Parameter,
    Project,
    Variable,
)

#: Default component names inside the generated Rodin project.
CONTEXT_NAME = "ctx_modes"
MACHINE_NAME = "mch_requirements"
STEP_EVENT = "step"

#: Identifier prefixes. Signals keep their FRETish name; everything the
#: translator introduces is prefixed so it cannot collide with one.
PARAM_PREFIX = "p_"
PREV_PREFIX = "pre_"
LATCH_PREFIX = "latch_"
PENDING_PREFIX = "pend_"
MODE_VARIABLE = "mode"
MODE_SET = "MODE"

#: Identifiers the Event-B mathematical language reserves.
_RESERVED = {
    "BOOL", "FALSE", "INTEGER", "NAT", "NAT1", "TRUE", "bool", "card", "dom",
    "finite", "id", "inter", "max", "min", "mod", "partition", "pred", "prj1",
    "prj2", "ran", "succ", "union",
}


class TriggerSemantics(str, Enum):
    HOLDING = "holding"
    EDGE = "edge"


class TranslationError(ValueError):
    """Raised when a requirement set cannot be encoded faithfully."""


@dataclass
class TraceEntry:
    """One row of the requirement-to-Event-B traceability matrix."""

    reqid: str
    label: str
    scope: str
    trigger_keyword: str
    trigger: str
    timing: str
    encoding: str
    eventb_predicate: str
    ltl: str
    rationale: str
    fulltext: str


@dataclass
class TranslationResult:
    project: Project
    traces: list[TraceEntry] = field(default_factory=list)
    ltl_properties: list[tuple[str, str]] = field(default_factory=list)
    signals: list[str] = field(default_factory=list)
    modes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: How INITIALISATION was built: "witness" or "nondeterministic".
    initialisation: str = "nondeterministic"
    #: Mode the model starts in, when a witness was used.
    initial_mode: str = ""

    @property
    def safety_count(self) -> int:
        return sum(1 for t in self.traces if t.encoding != "liveness-obligation")

    @property
    def liveness_count(self) -> int:
        return sum(1 for t in self.traces if t.encoding == "liveness-obligation")


def sanitise_label(reqid: str) -> str:
    """Turn a CC element id into an Event-B label.

    ``FPT_RCV.2.1[a]`` becomes ``FPT_RCV_2_1_a``: Event-B labels are used to
    name proof obligations, so they are kept to identifier characters.
    """
    label = re.sub(r"[^A-Za-z0-9_]+", "_", reqid).strip("_")
    return label or "req"


class Translator:
    """Builds an Event-B project from a parsed FRETish requirement set."""

    def __init__(
        self,
        requirements: RequirementSet,
        *,
        project_name: str = "CC2FRET_EventB",
        trigger_semantics: TriggerSemantics = TriggerSemantics.HOLDING,
        initial_state: dict[str, bool] | None = None,
        initial_mode: str | None = None,
    ) -> None:
        self._requirements = requirements
        self._project_name = project_name
        self._semantics = trigger_semantics
        self._initial_state = initial_state
        self._initial_mode = initial_mode

        self._signals = requirements.signals
        self._modes = requirements.modes
        self._warnings: list[str] = []

        self._labels: dict[str, str] = {}
        self._assign_labels()

        # Signals whose previous value an invariant needs. Only edge semantics
        # needs them, and then only for signals a condition mentions.
        self._prev_signals: list[str] = []
        if self._semantics is TriggerSemantics.EDGE:
            used: set[str] = set()
            for req in requirements.requirements:
                if req.trigger is not None:
                    used.update(req.trigger.atoms())
            self._prev_signals = sorted(used)

        self._validate_identifiers()

    # -- naming ------------------------------------------------------------

    def _assign_labels(self) -> None:
        taken: set[str] = set()
        for req in self._requirements.requirements:
            base = sanitise_label(req.reqid)
            label, suffix = base, 2
            while label in taken:
                label = f"{base}_{suffix}"
                suffix += 1
            taken.add(label)
            self._labels[req.reqid] = label

    def _validate_identifiers(self) -> None:
        reserved = sorted(set(self._signals) & _RESERVED)
        if reserved:
            raise TranslationError(
                "signal names collide with Event-B reserved identifiers: "
                + ", ".join(reserved)
            )
        introduced = {MODE_VARIABLE, MODE_SET}
        for signal in self._signals:
            for prefix in (PARAM_PREFIX, PREV_PREFIX, LATCH_PREFIX, PENDING_PREFIX):
                if signal.startswith(prefix):
                    self._warnings.append(
                        f"signal {signal!r} starts with the reserved prefix {prefix!r}; "
                        "generated identifiers may be ambiguous"
                    )
        clashes = sorted(set(self._signals) & introduced)
        if clashes:
            raise TranslationError(
                "signal names collide with generated identifiers: " + ", ".join(clashes)
            )
        invalid = [s for s in self._signals if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s)]
        if invalid:
            raise TranslationError(
                "signal names are not valid Event-B identifiers: " + ", ".join(invalid)
            )

    @staticmethod
    def _current(signal: str) -> str:
        return signal

    @staticmethod
    def _param(signal: str) -> str:
        return f"{PARAM_PREFIX}{signal}"

    @staticmethod
    def _prev(signal: str) -> str:
        return f"{PREV_PREFIX}{signal}"

    @staticmethod
    def _primed(signal: str) -> str:
        return f"{signal}'"

    def _latch(self, req: Requirement) -> str:
        return f"{LATCH_PREFIX}{self._labels[req.reqid]}"

    def _pending(self, req: Requirement) -> str:
        return f"{PENDING_PREFIX}{self._labels[req.reqid]}"

    # -- requirement classification ---------------------------------------

    @staticmethod
    def _uses_latch(req: Requirement) -> bool:
        return req.trigger is not None and req.timing in (Timing.ALWAYS, Timing.NEVER)

    @staticmethod
    def _is_liveness(req: Requirement) -> bool:
        return req.timing is Timing.EVENTUALLY

    def _latched(self) -> list[Requirement]:
        return [r for r in self._requirements.requirements if self._uses_latch(r)]

    def _liveness(self) -> list[Requirement]:
        return [r for r in self._requirements.requirements if self._is_liveness(r)]

    # -- predicate building -------------------------------------------------

    def _scope_predicate(self, req: Requirement, name_of) -> str | None:
        """Render the mode scope, e.g. ``mode = operational``.

        ``name_of`` decides whether the current state or the next state is
        meant, mirroring the signal naming.
        """
        if req.scope is None:
            return None
        return f"{name_of(MODE_VARIABLE)} = {req.scope.mode}"

    def _trigger_predicate(self, expr: Expr, name_of, previous_name_of) -> str:
        """Render a condition under the configured trigger semantics."""
        now = F.to_eventb(expr, name_of)
        if self._semantics is TriggerSemantics.HOLDING:
            return now
        before = F.to_eventb(expr, previous_name_of)
        return F.conjunction([now, F.negated(before)])

    def _response_predicate(self, req: Requirement, name_of) -> str:
        rendered = F.to_eventb(req.response, name_of)
        return F.negated(rendered) if req.timing is Timing.NEVER else rendered

    def _safety_predicate(self, req: Requirement, *, state: str) -> str:
        """Render the state predicate a non-liveness requirement asserts.

        ``state`` selects the naming convention:

        ``current``  machine variables, used for invariants;
        ``next``     event parameters, used for guards on ``step``;
        ``primed``   primed variables, used inside the INITIALISATION action.
        """
        if state == "current":
            name_of, previous_name_of = self._current, self._prev
            latch_of = self._current
        elif state == "next":
            # In a guard the parameters hold the next state and the variables
            # still hold the current one, which is the previous state for the
            # transition being constrained.
            name_of, previous_name_of = self._param, self._current
            latch_of = self._current
        elif state == "primed":
            name_of = self._primed
            previous_name_of = lambda s: self._primed(self._prev(s))  # noqa: E731
            latch_of = self._primed
        else:  # pragma: no cover - guarded by callers
            raise ValueError(state)

        antecedents: list[str] = []
        scope = self._scope_predicate(req, name_of)
        if scope is not None:
            antecedents.append(scope)

        if self._uses_latch(req):
            latch = f"{latch_of(self._latch(req))} = TRUE"
            if state == "next":
                # The invariant constrains the post-state, where the latch has
                # already absorbed a trigger firing on this very transition.
                trigger = self._trigger_predicate(req.trigger, name_of, previous_name_of)
                latch = f"({latch} {F.DISJUNCTION} {trigger})"
            antecedents.append(latch)
        elif req.trigger is not None:
            antecedents.append(
                self._trigger_predicate(req.trigger, name_of, previous_name_of)
            )

        consequent = self._response_predicate(req, name_of)
        if not antecedents:
            return consequent
        return F.implies(F.conjunction(antecedents), consequent)

    # -- context ------------------------------------------------------------

    def _build_context(self) -> Context | None:
        if not self._modes:
            return None
        context = Context(
            name=CONTEXT_NAME,
            comment=(
                "Operating modes referenced by the FRETish scopes of the "
                "Common Criteria requirement set."
            ),
        )
        context.carrier_sets.append(
            CarrierSet(MODE_SET, "The set of TOE operating modes.")
        )
        for mode in self._modes:
            context.constants.append(Constant(mode, f"Operating mode '{mode}'."))
        partition = ", ".join(f"{{{mode}}}" for mode in self._modes)
        context.axioms.append(
            Axiom(
                label="axm_modes",
                predicate=f"partition({MODE_SET}, {partition})",
                comment=(
                    "The modes are distinct and exhaust MODE. Only modes named by "
                    "a requirement scope are modelled."
                ),
            )
        )
        return context

    # -- machine ------------------------------------------------------------

    def _build_variables(self) -> list[Variable]:
        variables: list[Variable] = []
        if self._modes:
            variables.append(Variable(MODE_VARIABLE, "Current operating mode of the TOE."))
        for signal in self._signals:
            variables.append(Variable(signal, "FRETish signal."))
        for signal in self._prev_signals:
            variables.append(
                Variable(self._prev(signal), f"Value of {signal} at the previous step.")
            )
        for req in self._latched():
            variables.append(
                Variable(
                    self._latch(req),
                    f"Set once the trigger of {req.reqid} has fired within its scope.",
                )
            )
        for req in self._liveness():
            variables.append(
                Variable(
                    self._pending(req),
                    f"Outstanding response obligation of {req.reqid}.",
                )
            )
        return variables

    def _typing_invariants(self) -> list[Invariant]:
        invariants: list[Invariant] = []
        if self._modes:
            invariants.append(
                Invariant("typ_mode", f"{MODE_VARIABLE} {F.MEMBERSHIP} {MODE_SET}")
            )
        for signal in self._signals:
            invariants.append(Invariant(f"typ_{signal}", f"{signal} {F.MEMBERSHIP} BOOL"))
        for signal in self._prev_signals:
            name = self._prev(signal)
            invariants.append(Invariant(f"typ_{name}", f"{name} {F.MEMBERSHIP} BOOL"))
        for req in self._latched():
            name = self._latch(req)
            invariants.append(Invariant(f"typ_{name}", f"{name} {F.MEMBERSHIP} BOOL"))
        for req in self._liveness():
            name = self._pending(req)
            invariants.append(Invariant(f"typ_{name}", f"{name} {F.MEMBERSHIP} BOOL"))
        return invariants

    def _requirement_comment(self, req: Requirement) -> str:
        parts = [f"{req.reqid}: {req.fulltext}"]
        if req.rationale:
            parts.append(f"Source (CC): {req.rationale}")
        return "\n".join(parts)

    def _build_invariants(self) -> list[Invariant]:
        invariants = self._typing_invariants()
        for req in self._requirements.requirements:
            if self._is_liveness(req):
                continue
            invariants.append(
                Invariant(
                    label=f"req_{self._labels[req.reqid]}",
                    predicate=self._safety_predicate(req, state="current"),
                    comment=self._requirement_comment(req),
                )
            )
        return invariants

    def _initial_state_action(self) -> Action:
        """Build the state-setting action of INITIALISATION.

        Two forms are produced, and which one is used decides where the
        question "can these requirements all hold at once?" gets answered.

        With a witness (the default), the consistency pre-check has already
        produced a concrete state, so the action assigns it directly. Rodin then
        proves, one requirement at a time, that this state satisfies every
        invariant: a constructive satisfiability proof, machine-checked, with
        each requirement individually accounted for.

        Without a witness, the action is written as ``v :| P(v')`` over the
        conjunction of the safety predicates. That is the more general statement
        - any conforming state may be the initial one - and Rodin's feasibility
        obligation for it *is* the satisfiability question. It is also an
        existential over every signal at once, which the default auto-tactic is
        not expected to discharge.
        """
        assigned: list[str] = []

        if self._initial_state is not None:
            values: list[str] = []
            if self._modes:
                assigned.append(MODE_VARIABLE)
                values.append(self._initial_mode or self._modes[0])
            for signal in self._signals:
                assigned.append(signal)
                values.append("TRUE" if self._initial_state.get(signal, False) else "FALSE")
            for signal in self._prev_signals:
                assigned.append(self._prev(signal))
                # No step has happened yet, so no condition has a rising edge.
                values.append("TRUE" if self._initial_state.get(signal, False) else "FALSE")
            return Action(
                label="act_state",
                assignment=f"{', '.join(assigned)} {F.ASSIGNMENT} {', '.join(values)}",
                comment=(
                    "A state that satisfies every applicable safety requirement, "
                    "found by the consistency pre-check and re-proved here by Rodin "
                    "through the INITIALISATION/req_*/INV obligations."
                ),
            )

        conjuncts: list[str] = []
        if self._modes:
            assigned.append(MODE_VARIABLE)
            conjuncts.append(f"{MODE_VARIABLE}' {F.MEMBERSHIP} {MODE_SET}")
        for signal in self._signals:
            assigned.append(signal)
            conjuncts.append(f"{signal}' {F.MEMBERSHIP} BOOL")
        for signal in self._prev_signals:
            name = self._prev(signal)
            assigned.append(name)
            conjuncts.append(f"{name}' = {signal}'")

        for req in self._requirements.requirements:
            if self._is_liveness(req) or self._uses_latch(req):
                # Latched requirements hold vacuously while the latch is clear,
                # and the latch is initialised by a separate action below.
                continue
            conjuncts.append(self._safety_predicate(req, state="primed"))

        return Action(
            label="act_state",
            assignment=(
                ", ".join(assigned) + f" {F.BECOMES_SUCH_THAT} " + F.conjunction(conjuncts)
            ),
            comment=(
                "Any state satisfying every safety requirement is a legal initial "
                "state; the feasibility obligation of this action is the "
                "satisfiability check for the requirement set."
            ),
        )

    def _build_initialisation(self) -> Event:
        event = Event(
            label="INITIALISATION",
            comment=(
                "Establishes a state in which every safety requirement holds. "
                "No trigger has fired yet, so latches and outstanding response "
                "obligations start clear."
            ),
        )
        event.actions.append(self._initial_state_action())

        latches = [self._latch(r) for r in self._latched()]
        if latches:
            event.actions.append(
                Action(
                    label="act_latches",
                    assignment=f"{', '.join(latches)} {F.ASSIGNMENT} "
                    + ", ".join(["FALSE"] * len(latches)),
                    comment="No trigger has fired yet.",
                )
            )

        pendings = [self._pending(r) for r in self._liveness()]
        if pendings:
            event.actions.append(
                Action(
                    label="act_pending",
                    assignment=f"{', '.join(pendings)} {F.ASSIGNMENT} "
                    + ", ".join(["FALSE"] * len(pendings)),
                    comment="No response obligation is outstanding yet.",
                )
            )
        return event

    def _build_step(self) -> Event:
        """Build the single observation step of the requirement monitor."""
        event = Event(
            label=STEP_EVENT,
            comment=(
                "One observation point. The parameters carry the next value of "
                "every signal; the req_* guards admit only the next states the "
                "requirements allow."
            ),
        )

        if self._modes:
            event.parameters.append(
                Parameter(self._param(MODE_VARIABLE), "Next operating mode.")
            )
        for signal in self._signals:
            event.parameters.append(Parameter(self._param(signal), f"Next value of {signal}."))

        if self._modes:
            name = self._param(MODE_VARIABLE)
            event.guards.append(
                Guard(
                    label=f"grd_typ_{name}",
                    predicate=f"{name} {F.MEMBERSHIP} {MODE_SET}",
                )
            )
        for signal in self._signals:
            name = self._param(signal)
            event.guards.append(
                Guard(label=f"grd_typ_{name}", predicate=f"{name} {F.MEMBERSHIP} BOOL")
            )

        for req in self._requirements.requirements:
            if self._is_liveness(req):
                continue
            event.guards.append(
                Guard(
                    label=f"req_{self._labels[req.reqid]}",
                    predicate=self._safety_predicate(req, state="next"),
                    comment=self._requirement_comment(req),
                )
            )

        # Commit the next state.
        targets: list[str] = []
        sources: list[str] = []
        if self._modes:
            targets.append(MODE_VARIABLE)
            sources.append(self._param(MODE_VARIABLE))
        for signal in self._signals:
            targets.append(signal)
            sources.append(self._param(signal))
        event.actions.append(
            Action(
                label="act_state",
                assignment=f"{', '.join(targets)} {F.ASSIGNMENT} {', '.join(sources)}",
            )
        )

        if self._prev_signals:
            event.actions.append(
                Action(
                    label="act_previous",
                    assignment=(
                        ", ".join(self._prev(s) for s in self._prev_signals)
                        + f" {F.ASSIGNMENT} "
                        + ", ".join(self._prev_signals)
                    ),
                    comment="Retain the current values as the previous step.",
                )
            )

        for req in self._latched():
            event.actions.append(
                Action(
                    label=f"act_{self._latch(req)}",
                    assignment=f"{self._latch(req)} {F.ASSIGNMENT} {self._latch_update(req)}",
                    comment=(
                        f"Latch of {req.reqid}: set once the condition fires"
                        + (
                            f", cleared on leaving {req.scope.mode} mode."
                            if req.scope is not None
                            else ", and never cleared: the requirement has no mode scope."
                        )
                    ),
                )
            )

        for req in self._liveness():
            event.actions.append(
                Action(
                    label=f"act_{self._pending(req)}",
                    assignment=f"{self._pending(req)} {F.ASSIGNMENT} {self._pending_update(req)}",
                    comment=(
                        f"Obligation of {req.reqid}: raised by the trigger, "
                        "cleared once the response holds."
                    ),
                )
            )
        return event

    def _activation(self, req: Requirement, flag: str) -> str:
        """Render "the obligation of ``req`` is active in the next state".

        Active means the flag was already set or the trigger fires on this
        transition, and the scope still holds.
        """
        scope = self._scope_predicate(req, self._param)

        if req.trigger is None:
            # An untriggered obligation is active wherever its scope holds.
            return scope if scope is not None else "⊤"

        trigger = self._trigger_predicate(req.trigger, self._param, self._current)
        raised = F.disjunction([f"{flag} = TRUE", trigger])
        return raised if scope is None else F.conjunction([raised, scope])

    def _latch_update(self, req: Requirement) -> str:
        return F.bool_of(self._activation(req, self._latch(req)))

    def _pending_update(self, req: Requirement) -> str:
        active = self._activation(req, self._pending(req))
        unmet = F.negated(F.to_eventb(req.response, self._param))
        return F.bool_of(F.conjunction([active, unmet]))

    def _build_machine(self, sees_context: bool) -> Machine:
        machine = Machine(
            name=MACHINE_NAME,
            sees=[CONTEXT_NAME] if sees_context else [],
            comment=(
                "Requirement monitor generated from FRETish. Each req_* invariant "
                "is one Common Criteria requirement; the matching guard on 'step' "
                "restricts the model to behaviour that requirement permits."
            ),
        )
        machine.variables = self._build_variables()
        machine.invariants = self._build_invariants()
        machine.events = [self._build_initialisation(), self._build_step()]
        return machine

    # -- LTL ----------------------------------------------------------------

    def _ltl_property(self, req: Requirement) -> str:
        """Render a liveness requirement as a ProB LTL formula."""
        antecedents: list[str] = []
        if req.scope is not None:
            antecedents.append(f"{MODE_VARIABLE} = {req.scope.mode}")
        if req.trigger is not None:
            antecedents.append(F.to_prob(req.trigger))
        response = F.to_prob(req.response)
        if not antecedents:
            return f"G(F({{{response}}}))"
        trigger = " & ".join(antecedents) if len(antecedents) == 1 else "(" + " & ".join(antecedents) + ")"
        return f"G({{{trigger}}} => F({{{response}}}))"

    # -- traceability -------------------------------------------------------

    def _trace(self, req: Requirement) -> TraceEntry:
        if self._is_liveness(req):
            encoding = "liveness-obligation"
            predicate = ""
            ltl = self._ltl_property(req)
        else:
            encoding = "latched-invariant" if self._uses_latch(req) else "invariant"
            predicate = self._safety_predicate(req, state="current")
            ltl = ""
        return TraceEntry(
            reqid=req.reqid,
            label=self._labels[req.reqid],
            scope=req.scope.mode if req.scope else "",
            trigger_keyword=req.trigger_keyword or "",
            trigger=str(req.trigger) if req.trigger is not None else "",
            timing=req.timing.value,
            encoding=encoding,
            eventb_predicate=predicate,
            ltl=ltl,
            rationale=req.rationale,
            fulltext=req.fulltext,
        )

    # -- entry point --------------------------------------------------------

    def translate(self) -> TranslationResult:
        context = self._build_context()
        machine = self._build_machine(sees_context=context is not None)

        project = Project(name=self._project_name)
        if context is not None:
            project.contexts.append(context)
        project.machines.append(machine)

        traces = [self._trace(req) for req in self._requirements.requirements]
        ltl = [(t.reqid, t.ltl) for t in traces if t.ltl]

        return TranslationResult(
            project=project,
            traces=traces,
            ltl_properties=ltl,
            signals=self._signals,
            modes=self._modes,
            warnings=list(self._warnings),
            initialisation=(
                "witness" if self._initial_state is not None else "nondeterministic"
            ),
            initial_mode=(
                (self._initial_mode or (self._modes[0] if self._modes else ""))
                if self._initial_state is not None
                else ""
            ),
        )


def translate(
    requirements: RequirementSet,
    *,
    project_name: str = "CC2FRET_EventB",
    trigger_semantics: TriggerSemantics = TriggerSemantics.HOLDING,
    initial_state: dict[str, bool] | None = None,
    initial_mode: str | None = None,
) -> TranslationResult:
    """Translate a FRETish requirement set into an Event-B project.

    ``initial_state`` is a witness produced by the consistency pre-check. When
    given, INITIALISATION assigns it directly instead of characterising the
    initial state by a predicate; see :meth:`Translator._initial_state_action`.
    """
    return Translator(
        requirements,
        project_name=project_name,
        trigger_semantics=trigger_semantics,
        initial_state=initial_state,
        initial_mode=initial_mode,
    ).translate()
