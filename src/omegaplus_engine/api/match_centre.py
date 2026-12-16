"""Optional FastAPI transport and managed lifecycle for Match Centre.

The host application supplies authentication and authorization policy. This
module never accepts client-supplied identity or creates sessions/tokens.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query

from omegaplus_engine.data.fixture_database import (
    FixtureDatabase,
    FixtureDatabaseSettings,
)
from omegaplus_engine.services.match_centre import (
    MatchCentreAccessDenied,
    MatchCentreAuthorizer,
    MatchCentreReadService,
)

PrincipalDependency = Callable[..., Any]


def create_match_centre_app(
    service: MatchCentreReadService | None,
    *,
    principal_dependency: PrincipalDependency,
    database: FixtureDatabase | None = None,
    lifespan: Callable[..., Any] | None = None,
) -> FastAPI:
    """Build an API around a supplied service and host-owned auth dependency.

    When `service` is None, a lifespan must populate
    `app.state.match_centre_service` before requests are served.
    """
    if not callable(principal_dependency):
        raise TypeError("principal_dependency must be a callable host authentication dependency")
    if service is None and (database is None or lifespan is None):
        raise ValueError("a service or a managed database lifespan is required")
    if database is not None and database.store is not None and service is not None:
        if service.store is not database.store:
            raise ValueError("Match Centre service must use the injected fixture database store")

    app = FastAPI(
        title="OMEGAPLUS Match Centre API",
        version="0.1.0",
        description=(
            "Read-only Match Centre transport. Authentication and identity "
            "are supplied by the hosting application."
        ),
        lifespan=lifespan,
    )
    app.state.fixture_database = database
    if service is not None:
        app.state.match_centre_service = service

    @app.get("/health/live")
    def liveness() -> dict[str, str]:
        """Report that the HTTP process is running; no dependencies are checked."""
        return {"status": "alive"}

    @app.get("/health/ready")
    def readiness() -> dict[str, str]:
        """Report readiness only when the host-owned database is healthy."""
        if database is None:
            raise HTTPException(status_code=503, detail={"status": "not_ready"})
        health = database.health()
        if health.get("status") != "ready":
            raise HTTPException(
                status_code=503,
                detail={
                    "status": "not_ready",
                    "reason": health.get("reason", "database_unavailable"),
                },
            )
        active_service = getattr(app.state, "match_centre_service", None)
        if active_service is None or active_service.store is not database.store:
            raise HTTPException(status_code=503, detail={"status": "not_ready"})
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
        active_service = getattr(app.state, "match_centre_service", None)
        if active_service is None:
            raise HTTPException(status_code=503, detail={"status": "not_ready"})
        try:
            return active_service.list_fixtures(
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


def create_managed_match_centre_app(
    *,
    settings: FixtureDatabaseSettings,
    authorizer: MatchCentreAuthorizer,
    principal_dependency: PrincipalDependency,
) -> FastAPI:
    """Create an app that owns database open/service construction/close lifecycle.

    Storage opens during ASGI startup, not at import or factory construction.
    Startup failures propagate and prevent the app from serving traffic.
    Shutdown closes the database even if request handling raises.
    """
    database = FixtureDatabase(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = database.open()
        try:
            app.state.match_centre_service = MatchCentreReadService(store, authorizer)
            yield
        finally:
            app.state.match_centre_service = None
            database.close()

    return create_match_centre_app(
        None,
        principal_dependency=principal_dependency,
        database=database,
        lifespan=lifespan,
    )
