import sqlite3

import pytest

from omegaplus_engine.data.fixture_store import FixtureStore


def fixture(**overrides):
    value = {
        "fixture_id": "canonical-001",
        "kickoff_utc": "2026-12-16T15:30:00Z",
        "status": "scheduled",
        "season": "2026/27",
        "competition": {"id": "league-1", "name": "Premier Division", "country": "Nigeria"},
        "home_team": {"id": "team-a", "name": "Alpha FC"},
        "away_team": {"id": "team-b", "name": "Beta FC"},
        "source": {
            "source_id": "official-feed",
            "provider": "Official federation feed",
            "record_id": "provider-match-1",
            "fingerprint": "sha256:fixture-v1",
            "retrieved_at_utc": "2026-12-16T11:30:00Z",
        },
        "verified": False,
    }
    value.update(overrides)
    return value


def test_store_appends_observations_and_identical_retry_is_idempotent(tmp_path):
    store = FixtureStore(tmp_path / "fixtures.sqlite")
    first = store.record_observations([fixture()])
    retry = store.record_observations([fixture()])
    assert first == retry
    assert store.summary() == {
        "observations": 1, "fixtures": 1, "verified_observations": 0,
        "unverified_observations": 1, "identity_conflict_groups": 0, "source_conflict_fixtures": 0,
    }
    store.close()


def test_store_requires_explicit_trust_for_verified_source():
    with pytest.raises(ValueError, match="not trusted"):
        FixtureStore(trusted_source_ids=()).record_observations([fixture(verified=True)])


def test_trusted_source_can_preserve_verified_flag():
    store = FixtureStore(trusted_source_ids={"official-feed"})
    store.record_observations([fixture(verified=True)])
    assert store.list_latest()[0]["verified"] is True
    store.close()


def test_completed_fixtures_require_both_nonnegative_scores():
    store = FixtureStore()
    with pytest.raises(ValueError, match="both full-time scores"):
        store.record_observations([fixture(status="completed")])
    with pytest.raises(ValueError, match="non-negative integer"):
        store.record_observations([fixture(status="completed", home_goals=-1, away_goals=0)])
    store.close()


def test_batch_is_atomic_when_one_record_is_invalid():
    store = FixtureStore()
    valid = fixture()
    invalid = fixture(fixture_id="bad", source={
        **fixture()["source"], "record_id": "provider-match-2",
        "retrieved_at_utc": "not-a-timestamp",
    })
    with pytest.raises(ValueError, match="timestamp"):
        store.record_observations([valid, invalid])
    assert store.summary()["observations"] == 0
    store.close()


def test_same_source_fingerprint_cannot_change_payload():
    store = FixtureStore()
    store.record_observations([fixture()])
    changed = fixture(status="postponed")
    with pytest.raises(ValueError, match="fingerprint collision"):
        store.record_observations([changed])
    assert len(store.get_history("canonical-001")) == 1
    store.close()


def test_changed_source_fingerprint_appends_history():
    store = FixtureStore()
    store.record_observations([fixture()])
    revised = fixture(
        status="postponed",
        source={**fixture()["source"], "fingerprint": "sha256:fixture-v2",
                "retrieved_at_utc": "2026-12-16T12:00:00Z"},
    )
    store.record_observations([revised])
    history = store.get_history("canonical-001")
    assert len(history) == 2
    assert [row["status"] for row in history] == ["scheduled", "postponed"]
    store.close()


def test_latest_filters_use_nigeria_calendar_date():
    store = FixtureStore()
    store.record_observations([fixture(kickoff_utc="2026-12-16T23:30:00Z")])
    assert store.list_latest(date_wat="2026-12-17")[0]["fixture_id"] == "canonical-001"
    assert store.list_latest(date_wat="2026-12-16") == []
    store.close()


def test_identity_conflicts_are_visible_and_excluded_by_default():
    store = FixtureStore()
    store.record_observations([
        fixture(),
        fixture(fixture_id="different-canonical-id",
                source={**fixture()["source"], "record_id": "provider-match-2"}),
    ])
    assert store.list_latest() == []
    rows = store.list_latest(include_identity_conflicts=True)
    assert len(rows) == 2
    assert all(row["identity_conflict"] for row in rows)
    assert store.summary()["identity_conflict_groups"] == 1
    store.close()


