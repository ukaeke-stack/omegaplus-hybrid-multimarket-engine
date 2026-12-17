# MODEL-39 — Authenticated GitHub Actions retrieval boundary

## Scope

Adds a concrete Python retrieval client for the GitHub Actions evidence adapter. It retrieves the workflow run, jobs, and artifact metadata from the GitHub REST API, then downloads the selected artifact ZIP.

## Security controls

- Requires a non-empty GitHub bearer token and sends it only to the fixed `https://api.github.com` origin.
- Uses the GitHub REST API version header and a fixed user agent.
- Disables automatic redirects so API credentials cannot be forwarded implicitly.
- Follows exactly one artifact-download redirect only when its target is HTTPS, has no embedded credentials, uses the default HTTPS port, and belongs to an explicit GitHub artifact storage suffix allow-list.
- Sends no bearer token or API headers to the signed artifact URL.
- Caps API JSON responses at 16 MiB and artifact ZIP downloads at 256 MiB; enforces Content-Length when supplied and also caps streamed reads.
- Requires exactly one non-expired artifact with the requested name.

## Integration

Pass the returned `run`, `jobs_response`, `artifacts_response`, and `artifact_archive_bytes` directly to `build_github_actions_evidence` from MODEL-38, along with the independently verified MODEL-36 training attestation and expected repository/commit details.

## Limitations

This client authenticates the GitHub API request using the supplied bearer token and validates the signed artifact redirect host. It does not establish that the workflow or runner was trustworthy, prove the training code executed as declared, prove validation/holdout data were excluded, or authenticate the contents of the model artifact beyond the MODEL-38 digest comparison. The token must be supplied securely by the caller and must have read access to the relevant repository Actions data. GitHub artifact storage hostnames can evolve; unexpected redirect hosts fail closed and require a reviewed allow-list update.

No training, holdout evaluation, champion selection, forecasting activation, or production deployment is performed. Research-only.
