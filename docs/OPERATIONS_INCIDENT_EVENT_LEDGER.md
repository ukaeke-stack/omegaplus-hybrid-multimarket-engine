# Operational incident event ledger

## Purpose and boundary

The incident ledger is an append-only record of operator- or integration-supplied incident lifecycle events. It does not detect incidents, page responders, infer health, or generate monitoring telemetry. An incident must originate from an explicit event supplied by an authorized caller.

## Event contract

Each event records a unique event ID, incident ID, sequence, lifecycle action, severity, category, source, immutable scope, actor, concise summary, occurrence timestamp, and evidence references. The first event must be `opened`. Allowed transitions are:

- `open` → `acknowledged`, `mitigated`, or `resolved`
- `acknowledged` → `mitigated` or `resolved`
- `mitigated` → `acknowledged` or `resolved`
- `resolved` → `reopened` (which returns the incident to `open`)

Mitigation, resolution, and reopening require evidence references. Source, scope, and category remain constant for the incident; severity may change and each event preserves the value reported at that point.

## Integrity and operations

SQLite transactions serialize concurrent append attempts. Replaying the same event ID with identical evidence is idempotent; reusing it with conflicting evidence fails. Database triggers reject row updates and deletes. Read-only mode requires an existing file-backed database and performs no schema creation.

Sequence is the authoritative event ordering. The supplied occurrence timestamp is preserved as evidence and is not claimed to be the database commit time. This component does not make a record proof of provider recovery or data correctness; the referenced evidence must be independently interpreted.

## Authenticated read API

The WSGI runtime exposes `GET /api/v1/admin/incidents` behind the existing admin Basic authentication gate. Configure `OMEGAPLUS_INCIDENT_EVENTS_DB` with the path to an existing incident ledger. The endpoint opens the store in read-only mode; it never creates a missing database or accepts writes.

List filters are `status`, `severity`, `category`, and `source`, with bounded `limit` and `offset` pagination. Supply only `incident_id` to retrieve the complete event history for one incident. Unknown/repeated parameters, blank values, and mixed detail/list queries are rejected. Missing configuration or an unavailable store returns a service-unavailable response; an unknown incident returns not found. Responses use no-store caching behavior.

## Browser Operations Centre panel

The authenticated browser console includes an Operational incident ledger panel backed by the read API. Operators can filter the latest incident projection by status, severity, category and source, paginate the result, and retrieve a single incident's chronological event history. Event summaries, actor identifiers and evidence references are inserted as text, not interpreted as HTML.

The panel is a read-only view. It does not create, acknowledge, mitigate, resolve or reopen incidents. It does not page responders, run automatic detection, or infer provider connectivity or platform health. An absent or unconfigured database is shown as unavailable rather than as an empty or healthy incident state.

## Security and deployment

Do not put credentials, access tokens, personal data, or secrets in summaries or evidence references. Use stable internal references to restricted evidence stores. The current implementation provides a persistence primitive and authenticated read-only API/UI, but no production database activation, worker integration, automatic incident detection, paging or alerting. Occurrence timestamps are caller-supplied evidence, not commit timestamps.
