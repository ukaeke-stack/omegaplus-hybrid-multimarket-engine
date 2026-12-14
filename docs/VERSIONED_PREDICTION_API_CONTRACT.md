# Versioned Prediction API Contract (Draft)

**Status:** Contract proposal only. No HTTP server, authentication middleware, database endpoint, or production prediction service is implemented by this document.

**Compatibility:** Proposed base path `/api/v1`. Breaking changes require a new major API version. Additive response fields and new enum values may appear within v1; clients must tolerate unknown enum values and preserve unknown fields where practical.

## Contract invariants

1. The engine is the sole authority for fixture identity, market availability, predictions, probability values, abstentions, model metadata, settlement, and performance metrics.
2. The API must never return a fabricated or client-derived forecast. A market with no eligible specialist model or failed release gate is unavailable, not approximated using another market.
3. A research-only forecast is returned only through an explicitly research-scoped route/permission and must carry `readiness: "research_only"`. Planned markets never return forecasts.
4. Every timestamp is RFC 3339 with an explicit UTC offset; persisted canonical timestamps are UTC.
5. Every forecast response identifies the fixture, market, model/version, dataset fingerprint, feature version, generation time, and fit cutoff.
6. A forecast generated at or after kickoff, or trained with a cutoff at or after kickoff, is invalid.
7. Retries of mutating requests require an idempotency key. Reusing a key with a different canonical request returns a conflict.
8. No API endpoint in this contract places bets, transfers funds, or authorizes external financial transactions.

## Shared conventions

- JSON request and response bodies use UTF-8 and `application/json`.
- IDs are opaque strings. Clients must not parse internal ID structure.
- Pagination uses opaque `next_cursor`; clients must not synthesize cursors.
- Date filters include an explicit IANA timezone when expressed as a local calendar date. Returned kickoff timestamps remain UTC.
- Missing, unknown, stale, and unavailable values remain explicit; do not replace them with zero, false, a guessed status, or an estimated value.
- Error responses use a stable machine-readable `code`, a safe human-readable `message`, and optional `details` and `request_id`.

## Read endpoints

### `GET /fixtures`

Query parameters:
- `date_from`, `date_to`: local dates in `YYYY-MM-DD` form, used together with `timezone`.
- `timezone`: IANA timezone, required when date bounds are supplied.
- `competition_id`, `country`, `team_query`: optional exact/filter values.
- `status`: repeatable fixture status filter.
- `limit`: bounded page size; `cursor`: opaque continuation token.

Response:
```json
{
  "data": [{
    "match_id": "opaque-match-id",
    "competition": {"id": "opaque-competition-id", "name": "Competition", "country": "Country"},
    "season": "2026/27",
    "kickoff_utc": "2026-12-14T18:00:00Z",
    "home_team": {"id": "opaque-team-id", "name": "Home"},
    "away_team": {"id": "opaque-team-id", "name": "Away"},
    "status": "scheduled",
    "verification": "verified",
    "source_freshness": {"retrieved_at_utc": "2026-12-14T10:00:00Z", "stale": false}
  }],
  "page": {"next_cursor": null}
}
```

Allowed fixture status values: `scheduled`, `live`, `completed`, `postponed`, `cancelled`, `abandoned`, `unknown`. Verification values: `verified`, `unverified`, `conflicted`. Unknown future values must be rendered as unknown/unavailable, never assumed to mean scheduled.

### `GET /fixtures/{match_id}`

Returns the same fixture object plus source records and reconciliation state permitted to the caller. A missing or conflicting identity must not be silently resolved to a different fixture.

### `GET /markets`

Returns the canonical market catalogue:
```json
{
  "data": [{
    "market_id": "over_2_5",
    "label": "Total goals over/under 2.5",
    "family": "goals_total",
    "outcomes": ["over", "under"],
    "probability_kind": "binary",
    "readiness": "research_only",
    "settlement_basis": "90 minutes plus stoppage time; extra time excluded",
    "availability": "research_opt_in_required"
  }]
}
```

Readiness values: `planned`, `research_only`, `prospective_tracking`, `approved_for_serving`. Availability values: `unavailable`, `research_opt_in_required`, `available`. The server computes fixture-specific availability; clients must not infer it from the global catalogue.

## Forecast workflow

### `POST /forecast-requests`

Requires an `Idempotency-Key` header. Example:
```json
{
  "match_id": "opaque-match-id",
  "market_ids": ["over_2_5"],
  "purpose": "research",
  "as_of_utc": "2026-12-14T12:00:00Z"
}
```

The server validates fixture status, kickoff, market readiness, user permission, model registration, source freshness, and request timestamp. Live/completed fixtures cannot be requested as pre-match forecasts. Unsupported market IDs are rejected individually with explicit reasons; no substitution is allowed.

Accepted response:
```json
{
  "request_id": "opaque-request-id",
  "status": "queued",
  "created_at_utc": "2026-12-14T12:00:01Z",
  "poll_url": "/api/v1/forecast-requests/opaque-request-id"
}
```

