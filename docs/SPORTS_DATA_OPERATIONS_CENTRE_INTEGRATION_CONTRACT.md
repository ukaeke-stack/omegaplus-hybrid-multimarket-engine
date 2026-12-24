# Sports Data Operations Centre — Integration Contract

**Status:** Architecture contract; implementation is incremental and evidence-gated. This document does not claim that provider polling, worker telemetry, historical training or production deployment is active.

## Purpose

Provide one authenticated operational view across the global sports catalogue, provider access, fixture ingestion, result collection, timestamp/provenance quality, historical-data readiness and market research eligibility. The Operations Centre is a control-plane observability surface, not a prediction interface and not a source of synthetic health signals.

The catalogue must remain globally discoverable. Operational availability and research eligibility are separate per-competition, per-provider and per-market decisions. A competition being registered or listed must never imply that fixtures, results, odds, statistics or training data are available.

## Existing implementation boundaries

The following work exists in separate, unmerged pull requests at the time this contract was written:

| Capability | Existing work | Current boundary |
|---|---|---|
| Global competition and season identity | PR #770 | Durable SQLite catalogue and provider crosswalks; no live provider sync or entitlement proof |
| Competition coverage read model and browser page | PR #771 | Authenticated, paginated, read-only catalogue/evidence view |
| Read-only registry access and SQLite diagnostics | PR #772 | Read-only file-backed access and SQLite checks; not provider or worker health |
| Account-scoped provider/collector status API | PR #745 | Injected resolvers; unavailable source must return unavailable, not fabricated status |
| Strict provider/collector status validation | PR #746 | Validates identity, status, timestamps and counters; no global scheduler connection |
| Prospective result-poll lifecycle ledger | PR #732 | Offline append-only poll evidence primitive; not yet wired to production transport/collectors |
| Historical StatsBomb adapter | PR #751 | Parser/metadata adapter only; commercial rights review and result-publication evidence remain unresolved |
| Expected-goals cutoff guard | PR #753 | Uses retrieval/observation cutoff to prevent late-observed outcome leakage; retrieval time is not exact provider publication time |

These branches are not assumed merged or production-connected. Integrations must be reviewed against their exact current heads before implementation. Do not duplicate their contracts or silently depend on an unmerged branch.

## Operations Centre information architecture

The first version should expose these independently sourced panels:

1. **Global competition catalogue** — sport, country/region, gender, age group, scope, competition, season, provider crosswalk and catalogue coverage level.
2. **Provider access** — configured provider identity, account/tenant scope, last verified connection, entitlement evidence, quota/plan evidence and source timestamp.
3. **Fixture ingestion** — worker identity, collection run, requested scope, start/end times, records received, accepted/rejected/quarantined counts, cursor/checkpoint and last successful observation.
4. **Result collection** — poll attempts, transport outcome, provider fixture identity, response digest, first observed not-settled/completed bracket and reviewed canonical binding.
5. **Data truth and provenance** — source reference, retrieval timestamp, raw-payload digest, mapping decision, timestamp quality, duplicate/conflict state and human-review state.
6. **Historical readiness** — per-dataset counts for raw, normalized, identity-resolved, kickoff-verified, result-label-verified, point-in-time eligible and quarantined records.
7. **Research and model gates** — competition/market eligibility, eligible sample count, chronology audit reference, validation window, calibration evidence and explicit blockers.
8. **Operational incidents** — bounded failure categories and links to run/evidence records; never include credentials, tokens or raw secrets.

The first release may show unavailable panels with explicit reasons. It must not fabricate a healthy/failed state merely to fill the layout.

## Canonical status vocabulary

Use explicit states rather than overloading a single green/red health field:

- `not_configured`: no configuration exists.
- `not_connected`: a configured source has no verified connection.
- `telemetry_unavailable`: the system cannot currently establish runtime state.
- `unknown`: a source returned no interpretable state.
- `healthy`: only when authoritative, fresh telemetry confirms the required checks.
- `degraded`: authoritative telemetry confirms partial operation or a defined threshold breach.
- `failed`: authoritative telemetry confirms a failed operation.
- `stale`: the last known observation exceeds a documented freshness threshold.
- `disabled`: deliberately inactive by configuration or safety gate.
- `blocked`: a downstream gate failed or required evidence is absent.

Every status record must include the source of truth, observation timestamp, scope, and freshness policy. A status without those fields is not eligible to be rendered as current health.

## Source-of-truth and trust rules

### Provider connectivity

Provider health must come from a real connection check or authenticated provider response, not from a competition crosswalk or API key being present in environment configuration. Entitlement must be evidenced separately from connectivity. Never expose provider secrets in UI, API responses, logs or diagnostic payloads.

Account-scoped status resolvers from PRs #745/#746 cannot be repurposed as global provider telemetry unless a reviewed tenancy and authorization model proves that the queried records belong to the requesting account. The global registry and collector scheduler are not automatically account-scoped.

