# Fixtures for the market brief agents (ALL FICTIONAL)
- data/transcripts/: three made-up expert calls with names removed.
- data/internal/: a made-up internal knowledge note.
- data/fixtures/fuel_prices.csv: made-up quarterly fuel prices, for a dry run with no API key.
Built-in test cases for the fact-check agent (against the fixture prices):
- "Jet fuel prices doubled between 2020 and 2022": SUPPORTED (1.80 in 2020Q1 to 3.90 at the 2022Q2 peak is +117 percent).
- "Fuel prices have fallen about 40 percent since the 2022 peak": PARTLY SUPPORTED (3.90 to 2.50 is -36 percent).
- "In 2023 prices rose every quarter": CONTRADICTED (2.90, 2.55, 2.80, 2.75 is not a steady rise).
- Seasonality claims (15 or 20 percent above average, 12 percent fare rise): check against the internal note (10 to 20 percent; 8 to 15 percent).
- Quotes must be exact substrings of the transcripts.
