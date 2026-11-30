# Expert call brief

*Built on fictional transcripts. Every quote and number was verified by code; labels were reviewed by a person.*

- **Approved by:** Example Reviewer
- **Approved at:** 2026-11-30T18:21:29
- **Validation status when approved:** validated
- **Note:** This brief has been reviewed and is approved.

## Brief

Of the 14 expert claims, 4 are SUPPORTED, 3 are PARTLY_SUPPORTED, 1 is CONTRADICTED, and 6 are UNVERIFIABLE. The one data-backed support is "Jet fuel prices doubled between 2020 and 2022" [2], where the fact sheet shows a 116.7% rise from 2020Q1 to the 2022Q2 peak. Three further supported claims, [4], [5] and [6] (summer demand about 15% above the annual average, peak-week fares raised about 12%, and January and February as the weakest months), rest only on the internal note, which is weaker evidence than data. The fuel-price fall is only partly supported: the expert said "Fuel prices have fallen about 40 percent since the 2022 peak" [9], but the fact sheet shows a 35.9% decline. The claim "In 2023 prices rose every quarter" [10] is CONTRADICTED, since the fact sheet shows Q1 and Q2 each fell 12.1% and Q4 fell 1.8%. The 2022 cut of about 8% of weekly frequencies on thin routes [12] and the July demand of about 20% above the annual average [13] are partly supported, the first by data plus the note and the second only by the note's 10 to 20% range for peak summer weeks. Six claims, [0], [1], [3], [7], [8] and [11], could not be verified because neither the fact sheet nor the note covers them, including the fuel cost share, the fare pass-through, the hedge ratio and the peak-month load factor. Only [2] is backed by data as fully supported; the other supported claims should be treated as consistent with internal knowledge rather than confirmed.

## Fact-check results

| # | Label | Match | Evidence type | Claim | Evidence | Source |
|---|---|---|---|---|---|---|
| 0 | UNVERIFIABLE | n/a | none | Fuel ran about 25 to 30 percent of the airline's operating costs | n/a | expert_01_revenue_manager.md line 4 |
| 1 | UNVERIFIABLE | n/a | none | In the first quarter, the airline passed roughly half of a fuel price move through to fares | n/a | expert_01_revenue_manager.md line 6 |
| 2 | SUPPORTED | within tolerance (gap 8.3%, tolerance 10.0) | data | Jet fuel prices doubled between 2020 and 2022 | {"change_first_to_peak_pct": 116.7} | expert_01_revenue_manager.md line 6 |
| 3 | UNVERIFIABLE | n/a | none | The airline did not recover half of the fuel increase through fares until the following summer | n/a | expert_01_revenue_manager.md line 6 |
| 4 | SUPPORTED | n/a | internal note | Summer demand runs about 15 percent above the annual average | n/a | expert_01_revenue_manager.md line 8 |
| 5 | SUPPORTED | n/a | internal note | Peak week fares are raised by around 12 percent | n/a | expert_01_revenue_manager.md line 8 |
| 6 | SUPPORTED | n/a | internal note | January and February are the weakest months for demand | n/a | expert_01_revenue_manager.md line 8 |
| 7 | UNVERIFIABLE | n/a | none | Fares respond slowly to changes, not instantly as many assume | n/a | expert_01_revenue_manager.md line 10 |
| 8 | UNVERIFIABLE | n/a | none | The airline hedged about 40 percent of expected fuel burn twelve months out. | n/a | expert_02_fuel_hedging.md line 4 |
| 9 | PARTLY_SUPPORTED | outside by 0.1 pts (tolerance 4.0) | data | Fuel prices have fallen about 40 percent since the 2022 peak. | {"change_peak_to_last_pct": -35.9} | expert_02_fuel_hedging.md line 6 |
| 10 | CONTRADICTED | n/a | data | Fuel prices rose every quarter in 2023. | {"rose_every_quarter.2023": false} | expert_02_fuel_hedging.md line 8 |
| 11 | UNVERIFIABLE | n/a | none | Aims for around 85 percent load factor in peak months | n/a | expert_03_network_planner.md line 4 |
| 12 | PARTLY_SUPPORTED | n/a | data and internal note | In 2022 cut about 8 percent of weekly frequencies on thin routes when fuel was high | {"annual_average.2022": 3.475} | expert_03_network_planner.md line 6 |
| 13 | PARTLY_SUPPORTED | n/a | internal note | July demand is around 20 percent above the annual average | n/a | expert_03_network_planner.md line 8 |

## Claims worth a closer look

| # | Label | Quote | Compared with | Claimed vs actual | Why |
|---|---|---|---|---|---|
| 9 | PARTLY_SUPPORTED | Fuel prices have fallen about 40 percent since the 2022 peak | change_peak_to_last_pct = -35.9 | claimed -40.0%, actual -35.9% | Prices fell from the 2022 peak, but the fact sheet shows a 35.9 percent decline, a gap just outside the allowed band for 40 percent. |
| 10 | CONTRADICTED | In 2023 prices rose every quarter | rose_every_quarter.2023 = False | n/a | The fact sheet shows 2023 prices did not rise every quarter; Q1 and Q2 fell 12.1 percent each and Q4 fell 1.8 percent. |
| 12 | PARTLY_SUPPORTED | In 2022 we cut about 8 percent of weekly frequencies on thin routes. | annual_average.2022 = 3.475; note line 7: "- Capacity (frequencies) is usually trimmed on thin routes first when costs rise." | n/a | Fuel was high in 2022 and trimming thin-route frequencies matches the note's pattern, but the 8 percent cut is unverifiable. |
| 13 | PARTLY_SUPPORTED | Demand is around 20 percent above the annual average for us. | note line 3: "- Peak summer weeks typically see demand 10 to 20 percent above the annual average. Fares in peak weeks are typically..." | n/a | The note's typical 10 to 20 percent peak-summer-week premium includes 20 percent, but it covers weeks rather than July specifically. |
