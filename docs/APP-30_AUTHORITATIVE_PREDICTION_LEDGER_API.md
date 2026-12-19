# APP-30 — Authoritative prediction ledger API contract

## Status
Design contract only. No backend route, database, identity provider, secret, or production endpoint is implemented or enabled by this document. The browser ledger remains non-authoritative.

## Goals and invariants
- Preserve every published prediction as an immutable event with a stable record ID.
- Store settlements and corrections as new events; never overwrite publication or prior settlement history.
- Enforce account and engine ownership on the server for every request.
- Make writes idempotent under retries and safe under concurrent requests.
- Keep browser-local records visibly separate from server-confirmed records.
- Do not infer missing evidence, odds, stakes, results, or outcomes.

## Proposed resource model
- `prediction_records`: publication identity and immutable selection snapshot.
- `prediction_ledger_events`: append-only publication, settlement, and correction events.
- `prediction_evidence`: immutable source metadata and content fingerprints referenced by events.
- `idempotency_keys`: scoped request key, request hash, response identity and expiry/retention metadata.
- `prediction_prices`: optional captured price snapshots with bookmaker/source, market, selection, decimal odds, currency, and retrieval timestamp. A price is not implied by a selection.

All records carry server-generated creation metadata and an explicit `owner_scope` (account, engine, or approved service identity). The client cannot choose or override that scope.

## Proposed endpoints
All routes require HTTPS and authenticated server-side authorization. Names are proposed and require API-1 approval.

| Method and route | Purpose | Required behavior |
|---|---|---|
| `POST /v1/prediction-records` | Publish a selection | Validate full payload and evidence; require an idempotency key; atomically create publication event and record. |
| `GET /v1/prediction-records` | List records | Enforce owner scope; support bounded pagination and filters; return server-confirmed events only. |
| `GET /v1/prediction-records/{record_id}` | Read record history | Return immutable publication plus ordered settlement/correction history. |
| `POST /v1/prediction-records/{record_id}/settlements` | Settle a selection | Require final score, outcome, settlement evidence and idempotency key; verify the outcome against the recorded market rules. |
| `POST /v1/prediction-records/{record_id}/corrections` | Correct latest settlement | Require prior event ID, correction reason, new settlement evidence and idempotency key; only supersede the current settlement. |

No delete or update endpoint is provided for published events. Retention or legal erasure, if required, must be a separately reviewed process that preserves an auditable tombstone and does not falsify historical performance.

## Publication payload
Required fields: client-generated correlation ID (not authoritative record ID), fixture ID, competition ID/name snapshot, home and away team IDs/names snapshot, kickoff timestamp with timezone, market key, selection key/label, confidence 0–100, model version, source snapshot reference, and one or more evidence references. The server generates record ID, event ID and publication timestamp.

Confidence is a model output, not a bookmaker probability or guarantee. Model version and feature/source snapshot must identify the exact published model and input evidence available at publication time.

## Settlement rules
- Settlement references an existing publication and its fixture identity.
- Score fields are non-negative integers; outcome must be calculated against the recorded market rule, not accepted blindly from the client.
- For full-time Over 2.5 goals, 3+ total goals is won and 0–2 is lost. Void is accepted only with a documented, supported void reason and evidence.
- Settlement timestamp is server-generated. Source retrieval time and source identity are preserved separately.
- A correction references the current settlement event and appends a superseding event with a reason. A correction cannot silently rewrite the original result.
- Performance calculations must use the immutable publication cohort, verified settlements and actual captured price/stake records. Missing odds or stakes means ROI is unavailable, not estimated.

## Authorization and security requirements
- Authentication is provided by an approved identity provider; no credentials or tokens are stored in browser local storage.
- The server derives the owner scope from the authenticated principal and an explicit service authorization policy.
- Separate permissions for publish, settle, correct, and read. A client-side role or hidden button is never authorization.
- Enforce object-level authorization on every record and evidence reference to prevent IDOR/cross-account reads and writes.
- Validate payload size, field lengths, timestamps, supported market keys, confidence bounds and evidence URLs/identifiers.
- Evidence ingestion must prevent SSRF; do not let the server fetch arbitrary client-supplied URLs without an allowlist and network egress controls.
- Store evidence snapshots or content-addressed immutable references with cryptographic hashes, source identity, retrieval timestamp and retention metadata.
- Use database transactions, unique constraints for event IDs and idempotency scope, and concurrency control for settlement/correction races.
- Rate-limit writes and reads; audit authentication, authorization, rejected writes, corrections and privileged actions without logging bearer tokens or sensitive payloads.
- Define encryption, backup/restore, retention, monitoring, incident response and security review before production.

## Idempotency and concurrency
The idempotency key is unique within principal + route + operation scope. The server stores a canonical request hash with the result. Repeating the same key and same payload returns the original result; reusing the key with a different payload returns a conflict. A database transaction must atomically persist the event, record state and idempotency result.

Only one settlement can be current for a record. The server locks or compare-and-swaps the current settlement event ID during settlement/correction so concurrent updates cannot create ambiguous history.

## Response and UI trust labels
Responses include `record_id`, `event_id`, `server_created_at`, `owner_scope_label`, `event_version`, and a server confirmation state. The UI may label a record **Server-confirmed** only after validating a successful authenticated server response. Local storage must remain labelled **Browser-local** and must never be merged into authoritative performance metrics without an explicit reconciliation workflow.

## Acceptance tests before implementation
1. Unauthenticated requests are rejected.
2. Cross-account record and evidence access is denied.
3. A client cannot spoof owner scope, server timestamps, record IDs or event IDs.
4. Identical idempotent retries return one event; altered payload reuse conflicts.
5. Concurrent publication retries cannot duplicate records.
6. Concurrent settlements cannot produce multiple current settlements.
7. Corrections append events and can supersede only the latest settlement.
8. Unsupported market keys, malformed evidence and inconsistent outcomes are rejected.
9. Browser-local records are never returned as server-confirmed records.
10. Backup restoration preserves event ordering, uniqueness and evidence fingerprints.

## Dependencies and explicit blockers
- API-1 approval of the endpoint and schema.
- Selected backend runtime and production database.
- Approved identity provider and account/service authorization model.
- Evidence storage and SSRF-safe ingestion policy.
- Operational ownership for backups, monitoring, retention and security response.

Until these are approved and implemented, the current browser ledger is a prototype-only history mechanism. This contract does not enable fixture collectors, external data providers, betting, or autonomous wagering.
