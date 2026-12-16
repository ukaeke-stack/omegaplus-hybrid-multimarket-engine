from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from omegaplus_engine.data.fixture_store import FixtureStore
from omegaplus_engine.data.fixture_database import FixtureDatabase, FixtureDatabaseSettings
from omegaplus_engine.api.match_centre import create_match_centre_app
from omegaplus_engine.services.match_centre import MatchCentreReadService


class AllowSignedIn:
    def authorize(self, principal, permission):
        return principal == "signed-in-user" and permission == "match_centre:read"


class DenyAll:
    def authorize(self, principal, permission):
        return False


def _record(fixture_id, kickoff, retrieved):
    return {
        "fixture_id": fixture_id,
        "kickoff_utc": kickoff,
        "status": "scheduled",
        "season": "2026/27",
        "competition": {"id": "league-1", "name": "Premier Division", "country": "Nigeria"},
        "home_team": {"id": "team-a", "name": "Alpha FC"},
        "away_team": {"id": "team-b", "name": "Beta FC"},
        "source": {
            "source_id": "approved-feed",
            "provider": "Approved Feed",
            "record_id": fixture_id,
            "fingerprint": "fingerprint-" + fixture_id,
            "retrieved_at_utc": retrieved,
        },
        "verified": False,
    }


def _setup(authorizer=None):
    now = datetime.now(timezone.utc)
    retrieved = now.isoformat()
    store = FixtureStore()
    store.record_observations([
        _record("fixture-one", (now + timedelta(hours=1)).isoformat(), retrieved),
        _record("fixture-two", (now + timedelta(hours=2)).isoformat(), retrieved),
    ])
    service = MatchCentreReadService(store, authorizer or AllowSignedIn())
    return store, create_match_centre_app(service, principal_dependency=lambda: "signed-in-user")


def test_http_adapter_returns_service_data_and_pagination():
    store, app = _setup()
    try:
        response = TestClient(app).get(
            "/api/v1/match-centre/fixtures",
            params=[("statuses", "scheduled"), ("limit", "1")],
        )
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["data"]) == 1
        assert payload["pagination"]["total"] == 2
        assert payload["pagination"]["has_more"] is True
        assert payload["source"]["state"] == "available"
    finally:
        store.close()


def test_host_authentication_dependency_rejects_anonymous_request():
    store = FixtureStore()
    try:
        service = MatchCentreReadService(store, AllowSignedIn())

        def require_login():
            raise HTTPException(status_code=401, detail="Authentication required")

        app = create_match_centre_app(service, principal_dependency=require_login)
        response = TestClient(app).get("/api/v1/match-centre/fixtures")
        assert response.status_code == 401
    finally:
        store.close()


def test_service_permission_failure_maps_to_forbidden():
    store, _ = _setup()
    try:
        service = MatchCentreReadService(store, DenyAll())
        app = create_match_centre_app(
            service, principal_dependency=lambda: "signed-in-user"
        )
        response = TestClient(app).get("/api/v1/match-centre/fixtures")
        assert response.status_code == 403
    finally:
        store.close()


@pytest.mark.parametrize(
    "params",
    [
        {"date_wat": "20261216"},
        {"sort": "unsupported"},
        {"limit": "0"},
        {"offset": "-1"},
    ],
)
def test_invalid_query_parameters_return_422(params):
    store, app = _setup()
    try:
        response = TestClient(app).get("/api/v1/match-centre/fixtures", params=params)
        assert response.status_code == 422
    finally:
        store.close()


def test_app_factory_requires_a_host_authentication_dependency():
    store = FixtureStore()
    try:
        service = MatchCentreReadService(store, AllowSignedIn())
        with pytest.raises(TypeError, match="principal_dependency"):
            create_match_centre_app(service, principal_dependency=None)
    finally:
        store.close()


def test_authentication_dependency_must_return_a_principal():
    store = FixtureStore()
    try:
        service = MatchCentreReadService(store, AllowSignedIn())
        app = create_match_centre_app(service, principal_dependency=lambda: None)
        response = TestClient(app).get("/api/v1/match-centre/fixtures")
        assert response.status_code == 401
    finally:
        store.close()



