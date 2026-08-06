"""Tests for the consistency pre-check, the Rodin writer and the log parser."""

import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from fret2eventb.analysis import rodin_log, satcheck
from fret2eventb.analysis.satcheck import SatStatus
from fret2eventb.eventb import rodin_writer, translate
from fret2eventb.fretish import parse_fret_export


def requirement_set(*fulltexts):
    return parse_fret_export(
        {
            "requirements": [
                {"reqid": f"R{i}", "fulltext": text}
                for i, text in enumerate(fulltexts, 1)
            ]
        }
    )


class ConsistencyCheckTest(unittest.TestCase):
    def test_a_consistent_set_yields_a_witness(self):
        report = satcheck.check(
            requirement_set(
                "TSF shall always satisfy A",
                "when A TSF shall immediately satisfy B",
            )
        )
        self.assertIs(report.status, SatStatus.SATISFIABLE)
        witness = report.results[0].witness
        self.assertTrue(witness["A"])
        self.assertTrue(witness["B"])

    def test_directly_contradictory_requirements_are_unsatisfiable(self):
        report = satcheck.check(
            requirement_set(
                "TSF shall always satisfy A",
                "TSF shall never satisfy A",
            )
        )
        self.assertIs(report.status, SatStatus.UNSATISFIABLE)

    def test_contradiction_through_a_chain_is_unsatisfiable(self):
        report = satcheck.check(
            requirement_set(
                "TSF shall always satisfy A",
                "when A TSF shall immediately satisfy B",
                "when B TSF shall immediately satisfy !C",
                "TSF shall always satisfy C",
            )
        )
        self.assertIs(report.status, SatStatus.UNSATISFIABLE)

    def test_modes_are_checked_separately(self):
        # Contradictory only if the two scopes were folded into one query.
        report = satcheck.check(
            requirement_set(
                "In operational mode TSF shall always satisfy A",
                "In maintenance mode TSF shall never satisfy A",
            )
        )
        self.assertIs(report.status, SatStatus.SATISFIABLE)
        self.assertEqual({r.mode for r in report.results}, {"operational", "maintenance"})

    def test_liveness_does_not_constrain_the_initial_state(self):
        report = satcheck.check(
            requirement_set(
                "TSF shall never satisfy A",
                "upon B TSF shall eventually satisfy A",
            )
        )
        self.assertIs(report.status, SatStatus.SATISFIABLE)
        self.assertEqual(report.skipped_liveness, ["R2"])

    def test_a_witness_really_satisfies_every_constraint(self):
        requirements = requirement_set(
            "TSF shall always satisfy (A | B)",
            "TSF shall never satisfy A",
            "when B TSF shall immediately satisfy (C & !D)",
        )
        report = satcheck.check(requirements)
        witness = report.results[0].witness
        for req in requirements.requirements:
            constraint = satcheck._state_constraint(req)
            self.assertIsNot(
                satcheck._evaluate(constraint, witness),
                False,
                msg=f"{req.reqid} is violated by the witness",
            )


class RodinWriterTest(unittest.TestCase):
    def setUp(self):
        self.result = translate(
            requirement_set(
                "In operational mode when A TSF shall always satisfy B",
                "upon C TSF shall eventually satisfy D",
            )
        )

    def test_machine_xml_is_well_formed_and_uses_rodin_element_names(self):
        xml = rodin_writer.render_machine(self.result.project.machines[0])
        root = ET.fromstring(xml)
        self.assertEqual(root.tag, "org.eventb.core.machineFile")
        self.assertEqual(root.get("org.eventb.core.configuration"), "org.eventb.core.fwd")
        self.assertEqual(root.get("version"), rodin_writer.MACHINE_FILE_VERSION)
        self.assertTrue(root.findall("org.eventb.core.variable"))
        self.assertTrue(root.findall("org.eventb.core.invariant"))
        events = root.findall("org.eventb.core.event")
        self.assertEqual(
            [e.get("org.eventb.core.label") for e in events], ["INITIALISATION", "step"]
        )

    def test_element_names_are_unique_among_siblings(self):
        xml = rodin_writer.render_machine(self.result.project.machines[0])
        root = ET.fromstring(xml)

        def check(parent):
            names = [child.get("name") for child in parent]
            self.assertEqual(len(names), len(set(names)), "duplicate sibling name")
            for child in parent:
                check(child)

        check(root)

    def test_context_xml_declares_the_carrier_set_and_axiom(self):
        xml = rodin_writer.render_context(self.result.project.contexts[0])
        root = ET.fromstring(xml)
        self.assertEqual(root.tag, "org.eventb.core.contextFile")
        self.assertEqual(
            [s.get("org.eventb.core.identifier")
             for s in root.findall("org.eventb.core.carrierSet")],
            ["MODE"],
        )
        self.assertTrue(root.findall("org.eventb.core.axiom"))

    def test_project_descriptor_declares_the_rodin_nature(self):
        descriptor = rodin_writer.render_project_descriptor("Demo")
        root = ET.fromstring(descriptor)
        self.assertEqual(root.findtext("name"), "Demo")
        self.assertEqual(
            [n.text for n in root.iter("nature")], ["org.rodinp.core.rodinnature"]
        )

    def test_archive_holds_exactly_one_project_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp)
            project_dir = rodin_writer.write_project(self.result.project, destination)
            archive = rodin_writer.zip_project(project_dir, destination / "model.zip")
            with zipfile.ZipFile(archive) as handle:
                names = handle.namelist()
            roots = {name.split("/", 1)[0] for name in names}
            self.assertEqual(roots, {self.result.project.name})
            self.assertIn(f"{self.result.project.name}/.project", names)
            self.assertIn(f"{self.result.project.name}/mch_requirements.bum", names)
            self.assertIn(f"{self.result.project.name}/ctx_modes.buc", names)


