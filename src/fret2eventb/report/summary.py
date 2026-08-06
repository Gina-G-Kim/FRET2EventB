"""Human-readable Markdown reports for the translation and verification stages.

Two reports are produced, one per stage, so that a failure can be attributed
before Rodin is even involved:

``translation_report.md``
    what the translator produced and what the in-process consistency check
    concluded;
``verification_report.md``
    what Rodin and ProB concluded about the generated model.
"""

from __future__ import annotations

from ..analysis import rodin_log
from ..analysis.rodin_log import RodinRunReport
from ..analysis.satcheck import SatReport, SatStatus
from ..eventb.translator import TranslationResult
from ..fretish.ast import RequirementSet


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |"]
    lines.append("|" + "|".join(["---"] * len(header)) + "|")
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return lines


def render_translation_report(
    result: TranslationResult,
    requirements: RequirementSet,
    sat: SatReport,
    *,
    source: str,
    trigger_semantics: str,
) -> str:
    machine = result.project.machines[0]
    step = next(e for e in machine.events if e.label == "step")

    encodings: dict[str, int] = {}
    for trace in result.traces:
        encodings[trace.encoding] = encodings.get(trace.encoding, 0) + 1

    lines = [
        "# FRETish to Event-B translation report",
        "",
        f"- Source: `{source}`",
        f"- Rodin project: `{result.project.name}`",
        f"- Trigger semantics: `{trigger_semantics}`",
        "",
        "## Requirement set",
        "",
        f"- Requirements translated: **{len(result.traces)}**",
        f"- Safety requirements (Event-B invariants): **{result.safety_count}**",
        f"- Liveness requirements (LTL properties): **{result.liveness_count}**",
        f"- Signals: **{len(result.signals)}**",
        f"- Modes: **{len(result.modes)}**"
        + (f" ({', '.join(result.modes)})" if result.modes else ""),
        "",
        "### Encoding breakdown",
        "",
    ]
    lines += _table(
        ["encoding", "requirements"],
        [[name, str(count)] for name, count in sorted(encodings.items())],
    )

    lines += [
        "",
        "## Generated Event-B model",
        "",
    ]
    lines += _table(
        ["element", "count"],
        [
            ["contexts", str(len(result.project.contexts))],
            ["machines", str(len(result.project.machines))],
            ["variables", str(len(machine.variables))],
            ["invariants", str(len(machine.invariants))],
            ["events", str(len(machine.events))],
            [f"parameters of `{step.label}`", str(len(step.parameters))],
            [f"guards of `{step.label}`", str(len(step.guards))],
        ],
    )

    lines += [
        "",
        "## Consistency pre-check",
        "",
        "Can an initial state satisfy every applicable state requirement at once?",
        "Rodin re-derives the same result as the feasibility obligation of",
        "`INITIALISATION`; this check runs first so an inconsistent set is reported",
        "before the build.",
        "",
        f"**Verdict: {sat.status.value.upper()}**",
        "",
    ]
    lines += _table(
        ["mode", "constraints", "verdict", "search nodes"],
        [
            [
                result_row.mode or "(no mode scope)",
                str(result_row.constraint_count),
                result_row.status.value,
                str(result_row.nodes),
            ]
            for result_row in sat.results
        ],
    )

    if sat.status is SatStatus.SATISFIABLE:
        lines += [
            "",
            "A witness state per mode is available in `consistency_witness.csv`.",
        ]

    if result.initialisation == "witness":
        lines += [
            "",
            "`INITIALISATION` assigns the witness state"
            + (f" in mode `{result.initial_mode}`" if result.initial_mode else "")
            + ". Rodin re-proves it against every requirement through the",
            "`INITIALISATION/req_*/INV` obligations, so the consistency verdict above is",
            "independently machine-checked rather than taken on trust.",
        ]
    else:
        lines += [
            "",
            "`INITIALISATION` characterises the initial state by a predicate. The",
            "consistency verdict then rests on the `INITIALISATION/act_state/FIS`",
            "feasibility obligation, an existential over every signal at once, which",
            "Rodin's default auto-tactic is not expected to discharge.",
        ]
    lines += [
        "",
        f"Excluded as not constraining a single state: {len(sat.skipped_liveness)} liveness "
        f"and {len(sat.skipped_latched)} latched requirement(s).",
    ]

    if result.warnings:
        lines += ["", "## Warnings", ""]
        lines += [f"- {warning}" for warning in result.warnings]

    lines += [
        "",
        "## Requirements",
        "",
    ]
    lines += _table(
        ["reqid", "scope", "condition", "timing", "encoding"],
        [
            [
                f"`{t.reqid}`",
                t.scope or "-",
                (t.trigger_keyword or "-"),
                t.timing,
                t.encoding,
            ]
            for t in result.traces
        ],
    )
    lines.append("")
    return "\n".join(lines)


def render_verification_report(runs: list[RodinRunReport]) -> str:
    lines = [
        "# Event-B verification report",
        "",
        "Produced by `rodin-headless` (Rodin static checker, Rodin auto-prover and",
        "ProB) running against the generated Rodin project.",
        "",
    ]

    for run in runs:
        lines += [f"## `{run.mode}`", ""]

        if run.static_check:
            lines += ["### Static check", ""]
            lines += _table(
                ["component", "verdict"],
                [[f"`{name}`", verdict] for name, verdict in run.static_check.items()],
            )
            lines += ["", f"Overall: **{run.static_verdict or 'n/a'}**", ""]

        if run.proofs:
            lines += ["### Proof obligations", ""]
            lines += _table(
                ["component", "total", "discharged", "undischarged"],
                [
                    [f"`{p.component}`", str(p.total), str(p.discharged), str(p.undischarged)]
                    for p in run.proofs
                ],
            )
            lines += [
                "",
                f"Overall: **{run.discharged_pos}/{run.total_pos} discharged**"
                + (f" - {run.prover_verdict}" if run.prover_verdict else ""),
                "",
            ]

        if run.prob_checks:
            lines += ["### ProB", ""]
            rows = []
            for component, checks in run.prob_checks.items():
                for check, verdict in checks.items():
                    if verdict in rodin_log.PROB_FAILURES:
                        reading = "violation found"
                    elif verdict in rodin_log.PROB_INCONCLUSIVE:
                        reading = "inconclusive (search budget exhausted)"
                    else:
                        reading = "no violation found"
                    rows.append([f"`{component}`", check, verdict, reading])
            if rows:
                lines += _table(["component", "check", "verdict", "reading"], rows)
            if run.model_checked:
                lines += [
                    "",
                    "State-space model checking ran with a 1000-state bound, so it is a "
                    "bounded search, not an exhaustive proof.",
                ]
            if run.prob_inconclusive:
                lines += [
                    "",
                    "Inconclusive checks: " + ", ".join(f"`{c}`" for c in run.prob_inconclusive)
                    + ". A constraint-based search over a state space of this size can "
                    "exhaust its budget before deciding; this is neither a pass nor a "
                    "counterexample.",
                ]
            lines += ["", f"Overall: **{run.prob_verdict or 'n/a'}**", ""]

        if run.tool_errors:
            lines += ["### Tool errors", ""]
            lines += [f"- {error}" for error in run.tool_errors]
            lines += [""]

        lines += [
            f"**Verdict: {'PASSED' if run.passed else 'FAILED'}**"
            + (f" (exit code `{run.exit_code}`)" if run.exit_code is not None else ""),
            "",
        ]
        if run.failures:
            lines += [f"- {reason}" for reason in run.failures]
            lines += [""]

    return "\n".join(lines)
