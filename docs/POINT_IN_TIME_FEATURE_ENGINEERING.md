# Point-in-Time Football Feature Engineering

## Scope
The point-in-time-v1 builder creates deterministic pre-match summaries from timestamped canonical match records. It does not acquire data, train a model, settle markets, or claim accuracy improvements.

## Temporal eligibility
A historical result contributes only if it is not the target match, has verified timestamp precision, kicked off strictly before the prediction cutoff, and has an independently evidenced availability timestamp strictly before that cutoff. Equal-time fixtures are excluded. Missing availability evidence excludes the row. Date-only records are excluded; no kickoff time is invented.

The canonical retrieved_at_utc field is not substituted for availability. A retrospective download timestamp does not prove when the result first became knowable.

## Feature families
- Recent overall team form: goals for/against, points per match, clean-sheet rate and Over 2.5 rate.
- Home team's home-only and away team's away-only form.
- Head-to-head summaries from the target home team's perspective.
- Competition goals-per-match and Over 2.5 rate from prior records in the target competition.

The default team and head-to-head window is five matches; competition baseline uses at most ten times that window. Empty samples return null rates, not fabricated zeroes.

## Limitations and gates
Canonical match records contain final scores only. They cannot produce xG, shots, lineups, injuries, player metrics, odds, weather or in-play features. Those need separate point-in-time contracts and availability evidence.

This builder does not establish commercial rights, provider permission, representativeness, calibration or training approval. No downloads or model training are performed. Historical quality audit remains training_eligible=false.
