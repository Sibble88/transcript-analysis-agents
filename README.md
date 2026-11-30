# transcript-analysis-agents

A multi-agent prototype that turns **fictional** expert-call transcripts and public economic data into a **verified, human-approved brief**. Specialist agents extract claims and fact-check them, an orchestrator agent coordinates the work and writes the brief, plain code verifies every quote and number, and a person approves before anything is saved.

## How it works
1. **Load** the fictional transcripts with line numbers, plus one fictional internal note (plain code).
2. **Transcript agent** extracts checkable claims, each with an exact quote and line number. It never judges truth.
3. **Data agent** (model with a tool): the model chooses which series and years it needs from an allowlist, and my code makes the API call. The model never runs code itself.
4. **Code checks** verify every quote is word for word on its stated line, and compute a fact sheet (percent changes, trends) from the data. No model is involved.
5. **Fact-check agent** labels each claim SUPPORTED, PARTLY_SUPPORTED, CONTRADICTED, or UNVERIFIABLE, citing the fact sheet or the internal note. Opinions are labeled UNVERIFIABLE by code.
6. **Match band (code referee)**: for claims with a percent figure or a word like "doubled", code reads the number from the exact quote and compares it with the fact the fact-check agent cited, right after it labels a batch. The result is WITHIN, OUTSIDE, or OPPOSITE. A label that clearly disagrees triggers the same one retry. Anything still disagreeing is flagged for the reviewer, never changed.
7. **Orchestrator agent** (model with tools and a loop) calls the steps above in order as tools, then writes one short cited brief.
8. **Validate in code**: every number traces to the fact sheet, the evidence, a count, or a quote; citations exist; quotes are exact; length is capped. Retry once, then flag for review.
9. **Human approval**: before asking, code writes `results_draft.csv` (marked DRAFT) and shows a card for each claim worth a closer look: the exact quote, its source line, what it was compared with, the match line, and the reason. A named reviewer then approves or rejects. Only an approved run is saved as `brief.md`, `results.csv` (marked APPROVED, replacing the draft), and `approval.json`. Every run, approved or not, is archived and logged.

## Guardrails (enforced in code)
- **The model proposes, code verifies.** Every quote must appear word for word on its stated line. Every number in an explanation or the brief must trace to the fact sheet, the evidence, a count, or a quote.
- **Code referees the size of a claim.** What counts as a match lives in `src/transcript_agents/verify/tolerances.py`: the greater of 3 percentage points or 10% of the claimed value, and 10% of the claimed multiple for words like "doubled". The fact-check prompt is built from the same settings, so the model and the code cannot disagree. Code only flags; it never overrides a label. Results and `results.csv` record the band, the gap, and the rules version.
- **Numbers come from code.** Percent changes and trends are computed by `fact_sheet.py`, never by the model, and the data agent's results are captured by code, not retyped by the model.
- **Least privilege.** The data tool can only fetch allowlisted series, with validated inputs. Keys live in `env/.env` (ignored by Git) and never appear in logs or error messages.
- **Fail safe.** Bad output is retried once, then flagged `NEEDS_REVIEW`. Opinions are labeled UNVERIFIABLE by code. Loops are capped, and repeated tool calls are blocked, so nothing pays twice.
- **Human approval.** Nothing is saved as approved without a named reviewer. A brief that failed validation can only be approved with an override and a written reason.
- **Clean failure.** The SDK retries transient API errors. If a run still fails, `transcript_agents` stops with a clear message, writes nothing, and exits non-zero.
- **Audit trail.** Each step appends to a local `audit_log.jsonl`, with no secrets.
- **Safe outputs.** CSV cells that start with `=`, `+`, `-`, or `@` are neutralized so a spreadsheet cannot run them.

