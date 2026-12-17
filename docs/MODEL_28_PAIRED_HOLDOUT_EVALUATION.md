# MODEL-28 — Paired holdout statistical evaluation

## Scope

MODEL-28 replaces caller-supplied aggregate metrics, confidence intervals, and
p-values with calculations over one baseline and one candidate probability
prediction per fixture in a verified MODEL-26 holdout manifest. The initial
supported target is full-time Over 2.5 goals only.

## Input contract

- A content-addressed manifest with role `holdout` and label schema
  `full_time_goals_v1`.
- Every manifest row contains settled full-time total goals.
- Exactly one prediction row per manifest fixture, with baseline and candidate
  probabilities in [0, 1].
- Distinct SHA-256 fingerprints for baseline and candidate models and a
  preregistration fingerprint.

The binary outcome is 1 when settled total goals exceed 2, otherwise 0.
Fixture coverage must match the manifest exactly; duplicates, omissions,
unexpected fixtures, malformed probabilities, and tampered manifests are
rejected.

## Statistical method

- Per-fixture Brier loss: (predicted probability - binary outcome)^2.
- Paired improvement: baseline Brier loss minus candidate Brier loss; positive
  values favor the candidate.
- 90% percentile paired-bootstrap interval (5th to 95th percentile) over
  fixture-level paired differences.
- One-sided paired sign-flip permutation test of positive mean improvement.
- Both procedures use deterministic pseudorandom sampling seeded from the
  canonical evidence fingerprint. Defaults are 10,000 bootstrap and 20,000
  permutation iterations; tests may lower these to 1,000.
- The research gate passes only when sample size meets its configured minimum,
  observed improvement is positive, the interval lower bound is positive, and
  the one-sided p-value is at most 0.05.

## Important statistical limitations

The resampling unit is a fixture. The interval and test assume paired fixture
differences are exchangeable independent units. Football observations can be
clustered by league, team, season, or time; if that dependence is material,
fixture-level resampling can understate uncertainty. A cluster-aware design
and a justified sampling frame are required before high-stakes use.

The one-sided superiority test is valid only if direction and metric were
preregistered before holdout inspection. The evaluator accepts a preregistration
fingerprint but cannot independently prove the plan existed or was immutable
before evaluation. It also cannot authenticate model artifacts, providers,
data rights, source references, or label truth.

## Safety boundary

This module computes evaluation statistics only. It does not fit models,
select a champion, activate forecasting, or deploy. A passing synthetic test
demonstrates software behavior, not predictive superiority on real football
data. Production validation remains blocked until authorized, independently
auditable historical observations and a properly protected holdout are supplied.
