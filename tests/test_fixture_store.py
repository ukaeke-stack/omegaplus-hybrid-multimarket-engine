from datetime import datetime, timezone, timedelta

import pytest

from omegaplus_engine.data.fixture_store import CanonicalFixtureStore, FixtureRecord
from omegaplus_engine.data.api_football import fixture_to_record
from omegaplus_engine.data.provider_authorization import ProviderAuthorization


NOW = datetime(2026, 12, 18, 10, tzinfo=timezone.utc)


def rights_authorization():
    return ProviderAuthorization(
        source_name="api-football", approval_reference="test-approval",
        rights_review_reference="test-review", terms_version="test-terms",
        effective_from_utc=NOW - timedelta(days=1),
        effective_until_utc=NOW + timedelta(days=365),
        approved_competitions=frozenset({"*"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="test-reviewer", reviewed_at_utc=NOW - timedelta(days=2),
    )


def payload(status="NS"):
    return {
        "fixture": {
            "id": 12345,
            "date": "2026-12-18T18:30:00+01:00",
            "status": {"short": status},
        },
        "league": {"id": 999, "name": "Nigeria Professional Football League"},
        "teams": {"home": {"id": 1001, "name": "Home"}, "away": {"id": 1002, "name": "Away"}},
        "goals": {"home": None, "away": None},
    }


def test_maps_pre_match_fixture_without_score():
    record = fixture_to_record(payload(), retrieved_at_utc=NOW)
    assert record.fixture_id == "api-football:12345"
    assert record.kickoff_utc == datetime(2026, 12, 18, 17, 30, tzinfo=timezone.utc)
    assert record.retrieved_at_utc == NOW


def test_fixture_store_accepts_pre_kickoff_retrieval_and_deduplicates():
    record = fixture_to_record(payload(), retrieved_at_utc=NOW)
    store = CanonicalFixtureStore()
    try:
        first = store.record_observation(record)
        second = store.record_observation(record)
        assert first["status"] == "observation_recorded"
        assert second["status"] == "existing_observation_reused"
        assert store.observation_count() == 1
    finally:
        store.close()


def test_fixture_store_rejects_naive_timestamps():
    record = FixtureRecord(
        fixture_id="api-football:1",
        kickoff_utc=datetime(2026, 12, 18, 18),
        competition="League",
        home_team="A",
        away_team="B",
        status="NS",
        source="api-football",
        retrieved_at_utc=NOW,
        sport_id="football",
    )
    store = CanonicalFixtureStore()
    try:
        with pytest.raises(ValueError, match="timezone-aware"):
            store.record_observation(record)
    finally:
        store.close()


def test_fixture_store_preserves_status_corrections():
    first = fixture_to_record(payload("NS"), retrieved_at_utc=NOW)
    later = fixture_to_record(payload("1H"), retrieved_at_utc=datetime(2026, 12, 18, 17, tzinfo=timezone.utc))
    store = CanonicalFixtureStore()
    try:
        store.record_observation(first)
        store.record_observation(later)
        rows = store.observations_for_fixture("api-football:12345")
        assert [row["status"] for row in rows] == ["NS", "1H"]
    finally:
        store.close()


def test_fixture_importer_persists_all_statuses():
    from omegaplus_engine.data.api_football import import_fixture_observations
    from omegaplus_engine.data.provider_authorization import ProviderAuthorization

    class Client:
        def fetch_fixtures(self, date, *, timezone_name):
            assert date == "2026-12-18"
            assert timezone_name == "Africa/Lagos"
            started = payload("1H")
            started["fixture"]["id"] = 12346
            started["fixture"]["date"] = "2026-12-18T10:30:00+01:00"
            return [payload("NS"), started]

    store = CanonicalFixtureStore()
    try:
        result = import_fixture_observations(
            Client(), store, "2026-12-18", clock=lambda: NOW,
            authorization=ProviderAuthorization(
                source_name="api-football", approval_reference="test-approval",
                rights_review_reference="test-review", terms_version="test-terms",
                effective_from_utc=NOW - timedelta(days=1),
                effective_until_utc=NOW + timedelta(days=365),
                approved_competitions=frozenset({"*"}),
                permitted_purposes=frozenset({"collection", "retention"}),
                reviewer_id="test-reviewer", reviewed_at_utc=NOW - timedelta(days=2),
            ),
        )
        assert result["provider_fixtures_received"] == 2
        assert result["fixture_observations_persisted_or_reused"] == 2
        assert result["fixture_observations_new"] == 2
        assert result["fixture_observations_reused"] == 0
        assert result["ingestion_run"]["status"] == "recorded"
        assert result["ingestion_run"]["timezone_name"] == "Africa/Lagos"
        assert result["ingestion_run"]["quality_findings"] == 0
        assert store.observation_count() == 2
        runs = store.ingestion_runs()
        assert len(runs) == 1
        assert runs[0]["run_id"] == result["ingestion_run"]["run_id"]
    finally:
        store.close()


def test_store_quality_report_audits_persisted_observations():
    first = fixture_to_record(payload("NS"), retrieved_at_utc=NOW)
    second = fixture_to_record(
        payload("1H"),
        retrieved_at_utc=datetime(2026, 12, 18, 18, tzinfo=timezone.utc),
    )
    store = CanonicalFixtureStore()
    try:
        store.record_observation(first)
        store.record_observation(second)
        snapshot = store.all_observations()
        report = store.quality_report()
        assert len(snapshot) == 2
        assert report["observations_audited"] == 2
        assert report["fixture_ids_observed"] == 1
        assert report["status"] == "clean"
        assert report["mutations_performed"] == 0
        assert store.observation_count() == 2
    finally:
        store.close()


def test_quality_report_flags_kickoff_conflict_in_database():
    first = fixture_to_record(payload("NS"), retrieved_at_utc=NOW)
    changed = payload("NS")
    changed["fixture"]["date"] = "2026-12-18T20:30:00+01:00"
    second = fixture_to_record(
        changed,
        retrieved_at_utc=datetime(2026, 12, 18, 10, 5, tzinfo=timezone.utc),
    )
    store = CanonicalFixtureStore()
    try:
        store.record_observation(first)
        store.record_observation(second)
        report = store.quality_report()
        assert report["status"] == "review_required"
        assert any(
            finding["code"] == "kickoff_time_conflict"
            for finding in report["findings"]
        )
    finally:
        store.close()



def test_ingestion_ledger_records_duplicate_counts_and_allowlisted_quota():
    from omegaplus_engine.data.api_football import import_fixture_observations

    class Client:
        last_quota = {
            "x-ratelimit-requests-limit": "100",
            "x-ratelimit-requests-remaining": "90",
            "set-cookie": "must-not-be-stored",
        }

        def fetch_fixtures(self, date, *, timezone_name):
            return [payload("NS")]

    store = CanonicalFixtureStore()
    try:
        first = import_fixture_observations(
            Client(), store, "2026-12-18", clock=lambda: NOW,
            authorization=rights_authorization(),
        )
        second = import_fixture_observations(
            Client(), store, "2026-12-18", clock=lambda: NOW,
            authorization=rights_authorization(),
        )
        assert first["fixture_observations_new"] == 1
        assert first["fixture_observations_reused"] == 0
        assert second["fixture_observations_new"] == 0
        assert second["fixture_observations_reused"] == 1
        runs = store.ingestion_runs()
        assert len(runs) == 2
        assert runs[0]["run_id"] != runs[1]["run_id"]
        assert runs[0]["quota"] == {
            "x-ratelimit-requests-limit": "100",
            "x-ratelimit-requests-remaining": "90",
        }
        assert "set-cookie" not in str(runs)
    finally:
        store.close()


def test_ingestion_run_ledger_rejects_updates_and_deletes():
    store = CanonicalFixtureStore()
    run = {
        "run_id": "run-test-1",
        "requested_date": "2026-12-18",
        "timezone_name": "Africa/Lagos",
        "started_at_utc": "2026-12-18T10:00:00Z",
        "completed_at_utc": "2026-12-18T10:00:01Z",
        "provider_fixtures_received": 0,
        "observations_new": 0,
        "observations_reused": 0,
        "quality_findings": 0,
        "quota": {},
        "report": {},
    }
    try:
        store.record_ingestion_run(run)
        with pytest.raises(Exception, match="append-only"):
            store._db.execute(
                "UPDATE fixture_ingestion_runs SET quality_findings=1 WHERE run_id=?",
                ("run-test-1",),
            )
        with pytest.raises(Exception, match="append-only"):
            store._db.execute(
                "DELETE FROM fixture_ingestion_runs WHERE run_id=?",
                ("run-test-1",),
            )
    finally:
        store.close()


def test_fixture_import_refuses_missing_authorization_before_provider_call():
    from omegaplus_engine.data.api_football import import_fixture_observations

    class Client:
        def fetch_fixtures(self, *args, **kwargs):
            raise AssertionError("provider must not be called without rights authorization")

    store = CanonicalFixtureStore()
    try:
        with pytest.raises(PermissionError, match="authorization is required"):
            import_fixture_observations(Client(), store, "2026-12-18")
        assert store.observation_count() == 0
    finally:
        store.close()


def test_fixture_import_rejects_unauthorized_competition_before_any_write():
    from omegaplus_engine.data.api_football import import_fixture_observations

    class Client:
        def fetch_fixtures(self, *args, **kwargs):
            return [payload("NS")]

    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="test-approval",
        rights_review_reference="test-review", terms_version="test-terms",
        effective_from_utc=NOW - timedelta(days=1),
        effective_until_utc=NOW + timedelta(days=365),
        approved_competitions=frozenset({"Other League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="test-reviewer", reviewed_at_utc=NOW - timedelta(days=2),
    )
    store = CanonicalFixtureStore()
    try:
        with pytest.raises(PermissionError, match="outside the approved rights scope"):
            import_fixture_observations(
                Client(), store, "2026-12-18", authorization=authorization
            )
        assert store.observation_count() == 0
    finally:
        store.close()


def test_authorized_fixture_observation_persists_rights_provenance():
    record = fixture_to_record(payload(), retrieved_at_utc=NOW)
    store = CanonicalFixtureStore()
    try:
        result = store.record_observation(
            record, authorization=rights_authorization(), authorized_at_utc=NOW
        )
        row = store.observations_for_fixture(record.fixture_id)[0]
        assert result["status"] == "observation_recorded"
        assert row["approval_reference"] == "test-approval"
        assert row["rights_review_reference"] == "test-review"
        assert row["authorization_valid_from_utc"] == (NOW - timedelta(days=1)).isoformat().replace("+00:00", "Z")
        assert row["terms_version"] == "test-terms"
        assert row["reviewer_id"] == "test-reviewer"
        assert row["reviewed_at_utc"] == (NOW - timedelta(days=2)).isoformat().replace("+00:00", "Z")
        assert row["authorization_fingerprint"] == rights_authorization().authorization_fingerprint
        assert row["approved_competitions_json"] == '["*"]'
        assert row["permitted_purposes_json"] == '["collection","retention"]'
        from omegaplus_engine.data.authorization_provenance_audit import audit_authorization_provenance
        assert audit_authorization_provenance(store.all_observations())["authorized_valid"] == 1
    finally:
        store.close()


def test_fixture_import_persists_authorization_provenance_end_to_end():
    from omegaplus_engine.data.api_football import import_fixture_observations

    class Client:
        last_quota = {}

        def fetch_fixtures(self, requested_date, *, timezone_name):
            return [payload("NS")]

    store = CanonicalFixtureStore()
    try:
        result = import_fixture_observations(
            Client(), store, "2026-12-18", authorization=rights_authorization()
        )
        rows = store.observations_for_fixture("api-football:12345")
        assert result["fixture_observations_new"] == 1
        assert rows[0]["approval_reference"] == "test-approval"
        assert rows[0]["rights_review_reference"] == "test-review"
    finally:
        store.close()

def test_legacy_fixture_database_migration_preserves_null_rights_provenance(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-fixtures.sqlite"
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE fixture_observations (
        observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
        fixture_id TEXT NOT NULL, kickoff_utc TEXT NOT NULL, competition TEXT NOT NULL,
        home_team TEXT NOT NULL, away_team TEXT NOT NULL, status TEXT NOT NULL,
        source TEXT NOT NULL, retrieved_at_utc TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE,
        approval_reference TEXT, rights_review_reference TEXT,
        authorization_valid_from_utc TEXT, authorization_valid_until_utc TEXT
    )""")
    db.execute("""INSERT INTO fixture_observations
        (fixture_id,kickoff_utc,competition,home_team,away_team,status,source,
         retrieved_at_utc,fingerprint)
        VALUES ('legacy-fixture','2026-12-01T10:00:00Z','League','A','B','NS',
                'api-football','2026-12-01T09:00:00Z','legacy-fingerprint')""")
    db.commit()
    db.close()


    store = CanonicalFixtureStore(path)
    try:
        assert store.observation_count() == 1
        legacy = store.all_observations()[0]
        assert legacy["sport_id"] is None
        indexes = {
            row[1] for row in store._db.execute("PRAGMA index_list(fixture_observations)")
        }
        assert "idx_fixture_observations_sport_fixture" in indexes
    finally:
        store.close()
    try:
        row = store.observations_for_fixture("legacy-fixture")[0]
        assert row["status"] == "NS"
        for field in ("terms_version", "reviewer_id", "reviewed_at_utc", "authorization_fingerprint", "approved_competitions_json", "permitted_purposes_json"):
            assert row[field] is None
    finally:
        store.close()

def test_fixture_store_scopes_same_external_fixture_id_by_sport():
    from dataclasses import replace

    football = fixture_to_record(payload(), retrieved_at_utc=NOW)
    basketball = replace(football, sport_id="basketball")
    store = CanonicalFixtureStore()
    try:
        first = store.record_observation(football)
        second = store.record_observation(basketball)
        assert first["status"] == "observation_recorded"
        assert second["status"] == "observation_recorded"
        assert store.observation_count() == 2
        assert store.observations_for_fixture(football.fixture_id, sport_id="football")[0]["sport_id"] == "football"
        assert store.observations_for_fixture(football.fixture_id, sport_id="basketball")[0]["sport_id"] == "basketball"
    finally:
        store.close()


def test_fixture_store_rejects_unknown_sport():
    from dataclasses import replace

    record = replace(fixture_to_record(payload(), retrieved_at_utc=NOW), sport_id="rugby_unknown")
    store = CanonicalFixtureStore()
    try:
        with pytest.raises(KeyError, match="Unknown sport_id"):
            store.record_observation(record)
        assert store.observation_count() == 0
    finally:
        store.close()


def test_legacy_fixture_database_migrates_sport_scope_as_unresolved(tmp_path):
    path = tmp_path / "legacy-sport-fixtures.sqlite"
    db = __import__("sqlite3").connect(path)
    db.execute("""CREATE TABLE fixture_observations (
        observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
        fixture_id TEXT NOT NULL, kickoff_utc TEXT NOT NULL, competition TEXT NOT NULL,
        home_team TEXT NOT NULL, away_team TEXT NOT NULL, status TEXT NOT NULL,
        source TEXT NOT NULL, retrieved_at_utc TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE
    )""")
    db.execute("""INSERT INTO fixture_observations
        (fixture_id,kickoff_utc,competition,home_team,away_team,status,source,retrieved_at_utc,fingerprint)
        VALUES ('legacy','2026-12-01T10:00:00Z','League','A','B','NS','api-football',
                '2026-12-01T09:00:00Z','legacy-fingerprint')""")
    db.commit()
    db.close()
    store = CanonicalFixtureStore(path)
    try:
        row = store.all_observations()[0]
        assert row["sport_id"] is None
    finally:
        store.close()

def test_fixture_importer_persists_unresolved_provider_entity_candidates():
    from omegaplus_engine.data.api_football import import_fixture_observations
    from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
    from omegaplus_engine.sports.identity import ProviderEntityReference

    class Client:
        def fetch_fixtures(self, date, *, timezone_name):
            return [payload("NS")]

    fixture_store = CanonicalFixtureStore()
    candidate_store = ProviderEntityCandidateStore()
    try:
        result = import_fixture_observations(
            Client(), fixture_store, "2026-12-18", clock=lambda: NOW,
            authorization=rights_authorization(), entity_candidate_store=candidate_store,
        )
        assert result["provider_entity_candidates_new"] == 3
        assert result["provider_entity_candidates_reused"] == 0
        assert candidate_store.candidate_count() == 3
        reference = ProviderEntityReference(
            "api-football", "football", "participant", "1001", "api-football-v3"
        )
        assert candidate_store.candidates_for_provider(reference)[0]["display_name"] == "Home"
    finally:
        fixture_store.close()
        candidate_store.close()


def test_provider_entity_candidate_store_is_append_only_and_deduplicates():
    from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
    from omegaplus_engine.sports.identity import ProviderEntityReference
    import sqlite3

    store = ProviderEntityCandidateStore()
    reference = ProviderEntityReference("api-football", "football", "participant", "1001", "api-football-v3")
    try:
        args = dict(
            display_name="Home", source_fixture_id="api-football:12345",
            evidence_reference="api-football:fixture:12345", observed_at_utc=NOW,
        )
        assert store.record(reference, **args)["status"] == "candidate_recorded"
        assert store.record(reference, **args)["status"] == "existing_candidate_reused"
        assert store.candidate_count() == 1
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            store._db.execute("DELETE FROM provider_entity_candidates")
    finally:
        store.close()


def test_fixture_importer_reports_unresolved_identity_coverage():
    from omegaplus_engine.data.api_football import import_fixture_observations
    from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
    from omegaplus_engine.data.entity_mapping_store import EntityMappingStore

    class Client:
        def fetch_fixtures(self, date, *, timezone_name):
            return [payload("NS")]

    fixture_store = CanonicalFixtureStore()
    candidate_store = ProviderEntityCandidateStore()
    mapping_store = EntityMappingStore()
    try:
        result = import_fixture_observations(
            Client(), fixture_store, "2026-12-18", clock=lambda: NOW,
            authorization=rights_authorization(), entity_candidate_store=candidate_store,
            entity_mapping_store=mapping_store,
        )
        assert result["identity_resolution_evaluated"] is True
        assert result["identity_fixtures_fully_resolved"] == 0
        assert result["identity_fixtures_unresolved"] == 1
        assert result["ingestion_run"]["report"]["identity_fixtures_unresolved"] == 1
        # Raw provider observations remain available; unresolved identity does
        # not destroy or silently canonicalize the source record.
        assert fixture_store.observation_count() == 1
    finally:
        fixture_store.close()
        candidate_store.close()
        mapping_store.close()


def test_fixture_importer_requires_candidate_store_for_identity_resolution():
    from omegaplus_engine.data.api_football import import_fixture_observations
    from omegaplus_engine.data.entity_mapping_store import EntityMappingStore

    class Client:
        def fetch_fixtures(self, date, *, timezone_name):
            return [payload("NS")]

    store = CanonicalFixtureStore()
    mappings = EntityMappingStore()
    try:
        with pytest.raises(ValueError, match="candidate store is required"):
            import_fixture_observations(
                Client(), store, "2026-12-18", authorization=rights_authorization(),
                entity_mapping_store=mappings,
            )
    finally:
        store.close()
        mappings.close()


def test_fixture_importer_reports_fully_verified_identity_coverage():
    from omegaplus_engine.data.api_football import import_fixture_observations
    from omegaplus_engine.data.api_football_identity import record_api_football_fixture_candidates
    from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
    from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
    from omegaplus_engine.data.provider_entity_review import approve_provider_entity_candidate

    class Client:
        def fetch_fixtures(self, date, *, timezone_name):
            return [payload("NS")]

    fixture = payload("NS")
    fixture_store = CanonicalFixtureStore()
    candidate_store = ProviderEntityCandidateStore()
    mapping_store = EntityMappingStore()
    try:
        record_api_football_fixture_candidates(
            fixture, candidate_store, observed_at_utc=NOW
        )
        rows = candidate_store.candidates_for_scope(
            provider_id="api-football", sport_id="football",
            provider_namespace="api-football-v3",
        )
        canonical_ids = {
            ("competition", "999"): "test-league",
            ("participant", "1001"): "test-home",
            ("participant", "1002"): "test-away",
        }
        for row in rows:
            approve_provider_entity_candidate(
                candidate_store, mapping_store, row["candidate_id"],
                canonical_id=canonical_ids[(row["entity_type"], row["external_id"])],
                reviewer_id="reviewer-test", reviewed_at_utc=NOW,
                review_evidence_reference="review-evidence:test-fixture",
            )

        result = import_fixture_observations(
            Client(), fixture_store, "2026-12-18", clock=lambda: NOW,
            authorization=rights_authorization(), entity_candidate_store=candidate_store,
            entity_mapping_store=mapping_store,
        )
        assert result["provider_entity_candidates_new"] == 0
        assert result["provider_entity_candidates_reused"] == 3
        assert result["identity_resolution_evaluated"] is True
        assert result["identity_fixtures_fully_resolved"] == 1
        assert result["identity_fixtures_unresolved"] == 0
    finally:
        fixture_store.close()
        candidate_store.close()
        mapping_store.close()

def test_fixture_store_rejects_missing_sport_for_new_observations():
    from dataclasses import replace

    record = replace(fixture_to_record(payload(), retrieved_at_utc=NOW), sport_id=None)
    store = CanonicalFixtureStore()
    try:
        with pytest.raises(ValueError, match="sport_id is required"):
            store.record_observation(record)
        assert store.observation_count() == 0
    finally:
        store.close()


def test_fixture_quality_groups_provider_ids_by_sport():
    from omegaplus_engine.data.fixture_quality import audit_fixture_observations

    base = fixture_to_record(payload("NS"), retrieved_at_utc=NOW)
    football = CanonicalFixtureStore()
    try:
        first = football.record_observation(base)
        # Same provider fixture ID is allowed in a different sport namespace.
        other = FixtureRecord(
            fixture_id=base.fixture_id,
            kickoff_utc=base.kickoff_utc + timedelta(hours=3),
            competition="Basketball League",
            home_team="Club A",
            away_team="Club B",
            status="NS",
            source="basketball-provider",
            retrieved_at_utc=NOW,
            sport_id="basketball",
        )
        football.record_observation(other)
        report = football.quality_report()
        assert report["observations_audited"] == 2
        assert report["fixture_ids_observed"] == 2
        assert report["status"] == "clean"
        assert not any(f["code"] in {"kickoff_time_conflict", "fixture_identity_field_conflict"} for f in report["findings"])
        index_names = {
            row[1] for row in football._db.execute("PRAGMA index_list(fixture_observations)")
        }
        assert "idx_fixture_observations_sport_fixture" in index_names
    finally:
        football.close()


def test_fixture_quality_keeps_unresolved_legacy_namespace_separate():
    from omegaplus_engine.data.fixture_quality import audit_fixture_observations

    base = fixture_to_record(payload("NS"), retrieved_at_utc=NOW)
    row = {
        "fixture_id": base.fixture_id,
        "kickoff_utc": base.kickoff_utc.isoformat().replace("+00:00", "Z"),
        "competition": base.competition,
        "home_team": base.home_team,
        "away_team": base.away_team,
        "status": base.status,
        "source": base.source,
        "retrieved_at_utc": base.retrieved_at_utc.isoformat().replace("+00:00", "Z"),
        "fingerprint": "legacy-fingerprint",
        "sport_id": None,
    }
    scoped = dict(row, sport_id="football", fingerprint="scoped-fingerprint", competition="Other Competition")
    report = audit_fixture_observations([row, scoped])
    assert report["fixture_ids_observed"] == 2
    assert report["status"] == "clean"
