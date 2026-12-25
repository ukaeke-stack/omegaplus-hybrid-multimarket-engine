# Provider polling lease and scheduler-state read model

## Purpose

The provider polling registry already maintains durable per-provider scheduling state and append-only polling events. This read model exposes that existing scheduler state to the authenticated Operations Centre without opening a write connection or revealing lease tokens.

The view reports:
- provider ID and configured polling interval;
- next scheduled poll time;
- lease expiry and derived lease state;
- derived schedule state;
- consecutive failure count;
- last attempt and last successful poll timestamps and ages;
- latest error/quarantine reason codes;
- append-only event count and latest event metadata.

## Derived states

Lease state:
- `quarantined`: the scheduler has a quarantine timestamp;
- `lease_active`: the lease expiry is later than the evaluation timestamp;
- `lease_expired`: a lease expiry exists but is not later than the evaluation timestamp;
- `unleased`: no lease is currently recorded.

Schedule state:
- `blocked`: quarantined;
- `in_progress`: an active lease exists;
- `due`: no active lease and next poll time is at or before the evaluation timestamp;
- `scheduled`: next poll time is in the future.

These are derived from scheduler timestamps and state only. An expired lease does not prove that a worker process is dead; an active lease does not prove that the worker is making progress. Neither state proves provider connectivity, data freshness, fixture completeness or prediction readiness.

## Security and persistence

The read store requires an existing file-backed scheduler database and opens it with SQLite `mode=ro`. It performs no DDL and does not create missing databases. It validates required state/event columns before reading. Lease tokens are never selected or returned. Responses are filtered and paginated, and the API must be protected by the existing admin authentication boundary.

## Operational boundary

This is a read-only projection of the scheduler's durable provider polling registry. It does not create heartbeats, renew leases, change schedules, clear quarantine, contact providers or write worker state. Any future worker-liveness monitor must consume an explicit heartbeat emitted by the supervised process and remain distinct from this lease view.
