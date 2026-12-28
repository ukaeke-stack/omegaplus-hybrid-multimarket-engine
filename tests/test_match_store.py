from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.provider_authorization import ProviderAuthorization


def record(**overrides):
    values = {
        "match_id": "provider-42",
        "sport_id": "football",
        "kickoff_utc": datetime(2026, 12, 18, 15, tzinfo=timezone.utc),
        "competition": "Example League",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "home_goals": 2,
        "away_goals": 1,
        "source": "api-football",
        "retrieved_at_utc": datetime(2026, 12, 18, 18, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return MatchRecord(**values)


def test_records_and_reads_match_observation():
    store = CanonicalMatchStore()
    try:
        result = store.record_observation(record())
        rows = store.observations_for_match("provider-42")
        assert result["status"] == "observation_recorded"
        assert len(rows) == 1
        assert rows[0]["home_goals"] == 2
        assert rows[0]["source"] == "api-football"
        assert rows[0]["sport_id"] == "football"
        assert rows[0]["kickoff_utc"] == "2026-12-18T15:00:00Z"
    finally:
        store.close()


def test_identical_observation_is_idempotent():
    store = CanonicalMatchStore()
    try:
        first = store.record_observation(record())
        second = store.record_observation(record())
        assert first["observation_fingerprint"] == second["observation_fingerprint"]
        assert second["status"] == "existing_observation_reused"
        assert store.observation_count() == 1
    finally:
        store.close()


def test_provider_correction_is_appended_not_overwritten():
    store = CanonicalMatchStore()
    try:
        store.record_observation(record())
        corrected = store.record_observation(
            record(home_goals=3, retrieved_at_utc=datetime(2026, 12, 18, 19, tzinfo=timezone.utc))
        )
        rows = store.observations_for_match("provider-42")
        assert corrected["status"] == "observation_recorded"
        assert [row["home_goals"] for row in rows] == [2, 3]
        assert store.observation_count() == 2
    finally:
        store.close()


def test_rejects_naive_timestamps():
    store = CanonicalMatchStore()
    try:
        with pytest.raises(ValueError, match="timezone-aware"):
            store.record_observation(
                record(kickoff_utc=datetime(2026, 12, 18, 15))
            )
    finally:
        store.close()


def test_rejects_retrieval_before_kickoff():
    store = CanonicalMatchStore()
    try:
        with pytest.raises(ValueError, match="cannot precede"):
            store.record_observation(
                record(retrieved_at_utc=datetime(2026, 12, 18, 14, tzinfo=timezone.utc))
            )
    finally:
        store.close()


def test_observations_cannot_be_updated_or_deleted():
    store = CanonicalMatchStore()
    try:
        store.record_observation(record())
        with pytest.raises(Exception, match="append-only"):
            store._connection.execute("DELETE FROM match_observations")
    finally:
        store.close()


def test_persistent_store_survives_reopen(tmp_path):
    path = tmp_path / "matches.sqlite"
    first = CanonicalMatchStore(path)
    first.record_observation(record())
    first.close()

    second = CanonicalMatchStore(path)
    try:
        assert second.observation_count() == 1
    finally:
        second.close()


def test_authorized_observation_persists_provider_rights_provenance():
    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="approval-1",
        rights_review_reference="review-1", terms_version="terms-v1",
        effective_from_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"Example League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1", reviewed_at_utc=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )
    store = CanonicalMatchStore()
    try:
        result = store.record_observation(
            record(), authorization=authorization,
            authorized_at_utc=datetime(2026, 12, 19, tzinfo=timezone.utc),
        )
        row = store.observations_for_match("provider-42")[0]
        assert result["status"] == "observation_recorded"
        assert row["approval_reference"] == "approval-1"
        assert row["rights_review_reference"] == "review-1"
        assert row["authorization_valid_from_utc"] == "2026-12-01T00:00:00Z"
        assert row["terms_version"] == "terms-v1"
        assert row["reviewer_id"] == "reviewer-1"
        assert row["reviewed_at_utc"] == "2026-11-30T00:00:00Z"
        assert row["authorization_fingerprint"] == authorization.authorization_fingerprint
        assert row["approved_competitions_json"] == '["Example League"]'
        assert row["permitted_purposes_json"] == '["collection","retention"]'
        from omegaplus_engine.data.authorization_provenance_audit import audit_authorization_provenance
        assert audit_authorization_provenance(store.all_observations())["authorized_valid"] == 1
    finally:
        store.close()


def test_authorized_observation_rejects_out_of_scope_competition():
    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="approval-1",
        rights_review_reference="review-1", terms_version="terms-v1",
        effective_from_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"Other League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1", reviewed_at_utc=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )
    store = CanonicalMatchStore()
    try:
        with pytest.raises(PermissionError, match="outside the approved rights scope"):
            store.record_observation(
                record(), authorization=authorization,
                authorized_at_utc=datetime(2026, 12, 19, tzinfo=timezone.utc),
            )
        assert store.observation_count() == 0
    finally:
        store.close()

