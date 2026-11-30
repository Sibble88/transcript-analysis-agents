"""
test_review_details.py: offline tests for the review cards, results_draft.csv, the approved CSV status, the "closer look"
section of brief.md, the archive, and the order of calls in transcript_agents.cli. No API calls, no real key, nothing outside
a temp folder.

Run:  python -m unittest tests.test_review_details -v
"""

import os

os.environ["ANTHROPIC_API_KEY"] = "test-key-not-real"  # must come before the project imports

import contextlib
import csv
import io
import json
import shutil
import tempfile
import unittest
from unittest import mock

from transcript_agents import cli  # noqa: E402
from transcript_agents.review.approval import approve_brief, review_summary  # noqa: E402
from transcript_agents.review.archive import archive_run  # noqa: E402
from transcript_agents.review.details import truncate  # noqa: E402
from transcript_agents.review.outputs import FIELDS, write_draft, write_outputs  # noqa: E402

LONG_NOTE = "Peak summer weeks run 10 to 20 percent above the annual average because leisure travel concentrates in the warm months. " * 3
NOTES = {3: LONG_NOTE, 4: "January and February are typically the weakest months."}
BAND = {"band": "OUTSIDE", "claimed": -40.0, "actual": -35.9, "fact_key": "change_peak_to_last_pct", "tolerance": 4.0, "gap": 4.1,
        "unit": "points", "reason": "r"}
MULTIPLE_BAND = {"band": "OUTSIDE", "claimed": 2.0, "actual": 2.82, "fact_key": "k", "tolerance": 10.0, "gap": 41.0, "unit": "%", "reason": "r"}


def claim(i, text, ctype="numeric", file="expert_02.md", line=6):
    return {"claim": text, "quote": f"quote {i}", "line": line, "speaker": "Expert B", "claim_type": ctype, "numbers": [], "file": file}


CLAIMS = [claim(0, "Prices fell about 40 percent"), claim(1, "Summer demand is high"), claim(2, "Something unclear"),
          claim(3, "Prices fell about 40 percent (again)"), claim(4, "An unverifiable claim"), claim(5, "Another unverifiable claim"),
          claim(6, "A supported claim")]
RESULTS = [
    {"index": 0, "label": "PARTLY_SUPPORTED", "sources": ["fact:change_peak_to_last_pct"], "explanation": "Prices fell 35.9 percent.",
     "evidence": {"change_peak_to_last_pct": -35.9}, "claim": CLAIMS[0]["claim"], "quote": "Prices have fallen about 40 percent"},
    {"index": 1, "label": "PARTLY_SUPPORTED", "sources": ["note:3"], "explanation": "The note gives 10 to 20 percent. " + "word " * 80,
     "evidence": {}, "claim": CLAIMS[1]["claim"], "quote": "Summer demand runs high"},
    {"index": 2, "label": "NEEDS_REVIEW", "sources": [], "explanation": "Fact-check output failed validation: ['index 2: bad source']",
     "evidence": {}, "claim": CLAIMS[2]["claim"], "quote": "It is unclear"},
    {"index": 3, "label": "SUPPORTED", "sources": ["fact:change_peak_to_last_pct"], "explanation": "Prices fell 35.9 percent.",
     "evidence": {"change_peak_to_last_pct": -35.9}, "claim": CLAIMS[3]["claim"], "quote": "Prices fell about 40 percent",
     "band": BAND, "band_flag": True, "band_note": "label disagrees with the computed band", "rules_version": "2026-11-08"},
    {"index": 4, "label": "UNVERIFIABLE", "sources": [], "explanation": "No data.", "evidence": {}, "claim": CLAIMS[4]["claim"], "quote": "q4"},
    {"index": 5, "label": "UNVERIFIABLE", "sources": [], "explanation": "No data.", "evidence": {}, "claim": CLAIMS[5]["claim"], "quote": "q5"},
    {"index": 6, "label": "SUPPORTED", "sources": ["note:4"], "explanation": "The note agrees.", "evidence": {}, "claim": CLAIMS[6]["claim"],
     "quote": "q6"},
]
for _r in RESULTS:  # as in a real run, a result carries the same quote as its claim
    CLAIMS[_r["index"]]["quote"] = _r["quote"]
VALID = {"brief": "A brief [0] [1] [2] [3].", "status": "validated", "problems": [], "tool_calls": []}
APPROVAL = {"approved": True, "reviewer": "Will", "note": "", "override": False, "ts": "2026-11-08T12:00:00"}
REJECTION = {"approved": False, "reviewer": "Will", "note": "", "override": False, "reason": "rejected", "ts": "2026-11-08T12:00:00"}


