from datetime import date, datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.results_page_store import ResultsPageStore
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.fixture_statistics_cli import _completed_fixture_ids


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def observation(home_goals=2, away_goals=1, retrieved="2026-12-19T12:00:00+00:00"):
    return {
        "fixture_id": "fixture-1",
        "kickoff_utc": "2026-12-19T10:00:00+00:00",
        "competition": "Example League",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "home_goals": home_goals,
        "away_goals": away_goals,
        "source": "api-football",
        "retrieved_at_utc": retrieved,
    }


def setup_store(tmp_path):
    store = ResultsPageStore(tmp_path / "results.sqlite", lease_seconds=30)
    store.initialize_cursor(start_date="2026-12-19", end_date="2026-12-19", now=NOW)
    lease = store.claim_lease(now=NOW)
    assert lease is not None
    return store, lease


def commit(store, lease, *, payload=None, score=(2, 1), now=NOW, before_cursor_update=None):
    token, generation = lease
    item = observation(*score, retrieved=now.isoformat())
    stable_payload = payload if payload is not None else {
        "fixtures": [{key: value for key, value in item.items()
                      if key != "retrieved_at_utc"}]
    }
    return store.commit_page(
        requested_date="2026-12-19",
        page=1,
        pages_total=1,
        normalized_payload=stable_payload,
        observations=[item],
        token=token,
        generation=generation,
        now=now,
        before_cursor_update=before_cursor_update,
    )


def test_identical_page_replay_is_idempotent(tmp_path):
    store, lease = setup_store(tmp_path)
    first = commit(store, lease)
    replay = commit(store, lease, now=NOW + timedelta(seconds=1))

    assert first["status"] == "committed"
    assert first["newly_recorded"] == 1
    canonical = CanonicalMatchStore(store.path)
    assert canonical.observation_count() == 1
    assert canonical.all_observations()[0]["match_id"] == "fixture-1"
    canonical.close()
    assert replay["status"] == "replayed"
    assert replay["replayed"] == 1
    assert store.cursor()["completed"] == 1


def test_crash_before_cursor_update_rolls_back_receipt_and_observations(tmp_path):
    store, lease = setup_store(tmp_path)

    def crash():
        raise RuntimeError("injected crash before cursor update")

    with pytest.raises(RuntimeError, match="injected crash"):
        commit(store, lease, before_cursor_update=crash)

    assert store.cursor()["current_page"] == 1
    import sqlite3
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT COUNT(*) FROM results_page_receipts").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM results_page_observations").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM match_observations").fetchone()[0] == 0

    result = commit(store, lease)
    assert result["status"] == "committed"


def test_changed_later_page_payload_is_retained_as_correction(tmp_path):
    store, lease = setup_store(tmp_path)
    first = commit(store, lease, payload={"version": 1}, score=(2, 1))
    correction = commit(
        store, lease, payload={"version": 2}, score=(3, 1),
        now=NOW + timedelta(seconds=1),
    )

    assert first["status"] == "committed"
    assert correction["status"] == "corrected"
    assert correction["corrected"] == 1
    import sqlite3
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT COUNT(*) FROM results_page_receipts").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM results_page_observations").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM match_observations").fetchone()[0] == 2
    canonical = CanonicalMatchStore(store.path)
    assert [row["home_goals"] for row in canonical.all_observations()] == [2, 3]
    canonical.close()


def test_stale_lease_generation_cannot_commit(tmp_path):
    store, old_lease = setup_store(tmp_path)
    new_lease = store.claim_lease(now=NOW + timedelta(seconds=31))
    assert new_lease is not None
    assert new_lease[1] > old_lease[1]

    with pytest.raises(RuntimeError, match="stale or expired"):
        commit(store, old_lease, now=NOW + timedelta(seconds=32))

    result = commit(store, new_lease, now=NOW + timedelta(seconds=32))
    assert result["status"] == "committed"


def test_retrieval_timestamp_does_not_change_page_identity(tmp_path):
    store, lease = setup_store(tmp_path)
    payload = {"provider_page": [{"fixture_id": "fixture-1", "score": "2-1"}]}
    first = commit(store, lease, payload=payload, now=NOW)
    replay = commit(
        store, lease, payload=payload, now=NOW + timedelta(seconds=5)
    )

    assert first["status"] == "committed"
    assert replay["status"] == "replayed"


def test_same_result_under_new_page_receipt_is_not_duplicated(tmp_path):
    store, lease = setup_store(tmp_path)
    first = commit(store, lease, payload={"provider_revision": 1}, score=(2, 1))
    repeated_content = commit(
        store, lease, payload={"provider_revision": 2}, score=(2, 1),
        now=NOW + timedelta(seconds=1),
    )

    assert first["status"] == "committed"
    assert repeated_content["status"] == "corrected"
    assert repeated_content["newly_recorded"] == 0
    assert repeated_content["corrected"] == 0
    import sqlite3
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT COUNT(*) FROM results_page_receipts").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM results_page_observations").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM match_observations").fetchone()[0] == 1