def test_legacy_database_migration_preserves_observations_without_inventing_rights(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-matches.sqlite"
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE match_observations (
        observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id TEXT NOT NULL, kickoff_utc TEXT NOT NULL, competition TEXT NOT NULL,
        home_team TEXT NOT NULL, away_team TEXT NOT NULL,
        home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
        source TEXT NOT NULL, retrieved_at_utc TEXT NOT NULL,
        observation_fingerprint TEXT NOT NULL UNIQUE,
        approval_reference TEXT, rights_review_reference TEXT,
        authorization_valid_from_utc TEXT, authorization_valid_until_utc TEXT,
        inserted_at_utc TEXT NOT NULL DEFAULT '2026-12-01T00:00:00Z'
    )""")
    db.execute("""INSERT INTO match_observations
        (match_id,kickoff_utc,competition,home_team,away_team,home_goals,away_goals,
         source,retrieved_at_utc,observation_fingerprint)
        VALUES ('legacy-1','2026-12-01T10:00:00Z','League','A','B',1,0,
                'api-football','2026-12-01T11:00:00Z','legacy-fingerprint')""")
    db.commit()
    db.close()

    store = CanonicalMatchStore(path)
    try:
        row = store.observations_for_match("legacy-1")[0]
        assert row["home_goals"] == 1
        assert row["sport_id"] is None
        for field in ("terms_version", "reviewer_id", "reviewed_at_utc", "authorization_fingerprint", "approved_competitions_json", "permitted_purposes_json"):
            assert row[field] is None
    finally:
        store.close()


def test_all_observations_exposes_complete_authorization_provenance():
    authorization = ProviderAuthorization(
        source_name="api-football", approval_reference="approval-1",
        rights_review_reference="review-1", terms_version="terms-v1",
        effective_from_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"Example League"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1",
        reviewed_at_utc=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )
    store = CanonicalMatchStore()
    try:
        store.record_observation(
            record(), authorization=authorization,
            authorized_at_utc=datetime(2026, 12, 19, tzinfo=timezone.utc),
        )
        row = store.all_observations()[0]
        assert row["terms_version"] == "terms-v1"
        assert row["reviewer_id"] == "reviewer-1"
        assert row["reviewed_at_utc"] == "2026-11-30T00:00:00Z"
        assert row["authorization_fingerprint"] == authorization.authorization_fingerprint
    finally:
        store.close()


def test_legacy_migration_preserves_idempotent_fingerprint_reuse(tmp_path):
    import sqlite3
    from omegaplus_engine.data.match_store import _fingerprint, _payload

    path = tmp_path / "legacy-idempotent.sqlite"
    original = record(sport_id=None)
    payload = _payload(original)
    legacy_fingerprint = _fingerprint(payload)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE match_observations (
        observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id TEXT NOT NULL, kickoff_utc TEXT NOT NULL, competition TEXT NOT NULL,
        home_team TEXT NOT NULL, away_team TEXT NOT NULL,
        home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
        source TEXT NOT NULL, retrieved_at_utc TEXT NOT NULL,
        observation_fingerprint TEXT NOT NULL UNIQUE,
        approval_reference TEXT, rights_review_reference TEXT,
        authorization_valid_from_utc TEXT, authorization_valid_until_utc TEXT,
        inserted_at_utc TEXT NOT NULL DEFAULT '2026-12-01T00:00:00Z'
    )""")
    db.execute("""INSERT INTO match_observations
        (match_id,kickoff_utc,competition,home_team,away_team,home_goals,away_goals,
         source,retrieved_at_utc,observation_fingerprint)
        VALUES (?,?,?,?,?,?,?,?,?,?)""", (
        payload["match_id"], payload["kickoff_utc"], payload["competition"],
        payload["home_team"], payload["away_team"], payload["home_goals"],
        payload["away_goals"], payload["source"], payload["retrieved_at_utc"],
        legacy_fingerprint,
    ))
    db.commit()
    db.close()

    store = CanonicalMatchStore(path)
    try:
        result = store.record_observation(original)
        assert result["status"] == "existing_observation_reused"
        assert result["observation_fingerprint"] == legacy_fingerprint
        assert store.observation_count() == 1
        row = store.all_observations()[0]
        assert row["authorization_fingerprint"] is None
    finally:
        store.close()



