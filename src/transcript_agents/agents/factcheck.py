"""
agents/factcheck.py: labels each claim SUPPORTED, PARTLY_SUPPORTED, CONTRADICTED, or UNVERIFIABLE.

How it stays trustworthy:
  - The agent never does arithmetic. It gets a FACT SHEET computed by code (fact_sheet.py) and the
    internal knowledge note, and must cite which facts or note lines it used.
  - Opinions are labeled UNVERIFIABLE by CODE, not by the model.
  - Claims are checked in small BATCHES, so one bad answer can only affect its own batch.
  - Code validates every result: allowed label, cited sources exist, and every number in the explanation is
    backed by the fact sheet, the note, or the claim's own quote. One retry per batch, then NEEDS_REVIEW.
  - Truncated or unparseable output is rejected, and the raw text is saved to output/factcheck_raw.txt to debug.
  - A deterministic MATCH BAND (verify/match_band.py) compares the claim's number with the fact the model cited.
    Code is only a referee: a hard disagreement with the label triggers the same single retry, but a band mismatch
    never fails a batch and never changes a label. It only sets band_flag so a person looks closer.
"""

import json
import os
import re
from collections import Counter

from transcript_agents.infra.audit import audit_log
from transcript_agents.verify.checks import numbers_in, unsupported_numbers
from transcript_agents.infra.common import call_model, text_of
from transcript_agents.infra.data_io import numbered_text
from transcript_agents.verify import tolerances
from transcript_agents.verify.fact_sheet import compute_facts, fact_sheet_text
from transcript_agents.verify.match_band import compute_band, describe_gap, label_consistency, not_applicable

LABELS = {"SUPPORTED", "PARTLY_SUPPORTED", "CONTRADICTED", "UNVERIFIABLE"}
PERIOD = re.compile(r"\b(?:\d{4})?Q[1-4]\b")  # 2022Q2 and bare Q1 to Q4 are labels, not numbers
BATCH_SIZE = 5       # small batches: shorter outputs, and a failure only affects one batch
MAX_TOKENS = 4000

SYSTEM_PROMPT = """
You are the fact-check agent for a fictional investment management firm. For each claim from an expert interview, decide whether the
evidence supports it. Your ONLY evidence is (1) the FACT SHEET, computed by code from public data, and (2) the
INTERNAL NOTE, with line numbers.

Labels:
- SUPPORTED: the evidence matches the claim, including its size ({TOLERANCE}).
- PARTLY_SUPPORTED: the direction is right but the size differs by more than that, or only part of the claim holds.
- CONTRADICTED: the evidence shows the opposite, or a clearly different pattern.
- UNVERIFIABLE: neither the fact sheet nor the internal note can check it.

The DATA SERIES line says what the fact sheet measures. Code will compute this size band from the claim's quote and the
fact you cite, and will check your label against it.

Rules:
- Do no arithmetic. Use only numbers that appear in the fact sheet or the internal note.
- Use CONTRADICTED only when the fact sheet shows the opposite. The internal note describes typical industry patterns, so it can
  support a claim or fit it partly, but it can never contradict what one speaker said. Use PARTLY_SUPPORTED or UNVERIFIABLE instead.
- Write numbers exactly as they appear in the fact sheet or the note (for example, "two to four" if the note spells it out).
- Return exactly one object for each claim listed, using only the index numbers listed. Do not add other claims.
- Cite your evidence in "sources" as "fact:<key>" (a key from the fact sheet) or "note:<line number>".
  Cite at most 3 sources. UNVERIFIABLE needs no sources.
- "explanation" is ONE sentence of at most 25 words.
- Output ONLY the JSON array, with no text before or after it:
[{"index": <claim index>, "label": "...", "sources": [...], "explanation": "..."}]
- PARTLY_SUPPORTED needs evidence that directly bears on the claim. Background context that does not measure the claim is UNVERIFIABLE.
"""


def tolerance_text() -> str:
    """The size rule, worded from tolerances.py so the prompt and the code check cannot disagree."""
    p, m = tolerances.PERCENT, tolerances.MULTIPLE
    return (f"for percent claims, within the greater of {p['abs_points']:g} percentage points or {p['rel'] * 100:g} percent of the "
            f"claimed value; for multiples like \"doubled\", within {m['rel'] * 100:g} percent of the claimed multiple")


