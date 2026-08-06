"""Tests for the FRETish-to-Event-B encoding."""

import unittest

from fret2eventb.eventb.translator import (
    TranslationError,
    TriggerSemantics,
    sanitise_label,
    translate,
)
from fret2eventb.fretish import parse_fret_export


def build(*fulltexts, **kwargs):
    document = {
        "requirements": [
            {"reqid": f"R{i}", "fulltext": text} for i, text in enumerate(fulltexts, 1)
        ]
    }
    return translate(parse_fret_export(document), **kwargs)


def invariant(result, label):
    machine = result.project.machines[0]
    return next(inv.predicate for inv in machine.invariants if inv.label == label)


def guard(result, label):
    step = next(e for e in result.project.machines[0].events if e.label == "step")
    return next(g.predicate for g in step.guards if g.label == label)


def action(result, event_label, action_label):
    event = next(e for e in result.project.machines[0].events if e.label == event_label)
    return next(a.assignment for a in event.actions if a.label == action_label)


def variables(result):
    return [v.identifier for v in result.project.machines[0].variables]


class LabelTest(unittest.TestCase):
    def test_cc_element_ids_become_identifiers(self):
        self.assertEqual(sanitise_label("FPT_RCV.2.1[a]"), "FPT_RCV_2_1_a")
        self.assertEqual(sanitise_label("FIA_USB.1(3).2"), "FIA_USB_1_3_2")

    def test_colliding_labels_are_made_unique(self):
        document = {
            "requirements": [
                {"reqid": "A.1", "fulltext": "TSF shall always satisfy X"},
                {"reqid": "A-1", "fulltext": "TSF shall always satisfy Y"},
            ]
        }
        result = translate(parse_fret_export(document))
        labels = sorted(t.label for t in result.traces)
        self.assertEqual(labels, ["A_1", "A_1_2"])


class SafetyEncodingTest(unittest.TestCase):
    def test_always_without_condition_is_the_bare_response(self):
        result = build("TSF shall always satisfy A")
        self.assertEqual(invariant(result, "req_R1"), "A = TRUE")

    def test_never_negates_the_response(self):
        result = build("TSF shall never satisfy A")
        self.assertEqual(invariant(result, "req_R1"), "¬(A = TRUE)")

    def test_mode_scope_becomes_an_antecedent(self):
        result = build("In operational mode TSF shall never satisfy A")
        self.assertEqual(
            invariant(result, "req_R1"), "(mode = operational ⇒ ¬(A = TRUE))"
        )

    def test_immediately_with_condition_is_an_implication(self):
        result = build("when A TSF shall immediately satisfy B")
        self.assertEqual(invariant(result, "req_R1"), "(A = TRUE ⇒ B = TRUE)")

    def test_guard_restates_the_invariant_over_parameters(self):
        result = build("when A TSF shall immediately satisfy B")
        self.assertEqual(guard(result, "req_R1"), "(p_A = TRUE ⇒ p_B = TRUE)")

    def test_connectives_render_as_eventb_operators(self):
        result = build("TSF shall always satisfy (A & !B) -> (C | D)")
        self.assertEqual(
            invariant(result, "req_R1"),
            "((A = TRUE ∧ ¬(B = TRUE)) ⇒ (C = TRUE ∨ D = TRUE))",
        )


class LatchEncodingTest(unittest.TestCase):
    def setUp(self):
        self.result = build("In operational mode when A TSF shall always satisfy B")

    def test_a_latch_variable_is_introduced(self):
        self.assertIn("latch_R1", variables(self.result))

    def test_invariant_is_guarded_by_the_latch_not_the_condition(self):
        predicate = invariant(self.result, "req_R1")
        self.assertEqual(
            predicate, "((mode = operational ∧ latch_R1 = TRUE) ⇒ B = TRUE)"
        )

    def test_latch_absorbs_a_trigger_firing_on_the_same_step(self):
        self.assertEqual(
            guard(self.result, "req_R1"),
            "((p_mode = operational ∧ (latch_R1 = TRUE ∨ p_A = TRUE)) ⇒ p_B = TRUE)",
        )

    def test_latch_is_set_by_the_trigger_and_cleared_on_leaving_scope(self):
        self.assertEqual(
            action(self.result, "step", "act_latch_R1"),
            "latch_R1 ≔ bool(((latch_R1 = TRUE ∨ p_A = TRUE) ∧ p_mode = operational))",
        )

    def test_latch_starts_clear(self):
        self.assertEqual(action(self.result, "INITIALISATION", "act_latches"),
                         "latch_R1 ≔ FALSE")


