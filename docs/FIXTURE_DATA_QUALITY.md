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
