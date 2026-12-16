"""Optional FastAPI transport adapter for the Match Centre read service.

The host application must inject its own authentication dependency. This module
never accepts a client-supplied identity or creates sessions/tokens.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query

from omegaplus_engine.data.fixture_database import FixtureDatabase
from omegaplus_engine.services.match_centre import (
    MatchCentreAccessDenied,
    MatchCentreReadService,
)

PrincipalDependency = Callable[..., Any]


def create_match_centre_app(
    service: MatchCentreReadService,
    *,
    principal_dependency: PrincipalDependency,
    database: FixtureDatabase | None = None,
) -> FastAPI:
    """Build an API app around an existing service and host-owned auth dependency.

    `principal_dependency` must authenticate the request and return a principal.
    It should raise HTTP 401 for missing/invalid credentials. The service's
    authorizer independently enforces the match_centre:read permission.
    """
    if not callable(principal_dependency):
        raise TypeError("principal_dependency must be a callable host authentication dependency")
    if database is not None and database.store is not None and service.store is not database.store:
        raise ValueError("Match Centre service must use the injected fixture database store")

    app = FastAPI(
        title="OMEGAPLUS Match Centre API",
        version="0.1.0",
        description=(
            "Read-only Match Centre transport. Authentication and identity "
            "are supplied by the hosting application."
        ),
    )

    @app.get("/health/live")
    def liveness() -> dict[str, str]:
        """Report that the HTTP process is running; no dependencies are checked."""
        return {"status": "alive"}

    @app.get("/health/ready")
    def readiness() -> dict[str, str]:
        """Report readiness only when the host supplied an open database is healthy."""
        if database is None:
            raise HTTPException(status_code=503, detail={"status": "not_ready"})
        health = database.health()
        if health.get("status") != "ready":
            # Do not expose database paths, environment values, or internal exceptions.
            raise HTTPException(
                status_code=503,
                detail={"status": "not_ready", "reason": health.get("reason", "database_unavailable")},
            )
        return {"status": "ready"}

    @app.get("/api/v1/match-centre/fixtures")
    def list_fixtures(
        date_wat: str | None = Query(default=None, description="Nigeria calendar date (YYYY-MM-DD)"),
        statuses: list[str] | None = Query(default=None),
        competition_id: str | None = Query(default=None),
        search: str | None = Query(default=None),
        sort: str = Query(default="kickoff_asc"),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        include_stale: bool = Query(default=False),
        principal: Any = Depends(principal_dependency),
    ) -> dict[str, Any]:
        if principal is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return service.list_fixtures(
                principal=principal,
                as_of_utc=datetime.now(timezone.utc).isoformat(),
                date_wat=date_wat,
                statuses=statuses,
                competition_id=competition_id,
                search=search,
                sort=sort,
                limit=limit,
                offset=offset,
                include_stale=include_stale,
            )
        except MatchCentreAccessDenied as exc:
            raise HTTPException(status_code=403, detail="Match Centre access denied") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return app
