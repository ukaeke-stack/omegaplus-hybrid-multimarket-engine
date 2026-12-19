# APP-31 — Admin Control Centre security and API contract

## Status
Architecture contract only. The Admin Control Centre screen is a UI preview. The repository currently has no declared HTTP framework, API server entry point, deployment manifest, production database adapter or identity-provider integration. The SQLite authorization store is a development/test persistence primitive, not a production service. No admin authentication, complete HTTP API, provider secret store, billing API or production operation is implemented.

## Security invariants
1. The server is the only authority for identity, roles, permissions, tenant/account scope and effective configuration.
2. A hidden button, client-side role, browser storage value or route name is never an authorization boundary.
3. Deny by default. Every privileged API checks permission, scope, resource ownership and current account state.
4. Administrative changes are versioned, validated and audited. Secret values are never returned to the browser or written to logs.
5. High-impact actions require step-up authentication; destructive or production-impacting changes require explicit confirmation and, where configured, a second approver.
6. Read-only monitoring must remain available during a control-plane incident where safely possible.
7. Collectors remain disabled until a provider, credentials reference, schedule, quota and owner are approved.
8. Model releases require recorded evaluation evidence, configured quality gates, staged rollout and a tested rollback target.
9. Autonomous research/training is permitted only within configured resource and data boundaries. Autonomous wagering, payment movement and account fund transfers are prohibited.

## Roles and permission model

Roles are permission bundles, not trusted client labels. Assignments are scoped and time-bounded where practical.

| Role | Intended permissions | Explicit exclusions |
|---|---|---|
| Super administrator | Manage role policy, emergency controls and global configuration; approve designated high-impact changes | Cannot bypass immutable audit or evidence retention |
| Operations administrator | View health, manage incidents, schedules and approved service controls | Cannot manage billing, grant roles or alter model policy |
| Data administrator | Configure approved providers, data mappings, quotas and collection policies | Cannot view secret values or deploy models |
| Model administrator | Manage model registry, training/evaluation runs and gated releases | Cannot change identity, billing or provider credentials |
| Support administrator | Search accounts, review user-submitted cases and apply approved support actions | Cannot grant admin roles, access payment secrets or export unrestricted personal data |
| Billing administrator | Manage plans, invoices, entitlements and reconciliations through approved billing APIs | Cannot change roles, providers or model releases |
| Auditor / analyst | Read scoped audit events, configuration history and evidence-backed reports | No write, approve, secret-read or privileged execution permissions |

Permission checks must be granular (for example `users.suspend`, `roles.assign`, `providers.configure`, `collectors.pause`, `models.release.request`, `models.release.approve`, `billing.refund`, `audit.read`). Avoid a single unrestricted `admin=true` flag. Ordinary role-management APIs must reject self-grants and must not create or revoke `super_admin` assignments. Root administrator bootstrap and emergency root-role changes require a separate, audited, dual-control procedure outside the ordinary assignment endpoint.

## Proposed API surface
All routes require authenticated HTTPS requests and server-side authorization. These route names are proposals pending backend/runtime selection.

| Resource | Operations | Controls |
|---|---|---|
| `/v1/admin/session` | Read current admin identity, scopes and permissions | MFA/step-up state; no credential material |
| `/v1/admin/users` | Search and inspect scoped accounts | Minimize personal data; pagination; audited access |
| `/v1/admin/users/{id}/actions` | Suspend, reinstate, verify or apply support action | Permission-specific; reason required; idempotency |
| `/v1/admin/roles` | Read role catalogue and scoped assignments | Role-grant policy; prevent privilege escalation |
| `/v1/admin/config` | Read effective non-secret configuration and version | Environment scope; optimistic concurrency |
| `/v1/admin/providers` | Register/disable approved provider adapters | Allowlisted provider type; owner and purpose required |
| `/v1/admin/credentials/references` | Create or rotate secret references | Write-only secret flow; secret manager stores values |
| `/v1/admin/collectors` | Inspect, pause, resume and schedule approved collectors | Default disabled; quota, rate and freshness limits |
| `/v1/admin/models` | Read registry, evaluation and release candidates | Immutable model/version/evidence references |
| `/v1/admin/models/{id}/release` | Request, approve, stage, promote or roll back | Quality gates; step-up; dual control for production |
| `/v1/admin/markets` | Read and propose market-policy changes | Versioned rules; settlement test suite required |
| `/v1/admin/billing` | Read plan and reconciliation status; approved billing actions | Provider-hosted payment flows; no raw card data |
| `/v1/admin/audit-events` | Search and export authorized audit events | Append-only store; access itself audited |
| `/v1/admin/operations` | Read service health, backup and restore status | No destructive operation without explicit workflow |

