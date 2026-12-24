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

## Security and deployment

Do not put credentials, access tokens, personal data, or secrets in summaries or evidence references. Use stable internal references to restricted evidence stores. The current component is a persistence primitive only: no HTTP endpoint, admin UI, worker integration, automatic incident detection, alerting, or production database activation is included.
