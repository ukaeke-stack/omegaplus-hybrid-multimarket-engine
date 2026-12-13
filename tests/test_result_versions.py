from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.result_versions import (
    ResultVersion,
    result_as_of,
    validate_result_ledger,
)

T0 = datetime(2025, 1, 1, 18, tzinfo=timezone.utc)


def version(*, goals=(1, 0), status="final", recorded=T0, supersedes=None, source="provider-a"):
    return ResultVersion(
        match_id="match-1",
        source=source,
        source_result_id="provider-match-1",
        status=status,
        home_goals=goals[0] if goals else None,
        away_goals=goals[1] if goals else None,
        recorded_at_utc=recorded,
        source_updated_at_utc=recorded + timedelta(days=30),
        source_url="https://example.test/result",
        licence="CC0",
        supersedes_version_id=supersedes,
    )


def test_revision_id_is_deterministic_and_changes_for_a_new_revision():
    first = version()
    same = version()
    corrected = version(goals=(2, 0), recorded=T0 + timedelta(hours=1),
                        supersedes=first.version_id)
    assert first.version_id == same.version_id
    assert first.version_id != corrected.version_id


def test_as_of_uses_engine_recorded_time_not_provider_claimed_update_time():
    first = version()
    correction = version(goals=(2, 0), recorded=T0 + timedelta(hours=2),
                         supersedes=first.version_id)
    assert result_as_of([first, correction], match_id="match-1", source="provider-a",
                        as_of_utc=T0 + timedelta(hours=1)) == first
    assert result_as_of([first, correction], match_id="match-1", source="provider-a",
                        as_of_utc=T0 + timedelta(hours=3)) == correction


def test_as_of_returns_none_before_first_observation():
    assert result_as_of([version()], match_id="match-1", source="provider-a",
                        as_of_utc=T0 - timedelta(seconds=1)) is None


def test_provider_streams_are_not_silently_mixed():
    row = version()
    assert result_as_of([row], match_id="match-1", source="provider-b",
                        as_of_utc=T0 + timedelta(days=1)) is None


def test_ledger_rejects_missing_or_cross_source_superseded_version():
    first = version()
    missing = version(goals=(2, 0), recorded=T0 + timedelta(hours=1),
                      supersedes="not-in-ledger")
    with pytest.raises(ValueError, match="does not exist"):
        validate_result_ledger([first, missing])

    other_source = version(source="provider-b")
    correction = version(goals=(2, 0), recorded=T0 + timedelta(hours=1),
                         supersedes=other_source.version_id)
    with pytest.raises(ValueError, match="same match and source"):
        validate_result_ledger([other_source, correction])


def test_void_result_has_no_score():
    void = version(goals=None, status="void")
    assert void.home_goals is None
    with pytest.raises(ValueError, match="cannot contain scores"):
        ResultVersion(
            match_id="m", source="p", source_result_id="r", status="void",
            home_goals=0, away_goals=0, recorded_at_utc=T0,
        )


def test_rejects_naive_recorded_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        version(recorded=datetime(2025, 1, 1))
