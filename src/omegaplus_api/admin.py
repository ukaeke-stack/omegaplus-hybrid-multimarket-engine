"""Fail-closed FastAPI adapter for the OMEGAPLUS admin control plane.

The application factory requires a server-side identity resolver. No default
header, cookie, or request-body identity is trusted. Production deployments must
supply an identity-provider integration and a managed transactional store.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
import sqlite3
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from omegaplus_engine.admin.authz import Permission, Principal, Role, allowed
from omegaplus_engine.admin.store import AdminAuthorizationStore

PrincipalResolver = Callable[[Request], Principal | None]
StatusResolver = Callable[[str], list[dict[str, object]]]

_PROVIDER_FIELDS = frozenset({
    "provider_id", "name", "lifecycle", "decision", "health",
    "last_success_at_utc", "last_error_code",
})
_COLLECTOR_FIELDS = frozenset({
    "collector_id", "status", "last_started_at_utc", "last_completed_at_utc",
    "next_run_at_utc", "records_new", "records_reused", "last_error_code",
})


class RoleAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: str = Field(min_length=1, max_length=200)
    role: Role
    reason: str = Field(min_length=3, max_length=1000)


def _envelope(data: object) -> dict:
    return {"data": data, "meta": {"request_id": str(uuid4()), "api_version": "v1"}}


def _safe_status_rows(
    resolver: StatusResolver | None,
    account_id: str,
    allowed_fields: frozenset[str],
    *,
    required_fields: frozenset[str],
    string_fields: frozenset[str],
    integer_fields: frozenset[str] = frozenset(),
    timestamp_fields: frozenset[str] = frozenset(),
) -> list[dict[str, object]]:
    if resolver is None:
        raise HTTPException(status_code=503, detail="status_source_not_connected")
    try:
        rows = resolver(account_id)
    except Exception:
        raise HTTPException(status_code=503, detail="status_source_unavailable") from None
    if not isinstance(rows, list) or len(rows) > 500:
        raise HTTPException(status_code=502, detail="invalid_status_source_response")
    safe_rows: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, Mapping) or not required_fields.issubset(row):
            raise HTTPException(status_code=502, detail="invalid_status_source_response")
        safe: dict[str, object] = {}
        for key in allowed_fields:
            if key not in row:
                continue
            value = row[key]
            if value is None:
                if key in required_fields:
                    raise HTTPException(status_code=502, detail="invalid_status_source_response")
                safe[key] = None
                continue
            if key in string_fields:
                if not isinstance(value, str) or not value.strip() or len(value) > 500:
                    raise HTTPException(status_code=502, detail="invalid_status_source_response")
                if key in timestamp_fields:
                    try:
                        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    except ValueError:
                        raise HTTPException(
                            status_code=502, detail="invalid_status_source_response"
                        ) from None
                    if (
                        parsed.tzinfo is None or parsed.utcoffset() is None
                        or parsed.utcoffset().total_seconds() != 0
                    ):
                        raise HTTPException(status_code=502, detail="invalid_status_source_response")
                    safe[key] = parsed
            elif key in integer_fields:
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise HTTPException(status_code=502, detail="invalid_status_source_response")
            else:
                raise HTTPException(status_code=502, detail="invalid_status_source_response")
            safe[key] = value
        if (
            "last_started_at_utc" in safe
            and "last_completed_at_utc" in safe
            and isinstance(safe["last_started_at_utc"], datetime)
            and isinstance(safe["last_completed_at_utc"], datetime)
            and safe["last_completed_at_utc"] < safe["last_started_at_utc"]
        ):
            raise HTTPException(status_code=502, detail="invalid_status_source_response")
        for key, value in tuple(safe.items()):
            if isinstance(value, datetime):
                safe[key] = value.isoformat().replace("+00:00", "Z")
        safe_rows.append(safe)
    return safe_rows


def create_app(
    *,
    store: AdminAuthorizationStore,
    principal_resolver: PrincipalResolver,
    provider_status_resolver: StatusResolver | None = None,
    collector_status_resolver: StatusResolver | None = None,
) -> FastAPI:
    """Build the admin API around injected, server-verified identity and storage."""
    if not callable(principal_resolver):
        raise TypeError("a server-side principal_resolver is required")

    app = FastAPI(
        title="OMEGAPLUS Admin API",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    def principal_for(request: Request) -> Principal:
        try:
            principal = principal_resolver(request)
        except Exception:
            raise HTTPException(status_code=401, detail="authentication_required") from None
        if not isinstance(principal, Principal):
            raise HTTPException(status_code=401, detail="authentication_required")
        return principal

    def require(request: Request, account_id: str, permission: Permission) -> Principal:
        actor = principal_for(request)
        if not allowed(actor, permission, account_id=account_id):
            raise HTTPException(status_code=403, detail="permission_denied")
        return actor

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/v1/admin/session")
    async def read_session(
        request: Request,
        account_id: str = Header(alias="X-Account-ID", min_length=1, max_length=200),
    ) -> dict:
        actor = principal_for(request)
        permissions = [
            permission.value for permission in Permission
            if allowed(actor, permission, account_id=account_id)
        ]
        if not permissions:
            raise HTTPException(status_code=403, detail="permission_denied")
        return _envelope({
            "subject_id": actor.subject_id,
            "account_id": account_id,
            "roles": sorted(role.value for role in actor.roles),
            "permissions": permissions,
            "step_up_verified": actor.mfa_verified,
        })

    @app.get("/v1/admin/roles")
    async def read_roles(
        request: Request,
        account_id: str = Header(alias="X-Account-ID", min_length=1, max_length=200),
    ) -> dict:
        require(request, account_id, Permission.ROLES_READ)
        return _envelope({"roles": [role.value for role in Role if role is not Role.SUPER_ADMIN]})

    @app.get("/v1/admin/roles/assignments")
    async def read_role_assignments(
        request: Request,
        account_id: str = Header(alias="X-Account-ID", min_length=1, max_length=200),
    ) -> dict:
        actor = require(request, account_id, Permission.ROLES_READ)
        assignments = store.list_role_assignments(actor, account_id=account_id)
        return _envelope({"assignments": list(assignments)})

    @app.post("/v1/admin/roles/assignments", status_code=201)
    async def assign_role(
        payload: RoleAssignmentRequest,
        request: Request,
        account_id: str = Header(alias="X-Account-ID", min_length=1, max_length=200),
    ) -> dict:
        actor = require(request, account_id, Permission.ROLES_ASSIGN)
        try:
            event_id = store.assign_role(
                actor, target_subject_id=payload.subject_id, account_id=account_id,
                role=payload.role, reason=payload.reason,
            )
        except PermissionError:
            raise HTTPException(status_code=403, detail="permission_denied") from None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        except Exception as exc:
            if isinstance(exc, sqlite3.IntegrityError):
                raise HTTPException(status_code=409, detail="assignment_conflict") from None
            raise
        return _envelope({"event_id": event_id, "status": "assigned"})

    @app.delete("/v1/admin/roles/assignments/{subject_id}/{role}")
    async def revoke_role(
        subject_id: str,
        role: str,
        request: Request,
        reason: str = Header(alias="X-Change-Reason", min_length=3, max_length=1000),
        account_id: str = Header(alias="X-Account-ID", min_length=1, max_length=200),
    ) -> dict:
        actor = require(request, account_id, Permission.ROLES_ASSIGN)
        try:
            parsed_role = Role(role)
            event_id = store.revoke_role(
                actor, target_subject_id=subject_id, account_id=account_id,
                role=parsed_role, reason=reason,
            )
        except ValueError:
            raise HTTPException(status_code=422, detail="invalid_role_or_reason") from None
        except PermissionError:
            raise HTTPException(status_code=403, detail="permission_denied") from None
        except KeyError:
            raise HTTPException(status_code=404, detail="assignment_not_found") from None
        return _envelope({"event_id": event_id, "status": "revoked"})

    @app.get("/v1/admin/audit/events")
    async def read_audit_events(
        request: Request,
        account_id: str = Header(alias="X-Account-ID", min_length=1, max_length=200),
    ) -> dict:
        actor = require(request, account_id, Permission.AUDIT_READ)
        events = store.list_audit_events(actor, account_id=account_id)
        return _envelope({"events": list(events)})

    @app.get("/v1/admin/providers/status")
    async def read_provider_status(
        request: Request,
        account_id: str = Header(alias="X-Account-ID", min_length=1, max_length=200),
    ) -> dict:
        require(request, account_id, Permission.PROVIDERS_READ)
        rows = _safe_status_rows(
            provider_status_resolver, account_id, _PROVIDER_FIELDS,
            required_fields=frozenset({"provider_id", "name", "lifecycle", "decision", "health"}),
            string_fields=_PROVIDER_FIELDS,
            timestamp_fields=frozenset({"last_success_at_utc"}),
        )
        return _envelope({"providers": rows, "connected": provider_status_resolver is not None})

    @app.get("/v1/admin/collectors/status")
    async def read_collector_status(
        request: Request,
        account_id: str = Header(alias="X-Account-ID", min_length=1, max_length=200),
    ) -> dict:
        require(request, account_id, Permission.COLLECTORS_READ)
        rows = _safe_status_rows(
            collector_status_resolver, account_id, _COLLECTOR_FIELDS,
            required_fields=frozenset({"collector_id", "status"}),
            string_fields=frozenset({
                "collector_id", "status", "last_started_at_utc",
                "last_completed_at_utc", "next_run_at_utc", "last_error_code",
            }),
            integer_fields=frozenset({"records_new", "records_reused"}),
            timestamp_fields=frozenset({
                "last_started_at_utc", "last_completed_at_utc", "next_run_at_utc",
            }),
        )
        return _envelope({"collectors": rows, "connected": collector_status_resolver is not None})

    return app


__all__ = ["create_app"]
