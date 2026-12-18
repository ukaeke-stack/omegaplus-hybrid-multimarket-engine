# WP58 — Provider evidence retry queue health monitoring

## Scope
Adds a deterministic, read-only operational snapshot to
`ProviderCandidateRegistry.evidence_retry_queue_health()`. The caller supplies
`now_utc`; no wall-clock lookup, network request, retry dispatch, or database
write occurs.

## Reported signals
- Latest retry state per provider/evidence kind: scheduled, completed, blocked, or none.
- Scheduled work split into due and future.
- Latest lease state: active, expired, completed, released, blocked, worker error, or none.
- Attempt count and configurable attempt exhaustion threshold.
- Evidence freshness status from the existing freshness policy.
- Cumulative worker-error count across the full lease history, plus a separate
  count of queues whose latest lease event is currently `worker_error`.
- A repeated-failure signal remains visible after a later successful claim or
  deferred retry; it is not inferred from only the latest lease event and is not
  a provider-quality verdict.

The report includes provider IDs, evidence kinds, safe reason codes, and UTC
timestamps. It excludes lease tokens, credentials, response bodies, and exception
messages.

## Safety boundaries
This snapshot is observational only. It does not alter rights approval, provider
allowlists, evidence baselines, retry schedules, feed polling, model activation,
or wagering. A queue-health signal is not an authorization decision.

## Validation
Unit tests cover deterministic repeated snapshots, read-only behavior, due work,
fresh evidence, active-to-expired lease classification, and repeated worker errors
that remain visible after a subsequent claim. GitHub Actions remains the authoritative
integrated test result.
