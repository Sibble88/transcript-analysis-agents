"""
test_match_band.py: offline tests for the match band (verify/match_band.py), its settings (verify/tolerances.py),
and the fact-check prompt wording that is built from those settings. No API calls, no real key.

Run:  python -m unittest tests.test_match_band -v
"""

import os

os.environ["ANTHROPIC_API_KEY"] = "test-key-not-real"  # must come before the project imports

import unittest
from unittest import mock

from transcript_agents.agents.factcheck import build_system_prompt  # noqa: E402
from transcript_agents.infra.data_io import load_fuel_fixture  # noqa: E402
from transcript_agents.verify import tolerances as T  # noqa: E402
from transcript_agents.verify.fact_sheet import compute_facts  # noqa: E402
from transcript_agents.verify.match_band import compute_band, label_consistency, match_summary  # noqa: E402

KEY = "change_peak_to_last_pct"


def band(quote, actual, key=KEY, sources=None):
    return compute_band(quote, sources if sources is not None else [f"fact:{key}"], {key: actual})


class WorkedExampleTests(unittest.TestCase):
    """Every row of the worked-examples table: quote, fact value, expected band, gap, tolerance."""
    ROWS = [
        ("Fuel prices have fallen about 40 percent since the 2022 peak", -35.9, "OUTSIDE", 4.1, 4.0),
        ("Fuel prices have fallen about 40 percent since the 2022 peak", -46.6, "OUTSIDE", 6.6, 4.0),
        ("Fuel prices rose around 12 percent", 14, "WITHIN", 2.0, 3.0),
        ("Fuel prices rose around 12 percent", 8, "OUTSIDE", 4.0, 3.0),
        ("Fuel prices rose 60 percent", 46.6, "OUTSIDE", 13.4, 6.0),
        ("Fuel prices rose 40 percent", -35.9, "OPPOSITE", 75.9, 4.0),
        ("Fuel prices rose 45 percent since 2015", 33, "OUTSIDE", 12.0, 4.5),
        ("Jet fuel prices doubled between 2020 and 2022", 116.7, "WITHIN", 8.35, 10.0),
        ("Jet fuel prices doubled between 2020 and 2022", 182.0, "OUTSIDE", 41.0, 10.0),
        ("Jet fuel prices more than doubled", 182.0, "WITHIN", 0.0, 10.0),
        ("Fuel prices rose 30 percent", 27, "WITHIN", 3.0, 3.0),   # the boundary counts as a match
        ("Fuel prices rose 5 percent", 8.1, "OUTSIDE", 3.1, 3.0),  # small claims use the absolute floor
    ]

    def test_every_row(self):
        for quote, actual, expected_band, gap, tolerance in self.ROWS:
            with self.subTest(quote=quote, actual=actual):
                b = band(quote, actual)
                self.assertEqual(b["band"], expected_band)
                self.assertAlmostEqual(b["gap"], gap, places=6)
                self.assertAlmostEqual(b["tolerance"], tolerance, places=6)
                self.assertEqual(b["fact_key"], KEY)

    def test_years_are_ignored(self):
        b = band("In 2022 we cut about 8 percent of fuel burn", -8.0)
        self.assertEqual((b["band"], b["claimed"]), ("WITHIN", -8.0))  # parsed 8 percent and "down", not 2022

    def test_the_actual_ratio_is_reported_for_a_multiple(self):
        self.assertAlmostEqual(band("fuel prices doubled", 116.7)["actual"], 2.167, places=6)


