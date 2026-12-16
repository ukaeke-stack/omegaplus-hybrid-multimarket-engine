from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.observation_store import MatchObservationStore


def test_fixture_and_result_corrections_are_appended_not_overwritten(tmp_path):
    first_seen = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    corrected_seen = first_seen + timedelta(minutes=5)
    with MatchObservationStore(tmp_path / "observations.sqlite") as store:
        first = store.append(
            source_id="approved-source",
            entity_type="result",
            external_match_id="provider-match-77",
            observed_at_utc=first_seen,
            idempotency_key="result:77:v1",
            payload={"home_goals": 1, "away_goals": 0, "status": "finished"},
        )
        correction = store.append(
            source_id="approved-source",
            entity_type="result",
            external_match_id="provider-match-77",
            observed_at_utc=corrected_seen,
            idempotency_key="result:77:v2",
            payload={"home_goals": 1, "away_goals": 1, "status": "finished"},
        )

        history = store.history("approved-source", "result", "provider-match-77")
        latest = store.latest("approved-source", "result", "provider-match-77")
        assert len(history) == 2
        assert history[0].observation_id == first.observation_id
        assert history[1].observation_id == correction.observation_id
        assert latest.payload["away_goals"] == 1
        assert first.payload["away_goals"] == 0


def test_observation_append_is_idempotent_and_rejects_key_reuse(tmp_path):
    observed = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    kwargs = dict(
        source_id="feed-a",
        entity_type="fixture",
        external_match_id="m-1",
        observed_at_utc=observed,
        idempotency_key="fixture:m-1:batch-1",
        payload={"home": "A", "away": "B"},
    )
    with MatchObservationStore(tmp_path / "observations.sqlite") as store:
        first = store.append(**kwargs)
        repeated = store.append(**kwargs)
        assert first.observation_id == repeated.observation_id
        assert len(store.history("feed-a", "fixture", "m-1")) == 1

        with pytest.raises(ValueError, match="different observation"):
            store.append(**{**kwargs, "payload": {"home": "A", "away": "C"}})


def test_observation_log_rejects_mutation(tmp_path):
    path = tmp_path / "observations.sqlite"
    with MatchObservationStore(path) as store:
        observation = store.append(
            source_id="feed-a",
            entity_type="fixture",
            external_match_id="m-2",
            observed_at_utc=datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),
            idempotency_key="fixture:m-2:1",
            payload={"kickoff": "2026-12-16T10:00:00Z"},
        )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._db.execute(
                "UPDATE match_observations SET payload_json = '{}' WHERE observation_id = ?",
                (observation.observation_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._db.execute(
                "DELETE FROM match_observations WHERE observation_id = ?",
                (observation.observation_id,),
            )


def test_observation_requires_timezone_and_json_object(tmp_path):
    with MatchObservationStore(tmp_path / "observations.sqlite") as store:
        args = dict(
            source_id="feed-a",
            entity_type="fixture",
            external_match_id="m-3",
            idempotency_key="fixture:m-3:1",
            payload={"home": "A"},
        )
        with pytest.raises(ValueError, match="timezone-aware"):
            store.append(**args, observed_at_utc=datetime(2026, 12, 16, 10, 0))
        with pytest.raises(ValueError, match="JSON object"):
            store.append(
                **{**args, "payload": ["not", "an", "object"]},
                observed_at_utc=datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),
            )
