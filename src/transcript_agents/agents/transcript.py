"""
agents/transcript.py: the first specialist agent.

What it does: reads ONE expert-call transcript (with line numbers) and returns a list of claims.
Each claim includes the exact quote, its file and line number, the speaker, a short plain-language
restatement, and the numbers mentioned.

Why it is its own agent: it has one narrow job (extract, do not judge), its own instructions, and a
fresh context for every document. That keeps it focused, easy to test, and cheaper than one giant prompt.
It does NOT decide whether a claim is true. That is the fact-check agent's job, using data.
"""

from transcript_agents.infra.audit import audit_log
from transcript_agents.infra.common import call_model, extract_json, text_of
from transcript_agents.infra.data_io import numbered_text

REQUIRED_FIELDS = ["claim", "quote", "line", "speaker", "claim_type", "numbers"]

SYSTEM_PROMPT = """
You extract claims from an expert-interview transcript for a fictional investment management firm.
The transcript has line numbers in the form "12: Speaker: text".

Extract only statements made by the EXPERT (never the interviewer) that a fact-checker could in principle
verify or that an analyst would cite: numbers, percentages, trends over time, comparisons, and strong
factual assertions. Skip pleasantries and pure questions.

For each claim return:
- claim: one short plain-language restatement
- quote: an EXACT, contiguous excerpt copied word for word from that one line. Never paraphrase, never
  fix grammar, never combine two lines. A program will check that the quote appears exactly in the text.
- line: the line number the quote came from (an integer)
- speaker: the expert's label as written (for example "Expert A")
- claim_type: one of "numeric", "trend", "opinion"
- numbers: every number mentioned in the claim, as strings exactly as written (for example "25 to 30 percent"); [] if none

Reply with ONLY a JSON array of objects with those fields, and nothing else.
"""

ALLOWED_TYPES = {"numeric", "trend", "opinion"}  # put this near REQUIRED_FIELDS at the top of the file

def validate_structure(claims) -> list[str]:
    """Check the output is a list of objects with the required fields and allowed values. Quote accuracy is checked later, in code."""
    problems = []
    if not isinstance(claims, list):
        return ["output is not a list"]
    for i, c in enumerate(claims):
        if not isinstance(c, dict):
            problems.append(f"item {i} is not an object")
            continue
        for field in REQUIRED_FIELDS:
            if field not in c:
                problems.append(f"item {i} missing field: {field}")
        if "line" in c and not isinstance(c["line"], int):
            problems.append(f"item {i}: line must be an integer")
        if c.get("claim_type") not in ALLOWED_TYPES:
            problems.append(f"item {i}: claim_type must be one of {sorted(ALLOWED_TYPES)}")
    return problems

def validate_structure(claims) -> list[str]:
    """Light check that the output is a list of objects with the required fields. Quote accuracy is checked later, in code."""
    problems = []
    if not isinstance(claims, list):
        return ["output is not a list"]
    for i, c in enumerate(claims):
        if not isinstance(c, dict):
            problems.append(f"item {i} is not an object")
            continue
        for field in REQUIRED_FIELDS:
            if field not in c:
                problems.append(f"item {i} missing field: {field}")
        if "line" in c and not isinstance(c["line"], int):
            problems.append(f"item {i}: line must be an integer")
    return problems


def extract_claims(doc: dict) -> list[dict]:
    """Run the transcript agent on one document and return validated claims, tagged with the file name."""
    message = call_model([{"role": "user", "content": numbered_text(doc)}], system=SYSTEM_PROMPT, max_tokens=2000)
    try:
        claims = extract_json(text_of(message))
        problems = validate_structure(claims)
    except ValueError:
        claims, problems = [], ["output was not valid JSON"]
    if problems:  # one retry, telling the model what was wrong
        message = call_model(
            [{"role": "user", "content": numbered_text(doc) + f"\n\nYour previous answer had these problems: {problems}. Fix them."}],
            system=SYSTEM_PROMPT, max_tokens=2000)
        try:
            claims = extract_json(text_of(message))
            problems = validate_structure(claims)
        except ValueError:
            claims, problems = [], ["output was not valid JSON"]
    audit_log({"event": "transcript_agent", "file": doc["file"], "claims": len(claims), "problems": problems})
    if problems:
        raise RuntimeError(f"transcript agent failed for {doc['file']}: {problems}")
    return [{**c, "file": doc["file"]} for c in claims]