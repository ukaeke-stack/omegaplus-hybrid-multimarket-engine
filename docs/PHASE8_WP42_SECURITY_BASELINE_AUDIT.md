# Phase 8 — WP42.1 Security Baseline Audit

**Status:** Initial repository-scope audit; implementation and runtime verification remain open.  
**Audit baseline:** `main` at `d9d1f1877db1cf0297ec9208ca929034f01d62b2`.  
**Scope:** Repository architecture and tracked source visible at the audit baseline. This is not a penetration test, deployment review, or certification.

## Executive finding

The repository documentation describes a research-first engine and places authenticated serving and client delivery after the data/model research pipeline. The README explicitly says credentials belong in deployment secrets, never Git. The architecture document identifies authentication, operational monitoring, backups, and security review as application-readiness requirements.

The current public-facing documentation is not evidence that these controls are implemented. The inspected main-branch top-level layout contains research code, scripts, tests, documentation, and an app prototype; no production API/authentication deployment was established by this audit. Accordingly, authentication, authorization, tenant isolation, transport security, secret rotation, and production audit controls are **not verified**.

## Evidence-based observations

| Area | Evidence at baseline | Assessment |
|---|---|---|
| Product boundary | `docs/ENGINE_ARCHITECTURE.md` says the engine is standalone and must not share a production database with existing OMEGAPLUS applications. | Architectural requirement documented; deployment isolation not independently verified. |
| Secret handling | `README.md` says credentials must be stored in deployment secrets, never Git. | Policy documented; repository history and deployment secret configuration not exhaustively audited. |
| Authentication | Architecture lists authenticated API as a later serving-layer concern. | No production authentication implementation verified in this audit. |
| Authorization / tenant isolation | No deployed identity or tenant boundary was evidenced by the reviewed documentation and top-level layout. | Open blocker before multi-user production access. |
| Data integrity | Architecture requires provenance, canonical identity, validation, and immutable prediction records. | Research/data controls exist across the project; they do not substitute for user-access controls. |
| Monitoring / backups | Architecture explicitly lists operational monitoring and backups as application-readiness requirements. | Operational configuration and restore evidence not verified. |
| Browser prototype | The repository contains an app prototype, but a browser UI is not a security boundary. | Never treat client-side visibility or local state as authorization. |

## Required security controls

### P0 — Before any production user data

1. Define the threat model, trust boundaries, data classification, and security ownership.
2. Implement server-side authentication with secure session/token lifecycle, expiry, revocation, and rotation.
3. Enforce authorization on every server resource and action; deny by default.
4. Enforce tenant scoping in the service and database layers, including background jobs and exports.
5. Store credentials only in managed deployment secrets; prohibit secrets in source, logs, browser bundles, and error responses.
6. Require HTTPS in deployed environments; define secure cookie, CSRF, CORS, and security-header policies appropriate to the actual client architecture.
7. Add request validation, payload limits, rate limits, abuse controls, and safe error handling.
8. Add security-relevant audit events with actor, tenant, action, resource, timestamp, outcome, and correlation ID. Do not log passwords, tokens, or sensitive payloads.

### P1 — Before public release

1. Dependency and supply-chain scanning with an actionable patch policy.
2. SAST and secret scanning in CI; fail builds on confirmed high-severity findings.
3. Authorization regression tests, tenant-crossing tests, session tests, and API abuse tests.
4. Centralized monitoring, alerting, incident runbooks, and access reviews.
5. Encrypted backups, documented retention, and tested restoration.
6. Security review of deployment configuration, database permissions, storage access, and third-party integrations.

## Acceptance criteria

- [ ] Threat model and data-flow diagram reviewed.
- [ ] Authentication and session lifecycle tests pass.
- [ ] Every protected endpoint has explicit server-side authorization tests.
- [ ] Cross-tenant read/write attempts are denied, including jobs and exports.
- [ ] Secret scanning passes; no credentials are committed or exposed in client assets/logs.
- [ ] HTTPS, cookie, CSRF, CORS, and security-header configuration is verified in the deployed environment.
- [ ] Rate limiting, request-size limits, and safe error responses are tested.
- [ ] Audit events are access-controlled and contain no secrets.
- [ ] Dependency/SAST scans are clean or have approved, time-bound exceptions.
- [ ] Backup restoration and incident-response exercises are evidenced.

## Explicit limitations

- This audit does not claim that a vulnerability was or was not exploitable in a running service.
- It does not inspect private deployment settings, environment variables, external provider accounts, or all historical Git objects.
- It does not certify compliance with any security standard.
- No production secrets, databases, users, or deployments were changed.
- Phase 8 must not enable live betting, payment execution, or production model promotion.

## Next implementation step

Build the server-side identity and authorization design only after the actual API/runtime entry points and persistence boundaries are mapped. Do not bolt authentication onto the browser prototype or invent endpoints that do not yet exist.