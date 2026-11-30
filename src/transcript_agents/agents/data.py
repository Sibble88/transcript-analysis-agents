"""
agents/data.py: the data agent. This one is a TRUE agent: a model with a tool and a loop.

What it does: reads the numeric and trend claims, decides which data series and years are needed to check
them, and calls get_series (a third-party API in live mode). It does NOT judge the claims.

Key design point: the numbers come from the tool result, captured by OUR code in `datasets`.
The model never retypes data, so it cannot alter or invent a number. The model's text is only a short note.
"""

import json

from transcript_agents.infra.audit import audit_log
from transcript_agents.infra.common import call_model, text_of
from transcript_agents.infra.data_tools import available_series, data_mode, get_series, tool_definition

MAX_STEPS = 5  # a loop guard: an agent must never loop forever or run up cost

SYSTEM_PROMPT = """
You are the data agent for a fictional investment management firm. You receive claims made by experts in interviews.
Decide which data series and which years are needed to check those claims, then fetch them with get_series.
Rules:
- Use only the series listed in the get_series tool description. Request the smallest range that covers the claims.
- Call the tool as few times as needed.
- Do not judge whether any claim is true, and do not repeat or restate any numbers.
- When you are done, reply with a short note (2 or 3 sentences): which series and years you fetched and why,
  and which claims no available series can check.
"""


def run_data_agent(claims: list[dict]) -> dict:
    """Return {'datasets': [...fetched by code...], 'note': the agent's short note}."""
    checkable = [c for c in claims if c.get("claim_type") in ("numeric", "trend")]
    listing = "\n".join(f"- {c['claim']}" for c in checkable)
    messages = [{"role": "user", "content": f"Claims to check:\n{listing}"}]
    tools = [tool_definition()]
    datasets = []

    message = call_model(messages, system=SYSTEM_PROMPT, tools=tools, max_tokens=1000)
    for _ in range(MAX_STEPS):
        if message.stop_reason != "tool_use":
            break
        results = []
        for block in message.content:
            if block.type != "tool_use":
                continue
            try:
                rows = get_series(**block.input)
                datasets.append({"series_id": block.input["series_id"], "start": block.input["start"],
                                 "end": block.input["end"], "rows": rows})  # captured by CODE, not the model
                content = json.dumps(rows)
            except (ValueError, RuntimeError, TypeError, KeyError) as e:
                content = json.dumps({"error": str(e)})  # the model sees the error and can correct itself
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": content})
        messages.append({"role": "assistant", "content": message.content})
        messages.append({"role": "user", "content": results})
        message = call_model(messages, system=SYSTEM_PROMPT, tools=tools, max_tokens=1000)

    note = text_of(message)
    audit_log({"event": "data_agent", "mode": data_mode(), "available": sorted(available_series()),
               "fetched": [{"series_id": d["series_id"], "start": d["start"], "end": d["end"], "rows": len(d["rows"])} for d in datasets]})
    return {"datasets": datasets, "note": note}