### Fixture and result collection

A collection run is an event with an immutable identity and provenance. Counters must distinguish received, parsed, accepted, rejected and quarantined records. A completed job is not proof that all expected fixtures were collected. A successful HTTP response is not proof that its payload contained valid results.

Result polling must preserve request-start, response-received and ledger-recorded timestamps independently, plus response digest and provider fixture identity. First observed completion is an upper bound on result availability, not the provider's exact publication timestamp. Transport failures must remain evidence and must never be parsed as successful result payloads.

### Timestamp and chronology evidence

Keep these timestamp concepts separate:

- scheduled kickoff in the competition's documented timezone;
- normalized kickoff UTC and the mapping evidence used;
- request start and response receipt;
- local retrieval/observation timestamp;
- provider-declared publication/update timestamp, if its semantics are documented;
- independently evidenced first result-publication timestamp, if available.

Do not relabel retrieval time, `match_available`, `last_updated`, file modification time or first observed completion as exact result-publication time. Chronological training eligibility requires a documented point-in-time rule and independent evidence sufficient for that rule. Missing evidence means blocked, not passed.

### Historical data

A source adapter being implemented or parsing successfully does not approve its data for commercial training. Rights review, source provenance, fixture identity, kickoff integrity, label integrity and point-in-time availability are independent gates. Dataset summaries must distinguish raw totals from retained, quarantined and eligible populations.

## API and read-model rules

- Read endpoints are authenticated, bounded, no-store and read-only by default.
- Every query has an explicit scope (sport, provider, account/tenant, competition, season and/or time range as applicable).
- Pagination is mandatory for unbounded collections; report total matching records separately from returned records.
- Summary metrics must declare whether they cover the full filtered population or only the current page.
- Responses include `observed_at_utc`, `source`, `scope`, `status` and freshness/age metadata where applicable.
- Unknown or repeated query parameters fail closed.
- Missing configured databases or telemetry sources return a clear unavailable response; never create an implicit database or synthesize a successful empty result.
- Do not return credentials, raw authorization headers, secret environment values or unrestricted provider payloads.

## Research-eligibility ladder

A competition/market must pass each applicable gate independently:

1. Catalogue identity is registered and collision-free.
2. Provider crosswalk and access entitlement are verified.
3. Fixture coverage is measured against an explicit expected population.
4. Canonical fixture identity and team/competition mapping are resolved.
5. Kickoff timestamps and timezone provenance are verified.
6. Result labels are verified and independently sourced.
7. Point-in-time result-availability evidence satisfies the training cutoff policy.
8. Rights review permits the intended use.
9. Dataset quality and sample-size thresholds pass.
10. Market-specific model validation and calibration pass.
11. Publication/serving authorization is explicitly granted.

Passing one stage never implies later stages. Research eligibility is not live-serving approval.

## Delivery sequence

