# WP53 — Human-approved evidence baselines and atomic verification audit

## Implemented

- Added an append-only baseline ledger for exact registered documentation and terms URLs.
- Baselines require a human reviewer identity, rationale, timestamp, and SHA-256 fingerprint. The automated verifier identity is explicitly rejected as a baseline approver.
- Automated verification always loads the latest human-approved baseline from SQLite; a caller-supplied fingerprint is ignored.
- A missing baseline is recorded as `baseline_required` and cannot create a freshness check.
- Verification event and corresponding WP51 evidence check are committed in one SQLite transaction. If either insert fails, both roll back.
- Changed, unavailable, and invalid responses are recorded as blocking evidence checks; only a matching approved fingerprint records `verified_unchanged`.
- Baseline and verification ledgers are append-only and retain only fingerprints and safe response metadata, never response bodies or credentials.

## Boundaries

This does not perform network access. A permitted transport must still be separately implemented and approved. Human baseline approval is not provider rights approval and does not enable polling, ingestion, production activation, or wagering. New baselines require a new attributable human review event; automated checks cannot silently move the baseline.
