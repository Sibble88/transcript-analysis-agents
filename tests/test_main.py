"""
test_main.py: offline tests for transcript_agents.cli (the one-command flow and its error handling).
No API calls, no real key, nothing outside a temp folder.

Run:  python -m unittest tests.test_main -v
"""

import os

os.environ["ANTHROPIC_API_KEY"] = "test-key-not-real"  # must come before the project imports

import contextlib
import io
import os.path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import anthropic
import httpx


from transcript_agents import cli as main  # noqa: E402

CLAIMS = [{"claim": "Prices doubled", "quote": "q", "line": 6, "speaker": "Expert A", "claim_type": "trend", "numbers": [], "file": "expert_01.md"}]
RESULTS = [{"index": 0, "label": "SUPPORTED", "sources": ["fact:change_first_to_peak_pct"], "explanation": "Matches.",
            "evidence": {"change_first_to_peak_pct": 116.7}, "claim": "Prices doubled", "quote": "q"}]
DRAFT = {"brief": "A brief [0].", "status": "validated", "problems": [], "tool_calls": ["extract_claims"], "retry_reasons": []}


class FakePipeline:
    instances = []

    def __init__(self, refresh=False):
        self.refresh, self.claims, self.results = refresh, CLAIMS, RESULTS
        FakePipeline.instances.append(self)


def answers(*given):
    it = iter(given)
    return lambda prompt: next(it)


class MainTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        FakePipeline.instances = []
        self.patches = [mock.patch.object(main, "Pipeline", FakePipeline),
                        mock.patch.object(main, "run_orchestrator", lambda p: dict(DRAFT))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmp)

    def run_main(self, argv=(), input_fn=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main.main(list(argv), input_fn=input_fn or answers("Will", "y", "ok"))
        return code, out.getvalue()

    def saved(self):
        return sorted(os.listdir("output")) if os.path.exists("output") else []

    def test_approved_run_saves_the_outputs_and_exits_zero(self):
        code, text = self.run_main()
        self.assertEqual(code, 0)
        for name in ("brief.md", "results.csv", "approval.json"):
            self.assertIn(name, self.saved())
        self.assertIn("Approved", text)
        runs = os.listdir("runs")
        self.assertEqual(len(runs), 1)  # the run was archived
        self.assertIn("run_info.json", os.listdir(f"runs/{runs[0]}"))

    def test_rejected_run_saves_nothing_and_exits_two(self):
        code, text = self.run_main(input_fn=answers("Will", "n"))
        self.assertEqual(code, 2)
        self.assertNotIn("brief.md", self.saved())
        self.assertIn("Not approved", text)
        runs = os.listdir("runs")  # a rejected run is still recorded
        self.assertEqual(len(runs), 1)
        self.assertNotIn("brief.md", os.listdir(f"runs/{runs[0]}"))

    def test_an_api_failure_stops_cleanly_without_a_traceback(self):
        error = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        with mock.patch.object(main, "run_orchestrator", side_effect=error):
            code, text = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("Stopped: the model API failed (APIConnectionError)", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(self.saved(), [])
        self.assertFalse(os.path.exists("runs"))  # nothing to archive when the run never finished

    def test_a_pipeline_error_stops_cleanly(self):
        with mock.patch.object(main, "run_orchestrator", side_effect=RuntimeError("transcript agent failed for expert_01.md")):
            code, text = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("Stopped: transcript agent failed", text)
        self.assertEqual(self.saved(), [])

    def test_the_refresh_flag_reaches_the_pipeline(self):
        self.run_main(argv=["--refresh"])
        self.assertTrue(FakePipeline.instances[-1].refresh)
        self.run_main()
        self.assertFalse(FakePipeline.instances[-1].refresh)

    def test_misaligned_results_stop_without_saving(self):
        class Misaligned(FakePipeline):
            def __init__(self, refresh=False):
                super().__init__(refresh)
                self.claims = CLAIMS + CLAIMS
        with mock.patch.object(main, "Pipeline", Misaligned):
            code, text = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("do not line up", text)
        self.assertNotIn("brief.md", self.saved())


if __name__ == "__main__":
    unittest.main()