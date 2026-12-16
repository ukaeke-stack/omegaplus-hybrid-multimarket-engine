# Durable provider-ingestion run ledger

## Purpose

`ProviderIngestionLedger` is a persistent coordination primitive for the Phase 2
provider-ingestion worker. It stores idempotent ingestion requests, atomically
leases work to one worker, records retry state, and preserves an append-only
event history.

It does **not** call a provider, schedule a recurring poll by itself, authorize a
source, or certify imported records. The caller must check the source registry,
coverage declaration, licence/purpose approval, and provider-specific adapter
before enqueueing work.

## Minimal worker lifecycle

```python
from omegaplus_engine.data.ingestion_ledger import ProviderIngestionLedger

with ProviderIngestionLedger("var/omegaplus-ingestion.sqlite3") as ledger:
    run = ledger.enqueue(
        "approved-provider-id",
        "provider-snapshot-or-window-id",
        max_attempts=4,
    )
    claim = ledger.claim_next("worker-01", lease_seconds=180)
    if claim is not None:
        try:
            # The caller performs the already-authorized provider acquisition
            # and validates/imports its immutable source snapshot here.
            import_result = {"snapshot_sha256": "...", "records_imported": 0}
            ledger.complete(
                claim.run.run_id, "worker-01", claim.lease_token, import_result
            )
        except Exception as exc:
            ledger.fail(
                claim.run.run_id, "worker-01", claim.lease_token, str(exc)
            )
            raise
```

Use a stable idempotency key derived from the provider and immutable snapshot
identity (for example, a pinned archive revision or provider batch/window ID).
Do not use a random key for a retry of the same acquisition.

## State and safety rules

- A unique idempotency key creates at most one run. Reusing it for a different
  source is rejected.
- `BEGIN IMMEDIATE` transactions make claims atomic across competing workers
  sharing the SQLite database.
- A worker must present its owner ID and lease token to heartbeat, complete, or
  fail a run. Expired or superseded workers cannot settle the run.
- Expired leases are recovered on the next claim attempt. The attempt count is
  bounded by `max_attempts`.
- Failures use capped exponential backoff. A terminal failure is not silently
  retried.
- Run events are append-only and protected from SQL UPDATE/DELETE operations.
- Use a durable local filesystem path for persistent operation. `:memory:` is
  intended only for tests and single-process experiments.
- Store provider credentials outside this ledger and outside Git. Never place
  secrets in idempotency keys, error text, or result payloads.

## Operational limits and next integration

This is a SQLite run ledger, not a distributed queue service. Multiple workers
can coordinate through one shared database file on a supported local/shared
filesystem, but it is not designed for multi-region deployment or network
filesystems with weak SQLite locking semantics.

The next integration step is to connect approved provider adapters to this
ledger, define source-specific refresh windows and rate limits, and persist
validated snapshot manifests. A recurring scheduler, provider API credentials,
and production deployment remain separate work items. No source is enabled by
this module and no forecast or model-training permission is granted.
