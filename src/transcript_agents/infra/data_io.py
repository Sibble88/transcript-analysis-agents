"""
infra/data_io.py: loads the fictional transcripts, internal notes, and fixture data.

What it does:
  - load_documents(): reads every .md file in a data folder into a simple structure
  - numbered_text(): formats a document with line numbers so agents can cite exact locations
  - load_fuel_fixture(): reads the fictional fuel price file (used for a dry run with no API key)

Why it exists: loading data is plain code. The model never touches the file system; it only
sees text we choose to give it, and we keep line numbers so every quote can be traced and checked.
"""

import csv
from pathlib import Path

DATA = Path("data")


def load_documents(folder: str) -> list[dict]:
    """Load every .md file in data/<folder> as {'file': name, 'lines': [(line_number, text), ...]}."""
    docs = []
    for path in sorted((DATA / folder).glob("*.md")):
        all_lines = path.read_text().splitlines()
        # WHY enumerate before filtering: blank lines are dropped, but the numbers stay the original ones
        lines = [(i, text) for i, text in enumerate(all_lines, start=1) if text.strip()]
        docs.append({"file": path.name, "lines": lines})
    return docs


def numbered_text(doc: dict) -> str:
    """Format a document with line numbers so agents can cite exact locations."""
    body = "\n".join(f"{n}: {text}" for n, text in doc["lines"])
    return f"FILE: {doc['file']}\n{body}"


def load_fuel_fixture(path: str = "data/fixtures/fuel_prices.csv") -> list[dict]:
    """Read the fictional quarterly fuel prices as [{'period': '2020Q1', 'value': 1.8}, ...]."""
    with open(path, newline="") as f:
        return [{"period": r["period"], "value": float(r["jet_fuel_usd_per_gallon"])} for r in csv.DictReader(f)]