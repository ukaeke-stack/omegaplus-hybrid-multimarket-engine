from omegaplus_engine.data.fixture_quality import audit_fixture_observations


def row(**changes):
    value = {
        "fixture_id": "api-football:123",
        "kickoff_utc": "2026-12-18T17:30:00Z",
        "competition": "NPFL",
        "home_team": "Home",
        "away_team": "Away",
        "status": "NS",
        "source": "api-football",
        "retrieved_at_utc": "2026-12-18T10:00:00Z",
        "fingerprint": "sha256:one",
    }
    value.update(changes)
    return value


def test_clean_observation_is_reported_without_mutation():
    source = row()
    report = audit_fixture_observations([source])
    assert report["status"] == "clean"
    assert report["observations_audited"] == 1
    assert report["mutations_performed"] == 0
    assert source["status"] == "NS"


def test_duplicate_fingerprint_is_flagged():
    report = audit_fixture_observations([row(), row()])
    assert "duplicate_observation_fingerprint" in {
        finding["code"] for finding in report["findings"]
    }


def test_large_kickoff_correction_is_flagged_but_small_change_is_allowed():
    small = row(fingerprint="sha256:two", kickoff_utc="2026-12-18T17:34:00Z")
    assert audit_fixture_observations([row(), small])["status"] == "clean"

    large = row(fingerprint="sha256:three", kickoff_utc="2026-12-18T19:00:00Z")
    report = audit_fixture_observations([row(), large])
    finding = next(item for item in report["findings"] if item["code"] == "kickoff_time_conflict")
    assert finding["fixture_id"] == "api-football:123"
    assert finding["spread_seconds"] == 5400


def test_missing_fields_and_naive_timestamps_are_flagged():
    incomplete = row()
    del incomplete["home_team"]
    naive = row(
        fixture_id="api-football:456",
        fingerprint="sha256:four",
        kickoff_utc="2026-12-18T17:30:00",
    )
    report = audit_fixture_observations([incomplete, naive])
    codes = {finding["code"] for finding in report["findings"]}
    assert "missing_required_fields" in codes
    assert "invalid_or_timezone_naive_timestamp" in codes


def test_started_or_finished_fixture_observation_before_kickoff_is_flagged():
    report = audit_fixture_observations([
        row(status="1H", retrieved_at_utc="2026-12-18T16:00:00Z")
    ])
    assert report["findings"][0]["code"] == "observation_precedes_started_fixture"


def test_tolerance_must_be_non_negative_integer():
    import pytest

    with pytest.raises(ValueError):
        audit_fixture_observations([], kickoff_tolerance_minutes=-1)
    with pytest.raises(ValueError):
        audit_fixture_observations([], kickoff_tolerance_minutes=True)



def test_identity_changes_under_same_provider_fixture_id_are_flagged():
    changed_home = row(
        fingerprint="sha256:identity-two",
        home_team="Different Home FC",
        retrieved_at_utc="2026-12-18T12:00:00Z",
    )
    changed_competition = row(
        fingerprint="sha256:identity-three",
        competition="Different League",
        retrieved_at_utc="2026-12-18T13:00:00Z",
    )
    report = audit_fixture_observations([row(), changed_home, changed_competition])
    conflicts = [
        finding for finding in report["findings"]
        if finding["code"] == "fixture_identity_field_conflict"
    ]
    assert {(item["field"], item["fixture_id"]) for item in conflicts} == {
        ("home_team", "api-football:123"),
        ("competition", "api-football:123"),
    }
    assert report["status"] == "review_required"
    assert report["mutations_performed"] == 0


def test_identity_comparison_normalizes_case_and_repeated_whitespace():
    revised = row(
        fingerprint="sha256:normalized-two",
        competition="  npfl  ",
        home_team=" HOME   ",
        away_team="Away",
        retrieved_at_utc="2026-12-18T11:00:00Z",
    )
    assert audit_fixture_observations([row(), revised])["status"] == "clean"