def test_invalid_later_observation_rolls_back_earlier_fixture_insert(tmp_path):
    store, lease = setup_store(tmp_path)
    token, generation = lease
    first = observation()
    invalid = observation(home_goals=4)
    invalid.pop("source")
    with pytest.raises(ValueError, match="missing required fields"):
        store.commit_page(
            requested_date="2026-12-19",
            page=1,
            pages_total=1,
            normalized_payload={"fixtures": [first, invalid]},
            observations=[first, invalid],
            token=token,
            generation=generation,
            now=NOW,
        )

    assert store.cursor()["current_page"] == 1
    import sqlite3
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT COUNT(*) FROM results_page_receipts").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM results_page_observations").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM results_page_events").fetchone()[0] == 0


def test_expired_lease_cannot_commit_page(tmp_path):
    store, lease = setup_store(tmp_path)
    with pytest.raises(RuntimeError, match="stale or expired"):
        commit(store, lease, now=NOW + timedelta(seconds=31))

    assert store.cursor()["current_page"] == 1


def test_cursor_rejects_reinitialization_with_different_start_date(tmp_path):
    store, _ = setup_store(tmp_path)
    with pytest.raises(RuntimeError, match="start date conflicts"):
        store.initialize_cursor(
            start_date="2026-12-18", end_date="2026-12-20",
            now=NOW + timedelta(seconds=1),
        )


def test_cursor_extends_end_date_and_reopens_completed_backfill(tmp_path):
    store, lease = setup_store(tmp_path)
    committed = commit(store, lease)
    assert committed["status"] == "committed"
    assert store.cursor()["completed"] == 1

    store.initialize_cursor(
        start_date="2026-12-19", end_date="2026-12-20",
        now=NOW + timedelta(days=1),
    )
    cursor = store.cursor()
    assert cursor["end_date"] == "2026-12-20"
    assert cursor["completed"] == 0


@pytest.mark.parametrize("field,value", [
    ("home_goals", True),
    ("away_goals", "3"),
    ("home_goals", -1),
    ("fixture_id", "  "),
    ("kickoff_utc", "2026-12-19T10:00:00"),
    ("retrieved_at_utc", "not-a-timestamp"),
    ("retrieved_at_utc", "2026-12-19T09:59:59+00:00"),
])
def test_invalid_observation_values_are_rejected_without_partial_commit(tmp_path, field, value):
    store, lease = setup_store(tmp_path)
    item = observation()
    item[field] = value
    token, generation = lease

    with pytest.raises(ValueError):
        store.commit_page(
            requested_date="2026-12-19",
            page=1,
            pages_total=1,
            normalized_payload={"fixtures": [item]},
            observations=[item],
            token=token,
            generation=generation,
            now=NOW,
        )

    assert store.cursor()["current_page"] == 1
    import sqlite3
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT COUNT(*) FROM results_page_receipts").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM results_page_observations").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM match_observations").fetchone()[0] == 0


def test_statistics_candidate_reader_sees_new_canonical_page_results(tmp_path):
    store, lease = setup_store(tmp_path)
    item = observation()
    item["fixture_id"] = "api-football:123456"
    token, generation = lease
    result = store.commit_page(
        requested_date="2026-12-19",
        page=1,
        pages_total=1,
        normalized_payload={"fixtures": [{"fixture_id": "123456", "score": "2-1"}]},
        observations=[item],
        token=token,
        generation=generation,
        now=NOW,
    )
    assert result["status"] == "committed"

    canonical = CanonicalMatchStore(store.path)
    rows = canonical.all_observations()
    fixture_ids, invalid_ids = _completed_fixture_ids(
        rows,
        requested_date=date.fromisoformat("2026-12-19"),
        timezone_name="Africa/Lagos",
    )
    assert fixture_ids == [123456]
    assert invalid_ids == 0
    canonical.close()



def test_released_page_lease_can_be_reclaimed_with_new_generation(tmp_path):
    store, first_lease = setup_store(tmp_path)
    token, generation = first_lease
    store.release_lease(token=token, generation=generation, now=NOW)
    second_lease = store.claim_lease(now=NOW + timedelta(seconds=1))
    assert second_lease is not None
    assert second_lease[1] > generation


def test_stale_generation_cannot_release_newer_page_lease(tmp_path):
    store, old_lease = setup_store(tmp_path)
    new_lease = store.claim_lease(now=NOW + timedelta(seconds=31))
    assert new_lease is not None
    with pytest.raises(RuntimeError, match="stale or expired"):
        store.release_lease(
            token=old_lease[0], generation=old_lease[1],
            now=NOW + timedelta(seconds=32),
        )
