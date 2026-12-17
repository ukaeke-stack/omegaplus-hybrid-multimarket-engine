# MODEL-37 — Training execution evidence contract

## Scope

Defines a strict contract for relating a declared CI workflow run, its successful jobs, an artifact URI/version/digest, and a MODEL-36 training-run attestation.

## Controls

- Exact schema; unknown fields rejected.
- Repository and source commit must match the expected repository and MODEL-36 attestation.
- Workflow conclusion and every listed required job must be successful.
- Job IDs must be unique.
- Artifact SHA-256 must match the model artifact fingerprint in MODEL-36.
- Training attestation fingerprint must match exactly.
- Workflow start, completion, and evidence-recording timestamps must be ordered.
- Emits deterministic, content-addressed evidence.

## Limitations

This is a consistency validator, not an independent provider integration. Provider run URLs, job conclusions, artifact URI/version, and digests are caller-supplied. The module does not call provider APIs, authenticate their responses, download or hash artifact bytes, verify immutable storage, inspect the workflow definition, or prove the pipeline did not access holdout data. A digest declaration is not proof that the artifact was actually retrieved.

No cryptographic signature verification is claimed. The project currently has no runtime cryptography dependency; adding a fake or boolean-based signature check would weaken rather than improve assurance. A future provider adapter must retrieve run/job/artifact metadata directly and verify bytes and signatures against independently trusted keys.

## Safety boundary

Research-only. No training, champion selection, forecasting activation, or production deployment.
