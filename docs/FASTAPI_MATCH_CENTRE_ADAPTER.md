# FastAPI Match Centre adapter (APP-33)

## Scope

APP-33 adds an optional FastAPI transport around the tested APP-32
`MatchCentreReadService`. It does not replace the canonical fixture store or
change its verification, freshness, provenance or conflict rules.

The adapter exposes:

- `GET /api/v1/match-centre/fixtures`
- Query parameters: `date_wat`, repeatable `statuses`, `competition_id`,
  `search`, `sort`, `limit`, `offset`, and `include_stale`.
- HTTP 200 with the service response on success.
- HTTP 401 when the host authentication dependency rejects the request.
- HTTP 403 when the service authorizer denies `match_centre:read`.
- HTTP 422 for invalid query values rejected by the service or FastAPI.

The adapter supplies its own current UTC timestamp to the service. Clients
cannot choose the freshness evaluation clock.

## Authentication and authorization boundary

The host must supply `principal_dependency` when calling
`create_match_centre_app(service, principal_dependency=...)`.

That dependency is responsible for authenticating the incoming request and
returning a trusted principal. It should raise FastAPI `HTTPException(401)`
when credentials are missing or invalid. Do not derive a principal from
untrusted query parameters or request-body fields.

APP-32's `MatchCentreAuthorizer` remains a separate authorization gate and
must allow the `match_centre:read` permission for the returned principal.
The HTTP adapter does not create users, issue tokens, manage sessions or
choose cookies, bearer tokens, an identity provider, CSRF policy, CORS policy,
rate limits or TLS termination.

Example host integration:

```python
from fastapi import Depends, HTTPException, Request

from omegaplus_engine.api.match_centre import create_match_centre_app

def require_authenticated_principal(request: Request):
    # Replace with the host's verified identity/session middleware.
    principal = request.state.authenticated_principal
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return principal

app = create_match_centre_app(
    match_centre_service,
    principal_dependency=require_authenticated_principal,
)
```

The example assumes upstream middleware has already validated the identity;
it is not a complete authentication implementation.

## Installation and tests

Install the API extra for runtime use:

```bash
python -m pip install -e ".[api]"
```

Install development and HTTP test dependencies:

```bash
python -m pip install -e ".[dev]"
pytest
```

The default package installation remains free of FastAPI. The optional API
extra adds FastAPI; the development extra includes FastAPI and HTTPX so CI can
exercise the ASGI route with Starlette's test client.

## Still outstanding

- Select and implement an actual identity provider / session contract.
- Supply a production `MatchCentreAuthorizer` wired to that identity model.
- Select a persistent production database location and lifecycle.
- Connect an approved, verified fixture provider through APP-31 adapters.
- Add operational hosting, health checks, rate limiting, logging, monitoring,
  backup and deployment configuration.
- Connect the browser Match Centre to this endpoint only after authentication
  and the data provider are operational.

No live provider, credentials, user database, public endpoint or deployment is
created by this change.


## Managed application lifecycle (APP-37)

For a host that wants OMEGAPLUS to own the SQLite connection lifecycle, use
`create_managed_match_centre_app` rather than manually opening the database
and constructing the read service:

```python
from fastapi import HTTPException, Request

from omegaplus_engine.api.match_centre import create_managed_match_centre_app
from omegaplus_engine.data.fixture_database import FixtureDatabaseSettings

def require_authenticated_principal(request: Request):
    principal = request.state.authenticated_principal
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return principal

app = create_managed_match_centre_app(
    settings=FixtureDatabaseSettings.from_env(),
    authorizer=host_match_centre_authorizer,
    principal_dependency=require_authenticated_principal,
)
```

The host must provide a real authentication dependency and an authorization
policy. The example does not implement either one.

The managed factory has the following guarantees:

1. Creating the app does not open SQLite or create its parent directory.
2. ASGI startup opens the configured database before requests are served.
3. The Match Centre service is built with the exact store returned by that
   database open operation.
4. Readiness remains unavailable unless the database and active service refer
   to the same healthy store.
5. Database initialization errors propagate from startup; the app does not
   silently start in a degraded state.
6. ASGI shutdown clears the active service and closes the database connection.

The existing `create_match_centre_app(service, ...)` remains available for
hosts that manage their own database lifecycle. Do not combine host-managed
and OMEGAPLUS-managed ownership of the same SQLite connection.

This is a local SQLite lifecycle integration, not a production hosting setup.
Backups, restore drills, concurrent deployment migration strategy, external
database support, secrets management, observability and deployment remain
separate work.
