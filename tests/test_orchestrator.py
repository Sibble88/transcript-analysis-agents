"""
test_orchestrator.py: offline tests for transcript_agents.pipeline and transcript_agents.agents.orchestrator.

These tests make NO API calls and cost nothing:
  - a fake key is set BEFORE the project imports anything, so a real key is never loaded and an
    accidental real call would fail instead of spending credits
  - the model is replaced by a scripted stand-in
  - everything runs in a temporary folder, so your real output/ files and audit log are never touched

Run:  python -m unittest tests.test_orchestrator -v
"""

import os

os.environ["ANTHROPIC_API_KEY"] = "test-key-not-real"  # must come before the project imports

import json
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repo root, where data/ lives

from transcript_agents.agents import orchestrator as orchestrator_agent  # noqa: E402
from transcript_agents import pipeline as pipeline  # noqa: E402
from transcript_agents.infra.data_io import load_fuel_fixture  # noqa: E402

N = types.SimpleNamespace

CLAIMS = [  # (file, line, quote, type): every quote is word for word in the fictional transcripts
    ("expert_01_revenue_manager.md", 4, "For us it ran about 25 to 30 percent of operating costs", "numeric"),
    ("expert_01_revenue_manager.md", 6, "Roughly half in the first quarter, and more over time.", "numeric"),
    ("expert_01_revenue_manager.md", 6, "Jet fuel prices doubled between 2020 and 2022", "trend"),
    ("expert_01_revenue_manager.md", 6, "we did not get half of that back in fares until the following summer", "numeric"),
    ("expert_01_revenue_manager.md", 8, "Summer demand runs about 15 percent above the annual average", "numeric"),
    ("expert_01_revenue_manager.md", 8, "we raise peak week fares by around 12 percent", "numeric"),
    ("expert_01_revenue_manager.md", 8, "January and February are the weakest months.", "trend"),
    ("expert_01_revenue_manager.md", 10, "People assume it is instant. It is not.", "opinion"),
    ("expert_02_fuel_hedging.md", 4, "We hedged about 40 percent of expected fuel burn twelve months out", "numeric"),
    ("expert_02_fuel_hedging.md", 6, "Fuel prices have fallen about 40 percent since the 2022 peak", "trend"),
    ("expert_02_fuel_hedging.md", 6, "that has helped margins more than any pricing action", "opinion"),
    ("expert_02_fuel_hedging.md", 8, "In 2023 prices rose every quarter", "trend"),
]
LABELS = {2: ("SUPPORTED", {"change_first_to_peak_pct": 116.7}), 4: ("SUPPORTED", {}), 5: ("SUPPORTED", {}),
          9: ("PARTLY_SUPPORTED", {"change_peak_to_last_pct": -35.9}), 11: ("CONTRADICTED", {"rose_every_quarter.2023": False})}
# 12 claims: 3 SUPPORTED, 1 PARTLY_SUPPORTED, 1 CONTRADICTED, 7 UNVERIFIABLE

BRIEF = ('Of 12 claims, 7 could not be verified, 3 are supported and 1 is contradicted. '
         'Price data supports that prices rose 116.7 percent to the 2022 peak [2], and the seasonality claims fit the internal note [4, 5]. '
         'Prices fell 35.9 percent from the peak, short of the "fallen about 40 percent" claim [9], and 2023 prices did not rise every quarter [11].')


def save(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f)


def tool_msg(*names):
    return N(stop_reason="tool_use", content=[N(type="tool_use", id=f"t{i}", name=n, input={}) for i, n in enumerate(names)])


def final(text):
    return N(stop_reason="end_turn", content=[N(type="text", text=text)])


def brief_json(text=BRIEF):
    return final(json.dumps({"brief": text}))


def scripted(*steps):
    """A stand-in for call_model that returns the given messages in order, and records what it was sent."""
    it = iter(steps)
    sent = []

    def fake(messages, system=None, tools=None, max_tokens=1000, temperature=None):
        sent.append(messages[-1]["content"])
        return next(it)
    return fake, sent


