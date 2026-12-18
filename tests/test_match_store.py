from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import CanonicalMatchStore


def record(**overrides):
    values = {
        "match_id": "provider-42",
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
