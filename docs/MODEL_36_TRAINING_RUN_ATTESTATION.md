# MODEL-36 — Training-run provenance attestation

## Scope

Binds a model artifact declaration to a verified training dataset manifest, MODEL-35 point-in-time feature audit, source commit, training configuration, run identity, and temporal execution metadata.

## Controls

- Verifies the train and holdout dataset manifests and their partition roles.
- Recomputes the MODEL-35 audit fingerprint and binds it to both manifests.
- Requires the training manifest fingerprint to match exactly.
- Requires the declared input partition roles to be exactly train-only.
- Requires training data cutoff before the holdout window.
- Requires training to start after the training data manifest is finalized and cutoff has passed.
- Checks training start, completion, artifact creation, and attestation recording order.
- Requires SHA-256-shaped identifiers for source commit, configuration, and model artifact.
- Emits a deterministic, content-addressed attestation.

## Limitations

This is a validator for declarations. It does not authenticate the CI/training provider, fetch or hash source/config/artifact bytes, inspect executed training code, or prove that the pipeline did not read holdout or validation data. Train-only partition scope is declared, not independently observed. Real provider run logs, immutable artifact storage, and pipeline access controls remain necessary.

## Safety boundary

Research-only. No training, champion selection, forecasting activation, or production deployment is performed or authorized.