class ParsingTests(unittest.TestCase):
    def test_percent_sign_and_percent_word_give_the_same_answer(self):
        a, b = band("Fuel prices rose 30%", 27), band("Fuel prices rose 30 percent", 27)
        self.assertEqual((a["band"], a["claimed"], a["gap"]), (b["band"], b["claimed"], b["gap"]))

    def test_a_decimal_percent_is_read(self):
        self.assertEqual(band("Fuel prices rose 12.5 percent", 12.5)["claimed"], 12.5)

    def test_a_range_is_measured_against_the_nearest_end(self):
        self.assertEqual(band("Fuel costs rose 25 to 30 percent", 27)["band"], "WITHIN")        # inside the range
        outside = band("Fuel costs rose 25 to 30 percent", 40)
        self.assertEqual((outside["band"], outside["claimed"]), ("OUTSIDE", 30.0))
        self.assertAlmostEqual(outside["gap"], 10.0)
        below = band("Fuel costs rose 25 to 30 percent", 10)
        self.assertEqual((below["band"], below["claimed"]), ("OUTSIDE", 25.0))

    def test_one_sided_qualifiers_compare_magnitudes(self):
        self.assertEqual(band("Fuel prices rose more than 40 percent", 60)["band"], "WITHIN")
        self.assertEqual(band("Fuel prices rose at least 40 percent", 38)["band"], "WITHIN")    # short, but inside the tolerance
        self.assertEqual(band("Fuel prices rose more than 40 percent", 20)["band"], "OUTSIDE")
        self.assertEqual(band("Fuel prices rose less than 40 percent", 20)["band"], "WITHIN")
        self.assertEqual(band("Fuel prices rose under 40 percent", 60)["band"], "OUTSIDE")

    def test_filler_words_change_nothing(self):
        plain, filler = band("Fuel prices rose more than 40 percent", 60), band("Fuel prices rose more than about 40 percent", 60)
        self.assertEqual((plain["band"], plain["gap"]), (filler["band"], filler["gap"]))
        self.assertEqual(band("Fuel prices rose roughly 40 percent", 36)["gap"], band("Fuel prices rose 40 percent", 36)["gap"])

    def test_multiple_words(self):
        self.assertEqual(band("fuel prices tripled", 200)["band"], "WITHIN")
        self.assertEqual(band("fuel prices quadrupled", 300)["band"], "WITHIN")
        self.assertEqual(band("fuel prices halved", -50)["band"], "WITHIN")
        self.assertEqual(band("fuel prices halved", 20)["band"], "OPPOSITE")
        self.assertEqual(band("fuel prices doubled", -20)["band"], "OPPOSITE")
        self.assertEqual(band("fuel prices more than doubled", 100)["band"], "WITHIN")
        self.assertEqual(band("fuel prices less than doubled", 300)["band"], "OUTSIDE")

    def test_direction_words_are_matched_as_whole_words(self):
        self.assertEqual(band("Fuel fell 40 percent", -40)["claimed"], -40.0)
        self.assertEqual(band("Fuel costs dropped 40 percent", -40)["claimed"], -40.0)
        self.assertEqual(band("Fuel surcharges grew 40 percent", 40)["claimed"], 40.0)
        # "lower" and "higher" are comparatives, not change verbs, so they no longer give a direction
        self.assertEqual(band("Fuel prices were lower by 40 percent", -40)["band"], "NOT_APPLICABLE")
        # "fellow" and "covered" contain direction-looking text but are not direction words
        self.assertEqual(band("The fellow said fuel covered 40 percent", 40)["band"], "NOT_APPLICABLE")

    def test_not_applicable_cases_all_give_a_reason(self):
        cases = {
            "no figure": band("Fuel prices rose a lot", 40),
            "two different figures": band("Fuel prices rose 40 percent, then 10 percent", 40),
            "percent and multiple": band("Fuel prices doubled, a rise of 100 percent", 100),
            "missing direction": band("Fuel prices were up 40 percent", 40),
            "ambiguous direction": band("Fuel prices rose 40 percent then fell 10 percent", 40),
            "two multiples": band("Fuel prices doubled and then halved", 40),
            "note only": compute_band("Fuel prices rose 40 percent", ["note:3"], {KEY: 40}),
            "no sources": compute_band("Fuel prices rose 40 percent", [], {KEY: 40}),
            "not a percent fact": compute_band("Fuel prices rose 40 percent", ["fact:peak.value"], {"peak.value": 3.9}),
            "fact value missing": compute_band("Fuel prices rose 40 percent", [f"fact:{KEY}"], {}),
        }
        for name, b in cases.items():
            with self.subTest(name):
                self.assertEqual(b["band"], "NOT_APPLICABLE")
                self.assertTrue(b["reason"])
                self.assertIsNone(b["gap"])
                self.assertIsNone(b["claimed"])

    def test_the_same_figure_repeated_is_still_one_figure(self):
        self.assertEqual(band("Fuel prices rose 40 percent, yes, 40 percent", 40)["band"], "WITHIN")

    def test_a_year_alone_is_not_a_percent_figure(self):
        self.assertEqual(band("In 2022 prices rose", 40)["band"], "NOT_APPLICABLE")

    def test_the_closest_cited_percent_fact_is_chosen(self):
        facts = {"change_first_to_peak_pct": 116.7, "change_peak_to_last_pct": -35.9, "annual_average_change_pct.2022": 41.0}
        sources = ["fact:change_first_to_peak_pct", "fact:change_peak_to_last_pct", "fact:annual_average_change_pct.2022", "note:3"]
        b = compute_band("Fuel prices rose 40 percent", sources, facts)
        self.assertEqual((b["fact_key"], b["band"]), ("annual_average_change_pct.2022", "WITHIN"))
        down = compute_band("Fuel prices fell 40 percent", sources, facts)
        self.assertEqual(down["fact_key"], "change_peak_to_last_pct")

    def test_dotted_percent_keys_count_as_percent_facts(self):
        for key in ("annual_average_change_pct.2022", "quarter_change_pct.2023Q1"):
            self.assertEqual(band("Fuel prices rose 10 percent", 10, key=key)["fact_key"], key)

    def test_non_percent_facts_are_ignored_when_a_percent_fact_is_also_cited(self):
        facts = {"peak.value": 3.9, KEY: -35.9}
        b = compute_band("Fuel prices fell 40 percent", ["fact:peak.value", f"fact:{KEY}"], facts)
        self.assertEqual(b["fact_key"], KEY)


