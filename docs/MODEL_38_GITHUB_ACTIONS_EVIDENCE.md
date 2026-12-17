# MODEL-38 — GitHub Actions provider evidence adapter

## Scope

Converts GitHub Actions workflow-run, jobs, and artifact REST response objects into the MODEL-37 execution-evidence contract, and verifies the downloaded ZIP bytes and selected model file bytes.

## Checks

- Exact repository and source commit binding to MODEL-36.
- Workflow run and every returned job must be completed successfully; job IDs must be unique.
- Exactly one non-expired artifact with the configured name.
- SHA-256 of the supplied ZIP bytes must match GitHub's artifact metadata digest.
- The selected regular, unencrypted ZIP member must be unique, and its SHA-256 must match the MODEL-36 model artifact fingerprint.
- ZIP and selected member are each limited to 256 MiB; unsafe relative member paths are rejected.
- Evidence is passed through MODEL-37 validation.

## Important limitations

The caller supplies the run/jobs/artifact JSON and downloaded archive bytes. This adapter verifies their internal consistency and hashes the bytes it receives, but does not itself authenticate the HTTP/API origin or download the artifact. The caller must retrieve these inputs from the intended GitHub API and artifact download endpoint over a trusted connection. Successful GitHub jobs do not prove that the workflow executed the declared training pipeline, that workflow actions/runners were trustworthy, or that validation/holdout data were excluded.

No training, statistical evaluation, champion selection, forecasting activation, or production deployment is performed. Research-only.
