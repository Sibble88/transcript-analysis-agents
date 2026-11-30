"""
verify/checks.py: the code checks. No model is involved in this file.

What it does:
  - check_quotes(): every claim's quote must appear EXACTLY on the line the agent says it came from
  - check_claim_numbers(): every digit-number the agent lists for a claim must appear in that claim's quote
  - numbers_in() and unsupported_numbers(): used later to make sure every number in the final brief is backed by a source

Why it exists: a quote or a number has one right answer, so a script can verify it perfectly, for free,
and it can never hallucinate. The model proposes; this code verifies.
"""

import re

NUM = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def numbers_in(text: str) -> list[str]:
    """Return the numbers in a piece of text as strings, with thousands commas removed."""
    return [n.replace(",", "") for n in NUM.findall(text)]


def check_quotes(claims: list[dict], docs: list[dict]) -> list[dict]:
    """For each claim, confirm the quote appears verbatim on the stated line of the stated file."""
    lines_by_file = {d["file"]: dict(d["lines"]) for d in docs}
    results = []
    for c in claims:
        lines = lines_by_file.get(c["file"])
        problem = None
        if lines is None:
            problem = "unknown file"
        elif c["line"] not in lines:
            problem = "line number not found"
        elif c["quote"] not in lines[c["line"]]:
            elsewhere = any(c["quote"] in text for text in lines.values())
            problem = "quote is in the file but on a different line" if elsewhere else "quote not found word for word"
        results.append({"file": c["file"], "line": c["line"], "quote": c["quote"], "ok": problem is None, "problem": problem})
    return results


def check_claim_numbers(claims: list[dict]) -> list[dict]:
    """Every digit-number listed for a claim must appear in that claim's own quote. Word numbers like 'half' are skipped."""
    results = []
    for c in claims:
        missing = []
        for item in c.get("numbers", []):
            for n in numbers_in(str(item)):
                if n not in numbers_in(c["quote"]):
                    missing.append(n)
        results.append({"file": c["file"], "line": c["line"], "ok": not missing,
                        "problem": f"numbers not in the quote: {missing}" if missing else None})
    return results


def _looks_like_year(n: str) -> bool:
    return n.isdigit() and 1900 <= int(n) <= 2100


def _supports(x: float, n: str, decimals: int) -> bool:
    """Does allowed value x back the number n, as written with `decimals` decimal places?"""
    if round(x, decimals) != float(n):
        return False
    # WHY: a bare small integer like "3" would otherwise match any value that merely rounds to 3 (like 3.4) by coincidence
    return decimals > 0 or x == int(x) or abs(x) >= 10


def unsupported_numbers(text: str, allowed: list[float], ignore_years: bool = True) -> list[str]:
    """Return numbers in `text` that match none of the allowed values (after rounding to the precision shown)."""
    bad = []
    for n in numbers_in(text):
        if ignore_years and _looks_like_year(n):
            continue
        decimals = len(n.split(".")[1]) if "." in n else 0
        if not any(_supports(x, n, decimals) for x in allowed):
            bad.append(n)
    return bad