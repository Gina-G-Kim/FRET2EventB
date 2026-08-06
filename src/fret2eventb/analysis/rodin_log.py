"""Extraction of verification verdicts from the rodin-headless build log.

``rodin-headless`` reports its results on stdout in a fixed shape, so the log is
the tool's machine-readable interface. Parsing it here keeps the shell wrapper
free of result interpretation and gives the pipeline a single place that decides
whether a run passed.

Recognised sections::

    === Static check results ===
      mch_requirements: OK
    Static check: ALL COMPONENTS ACCURATE

    === Auto-prove: mch_requirements ===
      Total POs: 348, undischarged: 12
      Discharged: 336/348
    Auto-prover: SOME PROOF OBLIGATIONS REMAIN

    === ProB: mch_requirements ===
      Invariant CBC: NO_VIOLATION_FOUND
      Deadlock CBC: NO_DEADLOCK
      Assertion CBC: NO_COUNTER_EXAMPLE_EXISTS
    ProB validation: ALL CHECKS PASSED
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_STATIC_COMPONENT = re.compile(r"^\s{2}(\S+): (OK|STATIC CHECK ERRORS.*|NOT CHECKED.*)$")
_STATIC_VERDICT = re.compile(r"^Static check: (.+)$")
_AUTOPROVE_HEADER = re.compile(r"^=== Auto-prove: (\S+) ===$")
_AUTOPROVE_TOTALS = re.compile(r"^\s+Total POs: (\d+), undischarged: (\d+)$")
_AUTOPROVE_DISCHARGED = re.compile(r"^\s+Discharged: (\d+)/(\d+)$")
_AUTOPROVE_VERDICT = re.compile(r"^Auto-prover: (.+)$")
_PROB_HEADER = re.compile(r"^=== ProB: (\S+) ===$")
_PROB_CHECK = re.compile(r"^\s+(Invariant|Deadlock|Assertion) CBC: (\S+)$")
_PROB_VERDICT = re.compile(r"^ProB validation: (.+)$")
_MODEL_CHECK_DONE = re.compile(r"^\s+Model check complete\.$")
# A tool-level failure: ProB or the auto-prover raised instead of producing a
# verdict. Without this the run would look like it simply asked fewer questions.
_TOOL_ERROR = re.compile(r"^\s+(ProB|Auto-prove) error on (\S+): (.+)$")

#: ProB verdicts that mean the check found a problem.
PROB_FAILURES = {
    "VIOLATION_FOUND",
    "DEADLOCK_FOUND",
    "COUNTER_EXAMPLE",
    "ERROR",
}

#: ProB verdicts that mean the check ran out of budget rather than concluding.
#: These are neither a pass nor a failure and are reported as inconclusive:
#: a constraint-based search over a state space this size can exhaust its
#: budget long before it decides anything.
PROB_INCONCLUSIVE = {
    "INTERRUPTED",
    "TIMEOUT",
    "UNKNOWN",
    "NOT_YET_FINISHED",
    "TIME_OUT",
}


@dataclass
class ComponentProofs:
    component: str
    total: int = 0
    discharged: int = 0

    @property
    def undischarged(self) -> int:
        return max(self.total - self.discharged, 0)


@dataclass
class RodinRunReport:
    """Structured view of one rodin-headless invocation."""

    mode: str = "build"
    static_check: dict[str, str] = field(default_factory=dict)
    static_verdict: str = ""
    proofs: list[ComponentProofs] = field(default_factory=list)
    prover_verdict: str = ""
    prob_checks: dict[str, dict[str, str]] = field(default_factory=dict)
    prob_verdict: str = ""
    model_checked: bool = False
    tool_errors: list[str] = field(default_factory=list)
    exit_code: int | None = None

    @property
    def static_ok(self) -> bool:
        return bool(self.static_check) and all(
            verdict == "OK" for verdict in self.static_check.values()
        )

    @property
    def total_pos(self) -> int:
        return sum(p.total for p in self.proofs)

    @property
    def discharged_pos(self) -> int:
        return sum(p.discharged for p in self.proofs)

    @property
    def undischarged_pos(self) -> int:
        return sum(p.undischarged for p in self.proofs)

    @property
    def prob_verdicts(self) -> list[str]:
        return [v for checks in self.prob_checks.values() for v in checks.values()]

    @property
    def prob_ok(self) -> bool | None:
        """True when no ProB check found a problem, None when none ran."""
        verdicts = self.prob_verdicts
        if not verdicts:
            return None
        return not any(v in PROB_FAILURES for v in verdicts)

    @property
    def prob_inconclusive(self) -> list[str]:
        """ProB checks that exhausted their budget without deciding."""
        return [
            f"{component}/{check}"
            for component, checks in self.prob_checks.items()
            for check, verdict in checks.items()
            if verdict in PROB_INCONCLUSIVE
        ]

    @property
    def failures(self) -> list[str]:
        """Every reason this run should not be reported as a pass.

        An inconclusive ProB check is deliberately absent: it means the search
        ran out of budget, not that a violation exists. It is reported through
        :attr:`prob_inconclusive` instead, so that "passed" is never read as
        "exhaustively verified" and "inconclusive" is never read as "clean".

        A tool that crashed, or a non-zero exit code, is a failure even when the
        checks it did complete were clean: a run that stopped asking questions
        has not answered them.
        """
        reasons: list[str] = []
        if not self.static_check:
            reasons.append("no static check results in the log")
        elif not self.static_ok:
            failed = [n for n, v in self.static_check.items() if v != "OK"]
            reasons.append("static check failed for " + ", ".join(failed))
        if self.tool_errors:
            reasons.extend(self.tool_errors)
        if self.prob_ok is False:
            violations = [
                f"{component}/{check}"
                for component, checks in self.prob_checks.items()
                for check, verdict in checks.items()
                if verdict in PROB_FAILURES
            ]
            reasons.append("ProB found a violation in " + ", ".join(violations))
        if self.undischarged_pos:
            reasons.append(f"{self.undischarged_pos} undischarged proof obligation(s)")
        if self.exit_code not in (None, 0):
            reasons.append(f"rodin-headless exited with code {self.exit_code}")
        return reasons

    @property
    def passed(self) -> bool:
        return not self.failures


def parse_log(text: str, *, mode: str = "build", exit_code: int | None = None) -> RodinRunReport:
    """Parse the stdout of a rodin-headless run."""
    report = RodinRunReport(mode=mode, exit_code=exit_code)
    current_proofs: ComponentProofs | None = None
    current_prob: str | None = None

    for line in text.splitlines():
        match = _AUTOPROVE_HEADER.match(line)
        if match:
            current_proofs = ComponentProofs(match.group(1))
            report.proofs.append(current_proofs)
            continue

        match = _AUTOPROVE_TOTALS.match(line)
        if match and current_proofs is not None:
            current_proofs.total = int(match.group(1))
            current_proofs.discharged = current_proofs.total - int(match.group(2))
            continue

        match = _AUTOPROVE_DISCHARGED.match(line)
        if match and current_proofs is not None:
            current_proofs.discharged = int(match.group(1))
            current_proofs.total = int(match.group(2))
            continue

        match = _PROB_HEADER.match(line)
        if match:
            current_prob = match.group(1)
            report.prob_checks.setdefault(current_prob, {})
            continue

        match = _PROB_CHECK.match(line)
        if match and current_prob is not None:
            report.prob_checks[current_prob][match.group(1).lower()] = match.group(2)
            continue

        match = _TOOL_ERROR.match(line)
        if match:
            report.tool_errors.append(
                f"{match.group(1)} error on {match.group(2)}: {match.group(3)}"
            )
            continue

        if _MODEL_CHECK_DONE.match(line):
            report.model_checked = True
            continue

        match = _STATIC_VERDICT.match(line)
        if match:
            report.static_verdict = match.group(1)
            continue

        match = _AUTOPROVE_VERDICT.match(line)
        if match:
            report.prover_verdict = match.group(1)
            continue

        match = _PROB_VERDICT.match(line)
        if match:
            report.prob_verdict = match.group(1)
            continue

        # Component verdicts are only meaningful inside the static-check
        # section, which is the one place a bare "  name: VERDICT" appears.
        match = _STATIC_COMPONENT.match(line)
        if match and current_proofs is None and current_prob is None:
            report.static_check[match.group(1)] = match.group(2)

    return report
