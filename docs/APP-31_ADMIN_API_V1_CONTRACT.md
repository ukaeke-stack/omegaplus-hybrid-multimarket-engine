# APP-31 — Admin HTTP API contract (v1)

- **Status:** Proposed interface contract; not an implemented or deployed API.
- **Related decisions:** [Security/API contract](../APP-31_ADMIN_CONTROL_CENTRE_SECURITY_API_CONTRACT.md), [ADR-001](adr/ADR-001-admin-api-runtime.md).
- **API prefix:** `/v1/admin`
- **Transport:** HTTPS only.
- **Compatibility:** additive changes within v1; breaking changes require a new major version.

This document fixes the request/response boundary before HTTP handlers are implemented. It does not authorize production activation or imply that authentication, identity, persistence, billing, providers, or collectors are currently connected.

## 1. Common request rules

- Authentication is an established secure session issued by the configured identity provider. The API must not accept identity, role, account scope, or MFA status from request JSON.
- Every request is authorized against the authenticated server-side principal, active account scope, resource ownership, and current resource state.
- JSON request bodies use `application/json`; responses use `application/json`.
- Mutations require an `Idempotency-Key` (opaque client-generated value) where the operation can create an external side effect or be retried.
- Configuration mutations require `If-Match: "<revision>"`; stale revisions return `409 revision_conflict`.
- High-impact operations require a recently verified step-up session. The server evaluates the identity provider's verified authentication context; a client-supplied boolean is never sufficient.
- List endpoints use bounded cursor pagination. Default page size is 25; maximum is 100. Cursors are opaque and scoped to the requesting principal and filter set.
- Timestamps are UTC RFC 3339 strings. IDs are opaque strings and must not expose sequential database keys.

## 2. Standard response envelopes

### Success

```json
{
  "data": {},
  "meta": {
    "request_id": "req_opaque",
    "api_version": "v1"
  }
}
```

List responses additionally include:

```json
{
  "data": [],
  "meta": {
    "request_id": "req_opaque",
    "api_version": "v1",
    "next_cursor": null
  }
}
```

### Error

```json
{
  "error": {
    "code": "permission_denied",
    "message": "The requested action is not permitted.",
    "request_id": "req_opaque",
    "details": {}
  }
}
```

Do not include stack traces, SQL messages, secret references, tokens, or hidden resource existence in error details.

| HTTP | Error code | Meaning |
|---|---|---|
| 400 | `invalid_request` | Malformed or invalid input |
| 401 | `authentication_required` | Missing, expired, or revoked session |
| 403 | `permission_denied` | Authenticated principal lacks permission or step-up |
| 404 | `not_found` | Resource absent or intentionally concealed by scope policy |
| 409 | `revision_conflict` | Optimistic concurrency check failed |
| 409 | `state_conflict` | Resource is not in a state that permits the action |
| 422 | `validation_failed` | Well-formed request violates domain validation |
| 429 | `rate_limited` | Rate or quota limit exceeded |
| 503 | `dependency_unavailable` | Required identity, database, secret, or provider dependency unavailable |

## 3. Endpoint contract

All endpoints below are proposed. Each operation must be registered in the permission matrix and audit policy before implementation.

