"""
infra/audit.py: a simple audit trail.

What it does: appends one JSON line per event (a timestamp plus whatever we pass in).
Why it exists: every agent call and every decision should be traceable afterward. We log only
what is safe to store: never API keys, and never the full raw documents.
"""

import json
import time


def audit_log(entry: dict, path: str = "audit_log.jsonl"):
    """Append one JSON line to the audit log."""
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")