### `GET /forecast-requests/{request_id}`

Status values: `queued`, `running`, `completed`, `abstained`, `failed`, `cancelled`. Terminal states are immutable. A completed request links to a forecast record; abstention and failure include structured reasons. Polling responses include `updated_at_utc` and a request ID.

### `GET /forecasts/{forecast_id}`

Forecast response:
```json
{
  "forecast_id": "opaque-forecast-id",
  "match_id": "opaque-match-id",
  "market_id": "over_2_5",
  "readiness": "research_only",
  "probability_kind": "binary",
  "probabilities": {"over": 0.57, "under": 0.43},
  "generated_at_utc": "2026-12-14T12:00:03Z",
  "fit_cutoff_utc": "2026-12-13T23:59:59Z",
  "model": {"id": "opaque-model-id", "version": "0.1.0"},
  "dataset_fingerprint": "sha256:...",
  "feature_version": "features-v1",
  "evaluation": {"status": "not_approved_for_serving", "report_id": null},
  "coverage": {"status": "partial", "missing_fields": ["lineups"]},
  "uncertainty": {"method": "not_established", "interval": null},
  "warnings": ["Research-only output; not approved for live recommendations."],
  "abstention": null
}
```

Binary and categorical probabilities must include all declared outcomes and sum to 1 within the engine's numeric tolerance. Event-set probabilities are not required to sum to 1. The server validates this before persistence. The UI must not label a probability as a confidence score unless a separately defined, validated confidence field is supplied.

Abstained result example:
```json
{
  "forecast_id": null,
  "match_id": "opaque-match-id",
  "market_id": "over_2_5",
  "status": "abstained",
  "abstention": {"code": "INSUFFICIENT_COVERAGE", "message": "Required pre-match inputs are unavailable."}
}
```

## Commands and multi-match requests

### `POST /commands/preview`

Accepts natural-language text and returns a parsed, non-executing preview: date/timezone, candidate fixture IDs, requested market IDs, filters, ambiguities, unsupported items, and a confirmation token. Preview must not enqueue forecasts or perform external actions.

### `POST /commands/execute`

Requires the preview confirmation token and an idempotency key. It may execute only the exact previewed structured request. If fixture resolution, market availability, or permissions changed since preview, reject and require a new preview.

### `POST /multi-match/validate`

Accepts explicit fixture/market/forecast IDs and returns per-leg validity, compatibility, missing evidence, and correlation-data availability. Validation does not imply that a combined probability or price is computable.

Any combined metric must be calculated server-side from eligible, current source data and must include the calculation method, price timestamp, margin treatment, and correlation limitations. If those inputs are absent, return `combined_metric: null` with a reason.

## Performance and provenance

Performance endpoints must expose counts for issued, eligible, settled, void, missing-outcome, and excluded records. Every rate includes its numerator, denominator, date window, market, model version, and exclusion policy. Calibration summaries include sample size and method. Never aggregate distinct report products without an explicit inclusion policy.

Every forecast must be traceable to immutable source/feature/model versions. Corrections create new provenance or correction events; they do not silently rewrite an issued forecast.

## Error catalogue

| HTTP | Code | Meaning |
|---|---|---|
| 400 | `INVALID_REQUEST` | Malformed request or invalid timestamp |
| 401 | `UNAUTHENTICATED` | Authentication required |
| 403 | `FORBIDDEN` | User lacks permission, including research opt-in |
| 404 | `NOT_FOUND` | Opaque resource ID not found |
| 409 | `IDEMPOTENCY_CONFLICT` | Same key reused for a different request |
| 409 | `STATE_CHANGED` | Fixture/approval/availability changed after preview |
| 422 | `MARKET_UNAVAILABLE` | Market planned, gated, or no specialist registered |
| 422 | `FIXTURE_NOT_PREMATCH` | Fixture is live, completed, or otherwise ineligible |
| 422 | `INSUFFICIENT_EVIDENCE` | Forecast must abstain |
| 429 | `RATE_LIMITED` | Caller exceeded rate limit |
| 503 | `SERVICE_UNAVAILABLE` | Serving dependency unavailable |

## Contract test matrix

Before a frontend consumes this API, automated contract tests must cover:
- verified, unverified, conflicted, stale, postponed, cancelled, live and completed fixtures;
- planned, research-only, prospective-tracking and serving-approved markets;
- missing specialist model and no cross-market fallback;
- valid binary/categorical distributions and invalid probability sums;
- event-set distributions;
- forecast timestamp and fit-cutoff leakage boundaries;
- abstention, queue failure, retry, idempotency conflict and state change after preview;
- unknown future enum values and additive response fields;
- multi-match requests with unsupported legs, unavailable prices and unknown correlation;
- performance denominators, voids, missing outcomes and exclusions.

## Explicit non-implementation boundary

This document does not create endpoints, schemas in a running server, authentication, persistence, frontend code, model approvals, or production readiness. Treat all examples as illustrative contract fixtures, not live data or evidence of model performance.