class SubjectAndBaselineTests(unittest.TestCase):
    """The band compares a claim with a fact only when both are about the same thing, and only for changes over time."""
    BASELINE = "comparison to a baseline, not a change over time"
    SUBJECT = "the claim does not name what the cited fact measures (fuel)"
    # the exact quotes of claims 14, 5 and 15 from a saved run (percent figures about frequencies and demand, not fuel)
    CLAIM_14 = "In 2022 we cut about 8 percent of weekly frequencies on thin routes."
    CLAIM_5 = "Summer demand runs about 15 percent above the annual average"
    CLAIM_15 = "Demand is around 20 percent above the annual average for us."

    def setUp(self):
        self.facts = compute_facts(load_fuel_fixture())
        self.pct_keys = [k for k in self.facts if k.split(".")[0].endswith("_pct")]

    def test_there_are_25_percent_facts_to_try(self):
        self.assertEqual(len(self.pct_keys), 25)

    def test_claims_14_5_and_15_are_not_applicable_whichever_percent_fact_is_cited(self):
        for quote, reason in ((self.CLAIM_14, self.SUBJECT), (self.CLAIM_5, self.BASELINE), (self.CLAIM_15, self.BASELINE)):
            for key in self.pct_keys:
                with self.subTest(quote=quote, fact=key):
                    b = compute_band(quote, [f"fact:{key}"], self.facts)
                    self.assertEqual(b["band"], "NOT_APPLICABLE")
                    self.assertEqual(b["reason"], reason)

    def test_a_comparison_to_a_baseline_is_not_applicable(self):
        for quote in ("Demand is around 20 percent higher than average", "Fuel demand is 20 percent higher than average",
                      "Fuel use was 10 percent below the average", "Fuel use runs 15 percent above the annual average",
                      "Fuel costs sit 12 percent under the typical average"):
            with self.subTest(quote=quote):
                b = compute_band(quote, [f"fact:{KEY}"], {KEY: 20.0})
                self.assertEqual((b["band"], b["reason"]), ("NOT_APPLICABLE", self.BASELINE))

    def test_a_qualifier_word_without_a_baseline_still_works(self):
        self.assertEqual(band("Fuel prices rose more than 40 percent", 60)["band"], "WITHIN")
        self.assertEqual(band("Fuel prices rose over 40 percent since the peak", 60)["band"], "WITHIN")

    def test_a_percent_claim_naming_fuel_still_gets_a_band(self):
        b = band("Fuel prices have fallen about 40 percent since the 2022 peak", -35.9)
        self.assertEqual((b["band"], b["fact_key"]), ("OUTSIDE", KEY))
        self.assertEqual(band("Fuel prices doubled", 116.7)["band"], "WITHIN")

    def test_the_subject_word_must_be_a_whole_word(self):
        for quote in ("Refuelling prices rose 40 percent", "Fuels rose 40 percent", "Prices rose 40 percent"):
            with self.subTest(quote=quote):
                self.assertEqual(band(quote, 40)["reason"], self.SUBJECT)
        self.assertEqual(band("FUEL prices rose 40 percent", 40)["band"], "WITHIN")  # case does not matter

    def test_the_subject_words_come_from_the_config(self):
        with mock.patch.object(T, "SUBJECT_WORDS", ["fuel", "kerosene"]):
            self.assertEqual(band("Kerosene prices rose 40 percent", 40)["band"], "WITHIN")
            self.assertIn("(fuel, kerosene)", band("Prices rose 40 percent", 40)["reason"])

    def test_higher_and_lower_are_not_direction_words(self):
        self.assertNotIn("higher", T.DIRECTION["up"])
        self.assertNotIn("lower", T.DIRECTION["down"])
        self.assertEqual(band("Fuel prices were higher by 40 percent", 40)["band"], "NOT_APPLICABLE")

    def test_an_empty_subject_list_is_rejected(self):
        for bad in ([], None, "fuel", [""], ["fuel", " "]):
            with self.subTest(bad=bad), mock.patch.object(T, "SUBJECT_WORDS", bad):
                with self.assertRaisesRegex(ValueError, "SUBJECT_WORDS"):
                    T.validate_config()


