import json

import pytest

from omegaplus_engine.data.fixture_pipeline import import_registered_fixtures
from omegaplus_engine.data.fixture_store import FixtureStore


def source_fixture(**overrides):
    record = {
        "fixture_id": "fixture-001",
        "kickoff_utc": "2026-12-16T15:30:00Z",
        "status": "scheduled",
        "season": "2026/27",
        "competition": {"id": "league-1", "name": "League", "country": "Nigeria"},
        "home_team": {"id": "home-1", "name": "Home FC"},
        "away_team": {"id": "away-1", "name": "Away FC"},
        "source": {
            "source_id": "approved-source",
            "provider": "Approved Provider",
            "record_id": "remote-001",
            "fingerprint": "sha256:remote-001",
            "retrieved_at_utc": "2026-12-16T12:00:00Z",
        },
        "verified": False,
    }
    record.update(overrides)
    return record


class FakeFixtureAdapter:
    source_id = "approved-source"

    def __init__(self, records):
        self.records = records

    def fetch_fixtures(self):
        return self.records


def registry_file(tmp_path, *, enabled=True, terms_status="approved", permitted_uses=None):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "approved-source",
        "provider_name": "Approved Provider",
        "source_type": "official_api",
        "enabled": enabled,
        "terms_status": terms_status,
        "terms_reviewed_at_utc": "2026-12-16T12:00:00Z" if terms_status == "approved" else None,
        "terms_review_reference": "https://provider.example/terms-review" if terms_status == "approved" else None,
        "permitted_uses": permitted_uses if permitted_uses is not None else (["fixture_ingestion"] if terms_status == "approved" else []),
    }]), encoding="utf-8")
    return path


def test_import_registered_fixture_source(tmp_path):
    store = FixtureStore()
    result = import_registered_fixtures(
        FakeFixtureAdapter([source_fixture()]), str(registry_file(tmp_path)), store
    )
    assert result.source_id == "approved-source"
    assert result.fixture_count == 1
    assert result.verified_count == 0
    assert store.summary()["observations"] == 1
    store.close()


def test_import_rejects_unregistered_and_disabled_sources(tmp_path):
    store = FixtureStore()
    unknown_registry = tmp_path / "unknown-source.json"
    unknown_registry.write_text(json.dumps([{
        "source_id": "different-source",
        "provider_name": "Different Provider",
        "source_type": "official_api",
        "enabled": True,
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="not registered"):
        import_registered_fixtures(
            FakeFixtureAdapter([source_fixture()]), str(unknown_registry), store
        )
    with pytest.raises(ValueError, match="disabled"):
        import_registered_fixtures(
            FakeFixtureAdapter([source_fixture()]),
            str(registry_file(tmp_path, enabled=False)), store,
        )
    store.close()


def test_import_rejects_provider_or_source_spoofing(tmp_path):
    store = FixtureStore()
    path = registry_file(tmp_path)
    with pytest.raises(ValueError, match="mismatched source_id"):
        import_registered_fixtures(
            FakeFixtureAdapter([source_fixture(source={
                **source_fixture()["source"], "source_id": "other-source"
            })]), str(path), store,
        )
    with pytest.raises(ValueError, match="mismatched provider name"):
        import_registered_fixtures(
            FakeFixtureAdapter([source_fixture(source={
                **source_fixture()["source"], "provider": "Fake Provider"
            })]), str(path), store,
        )
    assert store.summary()["observations"] == 0
    store.close()


def test_import_rejects_empty_adapter_response(tmp_path):
    store = FixtureStore()
    with pytest.raises(ValueError, match="no fixture records"):
        import_registered_fixtures(
            FakeFixtureAdapter([]), str(registry_file(tmp_path)), store
        )
    store.close()


def test_store_trust_allowlist_still_controls_verified_records(tmp_path):
    store = FixtureStore(trusted_source_ids=())
    with pytest.raises(ValueError, match="not trusted"):
        import_registered_fixtures(
            FakeFixtureAdapter([source_fixture(verified=True)]),
            str(registry_file(tmp_path)), store,
        )
    assert store.summary()["observations"] == 0
    store.close()



def test_import_rejects_source_without_approved_terms(tmp_path):
    store = FixtureStore()
    path = registry_file(tmp_path, terms_status="pending")
    with pytest.raises(ValueError, match="terms are not approved"):
        import_registered_fixtures(
            FakeFixtureAdapter([source_fixture()]), str(path), store
        )
    assert store.summary()["observations"] == 0
    store.close()


def test_import_rejects_source_without_fixture_ingestion_permission(tmp_path):
    store = FixtureStore()
    path = registry_file(tmp_path, permitted_uses=["research"])
    with pytest.raises(ValueError, match="fixture ingestion is not an approved use"):
        import_registered_fixtures(
            FakeFixtureAdapter([source_fixture()]), str(path), store
        )
    assert store.summary()["observations"] == 0
    store.close()
