# MODEL-11 season-aware effects (experimental)

This branch adds a season-grouped parameter layer on top of the unordered historical fit.

## Method

- Fit a competition-wide baseline from all explicitly allowlisted rows.
- Group rows by the literal season label. Labels are categorical; they are never sorted or interpreted as a time sequence.
- Fit a separate model for each season meeting the minimum row and team requirements.
- Shrink seasonal attack and defence effects toward pooled estimates using n / (n + prior_strength_rows) (default prior strength: 40 rows).
- Teams absent from a season retain pooled baseline effects.
- Sparse or unseen seasons receive an explicit pooled-baseline fallback.

## Limits

This is a structural experiment, not chronological validation. It does not establish when results became public, and it does not authorize recency weighting, rolling-origin evaluation, benchmark claims, real-world forecasts, or production use. Season strings may be inconsistent or missing in source records; missing labels are not silently imputed into a season.

The strict MODEL-11 WFD benchmark eligibility count remains zero, but strict benchmark eligibility is no longer a development gate for MODEL-11 research. See `MODEL_11_DEVELOPMENT_POLICY.md`. All forecasting and production authorization flags remain false.

The layer also exposes season-conditioned expected-goals rates. Returned values identify the season sample size, shrinkage weight, and whether pooled fallback was used. The interface keeps chronology, benchmark, forecasting, and production authorization flags false.