class LabelConsistencyTests(unittest.TestCase):
    # rows: band; columns: SUPPORTED, PARTLY_SUPPORTED, CONTRADICTED, UNVERIFIABLE
    MATRIX = {
        "WITHIN":   ("consistent", "soft", "hard", "consistent"),
        "OUTSIDE":  ("hard", "consistent", "soft", "consistent"),
        "OPPOSITE": ("hard", "hard", "consistent", "consistent"),
        "NOT_APPLICABLE": ("consistent",) * 4,
    }
    LABELS = ("SUPPORTED", "PARTLY_SUPPORTED", "CONTRADICTED", "UNVERIFIABLE")

    def test_the_full_matrix(self):
        for band_name, expected in self.MATRIX.items():
            for label, want in zip(self.LABELS, expected):
                with self.subTest(band=band_name, label=label):
                    self.assertEqual(label_consistency(label, band_name), want)

    def test_needs_review_is_never_a_mismatch(self):
        for band_name in self.MATRIX:
            self.assertEqual(label_consistency("NEEDS_REVIEW", band_name), "consistent")


class SummaryTests(unittest.TestCase):
    def test_summary_phrases(self):
        self.assertEqual(match_summary(band("Fuel prices rose 45 percent since 2015", 33)), "outside by 7.5 pts (tolerance 4.5)")
        self.assertEqual(match_summary(band("Fuel prices rose 30 percent", 27)), "within tolerance (gap 3.0 pts, tolerance 3.0)")
        self.assertEqual(match_summary(band("Fuel prices rose 40 percent", -35.9)), "opposite direction")
        self.assertEqual(match_summary(band("Fuel prices rose a lot", 40)), "n/a")
        self.assertEqual(match_summary(None), "n/a")
        self.assertEqual(match_summary({}), "n/a")


class ConfigTests(unittest.TestCase):
    def test_the_shipped_settings_are_valid(self):
        T.validate_config()
        self.assertTrue(T.VERSION)

    def test_a_missing_key_is_rejected(self):
        with mock.patch.dict(T.PERCENT):
            del T.PERCENT["rel"]
            with self.assertRaisesRegex(ValueError, "rel"):
                T.validate_config()
        with mock.patch.dict(T.MULTIPLE):
            del T.MULTIPLE["words"]
            with self.assertRaisesRegex(ValueError, "words"):
                T.validate_config()
        with mock.patch.dict(T.QUALIFIERS):
            del T.QUALIFIERS["at_most"]
            with self.assertRaisesRegex(ValueError, "at_most"):
                T.validate_config()
        with mock.patch.dict(T.EXPECTED):
            del T.EXPECTED["OPPOSITE"]
            with self.assertRaisesRegex(ValueError, "OPPOSITE"):
                T.validate_config()

    def test_non_positive_values_are_rejected(self):
        for table, key, bad in ((T.PERCENT, "abs_points", 0), (T.PERCENT, "rel", -0.1), (T.MULTIPLE, "rel", 0)):
            with self.subTest(key=key, bad=bad), mock.patch.dict(table, {key: bad}):
                with self.assertRaisesRegex(ValueError, "positive"):
                    T.validate_config()
        with mock.patch.dict(T.MULTIPLE["words"], {"doubled": 0}):
            with self.assertRaisesRegex(ValueError, "positive"):
                T.validate_config()


class PromptTests(unittest.TestCase):
    def test_the_prompt_states_the_configured_tolerance(self):
        text = build_system_prompt()
        self.assertIn("within the greater of 3 percentage points or 10 percent of the claimed value", text)
        self.assertIn("within 10 percent of the claimed multiple", text)
        self.assertIn("Code will compute", text)
        self.assertNotIn("{TOLERANCE}", text)
        self.assertNotIn("about 10 percent of the claimed magnitude", text)

    def test_changing_the_config_changes_the_prompt(self):
        with mock.patch.dict(T.PERCENT, {"abs_points": 5.0, "rel": 0.2}), mock.patch.dict(T.MULTIPLE, {"rel": 0.25}):
            text = build_system_prompt()
        self.assertIn("within the greater of 5 percentage points or 20 percent of the claimed value", text)
        self.assertIn("within 25 percent of the claimed multiple", text)

    def test_changing_the_config_changes_the_band_too(self):
        self.assertEqual(band("Fuel prices rose 40 percent", 30)["band"], "OUTSIDE")
        with mock.patch.dict(T.PERCENT, {"abs_points": 12.0}):
            self.assertEqual(band("Fuel prices rose 40 percent", 30)["band"], "WITHIN")


if __name__ == "__main__":
    unittest.main()
