# MODEL-26 — Dataset provenance manifests

## Purpose

MODEL-26 creates deterministic, content-addressed manifests for supplied settled
football datasets. It binds dataset metadata, partition role, declared source
and access-basis references, label schema, time window, settlement cutoff,
fixture identifiers, kickoff and settlement timestamps, target labels, and
row-level source references into one SHA-256 fingerprint.

## Validation

- Exact metadata and row schemas; unknown fields are rejected.
- Dataset role is restricted to train, validation, or holdout.
- Fixture IDs must be unique.
- Kickoff timestamps must fall inside the declared UTC window.
- Settlement must not precede kickoff or exceed the declared settlement cutoff.
- Manifest creation must not precede the settlement cutoff.
- Rows are sorted by fixture ID before fingerprinting.
- Verification rebuilds the manifest and checks its canonical structure,
  row count, and content fingerprint.

## Safety boundary

This is a content-integrity and metadata-consistency check, not independent
source verification. It does not authenticate providers, prove licensing or
other data-use rights, validate the truth of labels, establish completeness or
representativeness, or prove point-in-time availability. The source name,
references, access basis, label schema, and timestamps remain caller-supplied
claims. No model training, holdout evaluation, champion selection, forecasting,
or deployment is performed.

A production evidence process must independently retain the original source
artifacts and verify their rights, lineage, settlement corrections, and
point-in-time availability before treating a manifest as evaluation evidence.
