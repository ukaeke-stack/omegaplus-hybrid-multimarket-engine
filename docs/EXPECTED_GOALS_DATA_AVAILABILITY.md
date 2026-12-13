# Expected-goals estimator: historical availability gate

The existing venue-split expected-goals estimator uses competition scoring averages and shrinkage-based team attack/defence rates. This increment tightens its historical training boundary.

## Availability rule

A historical result is eligible only when both of these timestamps are strictly earlier than the fit cutoff:

- Fixture kickoff.
- Result retrieval timestamp.

This matters because a match can have happened before the cutoff but its final result may only have entered the dataset after the cutoff. Including it would leak information that was not available to a genuine pre-match model at that point in time.

The estimator now:
- Rejects duplicate match IDs.
- Rejects naive kickoff or retrieval timestamps.
- Rejects retrieval timestamps preceding kickoff.
- Excludes results retrieved at or after the fit cutoff.
- Reports how many otherwise historical fixtures were excluded for late availability.

## Remaining modelling limitations

The current estimator is a transparent venue-split Poisson-rate baseline with shrinkage. It does not yet use time-decay weighting, player availability, lineups, injuries, manager changes, schedule congestion, or explicit uncertainty intervals. It does not establish calibrated performance. The next evaluation step is a rolling-origin comparison against a competition-only baseline, using the same availability cutoff for both models.
