"""
test_factcheck_band.py: offline tests for how the match band plugs into the fact-check step and the review/output files.
A scripted stand-in replaces the model. No API calls, no real key, nothing outside a temp folder.

Run:  python -m unittest tests.test_factcheck_band -v
"""

import os

os.environ["ANTHROPIC_API_KEY"] = "test-key-not-real"  # must come before the project imports

import csv
import json
import re
import shutil
import tempfile
import types
import unittest
from unittest import mock

import transcript_agents.agents.factcheck as fa  # noqa: E402
from transcript_agents.infra.data_io import load_documents, load_fuel_fixture  # noqa: E402
from transcript_agents.review.approval import review_summary  # noqa: E402
from transcript_agents.review.outputs import write_outputs  # noqa: E402
from transcript_agents.verify import tolerances  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repo root, where data/ lives
N = types.SimpleNamespace
FALL = "Fuel prices have fallen about 40 percent since the 2022 peak"   # fixture fact: -35.9, so gap 4.1 vs tolerance 4.0
FACT = "fact:change_peak_to_last_pct"
OK = "Prices fell 35.9 percent from the peak."


def reply(text, stop="end_turn"):
    return N(content=[N(type="text", text=text)], stop_reason=stop)


def listed(prompt):
    return [int(x) for x in re.findall(r"^\[(\d+)\]", prompt, flags=re.M)]


def answer(indexes, **per_index):
    """A model answer: UNVERIFIABLE for everyone, except the indexes given as index=(label, sources, explanation)."""
    out = []
    for i in indexes:
        label, sources, why = per_index.get(f"i{i}", ("UNVERIFIABLE", [], "No data."))
        out.append({"index": i, "label": label, "sources": sources, "explanation": why})
    return json.dumps(out)


class FactCheckBandTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        shutil.copytree(os.path.join(ROOT, "data"), os.path.join(self.tmp, "data"))
        os.chdir(self.tmp)
        self.rows = load_fuel_fixture()
        self.note = load_documents("internal")[0]
        self.claims = [{"claim": f"claim {i}", "quote": FALL, "claim_type": "trend"} for i in range(3)]

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmp)

    def run_with(self, *replies, claims=None):
        """Feed scripted replies in order; returns (results, prompts_sent). Fails loudly if more calls are made."""
        prompts, it = [], iter(replies)

        def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
            prompts.append(messages[0]["content"])
            return next(it)
        with mock.patch.object(fa, "call_model", fake), mock.patch.object(fa, "audit_log") as audit:
            results = fa.run_factcheck(claims or self.claims, self.rows, self.note, "FIXTURE")
        self.audit = audit
        return results, prompts

    # ---------- the retry flow ----------
    def test_a_hard_mismatch_triggers_one_retry_and_a_fixed_label_is_clean(self):
        wrong = reply(answer([0, 1, 2], i0=("SUPPORTED", [FACT], OK)))
        fixed = reply(answer([0, 1, 2], i0=("PARTLY_SUPPORTED", [FACT], OK)))
        results, prompts = self.run_with(wrong, fixed)
        self.assertEqual(len(prompts), 2)                                   # exactly one retry
        self.assertIn("disagrees with the computed band OUTSIDE", prompts[1])
        self.assertIn("gap 4.1 points, tolerance 4.0", prompts[1])
        self.assertIn("use PARTLY_SUPPORTED unless the claim and the cited fact do not measure the same thing", prompts[1])
        self.assertEqual(results[0]["label"], "PARTLY_SUPPORTED")
        self.assertFalse(results[0]["band_flag"])
        self.assertEqual(results[0]["band"]["band"], "OUTSIDE")
        self.assertEqual(results[0]["rules_version"], tolerances.VERSION)

    def test_a_label_kept_after_the_retry_is_flagged_not_changed_and_the_batch_survives(self):
        wrong = reply(answer([0, 1, 2], i0=("SUPPORTED", [FACT], OK)))
        results, prompts = self.run_with(wrong, wrong)
        self.assertEqual(len(prompts), 2)                                   # still only one retry
        self.assertEqual(results[0]["label"], "SUPPORTED")                  # code never overrides a label
        self.assertTrue(results[0]["band_flag"])
        self.assertEqual(results[0]["band_note"], "label disagrees with the computed band")
        self.assertFalse(any(r["label"] == "NEEDS_REVIEW" for r in results))
        self.assertFalse(results[1]["band_flag"])

    def test_a_soft_mismatch_never_triggers_a_retry(self):
        soft = reply(answer([0, 1, 2], i0=("CONTRADICTED", [FACT], OK)))    # OUTSIDE band, CONTRADICTED label
        results, prompts = self.run_with(soft)
        self.assertEqual(len(prompts), 1)
        self.assertEqual(results[0]["label"], "CONTRADICTED")
        self.assertTrue(results[0]["band_flag"])

    def test_an_ordinary_problem_still_fails_the_batch_after_the_retry(self):
        bad = reply(answer([0, 1, 2], i0=("SUPPORTED", ["fact:made_up"], OK)))
        results, prompts = self.run_with(bad, bad)
        self.assertEqual(len(prompts), 2)
        self.assertTrue(all(r["label"] == "NEEDS_REVIEW" for r in results))
        self.assertFalse(any(r["band_flag"] for r in results))

    def test_a_first_answer_valid_apart_from_the_band_survives_a_broken_retry(self):
        wrong = reply(answer([0, 1, 2], i0=("SUPPORTED", [FACT], OK)))
        results, prompts = self.run_with(wrong, reply("sorry, I cannot do that"))
        self.assertEqual(len(prompts), 2)
        self.assertEqual(results[0]["label"], "SUPPORTED")
        self.assertTrue(results[0]["band_flag"])

    def test_ordinary_problems_and_band_problems_are_both_sent_in_the_retry(self):
        both = reply(json.dumps([
            {"index": 0, "label": "SUPPORTED", "sources": [FACT], "explanation": OK},
            {"index": 1, "label": "SUPPORTED", "sources": ["fact:made_up"], "explanation": OK},
            {"index": 2, "label": "UNVERIFIABLE", "sources": [], "explanation": "No data."}]))
        fixed = reply(answer([0, 1, 2]))
        _, prompts = self.run_with(both, fixed)
        self.assertEqual(len(prompts), 2)
        self.assertIn("does not exist", prompts[1])

    def test_unverifiable_and_opinion_claims_are_never_band_checked(self):
        claims = [{"claim": "c0", "quote": FALL, "claim_type": "trend"}, {"claim": "c1", "quote": FALL, "claim_type": "opinion"}]
        results, prompts = self.run_with(reply(answer([0])), claims=claims)
        self.assertEqual(len(prompts), 1)
        for r in results:
            self.assertEqual(r["band"]["band"], "NOT_APPLICABLE")
            self.assertFalse(r["band_flag"])
        # even with a source cited, an UNVERIFIABLE label is skipped (and its sources are cleared by code)
        results, _ = self.run_with(reply(answer([0, 1, 2], i0=("UNVERIFIABLE", [FACT], "No data."))))
        self.assertEqual(results[0]["band"]["band"], "NOT_APPLICABLE")
        self.assertFalse(results[0]["band_flag"])

    def test_a_consistent_label_makes_no_retry_and_no_flag(self):
        good = reply(answer([0, 1, 2], i0=("PARTLY_SUPPORTED", [FACT], OK)))
        results, prompts = self.run_with(good)
        self.assertEqual(len(prompts), 1)
        self.assertFalse(results[0]["band_flag"])
        self.assertEqual(results[0]["band_note"], "")

    def test_the_model_cannot_set_the_band_fields_itself(self):
        sneaky = json.dumps([{"index": i, "label": "UNVERIFIABLE", "sources": [], "explanation": "No data.",
                              "band_flag": True, "band": {"band": "WITHIN"}, "rules_version": "x"} for i in range(3)])
        results, _ = self.run_with(reply(sneaky))
        for r in results:
            self.assertFalse(r["band_flag"])
            self.assertEqual(r["band"]["band"], "NOT_APPLICABLE")
            self.assertEqual(r["rules_version"], tolerances.VERSION)

    def test_the_audit_event_has_band_counts_and_flags_but_no_text(self):
        self.run_with(reply(answer([0, 1, 2], i0=("SUPPORTED", [FACT], OK))), reply(answer([0, 1, 2], i0=("SUPPORTED", [FACT], OK))))
        event = self.audit.call_args[0][0]
        self.assertEqual(event["event"], "factcheck_batch")
        self.assertEqual(event["band_counts"], {"OUTSIDE": 1, "NOT_APPLICABLE": 2})
        self.assertEqual(event["band_flags"], 1)
        self.assertNotIn("Fuel prices", json.dumps(event))

    def test_the_prompt_sent_to_the_model_is_built_from_the_config(self):
        seen = []

        def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
            seen.append(system)
            return reply(answer(listed(messages[0]["content"])))
        with mock.patch.object(tolerances, "PERCENT", {"abs_points": 7.0, "rel": 0.2}), mock.patch.object(fa, "call_model", fake), \
                mock.patch.object(fa, "audit_log"):
            fa.run_factcheck(self.claims, self.rows, self.note, "FIXTURE")
        self.assertIn("within the greater of 7 percentage points or 20 percent", seen[0])


