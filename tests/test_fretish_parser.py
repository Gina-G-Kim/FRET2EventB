"""Tests for the FRETish parser."""

import unittest

from fret2eventb.fretish import (
    Atom,
    BinOp,
    FretishSyntaxError,
    Not,
    Timing,
    parse_fret_export,
    parse_requirement,
)


class ParseShapeTest(unittest.TestCase):
    def test_plain_always(self):
        req = parse_requirement("R1", "TSF shall always satisfy Timer_valid")
        self.assertIsNone(req.scope)
        self.assertIsNone(req.trigger)
        self.assertEqual(req.component, "TSF")
        self.assertIs(req.timing, Timing.ALWAYS)
        self.assertEqual(req.response, Atom("Timer_valid"))

    def test_when_immediately(self):
        req = parse_requirement("R2", "when A TSF shall immediately satisfy B")
        self.assertEqual(req.trigger, Atom("A"))
        self.assertEqual(req.trigger_keyword, "when")
        self.assertIs(req.timing, Timing.IMMEDIATELY)
        self.assertEqual(req.response, Atom("B"))

    def test_mode_scope(self):
        req = parse_requirement("R3", "In operational mode TSF shall never satisfy A")
        self.assertIsNotNone(req.scope)
        self.assertEqual(req.scope.mode, "operational")
        self.assertIs(req.timing, Timing.NEVER)

    def test_scope_and_condition(self):
        req = parse_requirement(
            "R4", "In maintenance mode when !A | B TSF shall immediately satisfy C"
        )
        self.assertEqual(req.scope.mode, "maintenance")
        self.assertEqual(req.trigger, BinOp("|", Not(Atom("A")), Atom("B")))
        self.assertEqual(req.response, Atom("C"))

    def test_upon_eventually(self):
        req = parse_requirement("R5", "upon (A & B) TSF shall eventually satisfy C")
        self.assertEqual(req.trigger_keyword, "upon")
        self.assertIs(req.timing, Timing.EVENTUALLY)


class ParseExpressionTest(unittest.TestCase):
    def parse_response(self, text):
        return parse_requirement("R", f"TSF shall always satisfy {text}").response

    def test_not_binds_tighter_than_or(self):
        self.assertEqual(
            self.parse_response("!A | B"), BinOp("|", Not(Atom("A")), Atom("B"))
        )

    def test_and_binds_tighter_than_or(self):
        self.assertEqual(
            self.parse_response("A | B & C"),
            BinOp("|", Atom("A"), BinOp("&", Atom("B"), Atom("C"))),
        )

    def test_or_binds_tighter_than_implication(self):
        self.assertEqual(
            self.parse_response("A | B -> C"),
            BinOp("->", BinOp("|", Atom("A"), Atom("B")), Atom("C")),
        )

    def test_implication_is_right_associative(self):
        self.assertEqual(
            self.parse_response("A -> B -> C"),
            BinOp("->", Atom("A"), BinOp("->", Atom("B"), Atom("C"))),
        )

    def test_equivalence_is_lowest(self):
        self.assertEqual(
            self.parse_response("A -> B <-> C"),
            BinOp("<->", BinOp("->", Atom("A"), Atom("B")), Atom("C")),
        )

    def test_parentheses_override_precedence(self):
        self.assertEqual(
            self.parse_response("(A | B) & C"),
            BinOp("&", BinOp("|", Atom("A"), Atom("B")), Atom("C")),
        )

    def test_atoms_are_collected_in_order_without_duplicates(self):
        expr = self.parse_response("A & (B | A)")
        self.assertEqual(expr.atoms(), ["A", "B"])


class ParseErrorTest(unittest.TestCase):
    def assert_rejected(self, text):
        with self.assertRaises(FretishSyntaxError):
            parse_requirement("R", text)

    def test_missing_shall(self):
        self.assert_rejected("TSF always satisfy A")

    def test_unknown_timing(self):
        self.assert_rejected("TSF shall sometimes satisfy A")

    def test_missing_satisfy(self):
        self.assert_rejected("TSF shall always A")

    def test_unsupported_scope(self):
        self.assert_rejected("Before startup TSF shall always satisfy A")

    def test_unbalanced_parenthesis(self):
        self.assert_rejected("TSF shall always satisfy (A & B")

    def test_condition_without_keyword(self):
        self.assert_rejected("A & B TSF shall always satisfy C")

    def test_unknown_character(self):
        self.assert_rejected("TSF shall always satisfy A + B")

    def test_empty_response(self):
        self.assert_rejected("TSF shall always satisfy")


class ParseExportTest(unittest.TestCase):
    def test_reads_fret_export_shape(self):
        document = {
            "requirements": [
                {
                    "reqid": "FAU_ARP.1.1",
                    "parent_reqid": "",
                    "project": "CC2FRET",
                    "rationale": "원문",
                    "fulltext": "when A TSF shall immediately satisfy B",
                    "status": "",
                }
            ],
            "variables": [],
        }
        parsed = parse_fret_export(document)
        self.assertEqual(len(parsed.requirements), 1)
        self.assertEqual(parsed.requirements[0].rationale, "원문")
        self.assertEqual(parsed.signals, ["A", "B"])

    def test_rejects_missing_fulltext(self):
        with self.assertRaises(FretishSyntaxError):
            parse_fret_export({"requirements": [{"reqid": "R", "fulltext": "  "}]})

    def test_rejects_duplicate_reqid(self):
        entry = {"reqid": "R", "fulltext": "TSF shall always satisfy A"}
        with self.assertRaises(FretishSyntaxError):
            parse_fret_export({"requirements": [entry, dict(entry)]})


if __name__ == "__main__":
    unittest.main()