def test_observations_are_append_only():
    store = FixtureStore()
    store.record_observations([fixture()])
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._connection.execute("UPDATE fixture_observations SET payload_json = '{}'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._connection.execute("DELETE FROM fixture_observations")
    store.close()


def test_rejects_same_team_identity_and_unknown_status():
    store = FixtureStore()
    with pytest.raises(ValueError, match="different canonical IDs"):
        store.record_observations([fixture(away_team={"id": "team-a", "name": "Alpha FC"})])
    with pytest.raises(ValueError, match="unsupported fixture status"):
        store.record_observations([fixture(status="finished")])
    store.close()


def test_reschedule_removes_obsolete_identity_conflict_from_current_view():
    store = FixtureStore()
    store.record_observations([
        fixture(),
        fixture(fixture_id="different-canonical-id",
                source={**fixture()["source"], "record_id": "provider-match-2"}),
    ])
    assert store.summary()["identity_conflict_groups"] == 1
    moved = fixture(
        fixture_id="different-canonical-id",
        kickoff_utc="2026-12-16T18:30:00Z",
        source={**fixture()["source"], "record_id": "provider-match-2",
                "fingerprint": "sha256:rescheduled",
                "retrieved_at_utc": "2026-12-16T12:30:00Z"},
    )
    store.record_observations([moved])
    assert store.summary()["identity_conflict_groups"] == 0
    assert len(store.list_latest()) == 2
    store.close()


def test_duplicate_source_observation_in_batch_is_rejected():
    store = FixtureStore()
    with pytest.raises(ValueError, match="duplicate source observation"):
        store.record_observations([fixture(), fixture()])
    assert store.summary()["observations"] == 0
    store.close()


def test_list_latest_rejects_noncanonical_date_format():
    store = FixtureStore()
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        store.list_latest(date_wat="20261216")
    store.close()


def test_same_fingerprint_retrieved_again_is_a_new_observation():
    store = FixtureStore()
    store.record_observations([fixture()])
    polled_again = fixture(source={
        **fixture()["source"], "retrieved_at_utc": "2026-12-16T12:00:00Z"
    })
    store.record_observations([polled_again])
    assert len(store.get_history("canonical-001")) == 2
    assert len(store.list_latest()) == 1
    store.close()


def test_same_source_record_cannot_keep_old_canonical_mapping_as_current():
    store = FixtureStore()
    store.record_observations([fixture()])
    remapped = fixture(
        fixture_id="canonical-remapped",
        source={**fixture()["source"], "fingerprint": "sha256:remapped",
                "retrieved_at_utc": "2026-12-16T12:00:00Z"},
    )
    store.record_observations([remapped])
    latest = store.list_latest()
    assert len(latest) == 1
    assert latest[0]["fixture_id"] == "canonical-remapped"
    assert len(store.get_history("canonical-001")) == 1
    store.close()


def test_cross_source_disagreement_is_flagged_and_hidden_by_default():
    store = FixtureStore()
    first = fixture()
    second = fixture(source={
        **fixture()["source"],
        "source_id": "licensed-feed",
        "provider": "Licensed Provider",
        "record_id": "licensed-match-1",
    }, status="live")
    store.record_observations([first, second])
    assert store.list_latest() == []
    diagnostic = store.list_latest(include_source_conflicts=True)
    assert len(diagnostic) == 2
    assert all(row["source_conflict"] for row in diagnostic)
    assert store.summary()["source_conflict_fixtures"] == 1
    store.close()


def test_matching_cross_source_observations_are_not_a_conflict():
    store = FixtureStore()
    first = fixture()
    second = fixture(source={
        **fixture()["source"],
        "source_id": "licensed-feed",
        "provider": "Licensed Provider",
        "record_id": "licensed-match-1",
    })
    store.record_observations([first, second])
    assert len(store.list_latest()) == 2
    assert all(not row["source_conflict"] for row in store.list_latest())
    store.close()
