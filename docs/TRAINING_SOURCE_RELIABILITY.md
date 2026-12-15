# Historical source reliability evaluation

TRAINING-09 adds an explicit, read-only evaluator for historical provider result
reporting. It compares provider-reported finalized **Over 2.5** binary outcomes
with a caller-supplied, explicitly approved reference set.

## Contract

Call `evaluate_training_source_reliability(source_observations,
reference_outcomes, *, reference_approval, policy, as_of_utc)`.

Each observation requires a source ID, target match ID, market ID
`over_2_5`, binary outcome (0 = under, 1 = over), final status, timezone-aware
availability timestamp, evidence reference and source URL. Each reference
outcome requires the same target/market/outcome fields, final status, a
reference source ID, verification timestamp, evidence reference and URL.

The approval record requires `approved=true`, reviewer ID, approval evidence
reference, independence-attestation reference and reference-set ID. The
evaluated provider source ID must differ from every reference source ID.
This is a fail-closed structural check, not proof of actual independence.

## Metrics and gates

- Reference coverage = paired provider/reference matches divided by all
  approved reference matches.
- Agreement = exact outcome matches divided by paired matches.
- Missing provider observations reduce coverage and are not treated as
  disagreements.
- Mismatches are reported by target match ID.
- A Wilson 95% interval is reported for the paired agreement rate.
- Caller-supplied policy sets minimum paired samples, minimum coverage and
  minimum agreement. No universal threshold is embedded.

## Important boundary

This measures **historical result-reporting agreement**, not pre-match
prediction accuracy, bookmaker-price accuracy or model performance. It cannot
prove the reference source is independent, authenticate URLs/evidence, detect
selection bias, or correct correlated errors. Confidence intervals do not
address those limitations.

The evaluator does not fetch provider data, alter datasets, rebalance classes,
train or evaluate a model, generate forecasts, or authorize production use.
The reference set and provider observations must be independently collected
and reviewed before this report is meaningful.
