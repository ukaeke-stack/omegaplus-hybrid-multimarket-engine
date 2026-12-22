from datetime import datetime, timezone
from dataclasses import replace
import json

import pytest

from omegaplus_engine.data.api_football import ApiFootballClient
from omegaplus_engine.data.provider_authorization import ProviderAuthorization
from omegaplus_engine.data.fixture_statistics import (
    FixtureStatistic,
    FixtureStatisticsStore,
    fixture_statistics_to_records,
    import_fixture_statistics,
)


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def provider_rows():
    return [
        {
            "team": {"id": 10, "name": "Home FC"},
            "statistics": [
                {"type": "Total Shots", "value": 14},
                {"type": "Shots on Goal", "value": 6},
                {"type": "Corner Kicks", "value": 7},
                {"type": "Yellow Cards", "value": 2},
                {"type": "Red Cards", "value": 0},
                {"type": "Goalkeeper Saves", "value": None},
                {"type": "Ball Possession", "value": "58%"},
            ],
        },
        {
            "team": {"id": 20, "name": "Away FC"},
            "statistics": [
                {"type": "Total Shots", "value": 9},
                {"type": "Shots on Goal", "value": 3},
                {"type": "Corner Kicks", "value": 4},
                {"type": "Yellow Cards", "value": 1},
                {"type": "Red Cards", "value": 0},
            ],
        },
    ]


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def test_client_calls_fixture_statistics_endpoint_and_optional_halves():
    requests = []

    def opener(request, timeout):
        requests.append(request)
        return FakeResponse({"errors": [], "response": provider_rows()})

    client = ApiFootballClient("test-key", opener=opener)
    rows = client.fetch_fixture_statistics(123, include_halves=True)
    assert len(rows) == 2
    assert "/fixtures/statistics?" in requests[0].full_url
    assert "fixture=123" in requests[0].full_url
    assert "half=true" in requests[0].full_url
    assert requests[0].get_header("X-apisports-key") == "test-key"


def test_client_treats_http_204_as_no_statistics():
    class NoContent(FakeResponse):
        status = 204

        def read(self):
            return b""

    client = ApiFootballClient(
        "test-key",
        opener=lambda request, timeout: NoContent({}),
    )
    assert client.fetch_fixture_statistics(123) == []


def test_client_rejects_invalid_fixture_id_and_half_flag():
    client = ApiFootballClient("test-key")
    with pytest.raises(ValueError, match="fixture_id"):
        client.fetch_fixture_statistics(True)
    with pytest.raises(ValueError, match="include_halves"):
        client.fetch_fixture_statistics(123, include_halves=1)


def test_normalizer_maps_shots_corners_and_cards_and_preserves_nulls():
    rows = fixture_statistics_to_records(123, provider_rows(), retrieved_at_utc=NOW)
    assert len(rows) == 2
    home = rows[0]
    mapped = {item.metric_code: item for item in home.statistics}
    assert mapped["total_shots"].numeric_value == 14
    assert mapped["shots_on_target"].numeric_value == 6
    assert mapped["corners"].numeric_value == 7
    assert mapped["yellow_cards"].numeric_value == 2
    assert mapped["red_cards"].numeric_value == 0
    assert mapped["goalkeeper_saves"].raw_value is None
    assert mapped["goalkeeper_saves"].numeric_value is None
    assert mapped[None].raw_value == "58%"
    assert home.fixture_id == "api-football:123"
    assert home.source == "api-football"


def test_normalizer_keeps_unknown_provider_metrics_without_guessing():
    rows = fixture_statistics_to_records(
        123,
        [{"team": {"id": 10, "name": "Home"}, "statistics": [
            {"type": "New Provider Metric", "value": 4},
        ]}],
        retrieved_at_utc=NOW,
    )
    assert rows[0].statistics[0].metric_code is None
    assert rows[0].statistics[0].provider_label == "New Provider Metric"
    assert rows[0].statistics[0].raw_value == 4
    assert rows[0].statistics[0].numeric_value is None


@pytest.mark.parametrize("bad", [True, -1, 2.5, "14"])
def test_normalizer_rejects_invalid_count_metric_values(bad):
    response = [{
        "team": {"id": 10, "name": "Home"},
        "statistics": [{"type": "Total Shots", "value": bad}],
    }]
    with pytest.raises(ValueError, match="not a supported scalar|non-negative integer or null|cannot be negative"):
        fixture_statistics_to_records(123, response, retrieved_at_utc=NOW)


