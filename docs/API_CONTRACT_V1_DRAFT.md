# OMEGAPLUS Serving API Contract v1 — Draft

**Status:** Draft for engineering review; not implemented or approved for production.  
**Audience:** Engine, serving, web and mobile teams.  
**Compatibility rule:** The engine is authoritative. Clients render server-owned values and must not calculate or infer forecasts, confidence, odds, expected value, settlement, or market readiness.

## 1. Scope and non-goals

This contract defines the first client/server boundary for fixture discovery, market availability, forecast submission, job polling, forecast evidence, and abstention. It is a design artifact only. It does not assert that these endpoints, authentication, persistence, or serving infrastructure currently exist.

Version 1 intentionally excludes user accounts, saved selections, multi-match pricing, bet placement, payments, and report ingestion. Those require separate contracts and security review.

Base path: `/api/v1`. All timestamps are RFC 3339 date-times with an explicit UTC offset; servers emit UTC (`Z`). JSON uses UTF-8.

## 2. Contract principles

1. **No client-side prediction logic.** Probabilities, model identifiers, readiness, evidence, and warnings originate from the engine.
2. **Explicit lifecycle.** A market's lifecycle is distinct from whether a particular fixture has enough data for a forecast.
3. **No silent fallback.** Unknown market IDs, unsupported fixtures, unavailable models, and unsupported lines return explicit errors or abstentions.
4. **Immutable forecast record.** Once issued, a forecast's inputs, output, model version and timestamps are not overwritten. Corrections create a superseding record with an audit link.
5. **Temporal integrity.** A request declares its intended forecast cutoff. The server validates it against kickoff and available feature/data cutoffs.
6. **Idempotent submission.** Clients provide an idempotency key for retryable forecast creation.
7. **Safe enum evolution.** Clients must preserve and display unknown enum values as unsupported/unknown rather than mapping them to an available state.

## 3. Shared identifiers and lifecycle

Identifiers are opaque strings. Clients must not parse their internal structure.

### Market lifecycle

| Value | Meaning | Client behaviour |
|---|---|---|
| `planned` | Contract/catalogue entry only; no forecast serving | Disable request |
| `research_only` | Research workflow only; never imply production readiness | Show explicit research-only label; require server-authorized opt-in |
| `prospective_tracking` | Immutable pre-match tracking is active; not a user-facing recommendation | Do not present as an approved recommendation |
| `approved` | Passed the documented release gates for the declared serving scope | May request if fixture-level availability also permits |

The current Python catalogue uses `research` and `planned`. Mapping `research` to API `research_only` is a proposed adapter mapping, not a current implementation. No market is promoted by this contract.

### Fixture status

Known values: `scheduled`, `live`, `completed`, `postponed`, `cancelled`, `abandoned`, `unknown`.

A pre-match forecast request is rejected unless fixture status is `scheduled`, identity is verified, kickoff is in the future relative to server time, and market availability permits the request. The server is authoritative for this decision.

### Fixture-level availability

Known values: `available`, `unavailable`, `insufficient_data`, `stale_data`, `not_evaluated`, `not_supported`.

Market lifecycle and fixture-level availability must both be shown. `approved` does not imply every fixture is eligible.

## 4. Resource shapes

### Fixture summary

```json
{
  "fixture_id": "fx_opaque",
  "status": "scheduled",
  "kickoff_utc": "2026-12-14T18:30:00Z",
  "competition": {"id": "cmp_opaque", "name": "Competition name"},
  "home_team": {"id": "team_home", "name": "Home team"},
  "away_team": {"id": "team_away", "name": "Away team"},
  "identity_status": "verified",
  "source_freshness": {
    "state": "current",
    "last_verified_at": "2026-12-14T10:00:00Z"
  }
}
```

Fixture identity and names are canonical server data. Do not substitute a similarly named fixture if an ID cannot be resolved.

### Market availability

