# Versioned training-dataset input contract

This increment defines and validates the input contract for a future training dataset. It does not assemble training rows or fit a model.

## Current contract

- Market: `over_2_5` only.
- Label encoding: `under = 0`, `over = 1`.
- Feature version: `historical-pit-assembly-v1`.
- Six feature families: home overall, home at home, away overall, away away, head-to-head from the home team's perspective, and same-competition baseline.
- Every family has a fixed metric schema; unexpected fields (including target outcome fields) are rejected.
- Numeric values must be finite. Rates must be within [0, 1], points per match within [0, 3], and goal averages cannot be negative.
- Observation counts must be non-negative integers and match the associated provenance list length.
- Every provenance source must be distinct from the target and available strictly before target kickoff. Source, evidence, URL and licence references are required.
- Null aggregates are preserved and measured. No imputation, scaling, sampling or feature transformation occurs in this boundary.
- Feature and label target IDs must already have exact one-to-one split alignment.

## Output

The validator emits a deterministic contract fingerprint, ordered feature names, encoding policy, and per-split target counts and missing-value statistics. It does not join feature values with labels, materialize a dataset, train, evaluate or forecast. Model-training authorization and production readiness remain false.

## Scope limitation

The current feature assembler emits only historical summary features. This contract does not imply that these are sufficient predictors, representative across leagues/seasons, or commercially cleared for all downstream purposes. Those require separate data-quality, coverage, rights and model-evaluation work.
