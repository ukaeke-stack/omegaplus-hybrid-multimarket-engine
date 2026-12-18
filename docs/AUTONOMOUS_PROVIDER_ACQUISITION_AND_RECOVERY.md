# Autonomous provider acquisition, qualification, and recovery

## Acquisition: discover candidates, do not auto-trust them

The engine's provider-acquisition workflow has two separate stages:

1. **Candidate discovery.** A configured discovery adapter may search public official
   league/federation data portals, provider directories, API catalogues, and vendor
   documentation. Candidate listings and marketing claims are untrusted input.
   The adapter records the provider identity, official API documentation, terms,
   discovery reference, advertised coverage, and the exact capability evidence
   found. It must not scrape behind logins, bypass access controls, or treat a
   publicly reachable endpoint as permission to use the data.
2. **Qualification and approval.** A candidate remains disabled until an
   administrator/legal reviewer records evidence of API access rights, commercial
   use, retention rights, and any redistribution rights required by the product.
   The candidate must also demonstrate stable record IDs and timezone-aware
   kickoff data. A live-capture approval does not automatically qualify the
   provider for historical benchmarking.

The provider source assessment code enforces this distinction. It separately
reports eligibility for prospective live capture and historical point-in-time
benchmarks. Historical eligibility additionally requires documented result
publication timestamps, immutable point-in-time snapshots, and correction
history. No source is promoted based only on an API key, a free tier, public
availability, or a vendor's claim of historical coverage.

## Preferred source hierarchy

- Primary official league, federation, or competition match centres for fixture,
  kickoff, result, and correction corroboration, subject to their terms.
- Licensed data providers with explicit written rights for the required
  collection, retention, commercial use, and (where needed) redistribution.
- Independent secondary sources for cross-checking identity, status, and score.
- Community-maintained or undocumented sources may be discovery leads only; they
  are not sufficient as the sole benchmark or settlement authority.

The source must be selected per data capability. A source can be acceptable for
fixture identity and kickoff but unacceptable for result publication timing or
historical backtesting. Different markets and competitions may require different
approved source combinations.

## Timestamp contract (MODEL-12)

Never collapse these timestamps into one field:

- `kickoff_at_utc`: scheduled match start, from the competition/provider.
- `result_published_at_utc`: when the named provider/official source says the
  result became publicly available, with an evidence reference.
- `first_observed_at_utc`: when OMEGAPLUS first captured the record, generated
  by the ingestion clock and immutable observation process.
- `retrieved_at_utc`: when a later request downloaded a response or archive.

For point-in-time backtests, use the conservative availability bound:
`max(result_published_at_utc, first_observed_at_utc)`. If publication time is
missing, first observation is the only defensible availability bound. A bulk
archive downloaded today cannot be backdated to the historical match date.
Never substitute file modification time, generic retrieval time, midnight,
season date, or an inferred value for a missing timestamp.

All timestamps must be timezone-aware and normalized to UTC. Missing, naive,
future, impossible-order, or stale source timestamps are data-integrity failures.
The record is not silently repaired. The source response is excluded from market
discovery, model training, evaluation, and settlement evidence until corrected
source metadata is captured and reviewed.

The MODEL-12 temporal evidence contract and append-only observation ledger are
now included in the main autonomous lifecycle branch. The ledger stores the
exact payload bytes and SHA-256 digest, capture time, provider revision, endpoint,
HTTP status, and an allowlist of non-secret response headers. Authorization,
cookies, and other unapproved headers are never stored. Corrections are appended
as new observations; previous observations are not overwritten. As-of queries
must select only observations captured by the requested cutoff.

## Failure handling

Every failed provider response is excluded from the current discovery and
training cycle. The scheduler classifies failures into three paths:

| Failure | Automatic action | Recovery |
|---|---|---|
| Timeout, connection failure, HTTP 408/425/429, HTTP 5xx | Retry with bounded exponential backoff; no failed payload is used | Retry after backoff |
| HTTP 401/403, revoked/unclear rights, unauthorized source, identity mismatch | Quarantine provider; stop polling | Explicit rights/credential review, then recorded manual clearance |
| Missing/naive/stale/future timestamp, malformed schema, invalid record identity or other integrity error | Quarantine provider; stop polling | Fix adapter/source mapping, capture fresh evidence, review, then clear quarantine |

Quarantine state is durable in the polling database. A quarantined provider
cannot be claimed by another scheduled tick. Clearing quarantine requires a
reviewer identity, a reason, and a timestamp; the action is recorded in an
append-only local provider-poll event table. Re-registering a provider or waiting
for its backoff does not clear quarantine.

Retryable errors use the existing bounded exponential backoff. The scheduler
stores sanitized error codes, not raw response bodies, credentials, or exception
messages. The provider health record retains last attempt, last success,
consecutive failures, last error, and quarantine state.

## Timestamp error example

If a provider sends a result with a timestamp that is older than the configured
freshness window, has no timezone, or is implausibly in the future:

1. Reject the entire provider response for that polling tick.
2. Do not create market offers, model-training jobs, or settlement evidence from
   that response.
3. Record a sanitized timestamp-validation error and quarantine the provider.
4. Keep previously captured observations unchanged.
5. Correct the provider adapter mapping or obtain valid source metadata.
6. Capture a new response with valid timezone-aware source timestamps.
7. Require an explicit reviewer to clear quarantine; only then can polling resume.

Do not weaken timestamp thresholds or manufacture a timestamp to make a test
pass. A test fixture with a stale timestamp must be corrected if the fixture is
wrong; a real stale source must remain rejected.