```json
{
  "market_id": "over_2_5",
  "lifecycle": "research_only",
  "fixture_availability": "insufficient_data",
  "settlement_definition": "90 minutes plus stoppage time; extra time excluded",
  "reason_codes": ["COVERAGE_BELOW_REQUIREMENT"],
  "evaluated_at": "2026-12-14T10:05:00Z"
}
```

The example is illustrative only. It is not a statement about current fixture availability or market approval.

### Forecast request

```json
{
  "fixture_id": "fx_opaque",
  "market_id": "over_2_5",
  "requested_at": "2026-12-14T10:10:00Z",
  "forecast_cutoff_utc": "2026-12-14T10:10:00Z",
  "purpose": "research"
}
```

Rules:
- `fixture_id`, `market_id`, and both timestamps are required.
- `purpose` is one of `research` or `serving`; authorization and lifecycle gates are enforced server-side.
- Client-supplied timestamps are intent/context, not proof that the data was knowable then. Server records its own receipt and validated feature cutoff.
- Request bodies must not accept client-supplied probabilities, confidence, odds, model version, settlement, or outcome.
- Require `Idempotency-Key` header (opaque, per-user scope) on forecast creation.

### Forecast job

```json
{
  "job_id": "job_opaque",
  "state": "queued",
  "submitted_at": "2026-12-14T10:10:01Z",
  "poll_after_seconds": 2
}
```

Known job states: `queued`, `running`, `succeeded`, `abstained`, `failed`, `expired`.

### Forecast result

```json
{
  "forecast_id": "fc_opaque",
  "fixture_id": "fx_opaque",
  "market_id": "over_2_5",
  "lifecycle": "research_only",
  "generated_at": "2026-12-14T10:10:03Z",
  "forecast_cutoff_utc": "2026-12-14T10:10:00Z",
  "model": {"model_id": "model_opaque", "version": "version_opaque"},
  "data": {
    "dataset_fingerprint": "sha256:...",
    "feature_version": "feature-version",
    "coverage": "coverage-summary"
  },
  "probability": {
    "kind": "binary",
    "outcomes": [
      {"outcome": "over", "value": 0.61},
      {"outcome": "under", "value": 0.39}
    ]
  },
  "uncertainty": {"method": "method-identifier", "summary": "server-authored summary"},
  "warnings": [],
  "settlement_definition": "90 minutes plus stoppage time; extra time excluded"
}
```

This is a shape example only. Numeric values are synthetic and must never be displayed as a real forecast.

Probability rules are market-specific:
- `binary`: exactly the two catalogue outcomes, values in [0,1], sum within documented numerical tolerance of 1.
- `categorical`: every mutually exclusive catalogue outcome, values in [0,1], sum within documented numerical tolerance of 1.
- `event_set`: named events may overlap; each value is in [0,1], and values are not required to sum to 1. The response must include an explicit event-set definition.
- Missing, malformed, incomplete, or non-finite probabilities invalidate the result. The client must not repair them.

A result may include no `probability` when state is `abstained`; the abstention response must include a stable reason code and human-readable explanation.

### Abstention

```json
{
  "forecast_id": "fc_opaque",
  "state": "abstained",
  "reason_code": "INSUFFICIENT_COVERAGE",
  "message": "The required evidence threshold was not met.",
  "generated_at": "2026-12-14T10:10:03Z"
}
```

## 5. Proposed endpoints

| Method and path | Purpose | Success |
|---|---|---|
| `GET /fixtures` | Search fixtures by date range, competition, status, team query and cursor | `200` fixture page |
| `GET /fixtures/{fixture_id}` | Retrieve canonical fixture details | `200` fixture |
| `GET /markets` | Retrieve catalogue and lifecycle metadata | `200` market page |
| `GET /fixtures/{fixture_id}/markets` | Retrieve fixture-level market availability | `200` availability list |
| `POST /forecasts` | Create forecast job; requires idempotency key | `202` job |
| `GET /forecast-jobs/{job_id}` | Poll job state | `200` job state/result reference |
| `GET /forecasts/{forecast_id}` | Retrieve immutable forecast or abstention | `200` result |