def answers(*given):
    it = iter(given)
    return lambda prompt: next(it)


def read_rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def read_header(path):
    with open(path, newline="") as f:
        return next(csv.reader(f))


def read(path):
    with open(path) as f:
        return f.read()


class ReviewCardTests(unittest.TestCase):
    def screen(self, results=RESULTS, claims=CLAIMS, notes=NOTES, **kw):
        return review_summary(VALID, results, claims=claims, note_lines=notes, **kw)

    def card(self, text, index):
        """The lines of one card: from its '[n] LABEL' header to the next blank line."""
        start = text.index(f"  [{index}] ")
        return text[start:].split("\n\n")[0]

    def test_a_data_claim_card(self):
        card = self.card(self.screen(), 0)
        self.assertIn("[0] PARTLY_SUPPORTED", card)
        self.assertIn("evidence:  data", card)
        self.assertIn('quote:     "Prices have fallen about 40 percent"', card)
        self.assertIn("source:    expert_02.md line 6", card)
        self.assertIn("compared:  change_peak_to_last_pct = -35.9", card)
        self.assertNotIn("match:", card)                      # an older result has no band, so there is no match line
        self.assertIn("why:       Prices fell 35.9 percent.", card)

    def test_a_note_claim_card_shows_the_cited_line_truncated(self):
        card = self.card(self.screen(), 1)
        self.assertIn("evidence:  internal note", card)
        self.assertIn('compared:  note line 3: "Peak summer weeks run 10 to 20 percent above', card)
        compared = [ln for ln in card.splitlines() if "compared:" in ln][0]
        self.assertTrue(compared.rstrip().endswith('..."'))   # cut, with a visible ellipsis
        self.assertLess(len(compared), 160)

    def test_a_note_line_that_cannot_be_loaded_shows_the_line_number_only(self):
        card = self.card(self.screen(notes={}), 1)
        self.assertIn("compared:  note line 3", card)
        self.assertNotIn("Peak summer", card)

    def test_a_needs_review_card_shows_the_stored_failure_reason(self):
        card = self.card(self.screen(), 2)
        self.assertIn("[2] NEEDS_REVIEW", card)
        self.assertIn("compared:  nothing cited", card)
        self.assertIn("why:       Fact-check output failed validation: ['index 2: bad source']", card)

    def test_a_band_flagged_card_shows_the_match_line(self):
        card = self.card(self.screen(), 3)
        self.assertIn("[3] SUPPORTED: Prices fell about 40 percent (again) (label disagrees with the computed band)", card)
        self.assertIn("match:     OUTSIDE: claimed -40.0%, actual -35.9%, gap 4.1 pts, tolerance 4.0 pts", card)
        self.assertIn("[label disagrees with the computed band]", card)

    def test_a_multiple_is_shown_as_a_ratio(self):
        results = [{**RESULTS[3], "band": MULTIPLE_BAND}]
        text = self.screen(results=results, claims=CLAIMS)
        self.assertIn("OUTSIDE: claimed 2.00x, actual 2.82x, gap 41.0%, tolerance 10.0%", text)

    def test_a_supported_claim_without_a_flag_is_not_listed(self):
        self.assertNotIn("[6] SUPPORTED", self.screen())

    def test_long_explanations_are_truncated(self):
        text = self.screen()
        why = [ln for ln in self.card(text, 1).splitlines() if "why:" in ln][0]
        self.assertTrue(why.endswith("..."))
        self.assertLessEqual(len(why.split("why:")[1].strip()), 240)
        self.assertLess(len(truncate("x" * 500, 240)), 241)
        self.assertEqual(truncate("short", 240), "short")

    def test_unverifiable_claims_appear_only_as_a_count(self):
        text = self.screen()
        self.assertNotIn("[4]", text)
        self.assertNotIn("[5]", text)
        self.assertNotIn("An unverifiable claim", text)
        self.assertIn("2 UNVERIFIABLE claims are not listed here", text)

    def test_the_full_details_line_names_the_draft_file(self):
        text = self.screen(draft_csv="output/results_draft.csv")
        self.assertIn("Full details: output/results_draft.csv. The row index matches the [n] numbers in the brief.", text)
        self.assertNotIn("Full details", self.screen())

    def test_no_flagged_claims_says_none(self):
        text = self.screen(results=[RESULTS[4], RESULTS[6]], claims=CLAIMS)
        self.assertIn("claims worth a closer look:\n  none", text)

    def test_missing_fields_do_not_crash(self):
        bare = [{"index": 0, "label": "CONTRADICTED"}, {"index": 1, "label": "NEEDS_REVIEW", "sources": None},
                {"index": 2, "label": "SUPPORTED", "band_flag": True}]
        text = review_summary(VALID, bare)                    # no claims, no note lines, no explanation, no evidence
        self.assertIn("[0] CONTRADICTED", text)
        self.assertIn("[2] SUPPORTED", text)
        text = review_summary(VALID, bare, claims=[{}], note_lines={})
        self.assertIn("[1] NEEDS_REVIEW", text)

    def test_approve_brief_shows_the_cards_and_the_details_path(self):
        shown = []
        approve_brief(VALID, RESULTS, input_fn=answers("Will", "n"), output_fn=shown.append, claims=CLAIMS,
                      draft_csv="output/results_draft.csv", note_lines=NOTES)
        self.assertIn("compared:  change_peak_to_last_pct = -35.9", shown[0])
        self.assertIn("Full details: output/results_draft.csv", shown[0])


class DraftAndFinalCsvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_the_draft_is_marked_and_has_the_extra_columns(self):
        path = write_draft(VALID, CLAIMS, RESULTS, out_dir=self.tmp, note_lines=NOTES)
        self.assertEqual(path, f"{self.tmp}/results_draft.csv")
        self.assertEqual(read_header(path), FIELDS)
        rows = read_rows(path)
        self.assertEqual(len(rows), len(RESULTS))
        self.assertTrue(all(r["review_status"] == "DRAFT: not approved" for r in rows))
        self.assertEqual(rows[0]["cited_sources"], "fact:change_peak_to_last_pct")
        self.assertEqual(rows[0]["note_text"], "")

    def test_note_text_is_filled_for_a_note_cited_claim_and_truncated(self):
        rows = read_rows(write_draft(VALID, CLAIMS, RESULTS, out_dir=self.tmp, note_lines=NOTES))
        self.assertTrue(rows[1]["note_text"].startswith("Peak summer weeks run 10 to 20 percent"))
        self.assertTrue(rows[1]["note_text"].endswith("..."))
        self.assertLessEqual(len(rows[1]["note_text"]), 200)
        self.assertEqual(rows[6]["note_text"], NOTES[4])
        self.assertEqual(rows[1]["cited_sources"], "note:3")

    def test_several_cited_sources_are_joined(self):
        results = [{**RESULTS[0], "sources": ["fact:change_peak_to_last_pct", "note:4"]}] + RESULTS[1:]
        rows = read_rows(write_draft(VALID, CLAIMS, results, out_dir=self.tmp, note_lines=NOTES))
        self.assertEqual(rows[0]["cited_sources"], "fact:change_peak_to_last_pct; note:4")
        self.assertEqual(rows[0]["note_text"], NOTES[4])

    def test_the_formula_guard_applies_to_the_new_columns(self):
        notes = {3: "=HYPERLINK(\"http://example.com\")", 4: "-leading dash"}
        results = [dict(RESULTS[1], index=0, sources=["=SUM(1)", "note:3"]), dict(RESULTS[6], index=1, sources=["note:4"])]
        rows = read_rows(write_draft(VALID, CLAIMS[:2], results, out_dir=self.tmp, note_lines=notes))
        self.assertTrue(rows[0]["note_text"].startswith("'="))
        self.assertTrue(rows[0]["cited_sources"].startswith("'="))
        self.assertTrue(rows[1]["note_text"].startswith("'-"))

    def test_old_results_without_band_fields_still_work(self):
        old = [{k: v for k, v in r.items() if k not in ("band", "band_flag", "band_note", "rules_version")} for r in RESULTS]
        rows = read_rows(write_draft(VALID, CLAIMS, old, out_dir=self.tmp, note_lines=NOTES))
        self.assertEqual(rows[3]["match_band"], "")
        self.assertEqual(rows[3]["review_status"], "DRAFT: not approved")

    def test_misaligned_claims_and_results_raise_a_value_error(self):
        with self.assertRaises(ValueError):
            write_draft(VALID, CLAIMS[:2], RESULTS, out_dir=self.tmp, note_lines=NOTES)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_an_unwritable_folder_raises_an_os_error(self):
        blocker = f"{self.tmp}/blocked"
        with open(blocker, "w") as f:
            f.write("a file where the folder should be")
        with self.assertRaises(OSError):
            write_draft(VALID, CLAIMS, RESULTS, out_dir=blocker, note_lines=NOTES)

    def test_the_original_columns_keep_their_order(self):
        original = ["index", "label", "evidence_type", "claim_type", "claim", "quote", "file", "line", "speaker", "explanation", "evidence"]
        self.assertEqual(FIELDS[:len(original)], original)
        self.assertEqual(FIELDS[-3:], ["cited_sources", "note_text", "review_status"])

    def test_approval_writes_the_final_csv_and_removes_the_draft(self):
        write_draft(VALID, CLAIMS, RESULTS, out_dir=self.tmp, note_lines=NOTES)
        written = write_outputs(VALID, CLAIMS, RESULTS, APPROVAL, out_dir=self.tmp, note_lines=NOTES)
        self.assertEqual(len(written), 3)
        self.assertFalse(os.path.exists(f"{self.tmp}/results_draft.csv"))
        rows = read_rows(f"{self.tmp}/results.csv")
        self.assertTrue(all(r["review_status"] == "APPROVED by Will at 2026-11-08T12:00:00" for r in rows))
        self.assertEqual(read_header(f"{self.tmp}/results.csv"), FIELDS)

    def test_an_override_is_visible_in_the_status(self):
        write_outputs(VALID, CLAIMS, RESULTS, {**APPROVAL, "override": True}, out_dir=self.tmp, note_lines=NOTES)
        self.assertEqual(read_rows(f"{self.tmp}/results.csv")[0]["review_status"], "APPROVED by Will at 2026-11-08T12:00:00 (override)")

    def test_a_rejection_writes_nothing_and_leaves_the_draft(self):
        write_draft(VALID, CLAIMS, RESULTS, out_dir=self.tmp, note_lines=NOTES)
        self.assertEqual(write_outputs(VALID, CLAIMS, RESULTS, REJECTION, out_dir=self.tmp, note_lines=NOTES), [])
        self.assertEqual(os.listdir(self.tmp), ["results_draft.csv"])

    def test_approval_works_without_a_draft_on_disk(self):
        write_outputs(VALID, CLAIMS, RESULTS, APPROVAL, out_dir=self.tmp, note_lines=NOTES)
        self.assertIn("results.csv", os.listdir(self.tmp))


class BriefSectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_the_closer_look_section_follows_the_results_table(self):
        write_outputs(VALID, CLAIMS, RESULTS, APPROVAL, out_dir=self.tmp, note_lines=NOTES)
        md = read(f"{self.tmp}/brief.md")
        self.assertLess(md.index("## Fact-check results"), md.index("## Claims worth a closer look"))
        self.assertIn("| # | Label | Quote | Compared with | Claimed vs actual | Why |", md)
        section = md[md.index("## Claims worth a closer look"):]
        self.assertIn("| 0 | PARTLY_SUPPORTED | Prices have fallen about 40 percent | change_peak_to_last_pct = -35.9 | n/a |", section)
        self.assertIn("claimed -40.0%, actual -35.9%", section)
        self.assertIn('note line 3: "Peak summer weeks', section)
        self.assertIn("| 2 | NEEDS_REVIEW |", section)
        self.assertNotIn("UNVERIFIABLE", section)
        self.assertNotIn("| 6 | SUPPORTED", section)

    def test_pipes_in_the_new_section_are_escaped(self):
        results = [dict(RESULTS[0], explanation="a | b")] + RESULTS[1:]
        claims = [dict(CLAIMS[0], quote="Up | down")] + CLAIMS[1:]
        write_outputs(VALID, claims, results, APPROVAL, out_dir=self.tmp, note_lines=NOTES)
        section = read(f"{self.tmp}/brief.md").split("## Claims worth a closer look")[1]
        self.assertIn("Up \\| down", section)
        self.assertIn("a \\| b", section)

    def test_no_flagged_claims_says_none(self):
        results = [dict(RESULTS[6], index=0), dict(RESULTS[4], index=1)]   # one plain SUPPORTED, one UNVERIFIABLE
        write_outputs(VALID, CLAIMS[:2], results, APPROVAL, out_dir=self.tmp, note_lines=NOTES)
        self.assertTrue(read(f"{self.tmp}/brief.md").rstrip().endswith("## Claims worth a closer look\n\nNone."))

    def test_older_results_still_produce_the_section(self):
        old = [{k: v for k, v in r.items() if k not in ("band", "band_flag", "band_note", "rules_version")} for r in RESULTS]
        write_outputs(VALID, CLAIMS, old, APPROVAL, out_dir=self.tmp, note_lines=NOTES)
        section = read(f"{self.tmp}/brief.md").split("## Claims worth a closer look")[1]
        self.assertNotIn("| 3 | SUPPORTED", section)   # no band_flag in older results, so a SUPPORTED claim is not listed


class ArchiveDraftTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        os.makedirs("output")

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmp)

    def test_a_rejected_run_archives_the_draft_csv(self):
        write_draft(VALID, CLAIMS, RESULTS, note_lines=NOTES)
        folder = archive_run(VALID, REJECTION, [])
        self.assertIn("results_draft.csv", os.listdir(folder))
        self.assertNotIn("results.csv", os.listdir(folder))
        self.assertIn("results_draft.csv", json.loads(read(f"{folder}/run_info.json"))["files"])

    def test_an_approved_run_archives_the_final_files(self):
        write_draft(VALID, CLAIMS, RESULTS, note_lines=NOTES)
        written = write_outputs(VALID, CLAIMS, RESULTS, APPROVAL, note_lines=NOTES)
        folder = archive_run(VALID, APPROVAL, written)
        self.assertIn("results.csv", os.listdir(folder))
        self.assertIn("brief.md", os.listdir(folder))
        self.assertNotIn("results_draft.csv", os.listdir(folder))   # it was replaced by the approved CSV


# ---------- the order of calls in cli.main ----------
FLOW_CLAIMS = [claim(0, "Prices doubled"), claim(1, "Prices fell")]
FLOW_RESULTS = [
    {"index": 0, "label": "SUPPORTED", "sources": ["fact:change_first_to_peak_pct"], "explanation": "Matches.",
     "evidence": {"change_first_to_peak_pct": 116.7}, "claim": "Prices doubled", "quote": "quote 0"},
    {"index": 1, "label": "PARTLY_SUPPORTED", "sources": ["fact:change_peak_to_last_pct"], "explanation": "Part.",
     "evidence": {"change_peak_to_last_pct": -35.9}, "claim": "Prices fell", "quote": "quote 1"},
]
FLOW_DRAFT = {"brief": "A brief [0] [1].", "status": "validated", "problems": [], "tool_calls": ["extract_claims"], "retry_reasons": []}


class FakePipeline:
    def __init__(self, refresh=False):
        self.refresh, self.claims, self.results = refresh, FLOW_CLAIMS, FLOW_RESULTS


class CliOrderTests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        self.patches = [mock.patch.object(cli, "Pipeline", FakePipeline), mock.patch.object(cli, "run_orchestrator", lambda p: dict(FLOW_DRAFT))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmp)

    def run_cli(self, input_fn):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([], input_fn=input_fn)
        return code, out.getvalue()

    def only_run(self):
        runs = os.listdir("runs")
        self.assertEqual(len(runs), 1)
        return f"runs/{runs[0]}"

    def test_the_draft_exists_with_its_status_before_the_person_is_asked(self):
        seen = []

        def spy(prompt):
            seen.append(os.path.exists("output/results_draft.csv") and read_rows("output/results_draft.csv")[0]["review_status"])
            return {"Your name: ": "Will", "Approve this brief? (y/n): ": "n"}[prompt]
        code, text = self.run_cli(spy)
        self.assertEqual(seen[0], "DRAFT: not approved")           # already on disk at the very first prompt
        self.assertIn("Full details: output/results_draft.csv", text)
        self.assertIn("[1] PARTLY_SUPPORTED", text)

    def test_a_rejected_run_keeps_the_draft_in_output_and_in_the_archive(self):
        code, _ = self.run_cli(answers("Will", "n"))
        self.assertEqual(code, 2)
        self.assertTrue(os.path.exists("output/results_draft.csv"))
        self.assertFalse(os.path.exists("output/results.csv"))
        self.assertIn("results_draft.csv", os.listdir(self.only_run()))

    def test_an_approved_run_replaces_the_draft_with_the_final_csv(self):
        code, _ = self.run_cli(answers("Will", "y", "ok"))
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists("output/results_draft.csv"))
        self.assertTrue(all(r["review_status"].startswith("APPROVED by Will at ") for r in read_rows("output/results.csv")))
        run = self.only_run()
        self.assertIn("results.csv", os.listdir(run))
        self.assertNotIn("results_draft.csv", os.listdir(run))

    def test_a_draft_that_cannot_be_written_stops_cleanly_before_any_prompt(self):
        for error in (OSError("disk full"), ValueError("claims and results do not line up")):
            with self.subTest(error=type(error).__name__), mock.patch.object(cli, "write_draft", side_effect=error):
                def never(prompt):
                    raise AssertionError("the person must not be asked")
                code, text = self.run_cli(never)
                self.assertEqual(code, 1)
                self.assertIn("Stopped:", text)
                self.assertIn("Nothing was approved or saved", text)
                self.assertNotIn("Traceback", text)
                self.assertEqual(sorted(os.listdir("output")), ["brief_draft.json"])
                self.assertFalse(os.path.exists("runs"))


if __name__ == "__main__":
    unittest.main()
