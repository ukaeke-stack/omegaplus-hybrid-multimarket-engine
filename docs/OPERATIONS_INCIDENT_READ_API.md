# Operational incident read API

## Endpoint

Authenticated read-only access is available at:

`GET /api/v1/admin/incidents`

Set `OMEGAPLUS_INCIDENT_EVENTS_DB` to an existing incident-ledger SQLite file. The handler opens it in SQLite URI `mode=ro`; it does not create a database, run migrations, initialize tables or write incident events. Missing or incompatible storage returns HTTP 503.

## Queries

List view supports:
- `status`: `open`, `acknowledged`, `mitigated`, `resolved`
- `severity`: `critical`, `high`, `medium`, `low`
- `category`: `provider`, `ingestion`, `data_quality`, `result_poll`, `worker`, `security`, `infrastructure`, `other`
- `source`: exact source identifier
- `limit`: 1–200, default 50
- `offset`: non-negative integer, default 0

Use `incident_id` alone to retrieve the complete event history for one incident. It cannot be combined with list filters. Unknown, repeated, blank or invalid parameters return HTTP 400; an unknown incident ID returns 404. Responses are no-store and remain behind the existing Basic Authentication boundary.

## Interpretation and safety

The list view shows the latest persisted event for each incident and its event count. The detail view returns the append-only event history. These are operator/integration-supplied records, not automatically detected incidents or inferred system health.

Occurrence timestamps are evidence supplied by the caller, not database commit timestamps. Keep summaries concise and do not include credentials, tokens, secrets or personal data. Evidence references should point to access-controlled records. This endpoint does not page responders, close incidents, activate workers or alter the ledger.
