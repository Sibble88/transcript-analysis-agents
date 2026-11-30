"""
verify/match_band.py: a deterministic "match band" between a claim's number and the fact the model cited. No model, no I/O.

Why it exists: "SUPPORTED means the size matches" used to live only in the prompt, so borderline labels flipped between
runs. Now code reads the number out of the claim's exact QUOTE, compares it with the cited fact, and says whether the
claim is WITHIN tolerance, OUTSIDE it, or OPPOSITE in direction. Code never changes a label; it only acts as a referee
(see factcheck.py). What counts as a match is defined in tolerances.py.
"""

import re

from transcript_agents.verify import tolerances as T

FILLERS = ("about", "around", "roughly", "approximately")  # change nothing about a claim
PERCENT_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?:\s*(?:to|-|–|—)\s*(\d+(?:\.\d+)?))?\s*(?:%|\bpercent\b)")
YEAR_RE = re.compile(r"^\d{4}$")
# "15 percent above the annual average", "below the average", "higher than average": a level compared with a baseline,
# which the percent-change facts cannot measure.
BASELINE_RE = re.compile(r"\b(?:above|below|over|under|higher than|lower than|more than|less than|greater than)\s+"
                         r"(?:the\s+|an?\s+)?(?:(?:annual|yearly|normal|typical|usual|overall)\s+)?(?:average|norm|baseline|mean)\b")


def _na(reason: str) -> dict:
    return {"band": "NOT_APPLICABLE", "claimed": None, "actual": None, "fact_key": None,
            "tolerance": None, "gap": None, "unit": None, "reason": reason}


def not_applicable(reason: str) -> dict:
    """A band record for a claim that is deliberately not band-checked (for example an opinion)."""
    return _na(reason)


def _words_regex(words) -> re.Pattern:
    return re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b")


def _percent_figures(text: str) -> list[tuple[float, float | None, int]]:
    """(low, high_or_None, start) for each percent figure. Four-digit years are never percent figures."""
    found = []
    for m in PERCENT_RE.finditer(text):
        if YEAR_RE.match(m.group(1)):
            continue
        found.append((float(m.group(1)), float(m.group(2)) if m.group(2) else None, m.start()))
    return found


def _direction(text: str) -> str | None:
    """'up', 'down', 'ambiguous' (both kinds of word), or None (neither)."""
    has = {d: bool(_words_regex(words).search(text)) for d, words in T.DIRECTION.items()}
    if has["up"] and has["down"]:
        return "ambiguous"
    return "up" if has["up"] else "down" if has["down"] else None


def _qualifier(text: str, start: int) -> str | None:
    """'at_least' / 'at_most' if such a phrase comes immediately before position `start` (filler words are skipped)."""
    before = text[:start].rstrip()
    trimmed = True
    while trimmed:
        trimmed = False
        for filler in FILLERS:
            if before.endswith(filler) and (len(before) == len(filler) or not before[-len(filler) - 1].isalnum()):
                before, trimmed = before[:-len(filler)].rstrip(), True
    for kind, phrases in T.QUALIFIERS.items():
        for phrase in phrases:
            if before.endswith(phrase) and (len(before) == len(phrase) or not before[-len(phrase) - 1].isalnum()):
                return kind
    return None


def _cited_percent_facts(cited_sources: list[str], facts: dict) -> tuple[list[tuple[str, float]], str | None]:
    """Cited 'fact:<key>' entries whose key is a percent change (for example change_peak_to_last_pct or
    quarter_change_pct.2023Q1). Returns (usable (key, value) pairs, reason_if_none)."""
    keys = [s[5:] for s in cited_sources if isinstance(s, str) and s.startswith("fact:")]
    pct_keys = [k for k in keys if k.split(".")[0].endswith("_pct")]
    if not pct_keys:
        if any(isinstance(s, str) and s.startswith("note:") for s in cited_sources) and not keys:
            return [], "only an internal note was cited; the band needs a cited data fact"
        return [], "no comparable percent fact was cited"
    usable = [(k, facts[k]) for k in pct_keys
              if isinstance(facts.get(k), (int, float)) and not isinstance(facts.get(k), bool)]
    if not usable:
        return [], "the cited percent fact has no value in the fact sheet"
    return usable, None


def _result(band, claimed, actual, key, tol, gap, unit, reason) -> dict:
    return {"band": band, "claimed": claimed, "actual": actual, "fact_key": key,
            "tolerance": tol, "gap": gap, "unit": unit, "reason": reason}


def _within(gap: float, tol: float) -> bool:
    return round(gap, 6) <= round(tol, 6)  # rounding keeps float noise from deciding a boundary case


