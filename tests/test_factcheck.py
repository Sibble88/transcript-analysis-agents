"""
test_factcheck.py: offline tests for transcript_agents.agents.factcheck (labels, validation, batching, and fail-safes).
No API calls, no real key, nothing outside a temp folder.

Run:  python -m unittest tests.test_factcheck -v
"""

import os

os.environ["ANTHROPIC_API_KEY"] = "test-key-not-real"  # must come before the project imports

import json
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repo root, where data/ lives

import transcript_agents.agents.factcheck as fa  # noqa: E402
from transcript_agents.infra.data_io import load_documents, load_fuel_fixture  # noqa: E402
from transcript_agents.verify.fact_sheet import compute_facts  # noqa: E402

N = types.SimpleNamespace
OPINIONS = {7, 10, 15}  # 16 claims: 3 opinions (labeled by code) and 13 checkable ones (3 batches of 5, 5, 3)


def reply(text, stop="end_turn"):
    return N(content=[N(type="text", text=text)], stop_reason=stop)


def listed(prompt):
    return [int(x) for x in re.findall(r"^\[(\d+)\]", prompt, flags=re.M)]


def verdicts(indexes, override=None):
    out = [{"index": i, "label": "UNVERIFIABLE", "sources": [], "explanation": "No data."} for i in indexes]
    for r in out:
        r.update((override or {}).get(r["index"], {}))
    return out


class FactCheckTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        shutil.copytree(os.path.join(ROOT, "data"), os.path.join(self.tmp, "data"))
        os.chdir(self.tmp)
        self.rows = load_fuel_fixture()
        self.note = load_documents("internal")[0]
        self.facts = compute_facts(self.rows)
        self.claims = [{"claim": f"claim {i}", "quote": "Prices doubled 40 percent", "claim_type": "opinion" if i in OPINIONS else "numeric"}
                       for i in range(16)]

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmp)

    def check(self, results, expected):
        return fa.validate_results(results, set(expected), self.facts, self.note, self.claims)

    def run_with(self, fake):
        with mock.patch.object(fa, "call_model", fake):
            return fa.run_factcheck(self.claims, self.rows, self.note, "FIXTURE")

    # ---------- validation ----------
    def test_a_good_result_passes(self):
        good = [{"index": 2, "label": "SUPPORTED", "sources": ["fact:change_first_to_peak_pct"],
                 "explanation": "Prices rose 116.7 percent from 2020Q1 to the 2022Q2 peak."}]
        self.assertEqual(self.check(good, [2]), [])

    def test_an_invented_source_is_rejected(self):
        bad = [{"index": 2, "label": "SUPPORTED", "sources": ["fact:made_up"], "explanation": "x"}]
        self.assertTrue(any("does not exist" in p for p in self.check(bad, [2])))

    def test_an_invalid_label_is_rejected(self):
        bad = [{"index": 2, "label": "MAYBE", "sources": [], "explanation": "x"}]
        self.assertTrue(any("invalid label" in p for p in self.check(bad, [2])))

    def test_an_invented_number_is_rejected(self):
        bad = [{"index": 2, "label": "SUPPORTED", "sources": ["fact:change_first_to_peak_pct"], "explanation": "Prices rose 999 percent."}]
        self.assertTrue(any("numbers not backed" in p for p in self.check(bad, [2])))

    def test_a_decline_matches_its_negative_value(self):
        ok = [{"index": 9, "label": "PARTLY_SUPPORTED", "sources": ["fact:change_peak_to_last_pct"], "explanation": "Prices fell 36 percent from 2022Q2 to 2024Q4."}]
        self.assertEqual(self.check(ok, [9]), [])

    def test_quarter_labels_are_not_treated_as_numbers_but_stray_small_numbers_are(self):
        ok = [{"index": 2, "label": "CONTRADICTED", "sources": ["fact:rose_every_quarter.2023"], "explanation": "Prices fell in Q1, Q2 and Q4 of 2023."}]
        self.assertEqual(self.check(ok, [2]), [])
        bad = [{"index": 2, "label": "PARTLY_SUPPORTED", "sources": ["note:3"], "explanation": "The note says it takes 2-4 quarters."}]
        self.assertTrue(any("numbers not backed" in p for p in self.check(bad, [2])))

    def test_contradicted_needs_data_evidence_not_just_the_note(self):
        note_only = [{"index": 2, "label": "CONTRADICTED", "sources": ["note:3"], "explanation": "The note says otherwise."}]
        self.assertTrue(any("needs data evidence" in p for p in self.check(note_only, [2])))
        with_data = [{"index": 2, "label": "CONTRADICTED", "sources": ["fact:rose_every_quarter.2023"], "explanation": "Prices did not rise every quarter."}]
        self.assertEqual(self.check(with_data, [2]), [])

    def test_extra_indexes_are_ignored_but_missing_ones_are_a_problem(self):
        extra = verdicts([2, 7, 10])  # the model added 7 and 10, which were never requested
        self.assertEqual(self.check(extra, [2]), [])
        self.assertTrue(any("missing indexes" in p for p in self.check(verdicts([2]), [2, 3])))

    # ---------- the agent ----------
    def test_opinions_are_labeled_by_code_and_the_rest_are_checked_in_three_batches(self):
        calls = []

        def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
            calls.append(listed(messages[0]["content"]))
            return reply(json.dumps(verdicts(calls[-1])))
        results = self.run_with(fake)
        self.assertEqual(len(results), 16)
        self.assertEqual([len(c) for c in calls], [5, 5, 3])
        for i in OPINIONS:
            self.assertEqual(results[i]["label"], "UNVERIFIABLE")
            self.assertIn("opinion", results[i]["explanation"].lower())
            self.assertNotIn(i, [x for c in calls for x in c])  # the model never saw them

    def test_text_around_the_json_and_extra_items_are_tolerated(self):
        def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
            idx = listed(messages[0]["content"])
            return reply("Here are my labels:\n```json\n" + json.dumps(verdicts(idx + [7, 10])) + "\n```")
        results = self.run_with(fake)
        self.assertFalse(any(r["label"] == "NEEDS_REVIEW" for r in results))

    def test_a_truncated_answer_is_rejected_and_retried(self):
        state = {"n": 0}

        def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
            state["n"] += 1
            if state["n"] == 1:
                return reply('[{"index": 0, "label": "SUP', stop="max_tokens")
            return reply(json.dumps(verdicts(listed(messages[0]["content"]))))
        results = self.run_with(fake)
        self.assertFalse(any(r["label"] == "NEEDS_REVIEW" for r in results))
        self.assertEqual(state["n"], 4)  # 3 batches plus one retry

    def test_a_batch_that_keeps_failing_flags_only_its_own_claims(self):
        def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
            idx = listed(messages[0]["content"])
            return reply("sorry, I cannot do that") if 0 in idx else reply(json.dumps(verdicts(idx)))
        results = self.run_with(fake)
        labels = [r["label"] for r in results]
        self.assertEqual(labels.count("NEEDS_REVIEW"), 5)
        self.assertEqual(labels.count("UNVERIFIABLE"), 11)
        with open("output/factcheck_raw.txt") as f:
            self.assertIn("cannot do that", f.read())

    def test_an_unverifiable_claim_keeps_no_sources(self):
        def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
            idx = listed(messages[0]["content"])
            return reply(json.dumps(verdicts(idx, {6: {"sources": ["note:3"]}})))
        results = self.run_with(fake)
        self.assertEqual(results[6]["label"], "UNVERIFIABLE")
        self.assertEqual(results[6]["sources"], [])
        self.assertEqual(results[6]["evidence"], {})

    def test_evidence_values_come_from_code_not_the_model(self):
        def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
            idx = listed(messages[0]["content"])
            return reply(json.dumps(verdicts(idx, {2: {"label": "SUPPORTED", "sources": ["fact:change_first_to_peak_pct"],
                                                     "explanation": "Prices rose 116.7 percent to the peak."}})))
        results = self.run_with(fake)
        self.assertEqual(results[2]["evidence"], {"change_first_to_peak_pct": self.facts["change_first_to_peak_pct"]})


if __name__ == "__main__":
    unittest.main()