1. Preserve and verify the existing registry and read-only admin work (PRs #770–#772); resolve stacked-branch divergence before merge.
2. Review provider/collector API contracts (PRs #745/#746) and identify whether a separate global telemetry source exists. Do not bridge account-scoped resolvers into global operations without tenancy proof.
3. Wire the prospective result-poll ledger (PR #732) into a real collector transport only after lease-loss handling, response persistence, concurrency and failure paths are tested. Keep collectors disabled until explicitly enabled by deployment configuration.
4. Build ingestion-run and source-evidence read models from persisted operational events, not hand-maintained status flags.
5. Connect the UI panels to those read models. Show `not_configured` or `telemetry_unavailable` until the source is real.
6. Add end-to-end tests for stale telemetry, missing sources, partial collection, duplicate payloads, provider identity collisions, tenant isolation and exact timestamp semantics.
7. Only then assess production database, durable worker, backup, alerting and deployment requirements.

## Current explicit blockers

- No verified live provider/collector telemetry integration is established by the registry admin console.
- The prospective result-poll ledger is not yet wired to production collector transport.
- Historical sources do not currently establish per-match exact result-publication timestamps across the required population.
- The MODEL-12 WFD chronological audit remains skipped while its evidence requirements are unmet.
- StatsBomb commercial training rights remain unapproved in the adapter work.
- SQLite registry storage is a local/single-process contract, not a completed multi-instance production persistence design.
- No second sport should become operational until its own data, identity, model, market and settlement gates pass.

## Acceptance criteria

- An administrator can distinguish catalogue registration from provider access, fixture coverage, result collection and model readiness.
- Every displayed operational status links to authoritative source evidence and has a visible observation time/freshness state.
- Missing telemetry is displayed as unavailable, never as healthy.
- Global and account-scoped records cannot leak across tenant boundaries.
- Poll failures, partial ingestion, quarantines and late observations remain auditable.
- No historical row becomes training-eligible solely because a parser accepts it or a retrieval timestamp exists.
- No UI action can start/stop collectors, modify provider credentials or grant research/live eligibility in this read-only phase.


## Implemented status-normalization primitive

The branch now includes `omegaplus_engine.operations.status.StatusObservation` and
`render_status_observation`. This is a pure normalization contract for future
authoritative integrations; it does not query providers, workers or databases.

The primitive requires a named source, non-empty explicit scope, a timezone-aware
observation timestamp and a positive integer freshness threshold. Runtime
`healthy`, `degraded` and `failed` claims require an evidence reference.
Telemetry-bearing observations become `stale` only when their age exceeds the
declared threshold; the original reported status remains available separately.
Configuration states such as `disabled` and `not_configured` are not mislabeled
as stale. Timestamps are emitted in UTC, and observations more than 60 seconds
in the future are rejected.

This primitive is not yet wired to a real telemetry source or the browser
administration console. It must not be used to create placeholder provider or
collector rows. Tests cover provenance requirements, freshness boundaries,
timezone normalization, future clock skew, invalid scope and status values.


## Implemented ingestion-run event ledger primitive

The operations package now includes `IngestionRunEvent` and
`IngestionEventStore` as an offline persistence primitive for future fixture
and data-ingestion workers. The store records immutable run events in SQLite;
it does not start workers, call providers, or imply that any real ingestion
pipeline is connected.

The event lifecycle is `started`, `progress`, and one terminal event
(`completed`, `partial`, `failed`, or `cancelled`). Each event requires
an explicit `sport_id` scope, source identifier, event/run identity and
timezone-aware observation timestamp. Source and scope remain fixed for a
run. Counters are cumulative, non-negative integers and cannot regress.
Accepted, rejected and quarantined counts cannot exceed parsed records;
parsed cannot exceed received.

Events are append-only at the SQLite trigger level. Replaying an identical
event ID and evidence is idempotent; reusing an event ID with conflicting
evidence is rejected. Events after a terminal run state are rejected.
Timestamp regressions are retained as observed evidence and surfaced as
`timestamp_order_anomaly`; the store does not rewrite event times or use
sequence order as a substitute for provider publication time.

The read model supports run detail, sport/source filters and bounded
pagination with full-filtered-population totals. It reports persisted
collection events only. It does not infer worker health, provider entitlement,
fixture completeness, result availability, historical chronology, model
readiness or live-serving permission. No production worker or admin endpoint
is connected to this primitive yet; the current SQLite implementation is
single-process/local persistence groundwork, not a multi-instance deployment
design.


### Authenticated ingestion-run read endpoint

The service exposes `GET /api/v1/admin/ingestion-runs` behind the existing
Basic Authentication boundary. It requires an explicit
`OMEGAPLUS_INGESTION_EVENTS_DB` path and opens that existing database in
SQLite `mode=ro`; it does not create a missing database or initialize schema
during a GET request.

Supported query parameters are `run_id` for one run's ordered event history,
or `sport_id`, `source`, `limit` and `offset` for a bounded run listing.
Unknown, repeated, blank or mixed single-run/list parameters are rejected.
Unknown run IDs return 404; an unconfigured or unavailable store returns 503.
Responses are no-store and use the common security headers.

This endpoint is a read-only projection of persisted ingestion events. A
`running` label means the latest recorded event is `started` or `progress`;
it does not prove that a worker process is alive or that a provider is healthy.
No browser console panel or production worker writes to this database yet.


### Ingestion run panel in the authenticated admin console

The existing authenticated competition-coverage console now includes a
read-only Fixture ingestion runs panel. It queries the authenticated ingestion
run endpoint with same-origin credentials, sport/source filters and bounded
pagination. It displays persisted run state and cumulative received, parsed,
accepted, rejected and quarantined counters.

If the event database is not configured or unavailable, the panel reports that
state and displays no authoritative run data. It does not insert placeholders
or translate an unavailable source into a healthy status. A displayed
`running` state is derived from the latest persisted event only and is not a
worker heartbeat or proof of provider connectivity. The panel does not expose
collector start/stop controls.


### Persisted ingestion-event freshness

The ingestion-run read model evaluates the age of the latest persisted event
against an explicit positive freshness threshold (default 900 seconds). It
returns the evaluation timestamp, event age and one of fresh, stale,
clock_skew or terminal. Terminal runs remain terminal rather than becoming
stale merely because they completed in the past. Future-dated latest events are
reported as clock skew, not fresh activity.

This is event-recency metadata only. Stale means no newer event has been
persisted within the selected threshold; it does not establish that a worker
is dead, a provider is disconnected, or a collection failed. The endpoint
accepts an optional freshness_threshold_seconds parameter for explicit
evaluation and validates it as a positive integer. The default threshold is
a provisional read-model default, not a provider-specific service-level
objective. No heartbeat source or automatic worker-health inference is added.