def _percent_band(quote_text, figure, facts_cited) -> dict:
    low, high, start = figure
    direction = _direction(quote_text)
    if direction is None:
        return _na("the quote gives no direction (up or down)")
    if direction == "ambiguous":
        return _na("the quote has both up and down words, so the direction is ambiguous")
    sign = 1.0 if direction == "up" else -1.0
    is_range = high is not None and high != low
    qualifier = None if is_range else _qualifier(quote_text, start)

    if is_range:
        lo_s, hi_s = sorted((sign * low, sign * high))
        def distance(v):
            return 0.0 if lo_s <= v <= hi_s else min(abs(v - lo_s), abs(v - hi_s))
    else:
        c0 = sign * low
        def distance(v):
            return abs(v - c0)
    key, actual = min(facts_cited, key=lambda kv: distance(kv[1]))

    if is_range:
        claimed = lo_s if abs(actual - lo_s) <= abs(actual - hi_s) else hi_s  # the nearest end of the range
        inside = lo_s <= actual <= hi_s
    else:
        claimed, inside = c0, False
    tol = max(T.PERCENT["abs_points"], T.PERCENT["rel"] * abs(claimed))

    if claimed != 0 and actual != 0 and (claimed > 0) != (actual > 0):
        return _result("OPPOSITE", claimed, actual, key, tol, abs(claimed - actual), "points",
                       f"the claim says {'up' if sign > 0 else 'down'} but the cited fact moved the other way")
    if inside:
        return _result("WITHIN", claimed, actual, key, tol, 0.0, "points", "the cited value is inside the claimed range")
    if qualifier == "at_least":
        gap = max(0.0, abs(claimed) - abs(actual))
    elif qualifier == "at_most":
        gap = max(0.0, abs(actual) - abs(claimed))
    else:
        gap = abs(claimed - actual)
    band = "WITHIN" if _within(gap, tol) else "OUTSIDE"
    return _result(band, claimed, actual, key, tol, gap, "points", f"percent claim compared with {key}")


def _multiple_band(quote_text, word, match_start, facts_cited) -> dict:
    multiple = T.MULTIPLE["words"][word]
    qualifier = _qualifier(quote_text, match_start)
    expected_pct = (multiple - 1.0) * 100.0
    key, actual = min(facts_cited, key=lambda kv: abs(kv[1] - expected_pct))
    ratio = 1.0 + actual / 100.0
    tol = T.MULTIPLE["rel"] * 100.0  # gap and tolerance are measured as a percent of the claimed multiple
    if (multiple > 1 and ratio < 1) or (multiple < 1 and ratio > 1):
        return _result("OPPOSITE", multiple, ratio, key, tol, abs(ratio - multiple) / multiple * 100.0, "%",
                       f"the claim says {word} but the cited fact moved the other way")
    if qualifier == "at_least":
        gap = max(0.0, multiple - ratio) / multiple * 100.0
    elif qualifier == "at_most":
        gap = max(0.0, ratio - multiple) / multiple * 100.0
    else:
        gap = abs(ratio - multiple) / multiple * 100.0
    band = "WITHIN" if _within(gap, tol) else "OUTSIDE"
    return _result(band, multiple, ratio, key, tol, gap, "%", f"{word} compared with {key} (ratio {ratio:.2f})")


def compute_band(quote: str, cited_sources: list[str], facts: dict) -> dict:
    """Compare the number in a claim's exact QUOTE with the percent fact the model cited.

    Returns {"band": WITHIN | OUTSIDE | OPPOSITE | NOT_APPLICABLE, "claimed", "actual", "fact_key", "tolerance",
    "gap", "reason", "unit"}. Percent claims are measured in percentage points; multiples ("doubled") are measured
    as a percent of the claimed multiple, with `actual` shown as the ratio.
    """
    text = quote.lower()
    multiples = list(_words_regex(T.MULTIPLE["words"]).finditer(text))
    figures = _percent_figures(text)
    if multiples and figures:
        return _na("the quote has both a percent figure and a multiple word")
    if not multiples and not figures:
        return _na("no percent figure or multiple word in the quote")
    if BASELINE_RE.search(text):
        return _na("comparison to a baseline, not a change over time")
    if multiples:
        words = {m.group(1) for m in multiples}
        if len(words) > 1:
            return _na("the quote has several different multiple words")
    elif len({(lo, hi) for lo, hi, _ in figures}) > 1:
        return _na("the quote has several different percent figures")

    if not _words_regex(T.SUBJECT_WORDS).search(text):
        return _na(f"the claim does not name what the cited fact measures ({', '.join(T.SUBJECT_WORDS)})")

    facts_cited, reason = _cited_percent_facts(cited_sources, facts)
    if reason:
        return _na(reason)
    if multiples:
        return _multiple_band(text, multiples[0].group(1), multiples[0].start(), facts_cited)
    return _percent_band(text, figures[0], facts_cited)


def label_consistency(label: str, band: str) -> str:
    """'hard' (the label contradicts the band), 'soft' (the label is one step off), or 'consistent'."""
    if band not in T.EXPECTED:  # NOT_APPLICABLE: nothing to compare against
        return "consistent"
    if label in T.HARD_MISMATCH[band]:
        return "hard"
    if label in T.SOFT_MISMATCH[band]:
        return "soft"
    return "consistent"


def _fmt(value: float, unit: str) -> str:
    return f"{value:.1f} points" if unit == "points" else f"{value:.1f}%"


def describe_gap(band: dict) -> str:
    """For a retry message, for example: gap 12.0 points, tolerance 4.5."""
    return f"gap {_fmt(band['gap'], band['unit'])}, tolerance {_fmt(band['tolerance'], band['unit'])}"


def match_summary(band: dict | None) -> str:
    """A compact phrase for the brief table, for example: outside by 7.5 pts (tolerance 4.5)."""
    if not band or band.get("band") not in T.EXPECTED:
        return "n/a"
    unit = " pts" if band["unit"] == "points" else "%"
    if band["band"] == "OPPOSITE":
        return "opposite direction"
    if band["band"] == "WITHIN":
        return f"within tolerance (gap {band['gap']:.1f}{unit}, tolerance {band['tolerance']:.1f})"
    return f"outside by {band['gap'] - band['tolerance']:.1f}{unit} (tolerance {band['tolerance']:.1f})"
