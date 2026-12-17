# Phase 5 WP37 — Trusted tenant scheduler runner

## Implemented

- `TrustedAccountDirectory` protocol defines the server-side discovery boundary. The runner requests a bounded list of active account IDs from this directory; no client-supplied account list is accepted.
- `TenantSchedulerRunner.run_once` validates the directory result, rejects duplicates/invalid IDs/over-limit responses, then processes each tenant independently.
- Per-account cycle materializes due schedules and dispatches pending outbox rows into that account's WP35 queue.
- Work per cycle is bounded by account count, occurrences per account and dispatch count per account.
- A tenant failure does not stop processing other tenants. Reports expose stable exception class codes only, not raw exception messages or payload data.
- Partial materialization/dispatch counts are retained in the cycle report if a later step for that tenant fails.
- Tests cover trusted discovery, account isolation, invalid directory responses, limits, future schedules and per-account failure isolation.

## Deployment contract

A production implementation of `TrustedAccountDirectory` must query the authoritative server-side tenant/account directory and return only active accounts that the scheduler is authorized to process. It must not accept IDs from request bodies, query parameters, schedule payloads or user-controlled configuration.

The runner is a callable library entry point, not a daemon, cron job, hosted service or production deployment. An operator must provide a process supervisor and invoke `run_once` on a defined cadence. Production should add a distributed/singleton scheduler lock if more than one runner process can operate concurrently, health checks, cycle metrics, alerting, graceful shutdown and bounded account pagination.

## Operational semantics and limitations

- The schedule database and queue database are separate SQLite files. The outbox plus deterministic job idempotency key makes retries safe, but dispatch is not a cross-database atomic transaction.
- WP35 job execution remains at-least-once. Handlers must use the queue job ID as downstream idempotency key for external side effects.
- A single cycle processes at most the configured account/occurrence/dispatch limits. Repeated cycles are required to drain larger backlogs.
- Assumes private durable single-host storage with SQLite WAL; not a distributed scheduler or multi-host coordination mechanism.
- No real identity provider, account directory adapter, cron service, HTTP endpoint, provider credentials, polling handlers, deployment or production activation is included.