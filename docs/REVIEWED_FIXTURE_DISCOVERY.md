# Reviewed prospective fixture discovery snapshots

This layer reads only persisted `CanonicalFixtureStore` observations created by
the API-Football fixture importer. It does not call a provider or infer fixture
identity from team names, dates, or fuzzy matching.

## Candidate rules

- Source must be exactly `api-football`.
- Fixture IDs must retain the importer's `api-football:<numeric-id>` form.
- Only the latest observation for each fixture is considered.
- Observation retrieval must be no older than 20 minutes by default.
- Kickoff must fall between six hours ago and 24 hours ahead by default.
- Only scheduled/live status codes are included; completed, postponed,
  abandoned, cancelled, unknown and other states are excluded.
- Every snapshot stores its exact observation row ID and SHA-256 fingerprint.

## Safety boundary

The snapshot is discovery evidence, not approval to poll. Every candidate still
requires a current exact human-approved `FixtureBindingRegistry` entry and the
reviewed poll worker's opt-in gate. Snapshot retrieval time is not kickoff time,
result publication time, or proof of when a result first became public.

This component is not yet wired into the scheduled supervisor. That integration
must remain disabled by default and must pass end-to-end restart, concurrency,
lease-loss and secret-redaction tests before live collection is enabled.
