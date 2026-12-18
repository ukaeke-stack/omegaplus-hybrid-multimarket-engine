# WP53 — Human-approved evidence baselines and atomic verification audit

## Implemented
- Append-only baseline ledger for exact registered documentation and terms URLs.
- Baselines require a human reviewer, rationale, timestamp, and SHA-256 fingerprint. Automated identities cannot approve baselines.
- Automated verification always loads the latest human-approved baseline; caller-supplied fingerprints are ignored.
- Missing baseline is recorded as `baseline_required` and cannot create a freshness check.
- Verification event and WP51 evidence check are committed in one SQLite transaction; either both persist or neither does.
- Changed, unavailable, and invalid responses create blocking evidence checks. Only a matching approved fingerprint creates `verified_unchanged`.
- Audit ledgers retain fingerprints and safe response metadata, never response bodies or credentials.

## Boundaries
No network access is performed. A permitted transport remains a separate future task. Baseline review is not provider rights approval and does not enable polling, ingestion, production activation, or wagering. New baselines require a new attributable human review event.
