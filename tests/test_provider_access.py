from datetime import datetime, timedelta, timezone
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from omegaplus_engine.operations.provider_access import (
    ProviderAccessEvidence,
    ProviderAccessEvidenceStore,
)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def evidence(**changes):
    values = {
        "evidence_id": "evidence-001",
        "provider_id": "api-football",
        "account_scope_ref": "account-scope:primary",
        "capability": "fixtures",
        "access_status": "connected",
        "observed_at_utc": NOW,
        "source": "operator-verified-provider-check",
        "evidence_ref": "check:2026-12-24T12:00Z",
    }
    values.update(changes)
    return ProviderAccessEvidence(**values)


def test_append_and_list_account_scoped_evidence(tmp_path):
    store = ProviderAccessEvidenceStore(tmp_path / "access.sqlite")
    item = evidence(quota_limit=7500, quota_period="month")
    assert store.append(item) is True
    result = store.list_evidence(
        provider_id="api-football",
        account_scope_ref="account-scope:primary",
        capability="fixtures",
    )
    assert result["total"] == result["returned"] == 1
    assert result["items"][0]["quota_limit"] == 7500
    assert result["items"][0]["account_scope_ref"] == "account-scope:primary"
    assert result["interpretation"].endswith("not_legal_rights_or_prediction_readiness")
    store.close()


def test_exact_replay_is_idempotent_across_restart(tmp_path):
    path = tmp_path / "access.sqlite"
    item = evidence()
    first = ProviderAccessEvidenceStore(path)
    assert first.append(item) is True
    first.close()
    second = ProviderAccessEvidenceStore(path)
    assert second.append(item) is False
    assert second.list_evidence()["total"] == 1
    second.close()


def test_conflicting_evidence_id_replay_fails_closed(tmp_path):
    store = ProviderAccessEvidenceStore(tmp_path / "access.sqlite")
    store.append(evidence())
    with pytest.raises(ValueError, match="conflicting"):
        store.append(evidence(access_status="unauthorized"))
    store.close()


def test_rows_are_append_only(tmp_path):
    store = ProviderAccessEvidenceStore(tmp_path / "access.sqlite")
    store.append(evidence())
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("UPDATE provider_access_evidence SET access_status='unknown'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("DELETE FROM provider_access_evidence")
    store.close()


def test_account_scope_filter_prevents_cross_account_mix(tmp_path):
    store = ProviderAccessEvidenceStore(tmp_path / "access.sqlite")
    store.append(evidence(evidence_id="one", account_scope_ref="account-one"))
    store.append(evidence(evidence_id="two", account_scope_ref="account-two"))
    assert store.list_evidence(account_scope_ref="account-one")["total"] == 1
    store.close()


def test_capability_and_status_filters_and_pagination(tmp_path):
    store = ProviderAccessEvidenceStore(tmp_path / "access.sqlite")
    store.append(evidence(evidence_id="one", capability="fixtures"))
    store.append(evidence(evidence_id="two", capability="results", access_status="unauthorized"))
    result = store.list_evidence(access_status="unauthorized", limit=1)
    assert result["total"] == 1
    assert result["items"][0]["capability"] == "results"
    assert store.list_evidence(capability="fixtures", offset=1)["returned"] == 0
    store.close()


def test_read_only_does_not_create_missing_database(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        ProviderAccessEvidenceStore(path, read_only=True)
    assert not path.exists()


def test_read_only_store_rejects_append_and_preserves_database(tmp_path):
    path = tmp_path / "access.sqlite"
    writer = ProviderAccessEvidenceStore(path)
    writer.append(evidence())
    writer.close()
    before = path.read_bytes()
    reader = ProviderAccessEvidenceStore(path, read_only=True)
    assert reader.list_evidence()["total"] == 1
    with pytest.raises(PermissionError, match="read-only"):
        reader.append(evidence(evidence_id="second"))
    reader.close()
    assert path.read_bytes() == before


def test_read_only_requires_file_backed_database():
    with pytest.raises(ValueError, match="file-backed"):
        ProviderAccessEvidenceStore(":memory:", read_only=True)


@pytest.mark.parametrize(
    "field,value",
    [
        ("evidence_id", ""),
        ("provider_id", None),
        ("account_scope_ref", " "),
        ("capability", ""),
        ("source", 4),
        ("evidence_ref", ""),
    ],
)
def test_required_identity_and_evidence_fields_are_validated(field, value):
    with pytest.raises(ValueError, match=field):
        evidence(**{field: value})


@pytest.mark.parametrize("status", [None, "", "healthy", "success", []])
def test_unknown_status_values_are_rejected(status):
    with pytest.raises(ValueError, match="access status"):
        evidence(access_status=status)


def test_timestamps_must_be_aware_and_validity_must_follow_observation():
    with pytest.raises(ValueError, match="timezone-aware"):
        evidence(observed_at_utc=datetime(2026, 12, 24, 12))
    with pytest.raises(ValueError, match="later than"):
        evidence(valid_until_utc=NOW)


@pytest.mark.parametrize("quota", [-1, True, 1.5, "100"])
def test_quota_limit_must_be_non_negative_integer(quota):
    with pytest.raises(ValueError, match="quota_limit"):
        evidence(quota_limit=quota, quota_period="month")


def test_quota_limit_and_period_must_be_supplied_together():
    with pytest.raises(ValueError, match="quota_period is required"):
        evidence(quota_limit=100)
    with pytest.raises(ValueError, match="requires quota_limit"):
        evidence(quota_period="month")


def test_concurrent_duplicate_delivery_is_idempotent(tmp_path):
    path = tmp_path / "concurrent.sqlite"
    stores = [ProviderAccessEvidenceStore(path), ProviderAccessEvidenceStore(path)]
    item = evidence()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda store: store.append(item), stores))
        assert sorted(result) == [False, True]
    finally:
        for store in stores:
            store.close()


@pytest.mark.parametrize("limit", [0, -1, True, 1.5, 501])
def test_pagination_limit_is_validated(tmp_path, limit):
    store = ProviderAccessEvidenceStore(tmp_path / "access.sqlite")
    with pytest.raises(ValueError, match="limit"):
        store.list_evidence(limit=limit)
    store.close()


@pytest.mark.parametrize("offset", [-1, True, 1.5])
def test_pagination_offset_is_validated(tmp_path, offset):
    store = ProviderAccessEvidenceStore(tmp_path / "access.sqlite")
    with pytest.raises(ValueError, match="offset"):
        store.list_evidence(offset=offset)
    store.close()
