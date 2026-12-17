# Phase 5 WP38 — Singleton scheduler cycle coordination

## Implemented

- Add `SchedulerCycleLock`, a non-blocking mutex backed by a dedicated SQLite database.
- The owner holds a SQLite `BEGIN IMMEDIATE` transaction for the full scheduler cycle. A second process cannot acquire the lock while the first cycle is active.
- Process termination closes the SQLite connection and releases the transaction; there is no time-based lease to expire while a slow cycle is still running.
- Integrate the optional lock into `TenantSchedulerRunner`. When configured, overlapping cycles fail immediately with `SchedulerLeaseBusy`; the lock is released in a `finally` block.
- Tests cover exclusion, concurrent acquisition and idempotent release.

## Deployment boundary

This is single-host coordination only. The lock database must be on a private local filesystem with reliable SQLite locking. Do not place it on an arbitrary network filesystem or treat it as a distributed lock. Multi-host deployments require a managed database advisory lock or dedicated distributed coordination service, plus operational ownership and failover policy.

The lock is opt-in: production runner construction must pass a shared `SchedulerCycleLock` path used by every local scheduler process. If no lock is configured, the runner retains WP37 behavior and does not prevent overlap. This PR does not add a daemon, cron service, production directory adapter, monitoring or deployment.
