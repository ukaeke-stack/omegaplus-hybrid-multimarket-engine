# Per-market eligibility control

The `MarketEligibilityRegistry` records the current eligibility state independently for every market and preserves an append-only event history.

## States

- `benchmark_blocked`: required benchmark/readiness evidence is missing, skipped, failed, stale, or unavailable.
- `validation_pending`: research and independent validation are incomplete.
- `awaiting_human_approval`: evidence is assembled and awaits accountable human review.
- `approved`: a named human actor recorded approval against a SHA-256 evidence-package fingerprint.
- `rejected` and `suspended`: the market is not eligible.

A market with no state record returns `benchmark_blocked` and `eligible=false`. A skipped benchmark is never translated into a pass. Approval must carry the same evidence fingerprint that was submitted for human review. A later suspension/rejection revokes an earlier approval without deleting history.

## Boundaries

This is a control-plane ledger, not an evidence verifier. A fingerprint binds the approval record to a specific evidence package but does not establish that the package is authentic or sufficient. The trusted review process must independently validate provenance, chronology, holdout separation, calibration, settlement, and market-specific criteria before a human records approval. CI or benchmark actors cannot approve markets.

The shadow forecast runtime adapters require this registry and reject unknown, blocked, pending, rejected, or suspended markets. They check eligibility before computation and again before returning a result; paired shadow forecasts also recheck under a short writer reservation immediately before appending to the shadow ledger. Champion promotion also requires the registry, checks the candidate market identity against the independently assessed market, and requires the approval fingerprint to match the exact promotion-assessment fingerprint. This is control-plane gating, not production-serving authorization or deployment. It does not authorize betting.

## Durable safety operation outbox

`SafetyOperationOutbox` stores suspension/rejection requests in the same SQLite database and connection as the eligibility event ledger. Enqueueing is idempotent; requests remain pending until a worker claims and completes them. Leases, bounded retries, dead-letter status, and append-only audit events provide crash recovery and operator inspection. Applying the eligibility state and marking the operation committed share one SQLite transaction. The outbox does not start a worker process; an operator-managed worker must poll and process requests. It does not authorize production serving or wagering.

## Independent incident fallback

`SafetyIncidentJournal` is a separate durable SQLite journal for recording a safety-state change that could not be confirmed because the primary eligibility/outbox store was unavailable or its operation exhausted retries. It must be configured with a different database file from the eligibility registry. It records the requested state as `state_change_unconfirmed`; it never changes eligibility and never claims that a suspension or rejection succeeded.

Incident IDs are deterministic from the complete failure record, making exact retries idempotent. The journal preserves append-only opening and operator-resolution events, exposes unresolved incidents through `list_unresolved()`, and supports inspection with `get_incident()`. An operator resolution is an audit acknowledgement, not proof that the requested safety state was applied. The operator must separately verify or reapply the eligibility change before resolving the incident. If the independent journal itself cannot persist the record, the caller must surface that persistence failure through an external operational alert; no in-process component can guarantee durable recording when all configured storage is unavailable.

The incident journal is a fallback audit path, not an autonomous worker queue. It does not replace the primary outbox's lease/retry/commit workflow and does not authorize production serving or betting.


## Independent unconfirmed-safety incident journal

The registry's bounded retry wrapper can optionally receive a
`SafetyIncidentJournal`. When a suspension/rejection write exhausts retries
or fails with a SQLite operational error, the original exception still
propagates and the market remains unconfirmed. The wrapper attempts to record
the request, source database, error class/message, attempt count, actor, and
timestamp in a separate durable SQLite file. This separate store is
intentional: it can preserve an incident when the eligibility database is
locked or unavailable. If the incident journal also fails, the original
database exception is preserved and receives an exception note identifying
the journal failure; neither store is falsely reported as successful.

The incident journal is an append-only audit record with explicit
`unconfirmed` and operator-resolution history. It is not the execution queue
and does not itself suspend a market. Operators must resolve an incident only
after independently confirming the requested safety state or documenting an
alternative disposition. The outbox and incident journal are complementary:
the outbox retries durable queued operations when the eligibility database is
available; the separate incident journal records failed/unconfirmed attempts
when it is not.

## Explicit safety worker cycle

`SafetyOperationWorker.process_one()` performs at most one claim-and-apply
cycle when explicitly invoked by an operator-managed supervisor. It returns
an inspectable committed, retry-wait, dead-letter, or idle outcome. Only
SQLite lock/busy contention is classified as retryable; unexpected schema,
validation, and programming errors are terminal. If completion confirmation
is interrupted after a successful commit, the worker inspects the durable
outbox state before attempting failure handling.

The worker does not run continuously, create its own schedule, or emit
external alerts. A production supervisor still needs process lifecycle
management, heartbeat/lease monitoring, alert delivery, and operator
dead-letter recovery procedures. No worker service is deployed by this code.


## Queue health and controlled dead-letter recovery

The outbox exposes a read-only `status_summary(now=...)` snapshot with counts
by lifecycle state, expired-lease count, oldest unresolved-operation age, and
observation timestamp. It is a point-in-time database view, not a worker
heartbeat or proof that a supervisor is alive. External monitoring must
compare successive observations and alert when queue age, expired leases, or
dead-letter counts exceed operational thresholds.

Dead-letter requests can be reopened only through
`requeue_dead_letter()`. Recovery requires a named accountable operator, a
non-empty reason, and an evidence/ticket reference. The transaction resets
the attempt budget and appends an immutable `operator_requeued` audit event.
This is an explicit operator action, not automatic retry or proof that the
underlying fault is resolved. A recovered request remains pending until a
worker claims it; no background worker or alert channel is included.


## Persisted worker heartbeat visibility

The outbox can append worker heartbeat observations and report the latest persisted
observation per worker, including its status, age, and whether it exceeds a
configured staleness threshold. Heartbeat history is append-only and exact
retries are idempotent. A missing heartbeat is reported as monitoring not
configured; it is not treated as proof that a worker is stopped.

This is persisted telemetry only. A supervisor must explicitly emit heartbeats
on a schedule and deliver alerts based on successive health summaries. The
database cannot prove a process is alive between observations, and this
implementation does not install a supervisor, schedule heartbeat emission,
or send external alerts. A worker that cannot reach the database cannot
persist its heartbeat; external monitoring remains necessary for that failure.
