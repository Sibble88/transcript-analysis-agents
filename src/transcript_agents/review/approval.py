"""
review/approval.py: the human checkpoint.

What it does: shows a person the brief, its validation status, and the claims that need a closer look, then
records who decided, what they decided, and why. Nothing is saved as approved without this.

Rules (enforced in code, not left to the model):
  - a reviewer name is required
  - a brief that is empty cannot be approved
  - a brief that failed validation (needs_review) can only be approved by typing "override" AND giving a reason
"""

import time
from collections import Counter

from transcript_agents.review.details import compared_with, load_note_lines, match_line, why, worth_a_closer_look
from transcript_agents.verify.fact_sheet import evidence_type


def _card(r: dict, claims, note_lines: dict) -> list[str]:
    """One stacked card for a claim worth a closer look. Every lookup tolerates missing fields."""
    i = r.get("index")
    claim = claims[i] if claims and isinstance(i, int) and 0 <= i < len(claims) else {}
    flag = f" ({r['band_note']})" if r.get("band_flag") and r.get("band_note") else ""
    lines = [f"  [{i}] {r.get('label')}: {r.get('claim') or claim.get('claim', '')}{flag}",
             f"      evidence:  {evidence_type(r.get('sources') or [])}",
             f"      quote:     \"{r.get('quote') or claim.get('quote', '(missing)')}\""]
    if claim.get("file"):
        lines.append(f"      source:    {claim['file']} line {claim.get('line', '?')}")
    lines.append(f"      compared:  {compared_with(r, note_lines)}")
    match = match_line(r.get("band"))
    if match:
        lines.append(f"      match:     {match}")
    lines.append(f"      why:       {why(r) or '(none)'}")
    return lines


def review_summary(draft: dict, results: list[dict], claims=None, draft_csv=None, note_lines=None) -> str:
    """The text a reviewer sees. `claims` adds each quote's source file and line; `draft_csv` names the full-detail file."""
    note_lines = load_note_lines() if note_lines is None else note_lines
    counts = dict(Counter(r["label"] for r in results))
    lines = ["", "=== BRIEF FOR REVIEW ===", f"status: {draft['status']}"]
    if draft.get("retry_reasons"):
        lines.append(f"the first draft failed validation and was regenerated: {draft['retry_reasons']}")
    lines += ["", draft["brief"] or "(no brief)", "", f"label counts: {counts}", "", "claims worth a closer look:"]
    cards = [r for r in results if worth_a_closer_look(r)]  # older saved results have no band_flag
    for r in cards:
        lines += _card(r, claims, note_lines) + [""]
    if not cards:
        lines += ["  none", ""]
    unverifiable = sum(1 for r in results if r["label"] == "UNVERIFIABLE")
    lines.append(f"{unverifiable} UNVERIFIABLE claims are not listed here: the data and the note cannot check them.")
    if draft_csv:
        lines.append(f"Full details: {draft_csv}. The row index matches the [n] numbers in the brief.")
    return "\n".join(lines)


def _record(approved, reviewer, note, draft, override=False, reason=None):
    return {"approved": approved, "reviewer": reviewer, "note": note, "override": override,
            "status_at_decision": draft["status"], "reason": reason, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}


def approve_brief(draft: dict, results: list[dict], input_fn=input, output_fn=print, claims=None, draft_csv=None,
                  note_lines=None) -> dict:
    """Ask a person to approve or reject. input_fn and output_fn can be replaced in tests."""
    if not draft.get("brief"):
        return _record(False, "", "", draft, reason="there is no brief to approve")
    output_fn(review_summary(draft, results, claims=claims, draft_csv=draft_csv, note_lines=note_lines))
    reviewer = input_fn("Your name: ").strip()
    if not reviewer:
        return _record(False, "", "", draft, reason="a reviewer name is required")

    if draft["status"] == "needs_review":
        output_fn("WARNING: this brief failed automatic validation.")
        if input_fn('Type "override" to approve anyway, or press Enter to reject: ').strip().lower() != "override":
            return _record(False, reviewer, "", draft, reason="rejected")
        note = input_fn("Why are you overriding? (required): ").strip()
        if not note:
            return _record(False, reviewer, "", draft, reason="an override needs a written reason")
        return _record(True, reviewer, note, draft, override=True)

    if input_fn("Approve this brief? (y/n): ").strip().lower() != "y":
        return _record(False, reviewer, "", draft, reason="rejected")
    note = input_fn("Note (optional, no sensitive details): ").strip()
    return _record(True, reviewer, note, draft)