"""run_step7.py: the orchestrator runs the pipeline and writes a validated brief.

By default it REUSES saved results in output/ (cheap). Use --refresh to rerun every specialist.
"""

import json
import sys

from transcript_agents.agents.orchestrator import run_orchestrator
from transcript_agents.pipeline import Pipeline

refresh = "--refresh" in sys.argv
p = Pipeline(refresh=refresh)
print("refresh:", refresh, "(specialists re-run)" if refresh else "(saved results reused)\n")

result = run_orchestrator(p)

print("\ntool calls in order:", result["tool_calls"])
print("status:", result["status"])
if result["problems"]:
    print("problems:", result["problems"])
print("\nBRIEF:\n" + (result["brief"] or "(none)"))

with open("output/brief_draft.json", "w") as f:
    json.dump(result, f, indent=2)
print("\nsaved output/brief_draft.json")