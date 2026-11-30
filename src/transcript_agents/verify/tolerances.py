"""
verify/tolerances.py: the single place that defines what counts as a "match" between a claim and the data.

The fact-check prompt and the match-band code (match_band.py) both read these values, so the model and the
code cannot disagree. Change a number here, and both change. Bump VERSION when you do, so saved results
show which rules produced them.
"""

VERSION = "2026-11-08"

PERCENT = {"abs_points": 3.0, "rel": 0.10}   # tolerance = the GREATER of abs_points or rel * |claimed value|
MULTIPLE = {"rel": 0.10, "words": {"doubled": 2.0, "tripled": 3.0, "quadrupled": 4.0, "halved": 0.5}}
QUALIFIERS = {
    "at_least": ["more than", "over", "at least", "above"],
    "at_most": ["less than", "under", "at most", "below"],
}
DIRECTION = {  # change verbs only; comparatives like "higher" or "lower" compare to a baseline and are not changes
    "down": ["fell", "fallen", "dropped", "declined", "decreased", "cut"],
    "up": ["rose", "risen", "increased", "grew", "doubled", "tripled", "quadrupled"],
}
# The claim's quote must name what the cited fact measures. Today there is one data series (fuel prices), so one word.
# When more data series are added, move this to per-series config.
SUBJECT_WORDS = ["fuel"]
EXPECTED = {"WITHIN": "SUPPORTED", "OUTSIDE": "PARTLY_SUPPORTED", "OPPOSITE": "CONTRADICTED"}
HARD_MISMATCH = {"WITHIN": {"CONTRADICTED"}, "OUTSIDE": {"SUPPORTED"}, "OPPOSITE": {"SUPPORTED", "PARTLY_SUPPORTED"}}
SOFT_MISMATCH = {"WITHIN": {"PARTLY_SUPPORTED"}, "OUTSIDE": {"CONTRADICTED"}, "OPPOSITE": set()}

BANDS = ("WITHIN", "OUTSIDE", "OPPOSITE")


def _positive(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def validate_config() -> None:
    """Raise a clear ValueError if the settings above are incomplete or nonsensical."""
    for name, table, keys in (("PERCENT", PERCENT, ("abs_points", "rel")), ("MULTIPLE", MULTIPLE, ("rel", "words"))):
        for key in keys:
            if key not in table:
                raise ValueError(f"tolerances.{name} is missing {key!r}")
    for name, value in (("PERCENT['abs_points']", PERCENT["abs_points"]), ("PERCENT['rel']", PERCENT["rel"]),
                        ("MULTIPLE['rel']", MULTIPLE["rel"])):
        if not _positive(value):
            raise ValueError(f"tolerances.{name} must be a positive number, got {value!r}")
    if not MULTIPLE["words"]:
        raise ValueError("tolerances.MULTIPLE['words'] must not be empty")
    for word, factor in MULTIPLE["words"].items():
        if not _positive(factor):
            raise ValueError(f"tolerances.MULTIPLE['words'][{word!r}] must be a positive number, got {factor!r}")
    for name, table, keys in (("QUALIFIERS", QUALIFIERS, ("at_least", "at_most")), ("DIRECTION", DIRECTION, ("up", "down"))):
        for key in keys:
            if key not in table:
                raise ValueError(f"tolerances.{name} is missing {key!r}")
            if not table[key]:
                raise ValueError(f"tolerances.{name}[{key!r}] must not be empty")
    if not isinstance(SUBJECT_WORDS, list) or not SUBJECT_WORDS or not all(isinstance(w, str) and w.strip() for w in SUBJECT_WORDS):
        raise ValueError("tolerances.SUBJECT_WORDS must be a non-empty list of words")
    for name, table in (("EXPECTED", EXPECTED), ("HARD_MISMATCH", HARD_MISMATCH), ("SOFT_MISMATCH", SOFT_MISMATCH)):
        for band in BANDS:
            if band not in table:
                raise ValueError(f"tolerances.{name} is missing {band!r}")


validate_config()