## Project layout
```
src/transcript_agents/
  cli.py            the one-command flow (python -m transcript_agents)
  pipeline.py       specialists exposed as tools for the orchestrator
  agents/           transcript, data, fact-check, and orchestrator agents (model-driven)
  verify/           plain-code checks and fact sheet (no model)
  review/           review cards, human approval, draft and approved outputs, run archive
  infra/            model client, audit log, data loading and tools
tests/              offline tests (no API calls)
scripts/            run each stage on its own, inspect data, publish a sample
data/               fictional transcripts, internal note, fixture prices (see docs/fixtures.md)
examples/           a sample approved run
env/                .env.example (your real .env is ignored by Git)
```

## What is FRED?
**FRED** (Federal Reserve Economic Data) is a free database of economic time series run by the Federal Reserve Bank of St. Louis, with a free API. This project uses **one** series, `MJFUELUSGULF` (U.S. Gulf Coast jet fuel prices, from the U.S. Energy Information Administration), averaged into quarters.
- You need your **own** free API key. Never share or commit a key.
- It is optional: by default the project runs on a fictional fixture file, with no key and no internet.
- *This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.*

## Fictional versus real
- **Fictional:** the three expert transcripts, the internal knowledge note, and the fixture prices. No real person, company, or employer data is used.
- **Real (live mode only):** the FRED series.

## Run it
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[test]"               # installs the package plus test dependencies
cp env/.env.example env/.env           # then put ANTHROPIC_API_KEY=... in it (never commit it)
python -m transcript_agents            # reuse saved specialist results (cheap), then approval and outputs
python -m transcript_agents --refresh  # re-run every specialist first (many model calls)
python scripts/make_sample.py          # publish an approved fixture run as examples/sample_output (no API key)
```
For live data, also set `FRED_API_KEY=...` and `DATA_MODE=live` in `env/.env`. `DATA_MODE=fixture` (the default) uses the fictional data.

Outputs go to `output/` (ignored by Git): `results_draft.csv` appears before the approval prompt, and approval replaces it with the approved `results.csv` plus `brief.md` and `approval.json`. A rejected run keeps its draft. See `examples/sample_output/` for a real run on the fictional fixture data. Exit codes: 0 approved and saved, 2 not approved, 1 stopped by an error. Every run is also archived in `runs/<timestamp>/` (ignored by Git) with its decision, results, and a `run_info.json` summary. `make_sample.py` refuses anything that is not an approved run on the fictional fixture data.

Each stage can also run on its own from the repo root: `scripts/run_step3.py` (claims), `run_step4.py` (data), `run_step5.py` (code checks), `run_step6.py` (fact-check), `run_step7.py` (brief), `run_step8.py` (approval).

## Tests (offline, free)
```bash
python -m unittest discover -s tests -t . -v
```
These use a fake key, a scripted stand-in for the model, and a temporary folder. They make no API calls and never touch your real `output/` folder. They cover the guardrails: invented numbers, altered quotes, fake citations, out-of-order and repeated tool calls, the loop cap, approval rules, and clean failure.

## limits
- **"Validated" means the code checks passed,** not that every sentence is true. Directional statements (for example "prices fell in Q1") are not verified by code.
- **Model judgment varies.** Borderline labels can flip between runs of the same input, so a person reviews them.
- **"Supported" can mean two things.** A claim can be backed by the data or only consistent with the (fictional) internal note. The results show an evidence type to tell them apart.
- **One public series and three fictional transcripts.** Real work would use licensed sources, with their own terms, and far more material.

- **The match band is narrow on purpose.** It covers percent-change and "doubled"-style claims about fuel prices. It skips comparisons to a baseline ("20 percent above the annual average"), claims that do not name fuel, trends like "rose every quarter", and anything checked only against the internal note. Those get no band. Adding a data series means updating `SUBJECT_WORDS` in `tolerances.py`.

## Ideas for next steps
Expose the data tool through an MCP server so other apps can reuse it, add semantic retrieval for the internal knowledge, verify directional statements in code, and add a gold set reviewed by subject matter experts.