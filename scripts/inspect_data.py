"""inspect_data.py: a quick look at what the loaders return. Run it, read the output, then move on."""

from transcript_agents.infra.data_io import load_documents, load_fuel_fixture, numbered_text

transcripts = load_documents("transcripts")
notes = load_documents("internal")
prices = load_fuel_fixture()

print(f"transcripts: {len(transcripts)} files -> {[d['file'] for d in transcripts]}")
print(f"internal notes: {len(notes)} files -> {[d['file'] for d in notes]}")
print(f"fuel fixture: {len(prices)} rows, first {prices[0]}, last {prices[-1]}")
print()
print(numbered_text(transcripts[0]))