# Phase 8 WP42.3 — Security audit-event architecture

**Status:** Architecture specification; no audit-event runtime is claimed to exist.  
**Depends on:** WP42.1 security baseline and WP42.2 identity/access-control design.

## 1. Purpose and boundary

Security audit events provide a reliable record of security-relevant actions and decisions at a future authenticated serving boundary. They are distinct from application debug logs, model telemetry, prediction history, and business analytics.

The current repository was inspected as a Python forecasting/research engine with a static app prototype. No authenticated serving API, user/tenant identity store, or production audit-event sink was verified. This document therefore specifies a future control and must not be read as evidence that events are currently captured.

## 2. Event taxonomy

The serving layer should emit structured events for these categories:

| Category | Examples | Severity |
|---|---|---|
| Authentication | login success/failure, logout, session expiry, MFA challenge/failure | Info to High |
| Session security | refresh rotation, revocation, replay/reuse detection | Medium to Critical |
| Authorization | denied route, denied resource access, privilege escalation attempt | Medium to Critical |
| Identity administration | account disable/enable, role change, membership change, recovery reset | High |
| Tenant boundary | cross-tenant access attempt, invalid tenant context, scope mismatch | High to Critical |
| Sensitive data | privileged export, bulk read, support access grant/revoke | Medium to High |
| Security configuration | policy change, key/certificate rotation, security control disabled | High |
| Operational integrity | audit sink unavailable, integrity verification failure, retention/deletion job failure | High to Critical |

Do not emit an event for every routine read by default. Define high-volume access telemetry separately, with privacy and sampling controls, so security evidence is not overwhelmed.

## 3. Canonical event envelope

Every event must be structured and versioned. Minimum logical fields:

| Field | Requirement |
|---|---|
| event_id | Unique, server-generated identifier |
| schema_version | Explicit event schema version |
| occurred_at | Server-generated UTC timestamp with defined precision |
| action | Stable machine-readable action name |
| outcome | success, denied, failure, or challenged |
| severity | controlled severity enum |
| actor_id | Internal pseudonymous principal ID, nullable for anonymous activity |
| actor_type | anonymous, member, service, moderator, administrator |
| tenant_id | Server-resolved tenant identifier, nullable when not applicable |
| resource_type / resource_id | Minimal resource reference, if relevant |
| request_id / trace_id | Correlation IDs generated or validated by the server |
| source_context | Minimal trusted context such as service name and deployment environment |
| reason_code | Stable reason code; no free-form secrets or user-supplied stack text |
| policy_version | Authorization/security policy version used for the decision |

The envelope must not contain passwords, access/refresh tokens, cookies, API keys, recovery codes, full payment credentials, or raw authorization headers. Avoid storing full IP addresses or device fingerprints unless a documented threat assessment, lawful basis, access policy, and retention schedule justify them. Prefer minimization or keyed pseudonymization.

## 4. Trust and integrity requirements

- Generate events on the server after the relevant decision; never accept client-authored audit events as authoritative.
- Use a dedicated append-only write path and a separate read permission boundary.
- Application principals must not have update/delete permission on committed audit records.
- Protect storage with least-privilege service identities, encryption in transit and at rest, and monitored administrative access.
- Use a transactional outbox or equivalent durable handoff for events tied to database mutations, so the business change and its audit intent cannot silently diverge.
- Where a tamper-evident chain is required, hash canonical event bytes and link each record to the prior record within a partition. Periodically anchor signed checkpoints outside the primary store.
- Document key custody, rotation, canonicalization, partitioning, and verification procedures before relying on hash chaining.
- Hash chaining detects alteration; it does not prevent a privileged attacker from deleting an entire unanchored tail. External checkpoints and independent retention are required for stronger evidence.

## 5. Delivery and failure behavior

Security event delivery must be durable, bounded, and observable:
1. Persist the event/outbox record as part of the relevant transaction where feasible.
2. Deliver asynchronously with idempotent event IDs and bounded retries.
3. Send poison events to a restricted dead-letter queue and alert operators.
4. Monitor queue age, delivery failures, dropped-event counters, sink health, and integrity verification.
5. Define explicit behavior for audit-sink outage by action class.

For high-risk actions—role changes, tenant membership changes, privileged support grants, security-policy changes, and sensitive exports—fail closed if the required audit intent cannot be durably recorded. For lower-risk actions, use a documented degraded mode with durable local buffering and alerting; never silently discard security events. Do not claim a universal fail-open or fail-closed rule without classifying the operation.

## 6. Access, retention, and privacy

- Separate audit writer, audit reader, security investigator, and retention administrator permissions.
- Require MFA and just-in-time approval for privileged audit access.
- Record audit-log searches, exports, configuration changes, and retention actions as audit events themselves.
- Apply tenant scoping to tenant-visible audit views; cross-tenant security investigation requires explicit elevated scope.
- Define retention by event class, legal obligations, incident needs, and data minimization. No fixed retention duration is assumed here.
- Apply deletion or anonymization only through a reviewed retention workflow that preserves legal holds and integrity evidence.
- Never expose raw security logs to the static browser prototype or ordinary analytics endpoints.

## 7. Alerting and response triggers

At minimum, define alerts for:
- Repeated authentication failures or suspicious credential reuse.
- Session refresh replay or revoked-session reuse.
- Repeated authorization denials or cross-tenant access attempts.
- Unexpected administrator/role changes or privileged support grants.
- Unusual sensitive export volume or scope.
- Audit delivery lag, sink outage, dead-letter growth, or integrity-check failure.
- Security configuration changes outside approved release windows.

Thresholds must be calibrated against observed baseline traffic and documented to reduce alert fatigue. Alerts must link to an incident runbook and preserve the relevant event IDs.

## 8. Required tests and acceptance evidence

Before production release, tests must verify:
- Required actions emit exactly one logical event despite retries.
- Events are server-generated and cannot be forged by request payloads.
- Sensitive values are redacted from event fields, errors, and structured logs.
- Authorization denials and cross-tenant attempts are captured without leaking resource contents.
- Business mutation and audit intent are transactionally consistent.
- Delivery is idempotent; retry and dead-letter behavior is deterministic.
- Application credentials cannot update/delete committed events.
- Audit-reader permissions and tenant scope are enforced.
- Hash-chain/checkpoint verification detects modified, missing, reordered, and truncated records within the stated threat model.
- Sink outage behavior matches the action-class policy.
- Retention, legal hold, export, and access-to-audit-log actions are themselves recorded.

Acceptance requires integration tests against the selected persistent store and queue, operational dashboards, alert tests, a documented incident runbook, and a restore/integrity verification exercise. Unit tests alone are insufficient.

## 9. Implementation gates

| Gate | Evidence required | Status |
|---|---|---|
| Define event taxonomy and schema ownership | Reviewed schema and versioning policy | Specified here; not implemented |
| Select durable store/outbox and delivery mechanism | Architecture decision + failure-mode review | Not started |
| Implement server-side event producers | Code + route/action coverage inventory | Not started |
| Enforce append-only access and integrity controls | Database policies + tamper tests | Not started |
| Implement alerting and incident runbooks | Tested alerts + runbooks | Not started |
| Validate privacy and retention | Approved retention/privacy review | Not started |

**WP42.3 completion means this design specification exists. It does not mean audit logging is active, tamper-proof, or production-ready.**