SAMPLE_LOG = """\
=== Step 3: Running Rodin headless builder ===
Importing: CC2FRET_EventB
Building workspace...
Build complete.

=== Static check results ===
  mch_requirements: OK
  ctx_modes: OK
Static check: ALL COMPONENTS ACCURATE

=== Auto-prove: mch_requirements ===
  Total POs: 134, undischarged: 0
  Discharged: 134/134
=== Auto-prove: ctx_modes ===
  Total POs: 0, undischarged: 0
  Discharged: 0/0

Auto-prover: ALL PROOF OBLIGATIONS DISCHARGED

=== ProB: mch_requirements ===
  CBC invariant checking...
  Invariant CBC: NO_VIOLATION_FOUND
  CBC deadlock checking...
  Deadlock CBC: INTERRUPTED
  CBC assertion checking...
  Assertion CBC: NO_COUNTER_EXAMPLE_EXISTS

ProB validation: ALL CHECKS PASSED
"""


class RodinLogTest(unittest.TestCase):
    def setUp(self):
        self.report = rodin_log.parse_log(SAMPLE_LOG, mode="validate", exit_code=0)

    def test_static_check_verdicts_are_read_per_component(self):
        self.assertEqual(
            self.report.static_check, {"mch_requirements": "OK", "ctx_modes": "OK"}
        )
        self.assertTrue(self.report.static_ok)

    def test_proof_obligation_totals_are_summed(self):
        self.assertEqual(self.report.total_pos, 134)
        self.assertEqual(self.report.discharged_pos, 134)
        self.assertEqual(self.report.undischarged_pos, 0)

    def test_prob_verdicts_are_read_per_check(self):
        self.assertEqual(
            self.report.prob_checks["mch_requirements"],
            {
                "invariant": "NO_VIOLATION_FOUND",
                "deadlock": "INTERRUPTED",
                "assertion": "NO_COUNTER_EXAMPLE_EXISTS",
            },
        )

    def test_an_exhausted_search_is_inconclusive_not_a_failure(self):
        self.assertEqual(self.report.prob_inconclusive, ["mch_requirements/deadlock"])
        self.assertTrue(self.report.prob_ok)
        self.assertEqual(self.report.failures, [])
        self.assertTrue(self.report.passed)

    def test_a_violation_fails_the_run(self):
        failing = rodin_log.parse_log(
            SAMPLE_LOG.replace("Invariant CBC: NO_VIOLATION_FOUND",
                               "Invariant CBC: VIOLATION_FOUND"),
            mode="validate",
        )
        self.assertFalse(failing.prob_ok)
        self.assertFalse(failing.passed)
        self.assertIn("ProB found a violation in mch_requirements/invariant",
                      failing.failures)

    def test_static_check_errors_fail_the_run(self):
        failing = rodin_log.parse_log(
            SAMPLE_LOG.replace("  mch_requirements: OK",
                               "  mch_requirements: STATIC CHECK ERRORS (at req_X)"),
            mode="build",
        )
        self.assertFalse(failing.static_ok)
        self.assertFalse(failing.passed)

    def test_undischarged_obligations_fail_the_run(self):
        failing = rodin_log.parse_log(
            SAMPLE_LOG.replace("  Discharged: 134/134", "  Discharged: 132/134"),
            mode="autoprove",
        )
        self.assertEqual(failing.undischarged_pos, 2)
        self.assertFalse(failing.passed)
        self.assertIn("2 undischarged proof obligation(s)", failing.failures)

    def test_a_crashed_tool_is_a_failure_even_when_the_finished_checks_were_clean(self):
        # Observed for real: ProB's constraint-based deadlock check crashed
        # probcli on a large model, so the remaining checks never ran. The
        # completed checks were clean, which must not read as a pass.
        crashed = rodin_log.parse_log(
            SAMPLE_LOG.replace(
                "  Deadlock CBC: INTERRUPTED\n"
                "  CBC assertion checking...\n"
                "  Assertion CBC: NO_COUNTER_EXAMPLE_EXISTS\n\n"
                "ProB validation: ALL CHECKS PASSED",
                "  ProB error on mch_requirements: probcli is currently shutting down\n\n"
                "ProB validation: FAILURES DETECTED",
            ),
            mode="validate",
            exit_code=1,
        )
        self.assertEqual(
            crashed.tool_errors,
            ["ProB error on mch_requirements: probcli is currently shutting down"],
        )
        self.assertTrue(crashed.prob_ok)  # nothing that ran found a violation
        self.assertFalse(crashed.passed)
        self.assertIn("rodin-headless exited with code 1", crashed.failures)

    def test_a_nonzero_exit_code_fails_the_run(self):
        failing = rodin_log.parse_log(SAMPLE_LOG, mode="validate", exit_code=1)
        self.assertFalse(failing.passed)

    def test_a_truncated_log_is_a_failure_not_a_pass(self):
        truncated = rodin_log.parse_log("Building workspace...\n", mode="build")
        self.assertFalse(truncated.passed)
        self.assertIn("no static check results in the log", truncated.failures)


if __name__ == "__main__":
    unittest.main()
