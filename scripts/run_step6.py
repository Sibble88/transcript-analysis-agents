"""run_step6.py: fact-check every claim against the data and the internal note."""

import json
from collections import Counter

from transcript_agents.infra.data_io import load_documents
from transcript_agents.infra.data_tools import SERIES
from transcript_agents.agents.factcheck import run_factcheck

with open("output/claims.json") as f:
    claims = json.load(f)
with open("output/data.json") as f:
    data = json.load(f)

dataset = data["datasets"][0]  # this prototype fact-checks against the first fetched series
meta = SERIES.get(dataset["series_id"], {})
series_info = f"{dataset['series_id']}: {meta.get('description', 'unknown')}, {meta.get('units', '')}, {meta.get('frequency', '')}"
print("DATA SERIES:", series_info, "\n")

note_doc = load_documents("internal")[0]
results = run_factcheck(claims, dataset["rows"], note_doc, series_info)

for r in results:
    print(f"[{r['index']:>2}] {r['label']:<17} {r['claim']}")
    print(f"       {r['explanation']}")
    if r["evidence"]:
        print(f"       evidence (computed by code): {r['evidence']}")
print("\nSUMMARY:", dict(Counter(r["label"] for r in results)))

with open("output/factcheck.json", "w") as f:
    json.dump(results, f, indent=2)
print("saved output/factcheck.json")