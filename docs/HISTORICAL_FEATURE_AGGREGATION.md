# Historical Over 2.5 Feature Aggregation

## Scope
This module calculates the five inputs declared by the Over 2.5 research-market feature contract from canonical match results. It does not train a model or generate a probability.

## Eligibility gates
A historical result is eligible only when all conditions hold:
- It is not the target fixture.
- It belongs to the target competition.
- It has a real timezone-aware kickoff timestamp; date-only records are excluded.
- Kickoff and independently evidenced availability are strictly before the prediction cutoff.
- Availability evidence is not earlier than kickoff.
- The match ID is explicitly present in the caller-supplied commercially approved ID set.
- A non-empty availability evidence reference is supplied.

The canonical record's retrieval timestamp is never used as availability evidence. Missing rights, availability or evidence excludes the record. The caller must source commercial approvals from the governed source registry; this function does not grant rights.

## Aggregated inputs
The output contains home and away goals-for/goals-against averages from each team's most recent eligible matches in the target competition, plus the competition goals-per-match average from the most recent eligible competition matches. Sample IDs, source IDs, source URLs, licence references and availability evidence references are retained for each feature.

Zero is a valid score-derived average. Empty samples produce null, not zero. The output always sets production_ready=false. No cross-competition team form, live data, odds, injuries, lineups, weather or model fitting are included.
