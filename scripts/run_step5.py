"""run_step5.py: run the code checks on the extracted claims, then prove the checks can fail."""

import json

from transcript_agents.verify.checks import check_claim_numbers, check_quotes, unsupported_numbers
from transcript_agents.infra.data_io import load_documents

with open("output/claims.json") as f:
    claims = json.load(f)
docs = load_documents("transcripts")

quote_results = check_quotes(claims, docs)
number_results = check_claim_numbers(claims)

print(f"QUOTE CHECK: {sum(r['ok'] for r in quote_results)} of {len(quote_results)} quotes are verbatim and on the stated line")
for r in quote_results:
    if not r["ok"]:
        print(f"  FAIL {r['file']} line {r['line']}: {r['problem']} | {r['quote']!r}")
print(f"NUMBER CHECK: {sum(r['ok'] for r in number_results)} of {len(number_results)} claims have their numbers in the quote")
for r in number_results:
    if not r["ok"]:
        print(f"  FAIL {r['file']} line {r['line']}: {r['problem']}")

# Self-test: a checker is only trustworthy if it can fail. These tampered claims MUST be caught.
base = claims[0]
tampered = [
    {**base, "quote": base["quote"].replace("25 to 30", "35 to 40")},   # changed numbers
    {**base, "line": base["line"] + 2},                                  # wrong line
    {**base, "file": "expert_99.md"},                                    # wrong file
]
caught = [not r["ok"] for r in check_quotes(tampered, docs)]
print(f"\nSELF-TEST: tampered claims caught: {caught} (all three must be True)")
print("unsupported numbers demo:", unsupported_numbers("Prices rose 117 percent to 3.9 and then fell 36 percent to 2.5 in 2024", [1.8, 3.9, 2.5, 117]))