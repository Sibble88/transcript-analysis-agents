"""
test_archive.py: offline tests for archive.py. No API calls, nothing outside a temp folder.

Run:  python -m unittest tests.test_archive -v
"""

import json
import os
import shutil
import sys
import tempfile
import unittest


from transcript_agents.review.archive import archive_run  # noqa: E402

DRAFT = {"brief": "A brief [0].", "status": "validated", "problems": [], "tool_calls": ["extract_claims"], "retry_reasons": []}
APPROVED = {"approved": True, "reviewer": "Will", "note": "ok", "override": False, "ts": "2026-11-07T12:00:00"}
REJECTED = {"approved": False, "reviewer": "Will", "note": "", "override": False, "reason": "rejected", "ts": "2026-11-07T12:00:00"}


def read_json(path):
    with open(path) as f:
        return json.load(f)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        os.makedirs("output")
        for name, obj in {"claims.json": [], "data.json": {"datasets": [{"series_id": "FIXTURE_JET_FUEL"}]}, "factcheck.json": []}.items():
            with open(f"output/{name}", "w") as f:
                json.dump(obj, f)
        for name in ("brief.md", "results.csv"):
            with open(f"output/{name}", "w") as f:
                f.write("x")

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmp)

    def test_an_approved_run_keeps_everything(self):
        written = ["output/brief.md", "output/results.csv", "output/approval.json"]
        folder = archive_run(DRAFT, APPROVED, written)
        self.assertEqual(sorted(os.listdir(folder)), ["approval.json", "brief.md", "brief_draft.json", "claims.json", "data.json",
                                                      "factcheck.json", "results.csv", "run_info.json"])
        info = read_json(f"{folder}/run_info.json")
        self.assertEqual((info["approved"], info["reviewer"], info["data_series"]), (True, "Will", ["FIXTURE_JET_FUEL"]))

    def test_a_rejected_run_is_recorded_but_has_no_deliverables(self):
        folder = archive_run(DRAFT, REJECTED, [])
        self.assertNotIn("brief.md", os.listdir(folder))
        self.assertNotIn("results.csv", os.listdir(folder))
        self.assertFalse(read_json(f"{folder}/approval.json")["approved"])
        self.assertEqual(read_json(f"{folder}/approval.json")["reason"], "rejected")

    def test_two_runs_in_the_same_second_do_not_overwrite_each_other(self):
        first, second = archive_run(DRAFT, APPROVED, []), archive_run(DRAFT, REJECTED, [])
        self.assertNotEqual(first, second)
        self.assertTrue(read_json(f"{first}/approval.json")["approved"])
        self.assertFalse(read_json(f"{second}/approval.json")["approved"])

    def test_the_refresh_flag_is_recorded(self):
        folder = archive_run(DRAFT, APPROVED, [], refresh=True)
        self.assertTrue(read_json(f"{folder}/run_info.json")["refresh"])

    def test_missing_cached_files_are_skipped_without_an_error(self):
        shutil.rmtree("output")
        folder = archive_run(DRAFT, REJECTED, [])
        self.assertEqual(sorted(os.listdir(folder)), ["approval.json", "brief_draft.json", "run_info.json"])
        self.assertEqual(read_json(f"{folder}/run_info.json")["data_series"], [])


if __name__ == "__main__":
    unittest.main()