def test_liveness_is_available_without_database_dependency():
    store, app = _setup()
    try:
        response = TestClient(app).get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "alive"}
    finally:
        store.close()


def test_readiness_fails_closed_when_database_is_not_injected():
    store, app = _setup()
    try:
        response = TestClient(app).get("/health/ready")
        assert response.status_code == 503
        assert response.json()["detail"]["status"] == "not_ready"
    finally:
        store.close()


def test_readiness_reports_ready_for_open_healthy_database(tmp_path):
    database = FixtureDatabase(FixtureDatabaseSettings(tmp_path / "health.sqlite3"))
    try:
        store = database.open()
        service = MatchCentreReadService(store, AllowSignedIn())
        app = create_match_centre_app(
            service,
            principal_dependency=lambda: "signed-in-user",
            database=database,
        )
        response = TestClient(app).get("/health/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "ready"}
    finally:
        database.close()


def test_readiness_fails_closed_when_database_connection_is_closed(tmp_path):
    database = FixtureDatabase(FixtureDatabaseSettings(tmp_path / "health.sqlite3"))
    store = database.open()
    service = MatchCentreReadService(store, AllowSignedIn())
    database.close()
    app = create_match_centre_app(
        service,
        principal_dependency=lambda: "signed-in-user",
        database=database,
    )
    response = TestClient(app).get("/health/ready")
    assert response.status_code == 503
    assert response.json()["detail"]["status"] == "not_ready"
    assert str(tmp_path) not in response.text



def test_app_rejects_service_backed_by_a_different_fixture_store(tmp_path):
    database = FixtureDatabase(FixtureDatabaseSettings(tmp_path / "health.sqlite3"))
    database.open()
    unrelated_store = FixtureStore()
    try:
        service = MatchCentreReadService(unrelated_store, AllowSignedIn())
        with pytest.raises(ValueError, match="must use the injected fixture database store"):
            create_match_centre_app(
                service,
                principal_dependency=lambda: "signed-in-user",
                database=database,
            )
    finally:
        unrelated_store.close()
        database.close()


def test_managed_app_opens_database_on_startup_and_closes_on_shutdown(tmp_path):
    from omegaplus_engine.api.match_centre import create_managed_match_centre_app

    database_path = tmp_path / "managed" / "fixtures.sqlite3"
    app = create_managed_match_centre_app(
        settings=FixtureDatabaseSettings(database_path),
        authorizer=AllowSignedIn(),
        principal_dependency=lambda: "signed-in-user",
    )
    assert not database_path.exists()
    assert app.state.fixture_database.store is None

    with TestClient(app) as client:
        assert database_path.exists()
        assert app.state.fixture_database.store is not None
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").json() == {"status": "ready"}
        response = client.get("/api/v1/match-centre/fixtures")
        assert response.status_code == 200
        assert response.json()["source"]["state"] == "disconnected"

    assert app.state.fixture_database.store is None
    assert app.state.match_centre_service is None


def test_managed_app_fails_startup_for_invalid_database_path(tmp_path):
    from omegaplus_engine.api.match_centre import create_managed_match_centre_app

    existing_directory = tmp_path / "not-a-database-file"
    existing_directory.mkdir()
    app = create_managed_match_centre_app(
        settings=FixtureDatabaseSettings(existing_directory),
        authorizer=AllowSignedIn(),
        principal_dependency=lambda: "signed-in-user",
    )
    with pytest.raises(ValueError, match="must not be a directory"):
        with TestClient(app):
            pass


def test_managed_app_requires_host_authentication_dependency(tmp_path):
    from omegaplus_engine.api.match_centre import create_managed_match_centre_app

    with pytest.raises(TypeError, match="principal_dependency"):
        create_managed_match_centre_app(
            settings=FixtureDatabaseSettings(tmp_path / "fixtures.sqlite3"),
            authorizer=AllowSignedIn(),
            principal_dependency=None,
        )
