import asyncio

import httpx
from httpx import ASGITransport

from omegaplus_engine.admin.authz import Principal, Role
from omegaplus_engine.admin.store import AdminAuthorizationStore
from omegaplus_api.admin import create_app


def make_principal(role=Role.SUPER_ADMIN, *, account="acct-1", mfa=True):
    return Principal(
        subject_id="root-1",
        roles=frozenset({role}),
        account_scopes=frozenset({account}),
        active=True,
        mfa_verified=mfa,
    )


def request(app, method, path, *, headers=None, json=None):
    async def send():
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            return await client.request(method, path, headers=headers, json=json)
    return asyncio.run(send())


def client_for(principal):
    store = AdminAuthorizationStore()
    app = create_app(store=store, principal_resolver=lambda request: principal)
    return app, store


def test_admin_api_rejects_missing_server_verified_identity():
    app, store = client_for(None)
    response = request(app, "GET", "/v1/admin/session", headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 401
    store.close()


def test_admin_api_rejects_account_scope_header_spoofing():
    app, store = client_for(make_principal(account="acct-1"))
    response = request(app, "GET", "/v1/admin/session", headers={"X-Account-ID": "acct-2"})
    assert response.status_code == 403
    store.close()


def test_admin_api_requires_step_up_for_role_assignment():
    actor = make_principal(mfa=False)
    app, store = client_for(actor)
    response = request(
        app,
        "POST",
        "/v1/admin/roles/assignments",
        headers={"X-Account-ID": "acct-1"},
        json={"subject_id": "support-1", "role": "support_admin", "reason": "Support onboarding"},
    )
    assert response.status_code == 403
    assert store.list_audit_events(make_principal(), account_id="acct-1") == ()
    store.close()


def test_admin_api_assigns_and_revokes_scoped_roles_with_audit_events():
    app, store = client_for(make_principal())
    headers = {"X-Account-ID": "acct-1"}
    created = request(
        app,
        "POST",
        "/v1/admin/roles/assignments",
        headers=headers,
        json={"subject_id": "support-1", "role": "support_admin", "reason": "Support onboarding"},
    )
    assert created.status_code == 201
    assert created.json()["data"]["status"] == "assigned"

    assignments = request(app, "GET", "/v1/admin/roles/assignments", headers=headers)
    assert assignments.status_code == 200
    assert assignments.json()["data"]["assignments"][0]["subject_id"] == "support-1"

    audit = request(app, "GET", "/v1/admin/audit/events", headers=headers)
    assert audit.status_code == 200
    assert [event["action"] for event in audit.json()["data"]["events"]] == ["role.assigned"]

    revoked = request(
        app,
        "DELETE",
        "/v1/admin/roles/assignments/support-1/support_admin",
        headers={**headers, "X-Change-Reason": "Support access ended"},
    )
    assert revoked.status_code == 200
    audit = request(app, "GET", "/v1/admin/audit/events", headers=headers)
    assert [event["action"] for event in audit.json()["data"]["events"]] == [
        "role.assigned", "role.revoked"
    ]
    assignments = request(app, "GET", "/v1/admin/roles/assignments", headers=headers)
    assert assignments.json()["data"]["assignments"] == []
    store.close()


def test_admin_api_does_not_allow_support_admin_to_manage_roles():
    app, store = client_for(make_principal(Role.SUPPORT_ADMIN, mfa=True))
    response = request(app, "GET", "/v1/admin/roles", headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 403
    store.close()


def test_health_endpoint_is_liveness_only():
    app, store = client_for(None)
    response = request(app, "GET", "/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    store.close()
