"""run_step8.py: a person reviews the brief, and approved results are saved as brief.md and results.csv.

Run run_step7.py first. This step makes NO model calls.
"""

import json

from transcript_agents.review.approval import approve_brief
from transcript_agents.infra.audit import audit_log
from transcript_agents.review.outputs import write_outputs

with open("output/brief_draft.json") as f:
    draft = json.load(f)
with open("output/claims.json") as f:
    claims = json.load(f)
with open("output/factcheck.json") as f:
    results = json.load(f)

approval = approve_brief(draft, results)
written = write_outputs(draft, claims, results, approval)
audit_log({"event": "approval", "approved": approval["approved"], "reviewer": approval["reviewer"],
           "override": approval["override"], "files": written})

if approval["approved"]:
    print("\nApproved. Saved:", ", ".join(written))
else:
    print(f"\nNot approved ({approval['reason']}). Nothing was saved.")