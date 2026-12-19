# ADR-001: Admin API runtime selection

- **Status:** Proposed
- **Date:** 2026-12-19
- **Scope:** APP-31 Admin Control Centre backend
- **Decision owner:** OMEGAPLUS maintainers

## Context

The repository is a Python 3.11+ package. Its current `pyproject.toml` declares no runtime dependencies and exposes a data-import CLI. The repository does not currently declare an HTTP application, API entry point, deployment manifest, production database adapter, or identity-provider integration. The Admin Control Centre in the prototype is explicitly a non-operational preview.

The admin authorization module and SQLite store are policy/development primitives. They are not HTTP authentication, production persistence, or a production security boundary.

## Decision

Adopt **FastAPI as the proposed HTTP API framework** for the first OMEGAPLUS admin service, subject to deployment-target verification before production implementation.

Reasons:

1. Python-native integration with the existing engine and its package structure.
2. Typed request/response contracts and generated OpenAPI documentation reduce ambiguity for the web/mobile clients.
3. Dependency injection provides a clear seam for verified identity, account scope, permission checks, database sessions, and audit writers.
4. ASGI deployment supports a conventional production service without embedding HTTP concerns in the modelling package.

Do not import FastAPI into the core modelling package. Put the HTTP service in a separate application package (proposed: `src/omegaplus_api/`) with explicit adapters to engine services. Keep the engine usable without installing API dependencies.

## Alternatives considered

- **Flask:** viable and mature, but its minimal core would require more decisions and conventions for typed API contracts and dependency boundaries.
- **Starlette:** lighter ASGI foundation, but offers fewer batteries for request validation and OpenAPI contracts; it is not a meaningful advantage for this admin API.
- **Django/DRF:** provides a larger integrated application stack, but the current repository has no ORM or Django application structure. Introducing it would be a broader architectural commitment than this service requires.
- **No framework / custom WSGI:** rejected because hand-built routing, validation, and error handling increase maintenance and security risk.

## Required production boundaries

- Authenticate users through a verified external identity provider; require MFA for sensitive operations. Never trust roles, scopes, or MFA claims supplied in request JSON.
- Resolve a server-side principal from verified identity claims and persisted role assignments.
- Apply deny-by-default permission and account-scope checks in service dependencies and again at sensitive service boundaries.
- Use a managed transactional database in production. SQLite remains limited to local development and tests.
- Store provider credentials in a managed secret store; persist references and metadata only.
- Write security and administrative audit events to an append-only, access-controlled store. Do not log secrets, tokens, or raw credentials.
- Keep provider collectors paused until explicit configuration, credential validation, quota controls, and operational approval are present.
- Keep model deployment behind evaluation gates, staged rollout, monitoring, and rollback.
- Do not implement autonomous wagering, bookmaker account access, deposits, withdrawals, or fund transfers.

## Dependency and deployment policy

When implementation is approved, add FastAPI and its ASGI server as an optional API extra rather than a mandatory dependency of the engine. Pin compatible version ranges and test the supported Python version in CI. The exact process command, health checks, resource limits, TLS termination, and deployment configuration must be selected against the actual hosting target; do not add a guessed Render, Railway, or other provider manifest.

## Consequences

- The next implementation step can define API contracts and service boundaries without coupling the modelling engine to HTTP.
- Production authentication, MFA, database, secret-store, and audit integrations remain explicit prerequisites; this ADR does not claim they exist.
- The deployment target must be confirmed before production runtime configuration is committed.
- This decision is proposed, not production approval. Revisit it if the hosting platform imposes a materially different runtime or if an existing authenticated API service is discovered.