def test_normalizer_rejects_duplicate_metric_labels_and_teams():
    duplicate_metric = [{
        "team": {"id": 10, "name": "Home"},
        "statistics": [
            {"type": "Total Shots", "value": 10},
            {"type": "total shots", "value": 11},
        ],
    }]
    with pytest.raises(ValueError, match="duplicate statistic label"):
        fixture_statistics_to_records(123, duplicate_metric, retrieved_at_utc=NOW)

    duplicate_team = [
        {"team": {"id": 10, "name": "Home"}, "statistics": []},
        {"team": {"id": 10, "name": "Home"}, "statistics": []},
    ]
    with pytest.raises(ValueError, match="duplicate team ID"):
        fixture_statistics_to_records(123, duplicate_team, retrieved_at_utc=NOW)


def test_normalizer_rejects_more_than_two_teams_and_malformed_shapes():
    three_teams = [
        {"team": {"id": i, "name": f"Team {i}"}, "statistics": []}
        for i in (1, 2, 3)
    ]
    with pytest.raises(ValueError, match="more than two"):
        fixture_statistics_to_records(123, three_teams, retrieved_at_utc=NOW)
    with pytest.raises(ValueError, match="invalid shape"):
        fixture_statistics_to_records(123, [{"team": [], "statistics": []}], retrieved_at_utc=NOW)


def test_store_is_idempotent_and_keeps_retrieval_observations():
    rows = fixture_statistics_to_records(123, provider_rows(), retrieved_at_utc=NOW)
    store = FixtureStatisticsStore()
    try:
        first = store.record_team_statistics(rows[0])
        second = store.record_team_statistics(rows[0])
        assert first["observations_new"] == len(rows[0].statistics)
        assert second["observations_reused"] == len(rows[0].statistics)
        assert store.observation_count() == len(rows[0].statistics)
        stored = store.observations_for_fixture("api-football:123")
        assert len(stored) == len(rows[0].statistics)
        assert any(item["metric_code"] == "corners" and item["numeric_value"] == 7 for item in stored)
    finally:
        store.close()


def test_store_rejects_update_and_delete():
    record = fixture_statistics_to_records(123, provider_rows(), retrieved_at_utc=NOW)[0]
    store = FixtureStatisticsStore()
    try:
        store.record_team_statistics(record)
        with pytest.raises(Exception, match="append-only"):
            store._db.execute(
                "UPDATE fixture_statistics_observations SET numeric_value=0"
            )
        with pytest.raises(Exception, match="append-only"):
            store._db.execute("DELETE FROM fixture_statistics_observations")
    finally:
        store.close()


def test_import_is_bounded_and_reports_missing_or_partial_coverage():
    class Client:
        def __init__(self):
            self.calls = []

        def fetch_fixture_statistics(self, fixture_id, *, include_halves=False):
            self.calls.append((fixture_id, include_halves))
            if fixture_id == 1:
                return provider_rows()
            if fixture_id == 2:
                return []
            return provider_rows()[:1]

    client = Client()
    store = FixtureStatisticsStore()
    try:
        result = import_fixture_statistics(
            client, store, [1, 2, 3], clock=lambda: NOW, include_halves=True,
            authorization=ProviderAuthorization(
                source_name="api-football", approval_reference="test-approval",
                rights_review_reference="test-review", terms_version="test-terms",
                effective_from_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
                effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
                approved_competitions=frozenset({"Example League"}),
                permitted_purposes=frozenset({"collection", "retention"}),
                reviewer_id="test-reviewer",
                reviewed_at_utc=datetime(2025, 12, 31, tzinfo=timezone.utc),
            ),
            competition_by_fixture={1: "Example League", 2: "Example League", 3: "Example League"},
        )
        assert client.calls == [(1, True), (2, True), (3, True)]
        assert result["fixtures_requested"] == 3
        assert result["fixtures_without_statistics"] == 1
        assert result["partial_team_responses"] == 1
        assert result["observations_new"] == 2 * len(provider_rows()[0]["statistics"]) + len(provider_rows()[1]["statistics"])
        persisted = store.observations_for_fixture("api-football:1")
        assert persisted
        assert {row["approval_reference"] for row in persisted} == {"test-approval"}
        assert {row["rights_review_reference"] for row in persisted} == {"test-review"}
        assert {row["competition"] for row in persisted} == {"Example League"}
        assert {row["terms_version"] for row in persisted} == {"test-terms"}
        assert {row["reviewer_id"] for row in persisted} == {"test-reviewer"}
        assert {row["reviewed_at_utc"] for row in persisted} == {"2025-12-31T00:00:00Z"}
        expected_auth = ProviderAuthorization(
            source_name="api-football", approval_reference="test-approval",
            rights_review_reference="test-review", terms_version="test-terms",
            effective_from_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
            effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
            approved_competitions=frozenset({"Example League"}),
            permitted_purposes=frozenset({"collection", "retention"}),
            reviewer_id="test-reviewer",
            reviewed_at_utc=datetime(2025, 12, 31, tzinfo=timezone.utc),
        )
        assert {row["authorization_fingerprint"] for row in persisted} == {expected_auth.authorization_fingerprint}
        assert {row["approved_competitions_json"] for row in persisted} == {'["Example League"]'}
        assert {row["permitted_purposes_json"] for row in persisted} == {'["collection","retention"]'}
        from omegaplus_engine.data.authorization_provenance_audit import audit_authorization_provenance
        assert audit_authorization_provenance(persisted)["authorized_valid"] == len(persisted)
    finally:
        store.close()



