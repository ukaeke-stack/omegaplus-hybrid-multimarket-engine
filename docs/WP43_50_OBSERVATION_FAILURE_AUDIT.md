# WP43.50 — Durable observation processing failure audit

The observation ledger now records a bounded append-only failure event whenever
the recovery worker's processor raises an exception.

Each event contains only:
- observation ID;
- worker ID;
- fixed sanitized failure code (`PROCESSOR_FAILURE`);
- timezone-aware failure timestamp.

The event excludes exception messages, provider payloads, credentials, and
request/response secrets. Failure events survive process restart and cannot be
updated or deleted through the ledger database triggers.

A failed observation remains pending under its existing lease and becomes
eligible for recovery after lease expiry. This audit record does not release or
extend the lease, acknowledge the observation, or imply successful processing.
The processor must still persist contracts and downstream handoffs idempotently.

This is a local SQLite append-only audit boundary, not tamper-proof remote
storage or a distributed audit service.