def build_system_prompt() -> str:
    return SYSTEM_PROMPT.replace("{TOLERANCE}", tolerance_text())


def _allowed_numbers(facts: dict, note_doc: dict, claim: dict) -> list[float]:
    values = [abs(float(v)) for v in facts.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    note_nums = [float(n) for _, text in note_doc["lines"] for n in numbers_in(text)]
    quote_nums = [float(n) for n in numbers_in(claim["quote"])]
    return values + note_nums + quote_nums


def validate_results(results, expected: set, facts: dict, note_doc: dict, claims: list[dict]) -> list[str]:
    """Return problems. Extra indexes the model added are ignored; missing or bad ones are problems."""
    problems = []
    if not isinstance(results, list):
        return ["output is not a list"]
    note_lines = {n for n, _ in note_doc["lines"]}
    seen = set()
    for r in results:
        if not isinstance(r, dict) or not {"index", "label", "sources", "explanation"} <= set(r):
            problems.append("an item is missing required fields")
            continue
        i = r["index"]
        if i not in expected:
            continue  # an extra item for a claim we did not ask about: ignore it
        seen.add(i)
        if r["label"] not in LABELS:
            problems.append(f"index {i}: invalid label {r['label']}")
        if r["label"] != "UNVERIFIABLE" and not r["sources"]:
            problems.append(f"index {i}: {r['label']} needs sources")
        if r["label"] == "CONTRADICTED" and not any(s.startswith("fact:") for s in r["sources"]):
            problems.append(f"index {i}: CONTRADICTED needs data evidence; the internal note describes typical patterns, not this speaker")
        for s in r["sources"]:
            if s.startswith("fact:") and s[5:] in facts:
                continue
            if s.startswith("note:") and s[5:].isdigit() and int(s[5:]) in note_lines:
                continue
            problems.append(f"index {i}: source {s!r} does not exist")
        text = PERIOD.sub("", r["explanation"])  # period names like 2022Q2 are not numbers to verify
        bad = unsupported_numbers(text, _allowed_numbers(facts, note_doc, claims[i]))
        if bad:
            problems.append(f"index {i}: numbers not backed by a source: {bad}")
    missing = expected - seen
    if missing:
        problems.append(f"missing indexes: {sorted(missing)}")
    return problems


def _ask(claims, indexes, facts, note_doc, series_info, extra=""):
    """One model call for one batch. Returns (parsed_results or None, reason_if_failed)."""
    listing = "\n".join(f"[{i}] {claims[i]['claim']} | quote: {claims[i]['quote']!r}" for i in indexes)
    prompt = (f"DATA SERIES: {series_info}\n\nFACT SHEET (computed by code):\n{fact_sheet_text(facts)}\n\nINTERNAL NOTE:\n{numbered_text(note_doc)}\n\n"
              f"CLAIMS:\n{listing}{extra}")
    message = call_model([{"role": "user", "content": prompt}], system=build_system_prompt(), max_tokens=MAX_TOKENS)
    raw = text_of(message)
    reason = None
    if getattr(message, "stop_reason", None) == "max_tokens":
        reason = "output was cut off (max_tokens)"
    else:
        start, end = raw.find("["), raw.rfind("]")  # tolerate text around the array
        if start == -1 or end <= start:
            reason = "output was not valid JSON"
        else:
            try:
                return json.loads(raw[start:end + 1]), None
            except ValueError:
                reason = "output was not valid JSON"
    os.makedirs("output", exist_ok=True)
    with open("output/factcheck_raw.txt", "a") as f:  # for debugging; output/ is not committed
        f.write(f"--- {reason} (batch {indexes}) ---\n{raw}\n\n")
    return None, reason


def band_findings(results: list[dict], claims: list[dict], facts: dict) -> dict:
    """Compare each model-labeled result with its computed match band. Returns {index: finding}, where a finding is
    {"band": <compute_band dict>, "level": "hard" | "soft" | "ok", "message": str}.
    Not checked (level "ok"): UNVERIFIABLE results, opinions, and claims whose band is NOT_APPLICABLE."""
    findings = {}
    for r in results:
        i = r["index"]
        claim = claims[i]
        if r["label"] == "UNVERIFIABLE" or claim["claim_type"] == "opinion":
            findings[i] = {"band": not_applicable("not band-checked (unverifiable or opinion)"), "level": "ok", "message": ""}
            continue
        band = compute_band(claim["quote"], r["sources"], facts)
        level = label_consistency(r["label"], band["band"])  # "hard", "soft", or "consistent"
        message = ""
        if level != "consistent":
            message = (f"index {i}: label {r['label']} disagrees with the computed band {band['band']} ({describe_gap(band)}); "
                       f"use {tolerances.EXPECTED[band['band']]} unless the claim and the cited fact do not measure the same thing.")
        findings[i] = {"band": band, "level": "ok" if level == "consistent" else level, "message": message}
    return findings


def _check_batch(claims, indexes, facts, note_doc, series_info):
    """Returns (results or None, problems, findings). Ordinary problems fail the batch after one retry; band
    mismatches never do: a hard one only triggers the retry, and any left over are flagged, not changed."""
    expected = set(indexes)

    def attempt(extra=""):
        results, reason = _ask(claims, indexes, facts, note_doc, series_info, extra)
        problems = [reason] if reason else validate_results(results, expected, facts, note_doc, claims)
        if problems:
            return None, problems, {}
        results = [r for r in results if r["index"] in expected]
        return results, [], band_findings(results, claims, facts)

    results, problems, findings = attempt()
    hard = [f["message"] for f in findings.values() if f["level"] == "hard"]
    if problems or hard:  # one retry, telling the model what was wrong
        retry, retry_problems, retry_findings = attempt(f"\n\nYour previous answer had these problems: {problems + hard}. Fix them.")
        if not retry_problems:
            results, problems, findings = retry, [], retry_findings
        elif problems:  # the first answer was already invalid: the batch fails, exactly as before
            results, problems, findings = None, retry_problems, {}
        # else: the first answer was valid apart from the band, and the retry broke it: keep the first, flagged
    return results, problems, findings


def _band_fields(band: dict, level: str) -> dict:
    flagged = level in ("hard", "soft")
    return {"band": band, "band_flag": flagged, "band_note": "label disagrees with the computed band" if flagged else "",
            "rules_version": tolerances.VERSION}


def run_factcheck(claims: list[dict], rows: list[dict], note_doc: dict, series_info: str = "") -> list[dict]:
    """Return one result per claim: index, label, sources, explanation, and the real values from code."""
    facts = compute_facts(rows)
    final = {}
    for i, c in enumerate(claims):
        if c["claim_type"] == "opinion":  # decided by CODE: opinions are not checkable
            final[i] = {"index": i, "label": "UNVERIFIABLE", "sources": [], "explanation": "An opinion, not a checkable statement.",
                        **_band_fields(not_applicable("opinion; not band-checked"), "ok")}
    to_check = [i for i in range(len(claims)) if i not in final]

    for start in range(0, len(to_check), BATCH_SIZE):
        batch = to_check[start:start + BATCH_SIZE]
        results, problems, findings = _check_batch(claims, batch, facts, note_doc, series_info)
        counts = Counter(f["band"]["band"] for f in findings.values())
        audit_log({"event": "factcheck_batch", "indexes": batch, "problems": problems, "band_counts": dict(counts),
                   "band_flags": sum(1 for f in findings.values() if f["level"] in ("hard", "soft"))})
        if problems:  # fail safe: flag this batch for a person instead of passing bad data along
            for i in batch:
                final[i] = {"index": i, "label": "NEEDS_REVIEW", "sources": [], "explanation": f"Fact-check output failed validation: {problems[:2]}",
                            **_band_fields(not_applicable("batch needs review; not band-checked"), "ok")}
        else:
            for r in results:
                if r["label"] == "UNVERIFIABLE":
                    r["sources"] = []  # an unverifiable claim has no evidence to cite, so the output never shows one
                r.update(_band_fields(findings[r["index"]]["band"], findings[r["index"]]["level"]))
                final[r["index"]] = r
    out = []
    for i in sorted(final):
        r = final[i]
        r["evidence"] = {s[5:]: facts[s[5:]] for s in r["sources"] if s.startswith("fact:")}  # real values from code
        r["claim"] = claims[i]["claim"]
        r["quote"] = claims[i]["quote"]
        out.append(r)
    return out