RESULTS_WITH_BAND = [
    {"index": 0, "label": "SUPPORTED", "sources": [FACT], "explanation": "Matches.", "evidence": {"change_peak_to_last_pct": -35.9},
     "claim": "Prices fell", "quote": "x", "band_flag": True, "band_note": "label disagrees with the computed band", "rules_version": "2026-11-08",
     "band": {"band": "OUTSIDE", "claimed": -40.0, "actual": -35.9, "fact_key": "change_peak_to_last_pct", "tolerance": 4.0,
              "gap": 4.1000000001, "unit": "points", "reason": "r"}},
    {"index": 1, "label": "SUPPORTED", "sources": [], "explanation": "=SUM(1)", "evidence": {}, "claim": "=HYPERLINK(\"x\")", "quote": "x",
     "band_flag": False, "band_note": "", "rules_version": "2026-11-08",
     "band": {"band": "OPPOSITE", "claimed": 40.0, "actual": -35.9, "fact_key": "k", "tolerance": 4.0, "gap": 75.9, "unit": "points", "reason": "r"}},
]
OLD_RESULTS = [  # results saved before the match band existed: no band fields at all
    {"index": 0, "label": "SUPPORTED", "sources": [], "explanation": "Matches.", "evidence": {}, "claim": "Prices fell", "quote": "x"},
    {"index": 1, "label": "PARTLY_SUPPORTED", "sources": [], "explanation": "Part.", "evidence": {}, "claim": "Other", "quote": "x"},
]
CLAIMS = [{"claim": "c", "quote": "q", "line": 6, "speaker": "A", "claim_type": "trend", "numbers": [], "file": "expert_01.md"}] * 2
VALID = {"brief": "A brief [0] [1].", "status": "validated", "problems": [], "tool_calls": []}
APPROVAL = {"approved": True, "reviewer": "Will", "note": "", "override": False, "ts": "2026-11-08T12:00:00"}


class DownstreamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def brief(self):
        with open(f"{self.tmp}/brief.md") as f:
            return f.read()

    def rows(self):
        with open(f"{self.tmp}/results.csv", newline="") as f:
            return list(csv.DictReader(f))

    def test_the_review_screen_lists_band_flagged_claims_with_their_note(self):
        text = review_summary(VALID, RESULTS_WITH_BAND)
        self.assertIn("[0] SUPPORTED: Prices fell (label disagrees with the computed band)", text)
        self.assertNotIn("[1] SUPPORTED", text)

    def test_the_review_screen_works_with_older_results(self):
        text = review_summary(VALID, OLD_RESULTS)
        self.assertIn("[1] PARTLY_SUPPORTED", text)
        self.assertNotIn("[0] SUPPORTED", text)

    def test_outputs_include_the_band_columns(self):
        write_outputs(VALID, CLAIMS, RESULTS_WITH_BAND, APPROVAL, out_dir=self.tmp)
        row = self.rows()[0]
        self.assertEqual((row["match_band"], row["claimed"], row["actual"], row["tolerance"], row["gap"]),
                         ("OUTSIDE", "-40.0", "-35.9", "4.0", "4.1"))  # rounded to 2 decimals, negatives kept as numbers
        self.assertEqual((row["band_flag"], row["rules_version"]), ("True", "2026-11-08"))
        self.assertEqual(self.rows()[1]["band_flag"], "False")
        md = self.brief()
        self.assertIn("| # | Label | Match | Evidence type |", md)
        self.assertIn("outside by 0.1 pts (tolerance 4.0)", md)
        self.assertIn("opposite direction", md)

    def test_outputs_work_with_older_results_and_leave_the_new_cells_empty(self):
        write_outputs(VALID, CLAIMS, OLD_RESULTS, APPROVAL, out_dir=self.tmp)
        for row in self.rows():
            for name in ("match_band", "claimed", "actual", "tolerance", "gap", "band_flag", "rules_version"):
                self.assertEqual(row[name], "")
        self.assertIn("| n/a |", self.brief())

    def test_the_formula_guard_still_applies(self):
        claims = [{**CLAIMS[0], "claim": "=HYPERLINK(\"x\")"}, CLAIMS[1]]
        write_outputs(VALID, claims, RESULTS_WITH_BAND, APPROVAL, out_dir=self.tmp)
        row = self.rows()[0]
        self.assertTrue(row["claim"].startswith("'="))
        self.assertEqual(row["match_band"], "OUTSIDE")


if __name__ == "__main__":
    unittest.main()
