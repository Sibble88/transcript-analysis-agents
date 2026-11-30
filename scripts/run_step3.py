"""run_step3.py: run the transcript agent on every transcript and save the claims."""

import json

from transcript_agents.infra.data_io import load_documents
from transcript_agents.agents.transcript import extract_claims

all_claims = []
for doc in load_documents("transcripts"):
    claims = extract_claims(doc)
    print(f"\n{doc['file']}: {len(claims)} claims")
    for c in claims:
        print(f"  line {c['line']:>2} [{c['claim_type']}] {c['claim']}")
        print(f"          quote: \"{c['quote']}\"")
    all_claims.extend(claims)

with open("output/claims.json", "w") as f:
    json.dump(all_claims, f, indent=2)
print(f"\nsaved {len(all_claims)} claims to output/claims.json")