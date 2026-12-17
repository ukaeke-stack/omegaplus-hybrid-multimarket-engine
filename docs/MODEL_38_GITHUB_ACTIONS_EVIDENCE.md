# MODEL-38 — GitHub Actions provider evidence adapter

## Scope

Adds a strict adapter that converts GitHub Actions workflow-run, jobs, and artifact REST response objects into the MODEL-37 execution-evidence contract.

## Checks

- Exact repository and source commit binding to the expected values and MODEL-36 attestation.
- Workflow run must be completed with a successful conclusion.
- Every returned job must be completed successfully and have a unique positive ID.
- Exactly one artifact with the configured name must exist and must not be expired.
- Artifact metadata must include a SHA-256 digest matching the MODEL-36 model artifact fingerprint.
- Workflow timestamps must be timezone-aware and ordered.
- Result is passed through MODEL-37 validation and receives a deterministic evidence fingerprint.

## Important limitations

The adapter consumes supplied JSON objects; it does not itself make HTTP requests or authenticate their origin. The caller must retrieve the run, jobs, and artifacts from the intended GitHub API over a trusted connection. The artifact archive is not downloaded or independently re-hashed. The adapter therefore does not prove that the artifact bytes match GitHub's metadata digest, that the workflow executed the declared training pipeline, or that the pipeline avoided validation/holdout data. Successful CI test workflows are not training evidence. The repository's current MODEL-37 CI run had no uploaded artifacts, so it cannot serve as a model-training artifact example.

No training, statistical evaluation, champion selection, forecasting activation, or production deployment is performed. Research-only.
