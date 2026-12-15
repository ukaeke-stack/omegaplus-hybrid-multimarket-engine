# MODEL-06 — Governed Dixon-Coles training input bridge

## Scope

MODEL-06 connects the MODEL-04 materialized scoreline dataset and MODEL-05
readiness artifact to the existing point-in-time Dixon-Coles rate adapter.
It reads only the chronological training split and produces validated
Dixon-Coles observations for a later, separately governed fitting step.

## Controls

- The readiness audit must refer to the exact dataset fingerprint and have no
  structural blockers.
- Canonical match IDs, UTC kickoff instants, final scores, source identifiers,
  source URLs and licence references are reconciled.
- The training cutoff is exclusive: target kickoff must be strictly earlier.
- The feature version must match the point-in-time rate adapter contract.
- Existing per-feature provenance checks require availability strictly before
  target kickoff; no global or synthetic rate fallback is introduced.
- Validation and test splits are not read by this bridge.

## Boundaries

This stage assembles rate observations only. It does not fit rho, estimate team
attack/defence parameters, evaluate forecasts, authorize forecasting, or enable
another betting market. The readiness audit is not itself a legal or source
rights approval. Over 2.5 remains the only research-enabled market.
