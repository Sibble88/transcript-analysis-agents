"""
cli.py (python -m transcript_agents): the whole flow in one command.

    python -m transcript_agents             # reuse saved specialist results (cheap): orchestrator -> human approval -> outputs
    python -m transcript_agents --refresh   # re-run every specialist first (makes many model calls)

Exit codes: 0 = approved and saved, 2 = not approved (nothing saved), 1 = stopped by an error (nothing saved).

Error handling: the SDK retries transient API errors with backoff. If the API still fails, or a step raises
an error, this stops with a clear message and writes nothing. It never prints a key or a traceback.
"""

import json
import os
import sys
from transcript_agents.review.archive import archive_run

import anthropic

from transcript_agents.review.approval import approve_brief
from transcript_agents.infra.audit import audit_log
from transcript_agents.agents.orchestrator import run_orchestrator
from transcript_agents.review.outputs import write_draft, write_outputs
from transcript_agents.pipeline import Pipeline


def main(argv=None, input_fn=input) -> int:
    argv = sys.argv[1:] if argv is None else argv
    refresh = "--refresh" in argv
    print("refresh:", refresh, "(specialists re-run)" if refresh else "(saved results reused)")

    try:
        p = Pipeline(refresh=refresh)
        result = run_orchestrator(p)
    except anthropic.APIError as e:
        print(f"\nStopped: the model API failed ({type(e).__name__}). Nothing was approved or saved. Try again in a minute.")
        audit_log({"event": "stopped", "reason": type(e).__name__})
        return 1
    except (RuntimeError, ValueError, OSError) as e:
        print(f"\nStopped: {e}. Nothing was approved or saved.")
        audit_log({"event": "stopped", "reason": str(e)[:200]})
        return 1

    os.makedirs("output", exist_ok=True)
    with open("output/brief_draft.json", "w") as f:
        json.dump(result, f, indent=2)
    print("\ntool calls in order:", result["tool_calls"])

    results = p.results or []
    try:  # the full-detail CSV exists BEFORE the person is asked, so the review screen can point to it
        draft_csv = write_draft(result, p.claims or [], results)
    except (OSError, ValueError) as e:
        print(f"\nStopped: {e}. Nothing was approved or saved.")
        audit_log({"event": "stopped", "reason": str(e)[:200]})
        return 1
    approval = approve_brief(result, results, input_fn=input_fn, claims=p.claims or [], draft_csv=draft_csv)
    try:
        written = write_outputs(result, p.claims or [], results, approval)
    except ValueError as e:
        print(f"\nStopped: {e}. Nothing was saved.")
        audit_log({"event": "stopped", "reason": str(e)[:200]})
        return 1
    audit_log({"event": "approval", "approved": approval["approved"], "reviewer": approval["reviewer"],
               "override": approval["override"], "files": written})

    folder = archive_run(result, approval, written, refresh=refresh)  # every run is kept, approved or not
    print(f"\nRun archived in {folder}/")

    if approval["approved"]:
        print("\nApproved. Saved:", ", ".join(written))
        return 0
    print(f"\nNot approved ({approval['reason']}). Nothing was saved.")
    return 2


if __name__ == "__main__":
    sys.exit(main())