| Method and path | Permission | Contract |
|---|---|---|
| GET `/session` | `admin.session.read` | Returns principal ID, active account scope, effective permission names, session expiry and step-up expiry; never returns tokens or credentials. |
| GET `/users` | `users.read` | Scoped search; filters are allowlisted; returns minimized user summaries and cursor. |
| GET `/users/{user_id}` | `users.read` | Returns only support-required profile fields and account status. |
| POST `/users/{user_id}/actions` | Action-specific | Body: `action`, `reason`, optional `expires_at`; action maps to a dedicated permission such as `users.suspend`; idempotent and audited. |
| GET `/roles` | `roles.read` | Returns role catalogue and caller-visible permissions, not hidden/global assignments. |
| GET `/roles/assignments` | `roles.read` | Returns assignments in the active account scope only. |
| POST `/roles/assignments` | `roles.assign` | Body: `subject_id`, `role`, `account_id`, `reason`, optional `expires_at`; rejects self-grants, privilege escalation and all ordinary super-admin grants. |
| DELETE `/roles/assignments/{assignment_id}` | `roles.revoke` | Revokes an assignment; requires reason and step-up; never deletes the corresponding audit record. |
| GET `/config` | `config.read` | Returns effective non-secret configuration, revision, schema version and environment. Secret values are always omitted. |
| PUT `/config/{key}` | `config.write` | Body: typed `value` and `reason`; requires `If-Match`, schema validation, step-up and audit; production changes may require second approval. |
| GET `/providers` | `providers.read` | Returns allowlisted provider metadata, connection state, quota and credential-reference status; never secret values. |
| POST `/providers` | `providers.configure` | Registers an allowlisted provider adapter with owner, purpose, data-rights evidence and quota policy. Registration does not start collection. |
| POST `/credentials/references` | `providers.credentials.write` | Sends secret material directly to the managed secret integration over a protected write-only flow; response contains reference ID and masked metadata only. |
| GET `/collectors` | `collectors.read` | Returns collector state, schedule, freshness, quota and last health result. |
| POST `/collectors/{collector_id}/pause` | `collectors.pause` | Idempotent pause with reason; remains available as emergency stop where safe. |
| POST `/collectors/{collector_id}/resume` | `collectors.resume` | Requires approved provider, valid secret reference, quota, schedule, owner, kill-switch check, step-up and explicit confirmation. |
| GET `/models` | `models.read` | Returns immutable model/version references and current lifecycle state. |
| POST `/models/{model_id}/release-requests` | `models.release.request` | Records candidate artifact, dataset snapshot, evaluation report and proposed rollout; cannot activate production. |
| POST `/release-requests/{request_id}/approvals` | `models.release.approve` | Requires independent approver, step-up and passing configured gates; initiator cannot approve own request. |
| POST `/release-requests/{request_id}/stages` | `models.release.stage` | Starts only an approved staged rollout with monitoring and rollback target. |
| POST `/release-requests/{request_id}/rollback` | `models.release.rollback` | Reverts to a previously approved artifact; reason and audit event required. |
| GET `/markets` | `markets.read` | Returns market definitions and active policy version. |
| PUT `/markets/{market_id}/policy` | `markets.configure` | Creates a proposed version; activation requires validation suite and approval workflow. |
| GET `/billing/summary` | `billing.read` | Returns plan/entitlement and reconciliation summaries; no payment credentials or raw card data. |
| POST `/billing/actions` | Action-specific | Only explicitly supported billing-provider operations; refund requires `billing.refund`, step-up, idempotency and audit. No arbitrary money movement endpoint. |
| GET `/audit-events` | `audit.read` | Scoped, cursor-paginated audit query; each read is itself audited. |
| GET `/operations/health` | `operations.read` | Read-only health and dependency status; no secret or sensitive diagnostic leakage. |
| GET `/operations/recovery` | `operations.recovery.read` | Returns backup/restore readiness and last test metadata. |
| POST `/operations/recovery-requests` | `operations.recovery.request` | Creates a reviewed recovery request; does not directly execute destructive restore. |

## 4. State-transition constraints

- Provider: `draft -> reviewed -> approved -> configured -> disabled`. A configured provider remains non-collecting until a collector is separately approved and resumed.
- Collector: `disabled -> approved -> scheduled -> running -> paused/failed`. Startup checks must fail closed when credentials, quota, ownership, schedule, data rights, or kill switch are missing.
- Model release: `candidate -> evaluated -> requested -> approved -> staged -> active`; any gate failure blocks promotion. Rollback points only to a previously approved immutable artifact.
- Configuration: `draft -> reviewed -> approved -> active -> rolled_back`. Every transition records revision and actor; active production configuration cannot be changed by direct browser writes.
- Role assignment: `active -> revoked/expired`; changes are append-only events, not in-place history edits.

## 5. Security and operational acceptance tests

1. Forged account ID, role, permission, or MFA claims in a request body have no effect.
2. An authenticated user cannot read or mutate another account's resource by substituting an ID.
3. Expired and revoked sessions fail on every protected route.
4. Permission denial, validation rejection, state conflict, and successful privileged mutation are audited without leaking sensitive values.
5. Repeated idempotency keys do not duplicate side effects; key reuse with a different request body is rejected.
6. Concurrent config writes with the same revision allow at most one update.
7. Secret write responses and all subsequent reads never disclose secret material.
8. Collector resume fails closed if any onboarding prerequisite is absent.
9. A release request cannot approve itself or bypass a failed evaluation gate.
10. Production restore requires a reviewed workflow and tested backup metadata.
11. Audit reads are permission- and scope-checked and themselves recorded.
12. No endpoint supports autonomous betting, bookmaker login, deposits, withdrawals, or fund transfers.

## 6. Implementation order

1. OpenAPI schemas and contract tests for common envelopes, errors, pagination and request validation.
2. Identity-provider adapter and server-created principal/session context.
3. FastAPI route dependencies that enforce authentication, permission and account scope.
4. Domain services for users, roles, configuration and audit before providers/collectors/models.
5. Managed transactional database, secret manager and append-only audit sink adapters.
6. Provider, collector, model-release and operations workflows after their dependency gates exist.
7. Deploy only after hosting target, secrets, health checks, rate limits, backups and runbooks are verified.

Until those steps are implemented, the console and this contract remain non-operational design artifacts.