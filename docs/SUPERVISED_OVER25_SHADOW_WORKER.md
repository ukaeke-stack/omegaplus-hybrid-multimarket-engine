# Supervised Over 2.5 shadow worker lifecycle

`run_supervised_shadow_cycle` provides one explicitly invoked worker cycle
over caller-supplied work items. It is not a daemon, cron service or provider
poller.

## Guarantees

- Acquires a singleton scheduler lease and refuses to run if another owner
  holds it.
- Uses the exact fencing token for lease renewals, run-slot commits and release.
- Renews/validates the lease before each task, attempt and callback boundary.
- Uses deterministic run-slot fingerprints for restart-safe task identity.
- Retries only errors classified as transient, with capped exponential delays
  and a configurable maximum attempt count.
- Stops at task/attempt boundaries when the caller requests shutdown.
- Releases the lease on normal completion, handled errors or graceful stop.
  If ownership has expired or been replaced, stale release is rejected.

## Integration contract

The caller supplies already prepared work items. Each callback receives a
`guard` function and must pass it into `execute_claimed_shadow_run(...,
lease_guard=guard)`. It must not swallow a guard failure. This allows the
executor to revalidate the fencing token immediately before its durable writes.

A crash after recording a run slot is recovered by replaying the same slot.
The downstream shadow executor's immutable execution receipt prevents a
duplicate forecast. The caller remains responsible for loading current fixture
data and claims through separately authorized acquisition workflows.

## Limits and disabled-by-default policy

- This is a single-cycle library primitive; it does not start itself or run
  continuously. A process supervisor must own restart policy and health checks.
- SQLite leases coordinate only processes sharing one local database file.
  Multi-host workers require a distributed lease/fencing service.
- Lease checks and separate SQLite ledger writes are not one atomic
  cross-database transaction. Keep workers single-host and shadow-only.
- No live provider calls, credential activation, data acquisition, result
  adjudication, model promotion, production deployment or wagering is enabled.
