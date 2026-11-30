"""
infra/data_tools.py: the tool the data agent can call.

What it does: get_series() fetches economic observations. In fixture mode (the default) it reads the
FICTIONAL fixture file. In live mode (DATA_MODE=live) it calls the FRED API (St. Louis Fed) with an API key.
Both modes return the same shape: [{"period": "2022Q2", "value": 3.9}, ...].

Governance built in:
  - ALLOWLIST: only series listed in SERIES can be requested. The model cannot ask for anything else.
  - Inputs are validated (series id, four-digit years) and the result size is capped.
  - The API key is read from the environment, never printed, and never appears in error messages.
"""

import os
import re

import requests

from transcript_agents.infra.data_io import load_fuel_fixture

SERIES = {
    "FIXTURE_JET_FUEL": {"description": "FICTIONAL quarterly jet fuel price (test fixture)",
                         "units": "USD per gallon", "frequency": "quarterly", "live": False},
    "MJFUELUSGULF": {"description": "Kerosene-Type Jet Fuel Prices, U.S. Gulf Coast (FRED, monthly series averaged to quarters)",
                     "units": "USD per gallon", "frequency": "quarterly average", "live": True},
}
MAX_ROWS = 200
FRED_URL = "https://api.stlouisfed.org/fred/series/observations"


def data_mode() -> str:
    return "live" if os.getenv("DATA_MODE", "fixture").lower() == "live" else "fixture"


def available_series() -> dict:
    """Only the series for the current mode. WHY: least privilege, the model sees and can use only these."""
    live = data_mode() == "live"
    return {sid: meta for sid, meta in SERIES.items() if meta["live"] == live}


def _quarter(date_str: str) -> str:
    year, month = int(date_str[:4]), int(date_str[5:7])
    return f"{year}Q{(month - 1) // 3 + 1}"


def get_series(series_id: str, start: str, end: str) -> list[dict]:
    """Return observations for one allowed series between two four-digit years (inclusive)."""
    allowed = available_series()
    if series_id not in allowed:
        raise ValueError(f"series_id must be one of {sorted(allowed)}")
    if not (re.fullmatch(r"\d{4}", str(start)) and re.fullmatch(r"\d{4}", str(end))):
        raise ValueError("start and end must be four-digit years like 2020")
    if int(start) > int(end):
        raise ValueError("start must not be after end")

    if not allowed[series_id]["live"]:
        rows = [r for r in load_fuel_fixture() if int(start) <= int(r["period"][:4]) <= int(end)]
        return rows[:MAX_ROWS]

    key = os.getenv("FRED_API_KEY")
    if not key:
        raise RuntimeError("FRED_API_KEY is not set")
    if not re.fullmatch(r"[a-z0-9]{32}", key):
        raise RuntimeError("FRED_API_KEY does not look right (expected 32 lowercase letters and digits)")
    try:
        resp = requests.get(FRED_URL, params={
            "series_id": series_id, "api_key": key, "file_type": "json",
            "observation_start": f"{start}-01-01", "observation_end": f"{end}-12-31",
            "frequency": "q", "aggregation_method": "avg"}, timeout=15)
        status = resp.status_code
        if status != 200:
            raise RuntimeError(f"FRED returned HTTP {status}")  # WHY only the code: the URL contains the key
        observations = resp.json()["observations"]
    except requests.RequestException as e:
        raise RuntimeError(f"FRED request failed: {type(e).__name__}") from None
    rows = []
    for o in observations:
        if o["value"] in (".", "", None):  # FRED marks missing values with "."
            continue
        rows.append({"period": _quarter(o["date"]), "value": round(float(o["value"]), 3)})
    return rows[:MAX_ROWS]


def tool_definition() -> dict:
    listing = "; ".join(f"{sid} ({m['description']}, {m['units']}, {m['frequency']})" for sid, m in available_series().items())
    return {
        "name": "get_series",
        "description": ("Fetch economic data observations for one series between two years. "
                        f"Available series: {listing}. Returns a list of {{period, value}} rows."),
        "input_schema": {
            "type": "object",
            "properties": {
                "series_id": {"type": "string", "description": "One of the available series ids"},
                "start": {"type": "string", "description": "Four-digit start year, for example 2020"},
                "end": {"type": "string", "description": "Four-digit end year, for example 2024"},
            },
            "required": ["series_id", "start", "end"],
        },
    }