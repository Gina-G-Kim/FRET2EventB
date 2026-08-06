"""Command-line interface of the FRET-to-Event-B pipeline.

Two subcommands, matching the two stages the shell wrapper drives:

``translate``
    read a FRET JSON export, translate it to Event-B, write the Rodin project
    and the traceability artefacts;
``verify-report``
    turn the logs of one or more ``rodin-headless`` runs into a verification
    report and an exit code.

Keeping the two apart means a translation can be inspected without Docker, and
a verification run can be re-summarised without re-translating.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from .analysis import rodin_log, satcheck
from .analysis.satcheck import SatStatus
from .eventb import rodin_writer
from .eventb.translator import TriggerSemantics, translate
from .fretish import FretishSyntaxError, parse_fret_export
from .report import summary, traceability

#: Sub-directories created below the output directory.
EVENTB_DIR = "eventb"
REPORTS_DIR = "reports"

EXIT_OK = 0
EXIT_FAILED_CHECK = 1
EXIT_BAD_INPUT = 2


def _log(message: str) -> None:
    print(message, flush=True)


# --------------------------------------------------------------------------
# translate
# --------------------------------------------------------------------------


def _write_witness_csv(report: satcheck.SatReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["mode", "signal", "value"])
        for result in report.results:
            for signal, value in sorted(result.witness.items()):
                writer.writerow(
                    [result.mode or "(no mode scope)", signal, "TRUE" if value else "FALSE"]
                )


def _select_initial_state(
    report: satcheck.SatReport, args: argparse.Namespace
) -> tuple[dict[str, bool] | None, str]:
    """Pick the witness state INITIALISATION should assign, if any.

    A machine has a single INITIALISATION, so exactly one mode can be the
    starting mode. ``step`` may move to any other mode, and the pre-check
    confirms separately that each mode admits a conforming state, so fixing one
    here does not make another mode unreachable.
    """
    if args.initialisation == "nondeterministic":
        return None, ""

    candidates = [r for r in report.results if r.ok]
    if not candidates:
        return None, ""

    if args.initial_mode:
        chosen = next((r for r in candidates if r.mode == args.initial_mode), None)
        if chosen is None:
            _log(
                f"WARNING: mode {args.initial_mode!r} has no consistent state; "
                "falling back to the first consistent mode"
            )
            chosen = candidates[0]
    else:
        # "operational" is the conventional running mode of a TOE; prefer it
        # when the requirement set names it, otherwise take the first.
        chosen = next((r for r in candidates if r.mode == "operational"), candidates[0])
    return chosen.witness, chosen.mode


def command_translate(args: argparse.Namespace) -> int:
    source = Path(args.input)
    outdir = Path(args.outdir)

    try:
        document = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _log(f"ERROR: cannot read {source}: {exc}")
        return EXIT_BAD_INPUT

    try:
        requirements = parse_fret_export(document)
    except FretishSyntaxError as exc:
        _log(f"ERROR: {exc}")
        return EXIT_BAD_INPUT

    _log(f"Parsed {len(requirements.requirements)} requirements from {source}")

    # The consistency pre-check runs first: its witness state, when it finds
    # one, becomes the initial state of the machine, which lets Rodin verify
    # the requirement set constructively instead of through one large
    # existential feasibility obligation.
    sat = satcheck.check(requirements)
    _log(f"Consistency pre-check: {sat.status.value}")
    for mode_result in sat.results:
        label = mode_result.mode or "(no mode scope)"
        _log(
            f"  {label}: {mode_result.status.value} "
            f"({mode_result.constraint_count} constraints, {mode_result.nodes} nodes)"
        )

    initial_state, initial_mode = _select_initial_state(sat, args)
    if initial_state is None:
        _log(
            "Initialisation: non-deterministic "
            "(no witness available; Rodin's feasibility obligation carries the check)"
        )
    else:
        _log(
            "Initialisation: witness state"
            + (f" in mode '{initial_mode}'" if initial_mode else "")
        )

    semantics = TriggerSemantics(args.trigger_semantics)
    result = translate(
        requirements,
        project_name=args.project_name,
        trigger_semantics=semantics,
        initial_state=initial_state,
        initial_mode=initial_mode,
    )
    for warning in result.warnings:
        _log(f"WARNING: {warning}")

    machine = result.project.machines[0]
    _log(
        f"Translated to {len(machine.variables)} variables, "
        f"{len(machine.invariants)} invariants, {len(machine.events)} events "
        f"({result.safety_count} safety, {result.liveness_count} liveness requirements)"
    )

    # Rodin project and archive.
    eventb_dir = outdir / EVENTB_DIR
    project_dir = rodin_writer.write_project(result.project, eventb_dir)
    archive = rodin_writer.zip_project(project_dir, eventb_dir / f"{result.project.name}.zip")
    _log(f"Wrote Rodin project {project_dir}")
    _log(f"Wrote archive {archive}")

    # Traceability and reports.
    reports_dir = outdir / REPORTS_DIR
    traceability.write_trace_csv(result, reports_dir / "requirements_trace.csv")
    traceability.write_signal_inventory(
        result, requirements, reports_dir / "signal_inventory.csv"
    )
    traceability.write_ltl_properties(result, reports_dir / "liveness_properties.ltl")
    _write_witness_csv(sat, reports_dir / "consistency_witness.csv")
    (reports_dir / "translation_report.md").write_text(
        summary.render_translation_report(
            result,
            requirements,
            sat,
            source=args.source_label or str(source),
            trigger_semantics=semantics.value,
        ),
        encoding="utf-8",
    )
    _log(f"Wrote reports to {reports_dir}")

    if sat.status is SatStatus.UNSATISFIABLE:
        _log(
            "ERROR: the requirement set has no consistent state; "
            "the Event-B model cannot be initialised"
        )
        return EXIT_FAILED_CHECK
    if sat.status is SatStatus.UNKNOWN and args.strict:
        _log("ERROR: consistency pre-check did not terminate within its search budget")
        return EXIT_FAILED_CHECK
    return EXIT_OK


# --------------------------------------------------------------------------
# verify-report
# --------------------------------------------------------------------------


def command_verify_report(args: argparse.Namespace) -> int:
    runs = []
    for spec in args.log:
        mode, _, path_text = spec.partition("=")
        if not path_text:
            _log(f"ERROR: --log expects MODE=PATH, got {spec!r}")
            return EXIT_BAD_INPUT
        path = Path(path_text)
        if not path.exists():
            _log(f"ERROR: log file not found: {path}")
            return EXIT_BAD_INPUT
        exit_code = args.exit_codes.get(mode)
        runs.append(
            rodin_log.parse_log(
                path.read_text(encoding="utf-8", errors="replace"),
                mode=mode,
                exit_code=exit_code,
            )
        )

    reports_dir = Path(args.outdir) / REPORTS_DIR
    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = reports_dir / "verification_report.md"
    report_path.write_text(summary.render_verification_report(runs), encoding="utf-8")
    _log(f"Wrote {report_path}")

    failed = False
    for run in runs:
        static = "OK" if run.static_ok else "FAILED"
        _log(f"  {run.mode}: static check {static}")
        if run.proofs:
            _log(
                f"  {run.mode}: proof obligations "
                f"{run.discharged_pos}/{run.total_pos} discharged"
            )
        for component, checks in run.prob_checks.items():
            for check, verdict in checks.items():
                _log(f"  {run.mode}: ProB {check} check on {component}: {verdict}")
        if run.prob_inconclusive:
            _log(
                f"  {run.mode}: inconclusive ProB checks: "
                + ", ".join(run.prob_inconclusive)
            )
        for reason in run.failures:
            _log(f"  {run.mode}: FAILURE - {reason}")
            failed = True

    if failed:
        _log("Verification: FAILED")
        return EXIT_FAILED_CHECK
    _log("Verification: PASSED")
    return EXIT_OK


# --------------------------------------------------------------------------
# argument parsing
# --------------------------------------------------------------------------


class _ExitCodeAction(argparse.Action):
    """Collect ``--exit-code MODE=N`` pairs into a dictionary."""

    def __call__(self, parser, namespace, values, option_string=None):
        mapping = getattr(namespace, self.dest, None) or {}
        mode, _, code = str(values).partition("=")
        if not code.lstrip("-").isdigit():
            parser.error(f"{option_string} expects MODE=INTEGER, got {values!r}")
        mapping[mode] = int(code)
        setattr(namespace, self.dest, mapping)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fret2eventb",
        description="Translate FRETish requirements to Event-B and report on Rodin results.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    translate_parser = subparsers.add_parser(
        "translate", help="translate a FRET JSON export into a Rodin project"
    )
    translate_parser.add_argument(
        "--input", required=True, help="FRET JSON export (requirements + variables)"
    )
    translate_parser.add_argument(
        "--outdir", required=True, help="directory to write the project and reports into"
    )
    translate_parser.add_argument(
        "--project-name", default="CC2FRET_EventB", help="name of the generated Rodin project"
    )
    translate_parser.add_argument(
        "--trigger-semantics",
        choices=[s.value for s in TriggerSemantics],
        default=TriggerSemantics.HOLDING.value,
        help=(
            "how a FRETish condition is read: 'holding' applies the requirement "
            "wherever the condition holds, 'edge' only where it has just become true"
        ),
    )
    translate_parser.add_argument(
        "--initialisation",
        choices=["witness", "nondeterministic"],
        default="witness",
        help=(
            "how INITIALISATION fixes the initial state: 'witness' assigns the "
            "state found by the consistency pre-check, so Rodin re-proves it "
            "requirement by requirement; 'nondeterministic' characterises it by a "
            "predicate, leaving one large feasibility obligation instead"
        ),
    )
    translate_parser.add_argument(
        "--initial-mode",
        default="",
        help="mode the machine starts in (default: operational when it exists)",
    )
    translate_parser.add_argument(
        "--source-label",
        default="",
        help=(
            "path to name as the source in the report; use it when the input is "
            "mounted at a different path than the caller sees"
        ),
    )
    translate_parser.add_argument(
        "--strict",
        action="store_true",
        help="fail when the consistency pre-check cannot reach a verdict",
    )
    translate_parser.set_defaults(func=command_translate)

    report_parser = subparsers.add_parser(
        "verify-report", help="summarise rodin-headless logs into a verification report"
    )
    report_parser.add_argument(
        "--log",
        action="append",
        default=[],
        metavar="MODE=PATH",
        help="a rodin-headless log to include, e.g. build=out/logs/rodin-build.log",
    )
    report_parser.add_argument(
        "--exit-code",
        dest="exit_codes",
        action=_ExitCodeAction,
        default={},
        metavar="MODE=N",
        help="exit code observed for a mode, recorded in the report",
    )
    report_parser.add_argument("--outdir", required=True, help="pipeline output directory")
    report_parser.set_defaults(func=command_verify_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
