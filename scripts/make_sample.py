"""
make_sample.py: copy an approved run into examples/sample_output/, but only if it is safe to publish.

Refuses unless ALL of these hold:
  - the results came from the FICTIONAL fixture data (not live FRED data)
  - a person approved the brief (approval.json says approved)
  - none of the three files contains something shaped like an API key
Then it shows you the reviewer name and note, and asks you to confirm before copying anything.
This step makes no model calls.

Run:  python scripts/make_sample.py
"""

import json
import os
import re
import shutil
import sys

FILES = ["brief.md", "results.csv", "approval.json"]
KEY_PATTERNS = [r"sk-ant-[A-Za-z0-9_-]{10,}", r"\b[a-z0-9]{32}\b", r"api[_-]?key\s*[:=]"]


def make_sample(out_dir="output", dest="examples/sample_output", input_fn=input, output_fn=print) -> int:
    """Returns 0 if copied, 1 if refused or cancelled."""
    needed = FILES + ["data.json"]
    missing = [f for f in needed if not os.path.exists(f"{out_dir}/{f}")]
    if missing:
        output_fn(f"Refused: missing {missing}. Run python -m transcript_agents and approve a brief first.")
        return 1

    with open(f"{out_dir}/data.json") as f:
        series = [d["series_id"] for d in json.load(f)["datasets"]]
    if not series or not all(s.startswith("FIXTURE") for s in series):
        output_fn(f"Refused: this run used {series}, not the fictional fixture. Set DATA_MODE=fixture and run python -m transcript_agents --refresh.")
        return 1

    with open(f"{out_dir}/approval.json") as f:
        approval = json.load(f)
    if not approval.get("approved"):
        output_fn("Refused: the brief was not approved by a person.")
        return 1

    for name in FILES:
        with open(f"{out_dir}/{name}") as f:
            text = f.read()
        if any(re.search(p, text, flags=re.IGNORECASE if "api" in p else 0) for p in KEY_PATTERNS):
            output_fn(f"Refused: {name} contains something shaped like an API key.")
            return 1

    output_fn(f"Series: {series}")
    output_fn(f"Reviewer: {approval.get('reviewer')!r}")
    output_fn(f"Note:     {approval.get('note')!r}")
    if input_fn("Publish these three files as the sample? (y/n): ").strip().lower() != "y":
        output_fn("Cancelled. Nothing was copied.")
        return 1

    os.makedirs(dest, exist_ok=True)
    for name in FILES:
        shutil.copy(f"{out_dir}/{name}", f"{dest}/{name}")
    output_fn(f"Copied {FILES} to {dest}/")
    output_fn("Next: git status, then git add examples/sample_output")
    return 0


if __name__ == "__main__":
    sys.exit(make_sample())
