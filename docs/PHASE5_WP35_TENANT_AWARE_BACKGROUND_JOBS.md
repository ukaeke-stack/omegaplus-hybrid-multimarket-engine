# Phase 5 WP35 — Tenant-aware background jobs and scheduler isolation

## Implemented contract

- `TenantJobQueueRouter` opens a distinct SQLite job database for each account, using a SHA-256-derived filename. Account identifiers are never path components.
- `TenantJobQueue` scopes every lookup, claim, transition, cancellation and idempotency constraint to its account.
- Enqueue is idempotent on (account, idempotency key). Reusing a key with a different type or payload fails closed. Payloads are canonical finite JSON and limited to 64 KiB; credentials and bearer tokens must never be placed in them.
- Claims use SQLite `BEGIN IMMEDIATE`, bounded leases, a fresh random lease token and a transactional state change. A concurrent worker cannot claim the same queued row. Completion/failure requires the exact active lease token and an unexpired lease; an old worker cannot commit after another worker has reclaimed the job.
- Expired leases are reclaimed. Attempts are incremented on claim; the configured attempt ceiling causes terminal failure after the final lease expires or the final retry fails. Expired workers are fenced from both success and failure transitions.
- Retry delay is exponential and capped at one hour. Unsupported job types and handler exceptions are converted to bounded failure codes.
- Queued jobs can be cancelled. Running jobs cannot be force-cancelled because a worker may already be performing an external side effect.
- `TenantJobWorker` opens the tenant's account storage through `TenantStorageRouter` before calling a registered handler. Handler registration is server-side configuration, not job payload input.

## Trust boundary

The `trusted_account_id` passed to `TenantJobWorker.run_one` and the account ID used to enqueue must be derived from authenticated server-side context and account authorization. This module does not authenticate users, authorize job creation, or expose HTTP endpoints. Never trust an account ID supplied only in a client payload. Do not let a client choose arbitrary handler names or inject Python callables.

## Crash and restart semantics

The job databases are persistent SQLite files with WAL and FULL synchronous mode. Process termination after claim leaves a running row; after lease expiry another worker may reclaim it. A process termination after a handler's external side effect but before marking success can cause the handler to execute again. Therefore handlers that call external systems must use a downstream idempotency key derived from the immutable job ID, and any database writes must be transactional/idempotent. This queue provides at-least-once execution, not exactly-once side effects.

## Deployment limitations and operations

- This is a local-filesystem SQLite queue, not a distributed broker. A single host with a durable private volume is the supported deployment assumption; multi-host shared-filesystem SQLite is not certified.
- Production requires tested backup/restore, disk monitoring, WAL checkpoint policy, worker heartbeats/lease sizing, structured logs and metrics for queue depth, oldest age, attempts, lease expiry, terminal failures and handler latency.
- Queue DB files should live on a private persistent volume with restrictive filesystem permissions and encryption at rest supplied by the host/storage layer.
- The separate per-account job DB does not create OS/container isolation. Tenant forecast and settlement data still flows through WP34's account storage router.
- The existing provider polling planner remains a separate ingestion-ledger concern. This work does not enable providers, schedule provider polling, create credentials or change provider permissions.
- Settlement handlers must call the tenant-bound service created by `AccountStorage.create_verified_settlement_service`; they must not inject shared ledgers/audit stores. Existing append-only settlement audit and WP30 verification gates remain in force. External settlement effects still need idempotent downstream semantics.

## Validation

Tests cover account-scoped idempotency, payload conflict detection, concurrent claims, lease recovery, bounded retries, cross-account lookup isolation and tenant-bound worker storage. CI results are authoritative; local test execution is not claimed.