def test_new_observations_require_registered_sport_scope():
    store = CanonicalMatchStore()
    try:
        with pytest.raises(ValueError, match="sport_id is required"):
            store.record_observation(record(sport_id=None))
        with pytest.raises(ValueError, match="unknown sport_id"):
            store.record_observation(record(sport_id="rugby_union"))
        assert store.observation_count() == 0
    finally:
        store.close()


def test_provider_match_ids_are_isolated_by_sport_scope():
    store = CanonicalMatchStore()
    try:
        store.record_observation(record(sport_id="football"))
        store.record_observation(record(
            sport_id="basketball", competition="Example Basketball League",
            home_team="Home Hoops", away_team="Away Hoops",
        ))
        assert store.observation_count() == 2
        assert len(store.observations_for_match("provider-42", sport_id="football")) == 1
        assert len(store.observations_for_match("provider-42", sport_id="basketball")) == 1
        assert {row["sport_id"] for row in store.all_observations()} == {
            "football", "basketball"
        }
    finally:
        store.close()


def test_legacy_unscoped_rows_are_readable_but_not_reclassified(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-unscoped.sqlite"
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE match_observations (
        observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id TEXT NOT NULL, kickoff_utc TEXT NOT NULL, competition TEXT NOT NULL,
        home_team TEXT NOT NULL, away_team TEXT NOT NULL,
        home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
        source TEXT NOT NULL, retrieved_at_utc TEXT NOT NULL,
        observation_fingerprint TEXT NOT NULL UNIQUE,
        inserted_at_utc TEXT NOT NULL DEFAULT '2026-12-01T00:00:00Z'
    )""")
    db.execute("""INSERT INTO match_observations
        (match_id,kickoff_utc,competition,home_team,away_team,home_goals,away_goals,
         source,retrieved_at_utc,observation_fingerprint)
        VALUES ('legacy-42','2026-12-01T10:00:00Z','League','A','B',1,0,
                'legacy-source','2026-12-01T11:00:00Z','legacy-fingerprint')""")
    db.commit()
    db.close()

    store = CanonicalMatchStore(path)
    try:
        rows = store.observations_for_match("legacy-42")
        assert len(rows) == 1
        assert rows[0]["sport_id"] is None
        with pytest.raises(ValueError, match="sport_id is required"):
            store.record_observation(record(match_id="new-unscoped", sport_id=None))
    finally:
        store.close()
