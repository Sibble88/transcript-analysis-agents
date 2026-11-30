"""
review/outputs.py: writes results_draft.csv (before approval) and the approved deliverables: brief.md, results.csv, approval.json.

results_draft.csv is written BEFORE the person is asked to approve, so the review screen can point to full details. It is
marked "DRAFT: not approved". The approved files are written only if a person approved; then results.csv carries the same
columns marked "APPROVED by <reviewer> at <time>", and the draft is removed. A rejected run keeps its draft.

Safeguards:
  - the claims and results must line up (same length, same indexes), or it raises an error
  - CSV cells that start with = + - or @ are prefixed with an apostrophe, so a spreadsheet can never run them as a formula
"""

import csv
import json
import os
from transcript_agents.review.details import (FILE_NOTE_LIMIT, claimed_vs_actual, compared_with, load_note_lines, note_text, why,
                                              worth_a_closer_look)
from transcript_agents.verify.fact_sheet import evidence_type
from transcript_agents.verify.match_band import match_summary

# results.csv keeps its original column order; newer columns are only ever appended
FIELDS = ["index", "label", "evidence_type", "claim_type", "claim", "quote", "file", "line", "speaker", "explanation", "evidence",
          "match_band", "claimed", "actual", "tolerance", "gap", "band_flag", "rules_version",
          "cited_sources", "note_text", "review_status"]
DRAFT_STATUS = "DRAFT: not approved"

def _safe_cell(value):
    """Guard against spreadsheet formula injection: text starting with = + - @ is shown as text."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _num(value):
    """Numbers stay numbers (rounded to 2 decimals), so a negative value is not mistaken for a formula; missing is empty."""
    return round(value, 2) if isinstance(value, (int, float)) and not isinstance(value, bool) else ""


def _band_columns(r: dict) -> dict:
    """Match-band columns. Results saved before this feature have no band fields, so every lookup uses .get()."""
    band = r.get("band") or {}
    return {"match_band": band.get("band", ""), "claimed": _num(band.get("claimed")), "actual": _num(band.get("actual")),
            "tolerance": _num(band.get("tolerance")), "gap": _num(band.get("gap")),
            "band_flag": r["band_flag"] if "band_flag" in r else "", "rules_version": r.get("rules_version", ""),
            "match": match_summary(r.get("band"))}


def _md_cell(value) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _check_aligned(claims: list[dict], results: list[dict]) -> None:
    if len(claims) != len(results) or any(r["index"] != i for i, r in enumerate(results)):
        raise ValueError("claims and results do not line up; rerun the fact-check")


def _rows(claims: list[dict], results: list[dict], note_lines: dict) -> list[dict]:
    rows = []
    for r in results:
        c = claims[r["index"]]
        rows.append({"index": r["index"], "label": r["label"], "evidence_type": evidence_type(r["sources"]), "claim_type": c["claim_type"],
                     "claim": c["claim"], "quote": c["quote"], "file": c["file"], "line": c["line"], "speaker": c["speaker"],
                     "explanation": r["explanation"], "evidence": json.dumps(r["evidence"]) if r["evidence"] else "", **_band_columns(r),
                     "cited_sources": "; ".join(r["sources"]), "note_text": note_text(r, note_lines, FILE_NOTE_LIMIT)})
    return rows


def _write_csv(path: str, rows: list[dict], status: str) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")  # "match" is for the brief table only
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _safe_cell(v) for k, v in {**row, "review_status": status}.items()})


def write_draft(draft: dict, claims: list[dict], results: list[dict], out_dir: str = "output", note_lines=None) -> str:
    """ALWAYS write results_draft.csv (marked as not approved) so a reviewer, and a rejected run, can see every row.
    Returns its path. Raises ValueError if claims and results do not line up, or OSError if the file cannot be written."""
    _check_aligned(claims, results)
    os.makedirs(out_dir, exist_ok=True)
    path = f"{out_dir}/results_draft.csv"
    _write_csv(path, _rows(claims, results, load_note_lines() if note_lines is None else note_lines), DRAFT_STATUS)
    return path


def _closer_look_table(rows: list[dict], results: list[dict], note_lines: dict) -> list[str]:
    flagged = [(row, r) for row, r in zip(rows, results) if worth_a_closer_look(r)]
    if not flagged:
        return ["## Claims worth a closer look", "", "None."]
    out = ["## Claims worth a closer look", "", "| # | Label | Quote | Compared with | Claimed vs actual | Why |", "|---|---|---|---|---|---|"]
    for row, r in flagged:
        cells = [row["index"], row["label"], row["quote"], compared_with(r, note_lines), claimed_vs_actual(r.get("band")), why(r)]
        out.append("| " + " | ".join(_md_cell(c) for c in cells) + " |")
    return out


def write_outputs(draft: dict, claims: list[dict], results: list[dict], approval: dict, out_dir: str = "output",
                  note_lines=None) -> list[str]:
    """Write brief.md, results.csv, and approval.json. Returns the files written (empty if not approved).
    On success the unapproved results_draft.csv is removed, so only the approved CSV remains."""
    if not approval.get("approved"):
        return []
    _check_aligned(claims, results)
    os.makedirs(out_dir, exist_ok=True)
    note_lines = load_note_lines() if note_lines is None else note_lines

    rows = _rows(claims, results, note_lines)
    status = f"APPROVED by {approval['reviewer']} at {approval['ts']}" + (" (override)" if approval.get("override") else "")
    _write_csv(f"{out_dir}/results.csv", rows, status)

    md = ["# Expert call brief", "",
          "*Built on fictional transcripts. Every quote and number was verified by code; labels were reviewed by a person.*", "",
          f"- **Approved by:** {approval['reviewer']}",
          f"- **Approved at:** {approval['ts']}",
          f"- **Validation status when approved:** {draft['status']}" + (" (human override)" if approval.get("override") else ""),
          f"- **Note:** {approval['note'] or 'none'}", "", "## Brief", "", draft["brief"], "",
          "## Fact-check results", "", "| # | Label | Match | Evidence type | Claim | Evidence | Source |", "|---|---|---|---|---|---|---|"]
    for row in rows:
        md.append(f"| {row['index']} | {row['label']} | {_md_cell(row['match'])} | {row['evidence_type']} | {_md_cell(row['claim'])} | {_md_cell(row['evidence'] or 'n/a')} | {row['file']} line {row['line']} |")
    md += ["", *_closer_look_table(rows, results, note_lines)]
    with open(f"{out_dir}/brief.md", "w") as f:
        f.write("\n".join(md) + "\n")
    with open(f"{out_dir}/approval.json", "w") as f:
        json.dump(approval, f, indent=2)
    if os.path.exists(f"{out_dir}/results_draft.csv"):  # only after everything above was written successfully
        os.remove(f"{out_dir}/results_draft.csv")
    return [f"{out_dir}/brief.md", f"{out_dir}/results.csv", f"{out_dir}/approval.json"]
