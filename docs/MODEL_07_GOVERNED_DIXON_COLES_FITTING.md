# MODEL-07 — Governed Dixon-Coles candidate fitting

## Implemented scope

MODEL-07 consumes only validated observations emitted by MODEL-06 and fits the
Dixon-Coles low-score correlation parameter (rho). The existing rate adapter
supplies point-in-time expected-goals rates; this stage does not refit them.

The immutable candidate artifact contains rho, likelihood, training count,
cutoff, feasible bounds, optimizer diagnostics, dataset and readiness-audit
fingerprints, and a stable SHA-256 artifact fingerprint.

## Identifiability boundary

The MODEL-06 observation contract contains kickoff, goals, and home/away
expected-goals rates, but no team identifiers or team-level parameterization.
It cannot identify team attack and defence strengths. A later stage must add
governed team-indexed observations and an identifiable parameterization.

## Fail-closed controls

- Exact MODEL-06 cutoff match is required.
- Only over_2_5 scoped inputs are accepted.
- Declared source count must equal observation count.
- The rho fitter enforces minimum rows and strict pre-cutoff rows.
- Non-converged and non-finite fits are rejected.
- Candidate artifacts never authorize evaluation, forecasting, or production.

No validation/test partition is consumed, no evaluation is performed, and no
additional betting market is enabled. This artifact is not deployable.