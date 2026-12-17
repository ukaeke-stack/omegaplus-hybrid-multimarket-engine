# Phase 5 WP36 — Tenant-aware recurring scheduler

## Implemented

- `TenantScheduleRouter` creates a separate schedule database per trusted account using a SHA-256-derived filename; account identifiers are not path components.
- `TenantScheduleStore` stores interval schedules, pause/resume state, next-run timestamps and a transactional dispatch outbox.
- Supported intervals are 60 seconds through 30 days. First-run timestamps must be timezone-aware UTC-convertible values and cannot be in the past.
- `materialize_due` atomically records due occurrences in the outbox and advances schedule cursors. Catch-up is bounded per call (maximum 1,000 occurrences).
- `dispatch_outbox` enqueues each occurrence into the account's WP35 `TenantJobQueue` using a deterministic occurrence key. If the process crashes after enqueue and before outbox acknowledgement, replay is safe because queue enqueue is idempotent.
- Schedule payloads use the WP35 finite-JSON and 64 KiB constraints. No user-supplied callable or handler name is executed; job handlers remain server-registered in `TenantJobWorker`.
- Schedules are isolated by account, and the schedule DB records an immutable account identity row checked on open.

## Required integration boundary

A trusted server-side scheduler process must enumerate eligible account IDs from an authorized tenant directory and call `open_account(account_id)` for each one. Never accept an account ID from an unauthenticated request, schedule payload or client-side job. The scheduler should run bounded materialize/dispatch cycles, export metrics, and alert on old undispatched outbox rows and overdue schedules.

This WP adds a scheduler library, not a running daemon, cron deployment, API endpoint, account-discovery service, admin UI or provider polling integration. It does not activate schedules in production.

## Delivery and execution semantics

- Schedule materialization is transactional within the schedule database.
- Dispatch is at-least-once across the schedule DB and queue DB; deterministic idempotency keys prevent duplicate queue rows.
- Worker execution remains at-least-once per WP35. External side effects must use the queue job ID as their downstream idempotency key.
- Interval schedules use fixed cadence from the prior due timestamp. Delayed scheduler runs catch up occurrences in bounded batches; they do not silently skip elapsed intervals.
- Operators must monitor catch-up backlog to avoid unbounded lag.

## Production limitations

The implementation assumes a single host with private durable storage and SQLite WAL. It is not a distributed scheduler or multi-host consensus mechanism. Production still requires private persistent volumes, encryption and backup/restore drills, a trusted tenant directory and identity provider, a deployed scheduler service, operational metrics/alerts, deployment-level concurrency tests and a documented retention policy. No production deployment or merge is included.
