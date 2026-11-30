"""
verify/fact_sheet.py: computes facts from the data. No model is involved.

What it does: turns the fetched quarterly rows into a "fact sheet": first, last, peak, percent changes,
annual averages, and whether prices rose every quarter in a year.

Why it exists: models are unreliable at arithmetic. Code computes every derived number exactly, so each
figure in the final brief has a traceable source and calculation. The fact-check agent may only cite these.
"""


def _pct(a: float, b: float) -> float:
    """Percent change from a to b, rounded to one decimal."""
    return round((b / a - 1) * 100, 1)


def compute_facts(rows: list[dict]) -> dict:
    """Return a flat dict like {'peak.value': 3.9, 'change_first_to_peak_pct': 116.7, 'rose_every_quarter.2023': False}."""
    rows = sorted(rows, key=lambda r: r["period"])
    first, last = rows[0], rows[-1]
    peak = max(rows, key=lambda r: r["value"])
    trough = min(rows, key=lambda r: r["value"])
    facts = {
        "first.period": first["period"], "first.value": first["value"],
        "last.period": last["period"], "last.value": last["value"],
        "peak.period": peak["period"], "peak.value": peak["value"],
        "trough.period": trough["period"], "trough.value": trough["value"],
        "change_first_to_peak_pct": _pct(first["value"], peak["value"]),
        "change_peak_to_last_pct": _pct(peak["value"], last["value"]),
    }
    by_year = {}
    for r in rows:
        by_year.setdefault(r["period"][:4], []).append(r)
    averages = {y: round(sum(x["value"] for x in rs) / len(rs), 3) for y, rs in by_year.items()}
    for y, avg in averages.items():
        facts[f"annual_average.{y}"] = avg
    years = sorted(averages)
    for prev, cur in zip(years, years[1:]):
        facts[f"annual_average_change_pct.{cur}"] = _pct(averages[prev], averages[cur])
    for prev_row, row in zip(rows, rows[1:]):
        facts[f"quarter_change_pct.{row['period']}"] = _pct(prev_row["value"], row["value"])
    for y, rs in by_year.items():
        if len(rs) >= 2:
            facts[f"rose_every_quarter.{y}"] = all(b["value"] > a["value"] for a, b in zip(rs, rs[1:]))
    return facts


def fact_sheet_text(facts: dict) -> str:
    return "\n".join(f"{k}: {v}" for k, v in facts.items())

def evidence_type(sources: list) -> str:
    """Where did the support come from? Lets a reader tell 'backed by data' from 'consistent with an internal note'."""
    has_data = any(x.startswith("fact:") for x in sources)
    has_note = any(x.startswith("note:") for x in sources)
    if has_data and has_note:
        return "data and internal note"
    return "data" if has_data else "internal note" if has_note else "none"