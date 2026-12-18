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

The shadow forecast runtime adapters require this registry and reject unknown, blocked, pending, rejected, or suspended markets. They check eligibility before computation and again before returning a result; paired shadow forecasts also recheck under a short writer reservation immediately before appending to the shadow ledger. Champion promotion also requires the registry, checks the candidate market identity against the independently assessed market, and requires the approval fingerprint to match the exact promotion-assessment fingerprint. This prevents approval for one market or one evidence package from being reused for another candidate.

The eligibility and champion ledgers use separate SQLite connections and are not a single distributed transaction. Champion promotion holds a write reservation on the eligibility ledger through the champion update. Shadow forecast adapters use short eligibility reservations before and after model computation, and paired-forecast adapters reserve only the ledger-append step. Concurrent suspension/rejection can therefore commit while model fitting is in progress; the final eligibility check then blocks publication or recording of a stale forecast. The reservation is held across the final eligibility-sensitive operation, including across SQLite connections/processes. This is serialized ordering, not distributed atomic commit. This is control-plane gating, not production-serving authorization or deployment. It does not authorize betting.


## Promotion and forecast/suspension concurrency

Champion promotion now acquires a write-reserving SQLite transaction on the
eligibility ledger before opening the champion-ledger transaction. The
eligibility decision and evidence fingerprint are checked while that
reservation is held. A concurrent suspension or rejection from another
connection/process must wait until the champion update commits or rolls back.
This prevents a market from being suspended between the eligibility check and
the champion pointer update. The two ledgers are still separate transactions,
so this is serialized cross-ledger ordering, not a distributed atomic commit.
SQLite lock timeout or database errors fail the guarded operation closed. The forecast guard does not authorize production serving and does not change a shadow forecast's non-production status.


## Retry and crash recovery

Eligibility event IDs are deterministic from the complete event payload. Repeating
an identical state-change request returns the existing event instead of inserting
a duplicate or failing on the unique constraint. This makes caller retries safe
when a response is lost after a successful commit. A changed reason, actor,
timestamp, state, or evidence fingerprint is a different event and is not treated
as an exact retry.

SQLite commits provide durable event history across registry close/reopen and
process restart. An interrupted transaction that never commits is rolled back
when the connection is recovered; its partial event is not treated as state.
The registry accepts a configurable `lock_timeout_seconds` (default 5 seconds). `set_state_with_retry` adds an optional bounded in-process retry wrapper for transient SQLite `locked`/`busy` errors, with configurable attempt count and capped exponential backoff. It preserves the exact event payload across attempts, so the deterministic event ID remains stable. Non-lock operational errors are not retried. If attempts are exhausted, the SQLite error propagates and no suspension/approval is confirmed. This wrapper is not a durable out-of-process queue; callers still need escalation and operator visibility.
It must be finite and non-negative; invalid values are rejected at construction.
SQLite lock contention beyond this bound raises `sqlite3.OperationalError`.
A failed state-change attempt does not create an event and must not be reported
as a confirmed suspension or approval. The caller may retry the exact same
request with bounded backoff after the competing transaction releases its lock;
deterministic event IDs make a retry safe if the earlier commit succeeded but
its response was lost. The registry does not provide a durable out-of-process
retry queue or guarantee that a caller will retry after a timeout. A suspension
request is only confirmed once `set_state` returns its committed event. The
caller remains responsible for surfacing an unconfirmed safety action and
escalating it rather than silently dropping it.


## Durable safety-operation outbox

`SafetyOperationOutbox` stores suspension/rejection requests in the same SQLite
database and connection as the eligibility event ledger. Enqueueing is
idempotent for an identical request and commits the request plus its audit
event together. Requests are not reported as completed when merely enqueued.

Workers claim requests under `BEGIN IMMEDIATE` using a unique lease token and
expiry. A crashed worker's lease can be reclaimed after expiry; an expired
worker cannot complete or fail the operation, even if no replacement worker
has claimed it yet. Retryable failures enter a bounded exponential-backoff
schedule. Non-retryable failures and exhausted attempts enter
`dead_letter`. Every lifecycle transition is recorded in an append-only
audit event table, and `get()` exposes the current status, attempt count,
lease/error metadata, and event history for operator inspection.

Most importantly, applying the market's `suspended`/`rejected` eligibility
event and changing the outbox row to `committed` occur in one SQLite
transaction. A failure during either write rolls both back. A suspension is
confirmed only when that transaction commits and the committed event is
returned. The outbox does not yet deploy or schedule a worker process; an
operator-managed worker must poll, claim, process, and surface dead letters.
It does not authorize production serving or wagering.
