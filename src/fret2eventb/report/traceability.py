"""Traceability artefacts linking Common Criteria requirements to Event-B.

Formal verification of a requirement set is only useful if each verdict can be
carried back to the requirement it came from. Every generated Event-B invariant
and guard is labelled ``req_<sanitised reqid>``, which is also the name Rodin
gives the resulting proof obligations, so the CSV written here is the join table
between the Common Criteria element, its FRETish sentence and the proof
obligations that discharge it.
"""

from __future__ import annotations

import csv
from pathlib import Path

from ..eventb.translator import TranslationResult
from ..fretish.ast import RequirementSet

TRACE_COLUMNS = [
    "reqid",
    "eventb_label",
    "scope_mode",
    "condition_keyword",
    "condition",
    "timing",
    "encoding",
    "eventb_invariant",
    "ltl_property",
    "fretish",
    "cc_source",
]


def write_trace_csv(result: TranslationResult, path: Path) -> Path:
    """Write the requirement-to-Event-B traceability matrix as CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(TRACE_COLUMNS)
        for trace in result.traces:
            writer.writerow(
                [
                    trace.reqid,
                    trace.label,
                    trace.scope,
                    trace.trigger_keyword,
                    trace.trigger,
                    trace.timing,
                    trace.encoding,
                    trace.eventb_predicate,
                    trace.ltl,
                    trace.fulltext,
                    trace.rationale,
                ]
            )
    return path


def write_ltl_properties(result: TranslationResult, path: Path) -> Path:
    """Write the liveness requirements as ProB LTL formulas.

    ``eventually`` is a property of traces, not of states, so it has no Event-B
    invariant. These formulas are the checkable form of those requirements and
    are meant to be run against the built model with ProB's LTL model checker.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Liveness requirements as ProB LTL formulas.",
        "#",
        "# These are NOT checked by the Event-B proof obligations: a liveness",
        "# property constrains traces rather than individual states. Run them",
        "# against the built model with ProB, e.g.",
        "#   probcli <model> -ltlformula \"<formula>\"",
        "",
    ]
    for reqid, formula in result.ltl_properties:
        lines.append(f"# {reqid}")
        lines.append(formula)
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_signal_inventory(
    result: TranslationResult, requirements: RequirementSet, path: Path
) -> Path:
    """Write the signal vocabulary and the requirements that reference each one.

    FRET's export leaves ``variables`` empty because FRET repopulates it from
    the requirement text on import. The Event-B model needs that vocabulary
    declared explicitly, so it is recovered here from the parsed requirements
    and published for review: a signal referenced by a single requirement is
    often a naming slip in the upstream translation.
    """
    usage: dict[str, list[str]] = {signal: [] for signal in result.signals}
    for req in requirements.requirements:
        for signal in req.atoms():
            usage.setdefault(signal, []).append(req.reqid)

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["name", "eventb_declaration", "eventb_type", "used_by", "requirements"])
        for signal in result.signals:
            reqids = usage.get(signal, [])
            writer.writerow(
                [signal, "variable", "BOOL", len(reqids), " ".join(reqids)]
            )
        for mode in result.modes:
            reqids = [
                r.reqid for r in requirements.requirements if r.scope and r.scope.mode == mode
            ]
            writer.writerow(
                [mode, "constant", "MODE", len(reqids), " ".join(reqids)]
            )
    return path
