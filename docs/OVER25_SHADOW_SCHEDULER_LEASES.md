# Over 2.5 Shadow Scheduler Lease Primitives

## Scope

This change adds storage primitives only. It does not start a worker, create a
cron job, poll a provider, claim fixtures, invoke a model, or issue forecasts.
Scheduling stays disabled until a separately reviewed worker and operational
deployment exist.

## Coordination contract

- A scheduler identity has one active lease in the SQLite database.
- Acquiring an expired lease increments a monotonic fencing token.
- Renew, release, and run-slot commits require the current owner/token and an
  unexpired lease. A stale worker is rejected after another worker takes over.
- A deterministic slot key is unique per scheduler. Replaying the same slot
  with the same input digest returns its original record; a different digest
  is rejected.
- Run-slot rows are append-only and committed under `BEGIN IMMEDIATE`.

## Boundaries and rollout gates

SQLite coordinates processes sharing one local database file; it is not a
distributed consensus service and must not be used for active-active workers
on separate hosts or network filesystems. Clock skew and process suspension
must be addressed operationally. The future worker must renew leases, stop
work immediately when renewal fails, pass the fencing token through every
side-effect boundary, and rely on the existing fixture claim plus atomic
forecast receipt for final idempotency.

Before enabling a worker: run CI, test crash/restart and two-process contention
against the deployment filesystem, add bounded retry/dead-letter handling,
monitor lease loss and stale feeds, verify shutdown behavior, and document
operator disable/rollback. Provider acquisition and model training permissions
remain separately controlled. No production model deployment or wagering is
part of this scheduler.