def test_statistics_import_rejects_backwards_fetch_clock_before_persistence():
    class Client:
        def fetch_fixture_statistics(self, fixture_id, *, include_halves=False):
            return provider_rows()

    values = iter([
        datetime(2026, 12, 18, 20, tzinfo=timezone.utc),
        datetime(2026, 12, 18, 20, tzinfo=timezone.utc),
        datetime(2026, 12, 18, 19, 59, tzinfo=timezone.utc),
    ])
    store = FixtureStatisticsStore()
    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="test-approval",
        rights_review_reference="test-review", terms_version="test-terms",
        effective_from_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"Example League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="test-reviewer",
        reviewed_at_utc=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )
    try:
        with pytest.raises(ValueError, match="fetch clock cannot move backwards"):
            import_fixture_statistics(
                Client(), store, [77], authorization=authorization,
                competition_by_fixture={77: "Example League"},
                clock=lambda: next(values),
            )
        assert store.observation_count() == 0
    finally:
        store.close()


def test_import_rejects_unbounded_duplicate_or_invalid_fixture_ids():
    class Client:
        def fetch_fixture_statistics(self, *args, **kwargs):
            raise AssertionError("provider must not be called")

    store = FixtureStatisticsStore()
    try:
        with pytest.raises(ValueError, match="batch limit"):
            import_fixture_statistics(Client(), store, [1, 2], max_fixtures=1)
        with pytest.raises(ValueError, match="between 1 and 50"):
            import_fixture_statistics(Client(), store, [1], max_fixtures=51)
        with pytest.raises(ValueError, match="unique"):
            import_fixture_statistics(Client(), store, [1, 1])
        with pytest.raises(ValueError, match="positive integer"):
            import_fixture_statistics(Client(), store, [True])
    finally:
        store.close()


def test_statistics_ingestion_requires_rights_authorization_before_provider_call():
    class Client:
        def fetch_fixture_statistics(self, *args, **kwargs):
            raise AssertionError("provider must not be called without rights authorization")

    store = FixtureStatisticsStore()
    try:
        with pytest.raises(PermissionError, match="authorization is required"):
            import_fixture_statistics(
                Client(), store, [1], competition_by_fixture={1: "Example League"}
            )
        assert store.observation_count() == 0
    finally:
        store.close()


def test_statistics_ingestion_rejects_competition_scope_before_provider_call():
    class Client:
        def fetch_fixture_statistics(self, *args, **kwargs):
            raise AssertionError("provider must not be called outside rights scope")

    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="test-approval",
        rights_review_reference="test-review", terms_version="test-terms",
        effective_from_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"Other League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="test-reviewer",
        reviewed_at_utc=datetime(2025, 12, 31, tzinfo=timezone.utc),
    )
    store = FixtureStatisticsStore()
    try:
        with pytest.raises(PermissionError, match="outside the approved rights scope"):
            import_fixture_statistics(
                Client(), store, [1], authorization=authorization,
                competition_by_fixture={1: "Example League"},
            )
        assert store.observation_count() == 0
    finally:
        store.close()


