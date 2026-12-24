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


def client_for(principal, **resolvers):
    store = AdminAuthorizationStore()
    app = create_app(
        store=store,
        principal_resolver=lambda request: principal,
        **resolvers,
    )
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


def test_provider_status_is_account_scoped_and_filters_sensitive_fields():
    app, store = client_for(
        make_principal(Role.DATA_ADMIN),
        provider_status_resolver=lambda account: [{
            "provider_id": "feed-a",
            "name": "Approved Feed",
            "lifecycle": "approved",
            "decision": "approved",
            "health": "healthy",
            "api_key": "must-not-leak",
            "last_success_at_utc": "2026-12-21T05:00:00Z",
        }],
    )
    response = request(app, "GET", "/v1/admin/providers/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 200
    provider = response.json()["data"]["providers"][0]
    assert provider["provider_id"] == "feed-a"
    assert provider["health"] == "healthy"
    assert "api_key" not in provider
    assert response.json()["data"]["connected"] is True
    store.close()


def test_collector_status_is_available_to_operations_admin():
    app, store = client_for(
        make_principal(Role.OPERATIONS_ADMIN),
        collector_status_resolver=lambda account: [{
            "collector_id": "results-backfill",
            "status": "disabled",
            "records_new": 0,
            "records_reused": 0,
        }],
    )
    response = request(app, "GET", "/v1/admin/collectors/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 200
    assert response.json()["data"]["collectors"][0]["status"] == "disabled"
    store.close()


def test_provider_status_fails_closed_when_source_is_not_connected():
    app, store = client_for(make_principal(Role.DATA_ADMIN))
    response = request(app, "GET", "/v1/admin/providers/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 503
    assert response.json()["detail"] == "status_source_not_connected"
    store.close()


def test_provider_status_rejects_unauthorized_role():
    app, store = client_for(make_principal(Role.OPERATIONS_ADMIN))
    response = request(app, "GET", "/v1/admin/providers/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 403
    store.close()


def test_status_source_failure_does_not_leak_exception_details():
    def broken(account):
        raise RuntimeError("secret database password")
    app, store = client_for(make_principal(Role.DATA_ADMIN),
                            provider_status_resolver=broken)
    response = request(app, "GET", "/v1/admin/providers/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 503
    assert "secret" not in response.text
    store.close()


def test_status_source_rejects_oversized_or_malformed_payloads():
    app, store = client_for(make_principal(Role.DATA_ADMIN),
                            provider_status_resolver=lambda account: "not-a-list")
    response = request(app, "GET", "/v1/admin/providers/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 502
    store.close()



def test_provider_status_requires_identity_fields_and_timezone_aware_timestamp():
    app, store = client_for(
        make_principal(Role.DATA_ADMIN),
        provider_status_resolver=lambda account: [{
            "provider_id": "feed-a",
            "name": "Feed A",
            "lifecycle": "approved",
            "decision": "approved",
            "health": "healthy",
            "last_success_at_utc": "2026-12-21T05:00:00",
        }],
    )
    response = request(app, "GET", "/v1/admin/providers/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 502
    store.close()


def test_collector_status_rejects_boolean_or_negative_record_counts():
    for invalid_count in (True, -1, 1.5):
        app, store = client_for(
            make_principal(Role.OPERATIONS_ADMIN),
            collector_status_resolver=lambda account, count=invalid_count: [{
                "collector_id": "fixture-worker",
                "status": "idle",
                "records_new": count,
            }],
        )
        response = request(app, "GET", "/v1/admin/collectors/status",
                           headers={"X-Account-ID": "acct-1"})
        assert response.status_code == 502
        store.close()


def test_status_resolver_receives_authenticated_account_selector():
    received = []
    app, store = client_for(
        make_principal(Role.DATA_ADMIN),
        provider_status_resolver=lambda account: (
            received.append(account) or [{
                "provider_id": "feed-a",
                "name": "Feed A",
                "lifecycle": "approved",
                "decision": "approved",
                "health": "unknown",
            }]
        ),
    )
    response = request(app, "GET", "/v1/admin/providers/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 200
    assert received == ["acct-1"]
    store.close()


def test_collector_status_rejects_missing_required_identity_fields():
    app, store = client_for(
        make_principal(Role.OPERATIONS_ADMIN),
        collector_status_resolver=lambda account: [{"status": "idle"}],
    )
    response = request(app, "GET", "/v1/admin/collectors/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 502
    store.close()



def test_status_timestamp_fields_must_be_utc_not_merely_timezone_aware():
    app, store = client_for(
        make_principal(Role.DATA_ADMIN),
        provider_status_resolver=lambda account: [{
            "provider_id": "feed-a",
            "name": "Feed A",
            "lifecycle": "approved",
            "decision": "approved",
            "health": "unknown",
            "last_success_at_utc": "2026-12-21T07:00:00+02:00",
        }],
    )
    response = request(app, "GET", "/v1/admin/providers/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 502
    store.close()


def test_collector_completion_cannot_precede_its_start():
    app, store = client_for(
        make_principal(Role.OPERATIONS_ADMIN),
        collector_status_resolver=lambda account: [{
            "collector_id": "fixture-worker",
            "status": "idle",
            "last_started_at_utc": "2026-12-21T08:00:00Z",
            "last_completed_at_utc": "2026-12-21T07:59:59Z",
        }],
    )
    response = request(app, "GET", "/v1/admin/collectors/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 502
    store.close()


def test_valid_utc_collector_timestamps_are_returned_in_canonical_z_form():
    app, store = client_for(
        make_principal(Role.OPERATIONS_ADMIN),
        collector_status_resolver=lambda account: [{
            "collector_id": "fixture-worker",
            "status": "idle",
            "last_started_at_utc": "2026-12-21T08:00:00+00:00",
            "last_completed_at_utc": "2026-12-21T08:05:00Z",
        }],
    )
    response = request(app, "GET", "/v1/admin/collectors/status",
                       headers={"X-Account-ID": "acct-1"})
    assert response.status_code == 200
    row = response.json()["data"]["collectors"][0]
    assert row["last_started_at_utc"] == "2026-12-21T08:00:00Z"
    assert row["last_completed_at_utc"] == "2026-12-21T08:05:00Z"
    store.close()
