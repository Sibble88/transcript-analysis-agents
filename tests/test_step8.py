"""
test_step8.py: offline tests for approval.py and outputs.py. No API calls, no key needed, nothing outside a temp folder.

Run:  python -m unittest tests.test_step8 -v
"""

import csv
import json
import os
import shutil
import sys
import tempfile
import unittest


from transcript_agents.review.approval import approve_brief, review_summary  # noqa: E402
from transcript_agents.verify.fact_sheet import evidence_type  # noqa: E402
from transcript_agents.review.outputs import write_outputs  # noqa: E402

CLAIMS = [
    {"claim": "Prices doubled", "quote": "Jet fuel prices doubled", "line": 6, "speaker": "Expert A", "claim_type": "trend", "numbers": [], "file": "expert_01.md"},
    {"claim": "=HYPERLINK(\"http://example.com\")", "quote": "q", "line": 8, "speaker": "Expert A", "claim_type": "numeric", "numbers": [], "file": "expert_01.md"},
    {"claim": "Up | down", "quote": "q2", "line": 9, "speaker": "Expert B", "claim_type": "opinion", "numbers": [], "file": "expert_02.md"},
]
RESULTS = [
    {"index": 0, "label": "SUPPORTED", "sources": ["fact:change_first_to_peak_pct"], "explanation": "Matches.", "evidence": {"change_first_to_peak_pct": 116.7}, "claim": "Prices doubled", "quote": "x"},
    {"index": 1, "label": "PARTLY_SUPPORTED", "sources": ["note:3"], "explanation": "-leading text", "evidence": {}, "claim": "c", "quote": "x"},
    {"index": 2, "label": "UNVERIFIABLE", "sources": [], "explanation": "An opinion.", "evidence": {}, "claim": "c", "quote": "x"},
]
VALID = {"brief": "A brief [0] [1] [2].", "status": "validated", "problems": [], "tool_calls": []}
NEEDS = {"brief": "A flawed brief.", "status": "needs_review", "problems": ["numbers not backed"], "tool_calls": []}


def read(path):
    with open(path) as f:
        return f.read()


def read_rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def answers(*given):
    it = iter(given)
    return lambda prompt: next(it)


class ApprovalTests(unittest.TestCase):
    def test_validated_brief_can_be_approved(self):
        a = approve_brief(VALID, RESULTS, input_fn=answers("Will", "y", "looks good"), output_fn=lambda *_: None)
        self.assertTrue(a["approved"])
        self.assertEqual((a["reviewer"], a["note"], a["override"]), ("Will", "looks good", False))

    def test_rejection(self):
        a = approve_brief(VALID, RESULTS, input_fn=answers("Will", "n"), output_fn=lambda *_: None)
        self.assertFalse(a["approved"])

    def test_a_reviewer_name_is_required(self):
        a = approve_brief(VALID, RESULTS, input_fn=answers("  "), output_fn=lambda *_: None)
        self.assertFalse(a["approved"])
        self.assertIn("name", a["reason"])

    def test_empty_brief_cannot_be_approved(self):
        a = approve_brief({**VALID, "brief": ""}, RESULTS, input_fn=answers("Will", "y"), output_fn=lambda *_: None)
        self.assertFalse(a["approved"])

    def test_failed_validation_is_rejected_by_default(self):
        a = approve_brief(NEEDS, RESULTS, input_fn=answers("Will", ""), output_fn=lambda *_: None)
        self.assertFalse(a["approved"])

    def test_override_needs_a_written_reason(self):
        a = approve_brief(NEEDS, RESULTS, input_fn=answers("Will", "override", ""), output_fn=lambda *_: None)
        self.assertFalse(a["approved"])
        self.assertIn("reason", a["reason"])

    def test_override_with_a_reason_is_recorded_as_an_override(self):
        a = approve_brief(NEEDS, RESULTS, input_fn=answers("Will", "override", "checked the numbers by hand"), output_fn=lambda *_: None)
        self.assertTrue(a["approved"] and a["override"])
        self.assertEqual(a["status_at_decision"], "needs_review")

    def test_the_review_screen_lists_claims_worth_a_closer_look(self):
        shown = []
        approve_brief(VALID, RESULTS, input_fn=answers("Will", "n"), output_fn=shown.append)
        self.assertIn("[1] PARTLY_SUPPORTED", shown[0])
        self.assertNotIn("[0] SUPPORTED", shown[0])


class EvidenceTypeTests(unittest.TestCase):
    def test_evidence_types(self):
        self.assertEqual(evidence_type(["fact:peak.value"]), "data")
        self.assertEqual(evidence_type(["note:4"]), "internal note")
        self.assertEqual(evidence_type(["fact:peak.value", "note:4"]), "data and internal note")
        self.assertEqual(evidence_type([]), "none")

    def test_the_review_screen_shows_why_the_first_draft_was_regenerated(self):
        text = review_summary({**VALID, "retry_reasons": ["numbers not backed: ['212.4']"]}, RESULTS)
        self.assertIn("regenerated", text)
        self.assertIn("212.4", text)


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def approval(self, **kw):
        return {"approved": True, "reviewer": "Will", "note": "", "override": False, "ts": "2026-11-06T12:00:00", **kw}

    def test_nothing_is_written_without_approval(self):
        written = write_outputs(VALID, CLAIMS, RESULTS, {"approved": False}, out_dir=self.tmp)
        self.assertEqual(written, [])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_approved_outputs_are_written(self):
        written = write_outputs(VALID, CLAIMS, RESULTS, self.approval(note="ok"), out_dir=self.tmp)
        self.assertEqual(len(written), 3)
        md = read(f"{self.tmp}/brief.md")
        self.assertIn("**Approved by:** Will", md)
        self.assertIn("A brief [0] [1] [2].", md)
        rows = read_rows(f"{self.tmp}/results.csv")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["label"], "SUPPORTED")
        self.assertEqual([r["evidence_type"] for r in rows], ["data", "internal note", "none"])
        self.assertEqual(json.loads(rows[0]["evidence"]), {"change_first_to_peak_pct": 116.7})
        self.assertEqual(json.loads(read(f"{self.tmp}/approval.json"))["reviewer"], "Will")

    def test_spreadsheet_formulas_are_neutralized(self):
        write_outputs(VALID, CLAIMS, RESULTS, self.approval(), out_dir=self.tmp)
        rows = read_rows(f"{self.tmp}/results.csv")
        self.assertTrue(rows[1]["claim"].startswith("'="))        # a claim starting with = is shown as text
        self.assertTrue(rows[1]["explanation"].startswith("'-"))   # and so is one starting with -

    def test_pipes_do_not_break_the_markdown_table(self):
        write_outputs(VALID, CLAIMS, RESULTS, self.approval(), out_dir=self.tmp)
        self.assertIn("Up \\| down", read(f"{self.tmp}/brief.md"))

    def test_override_is_visible_in_the_brief(self):
        write_outputs(NEEDS, CLAIMS, RESULTS, self.approval(override=True, note="checked by hand"), out_dir=self.tmp)
        self.assertIn("(human override)", read(f"{self.tmp}/brief.md"))

    def test_misaligned_claims_and_results_raise_an_error(self):
        with self.assertRaises(ValueError):
            write_outputs(VALID, CLAIMS[:2], RESULTS, self.approval(), out_dir=self.tmp)


if __name__ == "__main__":
    unittest.main()