ORDER = [tool_msg("extract_claims"), tool_msg("verify_quotes"), tool_msg("fetch_data"), tool_msg("fact_check")]


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        shutil.copytree(os.path.join(ROOT, "data"), os.path.join(self.tmp, "data"))
        os.chdir(self.tmp)
        os.makedirs("output")
        claims = [{"claim": f"claim {i}", "quote": q, "line": n, "speaker": "E", "claim_type": t, "numbers": [], "file": f}
                  for i, (f, n, q, t) in enumerate(CLAIMS)]
        save("output/claims.json", claims)
        save("output/data.json", {"datasets": [{"series_id": "FIXTURE_JET_FUEL", "start": "2020", "end": "2024", "rows": load_fuel_fixture()}], "note": "n"})
        results = []
        for i, c in enumerate(claims):
            label, evidence = LABELS.get(i, ("UNVERIFIABLE", {}))
            results.append({"index": i, "label": label, "sources": [], "explanation": "e", "evidence": evidence,
                            "claim": c["claim"], "quote": c["quote"]})
        save("output/factcheck.json", results)

        def boom(*a, **k):
            raise AssertionError("a specialist ran even though its result was cached")
        self.patches = [mock.patch.object(pipeline, "extract_claims", boom),
                        mock.patch.object(pipeline, "run_data_agent", boom),
                        mock.patch.object(pipeline, "run_factcheck", boom)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmp)

    def run_with(self, *steps, refresh=False):
        fake, sent = scripted(*steps)
        with mock.patch.object(orchestrator_agent, "call_model", fake):
            return orchestrator_agent.run_orchestrator(pipeline.Pipeline(refresh=refresh)), sent

    def test_happy_path_uses_cache_and_validates(self):
        result, sent = self.run_with(*ORDER, brief_json())
        self.assertEqual(result["status"], "validated")
        self.assertEqual(result["tool_calls"], ["extract_claims", "verify_quotes", "fetch_data", "fact_check"])
        self.assertEqual(len(sent), 5)  # one model call per tool, plus the final brief
        self.assertEqual(result["retry_reasons"], [])

    def test_invented_number_is_rejected_then_fixed(self):
        result, sent = self.run_with(*ORDER, brief_json(BRIEF.replace("116.7", "212.4")), brief_json())
        self.assertEqual(result["status"], "validated")
        self.assertIn("numbers not backed", sent[-1])  # the problem was sent back to the model
        self.assertTrue(any("numbers not backed" in x for x in result["retry_reasons"]))  # and remembered for the reviewer

    def test_wrong_count_is_rejected(self):
        problems = orchestrator_agent.validate_brief(BRIEF.replace("7 could not", "4 could not"), self._loaded())
        self.assertTrue(any("numbers not backed" in x for x in problems))

    def test_failing_twice_becomes_needs_review_and_keeps_the_draft(self):
        bad = brief_json(BRIEF.replace("116.7", "212.4"))
        result, _ = self.run_with(*ORDER, bad, bad)
        self.assertEqual(result["status"], "needs_review")
        self.assertTrue(result["brief"] and result["problems"])

    def test_bad_citation_and_altered_quote_are_caught(self):
        p = self._loaded()
        problems = orchestrator_agent.validate_brief('Prices rose [2] and fell [9] and [99]. An expert said "fuel prices have dropped by forty percent".', p)
        self.assertTrue(any("do not exist" in x for x in problems))
        self.assertTrue(any("quotes that are not exact" in x for x in problems))

    def test_exact_quotes_pass_even_with_a_trailing_period(self):
        p = self._loaded()
        text = 'An expert said "Jet fuel prices doubled between 2020 and 2022" [2], and "that has helped margins more than any pricing action." [10] [4]'
        self.assertEqual(orchestrator_agent.validate_brief(text, p), [])

    def test_out_of_order_tool_call_returns_an_error_and_the_model_recovers(self):
        result, sent = self.run_with(tool_msg("fact_check"), *ORDER, brief_json())
        self.assertIn("call extract_claims first", sent[1][0]["content"])
        self.assertEqual(result["status"], "validated")

    def test_unknown_tool_returns_an_error(self):
        self.assertIn("unknown tool", pipeline.Pipeline().call("delete_everything")["error"])

    def test_a_failing_tool_is_reported_to_the_model_not_raised(self):
        with mock.patch.object(pipeline.Pipeline, "fetch_data", side_effect=RuntimeError("FRED returned HTTP 500")):
            out = pipeline.Pipeline().call("fetch_data")
        self.assertIn("FRED returned HTTP 500", out["error"])

    def test_loop_is_capped(self):
        fake = lambda *a, **k: tool_msg("verify_quotes")
        with mock.patch.object(orchestrator_agent, "call_model", fake):
            result = orchestrator_agent.run_orchestrator(pipeline.Pipeline())
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("step limit", result["problems"][0])
        self.assertEqual(len(result["tool_calls"]), orchestrator_agent.MAX_STEPS)

    def test_refresh_reruns_the_transcript_agent_once_per_transcript(self):
        calls = []
        stub = lambda doc: calls.append(doc["file"]) or [{"claim": "c", "quote": "q", "line": 1, "speaker": "E",
                                                          "claim_type": "numeric", "numbers": [], "file": doc["file"]}]
        with mock.patch.object(pipeline, "extract_claims", stub):
            out = pipeline.Pipeline(refresh=True).call("extract_claims")
        self.assertFalse(out["cached"])
        self.assertEqual(len(calls), 3)

    def test_a_brief_over_the_length_limit_is_rejected(self):
        long_brief = BRIEF + " " + " ".join(f"Point {i} [2]." for i in range(8))
        problems = orchestrator_agent.validate_brief(long_brief, self._loaded())
        self.assertTrue(any("too long" in x for x in problems))
        self.assertEqual(orchestrator_agent.validate_brief(BRIEF, self._loaded()), [])

    def test_a_repeated_tool_call_does_not_run_the_specialist_again(self):
        calls = []
        stub = lambda doc: calls.append(doc["file"]) or [{"claim": "c", "quote": "q", "line": 1, "speaker": "E",
                                                          "claim_type": "numeric", "numbers": [], "file": doc["file"]}]
        with mock.patch.object(pipeline, "extract_claims", stub):
            p = pipeline.Pipeline(refresh=True)
            first, second = p.call("extract_claims"), p.call("extract_claims")
        self.assertNotIn("error", first)
        self.assertIn("already ran", second["error"])
        self.assertEqual(len(calls), 3)  # paid for once, not twice

    def test_a_tool_that_failed_the_order_guard_can_be_called_again_later(self):
        p = pipeline.Pipeline()
        self.assertIn("error", p.call("fact_check"))
        p.call("extract_claims")
        p.call("fetch_data")
        self.assertNotIn("error", p.call("fact_check"))

    def test_fact_check_results_include_the_evidence_type(self):
        p = pipeline.Pipeline()
        p.call("extract_claims")
        p.call("fetch_data")
        out = p.call("fact_check")
        self.assertIn("evidence_type", out["results"][0])

    def _loaded(self):
        p = pipeline.Pipeline()
        for tool in ("extract_claims", "fetch_data", "fact_check"):
            p.call(tool)
        return p


if __name__ == "__main__":
    unittest.main()