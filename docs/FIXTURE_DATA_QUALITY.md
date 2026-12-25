# Fixture data quality audit

The fixture quality audit is a read-only check over append-only fixture observation
rows. It does not select a winning observation, overwrite provider evidence, or
delete records.

It reports:
- missing required fields and malformed/timezone-naive timestamps;
- repeated observation fingerprints;
- kickoff-time differences greater than the configurable tolerance (default five
  minutes), which may indicate a provider correction or conflicting data;
- observations timestamped before kickoff even though the fixture is marked live
  or completed.

A kickoff-time conflict is a review flag, not proof that the provider is wrong.
Provider corrections remain in the append-only store and must be reconciled by a
separate evidence policy. The audit returns `mutations_performed: 0`.

The pure function is available as:

    from omegaplus_engine.data.fixture_quality import audit_fixture_observations
    report = audit_fixture_observations(rows, kickoff_tolerance_minutes=5)

The caller is responsible for supplying rows from the intended database and
retaining the report alongside the ingestion run metadata. This audit does not
establish subscription entitlement, source completeness, or prediction readiness.


## Immutable ingestion-run ledger

Each successful fixture import appends one run summary to the same SQLite database.
The ledger records a unique run ID, requested calendar date and timezone, UTC start
and completion timestamps, provider fixture count, new versus reused observation
counts, quality-finding count, allowlisted rate-limit headers, and a compact quality
status summary.

Run rows have database triggers that reject UPDATE and DELETE. Re-running the same
import creates a new run record while exact duplicate fixture observations are
reused; the run ledger therefore distinguishes repeated ingestion attempts from new
provider observations. Only the four explicitly allowlisted rate-limit headers are
retained. Raw provider payloads, credentials, cookies, and arbitrary response
headers are not stored.

Use `CanonicalFixtureStore.ingestion_runs(limit=100)` to retrieve recent run
summaries. The fixture import CLI includes the new run summary in its `ingestion`
object. A failed provider request does not create a completed-run record; failures
must be captured by the external job runner's operational logs.