def test_authorized_statistics_persistence_rejects_missing_competition(tmp_path):
    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="test-approval",
        rights_review_reference="test-review", terms_version="test-terms",
        effective_from_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"Example League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="test-reviewer", reviewed_at_utc=datetime(2025, 12, 31, tzinfo=timezone.utc),
    )
    record = fixture_statistics_to_records(999, provider_rows(), retrieved_at_utc=NOW)[0]
    store = FixtureStatisticsStore(tmp_path / "stats.sqlite")
    try:
        with pytest.raises(PermissionError, match="competition is required"):
            store.record_team_statistics(record, authorization=authorization)
        assert store.observation_count() == 0
    finally:
        store.close()


def test_statistics_batch_rejects_duplicate_team_ids_before_persistence():
    records = fixture_statistics_to_records(457, provider_rows(), retrieved_at_utc=NOW)
    duplicate_team = replace(records[1], team_id=records[0].team_id)
    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="test-approval",
        rights_review_reference="test-review", terms_version="test-terms",
        effective_from_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"Example League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="test-reviewer",
        reviewed_at_utc=datetime(2025, 12, 31, tzinfo=timezone.utc),
    )
    store = FixtureStatisticsStore()
    try:
        with pytest.raises(ValueError, match="duplicate team IDs"):
            store.record_team_statistics_batch(
                (records[0], duplicate_team), authorization=authorization,
                competition="Example League", authorized_at_utc=NOW,
            )
        assert store.observation_count() == 0
    finally:
        store.close()


def test_statistics_batch_rolls_back_both_teams_when_second_team_is_invalid():
    records = fixture_statistics_to_records(456, provider_rows(), retrieved_at_utc=NOW)
    invalid_second = replace(
        records[1],
        statistics=(FixtureStatistic(
            provider_label="Total Shots",
            metric_code="total_shots",
            raw_value=-1,
            numeric_value=-1,
        ),),
    )
    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="test-approval",
        rights_review_reference="test-review", terms_version="test-terms",
        effective_from_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"Example League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="test-reviewer",
        reviewed_at_utc=datetime(2025, 12, 31, tzinfo=timezone.utc),
    )
    store = FixtureStatisticsStore()
    try:
        with pytest.raises(ValueError, match="cannot be negative"):
            store.record_team_statistics_batch(
                (records[0], invalid_second),
                authorization=authorization,
                competition="Example League",
                authorized_at_utc=NOW,
            )
        assert store.observation_count() == 0
    finally:
        store.close()

def test_legacy_statistics_database_migration_preserves_null_rights_provenance(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-statistics.sqlite"
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE fixture_statistics_observations (
        observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
        fixture_id TEXT NOT NULL, team_id INTEGER NOT NULL, team_name TEXT NOT NULL,
        metric_code TEXT, provider_label TEXT NOT NULL, raw_value_json TEXT NOT NULL,
        numeric_value INTEGER, source TEXT NOT NULL, retrieved_at_utc TEXT NOT NULL,
        competition TEXT, approval_reference TEXT, rights_review_reference TEXT,
        authorization_valid_from_utc TEXT, authorization_valid_until_utc TEXT,
        fingerprint TEXT NOT NULL UNIQUE
    )""")
    db.execute("""INSERT INTO fixture_statistics_observations
        (fixture_id,team_id,team_name,metric_code,provider_label,raw_value_json,
         numeric_value,source,retrieved_at_utc,fingerprint)
        VALUES ('legacy-fixture',10,'A','corners','Corner Kicks','3',3,
                'api-football','2026-12-01T11:00:00Z','legacy-fingerprint')""")
    db.commit()
    db.close()

    store = FixtureStatisticsStore(path)
    try:
        row = store.observations_for_fixture("legacy-fixture")[0]
        assert row["numeric_value"] == 3
        for field in ("terms_version", "reviewer_id", "reviewed_at_utc", "authorization_fingerprint", "approved_competitions_json", "permitted_purposes_json"):
            assert row[field] is None
    finally:
        store.close()