class LivenessEncodingTest(unittest.TestCase):
    def setUp(self):
        self.result = build("upon A TSF shall eventually satisfy B")

    def test_no_invariant_is_generated(self):
        labels = [inv.label for inv in self.result.project.machines[0].invariants]
        self.assertNotIn("req_R1", labels)

    def test_no_guard_is_generated(self):
        step = next(e for e in self.result.project.machines[0].events if e.label == "step")
        self.assertNotIn("req_R1", [g.label for g in step.guards])

    def test_an_obligation_flag_tracks_the_outstanding_response(self):
        self.assertIn("pend_R1", variables(self.result))
        self.assertEqual(
            action(self.result, "step", "act_pend_R1"),
            "pend_R1 ≔ bool(((pend_R1 = TRUE ∨ p_A = TRUE) ∧ ¬(p_B = TRUE)))",
        )

    def test_the_requirement_is_exported_as_ltl(self):
        self.assertEqual(
            self.result.ltl_properties, [("R1", "G({A = TRUE} => F({B = TRUE}))")]
        )

    def test_liveness_is_counted_separately(self):
        self.assertEqual(self.result.liveness_count, 1)
        self.assertEqual(self.result.safety_count, 0)


class TriggerSemanticsTest(unittest.TestCase):
    def test_holding_ignores_the_previous_state(self):
        result = build("when A TSF shall immediately satisfy B")
        self.assertNotIn("pre_A", variables(result))

    def test_edge_requires_the_condition_to_have_just_become_true(self):
        result = build(
            "when A TSF shall immediately satisfy B",
            trigger_semantics=TriggerSemantics.EDGE,
        )
        self.assertIn("pre_A", variables(result))
        self.assertEqual(
            invariant(result, "req_R1"),
            "((A = TRUE ∧ ¬(pre_A = TRUE)) ⇒ B = TRUE)",
        )

    def test_edge_guard_reads_the_current_state_as_the_previous_one(self):
        result = build(
            "when A TSF shall immediately satisfy B",
            trigger_semantics=TriggerSemantics.EDGE,
        )
        self.assertEqual(
            guard(result, "req_R1"),
            "((p_A = TRUE ∧ ¬(A = TRUE)) ⇒ p_B = TRUE)",
        )

    def test_edge_previous_values_are_retained_each_step(self):
        result = build(
            "when A TSF shall immediately satisfy B",
            trigger_semantics=TriggerSemantics.EDGE,
        )
        self.assertEqual(action(result, "step", "act_previous"), "pre_A ≔ A")


class InitialisationTest(unittest.TestCase):
    def test_nondeterministic_initialisation_states_the_requirements(self):
        result = build("TSF shall always satisfy A")
        assignment = action(result, "INITIALISATION", "act_state")
        self.assertIn(":∣", assignment)
        self.assertIn("A' = TRUE", assignment)
        self.assertEqual(result.initialisation, "nondeterministic")

    def test_witness_initialisation_assigns_a_concrete_state(self):
        result = build(
            "TSF shall always satisfy A",
            "TSF shall never satisfy B",
            initial_state={"A": True, "B": False},
        )
        self.assertEqual(
            action(result, "INITIALISATION", "act_state"), "A, B ≔ TRUE, FALSE"
        )
        self.assertEqual(result.initialisation, "witness")

    def test_witness_defaults_unlisted_signals_to_false(self):
        result = build(
            "TSF shall always satisfy A",
            "when B TSF shall immediately satisfy C",
            initial_state={"A": True},
        )
        self.assertEqual(
            action(result, "INITIALISATION", "act_state"),
            "A, B, C ≔ TRUE, FALSE, FALSE",
        )


class ModeTest(unittest.TestCase):
    def test_modes_become_a_partitioned_carrier_set(self):
        result = build(
            "In operational mode TSF shall always satisfy A",
            "In maintenance mode TSF shall never satisfy A",
        )
        context = result.project.contexts[0]
        self.assertEqual([c.identifier for c in context.constants],
                         ["maintenance", "operational"])
        self.assertEqual(
            context.axioms[0].predicate,
            "partition(MODE, {maintenance}, {operational})",
        )

    def test_no_context_when_no_requirement_names_a_mode(self):
        result = build("TSF shall always satisfy A")
        self.assertEqual(result.project.contexts, [])
        self.assertNotIn("mode", variables(result))


class ValidationTest(unittest.TestCase):
    def test_reserved_identifiers_are_rejected(self):
        with self.assertRaises(TranslationError):
            build("TSF shall always satisfy card")


class TypingTest(unittest.TestCase):
    def test_every_variable_is_typed(self):
        result = build(
            "In operational mode when A TSF shall always satisfy B",
            "upon C TSF shall eventually satisfy D",
        )
        machine = result.project.machines[0]
        typed = {
            inv.label[len("typ_"):]
            for inv in machine.invariants
            if inv.label.startswith("typ_")
        }
        self.assertEqual(typed, set(variables(result)))

    def test_every_parameter_has_a_typing_guard(self):
        result = build("when A TSF shall immediately satisfy B")
        step = next(e for e in result.project.machines[0].events if e.label == "step")
        typed = {
            g.label[len("grd_typ_"):]
            for g in step.guards
            if g.label.startswith("grd_typ_")
        }
        self.assertEqual(typed, {p.identifier for p in step.parameters})


if __name__ == "__main__":
    unittest.main()
