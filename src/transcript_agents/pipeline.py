"""
pipeline.py: the specialists, exposed as tools the orchestrator can call.

What it does: wraps the transcript agent, the quote check, the data agent, and the fact-check agent as four
functions. Each one returns a COMPACT summary, so the orchestrator's context stays small.

Two design points:
  - CACHING: if output/claims.json, data.json, or factcheck.json already exist, they are reused unless refresh=True.
    That makes runs fast and cheap, and it means you can re-run the orchestrator without re-paying for the specialists.
  - ORDER GUARD: fetch_data needs claims, and fact_check needs claims and data. Out-of-order calls return an
    error message, enforced by code, not by trusting the model.
"""

import json
import os
from collections import Counter

from transcript_agents.verify.checks import check_quotes
from transcript_agents.agents.data import run_data_agent
from transcript_agents.infra.data_io import load_documents
from transcript_agents.infra.data_tools import SERIES
from transcript_agents.verify.fact_sheet import evidence_type
from transcript_agents.agents.factcheck import run_factcheck
from transcript_agents.agents.transcript import extract_claims

OUT = "output"

TOOL_DEFINITIONS = [
    {"name": "extract_claims", "description": "Run the transcript agent: extract checkable claims, with exact quotes and line numbers, from all expert transcripts. Returns counts only.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "verify_quotes", "description": "Code check: confirm every extracted quote appears word for word on its stated line. Needs extract_claims first.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "fetch_data", "description": "Run the data agent: fetch the public data needed to check the claims. Needs extract_claims first. Returns a summary of what was fetched.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "fact_check", "description": "Run the fact-check agent: label every claim SUPPORTED, PARTLY_SUPPORTED, CONTRADICTED, or UNVERIFIABLE, with evidence. Needs extract_claims and fetch_data first. Returns the results and label counts.",
     "input_schema": {"type": "object", "properties": {}}},
]


class Pipeline:
    def __init__(self, refresh: bool = False):
        self.refresh = refresh
        self.docs = load_documents("transcripts")
        self.note_doc = load_documents("internal")[0]
        self.claims = None
        self.data = None
        self.results = None
        self.called = set()  # tools that already ran successfully in this session

    def _load(self, name):
        path = f"{OUT}/{name}.json"
        if not self.refresh and os.path.exists(path):
            with open(path) as f:
                return json.load(f)
        return None

    def _save(self, name, obj):
        os.makedirs(OUT, exist_ok=True)
        with open(f"{OUT}/{name}.json", "w") as f:
            json.dump(obj, f, indent=2)

    def extract_claims(self) -> dict:
        claims = self._load("claims")
        cached = claims is not None
        if not cached:
            claims = [c for doc in self.docs for c in extract_claims(doc)]
            self._save("claims", claims)
        self.claims = claims
        return {"cached": cached, "claims": len(claims), "by_type": dict(Counter(c["claim_type"] for c in claims))}

    def verify_quotes(self) -> dict:
        if self.claims is None:
            return {"error": "call extract_claims first"}
        results = check_quotes(self.claims, self.docs)
        failed = [f"{r['file']} line {r['line']}: {r['problem']}" for r in results if not r["ok"]]
        return {"checked": len(results), "passed": len(results) - len(failed), "failed": failed}

    def fetch_data(self) -> dict:
        if self.claims is None:
            return {"error": "call extract_claims first"}
        data = self._load("data")
        cached = data is not None
        if not cached:
            data = run_data_agent(self.claims)
            self._save("data", data)
        if not data["datasets"]:
            return {"error": "the data agent fetched no data"}
        self.data = data
        d = data["datasets"][0]
        return {"cached": cached, "series_id": d["series_id"], "years": f"{d['start']} to {d['end']}",
                "rows": len(d["rows"]), "first_period": d["rows"][0]["period"], "last_period": d["rows"][-1]["period"]}

    def series_info(self) -> str:
        d = self.data["datasets"][0]
        meta = SERIES.get(d["series_id"], {})
        return f"{d['series_id']}: {meta.get('description', 'unknown')}, {meta.get('units', '')}, {meta.get('frequency', '')}"

    def fact_check(self) -> dict:
        if self.claims is None:
            return {"error": "call extract_claims first"}
        if self.data is None:
            return {"error": "call fetch_data first"}
        results = self._load("factcheck")
        cached = results is not None
        if not cached:
            results = run_factcheck(self.claims, self.data["datasets"][0]["rows"], self.note_doc, self.series_info())
            self._save("factcheck", results)
        self.results = results
        return {"cached": cached, "total_claims": len(results), "summary": dict(Counter(r["label"] for r in results)),
                "results": [{"index": r["index"], "label": r["label"], "claim": r["claim"], "quote": r["quote"],
                             "explanation": r["explanation"], "evidence": r["evidence"],
                             "evidence_type": evidence_type(r["sources"])} for r in results]}

    def call(self, name: str) -> dict:
        """Run one tool by name. Unknown names, repeats, and failures come back as an error the model can read."""
        handlers = {"extract_claims": self.extract_claims, "verify_quotes": self.verify_quotes,
                    "fetch_data": self.fetch_data, "fact_check": self.fact_check}
        if name not in handlers:
            return {"error": f"unknown tool {name}"}
        if name in self.called:  # WHY: with --refresh, a repeat call would pay for the specialists a second time
            return {"error": f"{name} already ran in this session; use its earlier result"}
        try:
            result = handlers[name]()
        except (RuntimeError, ValueError, KeyError) as e:
            return {"error": f"{name} failed: {e}"}
        if "error" not in result:
            self.called.add(name)
        return result