List endpoints use opaque cursor pagination. Filters are conjunctive. Date filters apply to UTC kickoff instants; clients may display in the user's timezone but must send explicit offset-aware instants or documented date-plus-timezone parameters. The final query syntax must be fixed in OpenAPI before implementation.

## 6. Error envelope

All non-2xx responses use a stable envelope:

```json
{
  "error": {
    "code": "MARKET_NOT_APPROVED",
    "message": "This market is not approved for serving.",
    "retryable": false,
    "request_id": "req_opaque",
    "details": {}
  }
}
```

Initial error codes:
- `INVALID_REQUEST` — malformed fields or timestamps.
- `NOT_FOUND` — unknown fixture, job or forecast identifier.
- `FIXTURE_NOT_ELIGIBLE` — live, completed, postponed, cancelled, abandoned or unverified fixture.
- `MARKET_NOT_FOUND` — unknown market identifier.
- `MARKET_NOT_APPROVED` — lifecycle does not permit requested purpose.
- `MARKET_UNAVAILABLE` — fixture-level availability blocks request.
- `INSUFFICIENT_DATA` — evidence threshold not met; use abstention when a job was evaluated.
- `STALE_DATA` — source/feature freshness exceeds policy.
- `IDEMPOTENCY_CONFLICT` — same key reused with a different canonical request body.
- `RATE_LIMITED` — rate limit exceeded; include `Retry-After`.
- `SERVICE_UNAVAILABLE` — temporary serving failure.
- `INTERNAL_ERROR` — unexpected failure; expose request ID, not stack traces.

HTTP status mapping: 400 invalid request; 401 unauthenticated; 403 unauthorized or lifecycle restricted; 404 missing resource; 409 idempotency conflict or ineligible state conflict; 422 semantically invalid request; 429 rate limited; 500 internal error; 503 unavailable.

## 7. Authentication, privacy and operational requirements

- Production endpoints require authenticated user context; authentication provider and token format remain a separate decision.
- Enforce authorization and per-user rate limits server-side.
- Do not place secrets in client bundles, query strings, repository files, or logs.
- Redact credentials and sensitive user data from logs.
- Emit a request ID on every response and structured audit events for forecast submission, idempotency replay, authorization denial and administrative lifecycle changes.
- Define retention, export and deletion policies before storing user-linked forecast history.
- Health/readiness endpoints and service SLOs are operational contracts to be specified before production rollout; they are not defined by this draft.

## 8. Versioning and compatibility

- `/api/v1` is a major version boundary. Additive optional fields and new enum values may be introduced, so clients must tolerate unknown fields and unknown enum values.
- Removing fields, changing field meaning, changing probability semantics, or changing settlement definitions requires a new major version.
- Every forecast permanently records the market-definition version and settlement-definition version in the implemented contract, even though those fields are omitted from the abbreviated example above.
- Publish an OpenAPI document and schema validation before implementing server or client adapters.
- Keep contract fixtures and consumer/provider contract tests in CI.

## 9. Acceptance checklist

- [ ] Product and engine owners approve lifecycle names and mapping from current catalogue values.
- [ ] Market-specific settlement and probability schemas are machine-readable.
- [ ] Fixture eligibility, stale-data and abstention semantics are agreed.
- [ ] Idempotency and immutable-ledger behaviour are specified and tested.
- [ ] Authentication, authorization, rate limits and privacy review are complete.
- [ ] OpenAPI 3.x document validates.
- [ ] Provider and consumer contract tests pass.
- [ ] No endpoint is exposed until implementation and operational release gates pass.

## 10. Explicit implementation status

This document is a proposal. It does not create routes, database tables, authentication, job workers, forecast persistence, monitoring, or a production API. The current repository's research engine and market catalogue remain authoritative until an implementation is reviewed, tested, and released.
