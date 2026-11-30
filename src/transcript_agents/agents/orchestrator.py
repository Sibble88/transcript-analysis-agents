"""
agents/orchestrator.py: the orchestrator. This is the SECOND true agent: a model with tools and a loop.

What it does: calls the four specialist tools in order, reads their compact results, and writes a short cited brief.
It does not read transcripts or data itself, and it does no arithmetic.

How the brief is validated (plain code, no model):
  - at least 3 claim citations like [2], and every cited index must exist
  - every number must be backed by the fact sheet, the evidence, the label counts, or a claim's quote
  - anything inside double quotes must be an exact excerpt of a transcript
  - at most 8 sentences
One retry with the problems listed. If it still fails, the draft is returned as NEEDS_REVIEW for a person.
"""

import json
import re
from collections import Counter

from transcript_agents.infra.audit import audit_log
from transcript_agents.verify.checks import numbers_in, unsupported_numbers
from transcript_agents.infra.common import call_model, text_of
from transcript_agents.agents.factcheck import PERIOD
from transcript_agents.verify.fact_sheet import compute_facts
from transcript_agents.pipeline import TOOL_DEFINITIONS

MAX_STEPS = 8  # a loop guard: an agent must never loop forever or run up cost
MAX_SENTENCES = 8  # the prompt asks for about 6; code enforces a hard limit

SYSTEM_PROMPT = """
You are the orchestrator for a fictional investment management firm's expert-call analysis. Produce a short brief on what the experts
said and how well public data and internal knowledge support it.

You have four tools. Call them in this order, one at a time: extract_claims, verify_quotes, fetch_data, fact_check.
Call each tool exactly once. Each tool does its own work. You do not read the transcripts or the data yourself.

After fact_check returns, write the brief:
- One paragraph of at most 7 sentences, for a fictional investment management firm.
- Cover the main supported claims, the claims the data contradicts or only partly supports (with the evidence
  values from the tool result), and how many claims could not be verified.
- Cite claim indexes in square brackets, like [2] or [2, 9]. Cite at least 3.
- If you quote an expert, copy the quote exactly, in double quotes.
- Use only numbers that appear in the tool results. Do no arithmetic.
- Treat a claim as true only if its label is SUPPORTED. Check each result's evidence_type: say whether a claim is backed
  by data or only consistent with the internal note, since a note is weaker evidence than data.
Reply with ONLY JSON: {"brief": "..."}
"""

SENTENCE_BREAK = re.compile(r'(?<=[.!?])\s+(?=[A-Z"\[])')
CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def _brief_allowed_numbers(p) -> list[float]:
    facts = compute_facts(p.data["datasets"][0]["rows"])
    allowed = [abs(float(v)) for v in facts.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    allowed += [float(n) for c in p.claims for n in numbers_in(c["quote"])]
    allowed.append(float(len(p.results)))
    allowed += [float(v) for v in Counter(r["label"] for r in p.results).values()]
    for r in p.results:
        allowed += [abs(float(v)) for v in r["evidence"].values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return allowed


def count_sentences(text: str) -> int:
    """An approximate count: good enough to enforce a length limit."""
    return len([s for s in SENTENCE_BREAK.split(text.strip()) if s])


def validate_brief(brief: str, p) -> list[str]:
    problems = []
    n = count_sentences(brief)
    if n > MAX_SENTENCES:
        problems.append(f"too long: {n} sentences, the limit is {MAX_SENTENCES}")
    cites = [int(x) for group in CITATION.findall(brief) for x in re.split(r"\s*,\s*", group)]
    if len(cites) < 3:
        problems.append("cite at least 3 claims with indexes like [2]")
    bad_cites = sorted({c for c in cites if not 0 <= c < len(p.claims)})
    if bad_cites:
        problems.append(f"cited claim indexes that do not exist: {bad_cites}")
    text = PERIOD.sub("", CITATION.sub("", brief))
    bad_numbers = unsupported_numbers(text, _brief_allowed_numbers(p))
    if bad_numbers:
        problems.append(f"numbers not backed by the tool results: {bad_numbers}")
    transcript_text = " ".join(t for d in p.docs for _, t in d["lines"])
    bad_quotes = [q for q in re.findall(r'"([^"]{8,})"', brief) if q.rstrip(".,;") not in transcript_text]
    if bad_quotes:
        problems.append(f"quotes that are not exact transcript excerpts: {bad_quotes}")
    return problems


def _parse_brief(text: str):
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1]).get("brief")
    except ValueError:
        return None


def run_orchestrator(p) -> dict:
    """Return {'brief': str, 'status': 'validated' or 'needs_review', 'problems': [...]}."""
    messages = [{"role": "user", "content": "Produce the brief."}]
    message = call_model(messages, system=SYSTEM_PROMPT, tools=TOOL_DEFINITIONS, max_tokens=2000)
    tool_calls = []
    retried = False
    retry_reasons = []
    brief, problems = None, ["no final brief within the step limit"]

    for _ in range(MAX_STEPS):
        if message.stop_reason == "tool_use":
            results = []
            for block in message.content:
                if block.type != "tool_use":
                    continue
                tool_calls.append(block.name)
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(p.call(block.name))})
            messages.append({"role": "assistant", "content": message.content})
            messages.append({"role": "user", "content": results})
        else:
            brief = _parse_brief(text_of(message))
            if p.results is None:
                problems = ["the brief was written before fact_check ran"]
            elif brief is None:
                problems = ["output was not valid JSON with a brief"]
            else:
                problems = validate_brief(brief, p)
            if not problems or retried:
                break
            retried = True  # one retry, telling the model what was wrong
            retry_reasons = list(problems)  # keep why the first draft failed, for the reviewer and the audit log
            messages.append({"role": "assistant", "content": message.content})
            messages.append({"role": "user", "content": f"The brief had these problems: {problems}. Fix them and reply with ONLY the JSON."})
        message = call_model(messages, system=SYSTEM_PROMPT, tools=TOOL_DEFINITIONS, max_tokens=2000)
    else:
        problems = ["no final brief within the step limit"]  # the loop ran out of steps

    status = "validated" if brief and not problems else "needs_review"
    audit_log({"event": "orchestrator", "tool_calls": tool_calls, "status": status, "problems": problems, "retry_reasons": retry_reasons})
    return {"brief": brief or "", "status": status, "problems": problems, "tool_calls": tool_calls, "retry_reasons": retry_reasons}