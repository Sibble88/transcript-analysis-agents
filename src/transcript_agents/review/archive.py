"""
review/archive.py: keep a record of every run, approved or rejected, so nothing is lost when output/ is overwritten.

Each run gets its own folder, runs/<timestamp>/, holding:
  - brief_draft.json   the draft and its validation status
  - approval.json      the decision itself (who, approved or rejected, and why)
  - claims.json, data.json, factcheck.json   the results the run used
  - brief.md, results.csv                    only if a person approved
  - results_draft.csv                        if it still exists (a rejected run keeps it, so every run has a CSV)
  - run_info.json      a short summary: data series, refresh flag, status, and the files saved
runs/ is ignored by Git. To publish a run as a sample, use make_sample.py.
"""

import json
import os
import shutil
import time

CACHED = ["claims.json", "data.json", "factcheck.json", "results_draft.csv"]


def archive_run(draft: dict, approval: dict, written: list[str], out_dir: str = "output", runs_dir: str = "runs",
                refresh: bool = False) -> str:
    """Save this run in a new timestamped folder and return its path."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder, n = f"{runs_dir}/{stamp}", 2
    while os.path.exists(folder):  # two runs in the same second must not overwrite each other
        folder, n = f"{runs_dir}/{stamp}-{n}", n + 1
    os.makedirs(folder)

    def dump(name, obj):
        with open(f"{folder}/{name}", "w") as f:
            json.dump(obj, f, indent=2)

    dump("brief_draft.json", draft)
    dump("approval.json", approval)  # written from the record itself, so a rejection is saved too
    for name in CACHED:
        if os.path.exists(f"{out_dir}/{name}"):
            shutil.copy(f"{out_dir}/{name}", folder)
    for path in written:
        if os.path.basename(path) != "approval.json":  # brief.md and results.csv
            shutil.copy(path, folder)

    series = []
    if os.path.exists(f"{folder}/data.json"):
        with open(f"{folder}/data.json") as f:
            series = [d["series_id"] for d in json.load(f)["datasets"]]
    dump("run_info.json", {"ts": stamp, "approved": approval.get("approved"), "reviewer": approval.get("reviewer"),
                           "status": draft.get("status"), "data_series": series, "refresh": refresh,
                           "tool_calls": draft.get("tool_calls", []),
                           "files": sorted(os.listdir(folder) + ["run_info.json"])})
    return folder