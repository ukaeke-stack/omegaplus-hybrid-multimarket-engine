# Persisted source-specific freshness policy registry

## Purpose and scope

The registry stores explicit, versioned policy definitions for interpreting telemetry recency. It is not a telemetry collector, scheduler, provider connector, worker monitor, or prediction authorization service.

Each policy binds a unique policy ID/version to an exact source, operation, non-empty scope mapping, positive freshness threshold, timezone-aware validity window, and evidence reference. Policies are provisional by default. An `approved` policy record requires both an approval actor and approval evidence reference. These are caller-supplied attestations: the registry does not authenticate the approver, verify the referenced approval, or independently establish governance approval. Admin views must therefore present this as declared approval metadata, not verified authorization. The implementation does not manufacture approvals or infer SLOs from request cadence.

## Persistence and integrity

`FreshnessPolicyStore` uses SQLite. Policy ID/version rows are immutable; database triggers reject updates and deletes. Replaying identical content is idempotent. Reusing an identity with conflicting content fails closed.

The store provides filtered, bounded pagination for administrative review. Resolution is not paginated: it queries every candidate matching source, operation and canonicalized exact scope, then applies the validity window. No match is an error. Multiple active matches are an ambiguity error. There is no fallback to another provider, sport, operation or generic threshold.

Read-only mode requires an existing file-backed database, opens SQLite with `mode=ro`, and skips schema creation and journal-mode changes. A missing database is not created. Write attempts are rejected. SQLite may create coordination sidecars under some journaling modes; this implementation does not claim otherwise. The store validates the required table columns, the composite `(policy_id, version)` primary key, and both append-only triggers when opening either mode. It rejects incompatible or weakened existing schemas rather than silently treating them as valid. Every policy row returned by a read is fingerprint-checked; content tampering or corruption fails closed with an integrity error.

## Example

```python
from datetime import datetime, timezone
from omegaplus_engine.operations import FreshnessPolicy, FreshnessPolicyStore

policy = FreshnessPolicy(
    policy_id="provider-a-fixture-poll",
    version=1,
    source="provider-a-poller",
    operation="fixture_poll",
    scope={"sport_id": "football", "provider_id": "provider-a"},
    freshness_seconds=420,
    valid_from_utc=datetime(2026, 12, 24, tzinfo=timezone.utc),
    evidence_ref="measurement:provider-a-fixture-poll-cadence",
)
store = FreshnessPolicyStore("freshness-policies.sqlite")
store.register(policy)
resolved = store.resolve(
    source="provider-a-poller",
    operation="fixture_poll",
    scope={"sport_id": "football", "provider_id": "provider-a"},
    at_utc=datetime.now(timezone.utc),
)
store.close()
```

The threshold is illustrative, not an approved operational SLO. A real policy requires measured source/operation cadence evidence and an authorized review process.

## Operational limits

- The registry stores policy definitions only; it does not store telemetry observations.
- No provider is contacted and no account entitlement is verified.
- No scheduler or collector is activated.
- No default threshold is assigned when a policy is missing.
- Provisional policy resolution is not approval.
- An `approved` status is an assertion recorded by the caller, not an independently verified authorization decision.
- This is a local SQLite persistence primitive. Multi-instance production storage, backup/restore, retention, authorization roles, audit export, and deployment configuration remain separate work.
- The registry does not authorize fixture completeness, result availability, chronological training, model serving, or prediction publication.

## Tests

Coverage includes persistence across restart, idempotent and conflicting replay, append-only enforcement, exact-scope resolution, ambiguity, pagination, validation, read-only behavior, missing-file behavior, and concurrent duplicate registration.
