# Feature engineering validation and reproducibility (TRAINING-09)

TRAINING-09 establishes a versioned, declarative feature contract and a pure
feature generator so historical preparation and future inference can share the
same definitions.

## Supported operations

- `identity`: one source field
- `sum` and `mean`: two or more source fields
- `difference`: first input minus second input
- `ratio`: first input divided by second; zero denominators fail closed

Arbitrary Python expressions, dynamic imports, and executable feature code are
not accepted. Feature names must be unique. Numeric values must be finite;
booleans are not treated as numbers.

## Missing data

Each feature declares one policy:
- `propagate` (default): output null if any input is null
- `zero`: replace null inputs with zero
- `constant`: replace null inputs with a finite, explicitly declared constant

No statistics are learned from the current batch. This avoids silently fitting
imputation values on validation, test, or live prediction data. Learned
imputation or scaling must be separately fitted on training data, versioned,
and frozen before inference.

## Reproducibility and parity

The normalized manifest receives a deterministic SHA-256 fingerprint.
`generate_feature_vector` applies that contract to one record.
`audit_feature_vector_parity` compares generated values against stored
historical or inference vectors with explicit absolute and relative tolerances.
A mismatch in feature names or values fails the audit.

The caller remains responsible for ensuring that the manifest's source fields
are themselves point-in-time safe and semantically consistent. This module
does not validate source licensing, temporal lineage, target leakage, or model
performance; use the preceding dataset and temporal audits as separate gates.

The audit is read-only and does not authorize model training, evaluation,
forecasting, or production deployment.
