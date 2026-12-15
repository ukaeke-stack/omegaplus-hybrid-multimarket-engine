# MODEL-02 — Point-in-time Dixon-Coles rate construction

## Purpose

Connect the existing per-target point-in-time feature assembly to the
Dixon-Coles rho fitter without using target outcomes as predictors. This stage
does not fetch data, fit team strengths, or train on a real dataset.

## Rate construction

For each target match, use only its independently assembled venue-specific
history:

- Home expected goals = square root of (home team's home goals-for average
  multiplied by away team's away goals-against average).
- Away expected goals = square root of (away team's away goals-for average
  multiplied by home team's home goals-against average).

The geometric blend is a transparent baseline formula. It is not an
opponent-adjusted fitted parameter model and must be evaluated against
competition-average, independent-Poisson and market-implied baselines.

## Fail-closed requirements

- Each feature row must use the supported point-in-time assembly version.
- The target label match ID and kickoff must exactly match the feature row.
- Target kickoff must precede the declared training cutoff.
- Venue-specific history must contain at least one match and positive finite
  goals-for/goals-against averages. No synthetic or global fallback is inserted.
- Provenance for both venue summaries must contain match IDs, availability
  evidence, source identifiers, source URLs and licence references.
- Every provenance availability timestamp must be strictly before target
  kickoff.
- Labels contribute only the target full-time score and kickoff identity.
  They are not used in rate calculation.

## Limits

The adapter trusts the upstream feature assembly's eligibility decision and
does not independently re-run its manifest audit or authenticate source
rights. Its local provenance checks are defense in depth, not a substitute
for the complete dataset preflight. The simple rate formula is an initial
baseline and not proof of calibration or predictive skill. No historical
dataset is fitted, and no production or market activation is authorized.
