"""run_step4.py: run the data agent on the extracted claims and save the fetched data."""

import json

from transcript_agents.agents.data import run_data_agent
from transcript_agents.infra.data_tools import data_mode

with open("output/claims.json") as f:
    claims = json.load(f)

print(f"data mode: {data_mode()} (set DATA_MODE=live in env/.env to use the real FRED API)\n")
result = run_data_agent(claims)

for d in result["datasets"]:
    rows = d["rows"]
    print(f"{d['series_id']} {d['start']} to {d['end']}: {len(rows)} rows, first {rows[0]}, last {rows[-1]}")
print("\nagent note:", result["note"])

with open("output/data.json", "w") as f:
    json.dump(result, f, indent=2)
print("\nsaved output/data.json")