## Operational boundaries

This code establishes provider qualification rules, temporal evidence, an
observation ledger, error classification, durable quarantine, and reviewed
recovery. It does **not** yet connect a live public search service, vendor
directory, licensed provider API, provider credentials, or feed adapter. It also
does not prove contractual rights, authenticate provider timestamps, or create
a multi-host scheduler. Those integrations require verified provider-specific
contracts, authorized credentials, adapter conformance tests, trusted timestamp
provenance, and deployment operations.

Until those prerequisites are completed, the engine must report "no qualified
provider" rather than fabricate data or silently fall back to an unapproved feed.


## MODEL-12 provider assessment carried into the core branch

The 16 December 2026 documentation review did not qualify a complete historical
benchmark source:

| Candidate | What its reviewed documentation established | Unresolved gate |
|---|---|---|
| Sportmonks Football API v3 | Fixture kickoff timestamps, fixture state, historical fixtures | `last_processed_at` was not documented as first-publication time for each result |
| football-data.org | Match UTC date, status, competition and season identifiers | No documented per-result publication/first-observed timestamp |
| OpenLigaDB | Match date/time, league and team identifiers; community-maintained results | No per-result publication timestamp or sufficient independent completeness/timeliness assurance |
| Football Fixtures API | Historical kickoff field and stable match/team identifiers | No demonstrated result-publication timestamp or immutable historical snapshots; commercial rights still require confirmation |
| Football Soccer API | Advertised historical archive and match IDs | No demonstrated first-publication timestamps or independently archived point-in-time snapshots; terms require review |

This is a documentation screen, not a provider certification, API test, legal
opinion, or proof of account coverage. These providers remain candidates only;
none is automatically connected or approved by the new source-discovery code.


## Supervised execution and lease heartbeat

The scheduled discovery tick now renews its exact provider lease in a background
heartbeat while a provider adapter is fetching. The heartbeat uses the lease
token; it cannot renew a superseded worker's lease. If renewal fails, the fetched
response is discarded and cannot enter discovery. Freshness is checked against
the fetch completion time after a long request, not merely against the tick's
start time.

`ScheduledDiscoverySupervisor` provides an interruptible service loop:
- graceful stop through a stop signal;
- bounded exponential retry after unexpected tick failures;
- retry backoff reset after a successful tick;
- sanitized failure callback for operational logging;
- cycle-limited execution for controlled service checks.

Run this loop under an external process supervisor with a restart policy. The
SQLite polling registry survives process restart on one host; expired leases
become claimable after restart. This implementation is not a distributed
multi-host scheduler. Production deployment still needs a durable volume,
single active scheduler instance (or a future shared database/lease service),
process restart policy, secret injection, metrics/log shipping, and alerting.


## Training handoff crash semantics and idempotency

The durable training-dispatch queue stores a stable canonical `contract_id` as the handoff identity. A pending item survives process restart and is eligible for retry when the same contract is rediscovered as eligible. A rejected or missing contract is not dispatched merely because an older queue entry exists.

The handoff is **at-least-once**, not exactly-once. A process can stop after the training service accepts a request but before the local queue records it as dispatched. The queue will then retry after restart. Therefore the downstream training worker must persistently deduplicate requests by `contract_id` (or a derived immutable idempotency key) before creating a training run. Without downstream idempotency support or a shared transaction spanning both systems, claiming exactly-once execution would be incorrect. The queue's local `dispatched` status alone cannot prove that a remote training job ran exactly once.


## Capture authorization is a pre-poll gate

For ledger-enabled production ticks, a provider must have a matching
provider-scoped capture authorization whose UTC validity window is active
before the adapter is contacted. Missing, mismatched, not-yet-valid, and expired
authorizations are skipped before network access. The capture boundary checks
the same authorization again at the actual observation instant, so an
authorization that expires while a request is in flight cannot authorize a
later capture. A skipped provider produces no observation or discovery input.


## Captured-observation reconciliation and crash recovery

Every newly appended provider observation is inserted into a durable pending-processing
journal in the same SQLite transaction as its raw evidence. Identical capture retries
do not create duplicate pending entries. The journal uses an expiring lease and opaque
lease token so two workers cannot both own the same pending observation. Expired leases
can be reclaimed after a worker or host restart; a worker with a superseded or expired
token cannot acknowledge the observation.

`process_pending_observations` is the recovery-worker boundary. Its processor callback
must:
1. Parse only the exact captured payload and verify source identity against the captured
   record ID and provider provenance.
2. Rebuild the canonical market contract using the normal discovery/validation rules.
3. Persist the contract and any idempotent downstream enqueue in the market registry.
4. Return the stable canonical contract ID only after that durable write succeeds.

The worker then acknowledges the observation in the observation-ledger database.
These are deliberately separate database transactions; there is no claim of atomic
cross-database commit. If the process stops after the market-registry write but before
the ledger acknowledgement, the observation is replayed after lease expiry. The
processor must therefore use deterministic contract IDs and idempotent registry writes.
If processing fails, the observation remains pending; only a later worker can reclaim
it after lease expiry. Provider payloads and exception messages are not copied into
recovery error records.

The worker provides the lease/retry boundary, not a provider-specific parser. No
provider parser is considered connected until its source identity checks, payload
schema validation, canonical contract persistence, and replay/idempotency behavior
have their own tests. This mechanism does not retroactively establish historical
publication timestamps or make bulk archives eligible for MODEL-12 backtesting.