## Configuration model
Store configuration by environment and service, with schema version, revision, owner, change reason, creation time and effective time. Separate ordinary configuration from secret references. Use compare-and-swap revision checks to prevent overwriting concurrent changes. Support draft, review, approved, active and rolled-back states. Never let a browser edit production configuration directly.

## Audit event contract
Every privileged request records: event ID, actor principal, effective role/permissions, action, resource type/ID, environment, request correlation ID, timestamp, outcome, reason, approval chain, before/after configuration hashes and source IP/device risk metadata where lawful. Do not record passwords, access tokens, raw API keys, payment card data or unnecessary personal data. Audit storage must be append-only to the application identity, access-controlled, backed up and monitored for gaps. Audit reads must themselves require `audit.read` permission and matching account scope; an internal storage method must not expose unguarded audit retrieval.

## Model and collector safety
- Provider onboarding requires documented data rights, supported endpoints, credentials reference, quotas, attribution/provenance fields, timeout/retry policy and kill switch.
- Collector activation is a reviewed configuration change. A collector must stop on credential failure, quota exhaustion, repeated schema drift, stale data or abnormal cost.
- Model training jobs use bounded compute, pinned data snapshots and reproducible run metadata.
- A model cannot be promoted unless holdout evaluation, calibration, coverage, market-specific performance, drift and regression gates pass.
- Production rollout is staged. Monitor agreed thresholds and automatically roll back only to a previously approved artifact.
- No automatic bet placement, bookmaker account access, deposits, withdrawals or fund transfers.

## Acceptance criteria before production
1. Unauthenticated and expired sessions cannot access admin APIs.
2. Every API rejects missing permissions and cross-scope resource IDs.
3. Role changes cannot grant permissions the actor does not possess; ordinary role APIs reject self-grants and root-role changes.
4. Step-up authentication expires and is revalidated for high-impact actions.
5. Secret values are write-only and never appear in API responses, browser storage, logs or audit payloads.
6. Concurrent configuration edits detect revision conflicts.
7. Every successful and rejected privileged action creates an audit event.
8. Audit events cannot be modified or deleted by application administrators.
9. Collector activation requires approved provider configuration and a verified kill switch.
10. Model promotion requires immutable evaluation evidence and a valid rollback artifact.
11. Production actions requiring dual control cannot be approved by the initiating principal.
12. Backup restoration is tested and audit/configuration history remains consistent.
13. UI clearly distinguishes unavailable, draft, approved and active server state.
14. No route or control enables autonomous wagering or movement of funds.

## Repository implementation status and dependencies
- The current Python package declares no runtime dependencies and has no `Procfile`, `render.yaml`, `railway.json` or API entry point. Do not treat the prototype as a running backend.
- The development SQLite store now persists scoped role assignments, enforces permission checks on audit reads, and prevents application-level audit updates/deletes. It does not provide authentication, HTTP routing, distributed transactions or tamper-proof storage against a database administrator.
- Select and implement a backend runtime and production database.
- Select an identity provider supporting MFA and session revocation.
- Implement server-side RBAC/permission checks and scope model.
- Select a managed secret store and immutable audit storage.
- Define provider approval, model-release, billing and incident ownership.
- Complete security review, threat model, backup/restore test and operational runbooks.

Until these dependencies are implemented and tested, the console remains a non-operational design preview.
