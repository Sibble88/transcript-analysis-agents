"""
review/details.py: shared plain-code helpers that describe a fact-check result for a person.

The review screen (approval.py) and the files (outputs.py) show the same things: what a claim was compared with,
how close it was, and why it was labeled that way. This module builds those pieces once so they cannot drift apart.
No model is involved. Every lookup uses .get(), because results saved before the match band existed have no band fields.
"""

from transcript_agents.infra.data_io import load_documents

LOOK_CLOSER = {"PARTLY_SUPPORTED", "CONTRADICTED", "NEEDS_REVIEW"}
SCREEN_NOTE_LIMIT = 120   # characters of a cited note line shown on the review screen and in the brief table
FILE_NOTE_LIMIT = 200     # characters of a cited note line written to the CSV
WHY_LIMIT = 240           # characters of the explanation shown on the review screen and in the brief table


def truncate(text, limit: int) -> str:
    """One line of text, cut to about `limit` characters with '...' when it was longer."""
    text = " ".join(str(text if text is not None else "").split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def load_note_lines() -> dict:
    """{line number: text} of the internal note, or {} if it cannot be loaded (then only line numbers are shown)."""
    try:
        return dict(load_documents("internal")[0]["lines"])
    except (OSError, ValueError, KeyError, IndexError):
        return {}


def worth_a_closer_look(r: dict) -> bool:
    """PARTLY_SUPPORTED, CONTRADICTED, NEEDS_REVIEW, or flagged by the match band. UNVERIFIABLE is only ever counted."""
    if r.get("label") == "UNVERIFIABLE":
        return False
    return r.get("label") in LOOK_CLOSER or bool(r.get("band_flag"))


def cited_note_lines(r: dict) -> list[int]:
    return [int(s[5:]) for s in r.get("sources") or [] if isinstance(s, str) and s.startswith("note:") and s[5:].isdigit()]


def compared_with(r: dict, note_lines: dict, limit: int = SCREEN_NOTE_LIMIT) -> str:
    """Each cited fact key with its value, and each cited internal-note line with its (truncated) text."""
    parts = []
    evidence = r.get("evidence") or {}
    for s in r.get("sources") or []:
        if isinstance(s, str) and s.startswith("fact:"):
            key = s[5:]
            parts.append(f"{key} = {evidence[key]}" if key in evidence else key)
    for n in cited_note_lines(r):
        text = note_lines.get(n)
        parts.append(f'note line {n}: "{truncate(text, limit)}"' if text else f"note line {n}")
    return "; ".join(parts) if parts else "nothing cited"


def note_text(r: dict, note_lines: dict, limit: int = FILE_NOTE_LIMIT) -> str:
    """The text of each cited note line, for the CSV (empty if no note line is cited or the note could not be loaded)."""
    return " | ".join(truncate(note_lines[n], limit) for n in cited_note_lines(r) if note_lines.get(n))


def _value(v: float, unit: str) -> str:
    return f"{v:.2f}x" if unit == "%" else f"{v:.1f}%"   # a multiple ("doubled") shows as a ratio, a percent claim as a percent


def _spread(v: float, unit: str) -> str:
    return f"{v:.1f}%" if unit == "%" else f"{v:.1f} pts"


def has_band(band) -> bool:
    return bool(band) and band.get("band") in ("WITHIN", "OUTSIDE", "OPPOSITE")


def claimed_vs_actual(band) -> str:
    if not has_band(band):
        return "n/a"
    return f"claimed {_value(band['claimed'], band['unit'])}, actual {_value(band['actual'], band['unit'])}"


def match_line(band):
    """For the review card: 'OUTSIDE: claimed -40.0%, actual -35.9%, gap 4.1 pts, tolerance 4.0 pts'. None if no band applies."""
    if not has_band(band):
        return None
    return (f"{band['band']}: {claimed_vs_actual(band)}, gap {_spread(band['gap'], band['unit'])}, "
            f"tolerance {_spread(band['tolerance'], band['unit'])}")


def why(r: dict, limit: int = WHY_LIMIT) -> str:
    """The explanation (for NEEDS_REVIEW this is the stored failure reason), plus the band note when flagged."""
    text = truncate(r.get("explanation", ""), limit)
    if r.get("band_flag") and r.get("band_note"):
        text = f"{text} [{r['band_note']}]" if text else r["band_note"]
    return text
